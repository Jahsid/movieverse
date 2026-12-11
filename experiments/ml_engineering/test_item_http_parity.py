"""Stage 3G-5 parity harness. Run through the isolated local-I/O test launcher."""
from collections import Counter
from contextlib import asynccontextmanager, contextmanager
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
from tempfile import TemporaryDirectory
from time import perf_counter

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main as application
from app.database.connection import Base, get_db
from app.database.models import Movie, Rating, User
from app.services.recommendation_service import get_similar_movies
from experiments.ml_engineering import item_artifact as item

# Ordinary experiment-suite invocations must not enter TestClient in the default sandbox.
pytestmark = pytest.mark.skipif(
    os.environ.get("DATABASE_URL") != "sqlite://"
    or os.environ.get("MOVIEVERSE_RUN_POSTGRES_INTEGRATION") != "0"
    or not os.environ.get("MOVIEVERSE_HTTP_ARTIFACT_ROOT"),
    reason="requires the Stage 3G-5 guarded SQLite launcher",
)

ROUTE = "/api/v1/recommendations/similar"
ROWS = [(1, 10, 5), (2, 10, 5), (1, 20, 4), (2, 20, 4),
        (1, 30, 3), (2, 30, 3), (1, 40, 5), (2, 40, 4.5),
        (2, 50, 5), (1, 60, 1), (2, 70, 3), (1, 80, 2)]
CATALOG = [(m, f"Movie {m}", None if m == 30 else "Drama")
           for m in (10, 20, 30, 40, 50, 60, 70, 80, 90)]


@contextmanager
def deadline(seconds):
    def expired(*_):
        pytest.fail(f"phase exceeded {seconds} seconds")
    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


@pytest.fixture(scope="module")
def synthetic_models():
    with TemporaryDirectory(prefix="movieverse-3g4-", dir="/tmp") as root:
        reference, expected, _, _ = item.publish(root, ROWS, "synthetic-http-v1")
        restored, _, _ = item.load(root, expected)
        yield reference, restored


@contextmanager
def database(catalog, ratings=()):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    events = []
    options = {"probe_fails": False}

    class TrackedSession(Session):
        def get(self, entity, ident, **kwargs):
            if entity is Movie:
                events.append(("catalog_lookup", ident))
            return super().get(entity, ident, **kwargs)

        def scalars(self, statement, *args, **kwargs):
            if statement.column_descriptions[0]["entity"] is Movie:
                # Make SQLite deliver metadata in descending ID order.
                results = super().scalars(statement.order_by(Movie.movie_id.desc()), *args, **kwargs)
                rows = results.all()
                events.append(("enrichment_order", [row.movie_id for row in rows]))
                return RowsResult(rows)
            return super().scalars(statement, *args, **kwargs)

        def execute(self, statement, *args, **kwargs):
            if str(statement) == "SELECT 1":
                events.append(("readiness_probe", None))
                if options["probe_fails"]:
                    raise OperationalError("SELECT 1", {}, RuntimeError("injected probe failure"))
            return super().execute(statement, *args, **kwargs)

        def close(self):
            events.append(("close", id(self)))
            super().close()

    class RowsResult:
        def __init__(self, rows):
            self.rows = rows

        def all(self):
            return self.rows

    try:
        Base.metadata.create_all(engine)
        with Session(engine) as seed:
            seed.add_all(Movie(movie_id=m, title=title, genres=genres) for m, title, genres in catalog)
            if ratings:
                seed.add_all(User(user_id=u) for u in sorted({r[0] for r in ratings}))
                seed.add_all(Rating(user_id=u, movie_id=m, rating=r) for u, m, r in ratings)
            seed.commit()
        yield lambda: TrackedSession(engine), events, options
    finally:
        engine.dispose()


@contextmanager
def client_for(monkeypatch, factory, *, lifespan=False):
    app = application.app
    previous = app.dependency_overrides.copy()

    def db_override():
        with factory() as db:
            yield db

    @asynccontextmanager
    async def injection_only(_app):
        yield

    with monkeypatch.context() as patch:
        patch.setattr(app.state, "recommender", None, raising=False)
        if not lifespan:
            patch.setattr(app.router, "lifespan_context", injection_only)
        app.dependency_overrides[get_db] = db_override
        try:
            with TestClient(app) as client:
                yield client
            if lifespan:
                assert app.state.recommender is None
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous)


def response(response):
    return response.status_code, response.json()


