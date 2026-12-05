# Stage 2C learning checkpoint

MovieVerse needed a way to practice orchestration, scheduled recovery, and monitoring around its existing data workflows. The isolated Airflow lab demonstrates those behaviors while the serving application and its dependencies stay separate.

## Airflow fundamentals

An Airflow **DAG** is a directed acyclic graph of tasks. The edges point from prerequisites to their dependents. An operator is a reusable implementation of a task. TaskFlow's `@task` wraps a Python callable as a task and lets its return value express a dependency. The **scheduler** decides when a run and its tasks are eligible. **LocalExecutor** launches task workers on the same machine. The **metadata database** records operational state, attempts, and XCom; this experiment uses disposable SQLite. The application database has no role in the lab.

The initial TaskFlow lab fans out from validation to aggregation and quality checks, then fans in at publication. XCom carries paths, counts, and small metadata. A path is useful only if the downstream worker can access that file. Large datasets belong in files or a database, where they can be read independently of Airflow's metadata lifecycle.

```mermaid
flowchart LR
    CLI[Manual trigger or timetable] --> Scheduler
    Scheduler --> Executor[LocalExecutor]
    Scheduler <--> Metadata[(Scratch SQLite)]
    Executor --> Tasks[TaskFlow tasks]
    Tasks --> Artifacts[Scratch artifacts]
    Tasks --> Events[Local callback evidence]
```

## MovieVerse pipeline and portability

Airflow coordinates run state and dependencies. DuckDB validates, reads, and transforms local data. dbt organizes analytical SQL models and data tests. CSV-to-Parquet is an ETL path with typed output. The dbt segment is ELT because it transforms rows already loaded into DuckDB.

```mermaid
flowchart TD
    A[Verify source fingerprints] --> B[Validate source]
    B --> C[Convert to Parquet]
    C --> P[Retained Parquet evidence]
    C --> D[Prepare disposable DuckDB from the same verified CSVs]
    D --> E[Run dbt models]
    E --> F[Run dbt data tests]
    F --> G[Reconcile readback and write report]
```

The retained Parquet files are evidence of Stage 2A conversion. Stage 2B's existing source preparer independently creates its own temporary Parquet from the validated CSVs. It loads those temporary files into v1.4-compatible DuckDB source relations. The report compares source counts to actual model readback and records logical fingerprints. This design preserves the existing interfaces and repeats some conversion work. A future optimization could reuse one retained conversion if an approved interface verifies identical types, hashes, and rows.

The wrapper copies the existing Stage 2A and Stage 2B project structure into each run's scratch directory. It uses absolute Python and dbt executable paths, argument lists, a minimal subprocess environment, an explicit DuckDB profile, and a confirmed `dbt debug` target before model writes. On Linux the entry point is `bin/dbt`; some historical Windows helpers use `Scripts/dbt.exe`. The copied project keeps the existing output guards. Each run owns its data database, profile, Parquet, and logs. SQLite holds only Airflow metadata. The fixture omits only the full-data count test after the audit of all 80 canonical tests; the full run executes all 80.

## Scheduling and recovery

`0 0 * * *` means daily at midnight. An explicit UTC data-interval timetable represents contiguous daily windows. A run's logical date identifies the interval start; the task may run much later. A manual run can have no interval, and the synthetic lab can select a batch explicitly. Catchup fills missed scheduled intervals when a DAG is activated. A backfill explicitly selects a historical range and a replay policy. The exercise used a three-day horizon and one active run. Airflow can reuse the run ID when reprocessing a completed interval, so check the backfill association and attempt.

A rescheduling sensor releases its worker slot between checks. Poke mode keeps a worker occupied while it waits. The lab's sensor timeout bounds its wait for the file; the task execution timeout applies per execution. Retry delays schedule the next attempt, with additional latency from scheduler and worker activity. The publication task uses success-based dependencies; the diagnostic uses a failure trigger rule for upstream sensor and transformation errors.

