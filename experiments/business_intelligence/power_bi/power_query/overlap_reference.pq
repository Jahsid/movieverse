// Aggregate-only staging query. Disable load.
let
    Totals = read_projection("overlap_checks", {
        {"interactions", Int64.Type}, {"expected_expansion", Int64.Type},
        {"genre_observations", Int64.Type}, {"reconciled_interactions", Int64.Type}
    })
in
    Totals
