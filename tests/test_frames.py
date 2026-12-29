"""Tests for aero.frames.

The state vectors are Vallado's example of 6 April 2004, 07:51:28.386009
UTC (Vallado et al., "Revisiting Spacetrack Report #3", 2006, appendix C).
Astropy 8.0.3 gives the same results to within 7 cm.
"""

import math
from datetime import datetime, timedelta, timezone

import pytest

from aero import frames

WHEN = datetime(2004, 4, 6, 7, 51, 28, 386009, tzinfo=timezone.utc)
IERS = {"ut1_utc": -0.4399619, "polar_motion": (-0.140682, 0.333309)}
STATES = {
    "TEME": (
        (5094180.16210, 6127644.65950, 6380344.53270),
        (-4746.131487, 785.818041, 5531.931288),
    ),
    "GCRS": (
        (5102508.959, 6123011.403, 6378136.925),
        (-4743.220161, 790.536495, 5533.755724),
    ),
    "ITRS": (
        (-1033479.3830, 7901295.2754, 6380356.5958),
        (-3225.636520, -2872.451450, 5531.924446),
    ),
}


@pytest.mark.parametrize("source", STATES)
@pytest.mark.parametrize("target", STATES)
def test_convert_state_matches_vallado(source, target):
    r, v = frames.convert_state(*STATES[source], source, target, WHEN, **IERS)
    assert math.dist(r, STATES[target][0]) < 0.1
    assert math.dist(v, STATES[target][1]) < 1e-4


def test_common_names_are_accepted():
    state = STATES["TEME"]
    assert frames.convert_state(*state, "teme", "eci", WHEN) == frames.convert_state(
        *state, "TEME", "GCRS", WHEN
    )
    assert frames.convert_state(*state, "TEME", "ECEF", WHEN) == frames.convert_state(
        *state, "TEME", "ITRS", WHEN
    )


@pytest.mark.parametrize("source", STATES)
@pytest.mark.parametrize("target", STATES)
def test_round_trip(source, target):
    r, v = STATES["GCRS"]
    there = frames.convert_state(r, v, source, target, WHEN, **IERS)
    back = frames.convert_state(*there, target, source, WHEN, **IERS)
    assert math.dist(back[0], r) < 1e-6
    assert math.dist(back[1], v) < 1e-9


def test_fixed_ground_point_has_no_itrs_velocity():
    r = frames.itrs_from_geodetic(0.0, 10.0)
    inertial = frames.convert_state(r, (0.0, 0.0, 0.0), "ITRS", "GCRS", WHEN)
    assert math.hypot(*inertial[1]) == pytest.approx(465.1, abs=0.1)


def test_naive_times_are_utc():
    state = STATES["TEME"]
    local = WHEN.astimezone(timezone(timedelta(hours=5)))
    expected = frames.convert_state(*state, "TEME", "ITRS", WHEN)
    for when in (WHEN.replace(tzinfo=None), local):
        assert frames.convert_state(*state, "TEME", "ITRS", when) == expected


def test_geodetic_round_trip():
    for place in ((53.35, -6.26, 20.0), (-90.0, 0.0, 0.0), (0.0, 180.0, 4.0e5)):
        found = frames.geodetic_from_itrs(frames.itrs_from_geodetic(*place))
        assert found == pytest.approx(place, abs=1e-6)
    assert frames.itrs_from_geodetic(0.0, 0.0) == pytest.approx((6378137.0, 0.0, 0.0))


def test_invalid_inputs():
    state = STATES["TEME"]
    with pytest.raises(ValueError, match="unknown frame"):
        frames.convert_state(*state, "TEME", "B1950", WHEN)
    with pytest.raises(TypeError):
        frames.convert_state(*state, "TEME", "GCRS", "2004-04-06")
    with pytest.raises(ValueError):
        frames.convert_state((1.0, 2.0), state[1], "TEME", "GCRS", WHEN)
    with pytest.raises(ValueError):
        frames.convert_state(*state, "TEME", "ITRS", WHEN, ut1_utc=math.nan)
    with pytest.raises(ValueError):
        frames.geodetic_from_itrs((0.0, 0.0, 0.0))
    with pytest.raises(ValueError):
        frames.itrs_from_geodetic(91.0, 0.0)
