"""Build and reconcile local monitoring evidence for the synthetic fixture."""

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
from statistics import mean
from tempfile import NamedTemporaryFile

DAG_ID = "movieverse_monitoring_lab"
TASKS = ("validate_fixture", "transform_fixture", "publish_fixture")
SCENARIOS = ("success", "retry", "permanent", "missing", "invalid", "timeout", "interrupted", "recover")
ERROR_SUMMARIES = {
    "missing_input": "Expected fixture is missing.",
    "invalid_input": "Fixture failed the data contract.",
    "temporary_transform": "Controlled temporary transformation failure.",
    "permanent_transform": "Controlled permanent transformation failure.",
    "execution_timeout": "Task exceeded the configured execution timeout.",
    "interrupted_publication": "Publication stopped before the final artifact was linked.",
    "publication_conflict": "Published batch differs from the proposed artifact.",
    "unknown": "Unexpected execution failure. Inspect the Airflow task log.",
}
ERROR_TYPES = {
    "FileNotFoundError": "missing_input",
    "FixtureValidationError": "invalid_input",
    "TemporaryTransformError": "temporary_transform",
    "PermanentTransformError": "permanent_transform",
    "AirflowTaskTimeout": "execution_timeout",
    "PublicationInterrupted": "interrupted_publication",
    "PublicationConflict": "publication_conflict",
}


def classify(exception) -> str:
    """Use exception type only. Never serialize its message, repr or traceback."""
    return ERROR_TYPES.get(type(exception).__name__, "unknown")


def fixture_path(root: Path, directory: str, name: str) -> Path:
    if (root.parent != Path("/tmp") or not root.name.startswith("movieverse-monitor-")
            or not root.is_dir() or root.resolve(strict=True) != root):
        raise ValueError("Expected a dedicated monitoring scratch root")
    if directory not in {"inputs", "outputs", "events", "notifications", "inspection"}:
        raise ValueError("Unknown evidence directory")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+\.(json|jsonl)", name):
        raise ValueError("Invalid evidence filename")
    folder = root / directory
    path = folder / name
    if not folder.is_dir() or folder.is_symlink() or path.is_symlink():
        raise ValueError("Cannot follow an artifact symlink")
    if path.exists() and not path.is_file():
        raise ValueError("Expected a regular artifact")
    return path


class PublicationInterrupted(RuntimeError):
    pass


class PublicationConflict(RuntimeError):
    pass


def publish(path: Path, payload: dict, *, interrupt: bool = False) -> bool:
    """Expose a complete file atomically and refuse conflicting replacements."""
    data = (json.dumps(payload, sort_keys=True, indent=2) + "\n").encode()
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            if interrupt:
                raise PublicationInterrupted("Controlled failure before publication")
            try:
                path.hardlink_to(temporary)
            except FileExistsError:
                if path.is_symlink() or path.read_bytes() != data:
                    raise PublicationConflict("Existing artifact differs")
                return False
            return True
        finally:
            temporary.unlink(missing_ok=True)


def timestamp(value) -> str | None:
    return value.isoformat() if value is not None else None


