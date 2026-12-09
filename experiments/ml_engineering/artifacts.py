"""Publish and verify private, data-only Stage 3E recommendation artifacts."""
import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
import fcntl
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
import os
from pathlib import Path
import platform
import resource
import stat
import sys
import tempfile
from time import perf_counter
from types import SimpleNamespace

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.preprocessing import normalize
from threadpoolctl import threadpool_limits

from . import baseline, ledger, train

VERSION = 1
MAX_ENTITIES = 100_000
MAX_NONZERO = 500_000
MAX_FILE = 8 * 1024 * 1024
MAX_JSON = 128 * 1024
MAX_HEADER = 1024
ARRAYS = {
    "data.npy": "<f8", "indices.npy": "<i4", "indptr.npy": "<i4",
    "users.npy": "<i8", "movies.npy": "<i8",
}
FILES = {*ARRAYS, "contexts.json"}
REFERENCE = baseline.ROOT / "docs/benchmark_results/stage3c_training.json"


def canonical(value):
    return ledger.canonical(value).encode("utf-8")


def unique_fields(pairs):
    value = dict(pairs)
    ledger.require(len(value) == len(pairs), "duplicate JSON field")
    return value


def parse_json(payload):
    try:
        value = json.loads(payload, object_pairs_hook=unique_fields)
        ledger.require(canonical(value) == payload, "noncanonical artifact JSON")
    except RecursionError as error:
        raise ValueError("artifact JSON nesting exceeds parser limits") from error
    return value


def runtime():
    sources = (Path(__file__), Path(baseline.__file__), Path(train.__file__))
    return {
        "python": platform.python_version(),
        "packages": {name: version(name) for name in train.PACKAGES},
        "implementation_sha256": {path.name: sha256(path.read_bytes()).hexdigest()
                                  for path in sources},
    }


def private_root(root):
    root = Path(root).absolute()
    ledger.require(root == root.resolve() and root.parent == Path("/tmp")
                   and root.name.startswith("movieverse-3e-") and root.is_dir(),
                   "use a private /tmp/movieverse-3e-* directory")
    info = root.stat()
    ledger.require(info.st_uid == os.getuid() and not info.st_mode & 0o077, "unsafe scratch permissions")
    return root


def read_bounded(directory_fd, name, maximum, *, expected_size=None):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        ledger.require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                       and info.st_uid == os.getuid(), "unsafe artifact file")
        ledger.require(0 < info.st_size <= maximum
                       and (expected_size is None or info.st_size == expected_size),
                       "artifact file size mismatch or limit exceeded")
        payload = stream.read(info.st_size + 1)
        ledger.require(len(payload) == info.st_size, "artifact file changed while reading")
        return payload


@contextmanager
def directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        ledger.require(info.st_uid == os.getuid() and not info.st_mode & 0o077,
                       "artifact directory must be private")
        yield fd
    finally:
        os.close(fd)


def expected_lengths(shape, nonzero):
    movies, users = shape
    return {"users.npy": users, "movies.npy": movies, "indptr.npy": movies + 1,
            "indices.npy": nonzero, "data.npy": nonzero}


