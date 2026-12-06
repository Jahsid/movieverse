"""Verify real Python Kafka delivery and processing separately from unit tests."""

import argparse
from collections import defaultdict
from dataclasses import asdict
import json
from pathlib import Path
import socket
import subprocess
import sys
from time import monotonic, sleep
from uuid import uuid4

from kafka_lab import BROKER, RETENTION, KafkaLab, allocated, offsets, verify_topic
from python_clients import DeliveryFailure, InvalidMessage, PollTimeout, RatingConsumer, producer_config, publish_bytes, publish_events
from rating_events import event_key, fixture, reconcile

VALID_TOPIC = "movieverse.ratings.python.v1"
INVALID_TOPIC = "movieverse.ratings.invalid.v1"
TOPICS = {VALID_TOPIC: 3, INVALID_TOPIC: 1}


def worker() -> dict:
    from confluent_kafka import Producer, __version__, libversion

    events = fixture()
    started = monotonic()
    deliveries = publish_events(BROKER, VALID_TOPIC, events)
    producer_seconds = monotonic() - started

    consumed = defaultdict(list)
    started = monotonic()
    deadline = started + 12
    with RatingConsumer(BROKER, VALID_TOPIC, "movieverse-lab-valid-" + uuid4().hex) as consumer:
        for _ in events:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise PollTimeout("Fixture consumption deadline elapsed")
            record = consumer.poll_validated(remaining)
            consumed[record.partition].append(record)
    consumer_seconds = monotonic() - started
    assignments = reconcile(events, consumed)
    if {(a["event_id"], a["partition"], a["offset"]) for a in assignments} != {
        (d.event_id, d.partition, d.offset) for d in deliveries
    }:
        raise ValueError("Acknowledged metadata did not match consumed metadata")

    try:
        publish_events(BROKER, VALID_TOPIC, [{**events[0], "rating": 3.25}])
    except ValueError as error:
        if "half-star" not in str(error):
            raise
        invalid_rating = "rejected before opening a producer"
    else:
        raise RuntimeError("Invalid rating was accepted")

    bad_version = json.dumps({**events[0], "schema_version": 2}).encode()
    malformed = publish_bytes(Producer(producer_config(BROKER, 3000)), INVALID_TOPIC,
                              [("bad-json", b"1:10", b"{"), ("bad-version", event_key(events[0]), bad_version)], 8)
    errors = []
    with RatingConsumer(BROKER, INVALID_TOPIC, "movieverse-lab-invalid-" + uuid4().hex) as consumer:
        for category, receipt in zip(("invalid_json", "unsupported_schema"), malformed, strict=True):
            try:
                consumer.poll_validated(10)
            except InvalidMessage as error:
                if (error.category, error.partition, error.offset) != (category, receipt.partition, receipt.offset):
                    raise
                errors.append({"category": error.category, "partition": error.partition, "offset": error.offset})
            else:
                raise RuntimeError("Malformed message unexpectedly validated")
        started = monotonic()
        try:
            consumer.poll_validated(0.5)
        except PollTimeout:
            empty_poll_seconds = monotonic() - started
        else:
            raise RuntimeError("Unexpected extra record on malformed topic")

    # Keep this port bound but without a listener to make connection refusal deterministic.
    with socket.socket() as closed_port:
        closed_port.bind(("127.0.0.1", 0))
        address = f"127.0.0.1:{closed_port.getsockname()[1]}"
        started = monotonic()
        try:
            publish_events(address, VALID_TOPIC, events[:1], message_timeout_ms=1500, deadline_seconds=5)
        except DeliveryFailure as error:
            if error.queued != 1 or error.delivered or "_MSG_TIMED_OUT" not in error.failures.values():
                raise
            unavailable = {"queued": error.queued, "acknowledged": len(error.delivered),
                           "errors": error.failures, "seconds": round(monotonic() - started, 3)}
        else:
            raise RuntimeError("Unavailable broker unexpectedly acknowledged a message")

    return {
        "client_version": __version__, "native_library_version": libversion()[0],
        "acknowledged": len(deliveries), "consumed": sum(map(len, consumed.values())),
        "delivery_metadata": [asdict(item) for item in deliveries], "consumed_metadata": assignments,
        "producer_seconds": round(producer_seconds, 3), "consumer_seconds": round(consumer_seconds, 3),
        "invalid_rating": invalid_rating, "malformed_messages": errors,
        "poll_timeout_seconds": round(empty_poll_seconds, 3), "unavailable_broker": unavailable,
    }


def run_experiment(binary_dir: Path, java_home: Path) -> None:
    lab = KafkaLab(binary_dir, java_home)
    started = monotonic()
    try:
        result = lab.start()
        result["idle_storage"] = lab.storage()
        for topic, partitions in TOPICS.items():
            args = ("--bootstrap-server", BROKER, "--topic", topic)
            settings = tuple(arg for key, value in RETENTION.items() for arg in ("--config", f"{key}={value}"))
            lab.command(topic + "-create", "kafka-topics", *args, "--create",
                        "--partitions", str(partitions), "--replication-factor", "1", *settings)
            description = lab.command(topic + "-describe", "kafka-topics", *args, "--describe")
            verify_topic(description.decode(), topic, partitions)
        worker_output = lab.diagnostics / "python-client.out"
        env = {"PATH": "/usr/bin:/bin", "HOME": str(lab.root), "LANG": "C.UTF-8"}
        with worker_output.open("wb") as out, (lab.diagnostics / "python-client.err").open("wb") as err:
            proc = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "--worker"],
                                    cwd=lab.root, env=env, stdout=out, stderr=err, start_new_session=True)
            lab.processes.append(proc)
            worker_start = monotonic()
            while proc.poll() is None:
                lab.sample()
                if monotonic() - worker_start >= 55:
                    raise TimeoutError(f"Python client experiment exceeded its bound. See {lab.diagnostics}")
                sleep(0.15)
        if proc.returncode:
            raise RuntimeError(f"Python client experiment failed ({proc.returncode}). See {lab.diagnostics}")
        result.update(json.loads(worker_output.read_bytes()))
        result["end_offsets"] = {}
        for topic, partitions in TOPICS.items():
            raw = lab.command(topic + "-offsets", "kafka-get-offsets",
                              "--bootstrap-server", BROKER, "--topic", topic, "--time", "latest")
            result["end_offsets"][topic] = offsets(raw.decode(), topic, partitions)
        counts = {partition: 0 for partition in range(3)}
        for row in result["consumed_metadata"]:
            counts[row["partition"]] += 1
        if result["end_offsets"] != {VALID_TOPIC: counts, INVALID_TOPIC: {0: 2}}:
            raise ValueError("Fresh topic offsets do not reconcile with observed records")
        result["final_storage"] = lab.storage()
    finally:
        lab.stop()
    result.update(peak_combined_rss_bytes=lab.peak_rss, peak_cgroup_bytes=lab.peak_cgroup,
                  scratch_bytes=allocated(lab.root), after_shutdown_storage=lab.storage(),
                  experiment_seconds=round(monotonic() - started, 3))
    (lab.root / "python-evidence.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        print(json.dumps(worker()))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--binary-dir", type=Path, required=True)
        parser.add_argument("--java-home", type=Path, required=True)
        args = parser.parse_args()
        run_experiment(args.binary_dir, args.java_home)
