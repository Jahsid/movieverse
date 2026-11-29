# dbt MovieLens data dictionary

Generated from the dbt v2 manifest and a read-only `DESCRIBE` of the local DuckDB relations by `generate_artifact_docs.py`.
DuckDB reports physical view-column nullability; dbt `not_null` tests document the stronger tested data contract.
All listed model materializations are views. This dictionary describes the local experiment, not a serving database.

## `source_movies` (source table)

**Purpose / grain:** One source row per movie, including unrated movies.

**Known limitations:** Contains only MovieLens CSV attributes; no release metadata enrichment is applied.

**Upstream:** —<br>
**Downstream:** stg_movies

| Column | DuckDB type | Physical nullable | dbt tests / relationships | Description / rules |
|---|---|---|---|---|
| `movieId` | `INTEGER` | `YES` | not_null, relationships, unique | Positive INTEGER MovieLens movie identifier. |
| `title` | `VARCHAR` | `YES` | not_null | Non-null original movie title; text is preserved verbatim. |
| `genres` | `VARCHAR` | `YES` | — | Original pipe-delimited genres. As in the Stage 2A CSV contract, an empty CSV field is read as NULL; non-empty text is preserved. |

**Model/source tests:** assert_source_identifiers_positive, assert_staging_preserves_source_values, assert_staging_reconciles_to_sources, assert_unrated_movies_preserved, not_null, not_null, relationships, unique

## `source_ratings` (source table)

**Purpose / grain:** One source row per unique user and movie rating.

**Known limitations:** Contains rating-event timestamps, not source ingestion/update timestamps or user demographics.

**Upstream:** —<br>
**Downstream:** stg_ratings

| Column | DuckDB type | Physical nullable | dbt tests / relationships | Description / rules |
|---|---|---|---|---|
| `userId` | `INTEGER` | `YES` | not_null | Positive INTEGER MovieLens user identifier. |
| `movieId` | `INTEGER` | `YES` | not_null, relationships | Positive INTEGER movie identifier referencing source_movies. |
| `rating` | `DOUBLE` | `YES` | not_null | DOUBLE half-star rating from 0.5 through 5.0. |
| `timestamp` | `BIGINT` | `YES` | not_null | BIGINT Unix epoch timestamp in seconds, preserved exactly. |

**Model/source tests:** assert_source_identifiers_positive, assert_source_rating_contract, assert_source_rating_pair_unique, assert_staging_preserves_source_values, assert_staging_reconciles_to_sources, assert_unrated_movies_preserved, not_null, not_null, not_null, not_null, relationships

## `bridge_movie_genres` (view)

**Purpose / grain:** Movie-to-genre many-to-many bridge. The key is the natural pair (movie_id, genre_name); no rating measures are stored here.

**Known limitations:** Multi-genre assignments are many-to-many and produce overlapping totals when joined to facts.

**Upstream:** int_movie_genre_tokens<br>
**Downstream:** —

| Column | DuckDB type | Physical nullable | dbt tests / relationships | Description / rules |
|---|---|---|---|---|
| `movie_id` | `INTEGER` | `YES` | not_null, relationships | INTEGER natural movie key, non-null; references dim_movies.movie_id. |
| `genre_name` | `VARCHAR` | `YES` | not_null, relationships | VARCHAR natural genre label, non-null; references dim_genres.genre_name. |

**Model/source tests:** assert_bridge_covers_every_movie, assert_bridge_matches_genre_tokens, assert_bridge_movie_genres_unique, not_null, not_null, relationships, relationships

## `dim_date` (view)

**Purpose / grain:** One row per calendar date from the minimum through maximum observed UTC rating date, inclusive. date_key is the deterministic YYYYMMDD integer.

**Known limitations:** Calendar coverage is bounded to the inclusive minimum and maximum observed UTC rating dates.

**Upstream:** stg_ratings<br>
**Downstream:** —

