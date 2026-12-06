from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kafka_lab import offsets, validate_topic, verify_fresh_storage, verify_topic
from rating_events import Record, decode, encode, event_key, fixture, parse_consumer, reconcile, validate


class EventContractTests(unittest.TestCase):
    def setUp(self):
        self.event = fixture()[0]

    def test_valid_serialization_and_key(self):
        self.assertEqual(decode(encode(self.event)), self.event)
        self.assertEqual(event_key(self.event), b"1:10")

    def test_missing_and_unexpected_fields(self):
        for field in self.event:
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate({name: value for name, value in self.event.items() if name != field})
        with self.assertRaises(ValueError):
            validate({**self.event, "extra": "unexpected"})

    def test_invalid_ratings(self):
        for rating in (0, 5.5, 3.25, "4.5", True, float("nan"), float("inf")):
            with self.subTest(rating=rating), self.assertRaisesRegex(ValueError, "half-star"):
                validate({**self.event, "rating": rating})

    def test_invalid_identifiers(self):
        for field, value in (("user_id", 0), ("movie_id", -1), ("user_id", True),
                             ("movie_id", "1"), ("event_id", "wrong key")):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                validate({**self.event, field: value})

    def test_invalid_timestamps(self):
        for value in ("2026-01-01T00:00:01", "2026-02-30T00:00:00Z", "tomorrow", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate({**self.event, "event_time": value})
        with self.assertRaisesRegex(ValueError, "precedes"):
            validate({**self.event, "produced_at": "2025-12-31T23:59:59Z"})

    def test_invalid_version_and_duplicate_json_field(self):
        for value in (0, 2, "1", True):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "schema version"):
                validate({**self.event, "schema_version": value})
        with self.assertRaisesRegex(ValueError, "Duplicate JSON"):
            decode(encode(self.event)[:-1] + b',"rating":5}')

    def test_fixture_deterministic_and_contains_repeated_keys(self):
        events = fixture()
        self.assertEqual(events, fixture())
        self.assertEqual(len({item["event_id"] for item in events}), len(events))
        self.assertGreater(len(events), len({event_key(item) for item in events}))


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.events = fixture()[:3]

    def record(self, index, partition, offset):
        event = self.events[index]
        return Record(partition, offset, event_key(event), encode(event))

    def test_partition_sequences_and_offsets(self):
        actual = {
            0: [self.record(0, 0, 0), self.record(2, 0, 1)],
            1: [],
            2: [self.record(1, 2, 0)],
        }
        rows = reconcile(self.events, actual)
        self.assertEqual([(row["partition"], row["offset"]) for row in rows], [(0, 0), (0, 1), (2, 0)])
        record = self.record(1, 2, 0)
        cli_line = b"Partition:2\tOffset:0\t" + record.key + b"\t" + record.payload + b"\n"
        self.assertEqual(parse_consumer(cli_line, 2), [record])
        with self.assertRaisesRegex(ValueError, "partition or offset"):
            parse_consumer(cli_line, 0)

    def test_reconciliation_rejects_missing_duplicate_order_and_changed_value(self):
        changed = Record(0, 0, event_key(self.events[0]), encode({**self.events[0], "rating": 1}))
        cases = (
            ([self.record(0, 0, 0)], "Missing"),
            ([self.record(0, 0, 0), self.record(0, 0, 1)], "duplicate"),
            ([self.record(2, 0, 0), self.record(0, 0, 1), self.record(1, 0, 2)], "publication order"),
            ([changed], "payload changed"),
            ([self.record(0, 0, 1)], "offset sequence"),
        )
        for records, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                reconcile(self.events, {0: records})
        with self.assertRaisesRegex(ValueError, "multiple partitions"):
            reconcile(self.events, {0: [self.record(0, 0, 0)], 1: [self.record(2, 1, 0)]})


class BrokerGuardTests(unittest.TestCase):
    def test_real_empty_scratch_path_only(self):
        with TemporaryDirectory(prefix="movieverse-kafka-topics-", dir="/tmp") as scratch:
            root = Path(scratch)
            (root / "broker-data").mkdir()
            (root / "metadata").mkdir()
            verify_fresh_storage(root)
            with self.assertRaises(ValueError):
                verify_fresh_storage(root / "metadata")
            existing = root / "metadata/meta.properties"
            existing.touch()
            with self.assertRaisesRegex(ValueError, "nonempty"):
                verify_fresh_storage(root)
            existing.unlink()
            (root / "metadata").rmdir()
            (root / "metadata").symlink_to(root / "broker-data", target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "unverified"):
                verify_fresh_storage(root)

    def test_topic_and_offsets(self):
        validate_topic("movieverse.ratings.single.v1")
        for value in (".", "..", "some/topic", "some topic", "x" * 250):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_topic(value)
        self.assertEqual(offsets("topic:0:2\ntopic:1:0\n", "topic", 2), {0: 2, 1: 0})
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            offsets("topic:0:2\ntopic:0:1\n", "topic", 2)

    def test_verify_native_topic_description(self):
        line = ("Topic: movieverse.ratings.single.v1\tPartitionCount: 1\tReplicationFactor: 1\t"
                "Configs: cleanup.policy=delete,retention.ms=3600000,retention.bytes=16777216,segment.bytes=8388608\n"
                "Topic: movieverse.ratings.single.v1\tPartition: 0\tLeader: 1\tReplicas: 1\tIsr: 1")
        verify_topic(line, "movieverse.ratings.single.v1", 1)
        with self.assertRaisesRegex(ValueError, "ISR"):
            verify_topic(line.replace("Isr: 1", "Isr: "), "movieverse.ratings.single.v1", 1)
