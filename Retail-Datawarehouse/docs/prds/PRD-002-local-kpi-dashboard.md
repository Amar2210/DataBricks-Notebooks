# PRD-002 — Local retail KPI dashboard

Status: **Local implementation complete — live warehouse acceptance pending**

Revision: **r4**

Project: `Retail-Datawarehouse/` in `Amar2210/DataBricks-Notebooks`

## 1. Purpose and scope split

Build a small, local dashboard that proves the existing Databricks SQL
warehouse can supply four retail KPIs through a Python backend. The actor is
one presenter using their own Windows laptop and existing Free Edition
workspace. This is a demonstration, not a production or multi-user service.

This is the **first independently deliverable feature**. It separates the KPI
portion of the earlier, unapproved
[combined PRD](PRD-001-local-kpi-genie-demo.md). That combined draft is background,
not the active implementation contract for this phase.

The second feature will have its own PRD for the existing **Genie Agent**:
identifier/API discovery, authentication, independent questions, response
retrieval, and chat UI. It is deferred. No Genie access, ID, chat tab,
placeholder endpoint, or successful Genie probe is required to complete the
KPI-only feature. Preserve previously agreed Genie requirements for that later
PRD rather than implementing them here.

## 2. Confirmed decisions and source facts

### User decisions

- Use plain HTML, CSS, and vanilla JavaScript with **Python + Flask**.
- Run locally against the existing SQL warehouse and Gold tables. Do not
  rebuild the warehouse or run ingestion as part of page load.
- Show Revenue, Orders, AOV, and Unique Customers.
- Start with full available purchase-date history. One shared start/end
  selector plus **Apply** controls all four cards; both dates are inclusive.
- Opening the page automatically submits new warehouse SQL. **Refresh full
  history** does the same without a browser reload: discard a custom selection,
  rediscover full-history bounds and populate both inputs with those dates.
  Editing a date alone does not submit a request.
- Keep this a simple local demo using standard Flask request handling,
  existing warehouse execution guards and focused normal-path smoke checks.
- Use the **Databricks SQL Connector for Python**, distributed as
  `databricks-sql-connector` and imported with `from databricks import sql`,
  rather than the earlier proposed SQL Statement Execution REST transport.
- Build the application and run local, isolated tests first; test with the
  actual warehouse connection later. Do not make Genie a pre-build dependency.
- Produce a separate reference API specification with request and response
  examples for this feature.

### Evidence and limits

The user supplied warehouse connection identifiers and a warehouse-UI
screenshot showing Python connector instructions and a PAT-generation option.
These support the proposed connection setup but do **not** establish that a
usable token exists, that a connection succeeded, or that Gold can be queried.
Do not put the supplied real identifiers, screenshots, personal workspace
paths, or credentials into repository examples.

