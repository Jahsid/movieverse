with dimension_only as (
    select movie_id, title, genres, release_year from {{ ref('dim_movies') }}
    except all
    select movie_id, title, genres, release_year from {{ ref('stg_movies') }}
),
staging_only as (
    select movie_id, title, genres, release_year from {{ ref('stg_movies') }}
    except all
    select movie_id, title, genres, release_year from {{ ref('dim_movies') }}
)
select * from dimension_only
union all
select * from staging_only
