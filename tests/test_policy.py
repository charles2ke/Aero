"""Tests for aero.policy and how the data clients use it. HTTP is stubbed."""

import json
import os
import threading
from datetime import datetime, timezone
from email.utils import format_datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import requests

from aero import policy
from aero.esa import ESAClient
from aero.isro import ISROClient
from aero.iss import ISSClient
from aero.mcp_server import SatelliteTools
from aero.nasa import NASAAPIError, NASAClient
from aero.policy import RequestPolicy
from aero.satellite import SatelliteAPIError, SatelliteClient

URL = "https://example.org/data"
CELESTRAK = "https://celestrak.org/NORAD/elements/gp.php"
LAUNCHES = "https://ll.thespacedevs.com/2.3.0/launches/"
SATNOGS_TLE = "https://db.satnogs.org/api/tle/"


def reply(body="[]", status=200, **headers):
    response = requests.Response()
    response.status_code = status
    response._content = body.encode()
    response.encoding = "utf-8"
    response.headers.update({key.replace("_", "-"): value for key, value in headers.items()})
    return response


def session_with(*results):
    """Return a stub session that answers with each result, then repeats the last."""
    session = MagicMock()
    queue = list(results)

    def get(url, **kwargs):
        result = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(result, Exception):
            raise result
        if isinstance(result, requests.Response) and result.request is None:
            result.request = requests.Request(
                "GET", url, params=kwargs.get("params")
            ).prepare()
            if not result.url:
                result.url = result.request.url
        return result

    session.get.side_effect = get
    return session


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(policy.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(policy.time, "time", lambda: now[0])
    return now


@pytest.mark.parametrize(
    "client_class, call",
    [
        (SatelliteClient, lambda client: client.elements(norad_id=25544)),
        (SatelliteClient, lambda client: client.transmitters(norad_id=25544)),
        (ISSClient, lambda client: client.celestrak_elements()),
        (ISROClient, lambda client: client.launches(upcoming=True)),
        (ISROClient, lambda client: client.spacecrafts()),
        (ESAClient, lambda client: client.gaia_query("SELECT 1")),
        (NASAClient, lambda client: client.neo_lookup(3542519)),
    ],
)
def test_repeated_calls_make_one_request(client_class, call):
    session = session_with(reply('[{"a": 1}]'))
    client = client_class(session=session)
    results = [call(client) for _ in range(20)]
    assert results == [[{"a": 1}]] * 20
    assert session.get.call_count == 1


def test_changing_a_result_does_not_change_the_cache():
    client = SatelliteClient(session=session_with(reply('[{"a": 1}]')))
    client.elements(norad_id=25544).clear()
    assert client.elements(norad_id=25544) == [{"a": 1}]


def test_different_queries_are_cached_separately():
    session = session_with(reply())
    client = SatelliteClient(session=session)
    for norad_id in (25544, 20580, 25544):
        client.elements(norad_id=norad_id)
    assert session.get.call_count == 2


def test_live_positions_are_not_cached():
    session = session_with(reply("{}"))
    client = ISSClient(session=session)
    client.satellite_position()
    client.satellite_position()
    assert session.get.call_count == 2


@pytest.mark.parametrize("url, ttl", [(CELESTRAK, 7200), (LAUNCHES, 900), (URL, 300)])
def test_responses_expire_after_the_documented_time(clock, url, ttl):
    session, shared = session_with(reply()), RequestPolicy()
    assert shared.ttl(url) == ttl
    shared.get(session, url)
    clock[0] += ttl - 1
    shared.get(session, url)
    assert session.get.call_count == 1
    clock[0] += 1
    shared.get(session, url)
    assert session.get.call_count == 2


def test_cache_ttl_can_be_set_for_all_hosts_or_for_some():
    assert RequestPolicy(cache_ttl=5).ttl(CELESTRAK) == 5
    some = RequestPolicy(cache_ttl={"celestrak.org": 5})
    assert (some.ttl(CELESTRAK), some.ttl(LAUNCHES)) == (5, 900)


@pytest.mark.parametrize("url", [CELESTRAK, SATNOGS_TLE])
def test_per_request_cache_ttl_does_not_change_shared_policy(url):
    session = requests.Session()
    session.trust_env = False
    response = reply()
    response.request = requests.Request("GET", url).prepare()
    response.url = response.request.url
    session.get = MagicMock(return_value=response)
    shared = RequestPolicy()

    shared.get(session, url, cache_ttl=0)
    shared.get(session, url, cache_ttl=0)
    shared.get(session, url)
    shared.get(session, url)

    assert session.get.call_count == 3
    assert shared.ttl(url) == (7200 if url == CELESTRAK else 300)


def test_sequence_params_bypass_cache_and_are_forwarded():
    session = session_with(reply('[{"id": 1}]'))
    policy = RequestPolicy()
    assert policy.get(session, URL, params=[("id", 1), ("id", 2)]).json() == [{"id": 1}]
    assert policy.get(session, URL, params=[("id", 1), ("id", 2)]).json() == [{"id": 1}]
    assert session.get.call_count == 2


def test_repeated_param_order_is_preserved_in_cache_identity():
    session = session_with(reply('[{"ok": true}]'))
    policy = RequestPolicy()
    policy.get(session, URL, params={"id": [1, 2]})
    policy.get(session, URL, params={"id": [2, 1]})
    policy.get(session, URL, params={"id": [1, 2]})
    assert session.get.call_count == 2


def test_basic_url_userinfo_bypasses_cache():
    session = session_with(reply())
    policy = RequestPolicy()
    url = "https://" + "user:password@" + "example.org/data"
    policy.get(session, url)
    policy.get(session, url)
    assert session.get.call_count == 2


def test_redirect_disabled_requests_bypass_cache():
    session = session_with(reply(status=302), reply("final"))
    shared = RequestPolicy()

    assert shared.get(session, URL, allow_redirects=False).status_code == 302
    assert shared.get(session, URL).text == "final"
    assert shared.get(session, URL).text == "final"
    assert shared.get(session, URL, allow_redirects=False).text == "final"
    assert session.get.call_count == 3

    reverse = session_with(reply("final"), reply(status=302))
    shared = RequestPolicy()
    assert shared.get(reverse, URL).text == "final"
    assert shared.get(reverse, URL, allow_redirects=False).status_code == 302
    assert reverse.get.call_count == 2


@pytest.mark.parametrize("header", ["Authorization", "Cookie", "X-API-Key", "x-auth-token"])
def test_sensitive_session_headers_bypass_cache(header):
    session = requests.Session()
    session.trust_env = False
    session.headers[header] = "secret"
    session.get = MagicMock(return_value=reply())
    policy = RequestPolicy(cache_dir=None)
    policy.get(session, URL)
    policy.get(session, URL)
    assert session.get.call_count == 2


def test_authenticated_requests_are_not_cached_or_persisted(tmp_path):
    sessions = [
        requests.Session(),
        requests.Session(),
        requests.Session(),
        requests.Session(),
    ]
    for session in sessions:
        session.trust_env = False
    sessions[0].auth = ("user", "password")
    sessions[1].cookies.set("session", "cookie")
    sessions[1].params = {"filter": "one"}
    for index, session in enumerate(sessions):
        session.get = MagicMock(return_value=reply())
    policy = RequestPolicy(cache_dir=tmp_path)

    policy.get(sessions[0], URL)
    policy.get(sessions[1], URL)
    policy.get(sessions[2], URL, auth=("user", "password"))
    policy.get(sessions[2], URL, cookies={"session": "cookie"})
    policy.get(sessions[2], "https://" + "user:password@" + "example.org/data")

    assert list(tmp_path.iterdir()) == []


def test_netrc_auth_bypasses_cache(monkeypatch):
    session = requests.Session()
    session.get = MagicMock(return_value=reply())
    monkeypatch.setattr(requests.utils, "get_netrc_auth", lambda url: ("user", "password"))
    monkeypatch.setattr(requests.utils, "get_environ_proxies", lambda url: {})
    policy = RequestPolicy()
    policy.get(session, URL)
    policy.get(session, URL)
    assert session.get.call_count == 2


@pytest.mark.parametrize(
    "proxy, expected_calls",
    [
        (None, 1),
        ("http://proxy.example:8080", 1),
        ("http://" + "test-user" + ":" + "test-password" + "@proxy.example:8080", 2),
        ("//test-user:test-password@proxy.example:8080", 2),
    ],
)
def test_environment_proxy_auth_controls_cache(monkeypatch, proxy, expected_calls):
    session = requests.Session()
    session.trust_env = True
    response = reply()
    response.request = requests.Request("GET", URL).prepare()
    response.url = response.request.url
    session.get = MagicMock(return_value=response)
    monkeypatch.setattr(requests.utils, "get_netrc_auth", lambda url: None)
    environment_proxies = {"https": proxy} if proxy is not None else {}
    monkeypatch.setattr(
        requests.utils, "get_environ_proxies", lambda url: environment_proxies
    )
    shared = RequestPolicy()

    shared.get(session, URL)
    shared.get(session, URL)

    assert session.get.call_count == expected_calls


def test_redirect_environment_proxy_auth_prevents_response_reuse(monkeypatch):
    session = requests.Session()
    session.trust_env = True
    redirected_url = "https://redirect.example/data"
    initial_request = requests.Request("GET", URL).prepare()
    redirected_request = requests.Request("GET", redirected_url).prepare()
    redirect = reply("redirect", status=302)
    redirect.url = initial_request.url
    redirect.request = initial_request
    redirect.headers["Location"] = redirected_request.url
    response = reply("private")
    response.url = redirected_request.url
    response.request = redirected_request
    response.history = [redirect]
    session.get = MagicMock(return_value=response)
    monkeypatch.setattr(requests.utils, "get_netrc_auth", lambda url: None)

    def environment_proxies(url):
        if url == redirected_url:
            return {
                "https": "http://" + "test-user" + ":" + "test-password"
                + "@proxy.example:8080"
            }
        return {}

    monkeypatch.setattr(requests.utils, "get_environ_proxies", environment_proxies)
    shared = RequestPolicy()

    shared.get(session, URL)
    shared.get(session, URL)

    assert session.get.call_count == 2


def test_session_default_params_bypass_cache():
    session = requests.Session()
    session.trust_env = False
    session.params = {"filter": "one"}
    session.get = MagicMock(return_value=reply())
    policy = RequestPolicy()
    policy.get(session, URL)
    policy.get(session, URL)
    assert session.get.call_count == 2


def test_api_key_url_query_is_not_written_to_disk(tmp_path):
    session = session_with(reply())
    policy = RequestPolicy(cache_dir=tmp_path)
    policy.get(session, f"{URL}?api_key=secret")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "name", ["key", "apikey", "accessKey", "credential", "bearer", "passwd", "session_id"]
)
def test_secret_params_are_not_written_to_disk(tmp_path, name):
    RequestPolicy(cache_dir=tmp_path).get(session_with(reply()), URL, params={name: "s"})
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "certificate, headers, kwargs",
    [(None, {}, {"cert": "c.pem"}), ("c.pem", {}, {}),
     (None, {"X-ApiKey": "s"}, {}), (None, {"X-Tenant": "a"}, {}),
     (None, {}, {"proxies": {"https": "http://localhost:8080"}})],
)
def test_certificates_and_custom_headers_bypass_cache(certificate, headers, kwargs):
    session = requests.Session()
    session.trust_env = False
    session.cert = certificate
    session.headers.update(headers)
    session.get = MagicMock(return_value=reply())
    shared = RequestPolicy()
    shared.get(session, URL, **kwargs)
    shared.get(session, URL, **kwargs)
    assert session.get.call_count == 2


