# Stage 2B learning checkpoint — dbt and incremental ELT

**Scope:** implementation and verification evidence for the isolated dbt OSS / DuckDB lab. This records demonstrated repository behavior; it does not claim the learner has mastered each concept. Rebuild the exercises from a clean disposable directory and explain the trade-offs without relying on this note to assess mastery.

## Architecture and data flow

```mermaid
flowchart LR
  CSV[MovieLens raw CSV] --> Prep[Stage 2A typed validation and conversion]
  Prep --> Src[(Disposable DuckDB source tables)]
  Src -->|source()| Stg[stg_movies / stg_ratings views]
  Stg -->|ref()| Int[int_movie_ratings / int_movie_genre_tokens]
  Int --> Dims[dim_movies / dim_users / dim_date / dim_genres]
  Int --> Fact[fct_ratings]
  Stg --> Bridge[bridge_movie_genres]
  Dims --> Fact
  Dims --> Bridge
  Src -. tests .-> Quality[dbt data contracts]
  Stg -. manifest dependencies .-> Lineage[Lineage and dictionary]
  Int -. tests .-> Quality
  Fact -. tests .-> Quality
  Bridge -. tests .-> Quality
```

The existing raw CSVs remain canonical. `prepare_sources.py` reuses Stage 2A schema, quality, referential-integrity and logical-equality checks, then records hashes and typed fingerprints in a separate DuckDB file. dbt `source()` declares the prepared physical tables; `ref()` creates model-to-model DAG edges. Staging views normalize column names and types, preserve fields and add derived UTC/date context. Intermediate views make joins and genre tokenization explicit. Marts expose dimensions, a rating fact and a movie/genre bridge. The manifest records source/model/test dependencies; the generated Markdown dictionary and Mermaid graph are local fallbacks for the installed dbt documentation limitations.

The fact grain is one rating per `(user_id, movie_id)` natural key. Movie and user dimensions use source identifiers; date uses deterministic `YYYYMMDD`; no generated hash key or unavailable user attributes are invented. `bridge_movie_genres` models many-to-many membership. Joining ratings through that bridge fans out; genre totals overlap and must not be summed as disjoint categories. The bridge stays outside the base fact.

The incremental lab is a separate dbt project and disposable DuckDB lifecycle. It does not change the canonical ten-view project. Its input ledger includes synthetic `ingestion_batch_sequence` and `synthetic_ingested_at_utc` values, which are lab metadata rather than MovieLens fields. Batch sequence is the update authority; epoch and UTC timestamp remain event time. A larger batch sequence replaces the same composite key, including when its event timestamp is older. Same-batch replay is idempotent. Older sequences are no-ops. Missing rows mean no change; deletion requires a future explicit tombstone/CDC contract.

## Important files

| File | Responsibility |
|---|---|
| `experiments/data_engineering/dbt/prepare_sources.py` | Validates raw inputs and creates/reuses a manifest-checked, v1.4-compatible DuckDB source file. |
| `experiments/data_engineering/dbt/models/sources.yml` | Declares source relations and source contracts. |
| `models/staging/` | Row-level standardized views, preserving source grain and event timestamps. |
| `models/intermediate/` | Rating/movie join and deduplicated genre-token bridge input. |
| `models/dimensions/`, `models/facts/`, `models/bridges/` | Natural-key dimensions, rating fact and many-to-many genre bridge. |
| `experiments/data_engineering/dbt/tests/` | Generic and singular source/model quality, grain, relationship and reconciliation tests. |
| `generate_artifact_docs.py` | Builds local data dictionary and DAG from dbt manifest/run results and inspected schema. |
| `incremental_lab/models/facts/fct_incremental_ratings.sql` | Composite-key merge model with event-time preservation and batch precedence. |
| `incremental_lab/tests/assert_incremental_input_contract.sql` | Batch preflight for identifiers, rating domain, movie references and duplicate keys. |
| `incremental_lab/isolation.py` | Resolves paths and rejects canonical/outside-workspace/non-DuckDB targets before writing a profile. |
| `incremental_lab/test_incremental_compatibility.py` | Probes adapter strategies, predicates, replay, full refresh and failed-merge retry. |
| `incremental_lab/test_incremental_scenarios.py` | Exercises initial, changed, replayed, late, invalid, empty, stale and full-refresh-equivalent batches. |
| `incremental_lab/run_full_benchmark.py` | Prepares disposable full-data copies and records sequential timing/memory JSONL. |
| `incremental_lab/verify_canonical_build_copy.py` | Reprepares source data from raw inputs, copies the project, builds/tests it, and compares source/models to canonical read-only. |
| `docs/benchmark_results/stage2b6_incremental.jsonl` | Preserves the six measured strategy/repetition observations. |

