"""Bounded local SparkSession smoke test for the isolated MovieVerse lab."""

import argparse
from collections import defaultdict
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlparse

MIB = 1024**2
MAX_RSS = 2048 * MIB
MAX_SCRATCH = 3072 * MIB
APP = "MovieVerse-PySpark-Smoke"
FIXTURE = ((1, 10, 4.5), (2, 10, 3.5), (1, 20, 4.0))
EXPECTED = {"count": 3, "rating_sum": 12.0, "mean_rating": 4.0,
            "users": 2, "movies": 2}
SCHEMA = "user_id INT, movie_id INT, rating DOUBLE"


def runtime_directory(parent):
    if parent != Path("/tmp"):
        raise ValueError("Use /tmp as the Spark scratch parent")
    return Path(tempfile.mkdtemp(prefix="movieverse-spark-", dir=parent))


def validate_scratch(root):
    if (root.parent != Path("/tmp") or not root.name.startswith("movieverse-spark-")
            or root.resolve(strict=True) != root or not root.is_dir()
            or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077):
        raise ValueError("Expected an owned private Spark scratch directory")
    for name in ("tmp", "local", "warehouse", "conf"):
        path = root / name
        if path.resolve(strict=True) != path or not path.is_dir():
            raise ValueError("Expected guarded Spark scratch subdirectories")


def settings(root, python):
    return {
        "spark.master": "local[2]",
        "spark.app.name": APP,
        "spark.driver.memory": "768m",
        "spark.driver.extraJavaOptions": f"-Djava.io.tmpdir={root / 'tmp'}",
        "spark.sql.shuffle.partitions": "4",
        "spark.default.parallelism": "2",
        "spark.sql.session.timeZone": "UTC",
        "spark.ui.enabled": "false",
        "spark.driver.bindAddress": "127.0.0.1",
        "spark.driver.host": "127.0.0.1",
        "spark.pyspark.python": str(python),
        "spark.pyspark.driver.python": str(python),
        "spark.local.dir": str(root / "local"),
        "spark.sql.warehouse.dir": (root / "warehouse").as_uri(),
        "spark.sql.catalogImplementation": "in-memory",
    }


def environment(root, python, java_home):
    return {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "HOME": str(root),
        "JAVA_HOME": str(java_home),
        "TMPDIR": str(root / "tmp"),
        "SPARK_LOCAL_IP": "127.0.0.1",
        "SPARK_CONF_DIR": str(root / "conf"),
        "PYSPARK_PYTHON": str(python),
        "PYSPARK_DRIVER_PYTHON": str(python),
        "PYSPARK_SUBMIT_ARGS": "--driver-memory 768m pyspark-shell",
    }


def reconcile(dataframe, sql, filtered):
    if dataframe != EXPECTED or sql != EXPECTED or filtered != [(1, 10, 4.5), (1, 20, 4.0)]:
        raise RuntimeError("Spark results differ from the independent fixture expectations")


def process_group(group):
    processes = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
            if int(fields[2]) != group or fields[0] == "Z":
                continue
            argv = (entry / "cmdline").read_bytes().split(b"\0")
            kind = "jvm" if Path(os.fsdecode(argv[0])).name == "java" else "python"
            if any(b"pyspark.daemon" in arg or b"pyspark.worker" in arg for arg in argv):
                kind = "python_worker_or_daemon"
            processes[int(entry.name)] = (kind, int(fields[21]) * os.sysconf("SC_PAGE_SIZE"))
        except (OSError, ValueError, IndexError):
            continue
    return processes


def listeners(processes, group):
    owned = set()
    for pid in processes:
        for attempt in range(3):
            try:
                descriptors = list(Path(f"/proc/{pid}/fd").iterdir())
                for descriptor in descriptors:
                    try:
                        match = re.fullmatch(r"socket:\[(\d+)\]", os.readlink(descriptor))
                    except FileNotFoundError:
                        continue
                    if match:
                        owned.add(match[1])
                break
            except (FileNotFoundError, ProcessLookupError):
                break
            except PermissionError:
                # A JVM or worker can exit after the process-group sample
                # but before its descriptor directory is inspected.
                if pid not in process_group(group):
                    break
                if attempt == 2:
                    raise
                time.sleep(0.05)
    result = set()
    for name in ("tcp", "tcp6"):
        for row in Path("/proc/net", name).read_text().splitlines()[1:]:
            fields = row.split()
            if fields[3] != "0A" or fields[9] not in owned:
                continue
            host, port = fields[1].split(":")
            raw = bytes.fromhex(host)
            address = ipaddress.ip_address(b"".join(raw[i:i + 4][::-1] for i in range(0, len(raw), 4)))
            if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
                address = address.ipv4_mapped
            result.add((str(address), int(port, 16)))
    return result


