"""Two-body orbital mechanics: orbits, transfers and propagation.

All functions assume a two-body Keplerian orbit around a central body,
with distances in meters, speeds in m/s, times in seconds and the standard
gravitational parameter ``mu = G * M`` in m^3/s^2. Angles, including those
in :class:`OrbitalElements`, are in degrees.

Position and velocity vectors are Cartesian, in any inertial frame centered
on the body whose z axis is the reference pole, such as GCRS for the Earth;
:mod:`aero.frames` converts between Earth frames. Perturbations such as
drag and the Earth's oblateness are ignored, so use :mod:`aero.tracking` to
propagate catalogued satellites.
"""

from __future__ import annotations

import math
from typing import Callable, List, NamedTuple, Sequence, Tuple

Vector = Tuple[float, float, float]

# Standard gravitational parameter of Earth, m^3/s^2.
EARTH_MU = 3.986004418e14
EARTH_RADIUS = 6378137.0  # m


def orbital_velocity(mu: float, radius: float, semi_major_axis: float) -> float:
    """Return orbital speed (m/s) via the vis-viva equation.

    ``radius`` is the current distance from the central body and
    ``semi_major_axis`` is the semi-major axis of the orbit. For a
    circular orbit, ``radius == semi_major_axis``.
    """
    if mu <= 0:
        raise ValueError("mu must be positive")
    if radius <= 0 or semi_major_axis <= 0:
        raise ValueError("radius and semi_major_axis must be positive")
    return math.sqrt(mu * (2.0 / radius - 1.0 / semi_major_axis))


def circular_orbital_velocity(mu: float, radius: float) -> float:
    """Return the speed (m/s) required for a circular orbit of given radius."""
    if mu <= 0:
        raise ValueError("mu must be positive")
    if radius <= 0:
        raise ValueError("radius must be positive")
    return math.sqrt(mu / radius)


def orbital_period(mu: float, semi_major_axis: float) -> float:
    """Return the orbital period (s) for a given semi-major axis (m)."""
    if mu <= 0:
        raise ValueError("mu must be positive")
    if semi_major_axis <= 0:
        raise ValueError("semi_major_axis must be positive")
    return 2.0 * math.pi * math.sqrt(semi_major_axis**3 / mu)


def escape_velocity(mu: float, radius: float) -> float:
    """Return the escape velocity (m/s) at a given radius (m)."""
    if mu <= 0:
        raise ValueError("mu must be positive")
    if radius <= 0:
        raise ValueError("radius must be positive")
    return math.sqrt(2.0 * mu / radius)


def _validate_transfer(mu: float, initial_radius: float, final_radius: float) -> None:
    if mu <= 0:
        raise ValueError("mu must be positive")
    if initial_radius <= 0 or final_radius <= 0:
        raise ValueError("initial_radius and final_radius must be positive")


def hohmann_delta_v(
    mu: float, initial_radius: float, final_radius: float
) -> Tuple[float, float]:
    """Return the two burns (m/s) of a Hohmann transfer between circular orbits.

    The transfer moves between coplanar circular orbits of radius
    ``initial_radius`` and ``final_radius`` (m) along half of an ellipse
    that touches both. The first burn enters that ellipse and the second
    circularizes the orbit. Both are returned as positive magnitudes,
    whether the transfer raises or lowers the orbit.
    """
    _validate_transfer(mu, initial_radius, final_radius)
    transfer_axis = (initial_radius + final_radius) / 2.0
    departure = orbital_velocity(mu, initial_radius, transfer_axis) - circular_orbital_velocity(
        mu, initial_radius
    )
    arrival = circular_orbital_velocity(mu, final_radius) - orbital_velocity(
        mu, final_radius, transfer_axis
    )
    return abs(departure), abs(arrival)


def hohmann_transfer_time(mu: float, initial_radius: float, final_radius: float) -> float:
    """Return the coast time (s) of a Hohmann transfer between circular orbits.

    This is half the period of the transfer ellipse, whose semi-major axis
    is the mean of ``initial_radius`` and ``final_radius`` (m).
    """
    _validate_transfer(mu, initial_radius, final_radius)
    return orbital_period(mu, (initial_radius + final_radius) / 2.0) / 2.0


