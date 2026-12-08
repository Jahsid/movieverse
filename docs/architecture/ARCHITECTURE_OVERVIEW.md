# MovieVerse architecture overview

> **Scope:** This document describes the source architecture observed in the 2026-11-25 audit. The approved future stage sequence is in [ROADMAP.md](../../ROADMAP.md), and Stage 0B decisions are in [docs/decisions.md](../decisions.md). Planned modules and learning labs are not implemented features.

## Executive summary

MovieVerse has a working FastAPI backend and five-page Streamlit client. The live recommendation API exposes only similar movies from a KNN model trained at API startup. Content-based and hybrid recommendation code is used by offline evaluation and tests, but is not exposed through HTTP. The database is PostgreSQL in normal operation; automated tests use isolated SQLite fixtures or mocks. The current source tree contains operational scripts and manual checks alongside automated tests. No source files were changed during this audit.

## Runtime and backend

`app/main.py` constructs `FastAPI`, registers the movies, recommendations, watchlist and analytics routers, and supplies `/`, `/health`, and `/ready`. Its lifespan opens a database session, reads all rating triples into pandas, and trains `MovieRecommender` once when ratings exist. A database query failure or memory exhaustion stops startup; empty ratings or ordinary model initialization failure leave the model unavailable while catalogue routes can run. The startup session closes on success or failure, and application model state clears on shutdown. There is no custom middleware or CORS configuration. `/health` retains a static liveness response. `/ready` makes one `SELECT 1` database check and checks the trained model flag without retraining.

| HTTP route | Input | Response contract | Implementation |
|---|---|---|---|
| `GET /` | None | Message object | `app/main.py` |
| `GET /health` | None | Status and application object | `app/main.py` |
| `GET /ready` | None | 200 if database and model available; otherwise 503, with `status`, `database`, `recommendation_model` | `app/main.py` |
| `GET /api/v1/movies/` | `page>=1`, `page_size=1..100` | `MovieListResponse` | `movie_service.get_movies` |
| `GET /api/v1/movies/search` | `q` nonempty, paging | `MovieListResponse` | `movie_service.search_movies` |
| `GET /api/v1/movies/{movie_id}` | Integer path ID | `MovieResponse`; 404 missing | `movie_service.get_movie_by_id` |
| `GET /api/v1/recommendations/similar/{movie_id}` | `k=1..20`, default 5 | `SimilarMoviesResponse`: `movie_id`, `title`, `recommendations` with IDs, titles, nullable genres, similarity | `recommendation_service.get_similar_movies` and lifespan model |
| `POST /api/v1/watchlist/` | `WatchlistCreate` | `WatchlistItemResponse`; 201 | `watchlist_service.add_to_watchlist` |
| `GET /api/v1/watchlist/{user_id}` | Paging | `WatchlistResponse` | `watchlist_service.get_user_watchlist` |
| `PATCH /api/v1/watchlist/{user_id}/{movie_id}` | `WatchlistUpdate` | `WatchlistItemResponse` | `watchlist_service.update_watchlist_status` |
| `DELETE /api/v1/watchlist/{user_id}/{movie_id}` | None | 204 | `watchlist_service.remove_from_watchlist` |
| `GET /api/v1/analytics/overview` | None | `OverviewResponse` | `analytics_service.get_overview` |
| `GET /api/v1/analytics/genres` | None | `GenresResponse` | `analytics_service.get_genres` |
| `GET /api/v1/analytics/ratings` | None | `RatingsResponse` | `analytics_service.get_ratings` |
| `GET /api/v1/analytics/top-rated` | `limit=1..100`, `min_ratings>=1` | `MoviesResponse` | `analytics_service.get_top_rated` |
| `GET /api/v1/analytics/popular` | `limit=1..100` | `MoviesResponse` | `analytics_service.get_popular` |
| `GET /api/v1/analytics/watchlist` | None | `WatchlistAnalyticsResponse` | `analytics_service.get_watchlist` |

Routes mostly delegate to services. The recommendation route directly checks model readiness and movie existence, while the watchlist service raises HTTP exceptions itself. Analytics routes centralize SQLAlchemy failures into a rollback and HTTP 503; other routes have less uniform database error handling. Stage 0C Part 2B added a declared Pydantic response model to the recommendation route without changing its JSON fields or HTTP behavior.

