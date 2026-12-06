"""Independent standard-library reference for the MovieLens analytical lab."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
from fractions import Fraction
import math

from movielens import MOVIE_HEADER, RATING_HEADER, source_rows, source_summary

UNCLASSIFIED = "(no genres listed)"
MIN_RATINGS = 50
TOP = 10
TOP_GENRE = 3
BOUNDS = {"overview": 1, "rating_distribution": 10, "most_rated_movies": TOP,
          "highest_rated_movies": TOP, "unrated_movies": 100,
          "most_active_users": TOP, "average_rating_by_user": 650, "positive_ratings": 1,
          "by_year": 60, "by_month": 600, "genre_movies": 30, "genre_ratings": 30,
          "top_movies_by_genre": 90, "popularity": 1}


def genre_tokens(value):
    if not value or value.strip().lower() == UNCLASSIFIED:
        return {UNCLASSIFIED}
    return {item.strip() for item in value.split("|") if item.strip()} or {UNCLASSIFIED}


def score(ratings):
    total = sum(ratings.values())
    return [total, sum(value * count for value, count in ratings.items()) / (2 * total) if total else None]


def high_score(row):
    movie, _, count, mean = row
    return -mean, -count, movie


def reference(raw):
    baseline = source_summary(raw)
    movies = {int(movie): title for _, (movie, title, _) in source_rows(raw / "movies.csv", MOVIE_HEADER)}
    genre_movies = defaultdict(set)
    for _, (movie, _, genres) in source_rows(raw / "movies.csv", MOVIE_HEADER):
        for genre in genre_tokens(genres):
            genre_movies[genre].add(int(movie))

    by_movie, by_user, by_year, by_month = (defaultdict(Counter) for _ in range(4))
    distribution = Counter()
    for _, (user, movie, rating, epoch) in source_rows(raw / "ratings.csv", RATING_HEADER):
        half = int(float(rating) * 2)
        when = datetime.fromtimestamp(int(epoch), timezone.utc)
        distribution[half] += 1
        for groups, key in ((by_movie, int(movie)), (by_user, int(user)),
                            (by_year, when.strftime("%Y")), (by_month, when.strftime("%Y-%m"))):
            groups[key][half] += 1

    movie_scores = {movie: [movie, movies[movie], *score(ratings)] for movie, ratings in by_movie.items()}
    user_scores = [[user, *score(values)] for user, values in sorted(by_user.items())]
    most_active = sorted(([user, *score(values), min(values) / 2, max(values) / 2]
                          for user, values in by_user.items()), key=lambda row: (-row[1], row[0]))[:TOP]
    genre_scores, top_by_genre = [], []
    for genre, members in sorted(genre_movies.items()):
        combined = sum((by_movie[m] for m in members if m in by_movie), Counter())
        genre_scores.append([genre, *score(combined)])
        eligible = [movie_scores[m] for m in members if m in by_movie and movie_scores[m][2] >= MIN_RATINGS]
        top_by_genre.extend([genre, rank, *row] for rank, row in enumerate(
            sorted(eligible, key=high_score)[:TOP_GENRE], 1))
    summary = [baseline[k] for k in ("movies", "rated_movies", "unrated_movies", "ratings", "users",
                                       "rating_sum", "mean_rating", "first_epoch", "last_epoch")]
    counts = {
        "inner_rows": baseline["ratings"], "inner_movies": baseline["rated_movies"],
        "semi_movies": baseline["rated_movies"], "anti_movies": baseline["unrated_movies"],
        "left_rows": baseline["ratings"] + baseline["unrated_movies"], "left_movies": baseline["movies"],
        "right_rows": baseline["ratings"], "full_rows": baseline["ratings"] + baseline["unrated_movies"],
        "genre_relationships": sum(len(members) for members in genre_movies.values()),
        "genre_rating_rows": sum(row[1] for row in genre_scores),
    }
    expected = {
        "overview": [summary],
        "rating_distribution": [[v / 2, count] for v, count in sorted(distribution.items())],
        "most_rated_movies": sorted(movie_scores.values(), key=lambda r: (-r[2], r[0]))[:TOP],
        "highest_rated_movies": sorted((r for r in movie_scores.values() if r[2] >= MIN_RATINGS),
                                       key=high_score)[:TOP],
        "unrated_movies": [[movie, movies[movie]] for movie in sorted(movies.keys() - by_movie.keys())],
        "most_active_users": most_active,
        "average_rating_by_user": user_scores,
        "positive_ratings": [[baseline["high_ratings"], baseline["ratings"],
                              float(Fraction(100 * baseline["high_ratings"], baseline["ratings"]))]],
        "by_year": [[year, *score(values)] for year, values in sorted(by_year.items())],
        "by_month": [[month, *score(values)] for month, values in sorted(by_month.items())],
        "genre_movies": [[genre, len(ids)] for genre, ids in sorted(genre_movies.items())],
        "genre_ratings": genre_scores,
        "top_movies_by_genre": top_by_genre,
        "popularity": [[baseline["movies"], baseline["ratings"], baseline["unrated_movies"]]],
    }
    return expected, counts


def reconcile(name, actual, expected):
    if len(actual) != len(expected):
        raise ValueError(f"{name}: expected {len(expected)} rows, got {len(actual)}")
    for index, (row, target) in enumerate(zip(actual, expected, strict=True)):
        if len(row) != len(target):
            raise ValueError(f"{name}: row {index} has a different width")
        for column, (value, wanted) in enumerate(zip(row, target, strict=True)):
            if isinstance(wanted, float):
                matches = isinstance(value, (int, float)) and math.isclose(value, wanted, rel_tol=1e-12)
            else:
                matches = value == wanted
            if not matches:
                raise ValueError(f"{name}: row {index}, column {column}: {value!r} != {wanted!r}")
