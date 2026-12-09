"""Local SQLite experiment ledger for Stage 3C reports."""
import argparse
import json
import math
import os
import re
import sqlite3
import sys
from contextlib import closing, contextmanager
from datetime import datetime, UTC
from pathlib import Path

from .baseline import digest

SCHEMA_VERSION = 1
APPLICATION_ID = 0x4D564D4C
PARTITIONS = ("validation", "test")
METRICS = {"precision", "recall", "hit_rate", "ndcg", "map", "mrr", "catalog_coverage"}
FINGERPRINTS = ("dataset_manifest_sha256", "training_split_sha256", "feature_manifest_sha256")
STATE_KEYS = {"users_sha256", "movies_sha256", "csr_sha256", "popularity_sha256"}
COHORT_KEYS = ("held_out_users", "evaluated_users", "exclusions", "unreachable_relevant_interactions")
MAX_REPORT_BYTES = 256 * 1024
SCHEMA = (
    """CREATE TABLE runs (
        run_id TEXT PRIMARY KEY NOT NULL,
        experiment_id TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('success', 'failure')),
        model_id TEXT, identity_sha256 TEXT, dataset_sha256 TEXT, training_sha256 TEXT,
        evaluation_sha256 TEXT, report_sha256 TEXT NOT NULL, stored_sha256 TEXT NOT NULL,
        started_utc TEXT, ended_utc TEXT, report_json TEXT NOT NULL
    )""",
    "CREATE INDEX runs_experiment ON runs(experiment_id, run_id)",
    "CREATE INDEX runs_model ON runs(model_id, run_id)",
    "CREATE INDEX runs_model_identity ON runs(identity_sha256, run_id)",
    "CREATE INDEX runs_dataset ON runs(dataset_sha256, run_id)",
    "CREATE INDEX runs_training ON runs(training_sha256, run_id)",
    "CREATE INDEX runs_evaluation ON runs(evaluation_sha256, run_id)",
)
FAILURE_CATEGORIES = (
    ("configuration", ("unsupported training configuration", "training configuration",
                       "invalid training input configuration", "unsupported resource configuration")),
    ("dataset_fingerprint", ("dataset manifest fingerprint", "source fingerprint", "split mismatch")),
    ("feature_integrity", ("users feature artifact", "movies feature artifact",
                           "metadata feature artifact", "feature manifest", "local feature manifest")),
    ("evaluation_regression", ("ranks, metrics or eligibility differ",)),
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fields(value, required, optional=()):
    require(isinstance(value, dict), "expected JSON object")
    require(set(required) <= value.keys() <= set(required) | set(optional),
            "missing or unsupported report fields")


def token(value, expression=r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}"):
    return isinstance(value, str) and re.fullmatch(expression, value) is not None


def fingerprint(value):
    require(token(value, r"[0-9a-f]{64}"), "invalid SHA-256 fingerprint")


def number(value, low=0, high=math.inf, *, integer=False):
    require(type(value) is int if integer else type(value) in (float, int), "invalid numeric type")
    require(low <= value <= high and value not in (math.inf, -math.inf), "numeric value out of range")


def utc_time(value):
    require(isinstance(value, str), "timestamp must be UTC ISO 8601")
    stamp = datetime.fromisoformat(value)
    require(stamp.tzinfo is not None and stamp.utcoffset() == UTC.utcoffset(stamp),
            "timestamp must be UTC ISO 8601")
    return stamp


def validate_runtime(runtime):
    fields(runtime, {"seconds", "total_before_write_seconds", "process_rss_high_water_kib"})
    number(runtime["total_before_write_seconds"])
    number(runtime["process_rss_high_water_kib"], integer=True)
    require(isinstance(runtime["seconds"], dict), "invalid phase timings")
    for phase, seconds in runtime["seconds"].items():
        require(token(phase), "invalid phase name")
        number(seconds, high=runtime["total_before_write_seconds"])
    require(sum(runtime["seconds"].values()) <= runtime["total_before_write_seconds"] + 1e-6,
            "phase times exceed elapsed time")


def validate_config(config):
    fields(config, {"version", "model", "inputs", "evaluation", "resources"})
    number(config["version"], 1, 1, integer=True)
    model = config["model"]
    fields(model, {"id", "implementation_version", "similarity", "algorithm", "knn_seeds",
                   "random_seed", "score_decimals"})
    require(all(token(model[k]) for k in ("id", "similarity", "algorithm")), "invalid model parameters")
    for key in ("implementation_version", "knn_seeds", "random_seed", "score_decimals"):
        number(model[key], 0 if key in ("random_seed", "score_decimals") else 1, integer=True)
    inputs = config["inputs"]
    fields(inputs, {*FINGERPRINTS, "training_rows", "training_rating_sum"})
    for key in FINGERPRINTS:
        fingerprint(inputs[key])
    number(inputs["training_rows"], 1, integer=True)
    number(inputs["training_rating_sum"], inputs["training_rows"] / 2, inputs["training_rows"] * 5)
    evaluation = config["evaluation"]
    fields(evaluation, {"candidate_policy", "cutoffs_utc", "k", "minimum_history", "relevant_rating"})
    require(isinstance(evaluation["candidate_policy"], str) and bool(evaluation["candidate_policy"].strip()),
            "invalid candidate policy")
    require(isinstance(evaluation["cutoffs_utc"], list) and len(evaluation["cutoffs_utc"]) == 2,
            "expected two UTC cutoffs")
    first, second = map(utc_time, evaluation["cutoffs_utc"])
    require(first < second, "invalid cutoff order")
    number(evaluation["minimum_history"], 1, integer=True)
    number(evaluation["relevant_rating"], .5, 5)
    require(evaluation["relevant_rating"] * 2 % 1 == 0, "invalid relevance half stars")
    cutoffs = evaluation["k"]
    require(isinstance(cutoffs, list) and bool(cutoffs), "missing ranking cutoffs")
    for k in cutoffs:
        number(k, 1, integer=True)
    require(cutoffs == sorted(set(cutoffs)), "ranking cutoffs must be unique and ordered")
    fields(config["resources"], {"numerical_threads", "timeout_seconds", "sampled_rss_limit_mib"})
    for value in config["resources"].values():
        number(value, 1, integer=True)


def validate_evaluation(results, config, predictions):
    fields(results, PARTITIONS)
    fields(predictions, PARTITIONS)
    expected_k = {str(k) for k in config["k"]}
    for name in PARTITIONS:
        section = results[name]
        fields(section, {*COHORT_KEYS, "user_coverage", "ranking_sha256", "models"})
        fingerprint(section["ranking_sha256"])
        require(predictions[name] == section["ranking_sha256"], "prediction signature mismatch")
        users, eligible = section["held_out_users"], section["evaluated_users"]
        number(users, integer=True)
        number(eligible, high=users, integer=True)
        fields(section["exclusions"], (), ("cold_user", "short_history", "no_reachable_relevance"))
        fields(section["unreachable_relevant_interactions"], (), ("cold_items", "seen_items"))
        for counts in (section["exclusions"], section["unreachable_relevant_interactions"]):
            for count in counts.values():
                number(count, integer=True)
        require(sum(section["exclusions"].values()) + eligible == users, "inconsistent cohort counts")
        coverage = section["user_coverage"]
        if users:
            number(coverage, high=1)
        require(coverage == (eligible / users if users else None), "inconsistent user coverage")
        models = section["models"]
        require(isinstance(models, dict) and models, "missing evaluated models")
        for model, measures in models.items():
            require(token(model), "invalid evaluated model name")
            fields(measures, expected_k)
            for values in measures.values():
                fields(values, METRICS)
                for metric, value in values.items():
                    if eligible or metric == "catalog_coverage":
                        number(value, high=1)
                        require(eligible or value == 0, "nonzero empty-cohort catalog coverage")
                    else:
                        require(value is None, "empty cohort metrics must be null")
    require(results["validation"]["models"].keys() == results["test"]["models"].keys(),
            "evaluation model sets differ by partition")


def validate_success(report):
    config = report["configuration"]
    validate_config(config)
    identity = report["identity"]
    fields(identity, {"configuration_sha256", "inputs", "model_state", "predictions"})
    require(identity["configuration_sha256"] == digest(config), "configuration fingerprint mismatch")
    require(identity["inputs"] == config["inputs"], "input provenance mismatch")
    fields(identity["model_state"], STATE_KEYS)
    for signature in identity["model_state"].values():
        fingerprint(signature)
    require(report["identity_sha256"] == digest(identity), "model identity fingerprint mismatch")
    fingerprint(report["stage3a_results_sha256"])
    validate_evaluation(report["evaluation"], config["evaluation"], identity["predictions"])
    training = report["training"]
    fields(training, {"shape_movie_by_user", "format", "nonzero", "rating_sum",
                      "csr_bytes", "dense_equivalent_bytes", "features_consumed"})
    shape = training["shape_movie_by_user"]
    require(training["format"] == "csr" and isinstance(shape, list) and len(shape) == 2,
            "invalid interaction representation")
    for dim in shape:
        number(dim, 1, integer=True)
    number(training["nonzero"], 1, shape[0] * shape[1], integer=True)
    number(training["rating_sum"], .5 * training["nonzero"], 5 * training["nonzero"])
    number(training["csr_bytes"], 1, integer=True)
    number(training["dense_equivalent_bytes"], 1, integer=True)
    require(training["dense_equivalent_bytes"] == shape[0] * shape[1] * 8,
            "invalid dense equivalent size")
    require(training["nonzero"] == config["inputs"]["training_rows"]
            and training["rating_sum"] == config["inputs"]["training_rating_sum"],
            "training statistics mismatch")
    consumed = training["features_consumed"]
    require(isinstance(consumed, list) and all(token(feature) for feature in consumed)
            and len(set(consumed)) == len(consumed), "invalid consumed features")
    versions = report["versions"]
    fields(versions, {"python", "packages", "dataset_contract", "feature_contract"})
    require(token(versions["python"]) and isinstance(versions["packages"], dict)
            and bool(versions["packages"]), "invalid dependency versions")
    for key, value in versions["packages"].items():
        require(token(key) and token(value, r"[a-zA-Z0-9][a-zA-Z0-9_.+!-]{0,127}"),
                "invalid dependency version")
    for key in ("dataset_contract", "feature_contract"):
        number(versions[key], 1, integer=True)
    source = report["source"]
    fields(source, {"revision", "source_sha256"})
    require(token(source["revision"], r"[0-9a-f]{40}|[0-9a-f]{64}")
            and isinstance(source["source_sha256"], dict) and bool(source["source_sha256"]),
            "invalid source provenance")
    for path, value in source["source_sha256"].items():
        require(token(path, r"[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*")
                and ".." not in Path(path).parts, "invalid source path")
        fingerprint(value)
    require(isinstance(report["limitations"], list) and all(isinstance(x, str)
            for x in report["limitations"]), "invalid limitations")


def validate_report(report):
    """Return a safe report copy. Historical Stage 3C reports implicitly use version 1."""
    common = {"run_id", "status", "runtime"}
    optional = {"report_version", "started_utc", "ended_utc"}
    fields(report, common, optional | {"configuration", "identity", "identity_sha256", "source",
           "versions", "training", "evaluation", "stage3a_results_sha256", "limitations",
           "error", "error_type"})
    number(report.get("report_version", 1), 1, 1, integer=True)
    require(token(report["run_id"], r"[0-9a-f]{32}"), "invalid run ID")
    validate_runtime(report["runtime"])
    timestamps = [report.get(key) for key in ("started_utc", "ended_utc")]
    require(all(x is None for x in timestamps) or all(x is not None for x in timestamps),
            "start and end timestamps must both be present or unavailable")
    if timestamps[0] is not None:
        require(utc_time(timestamps[0]) <= utc_time(timestamps[1]), "invalid run timestamp order")
    if report["status"] == "success":
        fields(report, common | {"configuration", "identity", "identity_sha256", "source",
               "versions", "training", "evaluation", "stage3a_results_sha256", "limitations"}, optional)
        validate_success(report)
        return dict(report)
    require(report["status"] == "failure", "invalid run status")
    fields(report, common | {"error", "error_type"}, optional)
    error = report["error"]
    require(isinstance(error, str) and bool(error.strip()) and token(report["error_type"]),
            "invalid failure diagnostic")
    category = next((key for key, phrases in FAILURE_CATEGORIES
                     if any(error.lower().startswith(phrase) for phrase in phrases)), "other")
    return {**{key: report[key] for key in report if key != "error"}, "error_category": category}


def load_report(path):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "duplicate JSON field")
        return result

    with path.open("rb") as stream:
        raw = stream.read(MAX_REPORT_BYTES + 1)
    require(len(raw) <= MAX_REPORT_BYTES, "report exceeds size limit")
    report = json.loads(raw, object_pairs_hook=unique)
    canonical(report)  # Reject non-finite values even in unrecognized fields.
    return report


