"""Isolated Spark Parquet conversion, reconciliation and bounded format trials."""

from hashlib import file_digest
import subprocess
from time import monotonic

from movielens import MOVIE_SCHEMA, RATING_SCHEMA, read_csv, source_summary
from optimization_evidence import explain, session_settings, signature
from parquet_evidence import (
    CODECS, END_2017, FORMATS, START_2017, WORKLOADS, orders,
    output_path, reference, storage, timing_summary, year_directories,
)

REPETITIONS = 3
BASE_FILES = 2


def schema_shape(frame):
    return [(field.name, field.dataType.simpleString()) for field in frame.schema.fields]


def exact_readback(original, restored):
    if schema_shape(original) != schema_shape(restored):
        raise ValueError(f"Logical schema mismatch: {schema_shape(original)} != {schema_shape(restored)}")
    # EXCEPT ALL preserves multiplicity and handles NULL comparisons.
    extra = restored.exceptAll(original)
    missing = original.exceptAll(restored)
    if extra.union(missing).limit(1).collect():
        raise ValueError("Parquet changed the source multiset")
    return {"bidirectional_except_all": "equal",
            "schema": schema_shape(restored),
            "nullability_changes": [left.name for left, right in zip(
                original.schema.fields, restored.schema.fields, strict=True) if left.nullable != right.nullable]}


def footer_info(spark, path):
    """Inspect the bundled parquet-mr footer through Spark 4.3's JVM bridge."""
    context = spark.sparkContext
    jvm = context._jvm
    config = context._jsc.hadoopConfiguration()
    reader_type = jvm.org.apache.parquet.hadoop.ParquetFileReader
    input_type = jvm.org.apache.parquet.hadoop.util.HadoopInputFile
    codecs = set()
    row_groups = rows = 0
    for file in sorted(path.rglob("*.parquet")):
        # Pass a URI object so Hadoop does not re-escape the year directory.
        uri = jvm.java.io.File(str(file)).toURI()
        source = input_type.fromPath(jvm.org.apache.hadoop.fs.Path(uri), config)
        reader = reader_type.open(source)
        try:
            for block in reader.getFooter().getBlocks():
                row_groups += 1
                rows += block.getRowCount()
                codecs.update(chunk.getCodec().name() for chunk in block.getColumns())
        finally:
            reader.close()
    return {"footer_codecs": sorted(codecs), "row_groups": row_groups, "footer_rows": rows}


def workloads(movies, ratings):
    from pyspark.sql import functions as F

    half = (F.col("rating") * 2).cast("int").alias("half")
    stars = ratings.select("userId", "movieId", "timestamp", half)
    return {
        "rating_total": stars.agg(F.count("*"), F.sum("half"), F.min("half"), F.max("half")),
        "movie_id_projection": ratings.select("movieId").agg(F.count("*"), F.sum("movieId"),
                                                              F.min("movieId"), F.max("movieId")),
        "high_ratings": ratings.where(F.col("rating") >= 4).select(half).agg(F.count("*"), F.sum("half")),
        "per_user": stars.groupBy("userId").agg(F.count("*"), F.sum("half")),
        "utc_2017": stars.where((F.col("timestamp") >= START_2017) & (F.col("timestamp") < END_2017))
        .agg(F.count("*"), F.sum("half")),
        "movie_join": stars.join(movies.select("movieId", "title"), "movieId", "inner").agg(
            F.count("*"), F.sum("half"), F.count_distinct("movieId"), F.sum(F.length("title"))),
    }


