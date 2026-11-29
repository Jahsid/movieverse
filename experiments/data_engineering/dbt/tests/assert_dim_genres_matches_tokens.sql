with dimension_only as (
    select genre_name from {{ ref('dim_genres') }}
    except
    select distinct genre_name from {{ ref('int_movie_genre_tokens') }}
),
tokens_only as (
    select distinct genre_name from {{ ref('int_movie_genre_tokens') }}
    except
    select genre_name from {{ ref('dim_genres') }}
)
select genre_name from dimension_only
union all
select genre_name from tokens_only
