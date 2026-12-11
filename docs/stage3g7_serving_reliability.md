# Stage 3G-7 serving reliability and recovery

The reliability harness exercises the existing FastAPI lifespan, actual artifact-mode startup and standalone loader with disposable synthetic packages and in-memory SQLite. The harness uses the same application object across tested restarts, with a new TestClient lifespan and startup database session each time. The retained full-data Stage 3G-4 and 3G-6 packages are checked for integrity and never used for destructive tests. [Reliability tests](../experiments/ml_engineering/test_serving_reliability.py) · [Actual lifespan](../app/main.py) · [Standalone reader](../app/recommender/serving_artifact.py)

## Fault coverage

| Boundary | Faults | Mechanism and expected result |
|---|---|---|
| Configuration | Unsupported mode, absent root or digest, malformed digest, relative root | Actual environment settings. Reject before creating a startup database session. |
| Filesystem and integrity | Missing package, manifest or payload, shortened payload, flipped byte, extra file, symlink root or payload, unavailable root, parent traversal, unsafe root mode, untrusted digest, invalid declared length | Actual file operations or manifest edits on private synthetic copies. Reject before model publication. |
| File permission and I/O | Unreadable payload, interrupted read, storage I/O error | Probe actual permission denial first. Use a clearly labeled narrow synthetic exception only when permission bits are bypassed. Interrupt and I/O-error cases inject exceptions into the numeric payload read seam. |
| Compatibility and state | Wrong schema or contract, Python or SciPy version mismatch, altered implementation hash, state digest mismatch, duplicate entity mapping, invalid CSR offset | Edit metadata or a numeric array on a private copy. Recompute fixture checksums where needed to exercise the intended deeper validation. |
| Persisted ratings | Missing or additional tuple, equal-count changed rating, movie or user ID, failed query | Use actual changed SQLite data. Simulate query failure at the startup session query seam. Reversed actual query ordering must still produce the same population fingerprint. |
| Reconstruction | Numeric load, CSR construction, mapping restoration, estimator initialization or fitting, controlled MemoryError | Inject a deterministic exception at the named seam without substituting the complete loader. Verify the failing operation sees no published model. |

All artifact startup failure cases require a closed startup session when one was opened, no partial model and no attempt to train through the default fallback path. Config failures raise before session creation. Ordinary artifact failures expose the existing sanitized startup error. Controlled MemoryError propagates as MemoryError. These are startup failures, measured separately from HTTP 503 responses on a running application.

Default startup behavior is checked with existing fit-mode tests. Valid input starts a trained model. Empty input and ordinary training failure leave the process live and recommendations unavailable. A failed ratings query or training MemoryError aborts startup. Cleanup is exercised on each applicable path.

## Recovery and operational scope

The restart cases begin with a known-good response set. They invalidate one disposable package, one persisted rating or estimator fitting, observe failed startup, restore the same input or seam and restart through the actual lifespan. Recovery checks readiness, liveness, recommendation response equality and cleanup. These timings measure local fixture operations and are unrelated to production incident recovery targets.

