# Stage 3E offline model artifacts

A model artifact preserves enough verified state to reproduce an inference result in a new process. Stage 3E packages the training-only sparse interaction matrix and ordered identifiers for the existing Stage 3C ranking adapter. It preserves the serving boundary and does not create a registry. [Artifact implementation](../experiments/ml_engineering/artifacts.py)

## Package and identity

| Member | Contents |
|---|---|
| `manifest.json` | Canonical JSON. Format version, array shape, nonzero count, model configuration, dataset/split/feature references, logical model identity and component hashes, source run ID/report SHA/revision, exact runtime and implementation fingerprints, expected ranking signatures, and file byte lengths and checksums. |
| `data.npy`, `indices.npy`, `indptr.npy` | Uncompressed NPY 1.0 arrays using little-endian float64 ratings and int32 CSR columns and row pointers. |
| `movies.npy`, `users.npy` | Uncompressed NPY 1.0 little-endian int64 entity mappings in strictly ascending order. |
| `contexts.json` | Ordered validation and test request user IDs captured by the frozen evaluator. It stores neither relevance labels nor held-out ratings. |

Training popularity counts come from CSR row lengths. The model identity carries their ordered signature and the loader verifies it. The loader reconstructs user histories, catalog ordering, and normalized sparse rows from the serialized CSR. It runs the existing rating-weighted cosine ranking, seeded random, and popularity methods. The artifact-only path does not query PostgreSQL or read raw CSVs. Fresh-process parity verifies rankings. The separate originating Stage 3C execution verifies evaluation metrics. Runtime reconstruction includes normalization, with no estimator fit required by this offline adapter.

The **model identity** checks configuration, input manifests, logical state and expected predictions. The **artifact identity** is the exact canonical manifest SHA-256, including file digests and source-run provenance. The **execution identity** identifies one originating training run. A fresh reconstruction is attributed to its own recorded report and source revision. Reusing Stage 3D validation rules provides a compatible lineage seam without modifying historical ledger records. [Ledger contract](stage3d_ledger.md)

## Validation and publication

Use a private owner-only directory created with `mktemp` under `/tmp/movieverse-3e-*`. The writer validates the source report, source runtime, and requests, stages the files on the same filesystem, validates the complete package and checks ranking parity before rename. Files and directories are synchronized and publication is serialized for cooperating writers. The final package path is derived from its manifest SHA-256. An existing destination is refused. A simulated interruption leaves no published package. An abrupt process exit could leave a hidden staging directory, which is outside the loadable namespace.

The loader requires the expected manifest and model fingerprints, checks exact file inventory and no-follow file opens, and checks bounded file lengths and SHA-256 values before interpreting arrays. It accepts only fixed numeric NPY types and exact one-dimensional shapes. It verifies payload lengths independently of the NPY header, rejects object data, and uses a numeric byte view without a pickle loader. File limits are 8 MiB for numeric arrays, 128 KiB for JSON, 100,000 IDs per dimension, and 500,000 nonzeros. The format uses individual uncompressed files, so archive extraction and expansion are outside the supported format. The loader validates CSR ordering, dimensions, uniqueness, half-star values, sum and logical fingerprints before rebuilding inference state.

SHA-256 supports integrity verification. A supplied digest must come from a trusted source to establish provenance. Exact Python, dependency and implementation compatibility is intentionally strict for this milestone. Cross-platform use and Linux Python 3.12 serving remain unverified. The data contains training interaction history and must remain out of Git.

## Reproduce in the existing environment

```bash
PY=/usr/local/py-utils/venvs/pytest/bin/python
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
timeout 90s "$PY" -B -m pytest -p no:cacheprovider -q experiments/ml_engineering
scratch=$(mktemp -d /tmp/movieverse-3e-XXXXXX)
timeout 60s "$PY" -B -m experiments.ml_engineering.artifacts --root "$scratch" build > "$scratch/build.json"
timeout 60s "$PY" -B -m experiments.ml_engineering.artifacts --root "$scratch" verify \
  --manifest-sha256 <trusted-artifact-sha256> --model-sha256 <trusted-model-sha256>
```

The full build requires confirmed allowance and one verified training reconstruction. Use `build --features <existing-stage-3b-scratch-path>` when verified disposable feature files remain. Otherwise the existing training pipeline regenerates Stage 3B feature artifacts in scratch, compares their checksums, and discards scratch feature copies after the build. Record the new originating report from the build output. Run verification in a new process and measure it separately. Use sequential execution with the 2 GiB sampled RSS investigation threshold.

