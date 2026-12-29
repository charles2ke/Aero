"""Tests for aero.units. Those that need Astropy are skipped without the units extra."""

import importlib
import inspect
import sys

import pytest

from aero import aerodynamics, orbital, rocketry, tracking, units

MODULES = list(units._RESULTS)


@pytest.mark.parametrize("name", MODULES)
def test_every_calculation_function_has_units(name):
    module = importlib.import_module(f"aero.{name}")
    functions = {
        key: value for key, value in vars(module).items()
        if inspect.isfunction(value) and not key.startswith("_")
        and value.__module__ == module.__name__
    }
    for skipped in ("satrec", "passes"):
        functions.pop(skipped, None)
    assert set(units._RESULTS[name]) == set(functions)
    used = {arg for function in functions.values() for arg in inspect.signature(function).parameters}
    assert set(units._ARGUMENTS[name]) == used


def test_missing_astropy_gives_an_install_hint(monkeypatch):
    monkeypatch.setitem(sys.modules, "astropy", None)
    with pytest.raises(ImportError, match=r"charles2ke-aero\[units\]"):
        units.with_units(orbital.orbital_period)


def test_units_are_converted_both_ways():
    u = pytest.importorskip("astropy.units")
    mu = orbital.EARTH_MU * u.m**3 / u.s**2
    period = units.with_units(orbital.orbital_period)(mu, 6778.0 * u.km)
    assert period.to_value(u.min) == pytest.approx(
        orbital.orbital_period(orbital.EARTH_MU, 6.778e6) / 60
    )


def test_plain_numbers_and_wrong_units_are_rejected():
    u = pytest.importorskip("astropy.units")
    lift = units.with_units(aerodynamics.lift)
    good = (1.2 * u.kg / u.m**3, 50 * u.m / u.s, 16 * u.m**2, 0.5)
    assert lift(*good).to_value(u.N) == pytest.approx(aerodynamics.lift(1.2, 50, 16, 0.5))
    with pytest.raises(TypeError, match="velocity"):
        lift(good[0], 50, *good[2:])
    with pytest.raises(TypeError, match="area"):
        lift(*good[:2], 16 * u.m, 0.5)


def test_vectors_and_elements():
    u = pytest.importorskip("astropy.units")
    mu = orbital.EARTH_MU * u.m**3 / u.s**2
    r, v = [7000.0, 0.0, 0.0] * u.km, [0.0, 5.0, 6.0] * u.km / u.s
    elements = units.with_units(orbital.elements_from_state)(mu, r, v)
    assert isinstance(elements, orbital.OrbitalElements)
    assert elements.inclination.unit == u.deg
    found_r, found_v = units.with_units(orbital.state_from_elements)(mu, elements)
    assert found_r.to_value(u.km) == pytest.approx(r.value)
    assert found_v.to_value(u.km / u.s) == pytest.approx(v.value, abs=1e-9)
    assert units.with_units(orbital.sample_orbit)(mu, elements, count=5).shape == (5, 3)


def test_sequences_of_mixed_units():
    u = pytest.importorskip("astropy.units")
    stages = [(3.0 * u.km / u.s, 1.0 * u.t, 9000.0 * u.kg)]
    found = units.with_units(rocketry.stage_delta_v)(stages, payload_mass=500.0 * u.kg)
    assert found.to_value(u.m / u.s) == pytest.approx(
        rocketry.stage_delta_v([(3000.0, 1000.0, 9000.0)], 500.0)
    )


def test_path_loss_is_in_decibels():
    u = pytest.importorskip("astropy.units")
    loss = units.with_units(tracking.free_space_path_loss)(1000 * u.km, 145.8 * u.MHz)
    assert loss.to_value(u.dB) == pytest.approx(tracking.free_space_path_loss(1e6, 145.8e6))


def test_unknown_functions_are_rejected():
    pytest.importorskip("astropy.units")
    for function in (tracking.passes, len):
        with pytest.raises(ValueError):
            units.with_units(function)
