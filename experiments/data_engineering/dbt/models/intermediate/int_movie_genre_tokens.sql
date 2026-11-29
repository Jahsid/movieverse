with parsed_genres as (
    select distinct
        movie_id,
        trim(unnest(string_split(genres, '|'))) as genre_name
    from {{ ref('stg_movies') }}
    where genres is not null
      and trim(genres) <> ''
      and lower(trim(genres)) <> '(no genres listed)'
),
classified_genres as (
    select movie_id, genre_name
    from parsed_genres
    where genre_name <> ''

    union all

    select movie_id, '(no genres listed)' as genre_name
    from {{ ref('stg_movies') }}
    where genres is null
       or trim(genres) = ''
       or lower(trim(genres)) = '(no genres listed)'
)
select distinct movie_id, genre_name
from classified_genres
