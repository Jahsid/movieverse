# Stage 3B dataset and feature contracts

A dataset contract states which records are valid. A feature schema describes the values a model receives. Grain means what one row represents. Lineage traces each value to a source column, a transformation and the data available at the time. Versioning lets a later training run verify that it used the same rules and inputs. [Implementation](../experiments/ml_engineering/feature_contracts.py)

## Source and identity

| CSV | Physical storage | Logical columns and grain |
|---|---|---|
| Movies | UTF-8 CSV with a fixed ordered header | `movieId` positive int64 primary and natural key. `title` required nonblank text. `genres` nullable pipe-delimited text, represented by an empty field. |
| Ratings | UTF-8 CSV with a fixed ordered header | `userId` and `movieId` positive int64 natural and primary key pair. `movieId` references movies. `rating` required finite decimal from 0.5 to 5.0 in half-star steps, emitted as an exactly representable Python float. `timestamp` required nonnegative whole Unix seconds representable as UTC datetime. There is no separate users source. |

The parser rejects malformed CSV, bad headers or field counts, invalid identifiers and values, blank titles, duplicate keys and orphan ratings. Blank genres normalize to an explicit unclassified indicator. A missing trailing title year is null with a separate boolean. The parser reuses Stage 3A's strict CSV reader, source hash verification, chronological split and rating fingerprint format. No application or database session is loaded.

The full command pins the Linux bytes. Documented Windows CRLF files have different byte hashes. A small fixture verifies that LF and CRLF record terminators yield the same typed records. A different byte profile still requires explicit fingerprint review before use. Logical rating hashes use typed records in chronological order and logical movies use typed records ordered by movie ID. [Windows and Linux provenance](benchmark_results/stage2d_evidence.md)

The frozen cutoff instants are **2013-08-18 10:49:29 UTC** and **2016-03-22 08:26:11 UTC**. Whole equal-timestamp groups go to the later partition. The command checks the exact split counts and fingerprints against Stage 3A evidence. Unique source interaction IDs ensure no interaction appears in multiple splits. Both scoring windows use the same training snapshot. [Stage 3A evidence](benchmark_results/stage3a_baseline.md)

## Feature schema and temporal provenance

The generated manifest lists each field's type, source column, formula and nullability. The table grain determines the key and the availability rule.

| Table | Grain | Inputs and transformations | Availability and leakage |
|---|---|---|---|
| Users | One row per training-observed user | User ID from `userId`. Interaction count, population standard deviation, mean, min, max, positive count and proportion from training ratings. First and last observed UTC timestamps and cutoff-minus-last recency from timestamps. Sufficient history means at least five interactions. | All values are available for this evaluation from the frozen training cutoff onward. Unknown users have no row. Known short-history users have observed values and a false eligibility flag. |
| Movies | One row per catalog movie | Movie ID and training interaction count, mean, population variance, positive count and proportion, first and last UTC timestamps, and availability flag. | Training observations establish candidate eligibility from the cutoff. No observations yield zero counts, false availability and null mean, variance, proportion and timestamps. A singleton has zero population variance. |
| Metadata | One row per retrospective catalog movie | From `genres`, split pipes, trim, deduplicate and emit sorted active genre labels as sparse multi-label indicators. Blank and sentinel-only labels use the Stage 2B unclassified member. Parse a trailing parenthesized four-digit title year and record whether it is missing. | Raw IDs, derived labels and year describe the catalog as delivered. Historical availability is unverified, so the metadata remains separate from point-in-time inputs and never establishes candidate eligibility. |

A rating of at least four stars is positive. For two ratings of 3 and 5 at epochs 2 and 4 and a cutoff of 10, the user mean is 4, population standard deviation is 1, positive proportion is 1/2, and recency is six seconds. That recency remains referenced to the frozen cutoff in both windows.

`fit_snapshot` rejects events at or after the cutoff. `require_snapshot_use` checks that a consumer requests post-cutoff scoring. A model training on individual historical ratings must use aggregates computed strictly before each target time, or a separately verified temporally ordered out-of-fold design. Complete-training aggregates would include the target or other future events. Timestamp ties also require an availability rule. JSON exports provide entity snapshots, so later consumers must enforce the use contract before joining features. Matching the training and inference formulas, null handling and cutoff rules reduces training-serving skew.

## Cold-start interfaces

Known users have training history. Short-history users have fewer than five training ratings. Unknown users have no training row. Training-observed movies have at least one training rating. Unseen catalog movies have none, even if rated later. A movie unrated across the entire CSV can only be identified retrospectively and that classification is reserved for the audit. Stage 3A eligibility remains unchanged, including 69 cold and one short-history validation user and 106 cold and one short-history test user.

A future lookup interface can take user ID, movie ID and scoring time and return a feature reference, user state (`known`, `short_history`, `unknown`), movie state (`training_observed`, `catalog_only`, `unknown`) and explicit missing values. A downstream caller can use the states to decide whether to invoke an approved fallback. This stage adds no fallback ranking.

## Manifests and execution

The dataset manifest records source and logical hashes, contract version, schema, counts, quality checks, split settings and eligibility reconciliation. The feature manifest binds to the dataset manifest and training split by hash, with fit rules, UTC cutoff, per-field schema, feature counts, null counts and canonical entity fingerprints. The report envelope records Python and module provenance, timings and output sizes. Output paths and timing are excluded from feature hashes. Metadata and aggregate tables are hashed separately.

