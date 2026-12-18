# BI-3 transformation ownership

| Responsibility | Owner | Consumer or independent check |
|---|---|---|
| Target identity, role and source contract | BI-1 guard and database owner | Desktop operator repeats identity and permission review for separate sessions |
| Select stored IDs, title, genres, release year and rating grain | PostgreSQL BI-2 projections | M selects the explicit output fields and assigns compatible types |
| Preserve every movie and source user | PostgreSQL dimensions | M counts rows, checks references and reports unrated movies |
| Interpret verified Unix seconds, derive UTC keys and generate contiguous calendar | PostgreSQL fact and date projections | M requires operator confirmation and checks null alignment, keys and gaps |
| Split genres, deduplicate memberships and preserve unclassified movies | PostgreSQL bridge and genre projection | M checks membership grain, movie coverage and orphan references |
| Package reviewed SQL for Desktop | Python power_query_sql.py using render_sql.py | Review the generated M record against the SQL revision before refresh |
| Endpoint settings, projection retrieval, typing and refresh errors | Power Query | Desktop verification compares the loaded model to the approved snapshot |
| Genre fan-out reconciliation | PostgreSQL overlap_checks and independent M counts | M groups by movie and multiplies rating and membership counts to avoid a potentially large expanded table |
| Independent source validation | BI-1 Python guard and SQL, later BI-7 independent calculations | BI-3 text tests check definitions only. No independent live Python population comparison yet |
| Relationships, sort columns and date marking | Future BI-4 semantic model | Verify one-to-many cardinality and single-direction filters |
| Selection-aware measures, denominators and genre union | Future BI-5 DAX | Compare selected IDs and totals with independently calculated expectations |

The repeated checks have a specific purpose. A valid source can still be imported with a missing field, changed type or wrong query. Power Query checks the transformed tables before model load. Separately compare model row counts after load because reference queries may be evaluated more than once. Neither step establishes the correctness of future relationships.
