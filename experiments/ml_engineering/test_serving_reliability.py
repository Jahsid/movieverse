"""Stage 3G-7 fault and restart checks on disposable synthetic packages."""
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
from time import perf_counter

import numpy as np
import pytest
from sqlalchemy import update
from sqlalchemy.exc import OperationalError

import app.main as application
from app.database.models import Rating
from app.recommender import serving_artifact as serving
from app.recommender.model import MovieRecommender, NearestNeighbors
from experiments.ml_engineering.test_item_http_parity import (
    CATALOG, ROUTE, ROWS, client_for, database, response,
)
from experiments.ml_engineering.test_serving_startup import configure, migrated_synthetic, observe

pytestmark = pytest.mark.skipif(
    os.environ.get("DATABASE_URL") != "sqlite://"
    or os.environ.get("MOVIEVERSE_RUN_POSTGRES_INTEGRATION") != "0"
    or not os.environ.get("MOVIEVERSE_INTEGRATION_ROOT"),
    reason="requires the guarded SQLite launcher",
)

REQUESTS = [(10, 1), (10, 5), (90, 5), (999, 5)]


@pytest.fixture
def disposable(migrated_synthetic, tmp_path):
    private = tmp_path / "packages"
    private.mkdir(mode=0o700)
    root, expected = migrated_synthetic
    path = private / f"artifact-{expected}"
    shutil.copytree(root / path.name, path)
    return private, path, expected


def alter_manifest(folder, edit):
    file = folder / "manifest.json"
    manifest = json.loads(file.read_bytes())
    edit(manifest)
    document = serving.canonical(manifest)
    expected = serving.digest(document)
    file.write_bytes(document)
    folder.rename(folder.parent / f"artifact-{expected}")
    return expected


def reject(monkeypatch, factory, events, *, error=RuntimeError, query=None):
    startup = factory()
    if query is not None:
        monkeypatch.setattr(startup, "query", query)

    def no_fallback(*_):
        pytest.fail("artifact mode attempted default training")

    with monkeypatch.context() as patch:
        patch.setattr(application, "SessionLocal", lambda: startup)
        patch.setattr(MovieRecommender, "train", no_fallback)
        close = startup.close

        def assert_unpublished():
            assert application.app.state.recommender is None
            close()

        patch.setattr(startup, "close", assert_unpublished)
        with pytest.raises(error) as caught:
            with client_for(patch, factory, lifespan=True):
                pytest.fail("failed artifact exposed a running application")
        if error is RuntimeError:
            assert str(caught.value) == "Artifact model initialization failed"
        assert events.count(("close", id(startup))) == 1
        assert getattr(application.app.state, "recommender", None) is None


@pytest.mark.parametrize("setting", [
    "mode", "missing_root", "missing_digest", "malformed_digest", "relative_root",
])
def test_configuration_rejected_before_session(monkeypatch, disposable, setting):
    root, _, expected = disposable
    configure(monkeypatch, root, expected)
    if setting == "missing_root":
        monkeypatch.delenv("MOVIEVERSE_ARTIFACT_ROOT")
    elif setting == "missing_digest":
        monkeypatch.delenv("MOVIEVERSE_ARTIFACT_SHA256")
    else:
        key, value = {
            "mode": ("MOVIEVERSE_MODEL_MODE", "unexpected"),
            "malformed_digest": ("MOVIEVERSE_ARTIFACT_SHA256", "bad"),
            "relative_root": ("MOVIEVERSE_ARTIFACT_ROOT", "relative"),
        }[setting]
        monkeypatch.setenv(key, value)

    def never_open():
        pytest.fail("configuration failure opened a database session")

    monkeypatch.setattr(application, "SessionLocal", never_open)
    with pytest.raises(ValueError), client_for(monkeypatch, never_open, lifespan=True):
        pytest.fail("invalid configuration started")


