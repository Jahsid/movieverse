"""Offline storage, timing and reference helpers for the Parquet experiment."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
import os
from pathlib import Path
from statistics import median
import re

from movielens import MOVIE_HEADER, RATING_HEADER, source_rows

CODECS = {"uncompressed": "UNCOMPRESSED", "snappy": "SNAPPY", "zstd": "ZSTD"}
FORMATS = ("csv", *CODECS)
WORKLOADS = ("rating_total", "movie_id_projection", "high_ratings", "per_user",
             "utc_2017", "movie_join")
START_2017 = int(datetime(2017, 1, 1, tzinfo=timezone.utc).timestamp())
END_2017 = int(datetime(2018, 1, 1, tzinfo=timezone.utc).timestamp())


def output_path(root, name):
    if (root.parent != Path("/tmp") or not root.name.startswith("movieverse-spark-")
            or root.resolve(strict=True) != root or not root.is_dir()
            or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077):
        raise ValueError("Expected an isolated Spark runtime root")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        raise ValueError("Invalid Parquet dataset name")
    path = root / name
    if path.is_symlink() or path.exists():
        raise ValueError("Parquet output must be a fresh path")
    return path


def storage(directory, csv_bytes):
    if csv_bytes <= 0:
        raise ValueError("CSV byte size must be positive")
    files = sorted(path for path in directory.rglob("*") if path.is_file())
    if any(path.is_symlink() for path in files):
        raise ValueError("Unexpected symlink in Parquet output")
    payloads = [path.stat().st_size for path in files if path.name.endswith(".parquet")]
    total = sum(path.stat().st_size for path in files)
    data = sum(payloads)
    if not data:
        raise ValueError("No Parquet data files")
    return {"data_files": len(payloads), "file_bytes": sorted(payloads),
            "data_bytes": data, "directory_file_bytes": total, "metadata_file_bytes": total - data,
            "average_file_bytes": data / len(payloads), "csv_to_parquet_ratio": csv_bytes / data,
            "percent_reduction": 100 * (1 - data / csv_bytes)}


def timing_summary(observations):
    repeated = [row["seconds"] for row in observations if row["repetition"] > 0]
    first = [row["seconds"] for row in observations if row["repetition"] == 0]
    if len(first) != 1 or not repeated or any(value < 0 for value in first + repeated):
        raise ValueError("Timing summary needs one first observation and measured repetitions")
    return {"first_seconds": first[0], "repetitions": len(repeated), "median_seconds": median(repeated),
            "min_seconds": min(repeated), "max_seconds": max(repeated)}


def orders(workload_index, repetitions):
    """Rotate and reverse format order across the four rounds."""
    for repetition in range(repetitions + 1):
        offset = workload_index % len(FORMATS)
        order = FORMATS[offset:] + FORMATS[:offset]
        design = ((0, 1, 2, 3), (1, 0, 3, 2), (2, 3, 0, 1), (3, 2, 1, 0))
        yield repetition, tuple(order[index] for index in design[repetition % len(design)])


def year_directories(path):
    years = set()
    for directory in path.iterdir():
        if directory.is_symlink():
            raise ValueError("Unexpected symlink in partition layout")
        if directory.is_dir():
            match = re.fullmatch(r"rating_year=([0-9]{4})", directory.name)
            if match is None:
                raise ValueError(f"Unexpected year directory: {directory.name}")
            if not any(entry.name.endswith(".parquet") and entry.is_file() for entry in directory.iterdir()):
                raise ValueError("Empty year partition")
            years.add(int(match[1]))
    return years


def reference(raw):
    titles = {int(movie): len(title) for _, (movie, title, _) in source_rows(raw / "movies.csv", MOVIE_HEADER)}
    users, years = defaultdict(Counter), defaultdict(Counter)
    movie_ids = set()
    n = half = id_sum = high_n = high_half = range_n = range_half = title_sum = 0
    minimum, maximum = 10, 0
    for _, (user, movie, rating, epoch) in source_rows(raw / "ratings.csv", RATING_HEADER):
        user, movie, rating, epoch = int(user), int(movie), int(float(rating) * 2), int(epoch)
        n += 1
        half += rating
        title_sum += titles[movie]
        id_sum += movie
        movie_ids.add(movie)
        users[user][rating] += 1
        years[datetime.fromtimestamp(epoch, timezone.utc).year][rating] += 1
        minimum, maximum = min(minimum, rating), max(maximum, rating)
        if rating >= 8:
            high_n += 1
            high_half += rating
        if START_2017 <= epoch < END_2017:
            range_n += 1
            range_half += rating
    def grouped(groups):
        return [(key, sum(counts.values()), sum(rating * count for rating, count in counts.items()))
                for key, counts in sorted(groups.items())]
    return {
        "rating_total": [(n, half, minimum, maximum)],
        "movie_id_projection": [(n, id_sum, min(movie_ids), max(movie_ids))],
        "high_ratings": [(high_n, high_half)], "per_user": grouped(users),
        "utc_2017": [(range_n, range_half)],
        "movie_join": [(n, half, len(movie_ids), title_sum)],
    }, grouped(years)
