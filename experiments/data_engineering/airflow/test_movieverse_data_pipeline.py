import importlib.util
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pipeline_steps import FIXTURE, Pipeline, dataset_hashes, executable, scratch_path, verified_dbt_target


class PipelineTests(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(TemporaryDirectory(prefix="movieverse-pipeline-", dir="/tmp"))
        self.root = Path(scratch)
        repo = Path(__file__).resolve().parents[3]
        (self.root / "repository.txt").write_text(str(repo))
        self.pipeline = Pipeline(self.root, "manual__fixture", "fixture")

    def test_integrity_and_run_isolation(self):
        first = self.pipeline.verify_source()
        self.assertEqual(first["source_sha256"], dataset_hashes(self.pipeline.source))
        self.assertEqual(set(first["source_sha256"]), set(FIXTURE))
        other = Pipeline(self.root, "../../another/run", "fixture")
        self.assertEqual(other.verify_source(), first)
        self.assertNotEqual(other.source, self.pipeline.source)
        self.assertTrue(other.run.is_relative_to(self.root))
        with self.assertRaises(FileExistsError):
            self.pipeline.verify_source()

    def test_source_integrity_detects_changed_bytes(self):
        manifest = self.pipeline.verify_source()
        (self.pipeline.source / "ratings.csv").write_text("changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.pipeline.conversion("validate", False, manifest)

    def test_executable_and_scratch_paths(self):
        with self.assertRaises(ValueError):
            executable(self.root, "../dbt", "dbt")
        with self.assertRaises(ValueError):
            scratch_path(self.root, self.root / ".." / "database")
        bin_dir = self.root / "dbt/bin"
        bin_dir.mkdir(parents=True)
        (bin_dir / "dbt").symlink_to("/usr/bin/true")
        with self.assertRaisesRegex(ValueError, "symlink"):
            executable(self.root, "dbt", "dbt")

    def test_explicit_dbt_command(self):
        bin_dir = self.root / "dbt/bin"
        bin_dir.mkdir(parents=True)
        dbt = bin_dir / "dbt"
        dbt.touch(mode=0o700)
        project = str(self.pipeline.project)
        self.assertEqual(self.pipeline.dbt_command("test", "--exclude", "assert_fact_expected_count"),
                         [str(dbt), "test", "--exclude", "assert_fact_expected_count",
                          "--project-dir", project, "--profiles-dir", project, "--threads", "1"])

    def test_exact_duckdb_debug_target(self):
        database = self.pipeline.database
        prefix = "Debugging connection test: OK\n"
        verified_dbt_target(prefix + f'  "path": {json.dumps(str(database))},', database)
        for target in (Path("/tmp/other.duckdb"), database.with_suffix(".duckdb.bak")):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "exact"):
                verified_dbt_target(prefix + f'  "path": {json.dumps(str(target))},', database)

    def test_subprocess_failure_propagates(self):
        self.pipeline.verify_source()
        (self.root / "driver-home").mkdir()
        with self.assertRaises(subprocess.CalledProcessError):
            self.pipeline.run_command("failure", ["/usr/bin/false"])
        ledger = json.loads((self.pipeline.logs / "commands.jsonl").read_text())
        self.assertEqual(ledger["returncode"], 1)
        self.assertFalse((self.pipeline.run / "report.json").exists())


@unittest.skipUnless(importlib.util.find_spec("airflow"), "Optional Apache Airflow is absent")
class PipelineDagTests(unittest.TestCase):
    def test_seven_task_chain(self):
        from movieverse_data_pipeline import movieverse_data_pipeline as dag

        order = [
            "verify_source_integrity", "validate_source_data", "convert_to_parquet",
            "prepare_duckdb_sources", "run_dbt_models", "run_dbt_tests",
            "generate_pipeline_report",
        ]
        expected = {task: {order[i + 1]} if i + 1 < len(order) else set()
                    for i, task in enumerate(order)}
        self.assertEqual({t.task_id: t.downstream_task_ids for t in dag.tasks}, expected)
        self.assertEqual(dag.params["dataset"], "fixture")
        self.assertFalse(dag.catchup)
        self.assertFalse(dag.timetable.can_be_scheduled)
        self.assertEqual((dag.max_active_tasks, dag.max_active_runs), (1, 1))
