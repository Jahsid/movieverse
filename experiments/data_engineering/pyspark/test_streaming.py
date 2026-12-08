"""Offline streaming fixtures and opt-in bounded Spark integration."""

from collections import Counter
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from stream_fixtures import (
    classification_fixture, dedup_fixture, historical_lines, history_reference,
    publish, query_paths, window_reference, windows_fixture,
)
from streaming import INPUT_SCHEMA, snapshot_progress, verify_restart

JAVA_HOME = os.environ.get("JAVA_HOME")


class StreamingFixtureTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir="/tmp", prefix="movieverse-spark-")))

    def test_atomic_publication_rejects_existing_file_and_multiline(self):
        paths = query_paths(self.root, "audit", fresh=True)
        published = publish(self.root, paths, 1, ['{"value":1}', '{"value":2}'])
        self.assertEqual(published["rows"], 2)
        target = paths["input"] / published["batch"]
        before = target.read_bytes()
        with self.assertRaises(FileExistsError):
            publish(self.root, paths, 1, ['{"value":0}'])
        with self.assertRaises(ValueError):
            publish(self.root, paths, 2, ["x\ny"])
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(list(paths["staging"].iterdir()), [])

    def test_checkpoint_paths_are_owned_fresh_and_resumable(self):
        with self.assertRaises(ValueError):
            query_paths(self.root, "../escape", fresh=True)
        paths = query_paths(self.root, "audit", fresh=True)
        with self.assertRaises(ValueError):
            query_paths(self.root, "audit", fresh=False)
        for name in ("checkpoint", "output"):
            paths[name].mkdir()
        self.assertEqual(paths, query_paths(self.root, "audit", fresh=False))
        paths["checkpoint"].rmdir()
        paths["checkpoint"].symlink_to("/tmp", target_is_directory=True)
        with self.assertRaises(ValueError):
            query_paths(self.root, "audit", fresh=False)

    def test_fixture_quality_expected_rejections_and_shared_identity(self):
        events = [item for batch in classification_fixture() for item in batch]
        self.assertEqual(Counter(reason for _, reason in events), {
            None: 4, "invalid_rating": 1, "missing_field": 1, "malformed_json": 1,
            "unsupported_version": 1, "invalid_timestamp": 1,
        })
        valid = [json.loads(text) for text, reason in events if reason is None]
        self.assertEqual(Counter(item["event_id"] for item in valid)["audit-a"], 2)
        self.assertEqual(len({(item["user_id"], item["movie_id"]) for item in valid}), 1)
        self.assertIn("event_time STRING", INPUT_SCHEMA)
        self.assertIn("_corrupt_record STRING", INPUT_SCHEMA)

    def test_independent_watermark_windows_and_ties(self):
        tumbling = window_reference(windows_fixture(), 10)
        sliding = window_reference(windows_fixture(), 5)
        self.assertEqual([row[2:] for row in tumbling], [(4, 4.25), (3, 3.5)])
        self.assertEqual([row[2:] for row in sliding], [(3, 4.0), (4, 4.25), (1, 5.0), (3, 3.5), (3, 3.5)])
        self.assertEqual(len({item["event_id"] for batch in dedup_fixture() for item in batch}), 6)

    def test_checkpoint_identity_and_progress_sanitization(self):
        sample = SimpleNamespace(json=json.dumps({
            "batchId": 4, "numInputRows": 2, "sources": [{"description": "/tmp/private"}],
            "stateOperators": [{"numRowsRemoved": 1, "customMetrics": {"numDroppedDuplicateRows": 1}}],
        }))
        progress = snapshot_progress([sample])
        self.assertNotIn("/tmp/private", str(progress))
        self.assertEqual(progress[0]["stateOperators"], [{"numRowsRemoved": 1, "numDroppedDuplicateRows": 1}])
        old = {"query_id": "constant", "run_id": "first", "progress": progress}
        verify_restart(old, {**old, "run_id": "second", "progress": []})
        with self.assertRaises(RuntimeError):
            verify_restart(old, {**old, "run_id": "second"})

    def test_historical_generator_matches_independent_csv_reference(self):
        raw = Path(__file__).resolve().parents[3] / "data/raw"
        expected = history_reference(raw)
        values = [json.loads(text) for text in historical_lines(raw)]
        actual = [(item["event_id"], item["user_id"], item["movie_id"], int(item["rating"] * 2))
                  for item in values]
        self.assertEqual(actual, [row[:4] for row in expected])
        self.assertEqual(len(actual), 1000)
        self.assertEqual(sum(row[3] for row in actual), 7338)


@unittest.skipUnless(os.environ.get("MOVIEVERSE_RUN_STREAMING_TEST") == "1"
                     and JAVA_HOME and importlib.util.find_spec("pyspark"),
                     "requires PySpark and explicit streaming live opt-in")
class StreamingIntegration(unittest.TestCase):
    def test_bounded_file_streams_and_checkpoint_recovery(self):
        script = Path(__file__).with_name("smoke.py")
        run = subprocess.run([sys.executable, "-B", script, "--python", sys.executable,
                              "--java-home", JAVA_HOME, "--streaming"],
                             capture_output=True, text=True, timeout=330)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(Path(run.stdout.split("Evidence: ", 1)[1].strip()).read_text())
        lab = report["streaming"]
        audit = lab["audit"]
        self.assertEqual([run["input_rows"] for run in audit["runs"]], [509, 500, 0])
        self.assertEqual(audit["final"]["accepted_records"], 1004)
        self.assertEqual(audit["final"]["rejected_records"], 5)
        self.assertEqual(audit["final"]["history_rating_sum"], 3669)
        self.assertTrue(audit["empty_restart_unchanged"])
        self.assertEqual(len(lab["tumbling"]["windows"]), 2)
        self.assertEqual(len(lab["sliding"]["windows"]), 5)
        self.assertGreater(lab["tumbling"]["watermark_dropped_rows"], 0)
        self.assertEqual(lab["dedup"]["emitted_rows"], 6)
        self.assertEqual(lab["active_queries_after"], 0)
        self.assertTrue(lab["temporary_settings_restored"])
        self.assertFalse(report["cleanup_signals"])
