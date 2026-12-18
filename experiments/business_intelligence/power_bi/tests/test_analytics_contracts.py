"""BI-2 offline SQL structure and independent Python reference cases."""

from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import runpy
from statistics import mean, median
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    from render_sql import catalog, render
finally:
    sys.path.pop(0)


MODELS = {"dim_users", "dim_movies", "dim_date", "dim_genres", "bridge_movie_genres",
          "fct_ratings"}
OUTPUTS = {"executive", "rating_distribution", "popular_movies", "highest_rated",
           "genre_performance", "monthly_activity", "movie_scores",
           "dimension_checks", "fact_checks", "overlap_checks"}
UNKNOWN = "(no genres listed)"


@pytest.mark.parametrize("name", sorted(MODELS | OUTPUTS))
def test_single_read_only_statement(name):
    query = render(name)
    assert query.startswith(("SELECT ", "WITH "))
    assert query.count(";") == 1 and query.endswith(";")
    assert not re.search(r"\b(insert|update|delete|drop|create|alter|truncate|copy|into|call|merge|grant|revoke|execute|nextval|setval)\b",
                         query, re.I)
    assert ":top_n" not in query and ":min_count" not in query
    for model in catalog():
        definitions = len(re.findall(rf"\b{model} AS \(", query))
        referenced = re.search(rf"\b(?:FROM|JOIN) {model}\b", query)
        assert definitions == int(bool(referenced))


def test_source_projection_and_grain():
    assert set(catalog()) == MODELS | OUTPUTS
    assert "movie_id, title, genres, release_year" in render("dim_movies")
    assert render("dim_users") == "SELECT user_id FROM public.users;"
    fact = render("fct_ratings")
    assert "AT TIME ZONE 'UTC'" in fact
    assert not re.search(r"\b(JOIN|WHERE|DISTINCT|GROUP BY)\b", fact)
    assert "bridge_movie_genres" not in render("executive")
    assert "nullif(catalog_movies, 0)" in render("executive")
    assert "LEFT JOIN LATERAL" in render("bridge_movie_genres")
    assert "count(DISTINCT (f.user_id, f.movie_id))" in render("fact_checks")
    assert render("fact_checks").count("EXCEPT ALL") == 2
    assert "generate_series(0, hi - lo)" in render("monthly_activity")
    assert "count(DISTINCT f.user_id)" in render("monthly_activity")


def test_rank_controls():
    sql = render("highest_rated", min_count=2, top_n=3)
    assert "WHERE rating_count >= 2" in sql and sql.endswith("LIMIT 3;")
    assert "ORDER BY average_rating DESC, rating_count DESC, movie_id" in sql
    assert "ORDER BY rating_count DESC, average_rating DESC, movie_id" in render("popular_movies")


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "1; SELECT 1", 2**63])
def test_invalid_controls(bad):
    with pytest.raises(ValueError):
        render("highest_rated", min_count=bad)
    with pytest.raises(ValueError):
        render("popular_movies", top_n=bad)


@pytest.fixture
def snapshot():
    # IDs 1 and 2 tie on count and average. 3 is unrated and 4 has one high score.
    movies = {1: ("Same", 2000, " Drama |Action||Drama"), 2: ("Same", None, "Drama"),
              3: ("Unknown", None, None), 4: ("Solo", 2010, UNKNOWN)}
    users = {10, 20, 30}
    ratings = [(10, 1, 4, 1580515199), (20, 1, 5, 1580515200),
               (10, 2, 5, 1580515200), (20, 2, 4, None), (10, 4, 5, 1580515200)]
    return movies, users, ratings


def reference(movies, users, ratings):
    pairs = Counter((u, m) for u, m, _, _ in ratings)
    if any(n > 1 for n in pairs.values()):
        raise ValueError("duplicate pair")
    scores = [score for _, _, score, _ in ratings]
    rated = {movie for _, movie in pairs}
    return (len(movies), len(users), len({u for u, _ in pairs}), len(scores),
            mean(scores) if scores else None, median(scores) if scores else None,
            len(rated), len(movies.keys() - rated), len(rated) / len(movies) if movies else None)


def test_catalog_and_inactive_user(snapshot):
    assert reference(*snapshot) == (4, 3, 2, 5, 4.6, 5, 3, 1, 0.75)
    assert snapshot[0][2][1] is None


def test_empty_denominators():
    assert reference({}, set(), []) == (0, 0, 0, 0, None, None, 0, 0, None)
    assert reference({1: ("A", None, "")}, set(), [])[-1] == 0


def test_duplicate_grain(snapshot):
    movies, users, ratings = snapshot
    with pytest.raises(ValueError, match="duplicate pair"):
        reference(movies, users, ratings + [(10, 1, 2.5, None)])


def test_genre_union(snapshot):
    movies, _, ratings = snapshot
    bridge = set()
    for movie, (_, _, raw) in movies.items():
        tokens = {part.strip() for part in (raw or "").split("|")} - {""}
        bridge.update((movie, genre) for genre in tokens or {UNKNOWN})
    assert len(bridge) == 5
    assert {m for m, g in bridge if g == UNKNOWN} == {3, 4}
    selected = {m for m, g in bridge if g in {"Drama", "Action"}}
    assert sum(m in selected for _, m, _, _ in ratings) == 4
    expanded = [score for _, m, score, _ in ratings for key, _ in bridge if m == key]
    assert len(expanded) == 7
    assert mean(score for _, m, score, _ in ratings if m in selected) == 4.5