The [official connector documentation](https://docs.databricks.com/aws/en/dev-tools/python-sql-connector)
confirms the package/import, environment-based connection examples, connection
and cursor cleanup, and native parameterized execution in version **3.0.0 or
newer**. It describes multiple authentication options. Its general platform
support is not proof of this Free Edition account's effective permissions or
availability.

## 3. User-visible behaviour

### A. Open the dashboard

1. Serve one KPI page from the local Flask application; no frontend framework
   or application login is needed.
2. Show a loading state and request the full-history KPI result automatically.
3. The backend discovers MIN/MAX purchase dates in
   `retail_demo.gold.fact_orders` and uses those dates for both KPI queries.
4. On success, show the effective range and all four cards together. Initialize
   the date inputs to that full-history range.
5. **Refresh full history** sends `{}`, queries again, resets the custom period
   and fills both inputs with the returned full-history dates, without reloading
   the page. Browser reload also starts at full history. Neither action reruns
   notebooks, bypasses provider caches or promises newer source data.

### B. Apply a different period

The presenter edits both dates and presses Apply. Reject missing, malformed,
impossible, or reversed dates without submitting SQL. Calendar dates must not
shift through JavaScript UTC/local-time conversion.

Use the same validated dates for every metric. During loading, do not present
old values as results for the new period. Display one complete four-card
update, not a mixture from two requests or a successful partial query.
The latest submitted request owns the effective range, cards, loading, empty,
and error states. Ignore stale success, failure, and empty-history responses,
not just obsolete numeric results. Clear old cards during a new request/error
or clearly label them as the previous result; never relabel them with the new
period.

Do not arbitrarily clamp a valid custom period to historical bounds. A valid
period with no orders is an ordinary empty population, not invalid input.

### C. Empty and unsuccessful results

- **Empty history:** one successful aggregate bounds row with both dates NULL
  shows an explicit no-history state, no invented range or KPI values, and
  disabled Apply. Stop before either KPI query. Missing rows/columns, malformed
  dates, one NULL bound, or reversed bounds are failures, not empty history.
  A visible retry can request full history again.
- **Empty selected population:** once a range is established, no orders means
  Revenue `0.00`, Orders `0`, Unique Customers `0`, and AOV **N/A** (SQL NULL).
- **Failure:** missing configuration, authentication/permission failure,
  unavailable warehouse, quotas, query failure, unexpected result shape, and
  deadline expiry are not successful empty results. Show a useful sanitized
  error and an explicit retry path; never silently substitute sample data.
- Do not automatically resubmit warehouse queries after an uncertain outcome.
  Manual retry initiates new work and is not proof prior work was canceled.

## 4. Metric integrity

| Card | Locked definition | Existing source under `sql/` |
| --- | --- | --- |
| Revenue | Sum of payment value for orders purchased in the range | `sales_revenue/revenue.sql` |
| Orders | Distinct order IDs in the same purchase-date range | `sales_revenue/order_count.sql` |
| AOV | Revenue / distinct orders over that same population | `sales_revenue/aov.sql` |
| Unique Customers | Distinct `customer_unique_id`, not order-associated `customer_id` | `customer_analytics/unique_customers.sql` |

Reuse [aov.sql](../../sql/sales_revenue/aov.sql) for Revenue, Orders, and AOV,
and [unique_customers.sql](../../sql/customer_analytics/unique_customers.sql)
for the fourth card. Four cards do not require four queries. Full-history
loading needs one bounds query plus these two KPI queries; a custom range
needs the two KPI queries without rediscovering bounds.

Preserve the existing all-order-status population and fan-out-safe payment
join; do not join items to payments to calculate revenue. Preserve the SQL
predicates `>= CAST(:start_date AS TIMESTAMP)` and
`< DATE_ADD(CAST(:end_date AS TIMESTAMP), 1)`.

Pass validated dates through native bound parameters, not interpolation,
string substitution, or client-supplied SQL. Offline tests prove that fixed SQL
and values are passed separately, not driver/server compatibility. Verify the
pinned connector's date mapping, retry and blocking behaviour during
implementation and later authorized integration. Derive bounds using the
warehouse's same calendar-date interpretation as the existing predicates,
without laptop/browser timezone conversion. Propose a four-digit calendar-date
domain starting at `0001-01-01`, with `end_date` no later than `9999-12-30` so
its inclusive-end next day remains representable. Reject unsupported inputs
clearly rather than clamping them to history; verify native date mapping and
boundary behaviour with the pinned connector and later authorized warehouse
tests.

Close cursors and connections on success and failure when the owning execution
regains control; an outward timeout cannot promise immediate cleanup of a
blocked DBAPI call. Do not share a mutable connection/cursor across concurrent
requests.

Display counts as exact integers. Propose JSON integer values from `0` through
`9007199254740991` for browser-safe precision; reject unsupported counts rather
than rounding them or silently changing field types. Propose backend cent rounding
for both monetary metrics: decimal quantization to `0.01` with `ROUND_HALF_UP`,
serialized as fixed two-decimal strings. Use that same rule for live
comparisons; reject non-finite or malformed numeric results instead of
inventing a number. Do not perform currency conversion or invent a currency
unit. Preserve NULL AOV; do not turn it into zero or the total revenue. Do not
recompute AOV in browser floating-point arithmetic. Decimal-preserving
serialization cannot repair an upstream floating-point calculation; inspect
actual result types at live test.

Assume Gold is stable during a bounded comparison run. No cross-query snapshot
or simultaneous-ingestion consistency guarantee is introduced.

## 5. API, configuration, and execution defaults

The engineering defaults below were approved and implemented locally. Earlier
proposal wording describes their origin, not an outstanding approval gate.
Live application access to the warehouse remains unverified.

### HTTP boundary

The completed draft [KPI API specification](../api/kpi-api-spec.md), version
**0.1/r3**, is the detailed reference for this local implementation.
Proposed minimal routes:

- `GET /`: serve the dashboard.
- `POST /api/kpis` with JSON `{}`: discover full history and retrieve KPIs.
- The same POST with `start_date` and `end_date` as `YYYY-MM-DD` strings: retrieve
  KPIs for that custom period. Require both or neither; reject explicit nulls,
  unknown fields, SQL, host/warehouse overrides, and invalid dates.

Propose a **1,024-byte** UTF-8 JSON body limit, rejection of duplicate JSON keys
and URL query parameters, and the structured HTTP/status contract in the
reference. These are draft defaults, not an already deployed API.

Prefer a simple synchronous JSON response for this small KPI-only feature;
browser fetch remains asynchronous and shows waiting. No Genie-style polling
API, persistent job store, or additional worker service is required.

The reference contract must define success, empty history, empty selected
population, validation, configuration/provider failure, busy, and timeout
outcomes. Return the effective date range and all four normalized metrics;
serialize money as decimal strings and NULL AOV as JSON null. Provider errors,
credentials, internal connection identifiers, and raw SQL must not appear in
public responses. No arbitrary-query endpoint is permitted.

### Initial authentication and local configuration proposal

Follow the user-supplied connector pattern for the first implementation:

- `DATABRICKS_SERVER_HOSTNAME`: hostname only, without `https://`.
- `DATABRICKS_HTTP_PATH`: warehouse HTTP path.
- `DATABRICKS_TOKEN`: user-provided PAT, supplied privately to the backend.

Use the ignored feature-local `.env` file or process environment. Copy the blank
`.env.example` for a new checkout; never commit the completed `.env` file.

This proposes **PAT authentication**, not automatic token creation or
confirmation that token issuance works. No CLI, service principal, account
admin changes, or SDK OAuth setup is a prerequisite for this first version.
If this path is unavailable or rejected at live test, stop and agree another
supported authentication path; do not silently broaden permissions or switch.

Keep real values out of source control, frontend assets, responses, URLs, and
normal logs/errors. Use only placeholders in examples. Never request a token
in chat. Tests supply synthetic configuration and must not read real env/auth
files or contact Databricks.

Use a project-local virtual environment and pin dependency versions actually
tested later. Choose a connector version supporting native binding; the lean
connector is sufficient for these scalar results, with no ORM or Arrow extra
required by this feature. Ignore local environments and private config before
creating them; do not install globally.

### Bounded execution and local exposure

Use a configurable **120-second KPI execution response budget**, including
bounds discovery when applicable, connection, execution, fetching and local
waiting. Its clock starts at handler entry; it is not a Databricks latency guarantee.

The budget applies to warehouse execution and local waiting. It is not a
production HTTP service-level agreement or a browser-network delivery guarantee.
Use standard Flask on loopback for this single-presenter demo.

Enforce the local response deadline with a bounded execution strategy covering
connection, execution, and fetching; a synchronous DBAPI call or clock checks
between calls are insufficient. Do not invent undocumented connector timeout
options. Discard late results. Propose **one active execution slot and no
waiting queue**. Return busy rather than accumulating jobs, and retain that
slot until the underlying execution and cleanup finish, even if its HTTP
request has already timed out. Do not release capacity on HTTP timeout alone.

A blocked operation can therefore leave later requests busy until it returns
or the local process is restarted. Recovery/restart, local timeout, browser
abort, and refresh do not prove remote execution stopped. Close resources when
control returns; do not claim cancellation succeeded or immediate cleanup.

Bind to loopback, leave Flask debug/reload off for the demo, and do not enable
CORS. Propose one configured page origin, default `http://127.0.0.1:5000`, and
its exact serving Host/port. Do not infer allowed hosts from requests or accept
`localhost`/IPv6 as automatic aliases. API POSTs must supply that exact Origin;
missing, null, or foreign origins are rejected. Manual local HTTP clients and
tests must supply the configured Host/Origin too. Require JSON-object mutation
requests and reject cross-origin misuse, unexpected fields, and invalid
payload types. These are local protections, not application authentication.
Render all returned strings as non-executable content. No persistent KPI result
cache or application database is introduced. Missing credentials must yield an
honest configuration error, not a fabricated dashboard; the page and isolated
tests can run without them.

## 6. Acceptance criteria

- **KPI-AC-01 — Local page:** documented Windows steps serve a plain-HTML/CSS/JS
  KPI dashboard through Flask on loopback. All four named cards and the shared
  date controls are present; Genie is not required or represented as working.
- **KPI-AC-02 — Full-history load:** page load and **Refresh full history**
  request new SQL work, discover usable purchase-date bounds and initialize all
  cards/inputs from results when configured. The button discards a custom period
  without a browser reload; browser reload also starts at full history.
- **KPI-AC-03 — Apply and validation:** date edits alone do not submit; Apply
  submits both inclusive calendar dates for all cards. Invalid/partial/reversed
  inputs cause no SQL work. Valid empty periods remain allowed.
- **KPI-AC-04 — Locked semantics:** reuse the existing fixed SQL and native
  bound dates, preserving customer identity, all statuses, inclusive purchase
  dates, consistent AOV population, and payment join safety.
- **KPI-AC-05 — Atomic display:** never mix metrics/ranges or publish a partial
  two-query result. The latest request owns all display states; stale success,
  error, and empty responses cannot replace them.
- **KPI-AC-06 — Empty history versus failure:** only a successful expected bounds
  row with both bounds NULL produces no-history UI and disabled Apply, without
  invented dates/values or KPI execution. Failed, missing, malformed, or
  inconsistent bounds produce an error. Retry is visible and deliberate.
- **KPI-AC-07 — Empty selected population:** successful zero-order queries show
  zero revenue/orders/customers and N/A AOV, distinct from missing data/failure.
- **KPI-AC-08 — Reference API:** the implementation follows an approved version
  of the companion request/response/error contract. The browser supplies dates
  only, never raw SQL, credentials, warehouse, or workspace overrides.
- **KPI-AC-09 — Numeric fidelity:** counts are exact integers; Revenue/AOV display
  to two decimal places without currency conversion, guessed units, browser
  recomputation, or loss of the NULL-versus-zero distinction.
- **KPI-AC-10 — Bounded honest waiting:** loading is visible, the configurable
  execution response budget covers warehouse work and local waiting, late
  data is discarded, and no timeout or
  uncertain execution silently triggers duplicate work. One execution slot
  remains occupied through underlying execution/cleanup after a local timeout;
  new requests receive busy rather than creating queued/unbounded work.
- **KPI-AC-11 — Safe local integration:** connector authentication stays on the
  backend; no real secrets/identifiers enter repository examples or responses.
  Errors are sanitized; unsafe cross-origin/non-JSON input and executable
  content are rejected or safely rendered. No broad public binding by default.
- **KPI-AC-12 — Build now, live acceptance later:** isolated tests run without
  credentials/network access. Separately authorized warehouse checks must
  retrieve and compare actual KPI values before claiming end-to-end success.
  Mock-only success is explicitly insufficient for final live acceptance.
- **KPI-AC-13 — Compatibility:** preserve existing notebooks, Gold, metric SQL,
  bundle resources, and Genie configuration; no unrelated-project changes.

## 7. Tests and development mode

Use focused verification of the normal workflow: full history, edit without
submission, Apply and in-page reset, plus the corresponding API paths and syntax
checks. Local checks use synthetic settings/results rather than live credentials.
The broader inventory below documents existing test boundaries; it is reference
material, not a requirement to expand the suite for this simple demo:

1. **Browser through Flask, with synthetic connector results:** exercise initial
   load, Apply-only submission, shared dates, empty-history/empty-range/error
   states, refresh reset, safe formatting/rendering, and stale success, failure,
   and empty-history handling for the complete request state. This proves UI
   behaviour, not Databricks access or live accuracy.
2. **Flask HTTP boundary through an injected connector double:** verify the
   approved JSON/status contract, strict calendar validation/native binding,
   query reuse/population, numeric/NULL decoding, and expected schema/rows.
   Both-NULL bounds must skip KPI queries; partial/missing/malformed bounds
   must fail. Custom periods, including wholly outside history, skip bounds.
   Test inclusive end-of-day purchases, multiple payments, orders without
   payments, repeated real customers, missing aggregate rows versus valid
   zeros, and deterministic cent rounding without rewriting source SQL.
   Verify atomic failure if either KPI query fails, cleanup ownership, exact
   Host/port/Origin and JSON rules, and sanitized connection/execute/fetch/
   cleanup errors with no secret exposure. Use controlled clocks and blocking
   fakes for response deadline, retained-capacity busy, and discarded-late-data
   cases rather than real two-minute sleeps or only immediate mocks. Tests
   must fail if an unintended real connector/network path is reached, not
   merely rely on absent credentials. Connector doubles do not prove server
   date compatibility, SQL execution semantics, or actual warehouse accuracy.
3. **Later, separately authorized live checks:** verify the intended identity,
   connectivity, usable Gold bounds and actual full-history KPI results, then
   compare a discriminating custom period with the same curated SQL/period.
   Counts match exactly; money uses the backend's same cent-rounding rule;
   NULL AOV remains N/A. A minimal initial run is six application SELECT
   submissions: SELECT-1, bounds, two full-history KPI queries, and two custom-
   range KPI queries. Editor comparisons, reruns, and optional empty-period
   probes are extra work and need an agreed budget. Record outcomes privately.
   Quotas, authentication failure, and SQL mismatch are blockers, not zeroes.

Local tests must use disposable fixtures and synthetic sentinels. Do not save
raw live results, credentials, private connection settings, or screenshots in
the repository. No application tests, installations, credential setup, or live
checks have run merely because this PRD/specification exists.

## 8. Out of scope

- Genie implementation, identifier discovery, question/result APIs, chat UI,
  conversational memory, or chart rendering.
- Extra metrics, charts, drilldowns, downloads, or user-editable SQL.
- Warehouse/pipeline redesign, ingestion on refresh, schema migrations, or new
  application databases.
- Production hosting, public exposure, multiple users, application auth/SSO,
  guaranteed latency, or a paid upgrade.
- Automatic PAT generation, service-principal provisioning, permission grants,
  reading existing private config, or unattended credential fallback.
- Automatic GitHub issue publication, commits, pushes, merges, or upload of
  private review/research reports.

## 9. Delivery and live use

The local dashboard supports automatic full-history loading, custom date Apply
and in-page full-history reset. Authentication stays on the backend; the UI
receives only normalized KPI results and sanitized errors.

Actual Gold permissions, calendar-date semantics and KPI values require a
separate live verification with the configured warehouse. Synthetic checks do
not establish live accuracy. Genie integration into this local app remains
outside this KPI-only scope. Keep credentials and local development artifacts
out of version control.
