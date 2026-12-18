(name as text, columns as list) as table =>
let
    Settings = parameters,
    RequiresEpoch = List.Contains({"fct_ratings", "dim_date", "overlap_checks"}, name),
    Statement = Record.Field(sql_projections, name),
    Source = if RequiresEpoch and Settings[EpochConfirmed] <> true then
        error "Verify Unix-second provenance and bounds for this snapshot before time conversion."
    else
        PostgreSQL.Database(Settings[Endpoint], Settings[DatabaseName], [
            Query = Statement,
            ConnectionTimeout = Settings[ConnectLimit],
            CommandTimeout = Settings[CommandLimit]
        ]),
    Selected = Table.SelectColumns(Source, List.Transform(columns, each _{0}), MissingField.Error),
    Typed = Table.TransformColumnTypes(Selected, columns, "en-US")
in
    Typed
