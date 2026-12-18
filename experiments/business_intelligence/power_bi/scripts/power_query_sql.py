"""Print the sql_projections Power Query expression using the BI-2 renderer."""

from render_sql import render


PROJECTIONS = (
    "dim_movies", "dim_users", "fct_ratings", "dim_date", "dim_genres",
    "bridge_movie_genres", "overlap_checks",
)


def m_literal(text: str) -> str:
    """Escape M character escapes before inserting intentional line feeds."""
    escaped = text.replace("#(", "#(#)(").replace('"', '""').replace("\n", "#(lf)")
    return '"' + escaped + '"'


def expression() -> str:
    fields = []
    for name in PROJECTIONS:
        statement = render(name).removesuffix(";")
        fields.append(f"    {name} = {m_literal(statement)}")
    return "[\n" + ",\n".join(fields) + "\n]"


if __name__ == "__main__":
    print(expression())
