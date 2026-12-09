# Stage 3F local model registry

The Stage 3D ledger records what an execution did. The Stage 3E artifact contains the numeric state and inference requests. The registry records which verified artifact versions are eligible for a **disposable offline alias**, with approval recorded as an explicit local command and reason. The command is an operator action without authenticated identity or role-based authorization. No core application reads the registry. [Registry implementation](../experiments/ml_engineering/registry.py) · [Ledger](stage3d_ledger.md) · [Artifact contract](stage3e_artifacts.md)

## Schema and lifecycle

| SQLite table | Responsibility |
|---|---|
| `models` | Model family, description, scope, schema version, and pinned compatibility contract |
| `versions` | Immutable version label, artifact and model fingerprints, source manifest/run, configuration, and verified evidence links |
| `lifecycle` | Append-only state transitions with newly observed UTC timestamps and reasons |
| `decisions` | Promotion and rollback outcomes, reason, policy and evaluation evidence, expected and observed revisions, and previous/target versions |
| `aliases` | The selected version and revision, linked to its last successful decision |

`open_registry` checks the database application ID and schema version, enables foreign keys, and uses a private SQLite path. The registry references the exact package under its existing Stage 3E private scratch root. It creates no artifact copies. Scratch can expire independently of metadata, so `resolve` verifies availability and integrity each time. Keep the original reference available for rollback and revalidate it before future use. Local private storage and checksums detect corruption and version mismatch. Trust in the original manifest, report and parity receipt must come from retained verification evidence. New UTC timestamps record registry actions. Missing historical training timestamps remain missing.

`register` binds the expected artifact digest and model identity to the Stage 3D ledger report and the trusted fresh-process parity receipt. It checks code and runtime provenance, source run ID, feature and training fingerprints, and the request cohort. Identical registration is idempotent. A conflicting label or a second label for the same package is refused. Two separately bound packages may have the same logical model state.

A version moves **registered → validated → approved**. Validation rechecks artifact contents and lineage. Approval is a separate command scoped to local lifecycle verification. Registered or validated versions can be explicitly rejected. An inactive version can be retired. Approval does not move any alias, and active versions cannot be retired.

## Promotion and rollback policy

`offline-reproducibility-v1` pins the first family’s model identity, dataset, training and feature inputs, runtime, regression evidence, and evaluation contract. MovieLens registrations must match the retained Stage 3C model identity and complete evaluation result. A trusted parity receipt supplies existing ranking evidence, so inspection and alias operations revalidate numeric integrity without rerunning prediction parity. This policy supports reproducibility demonstrations. It does not set recommendation quality thresholds, tune models, or select a winner using test metrics. Future quality-based promotion needs a separate validation-only policy and sufficient coverage. The frozen cohort has 14 eligible validation users and nine eligible test users.

`transition` uses an expected revision. Under `BEGIN IMMEDIATE`, it checks the current revision, explicit approval and package integrity, then records the successful decision and moves the alias in the same transaction. Revision zero means the alias does not exist. A rejected attempt can record its reason without moving the pointer. If the process exits before commit, SQLite rolls back both the pointer and the pending decision. Rollback selects an approved compatible artifact that was previously active for that alias, rechecks it, and appends a decision at the next revision. No artifact is deleted by these operations. A private filesystem owner can still change or remove external package files between operations. The offline consumer must resolve and validate again before using an artifact.

## Commands

Use the existing environment. The examples assume an existing Stage 3D ledger entry for the actual source report, a verified private Stage 3E artifact root and a parity receipt from approved evidence. Bracketed shell values are placeholders.

