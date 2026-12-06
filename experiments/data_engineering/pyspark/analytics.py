"""Read-only Spark joins, grouped analytics and windows for MovieLens."""

from time import monotonic

from analytics_reference import BOUNDS, MIN_RATINGS, TOP, TOP_GENRE, UNCLASSIFIED, reconcile, reference
from analytics_sql import GENRES, QUERIES
from movielens import MOVIE_SCHEMA, RATING_SCHEMA, rating_is_valid, read_csv


def genre_bridge(movies):
    from pyspark.sql import functions as F

    tokens = F.array_distinct(F.filter(
        F.transform(F.split(F.coalesce("genres", F.lit("")), r"[|]"), lambda token: F.trim(token)),
        lambda token: token != "",
    ))
    normalized = F.when((F.size(tokens) == 0) | (F.lower(F.trim("genres")) == UNCLASSIFIED),
                        F.array(F.lit(UNCLASSIFIED))).otherwise(tokens)
    return movies.select("movieId", F.explode(normalized).alias("genre"))


def movie_popularity(movies, scores):
    from pyspark.sql import functions as F

    return (movies.join(scores, "movieId", "left")
            .select("movieId", "title", F.coalesce("n", F.lit(0)).alias("n"), "mean"))


def dataframe_queries(movies, ratings, bridge):
    from pyspark.sql import Window, functions as F

    n = F.count("*").alias("n")
    mean = F.avg("rating").alias("mean")
    movies_total = movies.agg(F.count("*").alias("movies"))
    ratings_total = ratings.agg(F.count_distinct("movieId").alias("rated"), n,
                                F.count_distinct("userId").alias("users"), F.sum("rating").alias("total"),
                                mean, F.min("timestamp").alias("first"), F.max("timestamp").alias("last"))
    scores = ratings.groupBy("movieId").agg(n, mean)
    movies_scored = movies.join(scores, "movieId").select("movieId", "title", "n", "mean")
    users = ratings.groupBy("userId").agg(n, mean, F.min("rating").alias("min"), F.max("rating").alias("max"))
    positive = ratings.agg(F.count_if(F.col("rating") >= 4).alias("positive"), n)
    rank_window = Window.partitionBy("genre").orderBy(F.desc("mean"), F.desc("n"), "movieId")
    ranked = (bridge.join(movies_scored, "movieId").where(F.col("n") >= MIN_RATINGS)
              .withColumn("position", F.row_number().over(rank_window)))
    popularity = movie_popularity(movies, scores)
    queries = {
        # The cross join is explicitly between two one-row aggregate summaries.
        "overview": movies_total.crossJoin(ratings_total).select(
            "movies", "rated", F.col("movies") - F.col("rated"), "n", "users", "total", "mean", "first", "last"),
        "rating_distribution": ratings.groupBy("rating").agg(n).orderBy("rating"),
        "most_rated_movies": movies_scored.orderBy(F.desc("n"), "movieId").limit(TOP),
        "highest_rated_movies": movies_scored.where(F.col("n") >= MIN_RATINGS)
        .orderBy(F.desc("mean"), F.desc("n"), "movieId").limit(TOP),
        "unrated_movies": movies.join(ratings.select("movieId"), "movieId", "left_anti")
        .select("movieId", "title").orderBy("movieId"),
        "most_active_users": users.orderBy(F.desc("n"), "userId").limit(TOP),
        "average_rating_by_user": users.select("userId", "n", "mean").orderBy("userId"),
        "positive_ratings": positive.select("positive", "n", 100.0 * F.col("positive") / F.col("n")),
        "genre_movies": bridge.groupBy("genre").agg(F.count_distinct("movieId")).orderBy("genre"),
        "genre_ratings": bridge.join(ratings, "movieId", "left").groupBy("genre")
        .agg(F.count("rating"), mean).orderBy("genre"),
        "top_movies_by_genre": ranked.where(F.col("position") <= TOP_GENRE)
        .select("genre", "position", "movieId", "title", "n", "mean").orderBy("genre", "position"),
        "popularity": popularity.agg(F.count("*"), F.sum("n"),
                                     F.count_if((F.col("n") == 0) & F.col("mean").isNull())),
    }
    for name, pattern in (("by_year", "yyyy"), ("by_month", "yyyy-MM")):
        queries[name] = (ratings.withColumn("period", F.date_format(F.timestamp_seconds("timestamp"), pattern))
                         .groupBy("period").agg(n, mean).orderBy("period"))
    return queries


def join_counts(movies, ratings):
    from pyspark.sql import functions as F

    # Keep just the join keys, then summarize each relation on Spark.
    movie_ids, rating_ids = movies.select("movieId"), ratings.select("movieId")
    pieces = []
    for label, kind in (("inner", "inner"), ("left", "left"), ("right", "right"),
                        ("full", "full"), ("semi", "left_semi"), ("anti", "left_anti")):
        count = movie_ids.join(rating_ids, "movieId", kind).agg(
            F.count("*").alias("rows"), F.count_distinct("movieId").alias("movies"))
        pieces.append(count.select(F.lit(label).alias("join_type"), "rows", "movies"))
    frame = pieces[0]
    for piece in pieces[1:]:
        frame = frame.unionByName(piece)
    result = {}
    for label, rows, movies_count in frame.collect():
        result[f"{label}_movies" if label in ("semi", "anti") else f"{label}_rows"] = rows
        if label in ("inner", "left"):
            result[f"{label}_movies"] = movies_count
    return result


