import math

import pytest

from aero import orbital


def test_circular_orbital_velocity_low_earth_orbit():
    radius = orbital.EARTH_RADIUS + 400000.0  # 400 km altitude, like the ISS
    v = orbital.circular_orbital_velocity(orbital.EARTH_MU, radius)
    # ISS orbital speed is approximately 7.66 km/s.
    assert v == pytest.approx(7660, rel=1e-2)


def test_orbital_velocity_matches_circular_case():
    radius = orbital.EARTH_RADIUS + 400000.0
    v_vis_viva = orbital.orbital_velocity(orbital.EARTH_MU, radius, radius)
    v_circular = orbital.circular_orbital_velocity(orbital.EARTH_MU, radius)
    assert v_vis_viva == pytest.approx(v_circular)


def test_orbital_period_matches_known_value():
    # Geostationary orbit period should be one sidereal day (~86164 s).
    geo_radius = 42164000.0
    period = orbital.orbital_period(orbital.EARTH_MU, geo_radius)
    assert period == pytest.approx(86164, rel=1e-3)


def test_escape_velocity_earth_surface():
    v_esc = orbital.escape_velocity(orbital.EARTH_MU, orbital.EARTH_RADIUS)
    assert v_esc == pytest.approx(11186, rel=1e-3)


def test_escape_velocity_is_sqrt2_times_circular_velocity():
    radius = orbital.EARTH_RADIUS + 400000.0
    v_circular = orbital.circular_orbital_velocity(orbital.EARTH_MU, radius)
    v_esc = orbital.escape_velocity(orbital.EARTH_MU, radius)
    assert v_esc == pytest.approx(v_circular * math.sqrt(2))


@pytest.mark.parametrize("radius", [0, -1])
def test_non_positive_radius_raises(radius):
    with pytest.raises(ValueError):
        orbital.circular_orbital_velocity(orbital.EARTH_MU, radius)
    with pytest.raises(ValueError):
        orbital.escape_velocity(orbital.EARTH_MU, radius)


def test_hohmann_transfer_to_geostationary_altitude():
    # 400 km to 35,786 km altitude above a 6,371 km mean Earth radius.
    initial, final = 6771000.0, 42157000.0
    burn1, burn2 = orbital.hohmann_delta_v(orbital.EARTH_MU, initial, final)
    assert burn1 == pytest.approx(2399, abs=1)
    assert burn2 == pytest.approx(1457, abs=1)


def test_hohmann_transfer_time_is_half_the_transfer_orbit():
    seconds = orbital.hohmann_transfer_time(orbital.EARTH_MU, 6571000.0, 42157000.0)
    assert seconds == pytest.approx(18923.6, abs=0.1)


def test_hohmann_lowering_an_orbit_reverses_the_burns():
    low, high = orbital.EARTH_RADIUS + 400000.0, 42164000.0
    raise_burns = orbital.hohmann_delta_v(orbital.EARTH_MU, low, high)
    lower_burns = orbital.hohmann_delta_v(orbital.EARTH_MU, high, low)
    assert lower_burns == pytest.approx(raise_burns[::-1])
    assert all(burn > 0 for burn in lower_burns)


def test_hohmann_between_equal_orbits_needs_no_burns():
    radius = orbital.EARTH_RADIUS + 400000.0
    assert orbital.hohmann_delta_v(orbital.EARTH_MU, radius, radius) == pytest.approx(
        (0.0, 0.0), abs=1e-9
    )


@pytest.mark.parametrize(
    "mu, initial, final",
    [(0, 7e6, 4e7), (orbital.EARTH_MU, 0, 4e7), (orbital.EARTH_MU, 7e6, -1)],
)
def test_hohmann_rejects_invalid_inputs(mu, initial, final):
    with pytest.raises(ValueError):
        orbital.hohmann_delta_v(mu, initial, final)
    with pytest.raises(ValueError):
        orbital.hohmann_transfer_time(mu, initial, final)


