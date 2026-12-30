"""Runs the scripts in examples/ with satellite data stubbed out."""

import csv
import importlib.util
import io
import pathlib
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

EXAMPLES = pathlib.Path(__file__).resolve().parent.parent / "examples"
needs_sgp4 = pytest.mark.skipif(
    importlib.util.find_spec("sgp4") is None, reason="needs the satellite extra"
)


def load(name):
    spec = importlib.util.spec_from_file_location(name, EXAMPLES / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def record(name, mean_motion, inclination, **extra):
    return {
        "OBJECT_NAME": name, "EPOCH": "2026-12-28T12:00:00", "MEAN_MOTION": mean_motion,
        "ECCENTRICITY": 0.0005, "INCLINATION": inclination, "RA_OF_ASC_NODE": 120.0,
        "ARG_OF_PERICENTER": 10.0, "MEAN_ANOMALY": 20.0, "BSTAR": 0.0,
        "MEAN_MOTION_DOT": 0.0, "MEAN_MOTION_DDOT": 0.0, **extra,
    }


def test_leo_to_geo_budget():
    total, propellant = load("leo_to_geo_budget").main()
    # About 4.2 km/s is the usual budget from a 28.5 degree low orbit to GEO.
    assert total == pytest.approx(4230, abs=50)
    assert 0 < propellant < 5000


def test_atmosphere_profile():
    output = io.StringIO()
    load("atmosphere_profile").main(output)
    rows = list(csv.DictReader(io.StringIO(output.getvalue())))
    assert len(rows) == 85
    assert float(rows[0]["pressure_pa"]) == pytest.approx(101325)


@needs_sgp4
def test_iss_passes_over_dublin():
    client = MagicMock()
    client.elements.return_value = [record("ISS (ZARYA)", 15.5, 51.64)]
    found = load("iss_passes_over_dublin").main(
        client, datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    )
    assert 3 <= len(found) <= 8
    assert all(item["max_elevation"] >= 10 for item in found)


@needs_sgp4
def test_navic_constellation(capsys):
    client = MagicMock()
    client.navic_elements.return_value = [record("IRNSS-1B", 1.0027, 29.0)]
    rows = load("navic_constellation").main(
        client, datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    )
    assert rows[0][3] == pytest.approx(29.0, abs=0.2)
    assert "IRNSS-1B" in capsys.readouterr().out


def test_every_example_is_tested():
    names = {path.stem for path in EXAMPLES.glob("*.py")}
    source = pathlib.Path(__file__).read_text(encoding="utf-8")
    assert all(f'load("{name}")' in source for name in names)
