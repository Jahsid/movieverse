# Stage 3A temporal baseline evidence

## Read-only source and split audit

The selected files matched the byte fingerprints in [the frozen protocol](../../experiments/ml_engineering/protocol.json). The current Linux CSV scan verified 100,836 valid ratings, 9,742 available movies and a rating sum of 353,083. The loader rejects duplicate user/movie keys, unknown movie references, nonpositive user IDs and ratings outside the half-star range from 0.5 to 5. It accounts for every valid interaction in the split.

| Split | Rows | Inclusive UTC range | Logical SHA-256 |
|---|---:|---|---|
| Train | 70,585 | 1996-03-29 18:36:55 to 2013-08-18 10:48:44 | `b7bf5d4647321d0a8f65543c1a39a6f6f07b7844da673873fcf9f0b65545bb51` |
| Validation | 10,083 | 2013-08-18 10:49:29 to 2016-03-22 08:26:02 | `94704c72d7eda89d7c63e8f890de464cda09fc63ead6aef0939fda72342aa86c` |
| Test | 20,168 | 2016-03-22 08:26:11 to 2018-09-24 14:27:30 | `dbf0a68926327bcc63ad8474da70a2e1599aa62f7103508a898445422e5a4b32` |

Fingerprints hash compact JSON arrays of typed `[user, movie, rating, epoch_seconds]` records ordered by timestamp, user and movie. Cutoff timestamps belong to the later partition.

The full snapshot has 610 users, 9,724 rated movies and 18 unrated movies. Users have 20–2,698 interactions each. Rated movies have 1–329 interactions each. The user-by-catalog interaction density is 1.697%. Chronological logical SHA-256 is `c55062e39f8482bab85765375d216e4803ff4b1c1796f98377a2fc3cf336a815`.

| Rating | 0.5 | 1 | 1.5 | 2 | 2.5 | 3 | 3.5 | 4 | 4.5 | 5 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Count | 1,370 | 2,811 | 1,791 | 7,551 | 5,550 | 20,047 | 13,136 | 26,818 | 8,551 | 13,211 |

The eligibility audit uses 453 training users and a 7,056-item training catalog. Validation has 14 eligible of 84 users, 69 cold users and one short-history user. Test has 9 eligible of 116 users, 106 cold users and one short-history user. There are 794 validation and 2,324 test positive interactions involving items absent from training, counted across all held-out users. A ranking comparison on this cohort describes a small, warm-user subset.

## Linux environment

The ambient Python 3.14.2 test environment passed `pip check`. Its model stack is pandas 3.1.2, NumPy 2.5.5, SciPy 1.18.1 and scikit-learn 1.9.1. The core check would use FastAPI 0.165.0, SQLAlchemy 2.1.9, psycopg and psycopg-binary 3.3.9, pytest 9.2.0 and HTTPX 0.28.1. The recorded Windows regression and intended Linux Python 3.12 gate retain separate provenance.

## Observed ranking results

All 17 focused tests passed. Two sequential full offline runs produced identical logical reports and ranking fingerprints. The report hash is `42a96362760d6d4c2c02dc7838be5abe0fa2c5cc7f1ec12b2e36703582212944`. Exact metrics, ranking hashes and runtime records are in the [machine-readable report](stage3a_baseline.json).

| Run | Load and audit (s) | Train including imports (s) | Validation (s) | Test (s) | Wall (s) | Peak sampled RSS (MiB) | OS RSS high-water mark (MiB) |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0.768 | 2.095 | 0.107 | 0.081 | 3.559 | 256.203 | 287.008 |
| 2 | 0.702 | 2.107 | 0.122 | 0.097 | 3.720 | 256.359 | 287.656 |

The parent sampled Linux process RSS every 50 ms. Sampling can miss short peaks. The OS high-water mark is recorded separately. Both observations stayed below the 2 GiB investigation threshold.

### Validation

14 of 84 users qualified (16.67%). Exclusions were 69 cold users, one short-history user, and zero users excluded for no reachable positives after the history checks.

