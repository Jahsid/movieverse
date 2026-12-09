"""Private offline model registry with a versioned reproducibility policy."""
import argparse
from contextlib import closing, contextmanager
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import sqlite3
import sys
from time import perf_counter

from . import artifacts, ledger
from .baseline import digest

SCHEMA_VERSION = 1
POLICY_VERSION = "offline-reproducibility-v1"
APPLICATION_ID = 0x4D565247
SCHEMA = (
    """CREATE TABLE models (
        name TEXT PRIMARY KEY NOT NULL, description TEXT NOT NULL,
        scope TEXT NOT NULL CHECK(scope IN ('synthetic', 'movielens')),
        contract_sha256 TEXT NOT NULL, schema_version INTEGER NOT NULL
    )""",
    """CREATE TABLE versions (
        model TEXT NOT NULL REFERENCES models(name), version TEXT NOT NULL,
        artifact_sha256 TEXT NOT NULL, model_sha256 TEXT NOT NULL,
        evaluation_sha256 TEXT NOT NULL, registered_utc TEXT NOT NULL,
        record_sha256 TEXT NOT NULL, record_json TEXT NOT NULL,
        PRIMARY KEY(model, version), UNIQUE(model, artifact_sha256)
    )""",
    "CREATE INDEX versions_artifact ON versions(artifact_sha256, model, version)",
    """CREATE TABLE lifecycle (
        event_id INTEGER PRIMARY KEY, model TEXT NOT NULL, version TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('registered','validated','approved','rejected','retired')),
        timestamp_utc TEXT NOT NULL, reason TEXT NOT NULL,
        UNIQUE(model, version, state),
        FOREIGN KEY(model, version) REFERENCES versions(model, version)
    )""",
    """CREATE TABLE decisions (
        decision_id INTEGER PRIMARY KEY, model TEXT NOT NULL, alias TEXT NOT NULL,
        operation TEXT NOT NULL CHECK(operation IN ('promote','rollback')),
        target_version TEXT NOT NULL, previous_version TEXT,
        expected_revision INTEGER NOT NULL, observed_revision INTEGER NOT NULL,
        policy_version TEXT NOT NULL, timestamp_utc TEXT NOT NULL,
        outcome TEXT NOT NULL CHECK(outcome IN ('success','rejected')),
        checks_json TEXT NOT NULL, reason TEXT NOT NULL,
        FOREIGN KEY(model) REFERENCES models(name)
    )""",
    """CREATE TABLE aliases (
        model TEXT NOT NULL, alias TEXT NOT NULL, version TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK(revision > 0),
        last_decision_id INTEGER NOT NULL REFERENCES decisions(decision_id),
        PRIMARY KEY(model, alias),
        FOREIGN KEY(model, version) REFERENCES versions(model, version)
    )""",
)
IMMUTABLE = ("models", "versions", "lifecycle", "decisions")
CHECK_ERRORS = (OSError, ValueError, TypeError, KeyError, OverflowError)


def timestamp():
    return datetime.now(UTC).isoformat()


def safe_path(path):
    path = Path(path).absolute()
    parent = path.parent
    ledger.require(path.name == "registry.sqlite3" and parent.name.startswith("movieverse-3f-")
                   and parent.resolve() == parent and parent.is_relative_to(Path("/tmp"))
                   and parent.is_dir(), "use a private movieverse-3f-* scratch directory under /tmp")
    info = parent.stat()
    ledger.require(info.st_uid == os.getuid() and not info.st_mode & 0o077,
                   "unsafe registry directory permissions")
    for suffix in ("", "-journal", "-wal", "-shm"):
        entry = path.with_name(path.name + suffix)
        ledger.require(not entry.is_symlink() and (not entry.exists() or entry.is_file()),
                       "unsafe registry or SQLite sidecar")
        if entry.exists():
            info = entry.stat()
            ledger.require(info.st_nlink == 1 and info.st_uid == os.getuid(),
                           "unsafe registry file ownership")
    return path


