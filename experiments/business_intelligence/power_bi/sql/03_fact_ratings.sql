-- Execute only after the snapshot owner confirms epoch seconds and bounds.
-- name: fct_ratings
SELECT user_id, movie_id, rating, "timestamp", rating_timestamp_utc,
       to_char(rating_timestamp_utc, 'YYYYMMDD')::integer AS date_key
FROM (
    SELECT user_id, movie_id, rating, "timestamp",
           to_timestamp("timestamp"::double precision) AT TIME ZONE 'UTC' AS rating_timestamp_utc
    FROM public.ratings
) AS observed;
