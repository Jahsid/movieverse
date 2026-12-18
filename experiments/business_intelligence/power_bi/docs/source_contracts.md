# BI-1 source contracts and verification

## Preflight record

Baseline feature/movieverse-platform-improvements at 7a6e2c5 matched the recorded upstream. Ten modified files, eleven untracked files including BI-0 and no staged changes. Linux core metadata shows Python 3.12.3, psycopg and psycopg-binary 3.3.9, pytest 9.2.0. Imports subsequently verified in BI-1D. No psql in PATH. No approved reachable endpoint established. Linux free -m showed 4,904 MiB available memory. df -h reported 9.4 GiB free workspace and 40 GiB free in /tmp. These snapshots do not establish included allowance or runtime costs.

SHA-256 from sha256sum on each working file matched its git show HEAD:data/raw equivalent.

| File | SHA-256 |
|---|---|
| movies.csv | c47b783f23eb304413307e1bb05335e427737da20ec8d3c0e96335567dd5f3dc |
| ratings.csv | 80da8b3393dae325bbba5a31f291a6ba55d8d4f4396de3c456f2c1635b1b70e8 |

## Execution sequence

The [CLI](../scripts/source_contracts.py) uses existing psycopg directly for transaction control and dictionary rows. An application session would load ambient settings. The existing integration guard is tied to a write-test target. Neither is imported. Follow the [runbook](postgresql_connectivity.md) only after approval.

1. Compare requested and independently approved settings before connection. Only public, a single canonical IP, simple identifiers and an integer TCP port are supported. No DSN, hostname resolution, DATABASE_URL or PG environment overrides. Require verified TLS and a separate password. A DNS-only certificate or a non-TLS local server will block this first policy.
2. Open a fresh connection with a 5 s connect timeout and 30 s statement deadline. Use read-only repeatable read. The CLI supervisor kills a worker exceeding 180 s. Normal and exception paths exit the psycopg context. Forced termination relies on operating system socket cleanup and the server statement timeout. Never invoke the internal worker directly.
3. The [identity section](../sql/01_source_contracts.sql) compares both roles, database, IP, port, isolation, timeout, read-only state and a pinned pg_catalog search path before catalog inspection. Source schema is independently pinned to public. The server version and transaction start time are returned without the endpoint or login.
4. A transaction restricts this session's statements. A read-only role limits what the login can do across sessions. Require both. Reject privileged attributes, direct memberships, database or application schema CREATE, application table ownership, write grants including column grants and mutable sequence access. Require schema usage, ordinary non-inherited, non-RLS tables and SELECT on needed fields. DBA review remains mandatory for effective permissions, especially executable routines, public grants and alternate access paths. Passing these checks alone cannot certify an arbitrary role. See [PostgreSQL privilege inquiry functions](https://www.postgresql.org/docs/current/functions-info.html) and [transaction modes](https://www.postgresql.org/docs/current/sql-set-transaction.html).
5. Bind schema and table names as catalog filter values. The data query uses fixed fully qualified identifiers. Compare required field names, formatted types and nullability against FIELDS, ordered PKs against PRIMARY and validated FK targets against public.users and public.movies. Require watchlist pair uniqueness for optional compatibility. Extra columns and additional constraints are allowed. See [audited definitions](audit.md). Missing, inaccessible or incompatible watchlist and ingestion_jobs are reported separately without reading their rows or failing core acceptance.
6. Read aggregate metrics only after core checks pass. Inspect movie and user counts, distinct raters and rated movies, unrated anti-join and catalog balance. Outer joins keep missing references visible. Count duplicate groups once per pair. Check positive IDs, rating range and half-star increments. Report count, sum, mean and extrema. Empty facts have null aggregates. Non-finite results fail with JSON nulls. Missing release years and unclassified genres are descriptive. Null genres are a subset of unclassified, which includes trimmed blanks and the whole-field MovieLens placeholder.
7. Check integer storage, count null timestamps and return unconverted minimum and maximum. Missing timestamps fail quality while retaining all counts. Keep these facts in lifetime totals and explicitly report undated activity separately in future time analyses. No imputation. Before UTC conversion verify source lineage, confirm units with the snapshot owner and compare bounds to documented source dates. A utility pass leaves timestamp units unverified.
8. JSON status covers this audit alone. Exit 0 means implemented checks passed, 2 means configuration or contract rejection, 3 means operational failure or timeout. Review private aggregate evidence independently against the frozen population. A transaction timestamp identifies an observation time only. Do not infer snapshot equivalence across Desktop sessions.

