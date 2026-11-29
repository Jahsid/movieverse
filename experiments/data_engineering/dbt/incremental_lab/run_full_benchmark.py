"""Run bounded full-MovieLens incremental vs full-refresh experiments locally."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import platform
import shutil
import subprocess
import tempfile
import time
import uuid
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb

from experiments.data_engineering.dbt.prepare_sources import _sha256

from .isolation import validate_disposable_database


LAB_DIR = Path(__file__).resolve().parent
DBT_ROOT = LAB_DIR.parent
OUTPUT_ROOT = DBT_ROOT / "output"
CANONICAL_DB = OUTPUT_ROOT / "movieverse_movielens_sources.duckdb"
RAW_DIR = Path(__file__).resolve().parents[4] / "data" / "raw"
BASELINE_HASHES = {
    "movies.csv": "5a5f32dd9bb3797b8e728a1b98958789d2b13f294a69fdfbc5727f8a9611aa07",
    "ratings.csv": "aa289ca83157595d0df6aea1be6a4ded676ddc4385472e8313a8ed9805352646",
}
DBT_EXE = DBT_ROOT / ".venv" / "Scripts" / "dbt.exe"


def _hashes() -> dict[str, str]:
    return {name: _sha256(RAW_DIR / name) for name in BASELINE_HASHES}


def _assert_baselines() -> dict[str, str]:
    actual = _hashes()
    if actual != BASELINE_HASHES:
        raise RuntimeError("Raw MovieLens files differ from the recorded baseline")
    return actual


def _memory_counters_type() -> type[ctypes.Structure]:
    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    return Counters


def _run_dbt(project: Path, database: Path, args: list[str]) -> dict[str, Any]:
    database = validate_disposable_database(database, project.parent, CANONICAL_DB)
    profiles = project / "profiles.yml"
    profiles.write_text(
        "movieverse_incremental_lab:\n  target: local\n  outputs:\n    local:\n"
        "      type: duckdb\n"
        f"      path: {json.dumps(str(database))}\n"
        "      schema: main\n      threads: 1\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["DBT_SEND_ANONYMOUS_USAGE_STATS"] = "false"
    for key in ("DATABASE_URL", "MOVIEVERSE_TEST_DATABASE_URL", "MOVIEVERSE_RUN_POSTGRES_INTEGRATION"):
        env.pop(key, None)
    command = [str(DBT_EXE), *args, "--project-dir", str(project), "--profiles-dir", str(project), "--threads", "1"]
    start = time.perf_counter()
    peak = None
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as stdout_file, tempfile.TemporaryFile(
        mode="w+t", encoding="utf-8"
    ) as stderr_file:
        process = subprocess.Popen(
            command, cwd=project, env=env, stdout=stdout_file, stderr=stderr_file, text=True
        )
        counters_type = _memory_counters_type() if os.name == "nt" else None
        handle = None
        if counters_type is not None:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle.restype = wintypes.BOOL
            psapi.GetProcessMemoryInfo.argtypes = [
                wintypes.HANDLE, ctypes.POINTER(counters_type), wintypes.DWORD
            ]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            handle = kernel32.OpenProcess(0x0400 | 0x0010, False, process.pid)
        try:
            deadline = time.monotonic() + 300
            while process.poll() is None:
                if time.monotonic() >= deadline:
                    process.terminate()
                    process.wait(timeout=10)
                    raise TimeoutError("dbt command exceeded the 300-second safety limit")
                if handle and counters_type:
                    counters = counters_type()
                    counters.cb = ctypes.sizeof(counters)
                    if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                        peak = max(peak or 0, int(counters.PeakWorkingSetSize))
                time.sleep(0.05)
            process.wait()
        finally:
            if handle:
                kernel32.CloseHandle(handle)
        stdout_file.seek(0)
        stderr_file.seek(0)
        stdout = stdout_file.read()
        stderr = stderr_file.read()
    wall_seconds = time.perf_counter() - start
    if process.returncode:
        # dbt output contains no profile URL/password (the profile is local DuckDB only).
        raise RuntimeError(f"dbt exited with code {process.returncode}: {stdout[-3000:]} {stderr[-3000:]}")
    artifact = project / "target" / "run_results.json"
    model_seconds = None
    if artifact.is_file():
        try:
            results = json.loads(artifact.read_text(encoding="utf-8")).get("results", [])
            model_seconds = sum(float(item.get("execution_time", 0)) for item in results)
        except (ValueError, TypeError, OSError):
            model_seconds = None
    return {
        "command": args[0],
        "cli_wall_seconds": wall_seconds,
        "dbt_reported_execution_seconds": model_seconds,
        "peak_dbt_process_working_set_mib": round(peak / (1024 * 1024), 3) if peak else None,
        "memory_scope": "dbt CLI process peak working set sampled on Windows; excludes parent Python process",
    }


def _prepare_copy(target: Path) -> tuple[int, int]:
    target = validate_disposable_database(target, OUTPUT_ROOT, CANONICAL_DB)
    shutil.copy2(CANONICAL_DB, target)
    with duckdb.connect(str(target)) as connection:
        storage = connection.execute(
            "SELECT tags['storage_version'] FROM duckdb_databases() WHERE database_name <> 'memory'"
        ).fetchone()[0]
        if storage != "v1.4.0+":
            raise RuntimeError("Copied source database has an unexpected storage version")
        connection.execute(
            "CREATE TABLE movie_reference AS SELECT movieId::INTEGER AS movie_id, title FROM source_movies"
        )
        connection.execute(
            "CREATE TABLE incoming_ratings (user_id INTEGER, movie_id INTEGER, rating DOUBLE, "
            "rating_timestamp_epoch BIGINT, ingestion_batch_sequence BIGINT, "
            "synthetic_ingested_at_utc TIMESTAMP)"
        )
        connection.execute(
            "INSERT INTO incoming_ratings SELECT userId, movieId, rating, timestamp, 1, "
            "TIMESTAMP '2026-01-01 00:00:00' FROM source_ratings"
        )
        # Deterministic batch 2: 100 corrections and 100 new late-arriving ratings.
        connection.execute(
            "INSERT INTO incoming_ratings "
            "SELECT user_id, movie_id, CASE WHEN rating < 5.0 THEN rating + 0.5 ELSE rating - 0.5 END, "
            "rating_timestamp_epoch, 2, TIMESTAMP '2026-01-02 00:00:00' "
            "FROM incoming_ratings WHERE ingestion_batch_sequence = 1 "
            "ORDER BY user_id, movie_id LIMIT 100"
        )
        connection.execute(
            "INSERT INTO incoming_ratings "
            "SELECT 20000 + row_number() OVER (ORDER BY movie_id)::INTEGER, movie_id, "
            "CASE WHEN movie_id % 2 = 0 THEN 3.0 ELSE 4.5 END, 1, 2, "
            "TIMESTAMP '2026-01-02 00:00:00' FROM "
            "(SELECT movie_id FROM movie_reference ORDER BY movie_id LIMIT 100)"
        )
        return (
            int(connection.execute("SELECT count(*) FROM source_ratings").fetchone()[0]),
            int(connection.execute("SELECT count(*) FROM incoming_ratings WHERE ingestion_batch_sequence = 2").fetchone()[0]),
        )


def _copy_project(root: Path) -> Path:
    project = root / "project"
    shutil.copytree(LAB_DIR / "models", project / "models")
    shutil.copytree(LAB_DIR / "tests", project / "tests")
    shutil.copy2(LAB_DIR / "dbt_project.yml", project / "dbt_project.yml")
    return project


def _logical_fingerprint(database: Path) -> tuple[str, int]:
    with duckdb.connect(str(database), read_only=True) as connection:
        result = connection.execute(
            "SELECT * FROM fct_incremental_ratings ORDER BY user_id, movie_id"
        ).fetchall()
    digest = hashlib.sha256(json.dumps(result, separators=(",", ":"), default=str).encode()).hexdigest()
    return digest, len(result)


def run(repetitions: int, output_path: Path) -> list[dict[str, Any]]:
    if repetitions < 1 or repetitions > 5:
        raise ValueError("repetitions must be between 1 and 5")
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    output = output_path.resolve()
    if not output.is_relative_to(OUTPUT_ROOT.resolve()):
        raise ValueError("Result JSONL must be written under the ignored dbt output directory")
    if not CANONICAL_DB.is_file() or not DBT_EXE.is_file():
        raise FileNotFoundError("Prepare canonical sources and the isolated dbt environment first")
    hashes_before = _assert_baselines()
    run_id = uuid.uuid4().hex
    records: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="incremental-benchmark-", dir=OUTPUT_ROOT) as temporary:
        root = Path(temporary)
        for repetition in range(1, repetitions + 1):
            strategy_dbs: dict[str, Path] = {}
            batch_counts = None
            for strategy in ("full_refresh", "incremental"):
                strategy_root = root / f"rep-{repetition}-{strategy}"
                strategy_root.mkdir()
                database = strategy_root / "lab.duckdb"
                batch_counts = _prepare_copy(database)
                strategy_dbs[strategy] = database
                project = _copy_project(strategy_root)
                _run_dbt(project, database, ["test", "--select", "assert_incremental_input_contract"])
                if strategy == "full_refresh":
                    measurement = _run_dbt(
                        project, database,
                        ["run", "--full-refresh", "--select", "fct_incremental_ratings", "--vars", "{through_batch_sequence: 2}"],
                    )
                else:
                    _run_dbt(
                        project, database,
                        ["run", "--full-refresh", "--select", "fct_incremental_ratings", "--vars", "{through_batch_sequence: 1}"],
                    )
                    before_hash, before_count = _logical_fingerprint(database)
                    measurement = _run_dbt(
                        project, database,
                        ["run", "--select", "fct_incremental_ratings", "--vars", "{active_batch_sequence: 2}"],
                    )
                    after_hash, after_count = _logical_fingerprint(database)
                    if after_count != before_count + 100 or after_hash == before_hash:
                        raise RuntimeError("Incremental delta did not produce the expected new state")
                fingerprint, target_count = _logical_fingerprint(database)
                records.append({
                    "run_id": run_id,
                    "record_type": "measurement",
                    "repetition": repetition,
                    "strategy": strategy,
                    "base_rows": batch_counts[0],
                    "batch_2_rows": batch_counts[1],
                    "source_ledger_rows": batch_counts[0] + batch_counts[1],
                    "target_rows": target_count,
                    "target_logical_sha256": fingerprint,
                    "inserted_in_batch_2": 100 if strategy == "incremental" else None,
                    "updated_in_batch_2": 100 if strategy == "incremental" else None,
                    "unchanged_in_batch_2": 0 if strategy == "incremental" else None,
                    **measurement,
                    "created_at_utc": datetime.now(timezone.utc).isoformat(),
                    "threads": 1,
                    "python_version": platform.python_version(),
                    "platform": platform.platform(),
                    "duckdb_python_version": duckdb.__version__,
                    "dbt_oss_version": "2.0.11",
                })
                with output.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps({**records[-1], "raw_hashes_before": hashes_before}, sort_keys=True) + "\n")
                    stream.flush()
            if _logical_fingerprint(strategy_dbs["full_refresh"])[0] != _logical_fingerprint(strategy_dbs["incremental"])[0]:
                raise RuntimeError("Incremental output differs from full-refresh output")
    hashes_after = _assert_baselines()
    if hashes_before != hashes_after:
        raise RuntimeError("Raw MovieLens hashes changed during benchmark")
    with output.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "record_type": "run_complete", "run_id": run_id,
            "raw_hashes_before": hashes_before, "raw_hashes_after": hashes_after,
            "raw_hashes_unchanged": True, "measurement_records": len(records),
        }, sort_keys=True) + "\n")
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--output", type=Path, default=OUTPUT_ROOT / "incremental_benchmark.jsonl")
    args = parser.parse_args()
    for result in run(args.repetitions, args.output):
        print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
