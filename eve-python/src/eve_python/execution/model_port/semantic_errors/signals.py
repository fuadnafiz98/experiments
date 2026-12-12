"""The signals in an error's cause chain that semantic error rules match on.

Port of ``execution/model-port/semantic-errors/signals.ts`` (upstream-eve/packages/eve/src).

eve reads the fields the AI SDK and Node put on errors (``name``, ``statusCode``,
``responseBody``, ``data``, ``isRetryable``, ...). A link here is read from a dict (a JSON-shaped
error) or an exception's attributes. An exception without a ``name`` attribute is named after
its class, as a JS ``Error`` subclass is. ai-python's provider errors carry the same signals
under their own names, which are read too: ``http_context.status_code`` is the status code,
``body`` the decoded response body (eve's ``data``), ``is_retryable`` and ``error_type``/``type``.
"""

from __future__ import annotations

import json
from typing import Any, NotRequired, TypedDict

from eve_python.shared.errors import walk_cause_chain
from eve_python.shared.guards import is_object


class ErrorLink(TypedDict):
    message: str
    name: NotRequired[str]
    code: NotRequired[str]
    statusCode: NotRequired[int]
    type: NotRequired[str]
    ownType: NotRequired[str]
    hint: NotRequired[str]
    bodyMessage: NotRequired[str]
    bodies: NotRequired[list[Any]]
    responseBody: NotRequired[str]
    generationId: NotRequired[str]
    isRetryable: NotRequired[bool]
    hasRequestBody: NotRequired[bool]


class ErrorSignals(TypedDict):
    chain: list[ErrorLink]


_ABSENT = object()


def read_error_field(candidate: object, key: str) -> Any:
    """``candidate[key]`` of a JS error: a dict key or an attribute, else ``None``."""
    if isinstance(candidate, dict):
        return candidate.get(key)
    value = getattr(candidate, key, _ABSENT)
    if value is not _ABSENT:
        return value
    if isinstance(candidate, BaseException):
        return _read_exception_alias(candidate, key)
    return None


def _read_exception_alias(error: BaseException, key: str) -> Any:
    if key == "message":
        return str(error)
    if key == "name":
        return type(error).__name__
    if key == "statusCode":
        status = getattr(error, "status_code", None)
        if isinstance(status, int):
            return status
        http = getattr(error, "http_context", None)
        return getattr(http, "status_code", None)
    if key == "responseBody":
        return getattr(error, "response_body", None)
    if key == "data":
        return getattr(error, "body", None)
    if key == "isRetryable":
        return getattr(error, "is_retryable", None)
    if key == "requestBodyValues":
        return getattr(error, "request_body_values", None)
    if key == "responseHeaders":
        http = getattr(error, "http_context", None)
        response = getattr(http, "response", None)
        headers = getattr(response, "headers", None)
        return None if headers is None else dict(headers)
    return None


def _is_error_like(candidate: object) -> bool:
    return is_object(candidate) or isinstance(candidate, BaseException)


def extract_error_signals(error: object) -> ErrorSignals:
    chain: list[ErrorLink] = []
    for candidate in walk_cause_chain(error):
        if not _is_error_like(candidate):
            continue
        raw_body = read_error_field(candidate, "responseBody")
        response_body = raw_body if isinstance(raw_body, str) and len(raw_body) > 0 else None
        bodies = _read_provider_error_bodies(candidate, response_body)
        message = read_error_field(candidate, "message")
        link: ErrorLink = {"message": message if isinstance(message, str) else ""}
        name = read_error_field(candidate, "name")
        if isinstance(name, str) and len(name) > 0:
            link["name"] = name
        code = _read_error_field(candidate, bodies, "code")
        if code is not None:
            link["code"] = code
        status = read_error_field(candidate, "statusCode")
        if isinstance(status, (int, float)) and not isinstance(status, bool):
            link["statusCode"] = status  # type: ignore[typeddict-item]
        own_type = read_error_field(candidate, "type")
        if isinstance(own_type, str) and len(own_type) > 0:
            link["ownType"] = own_type
        type_ = _read_error_field(candidate, bodies, "type")
        if type_ is not None:
            link["type"] = type_
        body_message = next(
            (m for m in (_read_body_field(body, "message") for body in bodies) if m), None
        )
        if body_message is not None:
            link["bodyMessage"] = body_message
        hint = read_error_field(candidate, "hint")
        if isinstance(hint, str) and len(hint) > 0:
            link["hint"] = hint
        if len(bodies) > 0:
            link["bodies"] = bodies
        if response_body is not None:
            link["responseBody"] = response_body
        generation_id = read_error_field(candidate, "generationId")
        if isinstance(generation_id, str) and len(generation_id) > 0:
            link["generationId"] = generation_id
        if read_error_field(candidate, "isRetryable") is True:
            link["isRetryable"] = True
        if is_object(read_error_field(candidate, "requestBodyValues")):
            link["hasRequestBody"] = True
        chain.append(link)
    return {"chain": chain}


def _read_provider_error_bodies(candidate: object, response_body: str | None) -> list[Any]:
    bodies: list[Any] = []
    data = read_error_field(candidate, "data")
    if data is not None:
        bodies.append(data)
    if response_body is not None:
        try:
            bodies.append(json.loads(response_body))
        except ValueError:
            return bodies
    return bodies


def _read_error_field(candidate: object, bodies: list[Any], field: str) -> str | None:
    own = read_error_field(candidate, field)
    if isinstance(own, str) and len(own) > 0:
        return own
    for body in bodies:
        value = _read_body_field(body, field)
        if value is not None:
            return value
    return None


def _read_body_field(value: Any, field: str) -> str | None:
    if not is_object(value):
        return None
    nested_error = (
        value["error"]
        if is_object(value.get("error"))
        else value["response"]["error"]
        if is_object(value.get("response")) and is_object(value["response"].get("error"))
        else None
    )
    if nested_error is not None and isinstance(nested_error.get(field), str):
        nested: str = nested_error[field]
        return nested if len(nested) > 0 else None
    top = value.get(field)
    return top if isinstance(top, str) and len(top) > 0 else None
