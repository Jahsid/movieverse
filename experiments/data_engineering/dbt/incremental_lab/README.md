# MovieVerse incremental dbt lab

Isolated dbt OSS v2 / DuckDB exercise. The canonical Stage 2B project and its source database are not targets of this project. Its profile uses a disposable database under the ignored `../output/` directory.

The fact grain is one `(user_id, movie_id)` pair. Incoming rows are an append-only ledger with a strictly ordered `ingestion_batch_sequence`; that sequence and `synthetic_ingested_at_utc` are generated experiment metadata, not MovieLens attributes. The highest accepted batch sequence is authoritative for corrections. Event timestamps are retained separately, so a late event with an older timestamp is still loaded. Missing keys mean no change; deletion requires an explicit tombstone contract and is not implemented.

The model uses dbt OSS v2 DuckDB `merge`, with a composite `unique_key`, a destination-side incremental predicate, schema-change failure, and deterministic latest-batch selection on full refresh. Before a batch is applied, run the singular contract test. A batch must have valid IDs, half-star ratings, valid movie references and at most one row per natural key in that batch. Failed runs are retried from the same ledger; the compatibility regression verifies that a failed merge leaves the prior relation unchanged.

Run the isolated capability tests from the repository root:

```powershell
experiments\data_engineering\dbt\.venv\Scripts\python.exe -m unittest experiments.data_engineering.dbt.incremental_lab.test_incremental_compatibility -v
```

The actual scenario runner and full-dataset comparison instructions will be recorded here after controlled verification. One DuckDB thread is used. No PostgreSQL connection is involved.
