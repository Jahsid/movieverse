-- name: executive dim_movies dim_users fct_ratings
WITH catalog AS (
    SELECT count(*) AS catalog_movies, count(r.movie_id) AS rated_movies,
           count(*) FILTER (WHERE r.movie_id IS NULL) AS unrated_movies
    FROM dim_movies m LEFT JOIN (SELECT DISTINCT movie_id FROM fct_ratings) r USING (movie_id)
), activity AS (
    SELECT count(*) AS total_ratings, count(DISTINCT user_id) AS active_rating_users,
           avg(rating) AS average_rating,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY rating) AS median_rating,
           count(*) FILTER (WHERE date_key IS NULL) AS undated_ratings
    FROM fct_ratings
)
SELECT catalog.*, (SELECT count(*) FROM dim_users) AS source_users, activity.*,
       rated_movies::numeric / nullif(catalog_movies, 0) AS catalog_coverage
FROM catalog CROSS JOIN activity;

-- name: rating_distribution fct_ratings
SELECT rating, count(*) AS rating_count
FROM fct_ratings GROUP BY rating ORDER BY rating;

-- name: movie_scores dim_movies fct_ratings
SELECT m.movie_id, m.title, count(*) AS rating_count, avg(f.rating) AS average_rating
FROM dim_movies m JOIN fct_ratings f USING (movie_id)
GROUP BY m.movie_id, m.title;

-- name: popular_movies movie_scores
SELECT movie_scores.*, dense_rank() OVER (ORDER BY rating_count DESC) AS popularity_rank
FROM movie_scores
ORDER BY rating_count DESC, average_rating DESC, movie_id
LIMIT :top_n;

-- name: highest_rated movie_scores
SELECT movie_scores.*, dense_rank() OVER (ORDER BY average_rating DESC) AS quality_rank
FROM movie_scores
WHERE rating_count >= :min_count
ORDER BY average_rating DESC, rating_count DESC, movie_id
LIMIT :top_n;

-- name: genre_performance bridge_movie_genres fct_ratings
SELECT b.genre_name, count(DISTINCT b.movie_id) AS movie_count,
       count(f.movie_id) AS rating_count, avg(f.rating) AS average_rating
FROM bridge_movie_genres b LEFT JOIN fct_ratings f USING (movie_id)
GROUP BY b.genre_name
ORDER BY rating_count DESC, b.genre_name;

-- name: monthly_activity dim_date fct_ratings
SELECT d.year_month, count(f.movie_id) AS monthly_ratings,
       count(DISTINCT f.user_id) AS monthly_active_users
FROM dim_date d LEFT JOIN fct_ratings f USING (date_key)
GROUP BY d.year_month ORDER BY d.year_month;
