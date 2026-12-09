"""Stage 3B dataset validation and strictly post-training feature snapshots."""
import argparse
import csv
import hashlib
import json
import platform
import re
import resource
import statistics
import tempfile
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from time import perf_counter

from .baseline import (
    PROTOCOL, ROOT, Rating, csv_rows, digest, ratings_digest, temporal_split, utc,
    verified_path,
)

STAGE3A = ROOT / "docs/benchmark_results/stage3a_baseline.json"
VERSION = 1
UNCLASSIFIED = "(no genres listed)"
HALF_STARS = frozenset(Decimal(n) / 2 for n in range(1, 11))
DATASET_SCHEMA = {
    "movies": {
        "columns": {"movieId": "positive int64", "title": "nonblank string",
                    "genres": "pipe-delimited string or blank"},
        "nullable": ["genres"], "key": ["movieId"],
    },
    "ratings": {
        "columns": {"userId": "positive int64", "movieId": "positive int64",
                    "rating": "decimal half stars [0.5, 5.0]",
                    "timestamp": "nonnegative UTC epoch seconds representable as datetime"},
        "nullable": [], "key": ["userId", "movieId"],
        "foreign_key": {"movieId": "movies.movieId"},
    },
}
CONFIG = {"relevant_rating": 4, "variance_ddof": 0, "minimum_history": 5,
          "fitting_scope": "train only, timestamps strictly earlier than cutoff",
          "metadata": "retrospective catalog; historical availability unverified"}


def _integer(value, minimum):
    if not re.fullmatch("[0-9]+", value):
        raise ValueError("expected unsigned decimal integer")
    number = int(value)
    if not minimum <= number <= 2**63 - 1:
        raise ValueError("integer outside allowed range")
    return number


def read_sources(movie_path, rating_path):
    movies = {}
    ratings = []
    for name, path in (("movies", movie_path), ("ratings", rating_path)):
        keys = set()
        rows = csv_rows(path, list(DATASET_SCHEMA[name]["columns"]))
        try:
            for index, row in enumerate(rows, 1):
                try:
                    if name == "movies":
                        movie, title, genres = row
                        key = _integer(movie, 1)
                        if not title.strip():
                            raise ValueError("missing title")
                        movies[key] = (title, genres)
                    else:
                        user, movie, rating, stamp = row
                        key = (_integer(user, 1), _integer(movie, 1))
                        seconds = _integer(stamp, 0)
                        utc(seconds)
                        stars = Decimal(rating)
                        if not stars.is_finite() or stars not in HALF_STARS:
                            raise ValueError("rating outside half-star domain")
                        if key[1] not in movies:
                            raise ValueError("unknown movie")
                        ratings.append(Rating(*key, float(stars), seconds))
                    if key in keys:
                        raise ValueError("duplicate entity key")
                    keys.add(key)
                except (ValueError, InvalidOperation, OverflowError, OSError) as error:
                    raise ValueError(f"{name} record {index}: {error}") from error
        except (csv.Error, UnicodeError) as error:
            raise ValueError(f"{name}: invalid UTF-8 CSV: {error}") from error
    return movies, ratings


# Each tuple defines JSON type, source, formula and nullability.
COMMON = {
    "interaction_count": ("int", "rating rows", "count", False),
    "mean_rating": ("float", "rating", "mean", True),
    "positive_count": ("int", "rating", "count of stars >= 4", False),
    "positive_proportion": ("float", "rating", "positive_count / interaction_count", True),
    "first_observed_utc": ("str", "timestamp", "UTC minimum", True),
    "last_observed_utc": ("str", "timestamp", "UTC maximum", True),
}
FEATURE_SCHEMA = {
    "users": {
        "user_id": ("int", "userId", "entity key", False),
        **COMMON,
        "rating_stddev": ("float", "rating", "population standard deviation", False),
        "minimum_rating": ("float", "rating", "minimum", False),
        "maximum_rating": ("float", "rating", "maximum", False),
        "recency_seconds": ("int", "timestamp", "cutoff minus latest epoch", False),
        "sufficient_history": ("bool", "rating rows", "interaction_count >= 5", False),
    },
    "movies": {
        "movie_id": ("int", "movieId", "entity key", False),
        **COMMON,
        "rating_variance": ("float", "rating", "population variance", True),
        "training_observed": ("bool", "rating rows", "interaction_count > 0", False),
    },
    "metadata": {
        "movie_id": ("int", "movieId", "entity key", False),
        "genre_indicators": ("list", "genres", "sorted unique active labels (implicit zeros)", False),
        "unclassified_genre": ("bool", "genres", "no classified genre labels", False),
        "release_year": ("int", "title", "trailing four-digit parenthesized year", True),
        "missing_release_year": ("bool", "title", "no parsed release year", False),
    },
}


