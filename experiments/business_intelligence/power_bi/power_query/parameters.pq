// Create the eight required Desktop parameters described in power_bi_setup.md.
let
    Server = Text.Trim(pServer),
    Database = Text.Trim(pDatabase),
    Digits = {"0".."9"},
    Octets = Text.Split(Server, "."),
    ValidOctet = (part as text) as logical =>
        Text.Length(part) > 0 and Text.Length(part) <= 3 and
        Text.Select(part, Digits) = part and
        (part = "0" or not Text.StartsWith(part, "0")) and
        Number.FromText(part, "en-US") <= 255,
    Whole = (n as number, maximum as number) as logical =>
        n >= 1 and n <= maximum and Number.RoundDown(n) = n,
    Valid = pAccessApproved = true and pSourceSchema = "public" and
        List.Count(Octets) = 4 and List.AllTrue(List.Transform(Octets, ValidOctet)) and
        List.AnyTrue(List.Transform(Octets, each _ <> "0")) and Whole(pPort, 65535) and
        Text.Length(Database) > 0 and Text.Length(Database) <= 63 and
        Text.Select(Database, List.Combine({Digits, {"A".."Z"}, {"a".."z"}, {"_", "-"}})) = Database and
        Whole(pConnectionSeconds, 5) and Whole(pCommandSeconds, 30)
in
    if not Valid then error "Review BI approval, IPv4 endpoint, public schema and timeout parameters."
    else [
        Endpoint = Server & ":" & Number.ToText(pPort, "0", "en-US"),
        DatabaseName = Database,
        ConnectLimit = #duration(0, 0, 0, pConnectionSeconds),
        CommandLimit = #duration(0, 0, 0, pCommandSeconds),
        EpochConfirmed = pUnixSecondsConfirmed
    ]
