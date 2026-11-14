from dataclasses import replace
import threading
import time

import pytest

from webapp import create_app
from conftest import Block, Clock, assert_error, post


def request_in_thread(app):
    responses = []
    thread = threading.Thread(target=lambda: responses.append(post(app.test_client())))
    thread.start()
    return thread, responses


def finish(thread):
    thread.join(3)
    assert not thread.is_alive(), "HTTP wait exceeded the test budget"


def wait_until_idle(owner):
    limit = time.monotonic() + 3
    while time.monotonic() < limit:
        if owner._slot.acquire(blocking=False):
            owner._slot.release()
            return
        time.sleep(0.001)
    pytest.fail("Execution capacity did not return after cleanup")


def test_busy_immediate_no_waiting_queue(settings, provider):
    block = Block()
    provider.on_connect = block
    app = create_app(settings, connect=provider)
    thread, responses = request_in_thread(app)
    try:
        assert block.entered.wait(1)
        started = time.monotonic()
        assert_error(post(app.test_client()), "busy", 503)
        assert time.monotonic() - started < 0.5
        assert provider.connects == 1
    finally:
        block.release.set()
        finish(thread)
    assert responses[0].status_code == 200
    assert provider.cursor.closed and provider.connection.closed


@pytest.mark.parametrize("stage", ["connect", "execute_bounds", "fetch_bounds", "execute_aov", "fetch_aov", "execute_customers", "fetch_customers", "cursor_close", "connection_close"])
def test_outward_deadline_retains_capacity_and_discards_late_work(settings, provider, stage):
    block = Block()
    if stage == "connect":
        provider.on_connect = block
    elif stage in ("cursor_close", "connection_close"):
        setattr(provider, "on_" + stage, block)
    else:
        operation, query = stage.split("_")
        index = {"bounds": 0, "aov": 1, "customers": 2}[query]
        setattr(provider.results[index], "on_" + operation, block)
    # A real 80ms HTTP wait around a blocking fake, not a two-minute sleep.
    app = create_app(replace(settings, deadline_seconds=0.08), connect=provider)
    thread, responses = request_in_thread(app)
    try:
        assert block.entered.wait(1)
        finish(thread)
        assert_error(responses[0], "deadline_exceeded", 504)
        for _ in range(3):
            assert_error(post(app.test_client()), "busy", 503)
        assert provider.connects == 1
        calls_at_timeout = len(provider.calls)
    finally:
        block.release.set()
        finish(thread)
    wait_until_idle(app.extensions["kpi_execution"])
    assert provider.connection.closed
    if provider.cursor:
        assert provider.cursor.closed
    assert len(provider.calls) == calls_at_timeout  # no remaining queries after expiry
    assert responses[0].json["data"] is None  # late completion cannot publish
    # A deliberate fresh request is possible only after cleanup; no auto-retry.
    provider.calls.clear()
    provider.on_connect = provider.on_cursor_close = provider.on_connection_close = None
    for result in provider.results:
        result.on_execute = result.on_fetch = None
    assert post(app.test_client()).status_code == 200
    assert provider.connects == 2


def test_cleanup_stays_owned_after_late_execute_returns(settings, provider):
    execute, cleanup = Block(), Block()
    provider.results[0].on_execute = execute
    provider.on_connection_close = cleanup
    app = create_app(replace(settings, deadline_seconds=0.08), connect=provider)
    thread, responses = request_in_thread(app)
    try:
        assert execute.entered.wait(1)
        finish(thread)
        assert_error(responses[0], "deadline_exceeded", 504)
        execute.release.set()
        assert cleanup.entered.wait(1)
        assert provider.cursor.closed
        assert_error(post(app.test_client()), "busy", 503)
        assert len(provider.calls) == 1
    finally:
        execute.release.set()
        cleanup.release.set()
        finish(thread)
    wait_until_idle(app.extensions["kpi_execution"])


def test_one_budget_includes_connect_and_queries(settings, provider):
    clock = Clock()
    provider.on_connect = lambda: clock.advance(50)
    provider.results[0].on_execute = lambda: clock.advance(40)
    provider.results[0].on_fetch = lambda: clock.advance(20)
    provider.results[1].on_execute = lambda: clock.advance(11)
    app = create_app(settings, connect=provider, clock=clock)
    assert_error(post(app.test_client()), "deadline_exceeded", 504)
    wait_until_idle(app.extensions["kpi_execution"])
    assert len(provider.calls) == 2
    assert provider.fetches == 1
    assert provider.cursor.closed and provider.connection.closed


def test_validation_counts_from_handler_entry(settings, provider, monkeypatch):
    import webapp
    clock = Clock()
    original = webapp.parse_request

    def slow_parse(raw):
        result = original(raw)
        clock.advance(120)
        return result

    monkeypatch.setattr(webapp, "parse_request", slow_parse)
    app = create_app(settings, connect=provider, clock=clock)
    assert_error(post(app.test_client()), "deadline_exceeded", 504)
    assert provider.connects == 0


def test_normalization_is_in_budget(settings, provider, monkeypatch):
    from webapp import warehouse
    clock = Clock()
    original = warehouse.metrics

    def slow_metrics(*args):
        result = original(*args)
        clock.advance(121)
        return result

    monkeypatch.setattr(warehouse, "metrics", slow_metrics)
    app = create_app(settings, connect=provider, clock=clock)
    assert_error(post(app.test_client()), "deadline_exceeded", 504)
    wait_until_idle(app.extensions["kpi_execution"])
    assert provider.cursor.closed and provider.connection.closed


def test_cleanup_is_in_budget_even_with_no_query_failure(settings, provider):
    clock = Clock()
    provider.on_connection_close = lambda: clock.advance(121)
    app = create_app(settings, connect=provider, clock=clock)
    assert_error(post(app.test_client()), "deadline_exceeded", 504)
    wait_until_idle(app.extensions["kpi_execution"])
    assert provider.connection.closed and provider.cursor.closed


def test_serialization_is_in_budget(settings, provider, monkeypatch):
    from webapp import execution
    clock = Clock()
    original = execution.json.dumps

    def slow_encode(*args, **kwargs):
        result = original(*args, **kwargs)
        if kwargs.get("allow_nan") is False:
            clock.advance(121)
        return result

    monkeypatch.setattr(execution.json, "dumps", slow_encode)
    app = create_app(settings, connect=provider, clock=clock)
    assert_error(post(app.test_client()), "deadline_exceeded", 504)
    wait_until_idle(app.extensions["kpi_execution"])
    assert provider.cursor.closed and provider.connection.closed
