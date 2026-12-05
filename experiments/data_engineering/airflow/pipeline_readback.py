"""Read local dbt outcomes through the pinned DuckDB subprocess."""

import hashlib
import json
from pathlib import Path
import re
import sys

import duckdb


def inspect(database: Path, models: list[str]) -> dict:
    with duckdb.connect(str(database), read_only=True, config={"threads": 1}) as db:
        counts = dict(zip(("movies", "ratings", "rating_users", "unrated_movies"), db.execute("""
            select (select count(*) from dim_movies),
                   (select count(*) from fct_ratings),
                   (select count(*) from dim_users),
                   (select count(*) from dim_movies m where not exists
                    (select 1 from fct_ratings r where r.movie_id = m.movie_id))
        """).fetchone()))
        signatures = {}
        for model in models:
            if not re.fullmatch(r"[a-z_]+", model):
                raise ValueError("Unexpected model name")
            result = db.execute(f'SELECT * FROM "{model}" ORDER BY ALL')
            digest = hashlib.sha256()
            while batch := result.fetchmany(4096):
                for row in batch:
                    digest.update((json.dumps(row, default=str) + "\n").encode())
            signatures[model] = digest.hexdigest()
    return {"counts": counts, "model_sha256": signatures}


if __name__ == "__main__":
    print(json.dumps(inspect(Path(sys.argv[1]), sys.argv[2:])))
