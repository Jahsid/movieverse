import pytest

from experiments.ml_engineering.baseline import Rating, temporal_split
from experiments.ml_engineering.feature_contracts import (
    fit_snapshot, metadata_features, read_sources, require_snapshot_use, validate_features,
)


@pytest.fixture
def movies():
    return {1: ("First (1999)", " Drama |Drama|Comedy "), 2: ("Second", ""),
            3: ("Third (2001)", "(no genres listed)")}


def test_feature_values_and_missing_semantics(movies):
    training = [Rating(1, 1, 5, 2), Rating(1, 2, 3, 4), Rating(2, 1, 3, 5)]
    tables = fit_snapshot(training, movies, 10)
    user = tables["users"][0]
    assert (user["interaction_count"], user["mean_rating"], user["rating_stddev"]) == (2, 4, 1)
    assert (user["minimum_rating"], user["maximum_rating"], user["recency_seconds"]) == (3, 5, 6)
    assert (user["positive_count"], user["positive_proportion"]) == (1, .5)
    assert user["first_observed_utc"] == "1970-01-01T00:00:02+00:00"
    assert not user["sufficient_history"]
    first, second, third = tables["movies"]
    assert first["rating_variance"] == 1
    assert second["rating_variance"] == 0
    assert third["rating_variance"] is third["mean_rating"] is None
    assert third["interaction_count"] == 0 and not third["training_observed"]
    assert tables["metadata"][0]["genre_indicators"] == ["Comedy", "Drama"]
    assert tables["metadata"][0]["release_year"] == 1999
    assert tables["metadata"][1]["missing_release_year"]
    assert tables["metadata"][2]["unclassified_genre"]
    summary = validate_features(tables)
    assert summary["movies"]["missing"]["mean_rating"] == 1
    assert summary == validate_features(fit_snapshot(training[::-1], movies, 10))


@pytest.mark.parametrize("held_out_index", [4, 6], ids=["validation", "test"])
def test_held_out_mutations_do_not_affect_features(movies, held_out_index):
    rows = [Rating(user, 1, 3, user) for user in range(1, 9)]
    cutoffs, (train, _, _) = temporal_split(rows, 50, 75)
    expected = fit_snapshot(train, movies, cutoffs[0])
    held_out = rows[held_out_index]
    rows[held_out_index] = Rating(999, 2, 5, held_out.timestamp)
    _, (train, _, _) = temporal_split(rows, 50, 75)
    observed = fit_snapshot(train, movies, cutoffs[0])
    assert observed == expected
    assert {row["user_id"] for row in observed["users"]} == {1, 2, 3, 4}
    assert observed["movies"][1]["interaction_count"] == 0


@pytest.mark.parametrize("timestamp", [10, 11])
def test_reject_late_fitting_data(movies, timestamp):
    with pytest.raises(ValueError, match="at or after"):
        fit_snapshot([Rating(1, 1, 5, timestamp)], movies, 10)


def test_snapshot_cannot_be_used_for_interaction_training():
    with pytest.raises(ValueError, match="unavailable"):
        require_snapshot_use(10, 9, purpose="post_cutoff_scoring")
    with pytest.raises(ValueError, match="unavailable"):
        require_snapshot_use(10, 10, purpose="interaction_training")
    require_snapshot_use(10, 10, purpose="post_cutoff_scoring")


def test_metadata_does_not_declare_availability():
    row = metadata_features(2, "Movie (1985)", "(NO GENRES LISTED)")
    assert row["release_year"] == 1985 and row["unclassified_genre"]
    assert "training_observed" not in row


def test_duplicate_feature_keys(movies):
    tables = fit_snapshot([Rating(1, 1, 5, 2)], movies, 10)
    tables["users"].append(tables["users"][0])
    with pytest.raises(ValueError, match="duplicate"):
        validate_features(tables)


def test_feature_schema_rejects_missing_fields_and_boolean_counts(movies):
    tables = fit_snapshot([Rating(1, 1, 5, 2)], movies, 10)
    tables["users"][0]["interaction_count"] = True
    with pytest.raises(ValueError, match="invalid type"):
        validate_features(tables)
    tables["users"][0].pop("interaction_count")
    with pytest.raises(ValueError, match="wrong feature fields"):
        validate_features(tables)


