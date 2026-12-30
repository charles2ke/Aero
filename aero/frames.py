"""Conversions between the Earth-centered frames used for satellites.

- **TEME** — true equator, mean equinox of date: the inertial frame of SGP4
  and :func:`aero.tracking.state_vector`.
- **GCRS** — the geocentric celestial reference system, the standard
  inertial frame, aligned with J2000 to within 0.03 arcseconds. ``"ECI"``
  is accepted as another name for it.
- **ITRS** — the international terrestrial reference system, which turns
  with the Earth and matches WGS 84. ``"ECEF"`` is accepted as another name
  for it.

:func:`convert_state` converts position and velocity between them, and
:func:`geodetic_from_itrs` and :func:`itrs_from_geodetic` convert ITRS
positions to and from WGS 84 latitude, longitude and altitude. Distances
are in meters, speeds in m/s and angles in degrees.

The model is IAU 2006 precession with the largest terms of IAU 2000B
nutation, and Greenwich mean sidereal time (IAU 1982) for TEME. Precession
and nutation errors are a few milliarcseconds, under a meter in low orbit.
Earth-fixed positions also depend on the measured quantities UT1 - UTC and
polar motion, which are taken as zero unless you give them. UT1 - UTC is
below 0.9 seconds and shifts Earth-fixed positions by up to about 465 m per
second of difference at the equator (more at altitude); polar motion shifts
them by about 10 m. The IERS publishes both at https://www.iers.org/.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Sequence, Tuple

from .orbital import Vector, _dot, _vector
from .tracking import (
    EARTH_ROTATION_RATE,
    _ecef_to_geodetic,
    _geodetic_to_ecef,
    _gmst,
    _julian_date,
    _utc,
    _validate_observer,
)

Matrix = Tuple[Vector, Vector, Vector]

_ALIASES = {
    "TEME": "TEME", "GCRS": "GCRS", "ECI": "GCRS", "ITRS": "ITRS", "ECEF": "ITRS",
}
_ARCSECOND = math.radians(1.0 / 3600.0)

# Terrestrial time minus UTC, s, since 2017. Precession and nutation change
# so slowly that its value for other years makes no practical difference.
_TT_MINUS_UTC = 69.184

# Terms of the IAU 2000B nutation series above 1 milliarcsecond. Each row has
# the multiples of the arguments l, l', F, D and Omega, then the longitude
# coefficients (sine, sine rate per century, cosine) and the obliquity ones
# (cosine, cosine rate, sine), in units of 0.1 microarcseconds.
_NUTATION = (
    (0, 0, 0, 0, 1, -172064161, -174666, 33386, 92052331, 9086, 15377),
    (0, 0, 2, -2, 2, -13170906, -1675, -13696, 5730336, -3015, -4587),
    (0, 0, 2, 0, 2, -2276413, -234, 2796, 978459, -485, 1374),
    (0, 0, 0, 0, 2, 2074554, 207, -698, -897492, 470, -291),
    (0, 1, 0, 0, 0, 1475877, -3633, 11817, 73871, -184, -1924),
    (0, 1, 2, -2, 2, -516821, 1226, -524, 224386, -677, -174),
    (1, 0, 0, 0, 0, 711159, 73, -872, -6750, 0, 358),
    (0, 0, 2, 0, 1, -387298, -367, 380, 200728, 18, 318),
    (1, 0, 2, 0, 2, -301461, -36, 816, 129025, -63, 367),
    (0, -1, 2, -2, 2, 215829, -494, 111, -95929, 299, 132),
    (0, 0, 2, -2, 1, 128227, 137, 181, -68982, -9, 39),
    (-1, 0, 2, 0, 2, 123457, 11, 19, -53311, 32, -4),
    (-1, 0, 0, 2, 0, 156994, 10, -168, -1235, 0, 82),
    (1, 0, 0, 0, 1, 63110, 63, 27, -33228, 0, -9),
    (-1, 0, 0, 0, 1, -57976, -63, -189, 31429, 0, -75),
    (-1, 0, 2, 2, 2, -59641, -11, 149, 25543, -11, 66),
    (1, 0, 2, 0, 1, -51613, -42, 129, 26366, 0, 78),
    (-2, 0, 2, 0, 1, 45893, 50, 31, -24236, -10, 20),
    (0, 0, 0, 2, 0, 63384, 11, -150, -1220, 0, 29),
    (0, 0, 2, 2, 2, -38571, -1, 158, 16452, -11, 68),
    (0, -2, 2, -2, 2, 32481, 0, 0, -13870, 0, 0),
    (-2, 0, 0, 2, 0, -47722, 0, -18, 477, 0, -25),
    (2, 0, 2, 0, 2, -31046, -1, 131, 13238, -11, 59),
    (1, 0, 2, -2, 2, 28593, 0, -1, -12338, 10, -3),
    (-1, 0, 2, 0, 1, 20441, 21, 10, -10758, 0, -3),
    (2, 0, 0, 0, 0, 29243, 0, -74, -609, 0, 13),
    (0, 0, 2, 0, 0, 25887, 0, -66, -550, 0, 11),
    (0, 1, 0, 0, 1, -14053, -25, 79, 8551, -2, -45),
    (-1, 0, 0, 2, 1, 15164, 10, 11, -8001, 0, -1),
    (0, 2, 2, -2, 2, -15794, 72, -16, 6850, -42, -5),
    (0, 0, -2, 2, 0, 21783, 0, 13, -167, 0, 13),
    (0, 2, 0, 0, 0, 16707, -85, -10, 168, -1, 10),
    (1, 0, 0, -2, 1, -12873, -10, -37, 6953, 0, -14),
    (0, -1, 0, 0, 1, -12654, 11, 63, 6415, 0, 26),
    (-1, 0, 2, 2, 1, -10204, 0, 25, 5222, 0, 15),
    (-2, 0, 2, 0, 0, -11024, 0, -14, 104, 0, 2),
)


def _turn(axis: int, angle: float) -> Matrix:
    """Return the matrix that rotates the axes by ``angle`` radians about one of them."""
    cosine, sine = math.cos(angle), math.sin(angle)
    if axis == 0:
        return ((1.0, 0.0, 0.0), (0.0, cosine, sine), (0.0, -sine, cosine))
    if axis == 1:
        return ((cosine, 0.0, -sine), (0.0, 1.0, 0.0), (sine, 0.0, cosine))
    return ((cosine, sine, 0.0), (-sine, cosine, 0.0), (0.0, 0.0, 1.0))


def _transpose(matrix: Matrix) -> Matrix:
    return tuple(zip(*matrix))


def _apply(matrix: Matrix, vector: Vector) -> Vector:
    return (_dot(matrix[0], vector), _dot(matrix[1], vector), _dot(matrix[2], vector))


def _multiply(*matrices: Matrix) -> Matrix:
    product = matrices[0]
    for matrix in matrices[1:]:
        columns = _transpose(matrix)
        product = tuple(_apply(columns, row) for row in product)
    return product


def _nutation(t: float) -> Tuple[float, float, float]:
    """Return nutation in longitude and obliquity, and the Moon's node, in radians."""
    arguments = [
        math.radians((start + rate * t) / 3600.0 % 360.0)
        for start, rate in (
            (485868.249036, 1717915923.2178),
            (1287104.79305, 129596581.0481),
            (335779.526232, 1739527262.8478),
            (1072260.70369, 1602961601.2090),
            (450160.398036, -6962890.5431),
        )
    ]
    longitude = obliquity = 0.0
    for row in _NUTATION:
        angle = sum(multiple * value for multiple, value in zip(row, arguments))
        sine, cosine = math.sin(angle), math.cos(angle)
        longitude += (row[5] + row[6] * t) * sine + row[7] * cosine
        obliquity += (row[8] + row[9] * t) * cosine + row[10] * sine
    # The constants stand in for the planetary terms that IAU 2000B leaves out.
    return (
        (longitude * 1e-7 - 0.000135) * _ARCSECOND,
        (obliquity * 1e-7 + 0.000388) * _ARCSECOND,
        arguments[4],
    )


