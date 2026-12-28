"""Use the typed client where the fixture corresponds to a Python method."""

import inspect
import json
import re

import turbopuffer

from compatibility import runner


def typed(client, step, saved, url):
    path = runner.filled_in(step["path"], saved)
    match = re.fullmatch(r"/v(1|2)/namespaces/([A-Za-z0-9._-]+)(/.*)?", path)
    if not match or not isinstance(step.get("body", {}), dict):
        return
    version, name, route = match.groups()
    verb = step["method"]
    params = json.loads(runner.filled_in(json.dumps(runner.expanded(step.get("body", {}))), saved))
    call = {
        ("2", "POST", None): "write",
        ("2", "DELETE", None): "delete_all",
        ("2", "POST", "/query"): "multi_query" if "queries" in params else "query",
        ("2", "POST", "/explain_query"): "explain_query",
        ("2", "GET", "/metadata"): "metadata",
        ("1", "PATCH", "/metadata"): "update_metadata",
        ("1", "GET", "/schema"): "schema",
        ("1", "GET", "/hint_cache_warm"): "hint_cache_warm",
        ("1", "POST", "/_debug/recall"): "recall",
    }.get((version, verb, route))
    if not call:
        return
    api = turbopuffer.Turbopuffer(
        api_key=step.get("role", runner.ADMIN_KEY), http_client=client, base_url=url, max_retries=0
    )
    method = getattr(api.namespace(name), call)
    extra = {k: params.pop(k) for k in list(params) if k not in inspect.signature(method).parameters}
    if extra:
        params["extra_body"] = extra
    if step.get("headers"):
        params["extra_headers"] = step["headers"]
    try:
        inspect.signature(method).bind(**params)
    except TypeError:
        return
    responses = []
    old = client.event_hooks
    client.event_hooks = {"request": [], "response": [responses.append]}
    try:
        try:
            method(**params)
        except turbopuffer.APIStatusError:
            pass
        except (ValueError, TypeError, turbopuffer.APIError):
            if not responses:
                return
            call += " (decode failed)"
    finally:
        client.event_hooks = old
    if not responses:
        raise RuntimeError("No exchange")
    reply = responses[-1]
    result = {"status": reply.status_code, "headers": dict(reply.headers), "body": reply.json()}
    return "typed." + call + (" + extra_body" if extra else ""), result
