"""Run the bounded SQLite recovery exercise against an isolated Kafka broker."""

import argparse
from collections import Counter
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic, sleep

from group_offsets import group_config, known_offset
from kafka_lab import BROKER, RETENTION, KafkaLab, allocated, verify_topic
from python_clients import producer_config, publish_bytes
from rating_events import encode, event_key, fixture
from streaming_sink import SQLiteSink, process_and_commit

TOPIC = "movieverse.ratings.sink.v1"
GROUP = "movieverse-lab-sink"
CRASH = 76


class InjectedFailure(RuntimeError):
    pass


def fail():
    raise InjectedFailure("Controlled interruption")


def rows():
    first, _, update, *_ = fixture()
    final = fixture()[3]
    invalid = [
        (b"{", {}), (None, {"rating": None}), (None, {"user_id": 0}),
        (None, {"rating": 4.2}), (None, {"schema_version": 2}),
        (None, {"event_time": "bad"}), (None, {}), (None, {"movie_id": -1}),
    ]
    result = [(event_key(first), encode(first)), (event_key(update), encode(update))]
    for index, (raw, changes) in enumerate(invalid):
        event = dict(first, **changes)
        if index == 1:
            del event["rating"]
        key = b"999:999" if index == 6 else event_key(first)
        result.append((key, raw if raw is not None else json.dumps(event).encode()))
    result.insert(3, (event_key(final), encode(final)))
    return result + [
        (event_key(first), encode(first)),
        (event_key(first), encode(dict(first, produced_at="2026-01-01T00:02:00Z"))),
        (event_key(first), encode(dict(first, rating=1))),
    ]


@contextmanager
def subscriber(member, group=GROUP):
    from confluent_kafka import Consumer
    client = Consumer(group_config(BROKER, group, member))
    try:
        client.subscribe([TOPIC])
        yield client
    finally:
        client.close()


def consume(client, limit=15):
    deadline = monotonic() + limit
    while monotonic() < deadline:
        msg = client.poll(0.2)
        if msg is not None:
            if msg.error() is not None or msg.topic() != TOPIC:
                raise RuntimeError("Unexpected Kafka record or polling error")
            return msg
    raise TimeoutError("No fixture record before deadline")


def snapshot(client, tp):
    low, high = client.get_watermark_offsets(tp(TOPIC, 0), timeout=5)
    row, = client.committed([tp(TOPIC, 0)], timeout=5)
    if row.error is not None:
        raise RuntimeError("Could not inspect committed position")
    return [low, high, known_offset(row.offset)]


def check(condition, label):
    if not condition:
        raise RuntimeError(f"Recovery check failed: {label}")


def worker(root, cluster, topic_id):
    from confluent_kafka import Producer, TopicPartition
    expected = rows()
    started = monotonic()
    deliveries = publish_bytes(Producer(producer_config(BROKER, 5000)), TOPIC,
                               [(str(i), key, value) for i, (key, value) in enumerate(expected)], 12)
    check([(d.partition, d.offset) for d in deliveries] == [(0, i) for i in range(len(expected))],
          "acknowledged offsets")
    report = {"acknowledged": len(deliveries), "publish_seconds": monotonic() - started,
              "attempts": [], "positions": {}}
    processing_started = monotonic()
    report["fixture_payload_bytes"] = sum(len(payload) for _, payload in expected)
    scope = (root, cluster, topic_id, TOPIC)

    def step(client, sink, offset, **hooks):
        start = monotonic()
        msg = consume(client)
        check((msg.partition(), msg.offset(), msg.key(), msg.value()) == (0, offset, *expected[offset]),
              f"fetched bytes at {offset}")
        attempt = {"offset": offset}
        report["attempts"].append(attempt)
        try:
            outcome, db_time, commit_time = process_and_commit(
                sink, client, TopicPartition, 0, offset, msg.key(), msg.value(), **hooks)
        except InjectedFailure:
            attempt["interrupted"] = next(iter(hooks))
        else:
            attempt.update(outcome=outcome.kind, replayed=outcome.replayed,
                           db_seconds=db_time, commit_seconds=commit_time)
        attempt["seconds"] = monotonic() - start

    with SQLiteSink(*scope) as sink, subscriber("rollback") as client:
        step(client, sink, 0, before_commit=fail)
        check(all(sink.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
                  for table in ("accepted", "processed", "frontier")), "rolled back writes")
        report["positions"]["rollback"] = snapshot(client, TopicPartition)
        check(report["positions"]["rollback"][2] is None, "rollback left no offset")

    with SQLiteSink(*scope, reopen=True) as sink, subscriber("recover") as client:
        step(client, sink, 0)
        report["positions"]["rollback_recovered"] = snapshot(client, TopicPartition)
        check(report["positions"]["rollback_recovered"][2] == 1, "rollback recovery commit")
        step(client, sink, 1, after_commit=fail)
        report["positions"]["accepted_before_commit"] = snapshot(client, TopicPartition)
        check(report["positions"]["accepted_before_commit"][2] == 1, "accepted failure left offset unchanged")

    with SQLiteSink(*scope, reopen=True) as sink, subscriber("accepted-replay") as client:
        step(client, sink, 1)
        step(client, sink, 2, after_commit=fail)
        report["positions"]["rejected_before_commit"] = snapshot(client, TopicPartition)
        check(report["positions"]["rejected_before_commit"][2] == 2, "rejected failure left offset unchanged")

    with SQLiteSink(*scope, reopen=True) as sink, subscriber("rejected-replay") as client:
        step(client, sink, 2)
        report["positions"]["before_crash"] = snapshot(client, TopicPartition)
        check(report["positions"]["before_crash"][2] == 3, "rejected replay commit")

    started = monotonic()
    crashed = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--crash",
                              str(root), cluster, topic_id], timeout=25, check=False)
    check(crashed.returncode == CRASH, "actual exit at post-database boundary")
    report["attempts"].append({"offset": 3, "interrupted": "os._exit", "seconds": monotonic() - started})

    started = monotonic()
    with SQLiteSink(*scope, reopen=True) as sink, subscriber("restart") as client:
        check(sink.db.execute("SELECT outcome FROM processed WHERE partition_id=0 AND offset_id=3").fetchone()
              == ("accepted",), "fresh connection sees abrupt exit write")
        report["positions"]["after_crash"] = snapshot(client, TopicPartition)
        check(report["positions"]["after_crash"][2] == 3, "abrupt exit left offset unchanged")
        for i in range(3, len(expected)):
            step(client, sink, i)
        report["recovery_seconds"] = monotonic() - started
        report["processing_seconds"] = monotonic() - processing_started
        report["positions"]["complete"] = snapshot(client, TopicPartition)
        check(report["positions"]["complete"] == [0, len(expected), len(expected)], "zero final lag")

    started = monotonic()
    with SQLiteSink(*scope, reopen=True) as sink, subscriber("historical", GROUP + "-replay") as client:
        before = list(sink.db.iterdump())
        for i in range(len(expected)):
            step(client, sink, i)
        report["positions"]["historical_complete"] = snapshot(client, TopicPartition)
        check(report["positions"]["historical_complete"] == [0, len(expected), len(expected)],
              "historical replay offsets")
        check(before == list(sink.db.iterdump()), "historical replay changed database")
        report["outcomes"] = dict(sink.db.execute("SELECT outcome, count(*) FROM processed GROUP BY outcome"))
        report["accepted"] = sink.db.execute("SELECT event_id, rating FROM accepted ORDER BY event_id").fetchall()
        report["rejection_categories"] = dict(sink.db.execute(
            "SELECT category, count(*) FROM dead_letter GROUP BY category"))
        check(report["outcomes"] == {"accepted": 3, "duplicate": 2, "rejected": 8, "conflict": 1},
              "unique coordinate outcomes")
        check(report["accepted"] == [("synthetic-01", 4.5), ("synthetic-03", 5), ("synthetic-04", 2.5)],
              "accepted IDs and original content")
        check(report["rejection_categories"] == dict(Counter([
            "invalid_json", "invalid_fields", "invalid_identifier", "invalid_rating", "unsupported_version",
            "invalid_timestamp", "key_mismatch", "invalid_identifier", "conflicting_event_id"])),
            "dead-letter classification")
        check(sum(bool(row.get("replayed")) for row in report["attempts"]) == 17, "replayed attempts")
        report["rating_sum"] = sink.db.execute("SELECT sum(rating) FROM accepted").fetchone()[0]
        check(report["rating_sum"] == 12.0, "rating sum")
        report["database_bytes"] = sink.path.stat().st_size
        report["replay_seconds"] = monotonic() - started
    return report


