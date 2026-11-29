"""Focused tests for a DuckDB 2.0 file readable by the dbt ADBC driver."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

try:
    import duckdb
except ModuleNotFoundError:  # Keep the root application test environment DuckDB-free.
    import pytest

    pytest.skip("DuckDB dbt experiment dependency is not installed", allow_module_level=True)

from .prepare_sample import (
    STORAGE_COMPATIBILITY_VERSION,
    prepare_sample,
)


class StorageCompatibilityTests(unittest.TestCase):
    def test_fixture_has_compatible_storage_types_and_rows(self):
        with tempfile.TemporaryDirectory(prefix="movieverse-dbt-storage-") as directory:
            database_path = Path(directory) / "compatible.duckdb"
            prepare_sample(database_path)

            with duckdb.connect(str(database_path), read_only=True) as connection:
                storage_version = connection.execute(
                    "SELECT tags['storage_version'] FROM duckdb_databases() "
                    "WHERE database_name <> 'memory'"
                ).fetchone()[0]
                self.assertEqual(storage_version, f"{STORAGE_COMPATIBILITY_VERSION}+")
                self.assertEqual(
                    connection.execute("DESCRIBE movies").fetchall(),
                    [
                        ("movieId", "INTEGER", "YES", None, None, None),
                        ("title", "VARCHAR", "YES", None, None, None),
                        ("genres", "VARCHAR", "YES", None, None, None),
                    ],
                )
                self.assertEqual(
                    connection.execute("DESCRIBE ratings").fetchall(),
                    [
                        ("userId", "INTEGER", "YES", None, None, None),
                        ("movieId", "INTEGER", "YES", None, None, None),
                        ("rating", "DOUBLE", "YES", None, None, None),
                        ("timestamp", "BIGINT", "YES", None, None, None),
                    ],
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT (SELECT COUNT(*) FROM movies), "
                        "(SELECT COUNT(*) FROM ratings)"
                    ).fetchone(),
                    (2, 3),
                )

    def test_fixture_preparation_refuses_to_overwrite_existing_path(self):
        with tempfile.TemporaryDirectory(prefix="movieverse-dbt-overwrite-") as directory:
            database_path = Path(directory) / "existing.duckdb"
            database_path.write_bytes(b"preserve-existing-file")

            with self.assertRaisesRegex(FileExistsError, "Refusing to overwrite"):
                prepare_sample(database_path)

            self.assertEqual(database_path.read_bytes(), b"preserve-existing-file")


if __name__ == "__main__":
    unittest.main()
