"""Offline optimization evidence checks and opt-in live scenarios."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from optimization import PARTITIONS, score_reference
from optimization_evidence import event_metrics, plan_summary, session_settings, signature, summarize_distribution

JAVA_HOME = os.environ.get("JAVA_HOME")


class OptimizationEvidenceTests(unittest.TestCase):
    def test_distribution_keeps_empty_partitions_and_rejects_wrong_total(self):
        self.assertEqual(summarize_distribution([(3, 6), (0, 2)], 4, 8), {
            "partitions": 4, "counts": [2, 0, 0, 6], "minimum": 0, "maximum": 6,
        })
        for malformed in ([(0, 7)], [(4, 8)], [(0, 4), (0, 4)], [(0, -1), (1, 9)]):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                summarize_distribution(malformed, 4, 8)

    def test_configuration_is_validated_and_restored_on_failure(self):
        conf = {"aqe": "true", "shuffle": "4"}
        spark = SimpleNamespace(conf=SimpleNamespace(
            get=conf.get, set=conf.__setitem__, isModifiable=conf.__contains__))
        with self.assertRaisesRegex(RuntimeError, "controlled"):
            with session_settings(spark, aqe="false", shuffle="16"):
                self.assertEqual(conf, {"aqe": "false", "shuffle": "16"})
                raise RuntimeError("controlled")
        self.assertEqual(conf, {"aqe": "true", "shuffle": "4"})
        with self.assertRaisesRegex(ValueError, "modifiable"):
            with session_settings(spark, invalid="setting"):
                self.fail("Invalid configuration should not reach the action")

    def test_plan_extracts_final_join_and_sanitizes_instance_details(self):
        report = plan_summary("""== Physical Plan ==
AdaptiveSparkPlan isFinalPlan=true
== Final Plan ==
BroadcastHashJoin [id#21], [id#41]
+- AQEShuffleRead coalesced
+- FileScan csv [id#21] file:/workspaces/movieverse/data/raw/ratings.csv
== Initial Plan ==
SortMergeJoin [id#21], [id#41]
+- Exchange
""")
        self.assertTrue(report["final_adaptive"])
        self.assertTrue(report["coalesced_read"])
        self.assertIn("BroadcastHashJoin", report["final_operators"])
        self.assertNotIn("SortMergeJoin", report["final_operators"])
        self.assertNotIn("/workspaces", str(report))
        self.assertNotIn("#21", str(report))

    def test_signature_preserves_multiplicity_and_independent_half_stars(self):
        self.assertEqual(signature([(1, 5), (2, 7)]), signature([(2, 7), (1, 5)]))
        self.assertNotEqual(signature([(1, 5)]), signature([(1, 5), (1, 5)]))
        with TemporaryDirectory() as directory:
            raw = Path(directory)
            (raw / "ratings.csv").write_text(
                "userId,movieId,rating,timestamp\n1,5,4.5,0\n2,5,4,0\n1,6,0.5,0\n"
            )
            users, movies = score_reference(raw)
        self.assertEqual(sorted(users), [(1, 2, 10), (2, 1, 8)])
        self.assertEqual(sorted(movies), [(5, 2, 17), (6, 1, 1)])

    def test_task_metrics_use_only_grouped_successful_tasks(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertFalse(event_metrics(root)["available"])
            events = [
                {"Event": "SparkListenerJobStart", "Stage IDs": [1], "Properties": {"spark.jobGroup.id": "x"}},
                {"Event": "SparkListenerTaskEnd", "Stage ID": 1, "Task End Reason": {"Reason": "Success"},
                 "Task Metrics": {"Shuffle Read Metrics": {"Local Bytes Read": 20, "Remote Bytes Read": 3},
                                  "Shuffle Write Metrics": {"Shuffle Bytes Written": 24},
                                  "Memory Bytes Spilled": 10}},
                {"Event": "SparkListenerTaskEnd", "Stage ID": 1, "Task End Reason": {"Reason": "Failed"},
                 "Task Metrics": {"Disk Bytes Spilled": 555}},
            ]
            (root / "events_1").write_text("\n".join(map(json.dumps, events)) + "\n")
            actual = event_metrics(root)
        self.assertEqual(actual, {"available": True, "scenarios": {"x": {
            "successful_tasks": 1, "shuffle_read_bytes": 23, "shuffle_write_bytes": 24,
            "memory_spilled_bytes": 10, "disk_spilled_bytes": 0,
        }}})


@unittest.skipUnless(os.environ.get("MOVIEVERSE_RUN_OPTIMIZATION_TEST") == "1"
                     and JAVA_HOME and importlib.util.find_spec("pyspark"),
                     "requires PySpark and explicit optimization live opt-in")
class OptimizationIntegrationTests(unittest.TestCase):
    def test_partition_join_aqe_skew_and_cache_correctness(self):
        script = Path(__file__).with_name("smoke.py")
        run = subprocess.run([sys.executable, "-B", script, "--python", sys.executable,
                              "--java-home", JAVA_HOME, "--optimize"],
                             capture_output=True, text=True, timeout=270)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        evidence = json.loads(Path(run.stdout.split("Evidence: ", 1)[1].strip()).read_text())
        lab = evidence["optimization"]
        self.assertEqual(lab["source"]["ratings"], 100836)
        self.assertEqual([lab["shuffles"][f"shuffle_{n}"]["actual_output_partitions"] for n in PARTITIONS],
                         list(PARTITIONS))
        self.assertEqual(sum(lab["partitions"]["coalesce_two"]["counts"]), 100836)
        self.assertEqual(lab["joins"]["join_broadcast"]["join_operator"], "BroadcastHashJoin")
        self.assertEqual(lab["joins"]["join_sort_merge"]["join_operator"], "SortMergeJoin")
        self.assertEqual(len({v["fingerprint"] for v in lab["aqe"].values()}), 1)
        self.assertGreaterEqual(lab["skew"]["layouts"]["skewed_16"]["maximum"], 1792)
        self.assertEqual(len({v["fingerprint"] for v in lab["cache"].values()}), 1)
        self.assertTrue(lab["cache_released"] and lab["settings_restored"])
        self.assertFalse(evidence["cleanup_signals"])
