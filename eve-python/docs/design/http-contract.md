# HTTP contract: `/eve/v1`

Part of [plan v4](../plan.md); details [streaming-and-api.md](streaming-and-api.md), section 5.
Source paths are relative to `upstream-eve/packages/eve/src/`. The Python names are in
`eve_python.protocol` (`routes`, `session_http`, `lines`, `descendant_observation`).

eve has two servers for these routes, and they differ:

- the **eve channel** (`eve-channel/index.ts`, `request.ts`, `support.ts`,
  `descendant-stream.ts`). This is the default HTTP API of a deployed eve agent, and it is the
  server eve's TypeScript client is built against;
- the **fetch handler** (`hosts/runtime/fetch-handler.ts`), the handler of eve's embedded
  runtime. It is looser.

**We implement the eve channel's behaviour.** Where the fetch handler differs, it is noted as
"FH". Section 9 lists what the TypeScript client calls.

Conventions:

- Every JSON error body is `{"error": string, "ok": false}`. Some also carry `code`, `errorId`
  or more fields, as listed.
- A `500` body is `{"error": "...", "errorId": string, "ok": false}`.
- "Delivery body" means `202 {"ok": true, "sessionId", "deliveryId", "inbox"?}` with the headers
  `cache-control: no-store` and `x-eve-session-id: <sessionId>`. The `inbox` key is left out
  when it is undefined (`deliveryResponse`, `support.ts`; Python: `delivery_body`,
  `delivery_response_headers`).

## 1. Common rules

**Authentication.** The client sends `authorization: Bearer <token>`, or
`authorization: Basic <base64>` (`client/client.ts:176-189`). How the server authenticates is
pluggable. When no authenticator accepts the request, every route except `/health` answers
`401 {"code": "unauthorized", "error": "Authorization is required for this route.", "ok": false}`
with `www-authenticate: Bearer` (`channel/auth/definitions.ts:645`; Python:
`unauthorized_error()`). FH answers `401 {"error": "Unauthorized.", "ok": false}`.

**Session access.** After authentication, routes that take `:sessionId` check that the caller
may use that session (`admitToSession`). When access is denied, the route sends its
"unavailable" response:

| Route | Response when access is denied |
|---|---|
| `POST /session/:id` with an empty body (prewarm) | `200 {"ok": true, "status": "no_active_session"}`, `cache-control: no-store` |
| `POST /session/:id` with a body, and every control route | `409 session_not_active` (section 1, next block) |
| `GET /stream`, `GET /stubs` | `404 {"error": "Session not found.", "ok": false}` |
| `GET /descendants/stream` | `404 {"code": "descendant_unavailable", "error": "Descendant history is unavailable.", "ok": false}` |
| `GET /subagents/.../stream` | `404 {"error": "Subagent stream not found.", "ok": false}` |

**Session command errors.** These are raised by the session and answered by every command route
and by `/stream` (`sessionCommandErrorResponse`). Each has `cache-control: no-store`.

- `409 {"ok": false, "code": "session_not_active", "error": "The session is no longer active."}`
- `409 {"ok": false, "code": "session_not_ready", "error": "The session is not ready to accept messages yet."}`.
  The client retries a send on this code.
- `409 {"code": "session_stranded", "error": "This session is no longer available.", "ok": false, "eveVersion"?: string}`

Python: `session_not_active_error(retryable=)`, `session_stranded_error()`.

**Request bodies.** Bodies are read as text:

- an empty or whitespace-only body is `{}`;
- otherwise it must be a JSON object;
- an unparsable body gets `400 "Invalid JSON body."`;
- a non-object gets `400 "Expected a JSON object."`.

`content-type` is not checked (`parseOptionalJsonRequest`; Python: `parse_optional_json`).

Fields are checked against an allow-list. An unknown field gets
`400 "Unknown field 'x'. Accepted fields: a, b."`, or `"Unknown fields 'x', 'y'. ..."` with the
names sorted. At most 8 names are listed, followed by `" (additional unknown fields omitted)"`
when there are more (Python: `reject_unknown_fields`). A field that is present but `undefined`
cannot occur in JSON. A field that is present with the value `null` counts as present.

**`message`** is either a non-empty string or an array of 1 to 64 parts
(Python: `parse_message_field`). Each part is one of:

