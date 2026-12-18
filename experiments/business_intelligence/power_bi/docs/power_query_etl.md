# BI-3 Power Query ETL

**Source prepared. No M evaluation, PostgreSQL execution or Desktop refresh evidence.** Use the [Desktop runbook](power_bi_setup.md), [field contracts](data_dictionary.md#bi-3-import-types) and [ownership matrix](transformation_ownership.md).

## Implementation

Power Query is the extraction and preparation engine used here before Import. Its M language evaluates expressions. In [dim_movies](../power_query/dim_movies.pq), let binds Movies to the result of a function call and in returns it. The [reader](../power_query/read_projection.pq) binds the configuration, looks up a reviewed SQL statement by name, invokes the native connector, selects columns and assigns types. These named transformations correspond to Applied Steps when exposed in the editor. The reusable function keeps the connection settings in one place.

The [generator](../scripts/power_query_sql.py) emits an M record containing six BI-2 projections and one aggregate overlap query. It uses the existing renderer, removes only the final statement delimiter and escapes quotes, line breaks and M escape prefixes. Rebuild the record on SQL changes. No hand-maintained SQL copies, persistent database objects, file-based dynamic data source or runtime Python step. Keep the generated record local and record the source revision including any uncommitted changes. See [M text escaping](https://learn.microsoft.com/en-us/powerquery-m/m-spec-lexical-structure).

[Parameters](../power_query/parameters.pq) are typed Desktop inputs. This first workflow supports explicit IPv4 and public only. The schema parameter checks compatibility with fixed SQL identifiers. It never interpolates schema names into SQL. Connection and command bounds are seconds converted to M durations. They do not limit an entire refresh. BI-1 approval and the database's own restrictions are mandatory. A Boolean flag cannot verify identity or prevent misuse of Desktop credentials.

The fact retains each pair. SQL converts verified Unix seconds to a timezone-free UTC clock value once. M imports that as datetime without applying a machine timezone. An undated score remains in the lifetime projection with null time and key. BI-1 treats it as an issue, so the strict refresh gate blocks acceptance pending investigation. Never invent a calendar date or delete the row. The bridge stays separate because one movie can have multiple memberships. Joining all tags into the fact would multiply interactions.

## Diagnostics and refresh policy

[validation_diagnostics](../power_query/validation_diagnostics.pq) produces check_name, value and blocking. [validation_gate](../power_query/validation_gate.pq) must be loaded and included in refresh. Its successful result is the aggregate audit table. It raises an error naming failing checks if a blocking value is nonzero. Previewing diagnostics alone cannot enforce refresh. An error can prevent completion before the entire diagnostic table is available.

| Class | Examples | Action |
|---|---|---|
| Source-quality failures | Duplicate keys or memberships, missing parents or timestamp, invalid scores or half steps, absent movie coverage | Block refresh. Reconcile with BI-1 and BI-2. Never deduplicate facts |
| Valid missingness | Unrated movies, inactive users, nullable release years, unclassified genres | Keep and report. Zero interactions can be legitimate |
| Extraction or conversion failures | Missing expected column, failed type conversion, row error, wrong reference cardinality | Block. Inspect Source, Selected and Typed and compare source metadata. No error replacement |
| Reconciliation failures | Calendar gaps, unmatched dates, population or genre expansion deltas | Block. Check snapshot stability, source bounds and transformation revision |
| Semantic model problems | Wrong cardinality, ambiguous paths, ignored genre slicer | Fail later model acceptance even if refresh succeeded. M cannot validate relationship behavior |

Counts of duplicate keys measure excess rows. The distinct operation is confined to diagnostics. Anti-joins count unmatched rows. Range and increment checks distinguish out-of-range or missing scores from in-range values off the half-star grid. The [aggregate reference](../power_query/overlap_reference.pq) supplies BI-2 totals. A per-movie vote count times membership count checks expanded observations without materializing the genre-expanded fact. Monthly totals plus undated activity must match the fact population. Zero deltas alone cannot establish identical populations.

## Performance and folding

Import stores a local model and incurs refresh and memory costs. DirectQuery would send interactions back to the source and is outside this stage. Keep only approved fields, avoid automatic date tables and parallel previews, and measure before increasing scope. Diagnostic buffers hold the six narrow tables within one evaluation only. This reduces repeated enumeration at the cost of memory, and repeated connector requests remain possible. Avoid expanding to larger snapshots without measurement. [Microsoft Table.Buffer guidance](https://learn.microsoft.com/en-us/powerquery-m/table-buffer)

Query folding is Power Query delegating eligible transformation steps to a source. BI-2 already performs the relational work through [PostgreSQL.Database Query and timeout options](https://learn.microsoft.com/en-us/powerquery-m/postgresql-database). Running a native SELECT does not establish folding of later M steps. Microsoft describes [connector-specific native folding and restrictions](https://learn.microsoft.com/en-us/power-query/connectors/postgresql) and an [alternative Value.NativeQuery strategy](https://learn.microsoft.com/en-us/power-query/native-query-folding). No EnableFolding option is passed to PostgreSQL.Database. Check actual emitted SQL per step. Buffering prevents downstream folding. Keep filtering by report selections and recalculation of measures in future DAX, after import.

## Offline verification

[Contract tests](../tests/test_power_query_contracts.py) target SQL projection names, M types, escaping, parameter use, credential patterns, epoch-dependent statements, fact preservation and diagnostic policies. Static string checks are deliberately limited and cannot parse M or verify connector behavior. Run only after included allowance confirmation from repository root:

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 timeout --kill-after=2s 58s .venv/core-py312/bin/python -B -m pytest -q -p no:cacheprovider experiments/business_intelligence/power_bi/tests/test_power_query_contracts.py
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 timeout --kill-after=2s 58s .venv/core-py312/bin/python -B -m pytest -q -p no:cacheprovider experiments/business_intelligence/power_bi/tests
```

New tests NOT RUN pending allowance. Historical BI-1 and BI-2 results remain separate.

## Learning checkpoint

Interview prompt — Why use M when SQL already exists? Explain how the function applies import types and detects missing columns while the shared SQL defines the business grain. Why separate DAX? Describe how a measure can change with a date slicer without rebuilding the imported table.

Independent practice, using toy data and approved tools only:

1. Trace a nullable release year through SQL, Selected and Typed. Predict the missing-year counter.
2. Write a local M let/in expression that assigns integer and date types to a tiny table. Introduce a bad date and locate the error step.
3. Compute expansion for two movies with three and one ratings and two and one genres. Compare unique facts, category totals and a two-genre union.
4. Construct two UTC observations on either side of midnight and one null. Predict lifetime count, monthly counts and refresh status.
5. Remove a required column in a disposable copy. Explain why MissingField.Error is preferable to filling the key with null.
6. Compare an eligible selection step with a buffered diagnostic step. Record folding evidence or explain why it is inconclusive.
7. Explain to an interviewer why a clean preview can coexist with a failed refresh and how to reproduce that discrepancy safely.

Personal mastery remains **Not assessed**. Future portfolio evidence requires actual refresh results, reconciled counts, measured duration and storage scope.
