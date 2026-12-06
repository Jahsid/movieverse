"""Local durability, validation and offset-boundary tests."""

from contextlib import contextmanager
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from rating_events import encode, event_key, fixture
from sink_experiment import rows
from streaming_sink import SQLiteSink, process_and_commit

SCOPE = ("A" * 22, "B" * 22, "movieverse.ratings.sink.v1")


@contextmanager
def lab_root():
    with TemporaryDirectory(dir="/tmp", prefix="movieverse-kafka-topics-") as path:
        yield Path(path)


def commit_response(topic, partition, offset):
    return SimpleNamespace(topic=topic, partition=partition, offset=offset, error=None)


class StreamingSinkTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(lab_root())
        self.sink = self.enterContext(SQLiteSink(self.root, *SCOPE))
        self.event = fixture()[0]
        self.key, self.payload = event_key(self.event), encode(self.event)

    def test_business_identity_and_coordinate_reconciliation(self):
        expected = ["accepted", "accepted", "rejected", "accepted"] + ["rejected"] * 7 + [
            "duplicate", "duplicate", "conflict"]
        for i, (key, payload) in enumerate(rows()):
            self.assertEqual(self.sink.persist(0, i, key, payload).kind, expected[i])
        dump = list(self.sink.db.iterdump())
        for i, (key, payload) in enumerate(rows()):
            result = self.sink.persist(0, i, key, payload)
            self.assertEqual((result.kind, result.next_offset, result.replayed), (expected[i], i + 1, True))
        self.assertEqual(list(self.sink.db.iterdump()), dump)
        self.assertEqual(self.sink.db.execute("SELECT count(*), sum(rating) FROM accepted").fetchone(),
                         (3, 12.0))
        self.assertEqual(self.sink.db.execute(
            "SELECT count(*) FROM accepted WHERE user_id='1' AND movie_id='10'").fetchone(), (2,))
        original, = self.sink.db.execute("SELECT payload FROM accepted WHERE event_id=?",
                                         (self.event["event_id"],)).fetchone()
        self.assertEqual(json.loads(original), self.event)

    def test_validation_categories_and_bounded_payload(self):
        raw = b"{" + b"x" * 500
        self.sink.persist(0, 0, None, raw)
        self.sink.persist(0, 0, None, raw)
        for i, (key, payload) in enumerate(rows()[2:11], start=1):
            self.sink.persist(0, i, key, payload)
        self.assertEqual(dict(self.sink.db.execute(
            "SELECT category, count(*) FROM dead_letter GROUP BY category")), {
                "invalid_json": 2, "invalid_fields": 1, "invalid_identifier": 2,
                "invalid_rating": 1, "unsupported_version": 1, "invalid_timestamp": 1,
                "key_mismatch": 1,
            })
        length, original_size = self.sink.db.execute(
            "SELECT length(payload_prefix_base64), payload_bytes FROM dead_letter WHERE offset_id=0"
        ).fetchone()
        self.assertEqual((length, original_size), (344, 501))
        self.assertEqual(self.sink.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_guarded_paths_and_scope(self):
        with self.assertRaises(FileExistsError):
            SQLiteSink(self.root, *SCOPE)
        with self.assertRaisesRegex(ValueError, "generation"):
            SQLiteSink(self.root, "X" * 22, *SCOPE[1:], reopen=True)
        with self.assertRaises(ValueError):
            SQLiteSink(self.root / "other", *SCOPE)
        with lab_root() as other:
            (other / self.sink.path.name).symlink_to(self.sink.path)
            with self.assertRaises(ValueError):
                SQLiteSink(other, *SCOPE, reopen=True)

    def test_rollback_gap_and_failed_database_write_prevent_commit(self):
        client = Mock()
        hook = Mock(side_effect=RuntimeError("injected"))
        with self.assertRaisesRegex(RuntimeError, "injected"):
            process_and_commit(self.sink, client, commit_response, 0, 0, self.key, self.payload,
                               before_commit=hook)
        for table in ("accepted", "processed", "dead_letter", "frontier"):
            self.assertEqual(self.sink.db.execute(f"SELECT count(*) FROM {table}").fetchone(), (0,))
        with self.assertRaisesRegex(ValueError, "contiguous"):
            process_and_commit(self.sink, client, commit_response, 0, 1, self.key, self.payload)
        self.sink.db.execute("CREATE TRIGGER stop BEFORE INSERT ON accepted BEGIN "
                             "SELECT RAISE(ABORT, 'database write failed'); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "database write failed"):
            process_and_commit(self.sink, client, commit_response, 0, 0, self.key, self.payload)
        client.commit.assert_not_called()

    def test_commit_failure_reopen_and_replay(self):
        client = Mock()
        client.commit.return_value = None
        with self.assertRaisesRegex(RuntimeError, "no acknowledgement"):
            process_and_commit(self.sink, client, commit_response, 0, 0, self.key, self.payload)
        with SQLiteSink(self.root, *SCOPE, reopen=True) as reopened:
            self.assertEqual(reopened.db.execute("SELECT count(*) FROM accepted").fetchone(), (1,))
            client.commit.side_effect = lambda *, offsets, asynchronous: offsets
            result, _, _ = process_and_commit(reopened, client, commit_response, 0, 0,
                                               self.key, self.payload)
            self.assertTrue(result.replayed)
            self.assertEqual(client.commit.call_args.kwargs,
                             {"offsets": [commit_response(SCOPE[2], 0, 1)], "asynchronous": False})
            with self.assertRaisesRegex(ValueError, "changed bytes"):
                reopened.persist(0, 0, self.key, b"changed")

    def test_post_database_interruption_leaves_durable_outcome(self):
        client = Mock()
        hook = Mock(side_effect=RuntimeError("post-database"))
        with self.assertRaisesRegex(RuntimeError, "post-database"):
            process_and_commit(self.sink, client, commit_response, 0, 0, None, b"{", after_commit=hook)
        client.commit.assert_not_called()
        with SQLiteSink(self.root, *SCOPE, reopen=True) as reopened:
            self.assertTrue(reopened.persist(0, 0, None, b"{").replayed)
            self.assertEqual(reopened.db.execute("SELECT count(*) FROM dead_letter").fetchone(), (1,))

    def test_abrupt_process_exit_preserves_committed_database(self):
        script = """
import os
from pathlib import Path
import sys
from rating_events import encode, event_key, fixture
from streaming_sink import SQLiteSink

event = fixture()[0]
with SQLiteSink(Path(sys.argv[1]), *sys.argv[2:], reopen=True) as sink:
    sink.persist(0, 0, event_key(event), encode(event))
    os._exit(76)
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", script, str(self.root), *SCOPE],
            cwd=Path(__file__).resolve().parent, timeout=5, check=False,
        )
        self.assertEqual(result.returncode, 76)
        with SQLiteSink(self.root, *SCOPE, reopen=True) as reopened:
            self.assertEqual(reopened.db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertEqual(reopened.db.execute("SELECT event_id, rating FROM accepted").fetchall(),
                             [(self.event["event_id"], 4.5)])
            self.assertTrue(reopened.persist(0, 0, self.key, self.payload).replayed)
