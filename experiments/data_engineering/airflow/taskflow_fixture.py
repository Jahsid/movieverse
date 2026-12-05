"""Standard-library transformations for the synthetic TaskFlow ratings lab."""

import csv
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

FIELDS = ("userId", "movieId", "rating")
FIXTURE = ((1, 10, 4.5), (1, 20, 2.5), (2, 10, 5.0))


def artifact_path(root: Path, name: str) -> Path:
    """Allow only the lab's two fixed artifacts inside its scratch output folder."""
    if name not in {"ratings.csv", "report.json"}:
        raise ValueError("Unknown lab artifact")
    root = root.resolve(strict=True)
    if root.parent != Path("/tmp") or not root.name.startswith("movieverse-taskflow-"):
        raise ValueError("Expected a dedicated /tmp/movieverse-taskflow-* scratch root")
    output = root / "output"
    if output.is_symlink() or not output.is_dir():
        raise ValueError("Expected a real output directory inside the scratch root")
    path = output / name
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Expected a regular lab artifact")
    return path


def atomic_write(path: Path, write) -> None:
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            write(handle)
            handle.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def extract_ratings(root: Path) -> Path:
    path = artifact_path(root, "ratings.csv")
    atomic_write(path, lambda handle: csv.writer(handle).writerows((FIELDS, *FIXTURE)))
    return path


def read_ratings(root: Path, source: str) -> list[tuple[int, int, float]]:
    path = artifact_path(root, "ratings.csv")
    if Path(source) != path:
        raise ValueError("Unexpected ratings source")
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != FIELDS:
            raise ValueError("Unexpected ratings schema")
        ratings = []
        for line, row in enumerate(reader, start=2):
            if None in row or any(not row[field] or not row[field].strip() for field in FIELDS):
                raise ValueError(f"Missing or extra fields at line {line}")
            try:
                user_id, movie_id = int(row["userId"]), int(row["movieId"])
                rating = float(row["rating"])
            except ValueError as error:
                raise ValueError(f"Invalid rating record at line {line}") from error
            if min(user_id, movie_id) < 1 or not 0.5 <= rating <= 5.0 or rating * 2 % 1:
                raise ValueError(f"Invalid rating record at line {line}")
            ratings.append((user_id, movie_id, rating))
    if not ratings:
        raise ValueError("Ratings fixture is empty")
    return ratings


def summarize(ratings: list[tuple[int, int, float]]) -> dict[str, int | float]:
    total = sum(rating for _, _, rating in ratings)
    return {"count": len(ratings), "sum": total, "average": total / len(ratings)}


def check_quality(ratings: list[tuple[int, int, float]]) -> dict[str, int]:
    missing = sum(value is None for row in ratings for value in row)
    duplicates = len(ratings) - len({(user, movie) for user, movie, _ in ratings})
    if missing or duplicates:
        raise ValueError(f"Missing values: {missing}; duplicate keys: {duplicates}")
    return {"missing_values": missing, "duplicate_keys": duplicates}


def write_report(root: Path, label: str, stats: dict, quality: dict) -> Path:
    path = artifact_path(root, "report.json")
    report = {"label": label, "ratings": stats, "quality": quality}
    atomic_write(path, lambda handle: handle.write(json.dumps(report, sort_keys=True, indent=2) + "\n"))
    return path


def run_fixture(root: Path, label: str = "synthetic") -> Path:
    source = extract_ratings(root)
    ratings = read_ratings(root, str(source))
    return write_report(root, label, summarize(ratings), check_quality(ratings))
