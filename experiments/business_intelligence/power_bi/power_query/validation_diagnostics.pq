let
    // Buffers live only in this evaluation. Never expand the fact by genre.
    Movies = Table.Buffer(dim_movies),
    Users = Table.Buffer(dim_users),
    Dates = Table.Buffer(dim_date),
    Genres = Table.Buffer(dim_genres),
    Bridge = Table.Buffer(bridge_movie_genres),
    Facts = Table.Buffer(fct_ratings),
    Rows = Table.RowCount,
    Excess = (t as table, keys as list) as number =>
        Rows(t) - Rows(Table.Distinct(Table.SelectColumns(t, keys))),
    Missing = (a as table, b as table, key as text) as number =>
        Rows(Table.NestedJoin(a, {key}, b, {key}, "matches", JoinKind.LeftAnti)),
    Counts = (t as table, field as text) as table =>
        Table.Group(t, {"movie_id"}, {{field, each Table.RowCount(_), Int64.Type}}),
    PerMovie = Table.Join(Counts(Facts, "votes"), "movie_id",
                          Counts(Bridge, "tags"), "movie_id", JoinKind.Inner),
    Expansion = List.Sum({0} & Table.AddColumn(PerMovie, "observations",
        each [votes] * [tags], Int64.Type)[observations]),
    Reference = Table.SingleRow(overlap_reference),
    InvalidScores = Rows(Table.SelectRows(Facts, each
        [rating] = null or Number.IsNaN([rating]) or [rating] < 0.5 or [rating] > 5)),
    BadSteps = Rows(Table.SelectRows(Facts, each
        [rating] <> null and [rating] >= 0.5 and [rating] <= 5 and Number.Mod([rating] * 2, 1) <> 0)),
    Undated = Rows(Table.SelectRows(Facts, each [timestamp] = null)),
    Dated = Table.SelectRows(Facts, each [timestamp] <> null),
    CalendarGap = if Rows(Dates) = 0 then 0 else
        Number.Abs(Duration.Days(List.Max(Dates[calendar_date]) - List.Min(Dates[calendar_date])) + 1
            - List.Count(List.Distinct(Dates[calendar_date]))),
    Errors = List.Sum(List.Transform({Movies, Users, Dates, Genres, Bridge, Facts},
        each Rows(Table.SelectRowsWithErrors(_)))),
    Results = #table(type table [check_name = text, value = number, blocking = logical], {
        {"dim_movies", Rows(Movies), false},
        {"dim_users", Rows(Users), false},
        {"dim_date", Rows(Dates), false},
        {"dim_genres", Rows(Genres), false},
        {"bridge_movie_genres", Rows(Bridge), false},
        {"fct_ratings", Rows(Facts), false},
        {"conversion_errors", Errors, true},
        {"null_movie_keys", List.Count(Movies[movie_id]) - List.NonNullCount(Movies[movie_id]), true},
        {"null_user_keys", List.Count(Users[user_id]) - List.NonNullCount(Users[user_id]), true},
        {"null_date_keys", List.Count(Dates[date_key]) - List.NonNullCount(Dates[date_key]), true},
        {"null_genre_keys", List.Count(Genres[genre_name]) - List.NonNullCount(Genres[genre_name]), true},
        {"duplicate_movie_keys", Excess(Movies, {"movie_id"}), true},
        {"duplicate_user_keys", Excess(Users, {"user_id"}), true},
        {"duplicate_date_keys", Excess(Dates, {"date_key"}), true},
        {"duplicate_dates", Excess(Dates, {"calendar_date"}), true},
        {"duplicate_genre_keys", Excess(Genres, {"genre_name"}), true},
        {"duplicate_rating_pairs", Excess(Facts, {"user_id", "movie_id"}), true},
        {"duplicate_memberships", Excess(Bridge, {"movie_id", "genre_name"}), true},
        {"missing_movie_references", Missing(Facts, Movies, "movie_id"), true},
        {"missing_user_references", Missing(Facts, Users, "user_id"), true},
        {"missing_date_references", Missing(Dated, Dates, "date_key"), true},
        {"missing_bridge_movies", Missing(Bridge, Movies, "movie_id"), true},
        {"missing_bridge_genres", Missing(Bridge, Genres, "genre_name"), true},
        {"uncovered_movies", Missing(Movies, Bridge, "movie_id"), true},
        {"invalid_rating_values", InvalidScores, true},
        {"invalid_half_steps", BadSteps, true},
        {"missing_timestamps", Undated, true},
        {"timestamp_null_mismatch", Rows(Table.SelectRows(Facts, each
            (([timestamp] = null) <> ([date_key] = null)) or
            (([timestamp] = null) <> ([rating_timestamp_utc] = null)))), true},
        {"calendar_gap", CalendarGap, true},
        {"missing_release_years", Rows(Table.SelectRows(Movies, each [release_year] = null)), false},
        {"unrated_movies", Missing(Movies, Facts, "movie_id"), false},
        {"genre_expansion", Expansion, false},
        {"source_count_delta", Number.Abs(Rows(Facts) - Reference[interactions]), true},
        {"monthly_delta", Number.Abs(Rows(Facts) - Reference[reconciled_interactions]), true},
        {"genre_expansion_delta", Number.Abs(Expansion - Reference[genre_observations]), true},
        {"membership_delta", Number.Abs(Expansion - Reference[expected_expansion]), true}
    })
in
    Results
