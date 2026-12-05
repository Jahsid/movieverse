"""Manual TaskFlow lab using only synthetic MovieLens-style ratings."""

from datetime import datetime, timezone
import logging
import os
from pathlib import Path

from airflow.sdk import Param, dag, get_current_context, task

import taskflow_fixture as fixture


def scratch_root() -> Path:
    return Path(os.environ["MOVIEVERSE_TASKFLOW_ROOT"])


@dag(
    dag_id="movieverse_taskflow_basics",
    schedule=None,
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    max_active_tasks=1,
    params={"report_label": Param("synthetic", type="string", minLength=1, maxLength=32)},
)
def taskflow_basics():
    @task
    def extract_ratings() -> str:
        path = fixture.extract_ratings(scratch_root())
        logging.info("Wrote synthetic fixture to %s", path)
        return str(path)

    @task
    def validate_ratings(source: str) -> str:
        records = fixture.read_ratings(scratch_root(), source)
        logging.info("Validated %d rating records", len(records))
        return source

    @task(multiple_outputs=False)
    def aggregate_ratings(source: str) -> dict:
        stats = fixture.summarize(fixture.read_ratings(scratch_root(), source))
        logging.info("Rating aggregates: %s", stats)
        return stats

    @task(multiple_outputs=False)
    def check_quality(source: str) -> dict:
        quality = fixture.check_quality(fixture.read_ratings(scratch_root(), source))
        logging.info("Rating quality: %s", quality)
        return quality

    @task
    def generate_report(stats: dict, quality: dict) -> str:
        label = get_current_context()["params"]["report_label"]
        path = fixture.write_report(scratch_root(), label, stats, quality)
        logging.info("Wrote JSON report to %s", path)
        return str(path)

    validated = validate_ratings(extract_ratings())
    generate_report(aggregate_ratings(validated), check_quality(validated))


movieverse_taskflow_basics = taskflow_basics()
