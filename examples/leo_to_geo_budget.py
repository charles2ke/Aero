"""How much propellant takes a satellite from low orbit to geostationary orbit?

Compares Hohmann and bi-elliptic transfers, adds the plane change from a
28.5 degree launch site, and sizes the propellant with the rocket equation.
"""

from aero import orbital, rocketry

MU = orbital.EARTH_MU
LEO = orbital.EARTH_RADIUS + 300_000.0
GEO = 42_164_000.0
INCLINATION = 28.5
MASS = 5000.0  # kg, in low orbit
SPECIFIC_IMPULSE = 320.0  # s


def main():
    departure, circularize = orbital.hohmann_delta_v(MU, LEO, GEO)
    hours = orbital.hohmann_transfer_time(MU, LEO, GEO) / 3600
    print(f"Hohmann, no plane change: {departure + circularize:6.0f} m/s in {hours:.1f} h")

    high = 2 * GEO
    burns = orbital.bielliptic_delta_v(MU, LEO, high, GEO)
    hours = orbital.bielliptic_transfer_time(MU, LEO, high, GEO) / 3600
    print(f"Bi-elliptic via 2 x GEO:  {sum(burns):6.0f} m/s in {hours:.1f} h")

    # Turning the orbit while circularizing at apogee is cheaper than doing both apart.
    geo_speed = orbital.circular_orbital_velocity(MU, GEO)
    combined = orbital.plane_change_delta_v(geo_speed - circularize, geo_speed, INCLINATION)
    total = departure + combined
    print(f"Hohmann with plane change: {total:5.0f} m/s")

    exhaust = rocketry.exhaust_velocity(SPECIFIC_IMPULSE)
    propellant = rocketry.propellant_mass(exhaust, MASS, total)
    print(f"Propellant: {propellant:.0f} kg of {MASS:.0f} kg")
    return total, propellant


if __name__ == "__main__":
    main()
