"""Bounded MovieVerse regression lanes. Network access is denied in test workers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import time
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
ML = "experiments/ml_engineering"
GUARD = ROOT / ML / "item_http_guard.py"
CORE = ROOT / ".venv/core-py312/bin/python"
OFFLINE = ROOT / ".venv/offline-ml-py314/bin/python"
OFFLINE_PINS = ROOT / "docs/stage3h2_offline_pins.json"
LANES = {
    "core": ("tests",),
    "offline-ml": tuple(f"{ML}/test_{name}.py" for name in
                        ("baseline", "feature_contracts", "train", "ledger", "artifacts", "registry")),
    "serving-synthetic": tuple(f"{ML}/test_{name}.py" for name in
                               ("item_artifact", "item_http_parity", "serving_startup",
                                "serving_reliability", "serving_rollback_benchmark")),
}
FULL_DATA = (f"{ML}/test_item_http_parity.py::test_full_http",
             f"{ML}/test_serving_startup.py::test_full_lifespan_integration")
CORE_SKIPS = {
    "tests/test_migration_baseline.py::test_guarded_local_baseline[fresh]",
    "tests/test_migration_baseline.py::test_guarded_local_baseline[legacy-adoption]",
    "tests/test_postgres_integration.py::test_local_postgres_schema_and_transactions",
}
DELEGATION = {
    "full-data": "docs/stage3g6_serving_integration.md",
    "postgres": "tests/README.md",
    "advanced-labs": "docs/stage3h1_testing_ci_plan.md",
}
RSS_LIMIT = 2 * 1024**3
SCRATCH_LIMIT = 128 * 1024**2
GUARD_OK = "GUARDS local socketpair passed; socket creation/native connect and psycopg entry points blocked"


def private_report_root():
    root = ROOT / ".venv/test-reports"
    if root.absolute() != root.resolve():
        raise ValueError("report root cannot traverse a symlink")
    ignored = subprocess.run(["git", "check-ignore", "-q", str(root.relative_to(ROOT))],
                             cwd=ROOT, check=False)
    if ignored.returncode != 0:
        raise ValueError("report root must be Git-ignored")
    root.mkdir(mode=0o700, exist_ok=True)
    info = root.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("report root must be an owner-private directory")
    return root


def clean_env(scratch):
    return {
        "PATH": "/usr/bin:/bin", "HOME": str(scratch), "TMPDIR": str(scratch),
        "DATABASE_URL": "sqlite://", "MOVIEVERSE_RUN_POSTGRES_INTEGRATION": "0",
        "PYTHON_DOTENV_DISABLED": "1",
        "MOVIEVERSE_HTTP_ARTIFACT_ROOT": str(scratch),
        "MOVIEVERSE_INTEGRATION_ROOT": str(scratch),
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTHONDONTWRITEBYTECODE": "1",
        "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
        "LC_ALL": "C.UTF-8",
    }


def dependency_probe(lane, interpreter, env):
    """Verify installed metadata without installing or importing application code."""
    if not interpreter.is_file() or not os.access(interpreter, os.X_OK):
        return {"status": "blocked_environment", "reason": "interpreter unavailable"}
    command = """import json,platform
