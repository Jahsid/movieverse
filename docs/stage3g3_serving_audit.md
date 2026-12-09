# Stage 3G-3 serving architecture and contract audit

Reviewed December 9, 2026 at base revision `af4694a` with the existing Stage 3E–3G worktree changes. This stage inspected source, tests and retained evidence. No application startup, database access, artifact load, parity test, regression or benchmark ran. The existing Linux 3.12.3 venv interpreter responded to a version check. The prior Stage 3G-2 result remains 165 passed and three opted-out live PostgreSQL cases out of 168 collected, within the pinned SQLite/mock scope. [Linux runbook](stage3g_linux_core.md) · [Regression record](benchmark_results/stage3g2_linux312_regression.json)

## Current request and lifecycle flow

```mermaid
sequenceDiagram
    participant S as FastAPI lifespan
    participant D as SQLAlchemy / PostgreSQL
    participant K as MovieRecommender in app.state
    participant C as Streamlit or HTTP client
    participant A as Recommendation route and service
    S->>D: Open session and fetch user_id, movie_id, rating
    D-->>S: All persisted rating tuples
    S->>K: Train on DataFrame via movie-by-user pivot and CSR
    Note over S,K: Publish trained model before yielding lifespan
    C->>A: GET similar/movie_id with k
    A->>K: Check is_trained
    A->>D: Look up requested movie
    A->>K: Query cosine neighbors and exclude seed
    A->>D: Fetch candidate movie metadata when results exist
    A-->>C: Typed JSON in neighbor order
    S->>D: Close startup session on shutdown
    S->>K: Clear recommender state
```

1. `app.main` creates FastAPI, registers the movies, recommendation, watchlist and analytics routes and binds `lifespan`. The database module requires a configured URL, normalizes PostgreSQL URLs for psycopg and creates a SQLAlchemy engine with pool pre-ping. Lifespan starts with `app.state.recommender = None` and obtains a `SessionLocal`. `get_db` creates and closes sessions for route dependencies. [Application](../app/main.py) · [Connection factory](../app/database/connection.py)
2. Lifespan selects every persisted rating tuple using `query(...).all()`, with no timestamp cutoff, ordering clause or catalog join. It creates a pandas DataFrame with three named columns when rows exist. The normal table has composite primary key `(user_id, movie_id)` and a Float rating. The timestamp column plays no role in startup fitting. The startup session closes at lifespan exit, or on failure inside its guarded block. [Lifespan](../app/main.py) · [ORM models](../app/database/models.py)
3. `MovieRecommender.train` pivots to movies × users, fills missing cells with zero, maps movie IDs in pivot-index order, converts the dense values to CSR and calls `NearestNeighbors.fit`. Lifespan publishes the trained instance only after `is_trained` is true. The object remains process-local and is cleared even if closing the startup session raises. [Model](../app/recommender/model.py) · [Lifespan](../app/main.py)
4. The route checks model readiness before querying the seed movie. `get_similar_movies` requests neighbors, enriches them with one SQL query when there are candidates, then walks the original neighbor order. Missing candidate metadata is skipped without backfill. FastAPI validates the response against the declared Pydantic schema. [Route](../app/api/recommendations.py) · [Service](../app/services/recommendation_service.py) · [Schema](../app/schemas/recommendation.py)

### Model behavior and its guarantees

