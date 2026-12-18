# Stage 3H-1 test inventory and CI architecture

Read-only test and environment assessment at `7a6e2c5`, December 11, 2026. Test files, fixtures, selection gates and installed metadata were inspected statically. No pytest collection, execution, package installation, artifact load, database connection or remote job ran. Counts below are dated evidence for individual scopes and overlap.

## Inventory and execution frequency

Paths beginning with `test_` in each row are relative to the suite directory specified there. There is no tracked pytest.ini, pyproject.toml, setup.cfg or tox.ini governing collection, and no workflow file. The Python suites use pytest parameterization and skip conditions, and lab suites use unittest discovery and skip decorators. Keep discovery scoped. The same basename, such as `test_analytics.py`, occurs in multiple directories. Root scripts `test_pipeline.py`, `test_content_based.py`, `test_hybrid.py` and `test_hybrid_service.py` are manual demos guarded by `__main__`. Exclude these from automated lanes.

| Suite and test class | Actual paths and fixture boundary | Verified scope and suggested frequency |
|---|---|---|
| Core recommendation, metrics and unit regression | `tests/`: `test_evaluation.py`, `test_recommendations.py`, `test_recommender_quality.py`, `test_database.py`. Small matrices, expected metric outcomes and isolated DB tests. | Run with core changes and routine PRs. Latest integrated core result is 165 passed, three live PostgreSQL skips. [3G-6 receipt](benchmark_results/stage3g6_serving_integration.json) |
| ETL and data contracts | `tests/`: `test_ingestion.py`, `test_manifest.py`, `test_quality_report.py`, `test_loader_revision.py`. Fixtures cover malformed inputs, transaction and revision guards. | Run with pipeline, schema and configuration changes. |
| Database, migration and live PostgreSQL | `tests/test_migration_baseline.py`, `tests/test_postgres_integration.py`, `tests/fixtures/stage_1f_schema.sql`. Two live migration cases and one live transaction case require `MOVIEVERSE_RUN_POSTGRES_INTEGRATION=1` and separately set `MOVIEVERSE_TEST_DATABASE_URL`. | Run SQLite/mock guards routinely. Run live checks only on approved disposable PostgreSQL. [Core runbook](../tests/README.md) |
| API, SQLite/mock integration, startup and readiness | `tests/`: `test_analytics.py`, `test_movies.py`, `test_watchlist.py`, `test_recommendation_api.py`, `test_health.py`, `test_frontend_integration.py`. `tests/conftest.py` provides an unreachable PostgreSQL placeholder at import, in-memory SQLite and a TestClient with DB overrides. | Routine app regression on 3.12 with tested local-I/O and network isolation. Startup and readiness also have dedicated reliability checks. |
| Core benchmark harnesses | `tests/`: `test_benchmark_etl.py`, `test_benchmark_postgres.py`, `test_benchmark_scenarios.py`. Harness verification is part of core regression, separate from executing live benchmarks. | Run those checks with core changes. Require approval for measured live runs. |
| Offline ML evaluation, features and training | `experiments/ml_engineering/`: `test_baseline.py`, `test_feature_contracts.py`, `test_train.py`. Toy interactions, held-out mutations, manifests and deterministic signatures. | Routine ML changes. Historical Stage 3F scope has 112 passes across the offline families. [3F evidence](benchmark_results/stage3f_registry_full.json) |
| Offline tracking, artifact integrity and registry | `experiments/ml_engineering/`: `test_ledger.py`, `test_artifacts.py`, `test_registry.py`. Temporary SQLite, numeric artifacts, provenance and transactional fixtures. | Same offline history, with a separate environment from serving. Run with offline state or contract changes. |
| Serving artifact, parity, startup and recovery | `experiments/ml_engineering/`: `test_item_artifact.py`, `test_item_http_parity.py`, `test_serving_startup.py`, `test_serving_reliability.py`, `test_serving_rollback_benchmark.py`. Synthetic NPY packages, SQLite/mocks, guarded TestClient. Some modules gate execution on safe DB settings and scratch roots. | Run synthetic selection with server, loader, guard or model changes. Explicitly exclude the two full-data nodes from routine CI. Separate retained scopes are 22 prototype passes, six 3G-5 cases, 67 reliability passes including related existing tests, and three 3G-8 focused passes. [Serving acceptance matrix](stage3g_serving_closeout.md) |
| Full-data serving and benchmark execution | `test_item_http_parity.py::test_full_http`, `test_serving_startup.py::test_full_lifespan_integration`, and `serving_benchmark.py` in the ML experiment directory. Frozen 32 seeds at three k values. | Manual opt-in only. Retained full-data phases verified 96 model/service/HTTP pairs by scope. Six benchmark workers and 576 HTTP records belong to 3G-8. Preserve these separate denominators. |
| Parquet and DuckDB lab | `experiments/data_engineering/parquet_duckdb/test_{analytics,benchmark,conversion}.py`. Disposable conversion and analytical fixtures. | On relevant lab changes with verified isolated dependencies. [Runbook](../experiments/data_engineering/parquet_duckdb/README.md) |
| dbt lab | `experiments/data_engineering/dbt/test_{compatibility,dimensional_semantics,negative_dbt_fixtures,prepare_sources}.py` and `incremental_lab/test_{incremental_compatibility,incremental_scenarios,isolation}.py`. Includes isolated executable and source DB prerequisites plus dbt schema tests. | Run offline preparation checks on lab changes. Explicit opt-in for CLI/database cases. The 80 canonical dbt data tests represent their historical model workload. [Stage 2 evidence](benchmark_results/stage2_evidence.md) |
| Airflow lab | `experiments/data_engineering/airflow/test_{monitoring_evidence,movieverse_data_pipeline,scheduled_batches,taskflow_basics}.py`. Optional Airflow imports, fresh scheduler metadata and bounded fixture DAGs. | Run pure checks on lab changes. Approve runtime scenarios separately. Historical closeout recorded 27 focused passes. [Airflow evidence](benchmark_results/stage2c_evidence.md) |
| Kafka lab | `experiments/data_engineering/kafka/test_{group_offsets,historical_benchmark,kafka_lab,python_clients,streaming_sink}.py`. Includes fake clients, disposable SQLite sinks and optional native client. | Run offline tests with lab changes. Separate any approved local broker or historical replay workload. [Kafka evidence](benchmark_results/stage2d_evidence.md) |
| PySpark lab | `experiments/data_engineering/pyspark/test_{analytics,movielens,optimization,parquet_benchmark,smoke,streaming}.py`. Offline tests and individually guarded JVM integrations. | Offline cases on lab changes. Set only the relevant documented `MOVIEVERSE_RUN_*_TEST` flag for an approved live integration. Historical closeout recorded 37 focused passes including six live integrations. [Spark evidence](benchmark_results/stage2e_evidence.md) |

