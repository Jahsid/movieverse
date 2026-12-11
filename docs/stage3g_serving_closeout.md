# Stage 3G model-serving closeout

**Accepted at isolated application-verification scope.** Fit remains the default. Artifact initialization is an explicit opt-in governed by a trusted digest, exact runtime and source compatibility, and the startup rating-population hash. Stage 3 is **7 of 10 milestones complete**. Stage 3H remains pending approval.

## Acceptance matrix

These are retained observations from separate scopes. Test selections overlap. The closeout ran byte, version, history and record checks without repeating tests or benchmark workers.

| Gate | Acceptance and implementation | Environment and observed verification | Remaining boundary |
|---|---|---|---|
| 3G-1 · Runtime | Verify exact hashes and pins and import dependencies. Persistent installation follows the restoration runbook. | Linux CPython 3.12.3. All 64 pins matched, Alembic imported and `pip check` passed. The initial default-sandbox lifespan smoke stalled. The later persistent venv restoration is recorded separately. [Initial record](benchmark_results/stage3g_linux312_attempt.json) · [Persistent restoration](stage3g4_item_artifact.md#restored-development-environment) | Platform-specific pin set. Smoke completion depended on the subsequent diagnosis. |
| 3G-1R · Diagnosis | Isolate the smallest failing operation and compare guarded contexts using the diagnostic probes and [guard](../experiments/ml_engineering/item_http_guard.py). | Default Linux sandbox returned EPERM on Unix socket-pair send and stalled the cross-thread loop path. Narrow authorized local-I/O context passed the socket-pair, portal and bounded TestClient lifespan probes with external networking guarded. [Diagnostic record](benchmark_results/stage3g1r_portal_diagnosis.json) | No evidence of a dependency root cause. Starlette's HTTPX warning is separate. |
| 3G-2 · Linux core regression | Run the complete [core suite](../tests/) with SQLite/mocks and no live PostgreSQL. | Pinned 3.12.3 guarded context. 168 collected, 165 passed, three expected live PostgreSQL skips. [Regression record](benchmark_results/stage3g2_linux312_regression.json) | The complete rerun after core code changed is in 3G-6. |
| 3G-3 · Contract audit | Trace [lifespan](../app/main.py), [model](../app/recommender/model.py), [service](../app/services/recommendation_service.py), [route](../app/api/recommendations.py) and known failure behavior. | Read-only review. Identified item similarity as a distinct serving contract from offline user-history ranking. Froze parity and tie rules. [Architecture and parity audit](stage3g3_serving_audit.md) | This audit did not run an application or measure performance. |
| 3G-4 · Item artifact | Validate numeric format, CSR, entity maps and model-only parity with [prototype](../experiments/ml_engineering/item_artifact.py) and [tests](../experiments/ml_engineering/test_item_artifact.py). | Pinned 3.12.3, synthetic tests and one full-source reconstruction/fresh load. 22 passed. 96/96 model results matched for 32 IDs at k=1,5,20 with zero unrounded distance difference, 76 tie-group observations and 33 cutoff ties. [Full record](benchmark_results/stage3g4_item_artifact_full.json) | Original contract remains experimental. This gate exercised no HTTP. |
| 3G-5 · Service and HTTP | Compare both models through the actual service and route and exercise original lifespan separately using [parity harness](../experiments/ml_engineering/test_item_http_parity.py). | Guarded 3.12.3, SQLite. Six tests passed after harness corrections. 96/96 full service and HTTP pairs matched. Two initial cleanup assertions observed state after fixture reset, then passed after moving the assertions immediately after shutdown. An initial socket probe was corrected before smoke success. [Receipt](benchmark_results/stage3g5_item_http_parity.json) | Artifact injection was a test seam. The original lifespan remained fit-only at this stage. |
| 3G-6 · Actual integration | Isolate the [application loader](../app/recommender/serving_artifact.py), [migration](../experiments/ml_engineering/migrate_item_artifact.py) and [startup tests](../experiments/ml_engineering/test_serving_startup.py). Verify opt-in, strict population match, fail-closed and explicit fit rollback. | Guarded 3.12.3. Five payloads copied byte for byte, 96/96 fresh predictions and actual-lifespan HTTP pairs matched. 38 focused passes and one full-data lifespan pass. The previous full 3G-5 injection case was deliberately excluded from the rerun to avoid another fit. Complete core rerun collected 168 with 165 passed, three expected PostgreSQL skips and one known warning. [Integration receipt](benchmark_results/stage3g6_serving_integration.json) | SQLite/mock isolated app behavior. No operational PostgreSQL proof. |
| 3G-7 · Failure and recovery | Use actual lifespan and [disposable fault tests](../experiments/ml_engineering/test_serving_reliability.py) to prove cleanup, recovery and fit-mode rollback. | Guarded 3.12.3. 47 new, 11 prior startup and nine core health tests passed (67 in this stage). Genuine file permission denial, deterministic injected I/O and estimator failures, four repaired-input restarts and running-model storage loss verified. [Reliability receipt](benchmark_results/stage3g7_serving_reliability.json) | Rehearsals use disposable inputs and same-process lifecycle restarts. No genuine resource exhaustion or operational incident recovery. |
| 3G-8 · Version rollback and benchmark | Use [two-version tests](../experiments/ml_engineering/test_serving_rollback_benchmark.py) and [matched worker](../experiments/ml_engineering/serving_benchmark.py). | Guarded 3.12.3. Byte-restored both historical packages. Three focused tests passed. A → B → A and six closed rejections followed by valid restart passed. Six fresh workers shared one read-only SQLite fixture and reconciled 576 HTTP responses. [Benchmark receipt](benchmark_results/stage3g8_rollback_benchmark.json) | No hot rollout, registry activation, cache control, real network latency or concurrent load verification. |

## Persistent package identities

Both packages remain in owner-private, Git-ignored `.venv/serving-artifacts/artifact-<digest>`. The closeout matched both trusted manifests, owner and directory mode, exact inventories, sizes and all ten numeric file checksums. The two sets of five numeric descriptors are identical. Contents total **2,667,668 bytes**.

| Role | Trusted manifest SHA-256 |
|---|---|
| Experimental parent | `830028f8ca975d4f6cd317a04fcfaf26c198c3b5a604409a7c69f4b680767089` |
| Standalone serving | `bfe9914f0bc43ce88a620dae440200b5dbb7676cf5d840cfc6e2b6b012bfd2d7` |
| Shared model state | `fefb846818ae6060ee619766ea8735b470639970f24ecdf4d1fd8937f81a2bd9` |

The historical fit `859939e2d6e145a491389fe14f210a62` produced the original state. Migration `4ca727d496ac41c69b899000acdbb5c1` bound the unchanged numeric payload to the standalone loader. Restoration `3e63d6f8eb564a9f8eb332e213dbb244` reconstructed the bytes under the exact historical manifests and published verified private copies. The closeout performed no fit, migration, restoration or model load. [Restoration instructions and evidence](stage3g8_rollback_benchmark.md#exact-package-restoration-and-storage)

## Current initialization and request path

```mermaid
flowchart TD
    A[FastAPI lifespan resolves mode and opens startup session] --> B[Read persisted user movie rating tuples]
    B --> C[Fit default: pandas pivot to movie by user and CSR]
    B --> D[Artifact opt-in: hash bounded rating population]
    D --> E[Validate private v2 package against trusted digest and exact runtime]
    E --> F[Match population and restore CSR and ordered movie mappings]
    C --> G[Fit brute-force cosine neighbors over CSR]
    F --> G
    G --> H[Publish trained MovieRecommender to app.state]
    H --> I[Similar-item endpoint calls service and enriches neighbors]
    H --> J[Readiness requires a trained model and SELECT 1]
    H --> K[Shutdown closes startup session and clears app.state]
```

`app.main.lifespan` handles mode resolution, rating reads and model publication. In default fit mode, ordinary training failures and empty data leave the model unavailable. Query failure or MemoryError aborts startup. In opt-in artifact mode, [read_package and load](../app/recommender/serving_artifact.py) check the content and rebuild the original brute-force cosine estimator from restored CSR. Artifact mode fails closed on invalid configuration, population or initialization. Configuration failures can precede opening a session. Opened startup sessions close on failure and shutdown.

Both paths feed the same [route](../app/api/recommendations.py) and [service](../app/services/recommendation_service.py), which excludes the seed at model level, enriches in neighbor order and rounds similarity to four decimals. Model unavailability returns 503 before catalog lookup. With a trained model, known unrated movies can return empty results and missing catalog IDs return 404. `/health` remains static. The Stage 3E personalized ranking package and Stage 3F offline alias use a separate model contract and cannot initialize this serving path.

## Independent benchmark reconciliation

Recomputed each worker's class counts and timing statistics from the unrounded request records and checked all successful exit flags, initialization counts and ordered response digests against Stage 3G-5 and 3G-6. Each worker returned 90 rated 200, three unrated 200 and three unknown 404 responses. First request is included in the 96 correctness checks and excluded from subsequent latency groups.

| Pair and actual order | Fit startup | Artifact startup | Artifact minus fit |
|---|---:|---:|---:|
| 1 · fit → artifact | 1.280 s | 1.417 s | +0.136 s |
| 2 · artifact → fit | 1.296 s | 0.911 s | −0.384 s |
| 3 · fit → artifact | 1.904 s | 0.953 s | −0.951 s |

| Summary | Fit | Artifact |
|---|---:|---:|
| Median startup | 1.296 s | 0.953 s |
| Median first readiness | 1.314 s | 0.978 s |
| Subsequent rated median / nearest-rank P95 | 6.831 / 11.568 ms | 7.307 / 13.832 ms |
| Subsequent rated observations | 267 | 267 |
| Maximum sampled worker RSS | 384.7 MiB | 286.2 MiB |

The difference of startup medians is **0.343 s (26.4%)** with **25.6% lower maximum sampled RSS** in artifact mode. Artifact was slower in one startup pair and had higher observed rated median and P95. Additional sampled scratch peaked at **6.88 MiB**. Median artifact-mode population hashing was **364 ms** and inclusive artifact loading was **296 ms**. Rounding applies after subtraction and aggregation from original values. For example, subtracting already rounded pair-one values yields 0.137 s, while the raw difference rounds to 0.136 s. Inclusive timings overlap, and six workers give local observations with unspecified cache warmth and sequential in-process requests. [Raw records](benchmark_results/stage3g8_rollback_benchmark.json) · [Independent recomputation](benchmark_results/stage3g9_closeout.json)

## Rollout prerequisites and unresolved risks

| Open item | Required gate |
|---|---|
| Live PostgreSQL artifact-mode equivalence and actual operational population | Approve a disposable PostgreSQL fixture and dialect parity. Confirm authorized operational data equivalence separately before rollout. |
| Population changes after startup | Define an explicitly approved data-refresh and restart process. Startup identity is a snapshot check. Continuous synchronization is unverified. |
| Concurrent load, cache warmth, production latency and startup gains | Approve a production-representative performance exercise with explicit isolation and monitored conditions. The SQLite observations remain local. |
| Production deployment or registry activation | Separate release approval, verified environment and trusted package delivery, readiness checks and tested rollback. Stage 3F personalized-ranking aliases remain out of scope. |
| Version rollback availability | Procedure requires a controlled restart and a compatible prior package or explicit fit-mode restart. Zero-downtime recovery remains unverified. |
| Watchlist public writes | Resolve authentication and ownership authorization before any public exposure. |
| Starlette HTTPX deprecation | Evaluate transport and pin changes under Stage 3H or separate dependency approval. |
| Workspace persistence and secrets | Keep the private ignore rule and retain an independently authorized trusted backup if operational recovery is required. Codespaces workspace storage alone is subject to deletion. Never publish credentials or interaction arrays. |

[Operator procedure and recovery](stage3g6_serving_integration.md#operator-procedure) · [Learning checkpoint](learning/stage3g_checkpoint.md) · [Stage 3H and Git checkpoint proposal](#proposed-stage-3h-and-git-checkpoint)

## Proposed Stage 3H and Git checkpoint

Stage 3H remains read-only planning here. Keep `tests/` as the core unit, API, schema, ingestion, frontend-contract and SQLite/mock regression job. Keep live PostgreSQL migration and integration tests behind deliberate opt-in with a disposable database. Separate the offline [ML evaluation, training, ledger and registry suites](../experiments/ml_engineering/) from Python 3.12 item-artifact and guarded serving tests. Pin each verified runtime and dependencies and check that both fit/default and explicit opt-in fixtures compile and execute in the intended runtime. Prefer synthetic numerical fixtures and immutable compatibility checks in routine CI. Gate full MovieLens, benchmark and private artifact tests on a separate explicit run with approved inputs and budget.

A future Actions design can run cheap checks first, apply path filters, bound runtime and use cancellation or concurrency controls to avoid redundant jobs. Before enabling it, confirm included compute and artifact-storage allowance and use budgets and retention caps. Keep secrets unavailable to untrusted changes and omit operational database URLs. Apply minimal job permissions, no ingress or live external service access, and an explicitly reviewed local-I/O test setup. Report passed, failed, skipped and excluded tests separately. Retain compact reports or check summaries with runtime and source provenance. Avoid raw ratings replicas, generated packages and venv uploads. No workflow or dependency changes are part of this closeout.

Proposed local commits after separate approval:

The tracker/audit foundation and 3G-1 through 3G-3 receipts already in HEAD need no duplicate commit.

1. **Verify isolated item artifacts and endpoint parity.** Commit the 3G-4 prototype and tests, 3G-5 guarded launcher and HTTP harness, and their historical receipts and runbooks.
2. **Add opt-in artifact initialization and recovery verification.** Commit the 3G-6 application changes, migration and lifespan tests, 3G-7 reliability tests, and matching receipts and documentation hunks.
3. **Record version rollback benchmarks and close model serving.** Commit 3G-8 worker and tests, both 3G-8 and 3G-9 receipts, closeout and learning docs, and relevant roadmap, inventory and career hunks.

Use selective staging for shared tracker files. Review the proposed staged names and contents against both dependency and raw-data boundaries, and exclude generated artifacts, envs, caches, SQLite databases and secret-bearing files. No changes have been staged.
