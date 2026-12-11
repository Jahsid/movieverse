"""Opt-in tests for the actual application lifespan and its serving modes."""
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import pytest

import app.main as application
from app.recommender import serving_artifact as serving
from experiments.ml_engineering import item_artifact as legacy
from experiments.ml_engineering.migrate_item_artifact import migrate
from experiments.ml_engineering.test_item_http_parity import (
    CATALOG, ROUTE, ROWS, client_for, database, response,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("DATABASE_URL") != "sqlite://"
    or os.environ.get("MOVIEVERSE_RUN_POSTGRES_INTEGRATION") != "0"
    or not os.environ.get("MOVIEVERSE_INTEGRATION_ROOT"),
    reason="requires the guarded Stage 3G-6 SQLite launcher",
)


@pytest.fixture(scope="module")
def migrated_synthetic():
    with TemporaryDirectory(prefix="movieverse-3g4-", dir="/tmp") as source, \
            TemporaryDirectory(prefix="movieverse-3g6-", dir="/tmp") as destination:
        _, expected, _, _ = legacy.publish(source, ROWS, "synthetic-serving-startup")
        result = migrate(source, expected, destination)
        yield Path(destination), result["manifest_sha256"]


def configure(monkeypatch, root, expected):
    monkeypatch.setenv("MOVIEVERSE_MODEL_MODE", "artifact")
    monkeypatch.setenv("MOVIEVERSE_ARTIFACT_ROOT", str(root))
    monkeypatch.setenv("MOVIEVERSE_ARTIFACT_SHA256", expected)


def observe(monkeypatch, factory, events, options, requests):
    events.clear()
    startup = factory()
    monkeypatch.setattr(application, "SessionLocal", lambda: startup)
    started = perf_counter()
    with client_for(monkeypatch, factory, lifespan=True) as client:
        model = application.app.state.recommender
        assert model is not None and model.is_trained
        startup_seconds = perf_counter() - started
        assert response(client.get("/health")) == (200, {"status": "healthy", "application": "MovieVerse"})
        assert response(client.get("/ready")) == (
            200, {"status": "ready", "database": "available", "recommendation_model": "available"})
        options["probe_fails"] = True
        try:
            assert response(client.get("/ready")) == (
                503, {"status": "not_ready", "database": "unavailable",
                      "recommendation_model": "available"})
        finally:
            options["probe_fails"] = False
        results = [response(client.get(f"{ROUTE}/{movie}", params={"k": k})) for movie, k in requests]
        assert ("close", id(startup)) not in events
    assert events.count(("close", id(startup))) == 1
    assert getattr(application.app.state, "recommender", None) is None
    return results, startup_seconds


def test_real_lifespan_modes_and_explicit_rollback(monkeypatch, migrated_synthetic):
    monkeypatch.delenv("MOVIEVERSE_MODEL_MODE", raising=False)
    requests = [(10, 1), (10, 5), (10, 20), (90, 5), (999, 5)]
    with database(CATALOG, ROWS) as (factory, events, options):
        default, _ = observe(monkeypatch, factory, events, options, requests)
        with monkeypatch.context() as artifact:
            configure(artifact, *migrated_synthetic)
            calls = []
            original = serving.load

            def loaded(*args, **kwargs):
                calls.append(kwargs["population_sha256"])
                return original(*args, **kwargs)

            artifact.setattr(serving, "load", loaded)
            restored, _ = observe(artifact, factory, events, options, requests)
            assert calls == [serving.interaction_fingerprint(ROWS)]
        monkeypatch.setenv("MOVIEVERSE_MODEL_MODE", "fit")
        rolled_back, _ = observe(monkeypatch, factory, events, options, requests)
    assert default == restored == rolled_back
    assert [status for status, _ in default] == [200, 200, 200, 200, 404]


@pytest.mark.parametrize("mode", ["unrecognized", "incomplete", "invalid_digest"])
def test_invalid_configuration_never_opens_session(monkeypatch, migrated_synthetic, mode):
    configure(monkeypatch, *migrated_synthetic)
    if mode == "unrecognized":
        monkeypatch.setenv("MOVIEVERSE_MODEL_MODE", "other")
    elif mode == "incomplete":
        monkeypatch.delenv("MOVIEVERSE_ARTIFACT_ROOT")
    else:
        monkeypatch.setenv("MOVIEVERSE_ARTIFACT_SHA256", "not-a-digest")
    def forbidden():
        pytest.fail("invalid configuration opened a session")
    monkeypatch.setattr(application, "SessionLocal", forbidden)
    with pytest.raises(ValueError), client_for(monkeypatch, forbidden, lifespan=True):
        pytest.fail("invalid configuration completed startup")


