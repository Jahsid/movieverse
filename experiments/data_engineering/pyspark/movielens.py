"""Explicit-schema MovieLens DataFrame exercises and bounded reconciliation."""

from collections import Counter
import csv
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import math
from heapq import nsmallest
from pathlib import Path
from time import monotonic

MOVIE_SCHEMA = "movieId INT, title STRING, genres STRING"
RATING_SCHEMA = "userId INT, movieId INT, rating DOUBLE, timestamp LONG"
MOVIE_HEADER = ("movieId", "title", "genres")
RATING_HEADER = ("userId", "movieId", "rating", "timestamp")
MAX_EPOCH = 253402300799
VALID_RATINGS = {n / 2 for n in range(1, 11)}


def source_rows(path, header):
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.reader(stream, strict=True)
        try:
            if tuple(next(reader, ())) != header:
                raise ValueError(f"{path.name}: unexpected CSV header")
            for row in reader:
                if len(row) != len(header):
                    raise ValueError(f"{path.name}:{reader.line_num}: wrong field count")
                yield reader.line_num, row
        except csv.Error as error:
            raise ValueError(f"{path.name}:{reader.line_num}: malformed CSV") from error


def check_identifier(value):
    number = int(value)
    if not 1 <= number <= 2**31 - 1:
        raise ValueError("identifier outside positive INT range")
    return number


def source_summary(raw):
    """Independent strict CSV pass. Store keys and counts, rather than source rows."""
    movies = set()
    for line, (movie, title, genres) in source_rows(raw / "movies.csv", MOVIE_HEADER):
        try:
            movie = check_identifier(movie)
            if movie in movies or not title.strip() or not genres.strip():
                raise ValueError("duplicate ID or missing title/genres")
        except ValueError as error:
            raise ValueError(f"movies.csv:{line}: {error}") from error
        movies.add(movie)

    keys = set()
    users, rated, categories = Counter(), Counter(), Counter()
    half_sum = high = 0
    min_rating, max_rating = 5.0, 0.5
    first_epoch, last_epoch = MAX_EPOCH, 0
    for line, (user, movie, rating, epoch) in source_rows(raw / "ratings.csv", RATING_HEADER):
        try:
            user, movie = check_identifier(user), check_identifier(movie)
            rating = Decimal(rating)
            epoch = int(epoch)
            if not rating.is_finite() or rating not in VALID_RATINGS or not 0 <= epoch <= MAX_EPOCH:
                raise ValueError("invalid half-star rating or Unix timestamp")
            if movie not in movies or (user, movie) in keys:
                raise ValueError("unknown movie reference or duplicate user/movie key")
        except (ValueError, InvalidOperation) as error:
            raise ValueError(f"ratings.csv:{line}: {error}") from error
        keys.add((user, movie))
        users[user] += 1
        rated[movie] += 1
        half_sum += int(2 * rating)
        high += rating >= 4
        label = "high" if rating >= 4 else "medium" if rating >= 3 else "low"
        categories[label] += 1
        min_rating, max_rating = min(min_rating, float(rating)), max(max_rating, float(rating))
        first_epoch, last_epoch = min(first_epoch, epoch), max(last_epoch, epoch)
    if not keys:
        raise ValueError("ratings.csv: expected at least one rating")
    return {
        "movies": len(movies), "ratings": len(keys), "users": len(users), "rated_movies": len(rated),
        "unrated_movies": len(movies) - len(rated), "rating_sum": half_sum / 2,
        "mean_rating": half_sum / (2 * len(keys)), "min_rating": min_rating, "max_rating": max_rating,
        "high_ratings": high, "first_epoch": first_epoch, "last_epoch": last_epoch,
        "rating_categories": dict(categories),
        "top_users": top_counts(users), "top_movies": top_counts(rated),
        "duplicate_keys": 0, "duplicate_movie_ids": 0, "missing_references": 0,
        "invalid_ratings": 0, "invalid_movies": 0, "missing_rating_rows": 0, "missing_movie_rows": 0,
    }


def top_counts(counts):
    return [list(pair) for pair in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:10]]


def read_csv(spark, path, schema, header=True):
    return (spark.read.schema(schema).option("header", header).option("mode", "FAILFAST")
            .option("enforceSchema", "false").option("escape", '"')
            .option("unescapedQuoteHandling", "RAISE_ERROR").csv(str(path)))


