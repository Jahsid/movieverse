from copy import deepcopy

import numpy as np
import pytest
from scipy.sparse import csr_matrix
from sklearn.preprocessing import normalize

from app.recommender.model import MovieRecommender
from experiments.ml_engineering import train
from experiments.ml_engineering.baseline import Baselines, Rating, digest


@pytest.fixture
def evidence():
    config = train.read_json(train.CONFIG_PATH)
    protocol = train.read_json(train.PROTOCOL)
    stage3a = train.read_json(train.STAGE3A)["results"]
    stage3b = train.read_json(train.STAGE3B)
    return config, protocol, stage3a, stage3b


@pytest.mark.parametrize("field,value", [
    ("version", 2), ("model", {"similarity": "euclidean"}),
    ("evaluation", {"k": [10]}), ("resources", {"numerical_threads": 4}),
    ("inputs", {"training_split_sha256": "bad"}),
])
def test_invalid_config(evidence, field, value):
    config, protocol, _, _ = evidence
    train.validate_config(config, protocol)
    config[field] = value
    with pytest.raises(ValueError):
        train.validate_config(config, protocol)


def test_dataset_manifest_mismatch(evidence):
    config, protocol, reference, manifest = evidence
    train.verify_dataset(manifest["dataset"], config, protocol, reference)
    manifest["dataset"]["rating_sum"] += 1
    with pytest.raises(ValueError, match="manifest fingerprint"):
        train.verify_dataset(manifest["dataset"], config, protocol, reference)


def test_feature_fingerprint_and_artifact_mismatches(tmp_path, evidence):
    import json

    config, _, _, manifest = evidence
    cutoff = manifest["features"]["reference_epoch"]
    bad = deepcopy(manifest)
    bad["features"]["reference_epoch"] += 1
    with pytest.raises(ValueError, match="fingerprint or provenance"):
        train.verify_features(bad, config["inputs"], cutoff, tmp_path)
    (tmp_path / "manifests.json").write_text(json.dumps(manifest))
    (tmp_path / "metadata.json").write_text("[]")
    with pytest.raises(ValueError, match="artifact fingerprint"):
        train.verify_features(manifest, config["inputs"], cutoff, tmp_path)


def test_reject_changed_training_fingerprint():
    rows = [Rating(1, i, 4.0, i) for i in range(1, 9)]
    protocol = {"train_percent": 50, "validation_end_percent": 75}
    config = {"evaluation": {"cutoffs_utc": [train.utc(5), train.utc(7)]}}
    dataset = {"splits": {"train": {"rows": 4, "sha256": train.ratings_digest(rows[:4])}}}
    rows[0] = Rating(1, 1, 5.0, 1)
    with pytest.raises(ValueError, match="train split mismatch"):
        train.verify_partitions({}, rows, dataset, config, protocol)


@pytest.mark.parametrize("binding", ["dataset_manifest_sha256", "training_split_sha256"],
                         ids=["wrong-dataset", "wrong-training-split"])
def test_rehashed_feature_manifest_must_bind_expected_population(tmp_path, evidence, binding):
    config, _, _, manifest = evidence
    feature = manifest["features"]
    inputs = config["inputs"].copy()
    assert feature[binding] == inputs[binding] != "0" * 64
    feature[binding] = "0" * 64
    inputs["feature_manifest_sha256"] = digest(feature)
    # No artifact files exist. The manifest's lineage must fail before any file read.
    with pytest.raises(ValueError, match="feature manifest fingerprint or provenance"):
        train.verify_features(manifest, inputs, feature["reference_epoch"], tmp_path)


@pytest.mark.parametrize("invalid", [
    [Rating(1, 2, 5, 10)], [Rating(1, 2, 5, 11)],
    [Rating(1, 2, 2, 1), Rating(1, 2, 3, 2)], [Rating(1, 2, 4.1, 1)],
])
def test_sparse_input_rejection(invalid):
    with pytest.raises(ValueError):
        train.sparse_training_matrix(invalid, 10, np, csr_matrix)


def models_for(rows, protocol):
    matrix, users, movies = train.sparse_training_matrix(rows, 10, np, csr_matrix)
    knn = MovieRecommender()
    knn.movie_mapper = {movie: index for index, movie in enumerate(movies)}
    model = train.TrainingBaselines(rows, protocol, movies, knn)
    model.normalized = normalize(matrix)
    return model, train.model_signatures(matrix, users, movies, model), matrix, users, movies


def test_sparse_state_ranking_and_held_out_isolation(evidence):
    _, protocol, _, _ = evidence
    rows = [Rating(10, 2, 5., 1), Rating(20, 2, 3., 2), Rating(20, 3, 4., 3),
            Rating(30, 8, .5, 4)]
    model, state, matrix, users, movies = models_for(rows, protocol)
    assert users == [10, 20, 30] and movies == [2, 3, 8]
    assert matrix.toarray().tolist() == [[5, 3, 0], [0, 4, 0], [0, 0, .5]]
    assert model.rankings(10) == Baselines(rows, protocol).rankings(10)
    repeat, repeat_state, *_ = models_for(rows[::-1], protocol)
    assert repeat_state == state
    assert digest(repeat.rankings(10)) == digest(model.rankings(10))
    for held_out_movie in (3, 999):
        train.evaluate(model, [Rating(10, held_out_movie, 5, 10)], protocol)
        assert model.catalog == [2, 3, 8] and model.counts[2] == 2
        assert train.model_signatures(matrix, users, movies, model) == state


