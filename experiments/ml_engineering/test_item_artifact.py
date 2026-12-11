"""Python 3.12 synthetic verification for the isolated serving artifact."""
from io import BytesIO
import json
from pathlib import Path
import resource
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import pytest

from experiments.ml_engineering import item_artifact as item

pytestmark = pytest.mark.skipif(sys.version_info[:3] != (3, 12, 3),
                                reason="requires the pinned Python 3.12.3 core environment")

ROWS = [(1, 10, 5), (2, 10, 5), (1, 20, 4), (2, 20, 4),
        (1, 30, 3), (2, 30, 3), (1, 40, 5), (2, 40, 4.5), (2, 50, 5)]
REQUESTS = [(10, 1), (10, 2), (10, 5), (10, 20), (40, 5), (999, 5)]
ATOL = 1e-12


@pytest.fixture
def package():
    with TemporaryDirectory(prefix="movieverse-3g4-", dir="/tmp") as root:
        yield Path(root), item.publish(root, ROWS, "synthetic-item-ties-v1")


def rewrite(root, expected, mutate, replacement=None):
    """Give malformed fixtures their own trusted digest to exercise deep validation."""
    folder = root / item.storage.expected_manifest_name(expected)
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if replacement:
        name, content = replacement
        (folder / name).write_bytes(content)
        manifest["files"][name] = {"bytes": len(content), "sha256": item.digest(content)}
        manifest["state_sha256"] = item.digest(item.storage.canonical(
            [manifest["shape"], manifest["files"]]))
    mutate(manifest)
    payload = item.storage.canonical(manifest)
    fingerprint = item.digest(payload)
    (folder / "manifest.json").write_bytes(payload)
    folder.rename(root / item.storage.expected_manifest_name(fingerprint))
    return fingerprint


def test_round_trip_parity_and_ties(package):
    root, (reference, expected, manifest, _) = package
    restored, loaded_manifest, _ = item.load(root, expected)
    assert manifest == loaded_manifest
    assert reference.movie_mapper == restored.movie_mapper == {10: 0, 20: 1, 30: 2, 40: 3, 50: 4}
    assert manifest["shape"] == [5, 2]
    for key in ("data", "indices", "indptr"):
        np.testing.assert_array_equal(getattr(reference.movie_matrix, key),
                                      getattr(restored.movie_matrix, key), strict=True)
    for movie, k in REQUESTS:
        a, b = reference.recommend(movie, k), restored.recommend(movie, k)
        assert [x["movie_id"] for x in a] == [x["movie_id"] for x in b]
        assert all(x["movie_id"] != movie for x in b)
        assert [round(x["similarity"], 4) for x in a] == [round(x["similarity"], 4) for x in b]
        np.testing.assert_allclose([1 - x["similarity"] for x in a],
                                   [1 - x["similarity"] for x in b], rtol=0, atol=ATOL)
    assert restored.recommend(10, 1)[0]["movie_id"] in {20, 30}
    assert {x["movie_id"] for x in restored.recommend(10, 2)} == {20, 30}
    # Proportional vectors tie mathematically, with possible float roundoff.
    assert all(abs(1 - x["similarity"]) <= ATOL for x in restored.recommend(10, 2))
    near = restored.recommend(10, 5)[2]
    expected_cosine = 47.5 / (50 * 45.25)**0.5
    assert near["movie_id"] == 40
    assert abs(near["similarity"] - expected_cosine) <= ATOL
    assert ATOL < 1 - near["similarity"] < 0.002


def test_fresh_process(package):
    root, (reference, expected, manifest, timings) = package
    # Fail the child if it attempts any socket creation or raw dataset access.
    guard = """
import pathlib, runpy, sys
raw = pathlib.Path('data/raw').resolve()
def audit(event, args):
    if event.startswith('socket.') or event == 'sqlite3.connect':
        raise RuntimeError('external I/O forbidden')
    if event == 'open' and isinstance(args[0], (str, bytes)):
        import os
        if pathlib.Path(os.fsdecode(args[0])).resolve().is_relative_to(raw):
            raise RuntimeError('raw data access forbidden')
sys.addaudithook(audit)
runpy.run_module('experiments.ml_engineering.item_artifact', run_name='__main__')
"""
    started = perf_counter()
    result = subprocess.run([sys.executable, "-B", "-c", guard, str(root), expected,
                             *(f"{movie}:{k}" for movie, k in REQUESTS)],
                            env={"PATH": "/usr/bin:/bin", "OPENBLAS_NUM_THREADS": "1",
                                 "OMP_NUM_THREADS": "1"},
                            check=True, capture_output=True, text=True, timeout=25)
    wall = perf_counter() - started
    report = json.loads(result.stdout)
    assert report["manifest"] == manifest
    assert report["rankings"] == [reference.recommend(movie, k) for movie, k in REQUESTS]
    path = root / item.storage.expected_manifest_name(expected)
    print("ITEM_ARTIFACT_EVIDENCE", json.dumps({
        "artifact_sha256": expected, "manifest": manifest, "seconds": timings | report["seconds"]
        | {"fresh_process_wall": wall}, "file_bytes": {p.name: p.stat().st_size for p in path.iterdir()},
        "child_peak_rss_kib": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
        "requests": REQUESTS, "rankings": report["rankings"],
    }))


