# Stage 3G-6 opt-in artifact initialization

The default application initialization is still fitting from persisted ratings. The artifact option is a separate, explicit application configuration. Keep it disabled in operational environments until a separately approved release and data-population review. [Lifespan](../app/main.py) · [Standalone loader](../app/recommender/serving_artifact.py)

## Configuration

| Variable | Meaning |
|---|---|
| `MOVIEVERSE_MODEL_MODE` | Default `fit` when unset. Use `artifact` to require verified artifact initialization. Other values fail startup. |
| `MOVIEVERSE_ARTIFACT_ROOT` | In artifact mode only, absolute path to an owner-private directory containing `artifact-<trusted-sha256>`. The loader opens each directory component without following symlinks. |
| `MOVIEVERSE_ARTIFACT_SHA256` | In artifact mode only, a lowercase, 64-character SHA-256 from an independently trusted migration receipt. Do not calculate a new value from an untrusted package and treat it as trust. |

Fit mode follows the original rating query, training, exception handling and shutdown. In artifact mode the same startup session reads at most 500,001 tuples of user ID, movie ID and rating. The loader accepts up to 500,000 interactions and rejects invalid IDs, non-half-star values and duplicate keys. Canonical JSON orders tuples by numeric movie ID and then numeric user ID, with ratings converted to floats. The hash of the actual persisted snapshot must match the manifest. Identical row counts alone are insufficient. A successful match applies to startup only and does not establish synchronization after subsequent database writes.

Artifact validation binds the trusted digest to the dedicated item-similarity v2 contract and the existing numeric NPY format. It verifies the exact Python, package versions and source bytes of the standalone loader and recommender. It bounds headers, payloads and numeric dimensions and checks file inventory, type, checksums, mappings, CSR invariants and rating values. The artifact stores numeric state and has no pickle or arbitrary-object deserialization. After validation and population matching, the app fits the original cosine estimator from the restored CSR. Only then does it publish the trained model to `app.state`. This mode still reads the database at startup and still reconstructs the estimator. The application imports no offline experiment modules for either path.

Unsupported modes and incomplete configuration fail before opening a startup session. Artifact failures abort startup and report a sanitized initialization error. The lifespan closes any opened session and clears model state. Artifact mode does not fall back to fitting. Liveness and readiness routes and their response schemas remain unchanged. Readiness still requires both a database probe and a trained model.

**Explicit rollback:** set `MOVIEVERSE_MODEL_MODE=fit` or unset it and restart the process with the same approved database configuration. The default path ignores leftover artifact settings. Verify readiness and representative recommendation responses after restart. This is a configuration switch exercised in an isolated fixture. Hot switching, automated rollout and registry-driven rollback remain outside this milestone.

## Byte-preserving migration

The offline migration tool uses the unchanged Stage 3G-4 reader to verify the trusted parent, including its implementation hashes. The legacy files retain their original bytes. The application loader reuses the format and validation rules in a standalone module, since extracting the old helpers would invalidate the parent source fingerprint. The migration copies the five verified numeric NPY files byte for byte, writes a v2 manifest and checks array, mapping and dtype equality before the atomic rename. The new manifest binds the standalone loader and original model source. No rating matrix was rebuilt and no model was trained during migration.

The parent manifest is `830028f8ca975d4f6cd317a04fcfaf26c198c3b5a604409a7c69f4b680767089`. Its original fit execution remains `859939e2d6e145a491389fe14f210a62`. The new trusted manifest is `bfe9914f0bc43ce88a620dae440200b5dbb7676cf5d840cfc6e2b6b012bfd2d7`. The model-state hash `fefb846818ae6060ee619766ea8735b470639970f24ecdf4d1fd8937f81a2bd9` and interaction hash `6be3a77b63635b4c2e3641929e7d1c8e2d466a9d646ca471e0656f7f70439596` are unchanged. The publication has its own migration execution, UTC publication timestamp, base revision and working-source hashes. It is not another training run. Exact identities, payload digests and timings are in the receipt.

