# MovieVerse PySpark local smoke lab

Apache Spark is a data processing engine that can split a workload into tasks. PySpark is its Python interface. Pandas usually works on in-process Python tables, and DuckDB runs embedded SQL over analytical data. Spark adds a JVM, task scheduling, partitions, and optional cluster execution. For three rows those components are useful for learning.

A `SparkSession` exposes DataFrames and SQL. Its `SparkContext` manages execution resources. A DataFrame describes tabular data and its schema. Filters and projections are transformations that build a lazy plan. Actions such as `count` and `collect` trigger it. Spark SQL and the DataFrame API use the same engine. Keep `collect` results small because they return to the driver.

In local mode the JVM runs tasks on this machine. `local[1]` uses one task thread, `local[2]` uses two, and `local[*]` uses all available logical cores. In a distributed cluster the driver coordinates executors on other machines. Py4J connects the Python driver to the JVM. Spark can run Python worker processes for Python functions. The JVM heap limits only JVM-managed objects. Native memory, Python workers and the driver contribute to total process memory.

```mermaid
flowchart LR
    P[Python driver] -->|Py4J| J[Spark driver JVM]
    J --> T[Local task threads]
    T --> W[Python worker processes]
    T --> Q[DataFrame and SQL results]
    J --> S[Disposable local and warehouse paths]
```

## Versions and installation

Use the existing Python 3.12 and OpenJDK 25. Spark 4.3.0 supports Python 3.11 or newer and Java 17, 21 or 25. Java 25 before 25.0.3 is deprecated for this release. Classic PySpark depends on Py4J `>=0.10.9.7,<0.10.9.10`. The lab selects 0.10.9.9. PySpark's base source archive is 455.9 MB and includes the Spark jars. The Py4J wheel is 203.0 kB. PySpark is Apache-2.0 licensed. The base lab has a Linux launcher and uses the documented Spark runtime prerequisites, which also cover Windows. [Spark 4.3.0](https://spark.apache.org/docs/4.3.0/) · [PySpark metadata and archive hash](https://pypi.org/project/pyspark/) · [Py4J wheel metadata and hash](https://pypi.org/project/py4j/0.10.9.9/)

Confirm included compute and storage before installation. The commands below reproduce the verified installation using existing pip 24.0 and a Python 3.12 venv without ensurepip. The complete source bundle is hash-checked before build or install. Temporary build files can coexist with the source download, generated wheel and installed packages. Investigate at 3 GiB combined additional allocation and stop if space or memory becomes unsafe.

```bash
lab="$PWD/experiments/data_engineering/pyspark"
build_dir="$(mktemp -d /tmp/movieverse-spark-install-XXXXXXXX)"
mkdir "$build_dir/tmp"
test ! -e "$lab/.venv"
git check-ignore "$lab/.venv/bin/python"
python3.12 -m venv --without-pip "$lab/.venv"
curl --fail --show-error --max-time 180 --output "$build_dir/pyspark-4.3.0.tar.gz" \
  https://files.pythonhosted.org/packages/46/b2/4e28aaffe28db4745ac5df3ee9115719c1b5da5cce4106bee99c82d1eb2c/pyspark-4.3.0.tar.gz
curl --fail --show-error --max-time 60 --output "$build_dir/py4j-0.10.9.9-py2.py3-none-any.whl" \
  https://files.pythonhosted.org/packages/bd/db/ea0203e495be491c85af87b66e37acfd3bf756fd985f87e46fc5e3bf022c/py4j-0.10.9.9-py2.py3-none-any.whl
(cd "$build_dir" && sha256sum -c <<'EOF_HASH'
e8c517948eff7088a7aa07449aa8eafa4a15a8d50319de2525a6fd26622476c6  pyspark-4.3.0.tar.gz
c7c26e4158defb37b0bb124933163641a2ff6e3a3913f7811b0ddbe07ed61533  py4j-0.10.9.9-py2.py3-none-any.whl
EOF_HASH
) || exit 1
TMPDIR="$build_dir/tmp" python3.12 -m pip --isolated --disable-pip-version-check --no-cache-dir wheel \
  --no-index --no-build-isolation --no-deps --wheel-dir "$build_dir" "$build_dir/pyspark-4.3.0.tar.gz"
TMPDIR="$build_dir/tmp" python3.12 -m pip --isolated --disable-pip-version-check --no-cache-dir \
  --python "$lab/.venv/bin/python" install --no-index --no-deps \
  "$build_dir/pyspark-4.3.0-py2.py3-none-any.whl" \
  "$build_dir/py4j-0.10.9.9-py2.py3-none-any.whl"
python3.12 -m pip --isolated --python "$lab/.venv/bin/python" check
```

If the built PySpark wheel has a different Python tag, use its actual generated filename after verifying its distribution and version. The pinned PyPI hashes are recorded in [requirements.txt](requirements.txt).

A workspace `.venv` is already Git-ignored and can survive regular Codespace stops. Its installed bytes use included storage while it is retained. A temporary venv under `/tmp` frees the workspace allocation but can disappear and require a rebuild or download. Keeping an additional source archive would add about 0.456 GB per full month of retained workspace storage, beyond the venv. Keep package transfer and build artifacts in private scratch, retain the environment only if the allowance covers it, and keep the source hashes for reproducibility. Restore from the pins and matching interpreter if the workspace or Python runtime changes. The measured venv allocation is 515,391,488 bytes, about 492 MiB or 0.515 GB-month if retained for an entire month. The source archive alone would have added about 0.456 GB-month in workspace storage. The install archives and build cache were removed. The included allowance covers the chosen retention.

