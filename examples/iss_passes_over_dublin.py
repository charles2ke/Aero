"""When does the International Space Station pass over Dublin in the next day?

Needs the ``satellite`` extra. Fetches the ISS's elements from CelesTrak and
keeps them on disk, so running this again within two hours sends no request.
"""

from aero import tracking
from aero.policy import RequestPolicy
from aero.satellite import SatelliteClient

DUBLIN = (53.3498, -6.2603, 20.0)  # latitude, longitude (degrees), altitude (m)


def main(client=None, start=None):
    client = client or SatelliteClient(policy=RequestPolicy(cache_dir="~/.cache/charles2ke-aero"))
    iss = tracking.satrec(client.elements(norad_id=25544)[0])
    found = tracking.passes(iss, *DUBLIN, start=start, min_elevation=10.0)
    print(f"{len(found)} passes above 10 degrees")
    for item in found:
        _, _, distance, _ = tracking.look_angles(iss, *DUBLIN, when=item["max_time"])
        print(
            f"{item['max_time']:%d %b %H:%M:%S} UTC  "
            f"{item['max_elevation']:3.0f} degrees high, {distance / 1000:5.0f} km away"
        )
    return found


if __name__ == "__main__":
    main()
