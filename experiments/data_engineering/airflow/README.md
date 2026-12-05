# Stage 2C-3 Airflow installation smoke test

This lab verifies that Airflow can install, parse a DAG, and execute a deterministic task on a two-core Linux Codespace. The scratch SQLite database holds Airflow metadata. The smoke DAG sums three in-memory fixture ratings and returns a count of 3 and a sum of 12. It needs no MovieLens file, application import, or database credential.

Airflow 3.4.0 is Apache-2.0 licensed. A Python subprocess runner is a lighter local alternative for running commands. This lab uses Airflow to practice scheduler, executor, metadata, and task lifecycle behavior. Airflow supports Linux directly and runs on Windows through WSL2 or Linux containers. The version pin and matching official constraints keep the install reproducible. See [Airflow's PyPI installation guide](https://airflow.apache.org/docs/apache-airflow/3.4.0/installation/installing-from-pypi.html).

## Reproduce on Linux

Confirm included Codespaces compute and storage before starting. From the repository root, use Bash and an existing Python 3.12 with pip. The tested Ubuntu interpreter had pip 24.0 and lacked ensurepip. Pip's `--python` option targets the new venv from outside it, so the venv does not need its own pip.

```bash
umask 077
lab=$(mktemp -d /tmp/movieverse-airflow-XXXXXX)
mkdir -p "$lab"/{home,dags,logs}
cp experiments/data_engineering/airflow/airflow-lab "$lab/airflow-lab"
cp experiments/data_engineering/airflow/smoke_dag.py "$lab/dags/movieverse_environment_smoke.py"
chmod 700 "$lab/airflow-lab"
/usr/bin/python3.12 -m venv --without-pip "$lab/venv"
env -u PYTHONPATH -u PYTHONHOME /usr/bin/python3.12 -m pip --isolated \
  --python "$lab/venv/bin/python" install --no-cache-dir --disable-pip-version-check \
  --index-url https://pypi.org/simple \
  --constraint https://raw.githubusercontent.com/apache/airflow/constraints-3.4.0/constraints-3.12.txt \
  apache-airflow==3.4.0
/usr/bin/python3.12 -m pip --isolated --python "$lab/venv/bin/python" check
"$lab/airflow-lab" version
"$lab/airflow-lab" config get-value database sql_alchemy_conn
"$lab/airflow-lab" config get-value core executor
"$lab/airflow-lab" config get-value core parallelism
"$lab/airflow-lab" config get-value core max_active_tasks_per_dag
"$lab/airflow-lab" config get-value core max_active_runs_per_dag
"$lab/airflow-lab" config get-value core load_examples
```

Proceed only if the metadata URL is exactly `sqlite:///$lab/home/metadata.db` after substituting the absolute path. The executor must be LocalExecutor, the three limits must each be 1, and example loading must be false. The launcher clears the inherited environment and selects dedicated DAG and log directories.

```bash
"$lab/airflow-lab" db migrate
"$lab/airflow-lab" db check
"$lab/airflow-lab" dags test movieverse_environment_smoke
"$lab/airflow-lab" dags list-import-errors --output json
```

For the scheduler check, run the three service commands in separate foreground terminals with the same `lab` path. Use a free loopback port and update both port references in the scratch launcher if 18780 is occupied. Keep port forwarding disabled.

```bash
"$lab/airflow-lab" api-server --apps execution --host 127.0.0.1 --port 18780 --workers 1
"$lab/airflow-lab" dag-processor
"$lab/airflow-lab" scheduler --skip-serve-logs
```

Once the DAG is listed, unpause and trigger it. Check its final state with `dags list-runs`.

```bash
"$lab/airflow-lab" dags unpause movieverse_environment_smoke
"$lab/airflow-lab" dags trigger --run-id manual__codespace_scheduler_smoke movieverse_environment_smoke
"$lab/airflow-lab" dags list-runs movieverse_environment_smoke
```

Stop each foreground service with Ctrl+C. Check that its process is gone and that loopback port 18780 is closed. This setup uses explicit paths so no venv activation is needed. Preserve the diagnostic logs after a failure. The disposable root printed by `mktemp` contains the venv, metadata, and logs. Obtain approval before deleting that root during rollback. Recheck the raw-file SHA-256 values and Git status afterward.

Interview prompts include why SQLite is suitable for local metadata, how a scheduler test differs from `dags test`, and how executor parallelism affects memory. Any resume claim should cite the measured runtime and fixture scope.

## Verified Codespaces results — 2026-12-05

Ubuntu 24.04.5, x86-64, two logical CPUs, Python 3.12.3, and SQLite 3.45.1. Airflow reported 3.4.0, with 132 installed distributions including Airflow itself. The base install resolved five transitive provider distributions (standard, SMTP, common SQL, common compat, and common I/O). The targeted pip check found no broken requirements.

- `db migrate` and `db check` passed for the explicit scratch SQLite URL. All executor and concurrency settings matched the launcher.
- `dags list-import-errors --output json` returned `[]`. The local test completed with DAG state `success` and a duration of 6.010 seconds in Airflow metadata.
- The scheduler run `manual__codespace_scheduler_smoke` finished with DAG and task state `success`. LocalExecutor returned 3 ratings with a sum of 12. It took 7.009 seconds from recorded DAG start to finish, and 10.95 seconds from invoking the trigger command to observing success.
- The original sandbox blocked package downloads and loopback sockets. The local test timed out in that sandbox and left a running record that occupied the scheduler's only active-run slot in the first scheduler retry. The successful scheduler retry used fresh scratch metadata and an execution-only loopback API. The lab's processes and both checked ports were clear after shutdown.
- The scratch root is `/tmp/movieverse-airflow-1Y2p1l`. Its original `home` and `scheduler-clean/home` contain separate SQLite files. The first API launch generated a disposable admin password that appeared in diagnostic output. Keep that original scratch API stopped and use a fresh scratch root for future reproduction.
- Both raw CSV hashes matched the Linux baseline. The lab used only scratch SQLite and in-memory fixture values. The core application, dependency specifications, and prior experiment files were outside the test. Clean Linux application installation and pytest remain separate work. Existing Windows test results remain historical evidence.

Resource measurements and sampling method are in the [benchmark ledger](../../../docs/benchmarks.md#stage-2c-3-codespaces-airflow-smoke).

## Stage 2C-4 TaskFlow basics

Airflow coordinates when work runs and records what happened. This lab uses three synthetic MovieLens-style ratings. A **task** is one unit of work, such as validating a CSV. A **DAG** is the whole dependency graph. Its edges point from upstream work to downstream work, and no chain can loop back to its starting task.

```text
extract_ratings → validate_ratings ─┬→ aggregate_ratings ─┐
                                   └→ check_quality ─────┴→ generate_report
```

Validation **fans out** to aggregation and quality checks. Those branches **fan in** at the report, which requires both to succeed. The one-task limit means the branches can become eligible independently while still running one at a time. The DAG declares a UTC start date, no automatic schedule, and disabled catchup. The `report_label` DAG parameter changes the label in the JSON report.

An **operator** defines work that Airflow can run. A TaskFlow `@task` wraps a Python function as an Airflow task and lets its return value express a dependency. For example, the extraction path becomes the validation task's input. Airflow stores those return values in **XCom**. Here, XCom carries two artifact paths and small count or quality dictionaries. The CSV stays in scratch storage. Large values in XCom increase metadata storage and serialization cost.

The **scheduler** decides which tasks are eligible. The **executor** runs them. LocalExecutor starts workers on the same machine. The **metadata database** records run state, task state, and XComs. This lab uses disposable SQLite for that state. A run's **logical date** identifies its data interval or logical reference when one is assigned. It is separate from when a worker actually starts. A manual Airflow 3 run can have no logical date.

Direct execution calls the fixture functions with normal Python arguments. DAG execution adds Airflow's dependency handling, state, parameter context, and logs. Keeping parsing and aggregation independently callable makes it possible to test bad inputs quickly. An idempotent rerun overwrites the same two scratch artifacts atomically and gets equivalent results for the same data and label.

### Run independently

Use the venv verified in Stage 2C-3. Start with fresh metadata and scratch paths. The lab wrapper clears the inherited environment, supplies the scratch root to tasks, and keeps logs and SQLite inside that root. Do not reuse the previous smoke-test home.

```bash
source_lab=/tmp/movieverse-airflow-1Y2p1l
experiment=experiments/data_engineering/airflow
umask 077
lab=$(mktemp -d /tmp/movieverse-taskflow-XXXXXX)
mkdir "$lab"/{home,dags,logs,output}
ln -s "$source_lab/venv" "$lab/venv"
cp "$experiment"/{movieverse_taskflow_basics.py,taskflow_fixture.py} "$lab/dags/"
install -m 700 "$experiment/airflow-lab" "$lab/airflow-lab"
AIRFLOW_HOME="$lab/home" "$lab/venv/bin/python" -B -m unittest discover -s "$experiment" -p test_taskflow_basics.py
test "$("$lab/airflow-lab" config get-value database sql_alchemy_conn)" = "sqlite:///$lab/home/metadata.db"
"$lab/airflow-lab" db migrate
"$lab/airflow-lab" dags list-import-errors --local --output json
"$lab/airflow-lab" dags list --local
"$lab/airflow-lab" tasks test movieverse_taskflow_basics extract_ratings
"$lab/airflow-lab" dags test --conf '{"report_label":"synthetic"}' movieverse_taskflow_basics
cat "$lab/output/report.json"
```

Expected results are three ratings, sum 12, average 4, and zero missing values and duplicate keys. To run the transformations independently, use `PYTHONPATH="$experiment" python3.12 -B -c 'from pathlib import Path; import sys; from taskflow_fixture import run_fixture; print(run_fixture(Path(sys.argv[1])))' "$lab"`. Repeat each flow with the same label and compare report bytes. Use the foreground scheduler commands and shutdown procedure above with the new DAG ID for a scheduler check.

### Interview prompts and exercises

- **Will both branches run at the same time?** The graph makes both eligible once validation succeeds. The executor's one-slot setting permits one at a time.
- **Why pass a path through XCom?** A path is small. The data file stays in storage the tasks can access.
- **What happens if the same run is replayed?** Fixed artifact names and atomic replacement give equivalent outputs without appending duplicates.
- **How do you test without a scheduler?** Call the fixture functions with temporary files, then use `dags test` to check Airflow wiring locally.
- Add a fourth synthetic rating and update aggregate expectations. Run just the fixture tests.
- Add an intentional duplicate to a disposable CSV and show which validation step rejects it. Use a copy of the lab fixture for the exercise.
- Trigger the DAG with a different `report_label`. Compare the metadata and aggregates with the default report.

### Verified results — 2026-12-05

Reused the Stage 2C-3 Airflow 3.4.0 venv on Python 3.12.3. All seven focused tests passed in the venv. System Python ran six fixture tests and skipped the optional DAG test. Airflow CLI discovery initially could not import the adjacent fixture helper. The launcher now explicitly adds the scratch DAG directory to its Python import path. Discovery then listed the expected DAG, reported zero import errors, and listed all five tasks.

`tasks test` passed for extraction. Two local `dags test` runs and one scheduler-driven run passed. Each DAG run recorded five successful task instances and five XCom return values: three artifact-path entries (including the repeated CSV path) and two summary dictionaries. The JSON report was byte-identical across the two local runs, the scheduler run, and direct Python execution with the same label. Each output directory contained only the 53-byte CSV and 169-byte JSON report.

The local runs used `/tmp/movieverse-taskflow-OD1NDx`. The scheduler run used separate metadata and outputs at `/tmp/movieverse-taskflow-7yWPk5`, with the shared venv linked into both scratch roots. For a scheduler reproduction, trigger the DAG with `--conf '{"report_label":"stage-2c-4"}'` and use the execution-only API. Allow the worker and DAG processor to finish graceful shutdown before checking the process list. A follow-up check found no lab processes or listeners on ports 18780 and 18793. See the [benchmark ledger](../../../docs/benchmarks.md#stage-2c-4-taskflow-fixture-runs) for observed resource use and durations.

The core application suite was outside this milestone. The Windows checks in the progress log remain historical. A measured resume claim can describe the verified five-task graph, byte-identical replay, and sampled scheduler footprint for this three-row fixture. Production-scale throughput remains unmeasured.

## Stage 2C-5 MovieVerse pipeline

`movieverse_data_pipeline` is a manual seven-task DAG. It verifies input fingerprints, validates CSVs, writes typed Parquet, prepares a disposable DuckDB database, runs dbt models, gates the results with dbt tests, and writes a JSON report. One active task and one active run keep the memory footprint bounded. The default `dataset` is `fixture`. Use `full` for the tracked MovieLens dataset.

Airflow **orchestrates** the work and records which steps succeeded. DuckDB reads, validates, and transforms the local data. dbt describes dependencies between SQL models and checks their outputs. The CSV-to-Parquet step is ETL because it validates and types records before writing the destination. The dbt segment is ELT because it transforms rows after they are loaded into DuckDB. Airflow connects these stages using subprocess argument lists and bounded XCom summaries. SQLite holds orchestration state while a separate DuckDB file holds analytical data.

The pipeline copies the existing Stage 2A and Stage 2B entry points and dbt project into each run directory. This preserves their relative layout and existing output guards on Linux. Database preparation reuses Stage 2B's internal, temporary conversion and v1.4-compatible storage. Source validation also uses Stage 2A's temporary conversion, then the separate Parquet task retains the validated files. This repeats inexpensive work on the bounded input and gives each task a clear contract. The retained Parquet files are evidence artifacts. Stage 2B produces its own temporary Parquet from the same verified CSVs. The final report reconciles source counts against model readback and fingerprints the values of all ten models. Replay uses a new run directory, with equal logical outputs independent of database file bytes.

### Reproduce the Linux environment and commands

Use the existing Airflow venv and confirm the included Codespaces allowance. Use the existing pins with separate Python 3.12 scratch environments. Both pinned tools are free to run locally. The Stage 2B lab documents the dbt OSS license and driver setup; no extra adapter package is needed.

```bash
umask 077
lab=$(mktemp -d /tmp/movieverse-pipeline-XXXXXX)
exp=experiments/data_engineering
mkdir "$lab"/{home,dags,logs,driver-home}
pwd -P > "$lab/repository.txt"
ln -s /tmp/movieverse-airflow-1Y2p1l/venv "$lab/venv"
for pair in parquet:parquet_duckdb dbt:dbt; do
  env_name=${pair%:*}
  spec=${pair#*:}
  /usr/bin/python3.12 -m venv --without-pip "$lab/$env_name"
  /usr/bin/python3.12 -m pip --isolated --python "$lab/$env_name/bin/python" \
    install --no-cache-dir -r "$exp/$spec/requirements.txt"
  /usr/bin/python3.12 -m pip --isolated --python "$lab/$env_name/bin/python" check
done
"$lab/dbt/bin/dbt" --version
cp "$exp/airflow"/{movieverse_data_pipeline,pipeline_steps,pipeline_readback}.py "$lab/dags/"
install -m 700 "$exp/airflow/airflow-lab" "$lab/airflow-lab"
AIRFLOW_HOME="$lab/home" "$lab/venv/bin/python" -B -m unittest discover \
  -s "$exp/airflow" -p 'test_*.py'
test "$("$lab/airflow-lab" config get-value database sql_alchemy_conn)" = "sqlite:///$lab/home/metadata.db"
"$lab/airflow-lab" db migrate
"$lab/airflow-lab" dags list-import-errors --local --output json
"$lab/airflow-lab" dags test --conf '{"dataset":"fixture"}' movieverse_data_pipeline
```

The first DuckDB connection may need the driver from the official dbt CDN. The lab supplies a dedicated home so the driver can be reused. Any connection that fails `dbt debug` or reports a different path stops the pipeline before model execution. The dbt command sequence is `debug`, `parse`, `run --generate-info-schema`, then `debug` and `test`. Each command is pinned to the copied project, explicit local profile, and one thread. The fixture test command adds `--exclude assert_fact_expected_count`. Before making that exclusion, the independent fixture audit ran all 80 canonical tests and confirmed this was the sole failure. The full run includes it.

For independent Linux smoke testing, use `conversion.py --data-dir <fixture> --output-dir <copied-stage-2a>/output --compression zstd` with the Parquet venv. Read both outputs with DuckDB `read_parquet(?)`. Run `prepare_sources.py --data-dir <fixture> --database <copied-dbt>/output/run.duckdb` with the dbt venv. Write an explicit DuckDB profile inside the copied dbt project, then run the commands above using `<dbt-venv>/bin/dbt` and the same `--project-dir`, `--profiles-dir`, and `--threads 1` options. Check the absolute path in `debug` output before allowing any dbt models to run.

For the full scheduler run, use the foreground API, processor, and scheduler commands above with this lab directory. Unpause `movieverse_data_pipeline` and trigger it with `--conf '{"dataset":"full"}'`. Wait for success, then stop all services. Each run keeps its own hashed run directory, copied inputs, database, Parquet artifacts, subprocess logs, timing ledger, and JSON report. If a command fails, its log and exit status identify the failing boundary. Preserve evidence and stop lab processes before cleaning a verified scratch path. Use a fresh run ID to replay.

### Interview prompts and exercises

- **Why use Airflow and dbt?** Airflow coordinates files, validation, and dbt invocation. dbt manages the SQL model graph and model quality tests.
- **Why use a run-scoped directory?** Separate directories keep replays from overwriting each other's data and tie each report to its input fingerprints.
- **Why gate dbt with debug and tests?** Debug verifies the exact disposable file. Tests check model data before the report declares success.
- **Why pass paths in XCom?** The task metadata stays small and the actual data remains on disk.
- Add a genre or unrated movie to a disposable fixture and predict which model fingerprints change. Keep the fact-count expectations data-derived.
- Corrupt a scratch CSV and inspect the first failed task and the blocked downstream tasks.
- Run the same fixture twice and compare logical fingerprints before comparing physical file sizes.

### Verified Linux results — 2026-12-05

Reused Airflow 3.4.0 and installed the existing pinned specs into separate Python 3.12.3 venvs. Both pip checks passed. The Linux executable reported dbt OSS 2.0.11. Independent conversion and Parquet readback found three movies and three ratings. Source preparation verified two users and one unrated movie with the `v1.4.0+` storage tag. `dbt debug` confirmed the disposable path and working DuckDB driver. `parse` passed, `run` passed 10 models, and the fixture selection passed 79 tests.

The Airflow venv passed all 14 focused tests; system Python passed 12 and skipped two optional Airflow tests. Local DAG discovery found the expected DAG with zero import errors. Two fixture DAG runs matched the direct execution's logical fingerprints for all ten models. Each run had seven XCom return values. The full scheduler run verified 9,742 movies, 100,836 ratings, 610 users, 18 unrated movies, ten models, and all 80 canonical dbt tests. A separate fixture run used an invalid dbt argument in the **scratch copy** to verify failure propagation. The model task failed, the test and report tasks became `upstream_failed`, and no report was written. The scratch code was restored afterward.

Runtime evidence is under `/tmp/movieverse-pipeline-Srj7mG`. The successful full run ID is `manual__stage_2c5_full`. The run-scoped report contains counts, source fingerprints, and model fingerprints. Raw hashes matched the baseline, the original experiments and application were untouched, and the shutdown check found no lab processes or listening ports. The core regression suite was outside this Linux milestone. Historical Windows suite and benchmark evidence is unchanged. [Resource measurements](../../../docs/benchmarks.md#stage-2c-5-movieverse-pipeline)

## Stage 2C-6 scheduling and recovery lab

`movieverse_scheduled_batches` and `movieverse_bounded_catchup` are separate from the MovieVerse data pipeline. Both start paused, use one run and one task at a time, and limit the schedule to three historical UTC intervals beginning January 1, 2, and 3, 2026. The second DAG enables catchup for those three intervals. The first leaves catchup disabled for manual and explicit backfill exercises.

`0 0 * * *` means midnight every day. The explicit `CronDataIntervalTimetable` gives the DAG a full midnight-to-midnight interval. The logical date identifies the interval start. The scheduler can start work after the interval ends, and the executor runs the eligible tasks. A manually triggered fixture can use `batch_date` explicitly, even when the run has no logical date. Catchup is the scheduler filling in missed intervals for an activated DAG. Backfill is an explicit request for a bounded historical range. [Airflow 3.4 DAG runs](https://airflow.apache.org/docs/apache-airflow/3.4.0/core-concepts/dag-run.html) · [Airflow timetables](https://airflow.apache.org/docs/apache-airflow/3.4.0/authoring-and-scheduling/timetable.html)

The reschedule-mode file sensor checks a guarded directory every two seconds, releases its worker slot while waiting, and has a 15-second timeout. Poke mode keeps a worker occupied between checks. Deferrable sensors delegate asynchronous waits to a triggerer, which this lab leaves out. If a file arrives late within the allowed wait, the sensor returns the interval date through XCom. A missing file makes the sensor fail and blocks processing. [Airflow sensors](https://airflow.apache.org/docs/apache-airflow/3.4.0/core-concepts/sensors.html) · [Deferrable operators](https://airflow.apache.org/docs/apache-airflow/3.4.0/authoring-and-scheduling/deferring.html)

The transformation allows one retry with a two-second delay. The transient fixture fails on attempt one and the permanent fixture fails every attempt. The timeout fixture sleeps longer than the per-attempt execution limit. Publication requires `all_success`. The diagnostic has `one_failed` and can run when an upstream task fails, while the blocked publication leaf keeps the DAG run failed. [Airflow tasks](https://airflow.apache.org/docs/apache-airflow/3.4.0/core-concepts/tasks.html)

The batch identity is its UTC interval date. Airflow assigns a separate run ID and tracks attempts. The publisher uses one JSON file per date. It validates and fingerprints the normalized records, rejects duplicate user/movie pairs within the interval, and atomically links a complete temporary file into place. Replaying identical content leaves the original output in place. A changed fingerprint for the same date raises a conflict. Temporary files are removed after publishing or after a conflict. Simply overwriting a report would leave duplicate records, partial writes, and conflicting side effects untested.

### Interview prompts and exercises

- **When does the January 1 batch become eligible?** At the end of its UTC interval, January 2 at midnight. Its logical date identifies January 1.
- **What is the difference between catchup and backfill?** Catchup comes from the DAG schedule. A backfill explicitly names a historical range and reprocessing policy.
- **Why reschedule a sensor on a one-slot executor?** Waiting between checks does not occupy the only task slot.
- **Why keep run ID out of the output key?** A new run can replay the same interval without adding another logical batch.
- Compute the three expected counts and sums independently, then reconcile the JSON outputs.
- Create a late batch in a scratch directory after the sensor reschedules. Compare readiness latency to the configured polling interval.
- Replay one interval with a changed rating in scratch and check that publication rejects the conflict.

### Run with an existing Airflow 3.4.0 environment

From the repository root, set `airflow_venv` to the absolute path of the existing venv. Use fresh metadata even if the venv has already run another lab.

```bash
umask 077
lab=$(mktemp -d /tmp/movieverse-schedule-XXXXXX)
experiment=experiments/data_engineering/airflow
mkdir "$lab"/{home,dags,logs,ready,late,missing,outputs}
ln -s "$airflow_venv" "$lab/venv"
cp "$experiment"/{movieverse_scheduled_batches,scheduled_batches}.py "$lab/dags/"
install -m 700 "$experiment/airflow-lab" "$lab/airflow-lab"
AIRFLOW_HOME="$lab/home" "$lab/venv/bin/python" -B -m unittest discover \
  -s "$experiment" -p 'test_*.py'
test "$("$lab/airflow-lab" config get-value database sql_alchemy_conn)" = "sqlite:///$lab/home/metadata.db"
"$lab/airflow-lab" db migrate
"$lab/airflow-lab" dags list-import-errors --local -o json
PYTHONPATH="$lab/dags" "$lab/venv/bin/python" -B - "$lab" <<'PY'
from pathlib import Path
import sys
from scheduled_batches import DAYS, stage_fixture
for day in DAYS:
    stage_fixture(Path(sys.argv[1]), "ready", day)
PY
```

Start the loopback-only execution API, scheduler with its worker-log server disabled, and DAG processor using the foreground commands above. Unpause one DAG at a time. Inspect bounded catchup before starting an explicit backfill. For manual failure or sensor runs, use a fresh run ID with `--conf '{"scenario":"transient","batch_date":"2026-01-01"}'`, changing the scenario for each test.

Use Airflow's `backfill create --dry-run` first and verify it selects only the three expected logical dates. Remove `--dry-run` to submit the backfill, then wait for the scheduler to finish its runs.

```bash
"$lab/airflow-lab" backfill create --dag-id movieverse_scheduled_batches \
  --from-date 2026-01-01 --to-date 2026-01-03 \
  --max-active-runs 1 --reprocess-behavior none --dry-run
```

Wait for the scheduler to mark the backfill itself complete after its runs finish. To test a completed interval replay, use the same command for a single date with `--reprocess-behavior completed`. Check that the existing JSON has the same hash and that the publisher recorded `created=false`. When done, pause both DAGs, stop the three foreground processes, and verify that the lab sockets have closed.

### Persistent environment option for future stages

A dedicated `experiments/data_engineering/airflow/.venv/` is already covered by the repository's `.venv/` ignore rule. It lives under `/workspaces`, which GitHub documents as persistent across Codespace stops and container rebuilds. In contrast, the contents of `/tmp` are cleared when the Codespace stops. For a future migration, create the venv at the final absolute path using the same Airflow pin, Python version, and constraints. A venv's executable scripts can contain absolute interpreter paths, so copying the scratch venv can leave broken entry points. Recheck the base Python and `pip check` after a rebuild. Keep SQLite, output artifacts, and logs in a new disposable scratch root for each lab. [Codespaces persistence](https://docs.github.com/en/codespaces/developing-in-a-codespace/persisting-environment-variables-and-temporary-files)

The recreated Airflow venv occupies 285,962,240 allocated bytes (about 273 MiB), before runtime files. Retaining a similar venv for a full month adds roughly 0.29 GB-month of usage, subject to GitHub's metering. Stopping the Codespace stops compute usage while retained storage still counts against its included allowance. A persistent venv trades that storage for avoiding repeated downloads and the measured 44.554-second install. Verify the allowance before creating it. This stage used scratch only and made no migration or ignore-rule change. [Codespaces lifecycle and charges](https://docs.github.com/en/codespaces/about-codespaces/understanding-the-codespace-lifecycle) · [Included usage](https://docs.github.com/en/codespaces/troubleshooting/troubleshooting-included-usage)

### Verified runtime results — 2026-12-05

Recreated only the approved Airflow 3.4.0 venv using Python 3.12.3, `venv --without-pip`, the system pip 24.0 bootstrap with `--python`, and Apache's Python 3.12 constraints. The targeted pip check passed. All 21 focused tests passed, including the three previously skipped Airflow tests and one added timestamp regression test. Both DAGs were discovered with zero import errors. The direct fixture DAG test passed.

At first the catchup runs failed because the interval validator compared Airflow's Pendulum timestamps directly. Normalizing to standard-library UTC datetimes resolved the issue. A fresh SQLite run verified three successful scheduled catchup runs over the January 1–3 logical dates. Each interval ended at the following midnight. The catchup-disabled DAG created zero scheduled runs during the same observation. Manual scenarios explicitly selected a fixture batch.

The immediate sensor succeeded without rescheduling. The late sensor succeeded after one reschedule when the file arrived. The missing sensor timed out after six reschedules. The transient transform succeeded on attempt two. The permanent and execution-timeout scenarios failed after two attempts. The failure diagnostic ran and publication stayed blocked in all three upstream failure cases. On the publication-conflict case, the sensor and transform had succeeded, so the upstream-only diagnostic skipped while publication correctly failed.

Airflow recorded three successful scheduler-driven runs under backfill ID 1 with a limit of one active run. Wait for the scheduler to mark a backfill complete before submitting another, even if every listed run has reached a terminal state. The single-date replay under backfill ID 2 reprocessed January 2 and reused its DAG run ID. Detect that replay by the new backfill association and task attempt, not by looking for a new run ID. Publication returned `created=false` and kept the existing file's timestamp and values. The changed January 3 fixture then failed publication, preserving all three existing output hashes. The outputs reconcile independently to **seven ratings with a sum of 23** across three interval reports.

Evidence was retained under `/tmp/movieverse-schedule-SQ8c7t`, with the recreated venv in `/tmp/movieverse-schedule-1IxSHI`. Both DAGs were paused and both Airflow ports and all lab processes were gone after shutdown. The application regression suite was outside this synthetic lab, and Windows regression evidence remains historical. [Task states, timings and resource measurements](../../../docs/benchmarks.md#stage-2c-6-scheduled-synthetic-batches)

## Stage 2C-7 monitoring and recovery

`movieverse_monitoring_lab` validates three synthetic ratings, computes their count and sum, and publishes a JSON artifact. It runs independently of the Stage 2C-5 pipeline. Task success, failure, and retry callbacks emit structured events and separate local notification files. The callback collector records identities, attempt numbers, timestamps, intervals, states, and failure categories. It uses a fixed summary per category and leaves exception messages and input payloads out of notification data. Failure to write a notification produces an error in Airflow logs and causes report reconciliation to fail if the notification is absent.

**Logs** explain what happened during a run. **Metrics** count events or summarize duration across runs. **Traces** connect spans across components, often across processes or services. This lab correlates by DAG, run, task, and attempt, without adding a tracing backend. Monitoring checks known signals such as failed runs or timeouts. Observability is the ability to use that evidence to explain an unfamiliar failure. Alerting directs attention when action is needed. Here, a local notification file represents an alert or success notice, with no external delivery.

The JSON report joins the documented CLI snapshots from `dags list-runs` and `tasks states-for-dag-run` with callback evidence. Run outcomes count one terminal DAG run each. Task states count one unique task instance per run and task in this unmapped fixture. Attempt totals count one terminal callback per executed try. Blocked tasks count as instances with zero attempts. A retry counts the failed attempt for which Airflow requests another try. Record durations list their sample count. Task duration statistics cover the final execution of each executed task, while run durations include waiting and retries. Missing-input and timeout incidents count unique failed task instances by category. Data-quality outcomes count terminal validation decisions, including the missing input. The report rejects incomplete or inconsistent evidence.

An **SLO** is a measurable reliability target, such as publishing 99% of expected batches by 07:00. An **SLA** is an agreement that may specify a consequence for missing a target. Legacy Airflow 2 SLA callbacks were removed in Airflow 3. Airflow 3.4 provides Deadline Alerts for time-based DAG notifications. They are separate from task `execution_timeout` and require a compatible callback runner. This lab verifies the interface without configuring a deadline. **Mean time to recovery** is an average over incident-to-recovery intervals, with endpoints defined consistently. A single controlled recovery is one observation. [Airflow callbacks](https://airflow.apache.org/docs/apache-airflow/3.4.0/administration-and-deployment/logging-monitoring/callbacks.html) · [Deadline alerts](https://airflow.apache.org/docs/apache-airflow/3.4.0/howto/deadline-alerts.html) · [Airflow 3 upgrade guide](https://airflow.apache.org/docs/apache-airflow/3.4.0/installation/upgrading_to_airflow3.html)

### Operational diagnosis

| Symptom | Inspect | Recover and prevent recurrence |
|---|---|---|
| DAG absent or import failure | `dags list --local` and `dags list-import-errors --local -o json` | Fix imports in the lab bundle and repeat discovery before triggering. |
| Missing or invalid input | `tasks states-for-dag-run <dag> <run> -o json`, then validation logs and the structured failure category | Supply or correct the scratch input and trigger a fresh run. Keep validation upstream of transformations. |
| Timeout or exhausted retry | Inspect per-try logs and terminal state. Identify whether the task timed out or failed its own check. | Correct the cause and rerun. Size the timeout to the bounded workload and keep the configured retry count finite. |
| Subprocess failure | Inspect exit code and the specific Stage 2C-5 command log. Verify the disposable target before rerun. | Reproduce the command separately and correct the executable, arguments, or input. |
| Stuck run or occupied slot | List runs and task states. Check scheduler and executor logs for workers, queue state, or an active run. | Stop only lab services if needed, preserve evidence, and use a fresh disposable metadata root to isolate a reproducibility test. |
| Memory or disk pressure | Compare available RAM, process-tree RSS, cgroup memory, filesystem free space, and scratch allocation. | Stop the lab if usage is unsafe. Reduce fixture size or shorten the run and preserve diagnostic evidence. |
| Metadata connection error | Compare the effective connection with the exact scratch SQLite path, then run `db check`. | Investigate file ownership or disk errors. Reinitialize only a fresh lab database after verifying its target. |
| Missing venv | Check the absolute Python and Airflow paths and `airflow version`. | Reuse a verified environment or obtain approval for the pinned Airflow bootstrap. |
| Interrupted publication | Inspect the failed publish attempt and list output files before recovery. | Rerun the corrected batch using the same logical output key. Confirm exact content and one published file. |
| Missing notification | Match task outcomes against events and notifications. Inspect Airflow worker or DAG processor logs for callback errors. | Correct scratch write access, then verify a new bounded run. A successful task state alone does not prove notification delivery. |

Use the CLI state snapshots for this exercise. The documented Airflow REST API also exposes DAG runs, task instances, task tries, and per-try logs. Access it through an authenticated Airflow deployment. The scratch lab can use the execution API only and leaves the public API disabled. Avoid treating SQLite table layout as a stable integration interface. [Airflow CLI reference](https://airflow.apache.org/docs/apache-airflow/3.4.0/cli-and-env-variables-ref.html) · [Airflow 3.4 release notes](https://airflow.apache.org/docs/apache-airflow/3.4.0/release_notes.html)

### Exercises and interview prompts

- Why can 24 task instances produce more executed attempts than successful tasks? Blocked instances never execute, and retries add attempts for the same instance.
- Why is a task log insufficient to measure success rate? Define a terminal run population and reconcile missing evidence before counting outcomes.
- Why publish atomically? It keeps partial results invisible and gives a corrected rerun one stable output key.
- Delete a copied notification and verify that report reconciliation refuses to silently undercount.
- Compare a timeout incident count against the number of timed-out attempts for the same task.
- Calculate one recovery interval using explicit incident detection and verified publication timestamps, then explain what additional incidents are needed for a meaningful mean.

### Workspace venv trade-off

The existing Airflow 3.4.0 scratch venv remained available at this stage's preflight. Continue using it while it survives. If regular Codespace stops clear it repeatedly, the experiment's already ignored `.venv/` under `/workspaces` is a reasonable option for future stages. Stage 2C-6 measured 273 MiB for the pinned environment and 44.554 seconds to recreate it. Retaining the same size for a month would consume about 0.29 GB-month of included storage. Keep runtime state in scratch. Create the venv in its final location if a migration is approved, then recheck Python 3.12.3, Airflow 3.4.0, and dependency compatibility after container rebuilds. See [the persistence and billing assessment](#persistent-environment-option-for-future-stages).

### Reproduce the monitoring exercise

Set `airflow_venv` to the existing absolute Airflow 3.4.0 venv path. From the repository root, create a fresh runtime root and migrate only its SQLite file.

```bash
umask 077
lab=$(mktemp -d /tmp/movieverse-monitor-XXXXXX)
experiment=experiments/data_engineering/airflow
mkdir "$lab"/{home,dags,logs,inputs,outputs,events,notifications,inspection}
ln -s "$airflow_venv" "$lab/venv"
cp "$experiment"/{movieverse_monitoring_lab,monitoring_evidence,inspect_monitoring}.py "$lab/dags/"
install -m 700 "$experiment/airflow-lab" "$lab/airflow-lab"
printf '[5,4,3]\n' > "$lab/inputs/ready.json"
printf '[8]\n' > "$lab/inputs/invalid.json"
test "$("$lab/airflow-lab" config get-value database sql_alchemy_conn)" = "sqlite:///$lab/home/metadata.db"
"$lab/airflow-lab" db migrate
"$lab/airflow-lab" db check
"$lab/airflow-lab" dags list-import-errors --local -o json
```

Start the foreground loopback execution API, DAG processor, and scheduler with the worker-log server disabled, as shown above. Unpause `movieverse_monitoring_lab`. Trigger each of the scenarios `success`, `retry`, `permanent`, `missing`, `invalid`, `timeout`, `interrupted`, and `recover` in that order. Wait for each run to become terminal before submitting the next. After the interrupted run, check that `outputs/recovery.json` and staging files are absent before submitting the corrected run. Use the exact IDs below so the inspection script recognizes the intended population.

```bash
scenario=success
"$lab/airflow-lab" dags trigger --run-id "manual__monitor_$scenario" \
  --conf "{\"scenario\":\"$scenario\"}" movieverse_monitoring_lab
"$lab/airflow-lab" dags list-runs --output json movieverse_monitoring_lab
"$lab/airflow-lab" tasks states-for-dag-run --output json \
  movieverse_monitoring_lab "manual__monitor_$scenario"
```

When the callbacks have written their local artifacts, run the inspector and pause the DAG. Stop the foreground services with Ctrl+C and check loopback port 18780 and worker-log port 18793 are closed.

```bash
"$lab/venv/bin/python" -B "$lab/dags/inspect_monitoring.py" "$lab"
"$lab/airflow-lab" dags pause movieverse_monitoring_lab
```

### Verified runtime results — 2026-12-05

Reused Airflow 3.4.0 and ran all 27 focused tests in its venv. Fresh scratch SQLite passed `db migrate` and `db check`. The CLI discovered the monitoring DAG with zero import errors. The scheduler executed eight runs: the normal fixture, transient transform retry, permanent transform failure, missing and invalid inputs, execution timeout, interrupted publication, and corrected recovery. The timeout raised Airflow's execution-timeout error and exhausted the configured retry. These were manual runs, so the logical date and interval fields were empty.

The JSON report reconciled 24 task instances and 21 attempt notifications against Airflow CLI states. There were six successful and two failed validation decisions, one missing-input incident, and one timed-out task instance. The missing and invalid inputs blocked transform and publication. Permanent transformation failure and timeout blocked publication. The interrupted run had no final or staged recovery artifact when checked. The corrected run wrote one recovery file containing three ratings totaling 12. Together with the earlier success and retry reports, there were exactly three distinct output files. The notification-write failure was exercised by a focused test, and no failed notification delivery occurred in the scheduler runs.

Runtime evidence is under `/tmp/movieverse-monitor-1SUUgZ`. The operational report is `inspection/operations.json`. The DAG was paused after verification and the lab services were shut down. No changes were made to the Stage 2C-5 DAG or earlier experiments. A resume claim can cite these measured synthetic runs, distinct task instances and attempts, and the single observed recovery interval. The core regression suite remained outside this stage. [Durations and resource measurements](../../../docs/benchmarks.md#stage-2c-7-monitoring-and-recovery)

## Stage 2C-8 closeout and rollback

The [learning checkpoint](../../../docs/learning/stage2c_checkpoint.md) links the verified evidence, file map, concepts, and exercises. Recreate a missing runtime by following the pinned Python 3.12 and constrained Airflow 3.4.0 installation above. Verify `pip check` and the executable version before using the launcher. The existing scratch venv was available at closeout, so it was reused. Keep the Airflow dependency graph separate from the application and the transformation venvs.

Use one fresh scratch home per exercise. The launcher clears the environment, sets the SQLite URL and local executor settings explicitly, and avoids loading examples. Verify the exact database URL before `db migrate` and check the result with `db check`. Run only the DAG processor, foreground scheduler with worker log serving disabled, and loopback execution-only API when scheduler evidence is required. An execution-only service avoids the admin login initialization of the earlier full API launch. Capture raw service diagnostics privately and preserve only sanitized fields. Avoid printing service logs that may contain generated authentication material.

For rollback, pause any actively exercised DAGs, stop the foreground services, and verify that the lab process group and its loopback sockets are closed. Preserve selected evidence before deleting only the verified scratch root with approval. A freshly bootstrapped venv is disposable. A workspace venv at the already ignored experiment `.venv/` path is preferable for repeated sessions if the included storage can accommodate about 273 MiB. Keep logs, SQLite, and outputs in scratch even if a persistent venv is approved. No workspace venv was created or migrated in this stage.
