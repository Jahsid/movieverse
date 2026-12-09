"""Stage 3C offline training and exact Stage 3A regression verification."""
import argparse
import hashlib
import json
import os
import platform
import re
import resource
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from .baseline import (
    PROTOCOL, ROOT, Baselines, digest, evaluate, grouped_history, ratings_digest,
    temporal_split, utc, verified_path,
)
from .feature_contracts import STAGE3A, VERSION, materialize, read_sources

CONFIG_PATH = Path(__file__).with_name("training_config.json")
STAGE3B = ROOT / "docs/benchmark_results/stage3b_features.json"
PACKAGES = ("numpy", "pandas", "scipy", "scikit-learn", "threadpoolctl")
THREAD_VARIABLES = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS")
LIMITATIONS = [
    "Reproducibility is measured in one installed environment.",
    "Features were verified but are not model inputs. Historical metadata availability is unknown.",
    "Stage 3A metrics cover only the frozen eligible warm-user cohort.",
    "No rating predictions, deployable artifacts or serving compatibility claims.",
]


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def validate_config(config, protocol):
    if set(config) != {"version", "model", "inputs", "evaluation", "resources"} or config["version"] != 1:
        raise ValueError("unsupported training configuration")
    expected_model = {
        "id": "movieverse-stage3a-baselines", "implementation_version": 1,
        "similarity": "cosine", "algorithm": "brute", "score_decimals": 12,
        "knn_seeds": protocol["knn_seeds"], "random_seed": protocol["random_seed"],
    }
    expected_evaluation = {
        "candidate_policy": "training-observed movies minus user training history",
        "minimum_history": protocol["minimum_history"], "relevant_rating": protocol["relevant_rating"],
        "k": protocol["k"], "cutoffs_utc": protocol["expected_cutoffs_utc"],
    }
    if digest(config["model"]) != digest(expected_model) or digest(config["evaluation"]) != digest(expected_evaluation):
        raise ValueError("training configuration changes the frozen baseline")
    if digest(config["resources"]) != digest(dict(numerical_threads=1, timeout_seconds=60,
                                                  sampled_rss_limit_mib=2048)):
        raise ValueError("unsupported resource configuration")
    inputs = config["inputs"]
    hash_fields = {"dataset_manifest_sha256", "feature_manifest_sha256", "training_split_sha256"}
    if set(inputs) != hash_fields | {"training_rows", "training_rating_sum"}:
        raise ValueError("invalid training input configuration")
    for field in hash_fields:
        if not isinstance(inputs[field], str) or not re.fullmatch("[0-9a-f]{64}", inputs[field]):
            raise ValueError(f"invalid {field}")
    if type(inputs["training_rows"]) is not int or inputs["training_rows"] <= 0:
        raise ValueError("invalid training row count")
    if type(inputs["training_rating_sum"]) not in (int, float) or not (
        .5 * inputs["training_rows"] <= inputs["training_rating_sum"] <= 5 * inputs["training_rows"]
    ):
        raise ValueError("invalid training rating sum")


def verify_dataset(dataset, config, protocol, baseline):
    if digest(dataset) != config["inputs"]["dataset_manifest_sha256"]:
        raise ValueError("dataset manifest fingerprint mismatch")
    if (dataset["contract_version"] != VERSION or dataset["protocol"] != protocol
            or baseline["protocol"] != protocol or dataset["splits"] != baseline["splits"]):
        raise ValueError("dataset manifest incompatible with Stage 3A")


def verify_partitions(movies, ratings, dataset, config, protocol):
    cutoffs, partitions = temporal_split(ratings, protocol["train_percent"],
                                        protocol["validation_end_percent"])
    if [utc(t) for t in cutoffs] != config["evaluation"]["cutoffs_utc"]:
        raise ValueError("training cutoff mismatch")
    for name, rows in zip(("train", "validation", "test"), partitions):
        expected = dataset["splits"][name]
        if len(rows) != expected["rows"] or ratings_digest(rows) != expected["sha256"]:
            raise ValueError(f"{name} split mismatch")
    train = partitions[0]
    inputs = config["inputs"]
    if (len(train) != inputs["training_rows"] or sum(row.stars for row in train) != inputs["training_rating_sum"]
            or dataset["splits"]["train"]["sha256"] != inputs["training_split_sha256"]):
        raise ValueError("training input fingerprint, row count or rating sum mismatch")
    if (digest(sorted(movies.items())) != dataset["logical_sha256"]["movies"]
            or ratings_digest(sum(partitions, [])) != dataset["logical_sha256"]["ratings"]):
        raise ValueError("logical dataset fingerprint mismatch")
    return cutoffs[0], partitions


