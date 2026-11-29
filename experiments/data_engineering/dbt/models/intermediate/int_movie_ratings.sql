select
    r.user_id,
    r.movie_id,
    r.rating,
    r.rating_timestamp_epoch,
    r.rating_timestamp_utc,
    m.title as movie_title,
    m.genres as source_genres,
    m.release_year
from {{ ref('stg_ratings') }} r
inner join {{ ref('stg_movies') }} m
    on r.movie_id = m.movie_id