def test_session_proxies_bypass_cache():
    session = requests.Session()
    session.trust_env = False
    session.proxies = {"https": "http://localhost:8080"}
    session.get = MagicMock(return_value=reply())
    shared = RequestPolicy()
    shared.get(session, URL)
    shared.get(session, URL)
    assert session.get.call_count == 2


@pytest.mark.parametrize("session_verify, request_kwargs", [(False, {}), (True, {"verify": False})])
def test_unverified_tls_requests_do_not_share_cache(session_verify, request_kwargs):
    session = requests.Session()
    session.trust_env = False
    session.verify = session_verify
    session.get = MagicMock(side_effect=[reply("unverified"), reply("verified")])
    shared = RequestPolicy()
    assert shared.get(session, URL, **request_kwargs).text == "unverified"
    session.verify = True
    assert shared.get(session, URL).text == "verified"
    assert session.get.call_count == 2


def test_a_shared_policy_shares_responses():
    shared = RequestPolicy()
    session = session_with(reply())
    SatelliteClient(session=session, policy=shared).elements(norad_id=25544)
    ISSClient(session=session, policy=shared).celestrak_elements()
    assert session.get.call_count == 1


def test_least_recently_used_response_is_dropped_first():
    session, small = session_with(reply()), RequestPolicy(max_entries=2)
    for name in ("a", "b", "a", "c", "a"):
        small.get(session, f"{URL}/{name}")
    assert session.get.call_count == 3
    small.get(session, f"{URL}/b")
    assert session.get.call_count == 4


