# Stage 3A temporal ranking baseline

The offline evaluation reads the two MovieLens CSVs and verifies their original Linux byte hashes. It imports only the serving recommender class. It uses no FastAPI lifespan, database session, service or model artifact.

```mermaid
flowchart LR
    A[Verified MovieLens CSVs] --> B[Global timestamp split]
    B --> T[Train]
    B --> V[Validation labels]
    B --> E[Test labels]
    T --> M[Popularity, seeded random and cosine model]
    M --> R[Full eligible catalog rankings]
    V --> S[Macro ranking metrics]
    E --> S
    R --> S
```

## Current implementation and evaluation target

`app/main.py::lifespan` queries PostgreSQL ratings at startup and calls `MovieRecommender.train`. That method pivots movies by users, fills missing entries with zero, converts the intermediate dense matrix to CSR, and fits brute-force cosine nearest neighbors. `recommend` retrieves neighbors and excludes the requested movie itself. It returns an empty list for an unknown model movie. The recommendation service enriches those IDs from the catalog, and `GET /api/v1/recommendations/similar/{movie_id}` serves similar movies. Catalog metadata alone cannot give a movie collaborative signal. No popularity fallback is used by that route. A startup training failure leaves the recommender unavailable.

`MovieRecommender.recommend_for_user` is an existing callable helper. It uses up to five highly rated seeds by default, takes up to 50 neighbors per seed, and aggregates cosine scores with rating weights while excluding seen movies. A history with no eligible seed produces an empty list. Content and hybrid code and older precision/recall temporal evaluators live in `app/recommender/`. They are separate from the similar-movie inference endpoint.

The baseline tests **personalized future top-K ranking**. Direct similar-item evaluation needs item-to-item relevance judgments, such as a separately defined future co-interaction proxy with its own biases. Rating prediction needs an explicit prediction contract. Cosine scores provide ranking evidence, so this exercise reports neither MAE nor RMSE.

## Frozen protocol

- Split at floor-ranked 70% and 80% timestamps, placing all ties on the later side. Sort by epoch seconds, user ID, then movie ID. Cutoffs are 2013-08-18 10:49:29 UTC and 2016-03-22 08:26:11 UTC. A global split ensures all training events precede both evaluation periods. Per-user cutoffs can let another user's later interactions influence an earlier prediction.
- Build one fixed training snapshot. Treat validation and test as separate relevance windows at that same training origin. Validation never enters fit, statistics, candidates or seen history. Scoring it does not choose parameters. Test comparisons are fixed by [protocol.json](protocol.json).
- Use every train-observed movie except those seen by the user during training. No candidate sampling or held-out relevance is used to construct rankings. The byte-verified movie catalog checks references but has no reliable historical availability timestamps. Training observations provide a conservative availability proxy.
- Binary relevance means held-out rating at least four stars and reachable in the candidate universe. Require at least five train interactions. Report mutually exclusive exclusions in order of cold user, short history, and no reachable relevance. Keep all rows in split accounting. Unrated catalog items and movies first observed after training cannot be recommended.
- Popularity ranks by training interaction count, then ascending movie ID. Seeded random samples without replacement from the full unseen candidate list using the fixed seed and user ID. The cosine adapter reuses the actual trained CSR matrix, chooses the five highest-rated training seeds sorted by rating then movie ID, and scores every candidate by the rating-weighted mean cosine similarity to those seeds. Normalize sparse rows and multiply by a weighted profile to avoid an item-by-item dense matrix. Round scores to 12 decimal places before ranking by score then movie ID. The serving helper's per-seed neighbor truncation is intentionally absent here. No liked seed produces an empty list, even for an otherwise eligible user.

## Metric contract

For each eligible user at each K, precision divides hits by K even if the list is short. Recall divides hits by reachable relevant items. Hit rate is one if any hit occurs. Binary NDCG sums hit discounts `1 / log2(rank + 1)` and divides by the ideal discounted sum through `min(K, relevant_count)`. AP averages hit-position precisions with that same ideal hit count as denominator. MRR@K is the reciprocal of the first hit rank, or zero. Report the macro mean of each metric over eligible users. Empty recommendations yield zeros. Duplicate recommended IDs and empty relevance are rejected by the metric function. With no eligible users, macro metrics are null. Catalog coverage is unique recommended IDs divided by the train-observed catalog. User evaluation coverage is eligible users divided by users with interactions in that held-out window.

For a list `[9, 2, 3]`, relevant IDs `{2, 3, 4}` and K=4, precision is 0.5, recall is 2/3, hit rate is 1, and MRR is 0.5. AP is `(1/2 + 2/3)/3`. NDCG discounts the two hits at ranks two and three and normalizes by the ideal hits at ranks one through three.

## Reproduce