def bielliptic_delta_v(
    mu: float, initial_radius: float, intermediate_radius: float, final_radius: float
) -> Tuple[float, float, float]:
    """Return the three burns (m/s) of a bi-elliptic transfer between circular orbits.

    The first burn raises the apoapsis to ``intermediate_radius`` (m), the
    second, made there, moves the periapsis to ``final_radius`` and the
    third circularizes the orbit. ``intermediate_radius`` must be at least
    as large as both other radii. All burns are positive magnitudes. The
    transfer can beat :func:`hohmann_delta_v` when the radii differ by a
    factor of more than about 11.94.
    """
    _validate_bielliptic(mu, initial_radius, intermediate_radius, final_radius)
    first_axis = (initial_radius + intermediate_radius) / 2.0
    second_axis = (final_radius + intermediate_radius) / 2.0
    return (
        abs(
            orbital_velocity(mu, initial_radius, first_axis)
            - circular_orbital_velocity(mu, initial_radius)
        ),
        abs(
            orbital_velocity(mu, intermediate_radius, second_axis)
            - orbital_velocity(mu, intermediate_radius, first_axis)
        ),
        abs(
            circular_orbital_velocity(mu, final_radius)
            - orbital_velocity(mu, final_radius, second_axis)
        ),
    )


def bielliptic_transfer_time(
    mu: float, initial_radius: float, intermediate_radius: float, final_radius: float
) -> float:
    """Return the coast time (s) of a bi-elliptic transfer between circular orbits.

    This is half the period of each of the two transfer ellipses described
    in :func:`bielliptic_delta_v`.
    """
    _validate_bielliptic(mu, initial_radius, intermediate_radius, final_radius)
    return (
        orbital_period(mu, (initial_radius + intermediate_radius) / 2.0)
        + orbital_period(mu, (final_radius + intermediate_radius) / 2.0)
    ) / 2.0


def _validate_bielliptic(
    mu: float, initial_radius: float, intermediate_radius: float, final_radius: float
) -> None:
    _validate_transfer(mu, initial_radius, final_radius)
    if not intermediate_radius >= max(initial_radius, final_radius):
        raise ValueError(
            "intermediate_radius must be at least as large as initial_radius and final_radius"
        )


def plane_change_delta_v(
    initial_speed: float, final_speed: float, angle: float
) -> float:
    """Return the burn (m/s) that turns the orbital plane by ``angle`` degrees.

    ``initial_speed`` and ``final_speed`` (m/s) are the horizontal speeds
    before and after the burn. Give the same speed twice for a pure plane
    change, or different speeds to combine it with a change of orbit, such
    as the second burn of a transfer to geostationary orbit.
    """
    if initial_speed < 0 or final_speed < 0:
        raise ValueError("initial_speed and final_speed must be non-negative")
    if not 0.0 <= angle <= 180.0:
        raise ValueError("angle must be between 0 and 180 degrees")
    # The law of cosines, arranged to stay accurate for small angles.
    half_sine = math.sin(math.radians(angle) / 2.0)
    return math.hypot(
        final_speed - initial_speed, 2.0 * math.sqrt(initial_speed * final_speed) * half_sine
    )


# -- vectors and root finding -----------------------------------------------


def _dot(a: Vector, b: Vector) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vector, b: Vector) -> Vector:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _combine(p: float, a: Vector, q: float, b: Vector) -> Vector:
    return (p * a[0] + q * b[0], p * a[1] + q * b[1], p * a[2] + q * b[2])


def _norm(a: Vector) -> float:
    return math.hypot(*a)


def _vector(value: Sequence[float], name: str) -> Vector:
    vector = tuple(float(component) for component in value)
    if len(vector) != 3 or not all(math.isfinite(component) for component in vector):
        raise ValueError(f"{name} must have three finite components")
    return vector


def _validate_state(
    mu: float, position: Sequence[float], velocity: Sequence[float]
) -> Tuple[Vector, Vector]:
    if mu <= 0:
        raise ValueError("mu must be positive")
    r, v = _vector(position, "position"), _vector(velocity, "velocity")
    if _norm(r) == 0:
        raise ValueError("position must be non-zero")
    return r, v


