# Stage 2 resume evidence

Use only statements you can explain and reproduce independently. These measurements describe verified local experiments. They do not represent production scale, users, revenue or SLAs.

## Data Engineer — strongest four bullets

| Achievement and measured result | Implementation and evidence | Limits and interview follow-up |
|---|---|---|
| Built a typed CSV-to-Parquet lab that preserved **110,578 MovieLens rows** across three codecs and reduced the Zstandard payload **77.59%** versus the recorded CSV. | Stage 2A `conversion.py`, `benchmark.py`. [Storage and parity evidence](../benchmark_results/stage2a5_analysis.md) | Historical one-thread Windows DuckDB run. How did bidirectional multiset comparison handle duplicates? |
| Orchestrated a seven-task Airflow pipeline over **100,836 ratings**, verifying **ten dbt models and 80 data tests** in disposable storage. | Stage 2C `movieverse_data_pipeline.py`, `pipeline_steps.py`. [Scheduler evidence](../benchmark_results/stage2c_evidence.md) | Local scheduler lab. How are path isolation and task retries verified? |
| Benchmarked Kafka offset commits on a **1,000-record historical fixture**, improving median durable throughput **22.0%** with ten-record commits versus per-record commits while keeping SQLite writes constant. | Stage 2D `benchmark_offsets.py`, `historical_benchmark.py`. [Per-run evidence](../benchmark_results/stage2d7_runtime.json) | Two trials per policy, one broker, no distributed atomic commit. What increased the replay window? |
| Reconciled **96 Spark CSV and Parquet actions** and verified a local checkpoint replay of **1,000 historical events totaling 3,669 stars**. | Stage 2E `parquet_benchmark.py`, `streaming.py`. [Spark evidence index](../benchmark_results/stage2e_evidence.md) | Local execution and graceful restart. How did the checkpoint prevent re-reading committed files? |

## ETL Developer

| Achievement and measured result | Implementation and evidence | Limits and interview follow-up |
|---|---|---|
| Verified transactional PostgreSQL ingestion across **81 local observations** with initial, identical and changed replay cases. Full initial load at batch 1,000 had a median **11.274 s** for 110,578 source rows. | Stage 1 `app/services/ingestion_service.py`, `scripts/benchmark_scenarios.py`. [Windows benchmark](../benchmark_results/stage1h_analysis.md) | Service-call timing, no server telemetry. Why are the cumulative visits larger than the distinct input dataset? |

## Analytics Engineer

| Achievement and measured result | Implementation and evidence | Limits and interview follow-up |
|---|---|---|
| Modeled a MovieLens dimensional dataset with **10 models and 80 data tests**, and verified incremental/full-refresh parity across six observations at **100,936 rows**. | Stage 2B fact, dimensions, bridge and `incremental_lab/`. [Dimensional checkpoint](../learning/stage2b_checkpoint.md) · [Incremental analysis](../benchmark_results/stage2b6_analysis.md) | The two rebuild strategies processed different timed input volumes. What keeps the rating fact free of genre fan-out? |

## ML Engineer

| Achievement and measured result | Implementation and evidence | Limits and interview follow-up |
|---|---|---|
| Established a reproducible typed ratings input by reconciling **100,836 ratings**, **610 users**, and a **353,083-star** total in an independent CSV scan and Spark. | Stage 2E `movielens.py`; Stage 1 manifest and quality checks. [DataFrame verification](../benchmarks.md#stage-2e-3-movielens-dataframe-verification) | Data quality evidence only. No model lift or deployment claim. How would you apply these checks before constructing a temporal split? |

## Forward Deployed Engineer

| Achievement and measured result | Implementation and evidence | Limits and interview follow-up |
|---|---|---|
| Built a failure-recovery demonstration with **21 notifications reconciled to 21 attempts across 24 task instances**, including recovery after interrupted output publication. | Stage 2C `movieverse_monitoring_lab.py` and `inspect_monitoring.py`. [Monitoring evidence](../benchmark_results/stage2c_evidence.md) | Eight local synthetic runs and local notifications. How would you communicate the difference between an attempt, a task instance and a run to a stakeholder? |
