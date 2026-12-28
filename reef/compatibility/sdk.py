"""Call the official Python SDK against the server of a case, inside the same process."""

import json
from datetime import datetime

import httpx2
import numpy
import turbopuffer
from turbopuffer.lib import vector

ADDRESS = "http://testserver"


def python_value(value, saved):
    """An argument from JSON: {"$array": list} is a NumPy array, {"$datetime": text} a datetime.

    A text "${name}" is replaced by the value saved from an earlier answer.
    """
    if isinstance(value, dict):
        if value.keys() == {"$array"}:
            return numpy.array(value["$array"], dtype=numpy.float32)
        if value.keys() == {"$datetime"}:
            return datetime.fromisoformat(value["$datetime"])
        return {name: python_value(item, saved) for name, item in value.items()}
    if isinstance(value, list):
        return [python_value(item, saved) for item in value]
    if isinstance(value, str) and value.startswith("${"):
        return saved[value[2:-1]]
    return value


def json_value(value):
    """The answer of an SDK method as JSON; the client's own timings are kept."""
    if isinstance(value, list):
        return [json_value(item) for item in value]
    if isinstance(value, dict):
        return {name: json_value(item) for name, item in value.items()}
    return value.to_dict(mode="json") if hasattr(value, "to_dict") else value


def exchange(response):
    """What the SDK sent, and the status and headers that it got."""
    request = response.request
    try:
        body = json.loads(request.content)
    except ValueError:
        body = None
    return {
        "method": request.method,
        "path": request.url.path,
        "headers": dict(request.headers),
        "body": body,
        "status": response.status_code,
        "answer_headers": dict(response.headers),
    }


def method_of(api, step):
    """The function that a step names: of the `client`, of the `namespace` or a helper for a `vector`."""
    owner, _, name = step["sdk"].partition(".")
    owners = {"client": api, "namespace": api.namespace(step.get("namespace", "ns")), "vector": vector}
    return getattr(owners[owner], name)


def call_directly(client, step, options, arguments, exchanges):
    def note(response):
        exchanges.append(exchange(response))

    client.event_hooks = {"request": [], "response": [note]}
    try:
        with_client = turbopuffer.Turbopuffer(http_client=client, **options)
        result = method_of(with_client, step)(**arguments)
        return list(result) if step["sdk"] == "client.namespaces" else result
    finally:
        client.event_hooks = {"request": [], "response": []}


def call_in_event_loop(client, step, options, arguments, exchanges):
    """Use AsyncTurbopuffer in the event loop that serves the application."""

    async def note(response):
        exchanges.append(exchange(response))

    async def called():
        transport = httpx2.ASGITransport(app=client.app)
        async with httpx2.AsyncClient(transport=transport, event_hooks={"response": [note]}) as http:
            result = method_of(turbopuffer.AsyncTurbopuffer(http_client=http, **options), step)(
                **arguments
            )
            if step["sdk"] == "client.namespaces":
                return [item async for item in result]
            return await result

    return client.portal.call(called)


def call(client, key, step, saved):
    """Call the method of a step; return its result as a body, and every request behind it.

    An error of the server becomes its status and body, with the name of the exception as `raised`.
    """
    options = {"api_key": key, "base_url": ADDRESS, "max_retries": 0, **step.get("client", {})}
    arguments = python_value(step.get("arguments", {}), saved)
    exchanges = []
    use = call_in_event_loop if step.get("async") else call_directly
    try:
        status, body = 200, json_value(use(client, step, options, arguments, exchanges))
    except turbopuffer.APIStatusError as error:
        status = error.status_code
        body = {**(error.body or {}), "raised": type(error).__name__}
    except turbopuffer.APIError as error:
        status, body = None, {"raised": type(error).__name__, "error": str(error)}
    return {"status": status, "headers": {}, "body": body, "requests": exchanges}
