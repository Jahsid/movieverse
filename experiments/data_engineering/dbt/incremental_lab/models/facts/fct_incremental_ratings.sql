{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key=['user_id', 'movie_id'],
    incremental_predicates=['DBT_INTERNAL_DEST.ingestion_batch_sequence <= DBT_INTERNAL_SOURCE.ingestion_batch_sequence']
) }}

with eligible_batches as (
    select *
    from {{ source('incremental_lab', 'incoming_ratings') }}
    {% if is_incremental() %}
    where ingestion_batch_sequence = {{ var('active_batch_sequence', 1) | int }}
      and ingestion_batch_sequence >= coalesce(
          (select max(ingestion_batch_sequence) from {{ this }}), 0
      )
    {% else %}
    where ingestion_batch_sequence <= {{ var('through_batch_sequence', 1) | int }}
    {% endif %}
), latest_per_key as (
    select *, row_number() over (
        partition by user_id, movie_id
        order by ingestion_batch_sequence desc, synthetic_ingested_at_utc desc
    ) as batch_rank
    from eligible_batches
)
select
    cast(user_id as integer) as user_id,
    cast(movie_id as integer) as movie_id,
    cast(rating as double) as rating,
    cast(rating_timestamp_epoch as bigint) as rating_timestamp_epoch,
    to_timestamp(rating_timestamp_epoch) at time zone 'UTC' as rating_timestamp_utc,
    cast(strftime(to_timestamp(rating_timestamp_epoch) at time zone 'UTC', '%Y%m%d') as integer) as date_key,
    cast(ingestion_batch_sequence as bigint) as ingestion_batch_sequence,
    cast(synthetic_ingested_at_utc as timestamp) as synthetic_ingested_at_utc
from latest_per_key
where batch_rank = 1