def stop_group(process):
    signals = []
    for sig in (signal.SIGTERM, signal.SIGKILL):
        if not process_group(process.pid):
            break
        try:
            os.killpg(process.pid, sig)
            signals.append(sig.name)
        except ProcessLookupError:
            break
        deadline = time.monotonic() + 5
        while process_group(process.pid) and time.monotonic() < deadline:
            time.sleep(0.05)
    process.wait(timeout=5)
    if process_group(process.pid):
        raise RuntimeError("Spark process group did not exit")
    return signals


def execute(movielens=False, analytics=False, optimize=False, parquet=False, streaming=False):
    from pyspark import __version__
    from pyspark.sql import SparkSession, functions as F
    import py4j

    root = Path.cwd()
    validate_scratch(root)
    if os.environ.get("HOME") != str(root) or os.environ.get("SPARK_CONF_DIR") != str(root / "conf"):
        raise ValueError("Start the Spark worker through the isolated launcher")
    target = settings(root, Path(sys.executable))
    if optimize or parquet:
        event_dir = root / "events"
        event_dir.mkdir()
        target.update({"spark.eventLog.enabled": "true", "spark.eventLog.dir": event_dir.as_uri(),
                       "spark.eventLog.compress": "false"})
    started = time.monotonic()
    spark = SparkSession.builder.config(map=target).getOrCreate()
    startup_seconds = time.monotonic() - started
    try:
        sc = spark.sparkContext
        effective = sc.getConf()
        actual_settings = {name: spark.conf.get(name) if name.startswith("spark.sql.")
                           else effective.get(name) for name in target}
        warehouse = urlparse(actual_settings["spark.sql.warehouse.dir"])
        if warehouse.scheme != "file" or warehouse.netloc or Path(warehouse.path) != root / "warehouse":
            raise RuntimeError("Unexpected Spark warehouse directory")
        comparable = {**actual_settings, "spark.sql.warehouse.dir": target["spark.sql.warehouse.dir"]}
        # SparkSubmit prepends its own JVM flags. Verify the requested temp directory
        # against the live JVM below, independently of Spark's combined flag string.
        comparable["spark.driver.extraJavaOptions"] = target["spark.driver.extraJavaOptions"]
        if comparable != target or sc.master != "local[2]" or sc.appName != APP:
            raise RuntimeError(f"Unexpected effective Spark settings: {actual_settings}")
        java = sc._jvm.java
        args = list(java.lang.management.ManagementFactory.getRuntimeMXBean().getInputArguments())
        heap = java.lang.Runtime.getRuntime().maxMemory()
        if java.lang.System.getProperty("java.io.tmpdir") != str(root / "tmp"):
            raise RuntimeError("JVM temporary directory escaped guarded scratch")
        if "-Xmx768m" not in args or heap != 768 * MIB:
            raise RuntimeError(f"Unexpected effective JVM heap: {heap}")
        idle_peak = 0
        for _ in range(5):
            rss = sum(rss for kind, rss in process_group(os.getpgrp()).values() if kind == "jvm")
            idle_peak = max(idle_peak, rss)
            time.sleep(0.1)

        began = time.monotonic()
        frame = spark.createDataFrame(FIXTURE, SCHEMA)
        if frame.schema.simpleString() != "struct<user_id:int,movie_id:int,rating:double>" or frame.count() != 3:
            raise RuntimeError("Unexpected Spark fixture schema or row count")
        filtered = [tuple(row) for row in frame.filter(F.col("rating") >= 4).orderBy("movie_id").collect()]
        df = frame.agg(F.count("*").alias("count"), F.sum("rating").alias("rating_sum"),
                       F.avg("rating").alias("mean_rating"),
                       F.count_distinct("user_id").alias("users"),
                       F.count_distinct("movie_id").alias("movies")).first().asDict()
        frame.createOrReplaceTempView("ratings")
        sql = spark.sql("""
            SELECT count(*) AS count, sum(rating) AS rating_sum, avg(rating) AS mean_rating,
                   count(DISTINCT user_id) AS users, count(DISTINCT movie_id) AS movies
            FROM ratings
        """).first().asDict()
        reconcile(df, sql, filtered)

        def python_worker(value):
            import os
            import sys
            return value * value, sys.executable, sys.version.split()[0], os.getpid()

        workers = sc.parallelize([2, 3], 2).map(python_worker).collect()
        if ([row[0] for row in workers] != [4, 9]
                or any(row[1:3] != (sys.executable, sys.version.split()[0]) for row in workers)
                or any(row[3] == os.getpid() for row in workers)):
            raise RuntimeError("Python worker executable, version, or output did not reconcile")
        result = {
            "spark": spark.version, "pyspark": __version__, "py4j": py4j.__version__,
            "python": sys.version.split()[0], "java": java.lang.System.getProperty("java.runtime.version"),
            "driver_max_heap_bytes": heap, "effective_settings": actual_settings,
            "startup_seconds": startup_seconds, "idle_jvm_peak_rss_bytes": idle_peak,
            "workload_seconds": time.monotonic() - began, "dataframe": df, "sql": sql,
            "filtered": filtered, "schema": frame.schema.simpleString(),
            "worker_executables": sorted({row[1] for row in workers}),
            "worker_versions": sorted({row[2] for row in workers}),
            "worker_processes_observed": len({row[3] for row in workers}),
            "worker_values": [row[0] for row in workers],
        }
        if movielens:
            from movielens import exercise

            began = time.monotonic()
            raw = Path(__file__).resolve().parents[3] / "data/raw"
            result["movielens"] = exercise(spark, root, raw)
            result["movielens"]["total_seconds"] = time.monotonic() - began
        if analytics:
            from analytics import exercise

            raw = Path(__file__).resolve().parents[3] / "data/raw"
            result["analytics"] = exercise(spark, raw)
        if optimize:
            from optimization import exercise

            raw = Path(__file__).resolve().parents[3] / "data/raw"
            result["optimization"] = exercise(spark, root, raw)
        if parquet:
            from parquet_benchmark import exercise

            raw = Path(__file__).resolve().parents[3] / "data/raw"
            result["parquet"] = exercise(spark, root, raw)
        if streaming:
            from streaming import exercise

            raw = Path(__file__).resolve().parents[3] / "data/raw"
            result["streaming"] = exercise(spark, root, raw)
    finally:
        started = time.monotonic()
        spark.stop()
    result["session_shutdown_seconds"] = time.monotonic() - started
    if optimize:
        from optimization_evidence import event_metrics

        result["optimization"]["task_metrics"] = event_metrics(event_dir)
    if parquet:
        from optimization_evidence import event_metrics

        result["parquet"]["task_metrics"] = event_metrics(event_dir, include_input=True)
        result["parquet"]["event_log_file_bytes"] = sum(
            path.stat().st_size for path in event_dir.rglob("*") if path.is_file())
    with (root / "worker-result.json").open("x") as report:
        json.dump(result, report)


