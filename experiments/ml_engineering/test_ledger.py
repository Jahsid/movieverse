from copy import deepcopy
import json
import sqlite3

import pytest

from experiments.ml_engineering import ledger
from experiments.ml_engineering.baseline import ROOT, digest


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "movieverse-3d-test"
    path.mkdir(mode=0o700)
    return path / "ledger.sqlite3"


@pytest.fixture
def report():
    evidence = json.loads((ROOT / "docs/benchmark_results/stage3c_training.json").read_text())
    evidence.pop("verification")
    return evidence


def resign(report):
    report["identity"]["configuration_sha256"] = digest(report["configuration"])
    report["identity"]["inputs"] = deepcopy(report["configuration"]["inputs"])
    report["identity_sha256"] = digest(report["identity"])


def test_schema_indexes_and_unknown_version(db_path):
    with ledger.open_ledger(db_path) as db:
        indexes = {row["name"] for row in db.execute("PRAGMA index_list(runs)")}
        assert {"runs_dataset", "runs_training", "runs_evaluation", "runs_model_identity"} <= indexes
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        db.execute("PRAGMA user_version = 9")
    with pytest.raises(ValueError, match="unsupported ledger schema"):
        with ledger.open_ledger(db_path):
            pass


def test_register_idempotence_restart_and_conflict(db_path, report):
    with ledger.open_ledger(db_path) as db:
        with pytest.raises(ValueError, match="integrity fingerprint"):
            ledger.register(db, "baseline", report, "0" * 64)
        assert ledger.register(db, "baseline", report, digest(report))
        assert not ledger.register(db, "baseline", report)
    with ledger.open_ledger(db_path) as db:
        saved = ledger.get_run(db, report["run_id"])
        assert saved["report"] == report
        assert saved["started_utc"] is saved["ended_utc"] is None
        assert saved["report_sha256"] == digest(report)
        assert ledger.experiments(db) == [{"experiment_id": "baseline", "runs": 1}]
        with pytest.raises(ValueError, match="run ID conflict"):
            ledger.register(db, "other-experiment", report)
        report["runtime"]["total_before_write_seconds"] += 1
        with pytest.raises(ValueError, match="run ID conflict"):
            ledger.register(db, "baseline", report)
        assert ledger.get_run(db, saved["run_id"]) == saved


@pytest.mark.parametrize("mutate,expected", [
    (lambda r: r.update(report_version=7), "out of range"),
    (lambda r: r.pop("configuration"), "unsupported report fields"),
    (lambda r: r["identity"]["model_state"].update(csr_sha256="invalid"), "SHA-256"),
    (lambda r: r.update(identity_sha256="0" * 64), "model identity"),
    (lambda r: r["evaluation"]["test"].update(evaluated_users=10), "cohort counts"),
    (lambda r: r["evaluation"]["test"]["models"]["knn"]["5"].update(ndcg=1.1), "out of range"),
    (lambda r: r["evaluation"]["test"]["models"]["knn"]["5"].update(ndcg=float("nan")), "out of range"),
    (lambda r: r["runtime"]["seconds"].update(feature_validation=-1), "out of range"),
    (lambda r: r.update(started_utc="2026-01-01T00:00:00+00:00"), "both be present"),
])
def test_invalid_reports(report, mutate, expected):
    mutate(report)
    with pytest.raises(ValueError, match=expected):
        ledger.validate_report(report)


def test_model_parameter_differences_compare_and_partitions_are_isolated(report):
    other = deepcopy(report)
    other["run_id"] = "1" * 32
    other["configuration"]["model"]["knn_seeds"] = 3
    resign(other)
    other["evaluation"]["test"]["models"]["knn"]["5"]["ndcg"] = .5
    ledger.validate_report(other)
    result = ledger.compare(report, other, "test")
    assert result["kind"] == "comparable"
    assert result["right_minus_left"]["knn"]["5"]["ndcg"] == .5
    assert ledger.compare(report, other, "validation")["right_minus_left"]["knn"]["5"]["ndcg"] == 0


def test_repeated_execution_and_incompatible_contract(report):
    other = deepcopy(report)
    other["run_id"] = "1" * 32
    assert ledger.compare(report, other, "validation")["kind"] == "repeated_execution"
    other["configuration"]["evaluation"]["relevant_rating"] = 4.5
    other["configuration"]["inputs"]["dataset_manifest_sha256"] = "2" * 64
    resign(other)
    ledger.validate_report(other)
    with pytest.raises(ValueError, match="dataset_manifest_sha256, relevant_rating"):
        ledger.compare(report, other, "validation")


