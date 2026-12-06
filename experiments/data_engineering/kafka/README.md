# Apache Kafka Stage 2D lab

This isolated learning experiment uses one Kafka broker and controller to publish and consume a few synthetic rating messages. The batch MovieVerse application, its databases, and the Airflow workflows are outside the broker lab.

## Concepts

Kafka is an event streaming system. Batch processing starts from a bounded input such as the MovieLens CSV snapshot. Streaming publishes events as they occur and allows consumers to read a retained log. Airflow coordinates when batch work runs and tracks its state. Kafka stores and transports events for consumers to process.

A **producer** appends messages. A **broker** stores and serves them. A **topic** names a collection of partitions, and a **partition** is one ordered append-only log. An **offset** identifies a position in a particular partition. **Replication** keeps partition copies on additional brokers. One broker and replication factor one provide no failover. **KRaft** uses Kafka's own controller quorum for cluster metadata such as topic definitions and partition assignments. The combined mode puts broker and controller roles in a single JVM for this small lab. Partition records and KRaft metadata use dedicated scratch storage directories. [Kafka design](https://kafka.apache.org/44/design/design/) · [KRaft operations](https://kafka.apache.org/44/operations/kraft/)

A JVM heap setting limits managed Java heap. Process RSS includes heap pages plus thread stacks, native allocations, JVM metadata and mapped pages. The 512 MiB heap is a configuration, and measured peak RSS is a separate observation. The 1.5 GiB process-tree RSS and 2 GiB scratch thresholds apply to the whole experiment, including diagnostics and temporary CLI processes.

## Runtime preflight