| Column | DuckDB type | Physical nullable | dbt tests / relationships | Description / rules |
|---|---|---|---|---|
| `date_key` | `INTEGER` | `YES` | not_null, relationships, unique | INTEGER deterministic calendar key formatted YYYYMMDD; non-null and unique. |
| `calendar_date` | `DATE` | `YES` | not_null, unique | DATE calendar day represented in UTC. |
| `calendar_year` | `INTEGER` | `YES` | not_null | INTEGER Gregorian calendar year. |
| `calendar_quarter` | `INTEGER` | `YES` | not_null | INTEGER calendar quarter from 1 through 4. |
| `month_number` | `INTEGER` | `YES` | not_null | INTEGER calendar month from 1 through 12. |
| `month_name` | `VARCHAR` | `YES` | not_null | VARCHAR English month name. |
| `day_of_month` | `INTEGER` | `YES` | not_null | INTEGER day number within the calendar month. |
| `iso_day_of_week` | `INTEGER` | `YES` | not_null | INTEGER ISO weekday number, Monday 1 through Sunday 7. |
| `day_name` | `VARCHAR` | `YES` | not_null | VARCHAR English weekday name. |
| `iso_week_number` | `INTEGER` | `YES` | not_null | INTEGER ISO week number. |
| `is_weekend` | `BOOLEAN` | `YES` | not_null | BOOLEAN true for Saturday or Sunday. |

**Model/source tests:** assert_dim_date_covers_utc_range, not_null, not_null, not_null, not_null, not_null, not_null, not_null, not_null, not_null, not_null, not_null, relationships, unique, unique

## `dim_genres` (view)

**Purpose / grain:** Distinct genre labels parsed from MovieLens movie records. The `(no genres listed)` sentinel is retained as one unclassified category.

**Known limitations:** The dimension is limited to labels present in MovieLens plus the explicit unclassified member.

**Upstream:** int_movie_genre_tokens<br>
**Downstream:** —

| Column | DuckDB type | Physical nullable | dbt tests / relationships | Description / rules |
|---|---|---|---|---|
| `genre_name` | `VARCHAR` | `YES` | not_null, relationships, unique | VARCHAR natural genre label used by the movie genre bridge. |
| `is_unclassified` | `BOOLEAN` | `YES` | not_null | BOOLEAN true only for the MovieLens no-genre sentinel. |

**Model/source tests:** assert_dim_genres_matches_tokens, assert_unclassified_genre_member, not_null, not_null, relationships, unique

## `dim_movies` (view)

**Purpose / grain:** One row per MovieLens movie, including movies with no ratings. movie_id is the natural source key; title, pipe-delimited genres, and nullable release_year are sourced from staging.

**Known limitations:** Only source movie attributes are represented; release year can be NULL and genre text remains denormalized.

**Upstream:** stg_movies<br>
**Downstream:** —

| Column | DuckDB type | Physical nullable | dbt tests / relationships | Description / rules |
|---|---|---|---|---|
| `movie_id` | `INTEGER` | `YES` | not_null, relationships, relationships, unique | INTEGER natural MovieLens movie identifier; non-null and unique. |
| `title` | `VARCHAR` | `YES` | not_null | VARCHAR original movie title; non-null by the source contract. |
| `genres` | `VARCHAR` | `YES` | — | Nullable VARCHAR raw pipe-delimited genre text; normalized assignments are in bridge_movie_genres. |
| `release_year` | `INTEGER` | `YES` | — | Nullable INTEGER year parsed from a trailing parenthesized title year. |

**Model/source tests:** assert_bridge_covers_every_movie, assert_dim_movies_matches_staging, not_null, not_null, relationships, relationships, unique

## `dim_users` (view)

**Purpose / grain:** One row per distinct observed MovieLens user identifier. MovieLens provides no user attributes in these files, so this dimension contains only its key.

**Known limitations:** Only observed user identifiers exist; no user attributes or demographics are available.

