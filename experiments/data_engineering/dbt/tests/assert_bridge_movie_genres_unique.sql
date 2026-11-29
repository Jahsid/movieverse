select movie_id, genre_name
from {{ ref('bridge_movie_genres') }}
group by movie_id, genre_name
having count(*) <> 1
