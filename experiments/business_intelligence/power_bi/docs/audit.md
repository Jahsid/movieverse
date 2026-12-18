# BI-0 repository audit · 2026-12-18

Paths below are relative to the repository root. This review used local files, Git metadata and environment listings. No database, CSV processing, installs, tests or remote fetch.

## Checkout and development state

Origin matches Jahsid/movieverse. Branch `feature/movieverse-platform-improvements` and its locally recorded upstream both resolve to `7a6e2c51e95fdc6f6d705b2d97275b8a39f7a4ea`. Remote freshness is unknown. Index initially clean. Ten modified files and eight untracked files predate BI.

- Modified — ROADMAP.md, docs/{decisions,progress,project_inventory,stage3_ml_engineering_plan}.md, experiments/ml_engineering/{README.md,test_baseline.py,test_registry.py,test_train.py}, tests/README.md.
- Untracked — docs/{stage3h1_testing_ci_plan.md,stage3h2_local_runner.md,stage3h2_offline_pins.json,stage3h2_offline_wheel_resolution.json,stage3h3_ml_regression.md}, scripts/{runner_tests/test_test_runner.py,test_runner.py,test_runner_plugin.py}.
- Both tracked raw files are clean. Index blob IDs for data/raw/movies.csv and ratings.csv are respectively `2c1b2e74fe24d0fc851aa9745702fcd7777f690a` and `51974adb19938bda0e00b2d8c051438fb33893f0`. No new full-file digest computed.

AGENTS.md and PROJECT_MASTER.md govern scope and evidence. README.md, ROADMAP.md, docs/progress.md, docs/decisions.md and the Stage 3 plan record 0A–0C, 1, 2, 3A–G and 3H-1/2 at their documented scopes including 3H-2R local recovery. Five 3H-3 cases await acceptance. Hosted CI, 3I and 3J remain pending. Inventory and career records end at MV-11 and R12. Recheck before allocating identifiers at evidence review. Keep shared tracker edits for a later approved stage.

## Existing application and contracts

FastAPI routes delegate to services and SQLAlchemy sessions. Streamlit consumes HTTP. Despite older README wording, app/main.py defaults to startup fitting and supports optional artifact loading. Neither path is needed for BI. app/database/connection.py loads dotenv and constructs an engine on import. Avoid importing it or relying on the ambient DATABASE_URL.

app/database/models.py and migrations/versions/0001_stage_1f.py plus 0002_ingestion_metadata.py describe the following expected relations. Names are unqualified. Verify public explicitly before use, including actual types, nullability, constraints, privileges and visibility.

| Relation | Expected source contract | BI consequence |
|---|---|---|
| movies | Integer movie_id PK, required string title, nullable genres string and release_year integer | Preserve every movie and unknown years |
| users | Integer user_id PK, optional username and created_at with server default | Import ID only. Creation time cannot date MovieLens membership |
| ratings | Composite PK (user_id, movie_id), both integer FKs to respective parents, required float rating, nullable integer timestamp | One stored value per pair. Range, increment and epoch meaning require separate checks |
| watchlist | Integer id PK, required user and movie FKs, unique pair, status, added_at and updated_at | Optional current state, no assumed history |
| ingestion_jobs | Integer id PK, filename, status, record counters and created_at. Revision 0002 adds fingerprint, updated/unchanged counts, zoned start/end, duration and failure fields | Optional operational context. Job time differs from rating and report refresh time |

app/data_pipeline/{extractor,validator,transformer,manifest,quality_report}.py provide CSV reading, positive ID, duplicate, half-star, integer timestamp and movie-reference checks plus file evidence. Titles are trimmed, only a terminal parenthesized four-digit year is extracted, genres are trimmed with missing values filled as empty strings. app/services/ingestion_service.py derives user IDs from ratings, inserts users on conflict do nothing and upserts movies and ratings in batches. Changes can replace a score and timestamp. Job state can persist separately from data. A database can contain prior rows or a partial population. Verify the stored population independently.

app/api/analytics.py exposes /api/v1/analytics with /overview, /ratings, /genres, /popular, /top-rated and /watchlist. app/services/analytics_service.py supplies distribution, count, average, HAVING and deterministic ordering references. Its genre counts exclude the unclassified placeholder. tests/test_analytics.py covers aggregates, rankings, empty tables and invalid parameters. Keep these API semantics intact.

## Analytical reference and gaps

Under experiments/data_engineering, parquet_duckdb/analytics.py and pyspark/analytics_sql.py offer analytical comparisons. dbt/models stages movies and ratings, joins ratings to movies and tokenizes genres in intermediate models. Its four dimensions, fact and bridge run on DuckDB. dbt/tests includes pair uniqueness, valid range, exact source reconciliation, calendar coverage, unclassified membership and unrated movie preservation. test_dimensional_semantics.py and test_negative_dbt_fixtures.py inform future adversarial cases.

Historical references from docs/progress.md and docs/benchmarks.md only — 9,742 movies, 610 raters, 9,724 rated and 18 unrated titles, 100,836 ratings totaling 353,083 stars, range 0.5–5.0. The dbt calendar spans 8,215 days from 1996-03-29 through 2018-09-24. Twenty genres, 22,084 memberships and 274,480 expanded observations demonstrate overlap. None is a required count for a new snapshot.

No tracked native BI project, M or DAX library found. Missing capabilities include a guarded BI connection, PostgreSQL equivalents of DuckDB transformations, a cross-tool snapshot check, slicer-aware measures, reports and independent BI tests.

## Environment and reproducibility

Linux Codespaces, default Python 3.14.2. Environment metadata shows .venv/core-py312 (3.12.3) with psycopg 3.3.9, SQLAlchemy 2.1.9 and pytest 9.2.0. No runtime import check. Preserve .venv/offline-ml-py314, serving-artifacts, test-reports and the Kafka and PySpark virtual environments. psql, postgres, pwsh and PBIDesktop were absent from PATH. Server availability, Windows installation, Desktop version, supported project formats and billing headroom remain unknown. Codespaces loopback cannot address the Windows laptop.

tests/conftest.py uses a dummy URL and SQLite isolation. tests/test_postgres_integration.py exercises live writes on an opt-in target. scripts/local_postgres_guard.py provides checked_url and verify_identity patterns tied to movieverse_itest. Do not run that suite for BI. docs/stage3h2_local_runner.md and scripts/test_runner.py separate core, offline ML and synthetic serving. A BI lane should remain independent.

.gitignore protects .env, virtual environments, Python caches and selected lab outputs. It lacks general PBIX, Desktop cache and BI output protection. Keep these outside the checkout until specific exclusions and source review are approved.

Repeat static checks from root with `git --no-optional-locks status -sb -uall`, `git rev-parse HEAD '@{u}'`, `git diff --cached --name-only` and `git ls-files -s data/raw`. Compare the listed source files against this audit before implementing contracts.
