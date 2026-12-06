# Stage 2D learning checkpoint

MovieVerse uses this isolated lab to practice event replay and recovery without connecting the serving application to Kafka. The implementation was verified on a two-core Ubuntu Codespace using Kafka 4.4.0, OpenJDK 25, Python 3.12.3 and confluent-kafka 2.16.2 with librdkafka 2.16.0. [Benchmark evidence](../benchmark_results/stage2d_evidence.md)

## Kafka fundamentals

A broker serves named logs called **topics**. A topic has one or more **partitions**, each with an independent sequence of **offsets**. A record contains a key and a value. The key can keep related events on one partition as long as the partitioning setup stays fixed. Ordering is scoped to a partition. A partition leader handles requests. In-sync replicas are followers sufficiently caught up to participate in replication guarantees. This lab has one replica and loses availability when its only broker stops. KRaft manages Kafka metadata through controllers, with the broker and controller combined on this node.

Consumers can reread retained records. A traditional work queue commonly removes acknowledged messages, while Kafka tracks consumption separately from log retention. Delete cleanup removes eligible segments under time or size limits. Compaction can retain the latest value for each key and leave offset gaps. Airflow schedules workflows and models task dependencies. Kafka supplies an event log that independently paced applications can read.

## Python Kafka engineering

The producer serializes the versioned event to JSON bytes, sends a composite key and polls or flushes to run delivery callbacks. A successful enqueue means the client accepted local work. A successful callback gives broker-acknowledged partition and offset metadata. The consumer polls, validates the payload and key, processes the record and closes within the runner's bounds.

Consumer groups divide partitions among members using an assignor. The group lab used the classic protocol with the range assignor. Joining and leaving can trigger reassignment. Stop taking responsibility for revoked partitions. An offset commit is the group's next read position; auto-store and auto-commit are disabled in the durable sink to keep progress tied to durable processing. This fixture uses committed lag equal to the high watermark minus the committed next offset. Fresh groups can replay retained records, while an existing group normally resumes from its commit.

## Streaming reliability

The **entity identity** is the user/movie pair. The **event identity** identifies one rating event and is used for deduplication. A separate source coordinate identifies one Kafka record within its topic generation. The sink records accepted events, processed coordinates, and permanent validation failures in SQLite. A harmless re-delivery preserves the original row. A conflicting payload for the same event ID is recorded without overwriting accepted data. The local dead-letter table preserves bounded evidence that can be inspected without sending bad payloads elsewhere.

An at-most-once design may acknowledge before processing and lose work on a crash. An at-least-once design may re-deliver after a crash. End-to-end exactly-once behavior requires guarantees across the relevant processing and sink boundaries. Here SQLite commits first, and Kafka commits a contiguous next offset separately. A crash between those operations can replay committed database work. The unique keys make those effects idempotent. Temporary database or commit failures stop progress so the record can be retried. Larger offset batches reduce commit calls and can widen the replay window. Database transaction boundaries are independent of that policy.

## MovieVerse integration

```mermaid
flowchart LR
    A[Read-only MovieLens CSV] --> B[Validate and normalize historical rating]
    B --> C[Python producer]
    C --> D[Kafka partitions]
    D --> E[Python consumer and validation]
    E --> F[SQLite durable transaction]
    F --> G[Kafka next-offset commit]
    F --> H[Independent read-only reconciliation]
```

The generator validates movie references, normalizes integer and rating fields, and converts source Unix timestamps to UTC. The stable ID hashes the dataset identifier and canonical row. The composite user/movie key controls partition placement. Simulated production time is separate from the historical event time and excluded from the logical business fingerprint. The full source was validated. The largest streamed prefix contained 10,000 ratings totaling 35,312, with committed next offsets 3,257, 3,264 and 3,479 and zero lag.

| Commit size | Median records/s | Median consumer time |
|---:|---:|---:|
| 1 | 144.2 | 6.946 s |
| 10 | 175.9 | 5.686 s |
| 100 | 175.5 | 5.697 s |

