# Stage 3H-3 targeted ML regression coverage

Implementation pending bounded execution and included Codespaces allowance confirmation. The accepted offline baseline is 112 cases. The core and serving contracts are unchanged.

## Coverage audit and test decisions

| Area and implementation | Assertions already present | Remaining gap, priority and cost | Decision |
|---|---|---|---|
| [Temporal evaluation](../experiments/ml_engineering/baseline.py), `temporal_split`, `Baselines.rankings`, `evaluate` | Global timestamp ties stay together across deterministic splits, late fitting data is rejected, training rankings survive held-out changes, seen items are excluded and cold/short-history users are counted. Empty input and an empty ranking for an eligible user are distinct existing fixtures. | High, low cost. A nonempty cohort can consist entirely of warm users with no reachable relevance. Treating them as eligible would call a ranker unnecessarily, skew macro metrics and conflate a zero rate with an undefined score. | Use one warm user with a previously seen positive, an out-of-catalog positive and an in-catalog below-threshold rating. Reject any ranking call and check exclusion, reachability, zero user/catalog coverage and undefined ranking metrics. Offline lane. |
| [Ranking metrics](../experiments/ml_engineering/baseline.py), `ranking_metrics` | Hand-calculated precision, recall, hit rate, MAP, MRR and NDCG already cover a short list, and tests reject duplicates, missing relevance and invalid k. Empty recommendations for eligible users produce zeros. | High, low cost. Existing worked example uses k beyond list length. A regression that accidentally counts relevant items outside k could inflate several reported scores. | Use one in-range hit and another just after the cutoff. Hand-check all six metrics, including MAP and NDCG normalization. Offline lane. |
| [Dataset and feature validation](../experiments/ml_engineering/feature_contracts.py) and [training](../experiments/ml_engineering/train.py), `verify_features` | Feature tests cover missing aggregates, zero-interaction movies, repeated identities, invalid fields and ratings, unseen movies, order independence, train-only aggregates and leakage from validation/test labels. Training tests reject a stale manifest digest and changed artifact payload. | High, low cost. A self-consistent changed feature manifest can pass the outer digest check while belonging to another dataset or training split. Removing either lineage comparison would let cross-snapshot features pass. | Alter each upstream provenance digest separately and recompute the outer manifest fingerprint. Keep the expected dataset/split binding unchanged. Require rejection before filesystem access. Offline lane. |
| [Training reproducibility](../experiments/ml_engineering/test_train.py), `sparse_training_matrix` and `model_signatures` | Asserts exact sparse matrix values and ordered IDs, equivalent reversed retrieval order, frozen configuration identity, changed split fingerprints, duplicate coordinates, timestamp/rating rejection and held-out isolation. Offline artifact and registry cases distinguish numeric state from provenance and package identity. | Direct nonpositive-ID defense in the lower-level matrix builder could receive a dedicated test. Lower priority because input loaders already exercise invalid identities. Cross-runtime numeric portability remains intentionally unverified. | Defer. No new ordering guarantees or algorithm changes. |
| [Artifact and registry](../experiments/ml_engineering/registry.py), `transition` | Trusted manifest/hash, raw numeric checksum, unsafe serialization, runtime, map and CSR rejection, parent/report lineage, approval requirements, stale revision, active or retired version checks and transaction interruption rollback. Existing rollback rejects an unactivated version. | High, low cost. An approved version previously active under another alias must not be eligible for rollback on the target alias. Removing alias scoping from the history query could change the target pointer. | Promote an approved artifact under a sibling alias, promote another under the target alias, attempt cross-alias rollback and check rejection, unchanged pointers/revision and the rejected event. Offline lane. |
| [Serving reliability](../experiments/ml_engineering/test_serving_reliability.py) and [startup](../experiments/ml_engineering/test_serving_startup.py) | Covers changed same-count populations, order independence, actual startup, unsupported/partial config, failed database readiness, partial publication, restored state and explicit restart rollback. | No high-priority duplicate local case identified. Live PostgreSQL equivalence, continuous freshness and deployment readiness remain separate. | Retain existing 88-pass synthetic serving evidence. No serving or core rerun required by these changes. |

## Verification plan and limits

The five new cases are in three files already selected by `offline-ml`. The proposed collection baseline is **117**, pending actual collection. No existing assertions, runner, dependency, model or serving code changed.

After allowance confirmation, run the four named test functions first, including both lineage parameters, through the existing local socket-pair, network and PostgreSQL guard. Use the runner's sanitized environment and report plugin with 60-second collection and 120-second execution limits. Then run `.venv/core-py312/bin/python -B scripts/test_runner.py offline-ml` once under the same authorization. The full lane uses 60/180-second collection/execution limits. Retain 128 MiB scratch and 2 GiB sampled RSS thresholds. Record all outcomes, including failures, without replacing prior 3H-2 reports. The fixtures already act as negative controls: they would detect accepting a rehashed manifest from the wrong population, invoking a ranker for unreachable relevance, counting a hit past k or borrowing another alias's history. Do not edit production behavior if a test fails.

## Independent practice and interview prompts

