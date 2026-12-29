"""Command line for common calculations and satellite passes.

Run ``aero --help`` or ``python -m aero --help``. Inputs are in SI units
with angles in degrees, like the library. Add ``--json`` to any command for
output that scripts can read.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from . import __version__, atmosphere, orbital
from .mcp_server import SatelliteTools
from .policy import RequestPolicy
from .satellite import SatelliteAPIError, SatelliteClient


def _cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".cache") / "charles2ke-aero"


def _tools() -> SatelliteTools:
    # Each command is a new process, so only a disk cache respects CelesTrak's limits.
    return SatelliteTools(SatelliteClient(policy=RequestPolicy(cache_dir=_cache_dir())))


def _atmosphere(args: argparse.Namespace) -> Dict[str, Any]:
    altitude = args.altitude
    return {
        "altitude_m": altitude,
        "temperature_k": atmosphere.temperature(altitude),
        "pressure_pa": atmosphere.pressure(altitude),
        "density_kg_m3": atmosphere.density(altitude),
        "speed_of_sound_m_s": atmosphere.speed_of_sound(altitude),
        "dynamic_viscosity_pa_s": atmosphere.dynamic_viscosity(altitude),
    }


def _orbit(args: argparse.Namespace) -> Dict[str, Any]:
    if not math.isfinite(args.altitude) or args.altitude < 0:
        raise ValueError("altitude must be finite and non-negative")
    radius = orbital.EARTH_RADIUS + args.altitude
    return {
        "altitude_m": args.altitude,
        "speed_m_s": orbital.circular_orbital_velocity(orbital.EARTH_MU, radius),
        "period_s": orbital.orbital_period(orbital.EARTH_MU, radius),
        "escape_velocity_m_s": orbital.escape_velocity(orbital.EARTH_MU, radius),
    }


def _hohmann(args: argparse.Namespace) -> Dict[str, Any]:
    if any(
        not math.isfinite(altitude) or altitude < 0
        for altitude in (args.initial, args.final)
    ):
        raise ValueError("altitudes must be finite and non-negative")
    radii = [orbital.EARTH_RADIUS + args.initial, orbital.EARTH_RADIUS + args.final]
    first, second = orbital.hohmann_delta_v(orbital.EARTH_MU, *radii)
    return {
        "first_burn_m_s": first,
        "second_burn_m_s": second,
        "total_m_s": abs(first) + abs(second),
        "transfer_time_s": orbital.hohmann_transfer_time(orbital.EARTH_MU, *radii),
    }


def _position(args: argparse.Namespace) -> Dict[str, Any]:
    return _tools().satellite_position(args.norad_id, args.time, args.lat, args.lon, args.altitude)


def _passes(args: argparse.Namespace) -> Dict[str, Any]:
    return _tools().predict_passes(
        args.norad_id, args.lat, args.lon, args.altitude,
        hours=args.hours, min_elevation=args.min_elevation, start=args.start,
    )


def _print_passes(result: Dict[str, Any]) -> None:
    print(f"{result['name']} ({result['norad_id']}), {result['start']} to {result['end']}")
    if not result["passes"]:
        print("No passes")
    for item in result["passes"]:
        rise, set_ = item["rise_time"] or "under way", item["set_time"] or "continues"
        print(f"  {rise:<20}  {set_:<20}  max {item['max_elevation_deg']:4.1f} deg")
    if result["truncated"]:
        print(f"  ... {result['count'] - len(result['passes'])} more")
    for note in result["notes"]:
        print(f"Note: {note}")


def _print_values(result: Dict[str, Any], indent: str = "") -> None:
    for key, value in result.items():
        if isinstance(value, dict):
            print(f"{indent}{key}:")
            _print_values(value, indent + "  ")
        elif isinstance(value, list):
            for item in value:
                print(f"{indent}{key}: {item}")
        else:
            text = f"{value:.6g}" if isinstance(value, float) else value
            print(f"{indent}{key}: {text}")


def _parser() -> argparse.ArgumentParser:
    output = argparse.ArgumentParser(add_help=False)
    output.add_argument("--json", action="store_true", help="print JSON")
    parser = argparse.ArgumentParser(
        prog="aero", description="Aerospace calculations and satellite passes, in SI units."
    )
    parser.add_argument("--version", action="version", version=f"aero {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    def add(name: str, run: Any, text: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text, description=text, parents=[output])
        command.set_defaults(run=run)
        return command

    command = add("atmosphere", _atmosphere, "Standard atmosphere at a geopotential altitude.")
    command.add_argument("altitude", type=float, help="altitude, m")
    command = add("orbit", _orbit, "Speed and period of a circular Earth orbit.")
    command.add_argument("altitude", type=float, help="altitude, m")
    command = add("hohmann", _hohmann, "Hohmann transfer between circular Earth orbits.")
    command.add_argument("initial", type=float, help="initial altitude, m")
    command.add_argument("final", type=float, help="final altitude, m")

    command = add("position", _position, "Where a satellite is now, from CelesTrak elements.")
    command.add_argument("norad_id", type=int, help="NORAD catalogue number, such as 25544")
    command.add_argument("--time", help="ISO 8601 time, UTC unless it has an offset")
    command.add_argument("--lat", type=float, help="observer latitude, degrees")
    command.add_argument("--lon", type=float, help="observer longitude, degrees")
    command.add_argument("--altitude", type=float, default=0.0, help="observer altitude, m")
    command = add("passes", _passes, "When a satellite passes over a place, from CelesTrak elements.")
    command.add_argument("norad_id", type=int, help="NORAD catalogue number, such as 25544")
    command.add_argument("--lat", type=float, required=True, help="latitude, degrees")
    command.add_argument("--lon", type=float, required=True, help="longitude, degrees")
    command.add_argument("--altitude", type=float, default=0.0, help="altitude, m")
    command.add_argument("--hours", type=float, default=24.0, help="hours to search (default: 24)")
    command.add_argument(
        "--min-elevation", type=float, default=10.0, help="lowest peak, degrees (default: 10)"
    )
    command.add_argument("--start", help="ISO 8601 start time, UTC unless it has an offset")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the ``aero`` command and return its exit status."""
    args = _parser().parse_args(argv)
    try:
        result = args.run(args)
    except (ValueError, OverflowError, ImportError, SatelliteAPIError) as exc:
        print(f"aero: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    elif args.command == "passes":
        _print_passes(result)
    else:
        _print_values(result)
    return 0