def test_synthetic_service(synthetic_models):
    with database(CATALOG) as (factory, events, _), factory() as db:
        reference, restored = synthetic_models
        actual = get_similar_movies(db, reference, 10)
        assert get_similar_movies(db, restored, 10) == actual
        assert len(actual) == 5
        assert [r["movie_id"] for r in actual][:3] in ([20, 30, 40], [30, 20, 40])
        assert actual[2] == {"movie_id": 40, "title": "Movie 40", "genres": "Drama",
                             "similarity": 0.9986}
        assert any(r["movie_id"] == 30 and r["genres"] is None for r in actual)
        assert actual[0]["similarity"] == actual[1]["similarity"] == 1
        assert events[0][1] == sorted(events[0][1], reverse=True)
        assert events[0][1] != [r["movie_id"] for r in actual]
        for model in synthetic_models:
            assert get_similar_movies(db, model, 90) == []
            assert get_similar_movies(db, model, 999) == []
            assert 10 not in [r["movie_id"] for r in get_similar_movies(db, model, 10, 20)]
        db.delete(db.get(Movie, 40))
        db.flush()
        for model in synthetic_models:
            assert get_similar_movies(db, model, 10) == [r for r in actual if r["movie_id"] != 40]
    print("SYNTHETIC_FIXTURE", item.digest(item.storage.canonical([ROWS, CATALOG])))


def test_synthetic_http_and_precedence(monkeypatch, synthetic_models):
    suffixes = ("10", "10?k=1", "10?k=5", "10?k=20", "10?k=0", "10?k=21", "10?k=-1",
                "10?k=abc", "abc", "90", "999")
    with database(CATALOG) as (factory, events, _), client_for(monkeypatch, factory) as client:
        results = []
        for model in synthetic_models:
            application.app.state.recommender = model
            results.append([response(client.get(f"{ROUTE}/{s}")) for s in suffixes])
        assert results[0] == results[1]
        base = results[0]
        assert [code for code, _ in base] == [200]*4 + [422]*5 + [200, 404]
        assert base[0] == base[2] and len(base[1][1]["recommendations"]) == 1
        assert len(base[3][1]["recommendations"]) == len(CATALOG) - 2
        assert all(body["detail"][0]["loc"][-1] == "k" for _, body in base[4:8])
        assert base[8][1]["detail"][0]["loc"] == ["path", "movie_id"]
        assert base[9] == (200, {"movie_id": 90, "title": "Movie 90", "recommendations": []})
        assert base[10] == (404, {"detail": "Movie not found"})
        assert ("catalog_lookup", 999) in events
        application.app.state.recommender = None
        events.clear()
        for movie in (10, 999):
            assert response(client.get(f"{ROUTE}/{movie}")) == (
                503, {"detail": "Recommendation model is not ready"})
        assert [event for event, _ in events] == ["close", "close"]
        print("SYNTHETIC_HTTP", json.dumps({"paired_requests": len(suffixes),
                                           "unavailable_requests": 2, "lookup_on_unavailable": False}))


def test_health_and_readiness(monkeypatch, synthetic_models):
    with database(CATALOG) as (factory, events, opts), client_for(monkeypatch, factory) as client:
        for model in (*synthetic_models, None):
            application.app.state.recommender = model
            for failed in (False, True):
                opts["probe_fails"] = failed
                previous = len(events)
                assert response(client.get("/health")) == (200, {"status": "healthy", "application": "MovieVerse"})
                assert len(events) == previous
                ready = model is not None and not failed
                assert response(client.get("/ready")) == (
                    200 if ready else 503,
                    {"status": "ready" if ready else "not_ready",
                     "database": "unavailable" if failed else "available",
                     "recommendation_model": "available" if model else "unavailable"})
                assert events[previous][0] == "readiness_probe"


@pytest.mark.parametrize("has_ratings", [True, False], ids=["trained", "empty"])
def test_original_lifespan(monkeypatch, has_ratings):
    with database(CATALOG, ROWS if has_ratings else ()) as (factory, events, _):
        startup = factory()
        monkeypatch.setattr(application, "SessionLocal", lambda: startup)
        with client_for(monkeypatch, factory, lifespan=True) as client:
            model = application.app.state.recommender
            assert (model is not None and model.is_trained) == has_ratings
            assert client.get("/ready").status_code == (200 if has_ratings else 503)
            assert client.get(f"{ROUTE}/10").status_code == (200 if has_ratings else 503)
            assert ("close", id(startup)) not in events
        assert events.count(("close", id(startup))) == 1


