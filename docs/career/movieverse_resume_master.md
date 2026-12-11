# MovieVerse career evidence bank

Resume wording below describes verified **project** implementations. The contribution column records provenance without assigning personal authorship. Core code existed before this tracking pass, and the recent ML work includes AI-assisted development. Independent contribution and mastery have not been assessed. Confirm your actual role before presenting a first-person claim. [Existing Stage 2 evidence bank](stage2_resume_evidence.md)

| ID | Concise resume bullet | Technical explanation, measures and evidence | Scope, relevant roles and limitation |
|---|---|---|---|
| **R01** | Built a guarded PostgreSQL ETL pipeline for **100,836 MovieLens ratings**, with schema revision checks, transactional upserts, and verified replay behavior. | `load_dataset` gates ingestion and `load_movie_files` records job outcomes and writes batches. **E01** reports 9,742 movies and 100,836 ratings, with a three-run median of 11.274 seconds for initial loading at batch size 1,000. [Code](../../app/services/ingestion_service.py) · [E01](../benchmark_results/stage1h_analysis.md) | Core; backend, ETL, data engineering and FDE. Historical local Windows PostgreSQL service timing. Existing project code; personal contribution unassessed. |
| **R02** | Developed a FastAPI backend and Streamlit client for discovery, watchlist CRUD, analytics, and similar-item recommendations, with typed contracts and separate liveness and readiness checks. | Thin routers delegate to services and use typed Pydantic response models. Streamlit calls FastAPI over HTTP. **E01–E08 do not quantify API outcomes**; MV-02/03 trace implementation and historical contract tests. [API](../../app/api/) · [Tests](../../tests/README.md) | Core; software, backend and FDE. Demo identity without watchlist ownership enforcement. Existing project code; personal contribution unassessed. |
| **R03** | Developed **10 dbt models** for MovieLens analytics and verified fact and dimension contracts with **80 canonical data tests**. | Versioned model dependencies and tests check grain, keys, and relationships on guarded DuckDB outputs. [Models](../../experiments/data_engineering/dbt/models/) · [E02](../benchmark_results/stage2_evidence.md) | Lab; analytics and data engineering. Local rebuild, with separate incremental evidence. Existing project lab; personal contribution unassessed. |
| **R04** | Orchestrated isolated workflows with Airflow, verifying a full DAG run and a **three-interval backfill** with retry and recovery evidence. | DAG tasks use disposable outputs and monitored retry/backfill conditions. The full DAG took 27.272 seconds. [Lab](../../experiments/data_engineering/airflow/) · [E03](../benchmark_results/stage2c_evidence.md) | Lab; ETL, data platform. Local scheduler timings. Existing project lab; personal contribution unassessed. |
| **R05** | Built a local Kafka replay lab that acknowledged and reconciled up to **10,000 historical events**, validating offsets and crash recovery with an idempotent SQLite sink. | The consumer commits offsets after persisting side effects. Crash fixtures exercise replay convergence. [Sink](../../experiments/data_engineering/kafka/streaming_sink.py) · [E04](../benchmark_results/stage2d_evidence.md) | Lab; streaming and data platform. Single-node historical replay and one sink writer. Existing project lab; personal contribution unassessed. |
| **R06** | Reduced MovieLens payload size **67.15%** with Spark-generated Zstandard Parquet and validated logical equivalence across **96 benchmark actions**. | PySpark compared formats and checked matching results; Zstandard payload was 941,948 bytes. [Benchmark](../../experiments/data_engineering/pyspark/parquet_benchmark.py) · [E05](../benchmark_results/stage2e_evidence.md) | Lab; data and analytics engineering. Local execution and payload comparison. Existing project lab; personal contribution unassessed. |
| **R07** | Established a reproducible temporal ranking benchmark for popularity, seeded random, and cosine KNN using frozen chronological splits and explicit eligibility rules. | Training-only candidates and post-cutoff labels feed binary macro ranking metrics. Repeat fingerprints matched, with 14 validation and nine test users eligible. [Evaluator](../../experiments/ml_engineering/baseline.py) · [E06](../benchmark_results/stage3a_baseline.md) | Lab; ML and recommendations. Small warm-user cohort, no accuracy improvement claim. AI-assisted project work; personal contribution unassessed. |
| **R08** | Reduced interaction-matrix storage from **25.6 MB to 0.875 MB** with direct CSR construction and reproduced state and prediction fingerprints across two training runs. | Indexed movie/user coordinates represent 70,585 nonzeros; arrays used 875,248 bytes versus 25,570,944 bytes dense. [Training](../../experiments/ml_engineering/train.py) · [E07](../benchmark_results/stage3c_training.json) | Lab; ML, MLOps and ML platform. Array storage and process RSS are separate. AI-assisted project work; personal contribution unassessed. |
| **R09** | Implemented a transactional SQLite experiment ledger that preserved run provenance across process restarts, rejected incompatible evaluation contracts, and prevented duplicate imports. | Two original reports persisted with distinct execution IDs. Two reimports added zero rows, and both partitions had zero metric deltas. [Ledger](../../experiments/ml_engineering/ledger.py) · [E08](../benchmark_results/stage3d_ledger.json) | Lab; MLOps, ML platform, software and FDE. Local process verification. AI-assisted project work; personal contribution unassessed. |

