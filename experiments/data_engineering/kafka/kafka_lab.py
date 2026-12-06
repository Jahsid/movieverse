"""Disposable Kafka 4.4.0 launcher and keyed topic verification."""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
from tempfile import mkdtemp
from time import monotonic, sleep

from rating_events import encode, event_key, fixture, parse_consumer, reconcile

BROKER = "127.0.0.1:19092"
CONTROLLER = "127.0.0.1:19093"
PORTS = {19092, 19093}
TOPICS = {"movieverse.ratings.single.v1": 1, "movieverse.ratings.partitioned.v1": 3}
RETENTION = {
    "cleanup.policy": "delete", "retention.ms": "3600000",
    "retention.bytes": "16777216", "segment.bytes": "8388608",
}
MAX_RSS = 1536 * 1024**2
MAX_SCRATCH = 2 * 1024**3


def validate_topic(name: str) -> None:
    if name in {".", ".."} or not re.fullmatch(r"[A-Za-z0-9._-]{1,249}", name):
        raise ValueError("Invalid Kafka topic name")


def verify_fresh_storage(root: Path) -> None:
    if root.parent != Path("/tmp") or not root.name.startswith("movieverse-kafka-topics-"):
        raise ValueError("Expected a dedicated Kafka lab scratch directory")
    if root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("Kafka lab root must be a real directory")
    for name in ("broker-data", "metadata"):
        directory = root / name
        if directory.resolve(strict=True) != directory or not directory.is_dir() or any(directory.iterdir()):
            raise ValueError(f"Refusing to format unverified or nonempty storage: {name}")


def listeners(owner: int | None = None) -> dict[int, set[str]]:
    sockets = set()
    if owner is not None:
        for fd in Path("/proc", str(owner), "fd").iterdir():
            try:
                target = os.readlink(fd)
            except FileNotFoundError:
                continue
            if target.startswith("socket:["):
                sockets.add(target[8:-1])
    observed: dict[int, set[str]] = {}
    for name in ("tcp", "tcp6"):
        for row in Path("/proc/net", name).read_text().splitlines()[1:]:
            fields = row.split()
            address, port_text = fields[1].split(":")
            port = int(port_text, 16)
            if fields[3] != "0A" or (port not in PORTS if owner is None else fields[9] not in sockets):
                continue
            raw = bytes.fromhex(address)
            ip = ipaddress.ip_address(b"".join(raw[i:i + 4][::-1] for i in range(0, len(raw), 4)))
            if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
                ip = ip.ipv4_mapped
            observed.setdefault(port, set()).add(str(ip))
    return observed


def allocated(path: Path) -> int:
    return int(subprocess.check_output(["/usr/bin/du", "-sB1", str(path)], text=True).split()[0])


