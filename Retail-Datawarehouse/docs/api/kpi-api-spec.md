# Local KPI dashboard — reference API

**Version:** 0.1 · **Revision:** r3

**Status:** Implemented locally — live warehouse acceptance pending

**Basis:** [PRD-002 — Local retail KPI dashboard](../prds/PRD-002-local-kpi-dashboard.md), r4

Reference for the local Flask backend and plain-JavaScript frontend. Defaults
originating as proposals below were adopted for the local implementation.
Focused checks use synthetic settings/results; actual application warehouse
access remains unverified. All response examples use synthetic dates and values.

## 1. Frontend HTTP contract

| Method and path | Request | Successful response |
| --- | --- | --- |
| `GET /` | No body | `200`, `text/html; charset=utf-8`; the KPI page, even without warehouse configuration |
| `POST /api/kpis` | `application/json`, UTF-8 | One synchronous, complete JSON result; no polling or separate bounds endpoint |

All API responses, including errors, use `application/json` and
`Cache-Control: no-store`. Page load and **Refresh full history** send `{}`;
the button resets a custom selection without a browser reload. Serving HTML
alone does not query the warehouse. There is no arbitrary-SQL endpoint or
persistent result cache.

### Request body

The browser sends **dates only**. SQL, credentials, and connection/workspace
parameters belong exclusively to the backend.

Full history:

```json
{}
```

Custom inclusive range:

```json
{"start_date":"2020-04-01","end_date":"2020-04-30"}
```

| Field | Type | Rule |
| --- | --- | --- |
| `start_date` | String, when present | Exact `YYYY-MM-DD`, representing a real calendar date |
| `end_date` | String, when present | Same format; must be on or after `start_date` |

Validation occurs before any connector work:

- Require a JSON object and **both dates or neither**. An absent body is not
  `{}`. Explicit nulls, numbers, booleans, arrays, and nested objects are invalid.
- Require four-digit years and zero-padded month/day, with no whitespace,
  timestamps, offsets, or impossible calendar dates. Do not coerce values.
  Proposed domain starts at `0001-01-01`; `end_date` must be no later than
  `9999-12-30` so its inclusive-end next day stays representable. A later end
  date is `invalid_date`, not a range to clamp. Actual native date compatibility
  remains a later verification requirement.
- Reject unknown fields, including raw SQL, tokens, hostnames, warehouse paths,
  and workspace overrides. Reject duplicate JSON keys and URL query parameters.
- Reject malformed JSON and non-JSON bodies. Proposed body limit: **1 KiB
  (1,024 bytes)**, enforced before parsing, not merely from a declared length.
- A valid custom range is used unchanged, even outside historical bounds. Do
  not clamp it or run bounds discovery first.
- Keep browser dates as calendar strings; do not round-trip them through
  UTC/local-time conversion. Server-side parsing validates actual dates.

### Local request boundary

Bind only to loopback, with debug/reload disabled. Proposed default page origin:
`http://127.0.0.1:5000`, with exact allowed `Host: 127.0.0.1:5000`. Another
loopback origin/port must be configured deliberately on the server; do not
infer it from a request. `localhost` and IPv6 are not automatic aliases.
Check the serving Host for the page and API. For API POSTs, require `Origin`
to match the configured page origin exactly; missing, `null`, and foreign
origins are rejected. Manual local HTTP clients must send that Origin too;
local HTTP tests use an explicitly configured synthetic allowed Host/Origin.

Do not enable CORS or grant cross-origin preflights. The API accepts POST only;
unsupported methods return `405` with `Allow: POST`. Check Host/Origin, the body
limit, media type, and JSON/date validity before configuration or execution
admission. These local guardrails are **not production authentication**; this
feature adds no application login or public-service deployment contract.

## 2. Response schema

Every API response has exactly these top-level fields:

| Field | Type | Meaning |
| --- | --- | --- |
| `status` | String | `ok`, `empty_history`, or `error` |
| `data` | Object or null | Result for `ok`/`empty_history`; null for errors |
| `error` | Object or null | Structured failure for `error`; null otherwise |

Result fields are all required:

| Field under `data` | Type | Meaning |
| --- | --- | --- |
| `mode` | String | `full_history` for `{}`; `custom` for two supplied dates |
| `effective_range` | Object or null | Inclusive `start_date` and `end_date` strings actually used for both KPI queries; null only for empty history |
| `metrics` | Object or null | Exactly the four fields below; null only for empty history |