# -- maneuvers, elements, propagation and Lambert ---------------------------
#
# Reference values come from Vallado, "Fundamentals of Astrodynamics and
# Applications", and Curtis, "Orbital Mechanics for Engineering Students".

VALLADO_MU = 3.986004415e14


def km(*values):
    return tuple(1000.0 * value for value in values)


def assert_vector(actual, expected, tolerance):
    assert math.dist(actual, expected) < tolerance


def test_bielliptic_matches_vallado():
    radii = [6378137.0 + 1000.0 * h for h in (191.34411, 503873.0, 376310.0)]
    first, second, third = orbital.bielliptic_delta_v(VALLADO_MU, *radii)
    assert abs(first) + abs(second) + abs(third) == pytest.approx(3904.057, abs=0.1)
    assert orbital.bielliptic_transfer_time(VALLADO_MU, *radii) / 3600 == pytest.approx(
        593.92, abs=0.01
    )


def test_bielliptic_through_the_final_radius_is_a_hohmann_transfer():
    low, high = 7.0e6, 4.2e7
    first, second, third = orbital.bielliptic_delta_v(orbital.EARTH_MU, low, high, high)
    assert (first, second) == pytest.approx(
        orbital.hohmann_delta_v(orbital.EARTH_MU, low, high)
    )
    assert third == pytest.approx(0.0, abs=1e-9)


def test_bielliptic_rejects_a_low_intermediate_radius():
    with pytest.raises(ValueError):
        orbital.bielliptic_delta_v(orbital.EARTH_MU, 7.0e6, 8.0e6, 4.2e7)
    with pytest.raises(ValueError):
        orbital.bielliptic_transfer_time(orbital.EARTH_MU, 7.0e6, 8.0e6, 4.2e7)


def test_plane_change_matches_vallado():
    assert orbital.plane_change_delta_v(5892.311, 5892.311, 15.0) == pytest.approx(
        1538.202, abs=0.01
    )


def test_plane_change_limits():
    assert orbital.plane_change_delta_v(3000.0, 5000.0, 0.0) == pytest.approx(2000.0)
    assert orbital.plane_change_delta_v(3000.0, 5000.0, 180.0) == pytest.approx(8000.0)
    with pytest.raises(ValueError):
        orbital.plane_change_delta_v(3000.0, 5000.0, 181.0)
    with pytest.raises(ValueError):
        orbital.plane_change_delta_v(-1.0, 5000.0, 10.0)


def test_elements_match_vallado():
    elements = orbital.elements_from_state(
        VALLADO_MU, km(6524.834, 6862.875, 6448.296), km(4.901327, 5.533756, -1.976341)
    )
    assert elements.semi_major_axis == pytest.approx(36127343, rel=1e-5)
    assert elements.eccentricity == pytest.approx(0.832853, abs=1e-5)
    assert elements[2:] == pytest.approx((87.870, 227.898, 53.38, 92.335), abs=0.01)


def test_elements_match_curtis():
    elements = orbital.elements_from_state(
        3.986e14, km(-6045.0, -3490.0, 2500.0), km(-3.457, 6.618, 2.533)
    )
    assert elements.semi_major_axis == pytest.approx(8788e3, rel=1e-3)
    assert elements.eccentricity == pytest.approx(0.1712, abs=1e-4)
    assert elements[2:] == pytest.approx((153.25, 255.28, 20.07, 28.45), abs=0.01)


