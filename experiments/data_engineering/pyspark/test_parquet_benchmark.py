"""Focused Parquet storage, reference and opt-in Spark checks."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from parquet_evidence import CODECS, FORMATS, WORKLOADS, orders, output_path, reference, storage
from parquet_evidence import timing_summary, year_directories

JAVA_HOME = os.environ.get("JAVA_HOME")


class ParquetEvidenceTests(unittest.TestCase):
    def test_fresh_owned_output_path(self):
        with TemporaryDirectory(dir="/tmp", prefix="movieverse-spark-") as name:
            root = Path(name)
            self.assertEqual(output_path(root, "snappy-ratings"), root / "snappy-ratings")
            (root / "already-there").mkdir()
            (root / "unsafe-link").symlink_to("/tmp")
            for unsafe in ("already-there", "unsafe-link", "../escape", "/tmp/out"):
                with self.subTest(unsafe=unsafe), self.assertRaises(ValueError):
                    output_path(root, unsafe)
            with self.assertRaises(ValueError):
                output_path(root / "already-there", "safe-name")

    def test_payload_and_metadata_storage_are_separate(self):
        with TemporaryDirectory() as name:
            path = Path(name)
            (path / "part-a.parquet").write_bytes(b"x" * 12)
            (path / "part-b.parquet").write_bytes(b"x" * 8)
            (path / "_SUCCESS").write_bytes(b"")
            (path / ".part-a.crc").write_bytes(b"x" * 4)
            result = storage(path, 100)
        self.assertEqual(result, {"data_files": 2, "file_bytes": [8, 12], "data_bytes": 20,
                                  "directory_file_bytes": 24, "metadata_file_bytes": 4,
                                  "average_file_bytes": 10, "csv_to_parquet_ratio": 5,
                                  "percent_reduction": 80})

    def test_year_directories_require_year_and_data(self):
        with TemporaryDirectory() as name:
            root = Path(name)
            year = root / "rating_year=2017"
            year.mkdir()
            with self.assertRaisesRegex(ValueError, "Empty"):
                year_directories(root)
            (year / "part.parquet").touch()
            self.assertEqual(year_directories(root), {2017})
            (root / "year=2016").mkdir()
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                year_directories(root)

    def test_first_observation_excluded_and_matrix_rotates(self):
        samples = [{"repetition": n, "seconds": value} for n, value in enumerate([9, 1, 3, 2])]
        self.assertEqual(timing_summary(samples), {"first_seconds": 9, "repetitions": 3,
                                                   "median_seconds": 2, "min_seconds": 1, "max_seconds": 3})
        positions = [order[0] for _, order in orders(2, 3)]
        self.assertEqual(set(positions), set(FORMATS))
        for _, order in orders(2, 3):
            self.assertCountEqual(order, FORMATS)
        self.assertEqual(set(CODECS.values()), {"UNCOMPRESSED", "SNAPPY", "ZSTD"})

    def test_independent_workload_reference_and_utc_boundaries(self):
        with TemporaryDirectory() as name:
            raw = Path(name)
            (raw / "movies.csv").write_text("movieId,title,genres\n1,First,Drama\n2,Film,Comedy\n")
            (raw / "ratings.csv").write_text("userId,movieId,rating,timestamp\n"
                                            "2,1,5,1483228799\n2,2,4,1483228800\n3,2,0.5,1514764800\n")
            result, years = reference(raw)
        self.assertEqual(set(result), set(WORKLOADS))
        self.assertEqual(result["utc_2017"], [(1, 8)])
        self.assertEqual(result["rating_total"], [(3, 19, 1, 10)])
        self.assertEqual(result["high_ratings"], [(2, 18)])
        self.assertEqual(result["movie_join"], [(3, 19, 2, 13)])
        self.assertEqual(years, [(2016, 1, 10), (2017, 1, 8), (2018, 1, 1)])


@unittest.skipUnless(os.environ.get("MOVIEVERSE_RUN_PARQUET_TEST") == "1"
                     and JAVA_HOME and importlib.util.find_spec("pyspark"),
                     "requires PySpark and explicit Parquet live opt-in")
class ParquetIntegration(unittest.TestCase):
    def test_conversion_benchmark_and_partition_pruning(self):
        script = Path(__file__).with_name("smoke.py")
        run = subprocess.run([sys.executable, "-B", script, "--python", sys.executable,
                              "--java-home", JAVA_HOME, "--parquet"],
                             capture_output=True, text=True, timeout=330)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(Path(run.stdout.split("Evidence: ", 1)[1].strip()).read_text())
        lab = report["parquet"]
        self.assertEqual({key: value["data_files"] for key, value in lab["layout_comparison"].items()},
                         {"2": 2, "4": 4, "16": 16})
        for codec, fmt in lab["conversions"].items():
            self.assertEqual(fmt["ratings"]["footer_codecs"], [CODECS[codec]])
            self.assertEqual(fmt["ratings"]["footer_rows"], 100836)
            self.assertEqual(fmt["movies"]["footer_rows"], 9742)
            self.assertEqual(fmt["ratings"]["bidirectional_except_all"], "equal")
        for workload in WORKLOADS:
            self.assertEqual({len(trials) for trials in lab["observations"][workload].values()}, {4})
            self.assertEqual(len({trial["fingerprint"] for trials in lab["observations"][workload].values()
                                  for trial in trials}), 1)
        self.assertEqual(lab["partitioned"]["result"], [8198, 54907])
        self.assertTrue(any("PartitionFilters:" in line and "2017" in line
                            for line in lab["partitioned"]["plan"]["excerpt"]))
        self.assertTrue(lab["temporary_settings_restored"])
        self.assertFalse(report["cleanup_signals"])
