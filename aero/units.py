"""Optional unit-safe versions of the calculation functions, using Astropy.

:func:`with_units` wraps a function from the calculation modules so that it
takes and returns :class:`astropy.units.Quantity` values. Any compatible
unit is converted to the one the function expects, and a plain number or a
wrong kind of unit raises :class:`TypeError`, which catches mistakes such
as passing kilometers for meters::

    from astropy import units as u
    from aero import orbital
    from aero.units import with_units

    period = with_units(orbital.orbital_period)
    period(orbital.EARTH_MU * u.m**3 / u.s**2, 6778 * u.km).to(u.min)

Astropy comes with the ``units`` extra. The rest of the package does not
need it and keeps working in plain floats.
"""

from __future__ import annotations

import functools
import inspect
from typing import Any, Callable

_INSTALL_HINT = (
    'pip install "charles2ke-aero[units] @ git+https://github.com/charles2ke/aero.git"'
)

_STATE = ("m", "m/s")
_ELEMENTS = ("m", "", "deg", "deg", "deg", "deg")

# A unit is a string for one quantity (a number, vector or list of vectors),
# a tuple for one unit per item, a one-item list for a sequence of items that
# each have that unit, or None for a value that passes through unchanged.
_ARGUMENTS = {
    "aerodynamics": {
        "rho": "kg/m3", "velocity": "m/s", "area": "m2", "cl": "", "cd": "",
        "altitude": "m", "length": "m", "dynamic_viscosity": "Pa s",
    },
    "atmosphere": {"altitude": "m"},
    "orbital": {
        "mu": "m3/s2", "radius": "m", "semi_major_axis": "m", "initial_radius": "m",
        "intermediate_radius": "m", "final_radius": "m", "initial_speed": "m/s",
        "final_speed": "m/s", "angle": "deg", "position": "m", "velocity": "m/s",
        "elements": _ELEMENTS, "mean_anomaly": "deg", "true_anomaly": "deg",
        "eccentricity": "", "seconds": "s", "count": None, "initial_position": "m",
        "final_position": "m", "time_of_flight": "s", "prograde": None,
    },
    "rocketry": {
        "specific_impulse": "s", "g0": "m/s2", "exhaust_speed": "m/s",
        "initial_mass": "kg", "final_mass": "kg", "required_delta_v": "m/s",
        "mass_flow_rate": "kg/s", "thrust_force": "N", "propellant": "kg",
        "flow_rate": "kg/s", "mass": "kg", "gravity": "m/s2",
        "stages": [("m/s", "kg", "kg")], "payload_mass": "kg", "delta_vs": "m/s",
    },
    "navigation": {
        "lat1": "deg", "lon1": "deg", "lat2": "deg", "lon2": "deg", "lat": "deg",
        "lon": "deg", "radius": "m", "bearing": "deg", "distance": "m",
        "fraction": "", "segments": None,
    },
    "performance": {
        "mass": "kg", "rho": "kg/m3", "area": "m2", "cl_max": "", "cl": "", "cd": "",
        "altitude": "m", "lift_to_drag": "", "velocity": "m/s",
        "thrust_specific_fuel_consumption": "kg/(N s)",
        "power_specific_fuel_consumption": "kg/(W s)", "propeller_efficiency": "",
        "initial_mass": "kg", "final_mass": "kg", "thrust": "N", "friction": "",
    },
    "frames": {
        "position": "m", "velocity": "m/s", "source": None, "target": None,
        "when": None, "ut1_utc": "s", "polar_motion": "arcsec", "latitude": "deg",
        "longitude": "deg", "altitude": "m",
    },
    "tracking": {
        "sat": None, "when": None, "start": None, "duration": "s", "step": "s",
        "latitude": "deg", "longitude": "deg", "altitude": "m", "frequency": "Hz",
        "range_rate": "m/s", "distance": "m",
    },
}

