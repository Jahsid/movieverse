# Stage 2E PySpark learning checkpoint

MovieVerse uses Spark as an isolated learning lab. The implementation ran on a two-core Codespace with Python 3.12.3, OpenJDK 25.0.5.0.2, PySpark 4.3.0 and Py4J 0.10.9.9. Application startup and dependencies stay independent of this lab. [Benchmark evidence index](../benchmark_results/stage2e_evidence.md)

## Runtime and architecture

A driver builds plans and schedules work. Executors run tasks, with one task working on a partition at a time. Here the driver JVM hosts the local execution engine with two task slots. A distributed installation would schedule separate executors and introduce network, worker configuration and recovery concerns. `SparkSession` provides the DataFrame and SQL entry points. Its `SparkContext` exposes execution controls. Py4J connects Python to the JVM, and Spark starts separate Python workers when a task needs Python code.

```mermaid
flowchart LR
    P[Python driver] -->|Py4J| J[Driver JVM and local executor]
    J --> T[Partition tasks]
    T --> W[Python workers for Python task code]
    T --> S[CSV, Parquet or streaming file paths]
```

`smoke.py` defines `settings`, `execute`, and the guarded `run` launcher. It verifies an actual 768 MiB heap, `local[2]`, four shuffle partitions and UTC. A tiny RDD map used two Python worker processes and returned 4 and 9. A useful local probe inside a bounded session is `spark.sparkContext.parallelize([2, 3], 2).map(lambda x: x*x).collect()`. Heap configuration limits JVM objects. Sampled process-group RSS includes the JVM, Python and native allocations and can be higher.

**Common mistake:** Setting driver heap after the gateway JVM starts cannot resize it. **Interview:** Why do Python workers appear in local mode? Spark delegates Python functions to separate worker processes. **Exercise:** Start the smoke session, locate the effective heap and explain which processes contributed to measured RSS.

## DataFrames, schemas and validation

A DataFrame describes a set of named, typed columns. An explicit schema makes reading consistent and lets invalid types fail early. Transformations build plans; actions such as `count`, `show` or a bounded `collect` request results. Schema and metadata work can occur before an action. Spark expressions give the optimizer visibility, while Python UDFs introduce a process boundary.

```python
ratings = (spark.read.schema("userId INT, movieId INT, rating DOUBLE, timestamp LONG")
           .option("header", True).option("mode", "FAILFAST").csv("data/raw/ratings.csv"))
high = ratings.where("rating >= 4").select("userId", "rating")
high.show(10)
```

`movielens.py` contains `read_csv`, `rating_is_valid` and `exercise`. The independent scan and Spark verified 100,836 ratings totaling 353,083, with 610 users, 9,742 movies, 9,724 rated movies and 18 unrated movies. There were no duplicate rating keys or missing references. Spark also found 48,580 ratings of at least four stars and rejected a deliberately malformed synthetic line.

**Common mistake:** A present value of 4.2 still violates the half-star contract. **Interview:** Why inspect `ReadSchema`? It shows the columns requested by a physical scan. **Exercise:** Write the half-star validation and separately test a malformed number, a null, and an invalid but well-typed rating.

## SQL, joins, aggregation and ranking

Temporary SQL views let SQL and DataFrame expressions use the same engine. An inner join keeps matched pairs. Left, right and full outer joins also preserve unmatched rows from the named side or both sides. A left semi join keeps matching left rows without copying right rows. A left anti join keeps nonmatching left rows. A raw movie/rating join has one-to-many grain. The rating-level inner join returned 100,836 rows, while the raw left join added 18 unrated movies for 100,854. A grouped popularity table can preserve one row per movie, using zero for the count and null for the absent mean. A movie can have several genre memberships, yielding 22,084 bridge rows and 274,480 overlapping rating-to-genre rows.

```python
ratings.createOrReplaceTempView("ratings")
by_user = ratings.groupBy("userId").avg("rating").orderBy("userId")
same = spark.sql("SELECT userId, avg(rating) FROM ratings GROUP BY userId ORDER BY userId")
```