def _increasing_root(
    function: Callable[[float], Tuple[float, float]], low: float, high: float
) -> float:
    """Solve ``f(x) = 0`` for an increasing ``f`` with ``f(low) <= 0 <= f(high)``.

    ``function`` returns ``f`` and its derivative. Newton steps that would
    leave the bracket are replaced by bisection. A steep ``f`` can still make
    Newton creep, so running out of iterations raises :class:`ValueError`.
    """
    x = (low + high) / 2.0
    for _ in range(2500):
        value, slope = function(x)
        if value == 0:
            return x
        if value < 0:
            low = x
        else:
            high = x
        step = x - value / slope if slope > 0 and math.isfinite(value) else math.inf
        previous, x = x, step if low < step < high else (low + high) / 2.0
        if abs(x - previous) <= 1e-15 * abs(x) or not low < x < high:
            return x
    raise ValueError("the orbit equation did not converge")


# -- orbital elements ---------------------------------------------------------

# Eccentricity and sine of inclination below which an orbit is treated as
# circular or equatorial, leaving its periapsis or ascending node undefined.
_DEGENERATE = 1e-11


class OrbitalElements(NamedTuple):
    """Classical orbital elements: semi-major axis in meters, angles in degrees.

    The semi-major axis is negative for hyperbolic orbits. Parabolic orbits
    are not supported.
    """

    semi_major_axis: float
    eccentricity: float
    inclination: float
    raan: float
    argument_of_periapsis: float
    true_anomaly: float


def _angle(sine: float, cosine: float) -> float:
    degrees = math.degrees(math.atan2(sine, cosine)) % 360.0
    return 0.0 if degrees >= 360.0 else degrees


def elements_from_state(
    mu: float, position: Sequence[float], velocity: Sequence[float]
) -> OrbitalElements:
    """Return the classical orbital elements of a position (m) and velocity (m/s).

    Angles are in degrees from 0 to 360 (inclination to 180). Where an angle
    is undefined it is set to zero and the next one absorbs it: an
    equatorial orbit has ``raan`` 0 and measures its argument of periapsis
    from the x axis, and a circular orbit has an argument of periapsis of 0
    and measures its true anomaly from the ascending node.
    :func:`state_from_elements` therefore always restores the same state.
    """
    r, v = _validate_state(mu, position, velocity)
    distance = _norm(r)
    momentum = _cross(r, v)
    h = _norm(momentum)
    if h <= 1e-12 * distance * _norm(v):
        raise ValueError("a purely radial trajectory has no orbital plane")
    # Radius over semi-major axis: zero for a parabola, negative for a hyperbola.
    energy_ratio = 2.0 - distance * _dot(v, v) / mu
    if abs(energy_ratio) < 1e-10:
        raise ValueError("parabolic orbits have no finite semi-major axis")
    pole = (momentum[0] / h, momentum[1] / h, momentum[2] / h)
    sin_inclination = math.hypot(pole[0], pole[1])
    if sin_inclination < _DEGENERATE:
        node: Vector = (1.0, 0.0, 0.0)
    else:
        node = (-pole[1] / sin_inclination, pole[0] / sin_inclination, 0.0)
    ahead = _cross(pole, node)
    towards_periapsis = _combine(1.0 / mu, _cross(v, momentum), -1.0 / distance, r)
    eccentricity = _norm(towards_periapsis)
    if eccentricity < _DEGENERATE:
        periapsis = 0.0
        towards_periapsis = node
    else:
        periapsis = _angle(_dot(towards_periapsis, ahead), _dot(towards_periapsis, node))
    return OrbitalElements(
        semi_major_axis=distance / energy_ratio,
        eccentricity=eccentricity,
        inclination=math.degrees(math.atan2(sin_inclination, pole[2])),
        raan=_angle(node[1], node[0]),
        argument_of_periapsis=periapsis,
        true_anomaly=_angle(
            _dot(_cross(pole, towards_periapsis), r), _dot(towards_periapsis, r)
        ),
    )


