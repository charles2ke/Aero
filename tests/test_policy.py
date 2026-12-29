"""Tests for aero.policy and how the data clients use it. HTTP is stubbed."""

import json
from unittest.mock import MagicMock

import pytest
import requests

from aero import policy
from aero.esa import ESAClient
from aero.isro import ISROClient
from aero.iss import ISSClient
from aero.mcp_server import SatelliteTools
from aero.nasa import NASAClient
from aero.policy import RequestPolicy
from aero.satellite import SatelliteAPIError, SatelliteClient

URL = "https://example.org/data"
CELESTRAK = "https://celestrak.org/NORAD/elements/gp.php"
LAUNCHES = "https://ll.thespacedevs.com/2.3.0/launches/"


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


def test_disk_cache_lasts_between_policies(tmp_path, clock):
    session = session_with(reply('["é"]'))
    first = RequestPolicy(cache_dir=tmp_path / "new")
    first.get(session, CELESTRAK, params={"CATNR": 25544})
    clock[0] += 7000
    second = RequestPolicy(cache_dir=tmp_path / "new")
    assert second.get(session, CELESTRAK, params={"CATNR": 25544}).json() == ["é"]
    assert session.get.call_count == 1
    clock[0] += 200
    second.get(session, CELESTRAK, params={"CATNR": 25544})
    assert session.get.call_count == 2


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
