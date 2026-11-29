# MovieVerse dbt / DuckDB experiment

**Stage:** Stage 2B-6 implemented as an isolated incremental lab: capability tests, controlled batch scenarios, disposable full-dataset copies, and full-refresh reconciliation. Stage 2B-5 remains the canonical analytical project and is not converted to incremental materialization. The experiment uses dbt OSS 2.0.11 and DuckDB 2.0.0 only; no Python dbt Core v1 distribution or separate `dbt-duckdb` adapter is installed.

## Tool choice and compatibility

As verified on 2026-11-28, dbt v2.0 is the current stable major line and dbt OSS 2.0.11 is its Apache-2.0 distribution. DuckDB is a generally available dbt v2 CLI adapter and is built into the distribution; no separate adapter package is required. dbt OSS itself is a Rust executable; the local Python environment is retained for the typed-fixture preparation script and dependency isolation. The pre-existing `uv` 0.8.6 tool installs into the new environment.

The minimal runtime/fixture environment uses Python 3.12.0 and pins `dbt-oss==2.0.11`, `duckdb==2.0.0`, and its three resolved support packages in `requirements.txt`. DuckDB Python is used only to produce/inspect the tiny compatibility database; dbt's DuckDB adapter uses its ADBC driver. No `dbc`, PyArrow, pandas or Python v1 adapter is installed.

dbt's first DuckDB connection downloaded its ADBC driver from the official dbt CDN after the network-enabled retry. The first fixture used DuckDB 2.0.0's default v2.0.0 storage format (header version 999), which the driver could not read (the driver accepts storage versions 64–68). DuckDB 2.0 documentation provides `storage_compatibility_version`; the fixture now uses `v1.4.0`, corresponding to storage version 67 and within the driver's range. The profile points to a new compatible fixture file. The original incompatible fixture is preserved at `output/movieverse_stage2b.duckdb` and was not overwritten.

Official dbt v2 docs also note that direct local flat-file functions such as `read_parquet()` may not be statically resolved, and that some v1 `dbt-duckdb` features are not yet supported. The Stage 2A converted files are temporary by design, so no full input has been copied into this experiment.

## Isolated setup

Create the environment from the repository root using an existing Python 3.12 installation and uv. The local cache keeps installation artifacts beneath this ignored experiment directory:

```powershell
py -3.12 -m venv experiments/data_engineering/dbt/.venv
$env:UV_CACHE_DIR = Join-Path $PWD 'experiments/data_engineering/dbt/.uv-cache'
uv pip install --python experiments/data_engineering/dbt/.venv/Scripts/python.exe -r experiments/data_engineering/dbt/requirements.txt
uv pip check --python experiments/data_engineering/dbt/.venv/Scripts/python.exe
```

The Stage 2B-2 compatibility fixture remains at `output/movieverse_stage2b_compatible.duckdb` (separate from the original incompatible fixture). The current `profiles.yml` targets the full MovieLens source database created by `prepare_sources.py`; prepare that database before running dbt. To recreate only the historical compatibility fixture, run the following from the experiment directory:

```powershell
$dbt = '.\.venv\Scripts\dbt.exe'
$env:DBT_SEND_ANONYMOUS_USAGE_STATS = 'false'
& .\.venv\Scripts\python.exe .\prepare_sample.py
& $dbt --version
```

The file `output/movieverse_stage2b_compatible.duckdb` is a disposable two-movie/three-rating fixture with Stage 2A column types (`INTEGER`, `VARCHAR`, `DOUBLE`, `BIGINT`) and storage compatibility `v1.4.0`. `prepare_sample.py` refuses to overwrite either an existing requested target or the incompatible file. Its local profile is `profiles.yml`; no live PostgreSQL or Render connection is configured. Generated database, environment, cache, logs, compiled artifacts and dbt package outputs are Git-ignored.

## Verification record

- `dbt --version`: **dbt-oss 2.0.11**.
- `uv pip check`: all five pinned packages compatible.
- `dbt debug --project-dir . --profiles-dir .`: passed against the configured local DuckDB file.
- `dbt parse --project-dir . --profiles-dir .`: passed for the model and singular SQL test.
- `dbt run --project-dir . --profiles-dir .`: passed twice; model `main.stg_ratings` materialized three rows.
- `dbt test --project-dir . --profiles-dir .`: passed twice; `assert_valid_rating_range` returned zero invalid rows.
- Read-only DuckDB 2.0.0 inspection verified the database tag `v1.4.0+`, the exact model schema (`INTEGER`, `INTEGER`, `DOUBLE`, `BIGINT`), three expected rows, two movie source rows and three rating source rows. This proves dbt-generated changes remain readable by the newer DuckDB 2.0.0 Python engine.
- Focused compatibility tests: **2 passed**. They verify explicit storage version, table schemas, row counts and refusal to overwrite an existing target.
- Original raw-file hashes still match the Stage 2A baseline: movies `5a5f32dd9bb3797b8e728a1b98958789d2b13f294a69fdfbc5727f8a9611aa07`; ratings `aa289ca83157595d0df6aea1be6a4ded676ddc4385472e8313a8ed9805352646`.
- The new environment and Python DuckDB fixture are separate from `.venv-watchlist` and `experiments/data_engineering/parquet_duckdb/.venv`; the latter still reports DuckDB 2.0.0. Root application requirements/constraints are unchanged.
- No original CSV was read or modified in this setup; no full MovieLens staging or dimensional modeling began.