- `{"type": "text", "text": non-empty}`;
- `{"type": "file", "mediaType": non-empty, "data": string, "filename"?}`, where `data` is
  base64, a `data:` URL or an `http(s)` URL. It must not use the schemes `eve-url:`,
  `eve-sandbox:` or `chat-sdk-file:`.

An empty string or an empty array reads as absent. The error messages are those in
`session_http.py`.

The upload policy (media types and sizes) answers:

- `413` for a part that is too large, and `415` for a media type that is not allowed;
- the body is `{"error", "ok": false, "violations": [...]}`, where each violation is
  `{kind: "too-large", byteLength, filename, limit, mediaType}` or
  `{kind, allowedMediaTypes, filename, mediaType}`.

**`clientContext`** is a string, an array of non-empty strings, or a JSON object.
**`outputSchema`** is a JSON object. **`answers`** is a non-empty array of
`{"interactionId": string, "optionId"?: string, "text"?: string}` with no other keys
(`answer_schema`, strict). A violation gets
`400 "Expected every 'answers' entry to match the HITL response schema."`.

## 2. Health and info

### `GET /eve/v1/health` (and `HEAD`)

No auth. Returns `200 {"ok": true, "status": "ready", "workflowId": string}`, and nothing else.
The client parses this body with a **strict** schema (`client/health-schema.ts`): an extra key
fails `client.health()`, and `workflowId` must be non-empty. FH sends the same body with
`cache-control: no-store`.

### `GET /eve/v1/info`

Auth is required. The caller may read it when any of these holds:

- its auth result has `allowAgentInfo: true`;
- its `principalType` is `service`, `runtime` or `local-dev`;
- it is a local development caller.

Otherwise the route answers
`403 {"code": "info_forbidden", "error": AGENT_INFO_FORBIDDEN_MESSAGE, "ok": false}`
(Python: `routes.AGENT_INFO_FORBIDDEN_*`).

`200` returns agent-info version 5: `{"kind": "eve-agent-info", "version": 5, "agent": {...},
"tools", "skills", "channels", ...}` (`client/agent-info-types.ts`, `AgentInfoResult`). The
client ignores unknown fields and reads unknown enum values as `unrecognized`, but it rejects a
different `kind` or `version`. FH returns
`{"agentId", "agentName"?, "ok": true, "protocolVersion": 27}` instead. eve's client rejects that
body; only the TUI header uses this route.

## 3. Creating a session: `POST /eve/v1/session`

**Request:** an optional JSON body, `CreateSessionRequest` (Python: `parse_create_body`).

| Field | Type | Notes |
|---|---|---|
| `message` | message | Absent: a message-free create. Present but empty: `400 "Expected 'message' to be non-empty when provided."` |
| `clientContext`, `outputSchema` | see section 1 | Only with `message` |
| `callback` | object | Remote-agent delivery callback. Only with `message`. Validated by `remote-agent-protocol` (not ported) |
| `protocolVersion` | number | Read only with `callback`. A non-number gets `400`; a mismatch gets `409 {"code": "REMOTE_AGENT_PROTOCOL_MISMATCH", "error", "ok": false, "protocolVersion"}` |
| `operationId` | non-empty string | Idempotent create. Needs an authenticated principal: an anonymous caller gets `400 "operationId requires an authenticated principal."`. The session id is derived from the principal and `operationId`; a repeat returns the same session with `deliveryId: "delivery:<token>"` |
| `capabilities` | `{"requestInput"?: boolean}` | No other keys |
| `stubs` | tool-stub rules | Needs `allowToolStubs` on the auth result; otherwise `403 "Tool stubbing is not permitted for this caller."` |
| `forwardedPrincipal` | object | Honoured only from a trusted forwarder |
| `activityObserver` | | Accepted only together with `callback` |

`clientContext`, `callback` or `outputSchema` without `message` gets
`400 "Creating a session without a message does not accept 'clientContext', 'callback', or 'outputSchema'."`.

**Response:**
`202 {"ok": true, "sessionId", "deliveryId"?, "status"?: "accepted", "protocolVersion"?}` with
`cache-control: no-store` and `x-eve-session-id` (Python: `created_session_body`).

- `deliveryId` is present when a message started the first turn, or when `operationId` was given.
- `status: "accepted"` is present only with `callback`.
- A message-free create returns `202 {"ok": true, "sessionId"}`. FH returns `200` for that case.

