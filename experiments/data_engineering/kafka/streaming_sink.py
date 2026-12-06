"""Durable outcomes for one fresh, contiguous Kafka topic in the local lab."""

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from time import monotonic

from group_offsets import commit_offsets
from kafka_lab import validate_topic
from rating_events import FIELDS, RATINGS, event_key, timestamp, unique_fields, validate

SCHEMA = """
CREATE TABLE IF NOT EXISTS source_scope (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    cluster_id TEXT NOT NULL, topic_id TEXT NOT NULL, topic TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS accepted (
    event_id TEXT PRIMARY KEY NOT NULL,
    user_id TEXT NOT NULL, movie_id TEXT NOT NULL,
    rating REAL NOT NULL CHECK (rating BETWEEN 0.5 AND 5),
    fingerprint TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS processed (
    partition_id INTEGER NOT NULL CHECK (partition_id >= 0),
    offset_id INTEGER NOT NULL CHECK (offset_id >= 0),
    record_fingerprint TEXT NOT NULL, event_id TEXT,
    outcome TEXT NOT NULL CHECK (outcome IN ('accepted','duplicate','rejected','conflict')),
    processed_at TEXT NOT NULL, PRIMARY KEY (partition_id, offset_id)
);
CREATE TABLE IF NOT EXISTS dead_letter (
    partition_id INTEGER NOT NULL, offset_id INTEGER NOT NULL,
    category TEXT NOT NULL, summary TEXT NOT NULL,
    payload_fingerprint TEXT NOT NULL, payload_prefix_base64 TEXT NOT NULL,
    payload_bytes INTEGER, PRIMARY KEY (partition_id, offset_id),
    FOREIGN KEY (partition_id, offset_id) REFERENCES processed(partition_id, offset_id)
);
CREATE TABLE IF NOT EXISTS frontier (
    partition_id INTEGER PRIMARY KEY, next_offset INTEGER NOT NULL CHECK (next_offset > 0)
);
"""
MAX_PAYLOAD = 16384
PREVIEW_BYTES = 256


def fingerprint(value: bytes | None) -> str:
    return hashlib.sha256(b"\x00" if value is None else b"\x01" + value).hexdigest()