def _stats(rows):
    values = [row.stars for row in rows]
    positive = sum(v >= CONFIG["relevant_rating"] for v in values)
    return {
        "interaction_count": len(values),
        "mean_rating": float(statistics.mean(values)) if values else None,
        "positive_count": positive,
        "positive_proportion": positive / len(values) if values else None,
        "first_observed_utc": utc(min(row.timestamp for row in rows)) if values else None,
        "last_observed_utc": utc(max(row.timestamp for row in rows)) if values else None,
    }


def metadata_features(movie_id, title, genres):
    labels = sorted({token.strip() for token in genres.split("|")
                     if token.strip() and token.strip().casefold() != UNCLASSIFIED})
    match = re.search(r"\(([0-9]{4})\)\s*$", title)
    year = int(match[1]) if match else None
    return {"movie_id": movie_id, "genre_indicators": labels or [UNCLASSIFIED],
            "unclassified_genre": not labels, "release_year": year,
            "missing_release_year": year is None}


def fit_snapshot(training, movies, cutoff):
    by_user = defaultdict(list)
    by_movie = defaultdict(list)
    keys = set()
    for row in training:
        if row.timestamp >= cutoff:
            raise ValueError("interaction at or after feature cutoff")
        key = (row.user, row.movie)
        if key in keys or row.movie not in movies:
            raise ValueError("duplicate interaction or unknown movie in fitting scope")
        keys.add(key)
        by_user[row.user].append(row)
        by_movie[row.movie].append(row)
    users = []
    for user, rows in sorted(by_user.items()):
        ratings = [row.stars for row in rows]
        users.append({"user_id": user, **_stats(rows),
                      "rating_stddev": statistics.pstdev(ratings),
                      "minimum_rating": float(min(ratings)), "maximum_rating": float(max(ratings)),
                      "recency_seconds": cutoff - max(row.timestamp for row in rows),
                      "sufficient_history": len(rows) >= CONFIG["minimum_history"]})
    movie_rows = []
    for movie in sorted(movies):
        rows = by_movie.get(movie, [])
        movie_rows.append({"movie_id": movie, **_stats(rows), "training_observed": bool(rows),
                           "rating_variance": float(statistics.pvariance(
                               row.stars for row in rows)) if rows else None})
    return {"users": users, "movies": movie_rows,
            "metadata": [metadata_features(movie, *movies[movie]) for movie in sorted(movies)]}


def require_snapshot_use(reference_epoch, prediction_epoch, *, purpose):
    """Permit post-snapshot scoring only. Interaction training needs another contract."""
    if purpose != "post_cutoff_scoring" or prediction_epoch < reference_epoch:
        raise ValueError("snapshot is unavailable for training targets or pre-cutoff inference")


def validate_features(tables):
    summaries = {}
    type_names = {"int": int, "str": str, "bool": bool, "float": float, "list": list}
    if tables.keys() != FEATURE_SCHEMA.keys():
        raise ValueError("wrong feature tables")
    for table, rows in tables.items():
        schema = FEATURE_SCHEMA[table]
        key = "user_id" if table == "users" else "movie_id"
        ids = set()
        nulls = dict.fromkeys(schema, 0)
        for row in rows:
            if row.keys() != schema.keys():
                raise ValueError(f"{table}: wrong feature fields")
            for field, (kind, _, _, nullable) in schema.items():
                value = row[field]
                if value is None and nullable:
                    nulls[field] += 1
                elif type(value) is not type_names[kind]:
                    raise ValueError(f"{table}.{field}: invalid type or null")
            if row[key] <= 0 or row[key] in ids:
                raise ValueError(f"{table}: invalid or duplicate entity key")
            ids.add(row[key])
        summaries[table] = {"rows": len(rows), "unique_keys": len(ids), "missing": nulls,
                            "logical_sha256": digest(sorted(rows, key=lambda row: row[key]))}
    return summaries


def _cohort(rows, training, config):
    history = defaultdict(set)
    for row in training:
        history[row.user].add(row.movie)
    catalog = {row.movie for row in training}
    future = defaultdict(set)
    for row in rows:
        positives = future[row.user]
        if row.stars >= config["relevant_rating"]:
            positives.add(row.movie)
    reasons = Counter()
    eligible = 0
    for user, positives in future.items():
        seen = history[user]
        if not seen:
            reasons["cold_user"] += 1
        elif len(seen) < config["minimum_history"]:
            reasons["short_history"] += 1
        elif not (positives & catalog) - seen:
            reasons["no_reachable_relevance"] += 1
        else:
            eligible += 1
    return {"held_out_users": len(future), "evaluated_users": eligible,
            "exclusions": dict(reasons)}