@pytest.mark.parametrize("failure", [
    "missing", "untrusted_manifest", "corrupted", "wrong_contract",
    "incompatible_runtime", "population_mismatch", "reconstruction_failure",
])
def test_artifact_failure_is_closed_and_cleans_session(monkeypatch, migrated_synthetic, failure):
    root, expected = migrated_synthetic
    ratings = ROWS
    if failure == "population_mismatch":
        ratings = [(1, 10, 4.5), *ROWS[1:]]
        assert len(ratings) == len(ROWS)
    fallback = []

    def forbidden_fit(*_):
        fallback.append(True)
        pytest.fail("artifact mode fell back to startup fitting")

    monkeypatch.setattr(serving.core.MovieRecommender, "train", forbidden_fit)
    if failure == "reconstruction_failure":
        def fail_reconstruction(*_):
            raise ValueError("injected estimator failure")
        monkeypatch.setattr(serving.core.NearestNeighbors, "fit", fail_reconstruction)

    with TemporaryDirectory(prefix="movieverse-3g6-", dir="/tmp") as private:
        target_root = Path(private) if failure in {
            "missing", "untrusted_manifest", "corrupted", "wrong_contract", "incompatible_runtime"
        } else root
        if failure in {"untrusted_manifest", "corrupted", "wrong_contract", "incompatible_runtime"}:
            import shutil

            original = root / f"artifact-{expected}"
            folder = target_root / original.name
            shutil.copytree(original, folder)
            if failure in {"corrupted", "untrusted_manifest"}:
                file = folder / ("data.npy" if failure == "corrupted" else "manifest.json")
                payload = file.read_bytes()
                file.write_bytes(payload[:-1] + bytes([payload[-1] ^ 1]))
            else:
                file = folder / "manifest.json"
                manifest = json.loads(file.read_bytes())
                if failure == "wrong_contract":
                    manifest["contract"] = legacy.CONTRACT
                else:
                    manifest["runtime"]["python"] = "3.14.2"
                document = serving.canonical(manifest)
                expected = serving.digest(document)
                file.write_bytes(document)
                folder.rename(target_root / f"artifact-{expected}")
        configure(monkeypatch, target_root, expected)
        with database(CATALOG, ratings) as (factory, events, _):
            db = factory()
            monkeypatch.setattr(application, "SessionLocal", lambda: db)
            with pytest.raises(RuntimeError, match="^Artifact model initialization failed$"):
                with client_for(monkeypatch, factory, lifespan=True):
                    pytest.fail("invalid artifact completed startup")
            assert events.count(("close", id(db))) == 1
            assert getattr(application.app.state, "recommender", None) is None
    assert not fallback


def test_full_lifespan_integration(monkeypatch):
    root = os.environ["MOVIEVERSE_INTEGRATION_ROOT"]
    expected = os.environ["MOVIEVERSE_INTEGRATION_SHA256"]
    receipt = json.loads(Path("docs/benchmark_results/stage3g4_item_artifact_full.json").read_text())
    for name, fingerprint in receipt["raw_sha256"].items():
        assert sha256(Path(f"data/raw/{name}.csv").read_bytes()).hexdigest() == fingerprint
    with Path("data/raw/movies.csv").open(encoding="utf-8", newline="") as source:
        catalog = [(int(r["movieId"]), r["title"], r["genres"]) for r in csv.DictReader(source)]
    with Path("data/raw/ratings.csv").open(encoding="utf-8", newline="") as source:
        rows = [(int(r["userId"]), int(r["movieId"]), float(r["rating"]))
                for r in csv.DictReader(source)]
    assert (len(catalog), len(rows), sum(r[2] for r in rows)) == (9742, 100836, 353083)
    assert serving.interaction_fingerprint(rows) == receipt["manifest"]["interaction_sha256"]
    requests = receipt["requests"]
    assert len(requests) == 96 and len({r[0] for r in requests}) == 32
    started = perf_counter()
    with database(catalog, rows) as (factory, events, options):
        fixture_seconds = perf_counter() - started
        monkeypatch.delenv("MOVIEVERSE_MODEL_MODE", raising=False)
        default, fit_seconds = observe(monkeypatch, factory, events, options, requests)
        configure(monkeypatch, root, expected)
        actual, artifact_seconds = observe(monkeypatch, factory, events, options, requests)
    assert actual == default
    prior = json.loads(Path("docs/benchmark_results/stage3g5_item_http_parity.json").read_text())
    response_sha = serving.digest(serving.canonical(actual))
    assert response_sha == prior["full"]["http_response_sha256"]
    print("FULL_STARTUP", json.dumps({
        "artifact_sha256": expected, "comparisons": len(requests),
        "rated_200": 90, "unrated_200": 3, "unknown_404": 3,
        "response_sha256": response_sha, "fixture_seconds": fixture_seconds,
        "default_startup_seconds": fit_seconds, "artifact_startup_seconds": artifact_seconds,
        "http_tie_group_observations": 76, "http_cutoff_tie_observations": 33,
    }))