@pytest.mark.parametrize("failure", [requests.ConnectionError(), requests.Timeout(), reply(status=503)])
def test_failures_are_retried_within_the_budget(failure, retry_waits):
    session = session_with(failure)
    with pytest.raises(SatelliteAPIError):
        SatelliteClient(session=session).transmitters()
    assert session.get.call_count == 3
    assert retry_waits == [1.0, 2.0]


def test_a_retry_can_succeed():
    session = session_with(requests.ConnectionError(), reply('["ok"]'))
    assert SatelliteClient(session=session).transmitters() == ["ok"]
    assert session.get.call_count == 2


@pytest.mark.parametrize("url", [CELESTRAK, LAUNCHES])
@pytest.mark.parametrize("status", [429, 503])
def test_rate_limited_services_are_not_retried(url, status, retry_waits):
    session = session_with(reply(status=status, Retry_After="1"))
    assert RequestPolicy().get(session, url).status_code == status
    assert session.get.call_count == 1
    assert retry_waits == []


@pytest.mark.parametrize("status", [400, 403, 404, 500])
def test_other_errors_are_not_retried_or_cached(status):
    session, default = session_with(reply(status=status)), RequestPolicy()
    default.get(session, URL)
    assert session.get.call_count == 1
    default.get(session, URL)
    assert session.get.call_count == 2