```bash
PY=/usr/local/py-utils/venvs/pytest/bin/python
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
scratch=$(mktemp -d /tmp/movieverse-3f-XXXXXX)
db="$scratch/registry.sqlite3"
reg() { "$PY" -B -m experiments.ml_engineering.registry --db "$db" "$@"; }

reg init
reg register movieverse-baseline v1 --description 'Offline MovieLens baseline' \
  --scope movielens --artifact-root "$artifact_root" --artifact-sha256 "$artifact_sha" \
  --model-sha256 "$model_sha" --ledger "$ledger_path" --run-id "$run_id" \
  --report-sha256 "$report_sha" --receipt "$receipt_file" --receipt-sha256 "$receipt_sha"
reg validate movieverse-baseline v1 --reason 'Verified artifact and lineage'
reg approve movieverse-baseline v1 --reason 'Approved for disposable local verification'
reg eligible movieverse-baseline v1
reg promote movieverse-baseline v1 --expected-revision 0 --reason 'Local verification'
reg resolve movieverse-baseline
reg history movieverse-baseline
```

Use `models`, `versions <model>` and `inspect <model> <version>` for history and provenance. To roll back after a second approved promotion, use `rollback <model> v1 --expected-revision 2 --reason '<reason>'`. If a stale revision is rejected, inspect the current pointer and review the intent before deciding whether to retry.

## Synthetic and full-data verification

All **112 focused tests passed**, including the existing 103. Synthetic packages v1 and v2 use distinct fixture execution and artifact IDs for the same small logical state. The measured lifecycle registered and promoted both, resolved v2 at revision two in a fresh process, and rolled back to v1 at revision three. Tests exercised unapproved selection, corrupt, missing and incompatible rollback targets, stale and concurrent updates, immutable history, and an actual child exit after a pending alias update. Neither the pending pointer nor pending history survived that interruption.

Synthetic measurements observed **3.332 ms** schema initialization, **7.107–10.595 ms** registration, **6.036–8.331 ms** validation, **6.326–6.784 ms** policy evaluation and **5.997–8.246 ms** promotion operations including eligibility and alias writes. Fresh resolve took **27.194 ms** in the CLI and **2.073 s** wall time including startup. Rollback took **20.469 ms** in the CLI. Registry storage was **81,920 bytes**, and the two fixture packages occupied **8,314 bytes** combined. Highest sampled RSS was **193.56 MiB**, sampled every 10 ms. These are bounded synthetic observations, separate from Stage 3E training or inference timings. [Synthetic evidence](benchmark_results/stage3f_registry_synthetic.json)

The original 939,521-byte MovieLens artifact and both its originating report and parity receipt were found. The manifest matches the expected `c7810b3a65bf52d90a48658c2034538065d466cfd84b55eb154267a286ce22aa`. Run `70dfa52d29054658930e334056561737` retains report digest `0f4fe88aed6d604c0ba65a5cc3c5b06eda79c7abee67d40a5b612efddb43e900` and training source digest `547241a3bd9d829e7c3a05dba06868253f108ecf8e5d98694b9d2f023f8d002d` at base revision `af4694a`. The canonical original parity receipt digest is `47e772ab224de3426b3f2ebd9f6e2f2dea5ea3c984ac427ec76119486bb146b2`. Full-data registry acceptance passed. The original report was registered in a new disposable Stage 3D ledger and linked to `movieverse-baseline / stage3e-v1`. Separate committed registration, validation, and approval left the alias unset. Explicit promotion set `stage3f-disposable-offline` to revision 1. Fresh-process resolution returned the original artifact, model identity and originating run. Identical reimport inserted zero rows. A duplicate-label attempt and a byte flip injected into the checksum read were rejected. The original files stayed untouched and the registry retained one version and one successful transition. No package copies, training runs or production activations were created.

| Full MovieLens operation | Observed time |
|---|---:|
| Registry initialization | 2.058 ms |
| Artifact integrity verification | 72.718 ms |
| Registration including commit | 89.850 ms |
| Validation including commit | 64.567 ms |
| Approval including commit | 62.158 ms |
| Policy evaluation | 60.671 ms |
| Activation including commit | 82.651 ms |
| Idempotent registration including commit | 61.077 ms |
| Fresh-process resolution / wall time | 75.693 ms / 1.622 s |