def validate_manifest(manifest, expected_model):
    ledger.fields(manifest, {"version", "format", "configuration", "identity", "model_identity_sha256",
                             "source_run", "compatibility", "shape", "nonzero", "files"})
    ledger.number(manifest["version"], VERSION, VERSION, integer=True)
    ledger.require(manifest["format"] == "csr-npy-v1", "unsupported artifact format")
    ledger.fingerprint(expected_model)
    identity = manifest["identity"]
    ledger.fields(identity, {"configuration_sha256", "inputs", "model_state", "predictions"})
    ledger.require(manifest["model_identity_sha256"] == baseline.digest(identity) == expected_model,
                   "model identity mismatch")
    ledger.validate_config(manifest["configuration"])
    config = manifest["configuration"]
    ledger.require(identity["configuration_sha256"] == baseline.digest(config)
                   and identity["inputs"] == config["inputs"], "configuration or input identity mismatch")
    model = config["model"]
    ledger.require(model["id"] == "movieverse-stage3a-baselines"
                   and model["implementation_version"] == 1 and model["similarity"] == "cosine"
                   and model["algorithm"] == "brute" and model["score_decimals"] == 12,
                   "incompatible ranking implementation")
    ledger.fields(identity["model_state"], ledger.STATE_KEYS)
    ledger.fields(identity["predictions"], ledger.PARTITIONS)
    for fingerprint in (*identity["model_state"].values(), *identity["predictions"].values()):
        ledger.fingerprint(fingerprint)
    source = manifest["source_run"]
    ledger.fields(source, {"run_id", "report_sha256", "revision", "training_source_sha256"})
    ledger.require(ledger.token(source["run_id"], r"[0-9a-f]{32}")
                   and ledger.token(source["revision"], r"[0-9a-f]{40}|[0-9a-f]{64}"),
                   "invalid source execution provenance")
    ledger.fingerprint(source["report_sha256"])
    ledger.fingerprint(source["training_source_sha256"])
    compatibility = runtime()
    ledger.require(manifest["compatibility"] == compatibility, "incompatible artifact environment or code")
    ledger.require(source["training_source_sha256"] == compatibility["implementation_sha256"]["train.py"],
                   "incompatible originating training code")
    shape = manifest["shape"]
    ledger.require(isinstance(shape, list) and len(shape) == 2, "invalid matrix shape")
    for dimension in shape:
        ledger.number(dimension, 1, MAX_ENTITIES, integer=True)
    nonzero = manifest["nonzero"]
    ledger.number(nonzero, 1, min(MAX_NONZERO, shape[0] * shape[1]), integer=True)
    ledger.require(nonzero == identity["inputs"]["training_rows"], "training count mismatch")
    ledger.fields(manifest["files"], FILES)
    lengths = expected_lengths(shape, nonzero)
    for name, descriptor in manifest["files"].items():
        ledger.fields(descriptor, {"bytes", "sha256", "dtype", "length"} if name in ARRAYS
                      else {"bytes", "sha256"})
        ledger.fingerprint(descriptor["sha256"])
        ledger.number(descriptor["bytes"], 1, MAX_FILE if name in ARRAYS else MAX_JSON, integer=True)
        if name in ARRAYS:
            ledger.number(descriptor["length"], lengths[name], lengths[name], integer=True)
            ledger.require(descriptor["dtype"] == ARRAYS[name], "invalid declared array dtype")


def load_array(payload, dtype, length):
    stream = BytesIO(payload)
    ledger.require(np.lib.format.read_magic(stream) == (1, 0), "unsupported NPY header version")
    shape, fortran, actual_dtype = np.lib.format.read_array_header_1_0(
        stream, max_header_size=MAX_HEADER
    )
    ledger.require(not fortran and actual_dtype.str == dtype and not actual_dtype.hasobject
                   and shape == (length,) and len(payload) - stream.tell() == length * actual_dtype.itemsize,
                   "unsafe NPY dtype, shape or payload size")
    # The validated header and byte count are the only inputs to this numeric view.
    return np.frombuffer(payload, dtype=actual_dtype, count=length, offset=stream.tell())


def validate_state(arrays, contexts, manifest):
    users, movies = (arrays[name + ".npy"] for name in ("users", "movies"))
    pointers, indices, data = (arrays[name + ".npy"] for name in ("indptr", "indices", "data"))
    for ids in (users, movies):
        ledger.require(ids[0] > 0 and bool(np.all(ids[1:] > ids[:-1])), "invalid ordered entity mappings")
    ledger.require(pointers[0] == 0 and pointers[-1] == len(data)
                   and bool(np.all(pointers[1:] > pointers[:-1])), "invalid CSR pointers")
    ledger.require(bool(np.all(indices >= 0)) and bool(np.all(indices < len(users)))
                   and len(np.unique(indices)) == len(users), "invalid CSR column indices")
    for start, stop in zip(pointers[:-1], pointers[1:]):
        ledger.require(bool(np.all(indices[start+1:stop] > indices[start:stop-1])),
                       "noncanonical CSR columns")
    ledger.require(bool(np.all(np.isin(data, np.arange(.5, 5.5, .5)))), "invalid or nonfinite rating")
    ledger.require(float(data.sum()) == manifest["identity"]["inputs"]["training_rating_sum"],
                   "training rating sum mismatch")
    ledger.fields(contexts, ledger.PARTITIONS)
    user_ids = set(users.tolist())
    for ids in contexts.values():
        ledger.require(isinstance(ids, list) and all(type(i) is int and i in user_ids for i in ids)
                       and ids == sorted(set(ids)), "invalid inference request contexts")
    counts = Counter(dict(zip(movies.tolist(), np.diff(pointers).tolist())))
    popularity = sorted(counts, key=lambda movie: (-counts[movie], movie))
    signature_view = SimpleNamespace(counts=counts, popularity=popularity)
    # No sparse object is instantiated until the logical state has been checked.
    shape_view = SimpleNamespace(shape=manifest["shape"], data=data, indices=indices, indptr=pointers)
    signatures = train.model_signatures(shape_view, users.tolist(), movies.tolist(), signature_view)
    ledger.require(signatures == manifest["identity"]["model_state"], "model-state fingerprint mismatch")
    return popularity