@pytest.mark.parametrize(
    "header, requests_made, waits",
    [
        ({"Retry_After": "5"}, 3, [5.0, 5.0]),
        ({"Retry_After": "3600"}, 1, []),
        ({"Retry_After": "Wed, 21 Oct 2026 07:28:00 GMT"}, 1, []),
        ({}, 1, []),
    ],
)
def test_too_many_requests_waits_only_briefly(header, requests_made, waits, retry_waits):
    session = session_with(reply(status=429, **header))
    RequestPolicy().get(session, URL)
    assert session.get.call_count == requests_made
    assert retry_waits == waits


def test_celestrak_no_match_is_cached():
    session = session_with(reply("No GP data found", status=404))
    client = SatelliteClient(session=session)
    assert client.elements(name="nothing") == []
    assert client.elements(name="nothing") == []
    assert session.get.call_count == 1


def test_celestrak_ordinary_404_is_not_cached():
    session = session_with(reply("Not Found", status=404))
    policy = RequestPolicy()
    policy.get(session, CELESTRAK)
    policy.get(session, CELESTRAK)
    assert session.get.call_count == 2


def test_retry_after_http_date_is_retried(clock, retry_waits):
    retry_at = format_datetime(datetime.fromtimestamp(1005, tz=timezone.utc), usegmt=True)
    session = session_with(reply(status=429, Retry_After=retry_at), reply())
    response = RequestPolicy(backoff=1).get(session, URL)
    assert response.ok
    assert retry_waits == [5.0]


@pytest.mark.parametrize("status", [429, 502, 503, 504])
@pytest.mark.parametrize("seconds, waits", [(5, [5.0]), (3600, [])])
def test_http_date_retry_after(status, seconds, waits, clock, retry_waits):
    date = format_datetime(datetime.fromtimestamp(1000 + seconds, tz=timezone.utc), usegmt=True)
    session = session_with(reply(status=status, Retry_After=date), reply())
    RequestPolicy().get(session, URL)
    assert retry_waits == waits


