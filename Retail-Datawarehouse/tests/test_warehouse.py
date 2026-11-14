from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from webapp import create_app
from webapp.warehouse import AOV_SQL, BOUNDS_SQL, CUSTOMERS_SQL, MAX_COUNT
from conftest import CUSTOM, SENTINEL, FakeProvider, Result, assert_error, full_results, post


def test_full_history_atomic_contract_and_native_dates(client, provider):
    response = post(client)
    assert response.status_code == 200
    assert response.get_json() == {
        "status": "ok", "error": None,
        "data": {
            "mode": "full_history",
            "effective_range": {"start_date": "2020-01-01", "end_date": "2020-12-31"},
            "metrics": {"revenue": "1250.00", "orders": 10, "aov": "125.00", "unique_customers": 8},
        },
    }
    params = {"start_date": date(2020, 1, 1), "end_date": date(2020, 12, 31)}
    assert provider.calls == [(BOUNDS_SQL, None), (AOV_SQL, params), (CUSTOMERS_SQL, params)]
    assert provider.calls[1][1] is provider.calls[2][1]
    assert all(type(value) is date for value in provider.calls[1][1].values())
    assert provider.connection.closed and provider.cursor.closed
    assert provider.fetches == 3


@pytest.mark.parametrize("start,end", [("2020-04-01", "2020-04-30"), ("0001-01-01", "9999-12-30"), ("2024-02-29", "2024-02-29"), ("2100-01-01", "2100-01-31")])
def test_custom_skips_bounds_without_clamping(settings, start, end):
    provider = FakeProvider(full_results()[1:])
    client = create_app(settings, connect=provider).test_client()
    response = post(client, {"start_date": start, "end_date": end})
    assert response.status_code == 200
    assert response.json["data"]["mode"] == "custom"
    assert response.json["data"]["effective_range"] == {"start_date": start, "end_date": end}
    params = {"start_date": date.fromisoformat(start), "end_date": date.fromisoformat(end)}
    assert provider.calls == [(AOV_SQL, params), (CUSTOMERS_SQL, params)]
    assert provider.connection.closed and provider.cursor.closed


def test_queries_are_verbatim_and_semantics_not_rewritten():
    root = Path(__file__).resolve().parents[1] / "sql"
    assert AOV_SQL == (root / "sales_revenue/aov.sql").read_text(encoding="utf-8")
    assert CUSTOMERS_SQL == (root / "customer_analytics/unique_customers.sql").read_text(encoding="utf-8")
    for sql in (AOV_SQL, CUSTOMERS_SQL):
        assert ">= CAST(:start_date AS TIMESTAMP)" in sql
        assert "< DATE_ADD(CAST(:end_date AS TIMESTAMP), 1)" in sql
        assert "order_status =" not in sql
        assert "fact_order_items" not in sql
    assert "LEFT JOIN retail_demo.gold.fact_payments" in AOV_SQL
    assert "COUNT(DISTINCT fo.order_id)" in AOV_SQL
    assert "COUNT(DISTINCT o.customer_unique_id)" in CUSTOMERS_SQL
    assert "CAST(MIN(order_purchase_timestamp) AS DATE) AS min_date" in BOUNDS_SQL
    assert "CAST(MAX(order_purchase_timestamp) AS DATE) AS max_date" in BOUNDS_SQL


def test_discriminating_population_fixture(settings):
    # Synthetic provider fixture, NOT a Databricks SQL execution: an end-day
    # 23:59:59 purchase, multiple payments, a no-payment order and a repeated
    # business customer all belong to the one all-status population. SQL source
    # assertions above protect the fixed plan; live SQL semantics remain unproven.
    orders = [
        ("a", "customer-one", datetime(2020, 4, 30, 23, 59, 59), "canceled", [Decimal("2"), Decimal("3")]),
        ("b", "customer-one", datetime(2020, 4, 1), "delivered", []),
        ("c", "customer-two", datetime(2020, 4, 15), "shipped", [Decimal("4")]),
        ("excluded", "customer-three", datetime(2020, 5, 1), "delivered", [Decimal("100")]),
    ]
    selected = [row for row in orders if datetime(2020, 4, 1) <= row[2] < datetime(2020, 5, 1)]
    revenue = sum((sum(row[4], Decimal(0)) for row in selected), Decimal(0))
    provider = FakeProvider([
        Result(("total_revenue", "order_count", "aov"), [(revenue, len(selected), revenue / len(selected))]),
        Result(("unique_customers",), [(len({row[1] for row in selected}),)]),
    ])
    response = post(create_app(settings, connect=provider).test_client(), CUSTOM)
    assert response.json["data"]["metrics"] == {"revenue": "9.00", "orders": 3, "aov": "3.00", "unique_customers": 2}


