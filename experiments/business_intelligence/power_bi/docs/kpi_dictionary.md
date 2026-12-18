# BI-2 executive KPI dictionary

Scope is one authorized snapshot of stored ratings. These are lifetime PostgreSQL reference definitions for the initial report. **All SQL results remain unverified.** Use [the renderer](data_dictionary.md#query-composition) with the named [business query](../sql/05_business_analytics.sql). No DAX or Desktop results exist.

| KPI | Query and field | Business rule |
|---|---|---|
| Total catalog movies | executive.catalog_movies | Every source movie including unrated and unknown-year titles |
| Total source users | executive.source_users | Every source user whether or not present in ratings |
| Active rating users | executive.active_rating_users | Distinct user IDs with at least one stored rating |
| Total ratings | executive.total_ratings | Fact rows including undated interactions. Duplicate keys invalidate acceptance |
| Average rating | executive.average_rating | Sum of scores divided by interaction count. Each rating has equal weight |
| Median rating | executive.median_rating | Continuous 50th percentile, interpolating the two central values for even populations |
| Rated and unrated movies | executive.rated_movies and unrated_movies | Left join catalog to distinct rated IDs. Matched and unmatched counts partition the catalog |
| Catalog rating coverage | executive.catalog_coverage | Rated divided by all catalog movies, returned as a fraction. Lifetime scope ignores date filters |
| Rating distribution | rating_distribution.rating_count | Observed score buckets ordered by score. Counts must sum to total ratings |
| Most rated | popular_movies | Top N rated movies by count, then higher mean, then lower ID |
| Highest rated | highest_rated | Require count at least min_count before ranking by mean, then higher count, then lower ID |
| Genre movie count | genre_performance.movie_count | Distinct catalog movies per genre including unrated members |
| Genre rating count | genre_performance.rating_count | Matched facts per distinct membership. Unrated-only categories count zero |
| Genre average rating | genre_performance.average_rating | Mean over interactions in this category, including undated scores |
| Monthly activity | monthly_activity.monthly_ratings | Dated facts by UTC YYYY-MM including zero months between endpoints |
| Monthly active users | monthly_activity.monthly_active_users | Distinct users within each UTC month. A returning rater counts once in each active month |

Counts return zero on empty aggregate populations. An empty catalog gives null coverage. Means and medians are null without ratings. Grouped results contain no rows when their grouping domain is empty. The rating and date contracts require separate quality review.

## Interpretation and reconciliation

- Both lists use movie_scores grouped by ID and title. Equal primary values share a dense rank. Secondary ordering gives exactly N rows when enough candidates exist, even across a tie. The renderer accepts positive signed 64-bit integers, default 10 for both controls.
- Compare genre totals with expanded observations. For a combined selection, filter facts using EXISTS over matching bridge movie IDs so each pair contributes once. Never add genre counts to estimate unique activity. For example, one movie tagged Drama and Action with two ratings contributes two to each category and two to their union.
- Reconcile monthly totals plus executive.undated_ratings to total_ratings. First and last months may be partial. The sum of monthly active users is not a lifetime distinct count.
- Quality rank estimates preference among observed ratings. Rating volume measures observed activity. Neither establishes viewing or commercial success.

Interview exercise — Two titles have means of 5 and 4 across one and nine ratings. Explain why the interaction-weighted mean is 4.1, then test how a minimum count of two changes eligibility. Independently write a duplicate-safe genre union query and explain how to reconcile it with the bridge.
