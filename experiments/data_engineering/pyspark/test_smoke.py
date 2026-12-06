"""Standard-library checks and opt-in live integration for the Spark smoke."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from smoke import (
    EXPECTED, FIXTURE, environment, process_group, reconcile,
    runtime_directory, settings, stop_group, validate_scratch,
)

JAVA_HOME = os.environ.get("JAVA_HOME")


class SmokeTests(unittest.TestCase):
    def test_minimal_configuration_and_isolated_environment(self):
        root, python, java = map(Path, ("/tmp/lab", "/lab/.venv/bin/python", "/java"))
        config = settings(root, python)
        env = environment(root, python, java)
        self.assertEqual(config["spark.master"], "local[2]")
        self.assertEqual(config["spark.driver.memory"], "768m")
        self.assertEqual(config["spark.sql.shuffle.partitions"], "4")
        self.assertEqual(config["spark.default.parallelism"], "2")
        self.assertEqual(config["spark.sql.catalogImplementation"], "in-memory")
        self.assertEqual(config["spark.driver.bindAddress"], "127.0.0.1")
        self.assertEqual(config["spark.driver.host"], "127.0.0.1")
        self.assertEqual(config["spark.ui.enabled"], "false")
        self.assertEqual(config["spark.sql.session.timeZone"], "UTC")
        self.assertEqual(env["PYSPARK_SUBMIT_ARGS"], "--driver-memory 768m pyspark-shell")
        self.assertEqual(env["PYSPARK_PYTHON"], str(python))
        self.assertEqual(env["PYSPARK_DRIVER_PYTHON"], str(python))
        self.assertNotIn("SPARK_REMOTE", env)

    def test_scratch_rejects_unexpected_parent_and_link(self):
        with TemporaryDirectory(prefix="movieverse-spark-", dir="/tmp") as name:
            root = Path(name)
            with self.assertRaises(ValueError):
                runtime_directory(root)
            for part in ("tmp", "local", "warehouse", "conf"):
                (root / part).mkdir()
            validate_scratch(root)
            (root / "warehouse").rmdir()
            (root / "warehouse").symlink_to("/tmp", target_is_directory=True)
            with self.assertRaises(ValueError):
                validate_scratch(root)

    def test_fixture_independent_expectations(self):
        ratings = [r for _, _, r in FIXTURE]
        self.assertEqual(EXPECTED, {"count": len(FIXTURE), "rating_sum": sum(ratings),
                                    "mean_rating": sum(ratings) / len(ratings),
                                    "users": len({row[0] for row in FIXTURE}),
                                    "movies": len({row[1] for row in FIXTURE})})

    def test_dataframe_sql_and_filter_mismatches_fail(self):
        filtered = [(1, 10, 4.5), (1, 20, 4.0)]
        reconcile(EXPECTED, EXPECTED, filtered)
        for bad in (({}, EXPECTED, filtered), (EXPECTED, {}, filtered),
                    (EXPECTED, EXPECTED, [])):
            with self.assertRaises(RuntimeError):
                reconcile(*bad)


    def test_shutdown_reaps_only_the_owned_child_group(self):
        process = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(30)"],
                                   start_new_session=True)
        try:
            self.assertEqual(stop_group(process), ["SIGTERM"])
            self.assertIsNotNone(process.returncode)
            self.assertFalse(process_group(process.pid))
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)


@unittest.skipUnless(os.environ.get("MOVIEVERSE_RUN_SPARK_TEST") == "1"
                     and JAVA_HOME and importlib.util.find_spec("pyspark"),
                     "requires the pinned PySpark environment and explicit live test opt-in")
class IntegrationTests(unittest.TestCase):
    def test_session_workers_results_and_shutdown(self):
        script = Path(__file__).with_name("smoke.py")
        run = subprocess.run([sys.executable, "-B", script, "--python", sys.executable,
                              "--java-home", JAVA_HOME], capture_output=True,
                             text=True, timeout=150)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(Path(run.stdout.split("Evidence: ", 1)[1].strip()).read_text())
        self.assertEqual(report["dataframe"], EXPECTED)
        self.assertEqual(report["sql"], EXPECTED)
        self.assertEqual(report["worker_executables"], [sys.executable])
        self.assertEqual(report["worker_values"], [4, 9])
        self.assertEqual(report["spark"], "4.3.0")
        self.assertEqual(report["py4j"], "0.10.9.9")
        self.assertEqual(report["cleanup_signals"], [])
        self.assertGreater(report["session_shutdown_seconds"], 0)
