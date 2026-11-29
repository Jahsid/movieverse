with source_aggregate as (
    select count(*) as rating_count, sum(rating) as rating_sum
    from {{ ref('stg_ratings') }}
),
fact_aggregate as (
    select count(*) as rating_count, sum(rating) as rating_sum
    from {{ ref('fct_ratings') }}
)
select
    source_aggregate.rating_count as source_count,
    fact_aggregate.rating_count as fact_count,
    source_aggregate.rating_sum as source_rating_sum,
    fact_aggregate.rating_sum as fact_rating_sum
from source_aggregate
cross join fact_aggregate
where source_aggregate.rating_count <> fact_aggregate.rating_count
   or source_aggregate.rating_sum is distinct from fact_aggregate.rating_sum