def test_regression_rejects_subrounding_metric_difference():
    baseline = {"validation": {"mrr": .1}, "test": {"ranking_sha256": "abc"}}
    train.verify_regression(deepcopy(baseline), baseline)
    for name, changed in (("validation", {"mrr": .1000000000000001}),
                          ("test", {"ranking_sha256": "xyz"})):
        results = deepcopy(baseline)
        results[name] = changed
        with pytest.raises(ValueError, match=name):
            train.verify_regression(results, baseline)


def test_failure_report_and_disposable_cli_output(tmp_path, monkeypatch, capsys):
    def fail(*args):
        raise ValueError("fixture mismatch")

    original = train.tempfile.mkdtemp

    def scratch(prefix, dir):
        assert prefix == "movieverse-3c-" and dir == "/tmp"
        return original(prefix=prefix, dir=tmp_path)

    monkeypatch.setattr(train, "train", fail)
    monkeypatch.setattr(train.tempfile, "mkdtemp", scratch)
    monkeypatch.setattr(train.sys, "argv", ["train", "--full"])
    assert train.main() == 1
    output = tmp_path / capsys.readouterr().out.strip().split("/")[-1]
    report = train.read_json(output / "training_report.json")
    assert report["status"] == "failure" and report["error"] == "fixture mismatch"
    assert report["runtime"]["total_before_write_seconds"] >= 0
    assert report["run_id"]


def test_repeated_training_reports_validate_on_fixture(tmp_path, monkeypatch, evidence):
    import json
    from time import perf_counter

    config, protocol, _, _ = evidence
    movies = {index: ("Movie", "Drama") for index in range(1, 9)}
    rows = [Rating(1, index, 4.0, index) for index in range(1, 6)]
    rows += [Rating(2, 6, 5.0, 5), Rating(2, 7, 4.0, 6),
             Rating(1, 6, 5.0, 7), Rating(1, 7, 5.0, 8), Rating(3, 8, 5.0, 9)]
    cutoffs, partitions = train.temporal_split(rows, 70, 80)
    protocol["expected_cutoffs_utc"] = [train.utc(t) for t in cutoffs]
    config["evaluation"]["cutoffs_utc"] = protocol["expected_cutoffs_utc"]
    splits = {name: {"rows": len(part), "sha256": train.ratings_digest(part)}
              for name, part in zip(("train", "validation", "test"), partitions)}
    dataset = {"contract_version": train.VERSION, "protocol": protocol, "splits": splits,
               "logical_sha256": {"movies": digest(sorted(movies.items())),
                                  "ratings": train.ratings_digest(rows)}}
    config["inputs"].update(dataset_manifest_sha256=digest(dataset),
                            training_split_sha256=splits["train"]["sha256"],
                            training_rows=7, training_rating_sum=29)
    feature = {
        "contract_version": train.VERSION, "dataset_manifest_sha256": digest(dataset),
        "training_split_sha256": splits["train"]["sha256"], "reference_epoch": cutoffs[0],
        "tables": {},
    }
    features = tmp_path / "features"
    features.mkdir()
    for name in ("users", "movies", "metadata"):
        (features / f"{name}.json").write_text("[]")
        feature["tables"][name] = {"logical_sha256": digest([])}
    config["inputs"]["feature_manifest_sha256"] = digest(feature)
    manifest = {"dataset": dataset, "features": feature}
    (features / "manifests.json").write_text(json.dumps(manifest))
    model = Baselines(partitions[0], protocol)
    baseline = {"protocol": protocol, "splits": splits,
                "validation": train.evaluate(model, partitions[1], protocol),
                "test": train.evaluate(model, partitions[2], protocol)}
    for name, value in (("CONFIG_PATH", config), ("PROTOCOL", protocol), ("STAGE3B", manifest),
                        ("STAGE3A", {"results": baseline, "results_sha256": digest(baseline)})):
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(value))
        monkeypatch.setattr(train, name, path)
    monkeypatch.setattr(train, "verified_path", lambda *_: tmp_path)
    monkeypatch.setattr(train, "read_sources", lambda *_: (movies, rows))
    monkeypatch.setattr(train, "source_provenance", lambda: {"revision": "fixture"})
    reports = []
    for name in ("one", "two"):
        target = tmp_path / name
        target.mkdir()
        train.run(target, features, perf_counter())
        reports.append(train.read_json(target / "training_report.json"))
    first, second = reports
    assert first["status"] == second["status"] == "success"
    assert first["run_id"] != second["run_id"]
    assert first["identity_sha256"] == second["identity_sha256"] == digest(first["identity"])
    assert first["evaluation"] == second["evaluation"]
    assert first["training"]["nonzero"] == 7 and first["training"]["rating_sum"] == 29
