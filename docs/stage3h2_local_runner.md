# Stage 3H-2 local regression runner

Stage 3H-2 passed local acceptance after isolated offline environment recovery. The application, lab environments and historical verification records remain outside this change.

## Commands and selections

From the repository root, use the persistent core interpreter as a launcher.

```bash
.venv/core-py312/bin/python -B scripts/test_runner.py preflight
.venv/core-py312/bin/python -B scripts/test_runner.py core
.venv/core-py312/bin/python -B scripts/test_runner.py offline-ml
.venv/core-py312/bin/python -B scripts/test_runner.py serving-synthetic
.venv/core-py312/bin/python -B scripts/test_runner.py routine
timeout --kill-after=5s 60s .venv/core-py312/bin/python -B -m unittest discover -s scripts/runner_tests
```

Use the supported, separately authorized TestClient execution context for the test lanes. The launcher accepts `--core-python` and `--offline-python` overrides for verified environments. The default offline environment is `.venv/offline-ml-py314/bin/python`. Preflight checks actual distribution metadata, CPython patch version and `pip check`. It neither provisions nor runs pytest.

| Lane | Exact boundary |
|---|---|
| Core | Complete `tests/` selection. Only the two named live migration variants and the live PostgreSQL transaction case are expected to skip. The retained baseline is 168 collected, 165 passed, three skipped. Report any new collection count with its actual scope after execution. |
| Offline ML | Six named modules for evaluation, features, training, ledger, offline artifacts and registry. These modules use synthetic fixtures and retained evidence for routine assertions. No full-data commands or serving modules are selected. Historical 112 passes are retained separately. |
| Synthetic serving | Five named item-artifact, HTTP, startup, reliability and rollback modules. Deselect `test_full_http` and `test_full_lifespan_integration` by node. Run aggregation correctness tests without starting benchmark workers. Worker opt-in roots point to disposable locations, with no dependency on `.venv/serving-artifacts`. |
| Routine | Core, offline ML and synthetic serving in separate sequential subprocess groups. It preserves every lane outcome and returns nonzero if any fail. |
| Explicit-only | `full-data`, `postgres` and `advanced-labs` return a usage error with the separately approved runbook. These workloads require their own prerequisites and confirmation. |

[Runner](../scripts/test_runner.py) · [Existing test inventory](stage3h1_testing_ci_plan.md)

## Isolation, limits and reports

The launcher gives the worker a minimal environment, turns off dotenv loading and PostgreSQL opt-ins, sets a SQLite import placeholder and uses one numerical thread. The existing local socket-pair and native deny probes plus guarded psycopg entry points run before collection and execution in every lane. The core and serving checks also require the bounded TestClient lifespan smoke. The default sandbox can deny socket-pair wakeups. An isolation failure is a failed lane, with no automatic sandbox change. [Guard](../experiments/ml_engineering/item_http_guard.py)

Limits are 25 seconds for smoke, 60 for each collection, 180 for each test execution and a separately bounded 60-second runner unittest invocation. The Linux supervisor samples process-group RSS and scratch at roughly 100 ms, investigating at 2 GiB RSS or above 128 MiB additional scratch. It kills the worker process group on timeout or resource breach. Because some historical fixtures create private directories directly under /tmp, the sampler also checks newly created matching stage scratch roots. Avoid concurrent MovieVerse workloads when measuring. If termination interrupts fixture cleanup, inspect only test-owned disposable outputs before removal.

Output is owner-private and Git-ignored at `.venv/test-reports/run-*/`. Lane JSON records revision, version and dependency identity, collected/selected/deselected nodes and counts, passed/failed/skipped/error/warning counts, worker durations, return codes, timeout and sampled resource values. Parameter IDs are hashed except for the two stable core live tags. Sanitized JUnit includes outcome labels without traceback, exception messages, warning text or captured output. Retain only approved reports. The aggregate summary references separate lane outcomes, without summing overlapping cases. A missing or invalid environment, missing isolation proof, timeout, unexpected skip, process failure or incomplete collection is non-success.