@pytest.mark.parametrize("eccentricity", [0.0, 0.001, 0.3, 0.95, 1.5, 4.0])
@pytest.mark.parametrize("inclination", [0.0, 28.5, 90.0, 135.0, 180.0])
def test_elements_round_trip(eccentricity, inclination):
    periapsis = 7.0e6
    axis = periapsis / (1.0 - eccentricity)
    for anomaly in (0.0, 45.0, 100.0, 259.0):
        elements = (axis, eccentricity, inclination, 40.0, 60.0, anomaly)
        r, v = orbital.state_from_elements(orbital.EARTH_MU, elements)
        found = orbital.elements_from_state(orbital.EARTH_MU, r, v)
        again_r, again_v = orbital.state_from_elements(orbital.EARTH_MU, found)
        assert_vector(again_r, r, 1e-3)
        assert_vector(again_v, v, 1e-6)
        assert found.semi_major_axis == pytest.approx(axis, rel=1e-9)
        assert found.eccentricity == pytest.approx(eccentricity, abs=1e-9)
        assert found.inclination == pytest.approx(inclination, abs=1e-6)
        if eccentricity and inclination not in (0.0, 180.0):
            assert found[3:5] == pytest.approx((40.0, 60.0), abs=1e-6)
            difference = math.remainder(found.true_anomaly - anomaly, 360.0)
            assert difference == pytest.approx(0.0, abs=1e-6)


@pytest.mark.parametrize(
    "position, velocity",
    [
        ((0.0, 0.0, 0.0), (7500.0, 0.0, 0.0)),
        ((7.0e6, 0.0, 0.0), (7500.0, 0.0, 0.0)),
        ((7.0e6, 0.0), (0.0, 7500.0, 0.0)),
        ((math.nan, 0.0, 0.0), (0.0, 7500.0, 0.0)),
        ((7.0e6, 0.0, 0.0), (0.0, math.sqrt(2 * orbital.EARTH_MU / 7.0e6), 0.0)),
    ],
)
def test_elements_reject_undefined_orbits(position, velocity):
    with pytest.raises(ValueError):
        orbital.elements_from_state(orbital.EARTH_MU, position, velocity)


@pytest.mark.parametrize(
    "elements",
    [
        (7.0e6, 1.0, 0.0, 0.0, 0.0, 0.0),
        (7.0e6, 1.5, 0.0, 0.0, 0.0, 0.0),
        (-7.0e6, 0.5, 0.0, 0.0, 0.0, 0.0),
        (7.0e6, 0.1, 181.0, 0.0, 0.0, 0.0),
        (-7.0e6, 1.5, 0.0, 0.0, 0.0, 180.0),
    ],
)
def test_state_rejects_impossible_elements(elements):
    with pytest.raises(ValueError):
        orbital.state_from_elements(orbital.EARTH_MU, elements)


def test_kepler_equation_matches_vallado():
    # Vallado example 2-1: M = 235.4 degrees and e = 0.4 give E = 220.512074 degrees.
    half = math.radians(220.512074) / 2
    expected = math.degrees(
        2 * math.atan2(math.sqrt(1.4) * math.sin(half), math.sqrt(0.6) * math.cos(half))
    )
    assert orbital.mean_to_true_anomaly(235.4, 0.4) % 360 == pytest.approx(
        expected % 360, abs=1e-5
    )


@pytest.mark.parametrize("eccentricity", [0.0, 0.4, 0.99, 1.01, 3.0])
def test_anomalies_round_trip(eccentricity):
    for anomaly in (-80.0, 0.0, 1e-3, 70.0):
        mean = orbital.true_to_mean_anomaly(anomaly, eccentricity)
        found = orbital.mean_to_true_anomaly(mean, eccentricity)
        assert math.remainder(found - anomaly, 360.0) == pytest.approx(0.0, abs=1e-8)


def test_propagate_matches_vallado():
    r, v = orbital.propagate(
        VALLADO_MU,
        km(1131.340, -2282.343, 6672.423),
        km(-5.64305, 4.30333, 2.42879),
        40 * 60,
    )
    assert_vector(r, km(-4219.7527, 4363.0292, -3958.7666), 10.0)
    assert_vector(v, km(3.689866, -1.916735, -6.112511), 0.01)