@contextmanager
def open_registry(path):
    with closing(sqlite3.connect(safe_path(path), timeout=3, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        try:
            app_id = db.execute("PRAGMA application_id").fetchone()[0]
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if app_id == version == 0:
                ledger.require(not db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone(),
                               "refusing to initialize a nonempty database")
                for statement in SCHEMA:
                    db.execute(statement)
                for table in IMMUTABLE:
                    for operation in ("UPDATE", "DELETE"):
                        db.execute(f"""CREATE TRIGGER protect_{table}_{operation}
                                    BEFORE {operation} ON {table}
                                    BEGIN SELECT RAISE(ABORT, 'immutable registry history'); END""")
                db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
                db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            else:
                ledger.require(app_id == APPLICATION_ID and version == SCHEMA_VERSION,
                               "unsupported registry schema or database type")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise


def checked_package(root, artifact_sha, model_sha):
    root = artifacts.private_root(root)
    with artifacts.directory(root / artifacts.expected_manifest_name(artifact_sha)) as fd:
        manifest, *_ = artifacts.read_package(fd, artifact_sha, model_sha)
    return manifest


def verify_lineage(manifest, report, source_sha):
    ledger.fingerprint(source_sha)
    ledger.validate_report(report)
    source = manifest["source_run"]
    ledger.require(report["status"] == "success" and digest(report) == source_sha
                   and source["report_sha256"] == source_sha and source["run_id"] == report["run_id"]
                   and source["revision"] == report["source"]["revision"]
                   and source["training_source_sha256"] ==
                       report["source"]["source_sha256"].get("experiments/ml_engineering/train.py"),
                   "source-run provenance mismatch")
    ledger.require(manifest["identity"] == report["identity"]
                   and manifest["configuration"] == report["configuration"]
                   and manifest["compatibility"]["packages"] == report["versions"]["packages"]
                   and manifest["compatibility"]["python"] == report["versions"]["python"]
                   and manifest["shape"] == report["training"]["shape_movie_by_user"]
                   and manifest["nonzero"] == report["training"]["nonzero"]
                   and report["training"]["features_consumed"] == [],
                   "source-run configuration, runtime, or training state mismatch")


def verify_parity(manifest, receipt, receipt_sha, artifact_sha, report):
    ledger.fingerprint(receipt_sha)
    ledger.require(isinstance(receipt, dict) and digest(receipt) == receipt_sha,
                   "untrusted prediction parity receipt")
    expected = {
        "artifact_sha256": artifact_sha, "model_identity_sha256": manifest["model_identity_sha256"],
        "source_run": manifest["source_run"], "predictions": manifest["identity"]["predictions"],
        "shape": manifest["shape"], "nonzero": manifest["nonzero"],
        "rating_sum": manifest["identity"]["inputs"]["training_rating_sum"],
        "request_counts": {p: report["evaluation"][p]["evaluated_users"] for p in ledger.PARTITIONS},
        "file_bytes": {name: row["bytes"] for name, row in manifest["files"].items()}
                      | {"manifest.json": len(artifacts.canonical(manifest))},
    }
    ledger.require(all(receipt.get(key) == value for key, value in expected.items()),
                   "prediction parity receipt does not match artifact or cohort")


def policy_contract(report, manifest):
    evaluation = [ledger.evaluation_contract(report, p) for p in ledger.PARTITIONS]
    return {
        "policy_version": POLICY_VERSION,
        "inputs": manifest["identity"]["inputs"],
        "runtime": manifest["compatibility"],
        "model_identity_sha256": manifest["model_identity_sha256"],
        "evaluation_sha256": digest(evaluation),
        "regression_evidence_sha256": report["stage3a_results_sha256"],
    }


def register(db, model, version, description, scope, root, artifact_sha, model_sha,
             ledger_record, source_sha, receipt, receipt_sha):
    ledger.require(db.in_transaction, "transaction required")
    ledger.require(ledger.token(model) and ledger.token(version), "invalid model or version name")
    ledger.require(isinstance(description, str) and 0 < len(description.strip()) <= 200,
                   "invalid model description")
    ledger.require(scope in ("synthetic", "movielens"), "invalid offline scope")
    ledger.require(ledger_record["report_sha256"] == source_sha, "untrusted ledger report fingerprint")
    report = ledger_record["report"]
    manifest = checked_package(root, artifact_sha, model_sha)
    verify_lineage(manifest, report, source_sha)
    verify_parity(manifest, receipt, receipt_sha, artifact_sha, report)
    if scope == "movielens":
        reference = artifacts.train.read_json(artifacts.REFERENCE)
        ledger.require(report["identity"] == reference["identity"]
                       and report["evaluation"] == reference["evaluation"]
                       and report["stage3a_results_sha256"] == reference["stage3a_results_sha256"],
                       "MovieLens regression evidence differs from frozen Stage 3C")
    contract = policy_contract(report, manifest)
    contract_sha = digest(contract)
    record = {"artifact_root": str(artifacts.private_root(root)), "manifest": manifest,
              "source_experiment": ledger_record["experiment_id"], "source_report": report,
              "parity_receipt_sha256": receipt_sha, "contract": contract}
    record_sha = digest(record)
    existing = db.execute("SELECT record_sha256 FROM versions WHERE model=? AND version=?",
                          (model, version)).fetchone()
    family = db.execute("SELECT * FROM models WHERE name=?", (model,)).fetchone()
    if existing:
        ledger.require(existing[0] == record_sha and family["scope"] == scope
                       and family["description"] == description, "immutable version conflict")
        return False
    ledger.require(not db.execute("SELECT 1 FROM versions WHERE model=? AND artifact_sha256=?",
                                  (model, artifact_sha)).fetchone(),
                   "artifact already registered under another version")
    if family:
        ledger.require(family["scope"] == scope and family["description"] == description,
                       "model family metadata conflict")
        ledger.require(family["contract_sha256"] == contract_sha,
                       "incompatible model identity, dataset, feature, runtime or evaluation contract")
    else:
        db.execute("INSERT INTO models VALUES (?,?,?,?,?)",
                   (model, description, scope, contract_sha, SCHEMA_VERSION))
    db.execute("INSERT INTO versions VALUES (?,?,?,?,?,?,?,?)",
               (model, version, artifact_sha, model_sha, contract["evaluation_sha256"], timestamp(),
                record_sha, ledger.canonical(record)))
    add_state(db, model, version, "registered", "trusted artifact and source report validated")
    return True


def add_state(db, model, version, state, reason):
    db.execute("""INSERT INTO lifecycle(model,version,state,timestamp_utc,reason) VALUES (?,?,?,?,?)""",
               (model, version, state, timestamp(), reason))


def inspect_version(db, model, version):
    row = db.execute("SELECT * FROM versions WHERE model=? AND version=?", (model, version)).fetchone()
    ledger.require(row is not None, "unknown model version")
    result = dict(row)
    result["record"] = json.loads(result.pop("record_json"))
    ledger.require(digest(result["record"]) == result["record_sha256"], "stored version integrity mismatch")
    result["lifecycle"] = [dict(event) for event in db.execute(
        "SELECT * FROM lifecycle WHERE model=? AND version=? ORDER BY event_id", (model, version)
    )]
    result["state"] = result["lifecycle"][-1]["state"]
    return result


def revalidate(db, row, checks=None):
    record = row["record"]
    manifest = checked_package(record["artifact_root"], row["artifact_sha256"], row["model_sha256"])
    if checks is not None:
        checks["integrity"] = True
    ledger.require(manifest == record["manifest"], "stored manifest differs from current package")
    verify_lineage(manifest, record["source_report"], manifest["source_run"]["report_sha256"])
    contract = policy_contract(record["source_report"], manifest)
    family = db.execute("SELECT contract_sha256 FROM models WHERE name=?", (row["model"],)).fetchone()
    ledger.require(contract == record["contract"] and digest(contract) == family[0],
                   "incompatible registry policy contract")
    return {"integrity": True, "compatible": True, "parity_receipt_sha256": record["parity_receipt_sha256"],
            "source_report_sha256": manifest["source_run"]["report_sha256"],
            "evaluation_sha256": contract["evaluation_sha256"]}


def lifecycle(db, model, version, action, reason):
    ledger.require(isinstance(reason, str) and 0 < len(reason.strip()) <= 300, "reason required")
    row = inspect_version(db, model, version)
    allowed = {"validated": {"registered"}, "approved": {"validated"},
               "rejected": {"registered", "validated"}, "retired": {"registered", "validated", "approved", "rejected"}}
    ledger.require(action in allowed and row["state"] in allowed[action], "invalid lifecycle transition")
    if action in ("validated", "approved"):
        revalidate(db, row)
    if action == "retired":
        ledger.require(not db.execute("SELECT 1 FROM aliases WHERE model=? AND version=?",
                                      (model, version)).fetchone(), "cannot retire an active version")
    add_state(db, model, version, action, reason)


def eligibility(db, model, version, checks=None):
    row = inspect_version(db, model, version)
    ledger.require(row["state"] == "approved", "version lacks explicit local approval")
    if checks is not None:
        checks["approval"] = True
    return revalidate(db, row, checks) | {"approval": True, "policy_version": POLICY_VERSION}


def transition(db, model, alias, version, expected_revision, operation, reason):
    ledger.require(db.in_transaction, "transaction required")
    ledger.require(all(ledger.token(x) for x in (model, alias, version)), "invalid selector")
    ledger.number(expected_revision, 0, 2**63 - 2, integer=True)
    ledger.require(operation in ("promote", "rollback") and isinstance(reason, str)
                   and 0 < len(reason.strip()) <= 300, "invalid transition or missing reason")
    ledger.require(db.execute("SELECT 1 FROM models WHERE name=?", (model,)).fetchone(),
                   "unknown model")
    current = db.execute("SELECT * FROM aliases WHERE model=? AND alias=?", (model, alias)).fetchone()
    previous = current["version"] if current else None
    revision = current["revision"] if current else 0
    checks = {"approval": False, "integrity": None, "compatible": None}
    try:
        ledger.require(expected_revision == revision, "stale pointer revision")
        ledger.require(previous != version, "version already active")
        if operation == "rollback":
            ledger.require(current and db.execute(
                """SELECT 1 FROM decisions WHERE model=? AND alias=?
                   AND target_version=? AND outcome='success'""", (model, alias, version)
            ).fetchone(), "rollback requires a previously active version for this alias")
        checks = eligibility(db, model, version, checks)
        outcome = "success"
    except CHECK_ERRORS as error:
        checks["rejection"] = str(error)
        outcome = "rejected"
    decision = db.execute(
        """INSERT INTO decisions(model,alias,operation,target_version,previous_version,expected_revision,
           observed_revision,policy_version,timestamp_utc,outcome,checks_json,reason)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (model, alias, operation, version, previous, expected_revision, revision, POLICY_VERSION,
         timestamp(), outcome, ledger.canonical(checks), reason)
    ).lastrowid
    if outcome == "success":
        if current:
            applied = db.execute(
                """UPDATE aliases SET version=?,revision=?,last_decision_id=?
                   WHERE model=? AND alias=? AND revision=?""",
                (version, revision + 1, decision, model, alias, revision)
            ).rowcount
            ledger.require(applied == 1, "stale pointer revision")
        else:
            db.execute("INSERT INTO aliases VALUES (?,?,?,?,?)", (model, alias, version, 1, decision))
    return {"outcome": outcome, "decision_id": decision, "checks": checks,
            "revision": revision + (outcome == "success"), "previous_version": previous,
            "active_version": version if outcome == "success" else previous}


def resolve(db, model, alias):
    row = db.execute("SELECT * FROM aliases WHERE model=? AND alias=?", (model, alias)).fetchone()
    ledger.require(row is not None, "unknown active alias")
    result = dict(row)
    result["checks"] = eligibility(db, model, result["version"])
    version = inspect_version(db, model, result["version"])
    return result | {"artifact_sha256": version["artifact_sha256"], "model_sha256": version["model_sha256"],
                     "artifact_root": version["record"]["artifact_root"],
                     "source_run": version["record"]["manifest"]["source_run"]}


def history(db, model, alias):
    return [dict(row) for row in db.execute(
        "SELECT * FROM decisions WHERE model=? AND alias=? ORDER BY decision_id", (model, alias)
    )]


def listing(db, model=None):
    if model is None:
        return [dict(row) for row in db.execute("SELECT * FROM models ORDER BY name")]
    return [inspect_version(db, model, row[0]) for row in db.execute(
        "SELECT version FROM versions WHERE model=? ORDER BY version", (model,)
    )]


def main():
    started = perf_counter()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    commands.add_parser("models")
    for name in ("versions", "inspect", "validate", "approve", "reject", "retire",
                 "eligible", "promote", "rollback", "resolve", "history", "register"):
        command = commands.add_parser(name)
        command.add_argument("model")
        if name not in ("versions", "resolve", "history"):
            command.add_argument("version")
        if name in ("promote", "rollback", "resolve", "history"):
            command.add_argument("--alias", default="offline")
        if name in ("validate", "approve", "reject", "retire", "promote", "rollback"):
            command.add_argument("--reason", required=True)
        if name in ("promote", "rollback"):
            command.add_argument("--expected-revision", required=True, type=int)
        if name == "register":
            for field in ("description", "scope", "run-id", "artifact-sha256", "model-sha256",
                          "report-sha256", "receipt-sha256"):
                command.add_argument("--" + field, required=True)
            for field in ("artifact-root", "ledger", "receipt"):
                command.add_argument("--" + field, required=True, type=Path)
    args = parser.parse_args()
    try:
        command = args.command
        source = None
        if command == "register":
            ledger.require(ledger.safe_path(args.ledger).is_file(), "source ledger does not exist")
            with ledger.open_ledger(args.ledger) as db:
                source = ledger.get_run(db, args.run_id)
        with open_registry(args.db) as db:
            if command == "init":
                result = {"schema_version": SCHEMA_VERSION}
            elif command in ("models", "versions"):
                result = listing(db, getattr(args, "model", None))
            elif command == "register":
                result = {"inserted": register(db, args.model, args.version, args.description,
                                               args.scope, args.artifact_root, args.artifact_sha256,
                                               args.model_sha256, source, args.report_sha256,
                                               ledger.load_report(args.receipt), args.receipt_sha256)}
            elif command == "inspect":
                result = inspect_version(db, args.model, args.version)
            elif command in ("validate", "approve", "reject", "retire"):
                state = {"validate": "validated", "approve": "approved",
                         "reject": "rejected", "retire": "retired"}[command]
                lifecycle(db, args.model, args.version, state, args.reason)
                result = {"state": state}
            elif command == "eligible":
                result = eligibility(db, args.model, args.version)
            elif command in ("promote", "rollback"):
                result = transition(db, args.model, args.alias, args.version,
                                    args.expected_revision, command, args.reason)
            elif command == "resolve":
                result = resolve(db, args.model, args.alias)
            else:
                result = history(db, args.model, args.alias)
    except (*CHECK_ERRORS, sqlite3.Error) as error:
        print(f"Registry error: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"result": result, "seconds": perf_counter() - started}, indent=2, sort_keys=True))
    return int(isinstance(result, dict) and result.get("outcome") == "rejected")


if __name__ == "__main__":
    sys.exit(main())
