"""HTTP client for the operator's embedding and reranking providers, and the memory of their vectors.

One `Client` per task posts JSON to `REEF_<task>_URL`, or to the endpoint of the model, over connections
that are kept open, repeats requests that failed for a passing reason, and turns every failure into a
`ModelUnavailable`. The URL, the authorization and the proxy are server-side configuration, never
request fields.

All pauses of a query's request together stay below MAX_QUERY_PAUSE, so that a query does not hold
up others for long. A connection idle for IDLE_SECONDS is not used again, as a firewall may have
dropped it silently. Values shorter than MIN_SECRET_CHARACTERS are hidden only after their name,
since elsewhere the same characters are most often not a secret.
"""

import html
import http.client
import itertools
import json
import logging
import math
import os
import re
import ssl
import time
from array import array
from base64 import b64encode
from collections import OrderedDict
from concurrent.futures import Future
from contextlib import suppress
from threading import Lock
from typing import NamedTuple
from urllib import request
from urllib.parse import SplitResult, quote, quote_plus, unquote, unquote_plus, urlsplit

from . import deadline
from .config import env_int

logger = logging.getLogger(__name__)

PROXY_VARIABLE = "REEF_MODEL_PROXY"
MAX_RESPONSE_BYTES = 32 * 1024 * 1024
READ_BYTES = 64 * 1024
MAX_ERROR_BYTES = 4096
ERROR_SECONDS = 1
MAX_ERROR_CHARACTERS = 300
FIRST_PAUSE = 0.2
MAX_QUERY_PAUSE = 0.7
TIMEOUT_RETRY_AFTER = 1
IDLE_SECONDS = 30
HIDDEN = "[secret]"
MIN_SECRET_CHARACTERS = 6
_QUOTES = r"""(?:[\\"']|&(?:quot|\#3[49]);)*"""
_SECRET_NAMES = (
    r"(?:authorization|api[-_]?key|x-[\w-]{0,40}(?:key|token)|"
    r"(?:access|auth|refresh|id|session|security)[-_]?token|(?:access|private|secret)[-_]?key|"
    r"secret|passw(?:or)?d|credential|signature)"
)
_SECRET_PLACES = (
    (
        re.compile(
            rf"""((?:{_SECRET_NAMES}{_QUOTES}\s*[:=]|["']token\\*["']\s*:)\s*(\\*["']))"""
            r"""(?!(?:bearer|basic|token|key|apikey)\s)(?:(?!\2).){1,1000}""",
            re.IGNORECASE,
        ),
        rf"\1{HIDDEN}",
    ),
    (
        re.compile(
            rf"""({_SECRET_NAMES}{_QUOTES}\s*[:=]\s*{_QUOTES}"""
            r"""(?:(?:bearer|basic|token|key|apikey)\s+)?)[^\s"'\\,;&}]+""",
            re.IGNORECASE,
        ),
        rf"\1{HIDDEN}",
    ),
    (re.compile(rf"""(\bcookie{_QUOTES}\s*[:=]\s*{_QUOTES})[^\r\n"'\\]+""", re.I), rf"\1{HIDDEN}"),
    (re.compile(r"(\bbearer\s+)(?:(?=\S*\d)\S{6,}|\S{16,})", re.IGNORECASE), rf"\1{HIDDEN}"),
    (
        re.compile(r"(\b[a-z][a-z0-9+.-]{0,20}:(?://|(?:\\/){2}))[^\s/?#\"'<>]+@", re.IGNORECASE),
        rf"\1{HIDDEN}@",
    ),
    (re.compile(r"""([?&][^\s?&=#"'<>]+=)[^\s&#"'<>\\]+"""), rf"\1{HIDDEN}"),
    (
        re.compile(
            r"\b(?:[spr]k[-_][\w-]{16,}|hf_\w{16,}|gh[a-z]_\w{20,}|github_pat_\w{20,}|"
            r"xox[a-z]-[\w-]{10,}|AIza[\w-]{30,}|A[KS]IA[A-Z0-9]{12,}|eyJ[\w-]{10,}(?:\.[\w-]+){0,4})"
        ),
        HIDDEN,
    ),
)
_PATH_KEY = re.compile(r"(?=.*[0-9])(?=.*[A-Za-z])[\w.~%+=-]{16,}")
ENTRY_BYTES = 300
_LENGTH = r"\b(?:context|tokens|(?:sequence|input|prompt|model)[ _]length)"
_TOO_LONG = re.compile(
    r"exceed_context|too many tokens|too large to process|"
    r"(?:input|prompt|text|sequence|document|query)s? (?:is |are )?too long|"
    rf"(?:exceed\w*|max\w*|(?:longer|larger|more|less|fewer) than)\b.{{0,80}}?{_LENGTH}|"
    rf"{_LENGTH}.{{0,80}}?\bexceed",
    re.IGNORECASE | re.DOTALL,
)
_NAMES_INPUT = re.compile(r"input|prompt|tokens", re.IGNORECASE)
_TOKEN_COUNT = re.compile(r"\b([1-9]\d*) (?:\w+ )?tokens")


