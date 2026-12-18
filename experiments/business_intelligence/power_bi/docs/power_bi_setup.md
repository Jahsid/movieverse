# BI-3 Desktop Import verification

**Procedure only.** Windows, authorized PostgreSQL and Desktop execution remain blocked. Preview can initiate a real connection. Stop before any connection until separately approved. No gateway, publishing or paid service is needed.

## Local preparation

1. Use the [Windows preflight](postgresql_connectivity.md#bi-1f-windows-offline-preflight) to select an existing Windows Python interpreter and identify Desktop and the local service. Check that the uncommitted BI-3 files are actually present. Record Desktop version. Use a fresh private report and disable background previews and automatic relationship detection in Options → Data Load where available.
2. Require owner-approved endpoint, public schema, restricted reader, verified certificate identity, read-only session defaults, 30 s server statement limit, approved resource budget and frozen snapshot. Require BI-1 live checks and BI-2 reconciliation including epoch evidence. Python's transaction and role checks do **not** run in Desktop. Multiple Import queries can use separate sessions. Confirm the same population before and after refresh. Stop on any drift.
3. After offline execution authorization, run from the repository root in Windows PowerShell using the selected interpreter. This prepares a text expression only.

```powershell
$BI = '.\experiments\business_intelligence\power_bi'
$Lines = & $Python -B "$BI\scripts\power_query_sql.py"
if ($LASTEXITCODE -ne 0) { throw 'SQL generation failed' }
$Lines -join "`n" | Set-Clipboard
```

Review the seven fields locally. In Desktop choose Home → Transform data → New Source → Blank Query. Rename it **sql_projections**, open Advanced Editor, replace the entire expression with the clipboard contents and select Done. Disable Enable load. Regenerate and replace this expression after any relevant SQL edit. Before refresh compare the Advanced Editor expression against fresh output, allowing only line-ending changes. The generated record lives in the private report. No file connector or Python runtime is needed at refresh.

## Parameters and credentials

In Power Query Editor choose Home → Manage Parameters → New Parameter. Create these required parameters with exact names. Use private local values. Do not store them in repository M files. [Microsoft parameter workflow](https://learn.microsoft.com/en-us/power-query/power-query-query-parameters)

| Name | Type | Current value |
|---|---|---|
| pServer | Text | Approved canonical IPv4 address only, no protocol or port |
| pPort | Whole Number or Decimal Number | Approved integer port 1–65535 |
| pDatabase | Text | Approved database identifier |
| pSourceSchema | Text | public |
| pConnectionSeconds | Whole Number or Decimal Number | 5 or lower positive integer |
| pCommandSeconds | Whole Number or Decimal Number | 30 or lower positive integer |
| pAccessApproved | True/False | false until independent approval and identity checks pass |
| pUnixSecondsConfirmed | True/False | false until snapshot provenance and epoch bounds are confirmed |

These Boolean parameters record operator decisions. They cannot enforce identity or permissions. Keep the report private. Reset both flags **before** any target, snapshot or credential change. With false flags dependent queries intentionally error.

1. Under separate live authorization follow the [native identity check](postgresql_connectivity.md#native-power-bi-desktop-verification), using Get data → PostgreSQL database, exact IPv4:port and database, Import, Database authentication and the restricted login. Require an encrypted connection, verified identity and Private privacy level. Reject unencrypted fallback. Stop if the initial identity check cannot meet approved limits. Use the identity-only step and omit the earlier BI-1 raw-table demonstration. Never load identity data.
2. Compare both roles, server endpoint, DB, read-only setting, reviewed search path, schema and timeout with approval. Verify effective permissions with the owner. After successful review set pAccessApproved true. Set pUnixSecondsConfirmed true only after the specific raw bounds and units are verified. Reconfirm before each refresh. See [Microsoft's PostgreSQL connector](https://learn.microsoft.com/en-us/power-query/connectors/postgresql).
3. For each file below create a blank query, use the filename without .pq as its exact name and paste its entire contents into Advanced Editor. The [files](../power_query/) are standalone expressions. Do not add another equals sign. Review every native statement prompt against the rendered SELECT. Stop on unexpected SQL, target or credentials. Do not disable native query security checks.

| Creation order | Load setting |
|---|---|
| parameters, read_projection | Helpers, disable load where available |
| dim_movies, dim_users, fct_ratings, dim_date, dim_genres, bridge_movie_genres | Enable load and include in refresh for all six |
| overlap_reference, validation_diagnostics | Disable load. Their evaluation is required by the gate |
| validation_gate | **Enable load and include in refresh**. Keep the successful aggregate audit table disconnected |

## Inspect, refresh and reconcile

1. Refresh previews one at a time. In Query Settings inspect Applied Steps and the formula bar. The outer projection is a single function invocation. Inspect Source, Selected and Typed in read_projection's Advanced Editor. Confirm fields and icons against the [type contract](data_dictionary.md#bi-3-import-types). Avoid automatic Changed Type overrides. Check for errors using column quality, switching profiling to the entire dataset only within budget. Preview sampling cannot establish full counts.
2. Inspect validation_diagnostics. Every blocking value must be zero. A gate error, missing column or cell error requires stopping. Inspect the affected step and error details privately. Never use Remove Errors, Remove Duplicates or automatic replacement to pass. For privacy firewall issues check that helper expressions contain only constants or parameters and all sources use the same approved endpoint and privacy level. Keep privacy checks enabled.
3. Where available right-click a step → View Native Query. Alternatively use Tools → Start Diagnostics, refresh one preview, then Stop Diagnostics. Inspect Data Source Query locally and compare emitted SQL and subsequent operations. Record observed steps, unavailable tooling or inconclusive evidence separately. An unavailable menu does not prove local execution. Remove temporary trace queries before import and keep traces private. [Microsoft Query Diagnostics](https://learn.microsoft.com/en-us/power-query/query-diagnostics)
4. Within the approved budget choose Close & Apply. Confirm Storage mode = Import for each loaded table in Model view. Check for unwanted inferred relationships. In Report view use Home → Refresh and time from click to completion with a stopwatch. Record initial load and subsequent refresh separately. Monitor Desktop and mashup worker memory. Stop at approved limits. Inspect refresh error details and validation_diagnostics on failure. A previous successful model can remain visible after a failure.
5. In DAX query view where supported run the following temporary verification query. It creates no measures. Compare counts with the six validation_gate rows and independently approved BI-2 projection counts for the same snapshot. Empty tables should count as zero.

```dax
EVALUATE
ROW(
    "movies", COALESCE(COUNTROWS(dim_movies), 0),
    "users", COALESCE(COUNTROWS(dim_users), 0),
    "ratings", COALESCE(COUNTROWS(fct_ratings), 0),
    "dates", COALESCE(COUNTROWS(dim_date), 0),
    "genres", COALESCE(COUNTROWS(dim_genres), 0),
    "memberships", COALESCE(COUNTROWS(bridge_movie_genres), 0)
)
```

6. In Table view privately filter to approved representative IDs. Compare original epoch, UTC datetime and YYYYMMDD around a UTC midnight, first and last observed day, missing-year and unrated titles, multi-genre and unclassified memberships with BI-2. Confirm no extra fact rows and no imported usernames. For empty or absent cases record unavailable. Test invalid rows only in separately approved fixtures.
7. Where supported, run this temporary [DAX query](https://learn.microsoft.com/en-us/power-bi/transform-model/dax-query-view). Record storage component bytes and their sum divided by 1,048,576 as an **estimate** of imported model storage. These components exclude other engine overhead. Do not use PBIX file size or process RSS as total model size.

```dax
EVALUATE
ROW(
    "SegmentBytes", SUMX(INFO.STORAGETABLECOLUMNSEGMENTS(), [USED_SIZE]),
    "DictionaryBytes", SUMX(INFO.STORAGETABLECOLUMNS(), [DICTIONARY_SIZE])
)
```

See Microsoft [segment metadata](https://learn.microsoft.com/en-us/dax/info-storagetablecolumnsegments-function-dax) and [dictionary metadata](https://learn.microsoft.com/en-us/dax/info-storagetablecolumns-function-dax). If unavailable, mark storage unmeasured. Record exact total only from an available approved model metrics tool identifying total model size and measurement scope. No installs.

Retain a private evidence log with time, Desktop version, snapshot label, query revision, six counts, blocking checks, reported nulls, timings, memory and storage scope, folding evidence and redacted failures. Do not commit credentials, local configuration, identifiable samples, PBIX or traces.
