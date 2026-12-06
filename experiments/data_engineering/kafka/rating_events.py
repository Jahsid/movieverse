"""Synthetic rating event contract and bundled-CLI reconciliation."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import re

FIELDS = {
    "event_id", "event_type", "schema_version", "user_id", "movie_id",
    "rating", "event_time", "produced_at",
}
EVENT_TYPE = "rating.recorded"
RATINGS = {n / 2 for n in range(1, 11)}


def timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value):
        raise ValueError("Timestamps must be UTC ISO 8601 with a Z suffix and whole seconds")
    return datetime.fromisoformat(value)


def validate(event: dict) -> None:
    if not isinstance(event, dict) or event.keys() != FIELDS:
        raise ValueError("Expected exactly the required v1 fields")
    if type(event["schema_version"]) is not int or event["schema_version"] != 1:
        raise ValueError("Unsupported schema version")
    if event["event_type"] != EVENT_TYPE:
        raise ValueError("Unknown event type")
    if not isinstance(event["event_id"], str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", event["event_id"]):
        raise ValueError("Invalid event ID")
    for field in ("user_id", "movie_id"):
        if type(event[field]) is not int or event[field] <= 0:
            raise ValueError(f"{field} must be a positive integer")
    rating = event["rating"]
    if type(rating) not in (float, int) or rating not in RATINGS:
        raise ValueError("Rating must be a half-star value from 0.5 through 5.0")
    if timestamp(event["produced_at"]) < timestamp(event["event_time"]):
        raise ValueError("Produced time precedes event time")


def encode(event: dict) -> bytes:
    validate(event)
    return json.dumps(event, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def unique_fields(pairs: list[tuple]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON property")
    return obj


def decode(payload: bytes) -> dict:
    event = json.loads(payload, object_pairs_hook=unique_fields)
    validate(event)
    return event


def event_key(event: dict) -> bytes:
    validate(event)
    return f"{event['user_id']}:{event['movie_id']}".encode()


def fixture() -> list[dict]:
    """Return an interleaved publication sequence of scripted, synthetic events."""
    pairs = [(1, 10), (2, 10), (1, 10), (1, 20), (2, 10), (3, 20),
             (4, 20), (3, 30), (5, 30), (4, 40), (2, 40), (1, 10)]
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [
        {
            "event_id": f"synthetic-{index:02d}", "event_type": EVENT_TYPE, "schema_version": 1,
            "user_id": user, "movie_id": movie, "rating": rating,
            "event_time": (start + timedelta(seconds=index)).isoformat().replace("+00:00", "Z"),
            "produced_at": "2026-01-01T00:01:00Z",
        }
        for index, ((user, movie), rating) in enumerate(zip(
            pairs, (4.5, 3, 5, 2.5, 3.5, 4, 1, 5, 2, 4.5, 0.5, 4), strict=True), start=1)
    ]


@dataclass(frozen=True)
class Record:
    partition: int
    offset: int
    key: bytes
    payload: bytes


def parse_consumer(output: bytes, expected_partition: int) -> list[Record]:
    records = []
    for line in output.splitlines():
        fields = line.split(b"\t", 3)
        if len(fields) != 4:
            raise ValueError("Expected partition, offset, key and JSON value")
        partition, offset, key, payload = fields
        match_offset = re.fullmatch(rb"Offset:(\d+)", offset)
        if partition != f"Partition:{expected_partition}".encode() or not match_offset:
            raise ValueError("Unexpected partition or offset")
        records.append(Record(expected_partition, int(match_offset[1]), key, payload))
    return records


def reconcile(events: list[dict], partitions: dict[int, list[Record]]) -> list[dict]:
    """Check completeness, bytes, key stability, and subsequence ordering."""
    expected = {event["event_id"]: (index, event_key(event), encode(event))
                for index, event in enumerate(events)}
    if len(expected) != len(events):
        raise ValueError("Duplicate expected event ID")
    seen = set()
    key_partitions = {}
    assignments = []
    for partition, records in sorted(partitions.items()):
        sequence = []
        for offset, record in enumerate(records):
            if (record.partition, record.offset) != (partition, offset):
                raise ValueError("Unexpected partition or offset sequence in fresh topic")
            event_id = decode(record.payload)["event_id"]
            if event_id not in expected or event_id in seen:
                raise ValueError("Unexpected or duplicate event")
            index, expected_key, expected_payload = expected[event_id]
            if (record.key, record.payload) != (expected_key, expected_payload):
                raise ValueError("Message key or payload changed")
            if key_partitions.setdefault(record.key, partition) != partition:
                raise ValueError("One key appeared on multiple partitions")
            seen.add(event_id)
            sequence.append(index)
            assignments.append({"event_id": event_id, "key": record.key.decode(),
                                "partition": partition, "offset": offset})
        if sequence != sorted(sequence):
            raise ValueError("Partition read did not preserve publication order")
    if seen != expected.keys():
        raise ValueError("Missing events")
    return assignments
