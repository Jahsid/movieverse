# Stage 2D-7 MovieLens source baseline

The read-only source scan and independent `awk` aggregate both found 100,836 ratings, 100,836 unique user/movie keys, 610 distinct users, 9,742 available movies and 9,724 rated movies. The source had zero invalid movie references, a 0.5–5.0 rating range and a rating sum of 353,083. The Python scan validated every record. The logical source fingerprint hashes canonical rating rows in CSV order using normalized integers and one LF terminator per row.

| Source prefix | Expected rating sum | Logical source SHA-256 |
|---:|---:|---|
| 100 | 434 | `05c5dcca879862f4c6fb79a0704887f7022b67533a5de7f2dda1e074df3d14e5` |
| 1,000 | 3,669 | `f381f9592ea75790462814baf8216ce06e9b2343e96e59e937b1b885b48d4fd2` |
| 10,000 | 35,312 | `c0298f9ac388291ced4e1ced6dff0e3f8a2fa3d792fe96b3867f50dbd2bd7b03` |
| 100,836 | 353,083 | `5262626b44e203bef380f58b0c57c928858ad98819303a6afbbf8c5356131` |

Linux file-byte SHA-256 values were unchanged from the previous stage.

- `ratings.csv` — `80da8b3393dae325bbba5a31f291a6ba55d8d4f4396de3c456f2c1635b1b70e8`
- `movies.csv` — `c47b783f23eb304413307e1bb05335e427737da20ec8d3c0e96335567dd5f3dc`

These results describe the source validation. Broker metrics require a live run.
