"""Read-only, data-only item-similarity packages for application startup."""

from contextlib import contextmanager
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
import os
from pathlib import Path
import platform
import re
import stat
from datetime import datetime, timedelta

import numpy as np
from scipy.sparse import csr_matrix

from . import model as core

CONTRACT = "movieverse-item-similarity-v2"
FORMAT = "item-csr-npy-v1"
CONFIG = {"metric": "cosine", "algorithm": "brute"}
MAX_ENTITIES = 100_000
MAX_NONZERO = 500_000
MAX_FILE = 8 * 1024 * 1024
MAX_JSON = 128 * 1024
MAX_HEADER = 1024
ARRAYS = {
    "data.npy": "<f8", "indices.npy": "<i4", "indptr.npy": "<i4",
    "users.npy": "<i8", "movies.npy": "<i8",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(value, expected):
    require(isinstance(value, dict) and value.keys() == expected, "invalid artifact fields")


def token(value, expression):
    return isinstance(value, str) and re.fullmatch(expression, value) is not None


def fingerprint(value):
    require(token(value, r"[0-9a-f]{64}"), "invalid SHA-256 fingerprint")


def number(value, minimum, maximum):
    require(type(value) is int and minimum <= value <= maximum, "invalid artifact integer")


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
                          for path in (__file__, core.__file__)},
    }


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def unique_fields(pairs):
    value = dict(pairs)
    require(len(value) == len(pairs), "duplicate JSON field")
    return value


def parse_json(payload):
    try:
        value = json.loads(payload, object_pairs_hook=unique_fields)
        require(canonical(value) == payload, "noncanonical artifact JSON")
    except RecursionError as error:
        raise ValueError("artifact JSON nesting exceeds parser limits") from error
    return value


def read_bounded(directory_fd, name, maximum, *, expected_size=None):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                       and info.st_uid == os.getuid(), "unsafe artifact file")
        require(0 < info.st_size <= maximum
                       and (expected_size is None or info.st_size == expected_size),
                       "artifact file size mismatch or limit exceeded")
        payload = stream.read(info.st_size + 1)
        require(len(payload) == info.st_size, "artifact file changed while reading")
        return payload


@contextmanager
def package_directory(path):
    """Walk absolute directory components without following any symlink."""
    path = Path(path)
    require(path.is_absolute() and path.name and ".." not in path.parts,
            "invalid artifact directory path")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    current = os.open("/", flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=current)
            os.close(current)
            current = child
        info = os.fstat(current)
        require(info.st_uid == os.getuid() and not info.st_mode & 0o077,
                "artifact root must be private and owned by the process user")
        yield current
    finally:
        os.close(current)


def interaction_fingerprint(records):
    """Hash sorted movie/user pairs with positive int64 IDs and half-star floats."""
    rows = []
    keys = set()
    for user, movie, rating in records:
        number(user, 1, 2**63 - 1)
        number(movie, 1, 2**63 - 1)
        require(type(rating) in (int, float) and 0.5 <= rating <= 5 and
                rating * 2 == int(rating * 2), "invalid persisted rating")
        require((user, movie) not in keys, "duplicate persisted interaction")
        require(len(rows) < MAX_NONZERO, "interaction count exceeds loader limit")
        keys.add((user, movie))
        rows.append((user, movie, float(rating)))
    return digest(canonical(sorted(rows, key=lambda row: (row[1], row[0]))))


def load_array(payload, dtype, length):
    stream = BytesIO(payload)
    require(np.lib.format.read_magic(stream) == (1, 0), "unsupported NPY header version")
    shape, fortran, actual_dtype = np.lib.format.read_array_header_1_0(
        stream, max_header_size=MAX_HEADER
    )
    require(not fortran and actual_dtype.str == dtype and not actual_dtype.hasobject
                   and shape == (length,) and len(payload) - stream.tell() == length * actual_dtype.itemsize,
                   "unsafe NPY dtype, shape or payload size")
    # The validated header and byte count are the only inputs to this numeric view.
    return np.frombuffer(payload, dtype=actual_dtype, count=length, offset=stream.tell())


def logical_input(arrays):
    data = arrays["data.npy"]
    columns = arrays["indices.npy"]
    pointers = arrays["indptr.npy"]
    users = arrays["users.npy"]
    movies = arrays["movies.npy"]
    return digest(canonical([
        [int(users[columns[pos]]), int(movie), float(data[pos])]
        for row, movie in enumerate(movies)
        for pos in range(int(pointers[row]), int(pointers[row + 1]))
    ]))


