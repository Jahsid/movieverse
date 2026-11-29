select
    cast(userId as integer) as user_id,
    cast(movieId as integer) as movie_id,
    cast(rating as double) as rating,
    cast("timestamp" as bigint) as rating_timestamp_epoch,
    timezone('UTC', to_timestamp(cast("timestamp" as bigint))) as rating_timestamp_utc
from {{ source('movielens', 'source_ratings') }}