A create failure returns `500 "Failed to create the session."`.

## 4. Sending to a session: `POST /eve/v1/session/:sessionId`

**An empty body, or `{}`, prewarms the session.** The response is
`{"ok": true, "status": "ready" | "accepted" | "unsupported" | "no_active_session"}` with
`cache-control: no-store`. The status code is `202` when the status is `accepted` and `200`
otherwise (Python: `prewarm_body`, `prewarm_status_code`, `PREWARM_RESPONSE_SCHEMA`). A failure
returns `500 "Failed to prewarm the session."`.

**Otherwise the body is a turn** (`SessionMessageRequest`; Python: `parse_session_message_body`).
It carries exactly one of `message` and `answers`:

- neither gets `400 "Expected a non-empty 'message' or a non-empty 'answers' array."`;
- both get `400 "'message' and 'answers' are mutually exclusive."`.

The other allowed fields are:

- `inbox` (string): an opaque key from an earlier response, sent back;
- `clientContext` and `outputSchema`;
- `turnPolicy`: `"queue"` or `"steer"`;
- `callback`, `forwardedPrincipal`;
- `idempotencyKey`: a non-empty string of at most 256 characters. The delivery id is derived
  from it, so a retry is the same delivery.

**Response:** the delivery body (`202`). Errors:

- the `409` command errors;
- `413` and `415` from the upload policy;
- `500 "Failed to send the session message."`.

The client requires a non-empty `deliveryId`. It reads `sessionId` from the body first, then
from `x-eve-session-id`.

FH differences:

- `DELETE /session/:id` ends the session (`202` delivery body);
- `multipart/form-data` uploads, which add `blobs` to the response;
- a body field `deliveryId`;
- a prewarm answers `200 {"ok": true, "status": "ready"}`.

The eve channel has none of these.

## 5. Controls

Each control route is `POST /eve/v1/session/:sessionId/<control>`. Each answers with the
delivery body (`202`), or `409 session_not_active` when access is denied, plus the command
errors from section 1.

| Route | Body (unknown fields get `400`) | Notes |
|---|---|---|
| `/cancel` | `{"turnId"?: non-empty string \| null}` | A `turnId` guards the cancel: only that turn is cancelled. Python: `parse_cancel_turn_body` |
| `/compact` | `{}` | Python: `parse_session_control_body` |
| `/clear` | `{}` | |
| `/end` | `{"reason"?: non-empty string}` | Python: `parse_reset_body` |
| `/reset` | `{"reason"?: non-empty string}` | Same as `/end` |

The `500` messages are "Failed to cancel the turn.", "Failed to compact the session.",
"Failed to clear the session context." and "Failed to end the session.".

The client accepts only `{"ok": true, "sessionId": non-empty, "deliveryId": non-empty}`, plus
extra keys, and the `sessionId` must match (`DELIVERY_RESPONSE_SCHEMA`). The older
`CancelTurnResponseSchema` (`{"ok": true, "sessionId", "status": "accepted"} | {"ok": true,
"status": "no_active_turn"}`) is ported as `CANCEL_TURN_RESPONSE_SCHEMA`, but no route returns
it.

FH sends the controls without `x-eve-session-id` and ignores unknown fields. It also has no
`/reset`.

## 6. The session stream: `GET /eve/v1/session/:sessionId/stream`

### Query parameters

Python: `parse_stream_query` and `StreamQuery`.

| Parameter | Value | Meaning |
|---|---|---|
| `startIndex` | `^-?\d+$`, a safe integer | The first line position to send. Negative counts back from the tail: start at `max(0, tail + 1 + startIndex)`. Absent means `0`. Anything else gets `400 {"error": "Expected startIndex to be an integer.", "ok": false}` |
| `follow` | `"0"` or `"false"` means false; anything else, or absent, means true | Whether to keep the response open for new lines |
| `includeTailIndex` | `"1"` or `"true"` | Send `x-eve-stream-tail-index`, and end the response after the tail line. `follow=false` implies it |

The **tail index** is the position of the last stored line, or `-1` when the stream is empty. It
is read once, when the response opens.

### Response

`200` with these headers (Python: `stream_response_headers`):

```text
content-type: application/x-ndjson; charset=utf-8
cache-control: no-store, no-transform
x-accel-buffering: no
x-eve-session-id: <sessionId>
x-eve-stream-format: ndjson
x-eve-stream-version: 27
x-eve-stream-tail-index: <tail>      only with includeTailIndex or follow=false
```

