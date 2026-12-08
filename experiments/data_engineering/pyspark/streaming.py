"""Bounded Structured Streaming exercises using disposable files and Parquet."""

from collections import Counter
from hashlib import sha256
import json
from time import monotonic

from optimization_evidence import signature
from stream_fixtures import (
    classification_fixture, dedup_fixture, historical_lines, history_reference, line,
    publish, query_paths, window_reference, windows_fixture,
)

INPUT_SCHEMA = ("event_id STRING, event_type STRING, schema_version INT, user_id LONG, movie_id LONG, "
                "rating DOUBLE, event_time STRING, produced_at STRING, _corrupt_record STRING")
TIME_SHAPE = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"
TIMESTAMP_FORMAT = "yyyy-MM-dd'T'HH:mm:ss'Z'"
WATERMARK = "10 minutes"


def classify(spark, directory):
    from pyspark.sql import functions as F

    lines = spark.readStream.schema("value STRING").option("maxFilesPerTrigger", 1).text(str(directory))
    parsed = lines.select(
        F.from_json("value", INPUT_SCHEMA, {"mode": "PERMISSIVE",
                   "columnNameOfCorruptRecord": "_corrupt_record"}).alias("event"),
        F.sha2("value", 256).alias("line_sha256"),
        F.regexp_extract(F.input_file_name(), r"([^/]+)$", 1).alias("source_file"),
    ).select("event.*", "line_sha256", "source_file")
    parsed = parsed.withColumn("event_ts", F.try_to_timestamp("event_time", F.lit(TIMESTAMP_FORMAT)))
    parsed = parsed.withColumn("produced_ts", F.try_to_timestamp("produced_at", F.lit(TIMESTAMP_FORMAT)))
    required = ("event_id", "event_type", "schema_version", "user_id", "movie_id",
                "rating", "event_time", "produced_at")
    absent = F.lit(False)
    for name in required:
        absent = absent | F.col(name).isNull()
    reason = (F.when(F.col("_corrupt_record").isNotNull(), "malformed_json")
              .when(absent, "missing_field")
              .when(F.col("schema_version") != 1, "unsupported_version")
              .when(F.col("event_type") != "rating.recorded", "invalid_event_type")
              .when(~F.col("event_id").rlike(r"^[a-zA-Z0-9_-]{1,64}$")
                    | (F.col("user_id") <= 0) | (F.col("movie_id") <= 0), "invalid_identifier")
              .when(~F.col("rating").isin(*(i / 2 for i in range(1, 11))), "invalid_rating")
              .when(~F.col("event_time").rlike(TIME_SHAPE) | ~F.col("produced_at").rlike(TIME_SHAPE)
                    | F.col("event_ts").isNull() | F.col("produced_ts").isNull()
                    | (F.col("produced_ts") < F.col("event_ts")), "invalid_timestamp"))
    return (parsed.withColumn("reason", reason)
            .withColumn("status", F.when(F.col("reason").isNull(), "accepted").otherwise("rejected"))
            .withColumn("category", F.when(F.col("reason").isNotNull(), F.lit(None).cast("string"))
                        .when(F.col("rating") >= 4, "high").when(F.col("rating") >= 3, "medium").otherwise("low"))
            .drop("_corrupt_record", "event_time", "produced_at"))


def allocated_files(directory):
    return sum(path.stat().st_size for path in directory.rglob("*") if path.is_file())


def snapshot_progress(items):
    fields = ("batchId", "numInputRows", "batchDuration", "durationMs", "inputRowsPerSecond",
              "processedRowsPerSecond", "eventTime")
    result = []
    for entry in items:
        row = json.loads(entry.json)
        keep = {k: row[k] for k in fields if k in row}
        keep["stateOperators"] = [{
            name: stage[name] for name in ("operatorName", "numRowsTotal", "numRowsUpdated",
                                           "numRowsRemoved", "numRowsDroppedByWatermark", "memoryUsedBytes",
                                           "numStateStoreInstances", "numShufflePartitions")
            if name in stage
        } for stage in row.get("stateOperators", [])]
        for out, original in zip(keep["stateOperators"], row.get("stateOperators", []), strict=True):
            custom = original.get("customMetrics", {})
            if "numDroppedDuplicateRows" in custom:
                out["numDroppedDuplicateRows"] = custom["numDroppedDuplicateRows"]
        result.append(keep)
    return result