A module's pytest skip marker does not prevent its top-level imports. Avoid a single recursive pytest invocation across all directories and runtimes. Core and serving require separate subprocesses even if provisioned from the same pins. In the core subtree `conftest.py` sets the DB placeholder, while the serving launcher expects its clean SQLite environment.

## Environment compatibility

| Lane | Current availability and exact pin sources | Compatibility decision |
|---|---|---|
| Core and standalone serving | `.venv/core-py312` CPython 3.12.3. Exact 64 Linux pins and wheel SHA-256 values are in the [pinned resolution](benchmark_results/stage3g_linux312_proposal.json). The core uses requirements plus migration tooling. The [Windows constraint snapshot](../constraints-tested-py312-win.txt) is separate. | Share a hash-verified Linux install for core and serving on the same runner only with separate guarded test subprocesses. Standalone serving also binds source and numeric runtime metadata. Do not substitute Windows wheels or another Python patch version. |
| Offline ML | `/usr/local/py-utils/venvs/pytest/bin/python` reports CPython 3.14.2, with system-site packages. Observed metadata includes pytest 9.2.0, NumPy 2.5.5, pandas 3.1.2, SciPy 1.18.1, scikit-learn 1.9.1, threadpoolctl 3.8.0. Alembic absent. [Runbook](../experiments/ml_engineering/README.md) | Ambient metadata is not a portable lock. Capture a dedicated resolved hash-pinned 3.14 environment before CI, then verify exact offline contracts. The prior 3.14 core run hit missing Alembic and a local TestClient stall. Artifact runtime includes exact versions and source hashes. |
| DuckDB / Parquet | DuckDB 2.0.0 in [lab pin](../experiments/data_engineering/parquet_duckdb/requirements.txt). Current ambient inspection found no Python package or CLI. Historical Windows 3.12.0 and Linux 3.12.3 results have separate scope. | Keep isolated. Timing and file layouts depend on platform and implementation. |
| dbt | No CLI or lab venv observed. [Pins](../experiments/data_engineering/dbt/requirements.txt) specify dbt OSS 2.0.11, DuckDB 2.0.0, mashumaro 3.23, msgpack 1.2.4 and typing-extensions 4.16.0. | Use its isolated profile and declared storage compatibility. Same DuckDB version does not establish shared transitive resolution. |
| Airflow | No CLI or lab venv observed. Historical Airflow 3.4.0 and Python 3.12.3 with the release Python 3.12 constraints, POSIX runtime and scratch SQLite metadata. [Runbook](../experiments/data_engineering/airflow/README.md) | Keep separate from app and dbt. Resolve orchestration dependencies only in the approved lab context. |
| Kafka | Retained lab venv reports Python 3.12.3 and confluent-kafka 2.16.2. Java 25.0.5.0.2 available. Historical broker is checksum-verified Kafka 4.4.0. Broker scratch distribution was not found in the inspected workspace and scratch listing. [Runbook](../experiments/data_engineering/kafka/README.md) | Native client and broker have separate prerequisites. Do not restore the distribution for offline tests. |
| PySpark | Retained lab venv reports Python 3.12.3, PySpark 4.3.0 and Py4J 0.10.9.9. Java 25.0.5.0.2 available. [Hash pins](../experiments/data_engineering/pyspark/requirements.txt) | Keep JVM-backed checks and opt-ins separate. A matching host JDK does not make Kafka and Spark Python environments interchangeable. |