## Offline verification lane

BI-1D synthetic execution passed. To reproduce from repository root within confirmed allowance, monitor memory and scratch, stop at 2 GiB sampled RSS or 128 MiB additional scratch. No installed pytest plugins are required.

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 timeout --kill-after=2s 118s .venv/core-py312/bin/python -B -m pytest -p no:cacheprovider -q experiments/business_intelligence/power_bi/tests/test_source_contracts.py
```

Mocks exercise identity drift, role and transaction rejection, schema drift, quality failures, cleanup, JSON and redaction. This lane cannot prove PostgreSQL syntax, TLS, actual privileges or Desktop connectivity. No changes to Stage 3H selections.

## Interview and practice

- Why compare session_user and current_user? Role switching can change the effective identity. Independently add a fixture where only the session login differs and predict the number of SQL calls.
- Why use repeatable read? Multiple statements should inspect one population despite concurrent changes. Explain why separate Desktop connections still need a frozen source.
- How can a valid integer timestamp yield a misleading chart? Units and missingness affect date buckets. Design a fixture with an undated rating and reconcile lifetime and dated counts by hand.
- Why use an anti-join? Unrated movies have no fact rows. Write a second query with a left join and count matched keys, then explain why count(*) differs.

Personal mastery remains Not assessed. Evidence target — reproducible negative guard tests and independently reconciled counts on an authorized snapshot. No career identifier assigned.

## BI-1D results

Linux Codespaces at 7a6e2c5 with uncommitted BI changes. Python 3.12.3, pytest 9.2.0, psycopg 3.3.9, libpq 180006. Imports including dict_row succeeded. The isolated test file was collected separately before each complete execution. All collection passes exited 0.

| Revision | Collected | Execution | Collection / execution wall seconds | Collection / execution peak KiB RSS | Cumulative scratch peak bytes |
|---|---:|---|---|---|---:|
| Original | 42 | 42 passed | 4.278 / 0.963 | 48,092 / 48,312 | 45,056 |
| Added duplicate-host cases before fix | 44 | 42 passed, 2 failed | 0.951 / 1.211 | 48,276 / 55,396 | 114,688 |
| Corrected parser and TLS assertions | 44 | 44 passed, 0 skipped | 0.980 / 1.074 | 48,196 / 48,344 | 180,224 |

Final pytest timings were 0.04 s collection and 0.15 s suite, both exit 0. A temporary standard-library monitor launched the core interpreter with the offline lane flags above via pytest.main, once with --collect-only and once without. An outer mock on psycopg.connect asserted zero unmocked driver calls. Timings above include interpreter startup, imports and polling. Summed worker wall times were 9.457 s. Sampled each worker's /proc/PID/status VmRSS and dedicated TMPDIR tree allocated blocks (including monitor and previous runs) at approximately 5 ms intervals. Final du -sB1 confirmed 180,224 bytes. Peaks exclude the parent monitor and can miss short spikes.

Default JSON decoding accepted duplicate host keys in either file and reached the mock connection. Both red tests now reject ambiguous settings before any connection, returning only the configuration error. The suite also covers target and transaction mismatches, writable-role rejection, mocked timeout, context exit, exception redaction, JSON and pinned verify-full arguments. PostgreSQL syntax, actual server permissions, TLS handshake and Desktop remain unverified. Both CSV hashes matched HEAD before and after the run.