@pytest.mark.parametrize("eccentricity", [0.0, 0.2, 0.9, 1.8])
def test_propagators_agree(eccentricity):
    elements = (7.0e6 / (1 - eccentricity), eccentricity, 51.6, 10.0, 20.0, 30.0)
    r, v = orbital.state_from_elements(orbital.EARTH_MU, elements)
    for seconds in (-20000.0, 0.0, 100.0, 90000.0):
        later = orbital.propagate_elements(orbital.EARTH_MU, elements, seconds)
        expected_r, expected_v = orbital.state_from_elements(orbital.EARTH_MU, later)
        found_r, found_v = orbital.propagate(orbital.EARTH_MU, r, v, seconds)
        assert_vector(found_r, expected_r, 0.1)
        assert_vector(found_v, expected_v, 1e-4)


def test_propagate_returns_after_one_period():
    elements = (2.0e7, 0.5, 30.0, 10.0, 20.0, 30.0)
    r, v = orbital.state_from_elements(orbital.EARTH_MU, elements)
    period = orbital.orbital_period(orbital.EARTH_MU, 2.0e7)
    assert_vector(orbital.propagate(orbital.EARTH_MU, r, v, period)[0], r, 0.01)


def test_propagate_handles_a_parabola():
    v = math.sqrt(2 * orbital.EARTH_MU / 7.0e6)
    r1, v1 = orbital.propagate(orbital.EARTH_MU, (7.0e6, 0.0, 0.0), (0.0, v, 0.0), 5000.0)
    energy = math.hypot(*v1) ** 2 / 2 - orbital.EARTH_MU / math.hypot(*r1)
    assert energy == pytest.approx(0.0, abs=1.0)
    # Barker's equation for the time since periapsis.
    half = math.tan(math.atan2(r1[1], r1[0]) / 2)
    seconds = 0.5 * math.sqrt(14.0e6**3 / orbital.EARTH_MU) * (half + half**3 / 3)
    assert seconds == pytest.approx(5000.0, rel=1e-9)


def test_inbound_near_parabolic_propagation_preserves_position():
    mu = 1.32712440018e20
    elements = (1e16, 0.9999999, 0.0, 0.0, 0.0, 359.9)
    r, v = orbital.state_from_elements(mu, elements)
    later = orbital.propagate_elements(mu, elements, 0.0)
    later_r, later_v = orbital.state_from_elements(mu, later)
    assert later.true_anomaly == pytest.approx(359.9, abs=1e-9)
    assert math.dist(later_r, r) < 1e-3
    assert math.dist(later_v, v) < 1e-6


def test_inbound_near_parabolic_nonzero_propagation_agrees():
    mu = 1.32712440018e20
    elements = (1e16, 0.9999999, 0.0, 0.0, 0.0, 359.9)
    r, v = orbital.state_from_elements(mu, elements)
    for seconds in (1000.0, -1000.0):
        later = orbital.propagate_elements(mu, elements, seconds)
        expected_r, expected_v = orbital.state_from_elements(mu, later)
        found_r, found_v = orbital.propagate(mu, r, v, seconds)
        assert math.dist(found_r, expected_r) < 1.0
        assert math.dist(found_v, expected_v) < 1e-3


@pytest.mark.parametrize("anomaly", [-120.0, 120.0])
@pytest.mark.parametrize("seconds", [-1000.0, 0.0, 1000.0])
def test_hyperbolic_propagation_preserves_unbounded_mean_anomaly(anomaly, seconds):
    mu = orbital.EARTH_MU
    elements = (-7.0e6, 1.5, 51.6, 10.0, 20.0, anomaly)
    mean = orbital.true_to_mean_anomaly(anomaly, elements[1])
    assert abs(mean) > 180.0
    assert orbital.mean_to_true_anomaly(mean, elements[1]) == pytest.approx(anomaly)
    mean_motion = math.sqrt(mu / abs(elements[0])) / abs(elements[0])
    expected = orbital.mean_to_true_anomaly(
        mean + math.degrees(mean_motion * seconds), elements[1]
    ) % 360.0
    later = orbital.propagate_elements(mu, elements, seconds)
    assert later.true_anomaly == pytest.approx(expected, abs=1e-10)


