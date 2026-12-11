# Stage 3G learning checkpoint

Study the actual FastAPI startup path and retained acceptance evidence. Personal mastery remains **Not assessed** until independently demonstrated. [Stage 3G closeout](../stage3g_serving_closeout.md)

| Concept and implementation | Independent exercise | Expected reasoning |
|---|---|---|
| ASGI, FastAPI lifespan and dependency isolation. [Lifespan](../../app/main.py) | Draw both startup branches, session lifetime and cleanup. Classify direct model, TestClient/SQLite and live database tests. | The framework drives startup and shutdown. SQLite and overrides exercise existing routes without proving PostgreSQL behavior. No partial model is published. |
| Asyncio wakeup and AnyIO portal. [3G-1R diagnosis](../stage3g_linux_core.md#stage-3g-1r-bounded-portal-diagnosis) | Explain how EPERM on a local Unix socket-pair send can leave a portal submitter waiting. Design a timed toy wakeup probe for an approved isolated environment. | Portal work crosses threads. If the loop cannot wake, the submitted callback may never run even when imports succeed. The HTTPX deprecation is a separate observation. |
| Item similarity and personalized ranking. [Model](../../app/recommender/model.py) · [Evaluator](../../experiments/ml_engineering/baseline.py) | Draw a 3-movie × 2-user matrix. Score one movie's cosine neighbors, remove the self-match and explain the change for user-history ranking. | One task takes a seed movie. The other takes user history and a candidate set. The serving contracts differ even when both use cosine computations. |
| CSR serialization, identity and migration. [Reader](../../app/recommender/serving_artifact.py) · [Migration](../../experiments/ml_engineering/migrate_item_artifact.py) | Save toy values, indices and row pointers as NPY without pickle. Predict failures after truncation or an invalid index. Draw the fit, migration and restoration as three events. | A state digest represents shape and numeric descriptors. The manifest also binds runtime, model contract and provenance. Migration can change package identity while retaining every state byte. A freshly computed digest does not by itself prove origin. |
| Training-serving consistency. [Population fingerprint](../../app/recommender/serving_artifact.py) | Compare toy tuple hashes after reversing order, changing a half-star and changing a movie ID at equal row count. | Canonical ordering removes retrieval-order dependence. Equal counts cannot detect value/key changes. A startup hash applies to a snapshot. |
| Service and HTTP parity. [Service](../../app/services/recommendation_service.py) · [Route](../../app/api/recommendations.py) | Return metadata in reverse order. Predict response order and rounding. Construct an exact tie at k=1 and list valid cutoff members. | Enrichment preserves neighbor order, metadata semantics and four decimals. Exact ties require explicit cutoff treatment. |
| Liveness, readiness and fail-closed startup. [Routes and lifespan](../../app/main.py) | Predict outcomes for an invalid manifest, unavailable model, failed DB readiness probe and unknown movie. | Invalid opt-in aborts startup. Liveness is static. Readiness checks database and model. An unavailable model returns 503 before catalog lookup. An unknown catalog movie returns 404 with a trained model. |
| Fault injection, recovery and restart rollback. [Fault tests](../../experiments/ml_engineering/test_serving_reliability.py) · [Rollback tests](../../experiments/ml_engineering/test_serving_rollback_benchmark.py) | Truncate a disposable payload, restore it, restart and verify response equality. Draw A → B → A and the behavior when B fails. | Failure closes the session and publishes no partial model. Restore verified inputs or restart explicitly in fit mode. A running model can survive storage loss until it needs another startup. |
| Controlled benchmarking. [Worker](../../experiments/ml_engineering/serving_benchmark.py) · [Raw receipt](../benchmark_results/stage3g8_rollback_benchmark.json) | Recompute pair differences, median startup and nearest-rank P95 after excluding first request. | Each of three workers contributes 89 subsequent rated requests from 90 rated requests. Inclusive phases overlap. Fresh processes say nothing about OS cache warmth. Pair variability and worse rated P95 limit the startup claim. |

## Interview prompts

1. **Why is a trusted manifest digest different from payload checksums?** Explain independently established identity and why a manifest cannot authorize itself.
2. **Can migration preserve model state while changing package identity?** Trace the shared NPY files, runtime binding and distinct execution identifiers.
3. **Why does artifact startup still need a database and estimator fitting?** Walk through the snapshot hash, CSR-based reconstruction and readiness database probe.
4. **How did the tests prove 503 precedes lookup?** Point to recorded catalog interactions in the SQLite harness.
5. **Why keep fit as default after observing lower artifact startup median?** Use all three pairs, rated P95, operational prerequisites and unverified live PostgreSQL behavior.

## Practical verification commands

Run lightweight checks from the repository root without entering the app lifespan.

```bash
.venv/core-py312/bin/python -B --version
.venv/core-py312/bin/python -B -m pip --disable-pip-version-check check
sha256sum data/raw/movies.csv data/raw/ratings.csv
sha256sum .venv/serving-artifacts/artifact-*/manifest.json
git check-ignore -v .venv/serving-artifacts
git diff --check
git diff --cached --check
```

Compare hashes with the [closeout receipt](../benchmark_results/stage3g9_closeout.json). To practise execution, use a separately approved bounded local run and the [TestClient guard](../stage3g5_item_http_parity.md#reproduction-and-learning). Start with collection and the synthetic selectors from the [reliability runbook](../stage3g7_serving_reliability.md#reproduction-and-practice).