def exercise(spark, root, raw):
    from pyspark.sql import functions as F

    sc = spark.sparkContext
    began = monotonic()
    timings = {}

    def phase(name):
        sc.setJobGroup(name, name, interruptOnCancel=True)
        marker = root / "next-scenario"
        marker.write_text(name, encoding="ascii")
        marker.replace(root / "current-scenario")

    phase("source_validation")
    start = monotonic()
    baseline = source_summary(raw)
    expected, expected_years = reference(raw)
    csv_paths = {name: raw / f"{name}.csv" for name in ("movies", "ratings")}
    csv_bytes = {name: path.stat().st_size for name, path in csv_paths.items()}
    hashes = {}
    for name, path in csv_paths.items():
        with path.open("rb") as stream:
            hashes[name] = file_digest(stream, "sha256").hexdigest()
    timings["independent_validation_seconds"] = monotonic() - start

    start = monotonic()
    movies = read_csv(spark, csv_paths["movies"], MOVIE_SCHEMA)
    ratings = read_csv(spark, csv_paths["ratings"], RATING_SCHEMA)
    originals = {"movies": movies, "ratings": ratings}
    timings["csv_setup_seconds"] = monotonic() - start

    def write_read(name, original, codec, count, expected_rows, csv_size, *, year=False):
        phase(name)
        path = output_path(root, name)
        start = monotonic()
        data = original.repartition(count, "rating_year") if year else original.repartition(count)
        writer = data.write.mode("errorifexists").option("compression", codec)
        if year:
            writer = writer.partitionBy("rating_year")
        writer.parquet(str(path))
        write_seconds = monotonic() - start

        start = monotonic()
        restored = spark.read.parquet(str(path))
        # Partition discovery appends its column, but align order explicitly for EXCEPT ALL.
        restored = restored.select(*original.columns)
        readback_setup_seconds = monotonic() - start
        validation = exact_readback(original, restored)
        readback_seconds = monotonic() - start
        files = storage(path, csv_size)
        files["allocated_directory_bytes"] = int(subprocess.check_output(
            ["/usr/bin/du", "-sB1", path], timeout=5).split()[0])
        footer = footer_info(spark, path)
        if footer["footer_rows"] != expected_rows or footer["footer_codecs"] != [CODECS[codec]]:
            raise ValueError(f"Unexpected row counts or codec in Parquet footers: {footer}")
        if not year and files["data_files"] != count:
            raise ValueError("Unexpected data-file count from controlled output layout")
        return restored, path, {**files, **footer, **validation, "codec": codec,
                               "requested_partitions": count, "write_seconds": write_seconds,
                               "readback_seconds": readback_seconds,
                               "readback_setup_seconds": readback_setup_seconds}

    original_settings = {key: spark.conf.get(key) for key in (
        "spark.sql.adaptive.enabled", "spark.sql.shuffle.partitions",
        "spark.sql.sources.partitionColumnTypeInference.enabled")}
    converted, layouts, partitions = {}, {}, {}
    observations = {name: {fmt: [] for fmt in FORMATS} for name in WORKLOADS}
    plans = {fmt: {} for fmt in FORMATS}
    dataframes = {"csv": originals}
    with session_settings(spark, **{
        "spark.sql.adaptive.enabled": "false", "spark.sql.shuffle.partitions": "4",
        "spark.sql.sources.partitionColumnTypeInference.enabled": "true",
    }):
        effective = {key: spark.conf.get(key) for key in original_settings}
        for codec in CODECS:
            converted[codec] = {}
            dataframes[codec] = {}
            for name, frame in originals.items():
                restored, _, result = write_read(f"{codec}-{name}", frame, codec, BASE_FILES,
                                                 baseline[name], csv_bytes[name])
                converted[codec][name] = result
                result["validated_rows"] = baseline[name]
                if name == "ratings":
                    result["equivalent_source_aggregates"] = {key: baseline[key] for key in (
                        "ratings", "users", "rated_movies", "rating_sum", "duplicate_keys",
                        "missing_references", "missing_rating_rows")}
                dataframes[codec][name] = restored

        # Reuse the two-file Snappy result rather than rewriting it for the layout comparison.
        layouts["2"] = converted["snappy"]["ratings"]
        for count in (4, 16):
            _, _, layouts[str(count)] = write_read(f"layout-{count}", ratings, "snappy", count,
                                                   baseline["ratings"], csv_bytes["ratings"])

        yearly = ratings.withColumn("rating_year", F.year(F.timestamp_seconds("timestamp")))
        restored, path, partitions = write_read("ratings-by-year", yearly, "snappy", BASE_FILES,
                                                baseline["ratings"], csv_bytes["ratings"], year=True)
        years = sorted(year_directories(path))
        expected_keys = [row[0] for row in expected_years]
        if years != expected_keys or dict(schema_shape(restored))["rating_year"] != "int":
            raise ValueError("Partition directories or inferred year type differ from the UTC reference")
        half = (F.col("rating") * 2).cast("int")
        yearly_rows = [list(row) for row in restored.groupBy("rating_year").agg(F.count("*"), F.sum(half))
                       .orderBy("rating_year").limit(61).collect()]
        if yearly_rows != [list(row) for row in expected_years]:
            raise ValueError("Year-level rating rows or sums differ")
        selected = restored.where(F.col("rating_year") == 2017).agg(F.count("*"), F.sum(half))
        phase("directory_filter_2017")
        tick = monotonic()
        selected_result = list(selected.first())
        selected_seconds = monotonic() - tick
        if selected_result != list(expected["utc_2017"][0]):
            raise ValueError("Partitioned year filter differs from unpartitioned UTC range")
        partitions.update(years=years, year_rows_and_half_star_sums=yearly_rows, selected_year=2017,
                          result=selected_result, action_seconds=selected_seconds, plan=explain(selected))

        setup = {}
        for fmt, tables in dataframes.items():
            tick = monotonic()
            setup[fmt] = workloads(tables["movies"], tables["ratings"])
            timings[f"{fmt}_query_setup_seconds"] = monotonic() - tick

        matrix = []
        for index, name in enumerate(WORKLOADS):
            expected_digest = signature(expected[name])
            for repetition, order in orders(index, REPETITIONS):
                matrix.append({"workload": name, "repetition": repetition, "order": list(order)})
                for fmt in order:
                    label = f"{name}-{fmt}-{repetition}"
                    phase(label)
                    # A bounded limit produces all small aggregate results or an overflow row.
                    frame = setup[fmt][name].limit(651)
                    tick = monotonic()
                    rows = frame.collect()
                    seconds = monotonic() - tick
                    digest = signature(rows)
                    if len(rows) != len(expected[name]) or digest != expected_digest:
                        raise ValueError(f"Query result differs from independent CSV reference: {label}")
                    observations[name][fmt].append({
                        "repetition": repetition, "seconds": seconds, "fingerprint": digest,
                        "rows": len(rows), "metric_group": label,
                    })
                    if repetition == 0 and name in ("movie_id_projection", "utc_2017", "high_ratings"):
                        plans[fmt][name] = explain(frame, "formatted")

    if any(spark.conf.get(key) != previous for key, previous in original_settings.items()):
        raise RuntimeError("Parquet benchmark settings were not restored")
    sc.setLocalProperty("spark.jobGroup.id", None)
    sc.setLocalProperty("spark.job.description", None)
    sc.setLocalProperty("spark.job.interruptOnCancel", None)
    timings["total_seconds"] = monotonic() - began
    return {"source_sha256": hashes, "source": baseline, "source_csv_bytes": csv_bytes,
            "timings": timings, "configuration": effective, "configured_repetitions": REPETITIONS,
            "conversions": converted, "layout_comparison": layouts, "partitioned": partitions,
            "matrix": matrix, "observations": observations, "scan_plans": plans,
            "timing_summaries": {name: {fmt: timing_summary(trials) for fmt, trials in comparisons.items()}
                                 for name, comparisons in observations.items()},
            "temporary_settings_restored": True, "cached_frames": 0}