class KafkaLab:
    def __init__(self, binary_dir: Path, java_home: Path):
        if not binary_dir.is_absolute() or not java_home.is_absolute():
            raise ValueError("Kafka bin and JDK paths must be absolute")
        self.bin = binary_dir.resolve(strict=True)
        java = java_home.resolve(strict=True)
        if not self.bin.is_dir() or not (java / "bin/java").is_file():
            raise ValueError("Expected Kafka bin directory and an installed JDK")
        if listeners():
            raise RuntimeError("Kafka lab candidate ports already have listeners")
        for port in PORTS:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", port))
        self.root = Path(mkdtemp(prefix="movieverse-kafka-topics-", dir="/tmp"))
        print(f"scratch={self.root}", flush=True)
        for name in ("broker-data", "metadata", "config", "diagnostics"):
            (self.root / name).mkdir()
        self.diagnostics = self.root / "diagnostics"
        self.config = self.root / "config/server.properties"
        self.config.write_text(
            f"process.roles=broker,controller\nnode.id=1\ncontroller.quorum.bootstrap.servers={CONTROLLER}\n"
            f"controller.listener.names=CONTROLLER\nlisteners=BROKER://{BROKER},CONTROLLER://{CONTROLLER}\n"
            f"advertised.listeners=BROKER://{BROKER},CONTROLLER://{CONTROLLER}\n"
            "inter.broker.listener.name=BROKER\nlistener.security.protocol.map=BROKER:PLAINTEXT,CONTROLLER:PLAINTEXT\n"
            f"log.dirs={self.root / 'broker-data'}\nmetadata.log.dir={self.root / 'metadata'}\n"
            "num.partitions=1\ndefault.replication.factor=1\noffsets.topic.replication.factor=1\n"
            "transaction.state.log.replication.factor=1\ntransaction.state.log.min.isr=1\n"
            "share.coordinator.state.topic.replication.factor=1\nauto.create.topics.enable=false\n"
            "log.retention.ms=3600000\nlog.retention.bytes=16777216\nlog.segment.bytes=8388608\n"
            "num.network.threads=2\nnum.io.threads=2\nnum.recovery.threads.per.data.dir=1\n",
            encoding="utf-8",
        )
        self.environment = {"PATH": "/usr/bin:/bin", "HOME": str(self.root), "LANG": "C.UTF-8",
                            "JAVA_HOME": str(java), "LOG_DIR": str(self.diagnostics),
                            "KAFKA_HEAP_OPTS": "-Xms64m -Xmx256m",
                            "KAFKA_JMX_OPTS": "-Djava.rmi.server.hostname=127.0.0.1"}
        self.processes: list[subprocess.Popen] = []
        self.durations = {}
        self.peak_rss = self.peak_cgroup = 0
        self.last_disk_check = 0.0

    def sample(self) -> int:
        groups = {p.pid for p in self.processes if p.poll() is None}
        pages = 0
        for process in Path("/proc").iterdir():
            if not process.name.isdecimal():
                continue
            try:
                fields = (process / "stat").read_text().rsplit(")", 1)[1].split()
                if int(fields[2]) in groups:
                    pages += max(0, int(fields[21]))
            except (OSError, ValueError, IndexError):
                continue
        rss = pages * os.sysconf("SC_PAGE_SIZE")
        self.peak_rss = max(self.peak_rss, rss)
        self.peak_cgroup = max(self.peak_cgroup, int(Path("/sys/fs/cgroup/memory.current").read_text()))
        if rss > MAX_RSS:
            raise RuntimeError(f"Combined RSS exceeded threshold: {rss} bytes")
        now = monotonic()
        if now - self.last_disk_check >= 2:
            self.last_disk_check = now
            if allocated(self.root) > MAX_SCRATCH:
                raise RuntimeError("Scratch allocation exceeded threshold")
        return rss

    def spawn(self, tool: str, args: tuple[str, ...], stdout, stderr,
              stdin=None, *, broker=False):
        executable = self.bin / (tool + ".sh")
        if executable.resolve(strict=True) != executable or not os.access(executable, os.X_OK):
            raise ValueError(f"Invalid Kafka script: {executable}")
        env = self.environment.copy()
        if broker:
            env["KAFKA_HEAP_OPTS"] = "-Xms512m -Xmx512m"
        proc = subprocess.Popen([executable, *args], cwd=self.root, env=env,
                                stdin=stdin if stdin is not None else subprocess.DEVNULL,
                                stdout=stdout, stderr=stderr, start_new_session=True)
        self.processes.append(proc)
        return proc

    def command(self, label: str, tool: str, *args: str, stdin=None) -> bytes:
        target = self.diagnostics / (label + ".out")
        started = monotonic()
        with target.open("wb") as out, (self.diagnostics / (label + ".err")).open("wb") as err:
            proc = self.spawn(tool, args, out, err, stdin)
            while proc.poll() is None:
                self.sample()
                if monotonic() - started >= 20:
                    raise TimeoutError(f"{label} timed out; see {self.diagnostics}")
                sleep(0.15)
        self.durations[label] = round(monotonic() - started, 3)
        if proc.returncode:
            raise RuntimeError(f"{label} failed ({proc.returncode}); see {self.diagnostics}")
        return target.read_bytes()

    def start(self) -> dict:
        version = self.command("version", "kafka-topics", "--version").decode().strip()
        if version != "4.4.0":
            raise ValueError(f"Expected Kafka 4.4.0, observed {version}")
        cluster = self.command("cluster-id", "kafka-storage", "random-uuid").decode().strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{22}", cluster):
            raise ValueError("Storage did not produce a cluster ID")
        verify_fresh_storage(self.root)
        self.command("format", "kafka-storage", "format", "--standalone", "-t", cluster, "-c", str(self.config))
        started = monotonic()
        with (self.diagnostics / "broker.log").open("wb") as log:
            broker = self.spawn("kafka-server-start", (str(self.config),), log, log, broker=True)
        wanted = {port: {"127.0.0.1"} for port in PORTS}
        while listeners() != wanted:
            self.sample()
            if broker.poll() is not None or monotonic() - started >= 30:
                raise RuntimeError("Broker/controller listeners did not become ready")
            sleep(0.15)
        bound = monotonic() - started
        self.command("broker-api", "kafka-broker-api-versions", "--bootstrap-server", BROKER)
        controller = self.command("controller", "kafka-metadata-quorum", "--bootstrap-controller",
                                  CONTROLLER, "describe", "--status").decode()
        if cluster not in controller or not re.search(r"LeaderId:\s*1\b", controller):
            raise RuntimeError("Controller quorum did not report the expected leader")
        if listeners(broker.pid) != wanted:
            raise RuntimeError("Unexpected broker-owned TCP listener")
        cmdline = (Path("/proc") / str(broker.pid) / "cmdline").read_bytes().split(b"\0")
        if not {b"-Xms512m", b"-Xmx512m"}.issubset(cmdline):
            raise RuntimeError("Broker heap settings were not applied")
        ready = monotonic() - started
        idle = [self.sample()]
        for _ in range(9):
            sleep(0.15)
            idle.append(self.sample())
        return {"kafka_version": version, "configured_heap_mib": 512, "listeners_bound_seconds": round(bound, 3),
                "verified_readiness_seconds": round(ready, 3), "idle_broker_peak_rss_bytes": max(idle)}

    def stop(self) -> None:
        for proc in reversed(self.processes):
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        deadline = monotonic() + 15
        forced = False
        for proc in reversed(self.processes):
            try:
                proc.wait(timeout=max(0.1, deadline - monotonic()))
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=5)
                forced = True
        if listeners() or forced:
            raise RuntimeError("Unexpected socket or forced shutdown; inspect diagnostics")
        print("All managed Kafka processes exited and both lab listeners closed.", flush=True)

    def storage(self) -> dict:
        return {name: allocated(self.root / name) for name in ("broker-data", "metadata")}