def rating_is_valid():
    from pyspark.sql import functions as F

    return F.coalesce(
        (F.col("userId") > 0) & (F.col("movieId") > 0) & F.col("rating").isin(*sorted(VALID_RATINGS))
        & F.col("timestamp").between(0, MAX_EPOCH), F.lit(False)
    )


def ratings_with_labels(ratings):
    from pyspark.sql import functions as F

    return (ratings.withColumnRenamed("movieId", "movie_id")
            .withColumn("rating_group", F.when(F.col("rating") >= 4, "high")
                        .when(F.col("rating") >= 3, "medium").otherwise("low"))
            .withColumn("rated_at", F.timestamp_seconds("timestamp"))
            .withColumn("rated_on", F.col("rated_at").cast("date"))
            .drop("timestamp"))


def synthetic_checks(spark, scratch):
    from py4j.protocol import Py4JJavaError
    from pyspark.errors import PySparkException
    from pyspark.sql import functions as F

    frame = spark.createDataFrame([(1, 10, 4.5, 0), (1, 10, 4.5, 0), (2, 11, None, 0),
                                   (0, 12, 4.2, 0), (3, 13, 4.0, -1)], RATING_SCHEMA)
    results = {
        "invalid": frame.where(~rating_is_valid()).count(),
        "missing": frame.where(F.col("rating").isNull()).count(),
        "present": frame.where(F.col("rating").isNotNull()).count(),
        "after_drop_missing": frame.dropna(subset=["rating"]).count(),
        "after_key_deduplication": frame.dropDuplicates(["userId", "movieId"]).count(),
        "filled_rating": frame.where(F.col("userId") == 2).fillna({"rating": 3.0}).first().rating,
    }
    fixture = scratch / "malformed-ratings.csv"
    with fixture.open("x", encoding="utf-8") as artifact:
        artifact.write("1,10,4.5,0\n2,11,not-a-rating,1\n")
    try:
        read_csv(spark, fixture, RATING_SCHEMA, header=False).select("rating").limit(2).collect()
    except (PySparkException, Py4JJavaError) as error:
        if "MALFORMED_RECORD_IN_PARSING" not in str(error):
            raise
        results["malformed_csv_rejected"] = True
    if results != {"invalid": 3, "missing": 1, "present": 4, "after_drop_missing": 4,
                   "after_key_deduplication": 4, "filled_rating": 3.0, "malformed_csv_rejected": True}:
        raise RuntimeError(f"Unexpected synthetic fixture results: {results}")
    return results


def compare(actual, expected):
    if not math.isclose(actual["mean_rating"], expected["mean_rating"], rel_tol=1e-12):
        raise ValueError("Spark mean rating differs from independent CSV mean")
    differences = {key for key, value in expected.items() if key != "mean_rating" and actual.get(key) != value}
    if differences:
        raise ValueError(f"MovieLens reconciliation differs for: {', '.join(sorted(differences))}")


