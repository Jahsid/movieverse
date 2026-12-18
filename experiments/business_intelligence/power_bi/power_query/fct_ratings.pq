let
    Ratings = read_projection("fct_ratings", {
        {"user_id", Int64.Type}, {"movie_id", Int64.Type},
        {"rating", type number}, {"timestamp", Int64.Type},
        {"rating_timestamp_utc", type datetime}, {"date_key", Int64.Type}
    })
in
    Ratings
