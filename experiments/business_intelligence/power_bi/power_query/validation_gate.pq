let
    Checks = Table.Buffer(validation_diagnostics),
    Failures = Table.SelectRows(Checks, each [blocking] and [value] <> 0)
in
    if Table.IsEmpty(Failures) then Checks
    else error Error.Record("BI quality checks failed",
        Text.Combine(Failures[check_name], ", "), "Inspect validation_diagnostics before refresh.")
