"""Isolated data-only artifact for the core item-to-item recommendation contract."""
import argparse
import fcntl
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
import os
from pathlib import Path
import platform
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix

from app.recommender import model as core
from . import artifacts as storage
from .ledger import fields, fingerprint, number, require, token

CONTRACT = "movieverse-item-similarity-v1"
FORMAT = "item-csr-npy-v1"
CONFIG = {"metric": "cosine", "algorithm": "brute"}
COLUMNS = ["user_id", "movie_id", "rating"]
MAX_DENSE_CELLS = 10_000_000


def digest(payload):
    return sha256(payload).hexdigest()


def runtime():
    require(platform.python_implementation() == "CPython"
            and platform.python_version() == "3.12.3", "requires CPython 3.12.3")
    return {
        "python": platform.python_version(),
        "machine": platform.machine(),
        "system": platform.system(),
        "packages": {name: version(name) for name in
                     ("numpy", "pandas", "scipy", "scikit-learn", "threadpoolctl")},
        "source_sha256": {Path(path).name: digest(Path(path).read_bytes())
                          for path in (__file__, core.__file__, storage.__file__)},
    }


def private_root(root):
    root = Path(root).absolute()
    require(root == root.resolve() and root.parent == Path("/tmp")
            and root.name.startswith("movieverse-3g4-"), "unsafe item artifact scratch root")
    with storage.directory(root):
        pass
    return root


def logical_input(arrays):
    data = arrays["data.npy"]
    columns = arrays["indices.npy"]
    pointers = arrays["indptr.npy"]
    users = arrays["users.npy"]
    movies = arrays["movies.npy"]
    return digest(storage.canonical([
        [int(users[columns[pos]]), int(movie), float(data[pos])]
        for row, movie in enumerate(movies)
        for pos in range(int(pointers[row]), int(pointers[row + 1]))
    ]))


def prepare(interactions):
    """Train the unchanged reference and reconcile its exact pivot coordinates."""
    started = perf_counter()
    rows = []
    keys = set()
    for user, movie, rating in interactions:
        for entity in (user, movie):
            number(entity, 1, 2**63 - 1, integer=True)
        number(rating, 0.5, 5)
        require(rating * 2 == int(rating * 2), "rating must be a half-star increment")
        require((user, movie) not in keys, "duplicate interaction")
        require(len(rows) < storage.MAX_NONZERO, "too many interactions")
        rows.append((user, movie, float(rating)))
        keys.add((user, movie))
    require(rows, "empty interaction data")
    user_ids = sorted({row[0] for row in rows})
    movie_ids = sorted({row[1] for row in rows})
    require(max(len(user_ids), len(movie_ids)) <= storage.MAX_ENTITIES
            and len(user_ids) * len(movie_ids) <= MAX_DENSE_CELLS, "matrix allocation limit")
    frame = pd.DataFrame(rows, columns=COLUMNS)
    prepared = perf_counter()
    reference = core.MovieRecommender()
    reference.train(frame)
    fitted = perf_counter()
    matrix = reference.movie_matrix
    require(list(reference.movie_inverse_mapper.values()) == movie_ids, "unexpected pivot movie order")
    arrays = dict(zip(storage.ARRAYS, (matrix.data, matrix.indices, matrix.indptr,
                                      np.array(user_ids, dtype="<i8"), np.array(movie_ids, dtype="<i8"))))
    require(all(arrays[name].dtype.str == dtype for name, dtype in storage.ARRAYS.items()),
            "unsupported reference matrix dtype")
    expected = digest(storage.canonical(sorted(rows, key=lambda row: (row[1], row[0]))))
    require(logical_input(arrays) == expected, "reference pivot state differs from input")
    return reference, arrays, expected, {"input_preparation": prepared - started,
                                         "reference_train_pivot_csr_and_fit": fitted - prepared}


def validate_state(arrays, manifest):
    data, indices, pointers, users, movies = (arrays[name] for name in storage.ARRAYS)
    require(np.isfinite(data).all() and np.isin(data, np.arange(.5, 5.5, .5)).all(),
            "invalid rating values")
    for ids in (users, movies):
        require(ids[0] > 0 and np.all(ids[1:] > ids[:-1]), "invalid entity mappings")
    require(pointers[0] == 0 and pointers[-1] == len(data)
            and np.all(pointers[1:] > pointers[:-1]), "invalid CSR pointers")
    require(np.all((indices >= 0) & (indices < len(users))), "invalid CSR indices")
    same_row = np.ones(len(indices) - 1, dtype=bool)
    same_row[pointers[1:-1] - 1] = False
    require(np.all(indices[1:][same_row] > indices[:-1][same_row])
            and np.unique(indices).size == len(users), "invalid CSR column coverage or order")
    require(logical_input(arrays) == manifest["interaction_sha256"], "interaction fingerprint mismatch")