## Provisioning

**Core Linux x86-64.** [The Stage 3G wheel resolution](benchmark_results/stage3g_linux312_proposal.json) records the 64 exact versions, filenames, bytes and SHA-256 values. The previous verified download was 194,308,208 bytes and the installed venv retained about 651 MiB after cleanup. Provision only after separate network/install approval. Reuse CPython 3.12.3 and create an owner-private venv without pip as described in the [Linux runbook](stage3g_linux_core.md). Emit each recorded name/version/hash as a pip requirements line, acquire only those wheels in an isolated wheelhouse, verify the complete filename/size/SHA inventory against the receipt, then install with existing pip targeting the venv using `--no-index --only-binary=:all: --require-hashes --find-links`. Verify exact installed metadata and `pip check` before running the preflight. The Windows constraint snapshot is not a Linux resolution.

**Offline Linux x86-64, initial proposal.** [Proposed 3.14.2 pins](stage3h2_offline_pins.json) record the observed dependency closure, installed wheel tags and file bytes, plus separate runner tooling. The suite directly needs NumPy, pandas, SciPy, scikit-learn, threadpoolctl and pytest. The reused runner guard additionally imports psycopg, with psycopg-binary included to match the current native distribution. Pip supports the consistency probe. Standard-library SQLite handles transactional fixtures. The closure includes conditional Linux/Python 3.14 dependency selection and metadata such as joblib, narwhals and pytest support packages. It is a proposal from the working environment, with no verified downloadable filenames, byte sizes or SHA values located for this exact set. Installed files observed across the closure total approximately 360 MiB, excluding venv and allocation overhead. Reserve a provisional 100–250 MiB download and up to 700 MiB combined installed and scratch overhead for future planning only. Verify real wheel availability and bytes before authorizing restoration. Do not substitute core 3.12 numerical versions or alter exact artifact runtime requirements. Clean 3.14 install and hosted-runner results remain unverified.

## Learning and next boundary

1. Compare collection and execution node lists. Explain a PostgreSQL skip, explicit deselection and a missing collected case.
2. Parameterize a toy timeout test and show why an aggregate exit code must fail if any lane is blocked.
3. Write a disposable pytest fixture whose cleanup runs even after an assertion fails. Explain how process-group termination changes cleanup guarantees.
4. Compare a sanitized JUnit failure element with a raw pytest traceback. Identify which content would be unsafe to retain.
5. Convert one wheel receipt entry into a hash-pinned requirement and explain what installed metadata cannot tell you about the original wheel.
6. Explain how a future CI job calls the same launcher while keeping dependency acquisition outside the test network guard.

After allowance confirmation, run preflight, the focused runner suite and one execution of each routine lane. Report observed counts and resources before accepting 3H-2. Stage 3H-3 requires separate approval for additional ML regression contracts. No CI workflow is part of this milestone.

## Offline environment acceptance finding

The authorized verification found that the available CPython 3.14.2 pytest venv depends on the ambient user's package directory. With the runner's clean home and isolated metadata probe, 14 pinned packages were absent, including NumPy, pandas, SciPy, scikit-learn and both psycopg distributions. The unsanitized interpreter resolves these through its user site. A passing pip check for the remaining distributions does not establish the required ML environment. Offline preflight therefore failed closed before test collection. No offline tests or full-data ML workloads ran.

Proposed corrective action requires separate approval. Resolve the exact 3.14.2 wheel filenames, hashes and Linux ABI tags, approve a bounded acquisition and install into a private dedicated venv without ambient user-site dependencies. Verify the complete environment and rerun only the blocked offline lane. Keep the current clean environment, guards and artifact checks. This is separate from hosted CI provisioning.

## Initial bounded acceptance results

