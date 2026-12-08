# Stage 2E PySpark evidence index

| Stage | Verified outcome and provenance |
|---|---|
| 2E-2 installation and SparkSession | [Contemporary record](../benchmarks.md#stage-2e-2-pyspark-installation-and-live-smoke) preserves release checksum verification, installed size, startup, Python workers and shutdown. Original install and smoke scratch expired. Build elapsed time was estimated from filesystem timestamps and the download duration was not recorded. |
| 2E-3 MovieLens DataFrames | [Contemporary timings](../benchmarks.md#stage-2e-3-movielens-dataframe-verification) record the independent CSV comparison, two explicit Spark schemas, all 100,836 ratings and the invalid-record checks. Original scratch report expired. |
| 2E-4 analytical SQL and joins | [Contemporary per-query timings](../benchmarks.md#stage-2e-4-movielens-analytical-verification) preserve the 14 workload pairs and historical DuckDB provenance. Original scratch report expired. |
| 2E-2 to 2E-4 regression | [Sanitized extract](stage2e_regression_extract.json) cross-checks the original outcomes from separate live runs in the final 2E-7 suite. These timings belong to those reruns, with no replacement of earlier measurements. |
| 2E-5 optimization | [Sanitized original report](stage2e5_optimization.json) matches surviving launcher output. Contains pre-action and executed plans, result fingerprints, partition distributions, per-scenario timings, sampled RSS and available task metrics. |
| 2E-6 Parquet | [Sanitized original report](stage2e6_parquet.json) matches surviving launcher output. Contains all 96 observations, first versus repeated measurements, codecs, sizes, fingerprints, partition layout, selected scan plans and task metrics. |
| 2E-7 file streaming | [Sanitized original report](stage2e7_streaming.json) matches surviving launcher output. Contains immutable batch digests, nine query runs, per-batch durations and progress, state metrics, checkpoints and output sizes, watermark progression and graceful recovery checks. |

The closeout checked all three later reports against surviving scratch JSON, allowing only documented sanitization such as removal of instance IDs and truncation of excerpts. It verified workload counts, fingerprints and outcomes before deriving the summary. Earlier raw logs, download timings and exact allocation peaks were not reconstructed. No local filesystem paths, SQL credentials, raw replicas, launch logs, Parquet payloads, state directories or checkpoints are included.

In the final live suite, all **37 tests passed**, including six live integrations. The closeout itself ran **31 offline tests with six optional skips** in both the pinned interpreter and system Python. There was no fresh live run and no Linux application regression.

| Source | Linux SHA-256 |
|---|---|
| movies.csv | `c47b783f23eb304413307e1bb05335e427737da20ec8d3c0e96335567dd5f3dc` |
| ratings.csv | `80da8b3393dae325bbba5a31f291a6ba55d8d4f4396de3c456f2c1635b1b70e8` |

Historical Windows byte hashes remain separately documented in the [Stage 2D evidence index](stage2d_evidence.md). [Learning checkpoint](../learning/stage2e_checkpoint.md)
