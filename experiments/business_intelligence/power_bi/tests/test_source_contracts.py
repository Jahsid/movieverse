"""Offline BI-1 checks. Every connection is a mock."""

from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import source_contracts as audit
finally:
    sys.path.pop(0)


TARGET = dict(host="127.0.0.1", port=5432, database="fixture", role="reader", schema="public")
SECRET = "never-print-fixture"
ENV = {"MOVIEVERSE_BI_PASSWORD": SECRET, "DATABASE_URL": "unused"}


@pytest.fixture
def sample():
    connect = MagicMock()
    conn = connect.return_value.__enter__.return_value
    identity = dict(TARGET, login="reader", namespace="pg_catalog", path="pg_catalog",
                    readonly="on", isolation="repeatable read", timeout="30s",
                    version="16", observed_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    columns = []
    keys = []
    for table in audit.CORE:
        required, nullable = audit.FIELDS[table]
        for field, dtype in (required | nullable).items():
            columns.append(dict(relation=table, field=field, datatype=dtype,
                                nullable=field in nullable, readable=True))
        keys.append(dict(relation=table, kind="p", valid=True, fields=audit.PRIMARY[table],
                         parent_schema=None, parent=None, parent_fields=[]))
    for field, parent in (("user_id", "users"), ("movie_id", "movies")):
        keys.append(dict(relation="ratings", kind="f", valid=True, fields=[field],
                         parent_schema="public", parent=parent, parent_fields=[field]))
    metrics = dict.fromkeys(audit.PROBLEMS, 0)
    metrics.update(movies=2, rated_movies=1, unrated=1, ratings=1, points=4.5)
    rows = dict(identity=identity, privileges={"restricted": True}, columns=columns,
                keys=keys, metrics=metrics)
    sql = audit.queries()

    def execute(statement, params=None):
        name = next(name for name, query in sql.items() if query == statement)
        cursor = MagicMock()
        cursor.fetchone.return_value = cursor.fetchall.return_value = rows[name]
        return cursor

    conn.execute.side_effect = execute
    return connect, conn, rows


def test_valid_and_cleanup(sample):
    connect, conn, _ = sample
    code, report = audit.verify(TARGET, TARGET, ENV, connect)
    assert code == 0 and report["status"] == "PASSED"
    assert report["relations"]["watchlist"] == "missing"
    assert report["metrics"]["unrated"] == 1
    assert conn.read_only is True
    assert conn.isolation_level == audit.psycopg.IsolationLevel.REPEATABLE_READ
    args = connect.call_args.kwargs
    assert args["connect_timeout"] == 5 and args["sslmode"] == "verify-full"
    assert args["hostaddr"] == args["host"] == TARGET["host"]
    assert args["gssencmode"] == "disable"
    assert args["dbname"] == "fixture" and "statement_timeout=30000" in args["options"]
    connect.return_value.__exit__.assert_called_once()


@pytest.mark.parametrize("change", [
    {"database": "unexpected"}, {"role": "admin"}, {"host": "127.0.0.2"},
    {"port": 5433}, {"schema": "private"}, {"options": "override"},
])
def test_target_mismatch(change):
    connect = MagicMock()
    assert audit.verify(TARGET, TARGET | change, ENV, connect)[0] == 2
    connect.assert_not_called()


@pytest.mark.parametrize("target", [
    {}, None, TARGET | {"host": "localhost"}, TARGET | {"port": True},
    TARGET | {"schema": "other"}, TARGET | {"database": "service=override"},
])
def test_missing_or_malformed_config(target):
    connect = MagicMock()
    assert audit.verify(target, target, ENV, connect)[0] == 2
    connect.assert_not_called()


@pytest.mark.parametrize("env", [{}, ENV | {"PGSERVICE": "override"}])
def test_environment_rejection(env):
    connect = MagicMock()
    assert audit.verify(TARGET, TARGET, env, connect)[0] == 2
    connect.assert_not_called()


@pytest.mark.parametrize("field,value", [
    ("readonly", "off"), ("login", "owner"), ("role", "other"), ("database", "wrong"),
    ("host", "127.0.0.2"), ("port", 5433), ("path", "public"), ("timeout", "0"),
    ("isolation", "read committed"),
])
def test_identity_stops_before_catalog(sample, field, value):
    connect, conn, rows = sample
    rows["identity"][field] = value
    assert audit.verify(TARGET, TARGET, ENV, connect)[0] == 2
    assert conn.execute.call_count == 1
    connect.return_value.__exit__.assert_called_once()


def test_writable_role(sample):
    connect, conn, rows = sample
    rows["privileges"]["restricted"] = False
    assert audit.verify(TARGET, TARGET, ENV, connect)[0] == 2
    assert conn.execute.call_count == 2


@pytest.mark.parametrize("problem", ["missing", "datatype", "nullable", "readable", "fk", "pk"])
def test_schema_stops_before_metrics(sample, problem):
    connect, conn, rows = sample
    if problem == "missing":
        rows["columns"] = [r for r in rows["columns"] if r["relation"] != "ratings"]
    elif problem == "fk":
        rows["keys"][-1]["parent_schema"] = "wrong"
    elif problem == "pk":
        rows["keys"][0]["valid"] = False
    else:
        rows["columns"][0][problem] = {"datatype": "text", "nullable": True,
                                       "readable": False}[problem]
    code, report = audit.verify(TARGET, TARGET, ENV, connect)
    assert code == 2 and report["error"] == "schema"
    assert conn.execute.call_count == 4


@pytest.mark.parametrize("problem", audit.PROBLEMS)
def test_data_issues_retain_counts(sample, problem):
    connect, _, rows = sample
    rows["metrics"][problem] = 1
    code, report = audit.verify(TARGET, TARGET, ENV, connect)
    assert code == 2 and problem in report["issues"]
    assert report["metrics"]["ratings"] == 1


def test_timeout_redacted(sample):
    connect, _, _ = sample
    connect.side_effect = TimeoutError(SECRET)
    code, report = audit.verify(TARGET, TARGET, ENV, connect)
    assert code == 3 and SECRET not in json.dumps(report)


def test_failed_query_closes_connection(sample):
    connect, conn, _ = sample
    conn.execute.side_effect = RuntimeError(SECRET)
    code, report = audit.verify(TARGET, TARGET, ENV, connect)
    assert code == 3 and SECRET not in json.dumps(report)
    connect.return_value.__exit__.assert_called_once()


def test_json_worker(sample, tmp_path, monkeypatch, capsys):
    connect, _, _ = sample
    sql = audit.queries()
    monkeypatch.setattr(audit, "ROOT", tmp_path)
    monkeypatch.setattr(audit.psycopg, "connect", connect)
    monkeypatch.setattr(audit.os, "environ", ENV)
    assert audit.worker() == 2
    assert json.loads(capsys.readouterr().out)["error"] == "configuration"
    private = tmp_path / "private"
    private.mkdir()
    for filename in ("approved.json", "target.json"):
        (private / filename).write_text(json.dumps(TARGET), encoding="utf-8")
    # Use the actual SQL file with the temporary configuration.
    monkeypatch.setattr(audit, "queries", lambda: sql)
    assert audit.worker() == 0
    output = capsys.readouterr().out
    assert SECRET not in output and TARGET["host"] not in output
    assert json.loads(output)["metrics"]["points"] == 4.5


def test_worker_deadline(monkeypatch, capsys):
    run = MagicMock(side_effect=subprocess.TimeoutExpired(SECRET, 180))
    monkeypatch.setattr(subprocess, "run", run)
    assert audit.main() == 3 and run.call_args.kwargs["timeout"] == 180
    assert json.loads(capsys.readouterr().out)["error"] == "worker_timeout"


@pytest.mark.parametrize("ambiguous", ["approved.json", "target.json"])
def test_duplicate_setting_rejected_before_connection(sample, tmp_path, monkeypatch, capsys, ambiguous):
    connect, _, _ = sample
    monkeypatch.setattr(audit, "ROOT", tmp_path)
    monkeypatch.setattr(audit.psycopg, "connect", connect)
    monkeypatch.setattr(audit.os, "environ", ENV)
    private = tmp_path / "private"
    private.mkdir()
    for filename in ("approved.json", "target.json"):
        content = json.dumps(TARGET)
        if filename == ambiguous:
            content = '{"host":"192.0.2.9",' + content[1:]
        (private / filename).write_text(content, encoding="utf-8")
    code = audit.worker()
    connect.assert_not_called()
    assert code == 2
    assert json.loads(capsys.readouterr().out)["error"] == "configuration"