Package metadata and executable paths demonstrate availability only. No new import, resolver or operating-system compatibility tests ran. The two existing private serving packages are not CI inputs.

## Coverage and gaps

| Contract | Classification at current scope | Evidence and candidate follow-up |
|---|---|---|
| Temporal leakage | Covered for frozen splits | `test_baseline.py`, `test_feature_contracts.py`, `test_train.py` cover training-only boundaries and held-out mutations. Broader timezones or new sources need new cases when supported. |
| Dataset and feature contracts | Covered on supported fixtures | `test_feature_contracts.py` covers type/key/time and reproducible provenance. New schemas need their own fixtures. |
| Training reproducibility | Covered on verified runtime | Exact ranking/state checks and paired full runs exist. Cross-runtime compatibility remains unverified. |
| Evaluation metrics | Covered for frozen protocol | Small examples in evaluation tests. New graded or eligibility semantics would need tests before adoption. |
| Artifact integrity and compatibility | Covered for known formats | Offline and serving tests reject malformed metadata, corrupt payloads, unsafe paths and runtime mismatches. A fresh CI runner's exact package compatibility is unverified. |
| Registry promotion and rollback | Covered locally | Offline SQLite lifecycle, lineage, transactional failure and rollback. Serving restarts are a different contract. Production registry activation awaits separate approval. |
| Model, service and HTTP parity | Covered at isolated scope | Synthetic checks and frozen full-source outcomes. Live PostgreSQL parity requires external-service verification. |
| Startup compatibility and rating identity | Covered for pinned Linux/SQLite | Fail-closed verification, restored CSR, same-count mutations and reordered retrieval. Operational PostgreSQL population and ongoing synchronization remain external or design gaps. |
| Health, readiness and recovery | Covered for isolated failures | SQLite/mock probes, cleanup, storage disappearance and explicit restart. Concurrent loads, production incidents and deployment recovery remain unverified. |
| Security and external isolation | Partially covered | Local network/DB denial probes, fail-closed loader, and synthetic corrupt files. CI network guard portability, PR trust controls and public watchlist write authorization remain open. |
| CI runner and reporting | Missing | No workflow, hosted-runner proof, locked offline provisioning or CI skip-policy/report aggregator. Prioritize these reproducibility checks over adding duplicate model cases. |

No blanket coverage percentage was inferred. [Stage 3G scope and rollout limits](stage3g_serving_closeout.md)

## Proposed local lanes and CI jobs

These are selectors and design limits for future implementation. No runner or workflow has been created. Stage 3H-2 should define shared named file/node selections, explicit deny-by-default opt-ins and a sanitized manifest of what ran. Keep application and lab dependencies separate.