| Field under `metrics` | JSON type | Normalization |
| --- | --- | --- |
| `revenue` | String | Finite monetary value, exactly two decimal places |
| `orders` | Integer | Exact, nonnegative distinct order count |
| `aov` | String or null | Two decimal places; SQL NULL remains JSON null when there are no orders |
| `unique_customers` | Integer | Exact, nonnegative distinct business-customer count |

Monetary strings have no grouping, exponent, currency symbol, or guessed unit;
a leading minus is allowed. Proposed deterministic rounding policy: quantize
once on the backend to `0.01` with `ROUND_HALF_UP`, then normalize negative
zero to `"0.00"`. For example, decimal `1.005` becomes `"1.01"` and `-1.005`
becomes `"-1.01"`. Format the SQL AOV result; never recompute AOV from displayed
revenue/orders in the browser.
Keep decimal values decimal-preserving rather than converting them through
binary floating point. Serialization cannot repair upstream floating-point
arithmetic; actual provider types require later verification.

Proposed browser-compatible count range: `0` through `9007199254740991`.
Validate exactness and range **before** any potentially lossy conversion or
serialization. Larger, fractional, boolean, or otherwise unsupported counts
produce `502 invalid_result`, not rounded values or a change to string types.

For `status: "ok"`, all four metrics and the effective range are present.
Zero orders requires zero revenue/customers and null AOV; positive orders
require non-null AOV. Contradictory results are errors, not an invitation to
manufacture zero values. No partial metrics are published.

### Successful full history — HTTP 200

```json
{
  "status": "ok",
  "data": {
    "mode": "full_history",
    "effective_range": {"start_date": "2020-01-01", "end_date": "2020-12-31"},
    "metrics": {"revenue": "1250.00", "orders": 10, "aov": "125.00", "unique_customers": 8}
  },
  "error": null
}
```

### Successful custom range — HTTP 200

For the custom request shown above:

```json
{
  "status": "ok",
  "data": {
    "mode": "custom",
    "effective_range": {"start_date": "2020-04-01", "end_date": "2020-04-30"},
    "metrics": {"revenue": "360.00", "orders": 3, "aov": "120.00", "unique_customers": 2}
  },
  "error": null
}
```

### Empty history — HTTP 200

Only a successful full-history bounds query with no usable purchase dates
produces this state. Do not run the KPI queries or invent dates/metrics.

```json
{
  "status": "empty_history",
  "data": {"mode": "full_history", "effective_range": null, "metrics": null},
  "error": null
}
```

### Empty selected population — HTTP 200

A custom request for `2021-01-01` through `2021-01-31` may legitimately yield:

```json
{
  "status": "ok",
  "data": {
    "mode": "custom",
    "effective_range": {"start_date": "2021-01-01", "end_date": "2021-01-31"},
    "metrics": {"revenue": "0.00", "orders": 0, "aov": null, "unique_customers": 0}
  },
  "error": null
}
```

This is a successful zero-order result, not `empty_history` or an error.

## 3. Errors and exact HTTP policy

An error object always contains `code`, `message`, and `issues`. Codes are
machine-readable; messages are fixed, sanitized public text. `issues` is an
array, empty except for request validation. Each issue contains only `field`
(`body`, `start_date`, or `end_date`) and `code`; never echo supplied values or
unknown field names.

For example, `{"start_date":"2020-04-01"}` returns HTTP `400`:

```json
{
  "status": "error",
  "data": null,
  "error": {
    "code": "invalid_request",
    "message": "Provide an empty object or two valid inclusive dates.",
    "issues": [{"field": "end_date", "code": "required_date"}]
  }
}
```

Validation issue codes are `invalid_json`, `duplicate_key`, `expected_object`,
`unexpected_fields`, `query_not_allowed`, `required_date`, `invalid_date`, and
`reversed_range`. Use `body` for parse/object/unknown-field/query issues,
the affected date for missing/invalid dates, and `end_date` for reversal.
Explicit null or a wrong date value type is `invalid_date`, not an absent date.

All failures use the same envelope: `status: "error"`, `data: null`, and the
following code/message. Non-validation failures have `issues: []`.

