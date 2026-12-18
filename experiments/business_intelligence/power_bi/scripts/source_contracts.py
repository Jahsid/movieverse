"""BI-1 PostgreSQL source audit. No application imports or ambient connection URL."""

import ipaddress
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

import psycopg
from psycopg.rows import dict_row


ROOT = Path(__file__).resolve().parents[1]
CORE = ("movies", "users", "ratings")
INT = "integer"
TEXT = "character varying"
TIME = "timestamp without time zone"
ZONED = "timestamp with time zone"
# Required and nullable fields respectively, following the two Alembic revisions.
FIELDS = {
    "movies": ({"movie_id": INT, "title": TEXT}, {"genres": TEXT, "release_year": INT}),
    "users": ({"user_id": INT}, {"username": TEXT, "created_at": TIME}),
    "ratings": ({"user_id": INT, "movie_id": INT, "rating": "double precision"},
                {"timestamp": INT}),
    "watchlist": ({"id": INT, "user_id": INT, "movie_id": INT, "status": TEXT,
                   "updated_at": TIME}, {"added_at": TIME}),
    "ingestion_jobs": ({"id": INT, "filename": TEXT, "status": TEXT}, {
        "total_records": INT, "imported_records": INT, "rejected_records": INT,
        "created_at": TIME, "content_fingerprint": "character varying(64)",
        "updated_records": INT, "unchanged_records": INT, "started_at": ZONED,
        "completed_at": ZONED, "duration_ms": "bigint",
        "failure_phase": "character varying(32)", "failure_code": "character varying(64)",
    }),
}
PAIR = ("user_id", "movie_id")
PRIMARY = {"movies": ("movie_id",), "users": ("user_id",), "ratings": PAIR,
           "watchlist": ("id",), "ingestion_jobs": ("id",)}
PROBLEMS = ("bad_movie_ids", "bad_user_ids", "invalid_ratings", "duplicate_keys",
            "missing_movies", "missing_users", "missing_timestamps")


class Rejected(Exception):
    """Only constant, non-sensitive reason codes may reach the report."""


def check_target(approved: dict, target: dict) -> None:
    keys = {"host", "port", "database", "role", "schema"}
    if (not isinstance(approved, dict) or not isinstance(target, dict)
            or set(target) != keys or target != approved or target["schema"] != "public"
            or any(type(item["port"]) is not int for item in (approved, target))
            or not 1 <= target["port"] <= 65535):
        raise Rejected("target")
    for field in ("database", "role"):
        if not isinstance(target[field], str) or not re.fullmatch(
                r"[A-Za-z_][A-Za-z0-9_-]{0,62}", target[field]):
            raise Rejected("target")
    try:
        if not isinstance(target["host"], str):
            raise Rejected("target")
        address = ipaddress.ip_address(target["host"])
        if str(address) != target["host"] or address.is_unspecified or address.is_multicast or "%" in target["host"]:
            raise Rejected("target")
    except ValueError:
        raise Rejected("target") from None


def queries() -> dict[str, str]:
    source = (ROOT / "sql" / "01_source_contracts.sql").read_text(encoding="utf-8")
    return dict(part.strip().split("\n", 1) for part in source.split("-- name: ")[1:])


def check_schema(columns: list, keys: list) -> dict:
    results = {}
    for table, (required, nullable) in FIELDS.items():
        rows = [row for row in columns if row["relation"] == table]
        if not rows:
            results[table] = "missing"
            continue
        actual = {row["field"]: (row["datatype"], row["nullable"]) for row in rows}
        expected = {field: (dtype, field in nullable)
                    for field, dtype in (required | nullable).items()}
        if any(actual.get(field) != value for field, value in expected.items()):
            results[table] = "columns"
            continue
        expected_keys = {("p", PRIMARY[table], None, None, ())}
        if table in ("ratings", "watchlist"):
            for field, parent in zip(PAIR, ("users", "movies")):
                expected_keys.add(("f", (field,), "public", parent, (field,)))
        if table == "watchlist":
            expected_keys.add(("u", PAIR, None, None, ()))
        observed = {(key["kind"], tuple(key["fields"]), key["parent_schema"],
                     key["parent"], tuple(key["parent_fields"]))
                    for key in keys if key["relation"] == table and key["valid"]}
        if not expected_keys <= observed:
            results[table] = "keys"
        elif any(not row["readable"] for row in rows
                 if row["field"] in expected and (table != "users" or row["field"] == "user_id")):
            results[table] = "access"
        else:
            results[table] = "compatible"
    return results