## Next decision

Stage 2B-2 and 2B-3 are complete. The compatibility setting permits dbt OSS's ADBC driver and DuckDB 2.0.0 to operate on the same file. Stage 2B-4 is the next approval boundary; no dimensions, marts or incremental models have been added.

## Stage 2B-3 full MovieLens source and staging workflow

`prepare_sources.py` reuses Stage 2A's typed CSV-to-Parquet converter, quality checks, referential-integrity validation, logical round-trip comparison and raw-file hashing. It writes the converted full dataset into a new ignored DuckDB database at `output/movieverse_movielens_sources.duckdb` with storage compatibility `v1.4.0`. The two Stage 2B-2 compatibility fixtures remain separate and unchanged. Source preparation never overwrites an existing database: a prior prepared output is reused only after checking its storage version, schema, row counts, source CSV hashes, and deterministic logical value fingerprints; an unrelated or stale file is rejected.

From this directory, using the existing isolated environment:

```powershell
.\.venv\Scripts\python.exe .\prepare_sources.py
$env:DBT_SEND_ANONYMOUS_USAGE_STATS = 'false'
$dbt = '.\.venv\Scripts\dbt.exe'
& $dbt debug --project-dir . --profiles-dir .
& $dbt parse --project-dir . --profiles-dir .
& $dbt run --project-dir . --profiles-dir .
& $dbt test --project-dir . --profiles-dir .
```

The local profile targets the prepared source database and uses one thread. Source models use `source()`; model dependencies use `ref()`. Both staging models are views. `stg_movies` preserves source IDs, titles and genres and extracts a nullable year only from a trailing `(YYYY)`. Blank CSV fields follow the Stage 2A contract and become SQL NULL; non-empty text is preserved. `stg_ratings` preserves epoch seconds and adds a timezone-naive DuckDB `TIMESTAMP` explicitly normalized to UTC. Staging performs no filtering or aggregation, so every valid source record remains present.

Run the standard-library tests from the repository root:

```powershell
.\experiments\data_engineering\dbt\.venv\Scripts\python.exe -m unittest `
  experiments.data_engineering.dbt.test_compatibility `
  experiments.data_engineering.dbt.test_prepare_sources `
  experiments.data_engineering.dbt.test_dimensional_semantics `
  experiments.data_engineering.dbt.test_negative_dbt_fixtures -v
```

The source YAML documents the expected physical types and runs not-null, uniqueness and relationship tests. Singular SQL tests enforce positive identifiers, half-star ratings, unique user/movie rating pairs, source/staging count reconciliation and typed value preservation. Python `unittest` fixtures demonstrate rejection of duplicate keys, invalid ratings/references, targets outside the ignored output directory, and refusal to replace unrelated files. The tiny Stage 2B-2 fixture intentionally has repeated user/movie pairs and remains separate from the full MovieLens uniqueness contract.

### Stage 2B-3 verification record

- Full source preparation passed with **9,742 movies**, **100,836 ratings**, **610 distinct users**, and **18 unrated movies**. Stage 2A quality checks all returned zero issues. The database tag is `v1.4.0+`; source table schemas are `(movieId INTEGER, title VARCHAR, genres VARCHAR)` and `(userId INTEGER, movieId INTEGER, rating DOUBLE, timestamp BIGINT)`.
- Raw SHA-256 matched the saved baseline before/after preparation: movies `5a5f32dd9bb3797b8e728a1b98958789d2b13f294a69fdfbc5727f8a9611aa07`; ratings `aa289ca83157595d0df6aea1be6a4ded676ddc4385472e8313a8ed9805352646`.
- `dbt debug` and `dbt parse` passed. `dbt run` built **2 views** and succeeded on repeat. `dbt test` passed **24/24 tests**, including source and staging constraints, row reconciliation, value preservation, and the exact unrated-movie set. The initial test attempt caught an over-escaped regex in the test itself; after correcting it, all tests passed.
- The source preparation unit suite plus compatibility tests passed **8 tests** after correcting one test fixture to include the non-empty ratings table required by Stage 2A validation. The output was reused on a subsequent call after manifest, schema, count, hash, and logical fingerprint verification.
- Read-only DuckDB 2.0.0 inspection confirmed source/staging counts of 9,742 movies and 100,836 ratings, 610 distinct users, 18 unrated staged movies, and the expected staging types: movie ID/title/genres/release year as INTEGER/VARCHAR/VARCHAR/INTEGER; rating user/movie/rating/epoch/UTC timestamp as INTEGER/INTEGER/DOUBLE/BIGINT/TIMESTAMP. Example conversion preserved epoch `964982703` as UTC `2000-07-30 18:45:03`. The dbt-modified file remained readable with storage tag `v1.4.0+`.
- Expected physical source types are also checked directly with DuckDB; dbt source-column descriptions carry type expectations because dbt OSS v2 rejected column-level `meta` properties during parse.
- Stage 2B-3 changes remain confined to this experiment and documentation. No new dependencies, database service, PostgreSQL connection, Render access, raw-file modifications, dimensions or marts were introduced.

