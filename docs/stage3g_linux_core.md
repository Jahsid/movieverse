# Stage 3G-1 and 3G-2 Linux core gate

## Stage 3G-1 read-only preflight and resolution proposal

On December 9, 2026, the checkout was at `af4694a` and matched its recorded upstream. Linux x86-64 reports glibc 2.39. `/usr/bin/python3.12` reports 3.12.3 and supports `venv --without-pip`. `ensurepip` is absent. Distribution pip 24.0 supports `--python` to target an isolated environment. The preflight found two CPUs, 7,942 MiB RAM with 1,991 MiB available at the time of sampling, about 12 GiB free in the workspace and 39 GiB in scratch. Filesystem headroom does not establish included billing allowance. Both raw hashes matched.

Start from the existing 16 direct requirements, including `uvicorn[standard]` and `psycopg[binary]`, plus the declared migration dependency Alembic 1.20.1. Use the tested Windows pins as version candidates and evaluate dependency markers for Linux CPython 3.12. Select compatible, non-yanked wheels by the target interpreter's tags and save release-metadata SHA-256 values. This omits Windows-only Colorama and includes uvloop 0.23.0 from the previously observed Linux environment as the Uvicorn extra. The proposed set includes pip 24.0 for reproducible tooling. SQLAlchemy's optional async greenlet and Starlette's optional HTTPX2 are outside the current synchronous database and declared HTTPX test stack. [Core declarations](../requirements.txt) · [Migration declarations](../requirements-migrations.txt) · [Windows pins](../constraints-tested-py312-win.txt)