`analytics.py` provides `dataframe_queries`, `join_counts` and `genre_bridge`. `analytics_sql.py` contains the paired SQL and `analytics_reference.py` provides the independent calculation. All 14 workloads matched. Aggregation collapses rows into groups. A ranking window preserves rows within its group. The fixture gave `row_number` 1/2/3, `rank` 1/1/3 and `dense_rank` 1/1/2.

**Common mistake:** `COUNT(*)` after a left join counts null-extended rows. **Interview:** Why can genre counts exceed the source count? A rating contributes once for each genre of its movie. **Exercise:** Implement an anti join and a `NOT EXISTS` equivalent. Add a synthetic tie and verify all three ranking functions.

## Partitions, plans and optimization

A narrow transformation can operate on existing partitions. A wide operation may move rows between partitions, creating a shuffle stage boundary. An action can schedule jobs composed of stages and partition tasks. Logical plans describe the computation. Catalyst resolves and rewrites the plan, then Spark selects physical operators. `Exchange` marks redistribution. A broadcast hash join distributes a small input and can avoid shuffling the larger input for the join itself. Sort-merge joins can exchange and sort both inputs. AQE uses runtime statistics to adjust a physical plan.

```python
ratings.repartition(4, "userId").groupBy("userId").count().explain("formatted")
ratings.coalesce(1).explain("simple")
```

`optimization.py` runs the scenarios and `optimization_evidence.py` extracts public explain output, scoped settings and task metrics. Repartition redistributed records; coalescing the original scan added no exchange. Fixed shuffle settings of 2, 4, 8 and 16 produced those counts with AQE off. With AQE on, the final plan coalesced a 16-way shuffle to one output partition. Spark selected broadcast hash and sort-merge in their respective scenarios. A synthetic hot-key workload still placed 1,804 records in one of sixteen partitions. Salting and merging partial aggregates reduced the four-way maximum from 1,845 to 736 without changing counts.

**Common mistake:** A hint is a request. Inspect the executed plan to see the selected join. **Interview:** Why can adding partitions leave a hot hash bucket? Rows with an identical key are assigned together. **Exercise:** Capture initial and final plans for a grouped query and implement a two-stage salted sum with independent exact totals.

## Caching and Parquet

Caching trades memory for reused results. It is lazy until an action materializes the cached data. Releasing it with `unpersist` prevents later work from retaining it unnecessarily. In the lab, two uncached actions took 0.525 and 0.224 s, materialization took 0.877 s, and two cache scans took 0.130 and 0.110 s. The sequence shared warm-up effects.

Parquet stores typed columns inside row groups. Compression reduces payload size with a CPU cost. Column pruning reads requested columns. Pushed-filter candidates allow reader-side filtering or skipping, while partition pruning selects storage directories. An explain plan is not a device I/O trace. File counts affect per-file overhead and compression. Excessive small files may increase metadata and scheduling work.

```python
cached = ratings.select("userId", "rating").cache()
try:
    cached.groupBy("userId").avg("rating").show(10)
finally:
    cached.unpersist(blocking=True)
# safe_path must be a new owned scratch directory
ratings.repartition(2).write.option("compression", "snappy").parquet(safe_path)
```

`parquet_benchmark.py` provides `exact_readback`, `footer_info` and `workloads`. All 96 observations reconciled. Combined payloads were 1,602,836 bytes uncompressed, 1,236,207 Snappy and 941,948 Zstandard, with Zstandard saving 67.15% versus the Linux CSV payload. The year-directory scan returned 8,198 ratings totaling 27,453.5 for 2017. Spark reported the partition filter and reader metrics. File counts of 2, 4 and 16 were observed. The older DuckDB results are historical comparisons with different writers, caches, layouts and measurement boundaries.

**Common mistake:** Three measured repetitions cannot establish a universal winner, and first observation does not mean cold cache. **Interview:** How do directory and column pruning differ? One skips paths by partition values, the other limits the columns requested from selected files. **Exercise:** Reconcile the same year on unpartitioned and partitioned Parquet. Inspect scan columns, filter fields and task input metrics independently.

