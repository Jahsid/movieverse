"""Unit checks for database target guards; these tests do not open a database."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from experiments.data_engineering.dbt.incremental_lab.isolation import validate_disposable_database

try:
    import duckdb  # noqa: F401 - the benchmark runner is optional in the core environment.
except ModuleNotFoundError:
    CANONICAL_DB = None
    _run_dbt = None
else:
    from experiments.data_engineering.dbt.incremental_lab.run_full_benchmark import CANONICAL_DB, _run_dbt


class DatabaseIsolationTests(unittest.TestCase):
    def test_rejects_canonical_database_path_and_normalized_alias(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            canonical = root / "output" / "canonical.duckdb"
            canonical.parent.mkdir()
            canonical.touch()
            for target in (canonical, canonical.parent / ".." / "output" / "canonical.duckdb"):
                with self.subTest(target=target), self.assertRaisesRegex(ValueError, "canonical"):
                    validate_disposable_database(target, root, canonical)

    def test_rejects_paths_outside_workspace_and_non_database_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, tempfile.TemporaryDirectory() as outside:
            root = Path(temporary)
            with self.assertRaisesRegex(ValueError, "inside"):
                validate_disposable_database(Path(outside) / "unsafe.duckdb", root, root / "canonical.duckdb")
            with self.assertRaisesRegex(ValueError, "extension"):
                validate_disposable_database(root / "bad.sqlite", root, root / "canonical.duckdb")

    def test_accepts_only_a_local_disposable_duckdb_path(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = validate_disposable_database(
                root / "run" / "isolated.duckdb", root, root / "canonical.duckdb"
            )
            self.assertEqual(target, (root / "run" / "isolated.duckdb").resolve())

    @unittest.skipIf(_run_dbt is None, "DuckDB benchmark environment is not installed")
    def test_benchmark_runner_rejects_canonical_before_writing_profile(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "project"
            project.mkdir()
            with self.assertRaisesRegex(ValueError, "canonical"):
                _run_dbt(project, CANONICAL_DB, ["debug"])
            self.assertFalse((project / "profiles.yml").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