### ELT concepts and exercises

- **ETL vs ELT:** the Stage 1 loader validates and transforms before loading into PostgreSQL; this lab validates and loads typed source relations first, then applies SQL transformations in DuckDB with dbt. ELT is useful when the analytical engine can efficiently transform loaded data and SQL models improve lineage and reviewability.
- **Raw/source/staging:** raw CSV is the immutable canonical input; source tables are typed, validated copies with recorded source hashes; staging views standardize names/types and derive only `release_year` and UTC timestamps. Staging is deliberately not a business mart.
- **`source()` vs `ref()`:** `source()` declares dependency on externally prepared relations and supports source tests; `ref()` points to dbt-owned models and builds model DAG dependencies.
- **Views vs tables:** views avoid a second full copy and keep rebuilds lightweight for this dataset. Repeated queries recompute the simple casts and timestamp conversion; materialization can be measured later if downstream workload warrants it.
- **Reconciliation and tests:** source-versus-staging counts prove record preservation; value checks prove logical field equality, including NULL-aware string comparisons; uniqueness and relationships encode keys and referential integrity. These tests detect contract violations but do not replace upstream source validation.
- **Interview prompts:** Why use ELT for analytics but ETL for serving ingestion? How do `source()` and `ref()` affect dbt lineage? What risks do views and repeated casts create? How would you test late-arriving or changed records? Why compare logical values separately from file hashes?
- **Independent exercises:** add a release-year edge-case fixture (titles without a year, multiple parenthesized years, whitespace); produce an EXPLAIN plan for staging; compare a table materialization to views; add a source timestamp bounds test; intentionally corrupt a disposable copy and inspect which tests identify it.

## Stage 2B-4 intermediate and dimensional models

### Business questions and grain

The model supports questions such as ratings by movie, observed user and UTC calendar date, and movie coverage by genre. It does not claim user profile attributes or rating history beyond the one current source row for each user/movie pair.

`fct_ratings` has the grain **one observed rating per `(user_id, movie_id)`**. The validated source contract makes that pair unique. It stores the rating measure, original epoch seconds, UTC timestamp and `date_key`. `int_movie_ratings` joins a rating to one staged movie record; source relationship and movie-key uniqueness checks prevent unmatched rows and join multiplication. The fact deliberately does not join to the multi-row genre bridge.

### Model map

```mermaid
flowchart LR
    SM[source_movies] --> STM[stg_movies]
    SR[source_ratings] --> STR[stg_ratings]
    STM --> IMR[int_movie_ratings]
    STR --> IMR
    STM --> DM[dim_movies]
    STR --> DU[dim_users]
    STR --> DD[dim_date]
    STM --> IGT[int_movie_genre_tokens]
    IGT --> DG[dim_genres]
    IGT --> BMG[bridge_movie_genres]
    IMR --> FCT[fct_ratings]
    DM --> FCT
    DU --> FCT
    DD --> FCT
    DM --> BMG
    DG --> BMG
```

```mermaid
erDiagram
    DIM_USERS ||--o{ FCT_RATINGS : observed_user
    DIM_MOVIES ||--o{ FCT_RATINGS : rated_movie
    DIM_DATE ||--o{ FCT_RATINGS : occurred_on
    DIM_MOVIES ||--o{ BRIDGE_MOVIE_GENRES : assigned
    DIM_GENRES ||--o{ BRIDGE_MOVIE_GENRES : classifies
```

### Keys, dimensions, and storage choices

| Model | Grain / key | Verified rows | Purpose |
|---|---|---:|---|
| `int_movie_ratings` | One source rating; natural pair `(user_id, movie_id)` | 100,836 | Join rating timestamps/values to the single movie record before fact projection. |
| `dim_movies` | One movie; natural `movie_id` | 9,742 | Movie title, raw genre text, nullable parsed release year; includes all 18 unrated movies. |
| `dim_users` | One observed user; natural `user_id` | 610 | Identifies users appearing in ratings; no demographics are invented. |
| `dim_date` | One UTC calendar day; deterministic `date_key = YYYYMMDD` | 8,215 | Calendar attributes over the inclusive observed range 1996-03-29 to 2018-09-24. |
| `dim_genres` | One genre label; natural `genre_name` | 20 | 19 observed genre labels plus the explicit unclassified sentinel. |
| `fct_ratings` | One rating; natural pair `(user_id, movie_id)` | 100,836 | Rating measure, epoch, UTC timestamp and date dimension key. |
| `bridge_movie_genres` | One unique movie/genre pair | 22,084 | Encodes multi-valued movie genre membership without changing fact grain. |