def _validate_elements(mu: float, elements: Sequence[float]) -> OrbitalElements:
    if mu <= 0:
        raise ValueError("mu must be positive")
    checked = OrbitalElements(*(float(value) for value in elements))
    if not all(math.isfinite(value) for value in checked):
        raise ValueError("elements must be finite")
    if checked.eccentricity < 0 or checked.eccentricity == 1:
        raise ValueError("eccentricity must be non-negative and not 1 (parabolic)")
    if checked.semi_major_axis * (1.0 - checked.eccentricity) <= 0:
        raise ValueError(
            "semi_major_axis must be positive for an ellipse and negative for a hyperbola"
        )
    if not 0.0 <= checked.inclination <= 180.0:
        raise ValueError("inclination must be between 0 and 180 degrees")
    return checked


def _perifocal_axes(elements: OrbitalElements) -> Tuple[Vector, Vector]:
    """Return unit vectors towards periapsis and 90 degrees ahead of it."""
    inclination, raan, periapsis = (math.radians(value) for value in elements[2:5])
    node = (math.cos(raan), math.sin(raan), 0.0)
    ahead = (
        -math.sin(raan) * math.cos(inclination),
        math.cos(raan) * math.cos(inclination),
        math.sin(inclination),
    )
    return (
        _combine(math.cos(periapsis), node, math.sin(periapsis), ahead),
        _combine(-math.sin(periapsis), node, math.cos(periapsis), ahead),
    )


def state_from_elements(mu: float, elements: Sequence[float]) -> Tuple[Vector, Vector]:
    """Return the position (m) and velocity (m/s) described by orbital elements.

    ``elements`` is an :class:`OrbitalElements` or a sequence of the same
    six values, with angles in degrees.
    """
    elements = _validate_elements(mu, elements)
    eccentricity = elements.eccentricity
    semi_latus_rectum = elements.semi_major_axis * (1.0 - eccentricity**2)
    anomaly = math.radians(elements.true_anomaly)
    cos_nu, sin_nu = math.cos(anomaly), math.sin(anomaly)
    if 1.0 + eccentricity * cos_nu <= 0:
        raise ValueError("true_anomaly is beyond the asymptote of the hyperbola")
    distance = semi_latus_rectum / (1.0 + eccentricity * cos_nu)
    speed = math.sqrt(mu / semi_latus_rectum)
    towards, ahead = _perifocal_axes(elements)
    return (
        _combine(distance * cos_nu, towards, distance * sin_nu, ahead),
        _combine(-speed * sin_nu, towards, speed * (eccentricity + cos_nu), ahead),
    )


# -- Kepler's equation and propagation ------------------------------------------


def _validate_eccentricity(eccentricity: float) -> None:
    if not 0 <= eccentricity < math.inf or eccentricity == 1:
        raise ValueError("eccentricity must be finite, non-negative and not 1 (parabolic)")


def _elliptic_kepler(anomaly: float, eccentricity: float) -> Tuple[float, float]:
    """Return elliptic Kepler residual and derivative with near-zero precision."""
    if abs(anomaly) < 0.1:
        sine_term = anomaly**3 / 6.0
        sine_minus_anomaly = sine_term
        cosine_term = anomaly**2 / 2.0
        cosine_minus_one = cosine_term
        for k in range(2, 12):
            sine_term *= -(anomaly * anomaly) / ((2 * k) * (2 * k + 1))
            cosine_term *= -(anomaly * anomaly) / ((2 * k - 1) * (2 * k))
            sine_minus_anomaly += sine_term
            cosine_minus_one += cosine_term
        return (
            (1.0 - eccentricity) * anomaly
            + eccentricity * sine_minus_anomaly,
            (1.0 - eccentricity) + eccentricity * cosine_minus_one,
        )
    return (
        anomaly - eccentricity * math.sin(anomaly),
        1.0 - eccentricity * math.cos(anomaly),
    )