@pytest.mark.parametrize("failure,detail", [
    ("missing_package", "No such file"),
    ("missing_manifest", "No such file"),
    ("missing_payload", "inventory"),
    ("truncated", "size mismatch"),
    ("corrupted", "checksum mismatch"),
    ("unexpected_file", "inventory"),
    ("symlink_payload", "Too many levels"),
    ("symlink_root", "Not a directory"),
    ("unavailable_root", "No such file"),
    ("traversal", "invalid artifact directory"),
    ("unsafe_root_mode", "artifact root must be private"),
    ("untrusted_digest", "untrusted manifest fingerprint"),
    ("invalid_declared_size", "invalid artifact integer"),
])
def test_filesystem_fault(monkeypatch, disposable, failure, detail, caplog):
    root, folder, expected = disposable
    payload = folder / "data.npy"
    if failure == "missing_package":
        folder.rename(root / "moved")
    elif failure == "missing_manifest":
        (folder / "manifest.json").unlink()
    elif failure == "missing_payload":
        payload.unlink()
    elif failure in ("truncated", "corrupted"):
        original = payload.read_bytes()
        payload.write_bytes(original[:-1] if failure == "truncated"
                            else original[:-1] + bytes([original[-1] ^ 1]))
    elif failure == "unexpected_file":
        (folder / "extra").touch()
    elif failure == "symlink_payload":
        payload.unlink()
        payload.symlink_to(folder / "indices.npy")
    elif failure == "symlink_root":
        link = root.parent / "alias"
        link.symlink_to(root, target_is_directory=True)
        root = link
    elif failure == "unavailable_root":
        root.rename(root.parent / "offline")
    elif failure == "traversal":
        root = root / ".." / root.name
    elif failure == "unsafe_root_mode":
        root.chmod(0o755)
    elif failure == "untrusted_digest":
        alternate = "0" * 64
        folder.rename(root / f"artifact-{alternate}")
        expected = alternate
    else:
        def oversize(manifest):
            manifest["files"]["data.npy"]["bytes"] = serving.MAX_FILE + 1
            manifest["state_sha256"] = serving.digest(serving.canonical([manifest["shape"], manifest["files"]]))
        expected = alter_manifest(folder, oversize)
    with pytest.raises((ValueError, OSError), match=detail):
        serving.load(root, expected)
    configure(monkeypatch, root, expected)
    with database(CATALOG, ROWS) as (factory, events, _):
        reject(monkeypatch, factory, events)
    assert str(root) not in caplog.text


def test_payload_permission_denied(monkeypatch, disposable):
    root, folder, expected = disposable
    payload = folder / "data.npy"
    payload.chmod(0)
    try:
        try:
            payload.read_bytes()
        except PermissionError:
            observed = "filesystem_permission_denied"
        else:
            observed = "simulated_permission_denied"
            read = serving.read_bounded

            def guarded(fd, name, maximum, **kwargs):
                if name == payload.name:
                    raise PermissionError("simulated permission denial")
                return read(fd, name, maximum, **kwargs)

            monkeypatch.setattr(serving, "read_bounded", guarded)
        with pytest.raises(PermissionError):
            serving.load(root, expected)
        configure(monkeypatch, root, expected)
        with database(CATALOG, ROWS) as (factory, events, _):
            reject(monkeypatch, factory, events)
        print("PERMISSION_OBSERVATION", observed)
    finally:
        payload.chmod(0o600)


@pytest.mark.parametrize("failure,detail", [
    ("schema", "invalid artifact integer"),
    ("contract", "incompatible item artifact contract"),
    ("python", "incompatible item artifact runtime"),
    ("numeric_package", "incompatible item artifact runtime"),
    ("implementation", "incompatible item artifact runtime"),
    ("state_digest", "state digest mismatch"),
    ("entity_mapping", "invalid entity mappings"),
    ("csr", "invalid CSR pointers"),
])
def test_compatibility_fault(monkeypatch, disposable, failure, detail):
    root, folder, expected = disposable

    def edit(manifest):
        if failure == "schema":
            manifest["version"] = 99
        elif failure == "contract":
            manifest["contract"] = "personalized-ranking"
        elif failure == "python":
            manifest["runtime"]["python"] = "3.14.2"
        elif failure == "numeric_package":
            manifest["runtime"]["packages"]["scipy"] = "0.0.0"
        elif failure == "implementation":
            manifest["runtime"]["source_sha256"]["model.py"] = "0" * 64
        elif failure == "state_digest":
            manifest["state_sha256"] = "0" * 64
        else:
            name = "movies.npy" if failure == "entity_mapping" else "indptr.npy"
            path = folder / name
            array = np.load(path, allow_pickle=False)
            if failure == "entity_mapping":
                array[1] = array[0]
            else:
                array[0] = 1
            with BytesIO() as buffer:
                np.save(buffer, array, allow_pickle=False)
                payload = buffer.getvalue()
            path.write_bytes(payload)
            manifest["files"][name] = {"bytes": len(payload), "sha256": serving.digest(payload)}
            manifest["state_sha256"] = serving.digest(serving.canonical([manifest["shape"], manifest["files"]]))

    expected = alter_manifest(folder, edit)
    with pytest.raises(ValueError, match=detail):
        serving.load(root, expected)
    configure(monkeypatch, root, expected)
    with database(CATALOG, ROWS) as (factory, events, _):
        reject(monkeypatch, factory, events)


