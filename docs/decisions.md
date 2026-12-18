# Architecture decisions

This log records approved choices and unresolved questions. The [current-state audit](architecture/ARCHITECTURE_OVERVIEW.md) describes implemented behavior; [ROADMAP.md](../ROADMAP.md) defines future stages. Record the date, decision, reason, alternatives, consequences, and evidence when a material choice changes.

## D-001 — Retain a modular monolith

- **Status:** Approved in the Stage 0B request; implementation remains incremental.
- **Decision:** Keep FastAPI, Streamlit, and PostgreSQL as the core. Add modules at the stage that needs them; do not split into services merely for portfolio breadth.
- **Reason:** Existing code is understandable and functional; a single deployment fits the 8 GB development machine and zero-budget goal.
- **Alternatives considered:** Microservices, an event-driven serving system, or replacing the database. These add operational cost and complexity before a measured need exists.
- **Consequence:** Learning tools can run in independent labs and later integrate through explicit contracts if useful.

## D-002 — Serve measured features; isolate learning experiments

- **Status:** Approved as a development rule.
- **Decision:** Airflow, Kafka, PySpark, dbt, PyTorch, LangGraph, and MCP have deliberate learning stages. Their experiments do not automatically become API startup dependencies.
- **Reason:** Both skill development and a reliable product are objectives; optional labs allow each to be demonstrated within local hardware and free-resource limits.
- **Alternatives considered:** Install every framework in the core environment or omit them entirely. Neither meets both objectives well.
- **Consequence:** Promotion requires quality, resource, safety, test, and rollback evidence.

## D-003 — Zero additional expenditure first

- **Status:** Approved as a development constraint.
- **Decision:** Prefer existing packages, free/open-source local tools, and optional free Google Colab for heavy experiments. Do not make a paid hosted service or API essential.
- **Reason:** The project must remain independently runnable and maintainable on Windows, Intel i3-1115G4, 8 GB RAM.
- **Consequence:** Free-tier capacity is variable; stages must document limits and retain local or deterministic fallbacks.

## D-004 — Evidence before benchmark or resume claims

- **Status:** Approved as a documentation rule.
- **Decision:** Keep unmeasured values blank; mark resume bullets as targets until implemented and measured. Record method, environment, dataset, baseline, and raw result in [benchmarks.md](benchmarks.md).
- **Reason:** Reproducibility and credibility matter more than speculative performance claims.
- **Consequence:** Historical test results are labeled by date and never presented as a fresh run.

## D-005 — Separate liveness from full readiness

- **Status:** Implemented in Stage 0C Part 2D; pending review.
- **Decision:** Keep the existing `/health` response unchanged. Add `/ready`, returning 200 only when a `SELECT 1` database probe succeeds and the recommendation model is trained; otherwise return 503 with generic component statuses. Database query failure or memory exhaustion during lifespan stops startup. Empty ratings or ordinary model initialization failure allow catalogue and analytics routes to start, while recommendation requests and `/ready` return 503.
- **Reason:** A running process can serve catalogue functions without a model, but cannot serve database-backed routes without a database. Distinct endpoints make that partial state explicit without retraining on probe requests.
- **Alternatives considered:** Fail startup for every model problem; make `/health` depend on the model; declare the whole app ready when only catalogue routes work. Each would either lose useful catalogue access or obscure the existing `/health` contract and full recommendation readiness.
- **Consequences and limits:** A deployment using `/ready` as a whole-service gate may withhold catalogue traffic during model failure. The probe is one lightweight SQL statement but current engine connection settings do not guarantee a hard response-time bound. A later isolated deployment exercise can decide whether to add connection and statement timeouts or separate catalogue readiness.

## Open decisions for Stage 0C and later


| Question | Evidence needed before deciding |
|---|---|
| Was the watchlist SQL migration file actually executed? | The approved 2026-11-27 read-only audit found its intended schema shape, but no migration ledger. Execution history remains unknown; do not reapply based on the earlier audit. |
| What replaces startup KNN training? | Baseline startup time/RAM, artifact size/load time, failure handling and test results |
| Should ingestion or experiment scripts move? | Stable commands/import paths, contract tests, and a concrete maintenance benefit |
| Which advanced learning tools should be promoted? | Stage-specific quality, latency, cost, resource, and operational comparison |
| What metadata can support semantic search and RAG? | Source permission/license, data quality, usefulness, and storage requirements |

## Stage 1E ingestion transactions

Commit a processing job before extraction, then commit data and completion together. After rollback, update only a still-processing job so a lost commit acknowledgement cannot overwrite completed status. This uses the existing SQLAlchemy session, conflict handling and schema. A separate job store would add a consistency boundary and another operational dependency. Dedicated diagnostic columns are deferred to Stage 1G.

## Stage 1F incremental ingestion

Keep inserted counts compatible with Stage 1E and report updated and unchanged counts in the job result. Two bounded statements for conflicting movie and rating keys avoid PostgreSQL tuple-header heuristics and unlocked pre-read counts. The trade-off is an extra round trip for a batch with conflicts. Stage 1G owns durable fingerprint, update count and watermark schema decisions. Interview question: How can conditional UPSERT and RETURNING distinguish changes under concurrent loads?

## Stage 1G-B migration foundation

Use Alembic (MIT) as an optional, free local migration dependency. Reviewed Python revisions and a database revision ledger supply ordering that standalone repair SQL lacks. Keep declarative metadata independent of application engine initialization. Offline rendering selects the PostgreSQL dialect directly. Online verification reuses the dedicated integration guard and an explicitly supplied connection. The baseline contains frozen operations so later model edits cannot change historical DDL.

