select *
from {{ ref('stg_ratings') }}
where rating < 0.5 or rating > 5.0
