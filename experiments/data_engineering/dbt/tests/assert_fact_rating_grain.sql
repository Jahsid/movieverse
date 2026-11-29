select user_id, movie_id
from {{ ref('fct_ratings') }}
group by user_id, movie_id
having count(*) <> 1