def test_concurrent_cache_misses_share_one_request():
    started = threading.Event()
    release = threading.Event()
    session = requests.Session()
    session.trust_env = False

    def get(url, **kwargs):
        started.set()
        assert release.wait(2)
        response = reply()
        response.request = requests.Request("GET", url, params=kwargs.get("params")).prepare()
        response.url = response.request.url
        return response

    session.get = MagicMock(side_effect=get)
    policy = RequestPolicy()
    results = []

    def fetch():
        results.append(policy.get(session, URL))

    first = threading.Thread(target=fetch)
    second = threading.Thread(target=fetch)
    first.start()
    assert started.wait(2)
    second.start()
    release.set()
    first.join(2)
    second.join(2)

    assert not first.is_alive()
    assert not second.is_alive()
    assert len(results) == 2
    assert session.get.call_count == 1


def test_sensitive_response_is_not_shared_between_sessions_in_flight(monkeypatch):
    started, waiting, release = threading.Event(), threading.Event(), threading.Event()

    class TrackingFuture(policy.Future):
        def result(self, *args, **kwargs):
            waiting.set()
            return super().result(*args, **kwargs)

    monkeypatch.setattr(policy, "Future", TrackingFuture)
    first_session, second_session = requests.Session(), requests.Session()
    first_session.trust_env = second_session.trust_env = False

    private = reply("private", Set_Cookie="session=secret")
    private.request = requests.Request("GET", URL).prepare()
    private.url = private.request.url
    public = reply("public")
    public.request = requests.Request("GET", URL).prepare()
    public.url = public.request.url

    def blocked_get(url, **kwargs):
        started.set()
        assert release.wait(2)
        return private

    first_session.get = MagicMock(side_effect=blocked_get)
    second_session.get = MagicMock(return_value=public)
    shared = RequestPolicy()
    results = {}
    first = threading.Thread(
        target=lambda: results.update(first=shared.get(first_session, URL))
    )
    second = threading.Thread(
        target=lambda: results.update(second=shared.get(second_session, URL))
    )
    first.start()
    assert started.wait(2)
    second.start()
    assert waiting.wait(2)
    release.set()
    first.join(2)
    second.join(2)

    assert not first.is_alive()
    assert not second.is_alive()
    assert results["first"].text == "private"
    assert results["second"].text == "public"
    assert first_session.get.call_count == 1
    assert second_session.get.call_count == 1


def test_concurrent_cache_misses_with_different_ttls_share_one_request(monkeypatch):
    started, waiting, release = threading.Event(), threading.Event(), threading.Event()

    class TrackingFuture(policy.Future):
        def result(self, *args, **kwargs):
            waiting.set()
            return super().result(*args, **kwargs)

    monkeypatch.setattr(policy, "Future", TrackingFuture)
    session = requests.Session()
    session.trust_env = False

    def get(url, **kwargs):
        started.set()
        assert release.wait(2)
        response = reply()
        response.request = requests.Request("GET", url, params=kwargs.get("params")).prepare()
        response.url = response.request.url
        return response

    session.get = MagicMock(side_effect=get)
    shared = RequestPolicy()
    results = []
    first = threading.Thread(target=lambda: results.append(shared.get(session, URL, cache_ttl=20)))
    second = threading.Thread(target=lambda: results.append(shared.get(session, URL, cache_ttl=5)))
    first.start()
    assert started.wait(2)
    second.start()
    assert waiting.wait(2)
    release.set()
    first.join(2)
    second.join(2)

    assert not first.is_alive()
    assert not second.is_alive()
    assert len(results) == 2
    assert session.get.call_count == 1


def test_shorter_ttl_rechecks_a_shared_cached_result(monkeypatch, clock):
    session = session_with(reply('["old"]'), reply('["new"]'))
    shared = RequestPolicy()
    shared.get(session, URL)
    clock[0] += 10
    started, waiting, release = threading.Event(), threading.Event(), threading.Event()
    recall = shared._recall

    class TrackingFuture(policy.Future):
        def result(self, *args, **kwargs):
            waiting.set()
            return super().result(*args, **kwargs)

    def blocked_recall(key, ttl):
        response = recall(key, ttl)
        if ttl == 20 and response is not None and not started.is_set():
            started.set()
            assert release.wait(2)
        return response

    monkeypatch.setattr(policy, "Future", TrackingFuture)
    monkeypatch.setattr(shared, "_recall", blocked_recall)
    results = {}
    first = threading.Thread(target=lambda: results.update(long=shared.get(session, URL, cache_ttl=20)))
    second = threading.Thread(target=lambda: results.update(short=shared.get(session, URL, cache_ttl=5)))
    first.start()
    assert started.wait(2)
    second.start()
    assert waiting.wait(2)
    release.set()
    first.join(2)
    second.join(2)

    assert not first.is_alive()
    assert not second.is_alive()
    assert results["short"].json() == ["new"]
    assert session.get.call_count == 2