The storage-loss case removes the package from its configured location while the model is already in memory. The running model continues answering requests. Database probe failure still yields readiness 503, and restoring the probe restores readiness. A subsequent artifact-mode restart fails with the package still missing. Switching explicitly to `fit`, removing artifact configuration and restarting restores the same recommendation responses. The startup compatibility check does not continuously synchronize ratings or revalidate artifact availability. [Configuration and rollback mechanics](stage3g6_serving_integration.md#configuration)

## Reproduction and practice

Use the existing pinned `.venv/core-py312` and the narrow authorized [TestClient guard](stage3g5_item_http_parity.md#reproduction-and-learning). Keep the clean SQLite test environment and disabled PostgreSQL opt-in. Set `MOVIEVERSE_INTEGRATION_ROOT` to a private scratch path to opt into the test harness. No full-data package is loaded by the reliability suite.

```bash
new=experiments/ml_engineering/test_serving_reliability.py
prior=experiments/ml_engineering/test_serving_startup.py
run_guarded 25 smoke
run_guarded 60 -p no:cacheprovider --collect-only -q "$new" "$prior"
run_guarded 180 -p no:cacheprovider -q -s "$new" "$prior" \
  -k 'not recovery and not storage_lost_after_start and not test_full_lifespan_integration'
run_guarded 180 -p no:cacheprovider -q -s "$new" -k 'recovery or storage_lost_after_start'
run_guarded 180 -p no:cacheprovider -q -ra tests/test_health.py
```

Independently truncate a disposable NPY payload and trace the rejected byte count through the loader and lifespan. Change one rating while preserving row count and explain why the snapshot hash fails. Demonstrate storage loss before and after a successful load and explain the difference between readiness 503, startup failure and explicit rollback. Personal mastery remains Not assessed.

## Proposed Stage 3G-8

Seek separate approval to define and rehearse version-based serving rollback with only approved item-similarity artifacts. Validate each target's exact manifest, runtime, population and availability before a guarded selection and controlled restart, then verify readiness and a fixed request sample. A failed candidate should preserve the previously selected version. Keep fallback to fit explicit. The Stage 3F personalized-ranking alias remains unrelated. Separately approve a matched benchmark of fit and artifact initialization under equivalent fixture, pinned runtime, process and thread configuration. Collect fresh-process phase timings, sampled RSS, package/storage costs and multiple paired readiness and request-latency observations. Isolated reliability timings do not predict production behavior.

## Verified results

Stage 3G-7 passed on December 10, 2026. The worker's identity genuinely received `PermissionError` opening a chmod-000 disposable payload. No permission exception substitute was needed. The interruption, I/O, retrieval, numeric-decoding, CSR, mapping, estimator and MemoryError faults were simulated. All observed startup rejections preserved the no-fallback and cleanup contracts. No application code changes were needed.

The four restart checks recovered the baseline responses after missing package, corrupted bytes, a changed rating and injected estimator failure. From restoring inputs through clean shutdown, the local observations were 90.014, 52.447, 51.708 and 48.894 ms respectively. The storage-loss test preserved in-memory responses, verified database readiness recovery, rejected a later artifact restart and completed an explicit fit-mode restart with artifact settings removed.

| Phase | Wall time | Peak sampled RSS | Peak sampled additional scratch |
|---|---:|---:|---:|
| TestClient smoke | 1.552 s | 66,500 KiB | 20,480 bytes |
| Experiment collection | 9.167 s | 250,016 KiB | 32,768 bytes |
| Fault verification and prior startup tests | 10.455 s | 268,508 KiB | 1,802,240 bytes |
| Recovery and rollback | 10.643 s | 267,172 KiB | 2,007,040 bytes |
| Existing core health and startup | 10.904 s | 265,156 KiB | 1,945,600 bytes |

The experiment collection found 59 cases. The fault phase passed 53 (42 new and 11 prior), the recovery phase passed five new cases and the targeted core phase passed nine. There were no failures, skips or errors. Test partitioning deliberately left the existing full-data integration case unexecuted. Each pytest phase had the known Starlette TestClient HTTPX adapter deprecation warning. No application source change triggered a complete core rerun, so the Stage 3G-6 165-pass regression remains the latest complete result. The workers finished within their bounds using SQLite or mocks, with local socket-pair access and verified socket/connect and psycopg denial. [Compact evidence](benchmark_results/stage3g7_serving_reliability.json)

### Frozen Stage 3G-8 benchmark protocol

No benchmark workers have run. Use one disposable full-source SQLite fixture for both modes. Prepare and reconcile it outside the timed workers against the original fingerprints and the 9,742 catalog movies, 100,836 ratings, 610 users, 9,724 rated movies, 18 unrated movies and 353,083 total stars. Recheck the stored interaction digest against the verified migrated manifest. Pin the Python 3.12.3 environment, all dependency versions, numerical thread counts to one and the local socket-pair and database guards.

Run exactly six sequential fresh workers in this paired order.

| Pair | First mode | Second mode |
|---|---|---|
| 1 | Fit | Artifact |
| 2 | Artifact | Fit |
| 3 | Fit | Artifact |

Each worker starts one actual application lifespan and sends the 96 existing frozen requests in receipt order. The first request counts toward the 96. Report it separately and exclude it from the subsequent in-process latency summaries. Keep raw request timings and status codes, and summarize rated 200, unrated 200 and unknown 404 groups separately with count, minimum, median, maximum, mean and nearest-rank P95 at position `ceil(0.95 × n)` in the sorted sample. Report small sample counts alongside tail estimates. Cross-check response bodies and the Stage 3G-5 response digest, readiness and clean shutdown before a worker enters a successful timing summary. Keep failed worker records even if their timings are excluded. No system caches will be cleared. Fresh worker runs have unspecified cache warmth.

Record external process wall time and sampled RSS. Measure import/setup, lifespan entry, first successful readiness, requests and shutdown with explicit boundaries. Within lifespan startup, label database/session and mode-specific subphase timings by their enclosing interval. Report inclusive timings where existing seams overlap and never add overlapping values. Record package bytes, fixture bytes, maximum additional scratch and process exit status. Retain all individual runs and paired startup differences. Treat these as SQLite/TestClient observations.

At the initial preflight, execution was gated on restoration of the exact trusted packages and allowance confirmation. The subsequently approved restoration and matched run passed. [Stage 3G-8 results](stage3g8_rollback_benchmark.md) The prior private scratch locations and a local search did not contain either verified package at preflight. The Stage 3G-4 and Stage 3G-6 receipts remain available. Restore from a trusted copy if available. Deterministic reconstruction from retained manifests and original inputs requires separate approval and fresh byte-level verification. A new manifest would require a separately approved benchmark input.
