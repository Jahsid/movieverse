let
    Movies = read_projection("dim_movies", {
        {"movie_id", Int64.Type}, {"title", type text},
        {"genres", type text}, {"release_year", Int64.Type}
    })
in
    Movies
