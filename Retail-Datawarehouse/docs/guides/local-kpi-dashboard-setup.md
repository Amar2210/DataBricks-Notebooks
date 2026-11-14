# Local KPI dashboard

Small Flask + plain HTML/CSS/JavaScript demo. Opening the page automatically requests
full purchase-date history and returns Revenue, Orders, AOV and Unique Customers
together. Edit both dates, then choose **Apply** for a custom inclusive period;
editing alone sends no request. **Refresh full history** submits a new request,
discards the custom selection and restores the warehouse's earliest/latest dates
without reloading the page. After an error or empty history, **Retry full history**
does the same fresh query. Controls are disabled while loading; no history disables
Apply but still allows refresh. There is no sample-data fallback.

## Windows setup

From `Retail-Datawarehouse` in PowerShell, with Python 3.13 installed:

```powershell
py -3.13 -m venv .venv
$env:PIP_CONFIG_FILE = 'NUL'
.\.venv\Scripts\python.exe -I -m pip --isolated --disable-pip-version-check --no-input install --index-url https://pypi.org/simple -r requirements.txt
```

The existing `.venv` is already set up; skip installation when simply launching
this completed local build. `requirements-dev.txt` is optional for existing
checks, not required to run the app. All dependencies stay in this feature's
`.venv`, not a shared/global environment. Ignore rules are included
for environments, private config, Python caches and disposable test artifacts.
The tested versions are pinned in the two requirement files: CPython **3.13.5**,
Flask **3.1.2**, SQL connector **4.9.0**, pytest **8.4.2**, Playwright **1.56.0**.
The browser checks use an **already installed Edge or Chrome**, with a new
throwaway profile. Do not run `playwright install`; no browser download is needed.
They skip explicitly if neither browser is installed. Edge **156.0.4314.58** was
used during implementation. The `-E -s` flags avoid ambient Python path/user-site
packages; they do not suppress the backend's explicitly supported process settings.

## Run locally

For a fresh clone, copy `.env.example` to `.env` in `Retail-Datawarehouse`
(skip this if you already have `.env`). Edit that file beside `requirements.txt`,
fill in these three values locally, then save it and restart the backend:

```dotenv
DATABRICKS_SERVER_HOSTNAME=
DATABRICKS_HTTP_PATH=
DATABRICKS_TOKEN=
```

The file is ignored by Git and is read only by the backend. Its values override
old terminal settings. Only this feature's `.env` is loaded; there is no upward
search. Do not put a token in frontend files or chat. If settings are blank,
the page opens but KPI requests report incomplete configuration.

```powershell
.\.venv\Scripts\python.exe -E -s -m webapp
```

Open **http://127.0.0.1:5000** (not `localhost`). Debug and reloader are off.
Stop with Ctrl+C. This is a local demo server, not a deployment recipe. Keep one
process; multiple processes would each have their own capacity slot.

For manual live access, keep real values in the ignored local `.env` or supply
them through the backend process environment. Restart after edits. Never commit
credentials or place them in frontend files, URLs, chat or shell history. There
is no CLI-auth or credential-store fallback. Placeholder values below illustrate
the required shape, not working connection settings:

| Backend process setting | Placeholder / purpose |
| --- | --- |
| `DATABRICKS_SERVER_HOSTNAME` | `workspace.example.invalid` — hostname only, no scheme or port |
| `DATABRICKS_HTTP_PATH` | `/sql/1.0/warehouses/WAREHOUSE_ID` |
| `DATABRICKS_TOKEN` | Privately supplied PAT; never put a real token in commands saved to history |
| `KPI_ORIGIN` (optional) | `http://127.0.0.1:5000` — explicit HTTP loopback origin **and port** |
| `KPI_DEADLINE_SECONDS` (optional) | `120` — finite positive overall application response budget |

Changing the origin changes both the serving address and exact allowed Host/Origin.
Aliases are not added automatically. No CORS or application authentication is
provided. Responses and ordinary logs never expose provider messages, SQL,
credentials or connection identifiers. Provider/access log namespaces are suppressed
for that reason; there is no detailed diagnostic logging mode in this demo.

## HTTP and metric behaviour

See the [API reference](../api/kpi-api-spec.md) for the frozen response/error schema.
A manual HTTP client must use the configured Host and exact Origin:

```http
POST /api/kpis HTTP/1.1
Host: 127.0.0.1:5000
Origin: http://127.0.0.1:5000
Content-Type: application/json

{}
```