No hashed surrogate keys were added: the MovieLens identifiers are stable, unique within this dataset, and useful for direct reconciliation. The date key is a deterministic calendar encoding, not a generated sequence. This avoids an extra hash macro/dependency and avoids surrogate-key maintenance for a compact local model. `genre_name` is the natural genre key. All models remain views: the dataset is small and there is no measured repeated-query workload yet to justify storing another copy. A later stage may compare view and table costs before changing this choice.

`dim_date` includes every date, not only dates with a rating, between the minimum and maximum UTC rating date inclusive. It has calendar year, quarter, month number/name, day number/name, ISO weekday/week and weekend flag. A full observed-date-only table would not support gap-free calendar reporting; extending beyond observed bounds is outside this source-driven model.

### Genre bridge semantics and fanout

`int_movie_genre_tokens` splits pipe-delimited values, trims tokens and removes duplicate assignments. The exact case-insensitive MovieLens sentinel `(no genres listed)`, and blank/NULL genre values under the Stage 2A parser contract, become one `(no genres listed)` bridge member marked `is_unclassified = true`. The full source has 34 such movies. `bridge_movie_genres` contains 22,084 distinct movie/genre assignments and covers all 9,742 movies.

Genre membership is many-to-many: a movie can belong to several genres and a genre can contain many movies. Therefore genre-level rating counts and sums overlap across categories. On this dataset a deliberate join of `fct_ratings` to the bridge returns 274,480 rows from 100,836 fact rows. Summing across genres double-counts ratings by design. Keep the base fact free of the bridge; for genre analysis, aggregate by genre and label totals as overlapping, or allocate measures under a separately documented rule.

### Verification and reconciliation

- dbt OSS **2.0.11**, DuckDB Python **2.0.0**, storage tag `v1.4.0+`; one thread, existing experiment environment.
- `dbt debug` and `dbt parse` passed. The final `dbt run` built **10/10 views**; another run succeeded and row counts plus deterministic logical SHA-256 signatures for all 10 models were identical.
- Final `dbt test`: **69/69 passed**. This retains all 24 Stage 2B-3 checks and adds dimension, fact, bridge, date, and reconciliation coverage.
- Source and fact each contain **100,836** ratings; each has rating sum **353,083.0**, minimum **0.5**, maximum **5.0**. The exact source/fact row comparison and rating/date-key checks pass.
- Readback types include `fct_ratings` (`INTEGER`, `INTEGER`, `INTEGER`, `DOUBLE`, `BIGINT`, `TIMESTAMP`); the date dimension contains 8,215 rows and the full range; the bridge has 22,084 rows and all movie keys.
- Experiment standard-library suite: **12 passed** (8 preparation/compatibility tests plus 4 dimensional negative/semantics controls). Core pytest: **165 passed, 9 skipped, 1 existing warning in 12.43s**. The added optional experiment test module skips when DuckDB is absent.
- Raw hashes still match the Stage 2A baseline after preparation and dbt execution. The database and dbt-generated files are ignored; no core requirements or Stage 2A files changed.

Run all models and tests after source preparation with the Stage 2B-3 commands above. The local database is disposable; the safe preparation script verifies and reuses it and refuses stale/unrecognized targets. Never point this profile to PostgreSQL or a hosted service.

### Concepts, questions, and exercises

- **Star vs snowflake:** the fact connects directly to denormalized descriptive dimensions, giving a star. Splitting genre attributes into more normalized subdimensions would create a snowflake and extra joins; this tiny genre dimension has no need for it.
- **Fact vs dimension:** the fact records measurable rating events; dimensions supply descriptive movie, observed-user, date and genre context. **Grain** states exactly what one fact row means and governs valid joins/aggregations.
- **Natural vs surrogate keys:** source IDs and genre labels are natural keys here. A generated hash can simplify warehouse key width, but introduces collision/canonicalization and compatibility concerns and is unnecessary for this isolated model. `YYYYMMDD` offers a deterministic date key but is not a general substitute for all surrogate-key strategies.
- **Transaction vs snapshot fact:** ratings are transaction/event-like observations at a user/movie pair. A periodic snapshot would summarize state at a cadence and can repeat entities across dates; this input has no repeated rating history to justify a snapshot fact.
- **Bridge and fanout:** a bridge represents a many-to-many assignment. Joining it to a fact multiplies rows when one dimension member maps to multiple categories; counts/sums then overlap unless explicitly allocated.
- **Slowly changing dimensions:** Type 1 overwrites changed attributes; Type 2 retains effective-dated versions and requires fact keys to resolve the correct version. MovieLens contains no historical movie-attribute snapshots here, so neither is implemented.
- **Views vs tables:** views keep outputs compact and reruns cheap in storage; their SQL is recomputed when queried. Tables trade storage and refresh cost for potentially faster repeated reads, which remains unmeasured.
- **Interview questions:** What is the fact grain and how did you test it? Why use a date dimension? How do you prevent fanout? When should a bridge be used? How would Type 2 SCD alter fact joins? What evidence would justify materializing these views?
- **Independent exercises:** add a small fixture with repeated genre tokens and verify pair de-duplication; write a genre report that labels overlapping counts; compare view and table query timings with repeated runs; design a Type 2 movie dimension using fabricated test-only history without presenting it as source data; add a fact measure aggregation reconciliation by UTC month.

