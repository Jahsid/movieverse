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
