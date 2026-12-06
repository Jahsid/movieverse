"""Historical event and offset policy tests without a broker."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from benchmark_offsets import CommitBatch
from historical_benchmark import consume, logical_fingerprint, positions, verify_database
from historical_ratings import event, scan, workload
from rating_events import decode
from streaming_sink import SQLiteSink


def partition(topic, partition, offset=0):
    return SimpleNamespace(topic=topic, partition=partition, offset=offset, error=None)


class HistoricalTests(unittest.TestCase):
    def source(self, newline="\n", movie=1):
        raw = Path(self.enterContext(TemporaryDirectory()))
        (raw / "movies.csv").write_bytes(newline.join(["movieId,title,genres", "1,Movie,Genre", ""]).encode())
        (raw / "ratings.csv").write_bytes(newline.join(
            ["userId,movieId,rating,timestamp", f"2,{movie},4.5,0", "3,1,3.0,1", ""]
        ).encode())
        return raw

    def test_line_endings_identity_and_timestamp(self):
        a, b = self.source(), self.source("\r\n")
        self.assertEqual(scan(a, (1, 2)), scan(b, (1, 2)))
        first, = workload(a, 1)
        self.assertEqual(first, next(workload(b, 1)))
        self.assertEqual(first[2], b"2:1")
        self.assertEqual(decode(first[3])["event_time"], "1970-01-01T00:00:00Z")
        self.assertNotEqual(event((2, 1, 9, 0))["event_id"], event((2, 1, 9, 1))["event_id"])

    def test_generator_stops_at_selected_boundary(self):
        raw = self.source()
        with (raw / "ratings.csv").open("a") as stream:
            stream.write("malformed\n")
        self.assertEqual(len(list(workload(raw, 2))), 2)
        with self.assertRaisesRegex(ValueError, "field count"):
            scan(raw, (2,))
        with self.assertRaises(ValueError):
            list(workload(raw, 10001))

    def test_invalid_movie_reference(self):
        with self.assertRaisesRegex(ValueError, "movie reference"):
            scan(self.source(movie=99), (1,))

    def test_read_only_fingerprint_and_replay(self):
        source = list(workload(self.source(), 2))
        root = Path(self.enterContext(TemporaryDirectory(dir="/tmp", prefix="movieverse-kafka-topics-")))
        scope = (root, "A" * 22, "B" * 22, "movieverse.ratings.test")
        expected = {}
        with SQLiteSink(*scope) as sink:
            for i, (_, _, key, value) in enumerate(source):
                expected[(0, i)] = (key, value)
                sink.persist(0, i, key, value)
            path = sink.path
        fingerprint = verify_database(path, expected, 2, 7.5)
        with SQLiteSink(*scope, reopen=True) as sink:
            for i, (key, value) in enumerate(expected.values()):
                self.assertTrue(sink.persist(0, i, key, value).replayed)
        self.assertEqual(fingerprint, verify_database(path, expected, 2, 7.5))
        first = json.loads(source[0][3])
        self.assertEqual(logical_fingerprint([first]),
                         logical_fingerprint([{**first, "produced_at": "2026-12-07T00:00:00Z"}]))


class CommitBatchTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.assignment.return_value = [partition("test", 0), partition("test", 1)]
        self.client.commit.side_effect = lambda *, offsets, asynchronous: offsets
        self.batch = CommitBatch(self.client, "test", partition, 10)
        self.batch.assigned(self.client, self.client.assignment())

    def test_threshold_and_final_partial_batch(self):
        for i in range(9):
            self.assertFalse(self.batch.handled(0, i))
        self.assertTrue(self.batch.handled(1, 0))
        self.assertEqual(self.client.commit.call_args.kwargs["offsets"],
                         [partition("test", 0, 9), partition("test", 1, 1)])
        self.assertFalse(self.batch.handled(0, 9))
        self.assertTrue(self.batch.flush())
        self.assertFalse(self.batch.flush())

    def test_failed_record_gap_is_never_committed(self):
        self.batch.handled(0, 0)
        with self.assertRaisesRegex(ValueError, "Non-contiguous"):
            self.batch.handled(0, 2)
        self.batch.flush()
        self.assertEqual(self.client.commit.call_args.kwargs["offsets"], [partition("test", 0, 1)])

    def test_revocation_drops_pending_position(self):
        self.batch.handled(0, 0)
        self.batch.revoked(self.client, self.client.assignment())
        self.assertFalse(self.batch.flush())
        self.client.commit.assert_not_called()
        with self.assertRaisesRegex(RuntimeError, "unowned"):
            self.batch.handled(0, 1)

    def test_failed_commit_requires_restart(self):
        self.batch.handled(0, 0)
        self.client.commit.side_effect = RuntimeError("commit error")
        with self.assertRaisesRegex(RuntimeError, "commit error"):
            self.batch.flush()
        self.assertEqual(self.batch.pending, {0: 1})
        with self.assertRaisesRegex(RuntimeError, "restart"):
            self.batch.flush()


class ConsumerLoopTests(unittest.TestCase):
    def test_partial_batch_reconciles_and_failure_leaves_no_commit(self):
        topic = "movieverse.ratings.test"
        root = Path(self.enterContext(TemporaryDirectory(dir="/tmp", prefix="movieverse-kafka-topics-")))
        records = {}
        messages = []
        for offset in range(11):
            value = event((1, offset + 1, 9, offset))
            key, payload = f"1:{offset + 1}".encode(), json.dumps(value).encode()
            records[0, offset] = key, payload
            msg = Mock()
            msg.error.return_value, msg.topic.return_value = None, topic
            msg.partition.return_value, msg.offset.return_value = 0, offset
            msg.key.return_value, msg.value.return_value = key, payload
            messages.append(msg)
        client = Mock()
        client.assignment.return_value = [partition(topic, 0)]
        client.subscribe.side_effect = lambda _, **hooks: hooks["on_assign"](client, client.assignment())
        client.get_watermark_offsets.return_value = (0, 11)
        client.committed.side_effect = [[partition(topic, 0, -1001)], [partition(topic, 0, 11)]]
        client.commit.side_effect = lambda *, offsets, asynchronous: offsets
        client.poll.side_effect = messages
        kafka = SimpleNamespace(Consumer=lambda _: client, TopicPartition=partition)
        scope = (root, "A" * 22, "B" * 22, topic)
        with patch.dict(sys.modules, {"confluent_kafka": kafka}), SQLiteSink(*scope) as sink:
            evidence = consume(sink, "movieverse-lab-test", 11, 10, records, 1)
            self.assertEqual((evidence["attempts"], evidence["commits"]), (11, 2))
            self.assertEqual(evidence["final"], {0: [0, 11, 11]})
            self.assertGreater(evidence["seconds"], 0)
            self.assertEqual(client.commit.call_args.kwargs["offsets"], [partition(topic, 0, 11)])
            client.commit.reset_mock()
            client.poll.side_effect = messages
            client.committed.side_effect = [[partition(topic, 0, -1001)]]
            with patch.object(sink, "persist", side_effect=RuntimeError("SQLite write failed")):
                with self.assertRaisesRegex(RuntimeError, "SQLite write failed"):
                    consume(sink, "movieverse-lab-test", 11, 10, records, 1)
            client.commit.assert_not_called()


class CoordinatorLookupTests(unittest.TestCase):
    def test_initial_coordinator_race_retries_read_only_lookup(self):
        class LookupErrorFromKafka(Exception):
            pass

        kafka_error = SimpleNamespace(NOT_COORDINATOR=16, COORDINATOR_LOAD_IN_PROGRESS=14,
                                      COORDINATOR_NOT_AVAILABLE=15)
        kafka = SimpleNamespace(KafkaError=kafka_error, KafkaException=LookupErrorFromKafka)
        topic = "movieverse.ratings.test"
        client = Mock()
        client.committed.side_effect = [
            LookupErrorFromKafka(SimpleNamespace(code=lambda: kafka_error.NOT_COORDINATOR)),
            [partition(topic, 0, -1001)],
        ]
        client.get_watermark_offsets.return_value = (0, 9)
        with patch.dict(sys.modules, {"confluent_kafka": kafka}), patch("historical_benchmark.sleep"):
            self.assertEqual(positions(client, topic, 1, partition), {0: [0, 9, None]})
        self.assertEqual(client.committed.call_count, 2)
        client.commit.assert_not_called()
