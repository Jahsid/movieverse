"""Offline migration of a trusted legacy item artifact without training."""
import argparse
from datetime import UTC, datetime
import fcntl
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

import numpy as np

from app.recommender import serving_artifact as serving
from . import item_artifact as legacy


def migrate(source_root, expected, destination_root):
    started = perf_counter()
    source_root = legacy.private_root(source_root)
    source = source_root / legacy.storage.expected_manifest_name(expected)
    with legacy.storage.directory(source) as fd:
        parent, original, _ = legacy.read_package(fd, expected)
        payloads = {name: legacy.storage.read_bounded(
            fd, name, legacy.storage.MAX_FILE, expected_size=entry["bytes"])
                    for name, entry in parent["files"].items()}
    validated = perf_counter()
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True, timeout=5,
        cwd=Path(__file__).resolve().parents[2],
    ).strip()
    manifest = parent | {
        "version": 2, "contract": serving.CONTRACT, "runtime": serving.runtime(),
        "migration": {"execution": uuid4().hex, "parent_sha256": expected, "revision": revision,
                      "published_at": datetime.now(UTC).isoformat(),
                      "tool_sha256": serving.digest(Path(__file__).read_bytes())},
    }
    document = serving.canonical(manifest)
    fingerprint = serving.digest(document)
    destination_root = Path(destination_root)
    destination = destination_root / f"artifact-{fingerprint}"
    with serving.package_directory(destination_root) as root_fd:
        with TemporaryDirectory(prefix=".migration-", dir=destination_root) as staged:
            staging = Path(staged)
            for name, payload in (payloads | {"manifest.json": document}).items():
                legacy.storage.write_file(staging / name, payload)
            with serving.package_directory(staging) as fd:
                _, migrated = serving.read_package(fd, fingerprint)
                for name in serving.ARRAYS:
                    np.testing.assert_array_equal(original[name], migrated[name], strict=True)
                os.fsync(fd)
            fcntl.flock(root_fd, fcntl.LOCK_EX)
            serving.require(not os.path.lexists(destination), "migrated destination already exists")
            os.rename(staging.name, destination.name, src_dir_fd=root_fd, dst_dir_fd=root_fd)
            os.fsync(root_fd)
    return {"manifest_sha256": fingerprint, "manifest": manifest,
            "file_bytes": {name: len(data) for name, data in payloads.items()}
                          | {"manifest.json": len(document)},
            "parent_validation_seconds": validated - started,
            "publication_seconds": perf_counter() - validated}


def main():
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_root")
    parser.add_argument("expected")
    parser.add_argument("destination_root")
    args = parser.parse_args()
    print(json.dumps(migrate(args.source_root, args.expected, args.destination_root)))


if __name__ == "__main__":
    main()
