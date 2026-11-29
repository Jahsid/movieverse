select s.movieId
from {{ source('movielens', 'source_movies') }} s
left join {{ ref('stg_movies') }} t on t.movie_id = s.movieId
where t.movie_id is null
   or t.title is distinct from s.title
   or t.genres is distinct from s.genres

union all

select s.movieId
from {{ source('movielens', 'source_movies') }} s
join {{ ref('stg_movies') }} t on t.movie_id = s.movieId
where t.release_year is distinct from
      try_cast(nullif(regexp_extract(s.title, '\((\d{4})\)$', 1), '') as integer)

union all

select s.movieId
from {{ source('movielens', 'source_ratings') }} s
left join {{ ref('stg_ratings') }} t
  on t.user_id = s.userId and t.movie_id = s.movieId
where t.user_id is null
   or t.rating is distinct from s.rating
   or t.rating_timestamp_epoch is distinct from s."timestamp"
   or t.rating_timestamp_utc is distinct from timezone('UTC', to_timestamp(s."timestamp"))
