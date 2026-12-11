"""Matched SQLite/TestClient serving measurements for one guarded worker."""
from collections import Counter
from hashlib import sha256
import json
from math import ceil, isfinite
import os
from pathlib import Path
from statistics import mean, median
from time import perf_counter


def summarize(samples):
    ordered = sorted(samples)
    if not ordered or any(not isfinite(value) or value < 0 for value in ordered):
        raise ValueError("invalid timing sample")
    return {
        "n": len(ordered), "min": ordered[0], "median": median(ordered),
        "max": ordered[-1], "mean": mean(ordered),
        "p95": ordered[ceil(0.95 * len(ordered)) - 1],
    }


def summarize_requests(records):
    if len(records) != 96:
        raise ValueError("expected 96 request observations")
    groups = Counter(record["group"] for record in records)
    if groups != {"rated_200": 90, "unrated_200": 3, "unknown_404": 3}:
        raise ValueError("unexpected HTTP results")
    return {group: summarize([r["seconds"] for r in records[1:] if r["group"] == group])
            for group in groups}


def summarize_pairs(workers):
    expected = ["fit", "artifact", "artifact", "fit", "fit", "artifact"]
    if [record["mode"] for record in workers] != expected:
        raise ValueError("benchmark execution order differs from frozen protocol")
    if any(record.get("status") != "passed" or record.get("returncode") != 0 for record in workers):
        raise ValueError("cannot summarize failed benchmark worker")
    result = {}
    for mode in ("fit", "artifact"):
        subset = [record for record in workers if record["mode"] == mode]
        result[mode] = {
            "startup_seconds": summarize([r["seconds"]["lifespan_entry"] for r in subset]),
            "rated_request_seconds": summarize([
                request["seconds"] for r in subset for request in r["requests"][1:]
                if request["group"] == "rated_200"]),
            "max_sampled_rss_kib": max(r["peak_sampled_rss_kib"] for r in subset),
        }
    return result


def worker(mode, fixture, root, expected):
    """Record one real lifespan, one readiness probe and 96 ordered HTTP responses."""
    if mode not in {"fit", "artifact"} or os.environ.get("DATABASE_URL") != "sqlite://":
        raise ValueError("benchmark requires guarded SQLite worker configuration")
    entered = perf_counter()
    from contextlib import contextmanager
    from unittest.mock import patch

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import Query, sessionmaker

    import app.main as application
    from app.database.connection import get_db
    from app.recommender import model as core, serving_artifact as serving

    imported = perf_counter()
    phases = {}
    calls = Counter()

    def measure(name, function):
        def measured(*args, **kwargs):
            started = perf_counter()
            try:
                return function(*args, **kwargs)
            finally:
                phases[name] = phases.get(name, 0) + perf_counter() - started
                calls[name] += 1
        return measured

    receipt = json.loads(Path("docs/benchmark_results/stage3g4_item_artifact_full.json").read_text())
    reference = json.loads(Path("docs/benchmark_results/stage3g5_item_http_parity.json").read_text())
    fixture = Path(fixture).resolve(strict=True)
    engine = create_engine(f"sqlite:///{fixture.as_uri()}?mode=ro&uri=true")
    factory = sessionmaker(bind=engine)
    startup_sessions = []

    def new_startup_session():
        session = factory()
        startup_sessions.append(session)
        return session

    @contextmanager
    def checked_session():
        with factory() as session:
            yield session

    def db_override():
        with checked_session() as session:
            yield session

    @event.listens_for(engine, "connect")
    def read_only(connection, _):
        connection.execute("PRAGMA query_only=ON")

    application.app.dependency_overrides[get_db] = db_override
    os.environ["MOVIEVERSE_MODEL_MODE"] = mode
    os.environ["MOVIEVERSE_ARTIFACT_ROOT"] = root
    os.environ["MOVIEVERSE_ARTIFACT_SHA256"] = expected
    requests = []
    responses = []
    try:
        with patch.object(application, "SessionLocal", measure("startup_session_factory", new_startup_session)), \
                patch.object(Query, "all", measure("rating_query_and_materialization", Query.all)), \
                patch.object(core.MovieRecommender, "train", measure("reference_train_inclusive", core.MovieRecommender.train)), \
                patch.object(core.pd.DataFrame, "pivot", measure("dense_pivot", core.pd.DataFrame.pivot)), \
                patch.object(core, "csr_matrix", measure("fit_csr", core.csr_matrix)), \
                patch.object(core.NearestNeighbors, "fit", measure("estimator_fit_or_rebuild", core.NearestNeighbors.fit)), \
                patch.object(serving, "interaction_fingerprint", measure("population_fingerprint", serving.interaction_fingerprint)), \
                patch.object(serving, "read_package", measure("artifact_read_and_validate_inclusive", serving.read_package)), \
                patch.object(serving, "read_bounded", measure("artifact_bounded_file_reads", serving.read_bounded)), \
                patch.object(serving, "load_array", measure("npy_decode", serving.load_array)), \
                patch.object(serving, "validate_state", measure("validate_artifact_state", serving.validate_state)), \
                patch.object(serving, "load", measure("artifact_load_inclusive", serving.load)):
            start = perf_counter()
            with TestClient(application.app) as client:
                startup = perf_counter() - start
                model = application.app.state.recommender
                assert model.is_trained and model.movie_matrix.shape == (9724, 610)
                assert model.movie_matrix.nnz == 100836
                assert model.model.metric == "cosine" and model.model.algorithm == "brute"
                readiness = client.get("/ready")
                ready_from_entry = perf_counter() - start
                assert readiness.status_code == 200 and readiness.json() == {
                    "status": "ready", "database": "available", "recommendation_model": "available"}
                health = client.get("/health")
                assert health.status_code == 200 and health.json() == {
                    "status": "healthy", "application": "MovieVerse"}
                for movie_id, k in receipt["requests"]:
                    request_start = perf_counter()
                    response = client.get(f"/api/v1/recommendations/similar/{movie_id}",
                                          params={"k": k})
                    seconds = perf_counter() - request_start
                    body = response.json()
                    responses.append((response.status_code, body))
                    if response.status_code == 404:
                        group = "unknown_404"
                    elif response.status_code == 200:
                        group = "rated_200" if body["recommendations"] else "unrated_200"
                    else:
                        raise ValueError(f"unexpected HTTP status: {response.status_code}")
                    requests.append({"movie_id": movie_id, "k": k, "status": response.status_code,
                                     "group": group, "seconds": seconds})
                shutdown_start = perf_counter()
            shutdown = perf_counter() - shutdown_start
        assert len(startup_sessions) == 1 and application.app.state.recommender is None
        assert not startup_sessions[0].in_transaction()
        assert calls["estimator_fit_or_rebuild"] == calls["rating_query_and_materialization"] == 1
        response_sha = sha256(serving.canonical(responses)).hexdigest()
        assert response_sha == reference["full"]["http_response_sha256"]
        return {
            "status": "passed", "mode": mode, "requests": requests, "first_request": requests[0],
            "subsequent_latency_seconds": summarize_requests(requests),
            "response_sha256": response_sha, "calls": dict(calls),
            "seconds": {"worker_imports": imported - entered, "fixture_binding": start - imported,
                        "lifespan_entry": startup, "first_ready_from_entry": ready_from_entry,
                        "shutdown": shutdown, "startup_subphases": phases},
        }
    finally:
        application.app.dependency_overrides.pop(get_db, None)
        engine.dispose()
