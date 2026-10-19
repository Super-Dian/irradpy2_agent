# irradpy_agent documentation

A natural-language workflow agent on top of the `irradpy2`
solar-irradiance library: one LLM call parses a request, and everything
after that is deterministic — allowlisted downloads and reproducible
generated scripts.

## Contents

| Document | Contents |
|---|---|
| [README](../README.md) | Features, install, usage, execution flow, outputs |
| [Installation](installation.md) | Step-by-step setup, verification, first smoke test |
| [Configuration and credentials](configuration.md) | `.env` variables, credentials, paths, side effects |
| [Troubleshooting](troubleshooting.md) | Common errors and fixes, by stage |
| [Architecture](architecture.md) | Package layers, execution chain, data contracts, conventions |

## Related

- **irradpy2** documentation *(link pending publication)* — the
  underlying library's user guide and per-function API reference
  (clear-sky, CSD, separation, forecasting, downloaders, data tools).
<!-- POST-UPLOAD TODO: link "irradpy2" to the published irradpy2 documentation URL -->

## Conventions at a glance

- `sza` is in **radians**, `zen` in **degrees** (see
  [architecture](architecture.md#data-contracts-and-conventions)).
- Irradiance is W m⁻²; pressure hPa; water vapour cm; ozone atm-cm.
- Canonical time column is timezone-naive `UTC`; local time is kept when the
  source provides it.
- Coordinates: west/south are negative.
