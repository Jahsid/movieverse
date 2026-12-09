# Stage 3D local experiment ledger

An experiment groups related executions. A run is one execution, including failures. Parameters describe choices made before training, while metrics describe observed results. Repeated runs can share a configuration and fitted model identity while keeping distinct execution IDs and timings. The current ledger ingests reports from Stage 3C through a separate Python CLI. [Implementation](../experiments/ml_engineering/ledger.py)

## Why SQLite

Canonical JSON is easy to inspect and export. A JSONL-only ledger would also need a locking and recovery strategy, an ID conflict check and a scan or external index for queries. SQLite provides transactions, recovery and indexes through Python's standard library. The ledger retains a canonical JSON payload in a versioned `runs` table. The table indexes experiment, model identifier, model identity, dataset, training split and evaluation contract, with an immutable run ID as its primary key. A dedicated application ID and schema version reject unrelated databases and unsupported versions. Runtime files live in a private `/tmp/movieverse-3d-*` directory. This SQLite file is separate from the serving PostgreSQL database.

`open_ledger` owns each transaction. `register` validates before insertion, treats an identical report in the same experiment as an idempotent import, and rejects a conflicting ID. `get_run` checks the stored fingerprint on read. Canonical SHA-256 fingerprints use sorted JSON keys and compact separators. The original report fingerprint can be checked against a caller-supplied known hash. Fingerprints detect mismatch and support lineage; they do not authenticate who produced a report. Successful reports preserve payloads. Failure reports retain the exception type and an allowlisted diagnostic category and omit raw exception strings. The ledger keeps a fingerprint of the original failure payload and a separate fingerprint of the stored redacted payload.

## Report and comparison contracts

Legacy Stage 3C reports have implicit report version 1. The ledger accepts a pair of explicit UTC execution timestamps when present. Historical runs did not record start or end timestamps, so lookup returns null for both. Timing remains in seconds, RSS high-water in KiB, and array storage in bytes. The ledger validates input and output fingerprints, model parameters and seed, dependency and code provenance, evaluation metric names and bounds, eligibility counts, status, and the relationship between stored statistics and configuration. A malformed report is rejected. A well-formed failed run has no evaluation results.

The logical configuration hash represents declared settings. The fitted-state hashes identify mappings, sparse interaction state and popularity counts, while the prediction hashes identify ordered recommendation outputs. The report captures which features were actually consumed so lineage does not confuse a manifest check with model usage.

Compare one partition at a time. Dataset and training split fingerprints, cutoff times, relevance, candidates, minimum history, observed eligibility, ranking cutoffs and metric protocol must agree. The dataset fingerprint binds the held-out split identities for this producer. Results from different model parameters may still be comparable. Deltas are reported only for model names shared in both reports. An exact repeat also requires distinct execution IDs, identical model and prediction identity, exact full evaluation payloads, and matching code and dependency provenance. A model registry would additionally manage approved versions and promotion. Stage 3D records observations.

## Reproduce

```bash
PY=/usr/local/py-utils/venvs/pytest/bin/python
ledger_dir=$(mktemp -d /tmp/movieverse-3d-XXXXXX)
db="$ledger_dir/ledger.sqlite3"
"$PY" -B -m experiments.ml_engineering.ledger --db "$db" import temporal-baselines /tmp/<run>/training_report.json
"$PY" -B -m experiments.ml_engineering.ledger --db "$db" experiments
"$PY" -B -m experiments.ml_engineering.ledger --db "$db" list --status success
"$PY" -B -m experiments.ml_engineering.ledger --db "$db" show <run-id>
"$PY" -B -m experiments.ml_engineering.ledger --db "$db" compare <left-run-id> <right-run-id> --partition test
```

Use `list --experiment`, `--model`, `--dataset` or `--identity` for filtered history. A run ID conflict calls for inspecting the existing hash and obtaining the original report. A comparison rejection lists the incompatible fields. An unavailable historical timestamp remains null even if a filesystem timestamp happens to exist. The ledger is local, uses bounded SQLite lock waits, and has no user access control or server. Keep source reports and compact evidence separately if scratch files expire.

## Read-only MLflow assessment

