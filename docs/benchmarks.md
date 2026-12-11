# Benchmark and evidence ledger

**No performance benchmark has been run or verified in Stage 0B.** The architecture audit reports 63 passing tests on 2026-11-25; that is a historical functional test result, not a performance measurement or a fresh run. Do not infer latency, throughput, model quality, memory use, or deployment reliability from it.

## Measurement rules

1. State the question and baseline before running the experiment.
2. Record date, commit or source revision, Windows/Colab environment, CPU/GPU, RAM, Python/package versions, data source and row counts, seed, and command.
3. Use the same split and dataset for model comparisons; prevent training/test leakage. Report repeated runs or variance when useful.
4. Record raw results, units, measurement method, and failure/skip conditions. Include the generated output location if reproducible and safe to retain.
5. Distinguish local, Colab, and deployed numbers. Do not publish secrets or private data in logs.
6. Mark a metric **unmeasured** until the command has actually run. Replace resume-target placeholders only with evidence linked here.

## Measurements to establish

| Stage | Baseline and proposed metric | Status |
|---|---|
| 0C | Local CSV/model training time, process peak RAM, direct model inference | Full-dataset offline KNN result below; separate 10,000-rating SQLite lifespan and in-process HTTP result below. Real network serving remains unmeasured. |
| 1–2 | Ingestion rows/sec and peak RAM; Parquet size/query time; lab setup cost and lag | Unmeasured |
| 3–5 | Precision/recall@K, coverage, artifact size, training time, startup and inference RAM/latency | Unmeasured |
| 6–8 | Retrieval recall/MRR, grounded-claim rate, task completion, tool failures, p95 latency | Unmeasured |
| 9–10 | Error rate, readiness/recovery time, integration onboarding time and acceptance result | Unmeasured |

## Result entry template

| Field | Value |
|---|---|
| Date, stage, question | To record |
| Revision and environment | To record |
| Dataset and split, row counts | To record |
| Baseline and candidate | To record |
| Exact commands and measurement method | To record |
| Raw runs and units | To record |
| Summary and uncertainty | To record |
| Limits and decision | To record |

## 2026-11-27 — Stage 0C Part 1 local recommender baseline

**Question:** What are current CSV loading, dense-pivot KNN training, memory, and direct similar-movie inference costs on the checked-in dataset, without an external database connection?

**Environment and revision:** Windows, Intel i3-1115G4, 8 GB RAM; `.venv-watchlist` Python 3.12.0; source revision `9f58cde`; pandas 3.1.1, NumPy 2.5.5, SciPy 1.18.1, scikit-learn 1.9.1. This is an offline run, not an API or PostgreSQL run.

**Input and method:** Read `data/raw/ratings.csv` with pandas using only `userId`, `movieId`, and `rating`; rename to `user_id`, `movie_id`, `rating`; call `MovieRecommender.train`. The file had **100,836 ratings, 9,724 distinct rated movies, and 610 users**. Wall times used `time.perf_counter`. Python allocation peak used `tracemalloc`; a separate run used Windows `GetProcessMemoryInfo` to read process working set and peak working set. Thirty direct `recommend(movie_id, k=5)` calls used the first 30 mapped movie IDs after one warm-up; p95 uses the nearest-rank observation (rank 29 of 30). No random seed or train/test split applies to this serving-path timing.

| Measurement | Observed value | Interpretation |
|---|---:|---|
| CSV read | 0.042 s | Three columns from local CSV; excludes DB transfer |
| Model `train` | 0.325 s | Includes pandas pivot, CSR conversion, and KNN fit; excludes CSV read and package imports |
| CSV read + train | 0.368 s | One run; timing subject to local load/cache |
| Python allocation peak (`tracemalloc`) | 115.77 MiB | Tracked allocations only, not total process memory |
| Process working set after imports / after CSV / after train | 152.75 / 157.97 / 162.37 MiB | Separate process run; working set at checkpoints |
| Process peak working set after train | 273.05 MiB | Separate process run; includes imports, CSV and training, not API/server |
| Dense float64 pivot size estimate | 45.25 MiB | `9,724 × 610 × 8` bytes for values alone; pandas copies/indices add overhead |
| Stored CSR arrays | 1.19 MiB | `data + indices + indptr` only, not estimator or Python objects |
| Direct inference p50 / p95 / max | 3.85 / 8.70 / 10.80 ms | 30 warmed calls, `k=5`; no HTTP or DB enrichment |

**Reproduction:** From the repository root, set `PYTHONDONTWRITEBYTECODE=1` and use `.venv-watchlist\Scripts\python.exe`. Read the three CSV columns as above, time `MovieRecommender.train` and 30 `recommend` calls with `time.perf_counter`, and inspect `model.movie_matrix` arrays. For process memory on Windows, query the same Python process with `GetProcessMemoryInfo`; `tracemalloc.get_traced_memory()` supplies the Python allocation peak. The full commands used were ephemeral stdin scripts and created no repository files. A controlled benchmark should repeat runs with fixed seeds/query sets and record distribution before using these figures as a performance claim.

**Limits:** No configured database was contacted. Actual API startup includes DB connection, query/materialization, application imports, and lifespan behavior, so **startup wall time and peak RAM remain unverified**. HTTP p50/p95 and live schema behavior remain unverified. The two memory methods ran in separate processes and should not be subtracted from each other.

## Stage 0C Part 2E — isolated application lifespan and in-process HTTP (2026-11-27)

**Question and environment.** How long does the actual FastAPI lifespan take to load ratings, build a DataFrame, train KNN, and become ready with a disposable local dataset, and what is warmed in-process recommendation latency? Measured on Windows 11 build 26300, 11th Gen Intel Core i3-1115G4, 7.75 GiB physical RAM, Python 3.12.0 in `.venv-watchlist`. Key installed packages: FastAPI 0.165.0, Starlette 1.10.0, SQLAlchemy 2.1.9, pandas 3.1.1, NumPy 2.5.5, SciPy 1.18.1, scikit-learn 1.9.1, HTTPX 0.28.1, pytest 9.2.0. [The tested dependency snapshot](../constraints-tested-py312-win.txt) records all 61 installed application/test distributions. The app source used here includes Stage 0C Parts 2A–2D; no benchmark optimization was made.

**Input and method.** `scripts/benchmark_startup.py` takes the first 10,000 rows of `data/raw/ratings.csv`: 66 users and 3,218 rated movies. It loads matching movie metadata, creates an in-memory SQLite schema, and inserts data before timing. It overrides application startup and request sessions to use only this engine; the configured external PostgreSQL database is never contacted. Each of three repetitions enters the **real FastAPI lifespan** through `TestClient`, checks `/ready`, warms the same similar-movie route five times, then times 30 in-process GET requests for movie 356 with `k=5`. Timing uses `time.perf_counter`; the rating-load component times the SQLAlchemy `.all()` call, DataFrame timing wraps construction, and training timing wraps the unchanged KNN training method. Lifespan time runs from just before TestClient entry until startup completes; time until readiness includes the first `/ready` response. HTTP p50 is the median and p95 is the nearest-rank observation. Windows `GetProcessMemoryInfo` gives current and process-high-water working set. Repetitions reuse one process and SQLite dataset, so later runs benefit from loaded imports, caches, and allocator state.

| Metric | Run 1 | Run 2 | Run 3 |
|---|---:|---:|---:|
| Lifespan initialization | 0.1278 s | 0.0682 s | 0.0710 s |
| Rating `.all()` load | 0.0148 s | 0.0104 s | 0.0119 s |
| DataFrame construction | 0.0538 s | 0.0474 s | 0.0504 s |
| KNN training | 0.0192 s | 0.0084 s | 0.0063 s |
| Until first successful `/ready` response | 0.1415 s | 0.0724 s | 0.0744 s |
| Working set before / after readiness | 206.59 / 209.10 MiB | 209.41 / 209.45 MiB | 209.41 / 209.45 MiB |
| Process peak working set after readiness | 212.25 MiB | 212.65 MiB | 212.66 MiB |
| Warm HTTP p50 / p95, 30 requests | 5.06 / 9.38 ms | 5.09 / 9.00 ms | 4.78 / 8.03 ms |

Across all 90 measured HTTP requests, pooled p50 was **5.03 ms** and nearest-rank p95 was **9.00 ms**. These pooled values describe this one run, not a population guarantee. The process peak is a high-water mark since process launch and includes imports and SQLite setup; it is **not** startup-only peak memory. The app's existing startup print says “PostgreSQL,” but this benchmark uses SQLite exclusively. The earlier offline result used all 100,836 ratings and timed direct model calls, so its training, memory, and inference values are **not equivalent comparisons** with these 10,000-rating HTTP/lifespan results.

**Interpretation and reproduction.** “Cold startup” normally includes a fresh process, imports, connection establishment, and initialization. This measures lifespan entry after imports and data setup, with the first repetition colder than the subsequent two but not true cold process startup. “Warm inference” follows five warm-up requests; its HTTP time includes FastAPI routing, TestClient transport, SQLite metadata lookup, serialization, and model inference, whereas direct offline model latency omits those layers. In PowerShell from the repository root run `$env:PYTHONDONTWRITEBYTECODE = '1'`, then `.venv-watchlist\Scripts\python.exe -m scripts.benchmark_startup --ratings 10000 --repetitions 3 --requests 30`. The script forces an unreachable loopback `DATABASE_URL` before importing the app and makes no external connection. It does write only to disposable in-memory SQLite. No live PostgreSQL load, real server socket, multi-process startup, network latency, or production memory measurement was made.

## Stage 1E verification (2026-11-27)

On the isolated SQLite partial-rerun fixture, three CSV rows yielded one insert and two conflict skips. One existing derived user was counted separately. The injected ratings failure rolled back both parent inserts and retained the failed job. The isolated regression suite passed 107 tests in 18.34 seconds with one guarded PostgreSQL skip. These are correctness measurements. PostgreSQL throughput and peak memory remain targets.

## Stage 1F incremental ingestion checks

