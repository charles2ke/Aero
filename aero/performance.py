"""Aircraft performance: stall, glide, range, endurance and field lengths.

These are the standard textbook estimates for steady flight and ground
rolls, for early sizing and teaching rather than flight planning. All
quantities are in SI units, with aircraft size given as ``mass`` in
kilograms. Get the air density ``rho`` from :func:`aero.atmosphere.density`.
"""

from __future__ import annotations

import math

from .rocketry import STANDARD_GRAVITY


def _positive(**values: float) -> None:
    for name, value in values.items():
        if not 0 < value < math.inf:
            raise ValueError(f"{name} must be positive and finite")


def _not_negative(**values: float) -> None:
    for name, value in values.items():
        if not 0 <= value < math.inf:
            raise ValueError(f"{name} must be finite and not negative")


def stall_speed(mass: float, rho: float, area: float, cl_max: float) -> float:
    """Return the level-flight stall speed (m/s) at air density ``rho`` (kg/m^3).

    ``area`` is the wing area (m^2) and ``cl_max`` the maximum lift
    coefficient. In a turn at load factor n, multiply by the square root of n.
    """
    _positive(mass=mass, rho=rho, area=area, cl_max=cl_max)
    return math.sqrt(2.0 * mass * STANDARD_GRAVITY / (rho * area * cl_max))


def glide_range(altitude: float, lift_to_drag: float) -> float:
    """Return the still-air distance (m) covered gliding down from ``altitude`` (m).

    ``altitude`` is the height above the landing point and ``lift_to_drag``
    the glide ratio, as from :func:`aero.aerodynamics.lift_to_drag_ratio`.
    """
    _not_negative(altitude=altitude)
    _positive(lift_to_drag=lift_to_drag)
    return altitude * lift_to_drag


def _fuel_log(initial_mass: float, final_mass: float) -> float:
    _positive(initial_mass=initial_mass, final_mass=final_mass)
    if final_mass > initial_mass:
        raise ValueError("final_mass must not exceed initial_mass")
    return math.log(initial_mass / final_mass)


def jet_range(
    velocity: float,
    thrust_specific_fuel_consumption: float,
    lift_to_drag: float,
    initial_mass: float,
    final_mass: float,
) -> float:
    """Return the Breguet cruise range (m) of a jet or turbofan aircraft.

    Assumes constant speed ``velocity`` (m/s) and lift-to-drag ratio while
    fuel burns from ``initial_mass`` to ``final_mass`` (kg).
    ``thrust_specific_fuel_consumption`` is the fuel mass flow per unit of
    thrust in kg/(N s); 1 lb/(lbf h) is 2.833e-5 kg/(N s).
    """
    _positive(velocity=velocity)
    return velocity * jet_endurance(
        thrust_specific_fuel_consumption, lift_to_drag, initial_mass, final_mass
    )


def jet_endurance(
    thrust_specific_fuel_consumption: float,
    lift_to_drag: float,
    initial_mass: float,
    final_mass: float,
) -> float:
    """Return the Breguet endurance (s) of a jet or turbofan aircraft.

    The arguments are those of :func:`jet_range`.
    """
    _positive(
        thrust_specific_fuel_consumption=thrust_specific_fuel_consumption,
        lift_to_drag=lift_to_drag,
    )
    return (
        lift_to_drag
        / (thrust_specific_fuel_consumption * STANDARD_GRAVITY)
        * _fuel_log(initial_mass, final_mass)
    )


