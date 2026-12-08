# MovieVerse architecture and technology disposition after Stage 2

The serving application is a modular monolith. Streamlit calls FastAPI over HTTP. FastAPI routes delegate to services backed by SQLAlchemy and operational PostgreSQL. Alembic owns schema revisions. The guarded loader validates the revision, parses and validates CSVs, and calls the ingestion service for transactional batch upserts. App startup queries persisted ratings and builds a SciPy sparse item/user matrix and brute-force cosine KNN with scikit-learn. Similar-item predictions use the in-memory model. Content, hybrid and temporal evaluation remain offline capabilities. `/health` reports process liveness. `/ready` checks both PostgreSQL and the trained model.

```mermaid
flowchart LR
    CSV[MovieLens raw CSVs] --> Loader[Manual guarded Python ETL]
    Loader --> PG[(Operational PostgreSQL)]
    Migration[Alembic schema revisions] --> PG
    UI[Streamlit] --> API[FastAPI movies, watchlist, analytics and similar movies]
    API --> Services[Application services and SQLAlchemy]
    Services --> PG
    PG --> Startup[FastAPI lifespan reads ratings]
    Startup --> KNN[In-memory item KNN]
    KNN --> Services
    CSV --> Labs[Independent experiments with disposable outputs]
    Labs --> Batch[Parquet, DuckDB, dbt and Airflow]
    Labs --> Stream[Kafka and local PySpark file processing]
```

The lab branch of the diagram denotes separate reads and execution. Airflow's bounded pipeline invokes isolated transformation tools. Kafka learns event replay against a local SQLite sink. PySpark uses independent scratch data and a separate file-stream checkpoint, with no Kafka connector path executed. The serving process does not import or start any of these labs. Core `requirements.txt`, its Windows constraint snapshot and migration requirements were unchanged, and no Stage 2 lab dependency was added to the core stack. [Application overview](ARCHITECTURE_OVERVIEW.md) · [Acceptance evidence](../benchmark_results/stage2_evidence.md)

## Disposition

A means retain in core. B means retain as a verified isolated experiment. D means defer until a demonstrated requirement exists. Any selective promotion needs separate approval, with a clear use case, compatibility tests, resource headroom, recovery and an identified owner. No removal or promotion is proposed.

| Technology | Disposition | Current problem and MovieVerse use | Cost, maintenance and prerequisites |
|---|---|---|---|
| PostgreSQL | **A** | Operational relational integrity, concurrency and transactional movie, rating and watchlist storage | Required serving dependency. Needs an approved database target, credentials managed out of Git, backups and migration review. Stage 1 tested guarded local writes, without a production availability claim. |
| SQLAlchemy | **A** | Models, sessions, transactions and service queries; supports isolated SQLite tests | Embedded Python dependency. Maintain model/migration parity and verify both SQLite and the approved PostgreSQL dialect where applicable. |
| Alembic | **A** | Versioned operational schema changes and current-revision loader guard | Separate maintenance CLI dependency. Needs approved migration target, revision checks and rollback/backup review. No migration is initiated by the lab. |
| Python ETL | **A** | Read-only manifests and quality reports plus guarded CSV ingestion with replay handling | Existing disciplined default. Runs on one machine, needs verified source schemas and target identity for writes. Batch size and transaction behavior have local evidence. |
| Parquet | **B** | Typed columnar copies for reproducible offline scans | No persistent service. Requires scratch space and writer/codec parity. Promotion would need a defined analytical consumer and artifact lifecycle. |
| DuckDB | **B** | Embedded SQL engine for CSV/Parquet parity and dbt labs | Low service overhead. Use a pinned wheel, disposable database, and confirmed storage compatibility for adapters. |
| dbt | **B** | Versioned lineage, fact/dimension views, data tests and a separate incremental fact | Adds CLI, adapter and model maintenance. Needs readback, guarded target paths and an approved operational ownership model before wider use. |
| Airflow | **B** | Schedules and monitors isolated dependency chains and backfills | Scheduler and service processes add memory and maintenance. Verified local SQLite is for this lab. Deployment would need a supported metadata database, credentials, operational ownership and load/recovery tests. |
| Kafka | **B** | Event topics, consumer coordination, replay and crash recovery exercise | JVM broker, storage and operational state. This lab's single node has no broker redundancy. Production would need a real event source, retention, security, lag monitoring and tested recovery. |
| PySpark | **B** | DataFrame SQL, execution-plan exercises and format benchmarks | Paid infrastructure unnecessary for the local fixture. The pinned venv is about 492 MiB. JVM and Python add memory. Multi-node operation would require a separate use case and budgets. |
| Structured Streaming | **B** | Incremental file processing, watermarked windows, bounded deduplication and graceful checkpoint restart | Requires durable inputs, appropriate checkpoint/sink compatibility and state storage. Verified only in local bounded mode. |
| Kafka–Spark integration | **D** | Potential streaming transformation over durable Kafka topics | Connector JARs, concurrent services, verified Scala/client compatibility, offset reconciliation and delivery/rollback tests would be needed. The read-only assessment does not establish interoperability. |

The last 2B canonical DuckDB binary state was verified read-only after an unexplained earlier rewrite. The original bytes were unavailable. That evidence does not affect PostgreSQL serving architecture. [Stage 2B checkpoint](../learning/stage2b_checkpoint.md)
