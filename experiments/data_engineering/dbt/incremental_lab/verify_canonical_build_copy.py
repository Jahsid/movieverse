"""Rebuild and compare canonical dbt models without writing to canonical files."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import duckdb

from experiments.data_engineering.dbt.prepare_sources import _sha256, prepare_sources

from .isolation import validate_disposable_database


LAB_DIR = Path(__file__).resolve().parent
DBT_ROOT = LAB_DIR.parent
REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
OUTPUT_ROOT = DBT_ROOT / "output"
CANONICAL_DB = OUTPUT_ROOT / "movieverse_movielens_sources.duckdb"
DBT_EXE = DBT_ROOT / ".venv" / "Scripts" / "dbt.exe"
RAW_DIR = REPOSITORY_ROOT / "data" / "raw"
MODEL_NAMES = (
    "stg_movies", "stg_ratings", "int_movie_genre_tokens", "int_movie_ratings",
    "dim_movies", "dim_users", "dim_date", "dim_genres", "fct_ratings",
    "bridge_movie_genres",
)
SOURCE_NAMES = ("source_movies", "source_ratings")
RAW_HASH_BASELINE = {
    "movies.csv": "5a5f32dd9bb3797b8e728a1b98958789d2b13f294a69fdfbc5727f8a9611aa07",
    "ratings.csv": "aa289ca83157595d0df6aea1be6a4ded676ddc4385472e8313a8ed9805352646",
}


def _raw_hashes() -> dict[str, str]:
    return {name: _sha256(RAW_DIR / name) for name in RAW_HASH_BASELINE}


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _schema(connection: duckdb.DuckDBPyConnection, relation: str) -> list[tuple[Any, ...]]:
    return [tuple(row) for row in connection.execute(f"DESCRIBE {_quote(relation)}").fetchall()]


def _logical_signature(connection: duckdb.DuckDBPyConnection, relation: str) -> tuple[int, str]:
    schema = _schema(connection, relation)
    columns = [row[0] for row in schema]
    projection = ", ".join(_quote(column) for column in columns)
    order = ", ".join(_quote(column) for column in columns)
    cursor = connection.execute(f"SELECT {projection} FROM {_quote(relation)} ORDER BY {order}")
    count = 0
    digest = hashlib.sha256()
    while batch := cursor.fetchmany(2_000):
        for row in batch:
            values = [value.isoformat() if hasattr(value, "isoformat") else value for value in row]
            digest.update(json.dumps(values, ensure_ascii=False, separators=(",", ":"), default=str).encode())
            digest.update(b"\n")
            count += 1
    return count, digest.hexdigest()


def _view_definitions(connection: duckdb.DuckDBPyConnection) -> dict[str, str]:
    rows = connection.execute(
        "SELECT table_name, view_definition FROM information_schema.views "
        "WHERE table_schema = 'main'"
    ).fetchall()
    return {name: definition for name, definition in rows}


def _normalized_view_sql(value: str) -> str:
    compact = re.sub(r"\s+", " ", value).strip().rstrip(";")
    compact = re.sub(r'"[^".]+"\."main"\.', '"{catalog}"."main".', compact, flags=re.IGNORECASE)
    compact = re.sub(r"\b[a-zA-Z_][\w]*\.main\.", "{catalog}.main.", compact, flags=re.IGNORECASE)
    return compact


def _run(command: list[str], project: Path, environment: dict[str, str]) -> str:
    result = subprocess.run(
        [str(DBT_EXE), *command, "--project-dir", str(project), "--profiles-dir", str(project), "--threads", "1"],
        cwd=project, env=environment, capture_output=True, text=True, timeout=300, check=False,
    )
    output = result.stdout + ("\n" + result.stderr if result.stderr else "")
    print(output)
    if result.returncode:
        raise RuntimeError(f"Disposable dbt command failed ({result.returncode}): {command[0]}")
    return output


def main() -> None:
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    if not CANONICAL_DB.is_file() or not DBT_EXE.is_file():
        raise FileNotFoundError("Validated canonical sources and isolated dbt environment are required")
    canonical_path = CANONICAL_DB.resolve()
    canonical_hash_before = _sha256(canonical_path)
    raw_hashes_before = _raw_hashes()
    if raw_hashes_before != RAW_HASH_BASELINE:
        raise RuntimeError("Raw CSVs differ from the approved source hash baseline")

    with tempfile.TemporaryDirectory(prefix="stage2b7-isolated-build-", dir=OUTPUT_ROOT) as temp:
        root = Path(temp).resolve()
        database = validate_disposable_database(root / "rebuilt_sources.duckdb", root, canonical_path)
        # Prepare from the original CSVs; do not copy tables or views from canonical.
        source_report = prepare_sources(RAW_DIR, database)
        if not source_report.get("validation_passed"):
            raise RuntimeError("Independent source preparation failed validation")

        project = root / "project"
        project.mkdir()
        shutil.copytree(DBT_ROOT / "models", project / "models")
        shutil.copytree(DBT_ROOT / "tests", project / "tests")
        shutil.copy2(DBT_ROOT / "dbt_project.yml", project / "dbt_project.yml")
        (project / "profiles.yml").write_text(
            "movieverse_dbt_lab:\n  target: local\n  outputs:\n    local:\n"
            "      type: duckdb\n"
            f"      path: {json.dumps(str(database))}\n"
            "      schema: main\n      threads: 1\n",
            encoding="utf-8",
        )
        environment = os.environ.copy()
        environment["DBT_SEND_ANONYMOUS_USAGE_STATS"] = "false"
        for key in ("DATABASE_URL", "MOVIEVERSE_TEST_DATABASE_URL", "MOVIEVERSE_RUN_POSTGRES_INTEGRATION"):
            environment.pop(key, None)

        debug_output = _run(["debug"], project, environment)
        if "Debugging connection test: OK" not in debug_output or json.dumps(str(database)) not in debug_output:
            raise RuntimeError("dbt debug did not confirm the disposable DuckDB connection")
        _run(["parse"], project, environment)
        build_output = _run(["build", "--generate-info-schema"], project, environment)
        if "Summary: 90 total | 90 success" not in build_output:
            raise RuntimeError("Disposable canonical build did not report 90 successful nodes")

        run_results = json.loads((project / "target" / "run_results.json").read_text(encoding="utf-8"))
        nodes = run_results.get("results", [])
        if len(nodes) != 90 or any(node.get("status") not in {"success", "pass"} for node in nodes):
            raise RuntimeError(f"Expected 90 successful build nodes; observed {len(nodes)}")

        with duckdb.connect(str(canonical_path), read_only=True) as canonical, duckdb.connect(
            str(database), read_only=True
        ) as rebuilt:
            source_schemas = {name: _schema(canonical, name) for name in SOURCE_NAMES}
            for name in SOURCE_NAMES:
                if source_schemas[name] != _schema(rebuilt, name):
                    raise RuntimeError(f"Source schema mismatch: {name}")
            canonical_source_signatures = {name: _logical_signature(canonical, name) for name in SOURCE_NAMES}
            rebuilt_source_signatures = {name: _logical_signature(rebuilt, name) for name in SOURCE_NAMES}
            if canonical_source_signatures != rebuilt_source_signatures:
                raise RuntimeError("Independent source table logical values differ from canonical")
            model_schemas = {name: _schema(canonical, name) for name in MODEL_NAMES}
            model_signatures = {name: _logical_signature(canonical, name) for name in MODEL_NAMES}
            rebuilt_model_schemas = {name: _schema(rebuilt, name) for name in MODEL_NAMES}
            rebuilt_model_signatures = {name: _logical_signature(rebuilt, name) for name in MODEL_NAMES}
            if model_schemas != rebuilt_model_schemas:
                raise RuntimeError("Canonical and independently rebuilt model schemas differ")
            if model_signatures != rebuilt_model_signatures:
                mismatches = [name for name in MODEL_NAMES if model_signatures[name] != rebuilt_model_signatures[name]]
                raise RuntimeError(f"Canonical and independently rebuilt model values differ: {mismatches}")
            canonical_views = _view_definitions(canonical)
            rebuilt_views = _view_definitions(rebuilt)
            if set(MODEL_NAMES) - canonical_views.keys() or set(MODEL_NAMES) - rebuilt_views.keys():
                raise RuntimeError("Expected canonical and rebuilt models to all be views")
            view_definition_match = {
                name: _normalized_view_sql(canonical_views[name]) == _normalized_view_sql(rebuilt_views[name])
                for name in MODEL_NAMES
            }
            if not all(view_definition_match.values()):
                mismatches = [name for name, same in view_definition_match.items() if not same]
                raise RuntimeError(f"Canonical and rebuilt view definitions differ: {mismatches}")

        result = {
            "profile_resolution": {
                "project_dir": str(project),
                "profiles_dir": str(project),
                "target_database": str(database),
                "canonical_database_is_target": database == canonical_path,
                "threads": 1,
            },
            "source_report": source_report,
            "source_schemas_match": True,
            "source_logical_signatures_match": canonical_source_signatures,
            "model_schemas_match": True,
            "model_logical_signatures_match": canonical_model_signature_report(model_signatures),
            "view_definitions_match_after_catalog_normalization": view_definition_match,
            "model_counts": {name: model_signatures[name][0] for name in MODEL_NAMES},
        }

    raw_hashes_after = _raw_hashes()
    canonical_hash_after = _sha256(canonical_path)
    result["raw_hashes_unchanged"] = raw_hashes_before == raw_hashes_after
    result["canonical_file_sha256_before"] = canonical_hash_before
    result["canonical_file_sha256_after"] = canonical_hash_after
    result["canonical_file_hash_unchanged"] = canonical_hash_before == canonical_hash_after
    if not result["raw_hashes_unchanged"] or not result["canonical_file_hash_unchanged"]:
        raise RuntimeError("Isolation verification detected a source or canonical file change")
    print(json.dumps(result, sort_keys=True, indent=2, default=str))


def canonical_model_signature_report(values: dict[str, tuple[int, str]]) -> dict[str, dict[str, Any]]:
    return {name: {"rows": count, "sha256": signature} for name, (count, signature) in values.items()}


if __name__ == "__main__":
    main()