def evaluation_contract(report, partition):
    section = report["evaluation"][partition]
    inputs = report["configuration"]["inputs"]
    return {
        "partition": partition,
        "dataset_manifest_sha256": inputs["dataset_manifest_sha256"],
        "training_split_sha256": inputs["training_split_sha256"],
        "evaluation_protocol_version": report["configuration"]["version"],
        "metric_definitions": "stage3a-binary-macro-v1",
        **report["configuration"]["evaluation"],
        **{key: section[key] for key in COHORT_KEYS},
    }


def compare(left, right, partition):
    require(partition in PARTITIONS, "unsupported evaluation partition")
    require(left["status"] == right["status"] == "success", "both runs must be successful")
    contracts = [evaluation_contract(report, partition) for report in (left, right)]
    mismatches = sorted(key for key in contracts[0] if contracts[0][key] != contracts[1][key])
    require(not mismatches, "incompatible evaluation: " + ", ".join(mismatches))
    a, b = (report["evaluation"][partition] for report in (left, right))
    repeated = (left["run_id"] != right["run_id"] and left["identity_sha256"] == right["identity_sha256"]
                and left["evaluation"] == right["evaluation"] and left["versions"] == right["versions"]
                and left["source"] == right["source"])
    deltas = {}
    for model in sorted(a["models"].keys() & b["models"].keys()):
        deltas[model] = {
            k: {metric: None if value is None else b["models"][model][k][metric] - value
                for metric, value in sorted(values.items())}
            for k, values in sorted(a["models"][model].items())
        }
    return {"kind": "repeated_execution" if repeated else "comparable", "partition": partition,
            "contract_sha256": digest(contracts[0]), "left": a["models"], "right": b["models"],
            "right_minus_left": deltas}