def duration(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    seconds = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
    if seconds < 0:
        raise ValueError("Timestamps are out of order")
    return seconds


def event(context: dict, status: str, *, category: str | None = None,
          input_count: int | None = None, output_count: int | None = None,
          observed: datetime | None = None) -> dict:
    ti = context["ti"]
    run_id = str(context["run_id"])
    if ti.dag_id != DAG_ID or ti.task_id not in TASKS:
        raise ValueError("Unexpected DAG or task identity")
    if not re.fullmatch(r"manual__monitor_(?:" + "|".join(SCENARIOS) + ")", run_id):
        # Preserve a join key without sending free-form user input to the log.
        run_id = "sha256_" + hashlib.sha256(run_id.encode()).hexdigest()
    if status not in {"started", "success", "failed", "retry", "quality_pass", "quality_fail", "transformed", "published"}:
        raise ValueError("Invalid event status")
    now = (observed or datetime.now(timezone.utc)).isoformat()
    start = timestamp(getattr(ti, "start_date", None))
    terminal = status in {"success", "failed", "retry"}
    end = (timestamp(getattr(ti, "end_date", None)) or now) if terminal else None
    if status in {"failed", "retry"}:
        category = category if category in ERROR_SUMMARIES else "unknown"
    elif status != "quality_fail":
        category = None
    return {
        "dag_id": DAG_ID, "run_id": run_id, "task_id": ti.task_id, "attempt": ti.try_number,
        "logical_date": timestamp(context.get("logical_date")),
        "data_interval_start": timestamp(context.get("data_interval_start")),
        "data_interval_end": timestamp(context.get("data_interval_end")),
        "status": status, "observed_at": now, "start_at": start, "end_at": end,
        "duration_seconds": duration(start, end), "input_count": input_count,
        "output_count": output_count, "failure_category": category,
        "error_summary": ERROR_SUMMARIES.get(category),
    }


def artifact_name(payload: dict) -> str:
    return f"{payload['run_id']}-{payload['task_id']}-{payload['attempt']}-{payload['status']}.json"


def emit(root: Path, payload: dict, *, notify: bool = False) -> None:
    logging.info("movieverse_event %s", json.dumps(payload, sort_keys=True))
    name = artifact_name(payload)
    publish(fixture_path(root, "events", name), payload)
    if notify:
        try:
            publish(fixture_path(root, "notifications", name), payload)
        except (OSError, ValueError, PublicationConflict):
            logging.error("movieverse_notification_failed run=%s task=%s attempt=%s",
                          payload["run_id"], payload["task_id"], payload["attempt"])
            raise RuntimeError("Local notification could not be written") from None


def statistics(values: list[float]) -> dict:
    if not values:
        return {"samples": 0, "min_seconds": None, "mean_seconds": None, "max_seconds": None}
    return {"samples": len(values), "min_seconds": min(values),
            "mean_seconds": mean(values), "max_seconds": max(values)}


def operational_report(runs: list[dict], task_rows: list[dict], events: list[dict],
                       notifications: list[dict], recovery: dict) -> dict:
    """Reconcile documented CLI snapshots with locally collected attempt events."""
    run_map = {run["run_id"]: run for run in runs}
    task_map = {(task["run_id"], task["task_id"]): task for task in task_rows}
    if len(run_map) != len(runs) or len(task_map) != len(task_rows):
        raise ValueError("Duplicate run or task-instance evidence")
    expected_tasks = {(run_id, task) for run_id in run_map for task in TASKS}
    if set(task_map) != expected_tasks or any(run["state"] not in {"success", "failed"} for run in runs):
        raise ValueError("Missing task evidence or unfinished run")
    if any(task["state"] not in {"success", "failed", "upstream_failed"} for task in task_rows):
        raise ValueError("Missing or nonterminal task state")
    attempt_events = {(item["run_id"], item["task_id"], item["attempt"], item["status"]): item
                      for item in events if item["status"] in {"success", "failed", "retry"}}
    all_events = [item for item in events if item["status"] in {"success", "failed", "retry"}]
    if len(attempt_events) != len(all_events) or any(key[:2] not in task_map for key in attempt_events):
        raise ValueError("Duplicate callback or unexpected task identity")
    if len(notifications) != len(all_events) or {
        artifact_name(payload): payload for payload in notifications
    } != {artifact_name(payload): payload for payload in all_events}:
        raise ValueError("Missing or mismatched notification evidence")

    for key, task in task_map.items():
        attempts = sorted((attempt, status) for run, name, attempt, status in attempt_events if (run, name) == key)
        if task["state"] == "upstream_failed":
            if attempts:
                raise ValueError(f"Blocked task unexpectedly executed: {key}")
            continue
        expected = [(n, "retry") for n in range(1, len(attempts))] + [(len(attempts), task["state"])]
        if not attempts or attempts != expected:
            raise ValueError(f"Missing or inconsistent callback sequence: {key}")

    def durations(items):
        values = [duration(item["start_date"], item["end_date"]) for item in items]
        if None in values:
            raise ValueError("Missing execution timestamps")
        return statistics(values)

    def incidents(category):
        return len({(item["run_id"], item["task_id"]) for item in all_events
                    if item["status"] == "failed"
                    and item["failure_category"] == category})

    quality_events = [item for item in events if item["status"].startswith("quality_")]
    observed_quality = Counter((item["run_id"], item["task_id"], item["status"])
                               for item in quality_events)
    expected_quality = Counter(
        (item["run_id"], item["task_id"], "quality_pass" if item["state"] == "success" else "quality_fail")
        for item in task_rows if item["task_id"] == "validate_fixture"
    )
    if observed_quality != expected_quality:
        raise ValueError("Data-quality events do not reconcile with validation state")
    quality = Counter(item["status"] for item in quality_events)
    return {
        "dag_id": DAG_ID, "runs_observed": len(runs), "run_states": dict(Counter(r["state"] for r in runs)),
        "task_instances_observed": len(task_rows), "task_states": dict(Counter(t["state"] for t in task_rows)),
        "attempts_observed": len(attempt_events), "retries_requested": sum(k[-1] == "retry" for k in attempt_events),
        "run_duration": durations(runs),
        "final_executed_task_duration": durations(t for t in task_rows if t["state"] != "upstream_failed"),
        "data_quality": dict(quality), "missing_input_incidents": incidents("missing_input"),
        "timeout_incidents": incidents("execution_timeout"), "notifications": len(notifications),
        "recovery": recovery,
    }