## Learning and interview practice

- Draw the CSR arrays for a three-movie matrix. Explain which parts are required to recover user history and popularity.
- Change one numeric byte and show why the checksum gate rejects it. Then recompute the file checksum for a toy fixture and explain why trusted manifest and model fingerprints still matter.
- Explain why a NumPy object array is unsuitable for this format. Construct a small numeric header and check its declared shape against actual payload size before allocating.
- Explain the difference between atomic publication, an execution report, and model promotion. Design a later registry test that leaves the previous release active if validation fails.
- Compare timing scopes for deserialization, reconstruction, and inference. Explain why local artifact measurements alone cannot support a serving-startup acceleration claim.

## Verification status

All **103 focused tests passed**. Synthetic checks covered in-process publication and fresh-process inference, parity with both request partitions, corruption and re-signed invalid schema/state rejection, incompatible dependencies, unsafe paths and arrays, provenance mismatch, and simulated interrupted publication. The fresh-process test guarded CSV opens.

The three-interaction fixture produced **4,157 bytes** of artifact files. Serialization was 4.844 ms, writing 3.019 ms, integrity validation in the fresh process 11.589 ms, state loading 0.725 ms, runtime reconstruction 11.436 ms and recommendation generation 1.029 ms. Fresh-process wall time including imports was **1.767 s**, and peak sampled RSS was **184.46 MiB** for the fresh loader and **192.62 MiB** for synthetic publication. Scratch timings describe a fixture run. [Synthetic measurement record](benchmark_results/stage3e_artifacts_synthetic.json)

### Full MovieLens acceptance

Stage 3E passed one bounded reconstruction and one guarded fresh-process load. New run `70dfa52d29054658930e334056561737` produced the artifact at source revision `af4694a`, with the working training source hash recorded separately in its report. The original Stage 3C and Stage 3D records were preserved. Stage 3B scratch artifacts were regenerated and compared to the retained manifests before fitting. The originating run exactly matched the Stage 3C logical identity and evaluation record.

The published manifest and artifact identity are both `c7810b3a65bf52d90a48658c2034538065d466cfd84b55eb154267a286ce22aa`. All seven package members matched their expected inventory and lengths, and file SHA-256 values matched the manifest. The loader validated canonical CSR contents for **7,056 movies, 453 users, 70,585 interactions, and 247,439.5 stars**. It used 14 validation and nine test request IDs and reproduced both frozen ranking signatures. Python audit hooks rejected CSV/raw reads, socket connections or resolution, and database imports during the verification call. This call used no held-out labels. The separate reconstruction run performed the original frozen evaluation.

| File | Bytes | File | Bytes |
|---|---:|---|---:|
| data.npy | 564,808 | indices.npy | 282,468 |
| indptr.npy | 28,356 | movies.npy | 56,576 |
| users.npy | 3,752 | contexts.json | 114 |
| manifest.json | 3,447 | **Total** | **939,521** |

| Measurement | Observed |
|---|---:|
| Originating reconstruction pipeline through report assembly | 7.182 s |
| CSR construction / fitting and normalization during training | 0.237 s / 0.913 s |
| Serialization / artifact writing | 6.673 ms / 11.415 ms |
| Staged package validation and parity before publication | 302.419 ms |
| Fresh-process integrity verification / numeric state loading | 26.033 ms / 116.752 ms |
| Runtime reconstruction including normalization / recommendation generation | 43.257 ms / 191.947 ms |
| Fresh-process wall time / peak sampled RSS | 2.580 s / 191.04 MiB |
| Build process wall time / peak sampled RSS | 31.277 s / 258.32 MiB |

External process timings include startup and imports. Fresh-process reconstruction normalized the sparse state and rebuilt lookup structures. It did not fit a KNN estimator. Measurements are one bounded observation, with RSS sampled every 10 ms. They do not establish production startup performance. The previous 103 passing focused tests and negative-test evidence were retained without rerunning successful fault-injection cases. [Full verification record](benchmark_results/stage3e_artifacts_full.json)

Stage 3F can add a local artifact version catalog, explicit promotion checks and an atomic alias with rollback history, subject to separate approval. The Linux Python 3.12 serving gate remains open.
