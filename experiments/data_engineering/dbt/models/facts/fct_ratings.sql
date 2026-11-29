select
    r.user_id,
    r.movie_id,
    cast(strftime(cast(r.rating_timestamp_utc as date), '%Y%m%d') as integer) as date_key,
    r.rating,
    r.rating_timestamp_epoch,
    r.rating_timestamp_utc
from {{ ref('int_movie_ratings') }} r
