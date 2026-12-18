let
    Genres = read_projection("dim_genres", {
        {"genre_name", type text}, {"is_unclassified", type logical}
    })
in
    Genres