def synthetic(spark):
    from pyspark.sql import Window, functions as F

    movies = spark.createDataFrame([(1, "A", " Action |Comedy|Action "), (2, "B", None),
                                    (3, "C", "  |  "), (4, "D", "(NO GENRES LISTED)")], MOVIE_SCHEMA)
    ratings = spark.createDataFrame([(1, 1, 4.0, 0), (2, 1, 5.0, 0), (3, 9, 3.0, 0)], RATING_SCHEMA)
    bridge = genre_bridge(movies)
    bridge_rows = [list(r) for r in bridge.orderBy("movieId", "genre").collect()]
    expected_bridge = [[1, "Action"], [1, "Comedy"]] + [[m, UNCLASSIFIED] for m in (2, 3, 4)]
    reconcile("synthetic genre tokens", bridge_rows, expected_bridge)
    counts = join_counts(movies, ratings)
    if counts != {"inner_rows": 2, "inner_movies": 1, "left_rows": 5, "left_movies": 4,
                  "right_rows": 3, "full_rows": 6, "semi_movies": 1, "anti_movies": 3}:
        raise ValueError(f"Unexpected synthetic joins: {counts}")
    expanded = bridge.join(ratings, "movieId").count()
    if expanded != 4:
        raise ValueError("Two genre memberships and two ratings should produce four joined rows")
    # Unrated movies must have a null mean after filling the count with zero.
    scores = ratings.groupBy("movieId").agg(F.count("*").alias("n"), F.avg("rating").alias("mean"))
    zeros = [list(r) for r in movie_popularity(movies, scores).where("n = 0").orderBy("movieId")
             .select("movieId", "n", "mean").collect()]
    reconcile("synthetic unrated nulls", zeros, [[n, 0, None] for n in (2, 3, 4)])

    tied = spark.createDataFrame([(1, 10, 4.5), (2, 10, 4.5), (3, 8, 4.0)], "movieId INT, n INT, mean DOUBLE")
    by_count = Window.orderBy(F.desc("n"))
    by_mean = Window.orderBy(F.desc("mean"))
    ranked = tied.select("movieId", F.row_number().over(Window.orderBy(F.desc("n"), "movieId")).alias("position"),
                         F.rank().over(by_count).alias("rank"),
                         F.dense_rank().over(by_count).alias("dense_rank"),
                         F.rank().over(by_mean).alias("mean_rank")).orderBy("position")
    tie_results = [list(r) for r in ranked.collect()]
    reconcile("synthetic ties", tie_results, [[1, 1, 1, 1, 1], [2, 2, 1, 1, 1], [3, 3, 3, 2, 3]])
    return {"joins": counts, "genre_bridge": bridge_rows, "genre_rating_rows": expanded,
            "unrated_nulls": zeros, "ties": tie_results}


def exercise(spark, raw):
    from pyspark.sql import functions as F

    started = monotonic()
    expected, expected_counts = reference(raw)
    timings = {"independent_csv_reference": monotonic() - started}
    began = monotonic()
    spark.conf.set("spark.sql.csv.parser.columnPruning.enabled", "false")
    movies = read_csv(spark, raw / "movies.csv", MOVIE_SCHEMA)
    ratings = read_csv(spark, raw / "ratings.csv", RATING_SCHEMA)
    movies.createOrReplaceTempView("mv_movies")
    ratings.createOrReplaceTempView("mv_ratings")
    spark.sql(GENRES).createOrReplaceTempView("mv_sql_genres")
    bridge = genre_bridge(movies)
    queries = dataframe_queries(movies, ratings, bridge)
    timings["dataframe_setup"] = monotonic() - began
    began = monotonic()
    if ratings.where(~rating_is_valid()).limit(1).count() or movies.where(
        F.col("movieId").isNull() | (F.col("movieId") <= 0) | F.col("title").isNull()
        | F.col("genres").isNull() | (F.trim("title") == "") | (F.trim("genres") == "")
    ).limit(1).count():
        raise ValueError("Spark parser or business validation identified an invalid source record")
    timings["spark_row_validation"] = monotonic() - began
    began = monotonic()
    counts = join_counts(movies, ratings)
    timings["join_cardinalities"] = monotonic() - began
    observations = {}
    for name, query in queries.items():
        observations[name] = {}
        for api, result in (("dataframe", query), ("sql", spark.sql(QUERIES[name]))):
            began = monotonic()
            rows = [list(row) for row in result.limit(BOUNDS[name] + 1).collect()]
            observations[name][api + "_seconds"] = monotonic() - began
            reconcile(f"{name} {api}", rows, expected[name])
        observations[name].update(rows=len(rows), preview=rows[:3])
        if name == "genre_movies":
            counts["genre_relationships"] = sum(row[1] for row in rows)
        if name == "genre_ratings":
            counts["genre_rating_rows"] = sum(row[1] for row in rows)
    if counts != expected_counts:
        raise ValueError(f"MovieLens join cardinalities differ: {counts} != {expected_counts}")
    began = monotonic()
    fixtures = synthetic(spark)
    timings["synthetic_actions"] = monotonic() - began
    timings["total"] = monotonic() - started
    return {"counts": counts, "queries": observations, "seconds": timings, "synthetic": fixtures}
