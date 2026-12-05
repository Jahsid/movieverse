"""Finite scheduling and failure examples, independent of MovieVerse ingestion."""

from datetime import datetime, timedelta, timezone
import logging
import os
from pathlib import Path
from time import sleep

from airflow.sdk import CronDataIntervalTimetable, Param, PokeReturnValue, dag, get_current_context, task

import scheduled_batches as batches


def scratch_root() -> Path:
    return Path(os.environ["MOVIEVERSE_TASKFLOW_ROOT"])


def make_dag(dag_id: str, catchup: bool):
    @dag(
        dag_id=dag_id,
        schedule=CronDataIntervalTimetable("0 0 * * *", timezone="UTC"),
        start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
        end_date=datetime(2026, 1, 3, tzinfo=timezone.utc),
        catchup=catchup,
        is_paused_upon_creation=True,
        max_active_runs=1,
        max_active_tasks=1,
        params={
            "batch_date": Param(None, enum=[None, *batches.DAYS]),
            "scenario": Param("ready", enum=list(batches.SCENARIOS)),
        },
    )
    def scheduled_batches():
        @task.sensor(mode="reschedule", poke_interval=2, timeout=15, retries=0)
        def wait_for_batch() -> PokeReturnValue:
            context = get_current_context()
            day = batches.batch_day(context["params"]["batch_date"], context.get("data_interval_start"),
                                    context.get("data_interval_end"))
            path = batches.input_path(scratch_root(), context["params"]["scenario"], day)
            exists = path.is_file()
            logging.info("Batch %s present=%s", day, exists)
            return PokeReturnValue(exists, day if exists else None)

        @task(retries=1, retry_delay=timedelta(seconds=2), execution_timeout=timedelta(seconds=3),
              multiple_outputs=False)
        def summarize_batch(day: str) -> dict:
            context = get_current_context()
            scenario = context["params"]["scenario"]
            attempt = context["ti"].try_number
            logging.info("Batch %s scenario=%s attempt=%s", day, scenario, attempt)
            batches.enforce_attempt(scenario, attempt)
            if scenario == "execution_timeout":
                sleep(8)
            return batches.summarize_batch(scratch_root(), scenario, day)

        @task(trigger_rule="all_success", multiple_outputs=False)
        def publish_batch(summary: dict) -> dict:
            outcome = batches.publish_batch(scratch_root(), summary)
            logging.info("Publication outcome: %s", outcome)
            return outcome

        @task(trigger_rule="one_failed")
        def record_failure() -> None:
            logging.warning("Failed upstream task. Publication still requires upstream success.")

        available = wait_for_batch()
        summary = summarize_batch(available)
        publish_batch(summary)
        diagnostic = record_failure()
        available >> diagnostic
        summary >> diagnostic

    return scheduled_batches()


movieverse_scheduled_batches = make_dag("movieverse_scheduled_batches", False)
movieverse_bounded_catchup = make_dag("movieverse_bounded_catchup", True)