The registry occupied 69,632 bytes and referenced the original 939,521-byte artifact. Peak sampled RSS was 189.91 MiB for registry verification and 188.05 MiB for fresh resolution at 10 ms intervals. The timings describe a local single-artifact verification. Full-data rollback was not attempted with only one retained package. The synthetic verification retains the multi-version rollback and failure evidence. [Full registry evidence](benchmark_results/stage3f_registry_full.json)

## Stage 3G read-only readiness assessment

[FastAPI lifespan](../app/main.py) currently loads ratings from PostgreSQL and trains [MovieRecommender](../app/recommender/model.py). Ordinary database startup failures and the tolerated unavailable-model condition are distinct. The [similar-item endpoint](../app/api/recommendations.py) queries neighbors of a movie and enriches results from the current catalog. Stage 3E verifies personalized rankings from known-user request contexts and reconstructs normalized state for that adapter. Those predictions do not establish similar-item endpoint parity. Stage 3F resolves a checked private reference and does not provide an application runtime loader.

Before Stage 3G, obtain separate approval to resolve Linux Python 3.12 dependencies in an isolated environment from pinned candidates. Verify distribution availability, Alembic and a bounded TestClient smoke before running SQLite/mock regression. The Python 3.14 attempt encountered missing Alembic and a separately reproduced TestClient stall. Keep external and PostgreSQL integration opt-ins disabled by default. Use a separate guarded PostgreSQL plan if an approved regression needs actual dialect behavior. [Runtime gate and planning estimates](stage2_reproducibility.md#linux-core-gate)

Under separate serving approval, define a serving-compatible artifact format/runtime contract, reverify original item-neighbor outputs, and test movie ID mapping, ordering and ties, similarity semantics, unrated and unknown titles, catalog enrichment, exact response schema, and 404/503 behavior. Define what happens on missing/corrupt/incompatible or unavailable active versions before changing startup, and preserve liveness/readiness and existing catalog behavior. Any model version exposure requires an explicit API contract decision. Verify parity in the intended Python 3.12 stack and exercise restart and rollback at a clear activation boundary before making performance claims. Watchlist authentication and ownership remain a separate prerequisite before public write access.

## Interview practice

- Why can two versions have identical model identity but different artifact hashes? Repackage a toy fixture under a distinct source execution.
- How does a single transaction prevent pointer and history drift? Trace `transition`, then use the interruption test to explain the recovery.
- How do approval and promotion differ? Demonstrate validation without approval and approval without alias activation.
- Which failures block rollback? Simulate a missing file and inspect the prior alias and rejection reason.
- Why should model quality use validation and sufficient coverage? Compare the frozen cohort with a planned cold-start assessment and explain why the test snapshots remain fixed.


### Proposed approval sequence for Stage 3G

1. Under a separate environment approval, create an ignored or disposable Linux Python 3.12 environment. Resolve Linux-compatible pins including Alembic and its migration dependencies, check the installed packages, and run a bounded minimal Starlette TestClient smoke before involving MovieVerse.
2. Run the intended SQLite/mock core regression with the unreachable loopback PostgreSQL default and PostgreSQL opt-ins unset. Record dependency, collection, and suite results separately. Keep the serving gate open unless the intended runtime passes.
3. Under a separate artifact/serving approval, assess the current exact Python 3.14.2 manifest gate and define a versioned Python 3.12 compatibility path with trusted fixtures. Compare current item-to-item neighbors, scoring and ordering with the proposed serving loader on equivalent evidence. Include duplicate/tied similarities, unknown and unrated movies, self-exclusion, catalog enrichment, and response-schema and error-contract checks. Keep the offline user-ranking adapter separate.
4. Only after parity, design a guarded startup resolution and fallback policy, health/readiness behavior, and explicit alias-and-process rollback workflow. Rehearse failure, restart and rollback with an isolated app before considering deployment.

The environment and regression gate work is tracked separately in the [Stage 3G Linux core runbook](stage3g_linux_core.md).
