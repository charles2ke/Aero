"""Response caching and bounded retries shared by the data clients.

Every client in this package sends its requests through a
:class:`RequestPolicy`. By default it:

- **caches** successful responses in memory: two hours for CelesTrak, which
  updates its data that often and blocks clients that download it more
  often; 15 minutes for Launch Library 2, which allows 15 anonymous
  requests an hour; five minutes for other services; and not at all for
  the live position services Where the ISS at? and Open Notify;
- **retries** a request at most twice, waiting one and then two seconds, if
  the connection fails or the service answers 502, 503 or 504, or 429 with
  a ``Retry-After`` of up to 10 seconds. CelesTrak and Launch Library 2
  requests are never retried, because that counts against their limits.

Pass the same policy to several clients to share its cache, and set
``cache_dir`` to keep responses between runs of a program::

    policy = RequestPolicy(cache_dir="~/.cache/my-app")
    satellites = SatelliteClient(policy=policy)
    station = ISSClient(policy=policy)

Use ``RequestPolicy(cache_ttl=0, retries=0)`` to send every request exactly
once.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import tempfile
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future
from datetime import timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Tuple, Union
from urllib.parse import parse_qsl, urlsplit

import requests

#: Seconds to reuse a response from services not in :data:`CACHE_TTLS`.
DEFAULT_CACHE_TTL = 300.0

#: Seconds to reuse a response from each host with its own limit.
CACHE_TTLS = {
    "celestrak.org": 7200.0,
    "ll.thespacedevs.com": 900.0,
    "api.wheretheiss.at": 0.0,
    "api.open-notify.org": 0.0,
}

#: Hosts whose requests are never retried, because retries count against their limits.
NO_RETRY_HOSTS = frozenset({"celestrak.org", "ll.thespacedevs.com"})

#: Longest ``Retry-After`` delay, in seconds, that a policy waits for.
MAX_RETRY_AFTER = 10.0

_TRANSIENT_STATUSES = (502, 503, 504)
_CACHE_FILE = re.compile(r"[0-9a-f]{64}\.json")
_sleep = time.sleep


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _validate_ttl(ttl: float) -> float:
    if not ttl >= 0:
        raise ValueError("cache_ttl must not be negative")
    return ttl


def _normalized_params(params: Any) -> Optional[list]:
    """Encode a Requests-style mapping exactly enough for cache identity."""
    if not isinstance(params, Mapping):
        return None
    try:
        encoded = requests.models.RequestEncodingMixin._encode_params(params)
        if isinstance(encoded, bytes):
            encoded = encoded.decode("ascii")
        pairs = parse_qsl(encoded, keep_blank_values=True)
    except (TypeError, UnicodeDecodeError):
        return None
    names = sorted({name for name, _ in pairs})
    return [[name, [value for field, value in pairs if field == name]] for name in names]


def _normalized_query(query: str) -> list:
    pairs = parse_qsl(query, keep_blank_values=True)
    names = sorted({name for name, _ in pairs})
    return [[name, [value for field, value in pairs if field == name]] for name in names]


def _sensitive_name(name: Any) -> bool:
    text = re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")
    if not text:
        return False
    return (
        text in {
            "key", "credential", "credentials", "api_key", "apikey", "authorization",
            "auth", "bearer", "cookie", "password", "passwd", "passphrase", "secret",
            "session", "session_id", "sid", "signature", "token", "access_token",
            "techport_token",
        }
        or text.endswith((
            "_key", "_token", "_secret", "_signature", "_password", "_authorization",
            "apikey", "accesskey", "accesstoken", "clientsecret", "credential", "credentials",
        ))
    )


def _sensitive_params(params: Any) -> bool:
    if isinstance(params, Mapping):
        return any(_sensitive_name(name) for name in params)
    return False


def _sensitive_url(url: str) -> bool:
    return any(
        _sensitive_name(name)
        for name, _ in parse_qsl(urlsplit(url).query, keep_blank_values=True)
    )


def _sensitive_response_metadata(response: Any, params: Mapping[str, Any]) -> bool:
    response_url = getattr(response, "url", None) or ""
    try:
        response_parts = urlsplit(response_url)
        if response_parts.username is not None or (
            response_parts.query
            and (
                _sensitive_url(response_url)
                or _normalized_query(response_parts.query) != _normalized_params(params)
            )
        ):
            return True
    except (TypeError, ValueError):
        return True
    for name, value in getattr(response, "headers", {}).items():
        normalized = re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")
        if _sensitive_name(name) or normalized in {
            "set_cookie", "www_authenticate", "proxy_authenticate",
            "authentication_info", "proxy_authentication_info", "location",
        }:
            return True
    return False


def _has_custom_session_headers(session: requests.Session) -> bool:
    defaults = requests.utils.default_headers()
    return any(
        name.lower() != "user-agent" and defaults.get(name) != value
        for name, value in session.headers.items()
    )


def _session_auth_present(session: requests.Session, url: str) -> bool:
    """Detect explicit or environment-derived authentication sources."""
    if not isinstance(session, requests.Session):
        return False
    if getattr(session, "auth", None) is not None:
        return True
    if getattr(session, "params", None):
        return True
    cookies = getattr(session, "cookies", None)
    if cookies is not None:
        try:
            if len(cookies):
                return True
        except TypeError:
            pass
    if (
        session.cert or session.proxies or session.verify is not True
        or _has_custom_session_headers(session)
    ):
        return True
    if getattr(session, "trust_env", False):
        try:
            if requests.utils.get_netrc_auth(url) is not None:
                return True
        except (OSError, requests.exceptions.InvalidURL):
            return False
    return False


def _celestrak_no_data(response: Any) -> bool:
    text = response.text.strip().rstrip(".")
    return (
        response.status_code == 404
        and len(text) <= 80
        and text.startswith("No ")
        and text.endswith(" found")
    )


class RequestPolicy:
    """Caches responses and retries failed requests for the data clients.

    A policy can be shared between clients and threads. Errors are not
    cached, except CelesTrak's recognized no-match 404 response. Requests
    that carry their own headers, such as a TechPort token, are not cached.
    Share a policy only between clients that may see the same data.

    Parameters
    ----------
    cache_ttl:
        Seconds to reuse responses for: one number for every service, or a
        mapping from host name to seconds that overrides :data:`CACHE_TTLS`
        for those hosts. ``0`` turns the cache off.
    retries:
        How many times to repeat a request that fails; ``0`` turns retries off.
    backoff:
        Seconds to wait before the first retry; doubled for each further one.
    max_entries:
        Most responses to keep in memory; the least recently used go first.
    cache_dir:
        Optional directory to also keep responses in between runs. Requests
        that carry an API key are never written there.
    """

    def __init__(
        self,
        cache_ttl: Optional[Union[float, Mapping[str, float]]] = None,
        retries: int = 2,
        backoff: float = 1.0,
        max_entries: int = 256,
        cache_dir: Optional[Union[str, os.PathLike]] = None,
    ) -> None:
        self._ttls = dict(CACHE_TTLS)
        self._default_ttl = DEFAULT_CACHE_TTL
        if isinstance(cache_ttl, Mapping):
            for host, ttl in cache_ttl.items():
                self._ttls[host.lower()] = _validate_ttl(ttl)
        elif cache_ttl is not None:
            self._ttls = {}
            self._default_ttl = _validate_ttl(cache_ttl)
        if retries < 0 or not 0 <= backoff < math.inf:
            raise ValueError("retries and backoff must not be negative")
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self.retries = retries
        self.backoff = backoff
        self.max_entries = max_entries
        self.cache_dir = Path(cache_dir).expanduser() if cache_dir is not None else None
        self._cache: OrderedDict[str, Tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self._inflight_lock = threading.Lock()
        self._inflight: dict[str, Future] = {}

    def ttl(self, url: str) -> float:
        """Return how many seconds a response from ``url`` is reused for."""
        return self._ttls.get(_host(url), self._default_ttl)

    def get(
        self,
        session: requests.Session,
        url: str,
        *,
        cache_ttl: Optional[float] = None,
        **kwargs: Any,
    ) -> Any:
        """Return the response to a GET request, from the cache if it is recent enough.

        ``kwargs`` are passed to ``session.get``. A request that still fails
        after the last retry raises its :class:`requests.RequestException`
        or returns the error response. ``cache_ttl`` overrides the policy's
        configured TTL for this request only.
        """
        params = kwargs.get("params") or {}
        ttl = self.ttl(url) if cache_ttl is None else _validate_ttl(cache_ttl)
        if (
            ttl <= 0
            or kwargs.get("headers")
            or kwargs.get("auth") is not None
            or kwargs.get("cookies") is not None
            or kwargs.get("cert") is not None
            or kwargs.get("proxies")
            or kwargs.get("verify", True) is not True
            or not kwargs.get("allow_redirects", True)
            or _session_auth_present(session, url)
            or not isinstance(params, Mapping)
            or _sensitive_url(url)
            or urlsplit(url).username is not None
        ):
            return self._send(session, url, kwargs)
        normalized = _normalized_params(params)
        if normalized is None:
            return self._send(session, url, kwargs)
        key = json.dumps([url, normalized])
        url_parts = urlsplit(url)
        on_disk = (
            self.cache_dir is not None
            and not url_parts.query
            and not _sensitive_params(params)
        )

        def fetch_and_remember() -> Tuple[Any, bool]:
            response = self._recall(key, ttl)
            if response is None and on_disk:
                response = self._read(key, ttl)
            if response is None:
                response = self._send(session, url, kwargs)
                no_match = _host(url) == "celestrak.org" and _celestrak_no_data(response)
                if response.ok or no_match:
                    self._remember(key, response)
                    if on_disk and not _sensitive_response_metadata(response, params):
                        self._write(key, response)
                return response, True
            return response, False

        while True:
            response, fetched = self._send_once(key, fetch_and_remember)
            if fetched or self._recall(key, ttl) is response:
                return response

    def clear(self) -> None:
        """Forget every cached response, in memory and in ``cache_dir``."""
        with self._lock:
            self._cache.clear()
        for path in self._files():
            path.unlink(missing_ok=True)

    def invalidate(self, url: str, params: Optional[Mapping[str, Any]] = None) -> None:
        """Forget a cached response for ``url`` and ``params``, in memory and on disk."""
        normalized = _normalized_params(params or {})
        if normalized is None:
            return
        key = json.dumps([url, normalized])
        with self._lock:
            self._cache.pop(key, None)
        if self.cache_dir is not None:
            try:
                self._path(key).unlink(missing_ok=True)
            except OSError:
                pass

    # -- internal helpers -------------------------------------------------

    def _send_once(self, key: str, operation: Callable[[], Any]) -> Any:
        """Coordinate identical cache misses and share the complete fetch sequence."""
        with self._inflight_lock:
            future = self._inflight.get(key)
            leader = future is None
            if leader:
                future = Future()
                self._inflight[key] = future

        if not leader:
            return future.result()

        try:
            response = operation()
        except BaseException as exc:
            with self._inflight_lock:
                del self._inflight[key]
                future.set_exception(exc)
            raise
        else:
            with self._inflight_lock:
                del self._inflight[key]
                future.set_result(response)
            return response

    def _send(self, session: requests.Session, url: str, kwargs: dict) -> Any:
        retries = 0 if _host(url) in NO_RETRY_HOSTS else self.retries
        for attempt in range(retries + 1):
            delay: Optional[float] = self.backoff * 2**attempt
            try:
                response = session.get(url, **kwargs)
            except (requests.ConnectionError, requests.Timeout):
                if attempt == retries:
                    raise
            else:
                delay = self._retry_delay(response, delay)
                if delay is None or attempt == retries:
                    return response
            _sleep(delay)

    def _retry_delay(self, response: Any, delay: float) -> Optional[float]:
        """Return how long to wait before retrying, or ``None`` not to retry."""
        if response.status_code not in (*_TRANSIENT_STATUSES, 429):
            return None
        header = response.headers.get("Retry-After")
        if isinstance(header, str) and header.strip().isdecimal():
            wait = float(header)
            return max(wait, delay) if wait <= MAX_RETRY_AFTER else None
        if isinstance(header, str):
            try:
                retry_at = parsedate_to_datetime(header.strip())
                if retry_at is not None:
                    if retry_at.tzinfo is None:
                        retry_at = retry_at.replace(tzinfo=timezone.utc)
                    wait = retry_at.timestamp() - time.time()
                    if wait < 0 and response.status_code == 429:
                        return None
                    return max(wait, delay) if wait <= MAX_RETRY_AFTER else None
            except (TypeError, ValueError, OverflowError):
                pass
        # A 429 without a usable delay says nothing about when to come back.
        return None if response.status_code == 429 else delay

    def _recall(self, key: str, ttl: float) -> Any:
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                return None
            if time.monotonic() - entry[0] >= ttl:
                del self._cache[key]
                return None
            self._cache.move_to_end(key)
            return entry[1]

    def _remember(self, key: str, response: Any, age: float = 0.0) -> None:
        cached_at = time.monotonic() - age
        response._aero_cache_time = cached_at
        with self._lock:
            self._cache[key] = (cached_at, response)
            self._cache.move_to_end(key)
            while len(self._cache) > self.max_entries:
                self._cache.popitem(last=False)

    def _files(self) -> list:
        if self.cache_dir is None or not self.cache_dir.is_dir():
            return []
        return [path for path in self.cache_dir.iterdir() if _CACHE_FILE.fullmatch(path.name)]

    def _path(self, key: str) -> Path:
        return self.cache_dir / f"{hashlib.sha256(key.encode()).hexdigest()}.json"

    def _read(self, key: str, ttl: float) -> Any:
        try:
            entry = json.loads(self._path(key).read_text(encoding="utf-8"))
            age = time.time() - entry["saved"]
            if entry["key"] != key or not 0 <= age < ttl:
                return None
            if "body" not in entry:
                return None
            if (
                not isinstance(entry["status"], int)
                or isinstance(entry["status"], bool)
                or not 100 <= entry["status"] <= 599
                or not isinstance(entry["headers"], dict)
                or any(
                    not isinstance(name, str) or not isinstance(value, str)
                    for name, value in entry["headers"].items()
                )
                or not isinstance(entry["url"], (str, type(None)))
                or not isinstance(entry["encoding"], (str, type(None)))
                or not isinstance(entry["reason"], (str, type(None)))
            ):
                return None
            response = requests.Response()
            response.status_code = entry["status"]
            response._content = base64.b64decode(entry["body"], validate=True)
            response.headers = requests.structures.CaseInsensitiveDict(entry["headers"])
            response.url = entry["url"]
            response.encoding = entry["encoding"]
            response.reason = entry["reason"]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None
        self._remember(key, response, age)
        return response

    def _write(self, key: str, response: Any) -> None:
        entry = {
            "key": key,
            "saved": time.time(),
            "status": response.status_code,
            "body": base64.b64encode(response.content).decode("ascii"),
            "headers": dict(response.headers),
            "url": response.url,
            "encoding": response.encoding,
            "reason": response.reason,
        }
        temporary = None
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=self.cache_dir, suffix=".tmp", delete=False
            ) as file:
                temporary = Path(file.name)
                json.dump(entry, file)
            temporary.replace(self._path(key))
        except OSError:
            # The disk cache is only an optimization, so carry on without it.
            if temporary is not None:
                temporary.unlink(missing_ok=True)
