from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from threading import Barrier
import json
import sqlite3
import subprocess
import sys
import tempfile

import pytest

from experiments.ml_engineering import artifacts, ledger, registry, test_artifacts
from experiments.ml_engineering.baseline import digest


@pytest.fixture
def paths():
    with (tempfile.TemporaryDirectory(prefix="movieverse-3e-", dir="/tmp") as artifact,
          tempfile.TemporaryDirectory(prefix="movieverse-3d-", dir="/tmp") as tracking,
          tempfile.TemporaryDirectory(prefix="movieverse-3f-", dir="/tmp") as registry_dir):
        yield Path(artifact), Path(tracking) / "ledger.sqlite3", Path(registry_dir) / "registry.sqlite3"


def publish_fixture(paths, sequence):
    root, tracking, _ = paths
    report, matrix, users, movies, contexts = test_artifacts.state.__wrapped__()
    report["run_id"] = f"{sequence:032x}"
    report["source"]["revision"] = "0" * 40
    published = artifacts.publish(root, report, matrix, users, movies, contexts)
    artifact_sha, model_sha = published["artifact_sha256"], published["model_identity_sha256"]
    receipt = artifacts.verify(root, artifact_sha, model_sha)
    with ledger.open_ledger(tracking) as db:
        ledger.register(db, "synthetic", report, digest(report))
        record = ledger.get_run(db, report["run_id"])
    return root, artifact_sha, model_sha, record, digest(report), receipt, digest(receipt)


@pytest.fixture
def packages(paths):
    return publish_fixture(paths, 1), publish_fixture(paths, 2), publish_fixture(paths, 3)


def register(db, version, package):
    return registry.register(db, "baseline", version, "Synthetic baseline", "synthetic", *package)


def approve(db, version):
    registry.lifecycle(db, "baseline", version, "validated", "structural and lineage checks")
    registry.lifecycle(db, "baseline", version, "approved", "synthetic local approval")


def select(db, version, revision, operation="promote"):
    return registry.transition(db, "baseline", "offline", version, revision, operation, "fixture")


def test_schema_and_safe_path(paths):
    _, _, path = paths
    with registry.open_registry(path) as db:
        assert db.execute("PRAGMA application_id").fetchone()[0] == registry.APPLICATION_ID
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        db.execute("PRAGMA user_version = 99")
    with pytest.raises(ValueError, match="unsupported registry schema"):
        with registry.open_registry(path):
            pass
    with pytest.raises(ValueError, match="private"):
        registry.safe_path(path.parent / "ledger.sqlite3")


def test_immutable_idempotent_registration_and_lineage(paths, packages):
    with registry.open_registry(paths[2]) as db:
        one, two, _ = packages
        assert register(db, "v1", one)
        assert not register(db, "v1", one)
        with pytest.raises(ValueError, match="another version"):
            register(db, "different-label", one)
        with pytest.raises(ValueError, match="immutable version conflict"):
            register(db, "v1", two)
        bad = list(two)
        bad[4] = "0" * 64
        with pytest.raises(ValueError, match="untrusted ledger"):
            register(db, "untrusted-run", bad)
        bad = list(two)
        bad[3] = one[3]
        bad[4] = one[4]
        with pytest.raises(ValueError, match="source-run provenance"):
            register(db, "wrong-run", bad)
        bad = list(two)
        bad[1] = "../escape"
        with pytest.raises(ValueError, match="SHA-256"):
            register(db, "unknown", bad)
        bad = list(two)
        bad[-1] = "0" * 64
        with pytest.raises(ValueError, match="untrusted prediction"):
            register(db, "bad-proof", bad)
        assert [row["version"] for row in registry.listing(db, "baseline")] == ["v1"]
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("UPDATE versions SET artifact_sha256='changed'")


def test_lifecycle_and_fresh_process_rollback(paths, packages):
    one, two, three = packages
    with registry.open_registry(paths[2]) as db:
        register(db, "v1", one)
        with pytest.raises(ValueError, match="invalid lifecycle"):
            registry.lifecycle(db, "baseline", "v1", "approved", "skip validation")
        assert select(db, "v1", 0)["checks"]["rejection"] == "version lacks explicit local approval"
        approve(db, "v1")
        assert select(db, "v1", 0)["revision"] == 1
        register(db, "v2", two)
        approve(db, "v2")
        assert select(db, "v2", 1)["active_version"] == "v2"
        register(db, "v3", three)
        approve(db, "v3")
        assert select(db, "v3", 2, "rollback")["outcome"] == "rejected"
        assert select(db, "v1", 1)["checks"]["rejection"] == "stale pointer revision"
        with pytest.raises(ValueError, match="active version"):
            registry.lifecycle(db, "baseline", "v2", "retired", "still active")
    fresh = subprocess.run([sys.executable, "-B", "-m", "experiments.ml_engineering.registry",
                            "--db", str(paths[2]), "resolve", "baseline"], check=True,
                           capture_output=True, text=True, timeout=20)
    assert json.loads(fresh.stdout)["result"]["version"] == "v2"
    with registry.open_registry(paths[2]) as db:
        result = select(db, "v1", 2, "rollback")
        assert result["active_version"] == "v1" and result["revision"] == 3
        events = registry.history(db, "baseline", "offline")
        assert [(row["operation"], row["target_version"]) for row in events
                if row["outcome"] == "success"] == [("promote", "v1"), ("promote", "v2"), ("rollback", "v1")]
        registry.lifecycle(db, "baseline", "v2", "retired", "superseded")
        assert select(db, "v2", 3, "rollback")["outcome"] == "rejected"
        assert registry.resolve(db, "baseline", "offline")["revision"] == 3
        logical = ledger.canonical(registry.listing(db, "baseline"))
    with registry.open_registry(paths[2]) as db:
        assert ledger.canonical(registry.listing(db, "baseline")) == logical