## Stage 1G-C adoption checks

Compare against a frozen public-schema contract using PostgreSQL catalogs. The older audit uses mutable ORM definitions and loads the application URL at import. PostgreSQL catalogs expose generator ownership, index definitions and constraint details without that initialization. A verified legacy fixture requires a separate explicit stamp tag. The application loader keeps its existing behavior.

## Stage 1G-D ingestion metadata schema

Revision `0002_ingestion_metadata` follows `0001_stage_1f`. It adds eight nullable job columns. Both the revision and ORM omit defaults so historical unknowns remain distinguishable from zero counts and known timings. Existing job fields retain their meanings. Capture the original Stage 1F ORM DDL in a test fixture so legacy adoption stays independent of the current ORM. The schema guard accepts the metadata shape only with the matching ledger entry; stamping still requires the frozen baseline.

## Stage 1G-E ingestion metadata writes

Store successful metadata in the dataset transaction. Sample elapsed milliseconds using the monotonic clock immediately before the terminal write; the returned elapsed seconds still include the successful commit. A separate post-commit metadata write could leave completed jobs without counts. Record only a fixed phase/code pair on failure, conditional on the job still being in processing.

## Stage 1G-F loader gate

Resolve the single head through the repository Alembic configuration and validate the ledger and frozen public-schema contract before opening input files. Checking the version string alone would miss drift. Keep provisioning and stamping outside the loader. Future schema revisions must supply their corresponding verification contract.

## Stage 1H batch benchmark and default