The read-only PyPI release-metadata walk checked version requirements and selected 64 wheels totaling **194,308,208 bytes (185.3 MiB)**. It used the declared direct requirements and closure of required transitives. These were selection-time metadata observations. The subsequent wheel-only resolution and installation are recorded below. The proposed documentation evidence is separate from dependency declarations. [All candidate versions, wheel names and SHA-256 values](benchmark_results/stage3g_linux312_proposal.json) · [Alembic wheel](https://pypi.org/project/alembic/1.20.1/) · [AnyIO wheel](https://pypi.org/project/anyio/4.16.0/) · [Starlette wheel](https://pypi.org/project/starlette/1.10.0/)

| Component | Proposed pin |
|---|---|
| ASGI and test client | FastAPI 0.165.0, Starlette 1.10.0, AnyIO 4.16.0, HTTPX 0.28.1 |
| Data model and database | Pydantic 2.14.4, pydantic-core 2.50.5, SQLAlchemy 2.1.9, Alembic 1.20.1, psycopg and psycopg-binary 3.3.9 |
| Scientific and UI | Streamlit 1.67.0, pandas 3.1.1, NumPy 2.5.5, SciPy 1.18.1, scikit-learn 1.9.1, PyArrow 26.0.1 |
| Testing and utilities | pytest 9.2.0, Uvicorn 0.54.0 with standard extras, Requests 2.34.2, Plotly 7.1.0, python-dotenv 1.2.4, python-multipart 0.0.34 |

Planning bounds are **0.7–1.5 GiB installed plus scratch**, including approximately **185.3 MiB** of wheel payload and transient unpacked content. The actual allocations, verified wheel payload and sampled RSS are recorded below. Plan for a single sequential resolver/download/install workflow and small test groups, with a 2 GiB process-RSS investigation threshold. Refresh available RAM and disk when execution is approved. Stop if package resolution changes scope or resource needs exceed the approved limits.

### Bounded execution after allowance confirmation

1. Create an owner-only `/tmp/movieverse-3g-*` root. Use `/usr/bin/python3.12 -m venv --without-pip "$lab/venv"` without system site packages. Export hashed wheel requirements from the proposal into that scratch directory. Target the isolated executable using the installed `/usr/bin/python3.12 -m pip --python "$lab/venv/bin/python"` tooling. Download only pinned binary wheels into a disposable wheelhouse, using SHA-256 verification. Verify selected wheel names and sizes, then resolve against that wheelhouse without network access. Install from the verified wheelhouse only. Record `pip check`, exact imports and versions, and `python -m alembic --version`. Preserve the current Python 3.14 and Stage 2 environments.
2. In a separate bounded Python process, run a minimal FastAPI instance with a deterministic endpoint and an async lifespan. Enter TestClient, verify startup, response code and exact JSON, exit the client, and verify cleanup. Use a fixed timeout and capture thread diagnostics on a stall. The historical Python 3.14 stall occurred in an AnyIO blocking portal. A successful new smoke test would verify the selected environment without isolating the historical cause.
3. Verify MovieVerse imports with an unreachable loopback `DATABASE_URL`, external opt-ins unset and without entering the application lifespan. Stage 3G-2 starts only after all 3G-1 checks pass.

## Stage 3G-2 intended regression

Static inspection estimates **168 pytest items** under `tests/` after expanding literal parametrizations. There are 17 cases in the Alembic-dependent migration module and 13 in the two benchmark modules that previously failed collection. This reconciles with the earlier 138-item Python 3.14 attempt. Three live PostgreSQL cases expect opt-in skips: one transaction case and two guarded migration variants. Collection, runtime skips, and subtest counts must still be measured. Root manual scripts and experiment suites are outside this core regression scope.

Use the established in-memory SQLite and mock fixtures. Start with a sanitized environment, set an unreachable loopback `DATABASE_URL`, unset `MOVIEVERSE_RUN_POSTGRES_INTEGRATION` and `MOVIEVERSE_TEST_DATABASE_URL`, and use an external-connection guard for the subprocess. The tests that temporarily set an opt-in exercise guards or mocks. Do not run PostgreSQL or a live server. Group bounded runs after collection into unit, data validation and ingestion, database and schema checks, recommendation, API/TestClient, health/readiness, and remaining frontend and benchmark mocks. Then run the complete `tests/` suite. Suggested invocation form:

```bash
timeout --kill-after=5s 90s env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$lab" \
  DATABASE_URL=postgresql+psycopg://127.0.0.1:1/unused \
  OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  "$lab/venv/bin/python" -B -m pytest -p no:cacheprovider -o faulthandler_timeout=15 -ra tests
```

Add collection or group selectors to that form as appropriate. The final run includes the entire `tests/` directory. Classify unexpected failures before continuing and retain diagnostic outcomes. [Test isolation and opt-ins](../tests/README.md) · [Shared fixtures](../tests/conftest.py)

## Artifact and endpoint compatibility

The existing artifact loader requires exact Python, numeric-library, and implementation metadata. The retained Stage 3E artifact records Python 3.14.2, so the current loader would reject it under Python 3.12 regardless of whether that environment can decode its numeric NPY arrays. NPY representation and SciPy CSR conventions cannot establish scikit-learn runtime compatibility or ranking parity. Stage 3F resolution invokes the same checks. The original manifest hash was verified read-only. A separate 3.12-compatible package would require approval and its own execution and artifact identities. [Loader validation](../experiments/ml_engineering/artifacts.py) · [Registry resolution](../experiments/ml_engineering/registry.py)

The serving lifespan queries all persisted ratings without a temporal cutoff, then fits brute-force cosine nearest neighbors over movie rows and user columns. The API takes a movie ID and `k` of 1–20 (default five), excludes the source item, and returns catalog-enriched neighbors in the estimator's order with four-decimal similarity values. It returns 503 for an unavailable model, 404 for an unknown catalog item when the model is ready, and an empty list for a known catalog movie without a model mapping. The route checks model readiness before movie lookup. `/health` reports static liveness, while `/ready` checks both database and model readiness. [Lifespan and health](../app/main.py) · [Route](../app/api/recommendations.py) · [Response contract](../app/schemas/recommendation.py) · [Service ordering](../app/services/recommendation_service.py) · [Estimator](../app/recommender/model.py)

Stage 3C uses a frozen temporal training split and ranks candidates for eligible users from history using popularity, seeded random, and cosine ranking. Its Stage 3E artifact reproduces those user-context rank signatures. A separately approved serving parity protocol should fit the legacy route and proposed loader against the same interaction population and catalog. Compare exact JSON and ordered neighbors for recorded movie requests across k limits, ties, self-exclusion, unrated and unknown items, and absent or unavailable models. Preserve health/readiness and exercise startup failure and rollback before changing serving. [Stage 3F readiness assessment](stage3f_registry.md#stage-3g-read-only-readiness-assessment)

## Learning checkpoint

The interpreter runs Python. A venv isolates package paths and may reuse the host interpreter. Direct dependencies are explicitly declared. Transitives follow package metadata and platform markers. Pinning fixes chosen versions and hash verification fixes distribution bytes. Wheel tags express ABI and platform compatibility. `pip check` verifies declared dependency consistency; runtime imports, the TestClient smoke, and application regression prove different things.

ASGI is the interface between the serving framework and its host. FastAPI uses Starlette, and TestClient drives its ASGI application in-process with HTTPX. A context manager exercises lifespan startup and shutdown. Test isolation replaces live services with in-memory SQLite and mocks. This covers application behavior under controlled conditions while PostgreSQL dialect checks still require approved PostgreSQL evidence. Training-serving skew is a difference in the data or computation used in training and live inference. Matching a rank signature for an offline task does not establish that the live endpoint uses the same task or data.

Independent exercises: inspect two wheel tags and explain which Linux interpreter accepts them; implement a toy ASGI lifespan and check both transitions; classify one test as unit, SQLite integration or PostgreSQL opt-in; trace one similar-item request and compare it with a Stage 3C ranking request. Personal mastery remains Not assessed.

## Observed installation and gate decision

The approved run created a private CPython 3.12.3 venv without system site packages or ensurepip. The distribution pip 24.0 targeted its interpreter. All 64 selected wheel filenames, sizes and SHA-256 values matched the proposal, and the offline pip resolver selected the same 64 versions from the wheelhouse. The hash-pinned, wheel-only installation succeeded without substitutions. Distribution metadata matched the proposal exactly. `pip check` passed. Alembic imported and the CLI reported **1.20.1**. Required application, numerical, UI and test modules imported under the isolated environment. MovieVerse imported with the loopback placeholder and without entering the application lifespan. [Exact installed versions and verification evidence](benchmark_results/stage3g_linux312_attempt.json)

| Observed phase | Wall time | Peak sampled process-group RSS |
|---|---:|---:|
| Wheel download | 15.589 s | 231.17 MiB |
| Offline resolver | 3.760 s | 94.89 MiB |
| Wheel installation | 11.930 s | 95.45 MiB |
| Required imports | 11.640 s | 275.17 MiB |
| Bounded TestClient smoke | 25.149 s | 55.42 MiB |

Verified wheel payload was **194,308,208 bytes (185.3 MiB)**. The wheelhouse allocated 194,437,120 bytes and the installed venv allocated **681,820,160 bytes (650.2 MiB)**. Total scratch allocation after verification was **877,211,648 bytes (836.6 MiB)**. Free space on the scratch filesystem moved from 42,323,374,080 to 41,384,411,136 bytes across the run; that filesystem-wide observation can include other activity. RSS is sampled process-group memory and can count shared pages in multiple processes. All observed resource values stayed within the approved limits.

**Stage 3G-1 remains blocked.** The minimal FastAPI TestClient process stalled while entering its lifespan context. At ten seconds the captured stack showed Starlette's `TestClient.__enter__` waiting on an AnyIO blocking-portal future, with the portal thread in the asyncio selector. The process returned no verified HTTP response or lifecycle cleanup observation. It was terminated with SIGTERM at the 25-second bound. There was no MovieVerse import in this smoke subprocess and no external connection. Starlette separately warned that HTTPX transport support is deprecated. The trace does not establish a dependency root cause or show that the deprecation caused the stall. Python 3.12 did not resolve the stall with this pin set.

**Stage 3G-2 was not started.** No actual core collection, pass, failure, skip, exclusion or subtest count exists for this run. The source estimate of 168 and expected PostgreSQL opt-in skips remain estimates. The Linux serving gate stays open.

The next proposed action is a separately approved, bounded diagnostic plan: isolate AnyIO portal startup and scheduling in this pinned environment, then try at most one targeted transport or dependency comparison if the diagnosis justifies it. Re-run the lifespan smoke before core collection. Stage 3G-3 and any artifact-based serving work remain pending the Linux gate and separate approval. The prior Stage 3E scratch package was unavailable at entry. Its verification evidence stayed unchanged and the artifact was not recreated.


## Stage 3G-1R bounded portal diagnosis

The original private Python 3.12.3 environment remained available and `pip check` passed. FastAPI 0.165.0, Starlette 1.10.0, HTTPX 0.28.1, HTTP Core 1.0.9, h11 0.16.0 and uvloop 0.23.0 were present under both interpreters. AnyIO was 4.16.0 in the isolated 3.12 environment and 4.15.1 in the ambient 3.14.2 environment. The probes used asyncio's default selector backend, a sanitized environment and a network audit guard. Default-context process limits showed no user process or virtual address cap, two logical CPUs, approximately 5.1 GiB available RAM, and 194 out of 9,522 cgroup PID slots in use. The default process reported seccomp filter mode. These observations do not expose the exact enforcement rule.

| Probe | Default context, Python 3.12 | Explicitly authorized comparison context, Python 3.12 |
|---|---|---|
| Plain thread and join | Passed | Earlier layer, no repeat |
| Minimal `asyncio.run` | Passed | Earlier layer, no repeat |
| Minimal `anyio.run` | Passed | Earlier layer, no repeat |
| Portal entry and exit with no submitted user task | Entered and started its worker, stalled on exit | Passed and joined worker |
| Portal submission | Stalled during submission; coroutine never started | Coroutine started, completed and returned; worker joined |
| Local Unix socket-pair send | Pair created; send returned EPERM | Send and receive passed |
| Stdlib cross-thread loop wakeup | Call returned a handle; callback never started | Callback ran and loop worker joined |
| TestClient request without lifespan context | Branch stopped at the lower-level failure | HTTP response passed |
| TestClient context entry and exit | Branch stopped at the lower-level failure | Entry and exit passed |
| Explicit TestClient lifespan with response | Original Stage 3G-1 attempt stalled on entry | Startup, response, shutdown and exit passed |
| HTTPX AsyncClient with ASGITransport | Request passed; lifecycle was outside this probe | No repeat |

The smallest reproducer, a local Unix `socketpair()` followed by `send(b"x")`, returned EPERM in the default context under Python 3.12 and 3.14. In the failing portal stack the main thread was waiting for the scheduling future, and the worker was still in the asyncio selector. A separate nonblocking debug probe logged EPERM directly inside CPython's selector self-pipe write. `call_soon_threadsafe` returned its handle even though the wakeup byte could not be sent. The same primitive, callback and portal tests passed in the authorized comparison context with the same 3.12 interpreter and pins. This establishes an execution-context restriction on the local wakeup path as the failure mechanism in the reproduced stall. No specific filtering rule or separate dependency incompatibility was established. Starlette, TestClient, app lifespan and MovieVerse are unnecessary for the smallest reproducer. [AnyIO thread and portal behavior](https://anyio.readthedocs.io/en/stable/threads.html) · [Python event-loop scheduling](https://docs.python.org/3.12/library/asyncio-eventloop.html#asyncio.loop.call_soon_threadsafe)

The installed Starlette metadata allows AnyIO 4.x and documents the HTTPX range in its extras. HTTPX2 is optional. The deprecation warning did not explain the stall. The asynchronous HTTPX transport result isolates in-process request handling without exercising the synchronous portal or lifespan; it is separate from the passing TestClient lifecycle check in the explicitly approved comparison context. [Starlette TestClient](https://starlette.dev/testclient/) · [HTTPX ASGI lifespan scope](https://www.python-httpx.org/advanced/transports/#asgi-startup-and-shutdown)

Sixteen measured probes took 25.844 seconds cumulatively, peaking at 40.13 MiB sampled process-group RSS. Each probe had a seven-second deadline with a stack dump after three seconds; timed-out groups were terminated and checked for residual descendants. The separate nonblocking debug probe exited cleanly under a five-second bound. No package or code changes were needed. [Compact diagnostic evidence](benchmark_results/stage3g1r_portal_diagnosis.json)

The bounded lifespan smoke requirement is verified in the authorized comparison context. The default sandbox still blocks the wakeup mechanism, so it cannot be used as-is for the core regression. The overall Linux compatibility gate remains open because Stage 3G-2 has not run. The minimal corrective action is separate approval for a bounded regression context that permits local Unix socket-pair I/O while retaining the external-network guard, SQLite/mocks and disabled PostgreSQL opt-ins. Preserve the pinned dependencies. No dependency comparison or reinstall is proposed for this reproduced failure.

## Stage 3G-2 authorized Linux regression

The existing Linux Python 3.12.3 venv matched all 64 installed pins, passed `pip check`, and reported Alembic 1.20.1. The approved command permitted local Unix socket-pair wakeups. An inherited process-local seccomp filter permitted Unix socket pairs, rejected IP sockets and native `connect`, and blocked `io_uring_setup`. The runner verified the allowed local send/receive, denied both IPv4 and IPv6 socket creation, and exercised the native connect denial and Python name-resolution guard. An empty inherited environment with a deliberately unreachable loopback database placeholder kept PostgreSQL opt-ins and external database configuration out of the process. A scratch wrapper also rejected psycopg connection entry points. Existing SQLite and mock fixtures provided the test dependencies. No external database or production service was contacted.

| Phase | Result | Wall time | Peak sampled process-group RSS |
|---|---|---:|---:|
| Minimal TestClient smoke | HTTP 200, expected JSON, lifespan startup and shutdown, clean process exit | 1.403 s | 53.24 MiB |
| Core collection | 168 items, matching the static estimate | 11.006 s | 257.01 MiB |
| Entire `tests/` regression | **165 passed, 3 skipped, 0 failed, 0 errors** | 20.472 s | 380.26 MiB |

Collection and regression took 1.23 s and 10.01 s as reported by pytest itself. The wrapper timings include startup, imports and teardown. No tests were deliberately excluded and no subtests were reported. Collection and execution each reported one Starlette warning about deprecation of HTTPX in TestClient in favor of HTTPX2. The only regression skips were the guarded fresh and legacy PostgreSQL migration variants and the live PostgreSQL schema/transaction case. All three require explicit opt-in. The Alembic-backed migration and schema checks, guarded benchmark modules, ETL and ingestion validation, recommendation and API tests, frontend tests, health and readiness tests, and error contracts passed. Peak observed scratch allocation was 877,916,160 bytes (837.25 MiB). All three process groups exited cleanly within their original timeout and RSS bounds. [Exact counts, skip reasons, and measurements](benchmark_results/stage3g2_linux312_regression.json)

**The Linux Python 3.12 core regression gate passed for the pinned, isolated SQLite/mock environment in the authorized context.** Historical Windows evidence and live PostgreSQL compatibility have separate scopes. The default sandbox wakeup restriction identified in Stage 3G-1R still applies there. No dependency or source changes were needed for this result. Stage 3G serving work is still pending.

### Stage 3G-3 serving audit

The [read-only serving audit](stage3g3_serving_audit.md) records the current startup, HTTP and readiness contracts, compares the offline ranking and item-similarity paths, and proposes the isolated parity and benchmark protocol for Stage 3G-4. No additional regression or artifact verification ran. Stage 3G remains pending.

### Stage 3G-4 persistent restoration

The 64-wheel environment was restored privately under Git-ignored `.venv/core-py312`. Wheel and install verification passed. The retained environment allocated 682,336,256 bytes after removal of installation caches and downloaded wheels. The historical core regression was preserved without rerunning it. [Restoration and prototype runbook](stage3g4_item_artifact.md)

### Stage 3G-5 guarded endpoint checks

The original lifespan and both isolated model paths passed the [bounded service and HTTP suite](stage3g5_item_http_parity.md) with the existing pinned Linux environment and local-only TestClient execution. The historical core regression was preserved without rerunning it.

### Stage 3G-6 core rerun

After the narrow lifespan modification, all 165 required SQLite/mock tests passed. Three live PostgreSQL opt-in cases skipped, with the known Starlette warning. [Runbook and measured evidence](stage3g6_serving_integration.md)
