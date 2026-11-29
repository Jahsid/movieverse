"""Create a tiny typed DuckDB fixture matching Stage 2A source column types."""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb


STORAGE_COMPATIBILITY_VERSION = "v1.4.0"
DEFAULT_SAMPLE_DATABASE = Path("output/movieverse_stage2b_compatible.duckdb")


def prepare_sample(database_path: Path) -> None:
    """Create a typed fixture readable by the dbt ADBC driver's storage range."""
    database_path = database_path.resolve()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    if database_path.exists():
        raise FileExistsError("Refusing to overwrite an existing sample database")

    with duckdb.connect(
        str(database_path),
        config={"storage_compatibility_version": STORAGE_COMPATIBILITY_VERSION},
    ) as connection:
        connection.execute(
            "CREATE TABLE movies (movieId INTEGER, title VARCHAR, genres VARCHAR)"
        )
        connection.executemany(
            "INSERT INTO movies VALUES (?, ?, ?)",
            [
                (1, "Sample Film", "Drama|Comedy"),
                (2, "Unrated Sample", "Documentary"),
            ],
        )
        connection.execute(
            "CREATE TABLE ratings (userId INTEGER, movieId INTEGER, rating DOUBLE, timestamp BIGINT)"
        )
        connection.executemany(
            "INSERT INTO ratings VALUES (?, ?, ?, ?)",
            [
                (10, 1, 4.5, 964982703),
                (11, 1, 3.0, 964982224),
                (10, 1, 5.0, 964981000),
            ],
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_SAMPLE_DATABASE,
    )
    args = parser.parse_args()
    prepare_sample(args.output)
    print(
        "Created typed 2-movie / 3-rating fixture with storage compatibility "
        f"{STORAGE_COMPATIBILITY_VERSION}"
    )


if __name__ == "__main__":
    main()