## Stage 2B-5 — Negative tests, lineage, and documentation

### Audit of the dbt data-test suite

The 79 tests present at the start of this audit were reviewed by source YAML, model YAML, singular SQL, and manifest dependencies. The table groups by purpose; categories overlap because one assertion can enforce several contracts.

| Category | Existing coverage | Audit finding |
|---|---|---|
| Source quality | Source `not_null`, movie-ID `unique`, rating-to-movie `relationships`; positive IDs, rating domain/half-star step, unique user/movie pair | Good coverage of the available CSV contract. Source data types are checked by `prepare_sources.py` against explicit schemas, not by generic dbt tests. |
| Schema and required values | `not_null` tests across source, staging, intermediate, dimensions, fact and bridge; nullable genres/release year intentionally have no `not_null` | Correctly preserves documented nullable fields. Physical/model types are inspected in the generated dictionary; no separate SQL type test was needed for explicit casts and source-schema checks. |
| Uniqueness | Unique movie, user, date, and genre keys; source rating-pair, intermediate/fact grain, and bridge-pair singular checks | Covers natural keys and declared grains. |
| Referential integrity | Source ratings to source movies; staging/intermediate ratings and genre tokens to movies; facts to user/movie/date dimensions; bridge to movie/genre dimensions | Relationships are checked at each model boundary. |
| Business rules | Positive identifiers, half-star range/domain, expected full fact count, unrated-movie preservation, explicit unclassified genre | Rating range is checked both at source and staging; this overlap is retained because it verifies both the incoming contract and transformed output. The full-count assertion intentionally pins this full-data experiment and is not suitable for arbitrary samples. |
| Fact grain | Intermediate and fact user/movie uniqueness; expected fact count; exact per-row source/fact reconciliation | Existing grain and join fanout are detectable through count, uniqueness, and row-level reconciliation; a separate fanout-count test would duplicate these protections. |
| Source-to-target reconciliation | Source/staging counts and values; movie and user dimensions; fact row values and rating aggregate; bridge/token values | Count-only checks are diagnostic; exact typed-value and row-level comparisons supply stronger coverage. |
| Temporal consistency | Epoch-to-UTC equality in staging; fact timestamp/value parity and date-key equality; contiguous UTC date dimension coverage and key format | Rating timestamp is event time. It is not evidence of ingestion time or source freshness. |
| Genre bridge integrity | Unique movie/genre pairs, exact token parity, movie coverage, dimension relationships, unclassified sentinel | One gap remained: relationships did not reject unused extra rows in `dim_genres`. Added `assert_dim_genres_matches_tokens.sql` to enforce exact set equality; a disposable negative fixture confirms an extra member fails. |

No custom generic test was justified: dbt's built-in generic tests already cover reusable nullability, uniqueness, and relationship rules; MovieLens-specific domains and cross-model contracts are clearer as singular SQL assertions. No source freshness test is added because source tables have no ingestion timestamp or freshness SLA.

**Redundancy and weaker-check review:** `assert_valid_rating_range` checks target bounds while `assert_source_rating_contract` checks bounds plus half-star increments at source; the overlap is intentional as a transformation-boundary guard, and source preparation also validates the value contract. `assert_fact_expected_count` overlaps with source/fact exact reconciliation, but pins the known full MovieLens release count; this test must be updated or parameterized if the dataset contract changes. The aggregate reconciliation by itself would be weak (count and sum can hide offsetting row errors), so it is retained only alongside exact per-key source/fact reconciliation. Relationship tests are complemented by separate non-null tests for their keys. Physical types are guarded by explicit source preparation schemas and documented/read-back model types, rather than by redundant SQL data tests.

Run the complete local workflow from this directory with the existing dbt environment:

```powershell
& .\.venv\Scripts\python.exe .\prepare_sources.py
$env:DBT_SEND_ANONYMOUS_USAGE_STATS = 'false'
$dbt = '.\.venv\Scripts\dbt.exe'
& $dbt debug --project-dir . --profiles-dir .
& $dbt parse --project-dir . --profiles-dir .
& $dbt build --project-dir . --profiles-dir . --threads 1 --generate-info-schema
& $dbt run --project-dir . --profiles-dir . --threads 1
& .\.venv\Scripts\python.exe .\generate_artifact_docs.py
```

`dbt build` executes models and their selected tests in dependency order. The model `data_tests` declarations use generic `not_null`, `unique`, and `relationships` tests; SQL files under `tests/` are singular tests whose result must return zero violating rows. These are data-quality checks on warehouse content. Python `unittest` checks test the correctness and safety of the harness itself. Positive tests prove the canonical data satisfies its contract. `test_negative_dbt_fixtures.py` copies the ignored source database into a temporary directory, corrupts only that copy, runs one dbt selector, and asserts dbt reports the expected test failure. The six expected failures (duplicate movie ID, invalid rating, orphan movie reference, duplicate fact grain, fact aggregate mismatch, and unused genre dimension member) are successes of the negative-test harness and are never counted as a passing dbt regression run.

