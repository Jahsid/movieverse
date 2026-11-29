with sentinel_count as (
    select count(*) as row_count
    from {{ ref('dim_genres') }}
    where genre_name = '(no genres listed)' and is_unclassified
)
select row_count
from sentinel_count
where row_count <> 1
