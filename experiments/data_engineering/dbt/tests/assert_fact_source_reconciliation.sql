with source_ratings as (
    select user_id, movie_id, rating, rating_timestamp_epoch, rating_timestamp_utc
    from {{ ref('stg_ratings') }}
),
source_not_in_fact as (
    select s.user_id, s.movie_id
    from source_ratings s
    left join {{ ref('fct_ratings') }} f
      on f.user_id = s.user_id and f.movie_id = s.movie_id
    where f.user_id is null
       or f.rating is distinct from s.rating
       or f.rating_timestamp_epoch is distinct from s.rating_timestamp_epoch
       or f.rating_timestamp_utc is distinct from s.rating_timestamp_utc
),
fact_not_in_source as (
    select f.user_id, f.movie_id
    from {{ ref('fct_ratings') }} f
    left join source_ratings s
      on s.user_id = f.user_id and s.movie_id = f.movie_id
    where s.user_id is null
),
wrong_fact_date_key as (
    select f.user_id, f.movie_id
    from {{ ref('fct_ratings') }} f
    where f.date_key <> cast(strftime(cast(f.rating_timestamp_utc as date), '%Y%m%d') as integer)
)
select * from source_not_in_fact
union all
select * from fact_not_in_source
union all
select * from wrong_fact_date_key