def test_full_http(monkeypatch):
    receipt = json.loads(Path("docs/benchmark_results/stage3g4_item_artifact_full.json").read_text())
    expected = "830028f8ca975d4f6cd317a04fcfaf26c198c3b5a604409a7c69f4b680767089"
    assert receipt["artifact_sha256"] == expected
    artifact_root = Path(os.environ["MOVIEVERSE_HTTP_ARTIFACT_ROOT"])
    with deadline(120):
        started = perf_counter()
        restored, manifest, loading = item.load(artifact_root, expected)
        loading_wall = perf_counter() - started
    assert manifest == receipt["manifest"]
    assert manifest["state_sha256"] == "fefb846818ae6060ee619766ea8735b470639970f24ecdf4d1fd8937f81a2bd9"
    assert manifest["source"]["execution"] == "859939e2d6e145a491389fe14f210a62"

    with deadline(120):
        started = perf_counter()
        for name, expected_sha in receipt["raw_sha256"].items():
            assert sha256(Path(f"data/raw/{name}.csv").read_bytes()).hexdigest() == expected_sha
        with Path("data/raw/movies.csv").open(encoding="utf-8", newline="") as source:
            catalog = [(int(r["movieId"]), r["title"], r["genres"]) for r in csv.DictReader(source)]
        with Path("data/raw/ratings.csv").open(encoding="utf-8", newline="") as source:
            rows = [(int(r["userId"]), int(r["movieId"]), float(r["rating"]))
                    for r in csv.DictReader(source)]
        assert len(catalog) == len({r[0] for r in catalog}) == 9742
        assert len(rows) == len({r[:2] for r in rows}) == 100836
        counts = Counter(m for _, m, _ in rows)
        rated = sorted(counts, key=lambda m: (counts[m], m))
        middle = (len(rated) - 10) // 2
        catalog_ids = {r[0] for r in catalog}
        seeds = rated[:10] + rated[middle:middle+10] + rated[-10:] + [
            min(catalog_ids - counts.keys()), max(catalog_ids) + 1]
        requests = [(movie, k) for movie in seeds for k in (1, 5, 20)]
        assert len(set(seeds)) == 32 and [list(r) for r in requests] == receipt["requests"]
        reference, _, interaction, preparation = item.prepare(rows)
        assert reference.movie_mapper == restored.movie_mapper
        assert interaction == manifest["interaction_sha256"]
        for name in ("data", "indices", "indptr"):
            item.np.testing.assert_array_equal(getattr(reference.movie_matrix, name),
                                              getattr(restored.movie_matrix, name), strict=True)
        reference_wall = perf_counter() - started

    with deadline(180):
        started = perf_counter()
        metadata = {m: (title, genres) for m, title, genres in catalog}
        outputs = []
        service_outputs = []
        with database(catalog) as (factory, _, _), client_for(monkeypatch, factory) as client:
            for model in (reference, restored):
                application.app.state.recommender = model
                with factory() as db:
                    service_outputs.append([get_similar_movies(db, model, movie, k) for movie, k in requests])
                outputs.append([response(client.get(f"{ROUTE}/{movie}", params={"k": k}))
                                for movie, k in requests])
        assert outputs[0] == outputs[1] and service_outputs[0] == service_outputs[1]
        model_results = [reference.recommend(movie, k) for movie, k in requests]
        assert item.digest(item.storage.canonical(model_results)) == receipt["prediction_sha256"]["reference"]
        statuses = Counter()
        for (movie, k), result, service, (status, body) in zip(
                requests, model_results, service_outputs[0], outputs[0], strict=True):
            statuses[status] += 1
            if movie not in metadata:
                assert (status, body, service) == (404, {"detail": "Movie not found"}, [])
                continue
            assert status == 200 and body == {"movie_id": movie, "title": metadata[movie][0],
                                              "recommendations": service}
            assert len(service) == (k if movie in counts else 0)
            expected_service = [{"movie_id": r["movie_id"], "title": metadata[r["movie_id"]][0],
                                 "genres": metadata[r["movie_id"]][1],
                                 "similarity": round(r["similarity"], 4)} for r in result]
            assert service == expected_service
            assert all(r["movie_id"] != movie for r in service)
        assert statuses == {200: 93, 404: 3}
        print("FULL_HTTP_EVIDENCE", json.dumps({
            "artifact_sha256": expected, "model_state_sha256": manifest["state_sha256"],
            "originating_execution": manifest["source"]["execution"],
            "distinct_seeds": len(seeds), "rated_successes": 90, "unrated_successes": 3,
            "unknown_not_found": 3, "http_pairs": len(requests), "service_pairs": len(requests),
            "http_response_sha256": item.digest(item.storage.canonical(outputs[0])),
            "tie_group_observations": receipt["summary"]["tie_group_observations"],
            "cutoff_tie_observations": receipt["summary"]["cutoff_tie_observations"],
            "reference_phase_seconds": reference_wall, "reference_preparation": preparation,
            "artifact_phase_seconds": loading_wall, "artifact_loading": loading,
            "comparison_phase_seconds": perf_counter() - started,
        }))
