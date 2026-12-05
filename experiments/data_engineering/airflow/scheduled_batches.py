"""Pure fixture, interval, and publication helpers for the scheduling lab."""

import csv
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

DAYS = ("2026-01-01", "2026-01-02", "2026-01-03")
SCENARIOS = ("ready", "late", "missing", "transient", "permanent", "execution_timeout")
FIXTURES = {
    DAYS[0]: ((1, 10, "4.5"), (2, 20, "3.5")),
    DAYS[1]: ((1, 10, "1.0"), (2, 30, "2.0")),
    DAYS[2]: ((1, 20, "5.0"), (2, 30, "4.0"), (3, 10, "3.0")),
}
HEADER = ("userId", "movieId", "rating", "rated_at")


def batch_day(manual_day: str | None, start: datetime | None, end: datetime | None) -> str:
    if manual_day is not None:
        if manual_day not in DAYS:
            raise ValueError("Manual batch date is outside the three-day fixture window")
        return manual_day
    if start is None or end is None or start.tzinfo is None or end.tzinfo is None:
        raise ValueError("Expected an aware interval or an explicit manual batch date")
    start = datetime.fromtimestamp(start.timestamp(), tz=timezone.utc)
    end = datetime.fromtimestamp(end.timestamp(), tz=timezone.utc)
    day = start.date().isoformat()
    if day not in DAYS or start.time() != time() or end != start + timedelta(days=1):
        raise ValueError("Expected one supported UTC daily interval")
    return day


def artifact(root: Path, folder: str, day: str) -> Path:
    if (root.parent != Path("/tmp") or not root.name.startswith("movieverse-schedule-")
            or root.resolve(strict=True) != root or not root.is_dir()):
        raise ValueError("Expected a real /tmp/movieverse-schedule-* lab root")
    if day not in DAYS or folder not in {"ready", "late", "missing", "outputs"}:
        raise ValueError("Unknown batch date or artifact directory")
    directory = root / folder
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Expected a real scratch artifact directory")
    path = directory / (f"{day}.json" if folder == "outputs" else f"{day}.csv")
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Expected a regular scratch artifact file")
    return path


def publish_once(path: Path, data: bytes) -> bool:
    """Publish complete bytes once, or verify an equivalent prior publication."""
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(data)
            handle.close()
            try:
                path.hardlink_to(temporary)
            except FileExistsError:
                if path.is_symlink() or path.read_bytes() != data:
                    raise ValueError("Conflicting contents for an existing batch")
                return False
            return True
        finally:
            temporary.unlink(missing_ok=True)


def stage_fixture(root: Path, folder: str, day: str) -> bool:
    path = artifact(root, folder, day)
    contents = ",".join(HEADER) + "\n" + "".join(
        f"{user},{movie},{rating},{day}T12:00:00Z\n" for user, movie, rating in FIXTURES[day]
    )
    return publish_once(path, contents.encode())


def input_path(root: Path, scenario: str, day: str) -> Path:
    if scenario not in SCENARIOS:
        raise ValueError("Unknown failure scenario")
    return artifact(root, scenario if scenario in {"late", "missing"} else "ready", day)


def enforce_attempt(scenario: str, attempt: int) -> None:
    if scenario == "permanent" or (scenario == "transient" and attempt == 1):
        raise RuntimeError(f"Controlled {scenario} failure on attempt {attempt}")


def summarize_batch(root: Path, scenario: str, day: str) -> dict:
    path = input_path(root, scenario, day)
    keys = set()
    records = []
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != HEADER:
            raise ValueError("Unexpected batch schema")
        for row in reader:
            try:
                user, movie = int(row["userId"]), int(row["movieId"])
                rating = Decimal(row["rating"])
                stamp = datetime.fromisoformat(row["rated_at"])
            except (TypeError, ValueError, InvalidOperation) as error:
                raise ValueError("Invalid rating row") from error
            key = user, movie
            if key in keys:
                raise ValueError("Duplicate user/movie key inside the interval")
            if (None in row or min(key) < 1 or not rating.is_finite()
                    or not Decimal("0.5") <= rating <= 5 or (rating * 2) % 1
                    or stamp.tzinfo is None or stamp.astimezone(timezone.utc).date() != date.fromisoformat(day)):
                raise ValueError("Invalid record or timestamp outside batch interval")
            keys.add(key)
            records.append((user, movie, int(rating * 2), stamp.astimezone(timezone.utc).isoformat()))
    if not records:
        raise ValueError("Empty batch")
    fingerprint = hashlib.sha256(json.dumps(sorted(records)).encode()).hexdigest()
    count = len(records)
    total = sum(record[2] for record in records) / 2
    return {"batch_date": day, "count": count, "sum": total, "average": total / count,
            "logical_sha256": fingerprint}


def publish_batch(root: Path, summary: dict) -> dict:
    path = artifact(root, "outputs", summary["batch_date"])
    created = publish_once(path, (json.dumps(summary, sort_keys=True, indent=2) + "\n").encode())
    return {"batch_date": summary["batch_date"], "created": created, "count": summary["count"]}