def read_package(fd, expected_manifest, expected_model):
    started = perf_counter()
    ledger.fingerprint(expected_manifest)
    ledger.require(set(os.listdir(fd)) == FILES | {"manifest.json"}, "unexpected or missing artifact files")
    payload = read_bounded(fd, "manifest.json", MAX_JSON)
    ledger.require(sha256(payload).hexdigest() == expected_manifest, "manifest fingerprint mismatch")
    manifest = parse_json(payload)
    validate_manifest(manifest, expected_model)
    blobs = {}
    for name, descriptor in manifest["files"].items():
        limit = MAX_FILE if name in ARRAYS else MAX_JSON
        blobs[name] = read_bounded(fd, name, limit, expected_size=descriptor["bytes"])
        ledger.require(sha256(blobs[name]).hexdigest() == descriptor["sha256"],
                       f"file checksum mismatch: {name}")
    verified = perf_counter()
    arrays = {name: load_array(blobs[name], dtype, manifest["files"][name]["length"])
              for name, dtype in ARRAYS.items()}
    contexts = parse_json(blobs["contexts.json"])
    popularity = validate_state(arrays, contexts, manifest)
    timings = {"integrity_validation": verified - started, "state_loading": perf_counter() - verified}
    return manifest, arrays, contexts, popularity, timings


def rebuild(manifest, arrays, popularity):
    movies = arrays["movies.npy"].tolist()
    users = arrays["users.npy"].tolist()
    matrix = csr_matrix((arrays["data.npy"], arrays["indices.npy"], arrays["indptr.npy"]),
                        shape=tuple(manifest["shape"]))
    model = baseline.Baselines.__new__(baseline.Baselines)
    config = manifest["configuration"]
    model.config = {**config["model"], **config["evaluation"]}
    model.catalog = movies
    model.history = defaultdict(dict)
    for row, movie in enumerate(movies):
        for index in range(matrix.indptr[row], matrix.indptr[row + 1]):
            model.history[users[matrix.indices[index]]][movie] = float(matrix.data[index])
    model.popularity = popularity
    model.knn = SimpleNamespace(movie_mapper={movie: i for i, movie in enumerate(movies)})
    model.normalized = normalize(matrix)
    return model


def predict(manifest, arrays, contexts, popularity, timings):
    with threadpool_limits(limits=1):
        started = perf_counter()
        model = rebuild(manifest, arrays, popularity)
        reconstructed = perf_counter()
        predictions = {name: baseline.digest([(user, model.rankings(user)) for user in requests])
                       for name, requests in contexts.items()}
        timings["runtime_reconstruction"] = reconstructed - started
        timings["recommendation_generation"] = perf_counter() - reconstructed
    ledger.require(predictions == manifest["identity"]["predictions"], "artifact prediction parity mismatch")
    return predictions


def verify(root, expected_manifest, expected_model):
    root = private_root(root)
    with directory(root / expected_manifest_name(expected_manifest)) as fd:
        manifest, arrays, contexts, popularity, timings = read_package(
            fd, expected_manifest, expected_model
        )
    predictions = predict(manifest, arrays, contexts, popularity, timings)
    return {"artifact_sha256": expected_manifest, "model_identity_sha256": expected_model,
            "source_run": manifest["source_run"], "predictions": predictions,
            "request_counts": {name: len(ids) for name, ids in contexts.items()},
            "shape": manifest["shape"], "nonzero": manifest["nonzero"],
            "rating_sum": float(arrays["data.npy"].sum()), "seconds": timings,
            "file_bytes": {name: row["bytes"] for name, row in manifest["files"].items()}
                          | {"manifest.json": len(canonical(manifest))}}


def expected_manifest_name(fingerprint):
    ledger.fingerprint(fingerprint)
    return f"artifact-{fingerprint}"


