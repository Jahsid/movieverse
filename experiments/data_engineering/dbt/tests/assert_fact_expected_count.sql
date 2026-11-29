select actual_count
from (select count(*) as actual_count from {{ ref('fct_ratings') }}) actual
where actual_count <> 100836
