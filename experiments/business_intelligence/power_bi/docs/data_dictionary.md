# BI-2 dimensional contracts

**Offline synthetic checks passed.** BI-1 live verification and PostgreSQL acceptance remain blocked. [KPI definitions](kpi_dictionary.md) use these projections. The [model diagram](architecture.md#model-contract) describes the proposed relationships.

| Query | Key and source | Output and semantics |
|---|---|---|
| [dim_movies](../sql/02_dimensions.sql) | Integer movie_id from public.movies | Original title and nullable pipe-delimited genres, nullable integer release_year. No parsing or fact join. Unrated titles remain |
| dim_users | Integer user_id from public.users | All source IDs including inactive users. dbt uses only rating users. Reconcile the difference with the count of source users absent from facts |
| [fct_ratings](../sql/03_fact_ratings.sql) | Integer user_id and movie_id from public.ratings | One row per observed pair, double precision rating, nullable original integer timestamp, UTC timestamp without zone and integer date_key. Preserve duplicates for rejection |
| dim_date | Integer YYYYMMDD date_key | calendar_date, calendar_year, calendar_quarter, month_number, month_name, year_month, numeric year_month_sort, day_of_month, day_name, ISO day_of_week (Monday 1), iso_week_number and Boolean is_weekend. Inclusive contiguous UTC day range, including empty months |
| [bridge_movie_genres](../sql/04_genre_bridge.sql) | Unique movie_id and genre_name | Split pipes, trim spaces and deduplicate tokens. Retain case for classified genres. Null, blank and explicit placeholder map to (no genres listed). Flag delimiter-only and mixed placeholder inputs for review |
| dim_genres | Text genre_name | Distinct bridge labels with Boolean is_unclassified. The API excludes the placeholder, the BI model retains it |

**Time gate.** Before executing any statement that includes fct_ratings, require BI-1 checks, source owner confirmation of Unix seconds, provenance and independent raw bound comparison. Integer storage is insufficient. Conversion uses an explicit UTC projection to remove session timezone dependence. Null timestamps stay in the fact with null derived fields. They count in lifetime totals and undated_ratings, never in a fabricated month. No dated facts yields an empty calendar. BI-1 rejects missing timestamps for acceptance even though the projections preserve them for diagnosis.

## Query composition

The five SQL files contain named SELECT blocks. Each header lists the query name followed by its direct dependencies. The [offline renderer](../scripts/render_sql.py) reads trusted module files only, emits each dependency once as a statement-local CTE and prints one SELECT. No installed views, database driver or client commands are needed. Individual blocks can reference other blocks, so use the renderer before review. From the module directory with an existing Python 3.12 interpreter:

```bash
python -B scripts/render_sql.py --help
python -B scripts/render_sql.py dim_date
python -B scripts/render_sql.py highest_rated --min-count 20 --top-n 5
python -B scripts/render_sql.py dimension_checks
```

No command above executes SQL. The renderer is not a security boundary. Review the generated text before any approved execution. BI-1's CLI runs only its own audit. BI-2 needs a separately approved guarded execution path using the same checks and transaction.

## PostgreSQL acceptance sequence

1. Reconfirm BI-1 identity, effective permissions, read-only repeatable read, statement limits and approved snapshot. Do not expose raw IDs or user rows in reports.
2. Compare dimension key sets, original movie fields and inactive users against the same sources. Verify each date against an independent UTC calculation and the expected calendar size. Check normalized token sets and the unclassified roster against the approved source.
3. Run [fact_checks, dimension_checks and overlap_checks](../sql/06_validation_queries.sql). Require zero excess pairs, bidirectional multiset differences, orphans, date errors, duplicate keys, calendar gaps, uncovered movies and malformed genre diagnostics. Compare undated with BI-1, require zero for acceptance. Reconcile fact_rows and rating_points to BI-1. Reject defects without dropping records.
4. Require expected_expansion = genre_observations and interactions = reconciled_interactions. Compare executive, distribution, ranks, genres and months with independent snapshot aggregates. Check every count and half-star sum exactly. Agree rounding tolerance before comparing floating-point means. No historical count is an acceptance threshold.

## Practice

- Why use EXCEPT ALL in both directions? It exposes extra copies and missing rows. Construct two populations with identical totals and swapped ratings.
- Why count matched movie IDs after a left join? A zero-activity month still contributes a calendar row. Write an independent query to demonstrate the difference.
- Why separate the genre bridge? Multiple memberships multiply observations. Sketch one two-genre movie with two ratings, then compute the union and category sums by hand.

Mastery remains Not assessed. Future evidence requires measured PostgreSQL reconciliation on an authorized snapshot.

## BI-2 offline verification

**PASSED at offline scope.** Codespaces Linux, local HEAD 7a6e2c5 plus uncommitted BI work. Core Python 3.12.3, pytest 9.2.0, psycopg 3.3.9. No downloads. Both raw file SHA-256 values matched HEAD and the [BI-1 record](source_contracts.md#preflight-record) before and after verification.

| Worker | Outcome | Wall seconds | Peak sampled RSS KiB | Cumulative scratch bytes |
|---|---|---:|---:|---:|
| Original BI-2 collection | 29 collected | 0.773 | 48,272 | 12,288 |
| Original BI-2 run | 29 passed | 0.919 | 48,332 | 16,384 |
| Focused new regression cases before fix | 3 failed, 4 passed, 29 deselected | 0.924 | 48,432 | 20,480 |
| Same selection after fix | 7 passed, 29 deselected | 0.835 | 48,392 | 24,576 |
| Expanded BI-2 | 58 passed | 1.002 | 49,340 | 28,672 |
| Combined collection | 58 BI-2 and 44 BI-1 | 0.909 | 49,388 | 32,768 |
| Combined execution | 102 passed, zero skips | 1.281 | 49,436 | 102,400 |

The failing selection exited 1. All other workers exited 0. Pytest reported 0.10 s combined collection and 0.39 s combined execution. Total worker wall time was 6.643 s including imports and polling. A temporary monitor polled child VmRSS and allocated scratch blocks at roughly 5 ms intervals with a 20 s worker watchdog. Peak samples exclude parent RSS and may miss brief spikes. Final du confirmed 102,400 bytes including the monitor and retained temporary test directories. No measured threshold was exceeded.

The renderer accepted a Top N above signed bigint range and exposed a traceback for nonpositive CLI controls. The corrected renderer bounds both controls to 1 through 9223372036854775807 and routes invalid CLI arguments to argparse exit 2 without SQL on stdout. All 16 named queries were compared through the CLI and repeated function calls. Tests checked referenced CTEs, definition order, one statement, resolved controls and a write-keyword scan. Python fixtures independently covered the six model contracts, calendar gaps, undated facts, overlapping genres, weighted means, median, coverage and tied rankings. These are static and reference checks. No SQL engine evaluated the generated statements.

Reproduce the final selection from the repository root after allowance confirmation. The measured run used pytest.main with these options and an additional outer mock that rejected psycopg.connect calls and asserted zero attempts in every worker. BI-1 simulated connections use injected mocks.

```bash
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
suite=experiments/business_intelligence/power_bi/tests
timeout 20s .venv/core-py312/bin/python -B -m pytest -q -p no:cacheprovider --collect-only "$suite"
timeout 20s .venv/core-py312/bin/python -B -m pytest -q -p no:cacheprovider -ra "$suite"
```

Live SQL acceptance remains blocked pending the PostgreSQL acceptance sequence above. In particular, verify actual types, date conversion, ordered-set median, genre expansion and query costs on an approved snapshot.

## BI-3 Import types

The [M projections](../power_query/) require these columns in BI-2 order. M uses Int64.Type for whole numbers, type number for decimal ratings, type datetime for UTC clock values, type date for calendar dates and type logical for Boolean flags. Type conversion preserves valid nulls. Source nullability and grain still follow the [BI-1 contract](source_contracts.md). See [Microsoft column type conversion](https://learn.microsoft.com/en-us/powerquery-m/table-transformcolumntypes).

| Table | Whole number | Other fields |
|---|---|---|
| dim_movies | movie_id, nullable release_year | title and nullable genres as text |
| dim_users | user_id | No profile columns |
| fct_ratings | user_id, movie_id, nullable timestamp and date_key | rating decimal, nullable rating_timestamp_utc datetime |
| dim_date | date_key, calendar_year, calendar_quarter, month_number, year_month_sort, day_of_month, day_of_week, iso_week_number | calendar_date date, month_name, year_month and day_name text, is_weekend logical |
| dim_genres | — | genre_name text, is_unclassified logical |
| bridge_movie_genres | movie_id | genre_name text |

The overlap reference has four whole-number fields. The disconnected validation gate contains text check_name, numeric value and logical blocking. No relationship to this audit table is intended. Year-month sorting uses year_month_sort in the later model stage.