| Contract | Current implementation |
|---|---|
| Inputs and duplicates | DataFrame with `user_id`, `movie_id`, `rating`. Empty input or missing required columns raises a value error. Duplicate user/movie pairs fail at pandas pivot. There is no duplicate aggregation, rating range check or separate null/rating coercion in this method. |
| Orientation and mapping | Movies are rows, users columns. Movie forward/inverse maps enumerate the pivot index. User order follows the pivot columns and no explicit user map is retained by the core model. The code supplies no independent ordering rule beyond pandas pivot behavior. |
| Storage and numerical types | Missing cells become zero, with sparse zero representing an absent interaction for valid ratings. CSR conversion uses the dense array's inferred dtype. Ordinary DB float ratings take the floating-point path. The code pins neither the value dtype nor SciPy’s sparse index width. Capture actual dtypes in parity receipts. |
| Estimator and neighbors | `NearestNeighbors(metric="cosine", algorithm="brute")`, other constructor defaults inherited. Each query explicitly asks for `min(k + 1, movie_count)` neighbors, drops the seed wherever it appears and stops after `k` retained neighbors. No other candidate filtering occurs at model level. Zero similarity can be returned. |
| Scores and order | The model returns `1 - cosine_distance` as a Python float, in scikit-learn's returned order after exclusion. No clipping or explicit secondary sort. Equal distances and the choice of tied IDs around a cutoff have no separate application guarantee. |
| Edge cases | Direct untrained calls raise `RuntimeError`; trained calls with `k < 1` raise `ValueError`. An unknown or unrated ID has no mapped row and produces an empty list. A one-row model returns an empty list. Small sets yield fewer results than requested. |

The core class also contains `recommend_for_user`. This endpoint calls only `recommend(movie_id, k)`. Existing model tests exercise sparse storage and representative neighboring results. Exact ties, full mapping equivalence and artifact restoration are future parity cases. [Model](../app/recommender/model.py) · [Model tests](../tests/test_recommender_quality.py)

### HTTP, lifecycle and failure contracts

| Surface | Current behavior | Retained test coverage |
|---|---|---|
| `GET /api/v1/recommendations/similar/{movie_id}` | Integer movie ID, with no separate positivity constraint. Integer query `k` defaults to 5 and is restricted to 1–20. Invalid parameters return 422. The direct model has no 20-result upper bound. | Error contract exercises 0 and 21. OpenAPI pins the declared response schema. Default, boundaries and malformed integer inputs belong in future parity checks. |
| Successful response | `movie_id`, `title`, and ordered `recommendations`. Each item has `movie_id`, `title`, nullable `genres`, and `similarity` rounded to four decimal places. No distance field. A catalog movie without a model row returns 200 and an empty list. | JSON contract verifies order, rounding, nullable genres and unrated output. Invalid service payload raises `ResponseValidationError` in the test client. |
| Errors and dependencies | 503 with `Recommendation model is not ready` precedes movie lookup when model absent/untrained. 404 with `Movie not found` applies to missing catalog movies with a ready model. Metadata still requires a working DB. The route has no custom recovery for request-time DB/query failures. | Tests cover 404, 503 and 422 separately. Their combined precedence and missing neighbor metadata warrant explicit parity fixtures. |
| `GET /health` | Static 200 with `status: healthy` and `application: MovieVerse`. No DB or model check. | Tested with missing dependencies. |
| `GET /ready` | Independently executes `SELECT 1` and checks for a trained model. 200 only when both available, else 503. Body has `status`, `database` and `recommendation_model`. SQLAlchemy probe errors are sanitized. It never trains a model. | Tested for ready, database unavailable, and model missing/untrained. |
| Startup and shutdown | Empty ratings or ordinary model-initialization exceptions leave the application running with recommendations unavailable. DB query errors and training `MemoryError` propagate and prevent startup. Closing the session and clearing state occurs in the lifespan finalizer. Session creation precedes that guarded block. | Empty ratings allow catalog calls, training failure degrades without leaking exception details, DB failure and memory exhaustion prevent startup, and lifespan cases check cleanup. |

[Endpoint tests](../tests/test_recommendation_api.py) · [Health and lifespan tests](../tests/test_health.py)

## Serving versus the offline pipeline

