"""Reference and opt-in live tests for the Stage 2E-4 analytical exercise."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from analytics_reference import BOUNDS, UNCLASSIFIED, genre_tokens, reconcile, reference
from analytics_sql import QUERIES

JAVA_HOME = os.environ.get("JAVA_HOME")


class AnalyticalReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        raw = Path(cls.directory.name)
        (raw / "movies.csv").write_text(
            "movieId,title,genres\n1,First,Action|Comedy|Action\n2,Second,(no genres listed)\n3,Third,Drama\n"
        )
        (raw / "ratings.csv").write_text(
            "userId,movieId,rating,timestamp\n1,1,4.5,0\n2,1,3.5,2678400\n1,2,5,31536000\n"
        )
        cls.expected, cls.joins = reference(raw)

    def test_reference_bound_matches_all_sql_workloads(self):
        self.assertEqual(self.expected.keys(), QUERIES.keys())
        self.assertEqual(self.expected.keys(), BOUNDS.keys())
        for query, rows in self.expected.items():
            self.assertLessEqual(len(rows), BOUNDS[query])

    def test_joint_grains_and_unrated_movie(self):
        self.assertEqual(self.joins["inner_rows"], 3)
        self.assertEqual(self.joins["left_rows"], 4)
        self.assertEqual(self.joins["anti_movies"], 1)
        self.assertEqual(self.expected["unrated_movies"], [[3, "Third"]])
        self.assertEqual(self.expected["popularity"], [[3, 3, 1]])

    def test_genre_normalization_and_fanout(self):
        self.assertEqual(genre_tokens(" Drama |Action|Drama||"), {"Action", "Drama"})
        for value in (None, "", " | ", "  (NO GENRES LISTED)  "):
            self.assertEqual(genre_tokens(value), {UNCLASSIFIED})
        self.assertEqual(self.joins["genre_relationships"], 4)
        self.assertEqual(self.joins["genre_rating_rows"], 5)
        self.assertIn(["Drama", 0, None], self.expected["genre_ratings"])

    def test_calendar_and_deterministic_grouped_results(self):
        self.assertEqual(self.expected["by_month"], [["1970-01", 1, 4.5], ["1970-02", 1, 3.5], ["1971-01", 1, 5.0]])
        self.assertEqual(self.expected["by_year"], [["1970", 2, 4.0], ["1971", 1, 5.0]])
        self.assertEqual(self.expected["most_rated_movies"][0], [1, "First", 2, 4.0])
        self.assertEqual(self.expected["highest_rated_movies"], [])
        self.assertEqual(self.expected["most_active_users"][0], [1, 2, 4.75, 4.5, 5.0])

    def test_reconciliation_checks_order_counts_nulls_and_float_tolerance(self):
        reconcile("close enough", [[1, 3.500000000000001, None]], [[1, 3.5, None]])
        for actual in ([[2, 3.5, None]], [[1, 3.5, 0]], [[1, 3.4, None]], []):
            with self.subTest(actual=actual), self.assertRaises(ValueError):
                reconcile("mismatch", actual, [[1, 3.5, None]])


@unittest.skipUnless(os.environ.get("MOVIEVERSE_RUN_ANALYTICS_TEST") == "1"
                     and JAVA_HOME and importlib.util.find_spec("pyspark"),
                     "requires PySpark and explicit analytics live opt-in")
class AnalyticalIntegration(unittest.TestCase):
    def test_paired_queries_joins_and_rankings(self):
        script = Path(__file__).with_name("smoke.py")
        run = subprocess.run([sys.executable, "-B", script, "--python", sys.executable,
                              "--java-home", JAVA_HOME, "--analytics"],
                             capture_output=True, text=True, timeout=210)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(Path(run.stdout.split("Evidence: ", 1)[1].strip()).read_text())
        lab = report["analytics"]
        self.assertEqual(set(lab["queries"]), set(BOUNDS))
        self.assertEqual(lab["counts"]["inner_rows"], 100836)
        self.assertEqual(lab["counts"]["left_rows"], 100854)
        self.assertEqual(lab["counts"]["anti_movies"], 18)
        self.assertEqual(lab["counts"]["genre_rating_rows"], 274480)
        self.assertEqual(lab["synthetic"]["ties"][-1], [3, 3, 3, 2, 3])
        self.assertEqual(report["cleanup_signals"], [])
