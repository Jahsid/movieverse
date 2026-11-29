with invalid_rows as (
    select i.user_id, i.movie_id, i.rating, i.rating_timestamp_epoch,
           i.ingestion_batch_sequence, i.synthetic_ingested_at_utc,
           'invalid identifier, rating, or batch metadata' as reason
    from {{ source('incremental_lab', 'incoming_ratings') }} i
    where i.user_id is null or i.user_id <= 0
       or i.movie_id is null or i.movie_id <= 0
       or i.rating is null or i.rating < 0.5 or i.rating > 5.0
       or i.rating * 2 <> floor(i.rating * 2)
       or i.rating_timestamp_epoch is null
       or i.ingestion_batch_sequence is null or i.ingestion_batch_sequence <= 0
       or i.synthetic_ingested_at_utc is null
    union all
    select i.user_id, i.movie_id, i.rating, i.rating_timestamp_epoch,
           i.ingestion_batch_sequence, i.synthetic_ingested_at_utc,
           'movie reference does not exist' as reason
    from {{ source('incremental_lab', 'incoming_ratings') }} i
    left join {{ source('incremental_lab', 'movie_reference') }} m using (movie_id)
    where m.movie_id is null
    union all
    select i.user_id, i.movie_id, i.rating, i.rating_timestamp_epoch,
           i.ingestion_batch_sequence, i.synthetic_ingested_at_utc,
           'duplicate user/movie key within a batch' as reason
    from {{ source('incremental_lab', 'incoming_ratings') }} i
    inner join (
        select user_id, movie_id, ingestion_batch_sequence
        from {{ source('incremental_lab', 'incoming_ratings') }}
        group by user_id, movie_id, ingestion_batch_sequence
        having count(*) > 1
    ) duplicates using (user_id, movie_id, ingestion_batch_sequence)
)
select * from invalid_rows
