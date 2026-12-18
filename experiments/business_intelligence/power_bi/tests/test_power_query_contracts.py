"""Text and generator checks only. No Power Query runtime or database."""

from pathlib import Path
import re
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
M = ROOT / "power_query"
sys.path.insert(0, str(ROOT / "scripts"))
try:
    from power_query_sql import PROJECTIONS, expression, m_literal
    from render_sql import render
finally:
    sys.path.pop(0)


FIELDS = {
    "dim_movies": "movie_id title genres release_year",
    "dim_users": "user_id",
    "fct_ratings": "user_id movie_id rating timestamp rating_timestamp_utc date_key",
    "dim_date": ("date_key calendar_date calendar_year calendar_quarter month_number "
                 "month_name year_month year_month_sort day_of_month day_name iso_week_number is_weekend"),
    "dim_genres": "genre_name is_unclassified",
    "bridge_movie_genres": "movie_id genre_name",
}
TYPES = {
    "rating": "type number", "rating_timestamp_utc": "type datetime",
    "calendar_date": "type date", "is_weekend": "type logical", "is_unclassified": "type logical",
    **dict.fromkeys("title genres genre_name month_name year_month day_name".split(), "type text"),
}


def source(name):
    return (M / f"{name}.pq").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", sorted(FIELDS))
def test_typed_projection(name):
    text = source(name)
    assert f'read_projection("{name}",' in text
    fields = re.findall(r'\{"(\w+)", ([^}]+)\}', text)
    expected = FIELDS[name].split()
    assert fields == [(field, TYPES.get(field, "Int64.Type")) for field in expected]
    # These six BI-2 projections have their final SELECT at the left margin.
    select = re.split(r"^SELECT ", render(name), flags=re.M)[-1]
    select = re.split(r"\sFROM (?:public\.|days\b|bridge_movie_genres\b|\()", select)[0]
    names = re.findall(r'"?(\w+)"?\s*(?:,\s*(?=\w|"|\n)|$)', select.strip())
    assert names == expected


def test_all_statements_round_trip():
    assert set(PROJECTIONS) == set(FIELDS) | {"overlap_checks"}
    record = expression()
    assert record == expression()
    lines = record.splitlines()[1:-1]
    assert len(lines) == len(PROJECTIONS)
    for key, line in zip(PROJECTIONS, lines):
        name, literal = line.strip().removesuffix(",").split(" = ", 1)
        assert name == key and literal.startswith('"') and literal.endswith('"')
        sql = literal[1:-1].replace('""', '"').replace("#(lf)", "\n").replace("#(#)(", "#(")
        assert sql == render(key).removesuffix(";")
        assert "username" not in sql and "created_at" not in sql
    assert m_literal('a#(lf)"\nb') == '"a#(#)(lf)""#(lf)b"'


def test_no_credentials_or_secondary_sources():
    text = "\n".join(p.read_text(encoding="utf-8") for p in M.glob("*.pq")) + expression()
    assert not re.search(r"password|username|database_url|://|access_token|secret|api[_-]?key|"
                         r"file\.contents|web\.contents|odbc\.|expression\.evaluate|"
                         r"\b(?:\d{1,3}\.){3}\d{1,3}\b", text, re.I)
    assert text.count("PostgreSQL.Database(") == 1


def test_parameters_and_epoch_preconditions():
    settings = source("parameters")
    assert set(re.findall(r"\bp[A-Z]\w+", settings)) == {
        "pServer", "pPort", "pDatabase", "pSourceSchema", "pConnectionSeconds",
        "pCommandSeconds", "pAccessApproved", "pUnixSecondsConfirmed",
    }
    for clause in ('pSourceSchema = "public"', 'pAccessApproved = true', 'Whole(pPort, 65535)',
                   'Whole(pConnectionSeconds, 5)', 'Whole(pCommandSeconds, 30)',
                   'EpochConfirmed = pUnixSecondsConfirmed'):
        assert clause in settings
    reader = source("read_projection")
    assert 'Settings = parameters' in reader
    assert 'Record.Field(sql_projections, name)' in reader
    assert 'ConnectionTimeout = Settings[ConnectLimit]' in reader
    assert 'CommandTimeout = Settings[CommandLimit]' in reader
    assert reader.index('Settings[EpochConfirmed] <> true') < reader.index("PostgreSQL.Database(")
    timed = {name for name in PROJECTIONS if "to_timestamp(" in render(name)}
    assert timed == set(re.findall(r'"(\w+)"', reader.split("RequiresEpoch =")[1].split("\n")[0]))


def test_no_row_loss_and_bridge_isolation():
    reader = source("read_projection")
    assert "MissingField.Error" in reader and "Table.TransformColumnTypes" in reader
    for name in (*FIELDS, "read_projection"):
        assert not re.search(r"Table\.(Distinct|SelectRows|Remove|Replace|Join|NestedJoin|Group)|"
                             r"\botherwise\b", source(name))
    assert "bridge_movie_genres" not in render("fct_ratings")
    assert "SELECT DISTINCT m.movie_id" in render("bridge_movie_genres")
    assert "(no genres listed)" in render("dim_genres")


def test_checks_are_enforced():
    text = source("validation_diagnostics")
    checks = dict(re.findall(r'^\s*\{"(\w+)", .*?, (true|false)\}[,]?$', text, re.M))
    for key in (*FIELDS, "missing_release_years", "unrated_movies", "genre_expansion"):
        assert checks[key] == "false"
    for key in ("duplicate_movie_keys", "duplicate_user_keys", "duplicate_genre_keys",
                "duplicate_date_keys", "duplicate_rating_pairs", "duplicate_memberships",
                "missing_movie_references", "missing_user_references", "invalid_rating_values",
                "invalid_half_steps", "missing_timestamps", "conversion_errors",
                "genre_expansion_delta", "membership_delta", "calendar_gap"):
        assert checks[key] == "true"
    for clause in ("JoinKind.LeftAnti", "Number.Mod([rating] * 2, 1)", "Table.SelectRowsWithErrors",
                   'Excess(Facts, {"user_id", "movie_id"})', "Reference[genre_observations]",
                   "each [votes] * [tags]", 'Excess(Bridge, {"movie_id", "genre_name"})'):
        assert clause in text
    gate = source("validation_gate")
    assert "Table.Buffer(validation_diagnostics)" in gate
    assert "[blocking] and [value] <> 0" in gate
    assert "else error Error.Record" in gate


def test_overlap_staging_and_required_files():
    assert {path.stem for path in M.glob("*.pq")} >= set(FIELDS) | {
        "read_projection", "parameters", "overlap_reference",
        "validation_diagnostics", "validation_gate",
    }
    staging = source("overlap_reference")
    assert 'read_projection("overlap_checks",' in staging
    diagnostic = source("validation_diagnostics")
    assert "Table.SingleRow(overlap_reference)" in diagnostic
    for field in ("interactions", "expected_expansion", "genre_observations",
                  "reconciled_interactions"):
        assert f'{{"{field}", Int64.Type}}' in staging
        assert f"Reference[{field}]" in diagnostic
        assert f"AS {field}" in render("overlap_checks")
