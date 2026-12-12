"""The `/eve/v1` HTTP API on Starlette: a port of the routes in
`hosts/runtime/fetch-handler.ts` that phase 1 needs.

  GET  /eve/v1/health
  GET  /eve/v1/info
  POST /eve/v1/session                    create a session, with a first message
  POST /eve/v1/session/{id}               a message or answers
  POST /eve/v1/session/{id}/cancel        cancel the running turn
  GET  /eve/v1/session/{id}/stream        NDJSON: startIndex, follow, includeTailIndex

Request parsing, response bodies, headers and error codes come from
`eve_python.protocol.session_http`, the port of eve's eve channel, so eve's
TypeScript client sees the same contract. A message is accepted (`202`)
once its inbox row is committed; the turn runs after the response.

Auth: `local_dev=True` admits every caller (eve's `local_dev` mode for
`eve dev`). Otherwise a bearer token from `EVE_API_TOKEN` is required.
The auth walk, verifiers and principals are roadmap 3.13.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from eve_python.actor.actor import Actor
from eve_python.agent.info import agent_info
from eve_python.agent.spec import Agent
from eve_python.protocol import session_http as H
from eve_python.runtime.stream import read_stream
from eve_python.store.port import Delivery, Store


def _err(e: H.HttpError) -> JSONResponse:
    return JSONResponse(e.body, status_code=e.status, headers=dict(e.headers))


async def _body(request: Request) -> dict[str, Any] | H.HttpError:
    raw = (await request.body()).decode() or "{}"
    return H.parse_optional_json(raw)


def create_app(
    store: Store, agent: Agent, *, local_dev: bool = False, actor: Actor | None = None
) -> Starlette:
    actor = actor or Actor(store, agent)
    token = os.environ.get("EVE_API_TOKEN")
    if not local_dev and not token:
        raise RuntimeError("Set EVE_API_TOKEN, or serve with local_dev=True for development.")

    def authorized(request: Request) -> bool:
        if local_dev:
            return True
        got = request.headers.get("authorization", "")
        return bool(token) and secrets.compare_digest(got, f"Bearer {token}")

    async def health(request: Request) -> Response:
        # No auth: eve's health route is public (http-contract.md, section 2).
        return JSONResponse({"ok": True, "status": "ready", "workflowId": actor.worker_id})

    async def info(request: Request) -> Response:
        if not authorized(request):
            return _err(H.unauthorized_error())
        return JSONResponse(agent_info(agent, development=local_dev))

    async def create(request: Request) -> Response:
        if not authorized(request):
            return _err(H.unauthorized_error())
        payload = await _body(request)
        if isinstance(payload, H.HttpError):
            return _err(payload)
        parsed = H.parse_create_body(payload)
        if isinstance(parsed, H.HttpError):
            return _err(parsed)
        op = parsed.get("operationId")
        if op:
            # Idempotent create: a retry with the same operationId names the same
            # session and delivery, so it is a duplicate, not a second turn.
            digest = hashlib.sha256(f"create:{op}".encode()).hexdigest()
            sid, delivery_id = f"s_{digest[:32]}", f"d_{digest[32:64]}"
        else:
            sid, delivery_id = f"s_{uuid.uuid4().hex}", f"d_{uuid.uuid4().hex}"
        if parsed.get("message") is None:
            # A message-free create: the session exists, idle, until its first send.
            await actor.create(sid)
            return JSONResponse(
                H.created_session_body(sid),
                status_code=202,
                headers=H.delivery_response_headers(sid),
            )
        await actor.accept(
            sid,
            Delivery(delivery_id, "message", {"message": parsed["message"]}, turn_policy="steer"),
        )
        return JSONResponse(
            H.created_session_body(sid, delivery_id=delivery_id),
            status_code=202,
            headers=H.delivery_response_headers(sid),
        )

    async def send(request: Request) -> Response:
        if not authorized(request):
            return _err(H.unauthorized_error())
        sid = request.path_params["sid"]
        payload = await _body(request)
        if isinstance(payload, H.HttpError):
            return _err(payload)
        parsed = H.parse_session_message_body(payload)
        if isinstance(parsed, H.HttpError):
            return _err(parsed)
        if await store.info(sid) is None:
            return _err(H.SESSION_NOT_FOUND)
        delivery_id = parsed.get("idempotencyKey") or f"d_{uuid.uuid4().hex}"
        if parsed.get("answers") is not None:
            d = Delivery(delivery_id, "answers", {"answers": parsed["answers"]})
        else:
            d = Delivery(
                delivery_id,
                "message",
                {"message": parsed["message"]},
                turn_policy=parsed.get("turnPolicy") or "steer",
            )
        res = await actor.accept(sid, d, create=False)
        if not res["accepted"]:
            return _err(H.session_not_active_error())
        return JSONResponse(
            H.delivery_body(sid, delivery_id),
            status_code=202,
            headers=H.delivery_response_headers(sid),
        )

    async def cancel(request: Request) -> Response:
        if not authorized(request):
            return _err(H.unauthorized_error())
        sid = request.path_params["sid"]
        payload = await _body(request)
        if isinstance(payload, H.HttpError):
            return _err(payload)
        parsed = H.parse_cancel_turn_body(payload)
        if isinstance(parsed, H.HttpError):
            return _err(parsed)
        if await store.info(sid) is None:
            return _err(H.SESSION_NOT_FOUND)
        delivery_id = f"c_{uuid.uuid4().hex}"
        res = await actor.accept(sid, Delivery(delivery_id, "cancel", dict(parsed)), create=False)
        if not res["accepted"]:
            return _err(H.session_not_active_error())
        return JSONResponse(
            H.delivery_body(sid, delivery_id),
            status_code=202,
            headers=H.delivery_response_headers(sid),
        )

    async def stream(request: Request) -> Response:
        if not authorized(request):
            return _err(H.unauthorized_error())
        sid = request.path_params["sid"]
        q = H.parse_stream_query(dict(request.query_params))
        if isinstance(q, H.HttpError):
            return _err(q)
        info_ = await store.info(sid)
        if info_ is None:
            return _err(H.SESSION_NOT_FOUND)
        tail = info_.next_line - 1
        start = q.first_line(tail) if q.needs_tail or q.start_index is not None else 0
        limit = q.line_limit(tail)

        async def body() -> AsyncIterator[bytes]:
            async for rec in read_stream(
                store,
                actor.bus,
                sid,
                start=start,
                follow=q.follow and limit is None,
                limit=limit,
                heartbeat_s=H.SESSION_STREAM_HEARTBEAT_MS / 1000,
                read_lease_s=H.SESSION_STREAM_LEASE_MS / 1000,
            ):
                yield (rec + "\n").encode()

        headers = H.stream_response_headers(sid, tail if q.include_tail_index else None)
        return StreamingResponse(body(), headers=headers)

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        await store.open()
        await store.migrate()
        await actor.start()
        try:
            yield
        finally:
            await actor.stop()
            await store.close()

    app = Starlette(
        routes=[
            Route("/eve/v1/health", health, methods=["GET"]),
            Route("/eve/v1/info", info, methods=["GET"]),
            Route("/eve/v1/session", create, methods=["POST"]),
            Route("/eve/v1/session/{sid}", send, methods=["POST"]),
            Route("/eve/v1/session/{sid}/cancel", cancel, methods=["POST"]),
            Route("/eve/v1/session/{sid}/stream", stream, methods=["GET"]),
        ],
        lifespan=lifespan,
    )
    app.state.actor = actor
    return app


__all__ = ["create_app", "json"]
