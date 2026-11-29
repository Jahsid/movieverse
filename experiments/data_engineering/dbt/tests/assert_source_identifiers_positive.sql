select 'movie' as source_type, cast(movieId as varchar) as record_id
from {{ source('movielens', 'source_movies') }}
where movieId <= 0

union all

select 'user' as source_type, cast(userId as varchar) as record_id
from {{ source('movielens', 'source_ratings') }}
where userId <= 0

union all

select 'rating_movie' as source_type, cast(movieId as varchar) as record_id
from {{ source('movielens', 'source_ratings') }}
where movieId <= 0
