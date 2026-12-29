"""aero: a small library of common aerospace engineering calculations."""

__version__ = "0.2.0"

from . import (
    aerodynamics,
    atmosphere,
    esa,
    frames,
    iss,
    isro,
    nasa,
    navigation,
    orbital,
    performance,
    policy,
    rocketry,
    satellite,
    tracking,
    units,
)

# aero.mcp_server is not imported here: it is the entry point of
# ``python -m aero.mcp_server``, which warns if the package already imported it.

__all__ = [
    "aerodynamics",
    "atmosphere",
    "esa",
    "frames",
    "iss",
    "isro",
    "nasa",
    "navigation",
    "orbital",
    "performance",
    "policy",
    "rocketry",
    "satellite",
    "tracking",
    "units",
    "__version__",
]