| Dimension | HTTP similar-item path | Stage 3A–3F offline path | Assessment |
|---|---|---|---|
| Population and cutoff | All persisted ratings at startup, count unknown; no cutoff | 70,585 frozen training interactions, strictly before 2013-08-18 10:49:29 UTC, fixed for validation and test; second boundary 2016-03-22 08:26:11 UTC | Different by design |
| Matrix orientation | Movies × users, CSR | Movies × users, CSR | Equivalent orientation |
| Entity mappings | Pivot-defined order on whatever the DB contains | Explicitly sorted training movie and user IDs; float64 CSR built directly | Potentially equivalent given equal data and reconciled axes |
| Normalization and similarity | Raw rating rows fed to brute-force cosine neighbors | L2-normalized item rows, weighted average of seed vectors, dot products with candidate rows | Potentially equivalent for one seed under matched conditions; different for personalized scoring |
| Objective and input | Neighbors of one supplied movie ID | Per-user top-K. Up to five seeds rated at least 4, weighted by recorded training stars; popularity by training counts and seeded random are separate baselines | Different by design |
| Candidate and history filters | All mapped rated movies except the seed; missing DB metadata dropped | Training-observed catalog excluding all movies seen by that user. Frozen evaluation needs at least five training interactions and eligible held-out relevance | Different by design |
| Ranking and ties | Neighbor order, library ties, HTTP rounds similarities to four decimals | Cosine adapter rounds scores to 12 decimals then breaks ties by numeric movie ID. Popularity uses count then ID; random is deterministic per user and configured seed | Different by design |
| Features | No Stage 3B features in request scoring | Stage 3B manifests verified, feature values unused; retrospective metadata is separate from historical availability | Equivalent in feature non-use |
| Output | HTTP statuses and metadata-enriched ordered JSON with scores | User-keyed ID rankings and validation/test signatures, with metrics in the separate evaluator | Incompatible as API contracts |
| Runtime | Current Linux 3.12.3 scope verified with SQLite/mocks | Historical artifact requires exact Python 3.14.2, package versions and implementation fingerprints | Incompatible with the 3.12 loader runtime |
| Logical model identity | No explicit identity field or persisted version | Stage 3C identity binds inputs, configuration, state and ranking signatures | Different by design |
| Package identity and selection | No artifact package, registry or alias in the startup path | Stage 3E manifest SHA identifies the package; Stage 3F disposable local alias resolves a verified offline baseline | Incompatible serving purpose; no serving adapter evidence |

Validation covered 14 users and test nine. Their exact ranking signatures verify offline reproducibility, with no evidence of same-item HTTP response parity or recommendation quality superiority. Stage 3D records executions and supports compatible evaluation comparisons. Stage 3E restores the offline baselines. Stage 3F applies their local reproducibility policy. [Frozen configuration](../experiments/ml_engineering/protocol.json) · [Ranking and eligibility](../experiments/ml_engineering/baseline.py) · [Features](stage3b_feature_contracts.md) · [Training](../experiments/ml_engineering/train.py) · [Ledger](stage3d_ledger.md) · [Registry](stage3f_registry.md)

### Runtime compatibility from retained evidence

Stage 3E uses format `csr-npy-v1` with canonical JSON, bounded little-endian numeric arrays (`<f8`, `<i4`, `<i8`), no pickle, exact expected file checksums, reconciled CSR/mapping invariants and an externally trusted expected manifest and model SHA. NumPy/SciPy can represent this state in principle on both interpreters. Loader acceptance is stricter than representability. `runtime` and `validate_manifest` require exact Python, NumPy, pandas, SciPy, scikit-learn and threadpoolctl metadata and exact artifact/baseline/train source hashes, including alignment with the originating train hash. Python 3.14.2 versus 3.12.3 independently fails equality. pandas 3.1.2 versus 3.1.1 also differs despite matching recorded NumPy 2.5.5, SciPy 1.18.1 and scikit-learn 1.9.1. The loader validates the offline ranking implementation and rebuilds its runtime and normalized state. The package is unavailable at its former scratch location. This assessment uses retained metadata and the loader source.

The historical manifest SHA is `c7810b3a65bf52d90a48658c2034538065d466cfd84b55eb154267a286ce22aa`, from execution `70dfa52d29054658930e334056561737`. A registry record depends on accessible artifact files, approved lineage and a trusted parity receipt. `resolve` revalidates eligibility and returns alias revision, identity and provenance. Current policy binds an offline contract. An internal checksum establishes integrity relative to an expected value. Authenticity requires the digest and provenance to arrive through a separately trusted channel. [Loader](../experiments/ml_engineering/artifacts.py) · [Artifact record](benchmark_results/stage3e_artifacts_full.json) · [Registry implementation](../experiments/ml_engineering/registry.py) · [Registry record](benchmark_results/stage3f_registry_full.json)