@pytest.mark.parametrize("failure", ["missing", "additional", "rating", "movie", "user", "query"])
def test_population_fault(monkeypatch, disposable, failure):
    root, _, expected = disposable
    configure(monkeypatch, root, expected)
    rows = {
        "missing": ROWS[1:],
        "additional": [*ROWS, (1, 90, 3)],
        "rating": [(1, 10, 4.5), *ROWS[1:]],
        "movie": [(1, 90, 5), *ROWS[1:]],
        "user": [(3, 10, 5), *ROWS[1:]],
        "query": ROWS,
    }[failure]
    original = serving.load
    observed = []

    def load(*args, **kwargs):
        observed.append(kwargs["population_sha256"])
        return original(*args, **kwargs)

    def query(*_):
        observed.append("database retrieval attempted")
        raise OperationalError("synthetic select", {}, RuntimeError("private diagnostic sentinel"))

    monkeypatch.setattr(serving, "load", load)
    with database(CATALOG, rows) as (factory, events, _):
        reject(monkeypatch, factory, events, query=query if failure == "query" else None)
    if failure == "query":
        assert observed == ["database retrieval attempted"]
    else:
        assert observed == [serving.interaction_fingerprint(rows)]
        assert observed[0] != serving.interaction_fingerprint(ROWS)


@pytest.mark.parametrize("phase", [
    "interrupted_read", "storage_io", "numeric", "csr", "mapping", "estimator_init",
    "estimator_fit", "memory",
])
def test_simulated_failure(monkeypatch, disposable, phase, caplog):
    root, _, expected = disposable
    configure(monkeypatch, root, expected)
    reached = []

    def trigger(*_, **__):
        assert application.app.state.recommender is None
        reached.append(phase)
        faults = {
            "interrupted_read": InterruptedError("private diagnostic sentinel"),
            "storage_io": OSError(5, "private diagnostic sentinel"),
            "memory": MemoryError("controlled allocation failure"),
        }
        raise faults.get(phase, RuntimeError("private diagnostic sentinel"))

    if phase in ("interrupted_read", "storage_io"):
        read = serving.read_bounded

        def read_with_fault(fd, name, maximum, **kwargs):
            if name == "data.npy":
                trigger()
            return read(fd, name, maximum, **kwargs)

        monkeypatch.setattr(serving, "read_bounded", read_with_fault)
    elif phase == "mapping":
        read = serving.read_package

        class BrokenAxis:
            def __iter__(self):
                trigger()

        def axis_with_fault(*args):
            manifest, arrays = read(*args)
            arrays["movies.npy"] = BrokenAxis()
            return manifest, arrays

        monkeypatch.setattr(serving, "read_package", axis_with_fault)
    else:
        target, name = {
            "numeric": (serving, "load_array"),
            "csr": (serving, "csr_matrix"),
            "estimator_init": (NearestNeighbors, "__init__"),
            "estimator_fit": (NearestNeighbors, "fit"),
            "memory": (NearestNeighbors, "fit"),
        }[phase]
        monkeypatch.setattr(target, name, trigger)
    with database(CATALOG, ROWS) as (factory, events, _):
        reject(monkeypatch, factory, events, error=MemoryError if phase == "memory" else RuntimeError)
    assert reached == [phase]
    assert "private diagnostic sentinel" not in caplog.text


