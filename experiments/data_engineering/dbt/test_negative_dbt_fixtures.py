"""Run selected dbt data tests against disposable corrupted DuckDB copies."""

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
except ModuleNotFoundError:  # Keep the core application environment free of DuckDB.
    import pytest

    pytest.skip("DuckDB dbt experiment dependency is not installed", allow_module_level=True)


PROJECT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = PROJECT_DIR / "output"
SOURCE_DATABASE = OUTPUT_DIR / "movieverse_movielens_sources.duckdb"
DBT_EXE = PROJECT_DIR / ".venv" / "Scripts" / "dbt.exe"


@unittest.skipUnless(SOURCE_DATABASE.is_file() and DBT_EXE.is_file(),
                     "Prepare the full MovieLens source database in the dbt experiment first")
class NegativeDbtFixtureTests(unittest.TestCase):
    def _run_expected_failure(self, selector: str, expected_test_name: str, corrupt):
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="negative-dbt-", dir=OUTPUT_DIR) as temp_name:
            temp_dir = Path(temp_name)
            fixture_database = temp_dir / "fixture.duckdb"
            shutil.copy2(SOURCE_DATABASE, fixture_database)
            self.assertNotEqual(fixture_database.resolve(), SOURCE_DATABASE.resolve())
            with duckdb.connect(str(fixture_database)) as connection:
                corrupt(connection)

            profiles_dir = temp_dir / "profiles"
            profiles_dir.mkdir()
            (profiles_dir / "profiles.yml").write_text(
                "movieverse_dbt_lab:\n"
                "  target: local\n"
                "  outputs:\n"
                "    local:\n"
                "      type: duckdb\n"
                f"      path: {json.dumps(str(fixture_database))}\n"
                "      schema: main\n"
                "      threads: 1\n",
                encoding="utf-8",
            )

            child_env = os.environ.copy()
            child_env["DBT_SEND_ANONYMOUS_USAGE_STATS"] = "false"
            child_env.pop("DATABASE_URL", None)
            child_env.pop("MOVIEVERSE_TEST_DATABASE_URL", None)
            child_env.pop("MOVIEVERSE_RUN_POSTGRES_INTEGRATION", None)
            result = subprocess.run(
                [
                    str(DBT_EXE), "test",
                    "--project-dir", str(PROJECT_DIR),
                    "--profiles-dir", str(profiles_dir),
                    "--profile", "movieverse_dbt_lab",
                    "--select", selector,
                    "--target-path", str(temp_dir / "target"),
                    "--log-path", str(temp_dir / "logs"),
                ],
                cwd=PROJECT_DIR,
                env=child_env,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            output = result.stdout + result.stderr
            self.assertNotEqual(
                result.returncode,
                0,
                f"Expected selected dbt test {expected_test_name} to reject its corrupted fixture",
            )
            self.assertIn(expected_test_name, output)
            self.assertRegex(output, r"Failed test|Test failed")
            print(f"Expected dbt failure confirmed: {expected_test_name} detected its disposable bad fixture.")

    def test_duplicate_movie_identifier_fails_source_unique_test(self):
        def duplicate_movie(connection):
            connection.execute(
                "INSERT INTO source_movies SELECT * FROM source_movies WHERE movieId = 1"
            )

        self._run_expected_failure(
            "source_unique_movielens_source_movies_movieId",
            "source_unique_movielens_source_movies_movieId",
            duplicate_movie,
        )

    def test_invalid_rating_fails_source_contract_test(self):
        def invalid_rating(connection):
            connection.execute(
                "UPDATE source_ratings SET rating = 4.2 "
                "WHERE userId = 1 AND movieId = 1"
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM source_ratings WHERE userId = 1 AND movieId = 1 AND rating = 4.2"
                ).fetchone()[0],
                1,
            )

        self._run_expected_failure(
            "assert_source_rating_contract",
            "assert_source_rating_contract",
            invalid_rating,
        )

    def test_orphan_rating_fails_source_relationship_test(self):
        selector = (
            "source_relationships_movielens_source_ratings_movieId__movieId__"
            "source_movielens_source_movies_"
        )

        def orphan_rating(connection):
            connection.execute(
                "UPDATE source_ratings SET movieId = 99999999 "
                "WHERE userId = 1 AND movieId = 1"
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM source_ratings WHERE userId = 1 AND movieId = 99999999"
                ).fetchone()[0],
                1,
            )

        self._run_expected_failure(selector, selector, orphan_rating)

    def test_duplicate_fact_rows_fail_fact_grain_test(self):
        def duplicate_fact(connection):
            # Views copied into another DuckDB file retain the original catalog
            # qualifier. Build only the fact-shaped disposable fixture from the
            # copied source table so the corruption never touches the canonical DB.
            connection.execute("DROP VIEW fct_ratings")
            connection.execute(
                "CREATE TABLE fct_ratings AS SELECT userId AS user_id, movieId AS movie_id, "
                "rating, timestamp AS rating_timestamp_epoch, "
                "CAST(to_timestamp(timestamp) AS TIMESTAMP) AS rating_timestamp_utc, "
                "CAST(strftime(to_timestamp(timestamp), '%Y%m%d') AS INTEGER) AS date_key "
                "FROM source_ratings"
            )
            connection.execute(
                "INSERT INTO fct_ratings SELECT * FROM fct_ratings "
                "WHERE user_id = 1 AND movie_id = 1 LIMIT 1"
            )

        self._run_expected_failure(
            "assert_fact_rating_grain",
            "assert_fact_rating_grain",
            duplicate_fact,
        )

    def test_bad_fact_total_fails_aggregate_reconciliation_test(self):
        def change_fact_total(connection):
            # The copied views retain the source database's catalog name.
            # Replace the one test dependency with a local table so dbt can
            # exercise the aggregate contract wholly inside this disposable copy.
            connection.execute("DROP VIEW stg_ratings")
            connection.execute(
                "CREATE TABLE stg_ratings AS SELECT userId AS user_id, movieId AS movie_id, "
                "rating, timestamp AS rating_timestamp_epoch "
                "FROM source_ratings"
            )
            connection.execute("DROP VIEW fct_ratings")
            connection.execute(
                "CREATE TABLE fct_ratings AS SELECT userId AS user_id, movieId AS movie_id, "
                "rating, timestamp AS rating_timestamp_epoch, "
                "CAST(to_timestamp(timestamp) AS TIMESTAMP) AS rating_timestamp_utc, "
                "CAST(strftime(to_timestamp(timestamp), '%Y%m%d') AS INTEGER) AS date_key "
                "FROM source_ratings"
            )
            connection.execute(
                "UPDATE fct_ratings SET rating = rating + 0.5 "
                "WHERE user_id = 1 AND movie_id = 1"
            )

        self._run_expected_failure(
            "assert_fact_aggregate_reconciliation",
            "assert_fact_aggregate_reconciliation",
            change_fact_total,
        )

    def test_unused_genre_dimension_member_fails_exact_set_test(self):
        def add_unused_genre(connection):
            connection.execute("DROP VIEW dim_genres")
            connection.execute(
                "CREATE TABLE dim_genres (genre_name VARCHAR, is_unclassified BOOLEAN)"
            )
            connection.execute(
                "INSERT INTO dim_genres VALUES ('Action', false), ('Unused fixture genre', false)"
            )
            connection.execute("DROP VIEW int_movie_genre_tokens")
            connection.execute(
                "CREATE TABLE int_movie_genre_tokens (movie_id INTEGER, genre_name VARCHAR)"
            )
            connection.execute(
                "INSERT INTO int_movie_genre_tokens VALUES (1, 'Action')"
            )

        self._run_expected_failure(
            "assert_dim_genres_matches_tokens",
            "assert_dim_genres_matches_tokens",
            add_unused_genre,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