def test_known_unrated_service_boundary(package):
    from app.services.recommendation_service import get_similar_movies

    root, (_, expected, _, _) = package
    restored, _, _ = item.load(root, expected)
    # Simulate an already resolved catalog movie absent from the interaction matrix.
    assert get_similar_movies(db=None, recommender=restored, movie_id=60) == []


def test_single_small_empty_duplicate_and_deterministic_mapping():
    model, _, _, _ = item.prepare([(1, 10, 4)])
    assert model.recommend(10, 20) == []
    with pytest.raises(ValueError, match="empty"):
        item.prepare([])
    with pytest.raises(ValueError, match="duplicate"):
        item.prepare([ROWS[0], ROWS[0]])
    _, a, digest_a, _ = item.prepare(ROWS)
    _, b, digest_b, _ = item.prepare(reversed(ROWS))
    assert digest_a == digest_b
    for name in a:
        np.testing.assert_array_equal(a[name], b[name], strict=True)


@pytest.mark.parametrize("key,value", [
    ("version", 2), ("format", "csr-npy-v1"), ("contract", "personalized-ranking"),
    ("runtime", {}), ("configuration", {"metric": "euclidean"}),
    ("shape", [5, 0]), ("shape", [100001, 2]), ("nonzero", 500001),
    ("source", {"dataset": "../bad", "execution": "", "revision": ""}),
])
def test_bad_manifest(package, key, value):
    root, (_, expected, _, _) = package
    mutated = rewrite(root, expected, lambda manifest: manifest.update({key: value}))
    with pytest.raises(ValueError):
        item.load(root, mutated)


@pytest.mark.parametrize("name,value", [
    ("indices.npy", np.array([9] * 9, dtype="<i4")),
    ("indptr.npy", np.array([0, 2, 4, 6, 5, 9], dtype="<i4")),
    ("movies.npy", np.array([10, 20, 20, 40, 50], dtype="<i8")),
    ("data.npy", np.full(9, np.nan)),
    ("data.npy", np.array([object()] * 9, dtype=object)),
    ("data.npy", np.ones(9, dtype="<f4")),
    ("data.npy", np.ones(10)),
])
def test_bad_numeric_state(package, name, value):
    root, (_, expected, _, _) = package
    buffer = BytesIO()
    np.save(buffer, value)
    mutated = rewrite(root, expected, lambda manifest: None, (name, buffer.getvalue()))
    with pytest.raises(ValueError):
        item.load(root, mutated)


def test_untrusted_missing_corrupt_or_symlink(package):
    root, (_, expected, _, _) = package
    folder = root / item.storage.expected_manifest_name(expected)
    file = folder / "data.npy"
    content = file.read_bytes()
    with pytest.raises(ValueError):
        item.load(root, "../not-a-digest")
    with pytest.raises(ValueError, match="untrusted"):
        with item.storage.directory(folder) as fd:
            item.read_package(fd, "0" * 64)
    file.unlink()
    with pytest.raises(ValueError, match="inventory"):
        item.load(root, expected)
    file.write_bytes(content[:-1] + bytes([content[-1] ^ 1]))
    with pytest.raises(ValueError, match="checksum"):
        item.load(root, expected)
    file.unlink()
    file.symlink_to(folder / "indices.npy")
    with pytest.raises(OSError):
        item.load(root, expected)
    with pytest.raises(ValueError, match="unsafe"):
        item.load(root / "..", expected)


def test_interrupted_and_conflicting_publication(package, monkeypatch):
    root, (_, expected, _, _) = package
    def interrupted(*args):
        raise OSError("simulated failure")
    with monkeypatch.context() as patch:
        patch.setattr(item.storage, "write_file", interrupted)
        with pytest.raises(OSError, match="simulated"):
            item.publish(root, ROWS, "synthetic-interrupted")
    destination = root / item.storage.expected_manifest_name(expected)
    assert list(root.iterdir()) == [destination]
    run = json.loads((destination / "manifest.json").read_bytes())["source"]["execution"]
    monkeypatch.setattr(item, "uuid4", lambda: type("Run", (), {"hex": run})())
    with pytest.raises(ValueError, match="already exists"):
        item.publish(root, ROWS, "synthetic-item-ties-v1")
    assert item.load(root, expected)[1]["source"]["execution"] == run
