"""Compose trusted BI-2 SELECTs as statement-local CTEs. No database driver."""

import argparse
from pathlib import Path
import re


SQL = Path(__file__).resolve().parents[1] / "sql"


def catalog() -> dict[str, tuple[list[str], str]]:
    blocks = {}
    for path in sorted(SQL.glob("0[2-6]_*.sql")):
        for section in path.read_text(encoding="utf-8").split("-- name: ")[1:]:
            header, body = section.strip().split("\n", 1)
            name, *dependencies = header.split()
            body = body.strip().removesuffix(";")
            if name in blocks or not re.fullmatch("[a-z_]+", name) or ";" in body:
                raise ValueError(f"Invalid SQL section in {path.name}")
            blocks[name] = (dependencies, body)
    return blocks


def render(name: str, *, min_count: int = 10, top_n: int = 10) -> str:
    if any(type(value) is not int or not 1 <= value <= 2**63 - 1
           for value in (min_count, top_n)):
        raise ValueError("Ranking controls must be positive signed 64-bit integers")
    blocks = catalog()
    ordered = {}
    visiting = set()

    def include(key: str) -> None:
        if key in visiting or key not in blocks:
            raise ValueError("Unknown or circular SQL dependency")
        if key in ordered:
            return
        visiting.add(key)
        dependencies, body = blocks[key]
        for dependency in dependencies:
            include(dependency)
        visiting.remove(key)
        ordered[key] = body.replace(":min_count", str(min_count)).replace(":top_n", str(top_n))

    include(name)
    query = ordered.pop(name)
    if ordered:
        # Merge the outer WITH so the final ORDER BY stays at statement level.
        ctes = [f"{key} AS (\n{body}\n)" for key, body in ordered.items()]
        if query.startswith("WITH "):
            query = query.removeprefix("WITH ")
            ctes.append(query)
            query = "WITH " + ",\n".join(ctes)
        else:
            query = "WITH " + ",\n".join(ctes) + "\n" + query
    return query + ";"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=sorted(catalog()))
    parser.add_argument("--min-count", type=int, default=10)
    parser.add_argument("--top-n", type=int, default=10)
    args = parser.parse_args()
    try:
        print(render(**vars(args)))
    except ValueError as error:
        parser.error(str(error))