class ModelUnavailable(RuntimeError):
    """A provider failed; `headers` go onto the response that reports it."""

    def __init__(self, message, headers=None):
        super().__init__(message)
        self.headers = headers or {}


class ModelTimeout(ModelUnavailable):
    """A provider did not answer within the time limit."""

    status = 504

    def __init__(self, message):
        super().__init__(message, {"Retry-After": str(TIMEOUT_RETRY_AFTER)})


class ModelInputTooLong(ModelUnavailable):
    """A provider refused a request because a text in it has too many tokens.

    `tokens` and `limit` are the two counts that the provider names, or None. Without `lasting` the
    server only lacked room for all that it was working on, so the same text may pass alone or later.
    """

    def __init__(self, message, headers, text, lasting):
        super().__init__(message, headers)
        counts = [int(count) for count in _TOKEN_COUNT.findall(text)]
        self.tokens, self.limit = (max(counts), min(counts)) if len(counts) > 1 else (None, None)
        self.lasting = lasting


class ModelRateLimited(ModelUnavailable):
    def __init__(self, retry_after):
        super().__init__(
            "We've been rate limited by our model provider, try again soon. "
            "If this keeps happening, please contact support."
        )
        self.retry_after = retry_after


def _proxy_url(value):
    """The parts of a proxy address. Only plain HTTP proxies are supported (they tunnel HTTPS)."""
    try:
        parts = urlsplit(value if "://" in value else "http://" + value)
        usable = parts.scheme == "http" and parts.hostname and parts.port != 0
    except ValueError:
        usable = False
    if not usable:
        raise ValueError(f"{PROXY_VARIABLE} must lead to a proxy of the form http://host:port")
    return parts


def proxy_for(scheme, host):
    """The proxy to use for a provider (None: connect directly), from REEF_MODEL_PROXY."""
    setting = os.getenv(PROXY_VARIABLE, "").strip()
    if not setting:
        return None
    if setting != "env":
        return _proxy_url(setting)
    proxies = request.getproxies_environment()
    address = proxies.get(scheme) or proxies.get("all")
    if not address or request.proxy_bypass_environment(host, proxies):
        return None
    return _proxy_url(address)


def cache_bytes():
    """Size limit of the vector memory; 0 turns it off."""
    return env_int("REEF_EMBED_CACHE_BYTES", 64 * 1024 * 1024)


def _retries():
    return env_int("REEF_MODEL_RETRIES", 2)


def _error_detail():
    return env_int("REEF_MODEL_ERROR_DETAIL", 0)


class Endpoint(NamedTuple):
    """The address of a provider and the bearer token for it, if it needs one."""

    url: str
    token: str | None = None


class _Target(NamedTuple):
    """Where a connection leads; equal targets can share kept connections."""

    scheme: str
    host: str
    port: int
    proxy: SplitResult | None

    def connect(self):
        """A new connection object; it connects with its first request."""
        kind = http.client.HTTPSConnection if self.scheme == "https" else http.client.HTTPConnection
        if self.proxy is None:
            return kind(self.host, self.port)
        connection = kind(self.proxy.hostname, self.proxy.port or 80)
        if self.scheme == "https":
            connection.set_tunnel(self.host, self.port, self.proxy_headers())
        return connection

    def proxy_headers(self):
        if self.proxy is None or self.proxy.username is None:
            return {}
        user = f"{unquote(self.proxy.username)}:{unquote(self.proxy.password or '')}"
        return {"Proxy-Authorization": "Basic " + b64encode(user.encode()).decode()}