@pytest.mark.parametrize("failure", ["missing", "corrupted", "population", "reconstruction"])
def test_recovery_after_restoring_valid_input(monkeypatch, disposable, failure):
    root, package, expected = disposable
    configure(monkeypatch, root, expected)
    with database(CATALOG, ROWS) as (factory, events, options):
        baseline, _ = observe(monkeypatch, factory, events, options, REQUESTS)
        payload = package / "data.npy"
        with monkeypatch.context() as fault:
            if failure == "missing":
                hidden = package.with_name("hidden")
                package.rename(hidden)
            elif failure == "corrupted":
                before = payload.read_bytes()
                payload.write_bytes(before[:-1] + bytes([before[-1] ^ 1]))
            elif failure == "population":
                with factory() as session:
                    session.execute(update(Rating).where(Rating.user_id == 1, Rating.movie_id == 10)
                                    .values(rating=4.5))
                    session.commit()
            else:
                reached = []

                def unavailable(*_):
                    reached.append(True)
                    raise RuntimeError("simulated fit interruption")

                fault.setattr(NearestNeighbors, "fit", unavailable)
            events.clear()
            reject(fault, factory, events)
            if failure == "reconstruction":
                assert reached == [True]
        started = perf_counter()
        if failure == "missing":
            hidden.rename(package)
        elif failure == "corrupted":
            payload.write_bytes(before)
        elif failure == "population":
            with factory() as session:
                session.execute(update(Rating).where(Rating.user_id == 1, Rating.movie_id == 10)
                                .values(rating=5.0))
                session.commit()
        restored, _ = observe(monkeypatch, factory, events, options, REQUESTS)
        assert restored == baseline
        print("RECOVERY_EVIDENCE", failure, perf_counter() - started)


def test_storage_lost_after_start_and_explicit_rollback(monkeypatch, disposable):
    root, path, expected = disposable
    configure(monkeypatch, root, expected)
    with database(CATALOG, ROWS) as (factory, events, options):
        startup = factory()
        monkeypatch.setattr(application, "SessionLocal", lambda: startup)
        with client_for(monkeypatch, factory, lifespan=True) as client:
            initial = [response(client.get(f"{ROUTE}/{m}", params={"k": k})) for m, k in REQUESTS]
            path.rename(path.with_name("hidden"))
            assert response(client.get("/health")) == (200, {"status": "healthy", "application": "MovieVerse"})
            assert client.get("/ready").status_code == 200
            options["probe_fails"] = True
            assert response(client.get("/ready")) == (
                503, {"status": "not_ready", "database": "unavailable", "recommendation_model": "available"})
            options["probe_fails"] = False
            assert client.get("/ready").status_code == 200
            after = [response(client.get(f"{ROUTE}/{m}", params={"k": k})) for m, k in REQUESTS]
            assert initial == after
        assert events.count(("close", id(startup))) == 1
        events.clear()
        reject(monkeypatch, factory, events)
        monkeypatch.setenv("MOVIEVERSE_MODEL_MODE", "fit")
        monkeypatch.delenv("MOVIEVERSE_ARTIFACT_ROOT")
        monkeypatch.delenv("MOVIEVERSE_ARTIFACT_SHA256")
        fitted, _ = observe(monkeypatch, factory, events, options, REQUESTS)
        assert fitted == initial


def test_reverse_rating_retrieval_canonicalizes_same_population(monkeypatch, disposable):
    root, _, expected = disposable
    configure(monkeypatch, root, expected)
    with database(CATALOG, ROWS) as (factory, events, _):
        startup = factory()
        query = startup.query
        retrieved = []

        def reverse(*entities):
            result = query(*entities).order_by(Rating.user_id.desc(), Rating.movie_id.desc())
            retrieved.extend(result.all())
            return result

        monkeypatch.setattr(startup, "query", reverse)
        monkeypatch.setattr(application, "SessionLocal", lambda: startup)
        with client_for(monkeypatch, factory, lifespan=True) as client:
            assert client.get("/ready").status_code == 200
            assert client.get(f"{ROUTE}/10").status_code == 200
        assert events.count(("close", id(startup))) == 1
    assert retrieved == sorted(ROWS, key=lambda r: (r[0], r[1]), reverse=True)
    assert serving.interaction_fingerprint(retrieved) == serving.interaction_fingerprint(ROWS)