def verify_features(evidence, inputs, cutoff, artifact_dir):
    feature = evidence["features"]
    if (digest(feature) != inputs["feature_manifest_sha256"]
            or feature["contract_version"] != VERSION
            or feature["dataset_manifest_sha256"] != inputs["dataset_manifest_sha256"]
            or feature["training_split_sha256"] != inputs["training_split_sha256"]
            or feature["reference_epoch"] != cutoff):
        raise ValueError("feature manifest fingerprint or provenance mismatch")
    local = read_json(artifact_dir / "manifests.json")
    if local["features"] != feature or local["dataset"] != evidence["dataset"]:
        raise ValueError("local feature manifest mismatch")
    for table, summary in feature["tables"].items():
        path = artifact_dir / f"{table}.json"
        with path.open("rb") as artifact:
            if hashlib.file_digest(artifact, "sha256").hexdigest() != summary["logical_sha256"]:
                raise ValueError(f"{table} feature artifact fingerprint mismatch")


def sparse_training_matrix(training, cutoff, np, csr_matrix):
    if not training or any(row.timestamp >= cutoff for row in training):
        raise ValueError("training requires interactions strictly before the cutoff")
    users = sorted({row.user for row in training})
    movies = sorted({row.movie for row in training})
    user_index = {value: index for index, value in enumerate(users)}
    movie_index = {value: index for index, value in enumerate(movies)}
    values = np.asarray([row.stars for row in training], dtype=np.float64)
    matrix = csr_matrix(
        (values, ([movie_index[row.movie] for row in training],
                  [user_index[row.user] for row in training])),
        shape=(len(movies), len(users)),
    )
    if matrix.nnz != len(training) or not np.all(np.isin(matrix.data, np.arange(.5, 5.5, .5))):
        raise ValueError("sparse matrix has duplicate or invalid ratings")
    if min(users) <= 0 or min(movies) <= 0:
        raise ValueError("invalid training entity identity")
    matrix.sort_indices()
    actual = np.asarray(matrix[[movie_index[row.movie] for row in training],
                               [user_index[row.user] for row in training]]).ravel()
    if not np.array_equal(actual, values):
        raise ValueError("sparse values differ from source")
    return matrix, users, movies


class TrainingBaselines(Baselines):
    """Reuse the frozen ranking function while exposing training phase timings."""

    def __init__(self, training, protocol, movies, knn):
        self.config = protocol
        self.history = grouped_history(training)
        self.counts = Counter(row.movie for row in training)
        self.catalog = movies
        self.popularity = sorted(movies, key=lambda movie: (-self.counts[movie], movie))
        self.knn = knn
        self.ranking_seconds = 0.0
        self.ranking_users = None

    def rankings(self, user):
        if self.ranking_users is not None:
            self.ranking_users.append(user)
        started = perf_counter()
        result = super().rankings(user)
        self.ranking_seconds += perf_counter() - started
        return result


def model_signatures(matrix, users, movies, baseline):
    return {
        "users_sha256": digest(users), "movies_sha256": digest(movies),
        "csr_sha256": digest({
            "shape": list(matrix.shape), "indptr": matrix.indptr.tolist(),
            "indices": matrix.indices.tolist(),
            "rating_half_units": [int(value * 2) for value in matrix.data],
        }),
        "popularity_sha256": digest([(movie, baseline.counts[movie]) for movie in baseline.popularity]),
    }


def verify_regression(results, baseline):
    for name in ("validation", "test"):
        if digest(results[name]) != digest(baseline[name]):
            raise ValueError(f"{name} ranks, metrics or eligibility differ from Stage 3A")


def source_provenance():
    sources = [Path(__file__), PROTOCOL, CONFIG_PATH, Path(__file__).with_name("baseline.py"),
               Path(__file__).with_name("feature_contracts.py"), ROOT / "app/recommender/model.py"]
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
                              capture_output=True, text=True, timeout=5).stdout.strip()
    return {"revision": revision, "source_sha256": {
        str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in sources
    }}


