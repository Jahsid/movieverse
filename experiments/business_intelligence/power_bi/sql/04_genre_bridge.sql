-- name: bridge_movie_genres dim_movies
SELECT DISTINCT m.movie_id,
       CASE WHEN token IS NULL OR lower(token) = '(no genres listed)'
            THEN '(no genres listed)' ELSE token END AS genre_name
FROM dim_movies m
LEFT JOIN LATERAL (
    SELECT btrim(part) AS token
    FROM unnest(string_to_array(m.genres, '|')) AS parts(part)
    WHERE btrim(part) <> ''
) AS parsed ON true;
