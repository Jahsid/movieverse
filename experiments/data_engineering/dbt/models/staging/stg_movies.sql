select
    cast(movieId as integer) as movie_id,
    cast(title as varchar) as title,
    cast(genres as varchar) as genres,
    try_cast(nullif(regexp_extract(title, '\((\d{4})\)$', 1), '') as integer) as release_year
from {{ source('movielens', 'source_movies') }}
