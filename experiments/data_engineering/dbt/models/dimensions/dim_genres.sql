select distinct
    genre_name,
    genre_name = '(no genres listed)' as is_unclassified
from {{ ref('int_movie_genre_tokens') }}