The output key is the interval date, while the run ID identifies an orchestration execution. Validated logical records are fingerprinted. A complete temporary file is linked atomically into the output path, an equivalent retry or replay preserves it, and conflicting content is rejected. A task that fails before final publication leaves no partial visible output. A stable filename alone would not establish idempotency if payloads, duplicates, or partial effects were unchecked.

## Monitoring and operations

Structured logs correlate events using DAG, run, task, and attempt fields. Metrics aggregate those observations with explicit denominators. Observability uses those signals to explain unfamiliar behavior; monitoring watches known failure or resource conditions. A trace links work across components, although this lab uses correlation IDs and local evidence rather than a tracing backend.

Airflow task callbacks produce local success, retry, and failure notifications. Their summaries use controlled categories so exception text and input payloads stay out of notification files. The report reconciles documented CLI state snapshots with callback records. One task instance can execute multiple attempts, and blocked instances have no attempts. A missing callback or notification is a reconciliation error. To diagnose a failure, inspect the dependency state first, then the specific attempt and its logs, then verify recovery with durable output. Successful publication after an interrupted run is one recovery observation.

An **SLO** is a target, such as a batch delivery time and success percentage. An **SLA** is an agreement that can include consequences for missing service commitments. Airflow 3 removed legacy SLA callbacks and provides Deadline Alerts. A deadline is separate from the per-attempt execution timeout. **MTTR** averages recovery intervals over a defined incident population. The measured synthetic recovery interval was **13.073 s** from the interrupted run's end to the corrected run's end. That single observation does not establish an operational MTTR.

## File map and reproducibility

| File | Responsibility |
|---|---|
| [Airflow launcher](../../experiments/data_engineering/airflow/airflow-lab) | Clears inherited environment, points to the disposable SQLite file and scratch bundle, and constrains local execution. |
| [Smoke DAG](../../experiments/data_engineering/airflow/smoke_dag.py) and [TaskFlow basics](../../experiments/data_engineering/airflow/movieverse_taskflow_basics.py) | Environment smoke and small fan-out/fan-in DAG. |
| [Data DAG](../../experiments/data_engineering/airflow/movieverse_data_pipeline.py), [pipeline steps](../../experiments/data_engineering/airflow/pipeline_steps.py), [readback](../../experiments/data_engineering/airflow/pipeline_readback.py) | Seven-task orchestration, subprocess boundaries, and analytical readback. |
| [Scheduled DAGs](../../experiments/data_engineering/airflow/movieverse_scheduled_batches.py) and [batch helpers](../../experiments/data_engineering/airflow/scheduled_batches.py) | Sensors, retries, timeouts, catchup, backfill, and create-once publication. |
| [Monitoring DAG](../../experiments/data_engineering/airflow/movieverse_monitoring_lab.py), [evidence](../../experiments/data_engineering/airflow/monitoring_evidence.py), [inspector](../../experiments/data_engineering/airflow/inspect_monitoring.py) | Local notifications and operational report reconciliation. |

The [Airflow runbook](../../experiments/data_engineering/airflow/README.md) has executable setup and test instructions, operating diagnostics, and rollback. It uses system pip to populate an isolated Python 3.12 venv created with `--without-pip`, and pins Airflow 3.4.0 using Apache's release constraints. Use explicit scratch metadata, one active task, loopback-only execution API, and foreground services stopped at the end. Keep the lab output private, and avoid printing raw service startup logs where authentication output may be present. A future persistent ignored venv can reduce reinstalls but continues consuming included storage while the Codespace is stopped. If approved, build it at its final path, verify Python after rebuilds, and leave mutable run state in scratch.

## Benchmarks, limitations and evidence