| Job | Trigger and selector | Provisioning and fixtures | Proposed bounds and result policy |
|---|---|---|---|
| A · Core | Initially manually validate on an approved revision. After approval, run on relevant PRs. Invoke guarded pytest against `tests/`. | Hash-verified Linux x64 3.12.3 resolution with migration dependencies, existing SQLite/mock fixtures, PostgreSQL opt-in off. | Test timeout 180 s, provisional wall budget 10 min including install. Historical verification took about 19 s with 349 MiB peak sampled worker RSS. Allow three named live skips. Fail on errors, unexpected skips, wrong pins or required failure. |
| B · Offline ML | Manual validation first, then run on relevant offline-model PRs. Explicitly select baseline, features, training, ledger, offline artifacts and registry test files from the inventory. | Separately resolved and reviewed 3.14.2 wheels, synthetic SQLite and numeric packages. No historical production or workspace artifact paths. | Test timeout 180 s, provisional wall budget 10 min including install and 2 GiB investigation ceiling. Runtime cost not yet measured on hosted runner. Any unexpected skip or mismatch fails. |
| C · Synthetic serving | Manual validation first, then run on relevant serving or shared recommender changes. Use five serving test modules, excluding `test_full_http` and `test_full_lifespan_integration` by explicit selection policy. | Same 3.12.3 wheel resolution as A. Use disposable synthetic artifacts and SQLite. Establish socket-pair wakeups with a bounded smoke before using TestClient. | Smoke 25 s, collection 60 s, tests 180 s, provisional end-to-end 10 min. Historical focused run used about 16 s and 262 MiB peak worker RSS. Full-data deselections are named. A synthetic skip due to unavailable root or guard is a failed required lane. |
| D · Full data | Manual approved dispatch only. Select the required frozen nodes or the specifically approved fit, parity or benchmark procedure. | Workload-specific 3.12.3 serving or 3.14.2 offline lock. Reconcile CSV fingerprints. Provide a separately verified authorized package or explicitly approve a fresh isolated build. CI must not read private Codespace artifacts. | Initially keep disabled. Plan per-workload limits. For example 180 s for one full lifespan comparison, or six separate 120 s ceilings only for separately approved benchmarking. 128 MiB additional serving scratch and 2 GiB sampled RSS investigation ceiling. Fail closed on missing trusted input or wrong population. |
| E · Live PostgreSQL and labs | Separate manual choices for PostgreSQL, DuckDB, dbt, Airflow, Kafka and Spark. Limit each invocation to the selected suite. | A verified disposable PostgreSQL identity with the documented opt-ins, or one lab interpreter/runtime and private scratch. Offline fixture lanes can be validated without live services. | Proposal only. Start with 180 s for focused offline selections, measure provisioning separately and approve each live time/CPU/storage budget before enabling. JVM and orchestrator workloads get independent bounds. Missing promised dependencies fail a requested live lane. Optional-service skips belong in explicitly offline selections only. |

Commands to use as the basis for shared selectors after approval, from the repository root:

```bash
# Core target within the approved guarded context
.venv/core-py312/bin/python -B -m pytest -p no:cacheprovider -ra tests

# Offline target within the sanitized offline context
"$offline_python" -B -m pytest -p no:cacheprovider -ra \
  experiments/ml_engineering/test_baseline.py \
  experiments/ml_engineering/test_feature_contracts.py \
  experiments/ml_engineering/test_train.py \
  experiments/ml_engineering/test_ledger.py \
  experiments/ml_engineering/test_artifacts.py \
  experiments/ml_engineering/test_registry.py

# Offline lab discovery, one approved lab and its interpreter at a time
"$lab_python" -B -m unittest discover -s "$lab_test_directory" -p 'test_*.py'
```

