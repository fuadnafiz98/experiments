"""HTTP client for the operator's embedding and reranking providers, and the memory of their vectors.

One `Client` per task posts JSON to `REEF_<task>_URL` over connections that are kept open, repeats
requests that failed for a passing reason, and turns every failure into a `ModelUnavailable`. The URL,
the authorization and the proxy are server-side configuration, never request fields.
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
# How much of a refusal is read and how long that may take, and how many characters of it are logged and may be shown.
MAX_ERROR_BYTES = 4096
ERROR_SECONDS = 1
MAX_ERROR_CHARACTERS = 300
# Seconds before the first repeat when the provider names none; doubles with every further repeat.
FIRST_PAUSE = 0.2
# A query holds an execution slot while it pauses, and other queries wait only 0.8 s for one. So all
# pauses of one provider request of a query together stay below this many seconds; a longer
# Retry-After goes to the client at once.
MAX_QUERY_PAUSE = 0.7
# Seconds a client should wait after a provider timeout.
TIMEOUT_RETRY_AFTER = 1
# An idle connection is not used again after this many seconds: a firewall or load balancer on the way
# may have forgotten it without telling, and a request sent over it would wait for its time limit.
IDLE_SECONDS = 30
# What stands for a secret in a provider's text.
HIDDEN = "[secret]"
# Shorter values of the provider URL's query, such as a version, are hidden only where they follow
# their name: elsewhere the same characters are most often not a secret.
MIN_SECRET_CHARACTERS = 6
# Quotes around a name or value, as JSON, JSON within JSON and HTML write them.
_QUOTES = r"""(?:[\\"']|&(?:quot|\#3[49]);)*"""
# The names of fields that hold a secret.
_SECRET_NAMES = (
    r"(?:authorization|api[-_]?key|x-[\w-]{0,40}(?:key|token)|"
    r"(?:access|auth|refresh|id|session|security)[-_]?token|(?:access|private|secret)[-_]?key|"
    r"secret|passw(?:or)?d|credential|signature)"
)
# Secrets by their place in a text: a value in quotes and one without after its name, cookies, a bearer
# token, the user and password of a URL, and the values of a query. The last is the shape of the keys
# that some providers issue.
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
# A part of the provider URL's path that is taken for a key: this long, with a letter and a digit.
_PATH_KEY = re.compile(r"(?=.*[0-9])(?=.*[A-Za-z])[\w.~%+=-]{16,}")
# Bytes that one remembered vector takes besides its numbers: the key, the array and the entries.
ENTRY_BYTES = 300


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


class ModelRateLimited(ModelUnavailable):
    def __init__(self, retry_after):
        super().__init__("Model provider rate limited the request, retry shortly")
        self.retry_after = retry_after


def _proxy_url(value):
    """The parts of a proxy address. Only plain HTTP proxies are supported (they tunnel HTTPS)."""
    try:
        parts = urlsplit(value if "://" in value else "http://" + value)
        usable = parts.scheme == "http" and parts.hostname and parts.port != 0
    except ValueError:
        usable = False
    if not usable:
        # The value may hold a password, so it is not repeated.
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
        # (target, connection, time of last use), the most recently used last. A connection is
        # either in this list or in the hands of one thread.
        self._idle = []

    def timeout(self):
        """Seconds that one request, with its repeats, may take."""
        return env_int(f"REEF_{self.task}_TIMEOUT_SECONDS", 15, 1)

    def time_limit(self):
        """The monotonic time at which a request started now ends, at the latest with its query."""
        limit = time.monotonic() + self.timeout()
        query_limit = deadline._deadline.get()
        return limit if query_limit is None else min(limit, query_limit)

    def timed_out(self):
        """The error for a request that reached its time limit; raises QueryTimeout for a query's."""
        deadline.check()
        return ModelTimeout(f"Model request failed: the {self.name} provider did not answer in time")

    def post(self, data):
        """Send `data` and return the decoded JSON answer, repeating what failed for a passing reason."""
        body = json.dumps(data).encode()
        limit = self.time_limit()
        retries = _retries()
        pauses_left = MAX_QUERY_PAUSE if deadline.active() else math.inf
        for attempt in itertools.count():
            after = cause = None
            passing = True
            try:
                status, headers, raw = self._exchange(body, limit)
            except TimeoutError as exc:
                logger.warning("%s provider: %s", self.name, str(exc) or "timed out")
                failure, cause = self.timed_out(), exc
            except (OSError, http.client.HTTPException) as exc:
                logger.warning(
                    "%s provider: %s: %s", self.name, type(exc).__name__, self._shown(str(exc))
                )
                failure = ModelUnavailable(
                    f"Model request failed: the connection to the {self.name} provider failed"
                )
                cause = exc
            except ValueError as exc:
                # A URL or a token that cannot be sent. The text may hold the token: name the type only.
                logger.warning("%s provider: request not sent (%s)", self.name, type(exc).__name__)
                raise ModelUnavailable("Model request failed") from exc
            else:
                if 200 <= status < 300:
                    return self._decoded(raw)
                after = _seconds(headers.get("Retry-After", ""))
                passing = status == 429 or status >= 500
                failure = self._refusal(status, after, raw)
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

    def _refusal(self, status, retry_after, raw):
        """Log an answer other than 2xx and return the error for it."""
        text = self._shown(raw.decode(errors="replace"))
        logger.warning("%s provider answered %d: %s", self.name, status, text)
        if status == 429:
            return ModelRateLimited(retry_after)
        message = f"Model request failed: the {self.name} provider answered {status}"
        if text and _error_detail():
            message += f": {text}"
        # The provider would refuse the same request again.
        return ModelUnavailable(message, {"x-should-retry": "false"} if 400 <= status < 500 else None)

    def _shown(self, text):
        """The beginning of a provider's text as it may be logged and shown, without secrets."""
        secrets = _secrets(self._token(), os.environ.get(f"REEF_{self.task}_URL", ""))
        for secret, name in secrets:
            text = text.replace(secret, name)
        text = _without_cut_secret(text, secrets)
        for place, hidden in _SECRET_PLACES:
            text = place.sub(hidden, text)
        return _shown(text)

    def _token(self):
        return os.getenv(f"REEF_{self.task}_TOKEN")

    def _exchange(self, body, limit):
        """Send one request and return (status, headers, body); a refusal's body is cut short."""
        url = os.environ[f"REEF_{self.task}_URL"]
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("Provider URL must start with http:// or https:// and name a host")
        proxy = proxy_for(parts.scheme, parts.hostname)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        target = _Target(parts.scheme, parts.hostname, port, proxy)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        headers = {"Content-Type": "application/json", "User-Agent": "reef"}
        if token := self._token():
            headers["Authorization"] = "Bearer " + token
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
                # A response that ends the connection takes the socket out of `connection`.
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
                # The provider may close a kept connection at any time; that is no failure of its own.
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
    # A response closes itself, and a socket that is not kept, once its last byte has been read.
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
    # Alone, and as the user or the password of a basic authorization without the other.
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
                    values.append(address.username)  # The user is the key.
    except ValueError:
        # A malformed address is reported where it is used.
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
        # key -> Future of its vector, or of None when the caller that claimed the key failed.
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
        """End the caller's claims; one that got no vector passes to a waiting caller."""
        with self._lock:
            # A key whose vector was kept may have been forgotten and claimed by another caller since.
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
# Read again for every request; read here as well so that a malformed value stops the start.
check_settings()
