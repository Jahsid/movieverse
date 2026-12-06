# Stage 2D benchmark evidence index

| Stage | Provenance and verified outcome |
|---|---|
| 2D-2 broker smoke | Contemporary [benchmark and runbook](../benchmarks.md#stage-2d-2-kraft-broker-smoke) preserve the verified archive, fresh KRaft startup, exact three-record CLI round trip, 13.980 s readiness and 483 MiB sampled combined RSS. Original smoke scratch was unavailable. |
| 2D-3 partitions | [Sanitized surviving launcher output](stage2d_smoke_recovery.json) records the 12-record single partition and the 8/3/1 distribution of the 12 keyed events in the three-partition topic. [Verification](../benchmarks.md#stage-2d-3-keyed-topic-experiment) |
| 2D-4 Python client | The surviving Python launcher evidence preserves 12 acknowledged and consumed events, partition positions and the pinned client/native versions. [Verification](../benchmarks.md#stage-2d-4-python-producer-and-consumer) |
| 2D-5 group replay | The surviving group launcher evidence captures classic range assignment, group scaling and watermarks. The contemporary runbook preserves the commit and restart cases. [Verification](../benchmarks.md#stage-2d-5-consumer-groups-and-replay) |
| 2D-6 durable sink | The surviving sink evidence reconciles 14 coordinates, 32 attempts, 17 durably handled replays, three accepted events totaling 12 stars and one conflict. [Verification](../benchmarks.md#stage-2d-6-sqlite-sink-and-live-kafka-recovery) |
| 2D-7 historical stream | [Source baseline](stage2d7_source.md) and [individual run results](stage2d7_runtime.json), cross-checked against surviving launcher JSON. Eight normal workloads and two crash runs reconciled. [Comparison](../benchmarks.md#stage-2d-7-historical-movielens-streaming) |

The selected 2D-3 through 2D-6 metrics are in [the compact JSON extract](stage2d_smoke_recovery.json). Copied values preserve seconds, byte counts, or next offsets as emitted. Logs, databases, broker identities, raw events, archives and virtual environments are omitted. Sampled process-group RSS can miss short peaks and double-count shared pages. Cgroup figures include unrelated activity and cache. These are fixture measurements on one Codespace.

The Linux byte hashes are in the [source baseline](stage2d7_source.md). Historical Windows bytes are documented separately in the [Stage 2A Windows benchmark](stage2a5_full_matrix.jsonl), with SHA-256 `5a5f32dd9bb3797b8e728a1b98958789d2b13f294a69fdfbc5727f8a9611aa07` for movies and `aa289ca83157595d0df6aea1be6a4ded676ddc4385472e8313a8ed9805352646` for ratings.

## Closeout audit

- The retained 4.4.0 archive SHA-512 matches the local copy of Apache's published sidecar. The reviewed launcher validates explicit paths, formats only fresh scratch storage, checks broker-owned loopback listeners, and bounds child commands and teardown.
- The code review traced event validation and delivery acknowledgements through classic group assignment, manual offset commits and replay. The SQLite transaction keeps source-coordinate outcomes with their accepted or rejected records. The benchmark verifies contiguous next offsets against durable records, compares exact delivered bytes and checks that replay preserves SQLite.
- The Stage 2D-7 coordinator retry is limited to read-only committed-position queries for three coordinator startup errors. The lookup has a 15-second retry window with bounded native calls. Other errors propagate, and the commit path remains single-attempt.
- The focused regression and artifact inspection did not require a broker restart, package restoration, canonical database writes or external database connections. All listeners were closed. Historical Windows application verification remains separate from the pending Linux core regression.