| **R10** | Packaged **70,585 MovieLens interactions** in a **939,521-byte** versioned sparse model artifact and reproduced both frozen ranking signatures in a fresh offline process. | The numeric CSR package binds ordered mappings, checksums and originating execution metadata. A guarded load reproduced validation and test signatures without raw CSV or database access during verification. [Artifact implementation](../../experiments/ml_engineering/artifacts.py) · [E09](../benchmark_results/stage3e_artifacts_full.json) | Lab; MLOps, ML platform and recommendation systems. Exact parity in one installed environment with a small warm-user cohort. AI-assisted project work; personal contribution unassessed. |
| **R11** | Implemented a local SQLite model registry that verified lineage for a **939,521-byte MovieLens artifact**, activated it under a revisioned offline alias, and verified transactional rollback with two synthetic versions. | Immutable versions bind report, manifest and parity hashes. Real registration and fresh resolution preserved the originating execution. Synthetic promotion and rollback covered compare-and-swap conflicts and interrupted updates. [Registry](../../experiments/ml_engineering/registry.py) · [E10](../benchmark_results/stage3f_registry_full.json) · [Synthetic evidence](../benchmark_results/stage3f_registry_synthetic.json) | Lab; MLOps and ML platform. Single real package, rollback verified with synthetic versions. AI-assisted project work; personal contribution unassessed. |
| **R12** | Integrated opt-in artifact-based item-similarity serving into FastAPI for **100,836 MovieLens rating interactions**, with exact parity across **96 full-source HTTP comparisons** in SQLite and verified fail-closed startup, population compatibility and restart rollback. | The standalone loader reconstructs numeric CSR state and checks the persisted snapshot before publication. Synthetic A → B → A and six rejected targets verified controlled restart behavior. [Implementation](../../app/recommender/serving_artifact.py) · [E11](../stage3g_serving_closeout.md) | Core implementation, isolated application verification. Backend, MLOps and ML platform. Production deployment and production performance remain unverified. AI-assisted project work; personal contribution unassessed. |

R02 is additionally supported by the pinned Linux Python 3.12 SQLite/mock regression: 165 tests passed and three live PostgreSQL cases were skipped by their existing guards. This supports verified API and lifecycle regression coverage in the local test context. Serving artifact work remains pending. [Linux test evidence](../benchmark_results/stage3g2_linux312_regression.json)

All R01–R12 personal mastery entries are **Not assessed**. Use the following questions and demonstrations to establish the evidence independently.

| ID | Interview question | Independent demonstration |
|---|---|---|
| R01 | Why check the migration ledger before ingestion, and what persists after rollback? | Trace and explain one rating from CSV validation through PostgreSQL and KNN startup. |
| R02 | How do liveness and readiness differ when the KNN model is unavailable? | Follow a UI request through routing, service and schema; show an isolated unavailable-model response. |
| R03 | How do grain and uniqueness affect analytical joins? | Draw the fact/dimension join for genre fan-out and write an independent duplicate-grain test. |
| R04 | How do retries differ from backfills? | Explain the task graph and reproduce a small retry or interval test without running the full DAG. |
| R05 | What happens if a process stops after database write and before offset commit? | Explain the Kafka replay fixture and reconstruct the order of acknowledgement, persistence, and offset commit. |
| R06 | How does graceful Spark checkpoint recovery differ from Kafka crash replay? | Predict behavior for an extra file and a late event; independently compare CSV and Parquet on a toy dataset. |
| R07 | Why can global time cutoffs improve leakage controls? | Implement a temporal split with ties and calculate NDCG@3 by hand. |
| R08 | What do the CSR row pointers, column indexes, and values represent? | Construct a small CSR matrix and independently calculate dense and sparse storage. |
| R09 | Which contract fields must match before metric deltas can be compared? | Import a fixture twice, reopen SQLite, and diagnose a rejected comparison with a changed relevance threshold. |
| R10 | How do checksum integrity, model identity, and execution provenance differ? | Restore a synthetic artifact in a clean process and demonstrate that changing a CSR payload fails validation. |
| R11 | How do SQL transactions and pointer revisions prevent half-promotions and stale writes? | Promote two toy versions, race updates at one expected revision, and explain the resulting decision history and rollback. |
| R12 | Why does an artifact-backed startup still query ratings, and what makes its rollback explicit? | Trace the startup snapshot check, show a toy population mismatch, and verify a synthetic prior version after a controlled restart. |

## Role-specific short selections

Each ID denotes the complete bullet above. Review the purpose, implementation, metric scope and limitations before using the selection.

