"""Strict public request/response vocabulary. Never echo input or exceptions."""

from datetime import date
import json
import re


ERRORS = {
    "invalid_request": (400, "Provide an empty object or two valid inclusive dates."),
    "forbidden_request": (403, "This request is not allowed at this local origin."),
    "method_not_allowed": (405, "This API accepts POST requests only."),
    "payload_too_large": (413, "Request body is too large."),
    "unsupported_media_type": (415, "Send an application/json request body."),
    "provider_failure": (502, "The warehouse could not complete the KPI request."),
    "invalid_result": (502, "The warehouse returned an unsupported KPI result."),
    "not_configured": (503, "Backend warehouse configuration is incomplete."),
    "busy": (503, "A KPI request is still running. Try again deliberately."),
    "provider_unavailable": (503, "The warehouse is currently unavailable."),
    "deadline_exceeded": (504, "The KPI request exceeded its overall deadline."),
    "internal_error": (500, "The KPI request could not be completed."),
}
MAX_END_DATE = date(9999, 12, 30)


class Failure(Exception):
    def __init__(self, code, issues=()):
        self.code = code
        self.issues = list(issues)
        super().__init__(code)


def error_payload(failure):
    status, message = ERRORS[failure.code]
    return {
        "status": "error", "data": None,
        "error": {"code": failure.code, "message": message, "issues": failure.issues},
    }, status


def issue(field, code):
    return {"field": field, "code": code}


def calendar_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("unsupported calendar date")
    return date.fromisoformat(value)


def parse_request(raw):
    def pairs(values):
        result = {}
        for key, value in values:
            if key in result:
                raise Failure("invalid_request", [issue("body", "duplicate_key")])
            result[key] = value
        return result

    def invalid_constant(_):
        raise ValueError("non-JSON constant")

    try:
        body = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=invalid_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise Failure("invalid_request", [issue("body", "invalid_json")]) from None
    if not isinstance(body, dict):
        raise Failure("invalid_request", [issue("body", "expected_object")])
    if set(body) - {"start_date", "end_date"}:
        raise Failure("invalid_request", [issue("body", "unexpected_fields")])
    if not body:
        return None
    dates, issues = {}, []
    for name in ("start_date", "end_date"):
        if name not in body:
            issues.append(issue(name, "required_date"))
            continue
        try:
            dates[name] = calendar_date(body[name])
            if name == "end_date" and dates[name] > MAX_END_DATE:
                raise ValueError("unrepresentable inclusive end")
        except ValueError:
            issues.append(issue(name, "invalid_date"))
    if not issues and dates["start_date"] > dates["end_date"]:
        issues.append(issue("end_date", "reversed_range"))
    if issues:
        raise Failure("invalid_request", issues)
    return dates
