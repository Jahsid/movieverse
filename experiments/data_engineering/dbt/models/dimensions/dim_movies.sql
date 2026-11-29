select
    movie_id,
    title,
    genres,
    release_year
from {{ ref('stg_movies') }}