| Role | Select these bullets |
|---|---|
| Software Engineer | **R02, R01, R09** |
| Python Backend Engineer | **R02, R01, R12** |
| Data Engineer | **R01, R04, R05, R06** |
| ETL Developer | **R01, R04, R03** |
| Analytics Engineer | **R03, R06, R01** |
| Machine Learning Engineer | **R07, R08, R09** |
| MLOps Engineer | **R12, R11, R10, R09** |
| ML Platform Engineer | **R12, R11, R10, R08** |
| Recommendation Systems Engineer | **R07, R08, R02** |
| Forward Deployed Engineer | **R02, R01, R09** as application demonstration and reproducible diagnosis. Customer deployment and adoption achievements are pending. |
| AI Solutions Engineer | **R02, R07, R09** as adjacent implementation and evaluation evidence. Delivered AI solutions are pending. |
| Deep Learning Engineer | Specialized evidence pending. R07–R08 support adjacent evaluation and sparse state skills. |
| AI Engineer | Specialized evidence pending. R02 and R07–R09 support adjacent implementation and evaluation. |
| Generative AI Engineer | Generative AI implementation, evaluation and serving achievements pending. |
| RAG Engineer | Retrieval, grounding and RAG evaluation achievements pending. |
| Agentic AI Engineer | Agent orchestration, tool reliability and bounded task evaluation achievements pending. |

## Potential future achievements

The former Stage 3E and 3F opportunities were promoted to R10 and R11 after their offline verification gates passed. Remaining rows are **POTENTIAL — NOT YET RESUME-ELIGIBLE**. Bracketed values are evidence to collect.

| Role and milestone | Potential XYZ bullet | Implementation, tests, metrics and acceptance | Status |
|---|---|---|---|
| Backend / MLOps · 3F–3G | Changed verified startup by [measured amount] through approved artifact loading and rollback. | Establish registry and promotion rules, pass Linux serving gate, verify endpoint parity, and measure comparable startup and memory workloads. | Planned. |
| Recommendations / Deep Learning / AI · 4–6 | Improved [held-out quality measure] at [coverage and resource cost] through [verified model or retrieval design]. | Compare against frozen baselines under compatible criteria, verify fixture correctness and representative workload budgets, and report failures and coverage. | Planned. |
| GenAI / RAG / Agentic / FDE · 7–10 | Improved [grounding, task success or workflow acceptance] on [documented workload] by developing [verified system]. | Verify grounding, tool and recovery boundaries, and benchmark representative tasks with labeled evidence. Customer claims require actual verified customer evidence. | Planned. |

## Personal mastery register

| Dimension | Status | Evidence required |
|---|---|---|
| Conceptual understanding | Not assessed | Explain temporal leakage, CSR, and replay in your own words with a counterexample. |
| Code reading | Not assessed | Trace one rating through ingestion and startup without a prepared walkthrough. |
| Independent implementation | Not assessed | Build the toy split, NDCG@3 calculation, and CSR example. |
| Independent debugging | Not assessed | Diagnose incompatible comparison and corrupted artifact fixtures. |
| Architecture explanation | Not assessed | Draw core versus lab boundaries and distinguish training identity, execution and artifact identity. |
| Interview communication | Not assessed | Give a 30-second summary, a two-minute trade-off walkthrough and a five-minute fault analysis. |
| Live project demonstration | Not assessed | Reproduce idempotent registration and describe Kafka replay and Spark checkpoint recovery. |

[Stage 1 walkthrough](../learning/stage1_checkpoint.md) · [Stage 2 checkpoints](../learning/stage2_checkpoint.md) · [ML runbooks](../../experiments/ml_engineering/README.md)

Stage 3G-5 adds isolated endpoint parity evidence to R02. The 96 full-source HTTP pairs matched and the existing SQLite-backed lifespan cases passed. R01–R11 remain unchanged, artifact-backed production serving remains unverified, and personal mastery remains Not assessed. [Parity evidence](../benchmark_results/stage3g5_item_http_parity.json)

Stage 3G-6 adds isolated evidence for explicit, population-verified artifact initialization and 96/96 actual-lifespan HTTP matches. R01–R11 remain unchanged. Broader production release and recovery achievements remain provisional. Personal mastery remains Not assessed. [Acceptance record](../stage3g6_serving_integration.md)

Stage 3G-7 adds isolated failure and restart verification evidence to R02. R01–R11 remain unchanged. Production incident recovery is unverified and personal mastery remains Not assessed. [Reliability runbook](../stage3g7_serving_reliability.md)

**Stage 3G-8 provisional entry, resolved in Stage 3G-9 as R12.** Backend / MLOps evidence supported a candidate achievement on opt-in, population-verified item-model initialization with restart rollback. The existing app matched 96 full-source requests and rejected six invalid rollback targets in SQLite, with three paired measurements. The isolated claim is now accepted. Deployment and production performance claims remain unsupported. R01–R11 and Not assessed mastery status are preserved. [Stage 3G-8 evidence](../stage3g8_rollback_benchmark.md)

**Supporting benchmark wording for R12.** In three matched local SQLite/TestClient startup pairs, observed a **26.4% lower median initialization time** and **25.6% lower maximum sampled worker RSS** in artifact mode. Artifact startup was slower in one pair and pooled rated-request median and P95 were higher. This evidence covers a local sequential benchmark, with production performance still unverified. [Recomputed results](../benchmark_results/stage3g9_closeout.json)
