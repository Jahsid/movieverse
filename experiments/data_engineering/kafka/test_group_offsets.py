from dataclasses import dataclass
from time import sleep
from unittest import TestCase
from unittest.mock import Mock

from group_offsets import (
    GroupMember, ProcessingJournal, commit_offsets, full_coverage,
    group_config, known_offset, offset_snapshot, poll_next, reconcile_range,
)
from python_clients import PollTimeout
from rating_events import Record, encode, event_key, fixture

TOPIC = "movieverse.ratings.groups.v1"
BROKER = "127.0.0.1:19092"
GROUP = "movieverse-lab-test"


@dataclass
class Partition:
    topic: str
    partition: int
    offset: int
    error: object = None


def fixture_record(index=0, offset=0) -> Record:
    event = fixture()[index]
    return Record(0, offset, event_key(event), encode(event))


class OffsetTests(TestCase):
    def test_group_config_uses_classic_range_without_auto_commit_or_store(self):
        config = group_config(BROKER, GROUP, "member-1")
        self.assertEqual((config["group.protocol"], config["partition.assignment.strategy"]), ("classic", "range"))
        self.assertFalse(config["enable.auto.commit"])
        self.assertFalse(config["enable.auto.offset.store"])
        with self.assertRaises(ValueError):
            group_config(BROKER, GROUP, "invalid,member")

    def test_contiguous_processing_and_journal(self):
        journal = ProcessingJournal({0: 0})
        journal.record("fetched", fixture_record())
        self.assertEqual(journal.pending, {})
        journal.processed(fixture_record())
        with self.assertRaisesRegex(ValueError, "contiguous"):
            journal.processed(fixture_record(offset=2))
        with self.assertRaisesRegex(ValueError, "contiguous"):
            journal.processed(fixture_record())
        self.assertEqual(journal.pending, {0: 1})
        self.assertEqual([item["kind"] for item in journal.entries], ["fetched", "processed"])

    def test_sync_commit_uses_next_offset_and_clears_pending(self):
        journal = ProcessingJournal({0: 0})
        journal.processed(fixture_record())
        client = Mock()
        client.commit.return_value = [Partition(TOPIC, 0, 1)]
        self.assertEqual(journal.commit(client, TOPIC, Partition), {0: 1})
        client.commit.assert_called_once_with(offsets=[Partition(TOPIC, 0, 1)], asynchronous=False)
        self.assertEqual(journal.pending, {})
        self.assertEqual(journal.entries[-1], {"kind": "committed", "next_offsets": {0: 1}})

    def test_failed_commit_retains_pending_without_success_evidence(self):
        journal = ProcessingJournal({0: 0})
        journal.processed(fixture_record())
        client = Mock()
        error = Mock()
        error.name.return_value = "ILLEGAL_GENERATION"
        client.commit.return_value = [Partition(TOPIC, 0, 1, error)]
        with self.assertRaisesRegex(RuntimeError, "ILLEGAL_GENERATION"):
            journal.commit(client, TOPIC, Partition)
        self.assertEqual(journal.pending, {0: 1})
        self.assertEqual(journal.entries[-1]["kind"], "processed")
        client.commit.return_value = [Partition(TOPIC, 0, 2)]
        with self.assertRaisesRegex(RuntimeError, "acknowledge"):
            commit_offsets(client, TOPIC, {0: 1}, Partition)

    def test_missing_offset_differs_from_zero_and_lag(self):
        self.assertIsNone(known_offset(-1001))
        self.assertEqual(known_offset(0), 0)
        initial = offset_snapshot(0, 8, None, None, 0)
        self.assertIsNone(initial["committed_lag"])
        partial = offset_snapshot(0, 8, 4, 2, 3)
        self.assertEqual((partial["committed_lag"], partial["unprocessed_fixture_records"]), (6, 5))
        self.assertEqual(offset_snapshot(0, 8, 8, 8, 8)["committed_lag"], 0)

    def test_exact_replay_range_and_order(self):
        first, second = fixture_record(offset=1), fixture_record(1, 2)
        reconcile_range([first, second], [first, second])
        for observed in ([first], [first, first], [second, first]):
            with self.subTest(observed=observed), self.assertRaises(ValueError):
                reconcile_range([first, second], observed)


class GroupTests(TestCase):
    def test_callback_evidence_and_bounded_shutdown_path(self):
        client = Mock()
        member = GroupMember(BROKER, TOPIC, GROUP, "member-1", lambda _: client)
        member.subscribe()
        partition = Partition(TOPIC, 1, 0)
        member.assigned(client, [partition])
        member.revoked(client, [partition])
        client.assign.assert_called_once_with([partition])
        client.pause.assert_called_once_with([partition])
        self.assertEqual([item["action"] for item in member.transitions], ["assign", "revoke"])
        self.assertEqual(member.transitions[1]["partitions"], [1])
        member.close()
        client.close.assert_called_once()

    def test_stable_coverage_detects_overlap_and_idle_member(self):
        self.assertTrue(full_coverage({"a": [0], "b": [1], "c": [2], "d": []}, 3))
        self.assertFalse(full_coverage({"a": [0, 1], "b": [1, 2]}, 3))

    def test_poll_deadline(self):
        client = Mock()
        client.poll.side_effect = sleep
        member = GroupMember(BROKER, TOPIC, GROUP, "member-1", lambda _: client)
        with self.assertRaises(PollTimeout):
            poll_next([member], 0.01)
        self.assertLessEqual(client.poll.call_args.args[0], 0.01)