**Upstream:** stg_ratings<br>
**Downstream:** —

| Column | DuckDB type | Physical nullable | dbt tests / relationships | Description / rules |
|---|---|---|---|---|
| `user_id` | `INTEGER` | `YES` | not_null, relationships, unique | INTEGER natural MovieLens user identifier observed in ratings; non-null and unique. |

**Model/source tests:** assert_dim_users_match_rating_users, not_null, relationships, unique

## `fct_ratings` (view)

**Purpose / grain:** Transaction fact at one row per natural user_id/movie_id pair. It contains the observed rating, original epoch seconds, UTC timestamp, and date dimension key. The model intentionally does not join through the multi-row movie genre bridge.

**Known limitations:** One current source row per user/movie pair; no historical rating versions are available.

**Upstream:** int_movie_ratings<br>
**Downstream:** —

| Column | DuckDB type | Physical nullable | dbt tests / relationships | Description / rules |
|---|---|---|---|---|
| `user_id` | `INTEGER` | `YES` | not_null, relationships | INTEGER natural user key; non-null, joins to dim_users.user_id. |
| `movie_id` | `INTEGER` | `YES` | not_null, relationships | INTEGER natural movie key; non-null, joins to dim_movies.movie_id. |
| `date_key` | `INTEGER` | `YES` | not_null, relationships | INTEGER deterministic UTC date key; non-null, joins to dim_date.date_key. |
| `rating` | `DOUBLE` | `YES` | not_null | DOUBLE source rating measure, preserved exactly. |
| `rating_timestamp_epoch` | `BIGINT` | `YES` | not_null | BIGINT original source epoch in seconds. |
| `rating_timestamp_utc` | `TIMESTAMP` | `YES` | not_null | TIMESTAMP UTC-normalized rating timestamp; timezone-naive UTC wall time. |

**Model/source tests:** assert_fact_aggregate_reconciliation, assert_fact_expected_count, assert_fact_rating_grain, assert_fact_source_reconciliation, not_null, not_null, not_null, not_null, not_null, not_null, relationships, relationships, relationships

## `int_movie_genre_tokens` (view)

**Purpose / grain:** One row per distinct movie and parsed genre. The MovieLens no-genre sentinel and blank/null genre fields map to the explicit unclassified member `(no genres listed)`.

**Known limitations:** Genre labels are source categories; the unclassified sentinel is not a real genre.

**Upstream:** stg_movies<br>
**Downstream:** bridge_movie_genres, dim_genres

| Column | DuckDB type | Physical nullable | dbt tests / relationships | Description / rules |
|---|---|---|---|---|
| `movie_id` | `INTEGER` | `YES` | not_null, relationships | INTEGER natural MovieLens movie key; one row per distinct movie/genre assignment. |
| `genre_name` | `VARCHAR` | `YES` | not_null | VARCHAR trimmed genre token or explicit unclassified sentinel. |

**Model/source tests:** assert_bridge_matches_genre_tokens, assert_dim_genres_matches_tokens, not_null, not_null, relationships

## `int_movie_ratings` (view)

**Purpose / grain:** One row per valid source rating after an inner join to the unique staged movie key. The source relationship test and movie key uniqueness ensure this join preserves rating grain without multiplication.

**Known limitations:** The join provides source movie attributes only and does not infer user or movie behavior.

**Upstream:** stg_movies, stg_ratings<br>
**Downstream:** fct_ratings