The experiment's data contract is encoded by explicit source schemas, source/model descriptions, key and relationship tests, rating bounds, and source-to-fact reconciliation. `source()` edges connect the externally prepared tables to staging; `ref()` edges connect dbt models. `target/manifest.json` is the dependency source of truth and `target/run_results.json` supplies observed model execution order. The generator checks that each model dependency appears before its consumer, inspects local relation types, and writes [`docs/lineage.md`](docs/lineage.md) and [`docs/data_dictionary.md`](docs/data_dictionary.md). The generator rejects missing resource/column descriptions and manifest/schema mismatches. Regenerate after a successful `dbt run`; a subsequent `dbt test` replaces `run_results.json` with test results, so run the model command again before refreshing the graph.

Verified selection examples (dbt OSS 2.0.11):

```powershell
& $dbt ls --project-dir . --profiles-dir . --select 'source:movielens.source_movies+' --output name
& $dbt ls --project-dir . --profiles-dir . --select '+fct_ratings' --output name
```

The first selects the movie source, staging, downstream movie/genre/fact models and related tests. The second selects the full upstream closure of the rating fact and related tests. Source freshness is not configured: the prepared source tables have no trustworthy `loaded_at`/update timestamp or freshness SLA, and the original CSV timestamps describe rating events rather than source-file arrival. Freshness checks would give misleading signals until an operational source-update contract exists.

The installed CLI supports `dbt docs generate` and `dbt docs serve`. `docs generate --write-catalog` was attempted, but generation failed when the local ADBC DuckDB driver load failed and dbt's browser-side CDN fallback was blocked by network policy. `docs serve` support was verified with CLI help only; the server was not started. No distribution switch or network workaround was used. The checked-in Markdown is the offline documentation fallback, generated from verified local artifacts.

### Stage 2B-5 verification record

- `prepare_sources.py` safely reused the canonical local experiment database after validating it. Counts remain 9,742 movies, 100,836 ratings, 610 users and 18 unrated movies; storage tag is `v1.4.0+`.
- `dbt debug`, `dbt parse`, `dbt run` (10/10 models), `dbt test` (80/80 tests) and `dbt build` (90/90 model+test nodes) succeeded. `dbt build --static-analysis strict` also returned success but warned that static analysis did not run because the installed dbt OSS build lacks that engine; do not treat that as static-analysis verification.
- `dbt docs generate --write-catalog` is supported but did not complete, for the network/driver reason above. CLI help confirmed `dbt docs serve`; it was not launched.
- The manifest contains 2 sources, 10 models and 80 test nodes. Both generated Markdown files were regenerated twice with stable SHA-256 hashes: data dictionary `3e5129612b731ae8aa1b8fc1951946a84904cbde4b6ab4677de155ed572decc2`; lineage `d1df53b1b777332b1aaa32c834e1f7b0abc7e052015c83abdd5577ddf7eb2957`.
- Six disposable negative dbt checks passed as harness tests. Each expected dbt failure was printed separately; the canonical database was never modified.
- The Stage 2B experiment `unittest` suite passed **18 tests**; the isolated core suite passed **165 passed, 10 skipped, 1 existing warning in 15.97s**, with an in-memory SQLite URL and PostgreSQL integration opt-in removed. `uv pip check` found no compatibility issues among five installed packages.
- Raw hashes still match baseline: movies `5a5f32dd9bb3797b8e728a1b98958789d2b13f294a69fdfbc5727f8a9611aa07`; ratings `aa289ca83157595d0df6aea1be6a4ded676ddc4385472e8313a8ed9805352646`. No PostgreSQL or Render access was made.

### Stage 2B-6 incremental processing lab

The incremental experiment lives in [`incremental_lab/`](incremental_lab/README.md), separate from the ten canonical views. Its incoming ledger carries `ingestion_batch_sequence` and `synthetic_ingested_at_utc` only as generated lab metadata; MovieLens `timestamp` remains event time. The target grain is one user/movie pair, keyed by the composite natural key. The greatest accepted batch sequence wins for a repeated pair. The batch is append-only: absence is not a deletion, and explicit tombstones are outside this experiment.

Official dbt OSS v2 capability documentation was checked against the installed DuckDB adapter. Local isolated probes on DuckDB 2.0.0 verified `is_incremental()`, `merge`, composite `unique_key`, destination `incremental_predicates`, replay, `--full-refresh`, append and delete+insert. Merge was selected because it updates matched natural keys and inserts new ones; append duplicates keys on replay, and delete+insert adds unnecessary delete/write work for this small single-row-per-key workload. The failure probe showed a failed merge leaves the prior target unchanged and retry succeeds. The v2 CLI ignores a v1 `merge_update_set_expressions` key, so it is not used. A strict `on_schema_change='fail'` check falsely reported all output types as out of sync with this adapter; explicit SQL casts plus stable model output are used instead, and schema changes require a reviewed full refresh.

