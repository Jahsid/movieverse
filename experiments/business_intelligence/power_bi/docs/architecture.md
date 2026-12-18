# Proposed analytical architecture

The business question is how much of the catalog attracts ratings, where those observations concentrate and how reliable the comparisons are. The main risk is changing the population between extraction and presentation.

```text
MovieLens CSV → existing ETL → approved PostgreSQL snapshot
                              ├─ read-only SQL → Power Query → Import → DAX → report
                              └─ independent Python checks ↔ SQL totals ↔ exported KPI totals
```

Use parameterized native PostgreSQL Import for local analysis on the 8 GB Windows laptop. Measure refresh memory and duration before scaling. DirectQuery would make visual interactions depend on a running server. Persistent views could centralize logic later but require separate review. The DuckDB lab remains the reference for semantics.

## Connection and snapshot decisions

1. Require an independently approved allowlist and compare connection settings before opening a session. Reject unspecified or unexpected targets and connection overrides. Use a dedicated least-privilege login with read access to approved sources only. Store credentials privately in the local environment or Desktop credential manager.
2. Proposed bounds pending review are 5 s connect, 30 s per statement and 180 s per worker. Begin read-only repeatable read before source access. Check current database, session and effective roles, server address and port against expected values, transaction read-only state, role privileges, schema and relation metadata. Reject ownership, elevated or write privileges, unreviewed row security or ambiguous identity. Qualify every source with the approved schema. Stop on drift or timeout.
3. Use one transaction for Python and SQL. Desktop can open separate sessions. Require a frozen copy or controlled write-free interval with matching before/after counts, UTC bounds, sums and deterministic content fingerprints across core projections. Reject mismatched populations. Equal totals alone cannot prove equality. Verify connector identity and enforced read-only access independently before importing. Do not assume Python session settings carry over.
4. Retain only redacted snapshot labels, time, contract version, aggregate checks and failure categories. Recompute all totals. Fail acceptance on duplicate keys, null required fields, invalid IDs, invalid half-stars, missing parents, unusable timestamps or uncovered movies. Report missing years separately. Never silently discard invalid facts.

## Transformation ownership

| Layer | Responsibility |
|---|---|
| PostgreSQL | Project explicit source columns, inspect quality before joins, provide independent dimension/fact and aggregate reference queries. Use left joins from movies with counts of matched keys to retain zeroes |
| Power Query | Parameterize host, port and database, select and rename columns, enforce types, surface diagnostics, prepare UTC timestamps, dates and genre tokens for Import. Compare to SQL references instead of applying conversions twice |
| Semantic model | Define keys, single-direction relationships, date marking, chronological sorts, disconnected thresholds and measure folders |
| DAX | Apply filter context, genre propagation, ratios, ranks and time windows. Keep metrics in one measure table |
| Python | Independently check source projections, aggregate identities and filtered expected values with bounded reads. Compare SQL and actual model outputs |

## Model contract

All arrows are active one-to-many in the direction shown.

```text
dim_users  ──user_id───→ fct_ratings ←──date_key── dim_date
                              ↑ movie_id
                          dim_movies
                              ↓ movie_id
                      bridge_movie_genres ←──genre_name── dim_genres
```

- fct_ratings retains user_id, movie_id, rating, original timestamp, rating_timestamp_utc and date_key. Verify epoch seconds against source provenance and observed bounds first. dbt uses seconds in UTC. Integer storage alone cannot establish units. Audit nulls and overflow before conversion.
- dim_movies preserves movie_id, stored title, genres and nullable release_year. dim_users covers every source user_id, unlike dbt's distinct rating users. Reconcile the difference as users with no ratings.
- dim_date uses contiguous UTC days from first through last valid rating as in dbt. Mark calendar_date and use integer YYYYMMDD keys. Include year, quarter, month number/name, year_month sorted by YYYYMM, day of month, ISO weekday/name and weekend flag. Sort names numerically. Empty facts yield no observed interval. Flag partial boundary periods.
- Split genres on pipes, trim, drop empty tokens and deduplicate movie/genre pairs. Map null, blank and whole-field placeholder to dbt's `(no genres listed)`. Flag malformed delimiter-only or mixed placeholder cases for review. dim_genres has one genre_name and is_unclassified flag per member.
- When genre is filtered, intersect current movie filters with distinct bridge movie IDs using KEEPFILTERS and TREATAS on dim_movies.movie_id. Multi-select means union. Without a genre filter use the base population. Never count expanded rows as interactions.

## Questions and KPI rules

Proposed defaults are adjustable during measure review.

| Question | Definition and reconciliation |
|---|---|
| How much of the catalog is rated? | Distinct lifetime rated movie IDs divided by catalog IDs within movie, release year and genre scope. Ignore date, user and score for both. Unrated equals catalog minus lifetime rated. Compare with a movie left join. Show selected-period rated movies separately |
| Who contributed and how often? | Source users follow user scope alone. Active users and rated movies are distinct IDs on filtered facts. Divide fact count by each for average intensity. Compare grouped per-user counts, median among active users and top ten users' share. Proposed segments 0, 1, 2–99, 100+ with configurable high cutoff. Repeat means ratings on two or more UTC dates |
| What scores occur? | Count rows by half-star, compute sum, interaction-weighted mean and continuous median. High ≥4, low ≤2. High share uses all selected ratings. Return zero counts and blank undefined averages or ratios |
| Which films stand out? | Rank rated movies by count or mean with minimum 10 ratings for quality, matching API default. Dense ranks share ties on primary metric. Fixed Top N uses row number with opposite metric descending then movie ID ascending. Compare against selected peers with current movie row removed |
| Which genres and release cohorts stand out? | Count distinct movies, count facts once per selected union, and average fact scores by genre or release year including unknown. Genre share divides by selected union with axis genre removed. Overlapping shares may exceed 100% |
| When does activity peak? | Group UTC ratings by month, quarter, year and weekday/weekend. Count distinct monthly users. Compare complete periods using a zero-filled calendar, prior month/year lags and (current − prior) / prior. Blank missing or zero bases. Show ties for peaks |
| What is the trend? | Anchor at last visible historical day. Running total follows selected dates. YTD starts January 1. Rolling 3/12 use consecutive calendar months ending at anchor month. Flag partial windows and suppress incomplete growth comparisons or disjoint period selections |
| Can we trust the result? | Reconcile source and fact pairs both ways, counts, score sums, bounds, dimension uniqueness, date coverage, parent keys, distinct memberships and expanded count against the sum of genres per rating. Separate source job times from refresh times |

Activity uses selected dates, movies, genres, release years, users and scores. Distribution shares remove only the current bucket while retaining slicers. For drill-through define the comparison set explicitly so filtering to one title cannot force rank one.

## BI-0 learning check

Independently draw the relationships and explain why a bidirectional join is unnecessary. On paper give movie A two genres and two ratings, B one shared genre and one rating, C no ratings. Predict no selection, each genre, both, title plus genre, date plus genre and unclassified selections. Check three overall facts, five expanded observations and lifetime coverage 2/3. Explain why removing one day's ratings cannot change lifetime coverage. Repeat these cases in SQL and Desktop after approval.

Interview prompt — Why can two dashboards disagree on user count even when both load every rating? Trace source users versus distinct raters and demonstrate with one inactive user. Evidence target — independently reconciled counts and filter cases on a named snapshot. No verified Power BI resume claim. Conceptual understanding, code reading, implementation, debugging, architecture, interview explanation and live demonstration are all **Not assessed**.
