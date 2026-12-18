import hashlib
import math
from types import SimpleNamespace

import pytest

from experiments.ml_engineering.baseline import (
    Baselines, Rating, digest, evaluate, grouped_history, ranking_metrics,
    ratings_digest, temporal_split, verified_path,
)


def test_verified_source(tmp_path):
    source = tmp_path / "source.csv"
    source.write_bytes(b"source")
    spec = [source.name, hashlib.sha256(b"source").hexdigest()]
    assert verified_path(tmp_path, spec) == source
    source.write_bytes(b"modified")
    with pytest.raises(ValueError, match="fingerprint"):
        verified_path(tmp_path, spec)


def test_temporal_ties_and_disjointness():
    rows = [Rating(1, item, 4, timestamp)
            for item, timestamp in enumerate([1, 1, 2, 2, 3, 4], 1)]
    cutoffs, (train, validation, test) = temporal_split(rows[::-1], 50, 75)
    assert cutoffs == [2, 3]
    assert train + validation + test == rows
    assert len(set(train + validation + test)) == len(rows)
    assert max(row.timestamp for row in train) < min(row.timestamp for row in validation)
    assert max(row.timestamp for row in validation) < min(row.timestamp for row in test)
    assert ratings_digest(train) == ratings_digest(temporal_split(rows, 50, 75)[1][0])


def test_empty_split_from_ties_is_rejected():
    with pytest.raises(ValueError, match="empty split"):
        temporal_split([Rating(1, 1, 4, 1)] * 8, 70, 80)


def test_metrics_worked_example():
    result = ranking_metrics([9, 2, 3], {2, 3, 4}, 4)
    assert result == pytest.approx({
        "precision": 0.5, "recall": 2 / 3, "hit_rate": 1, "mrr": 0.5,
        "map": (1 / 2 + 2 / 3) / 3,
        "ndcg": (1 / math.log2(3) + 0.5) / (1 + 1 / math.log2(3) + 0.5),
    })


def test_ranking_metrics_ignore_relevant_items_below_k():
    assert ranking_metrics([9, 2, 3], {2, 3}, 2) == pytest.approx({
        "precision": .5, "recall": .5, "hit_rate": 1, "mrr": .5, "map": .25,
        "ndcg": 1 / (math.log2(3) + 1),
    })


@pytest.mark.parametrize("ranking,relevant,k", [([2, 2], {2}, 2), ([], set(), 2),
                                                ([2], {2}, 0)])
def test_invalid_metrics(ranking, relevant, k):
    with pytest.raises(ValueError):
        ranking_metrics(ranking, relevant, k)


def test_empty_list_keeps_eligible_user():
    assert set(ranking_metrics([], {2}, 5).values()) == {0}


def test_coverage_and_unreachable():
    training = [Rating(1, 1, 4, 1), Rating(1, 2, 3, 1), Rating(2, 1, 3, 1)]
    future = [Rating(1, 3, 4, 2), Rating(1, 9, 5, 2), Rating(2, 3, 5, 2),
              Rating(3, 3, 5, 2), Rating(1, 4, 3, 2), Rating(4, 1, 4, 2)]
    baseline = SimpleNamespace(catalog=[1, 2, 3, 4], history=grouped_history(training),
                               rankings=lambda user: {"popular": [3], "random": [4], "knn": []})
    config = {"relevant_rating": 4, "minimum_history": 2, "k": [1]}
    report = evaluate(baseline, future, config)
    assert report["exclusions"] == {"cold_user": 2, "short_history": 1}
    assert report["unreachable_relevant_interactions"]["cold_items"] == 1
    assert report["user_coverage"] == 1 / 4
    assert report["models"]["popular"]["1"]["catalog_coverage"] == 1 / 4
    assert report["models"]["knn"]["1"]["recall"] == 0
    assert digest(report) == digest(evaluate(baseline, future[::-1], config))
    empty = evaluate(baseline, [], config)
    assert empty["models"]["knn"]["1"]["recall"] is None
    assert empty["user_coverage"] is None


def test_training_only_models_and_ties():
    training = [Rating(1, 1, 5, 1), Rating(2, 1, 4, 1), Rating(2, 2, 4, 1),
                Rating(2, 3, 4, 1), Rating(3, 4, 4, 1)]
    config = {"relevant_rating": 4, "knn_seeds": 5, "random_seed": 7,
              "minimum_history": 1, "k": [3]}
    baseline = Baselines(training, config)
    original = baseline.rankings(1)
    assert original["popular"] == [2, 3, 4]
    assert original["knn"] == [2, 3, 4]
    assert {movie for ranking in original.values() for movie in ranking} == {2, 3, 4}
    evaluate(baseline, [Rating(1, 999, 5, 2), Rating(1, 4, 5, 2)], config)
    assert baseline.rankings(1) == original
    assert Baselines(training[::-1], config).rankings(1) == original


def test_warm_user_without_reachable_relevance_is_not_ranked():
    def unexpected_ranking(user):
        pytest.fail(f"User {user} has no reachable relevant item")

    baseline = SimpleNamespace(catalog=[10, 20], history={1: {10: 4}},
                               rankings=unexpected_ranking)
    held_out = [Rating(1, 10, 5, 2), Rating(1, 99, 5, 2), Rating(1, 20, 3, 2)]
    report = evaluate(baseline, held_out, {"relevant_rating": 4, "minimum_history": 1, "k": [1]})
    assert report["held_out_users"] == 1
    assert report["evaluated_users"] == report["user_coverage"] == 0
    assert report["exclusions"] == {"no_reachable_relevance": 1}
    assert report["unreachable_relevant_interactions"] == {"seen_items": 1, "cold_items": 1}
    assert report["ranking_sha256"] == digest([])
    for cutoffs in report["models"].values():
        assert cutoffs["1"] == {
            "precision": None, "recall": None, "hit_rate": None, "ndcg": None,
            "map": None, "mrr": None, "catalog_coverage": 0,
        }


@pytest.mark.parametrize("record", [
    "0,1,4,1\n", "1,2,4,1\n", "1,1,4.25,1\n", "1,1,nan,1\n",
    "1,1,4,-1\n", "1,1,4,1\n1,1,2,2\n", "1,1,4\n",
])
def test_invalid_csv_rating(tmp_path, record):
    from experiments.ml_engineering.baseline import load_sources

    paths = {"movies": "movieId,title,genres\n1,Example,Drama\n",
             "ratings": "userId,movieId,rating,timestamp\n" + record}
    config = {"files": {}}
    for name, contents in paths.items():
        path = tmp_path / f"{name}.csv"
        path.write_bytes(contents.encode())
        config["files"][name] = [path.name, hashlib.sha256(path.read_bytes()).hexdigest()]
    with pytest.raises(ValueError):
        load_sources(tmp_path, config)