From the repository root, use the existing Linux Python 3.14.2 environment. Confirm included Codespaces usage before a full run. The process runs with one numerical thread and a 2 GiB sampled process RSS investigation threshold. Keep generated artifacts outside source paths.

```bash
PY=/usr/local/py-utils/venvs/pytest/bin/python
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 "$PY" -B -m pytest -p no:cacheprovider -q experiments/ml_engineering
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 timeout 120s "$PY" -B -m experiments.ml_engineering.baseline --full > /tmp/movieverse-stage3a.json
```

`baseline.py` reports Linux process peak RSS from the OS high-water mark. Its timing and version metadata sit outside the logical results fingerprint. Match hashes, versions and protocol before comparing runs. A source mismatch can indicate line-ending differences or a changed dataset. Run the split fixture before changing any cutoff. A sharp coverage drop calls for inspecting cold users and items before interpreting ranking metrics.

## Practice and interview questions

- Why split globally? It prevents the training snapshot from containing events recorded after a held-out window starts. Implement a per-user splitter and write a counterexample showing the cross-user time leak.
- Why can lower coverage make scores look better? Exclusions leave an easier cohort. Measure how a new minimum history threshold changes coverage on validation only.
- Why is NDCG different from recall? NDCG discounts lower-ranked hits. Move the example hits down one rank and calculate both by hand.
- How does the sparse scorer avoid a dense item-pair matrix? A weighted sum of normalized seed vectors gives one profile vector. Compare three hand-computed cosine scores with the adapter output.
- Is this a deployment or quality improvement? The experiment establishes an offline ranking baseline with conditional coverage. Explain how an online exposure study or a cold-start evaluation would answer a different question.

## Observed baseline

The [evaluation evidence](../../docs/benchmark_results/stage3a_baseline.md) retains all metrics, timings and peak RSS for the confirmed run and its deterministic repeat. Only 14 validation users and nine test users qualified. At K=10, training-only popularity led cosine KNN on test NDCG. At K=20, cosine KNN reached three of nine test users and popularity reached two. The cohort is too small for a broad model quality claim.

## Stage 3B feature contracts

The offline feature CLI validates typed MovieLens inputs against the frozen Stage 3A split and emits separate training-derived user and movie snapshots and retrospective movie metadata. The snapshots are for post-cutoff scoring. Interaction-level training needs a point-in-time feature join. [Feature contract, manifest schema, and reproduction commands](../../docs/stage3b_feature_contracts.md)

Two full Stage 3B runs produced 453 user rows, 9,742 movie rows and 9,742 retrospective metadata rows per run. Compare the canonical table hashes and logical manifest fingerprints against the preserved evidence. [Verified manifests](../../docs/benchmark_results/stage3b_features.json)

## Stage 3C offline training

The training CLI verifies the frozen inputs, builds a sparse training matrix, fits the existing cosine estimator and checks exact regression against Stage 3A. It writes one report per run outside Git. [Training runbook and verification status](../../docs/stage3c_training.md)

Full-data verification matched state and ranking signatures across two runs and exactly reproduced Stage 3A. Stage 3B features passed artifact integrity checks and were unused in fitting and ranking. [Training evidence](../../docs/benchmark_results/stage3c_training.json)

## Stage 3D experiment tracking

The separate SQLite ledger validates Stage 3C reports, preserves run IDs and supports partition-specific comparisons under matching evaluation contracts. [Ledger runbook and MLflow assessment](../../docs/stage3d_ledger.md)

The two original Stage 3C reports persisted across process reopen, and duplicate imports added no rows. [Ledger verification evidence](../../docs/benchmark_results/stage3d_ledger.json)

## Stage 3E offline model artifacts

The artifact lab writes numeric CSR arrays and canonical metadata to private scratch and verifies offline ranking parity in a fresh process. See the format, security checks, commands, and full-data gate in the [artifact runbook](../../docs/stage3e_artifacts.md).

## Stage 3F local model registry

The private SQLite registry connects immutable artifact versions to verified run lineage, separates local approval from alias selection, and keeps promotion and rollback decisions in the same transaction as pointer changes. [Registry runbook and Stage 3G readiness assessment](../../docs/stage3f_registry.md)

The original Stage 3E artifact was registered, approved and resolved from a fresh process under a disposable offline alias. [Full registry evidence](../../docs/benchmark_results/stage3f_registry_full.json)

## Test lane selection

See the [Stage 3H-1 inventory](../../docs/stage3h1_testing_ci_plan.md) for explicit offline 3.14 selectors and the separate guarded 3.12 serving lane. Recursive experiment collection can import serving modules before their skip checks.

See the [Stage 3H-2 runner and provisioning notes](../../docs/stage3h2_local_runner.md) for exact routine selections. The offline wheel resolution was installed and verified locally in a dedicated Python 3.14.2 venv. Hosted CI and live execution remain separate.
