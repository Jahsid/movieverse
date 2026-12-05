"""Collect documented CLI snapshots and reconcile the bounded monitoring lab."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from time import monotonic

from monitoring_evidence import DAG_ID, SCENARIOS, fixture_path, operational_report, publish


def cli(root: Path, *args: str) -> list[dict]:
    result = subprocess.run(
        [str(root / "airflow-lab"), *args, "--output", "json"], cwd=root,
        text=True, capture_output=True, timeout=20, check=True,
    )
    records = [line for line in result.stdout.splitlines()
               if line.lstrip().startswith("[{") or line.strip() == "[]"]
    if len(records) != 1:
        raise ValueError("CLI did not produce one JSON record list")
    return json.loads(records[0])


def inspect(root: Path) -> dict:
    started = monotonic()
    runs = cli(root, "dags", "list-runs", "--limit", "20", DAG_ID)
    expected = {f"manual__monitor_{name}" for name in SCENARIOS}
    if {row["run_id"] for row in runs} != expected:
        raise ValueError("Unexpected run population")
    tasks = []
    for run in runs:
        run_id = run["run_id"]
        tasks.extend({**item, "run_id": run_id}
                     for item in cli(root, "tasks", "states-for-dag-run", DAG_ID, run_id))
    if any(item["dag_id"] != DAG_ID for item in runs + tasks):
        raise ValueError("Unexpected DAG evidence")

    def read(directory):
        return [json.loads(fixture_path(root, directory, path.name).read_text())
                for path in sorted((root / directory).glob("*.json"))]

    output = fixture_path(root, "outputs", "recovery.json")
    expected_fixture = {"count": 3, "sum": 12}
    if json.loads(output.read_text()) != expected_fixture:
        raise ValueError("Recovery output differs from the independent fixture calculation")
    paths = sorted(path.name for path in output.parent.iterdir())
    if paths != ["recovery.json", "retry.json", "success.json"]:
        raise ValueError("Partial, missing, or duplicate output artifacts")
    state_by_run = {item["run_id"]: item["state"] for item in runs}
    if state_by_run["manual__monitor_interrupted"] != "failed" or state_by_run["manual__monitor_recover"] != "success":
        raise ValueError("Recovery run states did not reconcile")
    recovery = {"interrupted_runs": 1, "successful_recoveries": 1, "output_records": expected_fixture["count"],
                "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest()}
    report = operational_report(runs, tasks, read("events"), read("notifications"), recovery)
    publish(fixture_path(root, "inspection", "operations.json"), report)
    print(f"inspection_wall_seconds={monotonic() - started:.3f}")
    print(json.dumps(report, sort_keys=True))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scratch_root", type=Path)
    inspect(parser.parse_args().scratch_root)
