"""Tests for aero.performance, checked against numerical integration of the motion."""

import math

import pytest

from aero import performance
from aero.rocketry import STANDARD_GRAVITY as G

JET = dict(mass=9000.0, rho=1.225, area=29.5)


def test_lift_equals_weight_at_the_stall():
    speed = performance.stall_speed(1100.0, 1.225, 16.2, 1.6)
    assert 0.5 * 1.225 * speed**2 * 16.2 * 1.6 == pytest.approx(1100.0 * G)
    assert speed == pytest.approx(26.07, abs=0.01)


def test_glide_range():
    assert performance.glide_range(1500.0, 9.0) == 13500.0


def test_jet_range_and_endurance_match_integrated_fuel_burn():
    tsfc, ratio, speed, initial, final = 1.7e-5, 17.0, 230.0, 78000.0, 60000.0
    steps = 20000
    burn = (initial - final) / steps
    seconds = sum(
        burn / (tsfc * (final + (index + 0.5) * burn) * G / ratio) for index in range(steps)
    )
    assert performance.jet_endurance(tsfc, ratio, initial, final) == pytest.approx(seconds)
    assert performance.jet_range(speed, tsfc, ratio, initial, final) == pytest.approx(
        speed * seconds
    )


def test_propeller_range_matches_integrated_fuel_burn():
    efficiency, psfc, ratio, initial, final = 0.8, 8.45e-8, 11.0, 1100.0, 950.0
    steps = 20000
    burn = (initial - final) / steps
    # Distance per kilogram: speed cancels, since power is drag times speed.
    distance = sum(
        burn * efficiency / (psfc * (final + (index + 0.5) * burn) * G / ratio)
        for index in range(steps)
    )
    assert performance.propeller_range(efficiency, psfc, ratio, initial, final) == pytest.approx(
        distance
    )


def roll(force, top_speed, mass):
    """Integrate m v dv / F(v) from rest to ``top_speed``."""
    steps = 20000
    dv = top_speed / steps
    return sum(mass * v * dv / force(v) for v in ((i + 0.5) * dv for i in range(steps)))


def test_takeoff_roll_is_close_to_the_integrated_motion():
    speed = 1.2 * performance.stall_speed(cl_max=1.0, **JET)

    def force(v):
        q = 0.5 * 1.225 * v * v * 29.5
        return 32000.0 - q * 0.025 - 0.02 * (9000.0 * G - q * 0.1)

    found = performance.takeoff_ground_roll(
        thrust=32000.0, cl_max=1.0, cl=0.1, cd=0.025, friction=0.02, **JET
    )
    assert found == pytest.approx(roll(force, speed, 9000.0), rel=0.01)


def test_takeoff_rejects_unreachable_speed():
    with pytest.raises(ValueError, match="thrust is too low"):
        performance.takeoff_ground_roll(
            1000, 1000, 1.225, 16, 1.5, cd=0.1
        )


def test_landing_roll_is_close_to_the_integrated_motion():
    speed = 1.3 * performance.stall_speed(cl_max=2.5, **JET)

    def force(v):
        return 0.5 * 1.225 * v * v * 29.5 * 0.1 + 0.4 * 9000.0 * G

    found = performance.landing_ground_roll(cl_max=2.5, cd=0.1, **JET)
    assert found == pytest.approx(roll(force, speed, 9000.0), rel=0.01)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"cd": 0.1, "friction": 0.0},
        {"cl": 1.0, "cd": 0.0, "friction": 0.4},
    ],
)
def test_landing_roll_rejects_no_braking_force(kwargs):
    with pytest.raises(ValueError, match="braking force|friction"):
        performance.landing_ground_roll(cl_max=1.5, **JET, **kwargs)


@pytest.mark.parametrize(
    "call",
    [
        lambda: performance.stall_speed(0.0, 1.2, 16.0, 1.5),
        lambda: performance.stall_speed(1.0, math.nan, 16.0, 1.5),
        lambda: performance.glide_range(-1.0, 9.0),
        lambda: performance.jet_range(0.0, 1e-5, 17.0, 2.0, 1.0),
        lambda: performance.jet_endurance(1e-5, 17.0, 1.0, 2.0),
        lambda: performance.propeller_range(1.1, 1e-7, 10.0, 2.0, 1.0),
        lambda: performance.takeoff_ground_roll(thrust=10.0, cl_max=1.0, **JET),
        lambda: performance.landing_ground_roll(cl_max=1.0, friction=0.0, **JET),
    ],
)
def test_invalid_inputs(call):
    with pytest.raises(ValueError):
        call()