@pytest.mark.parametrize("error,category", [
    ("unsupported training configuration", "configuration"),
    ("training configuration changes the frozen baseline", "configuration"),
    ("dataset manifest fingerprint mismatch", "dataset_fingerprint"),
    ("users feature artifact fingerprint mismatch", "feature_integrity"),
    ("feature manifest fingerprint or provenance mismatch", "feature_integrity"),
])
def test_failure_diagnostics_are_sanitized(db_path, error, category):
    report = {"run_id": "3" * 32, "status": "failure", "error_type": "ValueError",
              "error": error + " /private/location?secret=test",
              "runtime": {"seconds": {}, "total_before_write_seconds": .01,
                          "process_rss_high_water_kib": 1024}}
    with ledger.open_ledger(db_path) as db:
        assert ledger.register(db, "failure-fixtures", report)
        assert not ledger.register(db, "failure-fixtures", report)
        record = ledger.get_run(db, report["run_id"])
        assert record["report"]["error_category"] == category
        assert "secret" not in json.dumps(record)
        assert ledger.history(db, status="success") == []
        assert len(ledger.history(db, status="failure")) == 1
        with pytest.raises(ValueError, match="must be successful"):
            ledger.compare(record["report"], record["report"], "test")


def test_transaction_rollback_and_deterministic_history(db_path, report):
    with ledger.open_ledger(db_path):
        pass
    with pytest.raises(RuntimeError):
        with ledger.open_ledger(db_path) as db:
            ledger.register(db, "baseline", report)
            raise RuntimeError("interrupt fixture")
    with ledger.open_ledger(db_path) as db:
        assert ledger.history(db) == []
        other = {**report, "run_id": "1" * 32}
        for item in (report, other):
            assert ledger.register(db, "baseline", item)
        rows = ledger.history(db, model=report["configuration"]["model"]["id"],
                              dataset=report["configuration"]["inputs"]["dataset_manifest_sha256"],
                              identity=report["identity_sha256"], status="success")
        assert [r["run_id"] for r in rows] == sorted([report["run_id"], other["run_id"]])
        expected = ledger.canonical(rows)
    with ledger.open_ledger(db_path) as db:
        assert ledger.canonical(ledger.history(db)) == expected
        db.execute("UPDATE runs SET report_json = '{}' WHERE run_id = ?", (report["run_id"],))
        with pytest.raises(ValueError, match="stored report integrity"):
            ledger.get_run(db, report["run_id"])


def test_safe_paths_refuse_symlink_and_foreign_database(db_path, tmp_path):
    with pytest.raises(ValueError, match="scratch directory"):
        ledger.safe_path(tmp_path / "ledger.sqlite3")
    target = tmp_path / "outside"
    target.write_text("untouched")
    db_path.symlink_to(target)
    with pytest.raises(ValueError, match="unsafe ledger"):
        ledger.safe_path(db_path)
    db_path.unlink()
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE unrelated (id INTEGER)")
    with pytest.raises(ValueError, match="nonempty database"):
        with ledger.open_ledger(db_path):
            pass
    assert target.read_text() == "untouched"


def test_invalid_json_inputs(tmp_path):
    path = tmp_path / "report.json"
    for text, message in (('{"x":1,"x":2}', "duplicate JSON field"),
                          ('{"x":NaN}', "Out of range float values")):
        path.write_text(text)
        with pytest.raises(ValueError, match=message):
            ledger.load_report(path)


def test_process_interruption_rolls_back(db_path, report, tmp_path):
    import subprocess
    import sys

    source = tmp_path / "fixture-report.json"
    source.write_text(json.dumps(report))
    with ledger.open_ledger(db_path):
        pass
    interrupted = subprocess.run([
        sys.executable, "-B", "-c",
        "import os,sys; from pathlib import Path; "
        "from experiments.ml_engineering.ledger import open_ledger,register,load_report\n"
        "with open_ledger(Path(sys.argv[1])) as db:\n"
        " register(db, 'fixture', load_report(Path(sys.argv[2])))\n"
        " os._exit(47)\n",
        str(db_path), str(source),
    ], cwd=ROOT, timeout=10)
    assert interrupted.returncode == 47
    with ledger.open_ledger(db_path) as db:
        assert ledger.history(db) == []