def crash(root, cluster, topic_id):
    from confluent_kafka import TopicPartition
    with SQLiteSink(root, cluster, topic_id, TOPIC, reopen=True) as sink, subscriber("abrupt") as client:
        msg = consume(client)
        check((msg.partition(), msg.offset(), msg.key(), msg.value()) == (0, 3, *rows()[3]), "crash record")
        process_and_commit(sink, client, TopicPartition, 0, 3, msg.key(), msg.value(),
                           after_commit=lambda: os._exit(CRASH))


def run(binary_dir, java_home):
    lab = KafkaLab(binary_dir, java_home)
    start = monotonic()
    try:
        report = lab.start()
        args = ("--bootstrap-server", BROKER, "--topic", TOPIC)
        configs = tuple(arg for key, value in RETENTION.items() for arg in ("--config", f"{key}={value}"))
        lab.command("sink-create", "kafka-topics", *args, "--create", "--partitions", "1",
                    "--replication-factor", "1", *configs)
        description = lab.command("sink-describe", "kafka-topics", *args, "--describe").decode()
        verify_topic(description, TOPIC, 1)
        topic_id = re.search(r"TopicId:\s*([A-Za-z0-9_-]{22})\b", description)
        check(topic_id is not None, "topic generation ID")
        cluster = (lab.diagnostics / "cluster-id.out").read_text().strip()
        output = lab.diagnostics / "sink-client.out"
        with output.open("wb") as out, (lab.diagnostics / "sink-client.err").open("wb") as err:
            client = subprocess.Popen(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--worker", str(lab.root),
                 cluster, topic_id[1]], cwd=lab.root, env=lab.environment, stdout=out, stderr=err,
                start_new_session=True,
            )
            lab.processes.append(client)
            began = monotonic()
            while client.poll() is None:
                if monotonic() - began > 135:
                    raise TimeoutError("SQLite recovery worker exceeded its deadline")
                lab.sample()
                sleep(0.15)
        check(client.returncode == 0, f"worker exit {client.returncode}; inspect {lab.diagnostics}")
        report.update(json.loads(output.read_bytes()))
    finally:
        lab.stop()
    report.update(peak_combined_rss_bytes=lab.peak_rss, peak_cgroup_bytes=lab.peak_cgroup,
                  scratch_bytes=allocated(lab.root), experiment_seconds=monotonic() - start)
    evidence = lab.root / "sink-evidence.json"
    evidence.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(f"Verified durable processing and replay. Evidence: {evidence}")


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] in {"--worker", "--crash"}:
        action = worker if sys.argv[1] == "--worker" else crash
        print(json.dumps(action(Path(sys.argv[2]), *sys.argv[3:])))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--binary-dir", type=Path, required=True)
        parser.add_argument("--java-home", type=Path, required=True)
        args = parser.parse_args()
        run(args.binary_dir, args.java_home)
