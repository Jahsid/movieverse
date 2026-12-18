let
    Users = read_projection("dim_users", {{"user_id", Int64.Type}})
in
    Users
