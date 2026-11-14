import io
import json

import pytest
from werkzeug.test import EnvironBuilder

from webapp import create_app
from webapp.config import Settings
from webapp.contract import ERRORS
from conftest import CUSTOM, HEADERS, ORIGIN, SENTINEL, assert_error, post


def test_page_without_configuration_and_no_sql(provider):
    app = create_app(Settings(), connect=provider)
    client = app.test_client()
    response = client.get("/", headers=HEADERS)
    assert response.status_code == 200
    assert response.content_type == "text/html; charset=utf-8"
    for title in ("Revenue", "Orders", "AOV", "Unique Customers"):
        assert title in response.text
    assert "Genie" not in response.text
    assert provider.connects == 0
    assert_error(post(client), "not_configured", 503)
    assert provider.connects == 0
    assert app.debug is False


@pytest.mark.parametrize("method", ["GET", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
def test_api_methods(client, provider, method):
    response = client.open("/api/kpis", method=method, headers=HEADERS)
    assert response.status_code == 405
    assert response.headers["Allow"] == "POST"
    assert "Access-Control-Allow-Origin" not in response.headers
    assert response.headers["Cache-Control"] == "no-store"
    if method != "HEAD":
        assert_error(response, "method_not_allowed", 405)
    assert provider.connects == 0


@pytest.mark.parametrize("host", ["localhost:5000", "127.0.0.1", "127.0.0.1:5001", "[::1]:5000", "evil.invalid:5000", "127.0.0.1:5000.evil.invalid"])
@pytest.mark.parametrize("path,method", [("/", "GET"), ("/api/kpis", "POST"), ("/static/dashboard.js", "GET")])
def test_exact_host(client, provider, host, path, method):
    response = client.open(path, method=method, headers={"Host": host, "Origin": ORIGIN}, json={})
    assert_error(response, "forbidden_request", 403)
    assert provider.connects == 0


@pytest.mark.parametrize("origin", [None, "null", "http://localhost:5000", "http://127.0.0.1:5001", "http://127.0.0.1:5000/", "https://127.0.0.1:5000", "http://evil.invalid"])
def test_exact_origin(client, provider, origin):
    headers = {"Host": HEADERS["Host"]}
    if origin is not None:
        headers["Origin"] = origin
    assert_error(post(client, headers=headers), "forbidden_request", 403)
    assert provider.connects == 0


def test_deliberately_configured_loopback(settings, provider):
    configured = Settings(settings.server_hostname, settings.http_path, settings.token, "http://localhost:5234")
    app = create_app(configured, connect=provider)
    client = app.test_client()
    assert client.get("/", headers={"Host": "localhost:5234"}).status_code == 200
    assert_error(post(client), "forbidden_request", 403)
    response = post(client, headers={"Host": "localhost:5234", "Origin": "http://localhost:5234"})
    assert response.status_code == 200


@pytest.mark.parametrize("raw,issue", [
    (b"", ("body", "invalid_json")),
    (b"{", ("body", "invalid_json")),
    (b"\xff", ("body", "invalid_json")),
    (b'{} trailing', ("body", "invalid_json")),
    (b'\xef\xbb\xbf{}', ("body", "invalid_json")),
    (b'{"start_date":NaN,"end_date":"2020-01-01"}', ("body", "invalid_json")),
    (b'null', ("body", "expected_object")),
    (b'[]', ("body", "expected_object")),
    (b'false', ("body", "expected_object")),
    (b'42', ("body", "expected_object")),
    (b'"{}"', ("body", "expected_object")),
    (b'{"start_date":"2020-01-01","start_date":"2020-02-01"}', ("body", "duplicate_key")),
    (b'{"start_date":"2020-01-01","\\u0073tart_date":"2020-02-01"}', ("body", "duplicate_key")),
    (b'{"sql":"select 1"}', ("body", "unexpected_fields")),
    (b'{"token":"SYNTHETIC-PRIVATE-DETAIL-never-publish"}', ("body", "unexpected_fields")),
])
def test_invalid_json_and_shape(client, provider, raw, issue):
    error = assert_error(post(client, data=raw, content_type="application/json"), "invalid_request", 400)
    assert error["issues"] == [{"field": issue[0], "code": issue[1]}]
    assert provider.connects == 0


@pytest.mark.parametrize("field", ["sql", "server_hostname", "http_path", "token", "workspace", "mode"])
def test_unknown_fields_never_echoed(client, provider, field):
    error = assert_error(post(client, {**CUSTOM, field: SENTINEL}), "invalid_request", 400)
    assert error["issues"] == [{"field": "body", "code": "unexpected_fields"}]
    assert field not in json.dumps(error)
    assert provider.connects == 0


@pytest.mark.parametrize("value", [None, 20200401, True, [], {}, "", "2020-4-01", "020-04-01", "02020-04-01", "2020-04-1", "2020-04-01 ", " 2020-04-01", "2020-04-01T00:00:00Z", "2020-04-01+00:00", "2020-02-30", "2019-02-29", "0000-01-01", "１０００-01-01", "<script>alert(1)</script>"])
@pytest.mark.parametrize("field", ["start_date", "end_date"])
def test_invalid_dates(client, provider, value, field):
    error = assert_error(post(client, {**CUSTOM, field: value}), "invalid_request", 400)
    assert error["issues"] == [{"field": field, "code": "invalid_date"}]
    assert provider.connects == 0


@pytest.mark.parametrize("missing", ["start_date", "end_date"])
def test_both_or_neither(client, provider, missing):
    body = {k: v for k, v in CUSTOM.items() if k != missing}
    error = assert_error(post(client, body), "invalid_request", 400)
    assert error["issues"] == [{"field": missing, "code": "required_date"}]
    assert provider.connects == 0


def test_reversed_and_unrepresentable_end(client, provider):
    error = assert_error(post(client, {"start_date": "2020-04-30", "end_date": "2020-04-01"}), "invalid_request", 400)
    assert error["issues"] == [{"field": "end_date", "code": "reversed_range"}]
    error = assert_error(post(client, {"start_date": "9999-12-30", "end_date": "9999-12-31"}), "invalid_request", 400)
    assert error["issues"] == [{"field": "end_date", "code": "invalid_date"}]
    assert provider.connects == 0


@pytest.mark.parametrize("media", [None, "text/plain", "application/x-www-form-urlencoded", "application/problem+json", "application/json; charset=latin-1"])
def test_media_type(client, provider, media):
    assert_error(post(client, data=b"{}", content_type=media), "unsupported_media_type", 415)
    assert provider.connects == 0


def test_query_rejected_before_configuration_or_capacity(client, provider):
    response = client.post("/api/kpis?token=" + SENTINEL, headers=HEADERS, json={})
    error = assert_error(response, "invalid_request", 400)
    assert error["issues"] == [{"field": "body", "code": "query_not_allowed"}]
    assert provider.connects == 0


@pytest.mark.parametrize("chunked,declared", [(False, 1025), (True, None), (True, 2)])
def test_actual_body_limit(client, provider, chunked, declared):
    raw = b" " * 1023 + b"{}"
    builder = EnvironBuilder(path="/api/kpis", method="POST", headers=HEADERS, content_type="application/json")
    environ = builder.get_environ()
    environ["wsgi.input"] = io.BytesIO(raw)
    if declared is None:
        environ.pop("CONTENT_LENGTH", None)
    else:
        environ["CONTENT_LENGTH"] = str(declared)
    if chunked:
        environ["wsgi.input_terminated"] = True
    assert_error(client.open(environ), "payload_too_large", 413)
    assert provider.connects == 0


def test_exact_1024_bytes_accepted(client):
    response = post(client, data=b" " * 1022 + b"{}", content_type="application/json; charset=UTF-8")
    assert response.status_code == 200


def test_byte_not_character_limit(client, provider):
    raw = ('{"sql":"' + "é" * 510 + '"}').encode("utf-8")
    assert len(raw) > 1024
    assert_error(post(client, data=raw, content_type="application/json"), "payload_too_large", 413)
    assert provider.connects == 0


@pytest.mark.parametrize("field,value", [("server_hostname", "https://synthetic.invalid"), ("server_hostname", "synthetic.invalid:443"), ("http_path", "/bad"), ("http_path", "/sql/1.0/warehouses/test?secret=x"), ("token", ""), ("token", "bad\ntoken")])
def test_bad_configuration(field, value, settings, provider):
    from dataclasses import replace
    client = create_app(replace(settings, **{field: value}), connect=provider).test_client()
    assert_error(post(client), "not_configured", 503)
    assert provider.connects == 0


def test_fixed_error_messages(client, provider):
    provider.connect_error = RuntimeError(SENTINEL)
    response = post(client)
    error = assert_error(response, "provider_failure", 502)
    assert error["message"] == ERRORS["provider_failure"][1]
    assert error["issues"] == []


def test_internal_errors_are_sanitized(client, monkeypatch):
    import webapp
    monkeypatch.setattr(webapp, "parse_request", lambda raw: (_ for _ in ()).throw(RuntimeError(SENTINEL)))
    assert_error(post(client), "internal_error", 500)


def test_no_cors_and_safe_headers(client):
    response = post(client)
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert not any(header.lower().startswith("access-control-") for header in response.headers.keys())
