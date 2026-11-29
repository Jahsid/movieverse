with bridge_only as (
    select movie_id, genre_name from {{ ref('bridge_movie_genres') }}
    except
    select movie_id, genre_name from {{ ref('int_movie_genre_tokens') }}
),
tokens_only as (
    select movie_id, genre_name from {{ ref('int_movie_genre_tokens') }}
    except
    select movie_id, genre_name from {{ ref('bridge_movie_genres') }}
)
select * from bridge_only
union all
select * from tokens_only
