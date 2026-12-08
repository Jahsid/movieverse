"""Bounded Spark partition, plan, join, AQE, skew and cache exercises."""

from collections import defaultdict
from time import monotonic

from movielens import MOVIE_SCHEMA, RATING_HEADER, RATING_SCHEMA, read_csv, source_rows, source_summary
from optimization_evidence import explain, session_settings, signature, summarize_distribution

PARTITIONS = (2, 4, 8, 16)
AQE = "spark.sql.adaptive.enabled"
SHUFFLE = "spark.sql.shuffle.partitions"
BROADCAST = "spark.sql.autoBroadcastJoinThreshold"
PUSHDOWN = "spark.sql.csv.filterPushdown.enabled"
COALESCE = "spark.sql.adaptive.coalescePartitions.enabled"


def score_reference(raw):
    users, movies = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    for _, (user, movie, rating, _) in source_rows(raw / "ratings.csv", RATING_HEADER):
        half = int(float(rating) * 2)
        for index, key in ((users, int(user)), (movies, int(movie))):
            index[key][0] += 1
            index[key][1] += half
    return [tuple((key, *value)) for key, value in users.items()], [
        tuple((key, *value)) for key, value in movies.items()
    ]


def exercise(spark, root, raw):
    from pyspark.sql import functions as F

    started = monotonic()
    baseline_settings = {key: spark.conf.get(key) for key in (AQE, SHUFFLE, BROADCAST, PUSHDOWN, COALESCE)}
    if spark.sparkContext.master != "local[2]" or spark.sparkContext.defaultParallelism != 2:
        raise RuntimeError("Expected two available local task slots")
    sc = spark.sparkContext
    timings = {}

    def phase(name):
        sc.setJobGroup(name, name, interruptOnCancel=True)
        marker = root / "next-scenario"
        marker.write_text(name, encoding="ascii")
        marker.replace(root / "current-scenario")

    def checked_collect(frame, expected, cap, *, partition_ids=False):
        # Collect exact grouped results only, with an overflow sentinel row.
        # Callers supply local caps based on the full-group reference size.
        output = frame.withColumn("partition", F.spark_partition_id()) if partition_ids else frame
        output = output.limit(cap + 1)
        before = explain(output, "simple")
        tick = monotonic()
        rows = output.collect()
        seconds = monotonic() - tick
        final = explain(output, "formatted")
        digest = signature(row[:-1] if partition_ids else row for row in rows)
        if len(rows) != len(expected) or digest != signature(expected):
            raise ValueError("Spark results differ from the independent reference")
        report = {"rows": len(rows), "fingerprint": digest, "seconds": seconds,
                  "initial_plan": before, "executed_plan": final}
        if partition_ids:
            report["nonempty_output_partitions"] = sorted({row[-1] for row in rows})
            report["actual_output_partitions"] = frame.rdd.getNumPartitions()
        return report

    phase("source_validation")
    tick = monotonic()
    baseline = source_summary(raw)
    user_reference, movie_reference = score_reference(raw)
    timings["independent_csv_seconds"] = monotonic() - tick
    tick = monotonic()
    movies = read_csv(spark, raw / "movies.csv", MOVIE_SCHEMA)
    ratings = read_csv(spark, raw / "ratings.csv", RATING_SCHEMA)
    half = (F.col("rating") * 2).cast("int").alias("half")
    projected = ratings.select("userId", "movieId", half)
    timings["dataframe_setup_seconds"] = monotonic() - tick

    def per_key(frame, key):
        return frame.groupBy(key).agg(F.count("*").alias("records"), F.sum("half").alias("half_sum"))

    def distribution(frame, expected_count, *, check_signature=False):
        physical = explain(frame, "simple")
        parts = frame.rdd.getNumPartitions()
        tick = monotonic()
        grouped = frame.withColumn("partition", F.spark_partition_id()).groupBy("partition")
        if check_signature:
            digest = F.xxhash64("userId", "movieId", "rating", "timestamp").cast("decimal(38,0)")
            rows = grouped.agg(F.count("*"), F.sum("rating"), F.sum(digest)).collect()
            rating_sum = sum(row[2] for row in rows)
            if rating_sum != baseline["rating_sum"]:
                raise ValueError("Partitioned rating sum differs from source")
            fingerprint = str(sum(int(row[3]) for row in rows))
        else:
            rows = grouped.count().collect()
            fingerprint = None
        report = summarize_distribution(((row[0], row[1]) for row in rows), parts, expected_count)
        report.update(plan=physical, action_seconds=monotonic()-tick, row_hash_sum=fingerprint)
        return report

    shuffles, partitions, joins, aqe, cache = {}, {}, {}, {}, {}
    with session_settings(spark, **{AQE: "false"}):
        for name, frame in (
            ("original_ratings", ratings), ("original_movies", movies),
            *((f"repartition_{n}", ratings.repartition(n)) for n in PARTITIONS),
            ("repartition_user", ratings.repartition(4, "userId")),
            ("coalesce_original_one", ratings.coalesce(1)),
            ("coalesce_two", ratings.repartition(4).coalesce(2)),
        ):
            phase(name)
            partitions[name] = distribution(frame, baseline["movies"] if name == "original_movies"
                                            else baseline["ratings"], check_signature=name != "original_movies")
        original = partitions["original_ratings"]["row_hash_sum"]
        if any(report["row_hash_sum"] != original for name, report in partitions.items()
               if name != "original_movies"):
            raise ValueError("Repartitioning changed the rating multiset signature")
        # A coalesce above a prior Exchange does not add an Exchange of its own.
        for count in PARTITIONS:
            label = f"shuffle_{count}"
            phase(label)
            with session_settings(spark, **{SHUFFLE: str(count)}):
                report = checked_collect(per_key(projected, "userId"), user_reference, 650, partition_ids=True)
                if report["actual_output_partitions"] != count:
                    raise ValueError("Fixed shuffle did not match the effective partition setting")
                report["configured_partitions"] = int(spark.conf.get(SHUFFLE))
                shuffles[label] = report

    for enabled in (False, True):
        label = f"aqe_{str(enabled).lower()}"
        phase(label)
        with session_settings(spark, **{AQE: str(enabled).lower(), SHUFFLE: "16", COALESCE: "true"}):
            aqe[label] = checked_collect(per_key(projected, "userId"), user_reference, 650, partition_ids=True)

    for label in ("join_default", "join_broadcast", "join_sort_merge"):
        phase(label)
        # Keep a real movie payload in the join so Catalyst cannot reduce the example to rating keys.
        right = movies.select("movieId", "title")
        changes = {AQE: "false", BROADCAST: "-1"} if label == "join_sort_merge" else {}
        with session_settings(spark, **changes):
            if label == "join_broadcast":
                right = F.broadcast(right)
            elif label == "join_sort_merge":
                right = right.hint("merge")
            joined = projected.join(right, "movieId", "inner")
            detail = joined.groupBy("movieId", "title").agg(
                F.count("*").alias("records"), F.sum("half").alias("half_sum")
            ).select("movieId", "records", "half_sum")
            report = checked_collect(detail, movie_reference, 10000)
            ops = report["executed_plan"]["operators"]
            final_operators = report["executed_plan"]["final_operators"]
            actual_join = next((op for op in ("BroadcastHashJoin", "SortMergeJoin", "ShuffledHashJoin")
                                if op in final_operators), None)
            if not actual_join:
                raise RuntimeError(f"No actual equijoin operator found for {label}: {ops}")
            if ((label == "join_broadcast" and actual_join != "BroadcastHashJoin")
                    or (label == "join_sort_merge" and actual_join != "SortMergeJoin")):
                raise ValueError(f"{label} selected {actual_join}")
            report.update(join_operator=actual_join, rating_rows=sum(row[1] for row in movie_reference),
                          rating_sum=sum(row[2] for row in movie_reference) / 2,
                          effective_broadcast_threshold=spark.conf.get(BROADCAST), effective_aqe=spark.conf.get(AQE))
            joins[label] = report

    optimizer = {}
    for name, push in (("catalyst_folded", True), ("catalyst_literal", False)):
        phase(name)
        with session_settings(spark, **{PUSHDOWN: str(push).lower()}):
            predicate = F.lit(2) + F.lit(2) if push else F.lit(4)
            bonus = F.lit(2) * F.lit(3) if push else F.lit(6)
            narrow = ratings.filter(F.col("rating") >= predicate).select("userId", "rating").withColumn(
                "score", F.col("rating") + bonus)
            report = {"extended": explain(narrow, "extended"), "cost": explain(narrow, "cost")}
            tick = monotonic()
            row = narrow.agg(F.count("*"), F.sum("rating"), F.sum("score")).first()
            report.update(seconds=monotonic() - tick, result=list(row), fingerprint=signature([row]))
            optimizer[name] = report
    if (optimizer["catalyst_folded"]["result"] != optimizer["catalyst_literal"]["result"]
            or optimizer["catalyst_folded"]["result"][0] != baseline["high_ratings"]):
        raise ValueError("Folded and literal queries do not reconcile")
    transformations = {name: explain(frame, "simple") for name, frame in {
        "distinct": ratings.select("movieId").distinct(),
        "order_by": ratings.orderBy("rating", "userId", "movieId"),
    }.items()}

    phase("skew")
    skew = skew_exercise(spark, distribution)
    reused = projected.select("userId", "half")
    for trial in (1, 2):
        label = f"uncached_{trial}"
        phase(label)
        cache[label] = checked_collect(per_key(reused, "userId"), user_reference, 650)
    phase("cache_materialize")
    cached = reused.cache()
    try:
        cache["cache_materialize"] = checked_collect(per_key(cached, "userId"), user_reference, 650)
        for trial in (1, 2):
            label = f"cached_{trial}"
            phase(label)
            cache[label] = checked_collect(per_key(cached, "userId"), user_reference, 650)
            if "InMemoryTableScan" not in cache[label]["initial_plan"]["operators"]:
                raise RuntimeError("Expected a cache scan during the repeated action")
    finally:
        phase("cache_release")
        tick = monotonic()
        cached.unpersist(blocking=True)
        timings["unpersist_seconds"] = monotonic() - tick
    if cached.is_cached or any(spark.conf.get(k) != v for k, v in baseline_settings.items()):
        raise RuntimeError("Cache or temporary session settings remain")
    sc.setLocalProperty("spark.jobGroup.id", None)
    sc.setLocalProperty("spark.job.description", None)
    sc.setLocalProperty("spark.job.interruptOnCancel", None)
    timings["total_seconds"] = monotonic() - started
    return {"source": baseline, "baselines": baseline_settings, "times": timings,
            "partitions": partitions, "shuffles": shuffles, "aqe": aqe, "joins": joins,
            "optimizer": optimizer, "wide_examples": transformations, "skew": skew,
            "cache": cache, "cache_released": True, "settings_restored": True}


