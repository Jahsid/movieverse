-- name: dim_movies
SELECT movie_id, title, genres, release_year
FROM public.movies;

-- name: dim_users
SELECT user_id FROM public.users;

-- name: dim_date fct_ratings
WITH bounds AS (
    SELECT min(rating_timestamp_utc)::date AS lo, max(rating_timestamp_utc)::date AS hi
    FROM fct_ratings
), days AS (
    SELECT lo + n AS calendar_date
    FROM bounds CROSS JOIN LATERAL generate_series(0, hi - lo) AS offsets(n)
)
SELECT to_char(calendar_date, 'YYYYMMDD')::integer AS date_key, calendar_date,
       extract(year FROM calendar_date)::integer AS calendar_year,
       extract(quarter FROM calendar_date)::integer AS calendar_quarter,
       extract(month FROM calendar_date)::integer AS month_number,
       to_char(calendar_date, 'FMMonth') AS month_name,
       to_char(calendar_date, 'YYYY-MM') AS year_month,
       to_char(calendar_date, 'YYYYMM')::integer AS year_month_sort,
       extract(day FROM calendar_date)::integer AS day_of_month,
       to_char(calendar_date, 'FMDay') AS day_name,
       extract(isodow FROM calendar_date)::integer AS day_of_week,
       extract(week FROM calendar_date)::integer AS iso_week_number,
       extract(isodow FROM calendar_date) IN (6, 7) AS is_weekend
FROM days
ORDER BY calendar_date;

-- name: dim_genres bridge_movie_genres
SELECT DISTINCT genre_name, genre_name = '(no genres listed)' AS is_unclassified
FROM bridge_movie_genres;