MLflow Tracking adds SDK logging, searching and a shared UI, with parameters and metrics in a metadata backend and larger files in an artifact store. Local SQLite and local artifacts are possible. A tracking server adds an HTTP process and team deployments add access control, durable storage, backups and migrations. The registry adds model versions, aliases and lineage for promotion. [Tracking docs](https://mlflow.org/docs/latest/tracking/) · [Backend stores](https://mlflow.org/docs/latest/tracking/backend-stores/) · [Tracking server](https://mlflow.org/docs/latest/tracking/server/) · [Registry](https://mlflow.org/docs/latest/ml/model-registry/)

PyPI metadata for MLflow 3.18.1 lists Python >=3.10, an Apache license and a 12.6 MB wheel before dependencies. The declared Python minimum permits 3.14, while dependency resolution and runtime compatibility were untested here. The project's release template lists components including Skinny, Tracing, SQLAlchemy, Alembic, PyArrow and scientific libraries. Skinny omits SQL storage, server, UI and data-science dependencies by default. Installed size and server RSS were unmeasured. [PyPI release](https://pypi.org/project/mlflow/3.18.1/) · [Release dependency template](https://github.com/mlflow/mlflow/blob/master/pyproject.release.toml) · [Skinny metadata](https://pypi.org/project/mlflow-skinny/)

Continue deferring MLflow. Existing needs are local integrity checks, repeat verification, and exact cohort comparisons. Reassess when multi-user collaboration, a shared searchable UI, or managed artifact lineage becomes necessary. Keep promotion work in its later milestone.

## Exercises and interview questions

- Why store run ID and logical identity separately? Timing and execution history are meaningful even when the fitted state repeats. Import two distinct fixture runs with equal state hashes.
- What happens when a process exits before commit? SQLite rolls back the incomplete transaction. Repeat the process-exit fixture and inspect the history after reopening.
- Why can two NDCG values be incomparable? The underlying candidates, labels, cutoff, or evaluated cohort may differ. Change one relevance threshold and inspect the rejection.
- What does a validation fingerprint establish? It ties observations to an evaluated partition and ranked results. Compare one validation result separately from test and inspect how corpus provenance differs from runtime metadata.

## Verification status

All 78 focused tests passed in 1.55 seconds. Synthetic checks verified idempotence, conflict handling, deterministic exports, policy rejection, sanitized failures, and rollback after an abruptly terminated child process. A separate one-record synthetic SQLite measurement observed 1.892 ms initialization, 0.203 ms report validation, 2.548 ms registration including its transaction, and 0.601 ms history lookup. Database size was 36,864 bytes and peak sampled process RSS was 23.57 MiB at 5 ms intervals. These observations describe only the fixture workload.

Both original Stage 3C reports were imported into one disposable ledger and retrieved in a fresh Python process. Their execution IDs, canonical report hashes and full report payloads matched exactly. The original training phase timings and RSS high-water marks were retained. Stage 3C wrapper wall times and sampled training RSS remain in the separate Stage 3C evidence. The original reports had no UTC start or end timestamps. No training was rerun.

| Historical-ledger operation | Observed time |
|---|---:|
| Initialize and commit schema | 2.417 ms |
| Validate both reports | 1.193 ms |
| Register both reports in separate transactions | 4.560 ms |
| Retrieve both reports after reopen | 1.108 ms |
| Filter history by model, dataset, identity and status | 0.197 ms |
| Compare validation / test | 0.133 ms / 0.109 ms |

SQLite query planning selected the model identity, dataset, training split and evaluation indexes for exact fingerprint lookups. Both partitions were classified as repeated executions with zero metric deltas. Reimporting both reports added zero rows. A conflicting run ID and a comparison with changed relevance were rejected. Three synthetic failures in a separate ledger were categorized and redacted. The historical ledger held two rows and occupied 53,248 bytes. Peak sampled process RSS across import and reopen was 23.45 MiB at 5 ms intervals. These measurements cover local verification and filesystem work. [Compact logical export and measurements](benchmark_results/stage3d_ledger.json)

The follow-up suite passed 76 tests in 1.66 seconds. The two previously successful rollback and interruption tests were deselected for this run, preserving the original 78-test evidence. Stage 3E is proposed to package the verified sparse state and mappings with a versioned manifest, integrity checks, and fresh-process prediction parity. It has not started.

The read-only preflight matched both original report IDs, runtime records, model identity and exact metrics against the retained Stage 3C evidence. In-memory comparisons classified both partitions as repeated executions with zero metric deltas. Canonical report fingerprints for trusted imports are:

| Run ID | Report SHA-256 |
|---|---|
| `9c27a16c1190440b8fc3f634a5389bce` | `2f53dfe94349cffa78a8c9f0b56e6b547b3b848e484532b89b92516c646d55e9` |
| `81c3bb69912144139e46856c5f132d00` | `6a6d62dd00eab4d321d603a6c65e6d1386a5b7691e5b62689e93ccea0be08af9` |