def read_package(fd, expected):
    started = perf_counter()
    fingerprint(expected)
    payload = storage.read_bounded(fd, "manifest.json", storage.MAX_JSON)
    require(digest(payload) == expected, "untrusted manifest fingerprint")
    manifest = storage.parse_json(payload)
    fields(manifest, {"version", "format", "contract", "configuration", "runtime", "source",
                      "interaction_sha256", "state_sha256", "shape", "nonzero", "files"})
    number(manifest["version"], 1, 1, integer=True)
    require(manifest["format"] == FORMAT and manifest["contract"] == CONTRACT,
            "incompatible item artifact contract")
    require(manifest["configuration"] == CONFIG and manifest["runtime"] == runtime(),
            "incompatible item artifact runtime or configuration")
    source = manifest["source"]
    fields(source, {"dataset", "execution", "revision"})
    require(token(source["dataset"], r"[a-z0-9][a-z0-9._-]{0,79}")
            and token(source["execution"], r"[0-9a-f]{32}")
            and token(source["revision"], r"[0-9a-f]{40}|[0-9a-f]{64}"), "invalid source provenance")
    fingerprint(manifest["interaction_sha256"])
    shape = manifest["shape"]
    require(isinstance(shape, list) and len(shape) == 2, "invalid matrix shape")
    for extent in shape:
        number(extent, 1, storage.MAX_ENTITIES, integer=True)
    nonzero = manifest["nonzero"]
    number(nonzero, 1, min(storage.MAX_NONZERO, shape[0] * shape[1]), integer=True)
    require(set(os.listdir(fd)) == {*storage.ARRAYS, "manifest.json"}, "unexpected artifact inventory")
    files = manifest["files"]
    fields(files, set(storage.ARRAYS))
    require(manifest["state_sha256"] == digest(storage.canonical([shape, files])), "state digest mismatch")
    payloads = {}
    for name, descriptor in files.items():
        fields(descriptor, {"bytes", "sha256"})
        number(descriptor["bytes"], 1, storage.MAX_FILE, integer=True)
        payloads[name] = storage.read_bounded(fd, name, storage.MAX_FILE,
                                              expected_size=descriptor["bytes"])
        require(digest(payloads[name]) == descriptor["sha256"], "artifact file checksum mismatch")
    integrity = perf_counter()
    lengths = storage.expected_lengths(shape, nonzero)
    arrays = {name: storage.load_array(payloads[name], dtype, lengths[name])
              for name, dtype in storage.ARRAYS.items()}
    validate_state(arrays, manifest)
    return manifest, arrays, {"integrity": integrity - started,
                               "numeric_loading_and_validation": perf_counter() - integrity}


def publish(root, interactions, dataset):
    root = private_root(root)
    compatibility = runtime()
    reference, arrays, input_digest, timings = prepare(interactions)
    started = perf_counter()
    payloads = {}
    for name, array in arrays.items():
        stream = BytesIO()
        np.save(stream, array, allow_pickle=False)
        payloads[name] = stream.getvalue()
    descriptors = {name: {"bytes": len(value), "sha256": digest(value)}
                   for name, value in payloads.items()}
    shape = list(reference.movie_matrix.shape)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True,
                                       cwd=Path(__file__).resolve().parents[2], timeout=5).strip()
    manifest = {
        "version": 1, "format": FORMAT, "contract": CONTRACT, "configuration": CONFIG,
        "runtime": compatibility, "shape": shape, "nonzero": reference.movie_matrix.nnz,
        "interaction_sha256": input_digest, "state_sha256": digest(storage.canonical([shape, descriptors])),
        "source": {"dataset": dataset, "execution": uuid4().hex, "revision": revision},
        "files": descriptors,
    }
    payloads["manifest.json"] = storage.canonical(manifest)
    expected = digest(payloads["manifest.json"])
    timings["serialization"] = perf_counter() - started
    started = perf_counter()
    destination = root / storage.expected_manifest_name(expected)
    with TemporaryDirectory(prefix=".item-staging-", dir=root) as staged:
        staging = Path(staged)
        for name, value in payloads.items():
            storage.write_file(staging / name, value)
        with storage.directory(staging) as fd:
            read_package(fd, expected)
            os.fsync(fd)
        with storage.directory(root) as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            require(not os.path.lexists(destination), "artifact destination already exists")
            staging.rename(destination)
            os.fsync(fd)
    timings["publication"] = perf_counter() - started
    return reference, expected, manifest, timings


def load(root, expected):
    root = private_root(root)
    with storage.directory(root / storage.expected_manifest_name(expected)) as fd:
        manifest, arrays, timings = read_package(fd, expected)
    started = perf_counter()
    recommender = core.MovieRecommender()
    recommender.movie_matrix = csr_matrix(
        (arrays["data.npy"], arrays["indices.npy"], arrays["indptr.npy"]),
        shape=tuple(manifest["shape"]),
    )
    recommender.movie_mapper = {int(movie): row for row, movie in enumerate(arrays["movies.npy"])}
    recommender.movie_inverse_mapper = {row: movie for movie, row in recommender.movie_mapper.items()}
    recommender.model.fit(recommender.movie_matrix)
    recommender.is_trained = True
    timings["estimator_reconstruction"] = perf_counter() - started
    return recommender, manifest, timings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("expected")
    parser.add_argument("requests", nargs="+", metavar="MOVIE:K")
    args = parser.parse_args()
    if len(args.requests) > 1000:
        parser.error("request limit exceeded")
    requests = [tuple(map(int, request.split(":"))) for request in args.requests]
    if any(len(request) != 2 or not 1 <= request[1] <= 20 for request in requests):
        parser.error("requests must have the form MOVIE:K with k in 1..20")
    model, manifest, timings = load(args.root, args.expected)
    started = perf_counter()
    results = [model.recommend(movie, k) for movie, k in requests]
    timings["recommendation_generation"] = perf_counter() - started
    print(json.dumps({"manifest": manifest, "rankings": results, "seconds": timings}))


if __name__ == "__main__":
    main()