class Client:
    """Posts JSON to the provider of one task; may be used from several threads at once."""

    def __init__(self, task, name):
        self.task = task
        self.name = name
        self._lock = Lock()
        self._idle = []

    def endpoint(self):
        """The endpoint of the models that have none of their own."""
        url = os.environ.get(f"REEF_{self.task}_URL", "")
        return Endpoint(url, os.environ.get(f"REEF_{self.task}_TOKEN"))

    def timeout(self):
        """Seconds that one request, with its repeats, may take."""
        return env_int(f"REEF_{self.task}_TIMEOUT_SECONDS", 15, 1)

    def time_limit(self):
        """The monotonic time at which a request started now ends, at the latest with its query.

        A query whose time is already over raises QueryTimeout, as it did not wait for the provider.
        """
        deadline.check()
        limit = time.monotonic() + self.timeout()
        query_limit = deadline._deadline.get()
        return limit if query_limit is None else min(limit, query_limit)

    def timed_out(self):
        """The error for a request that reached its time limit, be it its own or that of its query."""
        with suppress(deadline.QueryTimeout):
            deadline.check()
        return ModelTimeout(f"Model request failed: the {self.name} provider did not answer in time")

    def post(self, data, endpoint=None):
        """Send `data` and return the decoded JSON answer, repeating what failed for a passing reason.

        A refusal because of the length of several texts is not repeated, as the caller can divide them.
        The error may hold the token, so only its type is logged.
        """
        endpoint = endpoint or self.endpoint()
        several = len(data.get("documents", data.get("input", ()))) > 1
        body = json.dumps(data).encode()
        limit = self.time_limit()
        retries = _retries()
        pauses_left = MAX_QUERY_PAUSE if deadline.active() else math.inf
        for attempt in itertools.count():
            after = cause = None
            passing = True
            try:
                status, headers, raw = self._exchange(body, limit, endpoint)
            except TimeoutError as exc:
                logger.warning("%s provider: %s", self.name, str(exc) or "timed out")
                failure, cause = self.timed_out(), exc
            except (OSError, http.client.HTTPException) as exc:
                logger.warning(
                    "%s provider: %s: %s",
                    self.name,
                    type(exc).__name__,
                    self._shown(str(exc), endpoint),
                )
                failure = ModelUnavailable(
                    f"Model request failed: the connection to the {self.name} provider failed"
                )
                cause = exc
            except ValueError as exc:
                logger.warning("%s provider: request not sent (%s)", self.name, type(exc).__name__)
                raise ModelUnavailable("Model request failed") from exc
            else:
                if 200 <= status < 300:
                    return self._decoded(raw)
                after = _seconds(headers.get("Retry-After", ""))
                passing = status == 429 or status >= 500
                failure = self._refusal(status, after, raw, endpoint)
                if isinstance(failure, ModelInputTooLong):
                    passing = not (failure.lasting or several)
            pause = FIRST_PAUSE * 2**attempt if after is None else int(after)
            pauses_left -= pause
            if not passing or attempt >= retries or pauses_left < 0 or time.monotonic() + pause >= limit:
                raise failure from cause
            time.sleep(pause)
            deadline.check()

    def _decoded(self, raw):
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ModelUnavailable("Model response too large")
        try:
            return json.loads(raw)
        except (ValueError, RecursionError) as exc:
            logger.warning("%s provider: the answer is not valid JSON", self.name)
            raise ModelUnavailable("Model request failed") from exc

    def _refusal(self, status, retry_after, raw, endpoint=None):
        """Log an answer other than 2xx and return the error for it.

        A text that is too long is no fault of the provider, and the caller sends it again shorter.
        """
        reason = raw.decode(errors="replace")
        text = self._shown(reason, endpoint)
        too_long = status == 413 or (status in (400, 422) or status >= 500) and _TOO_LONG.search(reason)
        level = logging.INFO if too_long else logging.WARNING
        logger.log(level, "%s provider answered %d: %s", self.name, status, text)
        if status == 429:
            return ModelRateLimited(retry_after)
        message = f"Model request failed: the {self.name} provider answered {status}"
        if text and _error_detail():
            message += f": {text}"
        headers = {"x-should-retry": "false"} if 400 <= status < 500 else None
        if too_long:
            lasting = status < 500 or _NAMES_INPUT.search(reason) is not None
            return ModelInputTooLong(message, headers, reason, lasting)
        return ModelUnavailable(message, headers)

    def _shown(self, text, endpoint=None):
        """The beginning of a provider's text as it may be logged and shown, without secrets."""
        endpoint = endpoint or self.endpoint()
        secrets = _secrets(endpoint.token, endpoint.url)
        for secret, name in secrets:
            text = text.replace(secret, name)
        text = _without_cut_secret(text, secrets)
        for place, hidden in _SECRET_PLACES:
            text = place.sub(hidden, text)
        return _shown(text)

    def _exchange(self, body, limit, endpoint):
        """Send one request and return (status, headers, body); a refusal's body is cut short.

        A provider may close a kept connection at any time, which is no failure of its own.
        """
        parts = urlsplit(endpoint.url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("Provider URL must start with http:// or https:// and name a host")
        proxy = proxy_for(parts.scheme, parts.hostname)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        target = _Target(parts.scheme, parts.hostname, port, proxy)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        headers = {"Content-Type": "application/json", "User-Agent": "reef"}
        if endpoint.token:
            headers["Authorization"] = "Bearer " + endpoint.token
        if proxy is not None and parts.scheme == "http":
            path = f"http://{parts.netloc.rpartition('@')[2]}{path}"
            headers |= target.proxy_headers()
        while True:
            connection, kept = self._take(target)
            answered = False
            try:
                connection.timeout = _left(limit)
                if connection.sock is not None:
                    connection.sock.settimeout(connection.timeout)
                connection.request("POST", path, body, headers)
                sock = connection.sock
                sock.settimeout(_left(limit))
                response = connection.getresponse()
                answered = True
                if not 200 <= response.status < 300:
                    return response.status, response.headers, _reason(response, sock)
                raw = _read(response, sock, limit, MAX_RESPONSE_BYTES)
                if len(raw) <= MAX_RESPONSE_BYTES and not response.will_close:
                    response.close()
                    self._keep(target, connection)
                    connection = None
                return response.status, response.headers, raw
            except (ConnectionError, ssl.SSLEOFError):
                if answered or not kept:
                    raise
            finally:
                if connection is not None:
                    connection.close()

    def _take(self, target):
        """A connection to `target` for this thread alone, and whether it was used before."""
        oldest = time.monotonic() - IDLE_SECONDS
        with self._lock:
            expired = [entry for entry in self._idle if entry[2] < oldest]
            self._idle = [entry for entry in self._idle if entry[2] >= oldest]
            position = next(
                (i for i in reversed(range(len(self._idle))) if self._idle[i][0] == target), None
            )
            found = None if position is None else self._idle.pop(position)[1]
        for _, connection, _ in expired:
            connection.close()
        return (target.connect(), False) if found is None else (found, True)

    def _keep(self, target, connection):
        """Keep a connection whose answer was read to its end, dropping the oldest above the limit."""
        size = env_int("REEF_EMBED_CONCURRENCY", 10, 1)
        with self._lock:
            self._idle.append((target, connection, time.monotonic()))
            dropped, self._idle = self._idle[:-size], self._idle[-size:]
        for _, old, _ in dropped:
            old.close()


def _left(limit):
    """Seconds until `limit`; raises TimeoutError when there are none."""
    seconds = limit - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("no time left")
    return seconds


def _read(response, sock, limit, size):
    """The body of a response, cut after a little more than `size` bytes, read before `limit`."""
    parts, read = [], 0
    while read <= size and not response.isclosed():
        sock.settimeout(_left(limit))
        part = response.read1(READ_BYTES)
        parts.append(part)
        read += len(part)
        if not part and response.length:
            raise http.client.IncompleteRead(b"", response.length)
    return b"".join(parts)


def _reason(response, sock):
    """The beginning of a refusal's body, or nothing when it does not arrive soon."""
    try:
        return _read(response, sock, time.monotonic() + ERROR_SECONDS, MAX_ERROR_BYTES)
    except (OSError, http.client.HTTPException):
        return b""


def _seconds(text):
    """The Retry-After value when it is a plausible number of seconds, else None."""
    return text if text.isascii() and text.isdecimal() and len(text) <= 10 else None


def _forms(secret):
    """A secret as it is, and as a URL, a JSON text, an HTML page or a header may write it."""
    plain = {secret, unquote(secret), unquote_plus(secret)}
    encoded = {encode(one) for one in plain for encode in (quote, quote_plus)}
    encoded |= {quote(one, safe="") for one in plain}
    escaped = {json.dumps(one, ensure_ascii=ascii)[1:-1] for one in plain for ascii in (True, False)}
    encoded |= {quote(one, safe="") for one in encoded}
    encoded |= {re.sub("%[0-9A-F]{2}", lambda code: code[0].lower(), one) for one in encoded}
    escaped |= {one.replace("/", "\\/") for one in escaped} | {html.escape(one) for one in plain}
    basic = {b64encode(form.encode()).decode() for one in plain for form in (one, f"{one}:", f":{one}")}
    return plain | encoded | escaped | basic | {one.rstrip("=") for one in basic}


def _without_cut_secret(text, secrets):
    """The text without the beginning of a secret at its end, where reading a refusal stopped."""
    text = text.rstrip("\ufffd")
    for size in range(max((len(secret) for secret, _ in secrets), default=0), 3, -1):
        end = text[-size:]
        if len(end) == size and any(secret.startswith(end) for secret, _ in secrets):
            return text[:-size] + HIDDEN
    return text


def _secrets(token, url):
    """(text, what to show instead) of each configured secret in each form, the longest first."""
    found = {form: "[token]" for form in _forms(token)} if token else {}
    values = []
    try:
        parts = urlsplit(url)
        values += [value for pair in parts.query.split("&") if (value := pair.partition("=")[2])]
        values += [part for part in parts.path.split("/") if _PATH_KEY.fullmatch(part)]
        proxy = proxy_for(parts.scheme, parts.hostname or "")
        for address in filter(None, (parts, proxy)):
            if address.username is not None:
                user, password = unquote(address.username), unquote(address.password or "")
                values += [address.password or "", b64encode(f"{user}:{password}".encode()).decode()]
                if not password or _PATH_KEY.fullmatch(user):
                    values.append(address.username)
    except ValueError:
        pass
    for value in values:
        if len(value) >= MIN_SECRET_CHARACTERS:
            found = dict.fromkeys(_forms(value), HIDDEN) | found
    return sorted(found.items(), key=lambda pair: -len(pair[0]))


def _shown(text):
    """The beginning of a provider's text on one line, without control characters."""
    line = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return line[:MAX_ERROR_CHARACTERS]


class VectorMemory:
    """Vectors by key, bounded by bytes, the least recently used forgotten first.

    A caller that has to ask the provider for a key claims it, so that others who need the same vector
    meanwhile wait for it instead of asking too. Each claimed key must be released.
    """

    def __init__(self):
        self._lock = Lock()
        self._vectors = OrderedDict()
        self._bytes = 0
        self._claimed = {}

    def claim(self, keys):
        """Return ({key: vector} known, {key: Future} claimed now, {key: Future} claimed by others)."""
        known, mine, others = {}, {}, {}
        with self._lock:
            for key in keys:
                if (vector := self._vectors.get(key)) is not None:
                    self._vectors.move_to_end(key)
                    known[key] = vector
                elif (future := self._claimed.get(key)) is not None:
                    others[key] = future
                else:
                    mine[key] = self._claimed[key] = Future()
        return {key: vector.tolist() for key, vector in known.items()}, mine, others

    def keep(self, vectors, limit):
        """Remember claimed vectors within `limit` bytes and hand them to waiting callers."""
        arrays = {key: array("d", vector) for key, vector in vectors.items()}
        with self._lock:
            for key, vector in arrays.items():
                if (old := self._vectors.pop(key, None)) is not None:
                    self._bytes -= _entry_bytes(old)
                self._vectors[key] = vector
                self._bytes += _entry_bytes(vector)
            while self._bytes > limit:
                self._bytes -= _entry_bytes(self._vectors.popitem(last=False)[1])
            waiting = [(self._claimed.pop(key, None), vector) for key, vector in arrays.items()]
        for future, vector in waiting:
            if future is not None:
                future.set_result(vector)

    def release(self, claimed):
        """End the caller's claims; one that got no vector passes to a waiting caller.

        A key whose vector was kept may since have been forgotten and claimed by another caller.
        """
        with self._lock:
            failed = [key for key, future in claimed.items() if self._claimed.get(key) is future]
            for key in failed:
                del self._claimed[key]
        for key in failed:
            claimed[key].set_result(None)


def _entry_bytes(vector):
    return len(vector) * vector.itemsize + ENTRY_BYTES


def check_settings():
    """Raise ValueError naming the variable when a provider setting is malformed."""
    for client in CLIENTS.values():
        client.timeout()
    _retries()
    _error_detail()
    cache_bytes()
    for scheme in ("http", "https"):
        proxy_for(scheme, "")


CLIENTS = {"EMBED": Client("EMBED", "embedding"), "RERANK": Client("RERANK", "reranking")}
MEMORY = VectorMemory()
check_settings()