def inspect_source(conn, target: dict, report: dict) -> None:
    sql = queries()
    conn.read_only = True
    conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
    identity = conn.execute(sql["identity"]).fetchone()
    expected = {key: target[key] for key in ("host", "port", "database", "role")}
    expected.update(login=target["role"], namespace="pg_catalog", path="pg_catalog",
                    readonly="on", isolation="repeatable read", timeout="30s")
    if not identity or any(identity.get(k) != v for k, v in expected.items()):
        raise Rejected("identity_or_transaction")
    report.update(observed_at=identity["observed_at"].isoformat(),
                  server_version=identity["version"], identity_verified=True)
    params = {"schema": target["schema"]}
    role = conn.execute(sql["privileges"], params).fetchone()
    if not role or role["restricted"] is not True:
        raise Rejected("privileges")
    report["privileges_checked"] = True
    params["tables"] = list(FIELDS)
    schema = check_schema(conn.execute(sql["columns"], params).fetchall(),
                          conn.execute(sql["keys"], params).fetchall())
    report["relations"] = schema
    if any(schema[name] != "compatible" for name in CORE):
        raise Rejected("schema")
    metrics = conn.execute(sql["metrics"]).fetchone()
    nonfinite = [key for key, value in metrics.items()
                 if isinstance(value, float) and not math.isfinite(value)]
    report["metrics"] = {k: None if k in nonfinite else v for k, v in metrics.items()}
    errors = [key for key in PROBLEMS if metrics[key]]
    if nonfinite:
        errors.append("nonfinite")
    if metrics["rated_movies"] + metrics["unrated"] != metrics["movies"]:
        errors.append("catalog_balance")
    if errors:
        report["issues"] = errors
        raise Rejected("quality")


def verify(approved: dict, target: dict, environment, connect) -> tuple[int, dict]:
    report = {"contract": "BI-1", "status": "FAILED", "timestamp_unit": "unverified"}
    try:
        check_target(approved, target)
        if any(key.upper().startswith("PG") for key in environment):
            raise Rejected("ambient_pg_settings")
        if not environment.get("MOVIEVERSE_BI_PASSWORD"):
            raise Rejected("credential_missing")
        with connect(host=target["host"], hostaddr=target["host"], port=target["port"],
                     dbname=target["database"], user=target["role"],
                     password=environment["MOVIEVERSE_BI_PASSWORD"], sslmode="verify-full",
                     gssencmode="disable", connect_timeout=5, row_factory=dict_row,
                     options="-c default_transaction_read_only=on -c statement_timeout=30000 "
                             "-c search_path=pg_catalog") as conn:
            inspect_source(conn, target, report)
    except Rejected as exc:
        report["error"] = str(exc)
        return 2, report
    except Exception:
        report["error"] = "connection_or_query"
        return 3, report
    report["status"] = "PASSED"
    return 0, report


def read_settings(path: Path) -> dict:
    def unique_fields(pairs: list) -> dict:
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("Duplicate configuration field")
        return fields

    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)


def worker() -> int:
    try:
        private = ROOT / "private"
        approved = read_settings(private / "approved.json")
        target = read_settings(private / "target.json")
    except (ValueError, OSError):
        print(json.dumps({"status": "FAILED", "error": "configuration"}))
        return 2
    code, report = verify(approved, target, os.environ, psycopg.connect)
    print(json.dumps(report, allow_nan=False))
    return code


def main() -> int:
    try:
        result = subprocess.run([sys.executable, "-B", __file__, "--worker"],
                                capture_output=True, timeout=180, check=False)
        if result.returncode in (0, 2, 3):
            print(json.dumps(json.loads(result.stdout), allow_nan=False))
            return result.returncode
        reason = "worker_failed"
    except subprocess.TimeoutExpired:
        reason = "worker_timeout"
    except (OSError, ValueError):
        reason = "worker_failed"
    print(json.dumps({"status": "FAILED", "error": reason}))
    return 3


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        sys.exit(worker())
    if sys.argv[1:] != ["--verify"]:
        print(json.dumps({"status": "FAILED", "error": "explicit_verify_required"}))
        sys.exit(2)
    sys.exit(main())