def run_query(frame, paths, *, partition=False, memory=None, foreach=None, mode="append"):
    writer = (frame.writeStream.outputMode(mode).trigger(availableNow=True)
              .option("checkpointLocation", str(paths["checkpoint"])))
    if memory:
        writer = writer.format("memory").queryName(memory)
    elif foreach is not None:
        writer = writer.foreachBatch(foreach)
    else:
        if mode != "append":
            raise ValueError("Parquet lab sinks require append mode")
        writer = writer.format("parquet").option("path", str(paths["output"]))
        if partition:
            writer = writer.partitionBy("status")
    start = monotonic()
    query = writer.start()
    initialization = monotonic() - start
    stop_seconds = None
    try:
        if not query.awaitTermination(70):
            raise TimeoutError("AvailableNow did not terminate within 70 seconds")
        progress = snapshot_progress(query.recentProgress)
        identity = query.id
        run_id = query.runId
    finally:
        stop = monotonic()
        if query.isActive:
            query.stop()
        stop_seconds = monotonic() - stop
    if query.isActive:
        raise RuntimeError("Streaming query still active")
    return {
        "query_id": identity, "run_id": run_id, "progress": progress,
        "seconds": monotonic() - start, "initialization_seconds": initialization,
        "post_termination_check_seconds": stop_seconds,
        "micro_batches_reported": len(progress), "input_rows": sum(r["numInputRows"] for r in progress),
        "checkpoint_file_bytes": allocated_files(paths["checkpoint"]),
        "state_store_file_bytes": allocated_files(paths["checkpoint"] / "state"),
        "output_parquet_bytes": sum(p.stat().st_size for p in paths["output"].rglob("*.parquet")),
        "terminated": True,
    }


def verify_restart(first, second):
    if first["query_id"] != second["query_id"] or first["run_id"] == second["run_id"]:
        raise RuntimeError("Expected the same checkpoint query identity and a new run identity")
    previous = [p["batchId"] for p in first["progress"] if p["numInputRows"]]
    following = [p["batchId"] for p in second["progress"] if p["numInputRows"]]
    if previous and following and max(previous) >= min(following):
        raise RuntimeError("Nonempty micro-batch IDs did not advance after the restart")


def accepted(spark, paths):
    return spark.read.parquet(str(paths["output"])).where("status = 'accepted'")


