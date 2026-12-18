# BI-1 Windows connection runbook

**Live verification blocked.** No server or credentials have been approved. Windows loopback is local to Windows. Never forward PostgreSQL publicly. These steps require the Windows operator and separate approval for the database and Desktop sessions.

Start with [BI-1F Windows offline preflight](#bi-1f-windows-offline-preflight) before any live work.

## Before connecting

1. Confirm included allowance, the machine, exact canonical IP, port, database, dedicated read-only login, public schema, frozen snapshot label and approved scan scope. Confirm 5 s connection, 30 s statement, 180 s worker, 128 MiB added scratch and 2 GiB sampled RSS investigation boundary. Record approval privately. No passwords in chat, configuration JSON, shell history or reports.
2. On Windows inspect existing services with `Get-Service -Name '*postgres*'` and existing listeners with `Get-NetTCPConnection -State Listen -LocalPort $Port` after setting $Port to the approved number. Confirm the owning process with `Get-Process -Id <OwningProcess>`. These checks establish neither identity nor authorization. If absent, stop. Do not start services.
3. Have the database owner attest effective read-only access including inherited/public grants, callable security-definer routines and ownership. Require restricted access to the approved snapshot with no role elevation. Confirm TLS certificate chain and IP subject alternative name. For libpq use an already trusted root certificate in the local PostgreSQL trust store. For Desktop verify Windows trusts the issuing CA. No disabling certificate checks. See [PostgreSQL SSL verification](https://www.postgresql.org/docs/current/libpq-ssl.html).
4. Use the interpreter selected in the BI-1F offline preflight below. Stop for review if no compatible environment exists. Never copy a Linux virtual environment to Windows.

```powershell
$BI = '.\experiments\business_intelligence\power_bi'
Get-Item $Python
Get-ChildItem Env: | Where-Object Name -Like 'PG*' | Select-Object Name
New-Item -ItemType Directory -Path "$BI\private","$BI\validation-output" -Force
```

Use an isolated shell without PG-prefixed variables. Restrict the two folders to the operator. Store the separately reviewed allowlist as private/approved.json under the BI directory. Maintain private/target.json independently with the requested connection settings. Both must have precisely these five fields. Example only, deliberately non-operational.

```json
{"host":"192.0.2.1","port":5432,"database":"example_snapshot","role":"example_reader","schema":"public"}
```

Use UTF-8 and an integer port. Protect the approval file against unauthorized edits. Matching files cannot prove human authorization. Never derive the allowlist from a supplied connection string.

## Approved CLI verification only

Run the public script with the explicit `--verify` argument. Its internal child enforces a single repeatable snapshot. Monitor process-tree memory and scratch from a separate Windows session. Stop at agreed limits. Use a fresh private shell and a unique output path.

```powershell
$ErrorActionPreference = 'Stop'
$Report = Join-Path "$BI\validation-output" ("bi1-" + [guid]::NewGuid() + ".json")
$Credential = Get-Credential -UserName (Get-Content "$BI\private\approved.json" -Raw | ConvertFrom-Json).role -Message 'Approved BI reader'
try {
    $env:MOVIEVERSE_BI_PASSWORD = $Credential.GetNetworkCredential().Password
    $Result = & $Python -B "$BI\scripts\source_contracts.py" --verify
    $Code = $LASTEXITCODE
} finally {
    Remove-Item Env:MOVIEVERSE_BI_PASSWORD -ErrorAction SilentlyContinue
    Remove-Variable Credential -ErrorAction SilentlyContinue
}
$Result | ConvertFrom-Json | Select-Object status,error,issues
$Result | Out-File -FilePath $Report -Encoding utf8 -NoClobber
if ($Code -ne 0) { throw 'BI verification failed. Stop before Desktop.' }
```

The password exists briefly in process memory and the child environment. Run only on a trusted machine. Review the sanitized JSON locally with the approved snapshot label and UTC execution record. Independently compare counts with owner-provided totals for the same frozen snapshot. Missing timestamp units or mismatched population block temporal acceptance.

## Native Power BI Desktop verification

1. Record Help → About version. Confirm the existing connector is available. Use a new local report. Under File → Options and settings → Data source settings review existing permissions for the exact target. Stop on conflicting cached credentials. Do not clear unrelated entries.
2. Confirm server-side read-only defaults and 30 s statement timeout for Desktop sessions with the owner. Python settings do not carry over. If the initial connection cannot satisfy approved limits, stop for review. Disable background data previews in Options → Data Load before selecting tables.
3. Home → Get data → More → Database → PostgreSQL database → Connect. Enter the approved IP and port as `IP:port` and exact database. Choose **Import**. Use Database authentication and the approved reader in the native credential dialog. Keep encryption enabled, reject plaintext fallback and choose Private privacy level. Never put credentials in M.
4. For a first identity-only check use Advanced options → SQL statement with the identity SELECT from [01_source_contracts.sql](../sql/01_source_contracts.sql) alone. Review the native query prompt. Choose Transform Data and privately compare database, both users, address, port, version, schema, search path, read-only state and timeout. Desktop can have a different reviewed search path and isolation. Require read-only on and the approved timeout. Disable load for this query. Stop on drift.
5. Reopen the same connector without SQL to inspect Navigator. Expand public and confirm movies, users and ratings. Avoid previews of personal columns. Use Transform Data. If only column grants exist, skip broad table previews and use the limited native projections below through blank queries.
6. Power Query Editor → Home → Manage Parameters → New Parameter. Create required Text parameters ServerIP, ServerPort and DatabaseName using approved values. In a blank query open Advanced Editor and use the following connection pattern. Repeat with each fixed projection. Keep identity checks private. Review native SQL before approving execution.

```powerquery
let
    Source = PostgreSQL.Database(ServerIP & ":" & ServerPort, DatabaseName,
        [ConnectionTimeout=#duration(0,0,0,5), CommandTimeout=#duration(0,0,0,30),
         Query="SELECT movie_id, title, genres, release_year FROM public.movies"])
in
    Source
```

Use `SELECT user_id FROM public.users` and `SELECT user_id, movie_id, rating, "timestamp" FROM public.ratings` for the other two queries. Double the embedded double quotes around timestamp in M. Remove any unneeded broad navigation queries before applying. Never import usernames, job filenames or credentials.

7. After explicit import approval choose Close & Apply. Check each table's Storage mode in Model view, compare row counts with the same frozen snapshot and record refresh time separately. Keep the report local outside Git. Do not publish. Repeat identity approval on parameter changes. No folding or refresh behavior has been verified.

See [Microsoft's native PostgreSQL workflow](https://learn.microsoft.com/en-us/power-query/connectors/postgresql), [connection options](https://learn.microsoft.com/en-us/powerquery-m/postgresql-database) and [Power Query parameters](https://learn.microsoft.com/en-us/power-query/power-query-query-parameters).

## Troubleshooting

- Configuration or target rejection — verify exact field names, integer port, canonical IP, separate approval and absence of client overrides.
- Timeout or connection failure — check service, listener, machine, certificate chain, IP match and credentials locally. Never paste connection errors with sensitive details. Do not extend limits automatically.
- Privilege rejection — have the owner review public schema CREATE, inherited roles, table/column grants and ownership. Stop without modifying permissions.
- Schema or quality failure — inspect relation reason codes and counters. Check the selected snapshot with the owner. Do not run migrations or ingestion.
- Missing connector, incompatible certificate, unavailable Desktop or unsupported timeout — retain BLOCKED and record version and sanitized failure category.

## BI-1F Windows offline preflight

Start here in Windows PowerShell from the repository root. These commands inspect local files and OS metadata only. Do not start services or enter credentials.

**1. Establish the local checkout and discover Python.** Compare branch, HEAD and recorded upstream to the Linux baseline in [source contracts](source_contracts.md). Untracked BI files do not transfer with a Git checkout. If absent, arrange a reviewed source transfer before integration.

```powershell
git --no-optional-locks status -sb -uall
git rev-parse HEAD '@{u}'
git diff --cached --name-only
Test-Path '.\experiments\business_intelligence\power_bi\scripts\source_contracts.py'
Get-Command python,py -All -ErrorAction SilentlyContinue | Select-Object Name, Source
if (Get-Command py -ErrorAction SilentlyContinue) { py -0p }
Get-ChildItem -Path '.\.venv*\Scripts\python.exe','.\.venv*\*\Scripts\python.exe' -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty FullName
```

Choose an existing trusted Windows interpreter, preferably a compatible core Python 3.12 environment. Avoid Store aliases and the offline ML environment. If none exists, stop for review.

```powershell
$Python = (Get-Item -LiteralPath (Read-Host 'Existing Windows python.exe path')).FullName
& $Python -B -c "import sys, psycopg, psycopg.rows; print(sys.version, psycopg.__version__, psycopg.pq.version())"
Get-ChildItem Env: | Where-Object Name -Like 'PG*' | Select-Object Name
```

**2. Inspect PostgreSQL service, executable version and listeners.** Match the listener PID to the actual PostgreSQL binary. A client version cannot identify the running server. If stopped, use File Explorer → postgres.exe → Properties → Details for an installed version only. If access is denied record unknown.

```powershell
Get-Service -Name '*postgres*' -ErrorAction SilentlyContinue
$Servers = Get-Process -Name postgres -ErrorAction SilentlyContinue
$Servers | Select-Object -ExpandProperty Path -Unique | Where-Object { $_ } |
    ForEach-Object { (Get-Item -LiteralPath $_).VersionInfo | Select-Object FileName,ProductVersion }
if ($Servers) {
    Get-NetTCPConnection -State Listen | Where-Object { $_.OwningProcess -in $Servers.Id } |
        Select-Object LocalAddress,LocalPort,OwningProcess
}
```

Prefer an approved local loopback endpoint. A wildcard listener does not grant permission to connect. Confirm the running version later with BI-1 identity SQL.

**3. Establish authorization offline.** Consult the owner's existing local inventory or prior signed-off provisioning record. Record machine, endpoint, port, disposable database, frozen snapshot label, public schema, reader login, restricted grants and approval scope privately. A service, saved client profile or old integration-test database cannot establish a current reader or disposable snapshot. If records are missing mark database and role unknown. Do not enumerate catalogs, create a role or reuse the application account.

**4. Inspect TLS evidence.** Ask the owner whether TLS is enabled and which existing public certificate belongs to this instance. If available, inspect only a public DER .cer file. Never supply a private key. The commands cannot prove which certificate is presented.

```powershell
Test-Path -LiteralPath "$env:APPDATA\postgresql\root.crt"
$Leaf = Get-Item -LiteralPath (Read-Host 'Path to existing public leaf .cer')
$Cert = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new($Leaf.FullName)
$Cert | Select-Object Subject, Issuer, NotBefore, NotAfter
$Cert.Extensions | Where-Object { $_.Oid.Value -eq '2.5.29.17' } | ForEach-Object { $_.Format($true) }
```

The CLI pins host and hostaddr to the same canonical IP. For IPv4 loopback require approved 127.0.0.1 and a matching IP SAN. A DNS-only localhost certificate cannot establish that IP identity. Keep verify-full. Prefer an approved existing matching certificate and trusted chain for both libpq and Desktop. If only DNS identities are available, a separately reviewed change could pin hostaddr to the IP while validating an independently allowlisted DNS host name. Never substitute plaintext. No TLS or trust-store edits are authorized. See [libpq certificate matching and Windows paths](https://www.postgresql.org/docs/current/libpq-ssl.html).

**5. Identify Power BI Desktop.** Check Store and conventional installs. If already open, confirm the displayed version in Help → About. Absence from these paths is inconclusive. Check Windows Installed apps for other locations.

```powershell
Get-AppxPackage -Name '*PowerBIDesktop*' | Select-Object Name,Version
Get-Item "$env:ProgramFiles\Microsoft Power BI Desktop\bin\PBIDesktop.exe" -ErrorAction SilentlyContinue |
    ForEach-Object { $_.VersionInfo | Select-Object ProductName,ProductVersion }
```

Stop here. Keep local paths and identifiers private. Continue with the approval checklist above only after explicit authorization. No new infrastructure is needed for this inspection.