def _polynomial(t: float, *coefficients: float) -> float:
    total = 0.0
    for coefficient in reversed(coefficients):
        total = total * t + coefficient
    return total


def _gcrs_to_earth_fixed(jd: float, fraction: float, ut1_utc: float) -> Matrix:
    """Return the rotation from GCRS to the Earth-fixed frame before polar motion."""
    t = (jd - 2451545.0 + fraction + _TT_MINUS_UTC / 86400.0) / 36525.0
    longitude, obliquity, node = _nutation(t)
    # Precession and frame bias as Fukushima-Williams angles, in arcseconds.
    gamma = _polynomial(t, -0.052928, 10.556378, 0.4932044, -0.00031238)
    phi = _polynomial(t, 84381.412819, -46.811016, 0.0511268, 0.00053289)
    psi = _polynomial(t, -0.041775, 5038.481484, 1.5584175, -0.00018522)
    epsilon = _ARCSECOND * _polynomial(t, 84381.406, -46.836769, -0.0001831, 0.00200340)
    days = jd - 2451545.0 + fraction + ut1_utc / 86400.0
    rotation = 2.0 * math.pi * ((0.7790572732640 + 1.00273781191135448 * days) % 1.0)
    sidereal = (
        rotation
        + _ARCSECOND * _polynomial(t, 0.014506, 4612.156534, 1.3915817, -0.00000044)
        + longitude * math.cos(epsilon)
        + _ARCSECOND * (0.00264096 * math.sin(node) + 0.00006352 * math.sin(2.0 * node))
    )
    return _multiply(
        _turn(2, sidereal),
        _turn(0, -(epsilon + obliquity)),
        _turn(2, -(psi * _ARCSECOND + longitude)),
        _turn(0, phi * _ARCSECOND),
        _turn(2, gamma * _ARCSECOND),
    )