The body is NDJSON: one `JSON.stringify` record per line, each followed by `\n` (Python:
`encode_line`). The records are sent in this order (`serializeLines`, `request.ts:907`):

1. `{"$eve":"heartbeat"}`, first and immediately.
2. The lines, from the start position, in order. Each line is a commit line
   `{"at": ISO-8601, "facts": [...]}` or a progress line `{"progress": {...}}`.
3. `{"$eve":"heartbeat"}` after every 10 s without a record (`SESSION_STREAM_HEARTBEAT_MS`).
4. The response ends in one of three ways:
   - **Line limit.** With `includeTailIndex`, the limit is `max(0, tail - start + 1)` lines.
     The response ends right after the last of them, **with no end record**. A limit of `0`
     sends the first heartbeat only.
   - **Lease.** 60 s after opening (`SESSION_STREAM_LEASE_MS`), counted from the start and not
     from the last record, the server sends `{"$eve":"stream.lease-ended"}` and closes. The
     client reconnects from its cursor.
   - **Stream end.** When the session's stream is closed (the session ended) and every line has
     been sent, the server sends `{"$eve":"stream.ended"}`.

The fourth transport record, `{"$eve":"position","next": n}`, tells the client that the next
position is `n` without sending a line. The client only ever moves its cursor forward with it.
eve sends it only when it converts v26 streams. Any unknown `{"$eve": ...}` record is ignored.

Errors:

- `400`, for a bad `startIndex`;
- `404 "Session not found."`;
- `409`, the command errors;
- `410 {"code": "session_expired", "error": "Session history is no longer available.", "ok": false}`,
  with `cache-control: no-store`;
- `503 "Session stream unavailable."`.

### How the client counts positions

This is what our server must honour (`client/open-stream.ts`, `followStreamLines`):

- The client starts at its cursor `startIndex`. It sends `startIndex` only when it is not `0`,
  `includeTailIndex=1` when the read is bounded or `startIndex < 0` and it has no tail yet, and
  `follow=false` for a bounded read.
- **Every commit, progress or invalid record moves the cursor forward by one.** Transport
  records do not. A `position` record sets the cursor to `max(cursor, next)`.
- The client refuses a response that lacks `x-eve-stream-version: 27`. A bounded or negative
  read without `x-eve-stream-tail-index` is an error.
- A record with a string `type` that is not a stored line (a v26 record) makes the client fail
  with `session_version_unsupported`.
- It reconnects from its cursor:
  - on `stream.lease-ended`;
  - on a dropped connection;
  - on a status in `{404, 409, 425, 500, 502, 503, 504}`: up to 12 attempts, with backoff from
    250 ms to 5 s. A `409` that is `session_stranded` or `session_version_unsupported` is not
    retried.

  It stops on `stream.ended`. A read that sees nothing for 30 s is treated as a dropped
  connection, so the 10 s heartbeat is required.

