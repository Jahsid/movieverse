# MovieVerse

MovieVerse is a Python movie discovery, recommendation, and analytics project. It has a FastAPI backend, PostgreSQL data store, Streamlit interface, MovieLens CSV ingestion pipeline, and offline collaborative, content-based, and hybrid recommendation experiments. The project is being developed incrementally as both a functional platform and an engineering learning portfolio.

## What works today

- Movie list, title search, and details; watchlist CRUD; analytics endpoints and Streamlit pages.
- A similar-movie API backed by item-based cosine KNN trained from database ratings when the API starts.
- CSV validation and PostgreSQL ingestion, plus offline content-based, hybrid, and temporal evaluation code.
- A read-only MovieLens dataset manifest with file hashes, sizes, CSV columns, and row counts.
- A read-only data quality report with accepted/rejected counts and rejection reasons.

Content-based and hybrid recommendations are **not** live API features. There is no saved model loader, deep-learning model, RAG system, or agent workflow yet. The API requires a working database to start. With no ratings or an ordinary model training failure, catalogue routes can still start while recommendations return 503; memory exhaustion stops startup. `/health` retains its static liveness response; `/ready` checks the database and trained recommendation model and returns 503 if either is unavailable.

## Repository guide

| Location | Purpose |
|---|---|
| `app/api/`, `app/services/`, `app/schemas/` | HTTP routes, use cases, and API contracts |
| `app/database/` | SQLAlchemy connection and models |
| `app/data_pipeline/`, `load_data.py` | MovieLens extraction, checks, transformation, and ingestion |
| `app/recommender/`, `evaluate_recommender.py` | Recommendation models and offline evaluation |
| `frontend/` | Streamlit UI and HTTP client |
| `data/raw/`, `migrations/`, `scripts/` | Inputs, schema repair, and operational checks |
| `tests/` and root `test_*.py` | Automated tests and some manual checks |
| `experiments/data_engineering/parquet_duckdb/` | Isolated CSV/Parquet conversion, DuckDB analytics, and reproducible performance experiments; see its README and [Stage 2A learning checkpoint](docs/learning/stage2a_checkpoint.md) |
| `experiments/data_engineering/dbt/` | Isolated dbt OSS/DuckDB source, dimensional, quality/lineage, and incremental labs with disposable-path guards; see its README and the [Stage 2B learning checkpoint](docs/learning/stage2b_checkpoint.md) |

Generate and inspect raw-file metadata without a database connection:

```powershell
.venv-watchlist\Scripts\python.exe -m app.data_pipeline.manifest
```

To compare later, save a baseline outside Git with `--output $env:TEMP\movieverse-manifest.json`, then run the command with `--compare $env:TEMP\movieverse-manifest.json`. The CLI does not overwrite an existing output file. The documented source is MovieLens; the exact release version and source URL are unverified, so the manifest records them as `null`.

Inspect data quality as JSON without loading the database:

```powershell
.venv-watchlist\Scripts\python.exe -m app.data_pipeline.quality_report
```

The report uses the same movie and rating rules as fail-fast ingestion validation and checks valid rating movie IDs against the movie file. Its reason counts can overlap when a row has several errors; accepted plus rejected always equals total. User references and database state are not checked.

The detailed current-state inventory is in [docs/architecture/PROJECT_STRUCTURE.md](docs/architecture/PROJECT_STRUCTURE.md). The approved staged plan is in [ROADMAP.md](ROADMAP.md).

## Local development

Use Python on Windows from the repository root. These commands assume PowerShell and an isolated development PostgreSQL database.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Set `DATABASE_URL` in a local `.env` to a PostgreSQL connection string for the isolated database. `.env` is ignored by Git. Confirm the target before any write. The loader needs the existing Alembic tooling (`pip install -r requirements-migrations.txt`). Before importing either CSV it verifies the target's public schema and ledger against the configured migration head. Empty, unversioned or incompatible databases require separate migration review. See the [migration runbook](migrations/README.md).

Application startup fits the recommendation model from persisted ratings by default. The explicit artifact initialization option, trusted digest settings and restart rollback procedure are documented in the [serving integration runbook](docs/stage3g6_serving_integration.md).

```powershell
python load_data.py
uvicorn app.main:app --reload
```

In another terminal:

```powershell
streamlit run frontend/streamlit_app.py
```

The UI uses `MOVIEVERSE_API_URL` if set, otherwise `http://127.0.0.1:8000`. `MOVIEVERSE_DEMO_USER_ID` selects a demo profile and defaults to `1`; it is not authentication. API documentation is available at `/docs` while the API runs.

