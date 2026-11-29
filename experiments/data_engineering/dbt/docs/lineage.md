# Verified dbt lineage

Generated from dbt's `target/manifest.json` and `target/run_results.json` by `generate_artifact_docs.py`.
The manifest records declared `source()`/`ref()` dependencies; run results verify model execution order.

```mermaid
flowchart LR
    n0["bridge_movie_genres\n(view)"]
    n1["dim_date\n(view)"]
    n2["dim_genres\n(view)"]
    n3["dim_movies\n(view)"]
    n4["dim_users\n(view)"]
    n5["fct_ratings\n(view)"]
    n6["int_movie_genre_tokens\n(view)"]
    n7["int_movie_ratings\n(view)"]
    n8["stg_movies\n(view)"]
    n9["stg_ratings\n(view)"]
    n10["source: movielens.source_movies"]
    n11["source: movielens.source_ratings"]
    n6 --> n0
    n9 --> n1
    n6 --> n2
    n8 --> n3
    n9 --> n4
    n7 --> n5
    n8 --> n6
    n8 --> n7
    n9 --> n7
    n10 --> n8
    n11 --> n9
```

## Verified model execution order

`dbt run` model results appear in this dependency-respecting order:

stg_movies → int_movie_genre_tokens → bridge_movie_genres → stg_ratings → dim_date → dim_genres → dim_movies → dim_users → int_movie_ratings → fct_ratings

## Data-test dependencies

Each listed test depends on the manifest parents shown. Generic and singular tests are included.

