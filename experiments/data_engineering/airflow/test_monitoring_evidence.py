from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from monitoring_evidence import (
    DAG_ID, PublicationConflict, PublicationInterrupted, TASKS, classify, emit, event,
    fixture_path, operational_report, publish,
)


class EventTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="movieverse-monitor-", dir="/tmp")))
        for name in ("inputs", "outputs", "events", "notifications", "inspection"):
            (self.root / name).mkdir()
        self.start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.end = self.start.replace(second=2)
        self.context = {
            "run_id": "manual__monitor_success",
            "logical_date": self.start,
            "data_interval_start": self.start,
            "data_interval_end": self.start.replace(day=2),
            "ti": SimpleNamespace(dag_id=DAG_ID, task_id=TASKS[0], try_number=1,
                                  start_date=self.start, end_date=self.end),
        }

    def test_structured_notification_and_error_redaction(self):
        secret = "token=some-credential"
        exception = FileNotFoundError(secret)
        payload = event(self.context, "failed", category=classify(exception), observed=self.end)
        emit(self.root, payload, notify=True)
        path, = (self.root / "notifications").iterdir()
        self.assertEqual(json.loads(path.read_text()), payload)
        self.assertNotIn(secret, path.read_text())
        self.assertEqual(payload["failure_category"], "missing_input")
        self.assertEqual(payload["logical_date"], self.start.isoformat())
        self.assertEqual(payload["duration_seconds"], 2.0)
        self.context["run_id"] = secret
        self.assertNotIn(secret, json.dumps(event(self.context, "failed", category=secret)))
        self.assertEqual(classify(RuntimeError(secret)), "unknown")

    def test_notification_write_failure_is_observable(self):
        folder = self.root / "notifications"
        folder.rmdir()
        folder.symlink_to(self.root / "inputs", target_is_directory=True)
        with self.assertLogs(level="ERROR") as captured, self.assertRaisesRegex(RuntimeError, "notification"):
            emit(self.root, event(self.context, "success"), notify=True)
        self.assertIn("movieverse_notification_failed", captured.output[0])
        self.assertEqual(len(list((self.root / "events").iterdir())), 1)

    def test_output_path_guard_and_recovery(self):
        with self.assertRaisesRegex(ValueError, "Invalid evidence"):
            fixture_path(self.root, "outputs", "../unsafe.json")
        result = fixture_path(self.root, "outputs", "recovery.json")
        payload = {"count": 3, "sum": 12}
        with self.assertRaises(PublicationInterrupted):
            publish(result, payload, interrupt=True)
        self.assertEqual(list(result.parent.iterdir()), [])
        self.assertTrue(publish(result, payload))
        self.assertFalse(publish(result, payload))
        with self.assertRaises(PublicationConflict):
            publish(result, {"count": 4})
        self.assertEqual(json.loads(result.read_text()), payload)


class ReportTests(unittest.TestCase):
    def dataset(self):
        times = {"start_date":"2026-01-01T00:00:00+00:00", "end_date":"2026-01-01T00:00:02+00:00"}
        run = "manual__monitor_retry"
        runs = [{"run_id": run, "state": "success", **times}]
        tasks = [{"run_id": run, "task_id": name, "state": "success", **times} for name in TASKS]
        events = [{"run_id": run, "task_id": name, "attempt": 2 if name == TASKS[1] else 1,
                   "status": "success"} for name in TASKS]
        events.append({"run_id": run, "task_id": TASKS[1], "attempt": 1, "status": "retry",
                       "failure_category": "temporary_transform"})
        quality = {"run_id": run, "task_id": TASKS[0], "attempt": 1, "status": "quality_pass"}
        return runs, tasks, events + [quality], events, {"successful_recoveries": 0}

    def test_attempts_are_distinct_from_task_instances(self):
        inputs = self.dataset()
        report = operational_report(*inputs)
        self.assertEqual(report["task_instances_observed"], 3)
        self.assertEqual(report["attempts_observed"], 4)
        self.assertEqual(report["retries_requested"], 1)
        self.assertEqual(report["run_duration"]["mean_seconds"], 2.0)
        shuffled = [list(reversed(items)) for items in inputs[:4]]
        self.assertEqual(report, operational_report(*shuffled, inputs[-1]))

    def test_missing_or_incomplete_evidence_is_rejected(self):
        runs, tasks, events, notifications, recovery = self.dataset()
        with self.assertRaisesRegex(ValueError, "Missing task"):
            operational_report(runs, tasks[:-1], events, notifications, recovery)
        with self.assertRaisesRegex(ValueError, "notification"):
            operational_report(runs, tasks, events, notifications[:-1], recovery)
        with self.assertRaisesRegex(ValueError, "callback sequence"):
            operational_report(runs, tasks, events[:3] + events[4:], notifications[:3], recovery)
        misplaced_quality = {**events[-1], "task_id": TASKS[1]}
        with self.assertRaisesRegex(ValueError, "Data-quality events"):
            operational_report(runs, tasks, events[:-1] + [misplaced_quality], notifications, recovery)


@unittest.skipUnless(importlib.util.find_spec("airflow"), "Optional Apache Airflow is absent")
class MonitoringDagTests(unittest.TestCase):
    def test_local_callback_wiring(self):
        from movieverse_monitoring_lab import failed, movieverse_monitoring_lab as dag, retrying, succeeded

        self.assertEqual(set(dag.task_ids), set(TASKS))
        self.assertEqual((dag.max_active_runs, dag.max_active_tasks), (1, 1))
        for task in dag.tasks:
            self.assertEqual(task.on_failure_callback, [failed])
            self.assertEqual(task.on_success_callback, [succeeded])
            self.assertEqual(task.on_retry_callback, [retrying])