def classify(key: bytes | None, payload: bytes | None) -> tuple[dict | None, str | None, str | None]:
    if payload is None or len(payload) > MAX_PAYLOAD:
        return None, None, "payload_size"
    try:
        event = json.loads(payload.decode("utf-8"), object_pairs_hook=unique_fields)
    except (ValueError, RecursionError):
        return None, None, "invalid_json"
    if not isinstance(event, dict):
        return None, None, "invalid_fields"
    event_id = event.get("event_id")
    if not isinstance(event_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", event_id):
        event_id = None
    if event.keys() != FIELDS:
        return None, event_id, "invalid_fields"
    if type(event["schema_version"]) is not int or event["schema_version"] != 1:
        return None, event_id, "unsupported_version"
    if any(type(event[k]) is not int or event[k] <= 0 for k in ("user_id", "movie_id")):
        return None, event_id, "invalid_identifier"
    if type(event["rating"]) not in (float, int) or event["rating"] not in RATINGS:
        return None, event_id, "invalid_rating"
    try:
        if timestamp(event["produced_at"]) < timestamp(event["event_time"]):
            raise ValueError
    except ValueError:
        return None, event_id, "invalid_timestamp"
    try:
        validate(event)
    except ValueError:
        return None, event_id, "invalid_contract"
    if key != event_key(event):
        return None, event_id, "key_mismatch"
    return event, event_id, None


@dataclass(frozen=True)
class Outcome:
    kind: str
    next_offset: int
    replayed: bool = False


class SQLiteSink:
    def __init__(self, root: Path, cluster_id: str, topic_id: str, topic: str, *, reopen=False):
        validate_topic(topic)
        if not all(re.fullmatch(r"[A-Za-z0-9_-]{22}", value) for value in (cluster_id, topic_id)):
            raise ValueError("Expected Kafka cluster and topic generation IDs")
        if (not root.is_absolute() or root.parent != Path("/tmp")
                or not root.name.startswith("movieverse-kafka-topics-")
                or root.resolve(strict=True) != root or not root.is_dir()
                or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077):
            raise ValueError("Expected a private, owned Kafka lab scratch root")
        self.path = root / "streaming-sink.sqlite"
        for suffix in ("-journal", "-wal", "-shm"):
            sidecar = Path(str(self.path) + suffix)
            if sidecar.exists() or sidecar.is_symlink():
                info = sidecar.lstat()
                if (not reopen or suffix != "-journal" or not stat.S_ISREG(info.st_mode)
                        or info.st_nlink != 1 or info.st_uid != os.getuid()):
                    raise ValueError("Unexpected SQLite sidecar")
        if reopen:
            info = self.path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
                raise ValueError("Unsafe SQLite file")
        else:
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            os.close(fd)
        self.db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=2)
        try:
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA synchronous=FULL")
            if not reopen:
                self.db.executescript(SCHEMA)
                with self.db:
                    self.db.execute("INSERT INTO source_scope VALUES (1, ?, ?, ?)",
                                    (cluster_id, topic_id, topic))
            if self.db.execute("SELECT cluster_id, topic_id, topic FROM source_scope").fetchone() != (
                    cluster_id, topic_id, topic):
                raise ValueError("SQLite source generation mismatch")
        except BaseException:
            self.db.close()
            raise
        self.topic = topic

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.db.close()

    def persist(self, partition: int, offset: int, key: bytes | None, payload: bytes | None,
                *, before_commit=None) -> Outcome:
        if any(type(coordinate) is not int or not 0 <= coordinate < 2**63 - 1
               for coordinate in (partition, offset)):
            raise ValueError("Invalid source coordinate")
        record_fingerprint = fingerprint(bytes.fromhex(fingerprint(key) + fingerprint(payload)))
        event, event_id, category = classify(key, payload)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            existing = self.db.execute(
                "SELECT record_fingerprint, outcome FROM processed WHERE partition_id=? AND offset_id=?",
                (partition, offset),
            ).fetchone()
            if existing is not None:
                if existing[0] != record_fingerprint:
                    raise ValueError("Previously handled coordinate has changed bytes")
                return Outcome(existing[1], offset + 1, replayed=True)
            frontier = self.db.execute("SELECT next_offset FROM frontier WHERE partition_id=?",
                                       (partition,)).fetchone()
            if offset != (frontier[0] if frontier else 0):
                raise ValueError("Source offset is not contiguous")
            kind = "rejected"
            if event is not None:
                business = {k: v for k, v in event.items() if k != "produced_at"}
                business["rating"] = float(event["rating"])
                content = fingerprint(json.dumps(business, sort_keys=True).encode())
                accepted = self.db.execute("SELECT fingerprint FROM accepted WHERE event_id=?",
                                           (event_id,)).fetchone()
                if accepted is None:
                    self.db.execute("INSERT INTO accepted VALUES (?, ?, ?, ?, ?, ?)", (
                        event_id, str(event["user_id"]), str(event["movie_id"]), event["rating"],
                        content, json.dumps(event, sort_keys=True),
                    ))
                    kind = "accepted"
                elif accepted[0] == content:
                    kind = "duplicate"
                else:
                    kind, category = "conflict", "conflicting_event_id"
            self.db.execute("INSERT INTO processed VALUES (?, ?, ?, ?, ?, ?)", (
                partition, offset, record_fingerprint, event_id, kind,
                datetime.now(timezone.utc).isoformat(),
            ))
            if category is not None:
                self.db.execute("INSERT INTO dead_letter VALUES (?, ?, ?, ?, ?, ?, ?)", (
                    partition, offset, category, category.replace("_", " "), fingerprint(payload),
                    base64.b64encode((payload or b"")[:PREVIEW_BYTES]).decode(),
                    None if payload is None else len(payload),
                ))
            self.db.execute("""INSERT INTO frontier VALUES (?, ?)
                ON CONFLICT(partition_id) DO UPDATE SET next_offset=excluded.next_offset""",
                            (partition, offset + 1))
            if before_commit is not None:
                before_commit()
        return Outcome(kind, offset + 1)


def process_and_commit(sink, client, topic_partition, partition, offset, key, payload,
                       *, before_commit=None, after_commit=None):
    started = monotonic()
    outcome = sink.persist(partition, offset, key, payload, before_commit=before_commit)
    db_seconds = monotonic() - started
    if after_commit is not None:
        after_commit()
    started = monotonic()
    commit_offsets(client, sink.topic, {partition: outcome.next_offset}, topic_partition)
    return outcome, db_seconds, monotonic() - started