The guarded local matrix measured three dataset sizes, batch sizes 250/1,000/2,000, three ingestion scenarios and three repetitions on Windows 11 with Python 3.12.0. Retain the existing 1,000-row normal default. It was the best balanced result, especially on full initial ingestion and identical replay, while 2,000 had no consistent speed gain and the highest process peak. Replay performance varied by dataset and scenario, so this is a local recommendation only; no application default change is approved. Full measurements and method: [Stage 1H-E analysis](benchmarks.md#stage-1h-e-complete-three-repetition-matrix).
## Stage 2A-2 DuckDB experiment dependency

Use DuckDB only in a dedicated environment under `experiments/data_engineering/parquet_duckdb/`, pinned to the tested `duckdb==2.0.0` release. DuckDB's embedded SQL engine reads and writes Parquet directly, avoiding a PyArrow direct dependency for the planned lab. This is MIT-licensed, free local tooling compatible with Python 3.12 and Windows x86-64; the application dependency set and modular serving architecture stay unchanged. Initial smoke checks proved import, SQL, Parquet round trip and package consistency, but do not establish MovieLens performance or memory characteristics. Reassess version, license and platform prerequisites when rebuilding the lab environment.

## Stage 2A-3 CSV-to-Parquet conversion

Keep CSV as the immutable canonical source and write fully validated typed Parquet outputs only in temporary or explicitly ignored experiment storage. Use explicit types and multiset equality to preserve values and duplicate semantics. In the full conversion, Zstandard produced the smallest output (667,517 B, 4.462x vs. 2,978,154 CSV bytes), followed by Snappy (938,669 B) and uncompressed Parquet (1,472,136 B). This supports Zstandard when minimizing local storage is the priority, but no codec-speed, query-speed or memory comparison was made; no default/promotion decision follows from size alone.

## Stage 2A-4 analytical workload semantics

Keep analytics as an offline DuckDB experiment over CSV and Parquet; it does not alter the PostgreSQL serving path. Bind user filters, use deterministic tie-breaks, and define multi-genre counting as one movie/rating contribution per assigned genre, so category totals overlap. UTC is explicit for timestamp buckets. Cross-format correctness is established separately from plan shape. A pushed filter and available row-group statistics do not prove row-group pruning; the inspected full dataset had one row group per Parquet file, and query performance remains unmeasured.

## Stage 2A-5 local format benchmark disposition

Retain CSV as the canonical source and keep Parquet/DuckDB in the separate lab. In the measured MovieLens run Zstandard used the least space (667,517 B, 77.59% below CSV), while uncompressed Parquet had the fastest median for five of seven workloads; Snappy and Zstandard each led one. Full-row medians were close and workload ranges sometimes overlap. Select Zstandard for this experiment when storage is the priority, but do not choose a serving format or change application behavior from this single-machine test. Fresh child processes, five repeat observations, and rotated order improve consistency, but the shared OS cache is not cold and the dataset is small. The separate sorted-data plan showed 5/50 row groups scanned versus 50/50 for shuffled data with an identical result; row-group ordering/statistics are therefore part of the observed pruning behavior.

## Stage 2A-6 experiment closeout

Keep Stage 2A complete and isolated: it establishes file conversion, data parity, query-plan and local performance learning, not a reason to replace PostgreSQL or change the application. The corrected JSONL is the retained evidence; preliminary benchmark observations are not combined with it. The experiment environment remains pinned separately from core application dependencies. Stage 2B should begin with dbt plus the DuckDB adapter only after current compatibility and package constraints are verified and approval is given.

## Stage 2B-2 dbt distribution and storage compatibility

Use dbt OSS 2.0.11 in the dedicated experiment environment; DuckDB is built into dbt v2 and no standalone adapter package is needed. Its ADBC driver accepts DuckDB storage versions 64–68, whereas DuckDB 2.0.0 writes storage version 69 by default (header marker 999). Prepare the small typed fixture with `storage_compatibility_version='v1.4.0'`, which DuckDB reports as `v1.4.0+` / version 67. Keep the original v2.0.0 fixture unchanged and the compatible fixture separate. This uses DuckDB's documented compatibility mechanism instead of switching dbt distributions. `dbt debug`, `parse`, `run`, `test`, repeated materialization, and readback with DuckDB 2.0.0 all passed on the local fixture. This establishes only the small local path; Stage 2B-3 full source models remain separate. See the [experiment README](../experiments/data_engineering/dbt/README.md).

## Stage 2B-3 source preparation and staging

Keep raw MovieLens CSVs canonical and unchanged. Reuse the Stage 2A converter to validate explicit types, keys, ratings, references and CSV-to-Parquet logical equality, then load temporary typed Parquet into a separate DuckDB source database using the ADBC-compatible `v1.4.0` storage format. Persist source-file hashes and deterministic typed-value fingerprints in a small manifest; refuse to overwrite an existing target and only reuse it after verifying its contract, schema, counts, hashes and fingerprints. dbt sources point to these named tables; simple staging transformations are views so a second stored copy is not justified for this modest dataset. Preserve source fields, derive only the nullable trailing release year and UTC timestamp, and test source/staging counts and values. The experiment remains outside the application; no dbt dependency enters core requirements. Keep dimensional marts and any materialization/performance comparison for Stage 2B-4 approval.

## Stage 2B-4 dimensional model

Keep the rating fact at one row per natural `(user_id, movie_id)` pair and retain source identifiers instead of generating hash surrogates; source uniqueness, source/fact reconciliation, and dimension relationships verify this grain. Use a deterministic `YYYYMMDD` date key for the UTC calendar dimension. Model movie genres in a separate natural-key bridge, mapping MovieLens' no-genre sentinel and blank/NULL values to one explicit unclassified genre. Never join that bridge into the base ratings fact: its 22,084 assignments would expand the 100,836 fact rows to 274,480 joined rows, so genre aggregates overlap. Use views for all models because this modest dataset has no measured workload supporting table storage. No SCD behavior is inferred without historical source snapshots. Keep this architecture in the isolated dbt lab; promotion needs a separate quality/resource/latency review.

## Stage 2B-5 data contracts, negative fixtures and lineage

Keep dbt generic and singular checks alongside Python tests: dbt assertions validate relation contents, while `unittest` validates the harness and deliberately expects selected dbt tests to fail on corrupted disposable copies. Never corrupt the canonical source file or database. Use dbt v2's manifest as the lineage source and run results to verify execution order; generate the local Markdown DAG and dictionary from these artifacts plus read-only DuckDB schema inspection. The installed CLI supports `docs generate`/`docs serve`, but docs-site generation could not complete because its DuckDB driver load failed and the CDN fallback was blocked. Keep the generated Markdown fallback; do not change distributions for docs. Do not configure source freshness until a trustworthy source-arrival timestamp and SLA exist. See the [Stage 2B-5 verification and instructions](../experiments/data_engineering/dbt/README.md#stage-2b-5--negative-tests-lineage-and-documentation).

The follow-up audit found that bridge-to-dimension relationships guaranteed every observed genre had a dimension row, but did not rule out unused extra genre rows. Since `dim_genres` is contractually the exact distinct token set, add singular `assert_dim_genres_matches_tokens`; its disposable negative fixture verifies rejection of an extra member. Existing fact-grain, exact source/fact row reconciliation and count checks already detect accidental genre join fanout in the fact, so no separate duplicate fanout test was needed.

## Stage 2B-6 incremental transformation policy (2026-11-29)

Keep incremental behavior in a disposable dbt/DuckDB project. Use `merge` with composite natural key `(user_id, movie_id)`, after a singular preflight validates each batch. The append-only lab ledger's generated batch sequence—not MovieLens event time—defines authority: a greater accepted sequence replaces the pair, including historical corrections; older sequences are ignored. Persist event epoch and UTC timestamp as data, not as a watermark. Replays of the same accepted sequence must be idempotent. Absence means no deletion; any future delete requires an explicit tombstone/CDC contract. Full refresh resolves the same latest-sequence-per-key state and serves as the reconciliation oracle.

The installed adapter passed local probes for merge, append, delete+insert, composite keys, incremental predicates and retry after a failed merge. Merge is selected for upsert semantics; append is not key-idempotent and delete+insert does extra writes. A strict schema-change check produced type-drift errors for the adapter, so the lab uses explicit SQL casts and does not auto-sync schema changes; model-schema changes require reviewed full refresh. Do not promote this policy into serving ingestion without a trustworthy source sequence, explicit delete semantics, transactional retry policy and measured operational benefit.

## Stage 2B-7 isolation closeout (2026-11-29)

Retain the historical report that one earlier dbt build changed the canonical DuckDB file's bytes; the prior hash and command target trace were not recorded, so do not assert its exact cause or restore an unknown state. For verification, open canonical read-only, prepare a separate source database from immutable CSV inputs, copy the entire dbt project to a temporary directory, and write a profile with the explicit resolved disposable database path. Require `dbt debug` to confirm that path before building. A new run passed 90/90 nodes and read-only comparisons found exact source/model schema and logical-value parity, matching row counts and normalized view definitions; the canonical hash stayed stable during this run. Path validation rejects canonical aliases and all targets outside the disposable root before profile writes. This establishes current logical parity and a tested future guard, not historical byte-level preservation. No canonical replacement is permitted without separate approval.

## Stage 2C Airflow assessment (2026-11-29)

Keep Airflow as a separate learning lab, not serving infrastructure. Current official stable docs identify Apache Airflow 3.4.0, Python 3.11–3.14, POSIX runtime requirements, Windows use through WSL2 or Linux containers, and a 4 GB minimum memory recommendation; standalone local mode uses SQLite. The laptop's 8 GB RAM is enough only for a minimal sequential experiment with a small fixture and no concurrent heavy lab. `wsl --status` and `wsl --list --quiet` were attempted but returned access denied in this environment; WSL2 availability/configuration therefore remains unverified. Do not install Airflow, WSL2, Docker or dependencies until a separate approval. If approved, use the official constraints file in an isolated Linux venv and a bounded TaskFlow DAG that invokes existing preparation/dbt commands as subprocesses, with SQLite metadata, one active task, no credentials, and measured runtime/RAM/disk. Use Windows Task Scheduler or a small Python runner as operational alternatives while retaining Airflow for the DAG/retry/backfill learning objective. See the [read-only Airflow assessment](stage2_advanced_data_engineering.md#stage-2c-apache-airflow-read-only-assessment).

## Stage 2C-3 Linux Airflow runtime (2026-12-05)

Keep Airflow 3.4.0 in a scratch Python 3.12 venv, populated by the existing pip 24.0 targeting the venv with its `--python` option. This resolves missing ensurepip without a system package change. Use constrained base Airflow, dedicated SQLite metadata and LocalExecutor with one slot. For the bounded scheduler smoke, use an execution-only API on loopback, one DAG processor, and one scheduler with its log server disabled. [Lab setup and results](../experiments/data_engineering/airflow/README.md)

## Stage 2C-4 TaskFlow fixture boundary (2026-12-05)

Use a synthetic three-row CSV and standard-library transformations that can run independently of Airflow. The Airflow DAG passes paths and bounded summaries through XCom. A guarded scratch directory with stable filenames and atomic replacement makes repeated runs comparable without accumulating fixture artifacts. Keep fan-out and fan-in visible in the graph and run one task at a time on the two-core host. This stage introduces no app dependency or database connection. [TaskFlow lab](../experiments/data_engineering/airflow/README.md#stage-2c-4-taskflow-basics)

## Stage 2C-5 disposable orchestration (2026-12-05)

Run the pinned transformation tools in independent Linux venvs and copy the existing scripts and dbt project into a new run-scoped directory. Preserve Stage 2A and Stage 2B output guards, validate the exact dbt target before model writes, and retain v1.4-compatible DuckDB storage. For the three-row fixture, exclude only the canonical full-dataset count assertion after auditing all 80 tests. Keep the full data suite intact. Use the existing converter for both the validation gate and the retained Parquet step. Stage 2B keeps its internal temporary conversion, which avoids changing its validated interface. Run logical parity and resource measurements before considering any reduction in repeated work. [Stage 2C-5 runbook](../experiments/data_engineering/airflow/README.md#stage-2c-5-movieverse-pipeline)

## Stage 2C-6 bounded scheduling and recovery (2026-12-05)

Use explicit UTC daily data intervals for the three historical fixture dates. Keep the scheduling and recovery DAGs separate from the Stage 2C-5 pipeline and paused outside the lab. A rescheduling sensor uses the existing Airflow installation and releases the one executor slot while waiting. Normalize Airflow timestamp subclasses before validating interval boundaries. Use validated logical fingerprints and atomic create-once publication to distinguish an equivalent replay from a conflicting batch. Verify backfill completion and replay through the backfill association because Airflow can reuse a completed run ID.

For future reuse, the already ignored Airflow experiment `.venv/` under `/workspaces` can preserve the pinned venv. Its roughly 273 MiB consumes included storage, including while the Codespace is stopped. Keep metadata and artifacts disposable. No persistent migration or billing change is included in this stage. [Runtime and storage trade-off](../experiments/data_engineering/airflow/README.md#persistent-environment-option-for-future-stages)

## Stage 2C-7 local monitoring evidence (2026-12-05)

Keep monitoring in a separate synthetic DAG. Use Airflow task callbacks for local notices, fixed failure categories and summaries to avoid leaking error payloads, and documented CLI output for run and task-state reconciliation. Count each unmapped task instance once and count execution attempts separately from callback evidence. Treat a missing callback or notification as incomplete evidence. The disposable verification harness may cross-check SQLite read-only, while the report uses the supported CLI. Atomically publish complete recovery artifacts at a stable path after validation. This stage uses neither external delivery nor a monitoring stack.

Reuse the existing scratch venv while it is available. A persistent experiment `.venv/` is already ignored and would avoid reinstalls after scratch is cleared. The observed Stage 2C-6 install was 44.554 s and about 273 MiB, equivalent to roughly 0.29 GB-month if retained for a full month. Keep mutable runtime state disposable and check the base interpreter and pinned package set after a rebuild. No migration is included. [Monitoring and persistence runbook](../experiments/data_engineering/airflow/README.md#workspace-venv-trade-off)

## Stage 2C-8 closeout

Retain Airflow as a learning experiment. Use the measured single-host evidence for fixture correctness and bounded resource trade-offs, and keep application startup independent of the lab. Persist selected task and monitoring fields from available scratch evidence. Earlier runs whose scratch directories cleared retain their contemporary benchmark summaries. Keep generated SQLite, logs, and credentials out of Git. Prefer the existing ignored experiment venv location for repeated sessions only after a separate migration decision. Kafka Stage 2D remains a separately approved read-only assessment at closeout. [Checkpoint](learning/stage2c_checkpoint.md) · [Preserved evidence](benchmark_results/stage2c_evidence.md)

## Stage 2D-2 standalone KRaft broker (2026-12-05)

Use the SHA-512-verified Apache Kafka 4.4.0 binary distribution with the existing OpenJDK 25. A single loopback combined node keeps the development exercise independent from the application. Keep distinct disposable broker and metadata directories. A 512 MiB broker heap and smaller CLI heaps met the observed synthetic smoke requirements. Use the bundled tools and direct partition consumption for the first verification. Client-library integration, group behavior, and replay require later approval. An archive-only persistent cache could avoid repeat downloads, subject to a separate Git ignore and storage decision. No migration was performed. [Broker runbook](../experiments/data_engineering/kafka/README.md)

## Stage 2D-3 keyed event fixture (2026-12-06)

Use an application-validated, closed JSON v1 contract with the composite user/movie entity key. In the bounded CLI experiment, use synchronous publication and direct partition reads, then reconcile initial and final offsets, keys, exact payload bytes, and each partition's publication subsequence. Keep the fresh one-node broker isolated. Evaluate an archive-only verified cache separately, with an explicit Git ignore rule and storage allowance, to avoid restoring a cleared scratch distribution. No cache was created. [Event contract and observed assignments](../experiments/data_engineering/kafka/README.md#stage-2d-3-topics-partitions-and-synthetic-event-contract)

## Stage 2D-4 pinned Python Kafka client (2026-12-06)

Use `confluent-kafka==2.16.2` only in the ignored Kafka lab venv. Its CPython 3.12 Linux wheel bundles librdkafka, and the live broker experiment verified the delivery callback and polling APIs. Validate the full outgoing batch before creating the producer and distinguish local enqueue from broker acknowledgement. Use unique group IDs with auto-commit and auto-store disabled. Keep the commit and replay experiments separate. If repeated stops make Kafka restoration costly, prefer a separately approved archive-only ignored cache at about 0.135 GB-month over retaining both archive and extracted files. No binary cache was created. [Client comparison and cache assessment](../experiments/data_engineering/kafka/README.md#stage-2d-4-python-producers-and-consumers)

## Stage 2D-5 classic group coordination and explicit offsets (2026-12-06)

Use the classic group protocol and eager range assignor in this isolated lab so stable assignments and callback transitions can be compared with native CLI output. Disable automatic commits and storage. Advance explicit synchronous commits only after contiguous successful fixture processing, with one deliberately premature commit in a separate group. Calculate committed lag from watermarks and committed positions, and preserve missing commits as unknown. Keep the processing journal in memory and leave durable idempotent sinks and transactional recovery out of this stage. [Group and replay runbook](../experiments/data_engineering/kafka/README.md#stage-2d-5-consumer-groups-offsets-and-replay)

## Stage 2D-6 SQLite transaction and offset boundary (2026-12-06)

Bind one private SQLite database to a Kafka cluster and topic generation. Store accepted events by event ID and outcomes by partition and offset. Persist the outcome, any local rejection, and the contiguous partition frontier in one SQLite transaction. Then synchronously commit the Kafka next offset. A failure after the SQLite commit can cause redelivery, so repeat delivery checks preserve the original event and local rejection evidence. Separate event identity from the user/movie pair to retain legitimate rating updates. Use normalized event content excluding production time for duplicate detection and exact key/payload fingerprints for source-coordinate replay. [Runbook](../experiments/data_engineering/kafka/README.md#stage-2d-6--durable-sqlite-sink-and-recovery)

The live recovery run confirmed the boundary. After the abrupt exit, SQLite held offset 3's accepted outcome and Kafka still recorded next offset 3. Restart redelivered the event, preserved the existing accepted row and advanced the offset. The independent historical replay preserved the full SQLite dump. Keep the stop-on-error rule so a transient failure cannot skip an unresolved record. [Measured evidence](benchmarks.md#stage-2d-6-sqlite-sink-and-live-kafka-recovery)

## Stage 2D-7 historical identity and comparison design

Use source-order prefixes with stable event IDs derived from normalized MovieLens rows and a dataset identifier. Keep the historical UTC event time separate from the simulated production timestamp. Change only the Kafka offset commit threshold during the two-repetition comparison. Keep one SQLite transaction per record and use fresh topics, groups and sinks. An alternate policy that batches SQLite transactions would change durability and recovery behavior and needs its own comparison. [Runbook](../experiments/data_engineering/kafka/README.md#stage-2d-7--historical-movielens-streaming-benchmark)

The live run held the SQLite transaction policy constant. A batch size of 10 reduced median consumer time from 6.946 s to 5.686 s for this 1,000-record fixture. A batch size of 100 reduced commit time further, with nearly the same total consumer time. Use the measured replay window and latency needs to choose a commit policy. Keep a bounded retry for read-only coordinator lookup during startup, after the first smoke attempt encountered `NOT_COORDINATOR`. Commit failures still stop consumption. [Benchmark evidence](benchmarks.md#stage-2d-7-historical-movielens-streaming)

## Stage 2D-8 provisional Kafka commit policy

Use 10 records as the provisional starting point for future comparable lab runs. From the unrounded Stage 2D-7 medians, batch 10 improved durable throughput by **22.0%** and reduced consumer elapsed time by **18.1%** (1.260 s) relative to batch 1. Batch 100 improved throughput by **21.8%** and reduced elapsed time by **18.0%** (1.249 s) relative to batch 1. Batch 10 was only about **0.2%** faster in throughput than batch 100. Batch 100 can replay more durably handled work after interruption. These observations come from two repetitions per policy, a single broker and writer, and one SQLite transaction per record. The benchmark matrix and existing defaults are preserved. [Per-run evidence](benchmark_results/stage2d7_runtime.json)

## Stage 2E-2 base PySpark smoke design

Use a separately pinned Python 3.12 environment for PySpark 4.3.0 and Py4J 0.10.9.9. Reuse OpenJDK 25 and the jars bundled with PySpark. The smoke launches a 768 MiB JVM on two local threads and verifies loopback listener addresses, DataFrame and SQL results, and the actual Python worker executable. A workspace venv saves reinstalls but retains storage against the Codespaces allowance. Keep downloads and build artifacts in disposable scratch. [Runbook](../experiments/data_engineering/pyspark/README.md)

The approved workspace venv retained 515,391,488 bytes, about 0.515 GB-month for one full month. Keep the venv and recorded source hashes. The verified source archive, generated wheel and temporary build cache were removed after installation. No cache directory was added to the workspace. [Measured install and smoke](benchmarks.md#stage-2e-2-pyspark-installation-and-live-smoke)

## Stage 2E-3 explicit MovieLens schemas and bounded actions

Use Spark's typed fail-fast CSV reader and an independent strict Python CSV scan for shape, validity and reconciliation. The exercise reads the original files without repairing or writing them. It shows only ten ordered records or grouped counts at a time. Built-in expressions implement rating labels and UTC conversion. Reuse the Stage 2E-2 launcher, heap and parallelism, and reserve analytical joins and query tuning for later phases.

The Stage 2E-3 exercise reconciled the live Spark results. Keep the original Stage 2E-2 Spark settings and allow a bounded five-second listener teardown interval after child exit. The launcher still fails if any sampled lab port stays listening. The first live attempt demonstrated why a single immediate listener snapshot can fail despite subsequent closure. [Measured execution](benchmarks.md#stage-2e-3-movielens-dataframe-verification)

## Stage 2E-4 paired analytics and join grain

Use temporary views, built-in DataFrame expressions and a separate standard-library reference. Compare bounded ordered results at the same grain and retain zero counts with null means for unrated movies. Use Stage 2B-style trimmed, deduplicated genre tokens and the unclassified sentinel; keep genre counts separate from unique rating counts. Apply the Stage 2A minimum of 50 ratings and deterministic sort order to the ranked comparisons. Reuse the existing local Spark resources with a 180-second analytical deadline. Keep timing comparisons descriptive and DuckDB evidence historical when the isolated environment is absent.

The live three-way reconciliation passed for all fourteen queries. Retain the Stage 2A and 2B comparisons as historical semantic evidence. The analytical results matched the recorded movie ranking leaders and the genre bridge and fan-out totals. No DuckDB environment was installed or reused. [Timings and provenance](benchmarks.md#stage-2e-4-movielens-analytical-verification)

Keep the bounded descriptor-sampling retry for the process-exit race seen during the standalone smoke. Recheck group membership before retrying and fail if a live process remains inaccessible. This change affects only the launcher monitor. The successful analytical and MovieLens runs supplied the verification evidence without another execution.

## Stage 2E-5 isolate optimization settings and verify result equivalence

Scope AQE, broadcast, CSV pushdown and shuffle changes to individual experiments and restore effective settings afterward. Keep the existing heap, local task slots and baseline shuffle count. Use independent per-key totals to verify the grouped, joined and cached workloads. Keep the synthetic skew fixture separate from MovieLens. Capture public explain output and summarize Spark 4.3 task events locally. Measure cache materialization separately and release cached data. The scenario order and small sample size limit performance conclusions.

The live experiment retained the four-partition default. The single fixed-count comparison does not justify a tuning change. The final adaptive plan showed a coalesced shuffle read, both broadcast cases selected a broadcast hash join, and the controlled merge case selected sort-merge. The cached aggregates reconciled and the cache was released. CSV explain output listed pushed-filter candidates with both setting values, so the lab does not infer a physical CSV filtering effect from the plan alone. [Preserved evidence](benchmark_results/stage2e5_optimization.json)

## Stage 2E-6 equivalent queries and disposable Parquet layouts

Use Spark's bundled Parquet writer and footer metadata, keeping formats and codecs separate from canonical artifacts. Verify readbacks with bidirectional distributed multiset comparisons. Compare CSV and three two-file Parquet layouts with equivalent query semantics, one first observation and three rotated repetitions, four shuffle partitions, AQE disabled and no cache. Measure year-directory pruning and the 2/4/16-file Snappy layouts separately. Keep DuckDB and Windows findings historical.

The verified matrix retained three repetitions and one separate first observation per pair. Use the partition-directory filter and task counters as evidence of the selected 2017 scan. Keep scan-reported pushed-filter candidates separate from unverified row-group skipping and hardware I/O. The first integration attempt exposed a Hadoop path-escaping defect in footer inspection for `rating_year=YYYY`. Passing a Java URI corrected it. The later Parquet-only run supplied the recorded results. [Benchmark evidence](benchmark_results/stage2e6_parquet.json)

## Stage 2E-7 bounded file streaming and checkpoint compatibility

Use immutable local input batches, isolated checkpoints and append-only Parquet for durable examples. Keep validation evidence and bounded event-ID deduplication separate. Demonstrate update and complete output only through small, compatible diagnostics. Use a separate controlled event-time fixture so late events and state eviction can be checked against actual progress. Defer live Kafka integration since the file source covers this milestone and the connector would require extra JVM artifacts and concurrent services.

The live audit resumed the compatible checkpoint with the same query identity, read only newly published files, and preserved its output on the no-input restart. The window queries observed watermark drops and state cleanup. The deduplication query classified all three suppressed records as duplicate-ID drops, including the old repeat. Keep those operator-level results distinct. No live Kafka integration was performed. [Measured query progress](benchmark_results/stage2e7_streaming.json)

## Stage 2E-8 retain PySpark as an isolated lab

Keep the pinned workspace venv and check included allowance before restoration or live execution. Preserve only sanitized results in Git. Retain the local execution, format and checkpoint findings at their measured scope. Graceful file-query restart does not establish abrupt-crash recovery or permanent idempotency. Kafka–Spark integration remains deferred. The next Stage 2F review can assess whether any lab addresses a concrete application requirement. [PySpark checkpoint](learning/stage2e_checkpoint.md)

## Stage 2F retain the modular monolith and keep learning tools isolated

Retain PostgreSQL, SQLAlchemy, Alembic and the guarded Python ETL for their current serving, schema or ingestion responsibilities. Retain Parquet, DuckDB, dbt, Airflow, Kafka, PySpark and Structured Streaming as verified labs. Defer Kafka–Spark and production topology until a demonstrated need and separate approval. The isolated learning acceptance is complete. Establish a Linux regression baseline before changing inference, startup or serving. Isolated offline Stage 3 experiments may be proposed separately without application changes. [Disposition and current-state diagram](architecture/STAGE2_BOUNDARIES.md) · [Regression gate and deferred work](stage2_reproducibility.md)

### Stage 3A — Freeze a global ranking protocol

Use one global training snapshot for both validation and test, with ties assigned to the later partition. The evaluation measures future top-K ranking for users with at least five prior interactions and reachable positive labels. Eligibility and unreachable positives are reported alongside the scores. Candidate availability is approximated by train observations because MovieLens does not establish historical release and availability dates for every title. The sparse full-catalog cosine adapter remains an offline experiment. The intended-runtime Linux core regression remains required before changing inference or startup. [Protocol and reproduction](../experiments/ml_engineering/README.md)

The frozen ranking run is the Stage 3A reference. Popularity had higher test NDCG@10 than the cosine adapter (0.0676 versus 0.0071), and only nine test users qualified. Preserve the protocol and report coverage when comparing later experiments. [Ranking evidence](benchmark_results/stage3a_baseline.md)

### Stage 3B — Version entity snapshots with a fixed temporal reference

Use standard-library JSON and hashed manifests for offline snapshots. Compute user and movie statistics strictly from the frozen training partition. Keep retrospective title and genre metadata separate because historical visibility is unverified. Export nulls for missing observed values and document post-cutoff use. Interaction-level model training requires a separate point-in-time contract. [Feature provenance and cold-start rules](stage3b_feature_contracts.md)

The full MovieLens verification confirmed equal canonical artifact bytes over two runs and independently reconciled the 70,585 training interactions. Use the dataset and feature fingerprints as the Stage 3C input checks. [Verification evidence](benchmark_results/stage3b_features.json)

### Stage 3C — Train sparse baselines against frozen inputs

Build the rating matrix directly as canonical CSR, retain the Stage 3A ranking and metric code, and verify Stage 3B features without consuming them. Compare complete logical results and rankings in the same environment. Keep model identity separate from timing and execution metadata. [Training and provenance contract](stage3c_training.md)

Two full training runs verified identical logical identity, exact Stage 3A regression and independently reconciled sparse state. Stage 3D may use the verified report schema as the input to a local ledger. [Training evidence](benchmark_results/stage3c_training.json)

### Stage 3D — Keep run tracking local and separate from model promotion

Use a versioned SQLite ledger in private scratch for transactions and indexed queries. Preserve validated reports and execution IDs, sanitize failures, and compare only matching evaluation contracts. Defer MLflow until a shared tracking service or stronger artifact-management requirements justify its added operational scope. [Architecture and assessment](stage3d_ledger.md)

Historical import verification retained both original execution IDs and report hashes. UTC timestamps remain null because the source reports did not record them. Stage 3E can use the verified logical model identity as its artifact lineage key. [Ledger evidence](benchmark_results/stage3d_ledger.json)

### Stage 3E — Keep offline model state data-only

Publish canonical JSON with bounded numeric NPY files and verify trusted manifest and model fingerprints before reconstruction. Derive popularity and history from CSR and preserve source execution identity separately. Exact runtime compatibility applies to the offline lab. Registry and serving remain separate gates. [Artifact contract](stage3e_artifacts.md)

Full MovieLens verification bound the artifact to a new originating report and reproduced ranking signatures without raw data or database access during the artifact-only call. Preserve that provenance separately from historical runs and future promotion decisions. [Full verification](benchmark_results/stage3e_artifacts_full.json)

### Stage 3F — Separate approval from the local active alias

Use SQLite for immutable version and event records and a single revisioned alias. Reference the exact private artifact and revalidate it on resolution and transition. Pin the reproducibility contract and require a trusted parity receipt plus explicit local approval. Keep recommendation-quality selection and serving integration in later approved work. [Registry policy](stage3f_registry.md)

The full MovieLens activation was scoped only to the disposable offline alias. The exact package was referenced without copying and the registry preserved the verified originating report and working-source fingerprint. Synthetic packages remain the multi-version rollback evidence. [Full verification](benchmark_results/stage3f_registry_full.json)

### Stage 3G-1 — Resolve Linux core dependencies in disposable isolation

Use the host Python 3.12.3 interpreter with a private venv and the existing pip target-interpreter bootstrap. Retain platform-specific wheel hashes in evidence and leave existing dependency declarations intact. Gate application regression on dependency checks and a bounded TestClient lifespan smoke test. [Proposal](stage3g_linux_core.md)

Keep the Linux serving gate open. A verified installation and import check do not establish TestClient or application lifecycle compatibility. The Python 3.12 smoke reproduced a portal wait with no established root cause. [Linux core attempt](stage3g_linux_core.md#observed-installation-and-gate-decision)

### Stage 3G-2 — Verify core behavior in a guarded local context

Permit local socket-pair wakeups in the specifically authorized test process while retaining a process-scoped inherited filter for IP sockets and connect, Python DNS checks, and PostgreSQL connection guards. The resulting regression closes the pinned Linux SQLite/mock gate. Keep serving artifact compatibility, production endpoint parity, and live PostgreSQL verification as separate decisions. [Regression evidence](benchmark_results/stage3g2_linux312_regression.json)

### Stage 3G-3 · Preserve startup fitting while assessing artifact parity

Keep current startup fitting as the reference and operating design. A proposed isolated Python 3.12 item-similarity package needs a distinct contract, source execution, manifest identity and parity receipt. The offline personalized ranking artifact and registry alias remain scoped to offline reproducibility. Startup failure policy, fallback and serving activation require separate approval. [Serving audit and decision gate](stage3g3_serving_audit.md)

### Stage 3G-4 · Dedicated item artifact and persistent development environment

The isolated item-similarity prototype persists raw CSR and exact mappings under its own versioned contract. A numeric restore explicitly rebuilds the original estimator. The pinned development environment persists in a dedicated ignored directory to avoid repeated wheel downloads. [Runbook](stage3g4_item_artifact.md)

### Stage 3G-4 · Full-source model parity accepted

The Python 3.12 item-similarity package reproduced the existing estimator’s full-source predictions on the frozen selection. Keep startup fitting as the operational design pending HTTP and lifespan parity, controlled serving measurements and explicit integration approval. [Runbook](stage3g4_item_artifact.md)

### Stage 3G-5 · Endpoint parity accepted in isolation

Identical SQLite fixtures verified both model paths through the existing HTTP route. The tested artifact injection and original startup lifespan were exercised separately. An explicit serving opt-in, trusted manifest configuration and rollback require Stage 3G-6 approval. [Runbook](stage3g5_item_http_parity.md)

### Stage 3G-6 · Explicit artifact initialization and snapshot verification

Retain fit as the default and allow a trusted v2 artifact only through explicit configuration. Artifact mode verifies the actual persisted interaction snapshot and fails startup if validation fails. Preserve the old loader bytes and parent identity. Rollback uses an explicit configuration switch and restart. [Runbook](stage3g6_serving_integration.md)

### Stage 3G-7 · Artifact lifetime and restart behavior

Preserve the loaded in-memory model until process restart. Database readiness remains required. Artifact-mode restart fails closed if the trusted package is no longer available. Restore valid inputs or deliberately restart in fit mode. [Verified recovery behavior](stage3g7_serving_reliability.md)

### Stage 3G-8 · Fit default and optional verified artifact

Keep the default fit path and explicit artifact configuration. The matched SQLite runs showed lower median artifact startup but one slower artifact pair and higher pooled rated request latency. Keep rollback restart-based and defer optimization. [Results and limitations](stage3g8_rollback_benchmark.md)

### Stage 3G-9 · Serving closeout

Preserve default fit, opt-in artifact verification, fail-closed startup, database readiness and explicit restart rollback. Accept isolated application verification and keep deployment approval separate. The three local benchmark pairs do not justify changing defaults or relaxing integrity checks. [Closeout and rollout gates](stage3g_serving_closeout.md)

### Stage 3H-1 · Separate regression lanes by runtime and trust

Plan guarded core and synthetic serving lanes on shared 3.12 pins with separate subprocesses. Keep offline ML on its own runtime and require explicit approval for full-data, live PostgreSQL and lab execution. CI execution remains gated. [Design](stage3h1_testing_ci_plan.md)

### Stage 3H-2 · Reuse local testing policy in future CI

Keep selection, dependency identity, skip policy and sanitized reports in the same local runner. Confirm the supported execution context before using it for TestClient. [Runner](stage3h2_local_runner.md)

### Stage 3H-2R · Dedicated offline ML runtime

Use the dedicated offline ML venv with the verified Linux wheel lock. Keep site-package inheritance disabled and retain the independent core and serving environment. Hosted CI requires separate verification. [Provisioning](stage3h2_local_runner.md#reproduce-provisioning-after-separate-approval)

### Stage 3H-3 · Protect offline contract boundaries with synthetic cases

Keep existing evaluator, artifact, registry and serving behavior. Add only cases that distinguish currently uncovered valid and rejected boundaries. Retain core and serving evidence and test the affected offline lane after allowance confirmation. [Coverage audit](stage3h3_ml_regression.md)

### Stage 3H-3 · Reconcile regression membership

Compare the new offline selection against the retained 112 node labels plus the exact five focused labels. A substituted case could preserve the total while losing coverage. Keep the focused selection process-local and preserve the standard offline selector, guard and prior reports. Core and synthetic serving paths are unchanged. [Procedure](stage3h3_ml_regression.md#guarded-focused-reproduction)
