let
    Calendar = read_projection("dim_date", {
        {"date_key", Int64.Type}, {"calendar_date", type date},
        {"calendar_year", Int64.Type}, {"calendar_quarter", Int64.Type},
        {"month_number", Int64.Type}, {"month_name", type text},
        {"year_month", type text}, {"year_month_sort", Int64.Type},
        {"day_of_month", Int64.Type}, {"day_name", type text},
        {"day_of_week", Int64.Type}, {"iso_week_number", Int64.Type},
        {"is_weekend", type logical}
    })
in
    Calendar
