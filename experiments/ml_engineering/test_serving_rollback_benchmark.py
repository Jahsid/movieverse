"""Unit checks and guarded restart rollback using two real synthetic releases."""
import json
import os
from shutil import copytree
from tempfile import TemporaryDirectory

import pytest

from app.recommender import serving_artifact as serving
from experiments.ml_engineering import item_artifact as legacy
from experiments.ml_engineering.migrate_item_artifact import migrate
from experiments.ml_engineering.serving_benchmark import summarize, summarize_pairs, summarize_requests
from experiments.ml_engineering.test_item_http_parity import CATALOG, ROWS, database
from experiments.ml_engineering.test_serving_reliability import REQUESTS, alter_manifest, reject
from experiments.ml_engineering.test_serving_startup import configure, observe


def test_nearest_rank_and_first_request_boundary():
    assert summarize(range(1, 21)) == {
        "n": 20, "min": 1, "median": 10.5, "max": 20, "mean": 10.5, "p95": 19}
    observations = [{"group": group, "seconds": 1}
                    for group, count in (("rated_200", 90), ("unrated_200", 3), ("unknown_404", 3))
                    for _ in range(count)]
    observations[0]["seconds"] = 99
    assert summarize_requests(observations)["rated_200"]["n"] == 89
    assert summarize_requests(observations)["rated_200"]["max"] == 1
    with pytest.raises(ValueError, match="expected 96"):
        summarize_requests(observations[:-1])


def test_failed_worker_is_not_aggregated():
    records = [{"mode": mode, "status": "passed", "returncode": 0}
               for mode in ("fit", "artifact", "artifact", "fit", "fit", "artifact")]
    records[2]["returncode"] = 1
    with pytest.raises(ValueError, match="failed benchmark"):
        summarize_pairs(records)
    with pytest.raises(ValueError, match="execution order"):
        summarize_pairs(records[::-1])


@pytest.mark.skipif(
    os.environ.get("DATABASE_URL") != "sqlite://"
    or os.environ.get("MOVIEVERSE_RUN_POSTGRES_INTEGRATION") != "0"
    or not os.environ.get("MOVIEVERSE_INTEGRATION_ROOT"),
    reason="requires guarded SQLite launcher",
)
def test_two_version_rollback_and_rejected_targets(monkeypatch, tmp_path):
    with TemporaryDirectory(prefix="movieverse-3g4-", dir="/tmp") as parent:
        _, parent_sha, _, _ = legacy.publish(parent, ROWS, "synthetic-rollback")
        root = tmp_path / "verified"
        root.mkdir(mode=0o700)
        release_a = migrate(parent, parent_sha, root)
        release_b = migrate(parent, parent_sha, root)
    a, b = release_a["manifest_sha256"], release_b["manifest_sha256"]
    assert a != b
    ma, mb = release_a["manifest"], release_b["manifest"]
    assert ma["source"] == mb["source"] and ma["files"] == mb["files"]
    assert ma["state_sha256"] == mb["state_sha256"]
    assert ma["migration"]["execution"] != mb["migration"]["execution"]
    verified = []
    load = serving.load

    def observe_loaded(root, sha, **kwargs):
        model, manifest = load(root, sha, **kwargs)
        verified.append((sha, manifest["migration"]["execution"]))
        return model, manifest

    monkeypatch.setattr(serving, "load", observe_loaded)
    with database(CATALOG, ROWS) as (factory, events, options):
        responses = []
        for sha in (a, b, a):
            configure(monkeypatch, root, sha)
            responses.append(observe(monkeypatch, factory, events, options, REQUESTS)[0])
        assert responses[0] == responses[1] == responses[2]
        assert verified == [(a, ma["migration"]["execution"]), (b, mb["migration"]["execution"]),
                            (a, ma["migration"]["execution"])]
        for failure in ("missing", "corrupted", "digest", "runtime", "implementation", "population"):
            failing = tmp_path / failure
            failing.mkdir(mode=0o700)
            target = failing / f"artifact-{b}"
            expected = b
            if failure not in ("missing", "population"):
                copytree(root / target.name, target)
                if failure == "corrupted":
                    file = target / "data.npy"
                    data = file.read_bytes()
                    file.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
                elif failure == "digest":
                    expected = "0" * 64
                    target.rename(failing / f"artifact-{expected}")
                elif failure == "runtime":
                    expected = alter_manifest(target, lambda m: m["runtime"].update(python="3.14.2"))
                else:
                    expected = alter_manifest(target, lambda m: m["runtime"]["source_sha256"]
                                              .update({"serving_artifact.py": "0" * 64}))
            if failure == "population":
                configure(monkeypatch, root, b)
                with database(CATALOG, [(1, 10, 4.5), *ROWS[1:]]) as (changed, recorded, _):
                    reject(monkeypatch, changed, recorded)
            else:
                configure(monkeypatch, failing, expected)
                events.clear()
                reject(monkeypatch, factory, events)
            configure(monkeypatch, root, a)
            assert observe(monkeypatch, factory, events, options, REQUESTS)[0] == responses[0]
        assert verified[3:] == [verified[0]] * 6
    print("ROLLBACK_EVIDENCE", json.dumps({
        "a": a, "b": b, "a_migration": ma["migration"], "b_migration": mb["migration"],
        "source": ma["source"], "state": ma["state_sha256"],
        "sequence": ["A", "B", "A"], "invalid_targets": 6, "recovered_valid_restarts": 6,
    }))