@pytest.mark.parametrize("rating_row", [
    "0,1,4,1", "1,2,4,1", "1,1,4.0000000000000001,1", "1,1,NaN,1",
    "1,1,4,-1", "1,1,4,9999999999999999999", "1,1,4", "1,1,4,1\n1,1,5,2",
    '1,1,"4,1',
])
def test_invalid_sources(tmp_path, rating_row):
    movies, ratings = tmp_path / "movies.csv", tmp_path / "ratings.csv"
    movies.write_text("movieId,title,genres\n1,Valid,\n")
    ratings.write_text("userId,movieId,rating,timestamp\n" + rating_row + "\n")
    with pytest.raises(ValueError):
        read_sources(movies, ratings)


def test_csv_line_endings_preserve_typed_rows(tmp_path):
    movie_path, rating_path = tmp_path / "movies.csv", tmp_path / "ratings.csv"
    movie_csv = 'movieId,title,genres\n1,"Title, The (1990)",Comedy\n'
    ratings_csv = "userId,movieId,rating,timestamp\n1,1,4.5,1\n"
    movie_path.write_bytes(movie_csv.encode())
    rating_path.write_bytes(ratings_csv.encode())
    first = read_sources(movie_path, rating_path)
    movie_path.write_bytes(movie_csv.replace("\n", "\r\n").encode())
    rating_path.write_bytes(ratings_csv.replace("\n", "\r\n").encode())
    assert read_sources(movie_path, rating_path) == first


@pytest.mark.parametrize("movies_csv", [
    "id,title,genres\n1,Valid,Drama\n",
    "movieId,title,genres\n1,Valid,Drama\n1,Again,Drama\n",
    "movieId,title,genres\n1,   ,Drama\n",
])
def test_invalid_movie_schema(tmp_path, movies_csv):
    movie_path, rating_path = tmp_path / "movies.csv", tmp_path / "ratings.csv"
    movie_path.write_text(movies_csv)
    rating_path.write_text("userId,movieId,rating,timestamp\n1,1,4.5,1\n")
    with pytest.raises(ValueError):
        read_sources(movie_path, rating_path)


def test_materialization_round_trip(tmp_path, monkeypatch):
    import hashlib
    import json

    from experiments.ml_engineering import feature_contracts as contracts
    from experiments.ml_engineering.baseline import ratings_digest, utc

    source = {
        "movies": "movieId,title,genres\n1,First,Drama\n2,Second,\n",
        "ratings": "userId,movieId,rating,timestamp\n1,1,5,1\n2,1,4.5,2\n3,1,4,3\n4,1,3,4\n",
    }
    files = {}
    for name, content in source.items():
        path = tmp_path / f"{name}.csv"
        path.write_bytes(content.encode())
        files[name] = [path.name, hashlib.sha256(path.read_bytes()).hexdigest()]
    protocol = {
        "files": files, "train_percent": 50, "validation_end_percent": 75,
        "expected_cutoffs_utc": [utc(3), utc(4)], "relevant_rating": 4, "minimum_history": 5,
    }
    rows = [Rating(1, 1, 5.0, 1), Rating(2, 1, 4.5, 2),
            Rating(3, 1, 4.0, 3), Rating(4, 1, 3.0, 4)]
    splits = {
        name: {"rows": len(part), "sha256": ratings_digest(part),
               "utc_min_max": [utc(part[0].timestamp), utc(part[-1].timestamp)]}
        for name, part in zip(("train", "validation", "test"), (rows[:2], rows[2:3], rows[3:]))
    }
    cold = {"held_out_users": 1, "evaluated_users": 0, "exclusions": {"cold_user": 1}}
    baseline = {"protocol": protocol, "splits": splits, "validation": cold, "test": cold,
                "source": {"logical_sha256": ratings_digest(rows), "movies": 2}}
    for setting, value in (("PROTOCOL", protocol), ("STAGE3A", {"results": baseline})):
        path = tmp_path / f"{setting}.json"
        path.write_text(json.dumps(value))
        monkeypatch.setattr(contracts, setting, path)
    monkeypatch.setattr(contracts, "ROOT", tmp_path)
    outputs = [tmp_path / "first", tmp_path / "second"]
    for output in outputs:
        output.mkdir()
    a, b = [contracts.materialize(output) for output in outputs]
    assert a["features"] == b["features"]
    assert a["feature_manifest_sha256"] == b["feature_manifest_sha256"]
    assert a["dataset"]["rating_sum"] == 16.5
    assert a["features"]["training_split_sha256"] == splits["train"]["sha256"]
    assert a["availability_audit"]["catalog_movies_without_training_ratings"] == 1
    assert a["availability_audit"]["catalog_movies_without_any_ratings"] == 1
    for name in ("users", "movies", "metadata"):
        assert (outputs[0] / f"{name}.json").read_bytes() == (outputs[1] / f"{name}.json").read_bytes()
