"""Fixed, read-only SQL plan and fail-closed scalar decoding."""

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import logging
import math
from pathlib import Path

from .contract import Failure, MAX_END_DATE, calendar_date


SQL_ROOT = Path(__file__).resolve().parent.parent / "sql"
AOV_SQL = (SQL_ROOT / "sales_revenue" / "aov.sql").read_text(encoding="utf-8")
CUSTOMERS_SQL = (SQL_ROOT / "customer_analytics" / "unique_customers.sql").read_text(encoding="utf-8")
BOUNDS_SQL = """SELECT
    CAST(MIN(order_purchase_timestamp) AS DATE) AS min_date,
    CAST(MAX(order_purchase_timestamp) AS DATE) AS max_date
FROM retail_demo.gold.fact_orders"""
MAX_COUNT = 9007199254740991


def quiet_provider_logs():
    # Library logs can contain URLs, SQL and provider exception text. Suppress
    # the entire namespaces, including propagated child records, before import.
    for name in ("databricks", "urllib3"):
        logger = logging.getLogger(name)
        logger.handlers = [logging.NullHandler()]
        logger.propagate = False
        logger.setLevel(logging.CRITICAL + 1)


def connector(settings):
    quiet_provider_logs()
    from databricks import sql

    return sql.connect(
        server_hostname=settings.server_hostname,
        http_path=settings.http_path,
        access_token=settings.token,
        use_inline_params=False,
        enable_telemetry=False,
        use_cloud_fetch=False,
        # Verified in 4.9.0 public source: legacy loop has one attempt and
        # THttpClient gets retry_policy=0 (no urllib3 transport retry).
        # These are version-specific internal controls, not an overall timeout.
        _enable_v3_retries=False,
        _retry_stop_after_attempts_count=1,
    )


def provider_failure(exc):
    # Only a typed connector RequestError with an exact structured HTTP status
    # supports this classification. Never inspect/parse its raw message.
    from databricks.sql.exc import RequestError

    if isinstance(exc, RequestError) and isinstance(exc.context, dict):
        code = exc.context.get("http-code")
        if type(code) is int and code in (429, 503):
            return Failure("provider_unavailable")
    return Failure("provider_failure")


def scalar_decimal(value):
    if type(value) is Decimal:
        result = value
    elif type(value) is int:
        result = Decimal(value)
    elif type(value) is float and math.isfinite(value):
        # Preserve Decimal inputs; a provider float has already lost upstream
        # precision. Its shortest decimal representation is all we can retain.
        result = Decimal(str(value))
    else:
        raise Failure("invalid_result")
    if not result.is_finite():
        raise Failure("invalid_result")
    return result


def money(value):
    result = scalar_decimal(value)
    try:
        with localcontext() as ctx:
            ctx.prec = max(28, len(result.as_tuple().digits), result.adjusted() + 3)
            result = result.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return "0.00" if result == 0 else format(result, ".2f")
    except (InvalidOperation, ValueError, OverflowError):
        raise Failure("invalid_result") from None


def count(value):
    # Reject floats even when apparently integral; DB COUNT returns exact types.
    if type(value) not in (int, Decimal):
        raise Failure("invalid_result")
    if type(value) is Decimal and (not value.is_finite() or value != value.to_integral_value()):
        raise Failure("invalid_result")
    if not 0 <= value <= MAX_COUNT:
        raise Failure("invalid_result")
    return int(value)


def one_row(cursor, columns, check):
    rows = cursor.fetchmany(2)
    check()
    description = cursor.description
    if not isinstance(description, (list, tuple)) or len(description) != len(columns):
        raise Failure("invalid_result")
    if any(not isinstance(col, (list, tuple)) or len(col) != 7 for col in description):
        raise Failure("invalid_result")
    names = [col[0] for col in description]
    if any(type(name) is not str for name in names) or set(names) != set(columns):
        raise Failure("invalid_result")
    if not isinstance(rows, (list, tuple)) or len(rows) != 1:
        raise Failure("invalid_result")
    row = rows[0]
    if not isinstance(row, (list, tuple)) or len(row) != len(columns):
        raise Failure("invalid_result")
    return dict(zip(names, row))


def bounds(row):
    start, end = row["min_date"], row["max_date"]
    if start is None and end is None:
        return None
    try:
        start = start if type(start) is date else calendar_date(start)
        end = end if type(end) is date else calendar_date(end)
    except ValueError:
        raise Failure("invalid_result") from None
    if start > end or end > MAX_END_DATE:
        raise Failure("invalid_result")
    return {"start_date": start, "end_date": end}


def metrics(aov, customers):
    revenue = scalar_decimal(aov["total_revenue"])
    orders = count(aov["order_count"])
    unique = count(customers["unique_customers"])
    average = aov["aov"]
    if unique > orders or (orders == 0 and (revenue != 0 or unique != 0 or average is not None)):
        raise Failure("invalid_result")
    if orders > 0 and average is None:
        raise Failure("invalid_result")
    return {
        "revenue": money(revenue), "orders": orders,
        "aov": None if average is None else money(average), "unique_customers": unique,
    }


def execute_plan(settings, connect, parameters, check):
    connection = cursor = None
    result = failure = None
    mode = "full_history" if parameters is None else "custom"
    try:
        check()
        connection = connect(settings)
        check()
        cursor = connection.cursor()
        check()

        def query(sql, columns, params=None):
            check()
            if params is None:
                cursor.execute(sql)
            else:
                cursor.execute(sql, parameters=params)
            check()
            return one_row(cursor, columns, check)

        if parameters is None:
            parameters = bounds(query(BOUNDS_SQL, ("min_date", "max_date")))
        if parameters is None:
            result = {
                "status": "empty_history", "error": None,
                "data": {"mode": mode, "effective_range": None, "metrics": None},
            }
        else:
            aov = query(AOV_SQL, ("total_revenue", "order_count", "aov"), parameters)
            customers = query(CUSTOMERS_SQL, ("unique_customers",), parameters)
            check()
            normalized = metrics(aov, customers)
            check()
            result = {
                "status": "ok", "error": None,
                "data": {
                    "mode": mode,
                    "effective_range": {k: v.isoformat() for k, v in parameters.items()},
                    "metrics": normalized,
                },
            }
    except Failure as exc:
        failure = exc
    except Exception as exc:
        failure = provider_failure(exc)
    finally:
        # Never skip connection.close because cursor.close raised. Never release
        # execution capacity until both attempts finish (even after HTTP timeout).
        for resource in (cursor, connection):
            if resource is not None:
                try:
                    resource.close()
                except Exception:
                    if failure is None:
                        failure = Failure("provider_failure")
    check()
    if failure is not None:
        raise failure
    return result