In the isolated CSV fixture, a corrected movie and rating plus a new movie produced one insert and two updates. Replaying the same bytes yielded three unchanged rows. After editing the stored rating, replaying the identical fingerprint repaired that one row. These measurements cover correctness on SQLite. PostgreSQL throughput, peak memory, and concurrent-load performance remain unmeasured.

## Stage 1G-B migration tooling (Windows, Python 3.12.0)

Alembic 1.20.1 and its Mako 1.4.3 dependency account for 3,099,080 bytes when summing installed files listed by their distributions. A fresh Python process running the offline baseline upgrade into StringIO peaked at 36,082,840 traced Python allocation bytes, measured with tracemalloc started before importing Alembic. This excludes untraced native allocations. SQLAlchemy 2.1.9 was already installed. Pip reported no broken requirements.

## Stage 1G-C isolated correctness checks (2026-11-28)

In the existing Windows Python 3.12 environment with PostgreSQL opt-in disabled, the migration and integration test modules passed 17 tests with 3 skipped in 1.30 seconds. The full isolated suite passed 123 tests with 3 skipped in 10.13 seconds. Both emitted the existing Starlette warning. These results measure isolated verification coverage; live migration evidence is pending.

## Stage 1G-D isolated verification

On Windows with PostgreSQL opt-in disabled, the focused migration and integration modules passed 19 tests with 3 skips in 2.31s. The complete suite passed 125 tests with 3 skips in 8.70s. Both runs emitted the existing Starlette warning. The isolated tests compare the offline metadata DDL to ORM columns and check drift and revision handling. PostgreSQL round-trip and historical-row verification for this revision await a live run.

## Stage 1G-E isolated correctness checks

The ingestion, migration and PostgreSQL modules passed 51 isolated cases with 3 guarded skips in 3.16s. The full suite passed 126 with 3 skips in 8.35s. Both runs used the existing Python 3.12 environment with live opt-in disabled and emitted the existing Starlette warning. This verifies job metadata behavior under SQLite and injected failures. Live evidence for Part E is pending.

## Stage 1G-F isolated checks

Focused loader, migration and integration modules: 27 passed, 3 guarded skips, 1 existing warning in 1.99s. Full isolated suite: 134 passed, 3 guarded skips, 1 existing warning in 11.07s with PostgreSQL opt-in disabled. Live no-write rejection checks are pending.
## Stage 1H-B deterministic sampling verification

With seed 2026, small produced 2,439 movies and 5,000 ratings, medium 5,611 movies and 25,000 ratings, and full preserved all 9,742 source movies and 100,836 ratings, including unrated movies. The medium changed variant modified 56 movie titles and 250 rating values. All rating references were present in their corresponding movie files. Repeated generation produced matching content fingerprints for all four outputs. The raw source file hashes were unchanged.

The focused sampler suite passed 5 tests with the existing Starlette warning. The full isolated suite passed 139 tests, skipped 3 guarded PostgreSQL tests, and emitted 1 existing warning in 8.21 seconds. No database connection or performance benchmark was involved.


## Stage 1H-C3 offline smoke measurement

With seed 2026, one fresh subprocess generated a small dataset with 2,439 movies and 5,000 ratings, for 7,439 source rows. Measured times were extraction 0.0226s, validation including referential integrity 0.0452s, sampling/transformation 0.0061s, fingerprinting 0.0988s, and total offline duration 0.1895s. Throughput was 39,253 source rows/s. Peak process working set was 95.39 MiB. The child initially failed to import the project package when launched as a script because its import path began at the scripts directory. Running it as a module from the repository root fixed the subprocess import path.

The memory figure is the whole child process high-water working set, including interpreter startup and imports. Phase timings are offline diagnostics and exclude PostgreSQL ingestion. These are one-run smoke results, not a repeated performance benchmark. The full isolated suite passed 142 tests, skipped 3 guarded PostgreSQL tests, and emitted 1 existing warning in 8.99s.

## Stage 1H-D guarded PostgreSQL smoke measurement

The user ran the guarded benchmark against the dedicated local `movieverse_itest` database on Windows 11 with Python 3.12.0, seed 2026, small dataset, batch size 1,000, and one repetition. The generated JSONL was inspected locally and contained three valid records:

| Scenario | Duration | Rows/s | Inserted | Updated | Unchanged | Derived users |
|---|---:|---:|---:|---:|---:|---:|
| Initial | 1.044474 s | 7,122.25 | 7,439 | 0 | 0 | 570 inserted |
| Identical replay | 1.563498 s | 4,757.92 | 0 | 0 | 7,439 | 570 skipped |
| Changed replay | 1.649212 s | 4,510.64 | 0 | 74 | 7,365 | 570 skipped |

All scenarios processed 7,439 source rows and met the count invariant. Initial and identical replay fingerprints were `5c676d408f9001c1d14f499ae131812918ee4309842746c7607abad8dc15b403`; changed replay fingerprint was `37d6a78a49201b3c05f9af192c8f36c02d363c6b3498898c3670ffeecc936dce`. Peak working set was 134.35 MiB for each record, but this is one high-water mark for the child process across imports, Alembic setup, all three scenarios and cleanup; it is not per-scenario memory. The timer covers the ingestion-service call and excludes dataset generation, migration setup and cleanup. User-reported post-run verification confirmed the guarded local identity and empty public schema. Current raw SHA-256 values matched the recorded baseline: movies `5a5f32dd9bb3797b8e728a1b98958789d2b13f294a69fdfbc5727f8a9611aa07`; ratings `aa289ca83157595d0df6aea1be6a4ded676ddc4385472e8313a8ed9805352646`.

This is a single smoke repetition on one small dataset, not a representative performance comparison. The isolated suite after subprocess fixes passed 164, skipped 3 guarded PostgreSQL cases, and emitted 1 existing warning in 11.00s. Stage 1H-E will run one sequential pass over all dataset and batch-size combinations before deciding whether three repetitions are reasonable. No default batch-size recommendation is supported yet.

## Stage 1H-E first benchmark matrix repetition

The user completed all nine dataset/batch configurations sequentially on the same Windows 11 / Python 3.12.0 laptop. I inspected the preserved JSONL at the user-provided temporary path: 27 unique records (three scenarios per configuration), repetition 1, totaling 1,337,652 cumulative source-record visits. Every record's processed count matched its dataset size and inserted + updated + unchanged equaled the processed count. Fingerprints were stable across initial and identical replay for a dataset, and changed replay had a distinct fingerprint. Derived users were 570 for small and 610 for medium/full; they were inserted only on initial runs and skipped on replays. All records state that timing is for the ingestion service call only, excluding dataset generation, migration setup and cleanup. The per-configuration peak is a whole-child high-water mark that covers imports, migration setup, all three scenarios and cleanup, repeated on each scenario row.

| Dataset | Batch | Initial s / rows/s | Identical replay s / rows/s | Changed replay s / rows/s | Group peak MiB |
|---|---:|---:|---:|---:|---:|
| Small | 250 | 0.925 / 8,039 | 1.429 / 5,205 | 1.419 / 5,244 | 132.08 |
| Small | 1,000 | 0.879 / 8,464 | 1.427 / 5,212 | 1.403 / 5,302 | 134.91 |
| Small | 2,000 | 0.885 / 8,409 | 1.667 / 4,461 | 1.885 / 3,946 | 138.91 |
| Medium | 250 | 3.425 / 8,939 | 5.369 / 5,701 | 5.466 / 5,600 | 145.93 |
| Medium | 1,000 | 3.281 / 9,329 | 5.728 / 5,344 | 6.130 / 4,994 | 149.29 |
| Medium | 2,000 | 3.338 / 9,170 | 6.191 / 4,945 | 5.471 / 5,595 | 151.68 |
| Full | 250 | 11.539 / 9,583 | 19.070 / 5,799 | 18.624 / 5,937 | 185.76 |
| Full | 1,000 | 11.274 / 9,809 | 18.949 / 5,836 | 19.301 / 5,729 | 186.63 |
| Full | 2,000 | 11.907 / 9,287 | 19.905 / 5,555 | 20.908 / 5,289 | 193.22 |

Dataset fingerprints (initial and replay; changed variant): small `5c676d408f9001c1d14f499ae131812918ee4309842746c7607abad8dc15b403` / `37d6a78a49201b3c05f9af192c8f36c02d363c6b3498898c3670ffeecc936dce`; medium `405192d249ede319aee12b0b5a6fe5395d1415c8bda92cbfe03fc389b3cdb9f4` / `498a4e43cc1e0cb84ac22f613344bf2e308537db2042096daf1938a99e208bbb`; full `9c1fd1eba2d2cbfabb921462100a4f2bc04840d84d913ab9d32a239afe67699d` / `656b534bff04fc073f78ca09e3c01b4827e4562b9aa1f2f1d759dee9b21e591f`.

This one-pass result suggests batch 1,000 was fastest for initial ingestion at all three sizes; replay results were mixed, and batch 2,000 was slower on the full dataset and used the largest group peak (193.22 MiB). The maximum observed throughput was 9,808.66 rows/s (full initial, batch 1,000). These are single observations and do not justify a default change or a batch-size recommendation. Replay paths took longer than initial loads in every configuration. The benchmark does not isolate database-server CPU, client-side phase timings, or per-scenario memory. The user subsequently verified database cleanup and confirmed the pre-run and post-run raw-file hashes matched the original baseline. The final three-repetition analysis, limits and recommendation are in [the Stage 1H-E analysis](benchmark_results/stage1h_analysis.md).

## Stage 1H-E complete three-repetition matrix

The preserved [81-record JSONL](benchmark_results/stage1h_postgresql_matrix.jsonl) was independently checked: 27 unique dataset/batch/scenario groups, three repetitions per group, no duplicate IDs, valid counts and fingerprints, and consistent measurement scopes. Total: 4,012,956 cumulative source-row visits and 634.477 seconds of measured ingestion-service calls. Maximum throughput was 9,830.83 rows/s; maximum whole-child high-water working set was 194.23 MiB. The user verified database cleanup and pre/post raw-file hashes. Full per-configuration medians, min/max ranges, methodology, recommendation and limitations are in [the analysis](benchmark_results/stage1h_analysis.md). Keep application batch size 1,000 for this measured setup; no universal claim is made.