def safe_path(path):
    path = Path(path).absolute()
    parent = path.parent
    require(path.name == "ledger.sqlite3" and parent.name.startswith("movieverse-3d-")
            and parent.resolve() == parent and parent.is_relative_to(Path("/tmp"))
            and parent.is_dir(), "use an existing movieverse-3d-* scratch directory under /tmp")
    directory = parent.stat()
    require(directory.st_uid == os.getuid() and directory.st_mode & 0o077 == 0,
            "ledger scratch directory must be private and owned by this user")
    for suffix in ("", "-journal", "-wal", "-shm"):
        candidate = path.with_name(path.name + suffix)
        require(not candidate.is_symlink() and (not candidate.exists() or candidate.is_file()),
                "unsafe ledger or SQLite sidecar path")
        if candidate.exists():
            metadata = candidate.stat()
            require(metadata.st_nlink == 1 and metadata.st_uid == os.getuid(),
                    "unsafe ledger or SQLite sidecar ownership")
    return path


@contextmanager
def open_ledger(path):
    path = safe_path(path)
    with closing(sqlite3.connect(path, timeout=3, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        try:
            app_id = db.execute("PRAGMA application_id").fetchone()[0]
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if app_id == version == 0:
                require(not db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone(),
                        "refusing to initialize a nonempty database")
                for statement in SCHEMA:
                    db.execute(statement)
                db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
                db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            else:
                require(app_id == APPLICATION_ID and version == SCHEMA_VERSION,
                        "unsupported ledger schema or database type")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise


def register(db, experiment_id, report, expected_sha256=None):
    require(token(experiment_id), "invalid experiment ID")
    safe = validate_report(report)
    original_sha = digest(report)
    if expected_sha256 is not None:
        fingerprint(expected_sha256)
        require(original_sha == expected_sha256, "report integrity fingerprint mismatch")
    previous = db.execute("SELECT experiment_id, report_sha256 FROM runs WHERE run_id = ?",
                          (report["run_id"],)).fetchone()
    if previous:
        require(tuple(previous) == (experiment_id, original_sha), "run ID conflict")
        return False
    config = report.get("configuration", {})
    inputs = config.get("inputs", {})
    contract = (digest([evaluation_contract(report, name) for name in PARTITIONS])
                if report["status"] == "success" else None)
    db.execute("INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
               (report["run_id"], experiment_id, report["status"], config.get("model", {}).get("id"),
                report.get("identity_sha256"), inputs.get("dataset_manifest_sha256"),
                inputs.get("training_split_sha256"), contract, original_sha, digest(safe),
                report.get("started_utc"), report.get("ended_utc"), canonical(safe)))
    return True


def get_run(db, run_id):
    row = db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    require(row is not None, "run ID not found")
    record = dict(row)
    report = json.loads(record.pop("report_json"))
    require(digest(report) == record["stored_sha256"] and report["run_id"] == record["run_id"]
            and report["status"] == record["status"]
            and (record["status"] == "failure" or record["stored_sha256"] == record["report_sha256"]),
            "stored report integrity mismatch")
    return {**record, "report": report}


def experiments(db):
    return [dict(row) for row in db.execute(
        "SELECT experiment_id, COUNT(*) AS runs FROM runs GROUP BY experiment_id ORDER BY experiment_id"
    )]


def history(db, *, experiment=None, model=None, dataset=None, status=None, identity=None):
    filters = {"experiment_id": experiment, "model_id": model, "dataset_sha256": dataset,
               "status": status, "identity_sha256": identity}
    active = {key: value for key, value in filters.items() if value is not None}
    where = " WHERE " + " AND ".join(f"{key} = ?" for key in active) if active else ""
    query = """SELECT experiment_id, run_id, status, model_id, identity_sha256, dataset_sha256,
                      training_sha256, evaluation_sha256, started_utc, ended_utc, report_sha256
               FROM runs"""
    return [dict(row) for row in db.execute(
        query + where + " ORDER BY experiment_id, run_id", tuple(active.values())
    )]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("import")
    add.add_argument("experiment")
    add.add_argument("report", type=Path)
    add.add_argument("--expected-sha256")
    commands.add_parser("experiments")
    listing = commands.add_parser("list")
    for name in ("experiment", "model", "dataset", "identity"):
        listing.add_argument(f"--{name}")
    listing.add_argument("--status", choices=("success", "failure"))
    show = commands.add_parser("show")
    show.add_argument("run_id")
    comparison = commands.add_parser("compare")
    comparison.add_argument("left")
    comparison.add_argument("right")
    comparison.add_argument("--partition", required=True, choices=PARTITIONS)
    try:
        args = parser.parse_args()
        with open_ledger(args.db) as db:
            if args.command == "import":
                result = {"inserted": register(db, args.experiment, load_report(args.report),
                                               args.expected_sha256)}
            elif args.command == "experiments":
                result = experiments(db)
            elif args.command == "list":
                result = history(db, experiment=args.experiment, model=args.model,
                                 dataset=args.dataset, status=args.status, identity=args.identity)
            elif args.command == "show":
                result = get_run(db, args.run_id)
            else:
                result = compare(get_run(db, args.left)["report"],
                                 get_run(db, args.right)["report"], args.partition)
        print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))
    except (ValueError, OSError, sqlite3.Error) as error:
        print(f"Ledger error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