from importlib.metadata import distributions
print(json.dumps([platform.python_implementation(), platform.python_version(),
 {d.metadata['Name'].lower().replace('_','-'): d.version for d in distributions()}]))"""
    try:
        output = subprocess.check_output([str(interpreter), "-I", "-B", "-c", command],
                                         env=env, cwd=ROOT, timeout=15, stderr=subprocess.DEVNULL)
        implementation, version, packages = json.loads(output)
        if lane == "offline-ml":
            expected = json.loads(OFFLINE_PINS.read_text())["packages"]
            required_version = "3.14.2"
            match = all(packages.get(name) == pin for name, pin in expected.items())
        else:
            receipt = ROOT / "docs/benchmark_results/stage3g_linux312_proposal.json"
            expected = {w["name"]: w["version"] for w in json.loads(receipt.read_text())["wheels"]}
            required_version = "3.12.3"
            match = packages == expected
        if implementation != "CPython" or version != required_version or not match:
            return {"status": "blocked_environment", "reason": "runtime or dependency pins differ"}
        subprocess.run([str(interpreter), "-I", "-B", "-m", "pip", "--disable-pip-version-check", "check"],
                       env=env, cwd=ROOT, timeout=30, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"status": "blocked_environment", "reason": "dependency metadata or pip check failed"}
    identity = hashlib.sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest()
    return {"status": "passed", "python": version, "dependency_sha256": identity,
            "verified_package_count": len(expected)}


def usage(process_group, scratch, old_aux):
    """Sample group resident pages and allocated private scratch on Linux."""
    rss = 0
    for entry in Path("/proc").iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            fields = (entry / "stat").read_text().rsplit(")", 1)[-1].split()
            if int(fields[2]) == process_group:
                rss += max(0, int(fields[21])) * os.sysconf("SC_PAGE_SIZE")
        except (OSError, ValueError, IndexError):
            continue
    aux = set(Path("/tmp").glob("movieverse-3[efg]*-*")) - old_aux
    allocated = 0
    for tree in (scratch, *aux):
        for path in (tree, *tree.rglob("*")):
            try:
                info = path.lstat()
                if info.st_uid == os.getuid():
                    allocated += info.st_blocks * 512
            except FileNotFoundError:
                pass
    return rss, allocated


def supervise(command, env, scratch, timeout):
    started = time.monotonic()
    peak_rss = peak_scratch = 0
    stopped = None
    old_aux = set(Path("/tmp").glob("movieverse-3[efg]*-*"))
    with tempfile.TemporaryFile(dir=scratch) as output:
        process = subprocess.Popen(command, cwd=ROOT, env=env, start_new_session=True,
                                   stdout=output, stderr=subprocess.STDOUT)
        try:
            while process.poll() is None:
                rss, space = usage(process.pid, scratch, old_aux)
                peak_rss, peak_scratch = max(peak_rss, rss), max(peak_scratch, space)
                if time.monotonic() - started >= timeout:
                    stopped = "timeout"
                elif rss >= RSS_LIMIT or space > SCRATCH_LIMIT:
                    stopped = "resource_limit"
                if stopped:
                    break
                time.sleep(0.1)
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=5)
        output.seek(0)
        # Keep only proof of the pre-test isolation probes, never raw test logs.
        guard_verified = GUARD_OK.encode() in output.read(16384)
    return {"status": stopped, "returncode": process.returncode,
            "timeout": stopped == "timeout", "seconds": time.monotonic() - started,
            "peak_group_rss_bytes": peak_rss, "peak_scratch_bytes": peak_scratch,
            "guard_verified": guard_verified}


def invocation(interpreter, lane, collecting=False):
    select = list(LANES[lane])
    excludes = [f"--deselect={node}" for node in FULL_DATA] if lane == "serving-synthetic" else []
    return [str(interpreter), "-B", str(GUARD), "-p", "no:cacheprovider",
            "-p", "scripts.test_runner_plugin", "-q", *(["--collect-only"] if collecting else []),
            *excludes, *select]


def classify(lane, phase, report, expected=None):
    if phase["status"]:
        return phase["status"]
    if not phase["guard_verified"]:
        return "isolation_failure"
    if report is None:
        return "failed" if phase["returncode"] else "incomplete_collection"
    if phase["returncode"] not in (0, 5) or report["collection_errors"]:
        return "failed"
    if report["collection_skips"]:
        return "unexpected_skip"
    collected = report["selected"]
    if not collected or len(set(collected)) != len(collected):
        return "incomplete_collection"
    exclusions = sorted(FULL_DATA) if lane == "serving-synthetic" else []
    if sorted(report["deselected"]) != exclusions:
        return "incomplete_collection"
    if expected is None:
        return "passed"
    outcomes = report["outcomes"]
    if collected != expected or set(outcomes) != set(collected):
        return "incomplete_collection"
    allowed = CORE_SKIPS if lane == "core" else set()
    skips = {node for node, outcome in outcomes.items() if outcome == "skipped"}
    if skips - allowed:
        return "unexpected_skip"
    return "passed" if skips == allowed and set(outcomes.values()) <= {"passed", "skipped"} else "failed"


def read_report(path):
    return json.loads(path.read_text()) if path.exists() else None


def run_lane(lane, interpreter, scratch):
    limits = {"collect": 60, "execute": 180}
    env = clean_env(scratch)
    result = {"lane": lane, "selection": LANES[lane], "environment": dependency_probe(lane, interpreter, env)}
    if result["environment"]["status"] != "passed":
        return result | {"status": "blocked_environment"}
    if lane != "offline-ml":
        smoke = supervise([str(interpreter), "-B", str(GUARD), "smoke"], env, scratch, 25)
        result["smoke"] = smoke
        if smoke["status"] or smoke["returncode"] or not smoke["guard_verified"]:
            return result | {"status": smoke["status"] or "isolation_failure"}
    for name, limit in limits.items():
        path = scratch / f"{name}.json"
        phase = supervise(invocation(interpreter, lane, name == "collect"),
                          env | {"MOVIEVERSE_TEST_RESULT": str(path)}, scratch, limit)
        raw = read_report(path)
        values = list(raw["outcomes"].values()) if raw else []
        result[name] = phase | {"report": raw, "counts": {
            "collected": len(raw["selected"]) + len(raw["deselected"]) if raw else None,
            "selected": len(raw["selected"]) if raw else None,
            "deselected": len(raw["deselected"]) if raw else None,
            "passed": values.count("passed"), "failed": values.count("failed"),
            "skipped": values.count("skipped"),
            "errors": values.count("error") + (raw["collection_errors"] if raw else 0),
            "warnings": raw["warnings"] if raw else None,
        }}
        expected = result["collect"]["report"]["selected"] if name == "execute" else None
        outcome = classify(lane, phase, raw, expected)
        if outcome != "passed":
            return result | {"status": outcome}
    return result | {"status": "passed"}


def aggregate(results):
    return 0 if results and all(record["status"] == "passed" for record in results) else 1


def write_result(root, info):
    name = info["lane"]
    (root / f"{name}.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n")
    report = info.get("execute", {}).get("report")
    if report is None:
        return
    outcomes = report["outcomes"]
    counts = {name: list(outcomes.values()).count(name) for name in ("failed", "error", "skipped")}
    suite = ElementTree.Element("testsuite", name=name, tests=str(len(outcomes)),
                                failures=str(counts["failed"]), errors=str(counts["error"]),
                                skipped=str(counts["skipped"]))
    for node, outcome in sorted(outcomes.items()):
        case = ElementTree.SubElement(suite, "testcase", name=node)
        if outcome != "passed":
            ElementTree.SubElement(case, "failure" if outcome == "failed" else outcome)
    ElementTree.ElementTree(suite).write(root / f"{name}.xml", encoding="utf-8", xml_declaration=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lane", choices=["preflight", "routine", *LANES, *DELEGATION])
    parser.add_argument("--core-python", type=Path, default=CORE)
    parser.add_argument("--offline-python", type=Path, default=OFFLINE)
    args = parser.parse_args(argv)
    if args.lane in DELEGATION:
        parser.error(f"{args.lane} is deliberately outside this runner; use the separately approved procedure in {DELEGATION[args.lane]}")
    selected = LANES if args.lane in ("preflight", "routine") else (args.lane,)
    root = Path(tempfile.mkdtemp(prefix="run-", dir=private_report_root()))
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip()
    results = []
    for lane in selected:
        interpreter = (args.offline_python if lane == "offline-ml" else args.core_python).absolute()
        with tempfile.TemporaryDirectory(prefix="movieverse-ci-") as scratch:
            path = Path(scratch)
            try:
                info = ({"lane": lane} | dependency_probe(lane, interpreter, clean_env(path))
                        if args.lane == "preflight" else run_lane(lane, interpreter, path))
            except (OSError, ValueError, subprocess.SubprocessError):
                info = {"lane": lane, "status": "failed", "reason": "runner worker or reporting error"}
        info["revision"] = revision
        write_result(root, info)
        results.append(info)
        report = info.get("execute", {}).get("report") or {}
        selected_count = len(report.get("selected", []))
        counts = {key: list(report.get("outcomes", {}).values()).count(key)
                  for key in ("passed", "failed", "skipped", "error")}
        print(f"{lane}: {info['status']} (selected={selected_count}, {counts})")
    code = aggregate(results)
    (root / "summary.json").write_text(json.dumps({
        "status": "passed" if code == 0 else "failed", "revision": revision,
        "lanes": {r["lane"]: r["status"] for r in results},
    }, indent=2) + "\n")
    print(root.relative_to(ROOT))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
