# Installation

Step-by-step setup for a new machine. All commands run from the project
root — the directory that contains `main.py`.

## Prerequisites

- **Python 3.10 or newer** (`python3 --version`). The floor is set by the
  `irradpy2` dependency (its package metadata requires `>=3.10`).
- `pip` and `venv` (bundled with any standard Python installation).
- **Network access**: to PyPI during installation, and to the data sources
  you intend to download from at run time.
- **An LLM API key** — needed when *running* the agent, not for installation.

macOS, Linux and Windows are all supported; the only platform differences
are the virtual-environment activation commands.

## Get the code

Clone or download this repository, then change into the `irradpy_agent`
directory (the one containing `main.py`):

```bash
cd irradpy_agent
```

## Create a virtual environment

```bash
python3 -m venv .venv          # Windows: python -m venv .venv
```

Activate it:

### macOS / Linux (bash or zsh)

```bash
source .venv/bin/activate
```

### Windows Command Prompt

```bat
.venv\Scripts\activate.bat
```

### Windows PowerShell

```powershell
.venv\Scripts\Activate.ps1
```

If PowerShell refuses to run the script, allow it for the current session
only: `Set-ExecutionPolicy -Scope Process RemoteSigned`.

Every later command must run inside the activated environment. Your shell
prompt should show `(.venv)`.

## Install dependencies

```bash
python -m pip install -r requirements.txt
```

What this installs:

| Package | Role |
|---|---|
| `irradpy2==1.0.8` | The solar-irradiance library the agent drives (installed from PyPI) |
| `pydantic>=2.7,<3` | Request/result schemas and validation |
| `python-dotenv>=1.0,<2` | Loads the `.env` configuration file |
| `openai>=1.66,<3` | LLM transport (OpenAI and compatible providers) |
| `pandas>=2.0,<4`, `numpy>=1.24,<3` | Data handling (also used inside generated scripts) |
| `netCDF4`, `xarray`, `cdsapi` | Required by the gridded-download modules imported at startup |
| `statsmodels` | ARIMA forecasting |

Plotting support inside `irradpy2` may pull in `matplotlib` transitively —
no extra step is needed.

## Verify the installation

```bash
python -c "import irradpy2, openai, pandas, numpy, pydantic, dotenv; print('ok')"
python -m pip check
```

The first line must print `ok`; the second must report no broken
requirements.

After configuring `.env`, check the actual API without downloading data:

```bash
python check_api.py
```

## Configure the environment

Keep the supplied `.env`, or copy `.env.example` to `.env` in the project root. `python-dotenv` reads it at
import time; no operating-system environment variables are required.

Minimal content:

```dotenv
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=https://api.deepseek.com
LLM_API_KEY=your-deepseek-api-key
LLM_MODEL=deepseek-flash
```

These two are mandatory — the agent refuses to start without them. Optional
settings (`LLM_PROVIDER`, `LLM_BASE_URL`, data-source credentials, output
paths) are documented in [configuration.md](configuration.md).

Two format pitfalls worth knowing up front: `LLM_TIMEOUT` must parse as a
number and `LLM_MAX_OUTPUT_TOKENS` as an integer, or startup fails while
loading the configuration. See
[troubleshooting.md](troubleshooting.md#startup-and-configuration) if that
happens.

## Smoke test

Run one real request (MIDC needs no credentials; spends one LLM call):

```bash
python main.py --text "Download MIDC BMS data for 2025-01-16 to 2025-01-18 and compute clear sky with tj and bird"
```

Expected result: exit code `0`, and three kinds of artifacts in `outputs/`:

```text
outputs/
├── midc_BMS_20250116_20250118.csv       # downloaded data
├── midc_bms_workflow_..._20250116_20250118.py   # workflow script
└── workspace.json                       # download ledger
```

Notes: the request needs network access to the MIDC archive; the first run
may take a few minutes; if anything goes wrong, see
[troubleshooting.md](troubleshooting.md).

## Next steps

- [README](../README.md) — quick start, using your own data, outputs
- [configuration.md](configuration.md) — every variable, credentials, paths
- [troubleshooting.md](troubleshooting.md) — common errors and fixes
- [architecture.md](architecture.md) — how the agent works internally