## Options and recommendation

| Option | State and architecture | Cost, security and proof required |
|---|---|---|
| A. Dedicated Python 3.12 item-similarity package | Use an explicit serving family and versioned contract carrying the exact movie/user axes, canonical CSR, rating-population fingerprint, estimator parameters, dtype, runtime requirements and trusted source execution. Use the same neighbor-query behavior and reconstruct the brute-force estimator with the restored raw CSR. Keep catalog metadata in the existing DB path. | Narrowest artifact prototype. Uses existing Python, NumPy, SciPy and scikit-learn. Still incurs validation, file reads and estimator fitting. Requires private storage, a new manifest and execution, and full model, endpoint, startup and error parity. |
| B. Shared container with contract-specific adapters | Share bounded JSON/NPY primitives while assigning distinct model family and adapter versions. Each payload has its own population, configuration, runtime, source identity and acceptance receipt. | Could reduce duplicated validation when a second serving consumer exists. Adds schema dispatch, migration and wrong-adapter hazards. Each adapter needs its own assurance, resource budget and parity tests. |
| C. Continue startup fitting | Keep DB fetch, dense pivot, CSR and process-local estimator. Existing DB configuration and tests remain the reference. | Lowest implementation and rollout cost. No private artifact administration. Retains startup DB read and fit on every startup and currently has no explicit model-version pin. Benefit of changing it remains unmeasured. |

Keep **C** as the operating design. If separately approved, prototype **A** in isolation to establish whether there is a reason to change it. Reuse validated data-only primitives where appropriate. The prototype must have its own execution, model and manifest identities and must keep its item-similarity purpose explicit. [Core model](../app/recommender/model.py) · [Historical package format](stage3e_artifacts.md)

## Proposed similar-item parity protocol

1. **Freeze one population per comparison.** Reconcile the exact canonical sorted `(user_id, movie_id, rating)` tuples, unique keys, rating sum, entity axes and catalog metadata. Supply identical fixtures to the original startup-fit model and candidate builder. Verify logical CSR contents and dtype, and require identical row/column mappings or an explicit permutation reconciliation. Keep the same pinned environment, estimator settings, requests and limits. Use deterministic toy fixtures first and a disposable, independently reconciled full-source fixture second. SQLite/mocks can cover HTTP and metadata, with any live PostgreSQL work subject to separate approval.
2. **Distinguish populations.** Full MovieLens has 100,836 ratings and 353,083 stars across 610 users and 9,724 rated movies, plus 18 unrated catalog movies. Stage 3C training uses 70,585 ratings totaling 247,439.5 stars across 453 users and 7,056 rated movies. The current database population was not inspected and cannot be inferred from either snapshot. Keep Stage 3A unchanged. Full-source parity is a model-compatibility exercise with no held-out quality metrics. [Dataset evidence](benchmark_results/stage3a_baseline.json) · [Training evidence](benchmark_results/stage3c_training.json)
3. **Model fixtures.** Test ordinary seed movies, default and explicit limits, self-exclusion with identical vectors, exact distance ties inside the list and across the cutoff, and near-equal distances on both sides of the tolerance. Cover unknown IDs, known-unrated items, one-row and insufficient-neighbor cases, empty training, duplicate interactions failing rather than summing, and shuffled input with explicitly reconciled mappings. On the full fixture, predeclare a deterministic set of requests including varied interaction counts, unrated and unknown IDs, several limits, and cutoff ties where represented. Record the selection rule, request count and population digest. Add exhaustive coverage only with a separately justified runtime budget.
4. **Comparison rules.** For a matching float64 runtime, start with `atol=1e-12, rtol=0` for unrounded cosine distances. That is a proposed roundoff allowance for a quantity on a fixed scale, independent of the API's four-decimal representation. Calibrate using independent toy calculations and the pinned reference before judging the candidate. Require exact IDs, order and membership for separated candidates, plus exact status codes, schema, metadata and rounded numeric output. Near ties within tolerance still require matching order unless an exact tie is established by the fixture or reference. Report ordered exact-tie equality separately from equivalence. Within a proven tied group compare sets when all fit. If top-K cuts the group, require every strictly closer ID and precisely the remaining number of eligible unique members from that group, with the seed excluded. Preserve ordering between groups. Any client-visible tie difference needs explicit review before rollout. Never add an ID tie-break silently.
5. **HTTP and lifecycle fixtures.** Use identical catalog rows, enrichment and model interfaces. Exercise default, 1, 5 and 20 limits, invalid 0/21/non-integer input, schema and ordering, nullable genres, missing neighbor metadata without backfill, known-unrated 200, unknown 404, unready 503 precedence and unchanged database dependency behavior. Compare exact JSON for guaranteed results. Test the failure matrix and shutdown cleanup separately before considering a serving change. Record model-level scores, HTTP outcomes and runtime provenance in separate sections of the future receipt. [Current contract tests](../tests/test_recommendation_api.py) · [Lifecycle tests](../tests/test_health.py)