def test_rollback_cannot_borrow_another_alias_history(paths):
    one = publish_fixture(paths, 1)
    two = publish_fixture(paths, 2)
    with registry.open_registry(paths[2]) as db:
        for version, package in (("v1", one), ("v2", two)):
            assert register(db, version, package)
            approve(db, version)
        other = registry.transition(db, "baseline", "preview", "v1", 0, "promote", "fixture")
        assert other["outcome"] == select(db, "v2", 0)["outcome"] == "success"
        result = select(db, "v1", 1, "rollback")
        assert result["outcome"] == "rejected"
        assert result["revision"] == 1 and result["active_version"] == "v2"
        assert result["checks"]["rejection"] == "rollback requires a previously active version for this alias"
    with registry.open_registry(paths[2]) as db:
        assert registry.resolve(db, "baseline", "offline")["version"] == "v2"
        assert registry.resolve(db, "baseline", "offline")["revision"] == 1
        assert registry.resolve(db, "baseline", "preview")["version"] == "v1"
        assert [entry["outcome"] for entry in registry.history(db, "baseline", "offline")] == [
            "success", "rejected",
        ]


@pytest.mark.parametrize("damage", ["missing", "corrupt", "runtime"])
def test_artifact_revalidation_blocks_rollback(paths, packages, monkeypatch, damage):
    one, two, _ = packages
    with registry.open_registry(paths[2]) as db:
        for n, pack in (("v1", one), ("v2", two)):
            assert register(db, n, pack)
            approve(db, n)
        select(db, "v1", 0)
        select(db, "v2", 1)
        data = one[0] / artifacts.expected_manifest_name(one[1]) / "data.npy"
        with monkeypatch.context() as change:
            if damage == "missing":
                data.unlink()
            elif damage == "corrupt":
                original = bytearray(data.read_bytes())
                original[-1] ^= 1
                data.write_bytes(original)
            else:
                runtime = artifacts.runtime
                change.setattr(artifacts, "runtime", lambda: runtime() | {"python": "0"})
            result = select(db, "v1", 2, "rollback")
            assert result["outcome"] == "rejected" and result["revision"] == 2
            assert result["checks"]["rejection"]
        assert registry.resolve(db, "baseline", "offline")["version"] == "v2"


def test_concurrent_compare_and_swap(paths, packages):
    with registry.open_registry(paths[2]) as db:
        for i, package in enumerate(packages, 1):
            register(db, f"v{i}", package)
            approve(db, f"v{i}")
        select(db, "v1", 0)
    barrier = Barrier(2, timeout=5)

    def contender(version):
        barrier.wait()
        with registry.open_registry(paths[2]) as db:
            return select(db, version, 1)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(contender, ("v2", "v3")))
    assert sorted(x["outcome"] for x in results) == ["rejected", "success"]
    assert next(x for x in results if x["outcome"] == "rejected")["checks"]["rejection"] == "stale pointer revision"
    with registry.open_registry(paths[2]) as db:
        assert registry.resolve(db, "baseline", "offline")["revision"] == 2
        assert sum(event["outcome"] == "success" for event in registry.history(db, "baseline", "offline")) == 2


def test_interruption_after_alias_update_rolls_back_history(paths, packages):
    with registry.open_registry(paths[2]) as db:
        for i, package in enumerate(packages[:2], 1):
            register(db, f"v{i}", package)
            approve(db, f"v{i}")
        select(db, "v1", 0)
    code = """import os,sys
from experiments.ml_engineering import registry
with registry.open_registry(sys.argv[1]) as db:
    result=registry.transition(db,'baseline','offline','v2',1,'promote','interruption fixture')
    assert result['outcome']=='success'
    os._exit(47)
"""
    interrupted = subprocess.run([sys.executable, "-B", "-c", code, str(paths[2])], timeout=20)
    assert interrupted.returncode == 47
    with registry.open_registry(paths[2]) as db:
        assert registry.resolve(db, "baseline", "offline")["version"] == "v1"
        assert len(registry.history(db, "baseline", "offline")) == 1


def test_evaluation_contract_is_bound_at_registration(paths, packages):
    root, tracking, path = paths
    report, matrix, users, movies, contexts = test_artifacts.state.__wrapped__()
    report["run_id"] = "f" * 32
    # A different documented evaluation protocol can share ranking outputs on this fixture.
    report["configuration"]["evaluation"]["minimum_history"] = 2
    report["identity"]["configuration_sha256"] = digest(report["configuration"])
    report["identity_sha256"] = digest(report["identity"])
    result = artifacts.publish(root, report, matrix, users, movies, contexts)
    a, m = result["artifact_sha256"], result["model_identity_sha256"]
    receipt = artifacts.verify(root, a, m)
    with ledger.open_ledger(tracking) as db:
        ledger.register(db, "synthetic", report)
        record = ledger.get_run(db, report["run_id"])
    with registry.open_registry(path) as db:
        register(db, "v1", packages[0])
        with pytest.raises(ValueError, match="incompatible .*evaluation contract"):
            register(db, "v2", (root, a, m, record, digest(report), receipt, digest(receipt)))