def materialize(output: Path):
    start = perf_counter()
    protocol = json.loads(PROTOCOL.read_text())
    baseline = json.loads(STAGE3A.read_text())["results"]
    if protocol != baseline["protocol"]:
        raise ValueError("Stage 3A protocol differs from recorded evidence")
    sources = {name: verified_path(ROOT, spec) for name, spec in protocol["files"].items()}
    movies, ratings = read_sources(sources["movies"], sources["ratings"])
    cutoffs, partitions = temporal_split(
        ratings, protocol["train_percent"], protocol["validation_end_percent"]
    )
    train, validation, test = partitions
    splits = {
        name: {"rows": len(rows), "sha256": ratings_digest(rows),
               "utc_min_max": [utc(rows[0].timestamp), utc(rows[-1].timestamp)]}
        for name, rows in zip(("train", "validation", "test"), partitions)
    }
    if splits != baseline["splits"] or [utc(t) for t in cutoffs] != protocol["expected_cutoffs_utc"]:
        raise ValueError("Stage 3A split identity changed")
    cohort = {}
    for name, rows in (("validation", validation), ("test", test)):
        observed = _cohort(rows, train, protocol)
        if any(baseline[name][key] != value for key, value in observed.items()):
            raise ValueError(f"{name} eligibility differs from Stage 3A")
        cohort[name] = observed
    logical_ratings = ratings_digest(train + validation + test)
    if (logical_ratings != baseline["source"]["logical_sha256"]
            or len(movies) != baseline["source"]["movies"]):
        raise ValueError("dataset differs from Stage 3A")
    dataset = {
        "dataset_id": "movielens-latest-small:stage3a-frozen",
        "contract_version": VERSION,
        "sources": {name: {"path": spec[0], "byte_sha256": spec[1]}
                    for name, spec in protocol["files"].items()},
        "schema": DATASET_SCHEMA, "protocol": protocol, "splits": splits,
        "cutoffs_utc": [utc(t) for t in cutoffs],
        "logical_sha256": {"movies": digest(sorted(movies.items())),
                           "ratings": logical_ratings},
        "rows": {"movies": len(movies), "ratings": len(ratings)},
        "rating_sum": sum(row.stars for row in ratings),
        "quality": {"duplicate_movie_keys": 0, "duplicate_rating_keys": 0,
                    "orphan_ratings": 0, "invalid_records": 0,
                    "blank_genre_rows": sum(not genres.strip() for _, genres in movies.values())},
        "cohort": cohort,
    }
    validated = perf_counter()
    tables = fit_snapshot(train, movies, cutoffs[0])
    fitted = perf_counter()
    summaries = validate_features(tables)
    if any(sum(row["interaction_count"] for row in tables[name]) != len(train)
           for name in ("users", "movies")):
        raise ValueError("feature counts do not reconcile with fitting scope")
    rated_movies = {row.movie for row in ratings}
    observed_movies = sum(row["training_observed"] for row in tables["movies"])
    availability = {
        "training_observed_movies": observed_movies,
        "catalog_movies_without_training_ratings": len(movies) - observed_movies,
        "catalog_movies_without_any_ratings": len(movies.keys() - rated_movies),
        "training_users_with_short_history": sum(
            not row["sufficient_history"] for row in tables["users"]
        ),
    }
    checked = perf_counter()
    features = {
        "contract_version": VERSION, "dataset_manifest_sha256": digest(dataset),
        "training_split_sha256": splits["train"]["sha256"], "configuration": CONFIG,
        "reference_epoch": cutoffs[0], "reference_utc": utc(cutoffs[0]), "tables": summaries,
        "schema": {
            table: {field: dict(zip(("type", "source", "formula", "nullable"), detail))
                    for field, detail in fields.items()}
            for table, fields in FEATURE_SCHEMA.items()
        },
        "provenance": {
            "users": "user grain; train-fitted aggregate; scoring at or after reference only",
            "movies": "movie grain; train-fitted aggregate; scoring at or after reference only",
            "metadata": "movie grain; retrospective raw/derived metadata; no verified historical use",
        },
        "genre_vocabulary": sorted({label for row in tables["metadata"]
                                    for label in row["genre_indicators"]}),
    }
    sizes = {}
    for name, rows in tables.items():
        path = output / f"{name}.json"
        path.write_text(json.dumps(rows, sort_keys=True, separators=(",", ":"), allow_nan=False),
                        encoding="utf-8")
        sizes[path.name] = path.stat().st_size
    report = {
        "dataset": dataset, "features": features, "availability_audit": availability, "feature_manifest_sha256": digest(features),
        "implementation": {"python": platform.python_version(), "dependencies": "stdlib",
                           "module_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},
        "runtime": {"seconds": {"source_validation": validated - start,
                                "generation": fitted - validated, "feature_validation": checked - fitted},
                    "artifact_bytes": sizes,
                    "process_rss_high_water_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss},
    }
    (output / "manifests.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                                         encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", required=True)
    parser.parse_args()
    output = Path(tempfile.mkdtemp(prefix="movieverse-3b-", dir="/tmp"))
    materialize(output)
    print(output)


if __name__ == "__main__":
    main()
