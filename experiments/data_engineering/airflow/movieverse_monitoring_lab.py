"""Manual, single-slot monitoring and recovery fixture."""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from time import sleep

from airflow.sdk import Param, dag, get_current_context, task

from monitoring_evidence import DAG_ID, SCENARIOS, classify, emit, event, fixture_path, publish


class FixtureValidationError(ValueError):
    pass


class TemporaryTransformError(RuntimeError):
    pass


class PermanentTransformError(RuntimeError):
    pass


def root() -> Path:
    return Path(os.environ["MOVIEVERSE_TASKFLOW_ROOT"])


def notify(context, status):
    exception = context.get("exception")
    category = classify(exception)
    # Some callback contexts serialize the exception before dispatch. In this lab,
    # the task and its controlled scenario identify the expected failure class.
    if category == "unknown":
        category = {
            ("validate_fixture", "missing"): "missing_input",
            ("validate_fixture", "invalid"): "invalid_input",
            ("transform_fixture", "retry"): "temporary_transform",
            ("transform_fixture", "permanent"): "permanent_transform",
            ("transform_fixture", "timeout"): "execution_timeout",
            ("publish_fixture", "interrupted"): "interrupted_publication",
        }.get((context["ti"].task_id, context["params"]["scenario"]), "unknown")
    emit(root(), event(context, status, category=category), notify=True)


def succeeded(context):
    notify(context, "success")


def failed(context):
    notify(context, "failed")


def retrying(context):
    notify(context, "retry")


@dag(
    dag_id=DAG_ID, schedule=None, catchup=False,
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    is_paused_upon_creation=True, max_active_runs=1, max_active_tasks=1,
    params={"scenario": Param("success", enum=list(SCENARIOS))},
    default_args={"on_success_callback": succeeded, "on_failure_callback": failed,
                  "on_retry_callback": retrying},
)
def monitoring_lab():
    @task
    def validate_fixture() -> str:
        context = get_current_context()
        emit(root(), event(context, "started"))
        scenario = context["params"]["scenario"]
        filename = {"missing": "missing.json", "invalid": "invalid.json"}.get(scenario, "ready.json")
        try:
            rows = json.loads(fixture_path(root(), "inputs", filename).read_text())
            if not isinstance(rows, list) or not rows or any(type(rating) is not int or rating not in range(1, 6)
                                                             for rating in rows):
                raise FixtureValidationError("Expected integer ratings from 1 to 5")
        except (FileNotFoundError, FixtureValidationError, json.JSONDecodeError) as error:
            category = "missing_input" if isinstance(error, FileNotFoundError) else "invalid_input"
            emit(root(), event(context, "quality_fail", category=category))
            if isinstance(error, json.JSONDecodeError):
                raise FixtureValidationError("Fixture JSON could not be decoded") from None
            raise
        emit(root(), event(context, "quality_pass", input_count=len(rows)))
        return filename

    @task(retries=1, retry_delay=timedelta(seconds=2), execution_timeout=timedelta(seconds=3),
          multiple_outputs=False)
    def transform_fixture(filename: str) -> dict:
        context = get_current_context()
        scenario = context["params"]["scenario"]
        rows = json.loads(fixture_path(root(), "inputs", filename).read_text())
        emit(root(), event(context, "started", input_count=len(rows)))
        if scenario == "retry" and context["ti"].try_number == 1:
            raise TemporaryTransformError("Controlled transient failure")
        if scenario == "permanent":
            raise PermanentTransformError("Controlled permanent failure")
        if scenario == "timeout":
            sleep(8)
        emit(root(), event(context, "transformed", input_count=len(rows), output_count=len(rows)))
        return {"count": len(rows), "sum": sum(rows)}

    @task(multiple_outputs=False)
    def publish_fixture(summary: dict) -> dict:
        context = get_current_context()
        scenario = context["params"]["scenario"]
        emit(root(), event(context, "started", input_count=summary["count"]))
        batch = "recovery" if scenario in {"interrupted", "recover"} else scenario
        created = publish(fixture_path(root(), "outputs", f"{batch}.json"), summary,
                          interrupt=scenario == "interrupted")
        emit(root(), event(context, "published", input_count=summary["count"], output_count=summary["count"]))
        return {"batch": batch, "created": created, "count": summary["count"]}

    publish_fixture(transform_fixture(validate_fixture()))


movieverse_monitoring_lab = monitoring_lab()