def skew_exercise(spark, distribution):
    from pyspark.sql import functions as F

    base = spark.range(2048, numPartitions=2)
    balanced = base.withColumn("key", F.col("id") % 64)
    skewed = base.withColumn("key", F.when(F.col("id") < 1792, 0).otherwise(1 + F.col("id") % 63))
    salted = skewed.withColumn("salt", F.col("id") % 8)
    layouts = {
        "balanced_4": distribution(balanced.repartition(4, "key"), 2048),
        "skewed_4": distribution(skewed.repartition(4, "key"), 2048),
        "skewed_16": distribution(skewed.repartition(16, "key"), 2048),
        "salted_4": distribution(salted.repartition(4, "key", "salt"), 2048),
    }
    expected = defaultdict(int)
    for identifier in range(2048):
        expected[0 if identifier < 1792 else 1 + identifier % 63] += 1
    ordinary = skewed.groupBy("key").count()
    partial = salted.groupBy("key", "salt").count()
    merged = partial.groupBy("key").agg(F.sum("count"))
    digest = signature(expected.items())
    if (signature(ordinary.collect()) != digest or signature(merged.collect()) != digest
            or layouts["skewed_4"]["maximum"] < expected[0] or layouts["skewed_16"]["maximum"] < expected[0]):
        raise ValueError("Unexpected synthetic skew or incorrect salted aggregation")
    return {"hot_key_count": expected[0], "fingerprint": digest, "layouts": layouts,
            "mitigated_plan": explain(merged, "simple")}
