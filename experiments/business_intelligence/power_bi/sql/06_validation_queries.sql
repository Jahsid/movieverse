-- name: fact_checks fct_ratings dim_movies dim_users dim_date
WITH source_rows AS (
    SELECT user_id, movie_id, rating, "timestamp" FROM public.ratings
), fact_rows AS (
    SELECT user_id, movie_id, rating, "timestamp" FROM fct_ratings
), differences AS (
    (SELECT * FROM source_rows EXCEPT ALL SELECT * FROM fact_rows)
    UNION ALL
    (SELECT * FROM fact_rows EXCEPT ALL SELECT * FROM source_rows)
)
SELECT count(*) AS fact_rows,
       count(*) - count(DISTINCT (f.user_id, f.movie_id)) AS excess_pair_rows,
       (SELECT count(*) FROM differences) AS mismatched_rows,
       count(*) FILTER (WHERE u.user_id IS NULL) AS orphan_users,
       count(*) FILTER (WHERE m.movie_id IS NULL) AS orphan_movies,
       count(*) FILTER (WHERE f."timestamp" IS NULL) AS undated,
       count(*) FILTER (WHERE (f."timestamp" IS NULL) <> (f.date_key IS NULL)
                         OR d.calendar_date IS DISTINCT FROM f.rating_timestamp_utc::date) AS date_errors,
       sum(f.rating) AS rating_points
FROM fct_ratings f
LEFT JOIN dim_users u USING (user_id)
LEFT JOIN dim_movies m USING (movie_id)
LEFT JOIN dim_date d USING (date_key);

-- name: dimension_checks dim_movies dim_users dim_date dim_genres bridge_movie_genres
SELECT (SELECT count(*) - count(DISTINCT movie_id) FROM dim_movies) AS movie_key_errors,
       (SELECT count(*) - count(DISTINCT user_id) FROM dim_users) AS user_key_errors,
       (SELECT count(*) - count(DISTINCT date_key) FROM dim_date) AS date_key_errors,
       (SELECT count(*) - count(DISTINCT genre_name) FROM dim_genres) AS genre_key_errors,
       (SELECT coalesce(max(calendar_date) - min(calendar_date) + 1, 0)
               - count(DISTINCT calendar_date) FROM dim_date) AS missing_days,
       (SELECT count(*) - count(DISTINCT (movie_id, genre_name))
        FROM bridge_movie_genres) AS duplicate_memberships,
       (SELECT count(*) FROM dim_movies m WHERE NOT EXISTS
           (SELECT 1 FROM bridge_movie_genres b WHERE b.movie_id = m.movie_id)) AS uncovered_movies,
       (SELECT count(*) FROM dim_movies
        WHERE btrim(genres) <> '' AND btrim(genres, ' |') = '') AS delimiter_only,
       (SELECT count(*) FROM (
            SELECT movie_id FROM bridge_movie_genres GROUP BY movie_id
            HAVING bool_or(genre_name = '(no genres listed)') AND count(*) > 1
        ) mixed) AS mixed_placeholders;

-- name: overlap_checks bridge_movie_genres fct_ratings genre_performance monthly_activity
WITH memberships AS (
    SELECT movie_id, count(*) AS tags FROM bridge_movie_genres GROUP BY movie_id
)
SELECT count(*) AS interactions, coalesce(sum(tags), 0) AS expected_expansion,
       (SELECT coalesce(sum(rating_count), 0) FROM genre_performance) AS genre_observations,
       (SELECT coalesce(sum(monthly_ratings), 0) FROM monthly_activity)
           + count(*) FILTER (WHERE date_key IS NULL) AS reconciled_interactions
FROM fct_ratings LEFT JOIN memberships USING (movie_id);