def test_disk_cache_lasts_between_policies(tmp_path, clock):
    session = session_with(reply('["é"]'))
    first = RequestPolicy(cache_dir=tmp_path / "new")
    original = first.get(session, CELESTRAK, params={"CATNR": 25544})
    assert original._aero_cache_time == clock[0]
    clock[0] += 7000
    second = RequestPolicy(cache_dir=tmp_path / "new")
    cached = second.get(session, CELESTRAK, params={"CATNR": 25544})
    assert cached.json() == ["é"]
    assert cached._aero_cache_time == original._aero_cache_time
    assert session.get.call_count == 1
    clock[0] += 200
    second.get(session, CELESTRAK, params={"CATNR": 25544})
    assert session.get.call_count == 2


def test_disk_cache_preserves_response_bytes_and_metadata(tmp_path):
    original = reply()
    original._content = b"\x00\xffbinary"
    original.encoding = "latin-1"
    original.url = "https://example.org/final"
    original.request = requests.Request("GET", original.url).prepare()
    intermediate = reply(status=302)
    intermediate.url = URL
    intermediate.request = requests.Request("GET", URL).prepare()
    intermediate.headers["Location"] = original.url
    original.history = [intermediate]
    original.reason = "OK"
    original.headers.update({"Content-Type": "application/octet-stream", "X-Source": "test"})
    session = session_with(original)
    RequestPolicy(cache_dir=tmp_path).get(session, URL)

    cached = RequestPolicy(cache_dir=tmp_path).get(session, URL)

    assert cached.content == original.content
    assert cached.headers == original.headers
    assert cached.url == original.url
    assert cached.encoding == original.encoding
    assert cached.reason == original.reason
    assert cached.text == original.text
    assert session.get.call_count == 1


def test_disk_cache_accepts_final_url_with_original_request_params(tmp_path):
    params = {"CATNR": 25544, "FORMAT": "json"}
    prepared = requests.Request("GET", CELESTRAK, params=params).prepare()
    response = reply("[]")
    response.url = prepared.url
    response.request = prepared
    session = session_with(response)

    RequestPolicy(cache_dir=tmp_path).get(session, CELESTRAK, params=params)
    cached = RequestPolicy(cache_dir=tmp_path).get(session, CELESTRAK, params=params)

    assert cached.url == prepared.url
    assert session.get.call_count == 1


@pytest.mark.parametrize(
    "sensitive_hop",
    ["intermediate_cookie", "intermediate_auth", "final_auth", "redirect_query"],
)
def test_redirect_credentials_prevent_response_reuse_and_disk_persistence(
    tmp_path, sensitive_hop
):
    response = reply("private")
    response.url = f"{URL}?token=secret" if sensitive_hop == "redirect_query" else URL
    response.request = requests.Request("GET", response.url).prepare()
    intermediate = reply("redirect", status=302)
    intermediate.url = URL
    intermediate.request = requests.Request("GET", URL).prepare()
    response.history = [intermediate]
    intermediate.headers["Location"] = response.request.url

    if sensitive_hop == "intermediate_cookie":
        intermediate.headers["Set-Cookie"] = "session=secret"
    elif sensitive_hop == "intermediate_auth":
        intermediate.request = requests.Request(
            "GET", URL, headers={"Authorization": "******"}
        ).prepare()
    elif sensitive_hop == "final_auth":
        response.request = requests.Request(
            "GET", URL, headers={"Cookie": "session=secret"}
        ).prepare()

    session = session_with(response)
    shared = RequestPolicy(cache_dir=tmp_path)

    shared.get(session, URL)
    shared.get(session, URL)

    assert session.get.call_count == 2
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "effective_request",
    [SimpleNamespace(url="", headers={}), SimpleNamespace(url=URL)],
)
def test_malformed_effective_request_metadata_is_not_cached(effective_request):
    response = reply("private")
    response.url = URL
    response.request = effective_request
    session = session_with(response, reply("fresh"))
    shared = RequestPolicy()

    shared.get(session, URL)
    refreshed = shared.get(session, URL)

    assert refreshed.text == "fresh"
    assert session.get.call_count == 2