If separately authorized to perform a new migration, use the unchanged trusted parent and a new private destination. A new execution creates a distinct manifest digest.

```bash
umask 077
destination=$(mktemp -d /tmp/movieverse-serving-XXXXXX)
.venv/core-py312/bin/python -B -m experiments.ml_engineering.migrate_item_artifact \
  "$parent_private_root" "$trusted_parent_sha256" "$destination"
```

Independent fresh-process verification used the approved digest, compared the migrated payloads with the original bytes, and authenticated the retained reference predictions against their Stage 3G-4 digest. Raw CSV access, socket creation, network connects and SQLite connects were blocked in that verifier. The 96 frozen ordered results and rounded scores matched, including all 33 cutoff-tie observations. The maximum unrounded distance difference was zero with the predeclared absolute tolerance of 1e-12. This does not guarantee tie order outside the verified fixture and pinned runtime.

## Isolated reproduction and practice

Use the [guarded launcher and existing authorized Linux context](stage3g5_item_http_parity.md#reproduction-and-learning) with the pinned `.venv/core-py312` environment. Add `MOVIEVERSE_INTEGRATION_ROOT` and `MOVIEVERSE_INTEGRATION_SHA256` to the sanitized launcher environment for the verified migrated package. Use SQLite and keep PostgreSQL opt-ins disabled. Run the new tests at `experiments/ml_engineering/test_serving_startup.py` and the core suite in `tests/` in bounded sequential phases. The integration worker may read the committed CSVs to populate disposable SQLite. The artifact-only verifier has a separate raw-data guard.

Trace the startup session from rating query to population digest. Change one half-star while keeping row count unchanged and explain the rejection. Compare a training execution, an artifact migration and cosine estimator reconstruction. Rehearse switching from artifact to fit with a fresh isolated lifespan and show why an artifact-loaded model still reports unavailable readiness during a failed database probe. Personal mastery remains Not assessed.

## Stage 3G-7 proposal

The subsequent [Stage 3G-7 reliability suite](stage3g7_serving_reliability.md) verified fault handling and recovery on disposable copies. Inject read interruption, invalid permissions, lost storage and controlled estimator failures, and verify fail-closed startup and cleanup with no fallback. Exercise a successful restart after restoring service inputs. Preserve the validated package and health contracts. Expanding rollback, activating registry aliases, live PostgreSQL and production deployment remain separate work.

## Acceptance record

All five gates passed on December 10, 2026. The new **1,333,959-byte** package preserved all five numeric payloads and the original logical model state. The migration execution was `4ca727d496ac41c69b899000acdbb5c1`, with publication timestamp `2026-12-10T00:42:03.361693+00:00`. No training or CSV reconstruction occurred in migration. The fresh verifier loaded the new package without importing offline experiment modules.

The actual application lifespan on identical in-memory MovieLens SQLite fixtures matched **96/96** complete HTTP responses in both modes and reproduced the Stage 3G-5 response digest. There were 90 rated 200 responses, three unrated 200 responses and three unknown 404s per mode. The 76 mathematical tie-group and 33 cutoff-tie observations from the frozen selection retained exact ordered HTTP results in this environment. Both paths passed liveness, healthy and failed database readiness, session and model cleanup. An isolated synthetic restart explicitly switched from artifact mode back to `fit` and reproduced the prior responses.

The focused run passed 38 cases, followed by one passing full-data lifespan test. Of 40 collected cases, the Stage 3G-5 full-data injection test was deliberately retained as historical evidence to avoid another full fit. Its response digest was checked by the new full lifespan test. The focused result includes all 22 Stage 3G-4 cases, five Stage 3G-5 synthetic/lifecycle cases and 11 new startup cases. The negative cases cover mode and configuration rejection, missing and altered files, wrong contract, mismatched runtime, same-count rating mismatch and estimator reconstruction failure. Artifact failures released the startup session and made no fallback attempt.

The complete Linux core suite recorded **165 passed, three expected PostgreSQL skips, zero failures or errors, and no deliberate exclusions**. The skips were the two live migration variants and one live PostgreSQL integration case. Each pytest phase reported the existing Starlette HTTPX adapter deprecation. The isolated TestClient smoke passed using local socket pairs with native network connections and psycopg guarded. No live database or production service was contacted.

| Phase | Worker wall time | Peak sampled RSS |
|---|---:|---:|
| Migration | 6.069 s | 213,372 KiB |
| Fresh verifier | 6.529 s | 211,188 KiB |
| TestClient smoke | 1.294 s | 66,352 KiB |
| Focused collection | 8.402 s | 251,716 KiB |
| Focused suite | 15.989 s | 267,828 KiB |
| Full-data lifespan parity | 17.914 s | 503,740 KiB |
| Linux core regression | 19.007 s | 357,484 KiB |

The sampled run scratch maximum was **2,084,864 bytes**. The sampler covered the run directory and new legacy synthetic roots, excluding the retained parent and small synthetic v2 fixture directories. In the full worker, SQLite fixture preparation took 5.761 s. The measured lifespan entries took 0.802 s for fit and 0.778 s for artifact mode. These are single test observations and do not establish a production speedup. Both packages remain private disposable artifacts. No registry alias, deployment, external service or production activation was involved. [Compact receipt](benchmark_results/stage3g6_serving_integration.json)

For the verified persistent workspace package location and explicit A → B → A restart procedure, see the [Stage 3G-8 runbook](stage3g8_rollback_benchmark.md).

## Operator procedure

These commands are for a separately authorized local run against a reconciled disposable database. Closeout reviewed them without opening a database, starting a server or running migrations. Prefer the guarded SQLite/TestClient suite for isolated verification.

From the repository root activate the pinned environment. With `DATABASE_URL` securely set to the independently verified disposable target, run the default path explicitly.

```bash
source .venv/core-py312/bin/activate
python -B -m pip --disable-pip-version-check check
export MOVIEVERSE_MODEL_MODE=fit
unset MOVIEVERSE_ARTIFACT_ROOT MOVIEVERSE_ARTIFACT_SHA256
python -B -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

For an approved artifact-mode test, obtain the v2 digest from the trusted [migration and restoration evidence](benchmark_results/stage3g8_rollback_benchmark.json). Check that the private package's manifest and all payload hashes and sizes match that evidence. When a standalone validation is specifically approved, call `serving_artifact.load(root, trusted_digest)` in the raw-CSV- and network-guarded artifact-only context. This reconstructs the estimator. Actual startup additionally verifies the persisted interaction population.

```bash
export MOVIEVERSE_MODEL_MODE=artifact
export MOVIEVERSE_ARTIFACT_ROOT="$PWD/.venv/serving-artifacts"
export MOVIEVERSE_ARTIFACT_SHA256="${trusted_digest:?set the independently approved digest}"
python -B -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second shell inspect status codes and bodies.

```bash
curl --fail-with-body http://127.0.0.1:8000/health
curl --fail-with-body http://127.0.0.1:8000/ready
curl --fail-with-body 'http://127.0.0.1:8000/api/v1/recommendations/similar/49?k=5'
```

If startup aborts, the process may exit before an HTTP path can respond. Check mode and variables, owner-only directories and symlink boundaries, trusted inventory and payloads, exact runtime and source hashes, and the disposable rating-population digest. On a running process, readiness 503 indicates that the database or model check is unavailable. Keep diagnostic logs free of credentials and private rating data.

If files are missing or altered, restore an exact verified copy into a separate private root. Reconstruction and publication require separate approval. To roll back to a previous compatible standalone version, explicitly select its trusted digest and restart, then verify readiness and representative requests. Fit rollback uses the default-mode command above and an explicit restart. The opt-in never falls back automatically. Stop processes using disposable resources and confirm exact owned paths before removing approved files. Persistent workspace packages are not an independent backup. [Rollback](stage3g8_rollback_benchmark.md#restart-based-version-rollback) · [Fault and recovery checks](stage3g7_serving_reliability.md)
