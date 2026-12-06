"""Offline source tests and opt-in MovieLens DataFrame integration."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from movielens import compare, source_rows, source_summary

JAVA_HOME = os.environ.get("JAVA_HOME")


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.raw = Path(self.enterContext(TemporaryDirectory()))
        (self.raw / "movies.csv").write_text('movieId,title,genres\n1,"One, Two",Drama\n2,Three,Comedy\n')
        self.ratings = self.raw / "ratings.csv"

    def write_ratings(self, rows):
        self.ratings.write_text("userId,movieId,rating,timestamp\n" + rows)

    def test_explicit_headers_quoted_csv_and_aggregate_reference(self):
        self.write_ratings("1,1,0.5,0\n2,1,5,86400\n")
        self.assertEqual(next(source_rows(self.raw / "movies.csv", ("movieId", "title", "genres"))),
                         (2, ["1", "One, Two", "Drama"]))
        report = source_summary(self.raw)
        self.assertEqual(report["rating_sum"], 5.5)
        self.assertEqual(report["mean_rating"], 2.75)
        self.assertEqual(report["unrated_movies"], 1)
        self.assertEqual(report["top_movies"], [[1, 2]])
        self.assertEqual(report["rating_categories"], {"low": 1, "high": 1})
        self.assertEqual((report["first_epoch"], report["last_epoch"]), (0, 86400))

    def test_bad_header_malformed_quotes_and_short_rows_fail(self):
        self.ratings.write_text("movieId,userId,rating,timestamp\n1,1,2,0\n")
        with self.assertRaisesRegex(ValueError, "unexpected CSV header"):
            source_summary(self.raw)
        for row, reason in (('1,1,"2,0\n', "malformed CSV"), ("1,1,2\n", "wrong field count")):
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, reason):
                self.write_ratings(row)
                source_summary(self.raw)

    def test_invalid_values_and_missing_fields_fail(self):
        for row in ("0,1,4,0", "1,1,NaN,0", "1,1,3.7,0", "1,1,,-1", "1,1,4,253402300800"):
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, "ratings.csv:2"):
                self.write_ratings(row + "\n")
                source_summary(self.raw)

    def test_duplicate_and_missing_reference_fail(self):
        for rows in ("1,1,4,0\n1,1,5,1\n", "1,9,4,0\n"):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "reference or duplicate"):
                self.write_ratings(rows)
                source_summary(self.raw)

    def test_reconciliation_tolerates_rounding_only_for_mean(self):
        expected = {"mean_rating": 3.5, "ratings": 100, "rating_sum": 350.0}
        compare({**expected, "mean_rating": 3.500000000000001}, expected)
        with self.assertRaisesRegex(ValueError, "ratings"):
            compare({**expected, "ratings": 99}, expected)


@unittest.skipUnless(os.environ.get("MOVIEVERSE_RUN_MOVIELENS_TEST") == "1"
                     and JAVA_HOME and importlib.util.find_spec("pyspark"),
                     "requires PySpark and explicit MovieLens live opt-in")
class MovieLensIntegration(unittest.TestCase):
    def test_read_only_movielens_workload(self):
        script = Path(__file__).with_name("smoke.py")
        run = subprocess.run([sys.executable, "-B", script, "--python", sys.executable,
                              "--java-home", JAVA_HOME, "--movielens"],
                             capture_output=True, text=True, timeout=150)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(Path(run.stdout.split("Evidence: ", 1)[1].strip()).read_text())
        data = report["movielens"]
        self.assertEqual(data["actual"]["ratings"], 100836)
        self.assertEqual(data["actual"]["rating_sum"], 353083)
        self.assertEqual(data["actual"]["missing_references"], 0)
        self.assertTrue(data["synthetic_quality"]["malformed_csv_rejected"])
        self.assertTrue(data["utc_preview"][0][2].endswith("Z"))
        self.assertEqual(report["cleanup_signals"], [])