def test_only_valid_paired_null_is_empty_history(client, provider):
    provider.results = [Result(("min_date", "max_date"), [(None, None)])]
    response = post(client)
    assert response.status_code == 200
    assert response.json == {
        "status": "empty_history", "error": None,
        "data": {"mode": "full_history", "effective_range": None, "metrics": None},
    }
    assert provider.calls == [(BOUNDS_SQL, None)]
    assert provider.cursor.closed and provider.connection.closed


@pytest.mark.parametrize("row", [
    [], [(None,)], [(None, None, None)], [(None, None), (None, None)],
    [(None, date(2020, 1, 1))], [(date(2020, 1, 1), None)],
    [(date(2020, 1, 2), date(2020, 1, 1))],
    [("0000-01-01", "2020-01-01")], [("2020-01-01", "2020-02-30")],
    [("2020-01-01T12:00:00", "2020-01-02")], [(123, True)],
    [(datetime(2020, 1, 1), datetime(2020, 1, 2))],
    [(date(9999, 12, 30), date(9999, 12, 31))],
    None, {"min_date": None, "max_date": None}, ["malformed-row"],
])
def test_invalid_bounds_not_empty(client, provider, row):
    provider.results = [Result(("min_date", "max_date"), row)]
    assert_error(post(client), "invalid_result", 502)
    assert len(provider.calls) == 1
    assert provider.cursor.closed and provider.connection.closed


@pytest.mark.parametrize("columns", [("min_date",), ("min_date", "min_date"), ("min_date", "wrong"), ("min_date", "max_date", "extra")])
def test_invalid_bounds_schema(client, provider, columns):
    provider.results = [Result(columns, [(None,) * len(columns)])]
    assert_error(post(client), "invalid_result", 502)
    assert len(provider.calls) == 1


@pytest.mark.parametrize("query_index", [1, 2])
@pytest.mark.parametrize("rows", [[], None, [(1,)] * 2, "bad", [{}]])
def test_kpi_aggregate_rows_required(client, provider, query_index, rows):
    provider.results[query_index].rows = rows
    assert_error(post(client), "invalid_result", 502)
    assert provider.cursor.closed and provider.connection.closed


@pytest.mark.parametrize("query_index,columns", [(1, ("total_revenue", "order_count", "wrong")), (1, ("total_revenue", "order_count", "order_count")), (2, ("customer_id",)), (2, ("unique_customers", "extra"))])
def test_kpi_schema_required(client, provider, query_index, columns):
    provider.results[query_index].columns = columns
    assert_error(post(client), "invalid_result", 502)


@pytest.mark.parametrize("value,expected", [(Decimal("1.005"), "1.01"), (Decimal("-1.005"), "-1.01"), (Decimal("-0.004"), "0.00"), (Decimal("1E+30"), "1000000000000000000000000000000.00"), (0, "0.00"), (1.005, "1.01"), (Decimal("12345678901234567890.125"), "12345678901234567890.13")])
def test_money_half_up_decimal_preservation(client, provider, value, expected):
    provider.results[1].rows = [(value, 1, value)]
    provider.results[2].rows = [(1,)]
    response = post(client)
    assert response.status_code == 200
    metrics = response.json["data"]["metrics"]
    assert metrics["revenue"] == metrics["aov"] == expected