- Use `test_baseline.py` to construct a temporal boundary with a held-out item and explain how to test leakage without model training. Calculate the two-hit worked example and the new cutoff case manually. Compare undefined scores for an ineligible cohort with zeros for an eligible user and empty ranking.
- Build a tiny `test_feature_contracts.py` fixture with one zero-interaction movie. Explain why missing aggregates differ from zero and how changing the training split should alter provenance.
- Use `models_for` in `test_train.py` to reason about CSR state and permuted retrieval order. Explain which digest a changed model configuration affects and why ordering of logical coordinates matters.
- Follow `test_artifacts.py` through a corrupted disposable numeric payload. Contrast a checksum mismatch with a trusted manifest containing invalid internals. Use the new `test_registry.py` case to explain why prior activation must belong to the same alias.
- Use the guarded launcher in the [runner runbook](stage3h2_local_runner.md) with the exact node `experiments/ml_engineering/test_baseline.py::test_ranking_metrics_ignore_relevant_items_below_k` during an approved local run. Read selected, skipped, deselected and error fields separately in the result. Explain why a failure must propagate through the aggregate.

Personal mastery remains Not assessed. R01–R12 remain unchanged.

## Stage 3H-4 proposal

After 3H-3 acceptance and separate approval, consider one `.github/workflows/ml-regression.yml` with an initial manual-only trigger. Provision exact Linux x86-64 CPython 3.12.3 using the [64-wheel receipt](benchmark_results/stage3g_linux312_proposal.json) and 3.14.2 using the [19-wheel lock](stage3h2_offline_wheel_resolution.json). Use the documented wheel-only, hash-verified install procedures and preflight. Use separate core/synthetic subprocesses on a shared core setup and a distinct offline job. Call the existing runner lanes with no live database, full-data or lab opt-ins. Use a bounded hosted-runner socket-pair smoke and network/psycopg denial probes before pytest. Keep dependency acquisition outside the guarded test phase. Require read-only contents access, no secrets for test code, pinned actions, a hash-verified platform/runtime-specific wheel cache, explicit phase and job limits, and short retention for sanitized JSON and JUnit only. Confirm Actions allowance independently before any execution. No workflow exists as part of this milestone. [CI design](stage3h1_testing_ci_plan.md)

## Resumption preflight and exact selection

Static inspection at local HEAD and recorded upstream `7a6e2c5` on `feature/movieverse-platform-improvements` found the original five additions in the working tree. The initial index had no staged changes. The BI directory includes unverified BI-3 preparation alongside accepted BI-1/2 offline evidence. Leave all 34 files untouched. The digest of the sorted path and SHA-256 listing was `e99163ac8c1e0420fad4f445cc9837eb18afc07b1069433622c25450c51a6aba` from the repository root.

- Both raw CSV SHA-256 values matched HEAD. Movies began `c47b783f23eb3044` and ratings `80da8b3393dae325`.
- Both [3G serving manifests](stage3g_serving_closeout.md) matched their recorded SHA-256 identities. All ten numeric files matched their manifest names, byte sizes and SHA-256 values without loading a model.
- Both interpreters were executable with system-site inheritance disabled. The venv configuration and installed METADATA names and versions matched 3.12.3 with 64 core pins and 3.14.2 with 19 offline pins. These file checks are separate from runtime preflight and pip check.
- The original private 3H-2R offline report selected 17 baseline, 23 feature, 16 train, 22 ledger, 25 artifact and 9 registry cases. Expected counts are now 19, 23, 18, 22, 25 and 10 respectively. Require the 112 original node labels plus exactly the five focused labels, including both hashed parameter IDs. A count alone cannot exclude substitutions.

### Guarded focused reproduction

After confirming included allowance, run `.venv/core-py312/bin/python -B scripts/test_runner.py preflight` from the repository root. Require success. This inspects dependencies without executing core or serving tests. For the focused selection use the existing runner helpers below. The temporary node selection lives only in the launcher process. No change to the routine lane is needed.

```bash
.venv/core-py312/bin/python -B - <<'PY'
from pathlib import Path
import subprocess
import tempfile
from scripts import test_runner as r
from scripts.test_runner_plugin import node_label

lane = "offline-ml"
nodes = (
    "test_baseline.py::test_ranking_metrics_ignore_relevant_items_below_k",
    "test_baseline.py::test_warm_user_without_reachable_relevance_is_not_ranked",
    "test_train.py::test_rehashed_feature_manifest_must_bind_expected_population[wrong-dataset]",
    "test_train.py::test_rehashed_feature_manifest_must_bind_expected_population[wrong-training-split]",
    "test_registry.py::test_rollback_cannot_borrow_another_alias_history",
)
r.LANES[lane] = tuple(f"{r.ML}/{node}" for node in nodes)
labels = [node_label(node) for node in r.LANES[lane]]
root = Path(tempfile.mkdtemp(prefix="run-", dir=r.private_report_root()))
info = dict(lane="focused-3h3", selection=labels,
            revision=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip())
with tempfile.TemporaryDirectory(prefix="movieverse-ci-") as tmp:
    scratch = Path(tmp)
    env = r.clean_env(scratch)
    for name, limit in (("collect", 60), ("execute", 120)):
        path = scratch / f"{name}.json"
        phase = r.supervise(r.invocation(r.OFFLINE, lane, name == "collect"),
                            env | {"MOVIEVERSE_TEST_RESULT": str(path)}, scratch, limit)
        report = r.read_report(path)
        status = r.classify(lane, phase, report, labels if name == "execute" else None)
        if status == "passed" and (report["selected"] != labels or phase["returncode"]):
            status = "selection_or_exit_mismatch"
        info[name] = phase | {"report": report}
        info["status"] = status
        r.write_result(root, info)
        print(root.relative_to(r.ROOT), name, status, phase)
        if status != "passed":
            raise SystemExit(1)
PY
```

Only after focused success run `.venv/core-py312/bin/python -B scripts/test_runner.py offline-ml` once. Compare the selected and executed labels, JSON and JUnit, both guard markers and warning counts. Preserve the prior `run-k3jano4w` evidence. Stop on isolation failure rather than bypassing the socket-pair requirement.
