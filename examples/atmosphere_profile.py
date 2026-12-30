"""Write the standard atmosphere from sea level to 84 km as CSV, ready to plot.

Run ``python examples/atmosphere_profile.py > profile.csv``.
"""

import csv
import sys

from aero import atmosphere


def main(output=None):
    writer = csv.writer(output or sys.stdout)
    writer.writerow(["altitude_m", "temperature_k", "pressure_pa", "density_kg_m3", "sound_m_s"])
    for altitude in range(0, 84_001, 1000):
        writer.writerow(
            [
                altitude,
                f"{atmosphere.temperature(altitude):.2f}",
                f"{atmosphere.pressure(altitude):.6g}",
                f"{atmosphere.density(altitude):.6g}",
                f"{atmosphere.speed_of_sound(altitude):.2f}",
            ]
        )


if __name__ == "__main__":
    main()