The model filters incremental input by the active batch sequence and rejects stale batches below the target's maximum accepted sequence. It does not use `max(rating_timestamp_epoch)` as a watermark. A new batch may contain an older event timestamp; a later batch may correct an existing historical fact. Full refresh reads all accepted batches and chooses the greatest batch sequence per natural key with deterministic ordering. Preflight singular test `assert_incremental_input_contract` detects null/non-positive identifiers, invalid half-star ratings, missing movie keys and duplicate user/movie keys within a batch. Run the preflight test before applying a batch. An invalid batch therefore fails before model mutation; a separate injected merge failure verifies adapter-level rollback/retry. Empty batches are no-ops. Existing records are never deleted implicitly.

Run the actual three-repetition full-data comparison (it creates unique temporary database/project copies beneath ignored `output/`, then removes them):

```powershell
experiments\data_engineering\dbt\.venv\Scripts\python.exe -m experiments.data_engineering.dbt.incremental_lab.run_full_benchmark --repetitions 3
```

The runner requires the prepared canonical source file to exist, opens it only to copy source tables into a new disposable database, uses one thread, strips database URL/PG opt-in environment variables from dbt children, verifies the two raw CSV hashes against the recorded baseline before/after, and appends each completed measurement to `output/incremental_benchmark.jsonl` immediately. A final `run_complete` JSONL row records raw-hash verification; partial measurement rows remain if interrupted. It compares a full rebuild of the full two-batch ledger with an initial build plus the 200-row batch-2 delta. The final logical row fingerprints must match.

Verified actual comparison (three repetitions, 100,836 original ratings; generated batch 2 has 100 corrections and 100 new, older-event-time ratings; final fact has 100,936 rows):

| Operation | CLI wall median (min–max) | dbt model execution median (min–max) | Peak dbt CLI process working set median (min–max) |
|---|---:|---:|---:|
| Full refresh from the 101,036-row batch ledger | 4.559 s (4.439–4.904) | 0.394 s (0.242–0.413) | 5.145 MiB (5.141–5.156) |
| Incremental application of the 200-row batch 2 | 3.902 s (3.696–4.564) | 0.180 s (0.168–0.234) | 5.148 MiB (5.145–5.367) |

The one-line medians describe this local run only. These are different input scopes but equivalent final states: the incremental path scans/applies 200 incoming records after a separately completed baseline, while full refresh resolves the complete 101,036-row ledger. CLI wall time includes process startup and connection/setup overhead; dbt `run_results.json` execution time is the model node's reported execution interval. The observed CLI difference is small and ranges overlap; it does not justify changing the normal full-load or ingestion strategy. No production or general performance claim follows.

Memory is only the Windows `GetProcessMemoryInfo` peak working set sampled for the dbt CLI process. It excludes the Python benchmark parent and any descendants, and the small values should not be interpreted as total operation memory or DuckDB engine memory. The user-provided laptop target is Intel i3-1115G4/8 GB; this run used Python 3.12.0, DuckDB 2.0.0 and dbt OSS 2.0.11. All six records share final logical SHA-256 `d5d3fb134e718ce05fd1ebac8837c6465a3caf23c90d2d114a5c553064b62117`. Raw hashes remained at the established Stage 2A values.

Fixture expected/actual row classifications (inserted + updated + unchanged equals rows in the attempted batch):

| Scenario | Input rows | Inserted | Updated | Unchanged | Result |
|---|---:|---:|---:|---:|---|
| Initial load | 3 | 3 | 0 | 0 | 3 facts |
| Batch 2: correction + late event | 2 | 1 | 1 | 0 | 4 facts |
| Identical batch 2 replay | 2 | 0 | 0 | 2 | Same 4 facts |
| Batch 3 historical correction | 1 | 0 | 1 | 0 | Same 4 facts |
| Corrected retry at batch 4 | 1 | 1 | 0 | 0 | 5 facts |
| Empty batch 5 | 0 | 0 | 0 | 0 | Same 5 facts |

Stale-sequence replay is a no-op. Duplicate pair, invalid rating and orphan movie preflight checks each fail independently while the fact remains unchanged. Removing the rejected fixture rows and retrying a corrected batch succeeds. A forced adapter merge error also preserved the previous fact and then retried successfully. Full refresh through batch 4 exactly matched the incremental table. No deletion semantics were implied by absence.

An earlier canonical-build attempt changed the canonical DuckDB file's byte hash, but no pre-attempt hash or command-level connection trace was recorded. Its exact target/cause and historical file state are unknown; no restoration or replacement was attempted. For final verification, the verifier independently prepared sources from `data/raw/`, copied the complete dbt project to a temporary directory, and wrote a profile containing the resolved disposable database path. Child environments had database URL and PostgreSQL opt-in variables removed. `dbt debug` confirmed the target, `dbt parse` passed, and `dbt build --generate-info-schema --threads 1` passed **90/90 nodes**. Read-only comparisons established matching source schemas and exact values, all ten model schemas/values/counts, and normalized view SQL. The current canonical SHA-256 was `D273ED0E91A14391D72AFB007595ABE909CC13510E35839C96B10FFFA9B44FBD` before and after this verification; original CSV hashes matched baseline.

