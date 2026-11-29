"""Isolated source preparation contract tests using standard-library unittest."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

try:
    import duckdb
except ModuleNotFoundError:  # Keep the root application test environment DuckDB-free.
    import pytest

    pytest.skip("DuckDB dbt experiment dependency is not installed", allow_module_level=True)

from .prepare_sources import (
    OUTPUT_ROOT,
    SOURCE_SCHEMAS,
    _sha256,
    prepare_sources,
)


class PrepareSourcesTests(unittest.TestCase):
    def setUp(self):
        OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="source-test-", dir=OUTPUT_ROOT)
        self.root = Path(self.temporary.name)
        self.data_dir = self.root / "raw"
        self.data_dir.mkdir()
        self.database_path = self.root / "sample_sources.duckdb"
        self._write_sources(
            movies=[
                {"movieId": 1, "title": "Example (2001)", "genres": "Drama"},
                {"movieId": 2, "title": "Unrated", "genres": ""},
            ],
            ratings=[
                {"userId": 3, "movieId": 1, "rating": 4.5, "timestamp": 964982703},
                {"userId": 4, "movieId": 1, "rating": 3.0, "timestamp": 964982224},
            ],
        )

    def tearDown(self):
        self.temporary.cleanup()

    def _write_csv(self, filename, fieldnames, rows):
        with (self.data_dir / filename).open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    def _write_sources(self, movies, ratings):
        self._write_csv("movies.csv", ["movieId", "title", "genres"], movies)
        self._write_csv("ratings.csv", ["userId", "movieId", "rating", "timestamp"], ratings)

    def test_creates_typed_validated_database_and_reuses_it(self):
        before = {name: _sha256(self.data_dir / f"{name}.csv") for name in SOURCE_SCHEMAS}
        first = prepare_sources(self.data_dir, self.database_path)
        self.assertEqual(first["counts"], {
            "movies": 2,
            "ratings": 2,
            "rating_users": 2,
            "unrated_movies": 1,
        })
        self.assertTrue(first["validation_passed"])
        self.assertTrue(first["raw_hashes_unchanged"])
        with duckdb.connect(str(self.database_path), read_only=True) as connection:
            self.assertEqual(
                [(row[0], row[1]) for row in connection.execute("DESCRIBE source_movies").fetchall()],
                SOURCE_SCHEMAS["movies"],
            )
            self.assertEqual(
                [(row[0], row[1]) for row in connection.execute("DESCRIBE source_ratings").fetchall()],
                SOURCE_SCHEMAS["ratings"],
            )
            self.assertEqual(
                connection.execute("SELECT tags['storage_version'] FROM duckdb_databases() "
                                   "WHERE database_name <> 'memory'").fetchone()[0],
                "v1.4.0+",
            )
            self.assertEqual(
                connection.execute(
                    "SELECT genres FROM source_movies WHERE movieId = 1"
                ).fetchone()[0],
                "Drama",
            )
            self.assertIsNone(
                connection.execute(
                    "SELECT genres FROM source_movies WHERE movieId = 2"
                ).fetchone()[0]
            )
        second = prepare_sources(self.data_dir, self.database_path)
        self.assertTrue(second["reused_existing_database"])
        self.assertEqual(second["source_sha256"], first["source_sha256"])
        self.assertEqual(second["logical_sha256"], first["logical_sha256"])
        self.assertTrue(second["raw_hashes_unchanged"])
        after = {name: _sha256(self.data_dir / f"{name}.csv") for name in SOURCE_SCHEMAS}
        self.assertEqual(before, after)

    def test_refuses_unrelated_existing_database_without_changing_it(self):
        self.database_path.write_bytes(b"keep-this-file")
        with self.assertRaisesRegex(ValueError, "could not be safely verified"):
            prepare_sources(self.data_dir, self.database_path)
        self.assertEqual(self.database_path.read_bytes(), b"keep-this-file")

    def test_rejects_duplicate_movie_keys(self):
        self._write_sources(
            movies=[
                {"movieId": 1, "title": "One", "genres": "Drama"},
                {"movieId": 1, "title": "Duplicate", "genres": "Drama"},
            ],
            ratings=[{"userId": 3, "movieId": 1, "rating": 4.0, "timestamp": 12}],
        )
        with self.assertRaisesRegex(ValueError, "duplicate_movie_rows=2"):
            prepare_sources(self.data_dir, self.database_path)
        self.assertFalse(self.database_path.exists())

    def test_rejects_invalid_rating_values_and_movie_references(self):
        self._write_sources(
            movies=[{"movieId": 1, "title": "One", "genres": "Drama"}],
            ratings=[{"userId": 3, "movieId": 99, "rating": 4.2, "timestamp": 12}],
        )
        with self.assertRaisesRegex(ValueError, "source validation failed"):
            prepare_sources(self.data_dir, self.database_path)
        self.assertFalse(self.database_path.exists())

    def test_rejects_duplicate_user_movie_rating_pairs(self):
        duplicate = {"userId": 3, "movieId": 1, "rating": 4.5, "timestamp": 964982703}
        self._write_sources(
            movies=[{"movieId": 1, "title": "One", "genres": "Drama"}],
            ratings=[duplicate, duplicate],
        )
        with self.assertRaisesRegex(ValueError, "duplicate_rating_rows=2"):
            prepare_sources(self.data_dir, self.database_path)
        self.assertFalse(self.database_path.exists())

    def test_rejects_targets_outside_experiment_output(self):
        with tempfile.TemporaryDirectory() as outside:
            with self.assertRaisesRegex(ValueError, "inside the dbt experiment output"):
                prepare_sources(self.data_dir, Path(outside) / "unrelated.duckdb")


if __name__ == "__main__":
    unittest.main()