## Proposed integration and failure policy

Resolve an explicitly configured model family, serving-contract version and approved serving alias at process initialization. Pin the resolved version, trusted manifest digest, source execution and alias revision for that process. Reject wrong families and adapter types before loading. Validate private artifact availability, trust, exact runtime, numeric state and an item-parity receipt before publishing a fully initialized recommender. Keep existing health, readiness and recommendation payloads. Record sanitized version/identity in internal startup diagnostics. An externally visible version field would require API approval. The Stage 3F local policy and disposable alias have no serving authority.

| Situation | Proposed handling for later approval |
|---|---|
| Artifact missing, corrupt, unsupported, wrong family/runtime or invalid provenance | Reject before exposing state. In an explicit strict mode fail startup. If degraded hosting is separately chosen, leave model unavailable, preserve liveness and return readiness/recommendation 503 where applicable. |
| Missing registry, alias or approved version | Reject selection. Apply the same approved startup policy. Preserve a running process's pinned model unless intentionally restarted or handed off. |
| DB unavailable | Preserve DB dependency for readiness and enrichment. A probe failure gives readiness 503. Current startup DB query failure aborts startup. Any change to that boundary needs explicit approval. |
| Initialization failure | Publish only after successful initialization. Preserve fatal resource failure behavior. Decide whether ordinary errors should fail startup in artifact mode or allow catalog-only availability. |
| Stale alias or invalid rollback target | Check expected revision and revalidate the approved prior serving version and its trust, runtime, availability and compatibility before any transaction. Reject without mutating the pointer. A successful pointer change requires an explicit worker restart or controlled handoff and readiness verification. Existing workers do not change model implicitly. |

Strict startup failure prevents misconfigured workers from joining service but can block rollout and catalog availability. Degraded mode preserves a live process while model-dependent readiness remains false. Startup fitting remains the current default. If an artifact-to-fitting fallback is approved later, make it explicitly configured, observable and separately tested with distinct model provenance. Silent fallback would obscure what model answered requests. [Registry transaction and resolve](../experiments/ml_engineering/registry.py) · [Core lifespan](../app/main.py)

## Future benchmark and resource envelope

Only measure after input reconciliation and parity pass. Compare existing fit and artifact reconstruction in matching pinned Linux environments, identical fixture data, DB access path, CPU/thread settings and readiness check. Include a first observed fresh-process run and at least three paired fresh-process measured runs, rotating order and reporting per-run values, median and range. Record filesystem/cache conditions without labeling first observations cold-cache. Measure DB extraction, DataFrame/pivot/CSR, estimator fit, artifact integrity validation, numeric load and reconstruction separately. Record process launch to model-ready and first successful `/ready`, including a common timing boundary for DB checks. Use identical ordered requests to measure in-process HTTP first-request and steady-state latency after readiness, with a declared request count and percentile calculation. Report process-group RSS sampling intervals and maxima, fixture/env scratch usage, individual payload/package bytes and registry bytes. Historical Stage 3E load time and Stage 3G-2 test time have different scopes and cannot establish startup savings.

