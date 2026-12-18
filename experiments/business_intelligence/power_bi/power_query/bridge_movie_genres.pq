let
    Memberships = read_projection("bridge_movie_genres", {
        {"movie_id", Int64.Type}, {"genre_name", type text}
    })
in
    Memberships