| Test | Definition | Depends on |
|---|---|---|
| `assert_bridge_covers_every_movie` | `tests/assert_bridge_covers_every_movie.sql` | bridge_movie_genres, dim_movies |
| `assert_bridge_matches_genre_tokens` | `tests/assert_bridge_matches_genre_tokens.sql` | bridge_movie_genres, int_movie_genre_tokens |
| `assert_bridge_movie_genres_unique` | `tests/assert_bridge_movie_genres_unique.sql` | bridge_movie_genres |
| `assert_dim_date_covers_utc_range` | `tests/assert_dim_date_covers_utc_range.sql` | dim_date, stg_ratings |
| `assert_dim_genres_matches_tokens` | `tests/assert_dim_genres_matches_tokens.sql` | dim_genres, int_movie_genre_tokens |
| `assert_dim_movies_matches_staging` | `tests/assert_dim_movies_matches_staging.sql` | dim_movies, stg_movies |
| `assert_dim_users_match_rating_users` | `tests/assert_dim_users_match_rating_users.sql` | dim_users, stg_ratings |
| `assert_fact_aggregate_reconciliation` | `tests/assert_fact_aggregate_reconciliation.sql` | fct_ratings, stg_ratings |
| `assert_fact_expected_count` | `tests/assert_fact_expected_count.sql` | fct_ratings |
| `assert_fact_rating_grain` | `tests/assert_fact_rating_grain.sql` | fct_ratings |
| `assert_fact_source_reconciliation` | `tests/assert_fact_source_reconciliation.sql` | fct_ratings, stg_ratings |
| `assert_intermediate_rating_grain` | `tests/assert_intermediate_rating_grain.sql` | int_movie_ratings |
| `assert_source_identifiers_positive` | `tests/assert_source_identifiers_positive.sql` | source_movies, source_ratings |
| `assert_source_rating_contract` | `tests/assert_source_rating_contract.sql` | source_ratings |
| `assert_source_rating_pair_unique` | `tests/assert_source_rating_pair_unique.sql` | source_ratings |
| `assert_staging_preserves_source_values` | `tests/assert_staging_preserves_source_values.sql` | source_movies, source_ratings, stg_movies, stg_ratings |
| `assert_staging_reconciles_to_sources` | `tests/assert_staging_reconciles_to_sources.sql` | source_movies, source_ratings, stg_movies, stg_ratings |
| `assert_unclassified_genre_member` | `tests/assert_unclassified_genre_member.sql` | dim_genres |
| `assert_unrated_movies_preserved` | `tests/assert_unrated_movies_preserved.sql` | source_movies, source_ratings, stg_movies, stg_ratings |
| `assert_valid_rating_range` | `tests/assert_valid_rating_range.sql` | stg_ratings |
| `not_null_bridge_movie_genres_genre_name` | `models/bridges/bridge.yml` | bridge_movie_genres |
| `not_null_bridge_movie_genres_movie_id` | `models/bridges/bridge.yml` | bridge_movie_genres |
| `not_null_dim_date_calendar_date` | `models/dimensions/dimensions.yml` | dim_date |
| `not_null_dim_date_calendar_quarter` | `models/dimensions/dimensions.yml` | dim_date |
| `not_null_dim_date_calendar_year` | `models/dimensions/dimensions.yml` | dim_date |
| `not_null_dim_date_date_key` | `models/dimensions/dimensions.yml` | dim_date |
| `not_null_dim_date_day_name` | `models/dimensions/dimensions.yml` | dim_date |
| `not_null_dim_date_day_of_month` | `models/dimensions/dimensions.yml` | dim_date |
| `not_null_dim_date_is_weekend` | `models/dimensions/dimensions.yml` | dim_date |
| `not_null_dim_date_iso_day_of_week` | `models/dimensions/dimensions.yml` | dim_date |
| `not_null_dim_date_iso_week_number` | `models/dimensions/dimensions.yml` | dim_date |
| `not_null_dim_date_month_name` | `models/dimensions/dimensions.yml` | dim_date |
| `not_null_dim_date_month_number` | `models/dimensions/dimensions.yml` | dim_date |
| `not_null_dim_genres_genre_name` | `models/dimensions/dimensions.yml` | dim_genres |
| `not_null_dim_genres_is_unclassified` | `models/dimensions/dimensions.yml` | dim_genres |
| `not_null_dim_movies_movie_id` | `models/dimensions/dimensions.yml` | dim_movies |
| `not_null_dim_movies_title` | `models/dimensions/dimensions.yml` | dim_movies |
| `not_null_dim_users_user_id` | `models/dimensions/dimensions.yml` | dim_users |
| `not_null_fct_ratings_date_key` | `models/facts/facts.yml` | fct_ratings |
| `not_null_fct_ratings_movie_id` | `models/facts/facts.yml` | fct_ratings |
| `not_null_fct_ratings_rating` | `models/facts/facts.yml` | fct_ratings |
| `not_null_fct_ratings_rating_timestamp_epoch` | `models/facts/facts.yml` | fct_ratings |
| `not_null_fct_ratings_rating_timestamp_utc` | `models/facts/facts.yml` | fct_ratings |
| `not_null_fct_ratings_user_id` | `models/facts/facts.yml` | fct_ratings |
| `not_null_int_movie_genre_tokens_genre_name` | `models/intermediate/intermediate.yml` | int_movie_genre_tokens |
| `not_null_int_movie_genre_tokens_movie_id` | `models/intermediate/intermediate.yml` | int_movie_genre_tokens |
| `not_null_int_movie_ratings_movie_id` | `models/intermediate/intermediate.yml` | int_movie_ratings |
| `not_null_int_movie_ratings_rating` | `models/intermediate/intermediate.yml` | int_movie_ratings |
| `not_null_int_movie_ratings_rating_timestamp_epoch` | `models/intermediate/intermediate.yml` | int_movie_ratings |
| `not_null_int_movie_ratings_rating_timestamp_utc` | `models/intermediate/intermediate.yml` | int_movie_ratings |
| `not_null_int_movie_ratings_user_id` | `models/intermediate/intermediate.yml` | int_movie_ratings |
| `not_null_stg_movies_movie_id` | `models/staging/staging.yml` | stg_movies |
| `not_null_stg_movies_title` | `models/staging/staging.yml` | stg_movies |
| `not_null_stg_ratings_movie_id` | `models/staging/staging.yml` | stg_ratings |
| `not_null_stg_ratings_rating` | `models/staging/staging.yml` | stg_ratings |
| `not_null_stg_ratings_rating_timestamp_epoch` | `models/staging/staging.yml` | stg_ratings |
| `not_null_stg_ratings_rating_timestamp_utc` | `models/staging/staging.yml` | stg_ratings |
| `not_null_stg_ratings_user_id` | `models/staging/staging.yml` | stg_ratings |
| `relationships_bridge_movie_genres_genre_name__genre_name__ref_dim_genres_` | `models/bridges/bridge.yml` | bridge_movie_genres, dim_genres |
| `relationships_bridge_movie_genres_movie_id__movie_id__ref_dim_movies_` | `models/bridges/bridge.yml` | bridge_movie_genres, dim_movies |
| `relationships_fct_ratings_date_key__date_key__ref_dim_date_` | `models/facts/facts.yml` | dim_date, fct_ratings |
| `relationships_fct_ratings_movie_id__movie_id__ref_dim_movies_` | `models/facts/facts.yml` | dim_movies, fct_ratings |
| `relationships_fct_ratings_user_id__user_id__ref_dim_users_` | `models/facts/facts.yml` | dim_users, fct_ratings |
| `relationships_int_movie_genre_tokens_movie_id__movie_id__ref_stg_movies_` | `models/intermediate/intermediate.yml` | int_movie_genre_tokens, stg_movies |
| `relationships_int_movie_ratings_movie_id__movie_id__ref_stg_movies_` | `models/intermediate/intermediate.yml` | int_movie_ratings, stg_movies |
| `relationships_stg_ratings_movie_id__movie_id__ref_stg_movies_` | `models/staging/staging.yml` | stg_movies, stg_ratings |
| `source_not_null_movielens_source_movies_movieId` | `models/sources.yml` | source_movies |
| `source_not_null_movielens_source_movies_title` | `models/sources.yml` | source_movies |
| `source_not_null_movielens_source_ratings_movieId` | `models/sources.yml` | source_ratings |
| `source_not_null_movielens_source_ratings_rating` | `models/sources.yml` | source_ratings |
| `source_not_null_movielens_source_ratings_timestamp` | `models/sources.yml` | source_ratings |
| `source_not_null_movielens_source_ratings_userId` | `models/sources.yml` | source_ratings |
| `source_relationships_movielens_source_ratings_movieId__movieId__source_movielens_source_movies_` | `models/sources.yml` | source_movies, source_ratings |
| `source_unique_movielens_source_movies_movieId` | `models/sources.yml` | source_movies |
| `unique_dim_date_calendar_date` | `models/dimensions/dimensions.yml` | dim_date |
| `unique_dim_date_date_key` | `models/dimensions/dimensions.yml` | dim_date |
| `unique_dim_genres_genre_name` | `models/dimensions/dimensions.yml` | dim_genres |
| `unique_dim_movies_movie_id` | `models/dimensions/dimensions.yml` | dim_movies |
| `unique_dim_users_user_id` | `models/dimensions/dimensions.yml` | dim_users |
| `unique_stg_movies_movie_id` | `models/staging/staging.yml` | stg_movies |

## Impact-analysis notes

Use the `source()` and `ref()` edges in the diagram to identify descendants before changing a source or model. Data tests are separate DAG nodes and appear in the test dependency table. Manifest and run-results JSON are generated, ignored artifacts; rerun dbt and this generator to refresh this checked-in view.