def mean_to_true_anomaly(mean_anomaly: float, eccentricity: float) -> float:
    """Return the true anomaly for a mean anomaly by solving Kepler's equation.

    Both anomalies are in degrees. The result is from 0 to 360 for an
    ellipse, and between the asymptotes (within -180 to 180) for a
    hyperbola, whose mean anomaly may be any number.
    """
    _validate_eccentricity(eccentricity)
    if not math.isfinite(mean_anomaly):
        raise ValueError("mean_anomaly must be finite")
    e = eccentricity
    if e < 1:
        mean = math.radians(math.remainder(mean_anomaly, 360.0))
        anomaly = _increasing_root(
            lambda x: (
                _elliptic_kepler(x, e)[0] - mean,
                _elliptic_kepler(x, e)[1],
            ),
            mean - e,
            mean + e,
        )
        half = anomaly / 2.0
        return _angle(
            2.0 * math.sqrt(1.0 - e * e) * math.sin(half) * math.cos(half),
            math.cos(anomaly) - e,
        )
    mean = math.radians(abs(mean_anomaly))
    # sinh(x) >= x puts the root between these bounds.
    low = math.asinh(mean / e)
    high = min(math.asinh(mean / (e - 1.0)), low + 1.0)
    while e * math.sinh(high) - high < mean:
        high += 1.0
    anomaly = _increasing_root(
        lambda x: (e * math.sinh(x) - x - mean, e * math.cosh(x) - 1.0), low, high
    )
    true = 2.0 * math.atan(math.sqrt((e + 1.0) / (e - 1.0)) * math.tanh(anomaly / 2.0))
    return math.copysign(math.degrees(true), mean_anomaly)


def true_to_mean_anomaly(true_anomaly: float, eccentricity: float) -> float:
    """Return the mean anomaly for a true anomaly, both in degrees.

    The result is from 0 to 360 for an ellipse; for a hyperbola it is
    negative before periapsis and has no upper limit.
    """
    _validate_eccentricity(eccentricity)
    if not math.isfinite(true_anomaly):
        raise ValueError("true_anomaly must be finite")
    e = eccentricity
    nu = math.radians(math.remainder(true_anomaly, 360.0))
    if e < 1:
        anomaly = 2.0 * math.atan(
            math.sqrt((1.0 - e) / (1.0 + e)) * math.tan(nu / 2.0)
        )
        mean = math.degrees(_elliptic_kepler(anomaly, e)[0]) % 360.0
        return 0.0 if mean >= 360.0 else mean
    if 1.0 + e * math.cos(nu) <= 0:
        raise ValueError("true_anomaly is beyond the asymptote of the hyperbola")
    anomaly = 2.0 * math.atanh(math.sqrt((e - 1.0) / (e + 1.0)) * math.tan(nu / 2.0))
    return math.degrees(e * math.sinh(anomaly) - anomaly)


def _signed_elliptic_mean(true_anomaly: float, eccentricity: float) -> float:
    """Return elliptic mean anomaly in signed degrees, without wrapping."""
    nu = math.radians(math.remainder(true_anomaly, 360.0))
    anomaly = 2.0 * math.atan(
        math.sqrt((1.0 - eccentricity) / (1.0 + eccentricity)) * math.tan(nu / 2.0)
    )
    return math.degrees(_elliptic_kepler(anomaly, eccentricity)[0])


def propagate_elements(
    mu: float, elements: Sequence[float], seconds: float
) -> OrbitalElements:
    """Return orbital elements moved ``seconds`` along their two-body orbit.

    Only the true anomaly changes. ``seconds`` may be negative.
    """
    elements = _validate_elements(mu, elements)
    if not math.isfinite(seconds):
        raise ValueError("seconds must be finite")
    mean_motion = math.sqrt(mu / abs(elements.semi_major_axis)) / abs(elements.semi_major_axis)
    if elements.eccentricity < 1:
        mean = _signed_elliptic_mean(elements.true_anomaly, elements.eccentricity)
    else:
        mean = true_to_mean_anomaly(elements.true_anomaly, elements.eccentricity)
    true = mean_to_true_anomaly(
        mean + math.degrees(mean_motion * seconds), elements.eccentricity
    )
    return elements._replace(true_anomaly=true % 360.0)