| HTTP | `error.code` | Condition | `error.message` |
| --- | --- | --- | --- |
| `400` | `invalid_request` | JSON/shape/date/query validation failure | Provide an empty object or two valid inclusive dates. |
| `403` | `forbidden_request` | Host/Origin policy rejected | This request is not allowed at this local origin. |
| `405` | `method_not_allowed` | API method other than POST | This API accepts POST requests only. |
| `413` | `payload_too_large` | Body exceeds the proposed limit | Request body is too large. |
| `415` | `unsupported_media_type` | Body is not sent as `application/json` | Send an application/json request body. |
| `502` | `provider_failure` | Authentication, permission, query, or unclassified provider failure | The warehouse could not complete the KPI request. |
| `502` | `invalid_result` | Unexpected row/schema/scalar, inconsistent result, or unsafe numeric representation | The warehouse returned an unsupported KPI result. |
| `503` | `not_configured` | Required backend configuration absent or invalid | Backend warehouse configuration is incomplete. |
| `503` | `busy` | Local execution capacity still occupied | A KPI request is still running. Try again deliberately. |
| `503` | `provider_unavailable` | Safely identified warehouse unavailability or quota rejection | The warehouse is currently unavailable. |
| `504` | `deadline_exceeded` | Overall application deadline expired | The KPI request exceeded its overall deadline. |
| `500` | `internal_error` | Unexpected local application failure | The KPI request could not be completed. |

For example, expiry returns HTTP `504`:

```json
{
  "status": "error",
  "data": null,
  "error": {
    "code": "deadline_exceeded",
    "message": "The KPI request exceeded its overall deadline.",
    "issues": []
  }
}
```

Provider authentication errors are not browser login challenges. Never return
provider raw messages, SQL, connection/table identifiers, stack traces, or
secrets in responses. Keep them out of frontend assets and ordinary logs too.
If provider classification is uncertain, use `provider_failure`, not an
invented empty result or an optimistic availability diagnosis.

## 4. Backend connector execution — not browser input