@pytest.mark.parametrize("value", [True, False, None, "1.00", {}, [], float("inf"), float("-inf"), float("nan"), Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity")])
@pytest.mark.parametrize("column", [0, 2])
def test_unsupported_money_fails(client, provider, value, column):
    row = [Decimal("1"), 1, Decimal("1")]
    row[column] = value
    provider.results[1].rows = [tuple(row)]
    provider.results[2].rows = [(1,)]
    assert_error(post(client), "invalid_result", 502)


@pytest.mark.parametrize("value", [True, False, None, "10", 10.0, 1.5, Decimal("1.1"), -1, MAX_COUNT + 1, Decimal(MAX_COUNT + 1), Decimal("NaN"), Decimal("Infinity")])
@pytest.mark.parametrize("column", ["orders", "unique_customers"])
def test_unsupported_counts_rejected_before_loss(client, provider, value, column):
    if column == "orders":
        provider.results[1].rows = [(Decimal("10"), value, Decimal("1"))]
    else:
        provider.results[2].rows = [(value,)]
    assert_error(post(client), "invalid_result", 502)


@pytest.mark.parametrize("value", [MAX_COUNT, Decimal(MAX_COUNT)])
def test_max_safe_count_is_json_integer(client, provider, value):
    provider.results[1].rows = [(Decimal(value), value, Decimal("1"))]
    provider.results[2].rows = [(value,)]
    response = post(client)
    assert response.status_code == 200
    assert response.json["data"]["metrics"]["orders"] == MAX_COUNT
    assert type(response.json["data"]["metrics"]["unique_customers"]) is int
    assert str(MAX_COUNT) in response.text


def test_empty_population_preserves_null_aov(settings):
    provider = FakeProvider([
        Result(("total_revenue", "order_count", "aov"), [(Decimal("0"), 0, None)]),
        Result(("unique_customers",), [(0,)]),
    ])
    response = post(create_app(settings, connect=provider).test_client(), CUSTOM)
    assert response.status_code == 200
    assert response.json["data"]["metrics"] == {"revenue": "0.00", "orders": 0, "aov": None, "unique_customers": 0}


@pytest.mark.parametrize("revenue,orders,average,customers", [
    (Decimal("0.001"), 0, None, 0), (Decimal(0), 0, Decimal(0), 0),
    (Decimal(0), 0, None, 1), (Decimal(1), 1, None, 1), (Decimal(1), 1, Decimal(1), 2),
])
def test_contradictions_are_not_manufactured_into_zeros(client, provider, revenue, orders, average, customers):
    provider.results[1].rows = [(revenue, orders, average)]
    provider.results[2].rows = [(customers,)]
    assert_error(post(client), "invalid_result", 502)


@pytest.mark.parametrize("stage", ["connect", "cursor", "execute_bounds", "fetch_bounds", "execute_aov", "fetch_aov", "execute_customers", "fetch_customers", "cursor_close", "connection_close", "both_close"])
def test_cleanup_and_atomic_provider_failure(client, provider, stage, capsys, caplog):
    error = RuntimeError(SENTINEL)
    if stage in ("connect", "cursor"):
        setattr(provider, stage + "_error", error)
    elif stage.startswith(("execute_", "fetch_")):
        operation, query = stage.split("_")
        index = {"bounds": 0, "aov": 1, "customers": 2}[query]
        setattr(provider.results[index], operation + "_error", error)
    else:
        if stage in ("cursor_close", "both_close"):
            provider.cursor_close_error = error
        if stage in ("connection_close", "both_close"):
            provider.connection_close_error = error
    assert_error(post(client), "provider_failure", 502)
    if provider.connection:
        assert provider.connection.closed
    if provider.cursor:
        assert provider.cursor.closed
    if stage.endswith("customers"):
        assert len(provider.calls) == 3  # first KPI succeeded but no partial data published
    assert SENTINEL not in caplog.text
    captured = capsys.readouterr()
    assert SENTINEL not in captured.out + captured.err


@pytest.mark.parametrize("status,expected,http", [(429, "provider_unavailable", 503), (503, "provider_unavailable", 503), (401, "provider_failure", 502), (403, "provider_failure", 502), (500, "provider_failure", 502), ("503", "provider_failure", 502)])
def test_provider_classification_only_structured_status(client, provider, status, expected, http):
    from databricks.sql.exc import RequestError
    provider.connect_error = RequestError(SENTINEL, context={"http-code": status})
    assert_error(post(client), expected, http)
