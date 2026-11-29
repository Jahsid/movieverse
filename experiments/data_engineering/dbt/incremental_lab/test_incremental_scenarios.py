"""End-to-end controlled batch scenarios against disposable DuckDB files."""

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
except ModuleNotFoundError:
    import pytest

    pytest.skip("DuckDB dbt experiment dependency is not installed", allow_module_level=True)


LAB_DIR = Path(__file__).resolve().parent
EXPERIMENT_DIR = LAB_DIR.parent
DBT_EXE = EXPERIMENT_DIR / ".venv" / "Scripts" / "dbt.exe"


@unittest.skipUnless(DBT_EXE.is_file(), "Run with the isolated dbt experiment environment")
class IncrementalScenarioTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="movieverse-incremental-scenarios-")
        self.root = Path(self.temp.name)
        self.project = self.root / "project"
        shutil.copytree(LAB_DIR / "models", self.project / "models")
        shutil.copytree(LAB_DIR / "tests", self.project / "tests")
        shutil.copy2(LAB_DIR / "dbt_project.yml", self.project / "dbt_project.yml")
        self.database = self.root / "scenario.duckdb"
        (self.project / "profiles.yml").write_text(
            "movieverse_incremental_lab:\n"
            "  target: local\n"
            "  outputs:\n"
            "    local:\n"
            "      type: duckdb\n"
            f"      path: {json.dumps(str(self.database))}\n"
            "      schema: main\n"
            "      threads: 1\n",
            encoding="utf-8",
        )
        with duckdb.connect(
            str(self.database), config={"storage_compatibility_version": "v1.4.0"}
        ) as connection:
            connection.execute(
                "CREATE TABLE movie_reference(movie_id INTEGER PRIMARY KEY, title VARCHAR)"
            )
            connection.execute("INSERT INTO movie_reference VALUES (10, 'A'), (11, 'B')")
            connection.execute(
                "CREATE TABLE incoming_ratings(user_id INTEGER, movie_id INTEGER, rating DOUBLE, "
                "rating_timestamp_epoch BIGINT, ingestion_batch_sequence BIGINT, "
                "synthetic_ingested_at_utc TIMESTAMP)"
            )
            connection.executemany(
                "INSERT INTO incoming_ratings VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (1, 10, 3.0, 1_000, 1, "2026-01-01 00:00:00"),
                    (1, 11, 4.0, 2_000, 1, "2026-01-01 00:00:00"),
                    (2, 10, 2.5, 3_000, 1, "2026-01-01 00:00:00"),
                ],
            )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _run(self, command: str, *args: str, expect_success: bool = True) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["DBT_SEND_ANONYMOUS_USAGE_STATS"] = "false"
        for key in ("DATABASE_URL", "MOVIEVERSE_TEST_DATABASE_URL", "MOVIEVERSE_RUN_POSTGRES_INTEGRATION"):
            env.pop(key, None)
        result = subprocess.run(
            [str(DBT_EXE), command, *args, "--project-dir", str(self.project),
             "--profiles-dir", str(self.project), "--threads", "1"],
            cwd=self.project, env=env, text=True, capture_output=True, timeout=90, check=False,
        )
        if expect_success and result.returncode:
            self.fail(f"dbt {command} failed ({result.returncode}):\n{result.stdout}\n{result.stderr}")
        if not expect_success:
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def _rows(self) -> list[tuple]:
        with duckdb.connect(str(self.database), read_only=True) as connection:
            return connection.execute(
                "SELECT user_id, movie_id, rating, rating_timestamp_epoch, "
                "strftime(rating_timestamp_utc, '%Y-%m-%d %H:%M:%S'), date_key, "
                "ingestion_batch_sequence FROM fct_incremental_ratings ORDER BY user_id, movie_id"
            ).fetchall()

    @staticmethod
    def _classify(batch_rows: list[tuple], target_rows: list[tuple]) -> tuple[int, int, int]:
        existing = {(row[0], row[1]): (row[2], row[3]) for row in target_rows}
        inserted = updated = unchanged = 0
        for user_id, movie_id, rating, epoch in batch_rows:
            prior = existing.get((user_id, movie_id))
            if prior is None:
                inserted += 1
            elif prior == (rating, epoch):
                unchanged += 1
            else:
                updated += 1
        return inserted, updated, unchanged

    def test_batches_late_arrivals_contract_rejection_retry_and_full_refresh(self) -> None:
        self._run("test", "--select", "assert_incremental_input_contract")
        self._run("run", "--select", "fct_incremental_ratings", "--vars", "{through_batch_sequence: 1}")
        initial = self._rows()
        self.assertEqual(len(initial), 3)
        self.assertEqual([row[5] for row in initial], [19700101] * 3)
        self.assertEqual(
            [row[4] for row in initial],
            ["1970-01-01 00:16:40", "1970-01-01 00:33:20", "1970-01-01 00:50:00"],
        )

        with duckdb.connect(str(self.database)) as connection:
            # Existing correction and a late-arriving event with older event time.
            connection.execute(
                "INSERT INTO incoming_ratings VALUES "
                "(1, 10, 3.5, 900, 2, '2026-01-02 00:00:00'), "
                "(3, 11, 5.0, 500, 2, '2026-01-02 00:00:00')"
            )
        self._run("test", "--select", "assert_incremental_input_contract")
        self._run("run", "--select", "fct_incremental_ratings", "--vars", "{active_batch_sequence: 2}")
        after_batch_two = self._rows()
        self.assertEqual(len(after_batch_two), 4)
        self.assertIn((1, 10, 3.5, 900, "1970-01-01 00:15:00", 19700101, 2), after_batch_two)
        self.assertIn((3, 11, 5.0, 500, "1970-01-01 00:08:20", 19700101, 2), after_batch_two)
        with duckdb.connect(str(self.database), read_only=True) as connection:
            batch_two = connection.execute(
                "SELECT user_id, movie_id, rating, rating_timestamp_epoch FROM incoming_ratings "
                "WHERE ingestion_batch_sequence = 2 ORDER BY user_id, movie_id"
            ).fetchall()
        self.assertEqual(self._classify(batch_two, initial), (1, 1, 0))
        self.assertEqual(len(batch_two), 1 + 1 + 0)

        # Identical replay is idempotent; a later batch corrects a historical event.
        self._run("run", "--select", "fct_incremental_ratings", "--vars", "{active_batch_sequence: 2}")
        self.assertEqual(self._rows(), after_batch_two)
        self.assertEqual(self._classify(batch_two, after_batch_two), (0, 0, 2))
        # An older batch cannot overwrite data after a newer batch was accepted.
        self._run("run", "--select", "fct_incremental_ratings", "--vars", "{active_batch_sequence: 1}")
        self.assertEqual(self._rows(), after_batch_two)
        with duckdb.connect(str(self.database)) as connection:
            connection.execute(
                "INSERT INTO incoming_ratings VALUES (1, 10, 4.0, 800, 3, '2026-01-03 00:00:00')"
            )
        self._run("run", "--select", "fct_incremental_ratings", "--vars", "{active_batch_sequence: 3}")
        incremental = self._rows()
        self.assertEqual(len(incremental), 4)  # No implicit deletions.
        self.assertIn((1, 10, 4.0, 800, "1970-01-01 00:13:20", 19700101, 3), incremental)
        self.assertEqual(
            self._classify([(1, 10, 4.0, 800)], after_batch_two), (0, 1, 0)
        )

        # Each invalid contract is rejected before a model write; remove only the fixture row.
        invalid_batches = [
            [(4, 10, 3.0, 4_000, 4, "2026-01-04 00:00:00"),
             (4, 10, 4.0, 4_001, 4, "2026-01-04 00:00:00")],
            [(4, 10, 7.0, 4_002, 4, "2026-01-04 00:00:00")],
            [(4, 999, 3.0, 4_003, 4, "2026-01-04 00:00:00")],
        ]
        for invalid_rows in invalid_batches:
            with duckdb.connect(str(self.database)) as connection:
                connection.executemany(
                    "INSERT INTO incoming_ratings VALUES (?, ?, ?, ?, ?, ?)", invalid_rows
                )
            bad = self._run(
                "test", "--select", "assert_incremental_input_contract", expect_success=False
            )
            self.assertIn("fail", (bad.stdout + bad.stderr).lower())
            self.assertEqual(self._rows(), incremental)
            with duckdb.connect(str(self.database)) as connection:
                connection.execute("DELETE FROM incoming_ratings WHERE ingestion_batch_sequence = 4")

        # The previously rejected sequence is corrected and can be retried successfully.
        with duckdb.connect(str(self.database)) as connection:
            connection.execute(
                "INSERT INTO incoming_ratings VALUES (4, 10, 3.5, 4, 4, '2026-01-04 00:00:00')"
            )
        self._run("test", "--select", "assert_incremental_input_contract")
        self._run("run", "--select", "fct_incremental_ratings", "--vars", "{active_batch_sequence: 4}")
        incremental = self._rows()
        self.assertEqual(len(incremental), 5)
        self.assertEqual(self._classify([(4, 10, 3.5, 4)], after_batch_two), (1, 0, 0))

        # Empty batch selection is a no-op. Full rebuild over the accepted ledger matches merge output.
        self._run("run", "--select", "fct_incremental_ratings", "--vars", "{active_batch_sequence: 5}")
        self.assertEqual(self._rows(), incremental)
        self._run(
            "run", "--full-refresh", "--select", "fct_incremental_ratings",
            "--vars", "{through_batch_sequence: 4}",
        )
        self.assertEqual(self._rows(), incremental)


if __name__ == "__main__":
    unittest.main(verbosity=2)