Python typed records and JSON were sufficient for this bounded run. DataFrames would be useful for larger tabular joins but are unnecessary here. CSV would require separate encoding rules for nulls and list indicators. Parquet would add an engine dependency to the baseline reproduction command. The CLI creates a fresh directory under `/tmp`, outside Git, with three feature JSON files and a manifest report.

```bash
PY=/usr/local/py-utils/venvs/pytest/bin/python
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 timeout 60s "$PY" -B -m pytest -p no:cacheprovider -q experiments/ml_engineering
timeout 60s "$PY" -B -m experiments.ml_engineering.feature_contracts --full
```

Confirm included allowance for a full run. The command prints the disposable output directory. Compare logical fingerprints, schema and split identifiers across runs. Check the output manifest before consuming features. A byte mismatch calls for reviewing the source and newline profile. A cutoff error indicates an invalid time join or an attempt to use a snapshot too early.

## Interview practice

- Why is a user mean a potential leak? A mean calculated through the end of training can include the interaction being predicted. Calculate the example mean using only evidence available before each rating.
- Why keep an availability flag alongside a null mean? A null can describe zero observations. A zero mean would look like a measured statistic. Add a fixture with a catalog-only item and a genuinely observed item.
- What do two hashes establish? A byte hash identifies file contents. A logical hash identifies the typed records under the specified schema and ordering. Convert a short fixture between LF and CRLF and verify both behaviors.
- Why is release year weak temporal evidence? It does not establish a catalog publication timestamp or user access. Implement a test showing a parsed year never makes an unrated movie a candidate.

## Separate Python 3.12 restoration assessment

`/usr/bin/python3.12` is 3.12.3 with system pip 24.0 and no ensurepip. If separately approved, create an unused ignored `.venv/` or fresh `/tmp` venv using `--without-pip` and target it via system pip `--python`. Resolve Linux wheels and hashes before installing. Use the historical Windows constraints as candidates. The direct set is `requirements.txt` plus migration tooling from `requirements-migrations.txt` including Alembic 1.20.1. Validate Linux tags for native packages and transitives such as NumPy, SciPy, pandas, scikit-learn, psycopg-binary, PyArrow, pydantic-core, and optional Uvicorn extras. Check Alembic/Mako/SQLAlchemy and FastAPI/Starlette/AnyIO/HTTPX compatibility, including a bounded standalone TestClient request before suite collection. Keep the resolver and install logs free of credentials.

Use SQLite fixtures and mocks, an unreachable loopback default, unset PostgreSQL opt-ins, and avoid launching the app or loaders. Budget estimate from the previous assessment is **150–350 MiB** download and **0.7–1.5 GiB** installed/scratch, subject to Linux wheel resolution. These are planning allowances. [Existing serving gate and safe suite command](stage2_reproducibility.md#linux-core-gate)

Separate approval prompt for a future turn: Approve restoring a pinned Linux Python 3.12 core and migration test environment within confirmed included Codespaces allowance, then running only SQLite/mock tests with PostgreSQL opt-ins disabled?

Stage 3C can consume the verified dataset contract, validate manifest hashes before fitting, train via a bounded offline entry point and compare reproducible prediction signatures. Any interaction-level feature joins need their own point-in-time tests. Serving integration remains gated on the intended Linux regression.

## Full-data verification

Two sequential materializations on Python 3.14.2 produced identical dataset and feature manifests and identical canonical bytes for all three feature tables. The report envelope includes variable run measurements. The frozen train, validation and test splits matched Stage 3A at 70,585, 10,083 and 20,168 interactions. An independent CSV scan and integer half-star aggregation verified all exported user and movie statistics against 70,585 training interactions totaling 247,439.5 stars. [Compact manifests and evidence](benchmark_results/stage3b_features.json)

| Table | Rows and unique keys | Missing values |
|---|---:|---|
| User features | 453 | None |
| Movie features | 9,742 | 2,686 each for mean, variance, positive proportion, first observed timestamp and last observed timestamp |
| Retrospective metadata | 9,742 | 13 release years |

There were 7,056 training-observed movies, 2,686 catalog movies without training observations and 18 movies without any observations in the full CSV. One training-observed user had fewer than five ratings. The metadata table had 34 unclassified genres and no availability or interaction count fields. The fixed Stage 3A eligibility remained 14 of 84 validation users and nine of 116 test users.

All 40 focused tests passed in 27.66 seconds. Negative tests reject timestamps at or after the training cutoff and use of the aggregate snapshot for interaction training. Separate fixtures change validation and test ratings and verify unchanged fitted tables.

| Run | Source validation (s) | Generation (s) | Feature validation (s) | Wall (s) | Sampled peak RSS (MiB) |
|---|---:|---:|---:|---:|---:|
| 1 | 1.591 | 0.489 | 0.086 | 2.988 | 66.23 |
| 2 | 1.152 | 0.434 | 0.078 | 1.865 | 66.59 |

The parent sampled child process VmRSS every 50 ms, under the 2 GiB investigation threshold. These observations include normal filesystem and scheduling variation. Each run emitted 161,245 bytes of user features, 2,411,163 bytes of movie features, 1,334,213 bytes of metadata and an 11,615-byte manifest report. The feature datasets stayed in disposable directories outside Git.