def validate_state(arrays, manifest):
    data, indices, pointers, users, movies = (arrays[name] for name in ARRAYS)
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
    fingerprint(expected)
    payload = read_bounded(fd, "manifest.json", MAX_JSON)
    require(digest(payload) == expected, "untrusted manifest fingerprint")
    manifest = parse_json(payload)
    fields(manifest, {"version", "format", "contract", "configuration", "runtime", "source",
                      "interaction_sha256", "state_sha256", "shape", "nonzero", "files", "migration"})
    number(manifest["version"], 2, 2)
    require(manifest["format"] == FORMAT and manifest["contract"] == CONTRACT,
            "incompatible item artifact contract")
    require(manifest["configuration"] == CONFIG and manifest["runtime"] == runtime(),
            "incompatible item artifact runtime or configuration")
    source = manifest["source"]
    fields(source, {"dataset", "execution", "revision"})
    require(token(source["dataset"], r"[a-z0-9][a-z0-9._-]{0,79}")
            and token(source["execution"], r"[0-9a-f]{32}")
            and token(source["revision"], r"[0-9a-f]{40}|[0-9a-f]{64}"), "invalid source provenance")
    migration = manifest["migration"]
    fields(migration, {"execution", "parent_sha256", "revision", "published_at", "tool_sha256"})
    fingerprint(migration["parent_sha256"])
    fingerprint(migration["tool_sha256"])
    require(token(migration["execution"], r"[0-9a-f]{32}")
            and migration["execution"] != source["execution"]
            and token(migration["revision"], r"[0-9a-f]{40}|[0-9a-f]{64}"),
            "invalid migration provenance")
    timestamp = migration["published_at"]
    require(isinstance(timestamp, str) and datetime.fromisoformat(timestamp).utcoffset() == timedelta(0),
            "migration timestamp must be UTC")
    fingerprint(manifest["interaction_sha256"])
    shape = manifest["shape"]
    require(isinstance(shape, list) and len(shape) == 2, "invalid matrix shape")
    for extent in shape:
        number(extent, 1, MAX_ENTITIES)
    nonzero = manifest["nonzero"]
    number(nonzero, 1, min(MAX_NONZERO, shape[0] * shape[1]))
    require(set(os.listdir(fd)) == {*ARRAYS, "manifest.json"}, "unexpected artifact inventory")
    files = manifest["files"]
    fields(files, set(ARRAYS))
    require(manifest["state_sha256"] == digest(canonical([shape, files])), "state digest mismatch")
    payloads = {}
    for name, descriptor in files.items():
        fields(descriptor, {"bytes", "sha256"})
        number(descriptor["bytes"], 1, MAX_FILE)
        payloads[name] = read_bounded(fd, name, MAX_FILE,
                                              expected_size=descriptor["bytes"])
        require(digest(payloads[name]) == descriptor["sha256"], "artifact file checksum mismatch")
    lengths = {"users.npy": shape[1], "movies.npy": shape[0], "indptr.npy": shape[0] + 1,
               "indices.npy": nonzero, "data.npy": nonzero}
    arrays = {name: load_array(payloads[name], dtype, lengths[name])
              for name, dtype in ARRAYS.items()}
    validate_state(arrays, manifest)
    return manifest, arrays



def load(root, expected, *, population_sha256=None):
    """Validate the pinned package and reconstruct the original cosine estimator."""
    fingerprint(expected)
    with package_directory(root) as parent:
        fd = os.open(f"artifact-{expected}", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                     dir_fd=parent)
        try:
            info = os.fstat(fd)
            require(info.st_uid == os.getuid() and not info.st_mode & 0o077,
                    "artifact package must be private and owned by the process user")
            manifest, arrays = read_package(fd, expected)
        finally:
            os.close(fd)
    if population_sha256 is not None:
        require(manifest["interaction_sha256"] == population_sha256,
                "artifact interaction population differs from persisted ratings")
    recommender = core.MovieRecommender()
    recommender.movie_matrix = csr_matrix(
        (arrays["data.npy"], arrays["indices.npy"], arrays["indptr.npy"]),
        shape=tuple(manifest["shape"]),
    )
    recommender.movie_mapper = {int(movie): row for row, movie in enumerate(arrays["movies.npy"])}
    recommender.movie_inverse_mapper = {row: movie for movie, row in recommender.movie_mapper.items()}
    recommender.model.fit(recommender.movie_matrix)
    recommender.is_trained = True
    return recommender, manifest
