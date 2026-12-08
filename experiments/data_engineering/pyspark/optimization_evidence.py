"""Result signatures, scoped Spark configuration and compact plan evidence."""

from collections import Counter
from contextlib import contextmanager, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re


@contextmanager
def session_settings(spark, **changes):
    """Restore effective values even when an action or a check fails."""
    previous = {key: spark.conf.get(key) if spark.conf.isModifiable(key) else None for key in changes}
    if any(value is None for value in previous.values()):
        raise ValueError("Expected modifiable Spark session settings with effective defaults")
    try:
        for key, value in changes.items():
            spark.conf.set(key, value)
            if spark.conf.get(key) != str(value):
                raise ValueError(f"Spark did not apply {key}")
        yield
    finally:
        for key, value in previous.items():
            spark.conf.set(key, value)
        if any(spark.conf.get(key) != value for key, value in previous.items()):
            raise RuntimeError("Spark session settings were not restored")


def signature(rows):
    """Hash the canonical, order-independent multiset of small result rows."""
    canonical = sorted(json.dumps(list(row), separators=(",", ":")) for row in rows)
    return sha256("\n".join(canonical).encode()).hexdigest()


def summarize_distribution(rows, partitions, expected_count):
    counts = [0] * partitions
    seen = set()
    for partition, count in rows:
        if not 0 <= partition < partitions or partition in seen or count < 0:
            raise ValueError("Invalid partition distribution")
        seen.add(partition)
        counts[partition] = count
    if sum(counts) != expected_count:
        raise ValueError("Partition counts do not reconcile")
    return {"partitions": partitions, "counts": counts, "minimum": min(counts), "maximum": max(counts)}


OPERATORS = re.compile(
    r"\b(?:AdaptiveSparkPlan|AQEShuffleRead|ShuffleQueryStage|BroadcastQueryStage|"
    r"BroadcastExchange|Exchange|HashAggregate|ObjectHashAggregate|SortMergeJoin|BroadcastHashJoin|"
    r"ShuffledHashJoin|Sort|Project|Filter|FileScan|Scan|Coalesce|InMemoryTableScan|"
    r"InMemoryRelation|Repartition|RepartitionByExpression)\b"
)


def plan_summary(text):
    operators = []
    for line in text.splitlines():
        if match := OPERATORS.search(line):
            operators.append(match[0])
    clean = re.sub(r"#[0-9]+[A-Z]?", "#_", text)
    clean = re.sub(r"(?:file:)?/(?:workspaces/[^\s,\]]+|tmp/[^\s,\]]+)", "<local-path>", clean)
    # Keep sections and compact representative operator/detail lines.
    excerpts = [
        line[:320] for line in clean.splitlines()
        if ("==" in line or OPERATORS.search(line) or any(
            label in line for label in ("ReadSchema:", "PushedFilters:", "DataFilters:", "PartitionFilters:",
                                        "Condition:", "Output:")))
    ][:46]
    executed = text.split("== Initial Plan ==", 1)[0]
    final_operators = Counter(OPERATORS.findall(executed))
    return {"operators": dict(sorted(Counter(operators).items())),
            "final_operators": dict(sorted(final_operators.items())),
            "final_adaptive": "isFinalPlan=true" in text, "coalesced_read": "coalesced" in text,
            "excerpt": excerpts}


def explain(frame, mode="formatted"):
    buffer = StringIO()
    with redirect_stdout(buffer):
        frame.explain(mode=mode)
    return plan_summary(buffer.getvalue())


def event_metrics(directory: Path, *, include_input=False):
    """Summarize Spark 4.3 task event fields without exporting raw logs."""
    stages = {}
    metrics = {}
    logs = [path for path in directory.rglob("*")
            if path.is_file() and not path.name.startswith(".")
            and (path.name.startswith("events_") or path.parent == directory)
            and not path.name.endswith(".crc")]
    try:
        for path in sorted(logs):
            with path.open(encoding="utf-8") as stream:
                for line in stream:
                    event = json.loads(line)
                    if event.get("Event") == "SparkListenerJobStart":
                        group = (event.get("Properties") or {}).get("spark.jobGroup.id")
                        if group:
                            for stage in event["Stage IDs"]:
                                stages.setdefault(stage, group)
                    if event.get("Event") != "SparkListenerTaskEnd":
                        continue
                    group = stages.get(event.get("Stage ID"))
                    task = event.get("Task Metrics")
                    if not group or not task or event.get("Task End Reason", {}).get("Reason") != "Success":
                        continue
                    reads = task.get("Shuffle Read Metrics", {})
                    writes = task.get("Shuffle Write Metrics", {})
                    totals = metrics.setdefault(group, Counter())
                    totals.update({
                        "successful_tasks": 1,
                        "shuffle_read_bytes": reads.get("Remote Bytes Read", 0) + reads.get("Local Bytes Read", 0),
                        "shuffle_write_bytes": writes.get("Shuffle Bytes Written", 0),
                        "memory_spilled_bytes": task.get("Memory Bytes Spilled", 0),
                        "disk_spilled_bytes": task.get("Disk Bytes Spilled", 0),
                    })
                    if include_input and (inputs := task.get("Input Metrics")) is not None:
                        totals.update({"input_tasks_with_metrics": 1,
                                       "input_bytes": inputs.get("Bytes Read", 0),
                                       "input_records": inputs.get("Records Read", 0)})
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"available": False, "reason": type(error).__name__}
    return {"available": bool(metrics), "scenarios": {k: dict(v) for k, v in sorted(metrics.items())}}