| Column | DuckDB type | Physical nullable | dbt tests / relationships | Description / rules |
|---|---|---|---|---|
| `user_id` | `INTEGER` | `YES` | not_null | INTEGER natural MovieLens user key; non-null by source contract. |
| `movie_id` | `INTEGER` | `YES` | not_null, relationships | INTEGER natural MovieLens movie key; non-null and references stg_movies.movie_id. |
| `rating` | `DOUBLE` | `YES` | not_null | DOUBLE source half-star rating, preserved without aggregation. |
| `rating_timestamp_epoch` | `BIGINT` | `YES` | not_null | BIGINT original Unix epoch seconds, preserved exactly. |
| `rating_timestamp_utc` | `TIMESTAMP` | `YES` | not_null | TIMESTAMP, UTC-normalized from epoch seconds; timezone-naive UTC wall time. |
| `movie_title` | `VARCHAR` | `YES` | — | VARCHAR source title joined from the unique movie key. |
| `source_genres` | `VARCHAR` | `YES` | — | Nullable VARCHAR pipe-delimited source genre text; retained for lineage. |
| `release_year` | `INTEGER` | `YES` | — | Nullable INTEGER year extracted by stg_movies from the title suffix. |

**Model/source tests:** assert_intermediate_rating_grain, not_null, not_null, not_null, not_null, not_null, relationships

## `stg_movies` (view)

**Purpose / grain:** One view row per validated source movie. IDs and source text are preserved; release_year is extracted only from a trailing four-digit parenthesized year. An unparseable or absent year becomes NULL. An empty genres string from the CSV is normalized to NULL by the Stage 2A parser, and a source NULL remains NULL.

**Known limitations:** Release year is nullable and inferred only from a trailing four-digit title suffix.

**Upstream:** source_movies<br>
**Downstream:** dim_movies, int_movie_genre_tokens, int_movie_ratings

| Column | DuckDB type | Physical nullable | dbt tests / relationships | Description / rules |
|---|---|---|---|---|
| `movie_id` | `INTEGER` | `YES` | not_null, relationships, relationships, relationships, unique | INTEGER positive natural source movie key; non-null and unique. |
| `title` | `VARCHAR` | `YES` | not_null | VARCHAR original source title, unchanged and non-null. |
| `genres` | `VARCHAR` | `YES` | — | Nullable VARCHAR original source genres text; blank CSV fields follow Stage 2A and become NULL. |
| `release_year` | `INTEGER` | `YES` | — | Nullable INTEGER year extracted from a trailing (YYYY) title suffix. |

**Model/source tests:** assert_dim_movies_matches_staging, assert_staging_preserves_source_values, assert_staging_reconciles_to_sources, assert_unrated_movies_preserved, not_null, not_null, relationships, relationships, relationships, unique

## `stg_ratings` (view)

**Purpose / grain:** One view row per validated source rating. The epoch seconds are preserved; rating_timestamp_utc is a timezone-naive DuckDB TIMESTAMP whose wall-clock value is explicitly normalized to UTC.

**Known limitations:** UTC timestamps derive from source epoch seconds; no rating history beyond source rows is available.

**Upstream:** source_ratings<br>
**Downstream:** dim_date, dim_users, int_movie_ratings

| Column | DuckDB type | Physical nullable | dbt tests / relationships | Description / rules |
|---|---|---|---|---|
| `user_id` | `INTEGER` | `YES` | not_null | INTEGER positive natural source user key; non-null. |
| `movie_id` | `INTEGER` | `YES` | not_null, relationships | INTEGER positive natural source movie key; non-null and references stg_movies.movie_id. |
| `rating` | `DOUBLE` | `YES` | not_null | DOUBLE half-star value in the inclusive range 0.5 to 5.0; non-null. |
| `rating_timestamp_epoch` | `BIGINT` | `YES` | not_null | BIGINT original Unix epoch timestamp in whole seconds; non-null. |
| `rating_timestamp_utc` | `TIMESTAMP` | `YES` | not_null | TIMESTAMP UTC wall time converted from epoch seconds; non-null. |

**Model/source tests:** assert_dim_date_covers_utc_range, assert_dim_users_match_rating_users, assert_fact_aggregate_reconciliation, assert_fact_source_reconciliation, assert_staging_preserves_source_values, assert_staging_reconciles_to_sources, assert_unrated_movies_preserved, assert_valid_rating_range, not_null, not_null, not_null, not_null, not_null, relationships
