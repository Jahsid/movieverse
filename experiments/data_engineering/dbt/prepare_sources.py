"""Prepare validated full MovieLens source tables for the local dbt lab."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import duckdb


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
EXPERIMENT_ROOT = Path(__file__).resolve().parent
OUTPUT_ROOT = EXPERIMENT_ROOT / "output"
DEFAULT_DATA_DIR = REPOSITORY_ROOT / "data" / "raw"
DEFAULT_DATABASE = OUTPUT_ROOT / "movieverse_movielens_sources.duckdb"
STORAGE_COMPATIBILITY_VERSION = "v1.4.0"
EXPECTED_COUNTS = {"movies": 9_742, "ratings": 100_836, "rating_users": 610, "unrated_movies": 18}
CONTRACT_VERSION = "movielens-full-source-v1"
SOURCE_SCHEMAS = {
    "movies": [("movieId", "INTEGER"), ("title", "VARCHAR"), ("genres", "VARCHAR")],
    "ratings": [
        ("userId", "INTEGER"),
        ("movieId", "INTEGER"),
        ("rating", "DOUBLE"),
        ("timestamp", "BIGINT"),
    ],
}
MANIFEST_TABLE = "_movieverse_source_manifest"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sql_path(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def _validate_target(database_path: Path) -> Path:
    target = database_path.resolve()
    output_root = OUTPUT_ROOT.resolve()
    try:
        output_root.relative_to(EXPERIMENT_ROOT.resolve())
    except ValueError as error:
        raise ValueError("dbt experiment output directory resolves outside its experiment") from error
    try:
        target.relative_to(output_root)
    except ValueError as error:
        raise ValueError("Source database must be inside the dbt experiment output directory") from error
    if target in {
        (OUTPUT_ROOT / "movieverse_stage2b.duckdb").resolve(),
        (OUTPUT_ROOT / "movieverse_stage2b_compatible.duckdb").resolve(),
    }:
        raise ValueError("Source database path must not target a compatibility fixture")
    if target.suffix.lower() != ".duckdb":
        raise ValueError("Source database path must use the .duckdb extension")
    return target


def _schema(connection: duckdb.DuckDBPyConnection, table: str) -> list[tuple[str, str]]:
    return [(row[0], row[1]) for row in connection.execute(f"DESCRIBE {table}").fetchall()]


def _table_exists(connection: duckdb.DuckDBPyConnection, table: str) -> bool:
    return bool(
        connection.execute(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_schema = 'main' AND table_name = ?",
            [table],
        ).fetchone()[0]
    )


def _inspect_database(database_path: Path, source_hashes: dict[str, str]) -> dict[str, Any]:
    """Verify a prior output belongs to this source contract and remains intact."""
    try:
        with duckdb.connect(str(database_path), read_only=True) as connection:
            storage_version = connection.execute(
                "SELECT tags['storage_version'] FROM duckdb_databases() "
                "WHERE database_name <> 'memory'"
            ).fetchone()[0]
            if storage_version != f"{STORAGE_COMPATIBILITY_VERSION}+":
                raise ValueError("Existing source database has an incompatible storage version")
            if not _table_exists(connection, MANIFEST_TABLE):
                raise ValueError("Existing source database is not a MovieVerse prepared source database")
            raw_manifest = connection.execute(
                f"SELECT manifest_json FROM {MANIFEST_TABLE}"
            ).fetchall()
            if len(raw_manifest) != 1:
                raise ValueError("Existing source database manifest is malformed")
            manifest = json.loads(raw_manifest[0][0])
            if manifest.get("contract_version") != CONTRACT_VERSION:
                raise ValueError("Existing source database contract does not match")
            if manifest.get("source_sha256") != source_hashes:
                raise ValueError("Existing source database was prepared from different CSV files")
            for name, expected_schema in SOURCE_SCHEMAS.items():
                if not _table_exists(connection, f"source_{name}"):
                    raise ValueError(f"Existing source database is missing source_{name}")
                if _schema(connection, f"source_{name}") != expected_schema:
                    raise ValueError(f"Existing source_{name} schema does not match the source contract")
            counts = _counts(connection)
            if counts != manifest.get("counts"):
                raise ValueError("Existing source database row counts do not match its manifest")
            logical_fingerprints = _logical_fingerprints(connection)
            if logical_fingerprints != manifest.get("logical_sha256"):
                raise ValueError("Existing source database values differ from its preparation manifest")
            _validate_tables(connection)
    except (duckdb.Error, OSError, json.JSONDecodeError) as error:
        raise ValueError("Existing source database could not be safely verified") from error
    return {
        "database": str(database_path),
        "storage_version": storage_version,
        "source_sha256": source_hashes,
        "logical_sha256": logical_fingerprints,
        "counts": counts,
        "raw_hashes_unchanged": True,
        "reused_existing_database": True,
        "validation_passed": True,
    }


def _counts(connection: duckdb.DuckDBPyConnection) -> dict[str, int]:
    return {
        "movies": int(connection.execute("SELECT COUNT(*) FROM source_movies").fetchone()[0]),
        "ratings": int(connection.execute("SELECT COUNT(*) FROM source_ratings").fetchone()[0]),
        "rating_users": int(connection.execute("SELECT COUNT(DISTINCT userId) FROM source_ratings").fetchone()[0]),
        "unrated_movies": int(
            connection.execute(
                "SELECT COUNT(*) FROM source_movies m WHERE NOT EXISTS "
                "(SELECT 1 FROM source_ratings r WHERE r.movieId = m.movieId)"
            ).fetchone()[0]
        ),
    }


def _logical_fingerprints(connection: duckdb.DuckDBPyConnection) -> dict[str, str]:
    """Hash typed source values in deterministic primary-key order."""
    fingerprints: dict[str, str] = {}
    for name, order_by in (
        ("movies", '"movieId"'),
        ("ratings", '"userId", "movieId"'),
    ):
        digest = hashlib.sha256()
        cursor = connection.execute(f"SELECT * FROM source_{name} ORDER BY {order_by}")
        while batch := cursor.fetchmany(2_000):
            for row in batch:
                digest.update(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
                digest.update(b"\n")
        fingerprints[name] = digest.hexdigest()
    return fingerprints


def _validate_tables(connection: duckdb.DuckDBPyConnection) -> None:
    for name, expected_schema in SOURCE_SCHEMAS.items():
        if _schema(connection, f"source_{name}") != expected_schema:
            raise ValueError(f"Prepared source_{name} schema does not match the explicit source contract")
    invalid_references = connection.execute(
        "SELECT COUNT(*) FROM source_ratings r LEFT JOIN source_movies m USING (movieId) "
        "WHERE m.movieId IS NULL"
    ).fetchone()[0]
    if invalid_references:
        raise ValueError("Source database contains invalid movie references")
    duplicate_movies = connection.execute(
        "SELECT COUNT(*) FROM (SELECT movieId FROM source_movies GROUP BY movieId HAVING COUNT(*) <> 1)"
    ).fetchone()[0]
    duplicate_ratings = connection.execute(
        "SELECT COUNT(*) FROM (SELECT userId, movieId FROM source_ratings "
        "GROUP BY userId, movieId HAVING COUNT(*) <> 1)"
    ).fetchone()[0]
    invalid_ratings = connection.execute(
        "SELECT COUNT(*) FROM source_ratings WHERE rating < 0.5 OR rating > 5.0 "
        "OR rating * 2 <> floor(rating * 2) OR userId <= 0 OR movieId <= 0"
    ).fetchone()[0]
    if duplicate_movies or duplicate_ratings or invalid_ratings:
        raise ValueError("Source database no longer satisfies MovieLens key and rating rules")


def prepare_sources(
    data_dir: Path = DEFAULT_DATA_DIR,
    database_path: Path = DEFAULT_DATABASE,
) -> dict[str, Any]:
    """Create or safely verify the disposable full-data DuckDB source database.

    Stage 2A's converter validates the CSV contract and writes typed Parquet to
    a temporary directory. An existing output is never overwritten: a matching
    prior database is verified and reused, while an unrelated or stale file is
    rejected.
    """
    target = _validate_target(database_path)
    source_dir = data_dir.resolve()
    source_paths = {name: source_dir / f"{name}.csv" for name in SOURCE_SCHEMAS}
    if any(not path.is_file() for path in source_paths.values()):
        raise FileNotFoundError("Both movies.csv and ratings.csv are required")
    source_hashes = {name: _sha256(path) for name, path in source_paths.items()}

    if target.exists():
        return _inspect_database(target, source_hashes)

    conversion_path = REPOSITORY_ROOT / "experiments" / "data_engineering" / "parquet_duckdb"
    if str(conversion_path) not in sys.path:
        sys.path.insert(0, str(conversion_path))
    from conversion import convert_dataset  # imported after adding the isolated Stage 2A module path

    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    created_target = False
    try:
        with tempfile.TemporaryDirectory(prefix="movieverse-dbt-parquet-") as temporary_dir:
            parquet_dir = Path(temporary_dir)
            conversion_report = convert_dataset(
                data_dir=source_dir,
                output_dir=parquet_dir,
                compressions=("zstd",),
            )
            if not conversion_report["raw_hashes_unchanged"]:
                raise ValueError("Raw MovieLens files changed during source validation")
            counts = {
                "movies": conversion_report["source_files"]["movies"]["row_count"],
                "ratings": conversion_report["source_files"]["ratings"]["row_count"],
            }
            if source_dir == DEFAULT_DATA_DIR.resolve():
                # The converter exposes unrated movies; distinct users are checked
                # after loading the typed Parquet into the final source database.
                if counts != {key: EXPECTED_COUNTS[key] for key in ("movies", "ratings")}:
                    raise ValueError("Full MovieLens CSV counts differ from the approved source contract")
                if conversion_report["source_profile"]["unrated_movies"] != EXPECTED_COUNTS["unrated_movies"]:
                    raise ValueError("Full MovieLens unrated movie count differs from the approved source contract")

            with duckdb.connect(
                str(target),
                config={"storage_compatibility_version": STORAGE_COMPATIBILITY_VERSION},
            ) as connection:
                created_target = True
                connection.execute("SET threads = 1")
                for name, schema in SOURCE_SCHEMAS.items():
                    columns = ", ".join(f'"{column}"' for column, _ in schema)
                    parquet = parquet_dir / f"{name}_zstd.parquet"
                    connection.execute(
                        f"CREATE TABLE source_{name} AS SELECT {columns} "
                        f"FROM read_parquet({_sql_path(parquet)})"
                    )
                _validate_tables(connection)
                actual_counts = _counts(connection)
                if source_dir == DEFAULT_DATA_DIR.resolve() and actual_counts != EXPECTED_COUNTS:
                    raise ValueError("Full MovieLens counts differ from the approved source contract")
                logical_fingerprints = _logical_fingerprints(connection)
                manifest = {
                    "contract_version": CONTRACT_VERSION,
                    "storage_compatibility_version": STORAGE_COMPATIBILITY_VERSION,
                    "source_sha256": source_hashes,
                    "counts": actual_counts,
                    "logical_sha256": logical_fingerprints,
                    "columns": {
                        name: [{"name": column, "type": data_type} for column, data_type in schema]
                        for name, schema in SOURCE_SCHEMAS.items()
                    },
                }
                connection.execute(
                    f"CREATE TABLE {MANIFEST_TABLE} (manifest_json VARCHAR NOT NULL)"
                )
                connection.execute(
                    f"INSERT INTO {MANIFEST_TABLE} VALUES (?)", [json.dumps(manifest, sort_keys=True)]
                )

        final_hashes = {name: _sha256(path) for name, path in source_paths.items()}
        if final_hashes != source_hashes:
            raise ValueError("Raw MovieLens files changed during source preparation")
        return {
            "database": str(target),
            "storage_version": f"{STORAGE_COMPATIBILITY_VERSION}+",
            "source_sha256": source_hashes,
            "counts": actual_counts,
            "logical_sha256": logical_fingerprints,
            "validation_passed": True,
            "raw_hashes_unchanged": True,
            "reused_existing_database": False,
            "conversion_quality_checks": conversion_report["quality_checks"],
        }
    except Exception:
        if created_target:
            target.unlink(missing_ok=True)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    args = parser.parse_args()
    try:
        report = prepare_sources(args.data_dir, args.database)
    except (OSError, ValueError, duckdb.Error) as error:
        parser.exit(2, f"Source preparation failed: {error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
