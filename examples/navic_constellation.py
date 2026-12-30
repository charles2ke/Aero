"""Where are India's NavIC navigation satellites, and which can Bengaluru see?

Needs the ``satellite`` extra. Fetches elements from CelesTrak and keeps
them on disk, so running this again within two hours sends no request.
"""

from datetime import datetime, timezone

from aero import orbital, tracking
from aero.isro import ISROClient
from aero.policy import RequestPolicy

BENGALURU = (12.9716, 77.5946, 920.0)  # latitude, longitude (degrees), altitude (m)


def main(client=None, when=None):
    client = client or ISROClient(policy=RequestPolicy(cache_dir="~/.cache/charles2ke-aero"))
    when = when or datetime.now(timezone.utc)
    rows = []
    for record in client.navic_elements():
        model = tracking.satrec(record)
        latitude, longitude, _ = tracking.subpoint(model, when)
        _, elevation, _, _ = tracking.look_angles(model, *BENGALURU, when=when)
        # The orbit that fits this instant's state; its inclination separates the
        # geostationary satellites (near 0) from the inclined ones (near 29).
        state = tracking.state_vector(model, when)
        inclination = orbital.elements_from_state(orbital.EARTH_MU, *state).inclination
        rows.append((record["OBJECT_NAME"], latitude, longitude, inclination, elevation))
        print(
            f"{record['OBJECT_NAME']:<16} at {latitude:6.1f}, {longitude:6.1f}  "
            f"inclination {inclination:4.1f}  "
            + (f"{elevation:.0f} degrees high" if elevation > 0 else "below the horizon")
        )
    return rows


if __name__ == "__main__":
    main()
