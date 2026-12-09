from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import os
import subprocess
import sys

import numpy as np
import pytest
from scipy.sparse import csr_matrix

from experiments.ml_engineering import artifacts, baseline, train


@pytest.fixture
def scratch():
    import tempfile

    with tempfile.TemporaryDirectory(prefix="movieverse-3e-", dir="/tmp") as root:
        yield artifacts.Path(root)


@pytest.fixture
def state():
    retained = train.read_json(artifacts.REFERENCE)
    report = {key: value for key, value in retained.items() if key != "verification"}
    report["run_id"] = "1" * 32
    compatible = artifacts.runtime()
    report["versions"].update(python=compatible["python"], packages=compatible["packages"])
    report["source"]["source_sha256"]["experiments/ml_engineering/train.py"] = (
        compatible["implementation_sha256"]["train.py"]
    )
    report["configuration"]["inputs"].update(training_rows=3, training_rating_sum=12.0)
    report["configuration"]["evaluation"]["minimum_history"] = 1
    matrix = csr_matrix([[5.0, 0.0], [4.0, 0.0], [0.0, 3.0]])
    users, movies = [10, 20], [1, 2, 3]
    arrays = {"data.npy": matrix.data, "indices.npy": matrix.indices, "indptr.npy": matrix.indptr,
              "users.npy": np.array(users), "movies.npy": np.array(movies)}
    model = artifacts.rebuild({"configuration": report["configuration"], "shape": [3, 2]},
                              arrays, [1, 2, 3])
    protocol = model.config
    contexts = {"validation": [10], "test": [20]}
    report["evaluation"] = {
        "validation": baseline.evaluate(model, [baseline.Rating(10, 3, 5.0, 20)], protocol),
        "test": baseline.evaluate(model, [baseline.Rating(20, 1, 4.0, 30)], protocol),
    }
    report["identity"] = {
        "configuration_sha256": baseline.digest(report["configuration"]),
        "inputs": report["configuration"]["inputs"],
        "model_state": train.model_signatures(matrix, users, movies, model_with_counts(model)),
        "predictions": {name: result["ranking_sha256"] for name, result in report["evaluation"].items()},
    }
    report["identity_sha256"] = baseline.digest(report["identity"])
    report["training"].update(shape_movie_by_user=[3, 2], nonzero=3, rating_sum=12.0,
                              csr_bytes=52, dense_equivalent_bytes=48)
    return report, matrix, users, movies, contexts


def model_with_counts(model):
    model.counts = {movie: 1 for movie in model.catalog}
    return model


def package(root, result):
    return root / f"artifact-{result['artifact_sha256']}"


def resign(path, manifest):
    raw = artifacts.canonical(manifest)
    (path / "manifest.json").write_bytes(raw)
    checksum = sha256(raw).hexdigest()
    path.rename(path.parent / f"artifact-{checksum}")
    return checksum


