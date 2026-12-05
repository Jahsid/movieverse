"""Run-scoped orchestration of unchanged Stage 2A and Stage 2B commands."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

DATASETS = ("movies", "ratings")
FULL_HASHES = {
    "movies": "c47b783f23eb304413307e1bb05335e427737da20ec8d3c0e96335567dd5f3dc",
    "ratings": "80da8b3393dae325bbba5a31f291a6ba55d8d4f4396de3c456f2c1635b1b70e8",
}
FIXTURE = {
    "movies": (
        "movieId,title,genres\n10,Sample Comedy (2001),Comedy|Drama\n"
        "20,Sample Action (2010),Action\n30,Unrated Sample (2018),(no genres listed)\n"
    ),
    "ratings": (
        "userId,movieId,rating,timestamp\n1,10,4.5,1530000000\n"
        "1,20,2.5,1530086400\n2,10,5.0,1530172800\n"
    ),
}
FIXTURE_EXCLUSION = "assert_fact_expected_count"


def dataset_hashes(directory: Path) -> dict[str, str]:
    return {name: hashlib.sha256((directory / f"{name}.csv").read_bytes()).hexdigest()
            for name in DATASETS}


def scratch_path(root: Path, path: Path) -> Path:
    if root.parent != Path("/tmp") or not root.name.startswith("movieverse-pipeline-"):
        raise ValueError("Use a dedicated /tmp/movieverse-pipeline-* root")
    if not root.is_dir() or root.is_symlink() or not path.is_relative_to(root):
        raise ValueError("Path must be inside the lab")
    if path.resolve() != path:
        raise ValueError("Scratch path contains a symlink or traversal")
    return path


def executable(root: Path, environment: str, name: str) -> Path:
    if (environment, name) not in {("parquet", "python"), ("dbt", "python"), ("dbt", "dbt")}:
        raise ValueError("Unexpected executable")
    path = root / environment / "bin" / name
    scratch_path(root, path.parent)
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError(f"Missing lab executable: {path}")
    if path.is_symlink() and (name != "python" or path.resolve() != Path("/usr/bin/python3.12").resolve()):
        raise ValueError("Unexpected executable symlink")
    if not path.is_symlink():
        scratch_path(root, path)
    return path


def verified_dbt_target(output: str, database: Path) -> None:
    reported_paths = [
        line.strip().rstrip(",") for line in output.splitlines()
        if line.lstrip().startswith('"path":')
    ]
    if ("Debugging connection test: OK" not in output
            or reported_paths != [f'"path": {json.dumps(str(database))}']):
        raise ValueError("dbt debug did not confirm the exact disposable target")


def nodes(project: Path, prefix: str, count: int) -> list[str]:
    result = json.loads((project / "target/run_results.json").read_text())
    items = result["results"]
    if len(items) != count or any(
        node["status"] not in {"success", "pass"} or not node["unique_id"].startswith(prefix + ".")
        for node in items
    ):
        raise ValueError(f"Expected {count} successful {prefix} nodes")
    return sorted(node["unique_id"].split(".")[-1] for node in items)


class Pipeline:
    def __init__(self, root: Path, run_id: str, mode: str):
        if mode not in {"fixture", "full"}:
            raise ValueError("Unknown dataset selection")
        self.root = scratch_path(root, root)
        self.run = scratch_path(root, root / "runs" / hashlib.sha256(run_id.encode()).hexdigest())
        self.mode = mode
        self.code = self.run / "experiments/data_engineering"
        self.project = self.code / "dbt"
        self.database = self.project / "output/run.duckdb"
        self.source = self.run / ("data/raw" if mode == "full" else "fixture")
        self.parquet = self.code / "parquet_duckdb/output"
        self.logs = self.run / "logs"
        self.repo = Path((self.root / "repository.txt").read_text().strip()).resolve(strict=True)
        if not (self.repo / "AGENTS.md").is_file():
            raise ValueError("Expected MovieVerse repository")

    def run_command(self, label: str, command: list[str]) -> str:
        started = time.monotonic()
        result = subprocess.run(
            command, cwd=self.run, env={
                "HOME": str(scratch_path(self.root, self.root / "driver-home")),
                "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "TMPDIR": str(self.run / "tmp"),
                "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
            }, capture_output=True, text=True, timeout=75, check=False,
        )
        (self.logs / f"{label}.log").write_text(result.stdout + result.stderr)
        with (self.logs / "commands.jsonl").open("a") as handle:
            handle.write(json.dumps({"step": label, "seconds": time.monotonic() - started,
                                     "returncode": result.returncode}) + "\n")
        result.check_returncode()
        return result.stdout

    def dbt_command(self, action: str, *args: str) -> list[str]:
        if action not in {"debug", "parse", "run", "test"}:
            raise ValueError("Unexpected dbt command")
        return [str(executable(self.root, "dbt", "dbt")), action, *args,
                "--project-dir", str(self.project), "--profiles-dir", str(self.project),
                "--threads", "1"]

    def verify_source(self) -> dict:
        self.run.parent.mkdir(exist_ok=True)
        self.run.mkdir()
        for directory in (self.logs, self.run / "tmp", self.source, self.project, self.parquet):
            directory.mkdir(parents=True, exist_ok=True)
        original = self.repo / "experiments/data_engineering"
        shutil.copy2(original / "parquet_duckdb/conversion.py", self.parquet.parent)
        for name in ("prepare_sources.py", "dbt_project.yml"):
            shutil.copy2(original / "dbt" / name, self.project)
        for name in ("models", "tests"):
            shutil.copytree(original / "dbt" / name, self.project / name)
        if self.mode == "full":
            raw = self.repo / "data/raw"
            if dataset_hashes(raw) != FULL_HASHES:
                raise ValueError("Full dataset differs from approved Linux fingerprints")
            for name in DATASETS:
                shutil.copyfile(raw / f"{name}.csv", self.source / f"{name}.csv")
            expected = FULL_HASHES
        else:
            for name, contents in FIXTURE.items():
                (self.source / f"{name}.csv").write_text(contents, encoding="utf-8")
            expected = {name: hashlib.sha256(contents.encode()).hexdigest()
                        for name, contents in FIXTURE.items()}
        if dataset_hashes(self.source) != expected:
            raise ValueError("Run source failed integrity verification")
        return {"source_sha256": expected}

    def conversion(self, label: str, keep: bool, integrity: dict) -> dict:
        if dataset_hashes(self.source) != integrity["source_sha256"]:
            raise ValueError("Source changed after verification")
        command = [str(executable(self.root, "parquet", "python")), "-B",
                   str(self.parquet.parent / "conversion.py"), "--data-dir", str(self.source),
                   "--compression", "zstd"]
        if keep:
            command.extend(["--output-dir", str(scratch_path(self.root, self.parquet))])
        result = json.loads(self.run_command(label, command))
        if not result["raw_hashes_unchanged"] or result["final_source_sha256"] != integrity["source_sha256"]:
            raise ValueError("Source changed during conversion")
        counts = {name: result["source_files"][name]["row_count"] for name in DATASETS}
        return {"source_sha256": integrity["source_sha256"], "counts": counts,
                "parquet_bytes": result["compressions"]["zstd"]["total_parquet_bytes"]}

    def prepare(self, converted: dict) -> dict:
        database = scratch_path(self.root, self.database)
        if database.exists():
            raise FileExistsError("Run already has a DuckDB source database")
        command = [str(executable(self.root, "dbt", "python")), "-B",
                   str(self.project / "prepare_sources.py"), "--data-dir", str(self.source),
                   "--database", str(database)]
        result = json.loads(self.run_command("prepare", command))
        if (result["storage_version"] != "v1.4.0+" or result["source_sha256"] != converted["source_sha256"]
                or not result["validation_passed"]
                or any(result["counts"][name] != converted["counts"][name] for name in DATASETS)):
            raise ValueError("Prepared source differs from validated input")
        return {**converted, "counts": result["counts"], "logical_sha256": result["logical_sha256"],
                "storage_version": result["storage_version"]}

    def checked_project(self) -> None:
        database = scratch_path(self.root, self.database)
        profile = scratch_path(self.root, self.project / "profiles.yml")
        if not database.is_file() or database.stat().st_nlink != 1:
            raise ValueError("Expected a dedicated regular DuckDB file")
        contents = (
            "movieverse_dbt_lab:\n  target: local\n  outputs:\n    local:\n"
            f"      type: duckdb\n      path: {json.dumps(str(database))}\n"
            "      schema: main\n      threads: 1\n"
        )
        if profile.exists():
            if profile.read_text() != contents:
                raise ValueError("Disposable dbt profile was changed")
        else:
            with profile.open("x") as handle:
                handle.write(contents)
        verified_dbt_target(self.run_command("debug", self.dbt_command("debug")), database)

    def transform(self, prepared: dict) -> dict:
        self.checked_project()
        self.run_command("parse", self.dbt_command("parse"))
        self.run_command("models", self.dbt_command("run", "--generate-info-schema"))
        return {**prepared, "models": nodes(self.project, "model", 10)}

    def quality(self, transformed: dict) -> dict:
        self.checked_project()
        fixture_args = ("--exclude", FIXTURE_EXCLUSION) if self.mode == "fixture" else ()
        self.run_command("tests", self.dbt_command("test", *fixture_args))
        passed = nodes(self.project, "test", 79 if fixture_args else 80)
        return {**transformed, "tests": len(passed), "excluded_tests": list(fixture_args[1:])}

    def report(self, checked: dict) -> dict:
        if dataset_hashes(self.source) != checked["source_sha256"]:
            raise ValueError("Run inputs changed")
        if self.mode == "full" and dataset_hashes(self.repo / "data/raw") != FULL_HASHES:
            raise ValueError("Original MovieLens files changed")
        readback = [str(executable(self.root, "dbt", "python")), "-B",
                    str(Path(__file__).with_name("pipeline_readback.py")),
                    str(scratch_path(self.root, self.database)), *checked["models"]]
        counts = json.loads(self.run_command("readback", readback))
        if counts["counts"] != checked["counts"]:
            raise ValueError("Model readback differs from prepared sources")
        evidence = {**checked, "readback": counts, "database_bytes": self.database.stat().st_size}
        report = scratch_path(self.root, self.run / "report.json")
        with report.open("x") as handle:
            json.dump(evidence, handle, indent=2, sort_keys=True)
        return {"path": str(report), "counts": checked["counts"], "tests": checked["tests"]}