## Structured Streaming, event time and recovery

A streaming DataFrame evaluates over successive inputs. A micro-batch processes some available input, commits output and advances its checkpoint. Event time comes from the payload, while processing time reflects when the job runs. Tumbling windows do not overlap; sliding windows can count one event in more than one window. The observed watermark influences which windows close and when state can be removed. A delayed event is not automatically dropped just because it is older than the configured delay. Event-ID deduplication is bounded by operator state and is separate from identifying a user/movie entity.

```python
events = spark.readStream.schema("value STRING").option("maxFilesPerTrigger", 1).text(input_dir)
query = (events.writeStream.format("parquet").outputMode("append")
         .option("checkpointLocation", checkpoint_dir)
         .trigger(availableNow=True).start(output_dir))
assert query.awaitTermination(70)
```

`stream_fixtures.py` supplies atomic file publication and references. `streaming.py` contains `classify`, `audit_and_history`, `window_run` and `dedup_run`. Graceful restart processed 509 records, then 500 new ones, then zero without changing the sink. The audit kept 1,004 accepted and five rejected rows. The historical replay matched 1,000 events totaling 3,669. Two tumbling and five sliding windows reconciled, with verified watermark drops and cleanup. Nine dedup inputs produced six events and three duplicate-ID drops. Kafka–Spark remains deferred.

**Common mistake:** Deleting the checkpoint invalidates a restart test. **Interview:** What can this prove about recovery? A compatible query resumed its file offsets and state in this bounded graceful scenario. It does not prove abrupt-crash recovery or durable cross-system exactly-once delivery. **Exercise:** Publish two immutable files, drain the first, resume with the second, then run once more with no input and compare outputs.

## Reproduction and troubleshooting

The existing Git-ignored venv is `experiments/data_engineering/pyspark/.venv/`. Its measured allocation is 515,391,488 bytes (about 492 MiB or 0.515 GB-month if retained for a full month). The [runbook](../../experiments/data_engineering/pyspark/README.md) gives hash-verified restoration using the two pinned distributions and existing Python/Java. Restore only after confirming included compute and storage allowance. Private `/tmp/movieverse-spark-*` roots hold transient data. Stop the owning process, keep evidence you need, and remove only reviewed lab scratch. The retained venv requires separate approval to remove. Keep the 2 GiB sampled process RSS and 3 GiB scratch investigation limits.

```bash
lab="$PWD/experiments/data_engineering/pyspark"
py="$lab/.venv/bin/python"
"$py" -B -m unittest discover -s "$lab"
"$py" -B "$lab/smoke.py" --python "$py" --java-home "$JAVA_HOME"
# For a separately approved live run, add one flag:
# --movielens, --analytics, --optimize, --parquet, or --streaming
```

Read the reported scratch `spark.stderr` on failure. Check the exact JDK and interpreter, known loopback restrictions, input schema and source hashes. If a query fails around teardown, check actual listener ownership and worker exit. For a checkpoint failure, preserve the checkpoint and compare source, sink and operator compatibility. Do not raise heap or add workers before checking the measured resource limit.

## Independent mastery checklist

The implementation is complete. Personal mastery and interview readiness require you to complete these exercises without AI assistance.

- [ ] Start and shut down SparkSession in the existing environment.
- [ ] Read MovieLens CSV with explicit types and validate rating values.
- [ ] Calculate grouped user statistics and write equivalent DataFrame and SQL queries.
- [ ] Explain all six join types and reconcile the raw left-join cardinality.
- [ ] Explain a physical plan, identify exchanges, and compare broadcast and sort-merge joins.
- [ ] Explain why AQE can coalesce partitions and implement a small salted aggregation.
- [ ] Materialize a cache, verify reuse, and unpersist.
- [ ] Convert CSV to disposable Parquet, explain partition pruning, and verify byte and row counts.
- [ ] Build a bounded file-streaming query and restart it with the same checkpoint.
- [ ] Predict a watermark result, compare it with batch progress, and explain any discrepancy.
- [ ] Introduce a synthetic validation error, diagnose it, and verify explicit rejection.