def _stumpff(z: float) -> Tuple[float, float]:
    """Return the Stumpff functions C(z) and S(z) of the universal variable method."""
    if abs(z) < 0.1:
        c = s = 0.0
        term_c, term_s = 0.5, 1.0 / 6.0
        for k in range(1, 9):
            c += term_c
            s += term_s
            term_c *= -z / ((2 * k + 1) * (2 * k + 2))
            term_s *= -z / ((2 * k + 2) * (2 * k + 3))
        return c, s
    root = math.sqrt(abs(z))
    if z > 0:
        return (1.0 - math.cos(root)) / z, (root - math.sin(root)) / root**3
    return (math.cosh(root) - 1.0) / -z, (math.sinh(root) - root) / root**3


def propagate(
    mu: float, position: Sequence[float], velocity: Sequence[float], seconds: float
) -> Tuple[Vector, Vector]:
    """Return the position (m) and velocity (m/s) after ``seconds`` of two-body motion.

    Solves Kepler's equation in universal variables, so it works for
    elliptical, parabolic and hyperbolic orbits alike. ``seconds`` may be
    negative.
    """
    r, v = _validate_state(mu, position, velocity)
    if not math.isfinite(seconds):
        raise ValueError("seconds must be finite")
    if seconds == 0:
        return r, v
    if seconds < 0:
        back_r, back_v = propagate(mu, r, (-v[0], -v[1], -v[2]), -seconds)
        return back_r, (-back_v[0], -back_v[1], -back_v[2])
    distance = _norm(r)
    root_mu = math.sqrt(mu)
    radial = _dot(r, v) / root_mu
    alpha = 2.0 / distance - _dot(v, v) / mu
    if alpha > 0:
        seconds = math.fmod(seconds, orbital_period(mu, 1.0 / alpha))

    def kepler(chi: float) -> Tuple[float, float]:
        try:
            c, s = _stumpff(alpha * chi * chi)
        except OverflowError:
            return math.inf, math.inf
        return (
            radial * chi**2 * c
            + (1.0 - alpha * distance) * chi**3 * s
            + distance * chi
            - root_mu * seconds,
            chi**2 * c + radial * chi * (1.0 - alpha * chi**2 * s)
            + distance * (1.0 - alpha * chi**2 * c),
        )

    high = math.sqrt(distance)
    while kepler(high)[0] < 0:
        high *= 2.0
    chi = _increasing_root(kepler, 0.0, high)
    c, s = _stumpff(alpha * chi * chi)
    f = 1.0 - chi**2 * c / distance
    g = seconds - chi**3 * s / root_mu
    new_r = _combine(f, r, g, v)
    new_distance = _norm(new_r)
    f_dot = root_mu / (distance * new_distance) * chi * (alpha * chi**2 * s - 1.0)
    g_dot = 1.0 - chi**2 * c / new_distance
    return new_r, _combine(f_dot, r, g_dot, v)


def sample_orbit(mu: float, elements: Sequence[float], count: int = 181) -> List[Vector]:
    """Return ``count`` positions (m) around a closed orbit, ready to plot.

    The points are evenly spaced in eccentric anomaly, starting and ending
    at periapsis, so they trace a smooth ellipse at any eccentricity. The
    true anomaly in ``elements`` is ignored.
    """
    elements = _validate_elements(mu, elements)
    if elements.eccentricity > 1:
        raise ValueError("only closed (elliptical) orbits can be sampled")
    if count < 2:
        raise ValueError("count must be at least 2")
    major = elements.semi_major_axis
    minor = major * math.sqrt(1.0 - elements.eccentricity**2)
    towards, ahead = _perifocal_axes(elements)
    points = []
    for index in range(count):
        anomaly = 2.0 * math.pi * index / (count - 1)
        points.append(
            _combine(
                major * (math.cos(anomaly) - elements.eccentricity), towards,
                minor * math.sin(anomaly), ahead,
            )
        )
    return points


# -- Lambert's problem --------------------------------------------------------


