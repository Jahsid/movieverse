"""Manual orchestration of the isolated MovieVerse analytical pipeline."""

from datetime import datetime, timezone
import logging
import os
from pathlib import Path

from airflow.sdk import Param, dag, get_current_context, task

from pipeline_steps import Pipeline


def pipeline() -> Pipeline:
    context = get_current_context()
    return Pipeline(Path(os.environ["MOVIEVERSE_TASKFLOW_ROOT"]), context["run_id"],
                    context["params"]["dataset"])


@dag(
    dag_id="movieverse_data_pipeline",
    schedule=None,
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_tasks=1,
    max_active_runs=1,
    params={"dataset": Param("fixture", enum=["fixture", "full"])},
)
def data_pipeline():
    @task(multiple_outputs=False)
    def verify_source_integrity() -> dict:
        return pipeline().verify_source()

    @task(multiple_outputs=False)
    def validate_source_data(integrity: dict) -> dict:
        return pipeline().conversion("validate", False, integrity)

    @task(multiple_outputs=False)
    def convert_to_parquet(validated: dict) -> dict:
        converted = pipeline().conversion("convert", True, validated)
        if converted["counts"] != validated["counts"]:
            raise ValueError("Row counts differ from the validation pass")
        return converted

    @task(multiple_outputs=False)
    def prepare_duckdb_sources(converted: dict) -> dict:
        return pipeline().prepare(converted)

    @task(multiple_outputs=False)
    def run_dbt_models(prepared: dict) -> dict:
        return pipeline().transform(prepared)

    @task(multiple_outputs=False)
    def run_dbt_tests(transformed: dict) -> dict:
        return pipeline().quality(transformed)

    @task(multiple_outputs=False)
    def generate_pipeline_report(checked: dict) -> dict:
        result = pipeline().report(checked)
        logging.info("Pipeline report: %s", result)
        return result

    validated = validate_source_data(verify_source_integrity())
    prepared = prepare_duckdb_sources(convert_to_parquet(validated))
    generate_pipeline_report(run_dbt_tests(run_dbt_models(prepared)))


movieverse_data_pipeline = data_pipeline()