## Database architecture

`app/database/connection.py` loads `.env`, requires `DATABASE_URL`, normalizes older PostgreSQL URL schemes to psycopg, creates an engine with `pool_pre_ping=True`, and provides `SessionLocal` and a `get_db` yield dependency that closes sessions. Importing it constructs the engine. The loader reads the local Alembic revision graph, checks the PostgreSQL ledger and compares the public schema before starting ingestion. The [migration runbook](../../migrations/README.md) covers initialization and adoption.

| Table / model | Primary key and important columns | Relations and constraints |
|---|---|---|
| `movies` / `Movie` | `movie_id`; title, pipe-delimited genres, release year | Indexed movie ID |
| `users` / `User` | `user_id`; optional username, created time | Referenced by ratings/watchlist |
| `ratings` / `Rating` | Composite `(user_id,movie_id)`; float rating, optional timestamp | FKs to users and movies; composite key prevents duplicate pair |
| `watchlist` / `Watchlist` | `id`; user/movie IDs, status, `added_at`, `updated_at` | FKs to users and movies; named unique `(user_id,movie_id)`; status server default `PLANNED`; `updated_at` nonnull server default and ORM on-update |
| `ingestion_jobs` / `IngestionJob` | `id`; filename, status, record counts, created time | Tracks each load; no ORM relationship |

The models declare foreign keys but no SQLAlchemy `relationship()` properties. The actual Render schema was **not** connected to or inspected during this audit; ORM definitions and the prepared migration are evidence of expected schema, not proof of deployed schema. A prior migration runbook describes a missing `watchlist.updated_at` column, which remains an operational verification item.

## Pydantic contracts

`schemas/movie.py` defines a single movie and paginated movie list. `schemas/watchlist.py` defines the four allowed statuses, create/update input, item output, and paginated list. `schemas/analytics.py` defines the overview, genre counts, rating counts, rated-movie lists, and watchlist analytics responses. Stage 0C Part 2B added `schemas/recommendation.py` for the similar-movie item and response. `schemas/rating.py` is empty. All current resource routes now declare response models, including the recommendation route, which still returns a dictionary for FastAPI to validate and serialize.

## Service boundaries

Stage 1A added `app/data_pipeline/manifest.py`, a read-only CLI and helper that streams SHA-256 checksums and parses CSV records for file sizes, row counts, and columns. It records a UTC generation time separately from a timestamp-independent content fingerprint. It has no database import or ingestion call. The existing `load_data.py` still reads the fixed `data/raw/movies.csv` and `data/raw/ratings.csv` paths, validates them with pandas, transforms them, and calls `ingestion_service`; it does not yet consume the manifest.

Stage 1B added `app/data_pipeline/quality_report.py`, which extracts the same raw CSVs and summarizes per-row masks defined in `validator.py`. Fail-fast `validate_movies` and `validate_ratings` still raise on the first rule category in their original order; the report combines masks to count each rejected row once and separately counts overlapping reasons. It includes the Stage 1A dataset content fingerprint and has no database access. Missing required columns reject every row in that file; null movie genres are counted as missing values but are allowed by current ingestion rules. Stage 1C checks valid rating movie IDs against valid IDs present in `movies.csv`, reporting orphan rows and distinct missing IDs without changing ingestion.

`movie_service` uses SQLAlchemy for count, pagination, title `ILIKE`, and detail lookup. `recommendation_service` maps KNN results to one movie query and preserves rank. `watchlist_service` implements CRUD and transaction handling. `analytics_service` performs SQL aggregates; genre counts read every movie genre string and split it in Python. `ingestion_service` batches PostgreSQL inserts and conditional updates and records each ingestion job. These services have clear roles, although HTTP exceptions in `watchlist_service` couple it to FastAPI.

## Frontend and dependencies

`frontend/streamlit_app.py` owns the five-page sidebar and shared state. `pages.py` renders Home, Discover, For You, My Watchlist and Insights; `api_client.py` centralizes HTTP methods, timeout, base URL and user-facing errors; `components.py` provides cards, neutral poster fallback and shared display elements; `styles.py` injects the dark theme; `config.py` reads the demo user ID. Streamlit calls FastAPI through `requests`; it does not access PostgreSQL directly. Cards can consume a future `poster_url`, but the current movie model/API does not provide one. Discover's genre/year selection filters the current fetched page, not the full server catalogue. For You calls only the similar-movie endpoint.