> **Open issue for our design.** In eve's contract, a progress line is a stored line, with its own
> position (eve's own docs, `docs/concepts/sessions-runs-and-streaming.md`). The client counts it
> as one. Our plan keeps progress live and unstored (streaming-and-api.md, section 1). If the
> server sends an unstored progress record, the client's cursor moves one past the stored line
> count, and on reconnect it skips committed lines. eve's own fenced host has the same issue
> (`hosts/runtime/fenced-strategy.ts:169`). The `position` record cannot correct it, because it
> only moves the cursor forward. Either progress records must take positions in `eve_lines`
> (stored, perhaps coalesced), or the server must not send them on this route.

### Sending after a send

After `POST /session/:id` the client opens this stream at the cursor it held *before* the send,
and watches for the facts of its `deliveryId` (`delivery.admitted`, `delivery.consumed`,
`delivery.settled`). The delivery must therefore appear in lines at or after that cursor.

## 7. Descendant and subagent streams

### `GET /eve/v1/session/:sessionId/descendants/stream?children=<JSON>`

The `children` value is a JSON array of 1 to 8 hops `{"sessionId": 1-256 chars, "position":
safe integer >= 0}`, at most 4096 characters (Python: `descendant_observation`).
`startIndex`, `follow` and `includeTailIndex` work as in section 6.

The server walks the hops from `:sessionId`. For each hop, it reads the parent's line at
`position` and requires a `child.opened` fact for that `sessionId` there.

- A local child (`stream == /eve/v1/session/<child>/stream`) is followed in-process. A cycle
  answers `422 {"code": "cycle"}`.
- A remote child is proxied to its agent. When that is impossible, the server answers
  `422 {"code": "unsupported"}`.

The last hop's stream is returned as in section 6, plus the header
`x-eve-observation-key: ["local","<child>"]`. For a remote child, the header is
`JSON.stringify(["remote", parent, child, upstreamKey])`.

Errors:

- `400 "Invalid descendant path."`;
- `404`, `422` or `410` with
  `{"ok": false, "code": "descendant_unavailable" | "cycle" | "unsupported" | "session_expired", "error": "Descendant history is unavailable."}`.

Resolving the path has a 10 s deadline. FH checks the path with a different rule (`403 "Descendant
stream does not belong to this session."`) and sets the header `local:<child>`.

### `GET /eve/v1/session/:parentSessionId/subagents/:callId/:childSessionId/stream`

This route proxies a remote child's stream. It passes on `startIndex` and `includeTailIndex`.
Errors:

- `400 "Missing subagent stream coordinates."`;
- `404 "Subagent stream not found."`;
- `409 {"code": "REMOTE_AGENT_PROTOCOL_MISMATCH", ...}` for a child on an older protocol.

The path comes from `child.opened.data.stream` (Python:
`create_eve_subagent_stream_route_path`).

## 8. Other routes

| Route | Does |
|---|---|
| `GET /eve/v1/session/:id/stubs` | Needs `allowToolStubs` (else `403`). Returns `200 {"error": string \| null, "matchedRuleIds": [...]}` with `cache-control: no-store`; `404` if the session is unknown |
| `POST /eve/v1/callback/:token` | Remote-agent and durable-tool callbacks (`hosts/workflow/subagent-callback.ts`) |
| `GET`/`POST /eve/v1/connections/:name/callback/:attemptId/:token` | OAuth connection callback (Python: `parse_eve_connection_callback_route_path`). The 2-segment legacy form answers that the authorization expired |
| `GET`/`POST`/`PUT`/`PATCH`/`DELETE /.well-known/workflow/v1/webhook/:token` | Workflow webhooks |
| `GET /eve/v1/session/:id/blobs/:blobId` | FH only: uploaded attachments |
| `POST /eve/v1/dev/schedules/:scheduleId`, `/eve/v1/dev/session`, `/eve/v1/dev/runtime-artifacts` | Development only (not in the eve channel's table) |

## 9. What the TypeScript client calls

| Client call | Route and body | Expects |
|---|---|---|
| `client.health()` | `GET /health` | strict `{ok, status: "ready", workflowId}` |
| `client.info()` | `GET /info` | agent-info v5 |
| `sessions.create({message, ...})` | `POST /session` with `{message, clientContext?, outputSchema?, stubs?}` | `sessionId` (from the body or the header) and `deliveryId` |
| `sessions.create()` with no message | `POST /session` with no body, or `{stubs}` | `sessionId` |
| `session.send()` / `session.respond()` | `POST /session/:id` with `{message \| answers, turnPolicy? (follow-ups with a message only), clientContext?, outputSchema?, inbox?}` | the delivery body; it stores `inbox` and retries `session_not_ready` |
| `session.prewarm()` | `POST /session/:id` with no body | `PREWARM_RESPONSE_SCHEMA` |
| `session.cancel({turnId})` | `POST /cancel` with `{turnId}`; `{}` when `turnId` is undefined | `DELIVERY_RESPONSE_SCHEMA` and the same `sessionId` |
| `session.clear()`, `session.compact()` | `POST /clear`, `POST /compact` with `{}` | as above |
| `session.end({reason})` | `POST /end` with `{reason}`, or `{}` | as above |
| `session.stream()`, `snapshot()`, a delivery's events | `GET /stream` | section 6 |
| `AgentSession` (subagents) | `GET /descendants/stream` | section 7 |

The client never calls `/reset`, the subagent proxy route, the callbacks or the webhooks.
`/stubs` is called by eve's evals (`evals/session-manager.ts`), not by the client. File bytes
are sent as base64 `data:` URLs inside `message` parts; the client never uses multipart.