Use `databricks-sql-connector`, imported with `from databricks import sql`.
Native binding requires version **3.0.0 or newer**; pin and test the chosen
version later. These package/binding facts come from the PRD's
[official connector reference](https://docs.databricks.com/aws/en/dev-tools/python-sql-connector),
not a live account check.

Backend configuration uses a privately supplied **PAT**:
`DATABRICKS_SERVER_HOSTNAME` (hostname without `https://`),
`DATABRICKS_HTTP_PATH`, and `DATABRICKS_TOKEN`. Set them in the ignored local
`.env` file or backend process environment; local file values take precedence. Do not create a token automatically, read alternative credential
stores, or silently change authentication methods. Missing configuration must
not prevent serving the page, but its API request fails honestly.

### Fixed execution plan

| Request | Fixed work |
| --- | --- |
| `{}` | Discover purchase-date MIN/MAX in `retail_demo.gold.fact_orders`; if usable, run the two KPI queries with those dates |
| Two validated dates | Run the two KPI queries directly with those dates; no bounds query |

The internal bounds query must return exactly one row containing both proposed
aliases `min_date` and `max_date`, derived as calendar dates from purchase
timestamps. Only two NULL values in that valid row mean `empty_history`.
A missing row/column, one NULL, reversed bounds, invalid dates, or any other
malformed/inconsistent shape means `502 invalid_result`. A bounds execution
failure is `provider_failure`/`provider_unavailable`, never empty history.

| Fixed source | Expected single-row columns | Normalized metrics |
| --- | --- | --- |
| [aov.sql](../../sql/sales_revenue/aov.sql) | `total_revenue`, `order_count`, `aov` | `revenue`, `orders`, `aov` |
| [unique_customers.sql](../../sql/customer_analytics/unique_customers.sql) | `unique_customers` | `unique_customers` |

Illustrative backend parameter dictionary, after calendar-date validation
(the values below are local parsed-date variables, not JSON strings to splice
into SQL):

```python
parameters = {
    "start_date": validated_start_date,
    "end_date": validated_end_date,
}
```

Bind that same dictionary natively to both fixed queries. Never interpolate
values, accept SQL from the browser, or allow request-controlled query paths.
Preserve both source predicates:

```sql
>= CAST(:start_date AS TIMESTAMP)
< DATE_ADD(CAST(:end_date AS TIMESTAMP), 1)
```

Keep all order statuses, the payment join without item fan-out, and distinct
`customer_unique_id` rather than `customer_id`. Require exactly one row and
the expected columns from each KPI query; validate finite, supported scalars
before normalization. Both KPI queries must succeed and decode before any
metrics are published. A second-query failure discards the first result.

Each admitted request owns its connection/cursor; do not share mutable ones
across requests. Close every created cursor and connection on success and
failure, including decoding/serialization errors. After a blocking call,
cleanup happens when control returns. No cross-query snapshot guarantee is
introduced; the PRD assumes stable Gold during comparison runs.

## 5. Deadline, capacity, and browser state

- Configurable default: **120 seconds for the KPI execution response budget**,
  measured from handler entry using a monotonic clock. Connection, bounds when
  needed, executions, fetching, normalization and local waiting share the
  remaining budget, not 120 seconds per query.
- The budget applies to warehouse execution and local waiting, not a
  warehouse-latency or browser-network delivery guarantee. This is a standard
  Flask loopback demo, not a production HTTP service.
- Use a bounded execution strategy capable of ending the HTTP wait while a
  connector call blocks. Clock checks between blocking calls or a socket
  timeout alone are insufficient. No connector overall-timeout option is
  established by this document.
- Proposed capacity: **one execution slot across the local application, no
  waiting queue**. A new valid request returns `503 busy` immediately while
  occupied. A timed-out worker retains its slot until it actually finishes
  and cleans up; do not create replacement work beyond the bound.
- At deadline expiry return `504`, discard late results, and close resources
  when control returns. Do not start remaining queries after the deadline if
  a blocked call returns late. Timeout, browser abort, refresh, or manual retry
  does not prove remote SQL stopped. Do not claim successful remote cancellation.
- Never automatically replay SQL after an uncertain outcome. A visible,
  deliberate retry starts new work and may encounter busy capacity. Do not
  add automatic browser retries or assume driver retries provide exactly-once
  execution; verify the pinned connector's retry behaviour separately.

The browser fetch is asynchronous even though this HTTP contract is
synchronous. Show loading immediately; do not label old values as results for
the newly applied range. Hide them or mark them explicitly stale. Track the
latest intent locally, without adding request-body fields. Only that latest
request may change loading, range, cards, empty state, errors, or control
availability; ignore every obsolete response. Aborting an obsolete fetch is
only a UI action.

Date edits alone submit nothing. Apply submits the pair. A full-history success
initializes both inputs from `effective_range`. **Refresh full history** sends
`{}`, discards a custom selection and repopulates the inputs with newly returned
full-history bounds without a page reload. Browser reload also sends `{}`.
Update the range and four cards together. Render returned text as non-executable
content, with null AOV shown as N/A. Empty history clears the cards/range,
disables Apply and offers full-history retry. Other errors show sanitized
feedback and a deliberate full-history retry; users may then apply dates again.
Never silently substitute samples or restore stale cards as current results.

## 6. Acceptance and test mapping

Basic verification exercises the full-history and custom API paths, then the
browser's Apply/full-history-reset workflow. The broader mapping below is a
reference to existing coverage, not a requirement to expand the test suite.
Synthetic checks do not establish live warehouse accuracy.

| PRD acceptance | Isolated evidence to provide |
| --- | --- |
| KPI-AC-01, 02, 03 | Browser through Flask with synthetic connector results: page/refresh sends `{}`, full bounds initialize controls, edits send nothing, Apply sends only the pair, valid out-of-history ranges remain unchanged |
| KPI-AC-03, 08 | HTTP boundary: missing/non-JSON/malformed/duplicate-key/non-object bodies; nulls, unknown fields, wrong types, impossible/reversed/partial dates; correct codes and zero connector calls for rejection |
| KPI-AC-04 | Fixed-query selection, exact native parameter dictionary, inclusive predicates, preserved source population; three queries for nonempty full history, two for custom |
| KPI-AC-05 | Either KPI query failing publishes no partial data; reordered successes, errors, and empty responses cannot change any state owned by the latest request |
| KPI-AC-06, 07 | Only a valid NULL-pair bounds row stops as empty history; missing/malformed/inconsistent bounds fail; selected zero population is `200 ok` with zeros/null |
| KPI-AC-09 | Decimal formatting/rounding, NULL versus zero AOV, exact integers and count ceiling; unsupported/non-finite/inconsistent scalars fail without lossy conversion |
| KPI-AC-10 | Controlled clocks and blocking fakes: one overall deadline, immediate busy, slot retained after timeout, discarded late results, eventual cleanup, no automatic SQL replay |
| KPI-AC-11 | Synthetic Host/Origin/configuration only; body limit, media/method rejection, safe rendering, sanitized errors/logs; page works while missing configuration returns `503` |
| KPI-AC-12, 13 | Fail isolated tests on unintended real outbound network paths; allow only test-owned loopback traffic and synthetic connector results, with no real credential/env-file reads; preserve existing SQL/notebooks/configuration and keep live acceptance separately authorized |

Before claiming live acceptance, separately verify authentication/permissions,
usable bounds, native calendar-date binding, actual scalar types and numeric
fidelity, connector cleanup/retry behaviour, and full-history/custom results
against the curated SQL. No token, live return type, or account capability is
established by these synthetic examples.
