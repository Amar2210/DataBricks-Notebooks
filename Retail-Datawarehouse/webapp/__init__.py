"""Local-only KPI HTTP boundary. Importing this module never reads credentials."""

import logging
import os
import time

from flask import Flask, g, render_template, request
from werkzeug.exceptions import HTTPException

from .config import ENV_FILE, Settings
from .contract import Failure, error_payload, issue, parse_request
from .execution import ExecutionOwner
from .warehouse import connector, execute_plan, quiet_provider_logs


BODY_LIMIT = 1024


def create_app(settings=None, *, connect=None, clock=time.monotonic):
    # Explicit test Settings bypass all real environment/file loading.
    settings = Settings.from_env(os.environ, env_file=ENV_FILE) if settings is None else settings
    connect = connector if connect is None else connect
    quiet_provider_logs()
    # Access logs can otherwise echo rejected URL query strings. No request or
    # exception details belong in the demo's ordinary logs.
    access_log = logging.getLogger("werkzeug")
    access_log.handlers = [logging.NullHandler()]
    access_log.propagate = False
    app = Flask(__name__)
    app.config.update(DEBUG=False, TESTING=False)
    owner = ExecutionOwner(clock)
    app.extensions["kpi_execution"] = owner

    def error_response(failure):
        payload, status = error_payload(failure)
        response = app.json.response(payload)
        response.status_code = status
        response.headers["Cache-Control"] = "no-store"
        if failure.code == "method_not_allowed":
            response.headers["Allow"] = "POST"
        return response

    @app.before_request
    def local_boundary():
        # First handler operation: a single budget, not one per DBAPI call.
        g.kpi_deadline = clock() + settings.deadline_seconds
        if request.headers.get("Host") != settings.host:
            return error_response(Failure("forbidden_request"))
        if request.path == "/api/kpis" and request.method == "POST":
            if request.headers.get("Origin") != settings.origin:
                return error_response(Failure("forbidden_request"))

    @app.after_request
    def response_policy(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self'; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        return response

    @app.get("/")
    def dashboard():
        return render_template("dashboard.html")

    @app.post("/api/kpis", provide_automatic_options=False)
    def kpis():
        try:
            if request.query_string:
                raise Failure("invalid_request", [issue("body", "query_not_allowed")])
            if request.content_length is not None and request.content_length > BODY_LIMIT:
                raise Failure("payload_too_large")
            # Cap actual bytes read, including a terminated/chunked WSGI stream;
            # do not rely solely on a declared Content-Length.
            raw = request.stream.read(BODY_LIMIT + 1)
            if len(raw) > BODY_LIMIT:
                raise Failure("payload_too_large")
            if request.mimetype != "application/json" or request.mimetype_params.get("charset", "utf-8").lower() not in ("utf-8", "utf8"):
                raise Failure("unsupported_media_type")
            parameters = parse_request(raw)
            if clock() >= g.kpi_deadline:
                raise Failure("deadline_exceeded")
            if not settings.configured:
                raise Failure("not_configured")
            encoded = owner.run(
                lambda check: execute_plan(settings, connect, parameters, check),
                g.kpi_deadline,
            )
            if clock() >= g.kpi_deadline:
                raise Failure("deadline_exceeded")
            return app.response_class(encoded, mimetype="application/json")
        except Failure as exc:
            return error_response(exc)

    @app.errorhandler(Exception)
    def safe_failure(exc):
        if isinstance(exc, HTTPException):
            if request.path == "/api/kpis":
                if exc.code == 405:
                    return error_response(Failure("method_not_allowed"))
                if exc.code == 413:
                    return error_response(Failure("payload_too_large"))
                if exc.code == 400:
                    return error_response(Failure("invalid_request", [issue("body", "invalid_json")]))
            return exc
        return error_response(Failure("internal_error"))

    return app
