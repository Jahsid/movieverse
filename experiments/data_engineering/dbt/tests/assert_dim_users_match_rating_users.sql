with dimension_users as (
    select user_id from {{ ref('dim_users') }}
),
observed_users as (
    select distinct user_id from {{ ref('stg_ratings') }}
),
dimension_only as (
    select user_id from dimension_users
    except
    select user_id from observed_users
),
ratings_only as (
    select user_id from observed_users
    except
    select user_id from dimension_users
)
select user_id from dimension_only
union all
select user_id from ratings_only
