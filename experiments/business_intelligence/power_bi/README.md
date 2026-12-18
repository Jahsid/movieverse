# MovieVerse Power BI portfolio extension

**BI-3 M source prepared. Automated checks pending. PostgreSQL and Desktop verification remain blocked.** This independent track studies catalog coverage, rating patterns and data quality. Its population is observed MovieLens ratings. A rating does not establish a viewing, visit, purchase or retained customer.

[Repository audit](docs/audit.md) · [Architecture and KPI decisions](docs/architecture.md) · [Main roadmap](../../../ROADMAP.md)

## Implementation tracker

Each row requires separate authorization. Status describes acceptance. PASSED requires direct evidence, FAILED records an unsuccessful attempt, BLOCKED identifies an unavailable prerequisite and NOT RUN means no attempt.

| Stage | Status | Evidence needed to pass |
|---|---|---|
| BI-0 Audit | PASSED | Checkout, source and lab contracts, differences, environment, risks, MVP, boundaries and decisions in the linked documents |
| BI-1 Connectivity | BLOCKED | Reviewed authorization, target and allowance. Reject mismatches, verify read-only identity and privileges, inspect five relations, reconcile core counts and record native connector test separately |
| BI-2 PostgreSQL | BLOCKED | Execute read-only queries on approved snapshot. Check keys, foreign keys, source/fact equality, unrated catalog, UTC bounds, genre fan-out and KPI results |
| BI-3 Power Query | BLOCKED | Parameterized M, typed projections, invalid-row diagnostics, Desktop refresh, type checks and folding observations for each query |
| BI-4 Model | NOT RUN | Six tables, five active relationships, date marking, sorts and filter test matrix verified |
| BI-5 DAX | NOT RUN | Measure table, folders, dictionary with formulas and contexts, grand totals and slices reconciled to independent SQL and Python |
| BI-6 Report | NOT RUN | Render Executive Overview first. After MVP acceptance verify remaining pages, interactions, navigation, reset and drill-through |
| BI-7 Validation | NOT RUN | Isolated synthetic and negative tests, bounded snapshot comparison, sanitized JSON and human report, nonzero failure exits |
| BI-8 Desktop | BLOCKED | Windows authoring environment, version and supported formats checked against Microsoft documentation. Reopen actual project, refresh, check PBIX and capture real screenshots privately |
| BI-9 Evidence | NOT RUN | Review all acceptance records, explain measured findings, update project records, exercises, 30+ interview questions, presentation and substantiated portfolio bullets |

### Execution evidence through BI-3 source preparation