- The full scheduled MovieVerse run processed 9,742 movies and 100,836 ratings through ten models and 80 canonical tests. It took 27.272 s with 1,081.4 MiB peak sampled process-tree RSS.
- The three-interval historical backfill took 28.80 s. The completed replay preserved published content. The conflict check rejected altered content.
- Monitoring reconciled eight runs, 24 task instances, 21 attempts and 21 local notifications. The corrected run produced one recovery artifact with three ratings totaling 12.
- These are small, single-host measurements. SQLite, single-worker execution, local notifications, and loopback services establish lab behavior. They do not establish production capacity, availability, parallel execution characteristics, or PostgreSQL parity. Early scratch evidence was cleared, so those stages are represented by contemporaneous summaries.

See [preserved evidence](../benchmark_results/stage2c_evidence.md) and [benchmark methods](../benchmarks.md#stage-2c-3-codespaces-airflow-smoke). The code and evidence establish implementation completion. Personal mastery requires reproducing outcomes independently and explaining failure modes without the runbook.

## Interview and independent practice

| Question | Concise answer |
|---|---|
| Why use Airflow around dbt? | Airflow coordinates validation, files, and execution state. dbt models and tests relationships inside the analytical layer. |
| Why keep rows out of XCom? | The control-plane database should hold small dependency metadata; the workload data should stay in its own storage. |
| Why is logical date different from task start? | It identifies the input interval. The scheduler can process that interval later. |
| What distinguishes catchup from backfill? | Catchup comes from the schedule. Backfill is an explicit historical request with its own active-run and replay options. |
| How do you prove a retry was safe? | Reprocess the same logical identity and compare durable output and duplicate counts. A successful task status is only one piece of evidence. |
| Why can task instance and attempt counts differ? | Retried tasks have multiple attempts. Blocked tasks have none. |

- Build a new fan-out branch that checks per-user counts in a synthetic fixture. Predict and confirm the graph and XCom sizes.
- Remove an input in disposable storage and trace the sensor state, task blocking, and callback evidence. Then restore it and reconcile one output.
- Replay a completed date with changed data in scratch. Explain where the conflict is detected and prove the published hash is unchanged.
- Remove a copy of a notification artifact and verify that the inspector refuses an incomplete report. Identify the native logs that locate the missing callback.
- Diagnose a copied project pointing at the wrong DuckDB file by checking the profile and debug target before any model runs.

Evidence-based resume examples, scoped to this implementation:

- Orchestrated a seven-task Airflow learning pipeline over 100,836 rating records and verified ten analytical models with 80 dbt data tests in disposable storage.
- Verified a three-interval historical backfill and idempotent replay, including rejected conflicting content.
- Reconciled 21 local notifications against 21 attempts across 24 task instances and demonstrated one safe recovery after interrupted publication.

## Linux application regression assessment

The closeout ran the Airflow tests in their own venv, and separately under system Python to exercise optional dependency skips. This is separate from application regression. The existing core evidence remains the Windows record in the [progress log](../progress.md#stage-2b-7-isolation-verification-and-closeout).

A Linux core run is practical with a separate Python 3.12.3 venv and binary packages for the data stack and PostgreSQL client. The current system Python lacks pytest, SQLAlchemy, pandas, and psycopg. The Airflow venv is reserved for the lab and is not a substitute. The core requirements include native packages such as NumPy, SciPy, scikit-learn, and `psycopg[binary]`. Linux resolution must account for different Uvicorn transitive dependencies and platform markers. `constraints-tested-py312-win.txt` is a Windows-tested baseline, not a Linux lock. Alembic is optional via the separate migration requirements, and the migration tests skip when it is absent. The Airflow and DuckDB experiment dependencies remain optional for a core install.

A follow-up Linux run should install the existing core requirements in an authorized scratch venv, record the actual resolved versions, and run `pip check`. Collect and run `python -B -m pytest -p no:cacheprovider tests` under a clean environment with the PostgreSQL integration flag and test URL unset. The core `conftest.py` sets a deliberately unreachable loopback URL for app import, and application test fixtures override storage with in-memory SQLite. Preserve and report guard-related skips. Linux SQLite success cannot establish PostgreSQL integration compatibility.
