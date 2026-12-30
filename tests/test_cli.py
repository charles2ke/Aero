"""Tests for the aero command. Satellite data is stubbed."""

import importlib.util
import json
import subprocess
import sys
from unittest.mock import DEFAULT, MagicMock

import pytest
import requests

from aero import __version__, cli, orbital

needs_sgp4 = pytest.mark.skipif(
    importlib.util.find_spec("sgp4") is None, reason="needs the satellite extra"
)

ISS = {
    "OBJECT_NAME": "ISS (ZARYA)", "OBJECT_ID": "1998-067A",
    "EPOCH": "2014-01-20T22:23:04.000416", "MEAN_MOTION": 15.4981535,
    "ECCENTRICITY": 0.0003572, "INCLINATION": 51.6498, "RA_OF_ASC_NODE": 109.4756,
    "ARG_OF_PERICENTER": 55.9686, "MEAN_ANOMALY": 274.8005, "NORAD_CAT_ID": 25544,
    "BSTAR": 0.000182, "MEAN_MOTION_DOT": 0.00009878, "MEAN_MOTION_DDOT": 0,
}


@pytest.fixture
def celestrak(monkeypatch, tmp_path):
    """Stub the network and keep the disk cache in a temporary directory."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    response = requests.Response()
    response.status_code = 200
    response._content = json.dumps([ISS]).encode()

    def describe_request(url, params=None, **kwargs):
        # The request policy only caches responses that say what was asked.
        response.request = requests.Request("GET", url, params=params).prepare()
        response.url = response.request.url
        return DEFAULT

    get = MagicMock(return_value=response, side_effect=describe_request)
    monkeypatch.setattr(requests.Session, "get", get)
    return get


def run_json(capsys, *arguments):
    assert cli.main([*arguments, "--json"]) == 0
    return json.loads(capsys.readouterr().out)


def test_atmosphere(capsys):
    result = run_json(capsys, "atmosphere", "5000")
    assert result["temperature_k"] == pytest.approx(255.65)
    assert result["density_kg_m3"] == pytest.approx(0.7361, abs=1e-4)
    assert cli.main(["atmosphere", "5000"]) == 0
    assert "temperature_k: 255.65\n" in capsys.readouterr().out


def test_orbit_and_hohmann(capsys):
    assert run_json(capsys, "orbit", "400000")["speed_m_s"] == pytest.approx(7668.6, abs=0.1)
    result = run_json(capsys, "hohmann", "300000", "35786000")
    burns = orbital.hohmann_delta_v(
        orbital.EARTH_MU, orbital.EARTH_RADIUS + 3e5, orbital.EARTH_RADIUS + 35.786e6
    )
    assert result["total_m_s"] == pytest.approx(sum(burns))


def test_invalid_values_exit_with_an_error(capsys):
    assert cli.main(["atmosphere", "1e9"]) == 1
    assert capsys.readouterr().err.startswith("aero: ")


@pytest.mark.parametrize(
    "arguments",
    [
        ["orbit", "nan"],
        ["orbit", "inf"],
        ["orbit", "-1000"],
        ["hohmann", "nan", "7e6"],
        ["hohmann", "300000", "nan"],
        ["hohmann", "-1000", "7e6"],
    ],
)
def test_orbital_altitudes_must_be_finite_and_non_negative(arguments, capsys):
    assert cli.main([*arguments, "--json"]) == 1
    assert "altitude" in capsys.readouterr().err


def test_oversized_finite_orbit_altitude_exits_gracefully(capsys):
    assert cli.main(["orbit", "1e308", "--json"]) == 1
    error = capsys.readouterr().err
    assert error.startswith("aero: ")
    assert "Traceback" not in error


@needs_sgp4
def test_passes_use_the_disk_cache_between_runs(celestrak, capsys):
    arguments = [
        "passes", "25544", "--lat", "40", "--lon", "-75", "--start", "2014-01-21T00:00:00Z",
    ]
    result = run_json(capsys, *arguments)
    assert result["count"] >= 1
    assert cli.main(arguments) == 0
    out = capsys.readouterr().out
    assert "ISS (ZARYA) (25544)" in out and "max" in out
    assert celestrak.call_count == 1


@needs_sgp4
def test_position(celestrak, capsys):
    result = run_json(capsys, "position", "25544", "--time", "2014-01-21T06:28:00Z")
    assert result["altitude_km"] == pytest.approx(420, abs=20)
    # An observer needs both coordinates.
    assert cli.main(["position", "25544", "--lat", "40"]) == 1


def test_failed_requests_exit_with_an_error(celestrak, capsys):
    celestrak.return_value.status_code = 403
    assert cli.main(["passes", "25544", "--lat", "40", "--lon", "-75"]) == 1
    assert "403" in capsys.readouterr().err


def test_python_dash_m_aero():
    result = subprocess.run(
        [sys.executable, "-m", "aero", "--version"], capture_output=True, text=True
    )
    assert result.stdout.strip() == f"aero {__version__}"