| Verification | Status | Scope or dependency |
|---|---|---|
| Static source review | PASSED | BI-0 audit, BI-1 and BI-2 source review |
| BI-1 synthetic tests | PASSED | 44 passed, including two duplicate-setting regressions |
| BI-2 offline tests | PASSED | 58 BI-2 and 44 BI-1 tests passed together. [Execution record](docs/data_dictionary.md#bi-2-offline-verification) |
| BI-3 M source | PASSED | Authored and manually inspected only |
| BI-3 automated checks | NOT RUN | Awaiting included Codespaces allowance confirmation |
| BI-3 folding | NOT RUN | Requires observed Desktop native queries |
| Imported counts | BLOCKED | Requires approved snapshot and Desktop load |
| PostgreSQL integration | BLOCKED | No authorized target |
| Power Query execution | BLOCKED | Desktop unavailable here |
| Semantic model verification | NOT RUN | No authored model |
| DAX evaluation | NOT RUN | No measures |
| Desktop rendering | BLOCKED | Windows session required |
| Interaction tests | NOT RUN | No report |
| Refresh verification | NOT RUN | Requires connector and model |
| PBIX and screenshots | BLOCKED | Requires actual Desktop session |

### MVP and later increments

Build a thin slice through BI-1–6, then use the first BI-7 checks to accept it. Require the same frozen population for PostgreSQL, Import, Python and DAX. Show six cards (catalog, source users, ratings, mean, active raters, lifetime coverage), UTC range, monthly activity, top ten, genre popularity, rating histogram and release-year counts. Require exact counts and half-star sums, agreed decimal tolerance for means and ratios, and passing filter checks before expanding. A blocked gate permits only separately approved preparation.

Then extend SQL and measures for Movie Performance, Genre Analytics, User Engagement, Rating Trends and Movie Drill-Through. Add Data Quality last, once core pages work. Finish BI-7 edge cases and BI-8 reproduction before BI-9 closeout. Watchlist and job metrics need separately verified data.

Proposed paths under this directory, created only when needed

- BI-1/2 — `sql/01_source_contracts.sql`, then numbered dimensions, fact, bridge, business analysis and reconciliation queries.
- BI-3/4 — `power_query/` for parameters, six queries and diagnostics. Keep model instructions in `docs/`.
- BI-5/6 — `dax/` by subject and `themes/movieverse_theme.json`. Use `reports/MovieVerse/` only for supported Desktop-generated source after review.
- BI-7 — `scripts/validate_analytics.py` and `tests/test_analytics_contracts.py`. BI-8/9 — reviewed evidence and operator guidance in `docs/`. Keep private artifacts outside Git.

## Approval boundaries

Confirm included allowance before any workload. Zero spend, downloads and hosted CI. Proposed ceilings are 60 s synthetic collection, 120 s execution, 180 s validation worker, 128 MiB additional scratch and investigation at 2 GiB sampled RSS. Stop on budget uncertainty or exceeded limits. Seek approval before changing limits, installing, starting infrastructure, running full data, authoring on Desktop or changing Git state. No ingestion, migrations, persistent objects, write tests, tunnels or publishing.

For a future isolated lane, use the core 3.12 interpreter from the repository root with `-B -m pytest -p no:cacheprovider -q experiments/business_intelligence/power_bi/tests` under a timeout, adding `--collect-only` first. Keep live access opt-in and outside collection. Record command, environment, limits, counts, skips, exit, elapsed time and peak sampled RSS. Leave routine runner selections intact.

## BI-1 source preparation

[Contract reference and test lane](docs/source_contracts.md) · [Windows connection runbook](docs/postgresql_connectivity.md) · [SQL](sql/01_source_contracts.sql) · [Guarded CLI](scripts/source_contracts.py) · [Synthetic tests](tests/test_source_contracts.py)

| Acceptance | Status | Remaining work |
|---|---|---|
| Implementation | PASSED | BI-1D isolated verification including cleanup and redaction. See [measurements](docs/source_contracts.md#bi-1d-results) |
| PostgreSQL | BLOCKED | Separate authorization, owner review, approved frozen target and actual sanitized reconciliation |
| Desktop | BLOCKED | Windows operator, approved connector session and verified Import |

## BI-1F and BI-2 offline scope

Start with the [Windows offline preflight](docs/postgresql_connectivity.md#bi-1f-windows-offline-preflight). Windows readiness is unknown. The PostgreSQL and Desktop gates remain closed.

The [data dictionary](docs/data_dictionary.md) covers six projections, [SQL composition](scripts/render_sql.py) and three reconciliation queries. The [KPI dictionary](docs/kpi_dictionary.md) maps the 16 executive requirements to [business queries](sql/05_business_analytics.sql). Statement-local CTEs reuse the same definitions without installing views. Confirm timestamp units before live SQL.

[Offline tests](tests/test_analytics_contracts.py) examine rendered text and simulate a small reference population in Python. Neither check establishes PostgreSQL syntax or actual analytical results. After included allowance confirmation, from repository root:

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 timeout --kill-after=2s 118s .venv/core-py312/bin/python -B -m pytest -p no:cacheprovider -q experiments/business_intelligence/power_bi/tests/test_analytics_contracts.py
```

Full BI-2 acceptance requires approved PostgreSQL execution and independent reconciliation on the same snapshot. BI-3 source preparation uses these definitions pending live verification.

## BI-3 Power Query Import

[ETL and learning checkpoint](docs/power_query_etl.md) · [Windows Desktop procedure](docs/power_bi_setup.md) · [Transformation ownership](docs/transformation_ownership.md) · [Import types](docs/data_dictionary.md#bi-3-import-types) · [M sources](power_query/) · [Offline tests](tests/test_power_query_contracts.py)

The [SQL packager](scripts/power_query_sql.py) prepares a local M record from the BI-2 renderer. Load the six analytical queries and the disconnected validation_gate. Keep helpers and diagnostic staging queries out of the model. BI-1 permissions, BI-2 snapshot reconciliation and Desktop verification are independent gates. No generated record, credentials, imported data or Desktop artifacts are tracked. BI-4 remains unapproved.
