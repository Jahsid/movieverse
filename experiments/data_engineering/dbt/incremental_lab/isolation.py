"""Path guards for disposable databases used by the incremental experiment."""

from __future__ import annotations

from pathlib import Path


def validate_disposable_database(
    target: Path, workspace_root: Path, canonical_database: Path
) -> Path:
    """Resolve and restrict a generated database path without opening it."""
    resolved_target = target.resolve()
    resolved_canonical = canonical_database.resolve()
    resolved_root = workspace_root.resolve()
    if resolved_target == resolved_canonical:
        raise ValueError("Refusing to target the canonical MovieLens database")
    try:
        resolved_target.relative_to(resolved_root)
    except ValueError as error:
        raise ValueError("Disposable database must stay inside its temporary workspace") from error
    if resolved_target.suffix.lower() != ".duckdb":
        raise ValueError("Disposable database target must use the .duckdb extension")
    return resolved_target