| Model | K | Precision | Recall | Hit rate | NDCG | MAP | MRR | Catalog coverage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| popular | 5 | 0.0571 | 0.0059 | 0.2143 | 0.0758 | 0.0452 | 0.1786 | 0.0037 |
| popular | 10 | 0.0500 | 0.0794 | 0.2857 | 0.0839 | 0.0383 | 0.1905 | 0.0068 |
| popular | 20 | 0.0536 | 0.0971 | 0.5000 | 0.0858 | 0.0292 | 0.2070 | 0.0115 |
| random | 5 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0099 |
| random | 10 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0198 |
| random | 20 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0393 |
| knn | 5 | 0.1000 | 0.0169 | 0.3571 | 0.0961 | 0.0483 | 0.1845 | 0.0079 |
| knn | 10 | 0.0714 | 0.0198 | 0.3571 | 0.0785 | 0.0330 | 0.1845 | 0.0142 |
| knn | 20 | 0.0571 | 0.1157 | 0.5000 | 0.0907 | 0.0282 | 0.1960 | 0.0252 |

### Test

9 of 116 users qualified (7.76%). Exclusions were 106 cold users, one short-history user, and zero users excluded for no reachable positives after the history checks.

| Model | K | Precision | Recall | Hit rate | NDCG | MAP | MRR | Catalog coverage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| popular | 5 | 0.0667 | 0.0088 | 0.1111 | 0.0803 | 0.0667 | 0.1111 | 0.0045 |
| popular | 10 | 0.0556 | 0.0146 | 0.1111 | 0.0676 | 0.0459 | 0.1111 | 0.0081 |
| popular | 20 | 0.0500 | 0.0373 | 0.2222 | 0.0615 | 0.0307 | 0.1167 | 0.0153 |
| random | 5 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0064 |
| random | 10 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0128 |
| random | 20 | 0.0056 | 0.0030 | 0.1111 | 0.0040 | 0.0004 | 0.0079 | 0.0255 |
| knn | 5 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0062 |
| knn | 10 | 0.0111 | 0.0029 | 0.1111 | 0.0071 | 0.0011 | 0.0111 | 0.0111 |
| knn | 20 | 0.0222 | 0.0568 | 0.3333 | 0.0303 | 0.0056 | 0.0298 | 0.0203 |

On test at K=10, popularity had higher precision, recall, NDCG, MAP and MRR, and both models hit for one user. At K=20, cosine KNN reached more users and had higher recall, while popularity still had higher NDCG. These observations apply to nine eligible users.

## Linux core regression attempt

Executed with `/usr/local/py-utils/venvs/pytest/bin/python -B -m pytest -p no:cacheprovider -ra tests` under a sanitized environment. A disposable HOME was used with `PYTHONUSERBASE=/home/codespace/.local` to retain the existing installed user packages. The first attempt with a disposable HOME alone could not import pandas or FastAPI. The corrected run preserved the existing packages without installation. Numerical threads were capped at one. PostgreSQL opt-ins were unset. The shared fixture provides in-memory SQLite for database-backed tests and sets an unreachable loopback URL before app import.

| Run | Actual result |
|---|---|
| Full core suite | 138 items collected, two collection errors, one skip, one warning, and zero test bodies executed. Pytest reported 1.19 s. Wall time was 10.288 s. Both benchmark modules failed to import Alembic. |
| Core minus the two import-blocked modules | Collected 138 items with one collection skip. Stalled on the first analytics TestClient request and was interrupted. There was no final pytest summary. |
| Offline core diagnostic | 81 passed, eight failed, two skipped, one warning, no subtests reported. Pytest reported 1.87 s, with 6.785 s wall time. The selected modules were `tests/test_{benchmark_etl,evaluation,ingestion,loader_revision,manifest,migration_baseline,postgres_integration,quality_report,recommendations,recommender_quality}.py` with the same pytest arguments. |

All eight offline failures came from the loader revision guard requiring the missing Alembic dependency. Skips were the migration baseline and PostgreSQL opt-in. Starlette warned that HTTPX support in TestClient was deprecated. A stack trace showed the analytics test waiting in the AnyIO blocking portal. A minimal Starlette application with a single in-process request reproduced the stall without importing MovieVerse or accessing a database. The underlying compatibility cause was not isolated further.

Additional observed versions include Starlette 1.10.0, AnyIO 4.15.1, pydantic 2.14.4, Uvicorn 0.55.0, python-dotenv 1.2.4, python-multipart 0.0.34, requests 2.34.2, Streamlit 1.67.0 and Plotly 7.2.0. The intended Python 3.12 Linux serving compatibility gate remains open.
