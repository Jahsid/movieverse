with source_unrated as (
    select m.movieId as movie_id
    from {{ source('movielens', 'source_movies') }} m
    where not exists (
        select 1
        from {{ source('movielens', 'source_ratings') }} r
        where r.movieId = m.movieId
    )
),
staging_unrated as (
    select m.movie_id
    from {{ ref('stg_movies') }} m
    where not exists (
        select 1
        from {{ ref('stg_ratings') }} r
        where r.movie_id = m.movie_id
    )
),
source_only as (
    select movie_id from source_unrated
    except
    select movie_id from staging_unrated
),
staging_only as (
    select movie_id from staging_unrated
    except
    select movie_id from source_unrated
)
select movie_id from source_only
union all
select movie_id from staging_only
