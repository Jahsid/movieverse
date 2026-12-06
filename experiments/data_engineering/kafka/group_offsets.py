"""Contiguous processing, broker offsets, and group callback evidence for the lab."""

from dataclasses import dataclass, field
from time import monotonic

from python_clients import PollTimeout, consumer_config, decode_message
from rating_events import Record, decode


def group_config(broker: str, group: str, member: str) -> dict:
    if not member or not member.isascii() or not member.replace("-", "").isalnum():
        raise ValueError("Expected a simple client ID")
    return {**consumer_config(broker, group), "client.id": member,
            "group.protocol": "classic", "partition.assignment.strategy": "range"}


@dataclass
class ProcessingJournal:
    """In-memory evidence only. Offsets advance after successful fixture processing."""

    next_offset: dict[int, int]
    entries: list[dict] = field(default_factory=list)
    pending: dict[int, int] = field(default_factory=dict)

    def record(self, kind: str, record: Record) -> None:
        if kind not in {"fetched", "processed"}:
            raise ValueError("Unexpected journal event")
        self.entries.append({"kind": kind, "event_id": decode(record.payload)["event_id"],
                             "partition": record.partition, "offset": record.offset})

    def processed(self, record: Record) -> None:
        if self.next_offset.get(record.partition) != record.offset:
            raise ValueError("Processing boundary must be contiguous in its partition")
        self.record("processed", record)
        self.next_offset[record.partition] = record.offset + 1
        self.pending[record.partition] = record.offset + 1

    def commit(self, client, topic: str, topic_partition) -> dict[int, int]:
        if not self.pending:
            return {}
        expected = dict(self.pending)
        committed = commit_offsets(client, topic, expected, topic_partition)
        self.entries.append({"kind": "committed", "next_offsets": committed})
        self.pending.clear()
        return committed


def commit_offsets(client, topic: str, expected: dict[int, int], topic_partition) -> dict[int, int]:
    requests = [topic_partition(topic, p, n) for p, n in sorted(expected.items())]
    results = client.commit(offsets=requests, asynchronous=False)
    if results is None:
        raise RuntimeError("Synchronous commit returned no acknowledgement")
    actual = {}
    for row in results:
        if row.error is not None:
            raise RuntimeError(f"Offset commit failed for partition {row.partition}: {row.error.name()}")
        if row.topic != topic or row.partition in actual:
            raise RuntimeError("Unexpected synchronous commit response")
        actual[row.partition] = row.offset
    if actual != expected:
        raise RuntimeError("Synchronous commit did not acknowledge the requested positions")
    return actual


def known_offset(offset: int) -> int | None:
    return offset if offset >= 0 else None


def offset_snapshot(low: int, high: int, position: int | None, committed: int | None,
                    processed_next: int) -> dict:
    if low < 0 or low > high or not low <= processed_next <= high:
        raise ValueError("Invalid fixture bounds")
    if committed is not None and not low <= committed <= high:
        raise ValueError("Commit is outside retained fixture offsets")
    return {
        "low": low, "high": high, "position": position, "committed": committed,
        "committed_lag": None if committed is None else high - committed,
        "unprocessed_fixture_records": high - processed_next,
    }


def assignment_snapshot(members) -> dict[str, list[int]]:
    return {m.name: sorted(p.partition for p in m.client.assignment()) for m in members}


def full_coverage(assignments: dict[str, list[int]], partitions: int) -> bool:
    return sorted(p for owned in assignments.values() for p in owned) == list(range(partitions))


class GroupMember:
    def __init__(self, broker, topic, group, name, factory):
        self.client = factory(group_config(broker, group, name))
        self.name, self.topic = name, topic
        self.transitions = []

    def subscribe(self) -> None:
        self.client.subscribe([self.topic], on_assign=self.assigned, on_revoke=self.revoked,
                              on_lost=self.lost)

    def record_transition(self, action, partitions):
        self.transitions.append({"member": self.name, "action": action,
                                 "partitions": sorted(p.partition for p in partitions),
                                 "monotonic_seconds": round(monotonic(), 6)})

    def assigned(self, client, partitions):
        self.record_transition("assign", partitions)
        client.assign(partitions)
        if partitions:
            client.pause(partitions)

    def revoked(self, client, partitions):
        self.record_transition("revoke", partitions)

    def lost(self, client, partitions):
        self.record_transition("lost", partitions)

    def poll(self, seconds: float) -> Record | None:
        if not 0 < seconds <= 0.25:
            raise ValueError("Expected a bounded poll interval")
        message = self.client.poll(seconds)
        return None if message is None else decode_message(message, self.topic)

    def resume(self) -> None:
        partitions = self.client.assignment()
        if partitions:
            self.client.resume(partitions)

    def close(self):
        self.client.close()


def poll_next(members: list[GroupMember], seconds: float) -> tuple[GroupMember, Record]:
    if not members or not 0 < seconds <= 20:
        raise ValueError("Expected members and a bounded deadline")
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        for member in members:
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            if (record := member.poll(min(remaining, 0.2))) is not None:
                return member, record
    raise PollTimeout("Consumer group did not deliver a record within the deadline")


def reconcile_range(expected: list[Record], observed: list[Record]) -> None:
    if sorted(expected, key=lambda item: (item.partition, item.offset)) != sorted(
            observed, key=lambda item: (item.partition, item.offset)):
        raise ValueError("Replay records differ in identity, key, payload, partition, or offset")
    last = {}
    for item in observed:
        if item.offset <= last.get(item.partition, -1):
            raise ValueError("Replay failed per-partition ordering")
        last[item.partition] = item.offset