Preflight found matching 3.12.3 pins for core and serving and blocked offline ML. Seven runner-focused unit tests passed in 0.215 seconds. A separate bounded timeout probe confirmed the worker and child were terminated with no running descendant. The core and synthetic lanes ran once each. The offline command exited with blocked-environment status before spawning a test worker.

| Lane | Collected | Passed | Failed | Errors | Expected skips | Unexpected skips | Deselected | Worker warnings | Test wall | Sampled peak group RSS | Sampled peak scratch | Exit |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Core | 168 | 165 | 0 | 0 | 3 | 0 | 0 | 1 | 24.191 s | 376.242 MiB | 700,416 B | 0 |
| Offline ML | — | — | — | — | — | — | — | — | — | — | — | 1 · blocked |
| Synthetic serving | 90 | 88 | 0 | 0 | 0 | 0 | 2 | 1 | 22.106 s | 437.758 MiB | 2,142,208 B | 0 |

Core smoke and collection took 4.822 and 36.853 seconds. Serving smoke and collection took 1.533 and 10.108 seconds. The 168 core items matched the historical total and exactly the three named live PostgreSQL skips. The two full-data serving nodes were reported as deselections with no corresponding execution entries. Each collection also recorded one warning. Retained prior runs identify the existing Starlette HTTPX warning. The new sanitized reports omit warning text. All six 3.12 phases verified the process-local network and PostgreSQL probes. No workload accessed a live database or ran a full-data comparison.

Reports are private in `.venv/test-reports/run-2f40995z` (preflight), `run-bs_c0k13` (core), `run-eutplu50` (offline blocked) and `run-7mjglikg` (serving). JUnit counts matched lane JSON and the reports were checked for credential-like URLs, sensitive path patterns and raw payloads. The blocked lane emitted no JUnit file because it executed no tests. `acceptance-aggregate.json` was reconciled from the existing records using the runner's aggregate policy. It returned **1**, with core and serving passed and offline ML blocked. No routine rerun was needed. These are separate test scopes with overlapping test coverage.

This initial run left Stage 3H-2 incomplete. Stage 3H-2R subsequently recovered acceptance as documented below. For 3H-3, first review resulting lane coverage and then add targeted schema drift, held-out mutation or artifact rejection regressions only where evidence identifies an uncovered contract. Stage 3H-3 remains unstarted.

## Stage 3H-2R exact wheel metadata preflight

The available pytest venv uses base CPython 3.14.2 at `/usr/local/python/3.14.2/bin/python3.14`. A fresh user-site location inspection puts the numerical stack and psycopg in the ambient user's package directory. The clean environment and isolated metadata probe do not inherit it. Keep that isolation boundary.

The [PyPI resolution](stage3h2_offline_wheel_resolution.json) selects 19 compatible Linux x86-64 CPython 3.14.2 wheels, including transitive and runner tooling pins, without changing versions. It records filenames, ABI/platform tags, SHA-256 values, compressed sizes, trusted HTTPS sources and evaluated release requirements. Total expected acquisition is **81,350,828 bytes (77.6 MiB)**. Existing installation metadata lists 377,284,118 bytes of package files. Use 0.4–0.7 GiB as a provisional installed estimate, with actual allocation measured and capped at 1 GiB. The wheelhouse plus 0.7 GiB estimate fits the 1.25 GiB combined limit. At preflight the workspace had about 11 GiB free and scratch about 39 GiB. The proposed `.venv/offline-ml-py314` path is ignored and was absent.

This metadata preflight preceded the separate payload and clean installation verification documented below. After separate confirmation of included allowance, cap acquisition and installation at 300 seconds each. Use a private wheelhouse, verify each payload against the recorded filename, byte size and SHA-256, then create the venv from the base interpreter without system-site packages. Use an already available trusted pip to target the dedicated interpreter and install only from the verified wheelhouse with `--no-index --only-binary=:all: --require-hashes`. Verify the full installed closure, pip check and import origins in the sanitized environment before pointing the offline lane at the new interpreter. Remove only the temporary wheelhouse after verification. Keep the original failed acceptance record and reconcile a new aggregate from compatible retained core/serving reports and the new offline report. Do not rerun the successful lanes unless the corrective changes invalidate their evidence.