def exercise(spark, scratch, raw):
    from pyspark.sql import functions as F

    started = monotonic()
    expected = source_summary(raw)
    timings = {"independent_csv_validation": monotonic() - started}

    def timed(label, operation):
        began = monotonic()
        result = operation()
        timings[label] = monotonic() - began
        return result

    started = monotonic()
    # Fail-fast malformed checks should still inspect fields not projected by an action.
    spark.conf.set("spark.sql.csv.parser.columnPruning.enabled", "false")
    movies = read_csv(spark, raw / "movies.csv", MOVIE_SCHEMA)
    ratings = read_csv(spark, raw / "ratings.csv", RATING_SCHEMA)
    schemas = {"movies": movies.schema.simpleString(), "ratings": ratings.schema.simpleString()}
    if schemas != {"movies": "struct<movieId:int,title:string,genres:string>",
                   "ratings": "struct<userId:int,movieId:int,rating:double,timestamp:bigint>"}:
        raise ValueError("Unexpected MovieLens schema")
    movies.printSchema()
    ratings.printSchema()
    high = ratings.filter(F.col("rating") >= 4).select("userId", "movieId", F.col("rating").alias("stars"))
    # Capture the logical plan in the owned stdout diagnostic.
    high.explain(mode="extended")
    timings["dataframe_setup_and_plan"] = monotonic() - started

    missing_movies = F.col("movieId").isNull() | F.col("title").isNull() | F.col("genres").isNull()
    missing_ratings = (F.col("userId").isNull() | F.col("movieId").isNull()
                       | F.col("rating").isNull() | F.col("timestamp").isNull())
    movie_stats = timed("movie_validation_action", lambda: movies.agg(
        F.count("*").alias("movies"), F.count_distinct("movieId").alias("movie_ids"),
        F.count_if(missing_movies).alias("missing_movie_rows"),
        F.count_if(missing_movies | (F.col("movieId") <= 0) | (F.trim("title") == "")
                   | (F.trim("genres") == "")).alias("invalid_movies"),
    ).first().asDict())
    actual = timed("rating_validation_action", lambda: ratings.agg(
        F.count("*").alias("ratings"), F.count_distinct("userId", "movieId").alias("rating_keys"),
        F.count_distinct("userId").alias("users"), F.count_distinct("movieId").alias("rated_movies"),
        F.count_if(missing_ratings).alias("missing_rating_rows"),
        F.count_if(~rating_is_valid()).alias("invalid_ratings"),
        F.sum("rating").alias("rating_sum"), F.avg("rating").alias("mean_rating"),
        F.min("rating").alias("min_rating"), F.max("rating").alias("max_rating"),
        F.min("timestamp").alias("first_epoch"), F.max("timestamp").alias("last_epoch"),
    ).first().asDict())
    actual.update(movie_stats)
    if actual["invalid_ratings"] or actual["invalid_movies"]:
        raise ValueError(f"MovieLens contains invalid rows: {actual}")
    actual["duplicate_keys"] = actual["ratings"] - actual.pop("rating_keys")
    actual["duplicate_movie_ids"] = actual["movies"] - actual.pop("movie_ids")
    # This join is a source-integrity check only. Join exercises belong to 2E-4.
    actual["missing_references"] = timed("reference_validation_action", lambda: ratings.select("movieId")
                                         .distinct().join(movies.select("movieId"), "movieId", "left_anti").count())
    actual["unrated_movies"] = actual["movies"] - actual["rated_movies"]
    actual["high_ratings"] = timed("high_rating_count", high.count)
    repeated = timed("repeated_high_rating_count", high.count)
    if repeated != actual["high_ratings"]:
        raise ValueError("Repeated count changed")
    timed("movie_show", lambda: movies.orderBy("movieId").show(10, truncate=False))
    timed("rating_show", lambda: ratings.orderBy("userId", "movieId").show(10, truncate=False))
    enhanced = ratings_with_labels(ratings)
    actual["rating_categories"] = timed("rating_categories", lambda: {
        row[0]: row[1] for row in enhanced.groupBy("rating_group").count().limit(4).collect()
    })
    for field, key in (("userId", "top_users"), ("movieId", "top_movies")):
        actual[key] = timed(key, lambda: [
            list(row) for row in ratings.groupBy(field).count()
            .orderBy(F.desc("count"), field).limit(10).collect()
        ])
    identities = timed("distinct_id_samples", lambda: {
        "users": [row[0] for row in ratings.select("userId").distinct().orderBy("userId").take(10)],
        "movies": [row[0] for row in ratings.select("movieId").distinct().orderBy("movieId").take(10)],
    })
    utc_preview = timed("utc_timestamp_sample", lambda: [
        list(row) for row in enhanced.orderBy("userId", "movie_id").select(
            "userId", "movie_id", F.date_format("rated_at", "yyyy-MM-dd'T'HH:mm:ss'Z'"),
            F.col("rated_on").cast("string"),
        ).take(10)
    ])
    smallest = nsmallest(10, ((int(user), int(movie), int(epoch))
                             for _, (user, movie, _, epoch) in source_rows(raw / "ratings.csv", RATING_HEADER)))
    reference_preview = []
    for user, movie, epoch in smallest:
        dt = datetime.fromtimestamp(epoch, timezone.utc)
        reference_preview.append([user, movie, dt.isoformat().replace("+00:00", "Z"), dt.date().isoformat()])
    if utc_preview != reference_preview:
        raise ValueError("UTC timestamp/date sample differs from the independent CSV preview")
    compare(actual, expected)
    failures = timed("synthetic_quality_checks", lambda: synthetic_checks(spark, scratch))
    return {"schemas": schemas, "actual": actual, "expected": expected, "action_seconds": timings,
            "distinct_id_samples": identities, "utc_preview": utc_preview,
            "synthetic_quality": failures}
