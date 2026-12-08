"""Deterministic inputs and independent references for the local streaming lab."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from itertools import islice
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

from movielens import RATING_HEADER, source_rows

BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)
HISTORICAL_SIZE = 1000


def validate_root(root):
    if (root.parent != Path("/tmp") or not re.fullmatch(r"movieverse-spark-[a-zA-Z0-9_-]+", root.name)
            or root.resolve(strict=True) != root or not root.is_dir()
            or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077):
        raise ValueError("Expected a private Spark scratch root")


def query_paths(root, label, *, fresh):
    validate_root(root)
    if not re.fullmatch(r"[a-z]+(?:-[a-z]+)*", label):
        raise ValueError("Invalid streaming query label")
    home = root / ("stream-" + label)
    if fresh:
        home.mkdir(mode=0o700)
        (home / "input").mkdir()
        (home / "staging").mkdir()
    names = {name: home / name for name in ("input", "staging", "output", "checkpoint")}
    for path in (home, *names.values()):
        if path.is_symlink() or (path.exists() and (not path.is_dir() or path.resolve() != path)):
            raise ValueError("Unsafe checkpoint, sink or publication path")
    if fresh and any(names[name].exists() for name in ("output", "checkpoint")):
        raise ValueError("Expected fresh checkpoint and sink")
    if not fresh and not all(path.is_dir() for path in names.values()):
        raise ValueError("Resume requires the original directories")
    return names


def publish(root, paths, sequence, lines):
    """Atomically publish a complete UTF-8 JSONL file without clobbering input."""
    validate_root(root)
    if (not 1 <= sequence <= 100 or not 1 <= len(lines) <= 500
            or any(not line or "\n" in line or "\r" in line for line in lines)):
        raise ValueError("Expected a bounded batch of nonempty, single-line records")
    for directory in (paths["input"], paths["staging"]):
        if (directory.parent.parent != root or directory.resolve(strict=True) != directory
                or not directory.is_dir()):
            raise ValueError("Streaming inputs and staging must be inside the private root")
    target = paths["input"] / f"batch-{sequence:03d}.jsonl"
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=paths["staging"], delete=False) as tmp:
        staged = Path(tmp.name)
        try:
            tmp.write("\n".join(lines) + "\n")
            tmp.flush()
            os.fsync(tmp.fileno())
            stamp = int(BASE.timestamp()) + sequence
            os.utime(staged, (stamp, stamp))
            os.link(staged, target)
        finally:
            staged.unlink()
    return {"batch": target.name, "rows": len(lines), "sha256": sha256(target.read_bytes()).hexdigest()}


def event(identity, minute, rating, user=1, movie=10):
    when = BASE + timedelta(minutes=minute)
    return {
        "event_id": identity, "event_type": "rating.recorded", "schema_version": 1,
        "user_id": user, "movie_id": movie, "rating": rating,
        "event_time": when.strftime("%Y-%m-%dT%H:%M:%SZ"), "produced_at": "2026-01-02T00:00:00Z",
    }


def line(event):
    return json.dumps(event, sort_keys=True, separators=(",", ":"), allow_nan=False)


def classification_fixture():
    first = event("audit-a", 4, 4.5)
    missing = event("audit-missing", 6, 4)
    del missing["movie_id"]
    return [
        [(line(first), None), (line(event("audit-b", 5, 3.0)), None),
         (line(event("audit-rating", 6, 4.2)), "invalid_rating"),
         (line(missing), "missing_field"), ('{"event_id":', "malformed_json")],
        [(line(first), None), (line(event("audit-out-of-order", 2, 5.0)), None),
         (line({**event("audit-version", 8, 3.5), "schema_version": 2}), "unsupported_version"),
         (line({**event("audit-time", 7, 2), "event_time": "not-a-time"}), "invalid_timestamp")],
    ]


def historical_lines(raw):
    # Reuse the Stage 2D generator without importing its broker, client or sink.
    kafka = Path(__file__).resolve().parent.parent / "kafka"
    sys.path.insert(0, str(kafka))
    try:
        from historical_ratings import workload
        return [payload.decode() for _, _, _, payload in workload(raw, HISTORICAL_SIZE)]
    finally:
        sys.path.pop(0)


def history_reference(raw):
    rows = []
    for _, (user, movie, rating, epoch) in islice(source_rows(raw / "ratings.csv", RATING_HEADER), HISTORICAL_SIZE):
        user, movie, half, epoch = int(user), int(movie), int(float(rating) * 2), int(epoch)
        identity = sha256(f"movielens-ml-latest-small\0{user},{movie},{half},{epoch}\n".encode()).hexdigest()
        rows.append((identity, user, movie, half, epoch))
    if len(rows) != HISTORICAL_SIZE:
        raise ValueError("Historical source has fewer than 1,000 rows")
    return rows


def windows_fixture():
    return [
        [event("w-a", 2, 4.0), event("w-b", 4, 3.5)],
        [event("w-in-order-of-arrival-late", 1, 4.5), event("w-d", 8, 5.0)],
        [event("w-advance", 30, 3.0)], [event("w-advance-again", 32, 3.5)],
        [event("w-too-late", 3, 0.5), event("w-current", 31, 4.0)],
        [event("w-open-only", 60, 2.0)],
    ]


def window_reference(batches, slide_minutes):
    """Reference for this fixture: omit the intentionally late row and open windows."""
    groups = defaultdict(list)
    for item in (item for batch in batches for item in batch):
        if item["event_id"] == "w-too-late":
            continue
        when = datetime.fromisoformat(item["event_time"])
        minute = int((when - BASE).total_seconds() / 60)
        start = minute // slide_minutes * slide_minutes
        for candidate in range(start, minute - 10, -slide_minutes):
            if candidate + 10 <= 50:
                groups[candidate].append(item["rating"])
    return [(int((BASE + timedelta(minutes=start)).timestamp()),
             int((BASE + timedelta(minutes=start + 10)).timestamp()),
             len(ratings), sum(ratings) / len(ratings)) for start, ratings in sorted(groups.items())]


def dedup_fixture():
    first = event("d-a", 2, 4.0)
    return [[first, first, event("d-b", 4, 5.0)],
            [first, event("d-c", 6, 3.5)],
            [event("d-advance", 32, 4.5)],
            [first, event("d-current", 33, 2.0)],
            [event("d-flush", 60, 1.5)]]