def _lambert_time(x: float, lam: float, chord_ratio: float) -> Tuple[float, float]:
    """Return Lambert's non-dimensional time of flight for ``x``, and ``y``.

    ``chord_ratio`` is ``1 - lam**2``, passed separately to keep its precision.
    """
    y = math.sqrt(chord_ratio + (lam * x) ** 2)
    eta = chord_ratio / (y + lam * x) if lam * x > 0 else y - lam * x
    s1 = (1.0 - lam - x * eta) / 2.0
    if abs(s1) < 0.5:
        # Battin's series, 2F1(3, 1; 5/2; s1), which is regular at x = 1.
        total = term = 1.0
        for k in range(200):
            term *= (3.0 + k) / (2.5 + k) * s1
            total += term
            if abs(term) < 1e-17 * abs(total):
                break
        return (eta**3 * 4.0 / 3.0 * total + 4.0 * lam * eta) / 2.0, y
    w = 1.0 - x * x
    if x < 1:
        psi = math.atan2(eta * math.sqrt(w), x * y + lam * w)
    else:
        psi = math.asinh(eta * math.sqrt(-w))
    return (psi / math.sqrt(abs(w)) - x + lam * y) / w, y


def lambert(
    mu: float,
    initial_position: Sequence[float],
    final_position: Sequence[float],
    time_of_flight: float,
    prograde: bool = True,
) -> Tuple[Vector, Vector]:
    """Return the departure and arrival velocities (m/s) that solve Lambert's problem.

    The orbit passes from ``initial_position`` to ``final_position`` (m) in
    ``time_of_flight`` seconds, in less than one revolution. A ``prograde``
    orbit turns counterclockwise seen from the +z axis; set it to ``False``
    for the opposite direction. (If the orbit contains the z axis neither
    applies: ``True`` then takes the shorter way round and ``False`` the
    longer.) Positions in line with the central body do not define an
    orbital plane, so they raise :class:`ValueError`.

    Uses Izzo's formulation (2015) of the time of flight.
    """
    r1, r2 = _validate_state(mu, initial_position, final_position)
    if not 0 < time_of_flight < math.inf:
        raise ValueError("time_of_flight must be positive and finite")
    d1, d2 = _norm(r1), _norm(r2)
    if d2 == 0:
        raise ValueError("final_position must be non-zero")
    normal = _cross(r1, r2)
    area = _norm(normal)
    if area <= 1e-10 * d1 * d2:
        raise ValueError("positions in line with the central body do not define an orbital plane")
    chord = _norm(_combine(1.0, r2, -1.0, r1))
    semi_perimeter = (d1 + d2 + chord) / 2.0
    chord_ratio = chord / semi_perimeter
    lam = math.sqrt(max(0.0, 1.0 - chord_ratio))
    pole = (normal[0] / area, normal[1] / area, normal[2] / area)
    short_way = prograde if abs(pole[2]) < 1e-12 else (pole[2] > 0) == prograde
    if not short_way:
        lam = -lam
        pole = (-pole[0], -pole[1], -pole[2])

    # The time falls steadily as x rises from -1, so bisect on log(1 + x).
    target = math.sqrt(2.0 * mu / semi_perimeter) / semi_perimeter * time_of_flight
    low, high = -1.0, 1.0
    while _lambert_time(math.expm1(low), lam, chord_ratio)[0] < target:
        low -= 1.0
        if low < -30.0:
            raise ValueError("time_of_flight is too long for a single revolution")
    while _lambert_time(math.expm1(high), lam, chord_ratio)[0] > target:
        high += 1.0
        if high > 100.0:
            raise ValueError("time_of_flight is too short to solve")
    for _ in range(100):
        middle = (low + high) / 2.0
        if not low < middle < high:
            break
        if _lambert_time(math.expm1(middle), lam, chord_ratio)[0] > target:
            low = middle
        else:
            high = middle
    x = math.expm1((low + high) / 2.0)
    y = _lambert_time(x, lam, chord_ratio)[1]

    gamma = math.sqrt(mu * semi_perimeter / 2.0)
    rho = (d1 - d2) / chord
    sigma = math.sqrt(max(0.0, 1.0 - rho * rho))
    radial1 = gamma * ((lam * y - x) - rho * (lam * y + x)) / d1
    radial2 = -gamma * ((lam * y - x) + rho * (lam * y + x)) / d2
    transverse = gamma * sigma * (y + lam * x)
    # Each velocity is a radial part along r and a transverse part along pole x r.
    return (
        _combine(radial1 / d1, r1, transverse / d1**2, _cross(pole, r1)),
        _combine(radial2 / d2, r2, transverse / d2**2, _cross(pole, r2)),
    )
