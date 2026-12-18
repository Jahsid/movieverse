"""Standard-library tests for runner mechanics, independent of the ML suites."""
import contextlib
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import test_runner as runner


class RunnerTests(unittest.TestCase):
    def test_interpreters_and_selection(self):
        self.assertTrue(runner.CORE.is_absolute())
        self.assertTrue(runner.OFFLINE.is_absolute())
        command = runner.invocation(runner.CORE, "serving-synthetic", collecting=True)
        self.assertEqual(command[0], str(runner.CORE))
        self.assertIn("--collect-only", command)
        self.assertEqual({x.split("=", 1)[1] for x in command if x.startswith("--deselect=")},
                         set(runner.FULL_DATA))
        self.assertEqual(runner.LANES["core"], ("tests",))
        self.assertEqual(len(runner.LANES["offline-ml"]), 6)
        self.assertFalse(any("serving" in x for x in runner.LANES["offline-ml"]))

    def test_invalid_and_explicit_only_lanes(self):
        for lane in ("invalid", *runner.DELEGATION):
            with self.subTest(lane=lane), contextlib.redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as result:
                    runner.main([lane])
                self.assertEqual(result.exception.code, 2)

    def test_missing_environment_and_sanitized_environment(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.dict(runner.os.environ, {"MOVIEVERSE_TEST_DATABASE_URL": "sensitive",
                                                "DATABASE_URL": "sensitive"}):
                env = runner.clean_env(root)
            self.assertEqual(env["DATABASE_URL"], "sqlite://")
            self.assertEqual(env["MOVIEVERSE_RUN_POSTGRES_INTEGRATION"], "0")
            self.assertNotIn("MOVIEVERSE_TEST_DATABASE_URL", env)
            self.assertEqual(runner.dependency_probe("core", root / "missing", env)["status"],
                             "blocked_environment")

    def test_report_root_rejects_symlink_and_unignored(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".venv").mkdir()
            target = root / ".venv/test-reports"
            target.symlink_to(root, target_is_directory=True)
            with patch.object(runner, "ROOT", root):
                with self.assertRaisesRegex(ValueError, "symlink"):
                    runner.private_report_root()
                target.unlink()
                with patch.object(runner.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)):
                    with self.assertRaisesRegex(ValueError, "Git-ignored"):
                        runner.private_report_root()

    def test_subprocess_exit_and_timeout(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            env = runner.clean_env(path)
            failure = runner.supervise([sys.executable, "-c", "raise SystemExit(9)"], env, path, 5)
            self.assertEqual(failure["returncode"], 9)
            timeout = runner.supervise([sys.executable, "-c", "import time; time.sleep(10)"], env, path, 0.05)
            self.assertEqual(timeout["status"], "timeout")
            self.assertTrue(timeout["timeout"])
            self.assertLess(timeout["returncode"], 0)

    def test_classification_and_aggregate(self):
        phase = {"status": None, "guard_verified": True, "returncode": 0}
        report = {"selected": ["test.py::test_one"], "deselected": [], "collection_errors": 0,
                  "collection_skips": 0, "outcomes": {"test.py::test_one": "passed"}}
        selected = report["selected"]
        self.assertEqual(runner.classify("offline-ml", phase, report, selected), "passed")
        self.assertEqual(runner.classify("offline-ml", phase, report | {"selected": []}),
                         "incomplete_collection")
        self.assertEqual(runner.classify("offline-ml", phase, report, ["other"]),
                         "incomplete_collection")
        self.assertEqual(runner.classify("offline-ml", phase | {"guard_verified": False}, report),
                         "isolation_failure")
        self.assertEqual(runner.classify("offline-ml", phase | {"returncode": 1}, report), "failed")
        report["outcomes"][selected[0]] = "skipped"
        self.assertEqual(runner.classify("offline-ml", phase, report, selected), "unexpected_skip")
        self.assertEqual(runner.aggregate([{"status": "passed"}]), 0)
        self.assertEqual(runner.aggregate([{"status": "passed"}, {"status": "blocked_environment"}]), 1)

    def test_sanitized_reports(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            info = {"lane": "offline-ml", "status": "failed",
                    "execute": {"report": {"outcomes": {"test.py::test_one": "failed"}}}}
            runner.write_result(root, info)
            self.assertEqual(json.loads((root / "offline-ml.json").read_text()), info)
            self.assertIn('<failure', (root / "offline-ml.xml").read_text())


if __name__ == "__main__":
    unittest.main()