def test_exact_fresh_process_round_trip(scratch, state):
    result = artifacts.publish(scratch, *state)
    script = '''
from pathlib import Path
import builtins, json, sys
from experiments.ml_engineering import artifacts
original = builtins.open
def guarded(path, *args, **kwargs):
    if isinstance(path, (str, Path)) and str(path).endswith(".csv"):
        raise AssertionError("raw CSV access")
    return original(path, *args, **kwargs)
builtins.open = guarded
import io
io.open = guarded
print(json.dumps(artifacts.verify(Path(sys.argv[1]), sys.argv[2], sys.argv[3])))
'''
    child = subprocess.run([sys.executable, "-B", "-c", script, str(scratch),
                            result["artifact_sha256"], result["model_identity_sha256"]],
                           check=True, capture_output=True, text=True, timeout=30,
                           env={**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"})
    observed = json.loads(child.stdout)
    assert observed["predictions"] == state[0]["identity"]["predictions"]
    assert observed["model_identity_sha256"] == state[0]["identity_sha256"]
    assert observed["source_run"]["report_sha256"] == baseline.digest(state[0])
    assert observed["request_counts"] == {"validation": 1, "test": 1}
    assert observed["nonzero"] == 3 and observed["rating_sum"] == 12
    assert observed["file_bytes"] == result["file_bytes"]


@pytest.mark.parametrize("part", ["missing", "extra", "corrupt", "symlink"])
def test_artifact_file_safety(scratch, state, part):
    result = artifacts.publish(scratch, *state)
    path = package(scratch, result)
    target = path / "data.npy"
    if part == "extra":
        (path / "extra").touch()
    elif part in ("missing", "symlink"):
        target.unlink()
        if part == "symlink":
            target.symlink_to("/dev/null")
    else:
        blob = bytearray(target.read_bytes())
        blob[-1] ^= 1
        target.write_bytes(blob)
    with pytest.raises((ValueError, OSError)):
        artifacts.verify(scratch, result["artifact_sha256"], result["model_identity_sha256"])


@pytest.mark.parametrize("change", [
    lambda m: m.pop("shape"),
    lambda m: m.update(version=2),
    lambda m: m.update(format="archive"),
    lambda m: m.update(shape=[10**9, 10**9]),
    lambda m: m["files"]["data.npy"].update(dtype="|O"),
    lambda m: m["files"]["data.npy"].update(bytes=10**9),
    lambda m: m["compatibility"].update(python="0.0"),
    lambda m: m["files"].update({"../escape.npy": {}}),
    lambda m: m["source_run"].update(run_id="invalid"),
    lambda m: m["source_run"].update(training_source_sha256="0" * 64),
])
def test_internally_invalid_manifest_with_valid_checksum(scratch, state, change):
    result = artifacts.publish(scratch, *state)
    path = package(scratch, result)
    manifest = json.loads((path / "manifest.json").read_bytes())
    change(manifest)
    checksum = resign(path, manifest)
    with pytest.raises(ValueError):
        artifacts.verify(scratch, checksum, result["model_identity_sha256"])


@pytest.mark.parametrize("name,values", [
    ("data.npy", [float("inf"), 4., 3.]),
    ("indices.npy", [0, 0, 20]),
    ("indptr.npy", [0, 1, 1, 3]),
    ("users.npy", [10, 10]),
    ("movies.npy", [3, 2, 1]),
])
def test_state_validation_after_integrity_checks(scratch, state, name, values):
    result = artifacts.publish(scratch, *state)
    path = package(scratch, result)
    manifest = json.loads((path / "manifest.json").read_bytes())
    stream = BytesIO()
    np.lib.format.write_array(stream, np.array(values, dtype=artifacts.ARRAYS[name]), version=(1, 0),
                              allow_pickle=False)
    raw = stream.getvalue()
    (path / name).write_bytes(raw)
    manifest["files"][name].update(bytes=len(raw), sha256=sha256(raw).hexdigest())
    checksum = resign(path, manifest)
    with pytest.raises(ValueError, match="invalid"):
        artifacts.verify(scratch, checksum, result["model_identity_sha256"])


def test_object_array_and_oversized_header_shape():
    payload = BytesIO()
    np.lib.format.write_array_header_1_0(payload, {"descr": "|O", "fortran_order": False, "shape": (1,)})
    payload.write(b"not interpreted")
    with pytest.raises(ValueError, match="unsafe NPY"):
        artifacts.load_array(payload.getvalue(), "<f8", 1)
    payload = BytesIO()
    np.lib.format.write_array_header_1_0(payload, {
        "descr": "<f8", "fortran_order": False, "shape": (10**12,)
    })
    with pytest.raises(ValueError, match="unsafe NPY"):
        artifacts.load_array(payload.getvalue(), "<f8", 1)


def test_publication_failure_and_conflict(scratch, state, monkeypatch):
    writer = artifacts.write_file

    def interrupted(path, payload):
        if path.name == "manifest.json":
            raise OSError("simulated interruption")
        writer(path, payload)

    with monkeypatch.context() as changes:
        changes.setattr(artifacts, "write_file", interrupted)
        with pytest.raises(OSError, match="interruption"):
            artifacts.publish(scratch, *state)
    assert list(scratch.iterdir()) == []
    result = artifacts.publish(scratch, *state)
    original = (package(scratch, result) / "manifest.json").read_bytes()
    with pytest.raises(ValueError, match="already exists"):
        artifacts.publish(scratch, *state)
    assert (package(scratch, result) / "manifest.json").read_bytes() == original


def test_untrusted_identity_and_unsafe_root(scratch, state):
    result = artifacts.publish(scratch, *state)
    with pytest.raises(ValueError, match="model identity"):
        artifacts.verify(scratch, result["artifact_sha256"], "0" * 64)
    with pytest.raises(ValueError, match="SHA-256"):
        artifacts.verify(scratch, "../outside", result["model_identity_sha256"])
    with pytest.raises(ValueError, match="private"):
        artifacts.publish(scratch / "..", *state)


def test_state_mismatch_refuses_publication(scratch, state):
    report, matrix, users, movies, contexts = state
    altered = deepcopy(report)
    altered["identity"]["model_state"]["csr_sha256"] = "0" * 64
    altered["identity_sha256"] = baseline.digest(altered["identity"])
    with pytest.raises(ValueError, match="model-state fingerprint mismatch"):
        artifacts.publish(scratch, altered, matrix, users, movies, contexts)
    assert list(scratch.iterdir()) == []


def test_writer_rejects_misbound_run_and_contexts(scratch, state):
    report, matrix, users, movies, contexts = state
    altered = deepcopy(report)
    altered["source"]["source_sha256"]["experiments/ml_engineering/train.py"] = "0" * 64
    with pytest.raises(ValueError, match="source run code"):
        artifacts.publish(scratch, altered, matrix, users, movies, contexts)
    with pytest.raises(ValueError, match="request count"):
        artifacts.publish(scratch, report, matrix, users, movies, {**contexts, "test": []})
    with pytest.raises(ValueError, match="prediction parity"):
        artifacts.publish(scratch, report, matrix, users, movies, {**contexts, "test": [10]})
    assert list(scratch.iterdir()) == []
