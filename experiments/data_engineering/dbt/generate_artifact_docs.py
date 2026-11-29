"""Generate verified Mermaid lineage and a local DuckDB data dictionary."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import duckdb


EXPERIMENT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = EXPERIMENT_DIR / "docs"
DEFAULT_DATABASE = EXPERIMENT_DIR / "output" / "movieverse_movielens_sources.duckdb"
DEFAULT_MANIFEST = EXPERIMENT_DIR / "target" / "manifest.json"
DEFAULT_RUN_RESULTS = EXPERIMENT_DIR / "target" / "run_results.json"
KNOWN_LIMITATIONS = {
    "source_movies": "Contains only MovieLens CSV attributes; no release metadata enrichment is applied.",
    "source_ratings": "Contains rating-event timestamps, not source ingestion/update timestamps or user demographics.",
    "stg_movies": "Release year is nullable and inferred only from a trailing four-digit title suffix.",
    "stg_ratings": "UTC timestamps derive from source epoch seconds; no rating history beyond source rows is available.",
    "int_movie_genre_tokens": "Genre labels are source categories; the unclassified sentinel is not a real genre.",
    "int_movie_ratings": "The join provides source movie attributes only and does not infer user or movie behavior.",
    "dim_movies": "Only source movie attributes are represented; release year can be NULL and genre text remains denormalized.",
    "dim_users": "Only observed user identifiers exist; no user attributes or demographics are available.",
    "dim_date": "Calendar coverage is bounded to the inclusive minimum and maximum observed UTC rating dates.",
    "dim_genres": "The dimension is limited to labels present in MovieLens plus the explicit unclassified member.",
    "fct_ratings": "One current source row per user/movie pair; no historical rating versions are available.",
    "bridge_movie_genres": "Multi-genre assignments are many-to-many and produce overlapping totals when joined to facts.",
}


def _q(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _md(value: Any) -> str:
    if value is None or value == "":
        return "—"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _load(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Missing dbt {label}: {path.name}")
    return json.loads(path.read_text(encoding="utf-8"))


def _resources(manifest: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    models = {
        uid: node
        for uid, node in manifest.get("nodes", {}).items()
        if node.get("resource_type") == "model"
    }
    sources = manifest.get("sources", {})
    return sources, models


def _tests_by_resource(
    manifest: dict[str, Any],
) -> tuple[dict[str, dict[str, list[str]]], dict[str, list[str]]]:
    column_tests: dict[str, dict[str, list[str]]] = {}
    resource_tests: dict[str, list[str]] = {}
    for node in manifest.get("nodes", {}).values():
        if node.get("resource_type") != "test":
            continue
        name = node.get("test_metadata", {}).get("name") or node.get("name", "data_test")
        kwargs = node.get("test_metadata", {}).get("kwargs", {})
        column_name = kwargs.get("column_name")
        parents = node.get("depends_on", {}).get("nodes", [])
        for parent in parents:
            resource_tests.setdefault(parent, []).append(name)
            if column_name:
                column_tests.setdefault(parent, {}).setdefault(column_name, []).append(name)
    for values in column_tests.values():
        for names in values.values():
            names.sort()
    for names in resource_tests.values():
        names.sort()
    return column_tests, resource_tests


def _run_order(
    run_results: dict[str, Any],
    model_ids: set[str],
    manifest: dict[str, Any],
) -> list[str]:
    order = [
        result.get("unique_id")
        for result in run_results.get("results", [])
        if result.get("unique_id") in model_ids
    ]
    if len(order) != len(model_ids) or len(set(order)) != len(model_ids):
        raise ValueError("dbt run_results does not contain each model exactly once")
    position = {unique_id: index for index, unique_id in enumerate(order)}
    for unique_id in order:
        parents = manifest["nodes"][unique_id].get("depends_on", {}).get("nodes", [])
        for parent in parents:
            if parent in model_ids and position[parent] >= position[unique_id]:
                raise ValueError(f"dbt execution order violates dependency: {parent} -> {unique_id}")
    return order


def _lineage_markdown(
    manifest: dict[str, Any],
    run_results: dict[str, Any],
    sources: dict[str, dict[str, Any]],
    models: dict[str, dict[str, Any]],
) -> str:
    resources = {**sources, **models}
    identifiers = {uid: f"n{index}" for index, uid in enumerate(sorted(resources))}
    lines = [
        "# Verified dbt lineage",
        "",
        "Generated from dbt's `target/manifest.json` and `target/run_results.json` by `generate_artifact_docs.py`.",
        "The manifest records declared `source()`/`ref()` dependencies; run results verify model execution order.",
        "",
        "```mermaid",
        "flowchart LR",
    ]
    for unique_id in sorted(resources):
        resource = resources[unique_id]
        is_source = unique_id in sources
        label = resource.get("name", unique_id).replace('"', "'")
        if is_source:
            label = f"source: {resource.get('source_name')}.{label}"
        else:
            label = f"{label}\\n({resource.get('config', {}).get('materialized', 'model')})"
        lines.append(f'    {identifiers[unique_id]}["{label}"]')
    for unique_id in sorted(resources):
        parents = resources[unique_id].get("depends_on", {}).get("nodes", [])
        for parent in sorted(parents):
            if parent in resources:
                lines.append(f"    {identifiers[parent]} --> {identifiers[unique_id]}")
    lines.extend(["```", "", "## Verified model execution order", ""])
    order = _run_order(run_results, set(models), manifest)
    lines.append("`dbt run` model results appear in this dependency-respecting order:")
    lines.append("")
    lines.append(" → ".join(models[unique_id]["name"] for unique_id in order))
    lines.extend(["", "## Data-test dependencies", "", "Each listed test depends on the manifest parents shown. Generic and singular tests are included.", ""])
    test_rows = []
    for unique_id, node in manifest.get("nodes", {}).items():
        if node.get("resource_type") == "test":
            parents = [resources[parent].get("name", parent) for parent in node.get("depends_on", {}).get("nodes", []) if parent in resources]
            test_rows.append((node.get("name", unique_id), node.get("original_file_path", ""), ", ".join(sorted(parents))))
    lines.extend(["| Test | Definition | Depends on |", "|---|---|---|"])
    for name, path, parents in sorted(test_rows):
        lines.append(f"| `{_md(name)}` | `{_md(path)}` | {_md(parents)} |")
    lines.extend(["", "## Impact-analysis notes", "", "Use the `source()` and `ref()` edges in the diagram to identify descendants before changing a source or model. Data tests are separate DAG nodes and appear in the test dependency table. Manifest and run-results JSON are generated, ignored artifacts; rerun dbt and this generator to refresh this checked-in view.", ""])
    return "\n".join(lines)


def _dictionary_markdown(
    connection: duckdb.DuckDBPyConnection,
    manifest: dict[str, Any],
    sources: dict[str, dict[str, Any]],
    models: dict[str, dict[str, Any]],
    column_tests: dict[str, dict[str, list[str]]],
    resource_tests: dict[str, list[str]],
) -> str:
    resources = {**sources, **models}
    resource_ids = set(resources)
    children: dict[str, list[str]] = {uid: [] for uid in resources}
    for uid, node in resources.items():
        for parent in node.get("depends_on", {}).get("nodes", []):
            if parent in children:
                children[parent].append(uid)

    lines = [
        "# dbt MovieLens data dictionary",
        "",
        "Generated from the dbt v2 manifest and a read-only `DESCRIBE` of the local DuckDB relations by `generate_artifact_docs.py`.",
        "DuckDB reports physical view-column nullability; dbt `not_null` tests document the stronger tested data contract.",
        "All listed model materializations are views. This dictionary describes the local experiment, not a serving database.",
        "",
    ]
    for unique_id in sorted(resources, key=lambda uid: (uid not in sources, resources[uid].get("name", uid))):
        node = resources[unique_id]
        is_source = unique_id in sources
        name = node.get("name", unique_id)
        relation_schema = node.get("schema", "main")
        relation_identifier = node.get("identifier") or node.get("alias") or name
        relation = f"{_q(relation_schema)}.{_q(relation_identifier)}"
        description = node.get("description") or ""
        if not description.strip():
            raise ValueError(f"Resource {name} is missing its business purpose or grain description")
        materialization = "source table" if is_source else node.get("config", {}).get("materialized", "model")
        lines.extend([
            f"## `{name}` ({materialization})",
            "",
            f"**Purpose / grain:** {description}",
            "",
            f"**Known limitations:** {KNOWN_LIMITATIONS.get(name, 'Local learning model; not a production serving contract.')}",
            "",
        ])
        upstream = [resources[parent].get("name", parent) for parent in node.get("depends_on", {}).get("nodes", []) if parent in resource_ids]
        downstream = [resources[child].get("name", child) for child in children[unique_id]]
        lines.append(f"**Upstream:** {_md(', '.join(sorted(upstream)))}<br>")
        lines.append(f"**Downstream:** {_md(', '.join(sorted(downstream)))}")
        lines.append("")
        try:
            described = connection.execute(f"DESCRIBE SELECT * FROM {relation}").fetchall()
        except duckdb.Error as error:
            raise ValueError(f"Cannot inspect documented relation {name}") from error
        manifest_columns = node.get("columns", {})
        if set(column[0] for column in described) != set(manifest_columns):
            missing = sorted(set(column[0] for column in described) - set(manifest_columns))
            undocumented = sorted(set(manifest_columns) - set(column[0] for column in described))
            raise ValueError(f"Manifest columns for {name} differ from DuckDB schema; undocumented={missing}, absent={undocumented}")
        lines.extend([
            "| Column | DuckDB type | Physical nullable | dbt tests / relationships | Description / rules |",
            "|---|---|---|---|---|",
        ])
        for column in described:
            column_name, data_type, nullable = column[0], column[1], column[2]
            metadata = manifest_columns[column_name]
            column_description = metadata.get("description") or ""
            if not column_description.strip():
                raise ValueError(f"Column {name}.{column_name} is missing its data dictionary description")
            tests = column_tests.get(unique_id, {}).get(column_name, [])
            lines.append(
                f"| `{_md(column_name)}` | `{_md(data_type)}` | `{_md(nullable)}` | "
                f"{_md(', '.join(tests))} | {_md(column_description)} |"
            )
        lines.append("")
        tests = resource_tests.get(unique_id, [])
        if tests:
            lines.append(f"**Model/source tests:** {_md(', '.join(tests))}")
            lines.append("")
    return "\n".join(lines)


def generate_artifact_docs(
    manifest_path: Path = DEFAULT_MANIFEST,
    run_results_path: Path = DEFAULT_RUN_RESULTS,
    database_path: Path = DEFAULT_DATABASE,
    output_dir: Path = OUTPUT_DIR,
) -> dict[str, Path]:
    """Generate the tracked dictionary and lineage Markdown from verified artifacts."""
    if database_path.resolve() != DEFAULT_DATABASE.resolve():
        raise ValueError("Documentation generation is restricted to the local MovieLens experiment database")
    output_root = output_dir.resolve()
    try:
        output_root.relative_to(EXPERIMENT_DIR.resolve())
    except ValueError as error:
        raise ValueError("Documentation output must remain inside the dbt experiment") from error

    manifest = _load(manifest_path, "manifest.json")
    run_results = _load(run_results_path, "run_results.json")
    sources, models = _resources(manifest)
    if not sources or not models:
        raise ValueError("dbt manifest must include source and model resources")
    model_ids = set(models)
    _run_order(run_results, model_ids, manifest)
    column_tests, resource_tests = _tests_by_resource(manifest)
    output_root.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(database_path), read_only=True) as connection:
        dictionary = _dictionary_markdown(
            connection, manifest, sources, models, column_tests, resource_tests
        )
    lineage = _lineage_markdown(manifest, run_results, sources, models)
    dictionary_path = output_root / "data_dictionary.md"
    lineage_path = output_root / "lineage.md"
    dictionary_path.write_text(dictionary, encoding="utf-8", newline="\n")
    lineage_path.write_text(lineage, encoding="utf-8", newline="\n")
    return {"data_dictionary": dictionary_path, "lineage": lineage_path}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--run-results", type=Path, default=DEFAULT_RUN_RESULTS)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args()
    try:
        outputs = generate_artifact_docs(
            args.manifest, args.run_results, args.database, args.output_dir
        )
    except (OSError, ValueError, json.JSONDecodeError, duckdb.Error) as error:
        parser.exit(2, f"Documentation generation failed: {error}\n")
    print(json.dumps({key: str(path) for key, path in outputs.items()}, indent=2))


if __name__ == "__main__":
    main()