def run(python, java_home, movielens=False, analytics=False, optimize=False, parquet=False, streaming=False):
    if (not python.is_absolute() or not python.is_file() or not java_home.is_absolute()
            or not (java_home / "bin/java").is_file()):
        raise ValueError("Supply an absolute Python interpreter and Java home")
    if shutil.disk_usage("/tmp").free < MAX_SCRATCH:
        raise RuntimeError("Spark scratch filesystem lacks investigation headroom")
    root = runtime_directory(Path("/tmp"))
    print(f"Spark scratch directory: {root}", flush=True)
    for directory in ("tmp", "local", "warehouse", "conf"):
        (root / directory).mkdir()
    env = environment(root, python, java_home.resolve())
    version = subprocess.check_output([python, "-B", "-c",
                                       "import sys; print(sys.version.split()[0])"],
                                      env=env, timeout=5, text=True).strip()
    if not version.startswith("3.12."):
        raise ValueError("The Spark lab requires Python 3.12")
    peaks = defaultdict(int)
    scenario_peaks = defaultdict(int)
    seen = set()
    cgroup = Path("/sys/fs/cgroup/memory.current")
    started = time.monotonic()
    last_disk_check = 0.0
    with (root / "spark.stdout").open("x") as out, (root / "spark.stderr").open("x") as err:
        command = [python, "-B", str(Path(__file__).resolve()), "--worker"]
        if movielens:
            command.append("--movielens")
        if analytics:
            command.append("--analytics")
        if optimize:
            command.append("--optimize")
        if parquet:
            command.append("--parquet")
        if streaming:
            command.append("--streaming")
        proc = subprocess.Popen(command,
                                cwd=root, env=env, stdout=out, stderr=err, start_new_session=True)
        try:
            while proc.poll() is None:
                now = time.monotonic()
                processes = process_group(proc.pid)
                totals = defaultdict(int)
                for kind, rss in processes.values():
                    totals[kind] += rss
                totals["combined"] = sum(totals.values())
                if cgroup.is_file():
                    totals["cgroup"] = int(cgroup.read_text())
                for name, value in totals.items():
                    peaks[name] = max(peaks[name], value)
                if optimize or parquet:
                    try:
                        scenario = (root / "current-scenario").read_text(encoding="ascii")
                    except FileNotFoundError:
                        scenario = "startup_and_smoke"
                    scenario_peaks[scenario] = max(scenario_peaks[scenario], totals["combined"])
                seen.update(listeners(processes, proc.pid))
                if any(not ipaddress.ip_address(host).is_loopback for host, _ in seen):
                    raise RuntimeError("Spark opened a non-loopback listener")
                with Path("/proc/meminfo").open() as meminfo:
                    available_kib = next(int(row.split()[1]) for row in meminfo
                                         if row.startswith("MemAvailable:"))
                if available_kib * 1024 < 512 * MIB:
                    raise RuntimeError("Available host memory fell below 512 MiB")
                if totals["combined"] > MAX_RSS or now - started > (300 if parquet or streaming else 240 if optimize else 180 if analytics else 120):
                    raise RuntimeError("Spark smoke exceeded its memory or time threshold")
                if now - last_disk_check >= 2:
                    usage = int(subprocess.check_output(["/usr/bin/du", "-sB1", root], timeout=5).split()[0])
                    if usage > MAX_SCRATCH:
                        raise RuntimeError("Spark scratch allocation exceeded its threshold")
                    last_disk_check = now
                time.sleep(0.15)
            if proc.returncode:
                raise RuntimeError(f"Spark smoke exited {proc.returncode}. See {root / 'spark.stderr'}")
            grace = time.monotonic() + 2
            while process_group(proc.pid) and time.monotonic() < grace:
                time.sleep(0.05)
        finally:
            cleanup_signals = stop_group(proc)
    # Kernel listener teardown can lag behind process exit. Allow a short
    # bounded interval while still failing if any observed port remains open.
    closing_ports = {port for _, port in seen}
    deadline = time.monotonic() + 5
    while closing_ports:
        active_ports = {
            int(fields[1].split(":")[-1], 16)
            for table in ("tcp", "tcp6")
            for fields in (row.split() for row in Path("/proc/net", table).read_text().splitlines()[1:])
            if fields[3] == "0A"
        }
        remaining = closing_ports & active_ports
        if not remaining:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Previously observed Spark ports are still listening: {sorted(remaining)}")
        time.sleep(0.1)
    if not seen:
        raise RuntimeError("No Spark sockets were observed during the smoke")
    report = json.loads((root / "worker-result.json").read_text())
    report.update(peak_sampled_rss_bytes=dict(peaks), observed_loopback_listeners=sorted(seen),
                  cleanup_signals=cleanup_signals,
                  runtime_scratch_bytes=int(subprocess.check_output(["/usr/bin/du", "-sB1", root],
                                                                     timeout=5).split()[0]),
                  free_scratch_bytes=shutil.disk_usage(root).free,
                  launcher_seconds=time.monotonic() - started)
    if optimize:
        report["optimization"]["scenario_peak_rss_bytes"] = dict(scenario_peaks)
    if parquet:
        report["parquet"]["scenario_peak_rss_bytes"] = dict(scenario_peaks)
    (root / "smoke-evidence.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(f"SparkSession smoke passed. Evidence: {root / 'smoke-evidence.json'}")


if __name__ == "__main__":
    if sys.argv[1:] in (["--worker"], ["--worker", "--movielens"], ["--worker", "--analytics"],
                       ["--worker", "--optimize"], ["--worker", "--parquet"], ["--worker", "--streaming"]):
        execute(movielens="--movielens" in sys.argv, analytics="--analytics" in sys.argv,
                optimize="--optimize" in sys.argv, parquet="--parquet" in sys.argv,
                streaming="--streaming" in sys.argv)
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--python", required=True, type=Path)
        parser.add_argument("--java-home", required=True, type=Path)
        workload = parser.add_mutually_exclusive_group()
        workload.add_argument("--movielens", action="store_true", help="also verify the read-only MovieLens CSVs")
        workload.add_argument("--analytics", action="store_true", help="run the read-only SQL and DataFrame queries")
        workload.add_argument("--optimize", action="store_true", help="run bounded Spark optimization exercises")
        workload.add_argument("--parquet", action="store_true", help="run the bounded Parquet benchmark")
        workload.add_argument("--streaming", action="store_true", help="run bounded file streaming")
        args = parser.parse_args()
        def interrupt(_signal, _frame):
            raise KeyboardInterrupt("Spark launcher interrupted")

        signal.signal(signal.SIGTERM, interrupt)
        run(args.python, args.java_home, movielens=args.movielens, analytics=args.analytics,
            optimize=args.optimize, parquet=args.parquet, streaming=args.streaming)
