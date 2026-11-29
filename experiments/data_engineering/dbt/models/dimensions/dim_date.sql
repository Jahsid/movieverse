with bounds as (
    select
        min(cast(rating_timestamp_utc as date)) as first_date,
        max(cast(rating_timestamp_utc as date)) as last_date
    from {{ ref('stg_ratings') }}
),
calendar_dates as (
    select
        (bounds.first_date + offsets.day_offset * interval '1 day')::date as calendar_date
    from bounds,
         range(date_diff('day', bounds.first_date, bounds.last_date) + 1) as offsets(day_offset)
)
select
    cast(strftime(calendar_date, '%Y%m%d') as integer) as date_key,
    calendar_date,
    extract(year from calendar_date)::integer as calendar_year,
    extract(quarter from calendar_date)::integer as calendar_quarter,
    extract(month from calendar_date)::integer as month_number,
    strftime(calendar_date, '%B') as month_name,
    extract(day from calendar_date)::integer as day_of_month,
    extract(isodow from calendar_date)::integer as iso_day_of_week,
    strftime(calendar_date, '%A') as day_name,
    week(calendar_date)::integer as iso_week_number,
    extract(isodow from calendar_date) in (6, 7) as is_weekend
from calendar_dates