The retained Python 3.12 venv was present at entry. Prior installed environment was 650.2 MiB, with measured regression peak scratch 837.25 MiB and peak sampled RSS 380.26 MiB. These characterize prior work only. For full-source fit, the 9,724 × 610 float64 dense values alone would occupy about 45.3 MiB before pivot/SQL/CSR overhead. The corresponding CSR arrays at float64 and int32 with 100,836 nonzeros would occupy about 1.19 MiB, excluding mappings, files and runtime allocations. The prior 939,521-byte package used a smaller, different training population. Budget a private disposable root for fixture, package and publication staging, account for retained environments and verify included Codespaces compute and storage allowance separately. Use bounded sequential execution and the existing 2 GiB sampled RSS investigation threshold. Measure actual storage and memory before approving persistent use.

Numeric state carries linked user/movie interaction history. Use restricted permissions, bounded arrays, checksum and trusted digest validation, safe paths and no pickle. Keep interaction matrices, runtime registries, credentials and generated packages outside Git. Live PostgreSQL, deployed behavior and artifact serving are unverified. Watchlist authentication and ownership enforcement remain prerequisites before public write access. [Prior regression measurements](benchmark_results/stage3g2_linux312_regression.json) · [Project inventory](project_inventory.md)

## Learning and interview practice

Online inference here means answering a request against process-local state initialized in the lifespan. Offline batch evaluation generates rankings for a fixed user cohort. Training-serving skew occurs when data, mappings, transformations or scoring differ between the expected model and the serving path. A model adapter connects verified state to the exact request and result contract. Prediction parity checks equivalent behavior for equal inputs. Runtime compatibility checks whether that state can be interpreted safely in the intended environment. A tolerance accounts for floating-point roundoff, while tie behavior governs which candidates can legitimately share a rank. Liveness tells an operator the process can respond. Readiness asks whether it can currently serve with its dependencies. Fail-closed selection refuses to load a model whose identity or eligibility is uncertain.

1. Trace one request from `recommend_similar_movies` through `get_similar_movies` and `MovieRecommender.recommend`. Explain where 404 and 503 originate and why missing metadata shortens the list.
2. Build a movie-by-user matrix with rows `[5, 0]`, `[4, 3]`, `[0, 5]`. Calculate cosine similarities to the first row by dividing the dot product by both vector lengths. Predict similarities 0.8 and 0.0 and explain the distance conversion.
3. Add a row `[3, 0]` and a second proportional row. Explain where a tie straddles a one-result cutoff after self-exclusion and what the API guarantees.
4. Write toy parity assertions for ordered IDs, numerical distances, exact rounded JSON, a boundary tie and a missing movie. Identify which differences should fail before any rollout.
5. Sketch how to diagnose missing files, a corrupted file and a Python version mismatch separately. State how you would keep a previously healthy worker serving.
6. Answer in an interview why exact offline ranking signatures cannot establish similar-item parity. Explain startup fitting versus artifact loading plus runtime reconstruction and what a controlled readiness benchmark would measure.

Personal mastery remains **Not assessed**. [Core model](../app/recommender/model.py) · [API test examples](../tests/test_recommendation_api.py) · [Loader validation](../experiments/ml_engineering/artifacts.py)

## Stage 3G-4 decision gate

Request separate approval for a bounded isolated Python 3.12 item-similarity package and parity prototype with the existing pinned environment, independently reconciled fixture, toy and full-data receipts, and no automatic activation. Confirm included allowance or establish a zero-cost execution context before full data. If the scratch environment has expired by then, request restoration approval. Serving integration, rollout policy, a production alias and any live PostgreSQL verification require separate approval after parity and resource evidence. Stage 3G remains pending.
