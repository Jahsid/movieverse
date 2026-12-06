"""Single-node consumer coordination and replay using fresh synthetic topics."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic, sleep
from uuid import uuid4

from group_offsets import (
    GroupMember, ProcessingJournal, assignment_snapshot, commit_offsets, full_coverage,
    known_offset, offset_snapshot, poll_next, reconcile_range,
)
from kafka_lab import BROKER, RETENTION, KafkaLab, allocated, offsets, verify_topic
from python_clients import publish_events
from rating_events import Record, encode, event_key, fixture

TOPIC = "movieverse.ratings.groups.v1"
PARTITIONS = 3


def read_stable(members: list[GroupMember], timeout=15) -> tuple[dict, float]:
    began = monotonic()
    prior = None
    since = began
    while monotonic() - began < timeout:
        for member in members:
            if member.poll(0.05) is not None:
                raise RuntimeError("Received data while stabilizing paused group members")
        now = monotonic()
        current = assignment_snapshot(members)
        callback_owners = {
            m.name: (m.transitions[-1]["action"], m.transitions[-1]["partitions"])
            for m in members if m.transitions
        }
        if current != prior:
            prior, since = current, now
        if (now - since >= 0.3 and full_coverage(current, PARTITIONS)
                and callback_owners == {m.name: ("assign", current[m.name]) for m in members}):
            return current, round(now - began, 3)
    raise TimeoutError("Partition assignments did not stabilize")


def inspect_active_group(bin_dir: Path, root: Path, group: str) -> dict:
    args = [str(bin_dir / "kafka-consumer-groups.sh"), "--bootstrap-server", BROKER,
            "--describe", "--group", group]
    state = subprocess.check_output([*args, "--state"], text=True, timeout=15)
    members = subprocess.check_output([*args, "--members", "--verbose"], text=True, timeout=15)
    if not re.search(r"\brange\s+Stable\s+4\b", state):
        raise ValueError("CLI did not report the expected stable range group")
    (root / "diagnostics/group-state.txt").write_text(state)
    (root / "diagnostics/group-members.txt").write_text(members)
    return {"assignor": "range", "protocol": "classic", "state": "Stable", "members": 4}


def worker(root: Path, bin_dir: Path) -> dict:
    from confluent_kafka import Consumer, TopicPartition

    scope = "movieverse-lab-groups-" + uuid4().hex[:10]
    active = []
    all_members = []

    def open_member(group, name, *, subscribe=True):
        member = GroupMember(BROKER, TOPIC, group, name, Consumer)
        active.append(member)
        all_members.append(member)
        if subscribe:
            member.subscribe()
        return member

    def close(member):
        member.close()
        active.remove(member)

    def requested():
        return [TopicPartition(TOPIC, p) for p in range(PARTITIONS)]

    def commits(member):
        return {p.partition: known_offset(p.offset) for p in member.client.committed(requested(), timeout=3)}

    def snapshot(member, journal):
        positions = {p.partition: known_offset(p.offset) for p in member.client.position(requested())}
        committed = commits(member)
        result = {}
        for tp in requested():
            low, high = member.client.get_watermark_offsets(tp, timeout=3, cached=False)
            result[tp.partition] = offset_snapshot(
                low, high, positions[tp.partition], committed[tp.partition], journal.next_offset[tp.partition])
        return result

    def read(member, journal, count):
        records = []
        deadline = monotonic() + 15
        while len(records) < count:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError("Fixture range read reached its deadline")
            _, record = poll_next([member], remaining)
            journal.record("fetched", record)
            journal.processed(record)
            records.append(record)
        return records

    def timed_commit(member, journal):
        started = monotonic()
        result = journal.commit(member.client, TOPIC, TopicPartition)
        return result, round(monotonic() - started, 3)

    fixture_events = fixture()
    sent = publish_events(BROKER, TOPIC, fixture_events)
    by_id = {event["event_id"]: event for event in fixture_events}
    expected = [Record(receipt.partition, receipt.offset, event_key(by_id[receipt.event_id]),
                       encode(by_id[receipt.event_id])) for receipt in sent]
    high = {p: sum(record.partition == p for record in expected) for p in range(PARTITIONS)}
    missing = dict.fromkeys(high)
    beginnings = dict.fromkeys(high, 0)

    try:
        scaling_group = scope + "-scale"
        scale_members = []
        scaling = []
        for n in range(1, 5):
            begin = monotonic()
            scale_members.append(open_member(scaling_group, f"scale-{n}"))
            assignment, _ = read_stable(scale_members)
            if sum(not parts for parts in assignment.values()) != max(0, n - PARTITIONS):
                raise ValueError("Unexpected number of idle members")
            scaling.append({"member_count": n, "assignment": assignment,
                            "stabilization_seconds": round(monotonic() - begin, 3)})
        protocol = inspect_active_group(bin_dir, root, scaling_group)
        for member in reversed(scale_members):
            close(member)

        group_a, group_b = scope + "-a", scope + "-b"
        pilot = open_member(group_a, "group-a-original")
        original, _ = read_stable([pilot])
        observer = open_member(group_b, "group-b-observer", subscribe=False)
        a = ProcessingJournal(beginnings.copy())
        pre = snapshot(pilot, a)
        if sum(row["unprocessed_fixture_records"] for row in pre.values()) != len(expected):
            raise ValueError("Initial snapshot did not reconcile with the fixture")
        if commits(pilot) != missing or commits(observer) != missing:
            raise ValueError("Fresh group unexpectedly had offsets")
        pilot.resume()
        first, = read(pilot, a, 1)
        pilot.client.pause(pilot.client.assignment())
        partial = snapshot(pilot, a)
        partial_commit, commit_seconds = timed_commit(pilot, a)
        committed = snapshot(pilot, a)
        if (partial[first.partition]["position"] != first.offset + 1
                or partial[first.partition]["committed"] is not None
                or partial[first.partition]["unprocessed_fixture_records"] != high[first.partition] - 1
                or committed[first.partition]["committed_lag"] != high[first.partition] - 1):
            raise ValueError("Partial processed, fetched and committed boundaries did not reconcile")
        if commits(observer) != missing:
            raise ValueError("Group A advanced group B offsets")
        close(observer)

        joined_start = monotonic()
        joiner = open_member(group_a, "group-a-joiner")
        pair = [pilot, joiner]
        joined, _ = read_stable(pair)
        join_seconds = round(monotonic() - joined_start, 3)
        leaving = next(member for member in pair if first.partition in joined[member.name])
        remaining = next(member for member in pair if member is not leaving)
        left_start = monotonic()
        close(leaving)
        reassigned, _ = read_stable([remaining])
        leave_seconds = round(monotonic() - left_start, 3)
        if first.partition not in reassigned[remaining.name] or first.partition in joined[remaining.name]:
            raise ValueError("Graceful departure did not transfer the committed partition")
        if not any(event["action"] == "revoke" for event in leaving.transitions):
            raise ValueError("Graceful membership change emitted no revocation")
        if commits(remaining)[first.partition] != first.offset + 1:
            raise ValueError("Reassignment lost the processed next offset")
        remaining.resume()
        rest = read(remaining, a, len(expected) - 1)
        reconcile_range([record for record in expected if record != first], rest)
        _, final_commit_seconds = timed_commit(remaining, a)
        post = snapshot(remaining, a)
        if commits(remaining) != high or any(
            row["committed_lag"] != 0 or row["unprocessed_fixture_records"] != 0 for row in post.values()
        ):
            raise ValueError("Group A did not commit the final positions")
        close(remaining)

        client_b = open_member(group_b, "group-b-independent")
        read_stable([client_b])
        if commits(client_b) != missing:
            raise ValueError("Group B did not start independently")
        b = ProcessingJournal(beginnings.copy())
        client_b.resume()
        records_b = read(client_b, b, len(expected))
        reconcile_range(expected, records_b)
        b_commit, b_seconds = timed_commit(client_b, b)
        end_b = commits(client_b)
        close(client_b)
        if end_b != high:
            raise ValueError("Group B did not commit all expected records")
        try:
            commit_offsets(client_b.client, TOPIC, b_commit, TopicPartition)
        except RuntimeError as error:
            commit_error = type(error).__name__
        else:
            raise RuntimeError("Commit on an already closed client unexpectedly succeeded")

        semantics = {}
        for mode in ("commit-before-processing", "process-without-commit", "process-and-commit"):
            group = scope + "-" + mode
            before = open_member(group, mode + "-first")
            read_stable([before])
            before.resume()
            original_journal = ProcessingJournal(beginnings.copy())
            _, fetched = poll_next([before], 10)
            original_journal.record("fetched", fetched)
            if mode == "commit-before-processing":
                # Intentional counterexample, limited to this disposable group and fixture.
                requested_offset = {fetched.partition: fetched.offset + 1}
                premature = commit_offsets(before.client, TOPIC, requested_offset, TopicPartition)
                original_journal.entries.append({"kind": "premature_commit", "next_offsets": premature})
            else:
                original_journal.processed(fetched)
                if mode == "process-and-commit":
                    timed_commit(before, original_journal)
            before_close = commits(before)
            original_journal.entries.append({"kind": "controlled_stop", "boundary": mode})
            close(before)

            started = monotonic()
            restarted = open_member(group, mode + "-restart")
            read_stable([restarted])
            if commits(restarted) != before_close:
                raise ValueError("Restart did not observe the previous committed offsets")
            restart_journal = ProcessingJournal({p: n if n is not None else 0 for p, n in before_close.items()})
            restarted.resume()
            expected_after = expected if mode == "process-without-commit" else [
                record for record in expected if record != fetched]
            after = read(restarted, restart_journal, len(expected_after))
            reconcile_range(expected_after, after)
            close(restarted)
            semantics[mode] = {"original_journal": original_journal.entries, "committed_before_restart": before_close,
                               "restart_journal": restart_journal.entries, "replayed_original": fetched in after,
                               "restart_count": len(after), "restart_seconds": round(monotonic() - started, 3)}

        selected = sorted((row for row in expected if row.partition == 0), key=lambda row: row.offset)[1:4]
        if len(selected) != 3:
            raise ValueError("Historical fixture range unavailable")
        began = monotonic()
        replay = open_member(scope + "-range", "manual-range", subscribe=False)
        replay.client.assign([TopicPartition(TOPIC, selected[0].partition, selected[0].offset)])
        observed = [poll_next([replay], 5)[1] for _ in selected]
        reconcile_range(selected, observed)
        replay_journal = ProcessingJournal({selected[0].partition: selected[0].offset})
        for record in observed:
            replay_journal.record("fetched", record)
            replay_journal.processed(record)
        close(replay)

        return {
            "group_protocol": protocol, "scaling": scaling,
            "rebalance": {"before": original, "joined": joined, "left": reassigned,
                          "leaving": leaving.name, "transferred_partition": first.partition,
                          "resume_next_offset": first.offset + 1, "join_seconds": join_seconds,
                          "leave_seconds": leave_seconds},
            "independent_groups": {"group_a": group_a, "group_b": group_b, "group_a_final": high,
                                   "group_b_final": end_b, "group_b_while_a_progressed": missing,
                                   "a_journal": a.entries, "b_journal": b.entries},
            "lag": {"before": pre, "partial_before_commit": partial, "after_partial_commit": committed,
                    "complete": post},
            "commits": {"partial": partial_commit, "partial_seconds": commit_seconds,
                        "remaining_seconds": final_commit_seconds, "independent_seconds": b_seconds,
                        "closed_client_error": commit_error},
            "delivery_semantics": semantics,
            "manual_replay": {"journal": replay_journal.entries, "count": len(observed),
                              "seconds": round(monotonic() - began, 3)},
            "transitions": [event for member in all_members for event in member.transitions],
            "published": [vars(row) for row in sent], "watermarks": high,
        }
    finally:
        for member in reversed(active):
            member.close()


def run_experiment(binary_dir: Path, java_home: Path) -> None:
    lab = KafkaLab(binary_dir, java_home)
    began = monotonic()
    try:
        report = lab.start()
        report["idle_storage"] = lab.storage()
        args = ("--bootstrap-server", BROKER, "--topic", TOPIC)
        settings = tuple(arg for key, value in RETENTION.items() for arg in ("--config", f"{key}={value}"))
        lab.command("groups-create", "kafka-topics", *args, "--create", "--partitions", str(PARTITIONS),
                    "--replication-factor", "1", *settings)
        description = lab.command("groups-describe", "kafka-topics", *args, "--describe")
        verify_topic(description.decode(), TOPIC, PARTITIONS)

        output = lab.diagnostics / "group-client.out"
        with output.open("wb") as out, (lab.diagnostics / "group-client.err").open("wb") as err:
            member_worker = subprocess.Popen(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--worker", str(lab.root), str(lab.bin)],
                cwd=lab.root, env=lab.environment, stdout=out, stderr=err, start_new_session=True,
            )
            lab.processes.append(member_worker)
            started = monotonic()
            while member_worker.poll() is None:
                if monotonic() - started >= 175:
                    raise TimeoutError(f"Group scenarios hit the worker time limit. See {lab.diagnostics}")
                lab.sample()
                sleep(0.15)
        if member_worker.returncode:
            raise RuntimeError(f"Group verification exited {member_worker.returncode}. See {lab.diagnostics}")
        report.update(json.loads(output.read_bytes()))
        final = lab.command("groups-offsets", "kafka-get-offsets", *args, "--time", "latest")
        measured = offsets(final.decode(), TOPIC, PARTITIONS)
        if measured != {int(p): end for p, end in report["watermarks"].items()}:
            raise ValueError("Final Kafka offsets differ from acknowledged event counts")
    finally:
        lab.stop()
    report.update(peak_combined_rss_bytes=lab.peak_rss, peak_cgroup_bytes=lab.peak_cgroup,
                  after_shutdown_storage=lab.storage(), scratch_bytes=allocated(lab.root),
                  experiment_seconds=round(monotonic() - began, 3))
    evidence = lab.root / "group-evidence.json"
    evidence.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(f"Verified group, commit, lag, rebalance and replay scenarios. Evidence: {evidence}")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--worker":
        print(json.dumps(worker(Path(sys.argv[2]), Path(sys.argv[3]))))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--binary-dir", type=Path, required=True)
        parser.add_argument("--java-home", type=Path, required=True)
        args = parser.parse_args()
        run_experiment(args.binary_dir, args.java_home)
