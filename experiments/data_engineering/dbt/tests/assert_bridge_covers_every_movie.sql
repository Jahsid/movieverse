select movie_count, bridged_movie_count
from (
    select
        (select count(*) from {{ ref('dim_movies') }}) as movie_count,
        (select count(distinct movie_id) from {{ ref('bridge_movie_genres') }}) as bridged_movie_count
) counts
where movie_count <> bridged_movie_count
