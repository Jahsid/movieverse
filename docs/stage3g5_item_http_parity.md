# Stage 3G-5 isolated service, HTTP and lifecycle parity

Completed December 10, 2026. The actual recommendation service and HTTP route returned equivalent results with the original fitted model and the existing recommender reconstructed from the retained Stage 3G-4 item artifact. This verifies model injection in a SQLite test harness. Production startup still fits from stored ratings. [Measured receipt](benchmark_results/stage3g5_item_http_parity.json) · [Stage 3G-4 artifact](stage3g4_item_artifact.md)

## Harness and isolation

The harness runs the existing FastAPI app, request validation, recommendation route, SQLAlchemy catalog query, service rounding and health/readiness routes. SQLite runs in memory with a shared test pool and identical persisted metadata for both paths. A session subclass makes enrichment rows arrive in descending ID order, records catalog lookups and closes, and injects a failing database probe only in the failure case. The recommendation service and model retrieval run normally. The injection fixture overrides only the test lifespan context and the session dependency and swaps the model in `app.state`. A separate pair of tests exercises the original production lifespan with SQLite sessions and no artifact injection. [Harness](../experiments/ml_engineering/test_item_http_parity.py) · [Service](../app/services/recommendation_service.py) · [Route](../app/api/recommendations.py) · [Lifespan](../app/main.py)

A narrowly authorized test context allowed local Unix socket-pair wakeups. The guard verified local send/receive and denied creation of IPv4, IPv6 and Unix sockets plus native connect. The inherited seccomp policy also denied io_uring setup. A sanitized environment contained only a SQLite database URL, disabled live PostgreSQL opt-ins, and carried no production credentials. The tested psycopg synchronous and asynchronous connect entry points were blocked. A minimal TestClient lifespan smoke completed within 25 seconds. No network connections or application services were needed. [Guard launcher](../experiments/ml_engineering/item_http_guard.py)

## Observed results

- **Six collected and six passed** across partitioned runs. Synthetic and original-lifespan suite: five passed, with the full case intentionally selected in the other run. Full-data suite: one passed. No final failures, skips or unexplained exclusions. Each pytest phase reported the known Starlette HTTPX adapter deprecation warning. The synthetic fixture fingerprint and the returned full-data response fingerprint are in the receipt.
- The synthetic HTTP pair covered 11 request shapes, including default k, explicit 1, 5 and 20, out-of-range, negative and noninteger k, malformed movie ID, rated and unrated responses and unknown-movie 404. Two additional requests showed 503 for both rated and unknown IDs when the model was unavailable. The session events showed no catalog lookup in either 503 case.
- The true SQLite lookup returned a different enrichment row order. The existing service preserved KNN order, skipped missing candidate metadata without backfill, preserved nullable genres and matched independently expected four-decimal similarity. For the synthetic exact tie, the two orders matched on this runtime and both tied IDs were present. Existing clients have no general tie-order guarantee.
- Both model paths preserved static liveness and readiness with a healthy database. Missing model, failed database probe and both unavailable produced readiness 503. The original startup lifespan trained on the populated SQLite fixture and served ready responses. It left the model unavailable on the empty fixture. Both shutdown paths closed the startup session once and cleared the model state.
- Full-data verification reused manifest `830028f8ca975d4f6cd317a04fcfaf26c198c3b5a604409a7c69f4b680767089`, model state `fefb846818ae6060ee619766ea8735b470639970f24ecdf4d1fd8937f81a2bd9` and execution `859939e2d6e145a491389fe14f210a62`. The trusted loader, one reference fit and exact CSR reconciliation passed. The reference ranking digest matched Stage 3G-4. Neither publication nor replacement reconstruction ran.
- **96/96 direct service pairs and 96/96 HTTP pairs** matched complete ordered payloads across the original 32 IDs. Per path, 90 rated responses succeeded, three known-unrated requests returned 200 with empty lists and three unknown-movie requests returned 404. The 76 tied-group observations and 33 cutoff-tie observations from Stage 3G-4 were covered by exact ordered HTTP equality. This is observed parity for the frozen fixture and runtime. [Stage 3G-4 tie evidence](benchmark_results/stage3g4_item_artifact_full.json)

| Process | Wall time | Peak sampled RSS | Peak additional sampled scratch |
|---|---:|---:|---:|
| TestClient smoke | 1.353 s | 66,248 KiB | 28,672 bytes |
| Collection | 8.055 s | 249,456 KiB | 32,768 bytes |
| Synthetic and original lifespan | 8.254 s | 266,548 KiB | 90,112 bytes |
| Full-data service and HTTP | 12.578 s | 412,304 KiB | 65,536 bytes |

RSS was sampled on the direct worker with a 20 ms target interval. Scratch includes launcher and output files and the temporary synthetic package, excluding the unchanged retained full-data artifact. Within the full worker, reference preparation including source reads took 1.189 s, validated artifact load plus estimator reconstruction took 0.278 s and the comparison phase took 2.707 s. The comparison phase includes both models, direct service calls, HTTP calls and fixture/assertion overhead. It is not a latency benchmark.

Two startup cleanup assertions initially ran after fixture reset had already removed app state. Moving the exact state assertion to immediately after TestClient exit corrected the harness. The original lifespan was unchanged. An earlier socket probe also failed before app import because its tuple was used as a context manager. It was corrected and the scoped smoke passed. The 22 Stage 3G-4 focused passes and historical Linux regression remain separately recorded.

## Reproduction and learning

Use only within an authorized local socket-pair context. Point the artifact root at the exact retained private Stage 3G-4 package parent. If it expires, full-data execution requires separate reconstruction approval. For the synthetic selection the root flag enables the isolated harness and is never read.

```bash
guard=experiments/ml_engineering/item_http_guard.py
tests=experiments/ml_engineering/test_item_http_parity.py
root=/tmp/movieverse-3g4-RETAINED-ROOT
run_guarded() {
  limit="$1"
  shift
  env -i PATH=/usr/bin:/bin DATABASE_URL=sqlite:// MOVIEVERSE_RUN_POSTGRES_INTEGRATION=0 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
    MOVIEVERSE_HTTP_ARTIFACT_ROOT="$root" timeout "$limit" \
    .venv/core-py312/bin/python -B "$guard" "$@"
}
run_guarded 25 smoke
run_guarded 60 -p no:cacheprovider --collect-only -q "$tests"
run_guarded 180 -p no:cacheprovider -q -s "$tests" -k 'not test_full_http'
run_guarded 180 -p no:cacheprovider -q -s "$tests::test_full_http"
```

Keep the same 128 MiB scratch and 2 GiB sampled RSS bounds and monitor the test worker. Change metadata return order in the test session and trace how the service retains ranking. Independently calculate an unrounded cosine and predict its HTTP value. Add an unknown movie request without a ready model and prove what was queried. Explain how the separate lifespan tests detect state cleanup before fixture teardown.

## Proposed Stage 3G-6

Keep startup fitting as the default. Seek separate approval for an explicit opt-in item-similarity serving mode with a dedicated family identity, an accessible private package and a configured trusted manifest digest. Validate exact runtime, application dataset/population compatibility and fingerprints before assigning `app.state.recommender`. Preserve the current database-plus-model readiness contract. Define an explicit failure policy for a missing or incompatible opt-in artifact without silent fallback. Rollback needs a prior verified compatible version or explicit reconfiguration to the existing fit path, a controlled restart and readiness verification. The Stage 3F personalized-ranking alias does not select item-similarity versions. Live PostgreSQL, rollout, production benchmarking and public write authorization remain outside the isolated parity result.