def write_file(path, payload):
    with path.open("xb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


def publish(root, report, matrix, users, movies, contexts):
    root = private_root(root)
    ledger.validate_report(report)
    ledger.require(report["status"] == "success" and report["training"]["features_consumed"] == [],
                   "artifact requires successful baseline run with no external features")
    ledger.require(matrix.format == "csr" and list(matrix.shape) == [len(movies), len(users)]
                   and max(matrix.shape) <= MAX_ENTITIES and 0 < matrix.nnz <= MAX_NONZERO,
                   "invalid or oversized CSR state")
    ledger.require(list(matrix.shape) == report["training"]["shape_movie_by_user"],
                   "source run matrix shape mismatch")
    started = perf_counter()
    inputs = {"data.npy": matrix.data, "indices.npy": matrix.indices, "indptr.npy": matrix.indptr,
              "users.npy": users, "movies.npy": movies}
    payloads = {"contexts.json": canonical(contexts)}
    descriptors = {}
    for name, dtype in ARRAYS.items():
        values = np.asarray(inputs[name])
        target = np.dtype(dtype)
        ledger.require(values.ndim == 1 and np.can_cast(values.dtype, target, casting="safe"),
                       "invalid writer numeric type or unsafe conversion")
        stream = BytesIO()
        np.lib.format.write_array(stream, values.astype(target, copy=False),
                                  version=(1, 0), allow_pickle=False)
        payloads[name] = stream.getvalue()
        descriptors[name] = {"dtype": dtype, "length": len(values)}
    for name, payload in payloads.items():
        descriptors.setdefault(name, {}).update(bytes=len(payload), sha256=sha256(payload).hexdigest())
    source = report["source"]
    compatibility = runtime()
    training_hash = source["source_sha256"].get("experiments/ml_engineering/train.py")
    ledger.require(training_hash == compatibility["implementation_sha256"]["train.py"]
                   and report["versions"]["python"] == compatibility["python"]
                   and report["versions"]["packages"] == compatibility["packages"],
                   "source run code or environment differs from artifact runtime")
    ledger.fields(contexts, ledger.PARTITIONS)
    ledger.require(all(isinstance(contexts[name], list)
                       and len(contexts[name]) == report["evaluation"][name]["evaluated_users"]
                       for name in ledger.PARTITIONS), "source run request count mismatch")
    manifest = {"version": VERSION, "format": "csr-npy-v1", "configuration": report["configuration"],
                "identity": report["identity"], "model_identity_sha256": report["identity_sha256"],
                "source_run": {"run_id": report["run_id"], "report_sha256": baseline.digest(report),
                               "revision": source["revision"],
                               "training_source_sha256":
                                   training_hash},
                "compatibility": compatibility, "shape": list(matrix.shape), "nonzero": matrix.nnz,
                "files": descriptors}
    payloads["manifest.json"] = canonical(manifest)
    fingerprint = sha256(payloads["manifest.json"]).hexdigest()
    destination = root / expected_manifest_name(fingerprint)
    serialized = perf_counter()
    with tempfile.TemporaryDirectory(prefix=".staging-", dir=root) as staged:
        staging = Path(staged)
        for name, payload in payloads.items():
            write_file(staging / name, payload)
        written = perf_counter()
        with directory(staging) as fd:
            predict(*read_package(fd, fingerprint, report["identity_sha256"]))
            os.fsync(fd)
        validated = perf_counter()
        with directory(root) as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            ledger.require(not os.path.lexists(destination), "artifact already exists")
            staging.rename(destination)
            os.fsync(fd)
    return {"artifact_sha256": fingerprint, "model_identity_sha256": report["identity_sha256"],
            "source_run": manifest["source_run"], "file_bytes": {name: len(data) for name, data in payloads.items()},
            "seconds": {"serialization": serialized - started, "writing": written - serialized,
                        "publication_validation_and_parity": validated - written}}


def main():
    started = perf_counter()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build")
    build.add_argument("--features", type=Path)
    load = commands.add_parser("verify")
    load.add_argument("--manifest-sha256", required=True)
    load.add_argument("--model-sha256", required=True)
    args = parser.parse_args()
    try:
        root = private_root(args.root)
        if args.command == "build":
            reference = train.read_json(REFERENCE)
            captured = []

            def capture(*state):
                captured.extend(state)

            with tempfile.TemporaryDirectory(prefix="training-", dir=root) as output:
                report = train.run(Path(output), args.features, started, capture=capture)
                ledger.require(report["status"] == "success", report.get("error", "training failed"))
                ledger.require(report["identity"] == reference["identity"]
                               and report["evaluation"] == reference["evaluation"],
                               "reconstructed run differs from Stage 3C")
                result = publish(root, report, *captured)
                result["originating_training_report"] = report
        else:
            result = verify(root, args.manifest_sha256, args.model_sha256)
    except (ValueError, OSError, KeyError, TypeError, OverflowError) as error:
        print(f"Artifact error: {error}", file=sys.stderr)
        return 1
    result["process_rss_high_water_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result["total_before_report_seconds"] = perf_counter() - started
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
