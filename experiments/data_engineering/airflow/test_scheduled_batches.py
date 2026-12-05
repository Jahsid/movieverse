from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import scheduled_batches as batches


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="movieverse-schedule-", dir="/tmp")))
        for name in ("ready", "late", "missing", "outputs"):
            (self.root / name).mkdir()

    def test_interval_selection_and_manual_override(self):
        first = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.assertEqual(batches.batch_day(None, first, first + timedelta(days=1)), batches.DAYS[0])
        self.assertEqual(batches.batch_day(batches.DAYS[2], None, None), batches.DAYS[2])
        for start, end in ((first, first), (first + timedelta(days=3), first + timedelta(days=4)),
                           (first.replace(tzinfo=None), first)):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                batches.batch_day(None, start, end)

    def test_file_availability_and_path_guards(self):
        day = batches.DAYS[0]
        pending = batches.input_path(self.root, "late", day)
        self.assertFalse(pending.exists())
        batches.stage_fixture(self.root, "late", day)
        self.assertTrue(pending.is_file())
        with self.assertRaises(ValueError):
            batches.artifact(self.root, "../ready", day)
        with self.assertRaises(ValueError):
            batches.artifact(self.root, "ready", "../../escape")
        missing = batches.artifact(self.root, "missing", day)
        missing.symlink_to(pending)
        with self.assertRaises(ValueError):
            batches.input_path(self.root, "missing", day)

    def test_deterministic_failure_attempts(self):
        with self.assertRaisesRegex(RuntimeError, "transient failure on attempt 1"):
            batches.enforce_attempt("transient", 1)
        batches.enforce_attempt("transient", 2)
        for attempt in (1, 2):
            with self.assertRaisesRegex(RuntimeError, f"permanent failure on attempt {attempt}"):
                batches.enforce_attempt("permanent", attempt)

    def test_three_interval_reconciliation_and_replay(self):
        for day, count, total in zip(batches.DAYS, (2, 2, 3), (8.0, 3.0, 12.0)):
            batches.stage_fixture(self.root, "ready", day)
            summary = batches.summarize_batch(self.root, "ready", day)
            self.assertEqual((summary["count"], summary["sum"], summary["average"]),
                             (count, total, total / count))
            self.assertTrue(batches.publish_batch(self.root, summary)["created"])
            self.assertFalse(batches.publish_batch(self.root, summary)["created"])
            result = batches.artifact(self.root, "outputs", day)
            self.assertEqual(json.loads(result.read_text()), summary)
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                batches.publish_batch(self.root, {**summary, "count": count + 1})
        self.assertEqual(len(list((self.root / "outputs").iterdir())), 3)

    def test_reject_duplicate_and_wrong_interval(self):
        day = batches.DAYS[0]
        batches.stage_fixture(self.root, "ready", day)
        path = batches.input_path(self.root, "ready", day)
        original = path.read_text()
        path.write_text(original + original.splitlines()[1] + "\n")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            batches.summarize_batch(self.root, "ready", day)
        path.write_text(original.replace(day, batches.DAYS[1]))
        with self.assertRaisesRegex(ValueError, "outside batch"):
            batches.summarize_batch(self.root, "ready", day)


@unittest.skipUnless(importlib.util.find_spec("airflow"), "Optional Apache Airflow is absent")
class SchedulingDagTests(unittest.TestCase):
    def test_airflow_timestamp_subclass_matches_utc_interval(self):
        import pendulum

        start = pendulum.datetime(2026, 1, 1, tz="UTC")
        end = pendulum.datetime(2026, 1, 2, tz="UTC")
        self.assertEqual(batches.batch_day(None, start, end), batches.DAYS[0])

    def test_schedule_and_failure_edges(self):
        from airflow.sdk import CronDataIntervalTimetable
        from movieverse_scheduled_batches import movieverse_bounded_catchup, movieverse_scheduled_batches

        dag = movieverse_scheduled_batches
        self.assertIsInstance(dag.timetable, CronDataIntervalTimetable)
        self.assertEqual(dag.timetable.expression, "0 0 * * *")
        self.assertFalse(dag.catchup)
        self.assertTrue(movieverse_bounded_catchup.catchup)
        for definition in (dag, movieverse_bounded_catchup):
            self.assertEqual(definition.start_date.date().isoformat(), batches.DAYS[0])
            self.assertEqual(definition.end_date.date().isoformat(), batches.DAYS[-1])
            self.assertTrue(definition.is_paused_upon_creation)
            self.assertEqual((definition.max_active_runs, definition.max_active_tasks), (1, 1))
        sensor = dag.get_task("wait_for_batch")
        transform = dag.get_task("summarize_batch")
        self.assertEqual((sensor.mode, sensor.timeout), ("reschedule", 15))
        self.assertEqual(sensor.downstream_task_ids, {"summarize_batch", "record_failure"})
        self.assertEqual(transform.downstream_task_ids, {"publish_batch", "record_failure"})
        self.assertEqual(transform.retries, 1)
        self.assertEqual(transform.retry_delay, timedelta(seconds=2))
        self.assertEqual(transform.execution_timeout, timedelta(seconds=3))
        self.assertEqual(dag.get_task("publish_batch").trigger_rule, "all_success")
        self.assertEqual(dag.get_task("record_failure").trigger_rule, "one_failed")