def test_redirect_added_query_is_not_written_to_disk(tmp_path):
    response = reply("redirected")
    response.url = f"{URL}?tracking=private"
    session = session_with(response)

    RequestPolicy(cache_dir=tmp_path).get(session, URL)
    assert list(tmp_path.iterdir()) == []
    RequestPolicy(cache_dir=tmp_path).get(session, URL)

    assert session.get.call_count == 2


def test_lowercase_final_location_header_prevents_cache_reuse(tmp_path):
    response = reply("private")
    response.url = URL
    response.request = requests.Request("GET", URL).prepare()
    response.headers = {"location": "https://example.org/next?api_key=secret"}
    session = session_with(response, reply("fresh"))
    shared = RequestPolicy(cache_dir=tmp_path)

    shared.get(session, URL)
    assert list(tmp_path.iterdir()) == []
    refreshed = shared.get(session, URL)

    assert refreshed.text == "fresh"
    assert session.get.call_count == 2


def test_legacy_disk_entries_are_refetched(tmp_path):
    session = session_with(reply("initial"), reply("fresh"))
    RequestPolicy(cache_dir=tmp_path).get(session, URL)
    (path,) = tmp_path.iterdir()
    current = json.loads(path.read_text())
    path.write_text(json.dumps({
        "key": current["key"],
        "saved": current["saved"],
        "status": 200,
        "text": "lossy legacy data",
    }))

    refreshed = RequestPolicy(cache_dir=tmp_path).get(session, URL)

    assert refreshed.text == "fresh"
    assert session.get.call_count == 2


def test_pre_version_disk_entries_are_refetched_and_replaced(tmp_path):
    session = session_with(reply("initial"), reply("fresh"))
    RequestPolicy(cache_dir=tmp_path).get(session, URL)
    (path,) = tmp_path.iterdir()
    legacy = json.loads(path.read_text())
    del legacy["version"]
    path.write_text(json.dumps(legacy))

    refreshed = RequestPolicy(cache_dir=tmp_path).get(session, URL)

    assert refreshed.text == "fresh"
    assert session.get.call_count == 2
    assert json.loads(path.read_text())["version"] == policy._CACHE_VERSION


@pytest.mark.parametrize(
    "field, value",
    [("body", "not-base64!"), ("status", "200"), ("headers", {"X": None}),
     ("encoding", []), ("reason", {}), ("url", [])],
)
def test_corrupt_response_metadata_is_refetched(tmp_path, field, value):
    session = session_with(reply("initial"), reply("fresh"))
    RequestPolicy(cache_dir=tmp_path).get(session, URL)
    (path,) = tmp_path.iterdir()
    entry = json.loads(path.read_text())
    entry[field] = value
    path.write_text(json.dumps(entry))

    assert RequestPolicy(cache_dir=tmp_path).get(session, URL).text == "fresh"
    assert session.get.call_count == 2


def test_invalidate_removes_memory_and_disk_entries(tmp_path):
    session = session_with(reply("first"), reply("second"))
    RequestPolicy(cache_dir=tmp_path).get(session, URL, params={"id": 1})
    shared = RequestPolicy(cache_dir=tmp_path)
    shared.invalidate(URL, {"id": 1})

    cached = RequestPolicy(cache_dir=tmp_path).get(session, URL, params={"id": 1})

    assert cached.text == "second"
    assert session.get.call_count == 2


def test_disk_entries_survive_other_policies_with_different_ttls(tmp_path, clock):
    session = session_with(reply("long-lived"), reply("unrelated"))
    RequestPolicy(cache_ttl=5, cache_dir=tmp_path).get(session, URL, cache_ttl=3600)
    long_lived_file = next(tmp_path.iterdir())
    os.utime(long_lived_file, (clock[0], clock[0]))
    clock[0] += 4000

    RequestPolicy(cache_ttl=5, cache_dir=tmp_path).get(session, f"{URL}/other")
    cached = RequestPolicy(cache_ttl=7200, cache_dir=tmp_path).get(session, URL)

    assert cached.text == "long-lived"
    assert session.get.call_count == 2