def propeller_range(
    propeller_efficiency: float,
    power_specific_fuel_consumption: float,
    lift_to_drag: float,
    initial_mass: float,
    final_mass: float,
) -> float:
    """Return the Breguet cruise range (m) of a propeller aircraft.

    ``propeller_efficiency`` is between 0 and 1.
    ``power_specific_fuel_consumption`` is the fuel mass flow per unit of
    shaft power in kg/(W s); 1 lb/(hp h) is 1.690e-7 kg/(W s).
    """
    _positive(
        propeller_efficiency=propeller_efficiency,
        power_specific_fuel_consumption=power_specific_fuel_consumption,
        lift_to_drag=lift_to_drag,
    )
    if propeller_efficiency > 1:
        raise ValueError("propeller_efficiency must not exceed 1")
    return (
        propeller_efficiency
        * lift_to_drag
        / (power_specific_fuel_consumption * STANDARD_GRAVITY)
        * _fuel_log(initial_mass, final_mass)
    )


def takeoff_ground_roll(
    mass: float,
    thrust: float,
    rho: float,
    area: float,
    cl_max: float,
    cl: float = 0.0,
    cd: float = 0.0,
    friction: float = 0.03,
) -> float:
    """Return the takeoff ground roll (m) on a level runway without wind.

    The aircraft lifts off at 1.2 times its :func:`stall_speed` under a
    constant ``thrust`` (N). Drag, lift and rolling friction are taken at
    70% of that speed, the usual approximation; ``cl`` and ``cd`` are the
    coefficients during the roll and ``friction`` is the rolling friction
    coefficient (about 0.03 on dry concrete). Rotation and the climb over
    an obstacle are not included.
    """
    _not_negative(thrust=thrust, cl=cl, cd=cd, friction=friction)
    speed = 1.2 * stall_speed(mass, rho, area, cl_max)

    def force_at(v: float) -> float:
        pressure_force = 0.5 * rho * v**2 * area
        wheel_load = max(0.0, mass * STANDARD_GRAVITY - pressure_force * cl)
        return thrust - pressure_force * cd - friction * wheel_load

    points = (0.0, speed)
    if cl > 0:
        wheel_unloading_speed = math.sqrt(
            2.0 * mass * STANDARD_GRAVITY / (rho * area * cl)
        )
        if 0.0 < wheel_unloading_speed < speed:
            points += (wheel_unloading_speed,)
    if any(force_at(v) <= 0 for v in points):
        raise ValueError("thrust is too low to accelerate to takeoff speed")

    pressure_force = 0.5 * rho * (0.7 * speed) ** 2 * area
    wheel_load = max(0.0, mass * STANDARD_GRAVITY - pressure_force * cl)
    force = thrust - pressure_force * cd - friction * wheel_load
    if force <= 0:
        raise ValueError("thrust is too low to accelerate to takeoff speed")
    return mass * speed**2 / (2.0 * force)


def landing_ground_roll(
    mass: float,
    rho: float,
    area: float,
    cl_max: float,
    cl: float = 0.0,
    cd: float = 0.0,
    friction: float = 0.4,
) -> float:
    """Return the landing ground roll (m) on a level runway without wind.

    The aircraft touches down at 1.3 times its :func:`stall_speed` and
    brakes at once with no thrust. Drag and lift are taken at 70% of that
    speed; ``friction`` is the braking friction coefficient (about 0.4 on
    dry concrete). The approach, flare and reaction time are not included.
    """
    _not_negative(cl=cl, cd=cd)
    _positive(friction=friction)
    speed = 1.3 * stall_speed(mass, rho, area, cl_max)
    touchdown_pressure_force = 0.5 * rho * speed**2 * area
    touchdown_wheel_load = max(
        0.0, mass * STANDARD_GRAVITY - touchdown_pressure_force * cl
    )
    touchdown_braking_force = (
        touchdown_pressure_force * cd + friction * touchdown_wheel_load
    )
    if touchdown_braking_force <= 0:
        raise ValueError("braking force must be positive at touchdown")

    pressure_force = 0.5 * rho * (0.7 * speed) ** 2 * area
    wheel_load = max(0.0, mass * STANDARD_GRAVITY - pressure_force * cl)
    force = pressure_force * cd + friction * wheel_load
    if force <= 0:
        raise ValueError("cd or friction must be positive to stop the aircraft")
    return mass * speed**2 / (2.0 * force)