## Stage 2A-5 Parquet and DuckDB

Full-dataset runs on Windows 11 / Python 3.12.0 / DuckDB 2.0.0 used one thread and 9,742 movies plus 100,836 ratings. Parquet storage was 1,472,136 B uncompressed, 938,669 B with Snappy and 667,517 B with Zstandard, versus 2,978,154 B of source CSV (50.57%, 68.48% and 77.59% savings). The 168-query-sample matrix covered seven workloads and four formats, with one first observation and five repeated measurements per configuration. The fastest median format varied: uncompressed Parquet led five workloads, Snappy led genre aggregation, and Zstandard narrowly led the single-column scan. These are local diagnostics, not production-scale claims.

The complete first/median/min/max, result-row throughput, process-memory ranges, conversion/validation phases, execution method, and sorted-versus-shuffled row-group-pruning evidence are in [the Stage 2A-5 analysis](benchmark_results/stage2a5_analysis.md). The [sanitized 172-record JSONL](benchmark_results/stage2a5_full_matrix.jsonl) preserves individual samples. Zstandard is the storage-density winner here; no codec is a universal query-speed winner. No core dependency or serving architecture changed.

## Stage 2B-6 incremental versus full refresh

Three sequential comparisons produced 100,936-row targets with the same logical fingerprint. The full-refresh path resolved a 101,036-row two-batch ledger; the incremental command applied a 200-row batch after an unmeasured 100,836-row baseline. Median CLI wall times were **4.559005s** full refresh and **3.901525s** incremental; dbt-reported model medians were **0.394056s** and **0.179794s**. The CLI duration ranges overlap; the paths process different input volumes, so these measurements do not establish a general incremental speedup. Full timing distributions, exact fingerprints, input sizes and memory scope are in the [Stage 2B-6 analysis](benchmark_results/stage2b6_analysis.md) and [six preserved observations](benchmark_results/stage2b6_incremental.jsonl).

Peak working set measures only the dbt CLI process (medians 5.145/5.148 MiB), excluding the Python parent and any child processes; treat it as a narrow process measurement, not operation memory. Raw MovieLens hashes remained at baseline. No default, production design or serving behavior was changed.

### Stage 2B-7 isolated rebuild verification

The final validation rebuilt the ten canonical analytical views from independently prepared CSV-derived sources, in a copied dbt project and a separately resolved temporary DuckDB file. `dbt debug` confirmed the disposable path; `dbt build` passed 90/90 nodes (10 models and 80 tests). Read-only comparisons confirmed equal source schemas and logical values, exact model schemas/rows/counts, and normalized view definitions. The canonical file's recorded SHA-256 (`D273ED0E91A14391D72AFB007595ABE909CC13510E35839C96B10FFFA9B44FBD`) was unchanged through this verification; raw hashes also matched. This is correctness/isolation evidence, not a performance sample. It does not recover or prove byte-level preservation from the earlier incident, for which no prior hash exists.

## Stage 2C-3 Codespaces Airflow smoke

Measured 2026-12-05 on Ubuntu 24.04.5 x86-64, two logical CPUs and 7.8 GiB total RAM. Airflow 3.4.0, Python 3.12.3, SQLite 3.45.1, and one fixture task. These are single smoke observations.

| Measurement | Observed |
|---|---:|
| Available memory before and immediately after install (Linux MemAvailable) | 5,343,908 and 5,333,220 KiB |
| Available memory after smoke testing | 5,256,624 KiB |
| Install wall time (successful attempt, Bash time) | 44.314 s |
| Local DAG test wall time and recorded DAG duration | 10.90 s and 6.010 s |
| Scheduler harness wall time and recorded DAG duration | 24.87 s and 7.009 s |
| Peak sampled process-group RSS, successful local and scheduler tests | 229.1 and 780.7 MiB |
| Highest sampled process-group RSS across scheduler attempts | 815.6 MiB |
| Peak sampled cgroup memory, successful local and scheduler tests | 4,489.2 and 4,564.6 MiB |
| Virtual environment and total scratch allocation | 285,962,240 and 288,206,848 bytes |
| SQLite main file size | 847,872 bytes per database, two scratch databases |
| Log file logical sizes, summed | 105,345 bytes |
| Free disk after verification | 14 GiB workspace, 39 GiB scratch mount |

Sampled Linux process-group RSS and cgroup memory.current every 200 ms. Summed RSS can double-count shared pages. Cgroup readings include other Codespaces activity and cache. Disk allocation came from du; the metadata figure measures the main file separately from sidecars. No cgroup OOM or OOM-kill events were reported. Observed scratch and sampled process-group usage were within the initial 2 GiB disk and 3 GiB RAM targets. [Reproduction and smoke outcomes](../experiments/data_engineering/airflow/README.md).

## Stage 2C-4 TaskFlow fixture runs

Measured 2026-12-05 on the existing two-core Ubuntu Codespace with Airflow 3.4.0 and Python 3.12.3. Each DAG processed three synthetic ratings and produced a 53-byte CSV and a 169-byte JSON report.

| Execution | CLI or harness wall time | DAG duration | Peak sampled group RSS | Peak sampled cgroup memory |
|---|---:|---:|---:|---:|
| Extraction with tasks test | 10.89 s | — | 223.1 MiB | 4,195.7 MiB |
| First local DAG test | 17.29 s | 9.192 s | 233.0 MiB | 4,336.3 MiB |
| Repeat local DAG test | 12.79 s | 7.111 s | 233.0 MiB | 4,204.7 MiB |
| Scheduler-driven run | 33.50 s | 15.183 s | 781.8 MiB | 4,543.1 MiB |

The scheduler trigger command to observed success took 19.52 s. Individual task durations came from the disposable SQLite task-instance records.

| Task | First local | Repeat local | Scheduler |
|---|---:|---:|---:|
| extract_ratings | 6.997 s | 5.548 s | 6.498 s |
| validate_ratings | 0.179 s | 0.099 s | 0.164 s |
| aggregate_ratings | 0.091 s | 0.070 s | 0.138 s |
| check_quality | 0.100 s | 0.072 s | 0.132 s |
| generate_report | 0.140 s | 0.088 s | 0.163 s |

