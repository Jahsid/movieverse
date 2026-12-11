# Stage 3G-8 serving rollback and controlled benchmark

Stage 3G-8 uses the existing opt-in item-similarity initialization path. Fitting remains the default. The test harness and benchmark require an authorized local socket-pair context and verified external network and PostgreSQL denial. No production service, registry or deployment is involved. [Application configuration](stage3g6_serving_integration.md#configuration) · [Frozen benchmark protocol](stage3g7_serving_reliability.md#frozen-stage-3g-8-benchmark-protocol)

## Exact package restoration and storage

The historical scratch packages had expired. The trusted manifests remained embedded in the Stage 3G-4 and Stage 3G-6 receipts. Canonical JSON reproduced the exact trusted SHA-256 of each manifest. One offline fit of the unchanged reference model independently reconciled the full MovieLens source to 9,742 movies, 100,836 unique ratings, 610 users, 9,724 rated movies, 18 unrated movies and 353,083 stars, with zero duplicate user/movie keys, missing movie references or invalid ratings.

Numeric serialization matched all five historical descriptors in both manifests byte for byte. The verified 9,724 × 610 CSR had 100,836 nonzero entries, float64 data, int32 indices and offsets and int64 ordered axes. The state SHA-256 remains `fefb846818ae6060ee619766ea8735b470639970f24ecdf4d1fd8937f81a2bd9`. The reconstruction execution is `3e63d6f8eb564a9f8eb332e213dbb244`. Manifest lineage still identifies the historical training execution `859939e2d6e145a491389fe14f210a62` and migration `4ca727d496ac41c69b899000acdbb5c1`. Restoration is a new recorded event with unchanged historical package identities.

| Package | Trusted manifest SHA-256 | Bytes |
|---|---|---:|
| Experimental parent | `830028f8ca975d4f6cd317a04fcfaf26c198c3b5a604409a7c69f4b680767089` | 1,333,709 |
| Standalone serving | `bfe9914f0bc43ce88a620dae440200b5dbb7676cf5d840cfc6e2b6b012bfd2d7` | 1,333,959 |

Both packages are retained under private, mode-0700 `.venv/serving-artifacts/artifact-<manifest-sha256>` with the existing Git ignore rule covering the root. Verified publication used same-filesystem staging and rejected existing destinations. Total payload is **2,667,668 bytes** under the 16 MiB cap. The legacy reader's unchanged policy requires a temporary private `/tmp/movieverse-3g4-*` root for re-verification of the parent. The standalone loader can directly use the persistent private root. The experimental parent is outside the application serving contract.

A future restoration requires approval before another reference fit. Reproduce the canonical manifests from the trusted receipts and verify their SHA-256 values before writing. With pinned Python, use `experiments.ml_engineering.item_artifact.prepare(rows)` on reconciled source tuples once, then `numpy.save(..., allow_pickle=False)` for each returned numeric array. Require all five sizes and digests to match both manifests. Validate the parent with `item_artifact.read_package` in its legacy private scratch root and the v2 package with `serving_artifact.load` using the trusted standalone digest in an isolated process. Publish only after these checks and frozen parity pass. For already-restored packages, inspect digests with `sha256sum .venv/serving-artifacts/artifact-*/manifest.json` and compare payload hashes to the trusted receipt. To clean up, stop any process configured to use the packages, confirm the exact Git-ignored directory and remove only the approved private package copies. Keep historical receipts and avoid removing the core venv.

Fresh artifact-only verification blocked raw CSV opens, SQLite connections, socket creation and native connects. It reproduced the retained digest for 96 exact ordered predictions, including four-decimal values and zero unrounded distance difference. All 76 tie-group observations and 33 cutoff memberships were covered by matching the retained ordered results. No general tie-order guarantee follows.

## Restart-based version rollback

Two independently migrated synthetic releases had separate manifest fingerprints and migration executions for the same real synthetic originating fit, numeric state and rating population. The actual app started A, then explicitly selected B on restart, then restored A on restart. Trusted loaded identities, recommendations, readiness, startup session closure and state cleanup matched the expected sequence. Missing, corrupt, untrusted, runtime-incompatible, implementation-incompatible and population-mismatched targets failed closed. A was restored and verified after each rejection.

To rehearse an approved rollback, select an accessible compatible prior **standalone** manifest digest, change `MOVIEVERSE_ARTIFACT_SHA256` explicitly, restart, then verify readiness and fixed recommendation requests. Preserve the previously valid configuration if a target is rejected. If necessary, the existing explicit restart in `fit` mode remains the operational fallback. This procedure uses no active alias or transaction across the process restart. It provides no hot switching or zero-downtime guarantee. [Rollback tests](../experiments/ml_engineering/test_serving_rollback_benchmark.py)

## Measurement method

The read-only disposable SQLite fixture was generated separately from the two original CSVs. It contains identical metadata and interactions for both modes and was reconciled to the restored package's population fingerprint. Each worker uses one local thread for numerical libraries, one new TestClient lifespan and the same 96 ordered requests. Readiness and liveness must pass and complete ordered payloads must reproduce the Stage 3G-5 response digest. Each worker exercises one model initialization and clean shutdown.

The external harness samples direct worker RSS and scratch at a 20 ms target. Timed seams wrap the real query, pivot, CSR and estimator operations and the standalone loader's fingerprint, bounded file reads, NPY decode and state checks. `lifespan_entry` starts immediately before entering TestClient. `first_ready_from_entry` includes that same entry time and the first readiness request. `worker_imports` starts at the benchmark worker function before app and numerical imports. Process wall time also includes the guard and other setup. Artifact read and validate, artifact load and reference train are inclusive intervals whose subphases overlap. Do not add those intervals to their children.

First request is separated from the remaining 95 in-process requests. Rated, unrated and unknown groups are summarized separately. The nearest-rank P95 position is `ceil(0.95 × n)`; with three observations in a class it is the maximum. Raw per-request elapsed times and status codes are retained. Fresh worker processes have unspecified cache warmth. Request timings cover sequential in-process TestClient calls, with no production network or load inference. [Timing worker](../experiments/ml_engineering/serving_benchmark.py)

## Observed results

All six workers passed the same response digest with 90 rated 200, three unrated 200 and three unknown 404 responses per worker. All exited successfully. The shared 4,091,904-byte SQLite fixture remained byte-identical. Fixture preparation took 1.522 seconds inside its worker. Restoration and fresh verification workers took 33.980 and 6.063 seconds respectively. Rollback verification took 10.993 seconds. Three focused tests passed, including the rollback sequence and benchmark aggregation checks. Collection and tests reported the existing Starlette HTTPX deprecation warning. The historical core regression was preserved without rerunning it because no core source changed.

| Pair and order | Mode | Lifespan entry | First ready from entry | First request | Rated median / P95 | Worker wall | Peak RSS |
|---|---|---:|---:|---:|---:|---:|---:|
| 1.1 | Fit | 1.280 s | 1.299 s | 11.918 ms | 6.604 / 9.562 ms | 9.222 s | 392,792 KiB |
| 1.2 | Artifact | 1.417 s | 1.436 s | 12.193 ms | 6.650 / 9.472 ms | 9.218 s | 293,044 KiB |
| 2.1 | Artifact | 0.911 s | 0.930 s | 14.983 ms | 7.984 / 14.491 ms | 8.929 s | 292,832 KiB |
| 2.2 | Fit | 1.296 s | 1.314 s | 12.767 ms | 7.022 / 11.835 ms | 9.338 s | 384,508 KiB |
| 3.1 | Fit | 1.904 s | 1.920 s | 13.751 ms | 6.913 / 11.868 ms | 9.895 s | 393,932 KiB |
| 3.2 | Artifact | 0.953 s | 0.978 s | 13.198 ms | 7.420 / 14.324 ms | 9.322 s | 292,608 KiB |

Fit startup median was **1.296 s** with a range of 1.280–1.904 s. Artifact median was **0.953 s** with a range of 0.911–1.417 s. The difference of medians was **0.343 s (26.4%)** lower for artifact mode. Paired differences, artifact minus fit, were +0.136, −0.384 and −0.951 seconds. The artifact path was slower in one pair. Median first-ready time was 1.314 s for fit and 0.978 s for artifact. Maximum sampled RSS was 393,932 KiB for fit and 293,044 KiB for artifact. Additional sampled scratch peaked at 7,208,960 bytes. The retained packages occupy 2,707,456 allocated bytes in the workspace. The disposable benchmark database and temporary duplicates were removed after verification.

| Timed startup seam, median | Fit | Artifact |
|---|---:|---:|
| Startup session factory | 0.045 ms | 0.048 ms |
| Rating query and materialization | 233.701 ms | 225.569 ms |
| Dense pivot | 105.679 ms | — |
| Fit CSR preparation | 40.771 ms | — |
| Reference training, inclusive | 245.593 ms | — |
| Persisted-population fingerprint | — | 364.416 ms |
| Artifact read and validate, inclusive | — | 282.258 ms |
| Bounded artifact file reads | — | 1.044 ms |
| NPY decode | — | 0.315 ms |
| Artifact state validation | — | 234.234 ms |
| Artifact load, inclusive | — | 295.924 ms |
| Estimator fit or reconstruction | 6.846 ms | 7.758 ms |

These seam medians are independently calculated observations. Inclusive boundaries overlap. Uninstrumented work and scheduling also contribute to measured startup. This table does not causally attribute the end-to-end difference to one phase. Artifact mode avoids the dense pivot but still reads ratings, validates their population and rebuilds the estimator.

| Subsequent request group, pooled | Mode | Count | Min | Median | Max | Mean | P95 |
|---|---|---:|---:|---:|---:|---:|---:|
| Rated 200 | Fit | 267 | 5.316 ms | 6.831 ms | 13.980 ms | 7.322 ms | 11.568 ms |
| Rated 200 | Artifact | 267 | 5.291 ms | 7.307 ms | 22.626 ms | 8.106 ms | 13.832 ms |
| Unrated 200 | Fit | 9 | 3.260 ms | 4.659 ms | 11.744 ms | 6.118 ms | 11.744 ms |
| Unrated 200 | Artifact | 9 | 3.209 ms | 3.643 ms | 4.870 ms | 3.712 ms | 4.870 ms |
| Unknown 404 | Fit | 9 | 2.967 ms | 3.551 ms | 6.420 ms | 3.912 ms | 6.420 ms |
| Unknown 404 | Artifact | 9 | 3.038 ms | 3.889 ms | 4.431 ms | 3.744 ms | 4.431 ms |

The artifact group had higher pooled median and P95 for rated requests. Three startup pairs and small per-class request samples do not establish production performance. Keep **fit as the default** and keep the **artifact path optional** for verified pinned populations. Defer optimization. If separately approved and motivated by an operational requirement, profile population hashing and state validation in a matched environment before proposing changes. Preserve all integrity and compatibility checks. [Raw requests, individual timings and full receipt](benchmark_results/stage3g8_rollback_benchmark.json)

## Learning and proposed closeout

Trace each measured seam to the actual lifespan or loader, calculate nearest-rank P95 from five values, and explain why inclusive medians cannot be summed. Reproduce a fixture-only A → B → A configuration change and explain the difference between a package digest and a logical-state digest.

Stage 3G-9 requires separate approval. Proposed closeout covers acceptance and evidence reconciliation, an operator runbook review, explicit rollout and security prerequisites, and a learning checkpoint. Live PostgreSQL equivalence, production activation, concurrent load and watchlist public-write authorization remain unverified. R01–R11 remain unchanged and personal mastery remains Not assessed.