## dbt concepts and model design

- **Source and model references:** `source('movielens', 'source_ratings')` names an external prepared table; `ref('stg_ratings')` names another dbt model. Both create dependency edges and allow dbt to order execution.
- **Staging and intermediate:** staging standardizes row-level records. Intermediate models isolate joins/normalization before analytical consumption. They are not a business mart by themselves.
- **Fact, dimension and grain:** a fact stores measurements at a precise grain. Dimensions provide descriptive context. The natural pair key asserts one current rating per user/movie; the source does not contain a historical change log.
- **Natural and surrogate keys:** natural MovieLens identifiers support direct reconciliation here. A warehouse-wide surrogate could decouple keys, but adds key generation and mapping without helping this compact single-source lab.
- **Star schema and bridge:** dimensions surround a fact. The genre bridge represents the multivalued movie-to-genre relation. The bridge's 22,084 memberships expand 100,836 ratings to more joined rows; aggregate totals per genre overlap.
- **Views and materialization:** canonical models are views because the source is compact and no serving workload justified duplicated tables. The incremental fact is materialized as a table because the lesson concerns persisted state across batches.
- **Generic and singular tests:** generic not-null, unique and relationships assertions are reused; singular SQL tests express domain rules and cross-model reconciliation. Python `unittest` checks harness behavior and that expected dbt failures occur on disposable corruptions.
- **Lineage and data contracts:** manifest edges support impact analysis. Schemas, nullability, grain, domains, relationships and source/fact equality are explicit contracts. Tests detect violations; they do not repair data.

## Incremental processing and recovery

- **Full refresh:** recomputes the target from the accepted ledger. It is the correctness oracle for the incremental table when both use identical precedence rules.
- **MERGE:** selected because it upserts matching composite keys and inserts new ones. Adapter probes verified dbt OSS v2 merge, composite `unique_key` and `incremental_predicates` on DuckDB 2.0.0 with v1.4-compatible database storage.
- **Append:** appropriate for immutable event logs, but a repeated batch can append duplicate keys unless a separate dedupe process exists.
- **Delete+insert:** verified as an alternative; it deletes matching target keys and inserts source rows, making extra writes for this small one-row-per-key model.
- **Event time and delivery order:** MovieLens epoch seconds describe rating events. They cannot safely serve as the only watermark because late events and historical corrections can arrive with old event times. The experiment's monotonic synthetic batch sequence establishes precedence; it is not a production CDC offset.
- **Deduplication and batch contract:** a batch may contain only one row per user/movie key. Duplicate keys, invalid/nonpositive IDs, invalid half-star ratings and missing movie references fail preflight before the model command. Sequence order is explicit; the model does not infer deletions from absent input.
- **Idempotency:** replay the same batch and compare exact target values; expected row classifications are inserted + updated + unchanged = attempted input rows. A later correction wins by sequence, not by event timestamp.
- **Failure and retry:** a negative preflight fails before writes. An injected merge SQL failure left the prior target intact; reapplying the same valid ledger batch succeeded. The input ledger remains the retry source.
- **Backfills:** this lab has no historical-source offset store or tombstones. A real backfill would need explicit version/precedence rules, bounded replay, duplicate handling, and full-refresh reconciliation.

## Storage compatibility and isolation incident

The dbt OSS ADBC DuckDB driver initially could not read a DuckDB 2.0.0 default-format file (reported header marker 999). DuckDB's documented `storage_compatibility_version='v1.4.0'` creates a `v1.4.0+` file that the installed adapter reads. The project uses that format without changing the core application or installing a second dbt distribution.

