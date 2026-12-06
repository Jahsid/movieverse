"""Bounded historical Kafka benchmark using disposable topics and SQLite sinks."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from tempfile import mkdtemp
from time import monotonic, sleep

from benchmark_offsets import CommitBatch
from group_offsets import group_config, known_offset
from historical_ratings import canonical, logical_payload, scan, workload
from kafka_lab import BROKER, MAX_SCRATCH, RETENTION, KafkaLab, allocated, verify_topic
from python_clients import producer_config, publish_bytes
from rating_events import decode
from streaming_sink import SQLiteSink

SCENARIOS = [(100, 1, 1), *((1000, policy, repeat) for repeat in (1, 2)
                          for policy in (1, 10, 100)), (10000, 100, 1)]
CRASH = 76


def group_id(topic):
    return "movieverse-lab-" + topic.replace(".", "-")


def read_message(client, topic):
    deadline = monotonic() + 15
    while monotonic() < deadline:
        msg = client.poll(0.2)
        if msg is not None:
            if msg.error() is not None or msg.topic() != topic:
                raise RuntimeError("Unexpected broker record or polling error")
            return msg
    raise TimeoutError("Historical consumer did not receive a record")


def positions(client, topic, partitions, factory):
    requested = [factory(topic, p) for p in range(partitions)]
    deadline = monotonic() + 15
    while True:
        try:
            offsets = client.committed(requested, timeout=min(5, max(0.1, deadline - monotonic())))
            break
        except Exception as error:
            from confluent_kafka import KafkaError, KafkaException

            # The first offset lookup can race internal topic initialization.
            if (not isinstance(error, KafkaException) or not error.args
                    or error.args[0].code() not in {KafkaError.NOT_COORDINATOR,
                                                   KafkaError.COORDINATOR_LOAD_IN_PROGRESS,
                                                   KafkaError.COORDINATOR_NOT_AVAILABLE}
                    or monotonic() >= deadline):
                raise
            sleep(0.2)
    result = {}
    for row in offsets:
        if row.error is not None:
            raise RuntimeError("Could not inspect broker commits")
        low, high = client.get_watermark_offsets(factory(topic, row.partition), timeout=5)
        result[row.partition] = [low, high, known_offset(row.offset)]
    return result


def consume(sink, group, size, policy, expected, partitions, *, interrupt=False, resume=False):
    from confluent_kafka import Consumer, TopicPartition

    client = Consumer(group_config(BROKER, group, "historical-consumer"))
    batch = CommitBatch(client, sink.topic, TopicPartition, policy)
    commits = replays = 0
    db_seconds = commit_seconds = 0.0
    counts = Counter()
    seen = set()
    started = monotonic()
    try:
        initial = positions(client, sink.topic, partitions, TopicPartition)
        client.subscribe([sink.topic], on_assign=batch.assigned,
                         on_revoke=batch.revoked, on_lost=batch.revoked)
        expected_coordinates = set(expected)
        if resume:
            expected_coordinates = {
                (p, o) for p, o in expected if o >= (initial[p][2] or 0)
            }
        for _ in range(len(expected_coordinates) if resume else size):
            msg = read_message(client, sink.topic)
            coordinate = (msg.partition(), msg.offset())
            if (coordinate not in expected_coordinates or coordinate in seen
                    or (msg.key(), msg.value()) != expected[coordinate]):
                raise ValueError("Unexpected coordinate, key or payload")
            seen.add(coordinate)
            tick = monotonic()
            outcome = sink.persist(*coordinate, msg.key(), msg.value())
            db_seconds += monotonic() - tick
            counts[outcome.kind] += 1
            replays += outcome.replayed
            if interrupt and len(seen) == 5:
                os._exit(CRASH)
            tick = monotonic()
            if batch.handled(*coordinate):
                commits += 1
                commit_seconds += monotonic() - tick
        if seen != expected_coordinates:
            raise ValueError("Incomplete historical reconciliation")
        tick = monotonic()
        if batch.flush():
            commits += 1
            commit_seconds += monotonic() - tick
        final = positions(client, sink.topic, partitions, TopicPartition)
        if any(low != 0 or high != (offset or 0) for low, high, offset in final.values()):
            raise ValueError("Unexpected final committed lag")
    finally:
        client.close()
    return {"seconds": monotonic() - started, "db_seconds": db_seconds,
            "commit_seconds": commit_seconds, "commits": commits, "replays": replays,
            "attempts": len(seen), "outcomes": dict(counts), "initial": initial, "final": final}


def logical_fingerprint(values):
    digest = sha256()
    for value in values:
        digest.update(logical_payload(value) + b"\n")
    return digest.hexdigest()


def verify_database(path, expected, size, rating_sum):
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        coordinates = set(db.execute("SELECT partition_id, offset_id FROM processed"))
        result = db.execute("SELECT count(*),sum(rating) FROM accepted").fetchone()
        actual = logical_fingerprint(json.loads(payload) for payload, in db.execute(
            "SELECT payload FROM accepted ORDER BY event_id"))
        if (coordinates != set(expected) or result != (size, rating_sum)
                or db.execute("SELECT count(*) FROM dead_letter").fetchone() != (0,)
                or db.execute("SELECT DISTINCT outcome FROM processed").fetchall() != [("accepted",)]
                or db.execute("PRAGMA integrity_check").fetchone() != ("ok",)
                or db.execute("PRAGMA foreign_key_check").fetchall()):
            raise ValueError("Independent SQLite reconciliation failed")
        return actual


def scope(spec):
    return Path(spec["path"]), spec["cluster"], spec["topic_id"], spec["topic"]


def worker(spec, raw):
    from confluent_kafka import Producer

    size, policy, topic = spec["size"], spec["policy"], spec["topic"]
    tick = monotonic()
    selected = list(workload(raw, size))
    if len(selected) != size:
        raise ValueError("Incomplete workload")
    digest = sha256()
    total = 0
    for row, _, _, _ in selected:
        digest.update(canonical(row))
        total += row[2]
    if spec["expected"] != {"source_fingerprint": digest.hexdigest(), "rating_sum": total / 2}:
        raise ValueError("Workload differs from independently scanned source")
    reference = logical_fingerprint(decode(value) for _, _, _, value in sorted(selected, key=lambda x: x[1]))
    generation_seconds = monotonic() - tick
    tick = monotonic()
    deliveries = publish_bytes(Producer(producer_config(BROKER, 10000)), topic,
                               [(identity, key, value) for _, identity, key, value in selected], 35)
    publish_seconds = monotonic() - tick
    expected = {(d.partition, d.offset): (key, value)
                for d, (_, identity, key, value) in zip(deliveries, selected, strict=True)
                if d.event_id == identity}
    distribution = Counter(p for p, _ in expected)
    if len(expected) != size or any(
        {o for partition, o in expected if partition == p} != set(range(n))
        for p, n in distribution.items()
    ):
        raise ValueError("Acknowledged records did not reconcile")
    group = group_id(topic)
    tick = monotonic()
    if spec["recovery"]:
        with SQLiteSink(*scope(spec)):
            pass
        spec_path = Path(spec["path"]) / "crash-input.json"
        spec_path.write_text(json.dumps({"spec": spec, "records": [
            [p, o, key.decode(), payload.decode()] for (p, o), (key, payload) in expected.items()
        ]}))
        exit_result = subprocess.run([sys.executable, "-B", __file__, "--interrupt", str(spec_path)],
                                     timeout=25, check=False)
        if exit_result.returncode != CRASH:
            raise RuntimeError("Dedicated consumer did not exit at the failure boundary")
        with SQLiteSink(*scope(spec), reopen=True) as sink:
            if sink.db.execute("SELECT count(*) FROM accepted").fetchone() != (5,):
                raise ValueError("Expected five durable records after interruption")
            recovered = consume(sink, group, size, policy, expected, 1, resume=True)
        if (recovered["initial"][0][2], recovered["replays"]) != (
            (4, 1) if policy == 1 else (None, 5)
        ):
            raise ValueError("Unexpected post-interruption offset or replay window")
        primary = recovered
    else:
        with SQLiteSink(*scope(spec)) as sink:
            primary = consume(sink, group, size, policy, expected, spec["partitions"])
        if primary["replays"] or primary["outcomes"] != {"accepted": size}:
            raise ValueError("Unexpected primary processing outcomes")
    processing_seconds = monotonic() - tick
    database = Path(spec["path"]) / "streaming-sink.sqlite"
    before = verify_database(database, expected, size, total / 2)
    persisted_bytes = sha256(database.read_bytes()).hexdigest()
    with SQLiteSink(*scope(spec), reopen=True) as sink:
        replay = consume(sink, group + "-replay", size, policy, expected, spec["partitions"])
    after = verify_database(database, expected, size, total / 2)
    if (before != reference or after != reference or replay["replays"] != size
            or sha256(database.read_bytes()).hexdigest() != persisted_bytes):
        raise ValueError("Historical replay altered accepted logical results")
    return {"records": size, "acknowledged": len(deliveries), "policy": policy,
            "repeat": spec["repeat"], "recovery": spec["recovery"], "generation_seconds": generation_seconds,
            "publish_seconds": publish_seconds, "processing_seconds": processing_seconds,
            "end_to_end_seconds": generation_seconds + publish_seconds + processing_seconds,
            "acknowledged_per_second": size / publish_seconds,
            "durably_handled_per_second": size / primary["seconds"] if not spec["recovery"] else None,
            "rating_sum": total / 2, "logical_fingerprint": after, "distribution": distribution,
            "database_bytes": database.stat().st_size, "primary": primary, "replay": replay}


def run(binary_dir, java_home, raw):
    start = monotonic()
    tick = monotonic()
    summary = scan(raw, (10, 100, 1000, 10000))
    scan_seconds = monotonic() - tick
    lab = KafkaLab(binary_dir, java_home)
    roots = []
    reports = []
    try:
        startup = lab.start()
        idle_storage = lab.storage()
        for index, (size, policy, repeat) in enumerate([*SCENARIOS, (10, 1, 1), (10, 10, 1)]):
            recovery = size == 10
            topic = f"movieverse.ratings.historical-{index}.v1"
            partitions = 1 if recovery else 3
            args = ("--bootstrap-server", BROKER, "--topic", topic)
            settings = tuple(arg for k, v in RETENTION.items() for arg in ("--config", f"{k}={v}"))
            lab.command(f"create-{index}", "kafka-topics", *args, "--create", "--partitions",
                        str(partitions), "--replication-factor", "1", *settings)
            description = lab.command(f"describe-{index}", "kafka-topics", *args, "--describe").decode()
            verify_topic(description, topic, partitions)
            topic_id = re.search(r"TopicId:\s*([A-Za-z0-9_-]{22})(?=\s)", description)[1]
            root = Path(mkdtemp(prefix="movieverse-kafka-topics-", dir="/tmp"))
            roots.append(root)
            spec = {"path": str(root), "cluster": (lab.diagnostics / "cluster-id.out").read_text().strip(),
                    "topic_id": topic_id, "topic": topic, "size": size, "policy": policy,
                    "repeat": repeat, "partitions": partitions, "recovery": recovery,
                    "expected": summary["selected"][size]}
            config = root / "benchmark-input.json"
            config.write_text(json.dumps(spec))
            output = root / "benchmark-output.json"
            with output.open("wb") as out, (root / "benchmark.err").open("wb") as err:
                proc = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "--worker",
                                         str(config), str(raw)], cwd=lab.root, env=lab.environment,
                                        stdout=out, stderr=err, start_new_session=True)
                lab.processes.append(proc)
                tick = monotonic()
                while proc.poll() is None:
                    if monotonic() - tick > 155 or sum(map(allocated, [lab.root, *roots])) > MAX_SCRATCH:
                        raise RuntimeError("Historical workload exceeded time or scratch threshold")
                    lab.sample()
                    sleep(0.2)
            if proc.returncode:
                raise RuntimeError(f"Historical worker failed; inspect {root / 'benchmark.err'}")
            reports.append(json.loads(output.read_text()))
            print(f"Verified {size} records, commit size {policy}, repetition {repeat}", flush=True)
    finally:
        lab.stop()
    result = {"startup": startup, "dataset": summary, "source_scan_seconds": scan_seconds,
              "idle_storage": idle_storage, "final_storage": lab.storage(), "runs": reports,
              "peak_rss_bytes": lab.peak_rss, "peak_cgroup_bytes": lab.peak_cgroup,
              "scratch_bytes": sum(map(allocated, [lab.root, *roots])),
              "launcher_seconds": monotonic() - start}
    evidence = lab.root / "historical-evidence.json"
    evidence.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(f"Evidence: {evidence}")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--worker":
        print(json.dumps(worker(json.loads(Path(sys.argv[2]).read_text()), Path(sys.argv[3]))))
    elif len(sys.argv) == 3 and sys.argv[1] == "--interrupt":
        data = json.loads(Path(sys.argv[2]).read_text())
        records = {(p, o): (key.encode(), payload.encode()) for p, o, key, payload in data["records"]}
        with SQLiteSink(*scope(data["spec"]), reopen=True) as sink:
            consume(sink, group_id(sink.topic), len(records), data["spec"]["policy"],
                    records, 1, interrupt=True)
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--raw", type=Path, default=Path("data/raw"))
        parser.add_argument("--binary-dir", type=Path, required=True)
        parser.add_argument("--java-home", type=Path, required=True)
        args = parser.parse_args()
        run(args.binary_dir, args.java_home, args.raw.resolve(strict=True))
