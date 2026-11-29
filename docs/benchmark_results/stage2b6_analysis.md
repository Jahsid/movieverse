# Stage 2B-6 incremental versus full-refresh analysis

## Measurement scope

The preserved [six-record JSONL](stage2b6_incremental.jsonl) contains three sequential repetitions for each strategy. Each repetition used a new disposable DuckDB copy, one thread, and a generated ledger based on the full MovieLens source: 100,836 original ratings plus 200 batch-2 rows (100 corrections to existing pairs and 100 new late-arriving pairs), for 101,036 ledger rows. Both final targets contain 100,936 facts.

The full-refresh command resolved the complete two-batch ledger. The incremental timing covered applying only batch 2 after an initial 100,836-row baseline had been built outside the timed command. Thus the final states are equivalent, but measured input volumes differ substantially. Full-refresh insert/update/unchanged values are `null` in the raw results because the runner did not measure row-level DML counts for a table replacement; they must not be interpreted as zero. The incremental batch classifications were 100 inserted, 100 updated and 0 unchanged (200 total), verified by the generated fixture and the 100-row target growth.

All six runs produced 100,936 rows and identical logical SHA-256 `d5d3fb134e718ce05fd1ebac8837c6465a3caf23c90d2d114a5c553064b62117`. The three original CSV hashes embedded in every record match the verified baselines: movies `5a5f32dd9bb3797b8e728a1b98958789d2b13f294a69fdfbc5727f8a9611aa07`; ratings `aa289ca83157595d0df6aea1be6a4ded676ddc4385472e8313a8ed9805352646`.

## Timing and memory distributions

| Strategy | Metric | Median | Minimum | Maximum |
|---|---|---:|---:|---:|
| Full refresh | CLI wall time | 4.559005 s | 4.439351 s | 4.904103 s |
| Incremental | CLI wall time | 3.901525 s | 3.695521 s | 4.563656 s |
| Full refresh | dbt-reported model execution | 0.394056 s | 0.241615 s | 0.413275 s |
| Incremental | dbt-reported model execution | 0.179794 s | 0.168371 s | 0.233542 s |
| Full refresh | dbt CLI process peak working set | 5.145 MiB | 5.141 MiB | 5.156 MiB |
| Incremental | dbt CLI process peak working set | 5.148 MiB | 5.145 MiB | 5.367 MiB |

CLI wall time includes process startup, parsing, adapter connection and model work. `run_results.json` execution time is the dbt node's reported interval, not a separately controlled engine-only timer. CLI minus model time is not a pure startup measurement. The Windows memory value is the dbt CLI process's sampled peak working set; it excludes the Python harness and any child processes, so it is not whole-workflow or DuckDB total memory.

The JSONL stores the common run ID with distinct `(strategy, repetition)` pairs, exact timings, input/output counts, raw hash checks, target fingerprint, one-thread setting, and memory scope. It does not store Python version, OS build, hardware identity, or CLI/model process tree details. The execution used the already isolated Windows experiment environment; do not infer more precise hardware/software metadata from the observations than the records contain.

The CLI medians differ by about 0.66 seconds, while their ranges overlap. The incremental command applied 200 rows after its unmeasured baseline; full refresh resolved the entire 101,036-row ledger. These observations demonstrate expected work-volume differences for this controlled local workload, not a fair same-volume speed contest, a universal incremental speedup, or production capacity. No application default or architecture recommendation follows.

## Reproduction and isolation

From the repository root, with the existing isolated environment and validated source file:

```powershell
experiments\data_engineering\dbt\.venv\Scripts\python.exe -m experiments.data_engineering.dbt.incremental_lab.run_full_benchmark --repetitions 3
```

The runner prepares disposable databases beneath the ignored dbt output directory, places a copied dbt project beside each one, resolves an absolute local DuckDB profile, requires one thread, and removes PostgreSQL/URL environment variables from dbt subprocesses. The corrected path guard rejects the canonical file, path aliases, targets outside the temporary workspace, and non-DuckDB paths before writing a profile or opening a database. Each measurement line is flushed to JSONL; a successful run appends a completion record. No PostgreSQL or hosted database is used.

The measurement code was not rerun after JSONL persistence/metadata and path-guard changes. Review found these changes run outside the `perf_counter()` window and do not alter model SQL, batch generation, or the recorded strategy input scopes. They improve partial-result preservation and reject unsafe targets before the measured subprocess. Therefore the existing timing observations remain applicable; generated evidence is preserved rather than repeated.
