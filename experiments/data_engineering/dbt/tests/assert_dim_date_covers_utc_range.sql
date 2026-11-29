with observed_bounds as (
    select
        min(cast(rating_timestamp_utc as date)) as first_date,
        max(cast(rating_timestamp_utc as date)) as last_date
    from {{ ref('stg_ratings') }}
),
date_dimension as (
    select
        min(calendar_date) as first_date,
        max(calendar_date) as last_date,
        count(*) as date_count,
        count(distinct date_key) as distinct_keys
    from {{ ref('dim_date') }}
),
invalid_keys as (
    select date_key
    from {{ ref('dim_date') }}
    where date_key <> cast(strftime(calendar_date, '%Y%m%d') as integer)
)
select *
from observed_bounds o
cross join date_dimension d
where o.first_date <> d.first_date
   or o.last_date <> d.last_date
   or d.date_count <> date_diff('day', o.first_date, o.last_date) + 1
   or d.distinct_keys <> d.date_count
   or exists (select 1 from invalid_keys)
