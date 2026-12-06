"""Spark SQL versions of the MovieLens analytical workloads."""

from analytics_reference import MIN_RATINGS, TOP, TOP_GENRE, UNCLASSIFIED

MOVIE_STATS = """
    SELECT movieId, count(*) AS n, avg(rating) AS mean
    FROM mv_ratings GROUP BY movieId
"""
GENRES = f"""
    WITH tokens AS (
        SELECT movieId, array_distinct(filter(transform(split(coalesce(genres, ''), '[|]'),
              token -> trim(token)), token -> token <> '')) AS items, genres
        FROM mv_movies
    )
    SELECT movieId, explode(CASE WHEN size(items) = 0 OR lower(trim(genres)) = '{UNCLASSIFIED}'
                                THEN array('{UNCLASSIFIED}') ELSE items END) AS genre
    FROM tokens
"""
QUERIES = {
    "overview": """
        SELECT m.movies, r.rated, m.movies - r.rated, r.n, r.users, r.total, r.mean, r.first, r.last
        FROM (SELECT count(*) AS movies FROM mv_movies) m
        CROSS JOIN (
            SELECT count(DISTINCT movieId) AS rated, count(*) AS n, count(DISTINCT userId) AS users,
                   sum(rating) AS total, avg(rating) AS mean, min(timestamp) AS first, max(timestamp) AS last
            FROM mv_ratings
        ) r
    """,
    "rating_distribution": "SELECT rating, count(*) FROM mv_ratings GROUP BY rating ORDER BY rating",
    "most_rated_movies": f"""
        WITH score AS ({MOVIE_STATS})
        SELECT m.movieId, m.title, s.n, s.mean FROM mv_movies m JOIN score s USING (movieId)
        ORDER BY s.n DESC, m.movieId LIMIT {TOP}
    """,
    "highest_rated_movies": f"""
        SELECT m.movieId, m.title, count(*) AS n, avg(r.rating) AS mean
        FROM mv_movies m JOIN mv_ratings r USING (movieId)
        GROUP BY m.movieId, m.title HAVING count(*) >= {MIN_RATINGS}
        ORDER BY mean DESC, n DESC, movieId LIMIT {TOP}
    """,
    "unrated_movies": """
        SELECT movieId, title FROM mv_movies m
        WHERE NOT EXISTS (SELECT 1 FROM mv_ratings r WHERE r.movieId = m.movieId)
        ORDER BY movieId
    """,
    "most_active_users": f"""
        SELECT userId, count(*) AS n, avg(rating), min(rating), max(rating)
        FROM mv_ratings GROUP BY userId ORDER BY n DESC, userId LIMIT {TOP}
    """,
    "average_rating_by_user": "SELECT userId, count(*), avg(rating) FROM mv_ratings GROUP BY userId ORDER BY userId",
    "positive_ratings": """
        WITH counts AS (
            SELECT sum(CASE WHEN rating >= 4 THEN 1 ELSE 0 END) AS positive, count(*) AS n FROM mv_ratings
        )
        SELECT positive, n, 100D * positive / n FROM counts
    """,
    "genre_movies": "SELECT genre, count(DISTINCT movieId) FROM mv_sql_genres GROUP BY genre ORDER BY genre",
    "genre_ratings": """
        SELECT g.genre, count(r.rating), avg(r.rating)
        FROM mv_sql_genres g LEFT JOIN mv_ratings r USING (movieId) GROUP BY g.genre ORDER BY g.genre
    """,
    "top_movies_by_genre": f"""
        WITH score AS ({MOVIE_STATS}), ranked AS (
            SELECT genre, m.movieId, m.title, s.n, s.mean,
                   row_number() OVER (PARTITION BY genre ORDER BY s.mean DESC, s.n DESC, m.movieId) AS position
            FROM mv_sql_genres g JOIN mv_movies m USING (movieId) JOIN score s USING (movieId)
            WHERE s.n >= {MIN_RATINGS}
        )
        SELECT genre, position, movieId, title, n, mean
        FROM ranked WHERE position <= {TOP_GENRE} ORDER BY genre, position
    """,
    "popularity": f"""
        WITH score AS ({MOVIE_STATS}), popularity AS (
            SELECT movieId, coalesce(n, 0) AS n, mean FROM mv_movies LEFT JOIN score USING (movieId)
        )
        SELECT count(*), sum(n), count_if(n = 0 AND mean IS NULL) FROM popularity
    """,
}
for name, pattern in (("by_year", "yyyy"), ("by_month", "yyyy-MM")):
    QUERIES[name] = f"""
        SELECT date_format(timestamp_seconds(timestamp), '{pattern}') AS period, count(*), avg(rating)
        FROM mv_ratings GROUP BY period ORDER BY period
    """
