# Changelog

Changes in each version of `charles2ke-aero`. The README's
[What's new](README.md#whats-new) section has more detail by date.

## 0.2.0

### Migrating from 0.1.0

- **The distribution is renamed** from `aero` to `charles2ke-aero`. Run
  `pip uninstall aero` before installing it, and use the new name in
  requirements such as
  `charles2ke-aero[mcp] @ git+https://github.com/charles2ke/aero.git`.
  The import name is still `aero`.
- **Data clients cache responses.** A repeated call can return a stored
  response: for two hours from CelesTrak, 15 minutes from Launch Library 2
  and five minutes from most other services. Pass
  `policy=RequestPolicy(cache_ttl=0)` for the old behavior.
- **Data clients retry failed requests** up to twice, except to CelesTrak
  and Launch Library 2, so a call can take longer to fail. If your
  `requests.Session` already retries, pass `policy=RequestPolicy(retries=0)`.
- **NASA invalid JSON errors are service errors.** `NASAClient` methods now
  raise `NASAAPIError` instead of the decoder's `ValueError` for undecodable
  JSON. Callers that catch `ValueError` for that case should catch
  `NASAAPIError` instead.
- **Dependency minimums increased.** The runtime now requires `requests>=2.34.2`,
  the satellite extra requires `sgp4>=2.27`, and the MCP extra requires
  `mcp>=2.4.1,<3`.

### Added

- `aero.orbital`: `OrbitalElements`, `elements_from_state`,
  `state_from_elements`, `mean_to_true_anomaly`, `true_to_mean_anomaly`,
  `propagate`, `propagate_elements`, `sample_orbit`, `lambert`,
  `bielliptic_delta_v`, `bielliptic_transfer_time` and
  `plane_change_delta_v`.
- `aero.frames`: state vectors between TEME, GCRS and ITRS, and WGS 84
  coordinates.
- `aero.tracking.ground_track`.
- `aero.performance`: aircraft performance estimates.
- `aero.policy.RequestPolicy`, and a `policy` argument on every data client.
- `aero.units.with_units` and the `units` extra.
- The `aero` command, runnable examples, website calculators for the new
  functions, and a workflow that publishes releases to PyPI.

## 0.1.0

Installed from GitHub only, and changed over time without a new version
number. These changes, dated by their README notes, can affect code written
against an earlier copy.

- **16 December 2026:** `ESAClient.gaia_query()` defaults to
  `gaiadr4.gaia_source`. Name a `gaiadr3` table to keep using Gaia DR3.
- **29 November 2026:** Python 3.11 and `requests` 2.33 are the minimum
  versions. `NASAClient.donki_notifications()` calls NASA CCMC directly,
  without an API key; its parameters are unchanged.
- **12 November 2026:** `NASAClient.apod()` uses NASA Science's service.
  `url` is now the APOD post page and `hdurl` the image.
  `techport_projects()` requires `updated_since`. `mars_rover_photos()`,
  `open_data_search()` and `open_data_dataset()` are deprecated.