def verify_topic(description: str, topic: str, partitions: int) -> None:
    if not re.search(rf"Topic:\s+{re.escape(topic)}\s", description):
        raise ValueError("Unexpected topic description")
    if not re.search(rf"PartitionCount:\s*{partitions}\b.*ReplicationFactor:\s*1\b", description):
        raise ValueError("Unexpected partition or replica count")
    if any(f"{key}={value}" not in description for key, value in RETENTION.items()):
        raise ValueError("Topic retention differs from expected configuration")
    leaders = re.findall(r"Partition:\s*(\d+)\s+Leader:\s*1\s+Replicas:\s*1\s+Isr:\s*1\b", description)
    if sorted(map(int, leaders)) != list(range(partitions)):
        raise ValueError("Unexpected partition leaders, replicas, or ISR")


def offsets(output: str, topic: str, partitions: int) -> dict[int, int]:
    result = {}
    for line in output.splitlines():
        name, partition, end = line.split(":")
        if name != topic or int(partition) in result or int(end) < 0:
            raise ValueError("Unexpected end-offset response")
        result[int(partition)] = int(end)
    if set(result) != set(range(partitions)):
        raise ValueError("End offsets did not cover all expected partitions")
    return result


def verify_topics(lab: KafkaLab) -> dict:
    events = fixture()
    payloads = [encode(event) for event in events]
    fixture_file = lab.root / "published.tsv"
    fixture_file.write_bytes(b"".join(event_key(event) + b"\t" + value + b"\n"
                                      for event, value in zip(events, payloads, strict=True)))
    observations = {}
    for topic, count in TOPICS.items():
        validate_topic(topic)
        topic_args = ("--bootstrap-server", BROKER, "--topic", topic)
        settings = tuple(setting for key, value in RETENTION.items()
                         for setting in ("--config", f"{key}={value}"))
        lab.command(f"{topic}-create", "kafka-topics", *topic_args, "--create",
                    "--partitions", str(count), "--replication-factor", "1", *settings)
        description = lab.command(f"{topic}-describe", "kafka-topics", *topic_args, "--describe").decode()
        verify_topic(description, topic, count)
        initial = lab.command(f"{topic}-empty-offsets", "kafka-get-offsets", *topic_args, "--time", "latest")
        if any(offsets(initial.decode(), topic, count).values()):
            raise ValueError("A new topic unexpectedly contains records")
        with fixture_file.open("rb") as source:
            lab.command(f"{topic}-produce", "kafka-console-producer", *topic_args, "--sync",
                        "--reader-property", "parse.key=true", "--command-property", "acks=all", stdin=source)
        final = lab.command(f"{topic}-end-offsets", "kafka-get-offsets", *topic_args, "--time", "latest")
        ends = offsets(final.decode(), topic, count)
        if sum(ends.values()) != len(events):
            raise ValueError("Topic end offsets do not reconcile with fixture count")
        consumed = {}
        for partition, end in sorted(ends.items()):
            if end == 0:
                consumed[partition] = []
                continue
            output = lab.command(f"{topic}-partition-{partition}", "kafka-console-consumer", *topic_args,
                                 "--partition", str(partition), "--offset", "earliest", "--max-messages", str(end),
                                 "--timeout-ms", "8000", "--command-property", "enable.auto.commit=false",
                                 "--formatter-property", "print.partition=true", "--formatter-property",
                                 "print.offset=true", "--formatter-property", "print.key=true")
            consumed[partition] = parse_consumer(output, partition)
        observations[topic] = {"topic_description": description.strip(), "end_offsets": ends,
                               "ordered_assignments": reconcile(events, consumed)}
    return {"events_per_topic": len(events), "payload_bytes_min": min(map(len, payloads)),
            "payload_bytes_max": max(map(len, payloads)), "payload_bytes_per_topic": sum(map(len, payloads)),
            "topics": observations}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary-dir", type=Path, required=True, help="Absolute bin path of verified Kafka 4.4.0")
    parser.add_argument("--java-home", type=Path, required=True)
    args = parser.parse_args()
    lab = KafkaLab(args.binary_dir, args.java_home)
    try:
        report = lab.start()
        report["idle_storage_bytes"] = lab.storage()
        report.update(verify_topics(lab))
        report["after_messages_storage_bytes"] = lab.storage()
    finally:
        lab.stop()
    report.update(peak_combined_rss_bytes=lab.peak_rss, peak_cgroup_bytes=lab.peak_cgroup,
                  command_seconds=lab.durations, after_shutdown_storage_bytes=lab.storage(),
                  scratch_bytes=allocated(lab.root))
    (lab.root / "evidence.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