def test_sample_orbit_closes_and_stays_between_the_apsides():
    points = orbital.sample_orbit(orbital.EARTH_MU, (2.0e7, 0.5, 30.0, 0.0, 0.0, 77.0), 91)
    assert len(points) == 91
    assert_vector(points[0], points[-1], 1e-3)
    distances = [math.hypot(*point) for point in points]
    assert min(distances) == pytest.approx(1.0e7, rel=1e-6)
    assert max(distances) == pytest.approx(3.0e7, rel=1e-2)
    with pytest.raises(ValueError):
        orbital.sample_orbit(orbital.EARTH_MU, (-2.0e7, 1.5, 0.0, 0.0, 0.0, 0.0))


@pytest.mark.parametrize(
    "mu, r1, r2, seconds, prograde, v1, v2",
    [
        (
            VALLADO_MU, (15945.34, 0, 0), (12214.83899, 10249.46731, 0), 76 * 60, True,
            (2.058913, 2.915965, 0), (-3.451565, 0.910315, 0),
        ),
        (
            VALLADO_MU, (15945.34, 0, 0), (12214.83899, 10249.46731, 0), 76 * 60, False,
            (-3.811158, -2.003854, 0), (4.207569, 0.914724, 0),
        ),
        (
            3.986e14, (5000, 10000, 2100), (-14600, 2500, 7000), 3600, True,
            (-5.9925, 1.9254, 3.2456), (-3.3125, -4.1966, -0.38529),
        ),
    ],
)
def test_lambert_matches_published_cases(mu, r1, r2, seconds, prograde, v1, v2):
    found1, found2 = orbital.lambert(mu, km(*r1), km(*r2), seconds, prograde)
    assert_vector(found1, km(*v1), 0.1)
    assert_vector(found2, km(*v2), 0.1)


@pytest.mark.parametrize("seconds", [300.0, 3000.0, 1.0e5, 1.0e7])
@pytest.mark.parametrize("prograde", [True, False])
def test_lambert_reaches_the_target(seconds, prograde):
    r1, r2 = (7.0e6, 1.0e6, 5.0e5), (-2.0e7, 3.0e7, 8.0e6)
    v1, v2 = orbital.lambert(orbital.EARTH_MU, r1, r2, seconds, prograde)
    arrival, velocity = orbital.propagate(orbital.EARTH_MU, r1, v1, seconds)
    assert math.dist(arrival, r2) < 1.0
    assert math.dist(velocity, v2) < 1e-3
    assert (r1[0] * v1[1] - r1[1] * v1[0] > 0) == prograde


def test_propagation_converges_on_a_steep_near_radial_transfer():
    r1, r2 = (7.0e6, 0.0, 0.0), (-1.5e7, -2.5e7, 0.0)
    v1, _ = orbital.lambert(orbital.EARTH_MU, r1, r2, 3.0)
    arrival, _ = orbital.propagate(orbital.EARTH_MU, r1, v1, 3.0)
    # Cancellation limits the precision of this extreme orbit.
    assert math.dist(arrival, r2) < 1e-2 * math.hypot(*r2)


def test_tiny_anomaly_of_a_nearly_parabolic_hyperbola_converges():
    assert 0.0 <= orbital.mean_to_true_anomaly(8.9e-250, 1.0000000002567249) < 1e-9


def test_root_finder_raises_instead_of_returning_an_unconverged_value():
    with pytest.raises(ValueError, match="did not converge"):
        orbital._increasing_root(lambda x: (1.0, 1.0e9), 0.0, 1.0e3)


def test_lambert_rejects_undefined_problems():
    r = (7.0e6, 0.0, 0.0)
    for target in ((-8.0e6, 0.0, 0.0), (8.0e6, 0.0, 0.0), (0.0, 0.0, 0.0)):
        with pytest.raises(ValueError):
            orbital.lambert(orbital.EARTH_MU, r, target, 3000.0)
    with pytest.raises(ValueError):
        orbital.lambert(orbital.EARTH_MU, r, (0.0, 8.0e6, 0.0), 0.0)
