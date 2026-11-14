"""Offline-only test boundary. Every app gets explicit synthetic Settings."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import socket
import threading

import pytest

from webapp import create_app
from webapp.config import Settings
from webapp.warehouse import quiet_provider_logs


SENTINEL = "SYNTHETIC-PRIVATE-DETAIL-never-publish"
ORIGIN = "http://127.0.0.1:5000"
HEADERS = {"Host": "127.0.0.1:5000", "Origin": ORIGIN}
CUSTOM = {"start_date": "2020-04-01", "end_date": "2020-04-30"}


@pytest.fixture(autouse=True)
def offline_only(monkeypatch):
    quiet_provider_logs()
    from databricks import sql

    unintended = []

    def denied(*args, **kwargs):
        unintended.append(True)
        raise AssertionError("Unintended real connector/network path")

    monkeypatch.setattr(sql, "connect", denied)
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_lookup = socket.getaddrinfo
    allowed = set()

    def check(address):
        if not isinstance(address, tuple) or address[:2] not in allowed:
            denied()

    def connect(sock, address):
        check(address)
        return original_connect(sock, address)

    def connect_ex(sock, address):
        check(address)
        return original_connect_ex(sock, address)

    def lookup(host, port, *args, **kwargs):
        check((host, port))
        return original_lookup(host, port, *args, **kwargs)

    def socketpair(family=socket.AF_INET, type=socket.SOCK_STREAM, proto=0):
        # Windows asyncio implements its self-pipe with a TCP socketpair. Make
        # that pair ourselves so only the exact test-owned listener is admitted;
        # never grant a blanket loopback exemption to the network guard.
        assert family == socket.AF_INET and type == socket.SOCK_STREAM and proto == 0
        with socket.socket(family, type, proto) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            address = listener.getsockname()
            allowed.add(address)
            client = socket.socket(family, type, proto)
            try:
                client.connect(address)
                server, _ = listener.accept()
            except BaseException:
                client.close()
                raise
            finally:
                allowed.discard(address)
        return server, client

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    monkeypatch.setattr(socket, "socketpair", socketpair)
    yield allowed
    assert not unintended, "An unintended connector/network path was reached, even if caught by the app"


@pytest.fixture
def settings():
    return Settings("synthetic.invalid", "/sql/1.0/warehouses/test-only", "synthetic-token")


@dataclass
class Result:
    columns: tuple
    rows: object
    execute_error: Exception | None = None
    fetch_error: Exception | None = None
    on_execute: object = None
    on_fetch: object = None


def full_results():
    return [
        Result(("min_date", "max_date"), [(date(2020, 1, 1), date(2020, 12, 31))]),
        Result(("total_revenue", "order_count", "aov"), [(Decimal("1250"), 10, Decimal("125"))]),
        Result(("unique_customers",), [(8,)]),
    ]


class FakeCursor:
    def __init__(self, provider):
        self.provider = provider
        self.description = None
        self.closed = False
        self.current = None
        self.next_index = 0

    def execute(self, sql, parameters=None):
        index = self.next_index
        self.next_index += 1
        self.provider.calls.append((sql, parameters))
        self.current = self.provider.results[index]
        if self.current.on_execute:
            self.current.on_execute()
        if self.current.execute_error:
            raise self.current.execute_error
        self.description = [(col, None, None, None, None, None, None) for col in self.current.columns]
        return self

    def fetchmany(self, size):
        assert size == 2
        self.provider.fetches += 1
        if self.current.on_fetch:
            self.current.on_fetch()
        if self.current.fetch_error:
            raise self.current.fetch_error
        # Deliberately do not slice: allows malformed provider result tests.
        return self.current.rows

    def close(self):
        self.closed = True
        if self.provider.on_cursor_close:
            self.provider.on_cursor_close()
        if self.provider.cursor_close_error:
            raise self.provider.cursor_close_error


class FakeConnection:
    def __init__(self, provider):
        self.provider = provider
        self.closed = False

    def cursor(self):
        if self.provider.cursor_error:
            raise self.provider.cursor_error
        self.provider.cursor = FakeCursor(self.provider)
        return self.provider.cursor

    def close(self):
        self.closed = True
        if self.provider.on_connection_close:
            self.provider.on_connection_close()
        if self.provider.connection_close_error:
            raise self.provider.connection_close_error


class FakeProvider:
    def __init__(self, results=None):
        self.results = full_results() if results is None else results
        self.calls = []
        self.fetches = 0
        self.connects = 0
        self.connection = self.cursor = None
        self.connect_error = self.cursor_error = None
        self.cursor_close_error = self.connection_close_error = None
        self.on_connect = self.on_cursor_close = self.on_connection_close = None

    def __call__(self, settings):
        assert settings.server_hostname == "synthetic.invalid"
        assert settings.token == "synthetic-token"
        self.connects += 1
        if self.on_connect:
            self.on_connect()
        if self.connect_error:
            raise self.connect_error
        self.connection = FakeConnection(self)
        return self.connection


@pytest.fixture
def provider():
    return FakeProvider()


@pytest.fixture
def app(settings, provider):
    return create_app(settings, connect=provider)


@pytest.fixture
def client(app):
    return app.test_client()


def post(client, body=None, **kwargs):
    kwargs.setdefault("headers", HEADERS)
    if "data" not in kwargs:
        kwargs["json"] = {} if body is None else body
    return client.post("/api/kpis", **kwargs)


def assert_error(response, code, status):
    assert response.status_code == status
    assert response.mimetype == "application/json"
    assert response.headers["Cache-Control"] == "no-store"
    body = response.get_json()
    assert set(body) == {"status", "data", "error"}
    assert body["status"] == "error" and body["data"] is None
    assert set(body["error"]) == {"code", "message", "issues"}
    assert body["error"]["code"] == code
    assert SENTINEL not in response.get_data(as_text=True)
    return body["error"]


class Clock:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value

    def advance(self, amount):
        self.value += amount


class Block:
    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()

    def __call__(self):
        self.entered.set()
        assert self.release.wait(5), "Test failed to release blocking fake"