The pinned release is Apache Kafka **4.4.0**, Apache-2.0 licensed. Apache publishes a Scala 2.13 binary archive and SHA-512 sidecar. Its Java matrix includes Java 25. The Codespace has Microsoft OpenJDK 25.0.5.0.2. The installed distribution and JVM are sufficient for the broker and bundled CLI. No Python client, ZooKeeper, or container runtime is needed for this path. [Apache releases](https://kafka.apache.org/downloads/) · [Published SHA-512](https://downloads.apache.org/kafka/4.4.0/kafka_2.13-4.4.0.tgz.sha512) · [Java support](https://kafka.apache.org/44/operations/java-version/) · [Kafka license](https://github.com/apache/kafka/blob/4.4.0/LICENSE)

After included usage is confirmed, verify the archive before extraction. Keep binaries, configuration, broker data, KRaft metadata and diagnostics in separate paths within a fresh scratch root. Check the candidate broker and controller ports before starting. Use `kafka-storage.sh random-uuid` followed by `kafka-storage.sh format --standalone` with the verified scratch configuration and empty directories. Run one combined broker in the foreground and bind both listeners and the advertised broker address to loopback. Retain only short-lived fixture logs and stop the broker after testing. [Kafka quickstart](https://kafka.apache.org/quickstart/) · [Broker settings](https://kafka.apache.org/44/configuration/broker-configs/)

A future cache could store only the verified archive at `experiments/data_engineering/kafka/.binary-cache/` after adding that exact path to the local Git exclude list. The path is not currently ignored. Workspace storage survives a Codespace stop, continues to count against included storage, and trades retained bytes for avoiding repeat downloads. Reverify the cached archive before extraction. Keep configuration, diagnostics, and all broker data disposable. No cache or Git exclude change is part of this stage. [Codespaces persistence](https://docs.github.com/en/codespaces/developing-in-a-codespace/persisting-environment-variables-and-temporary-files) · [Codespaces billing](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces)

## Interview questions and exercises

- **Where does one ordering guarantee apply?** Within a partition. Inspect the offsets of the smoke records in order.
- **What does the controller manage?** Cluster metadata, including broker registrations and partition assignments. Describe the quorum and identify its leader.
- **What protection does one replica provide?** No redundant broker copy. Explain what happens to availability when the combined process stops.
- Compare the configured heap to sampled idle RSS. Identify JVM memory that lies outside the managed heap.
- Change one synthetic rating in a disposable fixture and confirm exact publication and consumption still reconcile.

## Reproduce the smoke test

Confirm included Codespaces usage first and use a fresh private scratch root. The installed Java should be the existing OpenJDK 25 runtime.

```bash
umask 077
lab=$(mktemp -d /tmp/movieverse-kafka-XXXXXX)
mkdir "$lab"/{downloads,binaries,config,broker-data,metadata,diagnostics}
archive=kafka_2.13-4.4.0.tgz
base=https://downloads.apache.org/kafka/4.4.0
curl -q --fail --silent --show-error --location --proto '=https' \
  --connect-timeout 10 --max-time 120 --max-filesize 300000000 \
  --output "$lab/downloads/$archive" "$base/$archive"
curl -q --fail --silent --show-error --location --proto '=https' \
  --connect-timeout 10 --max-time 20 \
  --output "$lab/downloads/$archive.sha512" "$base/$archive.sha512"
python3.12 -B - "$lab/downloads/$archive" <<'PY' && \
  tar -xzf "$lab/downloads/$archive" --no-same-owner --no-same-permissions -C "$lab/binaries"
from pathlib import Path
import hashlib
import re
import sys

archive = Path(sys.argv[1])
filename, body = archive.with_suffix(archive.suffix + ".sha512").read_text().split(":", 1)
expected = "".join(body.split()).lower()
assert filename == archive.name and re.fullmatch(r"[0-9a-f]{128}", expected)
with archive.open("rb") as stream:
    assert hashlib.file_digest(stream, "sha512").hexdigest() == expected
print("Verified SHA-512", expected)
PY
bin="$lab/binaries/kafka_2.13-4.4.0/bin"
```

Use the following properties, substituting the actual absolute scratch path for `LAB`. Confirm that the two storage paths exist, are empty nonsymlink directories under that scratch root, and that ports 19092 and 19093 are free. Keep port forwarding disabled.

```properties
process.roles=broker,controller
node.id=1
controller.quorum.bootstrap.servers=127.0.0.1:19093
controller.listener.names=CONTROLLER
listeners=BROKER://127.0.0.1:19092,CONTROLLER://127.0.0.1:19093
advertised.listeners=BROKER://127.0.0.1:19092,CONTROLLER://127.0.0.1:19093
inter.broker.listener.name=BROKER
listener.security.protocol.map=BROKER:PLAINTEXT,CONTROLLER:PLAINTEXT
log.dirs=LAB/broker-data
metadata.log.dir=LAB/metadata
num.partitions=1
default.replication.factor=1
offsets.topic.replication.factor=1
transaction.state.log.replication.factor=1
transaction.state.log.min.isr=1
share.coordinator.state.topic.replication.factor=1
auto.create.topics.enable=false
log.cleanup.policy=delete
log.retention.ms=3600000
log.retention.bytes=16777216
log.segment.bytes=8388608
num.network.threads=2
num.io.threads=2
num.recovery.threads.per.data.dir=1
```

Retention bytes are per partition and cleanup operates on segments. Monitor the entire scratch root as well. The small network and I/O pools fit the low-concurrency two-core fixture. The lab's plaintext endpoints are loopback only. The verification harness passed only the runtime paths, language, and JVM heap settings to the Kafka subprocesses.

```bash
kafka_cli() {
  env -i PATH=/usr/bin:/bin HOME="$lab" JAVA_HOME="$JAVA_HOME" LANG=C.UTF-8 \
    LOG_DIR="$lab/diagnostics" KAFKA_HEAP_OPTS='-Xms64m -Xmx256m' \
    timeout 20s "$bin/$1.sh" "${@:2}"
}
cluster_id=$(kafka_cli kafka-storage random-uuid)
kafka_cli kafka-storage format --standalone -t "$cluster_id" -c "$lab/config/server.properties"
kafka_cli kafka-storage info -c "$lab/config/server.properties"
env -i PATH=/usr/bin:/bin HOME="$lab" JAVA_HOME="$JAVA_HOME" LANG=C.UTF-8 \
  LOG_DIR="$lab/diagnostics" KAFKA_HEAP_OPTS='-Xms512m -Xmx512m' \
  "$bin/kafka-server-start.sh" "$lab/config/server.properties"
```

Run the broker in the foreground. In a second terminal set the same `lab` and `bin` variables and define `kafka_cli` as above. Verify broker protocol connectivity and the controller quorum before creating the topic. Publish three synthetic JSON lines from a local fixture, consume directly from partition 0 with a finite count and timeout, then compare bytes and order.

```bash
broker=127.0.0.1:19092
controller=127.0.0.1:19093
topic=movieverse-ratings-smoke
kafka_cli kafka-broker-api-versions --bootstrap-server "$broker"
kafka_cli kafka-metadata-quorum --bootstrap-controller "$controller" describe --status
kafka_cli kafka-topics --bootstrap-server "$broker" --create --topic "$topic" \
  --partitions 1 --replication-factor 1
kafka_cli kafka-topics --bootstrap-server "$broker" --describe --topic "$topic"
cat >"$lab/diagnostics/published.jsonl" <<'JSONL'
{"event_id":"smoke-01","movie_id":10,"rating":4.5,"user_id":1}
{"event_id":"smoke-02","movie_id":10,"rating":3.0,"user_id":2}
{"event_id":"smoke-03","movie_id":20,"rating":5.0,"user_id":1}
JSONL
kafka_cli kafka-console-producer --bootstrap-server "$broker" --topic "$topic" \
  --producer-property acks=all <"$lab/diagnostics/published.jsonl"
kafka_cli kafka-console-consumer --bootstrap-server "$broker" --topic "$topic" \
  --partition 0 --offset earliest --max-messages 3 --timeout-ms 10000 \
  >"$lab/diagnostics/consumed.jsonl"
cmp "$lab/diagnostics/published.jsonl" "$lab/diagnostics/consumed.jsonl"
```

For shutdown, interrupt the foreground broker or send SIGTERM only to the lab-owned process. Broker and controller share that process. Check both listening ports and the managed CLI processes after exit. Preserve diagnostics and request approval before removing the verified scratch root. Recheck Git status and both MovieLens raw-file hashes.

## Verified Stage 2D-2 results — 2026-12-05

The official `kafka_2.13-4.4.0.tgz` matched the published SHA-512 before extraction:

```text
f5ceba8a265ab6bb2d68362b1f6859a95e15d60ef92ba83b43fdf065b557dc18e98d6383c15b9977320e25b3a2c8b6f11decb17b0fa6c0f163423793a0eb95cb
```

`kafka-topics.sh --version` reported 4.4.0. The existing Microsoft OpenJDK 25.0.5.0.2 ran both the broker and bundled tools. Standalone formatting used a newly generated cluster ID, created broker and KRaft metadata files in separate guarded paths, and reported metadata version `4.4-IV2`. The broker API CLI connected, and the controller CLI returned node 1 as the only voter and leader for the new cluster. Both bound endpoints were verified as loopback-only.

The `movieverse-ratings-smoke` topic reported one partition, one replica and the configured retention limits. All three messages were published and read from partition 0. The consumed byte stream matched the source fixture in the same order, with SHA-256 `04388b6e1a743879e1e47b6c05767a2dc559a8f0f61e3118c45be49fa448e9f7`. This confirms local CLI connectivity and fixture delivery. Group coordination, crash replay, retention expiry, and redundancy remain outside this smoke test.

The disposable root is `/tmp/movieverse-kafka-4TVCU8`. The archive and sidecar are under `downloads/`, the extracted Kafka tree under `binaries/`, the properties under `config/`, the data under `broker-data/` and `metadata/`, and the timing, message comparison, and logs under `diagnostics/`. The process closed both listeners after SIGTERM and all CLI processes exited. No lab sockets or processes remained in the final check. No cleanup or cache migration was performed. [Resource measurements](../../../docs/benchmarks.md#stage-2d-2-kraft-broker-smoke)

## Stage 2D-3 topics, partitions and synthetic event contract

The [launcher](kafka_lab.py) starts one combined broker/controller from an explicit absolute Kafka `bin` path and the installed JDK. It allocates a new private `/tmp/movieverse-kafka-topics-*` root, rejects nonempty or aliased broker/metadata paths before formatting, verifies all broker-owned TCP listeners and the controller leader, and stops the owned processes in a bounded shutdown. It retains the generated configuration, tool diagnostics, and evidence outside Git. The broker heap stays at 512 MiB. CLI commands use a smaller heap and run sequentially. The launcher overrides the bundled Java wrapper's automatic JMX agent arguments to avoid an additional RMI listener. The combined RSS and scratch investigation thresholds are 1.5 GiB and 2 GiB.

| Topic | Partitions | Replicas | Cleanup | Time / size retention | Segment size |
|---|---:|---:|---|---|---:|
| `movieverse.ratings.single.v1` | 1 | 1 | delete | 1 hour / 16 MiB per partition | 8 MiB |
| `movieverse.ratings.partitioned.v1` | 3 | 1 | delete | 1 hour / 16 MiB per partition | 8 MiB |

A partition leader handles its reads and writes. Followers copy the leader; the in-sync replica set (ISR) includes replicas Kafka considers caught up, including the leader. A single broker can be leader, replica, and sole ISR member, with no second broker to take over. Kafka writes partition logs in segments. Time and byte retention are eligibility limits for deleting older segments under the delete cleanup policy. The time setting is not an exact wall-clock deletion guarantee. Byte retention applies per partition, and the overall scratch limit also includes internal files. [Kafka design](https://kafka.apache.org/44/design/design/) · [Topic configuration](https://kafka.apache.org/44/configuration/topic-configs/)

The message **value** is the JSON event; the **key** is a separate UTF-8 routing value. Kafka **headers** are optional key-value metadata separate from both. The fixture sends no headers. A partition's **offset** is the record's position in that partition and is meaningful only with the topic and partition. Under the controlled synchronous publication sequence, consumers should see each partition's records in the order in which that subsequence was submitted. Across partitions there is no global order.

The [standard-library event validator](rating_events.py) requires exactly these v1 fields:

| Field | Type and meaning |
|---|---|
| `event_id` | Nonempty identifier of one rating occurrence, up to 64 ASCII letters, digits, hyphens or underscores. Preserve it if the same occurrence is retried. |
| `event_type` | The string `rating.recorded`. |
| `schema_version` | Integer `1`. |
| `user_id`, `movie_id` | Positive integers identifying the user/movie entity pair. JSON booleans are rejected. |
| `rating` | JSON number from 0.5 through 5.0 in half-star increments, matching the MovieVerse batch validator. |
| `event_time` | UTC ISO 8601 timestamp with whole seconds and `Z`, representing when the rating occurred. |
| `produced_at` | Same UTC timestamp format, at or after event time, representing when the event was prepared for publication. |

The fixture uses fixed timestamps and synthetic IDs, with no MovieLens data read. The application validator rejects missing, unknown, and duplicate JSON properties, invalid values, and unsupported schema versions before invoking the Kafka CLI. Kafka transports bytes and does not enforce this business schema. Version 1 is a closed contract, so adding fields requires a coordinated version change or a separately specified compatibility policy. Keep Kafka's broker-assigned timestamp separate from these payload timestamps.

A `user_id` key groups all ratings by one user, and `movie_id` groups updates about one movie. This lab uses `user_id:movie_id` because updates for a particular pair should remain together at a fixed partition count. Different keys can collide on the same partition. Repartitioning can change future assignments. The launcher records actual partitions and offsets from the consumer, checks that each key stays together, and compares each partition's output against the corresponding publication subsequence. Initial and final end offsets and exact consumed keys and payloads detect extra, missing, duplicated, or changed records.

### Run the focused checks and experiment

```bash
python3.12 -B -m unittest discover -s experiments/data_engineering/kafka -p 'test_*.py'
python3.12 -B experiments/data_engineering/kafka/kafka_lab.py \
  --binary-dir /tmp/movieverse-kafka-4TVCU8/binaries/kafka_2.13-4.4.0/bin \
  --java-home "$JAVA_HOME"
```

Use the existing verified distribution path or obtain separate approval to restore it. Confirm the included quota and free ports first. The CLI producer uses synchronous sends and explicit keys. The CLI consumer assigns individual partitions directly and disables auto-commit. The experiment does not create or inspect an application consumer group. The launcher prints its new scratch root and writes `evidence.json` there after shutdown. Raw CLI topic descriptions and consumed partition lines remain in `diagnostics/`. Review that path before any cleanup.

### Interview exercises

- Why can two different keys share a partition? Partitioning hashes keys into a finite set of partitions. Find one observed collision in the evidence.
- How can you identify an offset unambiguously? Record the topic and partition with it. Show where offset zero appears more than once.
- Which key keeps changes to one rating entity ordered? Use the composite key for that entity and inspect its per-partition offsets.
- Remove `schema_version` from a copied event and verify that application-side validation fails before a producer is invoked.
- Calculate the nominal byte retention budget for the three-partition topic. Explain why segment boundaries and other broker files make it unsuitable as a strict whole-directory cap.

**Initial 2D-3 attempt.** The 2D-2 distribution had expired from scratch, so the reuse-only attempt stopped before startup. The subsequent verified restoration and live measurements are recorded below.

### Persistent cache assessment

If separately approved, keep only the verified archive and its Apache SHA-512 sidecar in an explicitly ignored workspace directory such as `experiments/data_engineering/kafka/.binary-cache/`. Check the ignore rule before copying. At the measured 135,295,923-byte archive size, a full month of retention would consume approximately **0.135 GB-month** of included storage. Keeping the extracted tree as well would bring the total to about **0.276 GB-month**. Archive-only retention avoids another download after a Codespace stop, while still requiring checksum verification and scratch extraction. The workspace persists across stops and rebuilds and counts against included storage even while stopped. Keep broker data, metadata, diagnostics, and the extracted copy disposable. No cache or ignore rule was created. [Codespaces persistence](https://docs.github.com/en/codespaces/developing-in-a-codespace/persisting-environment-variables-and-temporary-files) · [Included usage](https://docs.github.com/en/codespaces/troubleshooting/troubleshooting-included-usage)

### Verified Stage 2D-3 results — 2026-12-06

Restored only the pinned Kafka 4.4.0 archive. Its SHA-512 again matched Apache's published digest before extraction. The existing OpenJDK 25 ran the launcher with fresh KRaft storage, a single combined node, and only broker-owned loopback ports 19092 and 19093. Both topic descriptions confirmed replication factor one, leader/replica/ISR node 1 on every partition, `cleanup.policy=delete`, one-hour retention, 16 MiB per partition, and 8 MiB segments.

Each topic started empty. The bundled CLI published and consumed **12 events per topic**, each **187–189 JSON bytes**, with exact keys and payload bytes and no missing or extra records. Single-partition offsets 0–11 followed publication IDs `synthetic-01` through `synthetic-12`, with end offset 12. The table records actual assignments for the three-partition topic. Entries are `event ID suffix / key`, in ascending offset order.

| Partition | Observed offsets | Event suffix / key in offset order | End offset |
|---|---|---|---:|
| 0 | 0–7 | 01 / 1:10, 03 / 1:10, 04 / 1:20, 06 / 3:20, 09 / 5:30, 10 / 4:40, 11 / 2:40, 12 / 1:10 | 8 |
| 1 | 0–2 | 02 / 2:10, 05 / 2:10, 08 / 3:30 | 3 |
| 2 | 0 | 07 / 4:20 | 1 |

Repeated keys stayed together, different keys shared partitions, and the observed order on each partition matched its publication subsequence. The result does not test retention expiry, balancing across a larger workload, or consumer-group delivery. All 12 focused tests passed. The runtime evidence, configuration and diagnostics are in `/tmp/movieverse-kafka-topics-jwrcarqi`. The archive, checksum and extracted tree remain in `/tmp/movieverse-kafka-dist-Gyc8ji`. Both paths are disposable. [Resource measurements](../../../docs/benchmarks.md#stage-2d-3-keyed-topic-experiment)

## Stage 2D-4 Python producers and consumers

### Client selection

The candidates below were checked against published releases and documentation. The selected client was verified against this Kafka 4.4.0 broker. Alternative clients were assessed from published evidence.

| Client | Release and platform evidence | APIs and dependencies |
|---|---|---|
| `confluent-kafka` | **2.16.2**, Apache-2.0, CPython 3.12 Linux x86-64 wheel requiring glibc 2.28 or newer, compatible with the Codespace platform. A Windows x64 wheel is also published. | Synchronous producer and consumer backed by bundled librdkafka. Producer delivery callbacks run during `poll` and `flush`. The consumer offers polling, explicit commits, and `close`. The base wheel avoids optional Schema Registry and serialization extras. |
| `kafka-python` | **3.0.13**, Apache-2.0, Python 3.12 listed, platform-independent wheel. Published testing includes Kafka 4.3. | Pure-Python producer futures and callbacks, consumer polling, explicit commits, and close methods. Compression and other extensions are optional. |
| `aiokafka` | **0.15.0**, Apache-2.0, CPython 3.12 Linux x86-64 wheel. | Async producer delivery futures, consumer `getone`/`getmany`, explicit commits, and asynchronous `stop`. Base metadata declares typing extensions for Python versions below 3.12, with optional compression extras. |

Use only pinned `confluent-kafka==2.16.2`. The 5 MB Linux wheel includes the native client, so no system package or compiler is needed. It gives this small synchronous lab direct delivery callbacks and close semantics. The async alternative applies when a workflow already owns an event loop. [Confluent wheel](https://pypi.org/project/confluent-kafka/2.16.2/#files) · [Confluent APIs](https://docs.confluent.io/kafka-clients/python/current/overview.html) · [kafka-python metadata](https://pypi.org/project/kafka-python/3.0.13/) · [aiokafka metadata](https://pypi.org/project/aiokafka/0.15.0/) · [aiokafka dependencies](https://raw.githubusercontent.com/aio-libs/aiokafka/v0.15.0/pyproject.toml)

### Reproduce the bounded experiment

The client venv path `experiments/data_engineering/kafka/.venv/` already matches the repository ignore rule and persists with the Codespace workspace. It consumes included storage while retained. Kafka runtime files remain disposable scratch. Confirm the included allowance before setup or a broker run.

```bash
experiment=experiments/data_engineering/kafka
venv="$PWD/$experiment/.venv"
python3.12 -m venv --without-pip "$venv"
python3.12 -m pip --isolated --python "$venv/bin/python" install \
  --no-cache-dir --only-binary=:all: -r "$experiment/requirements.txt"
python3.12 -m pip --isolated --python "$venv/bin/python" check
"$venv/bin/python" -B -m unittest discover -s "$experiment" -p 'test_*.py'
"$venv/bin/python" -B "$experiment/python_experiment.py" \
  --binary-dir /tmp/movieverse-kafka-dist-Gyc8ji/kafka_2.13-4.4.0/bin \
  --java-home "$JAVA_HOME"
```

The producer validates all events before queuing them. Serialization converts the validated object to UTF-8 JSON bytes and uses the existing user/movie key. A successful `produce()` means local queueing. The delivery callback checks a broker acknowledgement and captures topic, partition, and offset. `poll()` services callbacks, while bounded `flush()` waits for the remaining queue. The publisher distinguishes failed callbacks from unresolved messages and closes outside a callback. On an undrained queue, it requests purge before shutdown.

The consumer uses a unique lab group ID, bounded polling, and explicit validation of JSON and the routing key. Offsets identify positions in individual partitions. The lab disables both automatic commit and automatic offset store, and it never explicitly commits. Closing releases the consumer's resources. The runner compares acknowledgement metadata and consumed metadata against the exact expected payloads and final broker offsets. A separate malformed topic carries invalid JSON and a v2 schema sample, while a reserved local port with no listening broker tests a delivery timeout. These checks show where failures surface without establishing replay, durable processing, or exactly-once behavior.

### Interview questions and exercises

- **What proves the broker acknowledged a message?** A successful delivery callback supplies partition and offset. A successful enqueue only confirms the local queue accepted it.
- **Why keep polling after producing?** Delivery callbacks are serviced by poll or flush. A bounded flush gives the remaining queue a short deadline.
- **What happens to offsets when this consumer exits?** This experiment does not store or commit progress. Inspecting offset semantics is reserved for a later stage.
- Inject a fake delivery error and confirm the acknowledged count stays zero. Then compare that unit result with the real unavailable-broker diagnostic.
- Add an invalid key to a fake consumer record and assert that validation fails while shutdown still runs. Fakes verify deterministic code paths; the live broker run verifies wire behavior and actual metadata.

The archive-only cache remains a separate decision. A repeat download uses transient network and compute. A workspace archive cache would keep about 0.135 GB-month per full month and preserve checksum verification and fresh extraction. An extracted-tree-only cache would keep about 0.141 GB-month and skip extraction, with a stronger need to verify the retained tree. Keeping both would use about 0.276 GB-month. An ignored archive and sidecar is the smallest reproducible persistent option if repeat stops justify it. No Kafka binary cache was created.

### Verified Stage 2D-4 results — 2026-12-06

Reused Kafka 4.4.0 and OpenJDK 25.0.5.0.2. Python 3.12.3 loaded `confluent-kafka` **2.16.2** and bundled librdkafka **2.16.0** from the ignored lab venv. The wheel installed in **3.114 s**. It was the only Python distribution installed, `pip check` passed, and all **21 focused tests** passed, including the original 12. System Python passed 20 and skipped the optional client import test. The venv occupied 16,736,256 allocated bytes and can persist with the Codespace. No Kafka binary cache was created.

On `movieverse.ratings.python.v1`, the Python producer received **12 delivery acknowledgements** and the consumer validated **12 records**. Event IDs, keys, exact payloads, and callback topic/partition/offset metadata reconciled with actual consumption and final broker offsets. Partitions 0, 1, and 2 contained 8, 3, and 1 records, respectively, with each partition following its publication subsequence. Both automatic offset commit and automatic offset storage were disabled. Clients closed without explicitly committing.

The invalid half-star value was rejected before constructing a producer. The isolated malformed topic acknowledged both test records and the consumer rejected invalid JSON at partition 0 offset 0 and schema v2 at partition 0 offset 1. After those records, polling ended after **0.500 s**. The unavailable loopback address accepted one local enqueue, produced zero acknowledgements, and returned `_MSG_TIMED_OUT` after **2.002 s**. This demonstrated separate validation, delivery, and consumer processing failures.

The lab shut down cleanly. The raw evidence, topic descriptions, broker configuration, and client logs are under `/tmp/movieverse-kafka-topics-cla6tvgp`, including `python-evidence.json`. The experiment is limited to fresh topics and small in-memory reconciliation. Group rebalancing, commits, replay, and durable sinks remain outside its scope. [Measurements](../../../docs/benchmarks.md#stage-2d-4-python-producer-and-consumer)

## Stage 2D-5 consumer groups, offsets and replay

One consumer **group** shares work across its subscribed topic partitions. The group coordinator tracks membership. In the classic protocol a consumer group leader proposes the assignor's partition layout, and the broker coordinates it. This lab explicitly chooses `group.protocol=classic` and the eager `range` assignor. The newer consumer protocol has broker-side assignment and different configuration. With more members than partitions, some members have no work. Assignment and revocation callbacks report transitions; inspect stabilized ownership separately from those transient snapshots. A manual assignment selects partitions directly and bypasses the group's assignment decisions. [Kafka group CLI](https://kafka.apache.org/44/operations/basic-kafka-operations/) · [librdkafka protocols](https://docs.confluent.io/platform/current/clients/librdkafka/html/md_INTRODUCTION.html)

Polling serves callbacks and returns records. The consumer position tracks the next offset after what it has fetched. The processing journal tracks the next offset after contiguous successful work. The committed position is the next offset Kafka should use after restart or reassignment. Automatic offset storage can move the client-side commit candidate after delivery; automatic commit periodically sends it to the broker. This lab disables both. A synchronous commit waits for an acknowledgement and validates each returned partition offset. An asynchronous commit returns before the result and requires processing its callback. [Confluent Python offset management](https://docs.confluent.io/kafka-clients/python/current/index.html)

Committed lag is the high watermark minus the committed next offset. A missing commit is reported as unknown. The fresh fixture has known contiguous offsets, allowing the run to calculate remaining unprocessed records separately. Offset distance does not always equal the number of readable messages because retained, compacted, or transactional logs can contain gaps. Group B should see the same events and keep its own position while group A commits.

The delivery scenarios deliberately stop at different boundaries. Committing before processing can skip unprocessed work on restart. Processing before committing can repeat work on restart. A completed synchronous commit resumes from the next offset. These outcomes illustrate at-most-once loss risk and at-least-once duplicate risk. An external durable sink would need its own replay-safe identity checks or coordinated checkpointing for stronger guarantees. This lab uses an in-memory journal and does not implement a durable sink or transactional recovery. The explicit historical replay assigns only a chosen partition range and leaves all group offsets alone. [Kafka design and delivery semantics](https://kafka.apache.org/44/design/design/)

### Reproduce independently

Use the existing ignored client venv, verified Kafka 4.4.0 distribution, and JDK after confirming included usage. The experiment uses a fresh three-partition topic with the existing 12 events. The launcher samples the broker and active worker/CLI process groups, and writes `group-evidence.json` and native CLI diagnostics into a new disposable runtime root.

```bash
experiment=experiments/data_engineering/kafka
"$experiment/.venv/bin/python" -B -m unittest discover -s "$experiment" -p 'test_*.py'
"$experiment/.venv/bin/python" -B "$experiment/group_experiment.py" \
  --binary-dir /tmp/movieverse-kafka-dist-Gyc8ji/kafka_2.13-4.4.0/bin \
  --java-home "$JAVA_HOME"
```

### Interview questions and exercises

- **Why does a four-member group reading three partitions have an idle member?** A partition has one stable owner within the group, so three partitions cannot occupy four members.
- **Why commit offset 8 after processing record 7?** A commit identifies the next record to read.
- **Does a consumer's position prove processing?** It describes records returned by the client, which can precede processing or a commit.
- Predict the outcomes of stopping before and after a commit. Compare your prediction with the fetched, processed, and committed journal entries.
- Change the requested historical range in a disposable run and verify the exact identities and offsets against producer acknowledgements.
- Compare lag before processing and before committing a processed record. Explain why only one of those measurements reflects the processing step.

### Verified Stage 2D-5 results — 2026-12-06

Reused Kafka 4.4.0, OpenJDK 25 and the pinned client venv. All **30 focused tests** passed. The broker acknowledged 12 events. The scaling group used the classic protocol and `range`. Kafka's group CLI independently confirmed four stable members and these final assignments.

| Members | Stable partition ownership |
|---:|---|
| 1 | scale-1: 0, 1, 2 |
| 2 | scale-1: 0, 1; scale-2: 2 |
| 3 | scale-1: 0; scale-2: 1; scale-3: 2 |
| 4 | scale-1: 0; scale-2: 1; scale-3: 2; scale-4: idle |

Group A processed partition 0 offset 0 and synchronously committed next offset 1. Before that commit its position was 1, its committed lag was unknown, and seven fixture records remained on partition 0. After the commit its committed lag was seven. The new member received partitions 0 and 1, then left gracefully. The remaining member regained all three partitions and resumed partition 0 from offset 1. The run recorded **21 assignment and 21 revocation callbacks**. All low watermarks were zero and high watermarks were 8, 3, and 1. Group B's offsets were missing while A progressed. Each group processed all 12 records and finished with independent commits of 8, 3, and 1. A's final committed lag was zero on all partitions.

A closed-client commit raised a native `RuntimeError`. Broker-side partition error handling was exercised with a fake response. The controlled stop scenarios used graceful close and an in-memory journal.

| Stop boundary | Observed restart |
|---|---|
| Commit offset 1 before processing `synthetic-01` | 11 records. The unprocessed event was skipped. |
| Process `synthetic-01` before committing | 12 records. The previously processed event was delivered again. |
| Process `synthetic-01` and commit offset 1 | 11 records. The processed event was excluded and consumption resumed at the committed boundary. |
| Manually select partition 0 offsets 1–3 | Replayed `synthetic-03`, `synthetic-04` and `synthetic-06` exactly, without committing. |

The JSON evidence, native group CLI output, and diagnostics are in `/tmp/movieverse-kafka-topics-fjh2cys0`. The run did not exercise abrupt failure detection, a durable sink, or the newer group protocol. [Resource measurements](../../../docs/benchmarks.md#stage-2d-5-consumer-groups-and-replay)

## Stage 2D-6 — Durable SQLite sink and recovery

A consumer can receive the same rating twice if it crashes after saving the event and before acknowledging the Kafka offset. This lab saves the event and its processing evidence together in SQLite, then acknowledges the next Kafka offset. The two commits are independent. The resulting processing model is at least once with idempotent SQLite effects for the supported replay cases.

```mermaid
flowchart LR
    A[Kafka rating record] --> B[Validate key and event]
    B --> C[SQLite transaction]
    C --> D[Accepted event or local dead letter]
    C --> E[Source outcome and partition frontier]
    D --> F[Commit SQLite]
    E --> F
    F --> G[Commit Kafka next offset]
```

- **Event identity** is `event_id`, the primary key of the accepted-event table. The rating entity is the `user_id:movie_id` pair. Two event IDs for the same pair can record two distinct updates. The sink retains both.
- **Source identity** is the cluster ID, topic ID, topic name, partition and offset. The database binds the first three fields once. The remaining fields form the processing table's composite primary key. A foreign key and the same composite key allow at most one local dead letter per source record.
- **Duplicate equality** uses normalized event fields, excluding `produced_at` as delivery metadata and normalizing rating numbers. A changed `event_time` or rating changes the event's content. An existing source coordinate compares exact key and payload fingerprints. Changed bytes at that coordinate stop processing.
- **Poison messages** produce durable rejection evidence. A dead-letter row stores a fixed error summary, SHA-256 fingerprint with a null/value domain marker, original byte length and at most 256 payload bytes encoded in Base64. Base64 is reversible. Use only synthetic inputs and keep the database private. Topic and event ID are available through the related scope and processing rows.
- **Commit discipline** uses one synchronous Kafka next-offset commit per durably handled record. SQLite verifies a contiguous frontier starting at zero for each fresh partition. A replay commits only the replayed record's next offset. A transient SQLite write or Kafka commit error stops the consumer. Resume with the same group and database. If Kafka might have received a commit whose response was lost, inspect its committed position after reopening. The database remains the durable processing evidence.
- **Failure boundaries** include rollback before the database commit and replay after the database commit. The runner injects exceptions on both sides of the SQLite commit and has a dedicated child exit at the post-database, pre-offset boundary. The child and broker use disposable storage. The historical replay uses a fresh group.
- **Scope** is a single consumer and fresh uncompacted topic with contiguous offsets. Real topics can have gaps from retention, compaction or Kafka transactions. SQLite uses its standard rollback journal with full synchronous writes. Higher-concurrency deployments would need a tested ownership and recovery design. A write-only JSONL journal is simpler to inspect but would require its own atomic update and deduplication scheme.

From the repository root, with the pinned lab environment and an approved included allowance:

```bash
kafka_python=experiments/data_engineering/kafka/.venv/bin/python
"$kafka_python" -B -m unittest discover -s experiments/data_engineering/kafka
"$kafka_python" -B experiments/data_engineering/kafka/sink_experiment.py \
  --binary-dir /absolute/path/to/kafka_2.13-4.4.0/bin \
  --java-home /absolute/path/to/OpenJDK-25
```

The runner creates a private `/tmp/movieverse-kafka-topics-*` directory for the broker, database and diagnostics. It samples combined process-group RSS and cgroup memory while the client runs and always calls the existing broker shutdown routine. Keep the reported directory for inspection. Follow the shutdown and cleanup guidance above before deleting any disposable directory.

### Interview questions

- **What makes an event idempotent here?** Applying an event again with matching business content leaves its accepted row unchanged. The source key also prevents duplicate local rejections.
- **Why commit the database first?** If Kafka acknowledged the offset first and the database write failed, the next consumer could skip the lost record. Database-first ordering turns this failure window into a replay.
- **When should a bad record advance the offset?** After its rejection and source coordinate are durably committed. A transient database failure should stop the consumer at the unresolved record.
- **Does this provide exactly-once semantics?** The database effects are idempotent for the tested replay cases. Kafka can still deliver a record again because the database and offset commits are separate.
- **How would you investigate a replay?** Join the processing and dead-letter tables by partition and offset, check the event fingerprint, and compare the last committed next offset with the partition frontier.

### Independent exercises

1. Change only `produced_at` in a duplicate. Then change only `event_time`. Predict and verify the two outcomes.
2. Inject an exception immediately before SQLite commits a malformed record. Reopen the database and check both the rejection and the partition frontier.
3. Simulate a successful SQLite commit followed by a Kafka commit response error. Verify that replay returns the correct next offset without an extra accepted row.

### Verified Stage 2D-6 results

On December 6, 2026, the runner reused Kafka 4.4.0, OpenJDK 25, and confluent-kafka 2.16.2 with librdkafka 2.16.0. All 37 focused tests passed. Raw evidence was retained in `/tmp/movieverse-kafka-topics-65mjg9ts/sink-evidence.json`, with the database beside it. That temporary directory can expire. The [benchmark entry](../../../docs/benchmarks.md#stage-2d-6-sqlite-sink-and-live-kafka-recovery) preserves the measured summaries.

| Boundary | Observed result |
|---|---|
| Exception before SQLite commit at offset 0 | The transaction rolled back and there was no Kafka commit. Restart handled offset 0 and committed next offset 1. |
| Exception after accepting offset 1, followed by graceful close | Kafka still had next offset 1. The restarted consumer handled the same source coordinate and committed next offset 2. |
| Exception after rejecting offset 2, followed by graceful close | Kafka still had next offset 2. Replay preserved the single dead-letter row and committed next offset 3. |
| Actual abrupt child exit at offset 3 | The child called `os._exit(76)` after committing SQLite, bypassing graceful close. Reopening SQLite showed the accepted row while Kafka still had next offset 3. Restart replayed offset 3 without inserting it again. |
| Conflict and historical replay | Offset 13 was recorded as a conflict and the original rating stayed at 4.5. A fresh group replayed all 14 records without changing the SQLite dump. Both groups finished at next offset 14, matching the high watermark. |

An independent read-only process confirmed SQLite integrity, foreign keys, the contiguous offset range 0–13, frontier 14, three accepted rows totaling 12, and nine local dead-letter rows including the identity conflict. Kafka and its Python workers exited and both loopback listeners closed.

## Stage 2D-7 — Historical MovieLens streaming benchmark

This lab publishes historical ratings from the read-only MovieLens CSV snapshot. These events represent the recorded rows in the dataset. The deterministic workloads are the first 100, 1,000 and 10,000 ratings in CSV order, plus two 10-record crash scenarios. CSV order is not chronological or randomized. Workload results describe this prefix and its key distribution.

The event ID is the lowercase hex SHA-256 of the ASCII dataset identity `movielens-ml-latest-small`, a NUL byte, and the canonical record `user_id,movie_id,half_stars,unix_seconds\n`. For example, 4.5 stars is encoded as 9 half-stars. Parsing and canonical encoding remove dependence on CSV line endings or numeric spelling. `event_time` is the source Unix timestamp converted to UTC. `produced_at` is a fixed, simulated timestamp for replay. Changing it does not affect the event ID or accepted business fingerprint. The key is `user_id:movie_id` and the event type remains `rating.recorded`.

```mermaid
flowchart LR
    A[Read-only MovieLens CSV] --> B[Validate source and build key and v1 event]
    B --> C[Kafka isolated topic]
    C --> D[Single consumer]
    D --> E[One SQLite transaction per record]
    E --> F[Commit Kafka next offsets in batches]
    C --> G[Fresh group replay]
    G --> E
```

- Historical replay feeds a finite source into the same append-and-consume path used by a live stream. Batch ingestion can reconcile a whole snapshot at once. Streaming ingestion handles records continuously and tracks durable positions per partition.
- A producer acknowledgement measures acceptance by the configured broker. Consumer lag is the high watermark minus the committed next offset for this contiguous fixture. Reconciliation also verifies every key, payload and coordinate against delivery metadata.
- The 1,000-record comparison uses two repetitions per policy and fresh topic, group and SQLite state for each run. A policy commits after up to 1, 10 or 100 durable records across the owned partitions. The consumer commits each partition's contiguous next offset, flushes a partial batch on normal completion, and drops pending positions on revocation. Commit failures stop the consumer. SQLite still commits once per record.
- Offset batching reduces network round trips and increases the number of durable records that may replay after a crash. Database transaction batching would change a separate failure and durability boundary. This experiment holds it constant.
- Throughput is broker-acknowledged records divided by producer wall time, or durably handled records divided by consumer wall time including initial assignment, polling and commit. Per-stage timings and cold-start timings describe different intervals. Publish and consume are deliberately sequential, with the bounded Kafka log buffering between them. A continuous stream would need explicit backpressure and workload-specific latency measurements.
- Source generation is capped at 10,000 events per workload. The full source scan keeps a compact index of rating keys to validate uniqueness. A full-dataset broker run requires separate approval. The single broker, replication factor one, one sink writer and prefix sampling limit what can be inferred about scaling or resilience.

From the repository root, after confirming the included Codespaces allowance:

```bash
kafka_python=experiments/data_engineering/kafka/.venv/bin/python
"$kafka_python" -B -m unittest discover -s experiments/data_engineering/kafka
"$kafka_python" -B experiments/data_engineering/kafka/historical_benchmark.py \
  --binary-dir /absolute/path/to/kafka_2.13-4.4.0/bin \
  --java-home /absolute/path/to/OpenJDK-25
```

The runner uses fresh private scratch directories per sink and the existing launcher for broker startup, resource sampling and bounded shutdown. Retain reported scratch directories for investigation and use the cleanup guidance above. Runtime databases, Kafka logs and replicated records stay in scratch.

### Interview questions

- **What changes when the commit batch grows?** The consumer sends fewer synchronous offset requests. More durably written records may replay after a crash.
- **Why does a replay need stable event IDs?** The sink must recognize the same historical rating even when produced time or CSV formatting changes. The user/movie pair identifies the entity and is useful for partitioning.
- **Can high throughput coexist with high latency?** Yes. Batching can increase records per second while individual records wait longer for the batch to finish.
- **Where would backpressure show up?** If producers outpace durable consumers, committed lag can grow. Track lag and resource use before increasing concurrency.
- **What proves replay correctness here?** Exact record reconciliation, SQLite counts and ratings sum, a logical fingerprint of accepted events, and zero committed lag after replay.

### Independent exercises

1. Compare prefix workloads with a fixed-seed sample. Measure how key distribution changes partition sizes and describe the differences before comparing throughput.
2. Predict the committed position and replay count when a consumer exits after writing its fifth record with batch sizes 1 and 10. Verify each prediction from the reports.
3. Propose a separate database transaction batching experiment. Specify when records become durable and how a crash changes the expected replay.

### Verified Stage 2D-7 results

All bounded workloads passed with the pinned Kafka, Java and Python client environments. The first broker run encountered a coordinator initialization race before consumption. Its launcher stopped the broker. The successful rerun used fresh topics and sinks after adding a bounded retry for the initial read-only offset lookup. The lookup retry does not retry commits.

All 100, 1,000 and 10,000 records in each workload were acknowledged, consumed and durably accepted. Broker keys, values and source coordinates matched the published fixture. The independent read-only SQLite checks passed, and replay preserved its bytes and accepted logical fingerprint. There were zero logical duplicate, rejection or conflict outcomes in the valid MovieLens fixtures. Primary and replay groups reached zero lag.

The dedicated crash child used `os._exit(76)` after the fifth SQLite commit. The per-record policy recovered from next offset 4 and replayed one durable record. The batch-of-ten policy recovered with no committed offset and replayed five durable records. Both ended at next offset 10 with ten unique accepted ratings.

See [timings and resource measurements](../../../docs/benchmarks.md#stage-2d-7-historical-movielens-streaming) and [per-run evidence](../../../docs/benchmark_results/stage2d7_runtime.json). The two loopback listeners closed after verification. The full MovieLens dataset was scanned for validation only.

### Stage 2D closeout and restoration

Start with the [checksum and extraction procedure](#reproduce-the-smoke-test) and the pinned Python client setup above. The benchmark was verified on OpenJDK 25.0.5.0.2. Reuse an available verified bundle and ignored venv. When scratch has expired, restore the same archive and sidecar only after confirming the included allowance, verify before extraction, and provision a fresh owned runtime root. For the client environment without ensurepip, create the Python 3.12 venv with `--without-pip` and use the existing pip to target its interpreter. Do not reuse a broker data or metadata directory for formatting. The launcher owns the child process groups, checks listener ownership, and verifies shutdown. The archive-only cache assessment above remains available for separate approval.

[Learning checkpoint](../../../docs/learning/stage2d_checkpoint.md) · [Benchmark evidence index](../../../docs/benchmark_results/stage2d_evidence.md)