## Run and stop

From the repository root, use the installed venv interpreter and the existing JDK:

```bash
lab="$PWD/experiments/data_engineering/pyspark"
python3.12 -B -m unittest discover -s "$lab"
python3.12 -B "$lab/smoke.py" --python "$lab/.venv/bin/python" --java-home "$JAVA_HOME"
```

Alternatively, run the focused suite with `MOVIEVERSE_RUN_SPARK_TEST=1` using the pinned venv interpreter for one live smoke. The launcher runs the synthetic fixture only. It gives Spark two local threads, four shuffle partitions, UTC, a 768 MiB driver heap set at gateway launch, and loopback-only Spark networking with its UI disabled. The child environment sets explicit Python executables and Java home and supplies an empty Spark configuration directory. It verifies the effective settings and JVM maximum heap. The launcher records Spark logs, diagnostics and evidence in a unique private `/tmp/movieverse-spark-*` directory, with spill files and the warehouse beneath it.

The smoke calls `SparkSession.stop()` in a finalizer. The launcher waits for owned subprocesses and monitors the 120-second runtime, 2 GiB sampled process-group RSS and 3 GiB runtime-scratch investigation limits. It terminates lab-owned processes on failure or interruption and checks that observed listener ports are closed. Keep failed diagnostics for inspection. When done, review the printed directory and remove only the specific disposable install or runtime directories you own. Preserve source CSVs, existing labs and the selected venv.

Expected output is 3 ratings totaling 12, mean 4, 2 users and 2 movies. The filter returns ratings 4.5 and 4.0. Two bounded Python tasks square 2 and 3 and report their worker Python version and executable. The smoke expects the same interpreter as the driver.

## Troubleshooting and practice

- If Java is missing or different from expected, check `"$JAVA_HOME/bin/java" -version` and pass its existing JDK root explicitly.
- If networking fails in a restricted execution environment, inspect the diagnostic file and confirm that loopback sockets are permitted. No forwarded port is needed.
- If installation fails, check available space in both scratch and the chosen venv filesystem, the two PyPI hashes and whether the existing pip build tools are available.
- If the JVM or a worker fails, read the scratch `spark.stderr` and verify the requested Python path. Keep the initial heap and parallelism while investigating.

**Interview questions**

- **Why does filtering immediately return a DataFrame?** Spark builds a lazy plan and evaluates it when an action requests results.
- **Why can RSS exceed the heap?** JVM native memory, the Python driver and workers contribute to RSS.
- **What does the Python worker test establish?** A task executed Python in a separate process under the expected Python version and path.
- **Why set driver memory at launch?** Spark needs that setting before the JVM starts.

**Independent exercises**

1. Add one rating to a copied synthetic fixture. Calculate the expected count, sum and mean independently before running it.
2. Express the fixture query as DataFrame operations, then SQL, and compare the plans with `explain`.
3. Predict how `local[1]` changes task concurrency for the two worker operations. Measure the difference only in a separate bounded learning run.


## Verified Stage 2E-2 results

Python 3.12.3, Spark and PySpark 4.3.0, Py4J 0.10.9.9, and Microsoft OpenJDK 25.0.5.0.2 ran successfully together. The environment contains only the two pinned distributions. Both download hashes and `pip check` passed. All six focused tests passed with live opt-in. The JVM reported an 805,306,368-byte maximum heap, and all four sampled listeners used IPv4 loopback. The session used two local threads, four shuffle partitions, UTC, and an in-memory catalog.

The DataFrame and SQL both returned three ratings, sum 12, mean 4, two users and two movies. The filter returned the expected 4.5 and 4.0 ratings. Two distinct Python worker processes used the workspace interpreter and returned 4 and 9. SparkSession stopped in 0.984 s, no cleanup signal was needed, and every observed port closed.