def audit_and_history(spark, root, raw):
    from pyspark.sql import functions as F

    paths = query_paths(root, "audit", fresh=True)
    synthetic = classification_fixture()
    history = historical_lines(raw)
    reference = history_reference(raw)
    initial = [synthetic[0], synthetic[1]] + [[(s, None) for s in history[n:n+250]] for n in (0, 250)]
    additional = [[(s, None) for s in history[n:n+250]] for n in (500, 750)]
    assets, expected_audit, runs = [], [], []
    sequence = 0

    def expose(groups):
        nonlocal sequence
        for batch in groups:
            sequence += 1
            asset = publish(root, paths, sequence, [text for text, _ in batch])
            assets.append(asset)
            expected_audit.extend((asset["batch"], sha256(text.encode()).hexdigest(),
                                   "accepted" if cause is None else "rejected", cause)
                                  for text, cause in batch)

    def readback(historical_count):
        table = spark.read.parquet(str(paths["output"]))
        rows = table.select("source_file", "line_sha256", "status", "reason").limit(1100).collect()
        if signature(rows) != signature(expected_audit):
            raise ValueError("Audit sink did not classify every source line exactly once")
        observed = table.where("status = 'accepted'").select(
            "event_id", "user_id", "movie_id", (F.col("rating") * 2).cast("int").alias("half"),
            F.unix_seconds("event_ts").alias("epoch"), "category").limit(1100).collect()
        historical = [row[:-1] for row in observed if len(row[0]) == 64]
        expected_categories = {
            **{(item[0], item[3]): ("high" if item[3] >= 8 else "medium" if item[3] >= 6 else "low")
               for item in reference[:historical_count]},
            **{(item["event_id"], int(item["rating"] * 2)):
               ("high" if item["rating"] >= 4 else "medium" if item["rating"] >= 3 else "low")
               for group in synthetic for text, cause in group if cause is None
               for item in [json.loads(text)]},
        }
        if (signature(historical) != signature(reference[:historical_count])
                or any(row[-1] != expected_categories.get((row[0], row[3])) for row in observed)):
            raise ValueError("Historical event identities, UTC times or categories did not reconcile")
        synthetic_ids = Counter(row[0] for row in observed if len(row[0]) != 64)
        if synthetic_ids != {"audit-a": 2, "audit-b": 1, "audit-out-of-order": 1}:
            raise ValueError("Stateless append should retain both source records sharing the same event ID")
        return {"total_records": len(rows), "accepted_records": len(observed),
                "accepted_rating_sum": sum(row[3] for row in observed) / 2,
                "rejected_records": len(rows) - len(observed),
                "rejections": dict(Counter(row[3] for row in rows if row[3])),
                "synthetic_ids": dict(synthetic_ids), "history_count": len(historical),
                "history_users": len({r[1] for r in historical}), "history_movies": len({r[2] for r in historical}),
                "history_rating_sum": sum(r[3] for r in historical) / 2,
                "history_fingerprint": signature(historical), "audit_fingerprint": signature(rows)}

    expose(initial)
    before = run_query(classify(spark, paths["input"]), paths, partition=True)
    runs.append(before)
    initial_output = readback(500)
    paths = query_paths(root, "audit", fresh=False)
    expose(additional)
    after = run_query(classify(spark, paths["input"]), paths, partition=True)
    runs.append(after)
    final = readback(1000)
    empty = run_query(classify(spark, paths["input"]), paths, partition=True)
    runs.append(empty)
    unchanged = readback(1000)
    verify_restart(before, after)
    verify_restart(after, empty)
    if [run["input_rows"] for run in runs] != [509, 500, 0] or unchanged != final:
        raise RuntimeError("Historical replay, incremental restart or no-input reconciliation failed")
    return {"files": assets, "runs": runs, "initial": initial_output, "final": final,
            "checkpoint_identity_preserved": True, "empty_restart_unchanged": True}


def window_run(spark, root, label, slide):
    from pyspark.sql import functions as F

    paths = query_paths(root, label, fresh=True)
    batches = windows_fixture()
    files = [publish(root, paths, index, [line(item) for item in batch])
             for index, batch in enumerate(batches, 1)]
    valid = classify(spark, paths["input"]).where("status = 'accepted'")
    time_window = F.window("event_ts", "10 minutes", f"{slide} minutes")
    aggregates = (valid.withWatermark("event_ts", WATERMARK).groupBy(time_window)
                  .agg(F.count("*").alias("ratings"), F.avg("rating").alias("mean")))
    report = run_query(aggregates, paths)
    if report["input_rows"] != sum(map(len, batches)):
        raise ValueError("Window query did not process all fixture source rows")
    observed = [list(row) for row in spark.read.parquet(str(paths["output"])).select(
        F.unix_seconds("window.start").alias("start_epoch"), F.unix_seconds("window.end"), "ratings", "mean"
    ).orderBy("start_epoch").limit(20).collect()]
    expected = window_reference(batches, slide)
    if observed != [list(row) for row in expected]:
        raise ValueError(f"Unexpected {label} emitted windows: {observed} != {expected}")
    removed = sum(s.get("numRowsRemoved", 0) for p in report["progress"] for s in p["stateOperators"])
    dropped = sum(s.get("numRowsDroppedByWatermark", 0)
                  for p in report["progress"] for s in p["stateOperators"])
    if dropped == 0 or removed == 0:
        raise RuntimeError(f"Expected measured state cleanup and late rows in {label}")
    return {"files": files, "runs": [report], "windows": observed, "fingerprint": signature(observed),
            "removed_state_rows": removed, "watermark_dropped_rows": dropped}