Process-group RSS and cgroup memory.current were sampled every 200 ms using the Stage 2C-3 approach. Summed RSS can count shared pages more than once and sampling can miss short peaks. Cgroup memory includes wider Codespaces activity and cache. These timings include Airflow overhead and describe one small-fixture exercise. Disk allocation after shutdown was 1,159,168 bytes for the local scratch root and 1,216,512 bytes for the scheduler root, excluding the existing venv linked from both. The scheduler root measured 2,809,856 bytes immediately before its children finished shutting down. SQLite main files were 868,352 and 851,968 bytes, respectively. [Reproduction and test results](../experiments/data_engineering/airflow/README.md#stage-2c-4-taskflow-basics)

## Stage 2C-5 MovieVerse pipeline

Single-session measurements on the two-core Ubuntu Codespace, Python 3.12.3, Airflow 3.4.0, DuckDB 2.0.0, and dbt OSS 2.0.11. The two isolated dependency installs took 2.516 s for Parquet and 14.609 s for dbt. This was a bounded lab run with a warmed dbt driver from independent smoke testing.

| Run | Harness wall time | Recorded DAG duration | Peak sampled process-tree RSS | Peak cgroup memory |
|---|---:|---:|---:|---:|
| First fixture pass, 3 movies and 3 ratings | 16.43 s | 11.349 s | 444.9 MiB | 4,614.0 MiB |
| Fixture replay | 17.95 s | 12.939 s | 458.3 MiB | 4,623.9 MiB |
| Full scheduler pass, 9,742 movies and 100,836 ratings | 42.23 s | 27.272 s | 1,081.4 MiB | 4,667.6 MiB |
| Expected failing fixture run | 15.17 s | — | 334.3 MiB | 4,254.1 MiB |

The full scheduler trigger to observed success took 31.87 s. Task durations came from Airflow SQLite metadata. Subprocess durations came from monotonic wall-clock timing around each command.

| Task | First fixture | Fixture replay | Full scheduler |
|---|---:|---:|---:|
| Source integrity | 4.945 s | 5.014 s | 6.291 s |
| Validate source | 0.365 s | 0.322 s | 0.970 s |
| Convert to Parquet | 0.329 s | 0.353 s | 0.706 s |
| Prepare DuckDB | 0.358 s | 0.364 s | 1.471 s |
| dbt models | 2.220 s | 3.017 s | 2.277 s |
| dbt tests | 1.531 s | 2.390 s | 2.996 s |
| Generate report | 0.396 s | 0.382 s | 2.883 s |

Full-run subprocess wall times were 0.815 s for temporary validation, 0.572 s for retained conversion, 1.260 s for source preparation, 0.270 s for each dbt debug check, 0.551 s for dbt parse, 1.328 s for dbt run, 2.598 s for dbt test, and 2.726 s for readback. The harness sampled process groups and descendants every 200 ms to include Airflow, workers, DuckDB, and dbt child processes. Summed RSS can count shared pages more than once and miss short peaks. Cgroup memory.current includes other Codespaces activity and cache.

The full run retained 667,517 bytes of Parquet, a 1,585,152-byte DuckDB file, and a 1,926-byte report. Each successful fixture run retained 1,369 bytes of Parquet and a 1,060,864-byte DuckDB file. Total post-run scratch allocation was 463,888,384 bytes including both transformation venvs, driver cache, independent smoke run, and failure diagnostics. The linked Airflow venv was outside this total. Free disk was about 14 GiB in the workspace and 38 GiB on the scratch mount. Available RAM was 5,223,356 KiB after verification. Cgroup OOM counters were zero. The measured process-tree RSS and scratch use were below the 3 GiB and 2 GiB investigation thresholds. [Runbook and correctness evidence](../experiments/data_engineering/airflow/README.md#stage-2c-5-movieverse-pipeline)

## Stage 2C-6 scheduled synthetic batches

Measured on 2026-12-05 with two logical CPUs, Airflow 3.4.0, Python 3.12.3, LocalExecutor parallelism 1, and fresh local SQLite metadata. The three UTC fixture dates contain 2, 2, and 3 ratings with sums 8, 3, and 12. The recreated Airflow venv installed in 44.554 s and occupied 285,962,240 allocated bytes.

| Execution | Harness wall time | Peak sampled process-tree RSS | Peak sampled cgroup memory |
|---|---:|---:|---:|
| Direct fixture DAG test | 4.33 s | 156.9 MiB | 4,032.8 MiB |
| Main scheduler sequence through three-interval backfill | 184.85 s | 1,018.0 MiB | 4,536.1 MiB |

The three-interval backfill took 28.80 s from submission to observing all three terminal runs. The main harness also attempted the completed replay immediately after the run records became terminal. The CLI refused because the scheduler had yet to mark the backfill record complete. This elapsed time includes shutdown and is separate from the DAG durations below.

| Scheduler scenario | DAG wall time | Sensor | Transform | Publish | Diagnostic |
|---|---:|---|---|---|---|
| File already ready | 10.333 s | success, 0.129 s | success, 0.149 s, 1 try | success, 0.135 s | skipped |
| File published after reschedule | 8.027 s | success, 1 reschedule, 2.956 s from first poke to completion | success, 0.136 s, 1 try | success, 0.143 s | skipped |
| Missing input | 18.785 s | failed, 6 reschedules, 17.315 s from first poke to failure | upstream_failed | upstream_failed | success, 0.127 s |
| Transient transform failure | 6.982 s | success, 0.143 s | success, 0.163 s final try, 2 tries | success, 0.144 s | skipped |
| Permanent transform failure | 12.043 s | success, 0.245 s | failed, 0.291 s final try, 2 tries | upstream_failed | success, 0.163 s |
| Execution timeout | 14.214 s | success, 0.209 s | failed, 3.128 s final try, 2 tries | upstream_failed | success, 0.101 s |

The observed UTC attempt log times were 16:36:35.019 and 16:36:38.236 for transient failure, 16:36:49.108 and 16:36:52.416 for permanent failure, and 16:37:01.302 and 16:37:07.314 for execution timeout. The retry delay was configured at two seconds. The observed gap also includes scheduler and worker overhead. Manual scenario runs had no logical date or interval in metadata and selected an explicitly supplied batch date.

| Logical date (UTC midnight) | Data interval (UTC, end exclusive) | Scheduled catchup DAG duration | Backfill DAG duration |
|---|---|---:|---:|
| 2026-01-01 | 2026-01-01 to 2026-01-02 | 16.754 s | 9.030 s |
| 2026-01-02 | 2026-01-02 to 2026-01-03 | 9.007 s | 5.067 s |
| 2026-01-03 | 2026-01-03 to 2026-01-04 | 5.041 s | 9.062 s |

Each historical run finished with sensor, transform, and publish successful on try one and diagnostic skipped. The catchup and backfill columns come from distinct run types in the scheduler's SQLite metadata. The catchup-disabled DAG created zero automatic runs during the bounded comparison.

The January 2 replay finished in **10.157 s**. Airflow associated the same DAG run ID with the second backfill and executed the sensor, transform, and publication at try two (6.245 s, 0.153 s and 0.197 s). Publication returned `created=false`. The replay harness took 84.05 s, including completion polling and the wait for a new DAG run ID that Airflow did not create. It peaked at 943.9 MiB sampled process-tree RSS and 4,425.1 MiB cgroup memory. The conflict harness took 29.67 s and peaked at 948.7 MiB sampled process-tree RSS and 4,474.1 MiB cgroup memory. Its DAG took 11.017 s, with sensor and transform successful (6.285 s and 0.154 s), publication failing on its first try (0.169 s), and the diagnostic skipped. Both replay and conflict preserved the three published files.

The sampler read process groups and descendants every 200 ms, so summed RSS can count shared pages more than once and miss short peaks. Cgroup memory includes the wider Codespace and filesystem cache. Across both scratch roots the final allocated size was **289,980,416 bytes** including the venv and diagnostics. The three JSON files had 502 bytes of logical content. After shutdown the workspace and scratch mounts had about 14 GiB and 39 GiB free. Linux reported 4,911,112 KiB available memory, and cgroup OOM counters were zero. Measurements stayed within the 3 GiB incremental RSS and 2 GiB scratch investigation thresholds. [Runbook](../experiments/data_engineering/airflow/README.md#stage-2c-6-scheduling-and-recovery-lab)

## Stage 2C-7 monitoring and recovery

Measured 2026-12-05 on the existing two-core Ubuntu Codespace with Airflow 3.4.0, Python 3.12.3, LocalExecutor parallelism 1, and fresh SQLite metadata. The existing Airflow venv was reused. All eight runs used a three-rating synthetic fixture or a controlled missing/invalid input.

| Scenario | DAG state | DAG duration | Validation final try | Transform final try | Publish final try |
|---|---|---:|---:|---:|---:|
| Success | success | 10.844 s | 6.311 s | 0.151 s | 0.221 s |
| Transient failure | success | 11.156 s | 0.117 s | 0.128 s, try 2 | 0.164 s |
| Permanent failure | failed | 6.279 s | 0.146 s | 0.121 s, try 2 failed | blocked |
| Missing input | failed | 7.958 s | 0.205 s, failed | blocked | blocked |
| Invalid input | failed | 8.271 s | 0.129 s, failed | blocked | blocked |
| Execution timeout | failed | 17.103 s | 0.145 s | 3.150 s, try 2 failed | blocked |
| Interrupted publication | failed | 15.099 s | 0.126 s | 0.139 s | 0.126 s, failed |
| Corrected recovery | success | 8.020 s | 0.122 s | 0.170 s | 0.182 s |

The local report matched documented CLI results and a separate read-only cross-check of the disposable SQLite metadata: **8 DAG runs** (3 successful, 5 expected failures), **24 task instances** (13 successful, 5 failed, 6 upstream-blocked), and **21 attempts** (18 terminal task outcomes and 3 retry attempts). Each of the 21 attempts had a corresponding local notification. Mean DAG duration was 10.591 s across all eight runs. Mean final-attempt task duration was 0.658 s across the 18 executed instances. The time from the interrupted run's end to the corrected run's end was **13.073 s**, one controlled recovery observation.

The scheduler harness took 164.09 s. Report collection and reconciliation took 28.058 s, including nine CLI invocations. This measures inspection cost. Per-callback overhead was not isolated. The process-tree and cgroup sampler ran every 200 ms. Peak sampled tree RSS was 1,130.0 MiB, which can count shared pages more than once and miss short peaks. Peak cgroup memory was 4,470.8 MiB, including other Codespaces activity and cache. Final scratch allocation was 2,134,016 bytes excluding the linked venv. The report was 924 bytes, the SQLite main file 892,928 bytes, and the recovered report 30 bytes. After shutdown about 14 GiB remained on the workspace mount and 39 GiB on the scratch mount. Cgroup OOM counters were zero. Observed usage was below the 3 GiB process-tree RSS and 2 GiB scratch investigation thresholds. [Monitoring runbook](../experiments/data_engineering/airflow/README.md#stage-2c-7-monitoring-and-recovery)

## Stage 2C-8 evidence retention

The [evidence index](benchmark_results/stage2c_evidence.md) records provenance and limits for all Airflow stages. The [sanitized JSON](benchmark_results/stage2c_runtime_evidence.json) preserves selected 2C-6 scheduling and 2C-7 monitoring observations. Earlier scratch roots had cleared, so their original per-run logs, SQLite state and individual model fingerprints were unavailable. This closeout reused the existing Airflow venv and focused on regression checks and report reconciliation. No historical measurement is presented as a new runtime result.

## Stage 2D-2 KRaft broker smoke

Measured 2026-12-05 on two logical CPUs with Ubuntu 24.04.5, OpenJDK 25.0.5.0.2, and Apache Kafka 4.4.0. Single combined broker/controller, three synthetic rating messages, one partition and one replica.

| Measurement | Observed |
|---|---:|
| Download archive (logical size) | 135,295,923 bytes |
| Extracted binary tree (allocated) | 141,111,296 bytes |
| Download, checksum verification, and extraction wall time | 9.984 s |
| Fresh KRaft storage format command | 4.185 s |
| Both listeners bound after broker launch | 6.294 s |
| Broker API and controller quorum readiness verified after launch | 13.980 s |
| Configured broker JVM heap | 512 MiB initial and max |
| Idle broker RSS after readiness | 354,897,920 bytes, about 338 MiB |
| Peak sampled broker plus CLI RSS | 505,954,304 bytes, about 483 MiB |
| Peak sampled cgroup memory | 4,167,593,984 bytes, about 3.88 GiB |
| Topic creation and description | 3.639 s and 3.520 s |
| Publish and consume CLI wall time | 3.799 s and 4.268 s |
| Records published and consumed | 3 and 3, exact ordered byte match |
| Broker and metadata storage, after format | 8,192 and 16,384 bytes allocated |
| Broker and metadata storage, before topic creation | 8,192 and 32,768 bytes allocated |
| Broker and metadata storage, after message checks | 28,672 and 45,056 bytes allocated |
| Broker and metadata storage, after shutdown | 49,152 and 49,152 bytes allocated |
| Total scratch allocation | 276,975,616 bytes, about 264 MiB |
| Free disk after verification | 14 GiB workspace, 39 GiB scratch mount |

Combined RSS was sampled from the broker and active CLI process groups at roughly 150 ms intervals. Group RSS sums can count shared pages more than once and miss short peaks. The cgroup reading includes wider Codespaces activity and filesystem cache. Disk allocation came from `du` and includes filesystem blocks; the archive size is its logical byte length. The storage grew by 32,768 allocated bytes from the idle pre-topic measurement to message reconciliation, and by a further 24,576 bytes through shutdown. These deltas include topic metadata, log allocation, indexes, and shutdown state. The smoke run stayed below 1.5 GiB combined RSS and 2 GiB scratch, with no cgroup OOM events. [Kafka runbook](../experiments/data_engineering/kafka/README.md#verified-stage-2d-2-results--2026-12-05)

## Stage 2D-3 keyed topic experiment

Measured 2026-12-06 on the two-core Codespace using Apache Kafka 4.4.0 and the existing OpenJDK 25.0.5.0.2. Two fresh topics, four total partitions, replication factor one, and 12 synthetic events per topic. Payload size was 187–189 bytes, totaling 2,254 payload bytes per topic before Kafka overhead.

| Measurement | Observed |
|---|---:|
| Restore archive, verify SHA-512 and extract | 9.805 s |
| Format fresh KRaft storage | 2.548 s |
| Loopback bind / broker and controller readiness | 5.042 s / 10.325 s |
| End-to-end launcher | 87.656 s |
| Synchronous producer wall time, single / partitioned | 14.944 s / 14.661 s |
| Broker JVM heap | 512 MiB initial and maximum |
| Peak idle broker RSS | 349,675,520 bytes (333 MiB) |
| Peak combined broker and CLI RSS | 515,715,072 bytes (492 MiB) |
| Peak cgroup memory | 3,882,835,968 bytes (3.62 GiB) |
| Broker data and metadata at idle | 8,192 and 32,768 allocated bytes |
| Broker data and metadata after reconciliation | 86,016 and 53,248 allocated bytes |
| Broker data and metadata after shutdown | 122,880 and 57,344 allocated bytes |
| Runtime scratch allocation | 659,456 bytes |
| Distribution scratch allocation | 276,418,560 bytes, archive and extracted tree |

Data and metadata allocation grew by 98,304 bytes from idle to reconciliation. Runtime plus distribution occupied about 264 MiB. Sampling covered the active broker and CLI process groups at roughly 150 ms intervals. Summed RSS can double-count shared pages and miss brief peaks. Cgroup memory includes other Codespaces activity and cache. Neither the 1.5 GiB RSS threshold nor the 2 GiB scratch threshold was approached. These are small-fixture timings, including JVM startup per CLI, with no throughput or retention-expiry claim. [Topic descriptions and assignments](../experiments/data_engineering/kafka/README.md#verified-stage-2d-3-results--2026-12-06)

## Stage 2D-4 Python producer and consumer

Measured on 2026-12-06 in the two-core Ubuntu Codespace, using the existing Kafka 4.4.0 distribution and OpenJDK 25, Python 3.12.3, confluent-kafka 2.16.2, and bundled librdkafka 2.16.0. Kafka had a 512 MiB configured heap, one combined broker/controller, and a fresh three-partition valid topic plus a single-partition malformed topic.

| Measurement | Observed |
|---|---:|
| Client wheel installation and resolution | 3.114 s |
| Allocated ignored Python venv | 16,736,256 bytes |
| Both listeners bound / verified readiness | 6.626 s / 12.398 s |
| Valid producer execution through close | 0.070 s |
| Valid consumer execution through close | 4.221 s |
| End-to-end launcher | 50.678 s |
| Valid deliveries acknowledged / records consumed | 12 / 12 |
| Malformed deliveries acknowledged / records rejected | 2 / 2 |
| Unavailable broker delivery timeout / empty poll timeout | 2.002 s / 0.500 s |
| Idle broker peak sampled RSS | 360,161,280 bytes (343 MiB) |
| Combined broker, CLI and Python worker peak sampled RSS | 506,363,904 bytes (483 MiB) |
| Peak sampled cgroup memory | 2,886,557,696 bytes (2.69 GiB) |
| Broker data / metadata allocation after shutdown | 761,856 / 57,344 bytes |
| Runtime scratch allocation | 1,540,096 bytes (1.47 MiB) |

Sampled active process groups every roughly 150 ms. Summed RSS can count shared pages more than once and miss short peaks. Cgroup usage includes unrelated Codespaces activity and cache. Scratch allocation excludes the reused binary distribution and ignored client venv. Producer time covers validation, acknowledgements, and close on an already running broker. Consumer time includes group startup and close. These single-run fixture observations do not establish throughput or delivery guarantees. [Runtime evidence and reproduction](../experiments/data_engineering/kafka/README.md#verified-stage-2d-4-results--2026-12-06)

## Stage 2D-5 consumer groups and replay

Measured on 2026-12-06 using the existing two-core Codespace, Kafka 4.4.0, OpenJDK 25, confluent-kafka 2.16.2 and librdkafka 2.16.0. One fresh three-partition topic carried 12 acknowledged synthetic events.

| Measurement | Observed |
|---|---:|
| Verified broker and controller readiness | 12.249 s |
| End-to-end launcher | 84.268 s |
| Stable membership at one, two, three and four members | 5.492 s, 1.109 s, 1.215 s, 1.209 s |
| Group A join / graceful leave and reassignment | 0.504 s / 0.917 s |
| Group A partial / final synchronous commit | 0.049 s / 0.021 s |
| Group B synchronous commit | 0.004 s |
| Restarts after premature commit, no commit, successful commit | 4.176 s, 4.170 s, 4.180 s |
| Manual replay of three records | 0.015 s |
| Broker heap | 512 MiB initial and maximum |
| Peak sampled combined process-group RSS | 521,850,880 bytes (498 MiB) |
| Peak sampled cgroup memory | 2,560,057,344 bytes (2.38 GiB) |
| Runtime scratch allocation | 1,638,400 bytes (1.56 MiB) |
| Broker data / metadata allocation after shutdown | 786,432 / 65,536 bytes |

Stabilization includes polling and the lab's stability check. Restart timings include group coordination and consumption. Process groups include the broker, Python worker and active Kafka CLI JVMs, sampled about every 150 ms. Summed RSS can count shared pages more than once and miss brief peaks. Cgroup usage includes wider Codespaces processes and filesystem cache. The scratch figure excludes the reused distribution and venv. Neither investigation threshold was exceeded. These measurements describe the small fixture and do not establish production performance. [Assignments, lag and replay results](../experiments/data_engineering/kafka/README.md#verified-stage-2d-5-results--2026-12-06)

## Stage 2D-6 SQLite sink and live Kafka recovery

- Pinned Python 3.12.3 environment with confluent-kafka 2.16.2 and librdkafka 2.16.0. The Kafka unit-test discovery command passed all 37 tests, including the 30 existing tests. System Python passed 36 tests and skipped one optional client test.
- Local fixture readback reconciled 14 unique coordinates to three accepted events totaling 12 stars, two logical duplicate outcomes, eight invalid records and one conflict. Replaying the fixture left the SQLite dump unchanged. The subprocess test reopened SQLite after abrupt exit and verified integrity and one accepted row.
- Kafka 4.4.0 on OpenJDK 25 with a 512 MiB broker heap. Readiness took 11.560 s. The producer acknowledged 14 records carrying 2,527 value bytes in 0.051 s. The primary run and historical replay group each ended at next offset 14 with watermarks 0 and 14. There were 32 processing attempts, including 17 deliveries of durably handled coordinates.
- Processing through the primary run took 27.390 s, including polling and recovery. Post-crash restart through completion took 6.003 s. Full historical replay took 3.699 s. Total wall time through shutdown was 57.100 s.
- Across 28 attempts that returned both timings, SQLite persistence took a median 0.267 ms and a maximum 2.890 ms. This covers validation and the transaction. Synchronous Kafka commits took a median 2.096 ms and a maximum 19.538 ms. The timing sample excludes the four interrupted attempts.
- Peak sampled broker and client process-group RSS was 468.0 MiB, with a sampled idle broker peak of 342.2 MiB. Peak observed cgroup memory was 2,729.6 MiB for the entire cgroup, including other workloads and cache. SQLite occupied 36 KiB, scratch allocated 1.43 MiB, and about 38.2 GiB of disk remained free on the scratch filesystem. RSS sampling can miss brief spikes. These results describe only this synthetic fixture.

## Stage 2D-7 historical MovieLens streaming

The Python source scan and independent aggregate reconciled the raw snapshot. See the [source counts, expected workload sums, and fingerprints](benchmark_results/stage2d7_source.md). The live Kafka 4.4.0 run used OpenJDK 25, confluent-kafka 2.16.2 and librdkafka 2.16.0. All 47 focused tests passed. [Sanitized per-run metrics and offset evidence](benchmark_results/stage2d7_runtime.json)

| Commit batch | Repetitions | Commits per primary run | Median consumer seconds (min–max) | Median durable records/s (min–max) | Median total SQLite seconds | Median total commit seconds |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 2 | 1,000 | 6.946 (6.688–7.203) | 144.2 (138.8–149.5) | 1.573 | 0.964 |
| 10 | 2 | 100 | 5.686 (5.684–5.687) | 175.9 (175.8–175.9) | 1.374 | 0.077 |
| 100 | 2 | 10 | 5.697 (5.693–5.700) | 175.5 (175.4–175.6) | 1.364 | 0.012 |

The primary consumer rate uses durably handled records divided by consumer elapsed time, including group setup and polling. SQLite persistence time totals validation and one transaction per record. Commit time totals successful synchronous offset calls. The two batched policies had nearly identical median consumer times in these two repetitions. Acknowledgement rates use acknowledged records divided by producer wall time. Because publish and consume run sequentially, those rates do not represent sustained pipeline throughput.

| Workload | Ratings sum | Producer seconds | Consumer seconds | Fresh replay seconds | Final offsets by partition | SQLite size |
|---:|---:|---:|---:|---:|---|---:|
| 100 | 434 | 0.061 | 5.507 | 4.691 | 35, 35, 30 | 104 KiB |
| 1,000, all six runs | 3,669 | 0.015–0.023 | 5.684–7.203 | 4.677–5.200 | 310, 335, 355 | 720 KiB |
| 10,000 | 35,312 | 0.181 | 18.247 | 5.704 | 3,257, 3,264, 3,479 | 6.99 MiB |

The 10,000-record producer received about 55,136 acknowledgements/s during its 0.181 s publish phase. The consumer durably handled about 548 records/s. Source generation, publish and primary processing took 19.053 s combined. The full source scan took 0.692 s, verified broker readiness took 10.857 s, and the complete launcher took 203.951 s including setup, all repetitions, replay, recovery and shutdown.

The abrupt-exit scenarios each persisted five records before the child exited. The per-record policy left next offset 4, replayed one durable record on recovery and completed after 6.480 s from restart. The batch-of-ten policy had no committed offset, replayed five durable records and completed after 6.477 s from restart. Both reached next offset 10 with ten accepted rows.

Peak sampled combined process-group RSS was 569.7 MiB with the broker heap fixed at 512 MiB. Peak cgroup memory was 2,777.9 MiB, including other workloads and cache. Broker data plus metadata allocation grew by 6.43 MiB, and total scratch allocation was 18.98 MiB. The sampler can miss short-lived peaks. This was a prefix sample, single node and single sink writer. The 100,836-record dataset was scanned for validation only.

Stage 2D-8 recalculated the policy medians from the preserved per-run records. Batch 10 increased median durable throughput 22.0% and reduced median consumer time by 1.260 s (18.1%) relative to batch 1. Batch 100 reduced synchronous commit time further, with nearly the same median consumer time as batch 10. [Evidence index](benchmark_results/stage2d_evidence.md)

## Stage 2E-2 PySpark installation and live smoke

The Codespace had two logical CPUs, 7,942 MiB total RAM, 5,307 MiB available RAM, 13,389 MiB free in the workspace, and 40,372 MiB free in scratch. Python 3.12.3 and OpenJDK 25.0.5.0.2 were present. Both MovieLens hashes matched the Linux baseline. These filesystem figures do not establish billing allowance. Five offline tests passed, with one optional live test skipped during preflight. All six tests passed after installation using the live opt-in. [Runbook](../experiments/data_engineering/pyspark/README.md)

| Measurement | Observed |
|---|---:|
| PySpark source and Py4J wheel download | 455,910,862 and 203,008 bytes |
| Local wheel build | Approximately 30.35 s by file timestamps |
| Installation into workspace venv | 11.394 s |
| pip dependency check | 0.890 s |
| Sampled build scratch | Approximately 2.01 GiB observed |
| Sampled installation phase scratch plus venv | 2,113,904,640 bytes, about 1.97 GiB |
| Retained venv | 515,391,488 bytes, about 492 MiB or 0.515 GB-month |
| SparkSession startup / workload / stop | 10.638 / 10.901 / 0.984 s |
| Launcher wall time | 23.880 s |
| Effective maximum JVM heap | 805,306,368 bytes, 768 MiB |
| Idle JVM / combined process-group peak RSS | 312.2 / 500.2 MiB |
| Peak sampled Python worker and daemon RSS | 48.2 MiB |
| Peak sampled cgroup memory | 4.52 GiB |
| Runtime scratch allocation before evidence write | 28 KiB |
| Available disk after install artifact cleanup | 12,890 MiB workspace, 40,197 MiB scratch |

Build time uses the elapsed filesystem timestamps from venv creation to the completed wheel because the initial sampler exited during pip cleanup when files disappeared during `du`. The completed, hash-checked local wheel was reused for installation. The build allocation is an observed sample, not an exact peak. The separately sampled installation phase includes residual build scratch and the newly populated venv. Download duration was not separately recorded. RSS sums cover the launcher's owned child process group and can double-count shared pages or miss short peaks. The worker figure includes the Python daemon and its workers. Cgroup memory includes other Codespaces processes and filesystem cache. This was one successful three-record local smoke, with no MovieLens processing or production throughput measurement.

## Stage 2E-3 MovieLens DataFrame verification

Independent read-only CSV preflight found 9,742 movies, 100,836 ratings, 610 users, 9,724 rated movies and 18 unrated movies. Ratings sum to 353,083 with mean 3.501556983616962, minimum 0.5 and maximum 5. There were 48,580 ratings of at least four stars and no duplicate rating keys or missing movie references. Spark matched these counts and aggregates exactly, apart from the mean comparison which allowed floating-point rounding. It also matched the independently computed rating categories, top-ten grouped counts and bounded UTC preview.

| Measurement | Observed |
|---|---:|
| SparkSession startup | 11.612 s |
| Independent CSV validation | 0.736 s |
| DataFrame setup and logical plan inspection | 0.507 s |
| Movie validation / rating validation / reference check actions | 2.125 / 4.183 / 1.672 s |
| High-rating count / repeated count | 0.722 / 0.402 s |
| Per-user / per-movie grouped previews | 0.973 / 0.658 s |
| Movie and rating display / distinct ID / UTC previews | 0.816 / 1.085 / 0.952 s |
| Rating categories / synthetic quality actions | 0.841 / 2.936 s |
| Total MovieLens exercise | 19.149 s |
| SparkSession stop / launcher elapsed | 0.608 / 45.308 s |
| Idle JVM peak sampled RSS | 303.7 MiB |
| Combined JVM and Python peak sampled RSS | 694.7 MiB |
| Runtime scratch allocation before evidence write | 48 KiB |

The launcher elapsed time includes startup, the original synthetic smoke, the MovieLens exercise and process/listener teardown. Setup time includes schema access and plan generation. Action timings include source loading and parsing as Spark executes the queries. The process-group sampler can miss brief peaks and double-count shared pages. Sampled cgroup memory peaked at 3.29 GiB, including other Codespaces processes and cache. The two count timings are individual observations without caching controls. No full MovieLens table was collected into Python. The source files were unchanged.

## Stage 2E-4 MovieLens analytical verification

Independent CSV reference: 100,836 rating-level inner rows, 9,724 rated movies, 18 unrated movies, 100,854 raw left rows, 22,084 movie/genre relationships, and 274,480 genre-expanded rating rows. Ratings at least four stars account for 48,580 of 100,836 records (48.177%). Stage 2A's documented movie ranking and Action genre leader agree with the reference under the same minimum rating count of 50 and tie-breaking. Its runbook has a distinct-rated-movie typo of 97,424 alongside 9,742 available and 18 unrated movies. The CSV reference verifies 9,724 rated movies. Stage 2B recorded the same 22,084 and 274,480 bridge and fan-out counts. These are historical DuckDB comparisons. No existing runnable DuckDB environment was found, and none was restored. The live Spark DataFrame and SQL runs matched the independent Python results for all fourteen workloads. [Stage 2A results](../experiments/data_engineering/parquet_duckdb/README.md) · [Stage 2B genre semantics](../experiments/data_engineering/dbt/README.md#genre-bridge-semantics-and-fanout)

| Query | Result rows | DataFrame seconds | SQL seconds |
|---|---:|---:|---:|
| Dataset overview | 1 | 1.860 | 1.103 |
| Rating distribution | 10 | 0.698 | 0.461 |
| Most-rated movies | 10 | 1.373 | 0.668 |
| Highest-rated movies (50+ ratings) | 10 | 0.803 | 1.569 |
| Unrated movies | 18 | 0.689 | 1.052 |
| Most-active users | 10 | 0.662 | 0.423 |
| Average rating by user | 610 | 0.637 | 0.527 |
| Positive-rating count and percentage | 1 | 0.497 | 0.871 |
| Ratings by UTC year | 23 | 1.562 | 0.740 |
| Ratings by UTC month | 267 | 0.905 | 0.500 |
| Movies by genre | 20 | 3.553 | 0.965 |
| Rating counts and means by genre | 20 | 1.925 | 1.572 |
| Top movies per genre | 56 | 1.750 | 1.991 |
| Movie popularity summary | 1 | 0.921 | 0.767 |

SparkSession startup took 12.467 s. Independent CSV reconciliation setup took 2.412 s, typed DataFrame and view setup took 2.851 s, Spark row validation took 2.435 s, and the six cardinality checks took 7.283 s. The analytical workload took 52.506 s including the reference and synthetic checks. Session stop took 0.993 s and total launcher time was 79.308 s including the original synthetic smoke. The driver heap was 768 MiB. Peak sampled combined RSS was 1,185.7 MiB, including JVM and Python processes. The cgroup sample peaked at 3.67 GiB and includes other Codespaces activity and cache. Runtime scratch allocation was 36 KiB before writing evidence. All sampled listeners were loopback-only and closed without forced cleanup.

Each API ran once in one shared local session, with bounded result collection. Timings include Spark actions and may include reads, scheduling, and warm-up effects. RSS sampling can double-count shared pages or miss short peaks. These are initial observations. The historical DuckDB records used different runs and conditions, so the timings do not establish an engine or API speed comparison.

The Stage 2E-4 query timings come from the successful analytical run in the initial live suite. The scratch JSON was available during that run and the table preserves its readings. The scratch directory expired before the standalone smoke retry on December 8. The later standalone run verifies shutdown and does not contribute to the analytical timings.

## Stage 2E-5 Spark optimization verification

Preflight found two logical CPUs, 5,300 MiB available RAM, 12,538 MiB workspace headroom, and 39,485 MiB scratch headroom. The existing Python 3.12.3, OpenJDK 25, PySpark 4.3.0 and Py4J 0.10.9.9 passed dependency verification. All 24 focused tests passed, including four sequential live integrations in 186.183 s. [Sanitized execution-plan and metric evidence](benchmark_results/stage2e5_optimization.json) [Runbook](../experiments/data_engineering/pyspark/README.md#stage-2e-5--partitions-plans-shuffles-and-cache)

| Fixed shuffle partitions | Observed output partitions | Grouped action | Shuffle read / write bytes | Sampled combined RSS |
|---:|---:|---:|---:|---:|
| 2 | 2 | 1.038 s | 8,773 / 8,773 | 700.4 MiB |
| 4 | 4 | 0.337 s | 9,680 / 9,680 | 700.9 MiB |
| 8 | 8 | 0.538 s | 10,549 / 10,549 | 707.9 MiB |
| 16 | 16 | 0.867 s | 11,655 / 11,655 | 722.2 MiB |

Each fixed setting ran once with AQE disabled. All produced the same 610 user groups and fingerprint. With 16 configured shuffle partitions, AQE coalesced the final post-shuffle read to one partition in 0.324 s, versus 16 output partitions in 0.512 s with AQE off. The AQE event group recorded 11,655 read bytes and 23,310 write bytes, including the separate partition-count probe. Its measured action time excludes that probe. Zero memory or disk spill was recorded for the fixed shuffle and AQE cases.

| Join | Final join operator | Grouped action | Shuffle read / write bytes | Sampled combined RSS |
|---|---|---:|---:|---:|
| Default | BroadcastHashJoin | 1.283 s | 376,964 / 376,964 | 751.8 MiB |
| Explicit movie broadcast | BroadcastHashJoin | 0.742 s | 376,964 / 376,964 | 767.8 MiB |
| Merge hint with AQE and autobroadcast disabled | SortMergeJoin | 1.155 s | 1,053,655 / 1,053,655 | 789.0 MiB |

All three join runs matched the same 9,724 per-movie counts and half-star sums, covering 100,836 ratings totaling 353,083. The metrics include downstream aggregation. Broadcast distribution is not a shuffle byte field. No join conversion was observed for the default workload.

Two uncached aggregates took 0.525 and 0.224 s. The separate cache materialization took 0.877 s. Two cached aggregates took 0.130 and 0.110 s with `InMemoryTableScan`; blocking unpersist took 0.009 s. The action order was fixed and shared JVM and filesystem warm-up. These small samples do not establish a best partition count or general cache speedup.

SparkSession startup took 10.044 s, source validation and reference setup 1.027 s, and typed DataFrame setup 0.500 s. The optimization scenarios took 27.761 s. Session stop took 0.253 s and wall time including the original synthetic smoke was 50.437 s. The effective heap was 768 MiB. Peak combined sampled RSS was 867.3 MiB, peak cgroup memory was 4.14 GiB, and allocated runtime scratch was 4.38 MiB including event logs. Combined RSS is sampled across the lab process group and can double-count shared pages or miss brief peaks. Cgroup usage includes other activity and cache. Task metrics sum successful Spark event records in each scenario, including any diagnostic tasks.

## Stage 2E-6 Spark Parquet verification

Preflight found 2,867,574 Linux source CSV bytes, 5,253 MiB available RAM, 12,532 MiB workspace headroom and 39,467 MiB scratch headroom. The independent reference reconciled 100,836 ratings, 353,083 total stars, and 8,198 ratings in UTC year 2017 totaling 27,453.5 stars. All 30 focused tests passed across the initial suite and targeted Parquet rerun. The 96-action matrix reconciled. [Sanitized per-action records, plans and task metrics](benchmark_results/stage2e6_parquet.json). [Historical Stage 2A DuckDB evidence](benchmark_results/stage2a5_analysis.md)

| Spark codec | Combined Parquet data bytes | Directory file bytes | CSV / Parquet ratio | Payload reduction | Write / exact readback seconds |
|---|---:|---:|---:|---:|---:|
| Uncompressed | 1,602,836 | 1,615,416 | 1.789× | 44.10% | 3.833 / 5.723 |
| Snappy | 1,236,207 | 1,245,923 | 2.320× | 56.89% | 1.308 / 3.179 |
| Zstandard | 941,948 | 949,364 | 3.044× | 67.15% | 1.133 / 2.612 |

The denominator is 2,867,574 Linux CSV bytes. Each codec produced two movie files and two rating files with one row group per file. Footers confirmed the requested codec, and every dataset round-tripped with bidirectional `EXCEPT ALL`, unchanged logical types and no observed nullability changes. Directory file bytes include checksum and success files. The evidence records filesystem-allocated bytes separately.

The historical Windows DuckDB 2.0.0 output payloads were 1,472,136, 938,669 and 667,517 bytes for uncompressed, Snappy and Zstandard. The earlier CSV total was 2,978,154 bytes. Different line endings affect the CSV denominator. Writer implementation, input order, file counts and compression settings affect output sizes. These results are separate observations from different workloads and environments.

| Unordered file layout, Snappy ratings | Actual files | Data bytes | Average file bytes | Write / exact readback seconds |
|---:|---:|---:|---:|---:|
| 2 | 2 | 972,701 | 486,350.5 | 0.753 / 1.923 |
| 4 | 4 | 1,010,933 | 252,733.3 | 0.766 / 1.787 |
| 16 | 16 | 1,132,603 | 70,787.7 | 1.108 / 1.530 |

The 16-file layout used about 16.4% more payload bytes than the two-file layout. The readback timings include Spark setup and exact validation and do not demonstrate a production small-file latency penalty. The UTC dataset contained 23 directories and 23 files from 1996 through 2018, totaling 804,922 payload bytes. The 2017 result was 8,198 ratings totaling 27,453.5 stars. The year arrived as an inferred integer. The plan included `PartitionFilters` for `rating_year = 2017`; the successful-task input counters were 1,938 bytes and 8,198 records for that action.

| Workload | CSV | Uncompressed | Snappy | Zstandard |
|---|---:|---:|---:|---:|
| high ratings | 0.227 (0.202–0.278) | 0.207 (0.174–0.226) | 0.142 (0.135–0.197) | 0.196 (0.154–0.280) |
| movie id projection | 0.177 (0.152–0.317) | 0.110 (0.077–0.116) | 0.146 (0.100–0.262) | 0.106 (0.085–0.108) |
| movie join | 0.650 (0.414–0.655) | 0.327 (0.285–0.445) | 0.411 (0.319–0.501) | 0.536 (0.265–0.627) |
| per user | 0.319 (0.246–0.382) | 0.191 (0.169–0.229) | 0.207 (0.207–0.220) | 0.176 (0.168–0.324) |
| rating total | 0.181 (0.173–0.559) | 0.163 (0.092–0.167) | 0.099 (0.092–0.186) | 0.108 (0.106–0.116) |
| utc 2017 | 0.195 (0.161–0.204) | 0.119 (0.088–0.155) | 0.105 (0.082–0.135) | 0.125 (0.125–0.136) |

Values are median action seconds with min–max across three measured repetitions. The first observation per pair is stored separately in the evidence and is not a verified cold-cache run. There were 24 first observations and 72 measured repetitions. Format order was rotated and reversed. Spark used `local[2]`, 768 MiB heap, four shuffle partitions, UTC, AQE off and no cache. Input file layouts differ between CSV and Parquet. This shared-session experiment does not establish a universal format ranking.

For the first measured narrow projection trial, `ReadSchema` requested only `movieId` for every format. Spark task input bytes were 2,382,886 for CSV, 10,952 uncompressed, 10,518 Snappy and 8,854 Zstandard, with 100,836 input records in every case. Threshold and date scans listed candidate pushed filters. The unpartitioned Parquet date and threshold trials reported all 100,836 input records. These metrics establish what Spark reported for the selected workloads. They do not establish specific row-group skipping or physical device reads. The historical Stage 2A sorted row-group experiment measured different data layouts and kept its own provenance.

SparkSession startup took 9.306 s. Independent source and reference setup took 0.929 s, CSV DataFrame setup 0.399 s, and query construction took 0.146–0.237 s per format. The Parquet exercise took 59.007 s, session stop took 1.040 s, and the launcher took 80.497 s including the original synthetic smoke. Peak sampled combined RSS was 1,228.1 MiB and cgroup usage peaked at 4.20 GiB, including unrelated activity and cache. Scratch allocation was 17.28 MiB including 10.24 MiB of event-log files. RSS sampling can miss brief peaks and double-count shared pages.

## Stage 2E-7 Spark file streaming verification

Preflight verified both raw hashes, the existing pinned venv and dependencies, two logical CPUs, 5,249 MiB available RAM, 12,532 MiB workspace headroom and 39,425 MiB scratch headroom. The independent historical replay fixture contains 1,000 ratings totaling 3,669 stars. All 37 focused tests passed in 338.037 seconds, including six sequential live integrations. [Sanitized per-batch progress and reconciliation](benchmark_results/stage2e7_streaming.json)

| Query run | Input rows by reported batch | Init / total seconds | Final checkpoint / state / Parquet bytes |
|---|---|---:|---:|
| Audit initial | 5, 4, 250, 250 | 0.516 / 7.542 | 5,525 / 0 / 97,763 |
| Audit restart | 250, 250 | 0.031 / 1.715 | 8,259 / 0 / 177,765 |
| Audit no-input restart | 0 | 0.033 / 0.145 | 8,259 / 0 / 177,765 |
| Tumbling | 2, 2, 1, 1, 2, 1, 0 | 0.159 / 10.294 | 12,401 / 2,737 / 7,798 |
| Sliding | 2, 2, 1, 1, 2, 1, 0 | 0.137 / 7.283 | 12,674 / 3,016 / 9,183 |
| Dedup initial | 3, 0 | 0.095 / 2.491 | 3,617 / 926 / 11,257 |
| Dedup restart | 2, 1, 2, 1, 0 | 0.018 / 4.335 | 11,890 / 2,380 / 33,884 |
| Update diagnostic | 1, 1 | 0.139 / 2.659 | 3,708 / 915 / 0 |
| Complete diagnostic | 1, 1 | 0.266 / 2.675 | 3,712 / 915 / 0 |

Checkpoint bytes include state-store files. Values for restarts are cumulative directory snapshots. Each AvailableNow run terminated naturally. The evidence records per-batch durations, rates where reported, zero-input progress and post-termination check times. It does not infer a separate forced-stop duration for each query.

The audit reported batch IDs 0–3 on initial execution, 4–5 after restart and a zero-input observation at ID 6. The sink remained at 1,009 rows after the empty restart. It contained 1,004 accepted rows totaling 3,686 stars and five rejected rows, one each for invalid rating, invalid timestamp, malformed JSON, missing field, and unsupported version. The 1,000 historical events covered seven users and 802 movies and reconciled the independent 3,669-star total and full logical fingerprint. Their user/movie IDs and UTC timestamps also matched.

The tumbling and sliding queries each reported six input batches and one zero-input state batch. The early out-of-order (00:01 UTC) input contributed to the emitted window totals. Both queries had advanced to 00:22 UTC when the 00:03 UTC record arrived in batch 4 and reached 00:50 UTC in batch 6. One tumbling state-input row and two sliding state-input rows were reported dropped, because one event can expand to two sliding windows. Spark reported two and five removed state rows, respectively. The output matched two tumbling windows and five sliding windows. The deduplication progress reported three duplicate drops and zero watermark drops, with five state rows removed. It emitted six distinct event IDs from nine source rows, all for the same user/movie pair.

SparkSession startup took 11.146 s, the streaming workload took 48.549 s, and session shutdown took 0.444 s. Launcher wall time was 72.732 s including the existing synthetic smoke. Effective driver heap was 768 MiB. Peak sampled combined JVM and Python RSS was 848.5 MiB, cgroup usage peaked at 3.46 GiB, and allocated scratch totaled 3.05 MiB before evidence write. The cgroup includes other activity and cache. RSS sampling can miss peaks and double-count shared pages. The results cover bounded local fixtures and graceful query restart. They establish neither abrupt-crash recovery nor permanent deduplication. Kafka integration is deferred.

## Stage 2E closeout summary

| Area | Verified result |
|---|---|
| Data processing | 100,836 ratings, 9,742 movies, 610 users, 9,724 rated movies, 18 unrated movies, 353,083 stars. Fourteen DataFrame and SQL pairs reconciled. |
| Optimization | Fixed shuffle settings 2/4/8/16 produced the corresponding output counts. Broadcast hash and sort-merge joins matched independent sums. AQE coalesced 16 partitions to one. Salting reduced the largest synthetic four-partition bucket from 1,845 to 736. Cache materialization and cache reuse were measured separately. |
| Parquet | 1,602,836 bytes uncompressed, 1,236,207 Snappy and 941,948 Zstandard. Zstandard payload was 67.15% smaller than Linux CSV. All 96 actions reconciled. Verified 2/4/16-file layouts and 23 UTC year directories. Year 2017 had 8,198 ratings totaling 27,453.5. |
| Streaming | Audit runs read 509, 500 and zero rows. The sink contained 1,004 accepted and five rejected rows. The historical subset matched 1,000 events totaling 3,669. Two tumbling and five sliding windows reconciled with measured drops and cleanup. Nine deduplication inputs yielded six distinct events and three duplicate-ID drops. |

The Parquet matrix includes three measured repetitions per pair and separately labeled first observations. Other workload figures are local fixture observations. Sampled JVM and Python RSS is separate from driver heap. Spark task input counters describe reader activity, with no hardware I/O measurement. DuckDB observations retain their historical provenance. The file-stream lifecycle covers graceful restart, and no Kafka integration or cluster-scale conclusion is claimed. [Evidence index](benchmark_results/stage2e_evidence.md)

## Stage 2F consolidated benchmark review

The [unified evidence index](benchmark_results/stage2_evidence.md) compares scope, provenance and conclusions across Stage 1 PostgreSQL ETL, DuckDB/Parquet, dbt, Airflow, Kafka and PySpark, with links to exact retained measures. Row visits, output rows, throughput, memory and spill readings retain their source definitions. This is a consolidation of prior observations with fresh offline compatibility checks. There was no live rerun, conversion, database access or cross-engine speed ranking.

### Stage 3A temporal ranking baseline

The [Stage 3A evidence](benchmark_results/stage3a_baseline.md) records the source and split audit, all validation and test ranking metrics, timing, RSS and deterministic repeat evidence. Ranking quality and conditional evaluation coverage are separate from serving behavior and latency.

### Stage 3B feature contracts

The focused suite passed 40 tests in 27.66 s on Python 3.14.2. Two full sequential materializations produced identical canonical feature bytes and matching logical manifests. Feature generation took 0.434–0.489 s, with a maximum sampled child RSS of 66.59 MiB. Each run wrote 3,906,621 bytes of feature data and an 11,615-byte report. [Measurement and reproduction context](stage3b_feature_contracts.md)

### Stage 3C offline training

All 56 focused tests passed in 1.60 seconds on Python 3.14.2. Both retained Stage 3B artifact sets verified before training. Two full runs took 3.694 s and 3.657 s wall time. Fitting and normalization took 0.011–0.012 s. Peak sampled RSS reached 238.41 MiB. The CSR arrays used 875,248 bytes and each report occupied about 11 KiB. Both runs exactly matched Stage 3A evaluation results. [Machine-readable measurements](benchmark_results/stage3c_training.json) [Training verification](stage3c_training.md)

### Stage 3D ledger

The focused suite passed 78 tests in 1.55 seconds. A single synthetic failed-run record used a 36,864-byte ledger and peaked at 23.57 MiB sampled RSS. The fixture demonstrates local storage and query overhead. Historical Stage 3C runtime measurements remain separate. [Timings and verification status](stage3d_ledger.md)

The two-report historical ledger occupied 53,248 bytes and peaked at 23.45 MiB sampled RSS. Initialization took 2.417 ms, validation and registration took 1.193 ms and 4.560 ms, and fresh-process retrieval took 1.108 ms. Validation and test comparison took 0.133 ms and 0.109 ms with zero metric deltas. [Raw verification measurements](benchmark_results/stage3d_ledger.json)

### Stage 3E artifact verification

The three-interaction synthetic artifact occupied 4,157 bytes. The independent loading process took 1.767 s wall time including imports, with 184.46 MiB peak sampled RSS, and reproduced both synthetic rank signatures. The 103 focused tests passed. Full-data measurements are recorded separately below. [Synthetic record](benchmark_results/stage3e_artifacts_synthetic.json)

The full package occupied 939,521 bytes. One reconstruction took 7.182 s through report assembly (31.277 s build wall time including startup and publication). Fresh-process verification took 2.580 s wall time and peaked at 191.04 MiB sampled RSS. Both frozen ranking signatures matched exactly. [Full measurements](benchmark_results/stage3e_artifacts_full.json)

### Stage 3F synthetic registry

Two fixture packages occupied 8,314 bytes combined and the registry used 81,920 bytes. The fresh process resolved v2 at revision two in 2.073 s wall time and rollback restored v1 at revision three. Highest sampled process RSS was 193.56 MiB. These observations are separate from Stage 3E artifact inference and MovieLens training. [Measurements](benchmark_results/stage3f_registry_synthetic.json)

The one-version MovieLens registry occupied 69,632 bytes, with no copies of the 939,521-byte artifact. Registration took 89.850 ms and activation took 82.651 ms including their commits. Fresh resolution took 75.693 ms inside the CLI and 1.622 s wall time. Verification peak sampled RSS was 189.91 MiB. [Full registry measurements](benchmark_results/stage3f_registry_full.json)

### Stage 3G-1 Linux wheel proposal

A 2.478-second read-only metadata walk identified 64 candidate wheels, totaling 194,308,208 listed bytes. This is metadata, not a package download, installation, or runtime measurement. Installed size, smoke test timing and Linux regression metrics remain pending. [Candidate evidence](benchmark_results/stage3g_linux312_proposal.json)

The verified Linux wheel payload was 194,308,208 bytes. Offline resolution took 3.760 s, installation 11.930 s, and the venv occupied 681,820,160 allocated bytes. Peak sampled process-group RSS was 275.17 MiB during imports. The TestClient smoke was terminated after 25.149 s. No regression run was performed. [Observed attempt](benchmark_results/stage3g_linux312_attempt.json)

### Stage 3G-2 Linux core regression

The TestClient smoke took 1.403 s wall time. Complete collection took 11.006 s for 168 items, and the regression took 20.472 s wall time (10.01 s reported by pytest) for 165 passes and three expected PostgreSQL opt-in skips. Peak sampled process-group RSS was 380.26 MiB and peak observed scratch allocation was 877,916,160 bytes. [Measurements and module counts](benchmark_results/stage3g2_linux312_regression.json)

### Stage 3G-4 synthetic item artifact

The 2,273-byte package reproduced exact ordered predictions on six synthetic requests. Fresh-process wall time was 5.329 seconds and child peak RSS was 209,096 KiB. These are local synthetic observations. [Phase measurements and restoration receipt](benchmark_results/stage3g4_item_artifact_synthetic.json)

### Stage 3G-4 full-source item artifact

One 1,333,709-byte package reproduced 96 exact ordered results across 32 IDs, with zero distance difference. Reference verification took 12.341 s wall time and the guarded fresh process took 6.458 s. Peak sampled RSS was 354,940 KiB and 212,600 KiB respectively. These process boundaries include different work and cannot establish startup savings. [Full receipt](benchmark_results/stage3g4_item_artifact_full.json)

### Stage 3G-5 service and HTTP parity

All 96 full-data service pairs and all 96 HTTP pairs matched. The full verification worker took 12.578 s with 412,304 KiB peak sampled RSS. This is a verification workload with fixture, service and HTTP work, without production latency claims. [Receipt](benchmark_results/stage3g5_item_http_parity.json)

### Stage 3G-6 application lifespan parity

One byte-preserving migration produced a 1,333,959-byte package. The actual lifespan matched 96/96 full-source HTTP pairs. Peak sampled RSS was 503,740 KiB in the full-data worker. These are isolated verification measurements. [Exact receipt](benchmark_results/stage3g6_serving_integration.json)

### Stage 3G-7 isolated artifact fault and recovery tests

The fault worker completed in 10.455 s at 268,508 KiB peak sampled RSS. Four local input-restoration and shutdown observations ranged from 48.894 to 90.014 ms. These are fixture timings. [Verification receipt](benchmark_results/stage3g7_serving_reliability.json)

### Stage 3G-8 paired SQLite/TestClient observations

Three fit and three artifact workers passed all 96 frozen requests each. Startup medians were 1.296 s fit and 0.953 s artifact (26.4% lower); one pair favored fit. Pooled rated P95 was 11.568 ms fit and 13.832 ms artifact. These are local, sequential observations with unspecified OS cache warmth. [Full observations](benchmark_results/stage3g8_rollback_benchmark.json)

### Stage 3G-9 independent benchmark reconciliation

Recomputed statistics from six raw workers and 576 responses without repeating measurements. Artifact startup median was 26.4% lower and maximum sampled RSS was 25.6% lower in this SQLite/TestClient workload. Artifact was slower in one startup pair and had higher pooled rated median and P95. [Recomputation](benchmark_results/stage3g9_closeout.json)