A custom body is `{"start_date":"2020-04-01","end_date":"2020-04-30"}`.
Both dates are required together, inclusive, and passed as native Python `date`
parameters. Custom ranges are not clamped to history. The maximum end date is
`9999-12-30`; unknown/duplicate fields, query parameters, unsafe origins and bodies
over 1,024 UTF-8 bytes are rejected before connector admission.

Full history runs one fixed calendar-date MIN/MAX query, then reads the existing
`sql/sales_revenue/aov.sql` and `sql/customer_analytics/unique_customers.sql`
verbatim. Custom ranges skip bounds. Only a valid one-row, paired-NULL bounds result
means empty history; it runs neither KPI query. Empty populations have zero revenue
and counts, and NULL AOV displayed as N/A. Partial/invalid results are failures.
There is no cross-query snapshot guarantee; comparison runs assume stable Gold.

Counts support exact integers/whole Decimals through `9007199254740991`; floats,
booleans, fractions and larger counts are rejected. Money accepts finite Decimal,
integer or float results, uses decimal HALF_UP cents, and emits fixed strings.
Decimal inputs never pass through float. For provider floats, converting their
shortest decimal representation cannot restore upstream precision. Live return
types still need verification. No currency unit is guessed and the browser does
not recompute AOV.

## Deadline and connector limits

This is a standard Flask loopback demo, not a production HTTP service or a
network-latency guarantee. The response budget controls warehouse execution
and local waiting.

One execution owner has **one slot, no queue**. The default 120-second budget
starts at HTTP handler entry and covers connector creation, execute/fetch calls,
normalization and cleanup. A bounded background owner lets the HTTP wait
end even while DBAPI blocks. Expiry discards late results, stops subsequent queries
and returns 504. The slot stays occupied until underlying work and cleanup finish;
new valid requests return 503 busy immediately. No SQL is automatically retried by
the application or browser. Manual retry can encounter busy.

A blocked connector can remain busy until it returns or the local process is
restarted. Neither timeout, browser abort nor restart proves remote cancellation.
Every returned connection/cursor receives cleanup attempts when control returns;
if connect itself raises without returning an object, its internal partial resources
remain the connector's responsibility. Cleanup methods can themselves fail/block;
there is no promise of immediate resource reclamation.

The installed **4.9.0 public package source** was inspected, not live-probed:

- `parameters/native.py`: Python `date` inference creates `DateParameter`, with
  `DATE` type and ISO string serialization for native Thrift parameters. This
  does not verify warehouse boundary-date/timezone behaviour.
- `client.py`: `use_inline_params=False` preserves native binding;
  telemetry and cloud fetch are explicitly disabled for this scalar application.
- `backend/thrift_backend.py`: v3 retries default on; the actual policy table
  allows 30 attempts/900 seconds by default. This application instead uses
  `_enable_v3_retries=False`, `_retry_stop_after_attempts_count=1`.
- `auth/thrift_http_client.py`: with v3 disabled, `retry_policy=0` disables
  urllib3 retries; the legacy backend loop is limited to one attempt. These are
  **version-specific internal controls**, not stable public timeout APIs. Review
  them if upgrading the pinned connector.
- `_socket_timeout` is a transport/socket limit on this backend, not an overall
  refresh deadline; the application does not use it as such. Connector status
  polling and blocking cleanup can outlast the outward budget.
- `client.py` can internally attempt kernel recovery when a warehouse rejects
  Thrift during session opening. The kernel extra is not installed here; no
  alternate auth route or dependency is automatically installed by the app.
  This build does not claim exactly-once remote execution or verified cancellation.

## Check coverage and live acceptance

The synthetic tests cover API input/security, fixed queries/native parameter
values, schema/numeric fidelity, empty and failure states, cleanup, atomic results,
short blocking-fake deadline/busy/late-completion behaviour, and browser load/Apply/
full-history refresh without page reload, retry and safe rendering. Tests inject only synthetic configuration and block real connector
and Python network paths; browser page traffic is restricted to the test server.
This is test discipline, not OS-level network isolation. Browser profiles live in
external test-owned temporary directories; screenshots are in ignored
`.test-artifacts/`. No reports, credentials or raw live results belong in the repo.

Fixture/source checks **do not execute Databricks SQL** or prove Gold accuracy.
Authentication, Gold permissions, native date/server calendar semantics, real scalar
types, live cleanup/retry behaviour, and metric comparisons remain a separately
authorized acceptance step. Do not run live checks merely to complete local tests.
