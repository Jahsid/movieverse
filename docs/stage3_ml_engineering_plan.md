# Proposed Stage 3 — ML Engineering and MLOps

Stage 3A implements the isolated temporal baseline. Stage 3B adds the isolated dataset and feature contracts. Stage 3C isolated training and exact full-data regression are verified. Stage 3D local tracking and historical import are verified. Stage 3E verified isolated artifact publication, full MovieLens state reconciliation, and fresh-process ranking parity. Stage 3F verified the local registry, disposable MovieLens activation and synthetic rollback. Stage 3G-1/2 verified the pinned Linux core environment and SQLite/mock regression in the authorized local context. Stage 3G-3 completed the [read-only serving audit](stage3g3_serving_audit.md). Stage 3G-4 proposes an isolated Python 3.12 item-similarity artifact and parity prototype. Prototyping, serving changes and later phases require separate approval.

## Current baseline

The serving recommender is item-based collaborative filtering. `app/recommender/model.py` builds a sparse movie-by-user ratings matrix and fits brute-force cosine nearest neighbors. `app/main.py` reads PostgreSQL ratings and trains that model in the FastAPI lifespan. `app/services/recommendation_service.py` enriches similar-movie results from the catalogue. No trained artifact is loaded from disk. If ratings are absent or model initialization fails, recommendation readiness is unavailable; the catalogue can still work when the database is available.

`app/recommender/content_based.py`, `hybrid.py`, `evaluation.py`, and `evaluate_recommender.py` provide offline foundations. The temporal evaluator splits by a global timestamp cutoff and includes temporal popularity and rolling evaluation paths. Existing code offers precision and recall evaluation. Stage 3 must record a fresh baseline on its chosen frozen split before comparing models. No quality uplift or new user-facing recommendation is claimed here.

## Staged plan and gates

| Proposed phase | Deliverable and acceptance |
|---|---|
| **3A — Temporal ranking baseline** | Freeze global cutoffs, catalog and relevance policies. Compare training-only popularity, seeded random and a cosine adapter using macro ranking metrics and coverage on the same held-out windows. |
| **3B — Dataset and feature contracts** | Define manifest and feature interfaces with typed schemas, rating uniqueness, catalog availability assumptions and explicit time provenance. Reject boundary violations with small independent fixtures. Preserve the Stage 3A baseline for comparison. [Implemented contract](stage3b_feature_contracts.md) |
| **3C — Reproducible training** | Add an offline training entry point and run manifest. Verify dataset and training split fingerprints before fitting. Reproduce bounded prediction signatures. Any model trained with interaction-level features requires as-of checks before fitting. [Training runbook](stage3c_training.md) |
| **3D — Experiment tracking** | Use a local SQLite ledger to validate reports and retain dataset, split, configuration, dependencies, timings and metrics. Compare compatible partitions and preserve execution identity. [Runbook](stage3d_ledger.md) |
| **3E — Artifact versioning** | Preserve sparse data and index mappings with a versioned schema and checksums. Verify fresh-process load and corruption rejection. [Artifact runbook](stage3e_artifacts.md) |
| **3F — Registry and promotion** | Define review, acceptance and rollback using a local pointer first. Use a private, transactional SQLite registry for local lifecycle management. Keep serving separately gated. [Registry runbook](stage3f_registry.md) |
| **3G — Artifact-based serving** | Gate on the intended Linux runtime regression and preserve endpoint contracts, readiness and rollback. PostgreSQL integration requires a separately approved disposable database. [Linux core gate](stage3g_linux_core.md) |
| **3H — ML regression and CI** | Exercise deterministic prediction fixtures, missing artifacts, stale IDs, version mismatches and API compatibility within the approved budget. |
| **3I — Monitoring and quality** | Compare startup time, sampled RSS, p50/p95 local inference latency, coverage and failure diagnostics with appropriately matched baselines. |
| **3J — Verification and learning checkpoint** | Verify rollback, evidence provenance, reproducibility and resource costs before considering rollout. |


Offline training builds a model from an approved snapshot. Online inference serves predictions for catalogue IDs without fitting in the request path. A separate process or external serving product is unnecessary for the initial proposal. Preserve FastAPI and Streamlit contracts.

Stage 1 provides CSV extraction, quality reports and dataset fingerprints. Stage 2A schemas and exact typed comparisons and Stage 2B fact grain and lineage ideas can support offline data contracts, but the initial experiment can run with pandas/NumPy/SciPy/scikit-learn and JSON. Airflow, Kafka, and Spark remain optional labs. Use one sequential CPU job and limit numerical threads initially. Measure a small sample first, then use the existing 100,836-rating snapshot if within allowance. As planning investigation limits, start with **2 GiB process RSS and 1 GiB disposable artifact storage**. These are proposed limits, not measured model requirements. No GPU, hosted registry, paid inference or new infrastructure is proposed.

[Project roadmap](../ROADMAP.md) · [Linux core gate](stage2_reproducibility.md#linux-core-gate) · [Stage 2 evidence](benchmark_results/stage2_evidence.md)