## Deployment and dependency notes

`requirements.txt` is unpinned. `plotly` and `python-multipart` have no direct import or form-route use in the inspected source; they warrant dependency review, not immediate removal. No hardcoded database credential was observed; `.env` contents were deliberately not read. `.gitignore` excludes local secrets and generated files. See [DATA_FLOW.md](DATA_FLOW.md) and [TECHNICAL_DEBT.md](TECHNICAL_DEBT.md) for detailed traces and evidence-qualified issues.

### Ingestion job lifecycle

After schema verification, the loader commits a processing job before reading either CSV. The ingestion service applies per-file validation and the quality report's orphan-reference check before inserting users, movies, or ratings. A single transaction commits those inserts and the completed status. On a handled failure, the service rolls back and marks the processing job failed in a fresh transaction. A process termination or unavailable database can leave a processing row for investigation.

For completed jobs, `total_records` counts processed movie and rating rows, `imported_records` counts source rows actually inserted, and the job stores the remaining rows in `updated_records` and `unchanged_records`. The compatibility field `skipped_records` counts unchanged source rows. Derived users have separate result counters. Failed jobs record the source total if both files were extracted, otherwise zero. A failed job has zero committed dataset changes. Fail-fast ingestion does no row-by-row rejection, so `rejected_records` stays zero. Use the offline quality report for invalid-row counts. Existing historical job counts retain their original semantics.

New jobs record a UTC start and terminal timestamp. Monotonic duration in milliseconds runs through preparation of the terminal write. The CLI continues to return elapsed seconds through successful commit. Both successful and failed file loads retain the manifest-compatible fingerprint once both files have been hashed. Prepared frames and incomplete reads leave it NULL. Failed jobs store a fixed phase and code, and zero committed source counts. The failure update only matches a processing job, so a lost acknowledgement cannot replace a committed success.

### Stage 1F update policies

| Entity and key | Conflict policy |
|---|---|
| Movie, movie ID | Apply supplied title, genres and release year, including a change to a null year. |
| Rating, user ID and movie ID | Apply supplied rating and timestamp. The CSV is authoritative for supplied keys, including corrections with an older timestamp. |
| Derived user, user ID | Create missing IDs. Preserve existing usernames and creation times. |

Absent keys survive ingestion. Source duplicates and orphan movie references still fail validation. Within each batch the first conditional UPSERT locks existing keys and returns inserted keys. A second UPSERT uses null-safe comparisons and returns only updated keys. The remaining keys are unchanged. Both statements share the existing data transaction.

File loads return the manifest-compatible fingerprint of the bytes parsed. Callers may pass the previous result's `content_fingerprint` as `previous_fingerprint` to obtain `source_changed`. All loads reconcile against database state, including matching fingerprints. Prepared frames have no source-byte fingerprint. File extraction temporarily holds one CSV's raw bytes in memory alongside parsed data.

The declarative base lives in `app/database/base.py`. Both the ORM models and application connection module share it. The [Alembic baseline](../../migrations/README.md) can render the Stage 1F schema without initializing the application engine.

### ETL benchmark tools (Stage 1H)

`scripts/benchmark_etl.py` creates deterministic, referentially valid CSV samples and changed variants, measures offline extraction/validation/transformation/fingerprinting, and can run each offline case in a fresh process. `scripts/benchmark_scenarios.py` coordinates initial, identical-replay and changed-replay calls to the existing ingestion service. `scripts/benchmark_postgres.py` is the guarded disposable-database lifecycle: dedicated URL and explicit opt-in, actual local database/role verification, empty-public-schema requirement, PostgreSQL advisory lock, Alembic head initialization and cleanup. These scripts are manual learning/performance tools; they are not imported by FastAPI and add no production-serving dependency. The [benchmark analysis](../benchmark_results/stage1h_analysis.md) contains the observed local matrix and limitations.

## Stage 2 learning-lab boundary

Stage 2F preserves the modular monolith and its operational PostgreSQL dependency. The experiments remain outside application requirements and startup. The [current-state diagram and technology dispositions](STAGE2_BOUNDARIES.md) describe the verified boundary and distinguish approved lab behavior from deferred integrations.
