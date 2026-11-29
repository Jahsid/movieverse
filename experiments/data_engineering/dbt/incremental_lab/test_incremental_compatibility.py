"""Exercise dbt OSS v2 incremental capabilities in temporary DuckDB projects."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    import duckdb
except ModuleNotFoundError:  # Keep the core MovieVerse environment DuckDB-free.
    import pytest

    pytest.skip("DuckDB dbt experiment dependency is not installed", allow_module_level=True)


EXPERIMENT_DIR = Path(__file__).resolve().parents[1]
DBT_EXE = EXPERIMENT_DIR / ".venv" / "Scripts" / "dbt.exe"


@unittest.skipUnless(DBT_EXE.is_file(), "Run this test with the isolated dbt experiment environment")
class IncrementalCompatibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="movieverse-dbt-incremental-")
        self.root = Path(self.temporary.name)
        self.project = self.root / "project"
        self.models = self.project / "models"
        self.models.mkdir(parents=True)
        self.database = self.root / "incremental.duckdb"
        self._write_project()
        self._create_database()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _write_project(self) -> None:
        (self.project / "dbt_project.yml").write_text(
            'name: incremental_compatibility_probe\n'
            'version: "1.0.0"\n'
            'config-version: 2\n'
            'profile: incremental_compatibility_probe\n'
            'model-paths: ["models"]\n'
            'test-paths: ["tests"]\n'
            'target-path: "target"\n',
            encoding="utf-8",
        )
        (self.project / "profiles.yml").write_text(
            "incremental_compatibility_probe:\n"
            "  target: local\n"
            "  outputs:\n"
            "    local:\n"
            "      type: duckdb\n"
            f"      path: {json.dumps(str(self.database))}\n"
            "      schema: main\n"
            "      threads: 1\n",
            encoding="utf-8",
        )
        (self.models / "sources.yml").write_text(
            "version: 2\n"
            "sources:\n"
            "  - name: probe\n"
            "    schema: main\n"
            "    tables:\n"
            "      - name: input_ratings\n",
            encoding="utf-8",
        )
        (self.models / "merge_probe.sql").write_text(
            "{% if var('simulate_merge_failure', false) %}\n"
            "  {{ config(materialized='incremental', incremental_strategy='merge', "
            "unique_key=['user_id', 'movie_id'], "
            "incremental_predicates=[\"CAST('invalid' AS BIGINT) > 0\"]) }}\n"
            "{% else %}\n"
            "  {{ config(materialized='incremental', incremental_strategy='merge', "
            "unique_key=['user_id', 'movie_id'], "
            "incremental_predicates=['DBT_INTERNAL_DEST.ingestion_batch_sequence <= "
            "DBT_INTERNAL_SOURCE.ingestion_batch_sequence']) }}\n"
            "{% endif %}\n"
            "select user_id, movie_id, rating, rating_timestamp_epoch, ingestion_batch_sequence\n"
            "from {{ source('probe', 'input_ratings') }}\n"
            "{% if is_incremental() %}\n"
            "where ingestion_batch_sequence = {{ var('active_batch_sequence') | int }}\n"
            "  and ingestion_batch_sequence >= coalesce("
            "(select max(ingestion_batch_sequence) from {{ this }}), 0)\n"
            "{% else %}\n"
            "where ingestion_batch_sequence <= {{ var('through_batch_sequence', 1) | int }}\n"
            "qualify row_number() over (partition by user_id, movie_id "
            "order by ingestion_batch_sequence desc) = 1\n"
            "{% endif %}\n",
            encoding="utf-8",
        )
        (self.models / "append_probe.sql").write_text(
            "{{ config(materialized='incremental', incremental_strategy='append') }}\n"
            "select * from {{ source('probe', 'input_ratings') }}\n",
            encoding="utf-8",
        )
        (self.models / "delete_insert_probe.sql").write_text(
            "{{ config(materialized='incremental', incremental_strategy='delete+insert', "
            "unique_key=['user_id', 'movie_id']) }}\n"
            "select user_id, movie_id, rating, rating_timestamp_epoch, ingestion_batch_sequence\n"
            "from {{ source('probe', 'input_ratings') }}\n"
            "{% if is_incremental() %}\n"
            "where ingestion_batch_sequence = {{ var('active_batch_sequence') | int }}\n"
            "{% else %}\n"
            "where ingestion_batch_sequence <= {{ var('through_batch_sequence', 1) | int }}\n"
            "qualify row_number() over (partition by user_id, movie_id "
            "order by ingestion_batch_sequence desc) = 1\n"
            "{% endif %}\n",
            encoding="utf-8",
        )

    def _create_database(self) -> None:
        with duckdb.connect(
            str(self.database), config={"storage_compatibility_version": "v1.4.0"}
        ) as connection:
            connection.execute(
                "CREATE TABLE input_ratings (user_id INTEGER, movie_id INTEGER, rating DOUBLE, "
                "rating_timestamp_epoch BIGINT, ingestion_batch_sequence BIGINT)"
            )
            connection.executemany(
                "INSERT INTO input_ratings VALUES (?, ?, ?, ?, ?)",
                [(1, 10, 3.0, 100, 1), (1, 11, 4.0, 200, 1)],
            )

    def _run(self, *arguments: str, expected_success: bool = True) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        environment["DBT_SEND_ANONYMOUS_USAGE_STATS"] = "false"
        for name in (
            "DATABASE_URL",
            "MOVIEVERSE_TEST_DATABASE_URL",
            "MOVIEVERSE_RUN_POSTGRES_INTEGRATION",
        ):
            environment.pop(name, None)
        result = subprocess.run(
            [
                str(DBT_EXE), *arguments,
                "--project-dir", str(self.project),
                "--profiles-dir", str(self.project),
                "--threads", "1",
            ],
            cwd=self.project,
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if expected_success and result.returncode:
            self.fail(f"dbt command failed ({result.returncode}):\n{result.stdout}\n{result.stderr}")
        if not expected_success:
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def _rows(self, table: str) -> list[tuple]:
        with duckdb.connect(str(self.database), read_only=True) as connection:
            return connection.execute(
                f"SELECT * FROM {table} ORDER BY user_id, movie_id"
            ).fetchall()

    def test_merge_composite_key_predicates_replay_and_full_refresh(self) -> None:
        self._run("run", "--select", "merge_probe", "--vars", "{through_batch_sequence: 1}")
        baseline = self._rows("merge_probe")
        self.assertEqual(len(baseline), 2)

        with duckdb.connect(str(self.database)) as connection:
            connection.execute(
                "INSERT INTO input_ratings VALUES (1, 10, 2.5, 150, 2), (2, 10, 4.5, 50, 2)"
            )
        self._run("run", "--select", "merge_probe", "--vars", "{active_batch_sequence: 2}")
        changed = self._rows("merge_probe")
        self.assertEqual(len(changed), 3)
        self.assertIn((1, 10, 2.5, 150, 2), changed)
        self.assertIn((2, 10, 4.5, 50, 2), changed)  # Late event, older event time.

        self._run("run", "--select", "merge_probe", "--vars", "{active_batch_sequence: 2}")
        self.assertEqual(self._rows("merge_probe"), changed)
        self._run("run", "--full-refresh", "--select", "merge_probe", "--vars", "{through_batch_sequence: 2}")
        self.assertEqual(self._rows("merge_probe"), changed)

    def test_append_and_delete_insert_strategies_execute(self) -> None:
        self._run("run", "--select", "append_probe")
        self._run("run", "--select", "append_probe")
        self.assertEqual(len(self._rows("append_probe")), 4)

        self._run("run", "--select", "delete_insert_probe", "--vars", "{through_batch_sequence: 1}")
        with duckdb.connect(str(self.database)) as connection:
            connection.execute("INSERT INTO input_ratings VALUES (1, 10, 2.0, 101, 2)")
        self._run("run", "--select", "delete_insert_probe", "--vars", "{active_batch_sequence: 2}")
        rows = self._rows("delete_insert_probe")
        self.assertEqual(len(rows), 2)
        self.assertIn((1, 10, 2.0, 101, 2), rows)

    def test_failed_merge_keeps_target_intact_and_retry_succeeds(self) -> None:
        self._run("run", "--select", "merge_probe", "--vars", "{through_batch_sequence: 1}")
        before = self._rows("merge_probe")
        with duckdb.connect(str(self.database)) as connection:
            connection.execute("INSERT INTO input_ratings VALUES (1, 10, 2.0, 101, 2)")

        failure = self._run(
            "run", "--select", "merge_probe",
            "--vars", "{active_batch_sequence: 2, simulate_merge_failure: true}",
            expected_success=False,
        )
        self.assertIn("invalid", (failure.stdout + failure.stderr).lower())
        self.assertEqual(self._rows("merge_probe"), before)

        self._run("run", "--select", "merge_probe", "--vars", "{active_batch_sequence: 2}")
        self.assertIn((1, 10, 2.0, 101, 2), self._rows("merge_probe"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