def dedup_run(spark, root):
    paths = query_paths(root, "dedup", fresh=True)
    batches = dedup_fixture()
    files = [publish(root, paths, index, [line(item) for item in batch])
             for index, batch in enumerate(batches[:1], 1)]

    def query(paths):
        frame = classify(spark, paths["input"]).where("status = 'accepted'")
        return run_query(frame.withWatermark("event_ts", WATERMARK).dropDuplicatesWithinWatermark(["event_id"]),
                         paths)

    before = query(paths)
    initial = sorted(row[0] for row in spark.read.parquet(str(paths["output"])).select("event_id").take(10))
    paths = query_paths(root, "dedup", fresh=False)
    files.extend(publish(root, paths, index, [line(item) for item in batch])
                 for index, batch in enumerate(batches[1:], 2))
    after = query(paths)
    verify_restart(before, after)
    rows = [list(row) for row in spark.read.parquet(str(paths["output"])).select(
        "event_id", "user_id", "movie_id", "rating").orderBy("event_id").take(20)]
    expected = {}
    for batch in batches:
        for item in batch:
            expected.setdefault(item["event_id"], [item[k] for k in ("event_id", "user_id", "movie_id", "rating")])
    if (initial != ["d-a", "d-b"] or rows != [expected[key] for key in sorted(expected)]
            or [run["input_rows"] for run in (before, after)] != [3, 6]):
        raise ValueError("Bounded deduplication did not reconcile across the checkpoint restart")
    return {"files": files, "runs": [before, after], "initial_ids": initial,
            "final_rows": rows, "fingerprint": signature(rows),
            "source_rows": sum(map(len, batches)), "emitted_rows": len(rows),
            "suppressed_or_late_rows": sum(map(len, batches)) - len(rows)}


def output_modes(spark, root):
    modes = {}
    for mode in ("update", "complete"):
        paths = query_paths(root, mode, fresh=True)
        accepted_line = line(dedup_fixture()[0][0])
        rejected_line = line({**dedup_fixture()[0][0], "schema_version": 2})
        files = [publish(root, paths, index, [text]) for index, text in enumerate(
            (accepted_line, rejected_line), 1)]
        view = "mv_stream_complete"
        updates = []

        def capture(batch, batch_id):
            updates.append([batch_id, [list(row) for row in batch.orderBy("status").take(3)]])

        groups = classify(spark, paths["input"]).groupBy("status").count()
        if mode == "complete":
            try:
                report = run_query(groups, paths, memory=view, mode=mode)
                output = [list(row) for row in spark.table(view).orderBy("status").take(3)]
                if output != [["accepted", 1], ["rejected", 1]]:
                    raise ValueError("Unexpected complete memory output")
            finally:
                spark.catalog.dropTempView(view)
        else:
            report = run_query(groups, paths, foreach=capture, mode=mode)
            output = updates
            if output != [[0, [["accepted", 1]]], [1, [["rejected", 1]]]]:
                raise ValueError("Update sink should emit only changed groups")
        if report["input_rows"] != 2:
            raise ValueError(f"Unexpected {mode} input count")
        modes[mode] = {"files": files, "runs": [report], "output": output,
                       "sink": "memory" if mode == "complete" else "foreachBatch diagnostic"}
    return modes


def exercise(spark, root, raw):
    start = monotonic()
    settings = {key: spark.conf.get(key) for key in ("spark.sql.shuffle.partitions", "spark.sql.session.timeZone")}
    result = {
        "configuration": {**settings, "trigger": "AvailableNow", "maximum_files_per_trigger": 1,
                          "watermark_delay": WATERMARK, "persistent_sink": "Parquet append"},
        "schema": INPUT_SCHEMA,
        "audit": audit_and_history(spark, root, raw),
        "tumbling": window_run(spark, root, "tumbling", 10),
        "sliding": window_run(spark, root, "sliding", 5),
        "dedup": dedup_run(spark, root),
        "output_modes": output_modes(spark, root),
    }
    if spark.streams.active or any(spark.conf.get(key) != value for key, value in settings.items()):
        raise RuntimeError("Streaming queries or changed settings remain")
    result.update(seconds=monotonic() - start, active_queries_after=0, temporary_settings_restored=True)
    return result