## Verification and safety

```powershell
python -m pytest
```

See [tests/README.md](tests/README.md) before running database-related checks. Most automated tests use isolated SQLite or mocks; they do not establish PostgreSQL migration compatibility. Root `test_*.py` smoke scripts may run work during pytest collection. Do not run the loader, manual database scripts, or [migrations](migrations/README.md) against a shared or production database as a test.

## ETL benchmark evidence

The offline sampler and timing tool is `python -m scripts.benchmark_etl`; it does not connect to a database. The PostgreSQL scenario runner is `python -m scripts.benchmark_scenarios` and refuses to run without the explicit opt-in and dedicated local test URL. It checks the database identity, requires an empty public schema, initializes with Alembic, holds an advisory lock, checks ingestion counts, and cleans its created schema. Use a hidden password prompt and never pass a database URL on the command line. See the [Stage 1H benchmark analysis](docs/benchmark_results/stage1h_analysis.md), [secure PowerShell runbook](docs/benchmark_results/stage1h_runbook.md), [sanitized raw measurements](docs/benchmark_results/stage1h_postgresql_matrix.jsonl), and separate [offline diagnostic results](docs/benchmarks.md#stage-1h-c3-offline-smoke-measurement).

The recorded local matrix covered 2,439/5,000, 5,611/25,000, and 9,742/100,836 movie/rating rows with batch sizes 250, 1,000 and 2,000, three scenarios and three repetitions. Batch size 1,000 remains the default. These measurements describe one local Windows/PostgreSQL setup, not production capacity.

## Development records

- [ROADMAP.md](ROADMAP.md): objectives, acceptance gates, tools, and learning goals for Stages 0A–10.
- [docs/architecture/](docs/architecture/ARCHITECTURE_OVERVIEW.md): current architecture, data flow, file audit, debt, and structural proposals.
- [Stage 1 learning checkpoint](docs/learning/stage1_checkpoint.md): ETL flow, migration/transaction behavior, debugging exercises, interview prompts and measured resume evidence.
- [Kafka learning checkpoint](docs/learning/stage2d_checkpoint.md) and [benchmark evidence](docs/benchmark_results/stage2d_evidence.md).
- [PySpark learning checkpoint](docs/learning/stage2e_checkpoint.md) and [benchmark evidence](docs/benchmark_results/stage2e_evidence.md).
- [Advanced Data Engineering checkpoint](docs/learning/stage2_checkpoint.md), [architecture disposition](docs/architecture/STAGE2_BOUNDARIES.md), and [resume evidence](docs/career/stage2_resume_evidence.md).
- [Stage 2 assessment](docs/stage2_advanced_data_engineering.md): completed Parquet/DuckDB, dbt, Airflow, Kafka and PySpark learning labs, and the completed Stage 2F review. [Stage 3 roadmap](docs/stage3_ml_engineering_plan.md). [Stage 3A temporal evaluation](experiments/ml_engineering/README.md). [Stage 3B dataset and feature contracts](docs/stage3b_feature_contracts.md). [Stage 3D experiment ledger](docs/stage3d_ledger.md).
- [docs/decisions.md](docs/decisions.md): architectural decisions and open decisions.
- [docs/progress.md](docs/progress.md): implemented work and stage status.
- [Stage 2C Airflow checkpoint](docs/learning/stage2c_checkpoint.md) covers orchestration, scheduling, and recovery. The [Airflow runbook](experiments/data_engineering/airflow/README.md) documents the isolated setup and verification.
- [docs/benchmarks.md](docs/benchmarks.md): measurement method and verified results only.
- [Project master](PROJECT_MASTER.md), [capability inventory](docs/project_inventory.md), and [career evidence bank](docs/career/movieverse_resume_master.md).
- [AGENTS.md](AGENTS.md): persistent contribution and safety instructions.

The project targets zero additional expenditure and a Windows Intel i3/8 GB development machine. Computationally intensive learning experiments may use free Google Colab resources when available; production behavior must remain independently maintainable.

### Ingestion job results

After schema verification, `python load_data.py` tracks extraction through commit. A successful run reports processed, inserted, updated, and unchanged movie and rating rows, separate derived-user counts, the manifest-compatible content fingerprint, and elapsed seconds. Failures exit with status 1. Use the job ID to look up persisted counts, UTC timing, file fingerprint when available, and the failure phase and code. See [ingestion job semantics](docs/architecture/ARCHITECTURE_OVERVIEW.md#ingestion-job-lifecycle).

For migration dependency setup, offline PostgreSQL SQL previews and the guarded local baseline test, see the [migration runbook](migrations/README.md).
