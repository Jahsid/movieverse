"""Small negative controls for fact grain and genre bridge semantics."""

from __future__ import annotations

import unittest

try:
    import duckdb
except ModuleNotFoundError:  # Keep the core application's optional dependencies isolated.
    import pytest

    pytest.skip("DuckDB dbt experiment dependency is not installed", allow_module_level=True)


class DimensionalSemanticsTests(unittest.TestCase):
    def setUp(self):
        self.connection = duckdb.connect(":memory:")
        self.connection.execute("SET threads = 1")

    def tearDown(self):
        self.connection.close()

    def test_duplicate_fact_natural_key_is_detectable(self):
        self.connection.execute(
            "CREATE TABLE facts (user_id INTEGER, movie_id INTEGER, rating DOUBLE)"
        )
        self.connection.execute("INSERT INTO facts VALUES (7, 10, 3.5), (7, 10, 4.0)")
        duplicate_pairs = self.connection.execute(
            "SELECT user_id, movie_id FROM facts GROUP BY user_id, movie_id "
            "HAVING COUNT(*) <> 1"
        ).fetchall()
        self.assertEqual(duplicate_pairs, [(7, 10)])

    def test_duplicate_bridge_pair_is_detectable(self):
        self.connection.execute(
            "CREATE TABLE bridge (movie_id INTEGER, genre_name VARCHAR)"
        )
        self.connection.execute(
            "INSERT INTO bridge VALUES (10, 'Drama'), (10, 'Drama')"
        )
        duplicate_pairs = self.connection.execute(
            "SELECT movie_id, genre_name FROM bridge GROUP BY movie_id, genre_name "
            "HAVING COUNT(*) <> 1"
        ).fetchall()
        self.assertEqual(duplicate_pairs, [(10, "Drama")])

    def test_multigenre_join_fans_out_and_must_stay_out_of_base_fact(self):
        self.connection.execute("CREATE TABLE facts (movie_id INTEGER, rating DOUBLE)")
        self.connection.execute("CREATE TABLE bridge (movie_id INTEGER, genre_name VARCHAR)")
        self.connection.execute("INSERT INTO facts VALUES (10, 5.0), (11, 3.0)")
        self.connection.execute(
            "INSERT INTO bridge VALUES (10, 'Drama'), (10, 'Comedy'), (11, 'Drama')"
        )
        fact_count = self.connection.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
        genre_join_count = self.connection.execute(
            "SELECT COUNT(*) FROM facts f JOIN bridge b USING (movie_id)"
        ).fetchone()[0]
        self.assertEqual(fact_count, 2)
        self.assertEqual(genre_join_count, 3)

    def test_genre_tokens_deduplicate_and_map_missing_to_sentinel(self):
        self.connection.execute(
            "CREATE TABLE movies (movie_id INTEGER, genres VARCHAR)"
        )
        self.connection.execute(
            "INSERT INTO movies VALUES "
            "(10, 'Drama|Comedy|Drama'), (11, '(no genres listed)'), (12, NULL)"
        )
        rows = self.connection.execute(
            "WITH parsed AS ("
            "SELECT DISTINCT movie_id, trim(unnest(string_split(genres, '|'))) AS genre_name "
            "FROM movies WHERE genres IS NOT NULL AND trim(genres) <> '' "
            "AND lower(trim(genres)) <> '(no genres listed)'"
            "), tokens AS ("
            "SELECT movie_id, genre_name FROM parsed WHERE genre_name <> '' "
            "UNION ALL SELECT movie_id, '(no genres listed)' FROM movies "
            "WHERE genres IS NULL OR trim(genres) = '' "
            "OR lower(trim(genres)) = '(no genres listed)'"
            ") SELECT DISTINCT movie_id, genre_name FROM tokens ORDER BY movie_id, genre_name"
        ).fetchall()
        self.assertEqual(
            rows,
            [
                (10, "Comedy"),
                (10, "Drama"),
                (11, "(no genres listed)"),
                (12, "(no genres listed)"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
