with source_counts as (
    select
        (select count(*) from {{ source('movielens', 'source_movies') }}) as movies,
        (select count(*) from {{ source('movielens', 'source_ratings') }}) as ratings
),
staging_counts as (
    select
        (select count(*) from {{ ref('stg_movies') }}) as movies,
        (select count(*) from {{ ref('stg_ratings') }}) as ratings
)
select *
from source_counts s
cross join staging_counts t
where s.movies <> t.movies or s.ratings <> t.ratings
