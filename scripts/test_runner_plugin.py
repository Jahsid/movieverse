"""Record pytest decisions without tracebacks, captured output or warning text."""
from hashlib import sha256
import json
import os
from pathlib import Path

REPORT = {"selected": [], "deselected": [], "collection_errors": 0,
          "collection_skips": 0, "warnings": 0, "outcomes": {}}


def node_label(nodeid):
    base, separator, parameter = nodeid.partition("[")
    if not separator or (base == "tests/test_migration_baseline.py::test_guarded_local_baseline"
                         and parameter in ("fresh]", "legacy-adoption]")):
        return nodeid
    # Parameters can contain URLs, filesystem paths or credential-like fixture values.
    return f"{base}[case-{sha256(parameter.encode()).hexdigest()}]"


def pytest_collection_finish(session):
    REPORT["selected"] = [node_label(item.nodeid) for item in session.items]


def pytest_deselected(items):
    REPORT["deselected"].extend(node_label(item.nodeid) for item in items)


def pytest_collectreport(report):
    REPORT["collection_errors"] += int(report.failed)
    REPORT["collection_skips"] += int(report.skipped)


def pytest_warning_recorded(warning_message, when, nodeid, location):
    REPORT["warnings"] += 1


def pytest_runtest_logreport(report):
    node = node_label(report.nodeid)
    if report.failed:
        REPORT["outcomes"][node] = "failed" if report.when == "call" else "error"
    elif report.skipped:
        REPORT["outcomes"].setdefault(node, "skipped")
    elif report.when == "call":
        REPORT["outcomes"].setdefault(node, "passed")


def pytest_sessionfinish(session, exitstatus):
    Path(os.environ["MOVIEVERSE_TEST_RESULT"]).write_text(json.dumps(REPORT))