def _frame(name: str) -> str:
    try:
        return _ALIASES[str(name).upper()]
    except KeyError:
        raise ValueError(f"unknown frame {name!r}: use TEME, GCRS or ITRS") from None


def convert_state(
    position: Sequence[float],
    velocity: Sequence[float],
    source: str,
    target: str,
    when: datetime,
    ut1_utc: float = 0.0,
    polar_motion: Tuple[float, float] = (0.0, 0.0),
) -> Tuple[Vector, Vector]:
    """Convert a position (m) and velocity (m/s) between TEME, GCRS and ITRS.

    ``source`` and ``target`` are frame names: ``"TEME"``, ``"GCRS"`` (or
    ``"ECI"``) and ``"ITRS"`` (or ``"ECEF"``). ``when`` is the time of the
    state; naive datetimes are taken as UTC. ITRS velocities are relative
    to the rotating Earth. For conversions to and from ITRS you can give the
    IERS values of ``ut1_utc`` (seconds) and ``polar_motion`` (x and y, in
    arcseconds) for that time; see the module notes for their effect.
    """
    source, target = _frame(source), _frame(target)
    r, v = _vector(position, "position"), _vector(velocity, "velocity")
    if not isinstance(when, datetime):
        raise TypeError("when must be a datetime")
    if not all(math.isfinite(value) for value in (ut1_utc, *polar_motion)):
        raise ValueError("ut1_utc and polar_motion must be finite")
    if source == target:
        return r, v
    jd, fraction = _julian_date(_utc(when))

    # Every conversion passes through the Earth-fixed frame before polar motion.
    def to_earth_fixed(frame: str) -> Matrix:
        if frame == "TEME":
            return _turn(2, _gmst(jd, fraction + ut1_utc / 86400.0))
        if frame == "GCRS":
            return _gcrs_to_earth_fixed(jd, fraction, ut1_utc)
        x, y = polar_motion
        return _multiply(_turn(0, y * _ARCSECOND), _turn(1, x * _ARCSECOND))

    matrix = to_earth_fixed(source)
    r, v = _apply(matrix, r), _apply(matrix, v)
    if source != "ITRS":
        v = (v[0] + EARTH_ROTATION_RATE * r[1], v[1] - EARTH_ROTATION_RATE * r[0], v[2])
    if target != "ITRS":
        v = (v[0] - EARTH_ROTATION_RATE * r[1], v[1] + EARTH_ROTATION_RATE * r[0], v[2])
    matrix = _transpose(to_earth_fixed(target))
    return _apply(matrix, r), _apply(matrix, v)


def geodetic_from_itrs(position: Sequence[float]) -> Tuple[float, float, float]:
    """Return the WGS 84 latitude, longitude (degrees) and altitude (m) of an ITRS position."""
    x, y, z = _vector(position, "position")
    if x == y == z == 0:
        raise ValueError("position must be non-zero")
    return _ecef_to_geodetic(x, y, z)


def itrs_from_geodetic(latitude: float, longitude: float, altitude: float = 0.0) -> Vector:
    """Return the ITRS position (m) of a WGS 84 latitude, longitude (degrees) and altitude (m)."""
    _validate_observer(latitude, longitude, altitude)
    return _geodetic_to_ecef(latitude, longitude, altitude)