@pytest.mark.parametrize(
    "headers, response_url",
    [
        ({"Set-Cookie": "session=secret"}, URL),
        ({"Proxy-Authorization": "Basic secret"}, URL),
        ({"X-Proxy-Authorization": "******"}, URL),
        ({"Location": "https://example.org/next?api_key=secret"}, URL),
        ({}, "https://example.org/data?token=secret"),
    ],
)
def test_sensitive_response_metadata_is_not_written_to_disk(
    tmp_path, headers, response_url
):
    responses = []
    for _ in range(3):
        response = reply("private")
        response.headers.update(headers)
        response.url = response_url
        responses.append(response)
    session = session_with(*responses)
    shared = RequestPolicy(cache_dir=tmp_path)

    first = shared.get(session, URL)
    second = shared.get(session, URL)
    assert second is not first
    assert session.get.call_count == 2
    assert list(tmp_path.iterdir()) == []

    RequestPolicy(cache_dir=tmp_path).get(session, URL)
    assert session.get.call_count == 3


def test_damaged_or_unwritable_disk_cache_is_ignored(tmp_path):
    session = session_with(reply())
    RequestPolicy(cache_dir=tmp_path).get(session, URL)
    (path,) = tmp_path.iterdir()
    for damage in ("{", "[]", json.dumps({"key": 1})):
        path.write_text(damage)
        assert RequestPolicy(cache_dir=tmp_path).get(session, URL).ok
    assert session.get.call_count == 4
    blocked = tmp_path / "file"
    blocked.write_text("")
    assert RequestPolicy(cache_dir=blocked).get(session, URL).ok


def test_credentials_are_never_written_to_disk(tmp_path):
    session = session_with(reply('{"links": "?api_key=secret"}'))
    client = NASAClient(
        api_key="secret", techport_token="token", session=session,
        policy=RequestPolicy(cache_dir=tmp_path),
    )
    client.neo_lookup(1)
    client.techport_project(1)
    assert list(tmp_path.iterdir()) == []


def test_clear_forgets_everything_but_other_files(tmp_path):
    session, default = session_with(reply()), RequestPolicy(cache_dir=tmp_path)
    (tmp_path / "notes.json").write_text("keep")
    default.get(session, URL)
    default.clear()
    assert [path.name for path in tmp_path.iterdir()] == ["notes.json"]
    default.get(session, URL)
    assert session.get.call_count == 2


def test_satellite_tools_cache_ttl_reaches_the_client():
    assert SatelliteTools(cache_ttl=5).client.policy.ttl(CELESTRAK) == 5


@pytest.mark.parametrize(
    "options",
    [{"cache_ttl": -1}, {"cache_ttl": {"x": -1}}, {"retries": -1}, {"backoff": -1}, {"max_entries": 0}],
)
def test_invalid_options(options):
    with pytest.raises(ValueError):
        RequestPolicy(**options)


@pytest.mark.parametrize(
    "client_class, method, error_type",
    [
        (ISSClient, "_get", ValueError),
        (ESAClient, "_get", ValueError),
        (ISROClient, "_get", ValueError),
        (NASAClient, "_request", NASAAPIError),
    ],
)
def test_clients_do_not_reuse_a_response_that_fails_to_decode(client_class, method, error_type, tmp_path):
    url = "https://example.test/data"
    request = requests.Request("GET", url).prepare()
    responses = []
    for body in (b"<html>maintenance</html>", b'{"ok": true}'):
        response = requests.Response()
        response.status_code = 200
        response._content = body
        response.encoding = "utf-8"
        response.request = request
        response.url = request.url
        responses.append(response)
    session = requests.Session()
    session.trust_env = False
    session.get = MagicMock(side_effect=responses)
    client = client_class(session=session, policy=RequestPolicy(cache_dir=tmp_path))
    fetch = getattr(client, method)

    with pytest.raises(error_type):
        fetch(url)

    assert fetch(url) == {"ok": True}
    assert fetch(url) == {"ok": True}
    assert session.get.call_count == 2
