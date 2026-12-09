"""Frozen offline ranking baseline. This module does not import the application."""
import argparse
import csv
import hashlib
import json
import math
import platform
import random
import resource
import sys
from contextlib import redirect_stdout
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = Path(__file__).with_name("protocol.json")


@dataclass(frozen=True, slots=True)
class Rating:
    user: int
    movie: int
    stars: float
    timestamp: int


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def verified_path(root, specification):
    relative_path, expected = specification
    path = root / relative_path
    with path.open("rb") as source:
        actual = hashlib.file_digest(source, "sha256").hexdigest()
    if actual != expected:
        raise ValueError(f"Source fingerprint mismatch: {relative_path}")
    return path


def csv_rows(path, columns):
    with path.open(newline="", encoding="utf-8") as file:
        reader = csv.reader(file, strict=True)
        if next(reader, None) != columns:
            raise ValueError(f"Unexpected header: {path.name}")
        for row in reader:
            if len(row) != len(columns):
                raise ValueError(f"Wrong field count: {path.name} line {reader.line_num}")
            yield row


def load_sources(root, config):
    movies = set()
    movie_path = verified_path(root, config["files"]["movies"])
    for movie, title, genres in csv_rows(movie_path, ["movieId", "title", "genres"]):
        movie = int(movie)
        if movie <= 0 or movie in movies or not title.strip() or not genres.strip():
            raise ValueError("Invalid or duplicate movie")
        movies.add(movie)

    ratings = []
    keys = set()
    rating_path = verified_path(root, config["files"]["ratings"])
    for user, movie, stars, timestamp in csv_rows(
        rating_path, ["userId", "movieId", "rating", "timestamp"]
    ):
        row = Rating(int(user), int(movie), float(stars), int(timestamp))
        key = (row.user, row.movie)
        if (row.user <= 0 or row.movie not in movies or key in keys
                or row.stars not in {0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5}
                or row.timestamp < 0):
            raise ValueError("Invalid rating, missing movie or duplicate rating key")
        keys.add(key)
        ratings.append(row)
    return movies, ratings


