"""Read-only conversion of the MovieLens small snapshot to rating events."""

import csv
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from itertools import islice
import re

from rating_events import EVENT_TYPE, RATINGS, encode, event_key

DATASET = "movielens-ml-latest-small"
PRODUCED_AT = "2026-12-06T00:00:00Z"
WORKLOADS = (100, 1000, 10000)
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
MAX_SOURCE_EPOCH = int((datetime.fromisoformat(PRODUCED_AT) - EPOCH).total_seconds())


def fields(path, header):
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader, None) != header:
            raise ValueError(f"Unexpected CSV header in {path.name}")
        for row in reader:
            if len(row) != len(header):
                raise ValueError(f"Unexpected CSV field count in {path.name}, line {reader.line_num}")
            yield row


def integer(value, minimum=1):
    if not re.fullmatch(r"[0-9]{1,18}", value) or int(value) < minimum:
        raise ValueError("Invalid source identifier or timestamp")
    return int(value)


def movie_ids(raw):
    result = set()
    for identifier, title, genres in fields(raw / "movies.csv", ["movieId", "title", "genres"]):
        identifier = integer(identifier)
        if identifier in result or not title.strip() or not genres.strip():
            raise ValueError("Invalid or repeated movie")
        result.add(identifier)
    return result


def source_rows(raw, movies):
    for user, movie, rating, epoch in fields(
        raw / "ratings.csv", ["userId", "movieId", "rating", "timestamp"]
    ):
        user, movie, rating, epoch = integer(user), integer(movie), float(rating), integer(epoch, 0)
        if movie not in movies or rating not in RATINGS:
            raise ValueError("Unknown movie reference or invalid rating")
        if epoch > MAX_SOURCE_EPOCH:
            raise ValueError("Source timestamp follows the simulated production time")
        yield user, movie, int(rating * 2), epoch


def canonical(row):
    return (",".join(map(str, row)) + "\n").encode("ascii")


def event(row):
    user, movie, half_stars, epoch = row
    try:
        event_time = (EPOCH + timedelta(seconds=epoch)).isoformat().replace("+00:00", "Z")
    except OverflowError as error:
        raise ValueError("Source timestamp is outside the UTC datetime range") from error
    identity = sha256(DATASET.encode() + b"\0" + canonical(row)).hexdigest()
    return {"event_id": identity, "event_type": EVENT_TYPE, "schema_version": 1,
            "user_id": user, "movie_id": movie, "rating": half_stars / 2,
            "event_time": event_time, "produced_at": PRODUCED_AT}


def logical_payload(value):
    return encode({**value, "rating": float(value["rating"]), "produced_at": PRODUCED_AT})


def scan(raw, sizes=WORKLOADS):
    """Validate the full snapshot and retain only requested workload summaries."""
    movies = movie_ids(raw)
    users, rated, keys = set(), set(), set()
    logical = sha256()
    total = count = 0
    low, high = 11, 0
    selected = {}
    for count, row in enumerate(source_rows(raw, movies), 1):
        user, movie, half_stars, _ = row
        if (user, movie) in keys:
            raise ValueError("Repeated source rating key")
        keys.add((user, movie))
        users.add(user)
        rated.add(movie)
        total += half_stars
        low, high = min(low, half_stars), max(high, half_stars)
        logical.update(canonical(row))
        if count in sizes:
            selected[count] = {"rating_sum": total / 2, "source_fingerprint": logical.hexdigest()}
    if selected.keys() != set(sizes) or not count:
        raise ValueError("Source has fewer rows than the requested workload")
    return {"movies": len(movies), "rated_movies": len(rated), "users": len(users),
            "ratings": count, "valid_ratings": count, "unique_keys": len(keys),
            "rating_sum": total / 2, "min_rating": low / 2, "max_rating": high / 2,
            "source_fingerprint": logical.hexdigest(), "selected": selected}


def workload(raw, size):
    if not 1 <= size <= max(WORKLOADS):
        raise ValueError("Workload exceeds the bounded lab limit")
    movies = movie_ids(raw)
    for row in islice(source_rows(raw, movies), size):
        value = event(row)
        yield row, value["event_id"], event_key(value), encode(value)
