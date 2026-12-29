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

import hashlib
import json
import math
import os
import re
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Mapping, Optional, Tuple, Union
from urllib.parse import urlsplit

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


class RequestPolicy:
    """Caches responses and retries failed requests for the data clients.

    A policy can be shared between clients and threads. Errors are not
    cached, except that CelesTrak answers a query that matches nothing with
    status 404, which is cached like any other CelesTrak answer. Requests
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

    def ttl(self, url: str) -> float:
        """Return how many seconds a response from ``url`` is reused for."""
        return self._ttls.get(_host(url), self._default_ttl)

    def get(self, session: requests.Session, url: str, **kwargs: Any) -> Any:
        """Return the response to a GET request, from the cache if it is recent enough.

        ``kwargs`` are passed to ``session.get``. A request that still fails
        after the last retry raises its :class:`requests.RequestException`
        or returns the error response.
        """
        params = kwargs.get("params") or {}
        ttl = self.ttl(url)
        if ttl <= 0 or kwargs.get("headers"):
            return self._send(session, url, kwargs)
        key = json.dumps([url, sorted((str(k), str(v)) for k, v in params.items())])
        on_disk = self.cache_dir is not None and "api_key" not in params
        response = self._recall(key, ttl)
        if response is None and on_disk:
            response = self._read(key, ttl)
        if response is None:
            response = self._send(session, url, kwargs)
            no_match = _host(url) == "celestrak.org" and response.status_code == 404
            if response.ok or no_match:
                self._remember(key, response)
                if on_disk:
                    self._write(key, response)
        return response

    def clear(self) -> None:
        """Forget every cached response, in memory and in ``cache_dir``."""
        with self._lock:
            self._cache.clear()
        for path in self._files():
            path.unlink(missing_ok=True)

    # -- internal helpers -------------------------------------------------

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
        with self._lock:
            self._cache[key] = (time.monotonic() - age, response)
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
            response = requests.Response()
            response.status_code = entry["status"]
            response.encoding = "utf-8"
            response._content = entry["text"].encode("utf-8")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None
        self._remember(key, response, age)
        return response

    def _write(self, key: str, response: Any) -> None:
        entry = {
            "key": key,
            "saved": time.time(),
            "status": response.status_code,
            "text": response.text,
        }
        temporary = None
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            longest = max(self._default_ttl, *self._ttls.values(), 0.0)
            for path in self._files():
                if time.time() - path.stat().st_mtime > longest:
                    path.unlink(missing_ok=True)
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
