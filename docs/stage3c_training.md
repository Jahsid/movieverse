# Stage 3C reproducible offline training

A training pipeline verifies inputs, prepares model state, runs inference and records results. MovieVerse's offline entry point reads the frozen Stage 3A protocol and Stage 3B manifests. It checks the source hashes, the complete split identities and cutoff, the training row count and sum, and all three Stage 3B feature artifact hashes before fitting. The feature files are verified for compatibility and remain unused by the baseline models. [Training implementation](../experiments/ml_engineering/train.py) · [Versioned configuration](../experiments/ml_engineering/training_config.json)

## Fitting and inference

The entry point builds a float64 movie-by-user CSR matrix directly with ascending movie and user IDs. Missing entries are implicit zeros and the original half-star ratings remain exactly representable. It verifies the nonzero count and looks up every source coordinate to reconcile values. Direct CSR construction avoids the dense pivot used in Stage 3A. The training size of 7,056 movies by 453 users would require 25,570,944 bytes for a dense float64 matrix, before overhead. The report measures actual CSR buffer bytes and the equivalent dense allocation. Cosine ranking uses one normalized sparse representation and a user profile vector. It avoids an all-movie similarity matrix.

The existing `MovieRecommender` initializes the brute-force cosine estimator. Fitting binds it to the training matrix, and the Stage 3A ranking adapter uses normalized vectors to score candidates. Popularity builds a deterministic interaction count from train rows. Random recommendation has no fitted parameters. It uses the frozen seed and user ID to sample unseen candidates reproducibly. Validation and test are passed only to the evaluator after fitting. No model parameter is selected using their results.

Precomputed Stage 3B aggregates summarize the whole training period. An interaction-level model would need strictly earlier features for each target, with explicit ties and point-in-time joins. Retrospective metadata has no verified historical availability. If serving is considered later, equivalent feature rules and numerical behavior would need testing to prevent training-serving skew.

## Lineage, exact comparison and reports

Training configuration separates input fingerprints and fitting parameters from evaluation and resource settings. Identity binds configuration, training inputs, model state and ranking fingerprints. The state hash covers sorted entity IDs, the canonical CSR shape and row pointers, column indices and integer half-star values, plus popularity counts in ranking order. Hashes use UTF-8 JSON with sorted keys, compact separators and finite values. Recommendation signatures reuse the Stage 3A rank lists and existing 12-decimal cosine score tie policy. The regression gate compares the complete validation and test results and ranking hashes exactly under this environment. No tolerance is used to accept changed ranking metrics.

A report records run ID, status, logical identity, source files and their hashes, Git revision, installed dependency versions, training counts, results and separate phase timings. Timings and paths are outside logical identity. Scratch data, failure reports and model state remain offline. A failure report keeps the error type and exits nonzero. Stage 3D can build a local experiment ledger around these reports, with separate review of retention, lineage queries, and comparison of only compatible inputs.

## Reproduce

Use the existing Python 3.14.2 environment. Models use one numerical thread. Run sequentially with a 60-second bound and monitor Linux process RSS against the 2 GiB investigation threshold. Feature regeneration is included when no existing scratch path is provided.

```bash
PY=/usr/local/py-utils/venvs/pytest/bin/python
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 timeout 60s "$PY" -B -m pytest -p no:cacheprovider -q experiments/ml_engineering
timeout 60s "$PY" -B -m experiments.ml_engineering.train --full
```

To reuse features, add `--features /tmp/<existing-stage3b-directory>` to the training command. The printed directory contains `training_report.json`. Compare `identity_sha256` and complete evaluation sections between runs. A feature-hash mismatch warrants rechecking the pinned manifest and artifact bytes. A regression mismatch warrants checking source, configuration and dependencies before inspecting rank differences.

## Interview practice

- Why hash sparse coordinates rather than a pickle? Logical values can remain identical when library-specific serialization changes. Reverse the source rows in a fixture and verify canonical CSR hashes.
- When does an evaluation result count as training leakage? Held-out labels leak when they influence learned state or tuning. Change held-out ratings and check that feature and model-state signatures stay constant.
- What does a deterministic random baseline establish? The same seed, population and ordering reproduce the same samples in this environment. Explain why changing Python versions can still matter.
- How can exact offline ranking still fail after deployment? Feature availability, dependency behavior and candidate construction can differ. Design a small parity check for the existing serving boundary.

## Verification status

All 56 focused tests passed in 1.60 seconds, including the existing 40. A synthetic fixture ran both training reports and verified matching model-state identity, predictions, and evaluation alongside different run IDs. Both retained full Stage 3B artifact sets passed manifest and feature-file fingerprint checks. Python 3.14.2 passed `pip check`. NumPy 2.5.5, pandas 3.1.2, SciPy 1.18.1, scikit-learn 1.9.1 and threadpoolctl 3.8.0 were present.

Two independent MovieLens processes reused separately verified Stage 3B artifact sets. Both matched all Stage 3A validation and test evaluation fields exactly, including rankings, metrics, and eligibility. An independent CSV scan rebuilt the ordered entity mappings, CSR row pointers, column indexes, half-star values, and popularity counts. All four state hashes matched.

The CSR matrix contained 7,056 movie rows and 453 user columns, with 70,585 nonzeros totaling 247,439.5 stars. Its three arrays occupied 875,248 bytes versus 25,570,944 bytes for the equivalent dense matrix. Both runs produced model identity `8560de8481c24c7252f4d19feb83cff371dacf2cac84c01abd5c830547e63e17`. The validation ranking fingerprint was `37cf3043a65571c21bd72ba0dd3129d04854e09872fd7e732ee04e61cd934a89` and the test fingerprint was `b88cc22f411ab9e30791d69d2a4489d935832f0d072ecbc6b1d7a55fee793ac4`. [Sanitized training evidence](benchmark_results/stage3c_training.json)

| Phase | Run 1 (s) | Run 2 (s) |
|---|---:|---:|
| Environment and imports | 1.476 | 1.395 |
| Dataset and manifest validation | 1.461 | 1.385 |
| Feature validation | 0.0044 | 0.0041 |
| CSR construction and reconciliation | 0.114 | 0.097 |
| Model initialization | 0.027 | 0.040 |
| KNN fitting and normalization | 0.011 | 0.012 |
| Recommendation generation | 0.140 | 0.153 |
| Evaluation excluding ranking | 0.023 | 0.025 |
| Report assembly | 0.039 | 0.042 |
| Total wall time including startup and output | 3.694 | 3.657 |

Peak sampled process RSS was 238.41 MiB and 237.36 MiB at 50 ms sampling, below the 2 GiB investigation threshold. Reports were 11,266 and 11,265 bytes, respectively. Per-phase values exclude wrapper startup and final report serialization where applicable. The report records OS RSS high-water marks separately. Exact reproducibility applies to this environment and the frozen warm-user cohort. The Linux Python 3.12 serving gate remains open.