def train(output, artifact_dir, started, *, capture=None):
    from importlib.metadata import version

    import numpy as np
    from scipy.sparse import csr_matrix
    from sklearn.preprocessing import normalize
    from threadpoolctl import threadpool_limits

    from app.recommender.model import MovieRecommender

    seconds = {"environment_and_imports": perf_counter() - started}
    start = perf_counter()
    protocol = read_json(PROTOCOL)
    config = read_json(CONFIG_PATH)
    validate_config(config, protocol)
    saved = read_json(STAGE3A)
    baseline = saved["results"]
    if digest(baseline) != saved["results_sha256"]:
        raise ValueError("Stage 3A evidence fingerprint mismatch")
    evidence = read_json(STAGE3B)
    dataset = evidence["dataset"]
    verify_dataset(dataset, config, protocol, baseline)
    paths = [verified_path(ROOT, protocol["files"][table]) for table in ("movies", "ratings")]
    movie_data, ratings = read_sources(*paths)
    cutoff, (training, validation, test) = verify_partitions(movie_data, ratings, dataset, config, protocol)
    seconds["dataset_validation"] = perf_counter() - start
    start = perf_counter()
    if artifact_dir is None:
        artifact_dir = output / "features"
        artifact_dir.mkdir()
        materialize(artifact_dir)
        seconds["feature_regeneration"] = perf_counter() - start
        start = perf_counter()
    verify_features(evidence, config["inputs"], cutoff, artifact_dir)
    seconds["feature_validation"] = perf_counter() - start
    with threadpool_limits(limits=config["resources"]["numerical_threads"]):
        start = perf_counter()
        matrix, users, movies = sparse_training_matrix(training, cutoff, np, csr_matrix)
        seconds["sparse_construction"] = perf_counter() - start
        start = perf_counter()
        knn = MovieRecommender()
        knn.movie_matrix = matrix
        knn.movie_mapper = {movie: index for index, movie in enumerate(movies)}
        knn.movie_inverse_mapper = dict(enumerate(movies))
        models = TrainingBaselines(training, protocol, movies, knn)
        if (knn.model.metric, knn.model.algorithm) != (config["model"]["similarity"], config["model"]["algorithm"]):
            raise ValueError("KNN implementation does not match configuration")
        seconds["model_initialization"] = perf_counter() - start
        start = perf_counter()
        knn.model.fit(matrix)
        knn.is_trained = True
        models.normalized = normalize(matrix)
        seconds["model_fitting_and_normalization"] = perf_counter() - start
        start = perf_counter()
        predictions = {}
        contexts = {}
        for name, rows in (("validation", validation), ("test", test)):
            if capture is not None:
                models.ranking_users = []
            predictions[name] = evaluate(models, rows, protocol)
            if capture is not None:
                contexts[name] = models.ranking_users
        models.ranking_users = None
        verify_regression(predictions, baseline)
        seconds["recommendation_generation"] = models.ranking_seconds
        seconds["evaluation_excluding_ranking"] = perf_counter() - start - models.ranking_seconds
    start = perf_counter()
    identity = {"configuration_sha256": digest(config), "inputs": config["inputs"],
                "model_state": model_signatures(matrix, users, movies, models),
                "predictions": {name: row["ranking_sha256"] for name, row in predictions.items()}}
    report = {
        "status": "success", "configuration": config, "identity": identity,
        "identity_sha256": digest(identity), "source": source_provenance(),
        "versions": {"python": platform.python_version(), "packages": {p: version(p) for p in PACKAGES},
                     "dataset_contract": dataset["contract_version"], "feature_contract": VERSION},
        "training": {"shape_movie_by_user": list(matrix.shape), "format": matrix.format,
                     "nonzero": matrix.nnz, "rating_sum": float(matrix.sum()),
                     "csr_bytes": matrix.data.nbytes + matrix.indices.nbytes + matrix.indptr.nbytes,
                     "dense_equivalent_bytes": len(users) * len(movies) * matrix.dtype.itemsize,
                     "features_consumed": []},
        "evaluation": predictions, "stage3a_results_sha256": saved["results_sha256"],
        "limitations": LIMITATIONS,
    }
    seconds["report_assembly"] = perf_counter() - start
    if capture is not None:
        capture(matrix, users, movies, contexts)
    return report, seconds


def run(output, artifact_dir, started, *, capture=None):
    run_id = uuid4().hex
    try:
        report, seconds = (train(output, artifact_dir, started) if capture is None
                           else train(output, artifact_dir, started, capture=capture))
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, ImportError, subprocess.SubprocessError) as error:
        report = {"status": "failure", "error_type": type(error).__name__, "error": str(error)}
        seconds = {}
    report["run_id"] = run_id
    report["runtime"] = {"seconds": seconds, "total_before_write_seconds": perf_counter() - started,
                         "process_rss_high_water_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
    (output / "training_report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )
    return report


def main():
    started = perf_counter()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", required=True, action="store_true")
    parser.add_argument("--features", type=Path, help="Stage 3B scratch directory; omit to regenerate")
    args = parser.parse_args()
    for name in THREAD_VARIABLES:
        os.environ[name] = "1"
    output = Path(tempfile.mkdtemp(prefix="movieverse-3c-", dir="/tmp"))
    report = run(output, args.features, started)
    print(output)
    return 0 if report["status"] == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
