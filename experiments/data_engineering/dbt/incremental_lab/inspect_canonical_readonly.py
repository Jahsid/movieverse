"""Read-only count and schema audit of the canonical local dbt database."""

from pathlib import Path

import duckdb


DATABASE = Path(__file__).resolve().parents[1] / "output" / "movieverse_movielens_sources.duckdb"
MODELS = (
    "stg_movies", "stg_ratings", "int_movie_genre_tokens", "int_movie_ratings",
    "dim_movies", "dim_users", "dim_date", "dim_genres", "fct_ratings",
    "bridge_movie_genres",
)


def main() -> None:
    with duckdb.connect(str(DATABASE), read_only=True) as connection:
        relation_types = connection.execute(
            "SELECT table_name, table_type FROM information_schema.tables "
            "WHERE table_schema = 'main' ORDER BY table_name"
        ).fetchall()
        counts = {
            model: connection.execute(f'SELECT count(*) FROM "{model}"').fetchone()[0]
            for model in MODELS
        }
        print({"relation_types": relation_types, "model_counts": counts})


if __name__ == "__main__":
    main()