def test_utc_boundary_and_missing_time(snapshot):
    ratings = snapshot[2]
    dated = [(datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m"), u)
             for u, _, _, t in ratings if t is not None]
    assert Counter(month for month, _ in dated) == {"2020-01": 1, "2020-02": 3}
    assert len({u for month, u in dated if month == "2020-02"}) == 2
    assert len(ratings) - len(dated) == 1


def test_tied_quality_and_threshold(snapshot):
    movies, _, ratings = snapshot
    scores = {m: [s for _, movie, s, _ in ratings if movie == m] for m in movies}

    def ranked(minimum):
        return sorted((m for m in scores if len(scores[m]) >= minimum),
                      key=lambda m: (-mean(scores[m]), -len(scores[m]), m))

    assert ranked(1) == [4, 1, 2]
    assert ranked(2) == [1, 2]


def test_top_n_must_fit_postgresql_limit():
    maximum = 2**63 - 1
    assert render("popular_movies", top_n=maximum).endswith(f"LIMIT {maximum};")
    with pytest.raises(ValueError):
        render("popular_movies", top_n=maximum + 1)


@pytest.mark.parametrize("args", [
    [], ["unknown"], ["executive; DELETE FROM public.movies"],
    ["highest_rated", "--min-count", "0"], ["popular_movies", "--top-n", "-1"],
    ["popular_movies", "--top-n", "2; DELETE FROM public.movies"],
])
def test_invalid_cli_arguments_emit_no_sql(args, monkeypatch, capsys):
    script = Path(__file__).resolve().parents[1] / "scripts" / "render_sql.py"
    monkeypatch.setattr(sys, "argv", [str(script), *args])
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(script), run_name="__main__")
    assert exc.value.code == 2
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("name", sorted(MODELS | OUTPUTS))
def test_cli_composition_and_dependency_order(name, monkeypatch, capsys):
    script = Path(__file__).resolve().parents[1] / "scripts" / "render_sql.py"
    monkeypatch.setattr(sys, "argv", [str(script), name])
    runpy.run_path(str(script), run_name="__main__")
    query = capsys.readouterr().out
    assert query == render(name) + "\n" == render(name) + "\n"
    for dependency in MODELS | OUTPUTS:
        uses = list(re.finditer(rf"\b(?:FROM|JOIN) {dependency}\b", query))
        if uses:
            assert 0 <= query.find(f"{dependency} AS (") < uses[0].start()
    assert query.count("(") == query.count(")")


def test_rank_parameters_change_only_expected_literals():
    base = render("highest_rated")
    assert render("highest_rated", min_count=3, top_n=1) == (
        base.replace("rating_count >= 10", "rating_count >= 3").replace("LIMIT 10;", "LIMIT 1;")
    )
    assert render("executive", min_count=3, top_n=1) == render("executive")


def test_dimension_checks_cover_each_key():
    checks = render("dimension_checks")
    for field, table in (("movie_id", "dim_movies"), ("user_id", "dim_users"),
                         ("date_key", "dim_date"), ("genre_name", "dim_genres")):
        assert f"count(*) - count(DISTINCT {field}) FROM {table}" in checks
    assert "count(DISTINCT (movie_id, genre_name))" in checks
    assert "SELECT DISTINCT genre_name" in render("dim_genres")
    assert "SELECT DISTINCT m.movie_id" in render("bridge_movie_genres")
    assert "lower(token) = '(no genres listed)'" in render("bridge_movie_genres")


def test_weighted_mean_and_even_median(snapshot):
    movies, users, _ = snapshot
    ratings = [(10, 1, 1, None), (20, 1, 2, None), (30, 1, 3, None), (10, 2, 5, None)]
    average, midpoint = reference(movies, users, ratings)[4:6]
    assert average == 2.75 and average != mean([2, 5])
    assert midpoint == 2.5
    sql = render("executive")
    assert "avg(rating)" in sql and "percentile_cont(0.5)" in sql


def test_calendar_gap_and_leap_day():
    first = datetime(2020, 1, 31, tzinfo=timezone.utc).date()
    last = datetime(2020, 3, 1, tzinfo=timezone.utc).date()
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    keys = {int(day.strftime("%Y%m%d")) for day in days}
    assert len(keys) == len(days) == 31 and 20200229 in keys
    activity = Counter(day.month for day in days if day in (first, last))
    assert [activity[m] for m in sorted({day.month for day in days})] == [1, 0, 1]
    assert "FROM dim_date d LEFT JOIN fct_ratings" in render("monthly_activity")


def test_top_n_cut_through_tie_is_stable(snapshot):
    movies, _, ratings = snapshot
    for ids in (list(movies), list(reversed(movies))):
        scores = {m: [s for _, movie, s, _ in ratings if movie == m] for m in ids}
        eligible = [m for m in ids if len(scores[m]) >= 2]
        popular = sorted(eligible, key=lambda m: (-len(scores[m]), -mean(scores[m]), m))
        quality = sorted(eligible, key=lambda m: (-mean(scores[m]), -len(scores[m]), m))
        assert popular[:1] == quality[:1] == [1]
    for name in ("highest_rated", "popular_movies"):
        query = render(name, top_n=1)
        assert "dense_rank()" in query and query.endswith("movie_id\nLIMIT 1;")