An earlier build invocation used the canonical project directory with a temporary profile and the canonical database's file hash changed. The previous run did not preserve a `dbt debug` path trace, so the exact target resolution is not conclusively known; no historical file state is being claimed or restored. The current canonical file hash, recorded before the Stage 2B-7 verification, was `D273ED0E91A14391D72AFB007595ABE909CC13510E35839C96B10FFFA9B44FBD`. The corrected verification prepared a new source database independently from the original CSVs and copied the dbt project into a temporary directory. `dbt debug` printed the exact temporary DB path; parse and build passed; the target was not the canonical path. Source schemas/fingerprints, all ten model schemas/counts/exact row signatures and normalized view definitions matched the canonical database. The canonical hash remained exactly the same before/after this verification. There is no pre-incident hash or backup, so this establishes present logical parity and safe future isolation, not historical byte-level restoration.

The runner's shared path guard rejects the canonical path (including normalized aliases), paths outside the designated temporary root, and non-`.duckdb` paths before profile creation. Unit tests cover these refusal paths. No database replacement is part of this lab.

The Stage 2B-7 copied-project rebuild passed 90/90 dbt nodes and read-only exact-value/schema/count/view-definition comparisons against canonical. Present canonical hash remained unchanged during verification; the historical rewrite remains unexplained because no prior hash or command-level target trace exists. Four isolation checks now cover path refusal and pre-profile protection. Final verification: 26 experiment unit tests passed; isolated core pytest passed 168 with 13 skipped, one existing warning and two subtests. Six expected dbt negative outcomes ran only against temporary corrupt fixtures.

## Measured local comparison

Three repetitions used a 101,036-row ledger: 100,836 original ratings plus a synthetic 200-row batch containing 100 corrections and 100 new late-arriving ratings. Both strategies yielded 100,936 rows and logical hash `d5d3fb134e718ce05fd1ebac8837c6465a3caf23c90d2d114a5c553064b62117`.

| Operation | Median CLI time (min–max) | Median model time (min–max) | Peak dbt CLI process memory median (min–max) |
|---|---:|---:|---:|
| Full refresh, full ledger | 4.559005s (4.439351–4.904103) | 0.394056s (0.241615–0.413275) | 5.145 MiB (5.141–5.156) |
| Incremental, 200-row batch after baseline | 3.901525s (3.695521–4.563656) | 0.179794s (0.168371–0.233542) | 5.148 MiB (5.145–5.367) |

The ranges overlap and the measured input sizes differ. These values do not establish a general speedup or production capacity. Working-set figures cover only the dbt CLI process, excluding the parent Python process and descendants; do not interpret them as total memory. The raw JSONL omits hardware identity, OS build and Python/adapter version fields, so the saved evidence does not prove those metadata independently.

## Known limitations and exercises

- No automatic data deletion, event log, production CDC, source freshness SLA, durable production offset store, or concurrent batch support.
- Full-refresh performance and incremental performance are measured on different input volumes but equivalent final state. Baseline-build time is excluded from incremental measurement.
- The memory sampler observes only the dbt CLI process. The three repetitions are sequential on one local machine with cache state not controlled as cold.
- Canonical source/views were logically reverified after the historical file-byte anomaly, but there is no original binary hash for exact historical restoration.
- This work shows implemented test evidence; personal mastery must be demonstrated separately by explaining and changing the models without copying them.

**Interview questions:** What is the grain of `fct_ratings`? Why not use event timestamp as the only incremental watermark? How do `source()` and `ref()` differ? Why can a genre join inflate sums? What makes a replay idempotent? How do merge and append differ? What does a tombstone solve? How do you reconcile incremental output against a full rebuild? What can a manifest establish about impact? Why is SQLite acceptable for local Airflow metadata but not its production backend?

**Independent exercises:** add a source schema-change fixture; implement an explicit soft-delete tombstone in a new isolated branch; simulate two corrections with identical batch IDs and define deterministic tie-breaking; compare merge and delete+insert on an identical dataset and starting state; write a fanout-safe genre aggregate; create a lineage impact report for one source column change; design a test that fails if a late record is filtered by event-time watermark.

**Evidence-based resume bullets:**

- Data Engineer: “Built an isolated dbt incremental fact over 100,836 MovieLens ratings; verified a 200-row correction/late-arrival batch, replay behavior and full-refresh equivalence at 100,936 output rows across three repetitions.”
- Software Engineer: “Added preflight validation and path guards around a local dbt/DuckDB experiment; verified duplicate, invalid-rating, orphan-key, merge-failure and retry cases without writing to the serving database.”

These describe a local learning experiment, not production service performance.
