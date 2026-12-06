"""Synchronous commit batching for one consumer with explicit ownership."""

from group_offsets import commit_offsets


class CommitBatch:
    def __init__(self, client, topic, partition_factory, size):
        if size not in (1, 10, 100):
            raise ValueError("Unexpected commit policy")
        self.client, self.topic, self.partition_factory = client, topic, partition_factory
        self.size = size
        self.pending = {}
        self.next_offsets = {}
        self.count = 0
        self.failed = False

    def assigned(self, client, partitions):
        self.next_offsets = {p.partition: None for p in partitions}

    def revoked(self, client, partitions):
        # A subsequent owner can replay these durably handled records.
        self.pending.clear()
        self.next_offsets.clear()
        self.count = 0

    def handled(self, partition, offset):
        if self.failed or partition not in self.next_offsets:
            raise RuntimeError("Cannot advance an unowned or failed commit batch")
        expected = self.next_offsets[partition]
        if expected is not None and offset != expected:
            raise ValueError("Non-contiguous commit batch")
        self.next_offsets[partition] = self.pending[partition] = offset + 1
        self.count += 1
        return self.flush() if self.count == self.size else False

    def flush(self):
        if self.failed:
            raise RuntimeError("Commit batch failed; restart from broker offsets")
        if not self.pending:
            return False
        owned = {p.partition for p in self.client.assignment()}
        if not self.pending.keys() <= owned:
            self.failed = True
            raise RuntimeError("Partition ownership changed before commit")
        try:
            commit_offsets(self.client, self.topic, self.pending, self.partition_factory)
        except Exception:
            self.failed = True
            raise
        self.pending.clear()
        self.count = 0
        return True
