select userId, movieId
from {{ source('movielens', 'source_ratings') }}
group by userId, movieId
having count(*) > 1