## Stage 3H-2R recovered local acceptance

All 19 filenames, sizes and SHA-256 values matched the [wheel lock](stage3h2_offline_wheel_resolution.json). Acquisition finished before offline installation. Linux x86-64 CPython 3.14.2 created the owner-private, Git-ignored `.venv/offline-ml-py314` with system-site and user-site inheritance disabled.

| Provisioning measure | Observed |
|---|---:|
| Acquisition wall time | 0.959 s |
| Verified wheel payload | 81,350,828 bytes |
| Allocated temporary wheelhouse | 81,391,616 bytes |
| Installation including venv creation | 47.558 s |
| Retained environment allocation | 409,849,856 bytes |
| Maximum sampled combined provisioning allocation | 491,270,144 bytes |

The install contained exactly the 19 pinned distributions. In the sanitized environment all 19 module imports resolved inside the venv, recovering all 14 previously missing pins. Compatible wheel tags and pip check passed. The temporary wheelhouse was removed. The runner's only implementation change was its offline interpreter default. All seven runner tests passed after the change. Final preflight validated all three selections without repeating core or serving regression.

The offline lane ran once, collecting and passing **112/112** with zero failures, errors, skips, deselections and warnings. Collection took 3.375 s. Execution took 13.503 s at 350,806,016 bytes peak sampled process-group RSS and 1,298,432 bytes peak sampled scratch. Both workers verified the isolation probes and exited zero. JSON and sanitized JUnit matched the selected count.

The recovered aggregate exited **0**, reconciling the offline result with retained core (165 passes and three expected skips) and serving (88 passes and two full-data deselections). The revision, unchanged selection and guard code, and dependency fingerprints matched. The original failed aggregate remains in `acceptance-aggregate.json`. The new private report is `.venv/test-reports/acceptance-recovered-3h2r.json` and offline outputs are under `.venv/test-reports/run-k3jano4w/`. This was an evidence reconciliation, with no fresh routine run.

### Reproduce provisioning after separate approval

Acquire the exact 19 wheels at the lock URLs into private scratch. Check the complete inventory, sizes and hashes before install. With a verified private wheelhouse, generate requirements from the lock and use an offline pip invocation as below.

```bash
umask 077
base_python=/usr/local/python/3.14.2/bin/python3.14
trusted_pip_python=/usr/local/py-utils/venvs/pytest/bin/python
target="$PWD/.venv/offline-ml-py314"
test ! -e "$target" && git check-ignore -q "$target/bin/python" || exit 1
"$base_python" -I -B -m venv --without-pip "$target"
python - <<'PY' > "$wheelhouse/requirements.txt"
from pathlib import Path
import json
lock = json.loads(Path("docs/stage3h2_offline_wheel_resolution.json").read_text())
for wheel in lock["wheels"]:
    print("{}=={} --hash=sha256:{}".format(wheel["name"], wheel["version"], wheel["sha256"]))
PY
"$trusted_pip_python" -I -B -m pip --python "$target/bin/python" install \
  --no-index --no-cache-dir --only-binary=:all: --require-hashes \
  --find-links "$wheelhouse" -r "$wheelhouse/requirements.txt"
"$target/bin/python" -I -B -m pip --disable-pip-version-check check
```

Apply the approved time, disk and acquisition limits to any repeat. After exact-version and sanitized import checks, remove only the temporary wheelhouse after verifying its owned private path. Preserve the lock, core environment and private serving packages. The clean install establishes local reproducibility in Codespaces. Hosted CI provisioning and runner compatibility remain unverified.

Stage 3H-2 is complete at local scope. Stage 3H-3 should identify gaps in the frozen evaluation, dataset, feature and artifact compatibility tests, then add targeted synthetic regressions under separate approval.
