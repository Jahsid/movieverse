import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import taskflow_fixture as fixture


class FixtureTests(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(TemporaryDirectory(prefix="movieverse-taskflow-", dir="/tmp"))
        self.root = Path(scratch)
        (self.root / "output").mkdir()

    def read_fixture(self, contents):
        path = fixture.extract_ratings(self.root)
        path.write_text(contents, encoding="utf-8")
        return fixture.read_ratings(self.root, str(path))

    def test_valid_fixture_and_aggregates(self):
        report = json.loads(fixture.run_fixture(self.root).read_text())
        self.assertEqual(report["ratings"], {"count": 3, "sum": 12.0, "average": 4.0})
        self.assertEqual(report["quality"], {"missing_values": 0, "duplicate_keys": 0})

    def test_invalid_ratings(self):
        for value in ("6", "0", "nan", "4.25", "bad"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "Invalid rating"):
                self.read_fixture(f"userId,movieId,rating\n1,2,{value}\n")

    def test_missing_required_fields(self):
        with self.assertRaisesRegex(ValueError, "schema"):
            self.read_fixture("userId,rating\n1,4.5\n")
        with self.assertRaisesRegex(ValueError, "Missing or extra"):
            self.read_fixture("userId,movieId,rating\n1,2,\n")

    def test_duplicate_user_movie_key(self):
        records = self.read_fixture("userId,movieId,rating\n1,2,4.5\n1,2,5\n")
        with self.assertRaisesRegex(ValueError, "duplicate keys: 1"):
            fixture.check_quality(records)

    def test_path_guard_rejects_traversal_and_symlinks(self):
        with self.assertRaises(ValueError):
            fixture.artifact_path(self.root, "../report.json")
        with self.assertRaises(ValueError):
            fixture.extract_ratings(self.root / "output")
        with self.assertRaises(ValueError):
            fixture.read_ratings(self.root, str(self.root / "ratings.csv"))
        (self.root / "output" / "report.json").symlink_to(self.root / "outside.json")
        with self.assertRaises(ValueError):
            fixture.run_fixture(self.root)
        self.assertFalse((self.root / "outside.json").exists())

    def test_repeat_writes_same_report_without_extra_output(self):
        path = fixture.run_fixture(self.root, "repeat")
        original = path.read_bytes()
        self.assertEqual(fixture.run_fixture(self.root, "repeat").read_bytes(), original)
        self.assertEqual({file.name for file in path.parent.iterdir()}, {"ratings.csv", "report.json"})


@unittest.skipUnless(importlib.util.find_spec("airflow"), "Optional Apache Airflow is absent")
class DagTests(unittest.TestCase):
    def test_import_schedule_and_graph(self):
        from movieverse_taskflow_basics import movieverse_taskflow_basics as dag

        expected = {
            "extract_ratings": {"validate_ratings"},
            "validate_ratings": {"aggregate_ratings", "check_quality"},
            "aggregate_ratings": {"generate_report"},
            "check_quality": {"generate_report"},
            "generate_report": set(),
        }
        self.assertEqual({task.task_id: task.downstream_task_ids for task in dag.tasks}, expected)
        self.assertFalse(dag.catchup)
        self.assertFalse(dag.timetable.can_be_scheduled)
        self.assertEqual(dag.start_date.isoformat(), "2026-01-01T00:00:00+00:00")
        self.assertEqual(dag.params["report_label"], "synthetic")