Use the existing [TestClient launcher procedure](stage3g5_item_http_parity.md#reproduction-and-learning) for synthetic serving under clean SQLite, disabled PostgreSQL opt-ins and private disposable roots. Pass the listed synthetic file selectors and explicit full-data exclusions. Use the [3G-6 runbook](stage3g6_serving_integration.md#isolated-reproduction-and-practice) for a deliberately approved full-data node. Use the [PostgreSQL identity and cleanup procedure](../tests/README.md) for the two guarded migration variants and live transaction test. Discover dbt incremental cases separately with its scoped profile. For Airflow, Kafka and Spark, keep default offline runs separate from documented broker, Scheduler or JVM invocations. None of these commands was executed in this assessment.

A and C can use one setup on a trusted runner with independent subprocesses, reports and timeout gates. In isolated jobs, share an integrity-checked wheel cache keyed on OS, architecture, exact Python version and lock digest. Never share a mutable venv or use cached bytes without verifying hashes. Leave B and E separate. Start with one authorized manually triggered validation and record exact dependency restoration and test costs before enabling automatic PR execution. Keep publish/deploy steps out of testing. Distinguish path exclusions, intentional opt-outs, known warnings and failures in JUnit and a small summary keyed by revision, lane, interpreter, dependency fingerprints, selected nodes and collected/passed/skipped/failed counts. Upload only approved redacted reports, with short retention. A required-check aggregator should record intentional path exclusions without leaving required checks indefinitely pending.

## Security and cost controls

Use `pull_request` for any later approved untrusted-PR workflow, minimum token access such as read-only contents and no persisted checkout credentials. Do not execute fork code with repository secrets or privileged `pull_request_target` context. Pin third-party actions by full commit SHA. Reject untrusted writes into a cache shared with privileged jobs. Do not cache private models, source replicas, credentials or a compiled workspace. [GitHub Actions secure use](https://docs.github.com/en/actions/reference/security/secure-use) · [Dependency caching](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching)

Isolate dependency download from test execution. After provisioning, verify DB guards, clear inherited URLs and unrelated environment variables and use an outbound-denied context that permits only required local socket-pair wakeups. Guard psycopg and validate network denial with probes. Live jobs require explicit environments and isolated endpoints. The Codespaces sandbox failure was reproduced locally. Hosted runners need their own smoke and guard validation before approval. A timeout is a classification signal, with bounded worker cleanup and no retry loop. [Sandbox diagnosis](stage3g_linux_core.md#stage-3g-1r-bounded-portal-diagnosis)

Target PR path changes relevant to each lane, include shared-module/config and lock changes, and cancel superseded jobs. Use bounded job and step timeouts. Check Actions usage, storage limits and approval separately from Codespaces. Account-specific included capacity was not inspected. Before any workflow can execute, confirm authorization, billing policy, runner class and estimated setup plus execution and report-retention usage. [Actions billing and usage](https://docs.github.com/en/actions/concepts/billing-and-usage)

## Stage 3H milestones and acceptance gates

| Milestone | Expected outputs and acceptance | Dependencies, resources and approval |
|---|---|---|
| 3H-1 · Inventory and design | This document and tracker updates. Identify static inventory, environment state, evidence, gaps and safe CI lanes. | Existing checkout and metadata only. Accepted at read-only planning scope. |
| 3H-2 · Reproducible local runners | Approved runner entrypoint, shared lane selectors and test runbook. Prove bounded selection, synthetic default, opt-ins, guard preflight and reports. | Use current pins first and confirm bounded test allowance. Separate approval for lock resolution or missing package restoration. |
| 3H-3 · Coverage improvements | Targeted tests under `tests/` or ML experiment test files, driven by validated gaps. Verify runner error and skip handling, seeded reproducibility and compatibility contracts. | Depends on 3H-2 and explicit tests approval. Use synthetic data and local bounds. App changes and live tests have separate gates. |
| 3H-4 · Workflow implementation | Proposed `.github/workflows/` and reviewable lock/selector references. Validate structure and show least privilege, bounded cost and safe triggers. | Separate approval for workflow files and dependency/runner changes. Do not enable automatic execution until authorized. |
| 3H-5 · Bounded execution | First approved run receipt with scope, setup time/storage, per-job outcome, observed guard behavior and skip reconciliation. | Requires separate Actions allowance and execution approval. Limit to one reviewed run first. Manual heavy jobs remain disabled without further approval. |
| 3H-6 · Acceptance and learning | Reconcile verified local and CI evidence, document reproduction and unresolved risks, update roadmap and learning checkpoint. | Depends on verified 3H-2 through 3H-5. Career evidence requires actual CI verification. |

## Independent learning

1. Parameterize a toy pytest table with valid and invalid ratings. Explain fixture scope, why state sharing can hide failures, and how a fixture differs from a test parameter.
2. Classify a pure ranking test, a real service backed by SQLite and a live PostgreSQL migration. Explain which regressions each can detect and why the unit result cannot replace an integration check.
3. Predict which signatures change after permuting interactions, changing a seed or modifying only a held-out rating. Explain determinism, leakage and cross-runtime tolerance.
4. Draw state and manifest checks for a two-file synthetic artifact. Decide whether changed source bytes, corrupt payloads and wrong population should fail at the same gate.
5. Sketch jobs, steps, runners and workflow triggers for a PR. Design a cache key, trust boundary and timeout. Explain why a dependency cache differs from publishing a model artifact.
6. Draft a JUnit-style summary with a failure, expected integration skip, unexpected skip and deliberate deselection. Decide which outcomes should block a merge and what may enter sanitized retained evidence.

Personal mastery remains Not assessed. R01–R12 are preserved. This design adds no verified CI career claim.

The [Stage 3H-3 coverage audit](stage3h3_ml_regression.md) traces focused offline additions against this matrix. Its new cases await execution.
