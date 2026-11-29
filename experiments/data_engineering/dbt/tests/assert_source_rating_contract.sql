select userId, movieId, rating, "timestamp"
from {{ source('movielens', 'source_ratings') }}
where rating < 0.5
   or rating > 5.0
   or rating * 2 <> floor(rating * 2)