The first run stopped on the configuration comparison because SparkSubmit prepended its default JVM flags. The launcher now verifies the guarded temporary directory against the actual JVM property, and the rerun passed. Java 25 emitted incubator and module warnings, and Spark fell back to its built-in Java Hadoop classes for this fixture. [Measurements](../../../docs/benchmarks.md#stage-2e-2-pyspark-installation-and-live-smoke)

## Stage 2E-3 — MovieLens DataFrames

A DataFrame describes named, typed columns. A column expression describes a calculation on those columns. This exercise reads the original CSVs with explicit Spark schemas and checks headers and parsing in fail-fast mode. A separate strict Python CSV pass checks record widths, IDs, half-star ratings, timestamps, unique rating keys and movie references. Missing or malformed input raises an error in the lab. The integrity-only anti-join checks movie references. Join and SQL analytics exercises remain in Stage 2E-4.

```bash
lab="$PWD/experiments/data_engineering/pyspark"
"$lab/.venv/bin/python" -B "$lab/smoke.py" \
  --python "$lab/.venv/bin/python" --java-home "$JAVA_HOME" --movielens
```

Use `MOVIEVERSE_RUN_MOVIELENS_TEST=1` with unittest discovery to opt into the canonical-read integration test. `MOVIEVERSE_RUN_SPARK_TEST=1` opts into the original separate synthetic smoke test. The MovieLens run also runs that synthetic fixture and checks Python workers in the same session. The launcher writes its plan, schema and ordered displays to the reported scratch directory's `spark.stdout`.

- `select` chooses columns, `alias` names an expression, and `filter` and `where` select rows. The example counts ratings of at least four stars and displays ten records ordered by their IDs.
- `withColumnRenamed`, `withColumn`, and `drop` demonstrate schema changes. `when` and `otherwise` label high (4+), medium (3–3.5) and low ratings. `timestamp_seconds` converts Unix seconds to a Spark timestamp and a cast derives its date under the UTC session timezone.
- `distinct` lists unique IDs. `groupBy` creates per-user and per-movie counts, with ten highest counts collected using deterministic tie-breaking. Global aggregations produce count, sum, mean, min and max. `isNull` and `isNotNull` detect missing fields. A synthetic fixture demonstrates `fillna`, `dropna`, `dropDuplicates` and fail-fast parsing. The real snapshot is neither imputed nor deduplicated.
- `printSchema` describes types and `explain` shows the plan. Transformations usually build a lazy plan. A `show`, `count`, `take` or `collect` requests results. Spark can read metadata or check a schema while creating a DataFrame. The high-rating count runs twice to illustrate that repeated actions can recompute a plan. Two action timings do not establish a caching or performance benchmark.
- `take(10)` and limits before `collect` keep driver output small. A whole-table `collect` could exhaust driver memory. Built-in expressions give Spark information it can use to optimize the plan. Python UDFs introduce a Python execution boundary and are unnecessary for this exercise.

### Interview practice

- **How does an explicit schema help?** It fixes the expected types and makes parsing errors detectable and reproducible.
- **What is the difference between null and an invalid rating?** Null means missing. A present value such as 4.2 can still violate the half-star rule.
- **Why can an identical count run twice?** Each action requests a result. With no persisted result, Spark may execute the plan again.
- **Why validate before filling nulls or dropping duplicates?** Otherwise cleanup can erase evidence of source defects and change analytical results.

### Independent exercises

1. Add zero and 4.2 ratings to a separate synthetic fixture and predict which checks fail.
2. Add two rows with the same user/movie key but different ratings. Compare whole-row deduplication with key deduplication and explain why neither is used as automatic repair here.
3. Change the threshold from four stars to 4.5. Predict the new count with Python's CSV reader, then reconcile it with a bounded Spark action.

### Verified Stage 2E-3 results

The live MovieLens run matched the independent Python scan for all 100,836 ratings, 9,742 movies, 610 users, 9,724 rated movies and 18 unrated movies. Ratings totaled 353,083, with mean 3.501556983616962 and range 0.5–5.0. The labels classified 48,580 ratings as high, 33,183 as medium and 19,073 as low. No source row had a missing or invalid field, duplicate rating key, duplicate movie ID or missing movie reference. The top grouped counts included user 414 with 2,698 ratings and movie 356 with 329 ratings. The first UTC preview converted user 1's rating of movie 1 to `2000-07-30T18:45:03Z` and date `2000-07-30`.

The isolated fixture reported three invalid rows, one missing rating, four present ratings and four rows after either null dropping or key deduplication. It filled the selected missing rating with 3.0 in a derived DataFrame. A separate CSV with a nonnumeric rating triggered Spark's fail-fast parser. Neither exercise changed the source files.

The first live suite reconciled the data but failed the immediate listener check after exit. The observed ports subsequently closed. The launcher now allows five seconds for teardown while still requiring all sampled ports to close. The successful MovieLens run needed no termination signals. [Runtime measurements](../../../docs/benchmarks.md#stage-2e-3-movielens-dataframe-verification)

## Stage 2E-4 — MovieLens SQL and analytical joins

From the repository root, after confirming the included allowance:

```bash
lab="$PWD/experiments/data_engineering/pyspark"
"$lab/.venv/bin/python" -B "$lab/smoke.py" \
  --python "$lab/.venv/bin/python" --java-home "$JAVA_HOME" --analytics
```

Set `MOVIEVERSE_RUN_ANALYTICS_TEST=1` to run the analytical integration test with unittest discovery. The existing `MOVIEVERSE_RUN_SPARK_TEST` and `MOVIEVERSE_RUN_MOVIELENS_TEST` flags still select the earlier integration tests. The analytical run uses one SparkSession, the existing guarded launcher, and the same explicit CSV schemas. It registers session-local views and creates no persistent tables.

### Joins and grain

The **grain** describes what one row means. Movies have one row per movie. Ratings have one row per user/movie pair.

| Join | Example | Independent reference |
|---|---|---:|
| Inner | Movies matched to rating rows | 100,836 rows for 9,724 movies |
| Left outer | All movies with rating rows where available | 100,854 rows for 9,742 movies |
| Right outer | All rating rows, including any orphaned movie ID | 100,836 rows, no orphans |
| Full outer | Rating rows plus movies or ratings without a match | 100,854 rows |
| Left semi | Movie rows that have at least one rating | 9,724 movies |
| Left anti | Movie rows that have no ratings | 18 movies |

A one-to-many join repeats a movie row once per matching rating. The raw left join adds one null-extended row per unrated movie. Grouping ratings by movie first produces a separate popularity result with one row per movie. Unrated movies have count zero and a null mean. The synthetic join includes a rating whose movie is absent, so right and full joins can demonstrate unmatched right-side rows.

### SQL and DataFrame comparisons

The two APIs express equivalent plans. `WHERE` filters inputs. `HAVING` filters groups after aggregation. A CTE names a subquery for one SQL statement. An anti-join and `NOT EXISTS` express the same unrated-movie question here.

```sql
SELECT movieId, count(*) AS n, avg(rating) AS mean
FROM mv_ratings
WHERE rating >= 4
GROUP BY movieId
HAVING count(*) >= 50
ORDER BY mean DESC, n DESC, movieId ASC
LIMIT 10;
```

```python
(ratings.where(F.col("rating") >= 4)
 .groupBy("movieId").agg(F.count("*").alias("n"), F.avg("rating").alias("mean"))
 .where(F.col("n") >= 50)
 .orderBy(F.desc("mean"), F.desc("n"), "movieId")
 .limit(10))
```

This example ranks movies by their **positive ratings only**. The verified highest-rated workload uses all ratings and a 50-rating minimum. Conditional aggregation counts ratings at least four without filtering away the denominator. UTC calendar groups use the original Unix seconds. Ordered results use explicit ID tie-breaks.

### Genres and ranking

Both Spark implementations split on pipes, trim tokens, drop empty tokens and deduplicate each movie/genre pair. The case-insensitive whole-field sentinel, null, and blank or all-empty token lists map to `(no genres listed)`. `explode` makes one row per member of the resulting genre array. Genres and movies form a many-to-many relationship. The CSV reference yields 22,084 memberships and 274,480 rating-to-genre joined rows from 100,836 unique ratings. A rating can contribute to multiple genres, so genre counts cannot be summed to recover the number of ratings.

A `GROUP BY` collapses rows to a group. A window calculates values across related rows while keeping the rows. Top-three genre results use `row_number` partitioned by genre, ordered by average, rating count and movie ID. The tie fixture orders by count and mean and demonstrates the difference between `row_number` (1, 2, 3), `rank` (1, 1, 3) and `dense_rank` (1, 1, 2).

### Verification scope and practice

Fourteen workloads compare the DataFrame result with both Spark SQL and a Python CSV reference. Counts, nulls and ordering must match. Floating-point aggregates use a relative tolerance of 1e-12. The largest collection is the bounded 610-row per-user summary. The popularity check summarizes the underlying 9,742 movie rows in Spark. This avoids collecting the full rating dataset. The historical DuckDB comparison uses recorded Stage 2A and 2B evidence. No runnable DuckDB environment was found at preflight, so no dependency or database is needed.

**Common mistakes:** Using `COUNT(*)` as the rating count after a left join counts an unrated movie's null-extended row. Grouping after the genre join changes the rating grain. Leaving ties unsorted can change a top-N result. Replacing a null mean with zero gives an unrated movie an invented score.

**Interview questions**

- **Why can the left join have more rows than the movies table?** A movie repeats once per matching rating. An unrated movie contributes one row with null rating fields.
- **How do you find movies with no ratings?** Use a left anti join or correlate a `NOT EXISTS` subquery.
- **When would you use `dense_rank`?** When ties should share a rank and the next distinct score should get the next integer.
- **Why do genre counts overlap?** One rating expands once per movie/genre membership.

**Independent exercises**

1. Compute ratings per month before and after the genre join. Explain why the totals differ and preserve both grains in the output.
2. Add a synthetic movie with duplicate genre tokens and two ratings. Predict the fan-out before and after deduplicating the bridge.
3. Change the ranking threshold on a copy of the workload. Compare the top ten results and explain how each tie is broken.

### Verified Stage 2E-4 results

All fourteen Spark SQL and DataFrame pairs matched the independent Python reference. The three-column popularity summary reconciled all 9,742 movies, 100,836 ratings and 18 unrated movies with null means. Forrest Gump led rating volume at 329 ratings. The Shawshank Redemption led mean rating among movies with at least 50 ratings at 4.4290 from 317 ratings. User 414 led activity at 2,698 ratings, and Fight Club led Action at 4.2729 from 218 ratings. Positive ratings accounted for 48.177% of the source rows. The UTC summaries contained 23 year groups and 267 month groups.

The live join counts matched the table above. The separate unmatched-right fixture produced two inner, five left, three right and six full rows. Two ratings for a movie with two genre memberships produced four genre-expanded rows. Deduplication removed repeated tokens, and null, empty-token-only and sentinel inputs mapped to the unclassified category. The live tie fixture returned row numbers 1/2/3, ranks 1/1/3 and dense ranks 1/1/2.

The PySpark session reused `local[2]`, a verified 768 MiB driver heap, four shuffle partitions and UTC. [Per-query timings and historical DuckDB provenance](../../../docs/benchmarks.md#stage-2e-4-movielens-analytical-verification)

All 18 focused checks passed across the initial suite and targeted retry. The standalone smoke initially encountered a transient permission error while sampling descriptors of an exiting process. The launcher rechecks process ownership and retries descriptor reads briefly, while persistent failures still stop the run. The standalone smoke passed on retry without cleanup signals. The successful analytics and MovieLens workloads were not repeated.

## Stage 2E-5 — Partitions, plans, shuffles and cache

After confirming included Codespaces usage, run the optimization workload with the existing venv:

```bash
lab="$PWD/experiments/data_engineering/pyspark"
"$lab/.venv/bin/python" -B "$lab/smoke.py" \
  --python "$lab/.venv/bin/python" --java-home "$JAVA_HOME" --optimize
```

Alternatively set `MOVIEVERSE_RUN_OPTIMIZATION_TEST=1` during focused unittest discovery. The other live opt-ins continue to run the earlier workloads separately. The optimization uses one local SparkSession, the same 768 MiB heap and loopback-only launcher, and at most 240 seconds. Event logging is local to the private scratch directory and enabled for this workload. No Spark History Server starts.

```mermaid
flowchart LR
    CSV[Read-only MovieLens CSV] --> Scan[Input scan partitions]
    Scan --> Narrow[Column pruning and filter expressions]
    Narrow --> Shuffle[Exchange or broadcast]
    Shuffle --> Tasks[Output partition tasks]
    Tasks --> Check[Counts and bounded result fingerprints]
    Tasks --> Events[Local task metrics]
```

- **Partitions and task slots:** Input partitions describe chunks the reader works on. A shuffle can create a different set of partitions for a wide operation. With `local[2]`, Spark normally executes at most two concurrent task threads. Four, eight or sixteen partitions mean more tasks, not more CPU threads. Count records per observed partition ID, including empty partitions. Repartitioning can distribute work unevenly.
- **Narrow and wide work:** A projection, filter or derived column can usually run on existing partitions. Aggregating by key, distinct selection or global ordering may need a shuffle. A job is scheduled for an action, splits into stages around shuffle boundaries, and runs tasks for its stage partitions. Broadcast joins use a copy of the smaller side and may avoid shuffling the larger input for the join itself.
- **Plan reading:** `explain("extended")` shows parsed, analyzed, optimized and physical plans. Analysis resolves columns and types. Catalyst simplifies expressions and can remove unused columns or reposition filters. The physical plan selects operators such as scan, project, filter, exchange, hash aggregate, sort and join. Use `simple` for a physical overview, `formatted` for details and `cost` for available statistics. Compare scan `ReadSchema` and `PushedFilters`. A logical filter alone does not establish source-level pushdown.
- **Repartition and coalesce:** `ratings.repartition(4, "userId")` shuffles by key. `ratings.coalesce(1)` can merge existing partitions without adding a full redistribution. A coalesce above a repartition still inherits the earlier exchange. Compare the exact counts and multiset checksum with the original.
- **Joins and AQE:** Compare the default, an explicit movie-side broadcast and a merge hint with automatic broadcasting disabled. Inspect the actual final operator. Broadcasting uses driver and executor memory to materialize a smaller relation. Sort-merge joins can exchange and sort both sides. For fixed shuffle counts, turn AQE off so the comparison holds the configured partition count. In a separate run, compare AQE on and off and inspect whether the final plan actually coalesced a shuffle.
- **Skew and cache:** A synthetic hot key places 1,792 of 2,048 rows on one logical key. More hash partitions cannot split that key by themselves. Salting divides its work temporarily and a second grouped aggregate restores the original result. Cache tests run two uncached actions, a separate materializing action, then two equivalent cached actions. The launcher checks for a cache scan and releases the cached DataFrame. Cache trades memory for reuse. The fixed execution order shares JVM and filesystem warm-up and does not establish a causal speedup.

The partition distribution uses a rating-row count, rating sum and order-independent row checksum. The grouped and joined results are compared against independent Python CSV counts and integer half-star sums for every user or rated movie. Task event counts and shuffle/spill fields come from the version-specific Spark 4.3 JSON event log when available. The Spark plan capture uses public `DataFrame.explain`, and partition counts use the classic DataFrame RDD interface. See [plan modes](https://spark.apache.org/docs/4.3.0/api/python/reference/pyspark.sql/api/pyspark.sql.DataFrame.explain.html), [AQE and joins](https://spark.apache.org/docs/4.3.0/sql-performance-tuning.html), and [event logging](https://spark.apache.org/docs/4.3.0/monitoring.html).

**Interview questions**

- **How can an exchange affect a Spark job?** It redistributes data between tasks and may introduce a stage boundary.
- **Why can AQE show fewer tasks than the configured shuffle count?** It can merge small shuffle partitions after obtaining runtime statistics.
- **Why doesn't adding partitions fix a hot key?** A hash partitioner still sends all rows with that key to the same bucket.
- **What proves cache reuse?** A cache scan in the executed query and equivalent results after cache materialization.

**Independent exercises**

1. Predict partition distributions for a 16-way hash repartition by user, then compare with the reported counts.
2. Remove the final salted aggregation from a copy of the synthetic exercise and explain the fingerprint mismatch.
3. Compare a filter present only in the logical plan with one listed under the CSV scan's `PushedFilters`. Record what the evidence does and does not show.

### Verified Stage 2E-5 results

All 24 focused tests passed. The CSV inputs each used one partition. Round-robin repartition counts were 50,418 each for two; 25,209 each for four; 12,604–12,605 for eight; and 6,302–6,303 for sixteen. Repartition by user yielded 20,150 / 32,476 / 22,708 / 25,502. Coalesce on the original scan added no exchange. Coalesce after a four-way repartition retained that exchange and produced two 50,418-row partitions. All distributions reconciled the source checksum and counts.

The plan evidence includes the following sanitized operator excerpts:

```text
FileScan csv [userId,rating] ... ReadSchema: struct<userId:int,rating:double>
Exchange hashpartitioning(userId, 16)
AQEShuffleRead coalesced
BroadcastHashJoin
SortMergeJoin
InMemoryTableScan
```

The Catalyst plan pruned the two unused columns and folded `2 + 2` and `2 * 3` to 4 and 6. Both variants produced 48,580 rows and equivalent aggregates. The CSV scan displayed the same pushed-filter candidates with the setting on and off. This establishes what Spark reported in the plan. It does not measure filtering at the parser or storage layer. The distinct and global order examples show initial shuffle plans.

In the synthetic fixture, the largest partition held 1,845 rows at four partitions and 1,804 at sixteen. The largest partition after salting held 736 rows at four partitions, and the two-stage aggregate matched the independent key counts. The balanced comparison's largest partition held 672 rows. This skew was deliberately constructed. [Timings and metric scope](../../../docs/benchmarks.md#stage-2e-5-spark-optimization-verification) · [Plan excerpts and result fingerprints](../../../docs/benchmark_results/stage2e5_optimization.json)

## Stage 2E-6 — Parquet conversion and format benchmark

After confirming included Codespaces usage, use the existing workspace environment:

```bash
lab="$PWD/experiments/data_engineering/pyspark"
"$lab/.venv/bin/python" -B "$lab/smoke.py" \
  --python "$lab/.venv/bin/python" --java-home "$JAVA_HOME" --parquet
```

Set `MOVIEVERSE_RUN_PARQUET_TEST=1` during unittest discovery to run the optional integration. The launcher uses the same `local[2]`, 768 MiB heap, four shuffle partitions and UTC, with a 300-second deadline for this workload. Every output path is new and inside the private scratch directory. Conversion validates Spark's bundled uncompressed, Snappy and Zstandard codecs through the written Parquet footers. The footer inspection uses Spark 4.3's JVM bridge to its bundled parquet-mr classes.

```mermaid
flowchart LR
    C[MovieLens CSV] --> S[Strict CSV reference and typed Spark read]
    S --> W[Write isolated Parquet variants]
    W --> V[Footer and bidirectional multiset reconciliation]
    S --> Q[Identical Spark queries per format]
    V --> Q
    Q --> E[Fingerprints, timings and task metrics]
```

### Storage and reads

CSV describes rows in text. Parquet stores typed column chunks inside row groups. The file footer records the schema, codecs and row-group metadata. A query reading just `movieId` can request only its column chunk. A predicate can be sent to the scan, and available statistics can let a reader skip some row groups. Explain output shows requested columns, filters and partition predicates. It does not measure physical disk I/O by itself. Task input bytes are Spark's reported reader metrics and are not a hardware counter.

Snappy emphasizes low compression overhead. Zstandard can reduce file size further at a different CPU cost. Compare the sum of actual `.parquet` bytes to the original CSV bytes. Success markers and checksum files contribute to total directory file bytes and are tracked separately. The launcher also samples filesystem allocation. Those quantities can differ because of filesystem blocks and directory metadata.

A Spark execution partition is a unit of scheduled work. A Parquet file can contain several row groups. A dataset partitioned by UTC rating year places records in `rating_year=YYYY` directories. Spark reconstructs the year as an inferred integer from the path. A year filter can prune directories. Avoid using user or movie ID as a directory key because many distinct values could generate many tiny files. The layout test writes the same ratings as 2, 4 and 16 Snappy files. More files can add metadata, open and planning overhead. Rewrite and read amplification describe extra written or read bytes relative to the useful result.

### Benchmark design

The identical workloads are full rating aggregate, narrow movie ID aggregate, 4+ star filter, per-user counts and half-star sums, 2017 UTC interval, and the movie join. Each returns numerical results or bounded groups and reconciles with independent CSV fingerprints. Format conversion uses two data files per table and verifies both directions of `EXCEPT ALL`, preserving duplicate multiplicity and null semantics. CSV retains its source layout, so the comparison includes the format and file-layout differences that actually exist. The year-partitioned and small-file exercises are separate.

The planned matrix is six workloads × four formats × four rounds. The first round is recorded separately and is not a verified cold-cache run. Three repetitions contribute the median and range. Formats rotate position between rounds, AQE is disabled for the matrix, and no DataFrames are cached. CSV and Parquet queries use identical logical semantics. Session startup, conversion, readback, query construction and action timings are recorded separately.

DuckDB is an embedded analytical engine, while Spark adds a JVM, partitioned tasks and distributed execution support. The earlier Stage 2A DuckDB timings, compression sizes and deliberate row-group experiment remain historical. Its Windows CSV byte counts, writer, file layout and call timings differed. Use the results to study the same concepts, without ranking engine speeds. [Stage 2A evidence](../../../docs/benchmark_results/stage2a5_analysis.md)

### Interview practice

- **How can a Parquet reader read fewer bytes?** It can request only needed columns and skip eligible row groups or partition directories.
- **What is the difference between partition pruning and predicate pushdown?** Partition pruning skips storage paths using partition values. Pushdown passes filter conditions to the reader for earlier evaluation.
- **Why keep the first observation separate?** JVM initialization and filesystem cache can differ on the first action. A runtime timestamp alone cannot establish a cold cache.
- **Why can smaller files be slower?** More opens and metadata work can outweigh reduced per-file reads on this workload.

### Independent exercises

1. Compare the converted file sizes to the corresponding row-group counts. Explain why changing the number of files can affect compression.
2. Predict how many rows a 2017 filter returns from the CSV reference, then reconcile that with the directory-partitioned result.
3. Compare `ReadSchema`, `PushedFilters`, `PartitionFilters` and event input bytes before describing a read reduction.

### Verified Stage 2E-6 results

Spark wrote and read all three codecs. Both datasets reconciled exactly against their typed CSV inputs. Combined payloads were 1,602,836 bytes uncompressed, 1,236,207 bytes with Snappy, and 941,948 bytes with Zstandard. The requested 2-, 4- and 16-file ratings layouts produced exactly those file counts.

The year directory test reconciled all 23 UTC years and returned 8,198 records for 2017. The scan showed the year under `PartitionFilters`; its task input counters reported 1,938 bytes and 8,198 records. The narrow projection showed `ReadSchema: struct<movieId:int>`. The unpartitioned threshold and date scans listed pushed-filter candidates, with no verified row-group skipping. See the [measured tables](../../../docs/benchmarks.md#stage-2e-6-spark-parquet-verification) and [sanitized evidence](../../../docs/benchmark_results/stage2e6_parquet.json).

All 96 actions matched their independent fingerprints. The first suite encountered a Hadoop URI-escaping error while reading year-partition footers; the targeted Parquet rerun passed after the URI fix. All 30 focused checks passed across the two executions. No caches were created. Temporary Spark settings were restored and observed listeners closed.

## Stage 2E-7 — File Structured Streaming and checkpoint recovery

Structured Streaming runs a DataFrame query as new data arrives. A batch query sees a fixed snapshot. A micro-batch stream gathers some available input, processes it and records its progress before the next trigger. The source supplies data and the sink stores results. `readStream` creates the source DataFrame. `writeStream` configures the sink and returns a `StreamingQuery` with progress and termination methods. This lab uses `AvailableNow` and one file per trigger so each run drains its available files and exits. [Spark Structured Streaming guide](https://spark.apache.org/docs/4.3.0/streaming/apis-on-dataframes-and-datasets.html)

```bash
lab="$PWD/experiments/data_engineering/pyspark"
"$lab/.venv/bin/python" -B "$lab/smoke.py" \
  --python "$lab/.venv/bin/python" --java-home "$JAVA_HOME" --streaming
```

Confirm included usage before execution. Set `MOVIEVERSE_RUN_STREAMING_TEST=1` to opt in with unittest discovery. The launcher uses one local SparkSession, the 768 MiB heap, two local threads, four shuffle partitions, UTC, and its existing resource checks. Each query has a 70-second deadline and the launcher has a 300-second deadline.

```mermaid
flowchart LR
    A[Publish complete JSON lines] --> B[Watch local files]
    B --> C[Parse typed event schema]
    C --> D[Accepted and rejected audit partitions]
    C --> E[Event-time state]
    E --> F[Finalized windows and unique IDs]
    D --> G[Disposable Parquet]
    F --> G
    B --> H[Separate per-query checkpoints]
    E --> H
```

### Processing and recovery

Publish a complete JSON-lines file through an atomic hard link from a staging sibling on the same filesystem. A repeated filename raises an error, and files are never appended or overwritten. Deterministic modification times control fixture ordering. Schema parsing uses Spark's corrupt-record field and preserves a source filename, line digest and reason for each rejected record. The event fields follow the Stage 2D contract where applicable. This Spark parser checks required fields and typed values and does not reproduce Stage 2D's exact key-set and duplicate-property checks.

The stateless audit writes accepted and rejected partitions in one append-only Parquet query with one checkpoint. Its first run includes nine synthetic records and 500 historical records. The next run publishes another 500 historical records to the same input and resumes the same checkpoint and sink. The third run adds no input. The first 1,000 MovieLens CSV rows are historical replay, with Stage 2D deterministic IDs and simulated production timestamps. No live users generated these events.

An identical published filename is different from two file records sharing an event ID. The audit retains both records. A different event ID for the same user/movie pair is a different event. Deduplication uses `dropDuplicatesWithinWatermark(["event_id"])` in a separate query. Bounded state can eventually expire, so it does not replace permanent sink-level idempotency.

For restart, keep compatible input and output locations, the source type and schema, the stateful operator shapes and the existing checkpoint together. Checkpoints record committed progress and state. The lab exercises graceful completion and restart in one SparkSession. It does not inject a crash or establish general end-to-end exactly-once behavior. Keep failed checkpoints for inspection.

### Event time, state and output modes

Event time is the timestamp carried by a rating. Processing time is when Spark sees it. Ten-minute tumbling windows do not overlap. The ten-minute sliding windows start every five minutes, so one event can contribute to several results. A ten-minute watermark expresses a delay relative to observed event time. Repeated batches with later events can advance the observed watermark, allowing Spark to finalize old windows and remove state. Actual progress and observed drops determine the conclusion. The fixture includes an early out-of-order record and another record arriving after the watermark advances.

Append mode writes new result rows; for these stateful windows it writes finalized windows. Update mode emits changed rows and uses a bounded `foreachBatch` diagnostic. Complete mode outputs the entire aggregate and uses a temporary two-row memory table. The memory and callback examples are diagnostics without durable delivery guarantees. Parquet only uses append. [Output modes and file sink](https://spark.apache.org/docs/4.3.0/streaming/apis-on-dataframes-and-datasets.html) · [Watermarked deduplication API](https://spark.apache.org/docs/4.3.0/api/python/reference/pyspark.sql/api/pyspark.sql.DataFrame.dropDuplicatesWithinWatermark.html)

### Kafka connector assessment

**Decision: defer live integration.** Kafka stores and serves a durable event log, while Structured Streaming computes incremental results. Apache documents `org.apache.spark:spark-sql-kafka-0-10_2.13:4.3.0` and broker versions 0.10.0 and higher. That range includes the Stage 2D Kafka 4.4.0 broker. Interoperability with this exact pair remains untested. The connector is a JVM dependency, with a matching Spark token-provider module, Kafka clients 3.9.2, Commons Pool, and other POM dependencies. A future `--packages` launch needs Maven/Ivy resolution or an approved pre-resolved classpath. Keep package resolution and cache inside disposable storage. Allow a provisional 50 MiB connector download/cache investigation budget until the resolved artifacts are measured. This is a planning estimate and excludes Spark or restored Kafka archives.

Kafka source rows expose binary key and value with topic, partition, offset, timestamp and timestamp type, plus optional headers. Decode UTF-8 and parse the value with `from_json` and an explicit rating schema. Check entity keys and business identity separately. `startingOffsets` applies on a new query. A resumed query uses checkpointed offsets. Topic retention must cover the required replay interval. Apache documents Kafka sink writes as at least once, so duplicate output remains possible.

For a future separately approved run, plan for Spark's existing 768 MiB heap plus the prior 512 MiB Kafka heap. The observed Parquet Spark peak of about 1.20 GiB and the prior Kafka lab peak of about 0.56 GiB give a crude combined starting estimate near 1.8 GiB. Workload and JVM overhead can differ. The Stage 2E assessment's 3 GiB combined investigation limit remains a proposal for that future exercise. No Kafka process or connector was downloaded or started here. [Kafka connector guide](https://spark.apache.org/docs/4.3.0/streaming/structured-streaming-kafka-integration.html) · [Apache connector POM](https://github.com/apache/spark/blob/v4.3.0/connector/kafka-0-10-sql/pom.xml) · [Apache parent POM](https://github.com/apache/spark/blob/v4.3.0/pom.xml)

### Interview practice

- **Why publish a file atomically?** The source can discover it only after the complete payload is visible.
- **What does a no-input restart prove?** With this source, checkpoint and sink, a new run did not replay previously committed work.
- **When does a watermark drop an event?** The configured delay influences watermark advancement. The event's window, operator and actual micro-batch progress determine what happens.
- **Is a duplicate event ID the same as a repeated rating entity?** No. Several distinct event IDs can represent ratings by the same user for the same movie.

### Independent exercises

1. Change the late file order in a new scratch run. Predict which window counts change before looking at progress.
2. Publish an identical payload under a new filename and explain the difference between the audit output and the deduplicated output.
3. Draw the offset and state sequence for a restart with two new files. Explain why changing the checkpoint path changes the result.

### Verified Stage 2E-7 results

All 37 focused checks passed. The audit processed 509 records initially and 500 new records after restart. The no-input restart left the output unchanged. Parquet contained 1,004 accepted records and five rejections with distinct validation reasons. The historical subset matched all 1,000 deterministic event identities and summed to 3,669 stars. The stateless audit preserved both source records sharing one synthetic event ID.

The tumbling windows starting at 00:00 and 00:30 UTC emitted four ratings averaging 4.25 and three averaging 3.5. The sliding query emitted five windows. The 00:01 UTC out-of-order event contributed to the aggregates. In batch 4, the watermark was 00:22 UTC and the window operators discarded the 00:03 UTC event's contributions. They reported one tumbling and two sliding dropped state-input rows. State cleanup removed two tumbling and five sliding rows. Both runs advanced to 00:50 UTC.

The separate deduplication query emitted six distinct events for the same user/movie pair. Spark reported three duplicate-ID drops and zero watermark drops in that query. Update showed only the changed group each batch. Complete showed both groups in the temporary memory table. The experiments used graceful AvailableNow termination and compatible restart. [Per-batch evidence](../../../docs/benchmark_results/stage2e7_streaming.json) · [Resource measurements](../../../docs/benchmarks.md#stage-2e-7-spark-file-streaming-verification)

### Stage 2E closeout

The final offline suite passed with 31 tests and six opt-in skips in both the pinned environment and system Python. The recorded live suite had 37 passing tests. The earlier Stage 2E runtime evidence was reused without running another Spark job. Keep the Git-ignored workspace venv if the included allowance permits and restore only the pinned hashes if necessary. Retain sanitized evidence before reviewing scratch cleanup. Live Kafka–Spark integration remains deferred.

[Learning checkpoint](../../../docs/learning/stage2e_checkpoint.md) · [Evidence index](../../../docs/benchmark_results/stage2e_evidence.md)