The two repetitions per policy used one SQLite transaction per record. After an actual child exit following the fifth durable write, the per-record run replayed one record and batch ten replayed five. Both recovered ten unique accepted rows with zero lag. This establishes behavior for the tested single-node fixture. [Methods and limitations](../benchmarks.md#stage-2d-7-historical-movielens-streaming)

## Practical learning

| Lab file | Responsibility |
|---|---|
| `kafka_lab.py`, `rating_events.py` | Guarded broker lifecycle, keyed fixtures, schema and reconciliation |
| `python_clients.py`, `python_experiment.py` | Producer acknowledgements, polling and failure scenarios |
| `group_offsets.py`, `group_experiment.py` | Group ownership, assignment transitions, committed offsets and replay |
| `streaming_sink.py`, `sink_experiment.py` | SQLite validation, deduplication, dead letters and interruption recovery |
| `historical_ratings.py`, `benchmark_offsets.py`, `historical_benchmark.py` | Historical event identity, offset batching, workloads and reconciliation |

Follow the [Kafka runbook](../../experiments/data_engineering/kafka/README.md) for archive verification, the pinned venv, loopback settings and shutdown. From the repository root, with the existing environment and confirmed allowance for a live run:

```bash
lab=experiments/data_engineering/kafka
"$lab/.venv/bin/python" -B -m unittest discover -s "$lab"
"$lab/.venv/bin/python" -B "$lab/historical_benchmark.py" \
  --binary-dir /absolute/path/to/kafka_2.13-4.4.0/bin \
  --java-home /absolute/path/to/OpenJDK-25
```

**Walkthrough:** Start at `historical_ratings.event` to trace identity and timestamps. In `historical_benchmark.consume`, follow one acknowledged coordinate through `SQLiteSink.persist` and then `CommitBatch.handled`. Locate the commit flush on normal completion and the pending-state discard on revocation. Finally, compare watermarks and accepted fingerprints before and after the replay.

**Mistakes to debug:** Explain why offset 4 resumes at record 4. Investigate how a transient coordinator startup error differs from a failed offset write. Predict the effect of two different payloads with the same event ID. Discuss why a producer acknowledgement says nothing about a SQLite commit.

**Independent exercises:** Implement a synthetic offset tracker that holds the commit frontier when one partition has a gap. Add a fixture that changes only JSON field order, then one that changes the business rating, and predict the two sink outcomes. Design a fixed-seed workload to compare prefix skew and record the resulting partition counts.

**Interview practice**

- **Why use a key?** It provides stable placement for related records under a fixed partitioning setup.
- **What happens on revocation?** The member stops using its previous assignment. Work may replay from the last successful commit.
- **When can you commit an invalid record?** Once its permanent failure and source coordinate have been durably recorded.
- **Why was batch ten preferred provisionally?** It reduced synchronous requests tenfold while matching batch 100's observed elapsed time closely, with a smaller potential replay window.

**Evidence-based resume bullets**

- Built a reproducible Kafka/KRaft and SQLite lab that reconciled 10,000 historical rating events with zero final lag on a two-core Codespace.
- Measured a roughly 22% increase in median consumer throughput with 10-record offset commits versus per-record commits on a 1,000-record fixture, holding SQLite transaction policy constant.
- Verified durable recovery across two abrupt process exits, reconciling one versus five replayed durable records with no duplicate accepted rows.

**Personal mastery checklist**
These are self-assessment items. Repository completion does not certify interview readiness.

- [ ] Explain broker, controller and consumer group roles without notes.
- [ ] Predict offsets and replay windows for interleaved partition records.
- [ ] Trace an invalid record, an event conflict and a failed commit through the code.
- [ ] Reproduce a bounded run and explain the measurement limits.
- [ ] Implement and test an idempotent sink on a fresh fixture independently.