`incremental_lab/isolation.py` rejects the canonical file and normalized aliases, paths outside the supplied temporary root, and non-`.duckdb` paths before profile creation. The benchmark runner uses the same guard; its refusal-before-profile test passes. Full Stage 2B verification passed **26 experiment unittest tests** and **168 core pytest tests, 13 skipped, one existing warning**. Six negative dbt outcomes on disposable corrupt fixtures are expected by the harness and are not successful dbt test runs. The historical byte rewrite remains an unresolved incident: the new rebuild establishes present logical parity and verifies the current workflow leaves the canonical file unchanged, not that earlier bytes were preserved.

Stage 2B is complete as an isolated lab. The exact benchmark JSONL and distributions are retained under `docs/benchmark_results/`; no incremental logic is promoted to the application. The [learning checkpoint](../../../docs/learning/stage2b_checkpoint.md) records architecture, decisions, evidence, limitations and exercises.

### Incremental processing concepts and interview prompts

- **Full refresh vs incremental:** full refresh recomputes current state; incremental processes a bounded delta. Compare only after defining identical target semantics and verifying the final state.
- **Watermark vs batch sequence:** event-time maximum is unsafe for late records and historical corrections. A monotonic delivery/batch sequence controls replay order here; production CDC would need durable offsets or source change versions.
- **MERGE vs append vs delete+insert:** merge upserts matched keys in one operation; append is appropriate for immutable event logs but is not replay-idempotent without dedupe; delete+insert is a portable alternative with extra writes. The installed v2 DuckDB adapter passed local merge, append and delete+insert probes.
- **Idempotency and retries:** repeat the same batch and assert unchanged logical state; failure must not partially apply target changes. The ledger remains the retry source.
- **Late arrivals and backfills:** event time describes when a rating happened; batch sequence describes when the lab received it. A backfill is a deliberate replay with explicit precedence and reconciliation, not a lowered global watermark.
- **CDC distinction:** this is batch incremental processing over an append-only synthetic ledger, not log-based CDC. It has no deletes, source offsets, schema registry or exactly-once claim.
- **Questions:** Why does event-time watermarking miss late data? What makes merge replay-safe? How do you resolve two corrections in one batch? Why is a composite key appropriate? What does a delete tombstone need? How do you prove a delta result matches a rebuild?
- **Exercises:** add a test for an older batch after a newer sequence; design tombstone semantics in a disposable branch; report changed-key count independently of row count; compare merge with delete+insert on the same batch and state; design a backfill protocol that preserves historical corrections.

### Data testing and observability concepts

- **Data quality vs software testing:** software tests verify code behavior; dbt data tests query persisted relations for violated data contracts. Both are necessary: a correct query can still consume malformed source values.
- **Generic vs singular tests:** generic tests parameterize reusable rules over columns/relations; singular tests encode a named SQL assertion and fail when its query returns rows.
- **Positive vs negative tests:** the ordinary suite confirms valid input passes. Negative tests corrupt a disposable copy and prove the intended rule rejects invalid data; expected test failure is asserted by an outer test harness.
- **Data contracts:** schemas, grain, nullability, domains, uniqueness, relationships and reconciliation rules make producer/consumer assumptions explicit. Tests detect violations but do not automatically repair them.
- **Lineage and impact analysis:** manifest edges let an engineer trace ancestors before changing a model and descendants after it changes. Test nodes also depend on the relations they validate.
- **DAG execution:** `source()` and `ref()` create graph edges; dbt schedules nodes after their dependencies. Selection operators `+` include parents/children, and tests may be included indirectly.
- **Documentation:** model/column descriptions and generated schema metadata help analysts use the warehouse. dbt v2 has docs commands, but local browser generation had an environmental driver/CDN failure here; generated Markdown remains available.
- **Freshness and observability:** source freshness requires a timestamp or other trustworthy change signal and an SLA. This static local CSV import has no such arrival metadata. Test failures, run results and manifests provide bounded quality and lineage observability, not production alerting.
- **Root-cause analysis:** identify the failed contract, trace its manifest parents, inspect the source/staging relation and compare counts/types before changing transformations; reproduce only in a disposable fixture.
- **Interview prompts:** How does a generic test differ from a singular test? What does a relationship test prove? Why can a model pass software tests but violate data quality? How would you use lineage to assess a schema change? What metadata is needed for freshness? How do you distinguish an expected negative test from a regression failure?
- **Independent exercises:** add a negative fixture for a null movie title; add a contract for epoch bounds; select only downstream fact nodes and explain the closure; introduce a documentation-only schema change and refresh the dictionary; design a freshness SLA using a test-only ingestion timestamp without mislabeling MovieLens event time.
- **Evidence-based resume line:** “Built a tested dbt dimensional model over 100,836 MovieLens ratings, reconciling fact measures to source data and representing 22,084 movie/genre assignments without altering fact grain.” This describes measured local experiment scope, not production scale.