def temporal_split(rows, train_percent, validation_end_percent):
    if not 0 < train_percent < validation_end_percent < 100 or not rows:
        raise ValueError("Invalid temporal split configuration")
    ordered = sorted(rows, key=lambda row: (row.timestamp, row.user, row.movie))
    cutoffs = [ordered[len(ordered) * percent // 100].timestamp
               for percent in (train_percent, validation_end_percent)]
    first, second = cutoffs
    partitions = ([], [], [])
    for row in ordered:
        index = 0 if row.timestamp < first else 1 if row.timestamp < second else 2
        partitions[index].append(row)
    if not all(partitions):
        raise ValueError("Timestamp ties leave an empty split")
    return cutoffs, partitions


def ratings_digest(rows):
    return digest([(row.user, row.movie, row.stars, row.timestamp) for row in rows])


def ranking_metrics(ranking, relevant, k):
    if k < 1 or not relevant or len(set(ranking)) != len(ranking):
        raise ValueError("Metrics require positive K, relevance and unique recommendations")
    hits = [index for index, movie in enumerate(ranking[:k], 1) if movie in relevant]
    ideal = min(k, len(relevant))
    return {
        "precision": len(hits) / k,
        "recall": len(hits) / len(relevant),
        "hit_rate": float(bool(hits)),
        "ndcg": sum(1 / math.log2(rank + 1) for rank in hits)
        / sum(1 / math.log2(rank + 1) for rank in range(1, ideal + 1)),
        "map": sum(count / rank for count, rank in enumerate(hits, 1)) / ideal,
        "mrr": 1 / hits[0] if hits else 0.0,
    }


def grouped_history(rows):
    history = defaultdict(dict)
    for row in rows:
        history[row.user][row.movie] = row.stars
    return history


class Baselines:
    def __init__(self, training, config):
        import pandas as pd
        from sklearn.preprocessing import normalize

        from app.recommender.model import MovieRecommender

        self.config = config
        self.history = grouped_history(training)
        counts = Counter(row.movie for row in training)
        self.catalog = sorted(counts)
        self.popularity = sorted(counts, key=lambda movie: (-counts[movie], movie))
        self.knn = MovieRecommender()
        self.knn.train(pd.DataFrame(
            ((row.user, row.movie, row.stars) for row in training),
            columns=["user_id", "movie_id", "rating"],
        ))
        self.normalized = normalize(self.knn.movie_matrix)

    def rankings(self, user):
        history = self.history[user]
        candidates = [movie for movie in self.catalog if movie not in history]
        k = max(self.config["k"])
        generator = random.Random(f"{self.config['random_seed']}:{user}")
        seeds = sorted((movie for movie in history
                        if history[movie] >= self.config["relevant_rating"]),
                       key=lambda movie: (-history[movie], movie))[:self.config["knn_seeds"]]
        neighbor_ranking = []
        if seeds:
            import numpy as np

            positions = [self.knn.movie_mapper[movie] for movie in seeds]
            weights = np.array([history[movie] for movie in seeds])
            profile = self.normalized[positions].T @ (weights / weights.sum())
            scores = (self.normalized @ profile).round(12)
            neighbor_ranking = sorted(
                candidates, key=lambda movie: (-scores[self.knn.movie_mapper[movie]], movie)
            )[:k]
        return {
            "popular": [movie for movie in self.popularity if movie not in history][:k],
            "random": generator.sample(candidates, min(k, len(candidates))),
            "knn": neighbor_ranking,
        }


def evaluate(baselines, held_out, config):
    history = grouped_history(held_out)
    catalog = set(baselines.catalog)
    exclusions = Counter()
    totals = defaultdict(Counter)
    coverage = defaultdict(set)
    ranking_fingerprints = []
    unreachable = Counter()
    eligible = 0
    for user, future in sorted(history.items()):
        seen = baselines.history.get(user, {})
        liked = {movie for movie, stars in future.items() if stars >= config["relevant_rating"]}
        unreachable["cold_items"] += len(liked - catalog)
        unreachable["seen_items"] += len(liked & seen.keys())
        relevant = (liked & catalog) - seen.keys()
        if not seen:
            exclusions["cold_user"] += 1
        elif len(seen) < config["minimum_history"]:
            exclusions["short_history"] += 1
        elif not relevant:
            exclusions["no_reachable_relevance"] += 1
        else:
            eligible += 1
            rankings = baselines.rankings(user)
            ranking_fingerprints.append((user, rankings))
            for model, ranking in rankings.items():
                for k in config["k"]:
                    totals[model, k].update(ranking_metrics(ranking, relevant, k))
                    coverage[model, k].update(ranking[:k])
    scores = {model: {} for model in ("popular", "random", "knn")}
    for model in scores:
        for k in config["k"]:
            scores[model][str(k)] = {
                **{name: totals[model, k][name] / eligible if eligible else None
                   for name in ("precision", "recall", "hit_rate", "ndcg", "map", "mrr")},
                "catalog_coverage": len(coverage[model, k]) / len(catalog),
            }
    return {
        "held_out_users": len(history), "evaluated_users": eligible,
        "user_coverage": eligible / len(history) if history else None,
        "exclusions": dict(exclusions), "unreachable_relevant_interactions": dict(unreachable),
        "ranking_sha256": digest(ranking_fingerprints), "models": scores,
    }


def utc(timestamp):
    return datetime.fromtimestamp(timestamp, UTC).isoformat()


def run(config):
    started = perf_counter()
    movies, ratings = load_sources(ROOT, config)
    cutoffs, (train, validation, test) = temporal_split(
        ratings, config["train_percent"], config["validation_end_percent"]
    )
    if [utc(cutoff) for cutoff in cutoffs] != config["expected_cutoffs_utc"]:
        raise ValueError("Derived split boundaries differ from the frozen protocol")
    users = Counter(row.user for row in ratings)
    items = Counter(row.movie for row in ratings)
    report = {
        "protocol": config,
        "source": {
            "movies": len(movies), "ratings": len(ratings), "users": len(users),
            "rated_movies": len(items), "unrated_movies": len(movies - items.keys()),
            "duplicates": 0, "missing_movie_references": 0,
            "rating_sum": sum(row.stars for row in ratings),
            "rating_distribution": dict(sorted(Counter(str(row.stars) for row in ratings).items())),
            "user_interactions_min_max": [min(users.values()), max(users.values())],
            "rated_movie_interactions_min_max": [min(items.values()), max(items.values())],
            "nonzero_fraction_of_catalog_matrix": len(ratings) / (len(users) * len(movies)),
            "utc_min_max": [utc(train[0].timestamp), utc(test[-1].timestamp)],
            "logical_sha256": ratings_digest(train + validation + test),
        },
        "cutoffs_utc": [utc(cutoff) for cutoff in cutoffs],
        "splits": {
            name: {"rows": len(part), "sha256": ratings_digest(part),
                   "utc_min_max": [utc(part[0].timestamp), utc(part[-1].timestamp)]}
            for name, part in zip(("train", "validation", "test"), (train, validation, test))
        },
    }
    timings = {"load_split_audit": perf_counter() - started}
    started = perf_counter()
    with redirect_stdout(sys.stderr):
        baseline = Baselines(train, config)
    timings["train"] = perf_counter() - started
    report["training_catalog_size"] = len(baseline.catalog)
    for name, rows in (("validation", validation), ("test", test)):
        started = perf_counter()
        report[name] = evaluate(baseline, rows, config)
        timings[name] = perf_counter() - started
    return {
        "results": report,
        "results_sha256": digest(report),
        "runtime": {
            "python": platform.python_version(),
            "packages": {name: version(name) for name in ("pandas", "numpy", "scipy", "scikit-learn")},
            "seconds": timings,
            "linux_process_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", required=True,
                        help="explicitly opt into the full MovieLens run")
    parser.parse_args()
    print(json.dumps(run(json.loads(PROTOCOL.read_text())), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