_RESULTS = {
    "aerodynamics": {
        "dynamic_pressure": "Pa", "lift": "N", "drag": "N", "lift_to_drag_ratio": "",
        "mach_number": "", "reynolds_number": "",
    },
    "atmosphere": {
        "temperature": "K", "pressure": "Pa", "density": "kg/m3",
        "speed_of_sound": "m/s", "dynamic_viscosity": "Pa s",
        "kinematic_viscosity": "m2/s", "geopotential_altitude": "m",
        "geometric_altitude": "m",
    },
    "orbital": {
        "orbital_velocity": "m/s", "circular_orbital_velocity": "m/s",
        "orbital_period": "s", "escape_velocity": "m/s", "hohmann_delta_v": "m/s",
        "hohmann_transfer_time": "s", "bielliptic_delta_v": "m/s",
        "bielliptic_transfer_time": "s", "plane_change_delta_v": "m/s",
        "elements_from_state": _ELEMENTS, "state_from_elements": _STATE,
        "mean_to_true_anomaly": "deg", "true_to_mean_anomaly": "deg",
        "propagate_elements": _ELEMENTS, "propagate": _STATE, "sample_orbit": "m",
        "lambert": ("m/s", "m/s"),
    },
    "rocketry": {
        "exhaust_velocity": "m/s", "specific_impulse": "s", "mass_ratio": "",
        "delta_v": "m/s", "propellant_mass": "kg", "thrust": "N",
        "mass_flow_rate": "kg/s", "burn_time": "s", "thrust_to_weight_ratio": "",
        "stage_delta_v": "m/s", "total_delta_v": "m/s",
    },
    "navigation": {
        "central_angle": "rad", "great_circle_distance": "m", "initial_bearing": "deg",
        "final_bearing": "deg", "destination_point": "deg", "intermediate_point": "deg",
        "shortest_path": "deg",
    },
    "performance": {
        "stall_speed": "m/s", "glide_range": "m", "jet_range": "m", "jet_endurance": "s",
        "propeller_range": "m", "takeoff_ground_roll": "m", "landing_ground_roll": "m",
    },
    "frames": {
        "convert_state": _STATE, "geodetic_from_itrs": ("deg", "deg", "m"),
        "itrs_from_geodetic": "m",
    },
    "tracking": {
        "state_vector": _STATE, "subpoint": ("deg", "deg", "m"),
        "ground_track": [(None, "deg", "deg", "m")],
        "look_angles": ("deg", "deg", "m", "m/s"), "doppler_shift": "Hz",
        "downlink_frequency": "Hz", "uplink_frequency": "Hz", "free_space_path_loss": "dB",
    },
}


def _astropy_units():
    try:
        from astropy import units
    except ImportError as exc:
        raise ImportError(
            f"Unit-safe functions need Astropy. Install it with: {_INSTALL_HINT}"
        ) from exc
    return units


def _strip(u: Any, value: Any, unit: Any, name: str) -> Any:
    """Convert quantities to plain numbers in ``unit``."""
    if unit is None:
        return value
    if isinstance(unit, list):
        return [_strip(u, item, unit[0], name) for item in value]
    if isinstance(unit, tuple):
        if len(value) != len(unit):
            raise ValueError(f"{name} must have {len(unit)} items")
        return tuple(_strip(u, item, part, name) for item, part in zip(value, unit))
    try:
        # An explicit unit would silently be given to plain numbers, so convert after.
        return u.Quantity(value).to_value(unit).tolist()
    except (u.UnitsError, TypeError) as exc:
        wanted = f"a quantity in units of {unit}" if unit else "dimensionless"
        raise TypeError(f"{name} must be {wanted}: {exc}") from exc


def _attach(u: Any, value: Any, unit: Any) -> Any:
    """Give plain numbers their ``unit``."""
    if unit is None:
        return value
    if isinstance(unit, list):
        return [_attach(u, item, unit[0]) for item in value]
    if isinstance(unit, tuple):
        items = [_attach(u, item, part) for item, part in zip(value, unit)]
        return type(value)(*items) if hasattr(value, "_fields") else tuple(items)
    return u.Quantity(value, unit)


def with_units(function: Callable) -> Callable:
    """Return a version of an aero calculation function that works in Astropy quantities.

    ``function`` is any function from the calculation modules, or
    :mod:`aero.frames` and :mod:`aero.tracking` except ``satrec`` and
    ``passes``. The result has the same arguments; those with a physical
    dimension must be quantities, and arguments left out keep their
    defaults. Pass vectors as one array quantity, such as
    ``[7000, 0, 0] * u.km``, and orbital elements as a sequence of
    quantities. Needs the ``units`` extra.
    """
    u = _astropy_units()
    module = getattr(function, "__module__", "").rpartition("aero.")[2]
    name = getattr(function, "__name__", "")
    if name not in _RESULTS.get(module, {}):
        raise ValueError(f"{function!r} is not an aero function with known units")
    arguments, result = _ARGUMENTS[module], _RESULTS[module][name]
    signature = inspect.signature(function)

    @functools.wraps(function)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        bound = signature.bind(*args, **kwargs)
        for key, value in bound.arguments.items():
            bound.arguments[key] = _strip(u, value, arguments[key], key)
        return _attach(u, function(*bound.args, **bound.kwargs), result)

    return wrapper
