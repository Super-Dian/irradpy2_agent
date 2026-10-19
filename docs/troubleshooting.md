# Troubleshooting

Common failures, the exact messages they produce, and how to fix them.
Entries are ordered by the stage of use where they appear.

## How errors surface in this CLI

- **Success**: exit code `0`, result message printed by `main.py`.
- **Request-level failure**: exit code `1`; the printed line is the
  request's result message.
- **Startup failures** (LLM configuration, malformed numeric settings) are
  not caught by the request handler — you get a Python traceback; its last
  line names the problem.
- **Known UX limitation** — on download failure the CLI prints only a
  summary (`BSRN download failed.` or `The download request is invalid.`).
  The real cause is stored in `result["download"]["error"]` and is **not**
  printed. To see it:

  ```python
  from agents import Irradpy2Agent
  r = Irradpy2Agent().run_text("<your request>")
  print(r["message"])
  print((r.get("download") or {}).get("error"))
  ```

- A message like `Please provide: latitude, longitude.` is **not an
  error** — the request is incomplete (`status: needs_input`). Add the
  listed fields and ask again.

## Quick index

| Symptom | Go to |
|---|---|
| `pip` / venv / Python version problems | [Installation](#installation) |
| Traceback ending in `LLMConfigurationError` or `ValueError` at startup | [Startup and configuration](#startup-and-configuration) |
| `Please specify…`, date or metric complaints about the request | [Understanding your request](#understanding-your-request) |
| `download failed`, `download request is invalid`, `Please provide:` | [Downloads](#downloads) |
| `No successful download…`, interior day, history, `Did you mean` | [Data and analysis preparation](#data-and-analysis-preparation) |
| Failure while running `outputs/*.py` after a successful request | [Running the generated workflow scripts](#running-the-generated-workflow-scripts) |

## Installation

### Python older than 3.10 / `irradpy2` refuses to install

- **Where**: `pip install -r requirements.txt`.
- **Cause**: `irradpy2` declares `requires-python >=3.10`.
- **Fix**: install Python 3.10+ and recreate the virtual environment.

### `python: command not found` (or the agent imports fail)

- **Where**: any command.
- **Cause**: the virtual environment is not activated, or `python3` is the
  name on your system.
- **Fix**: re-activate (`.venv/bin/activate` or `.venv\Scripts\…`), or use
  `python3` instead of `python`. Your prompt should show `(.venv)`.

### `pip` cannot reach PyPI

- **Where**: installation.
- **Cause**: network/proxy/firewall.
- **Fix**: check connectivity; configure a proxy
  (`pip install --proxy …`) or a mirror (`--index-url …`) as appropriate.

## Startup and configuration

These appear as a traceback at launch (before any request runs), usually
ending in `core.exceptions.LLMConfigurationError`.

### `LLM_API_KEY is not configured in the project .env file.`

- **Where**: startup, when the LLM client is constructed.
- **Cause**: no `.env` in the project root, or the line is missing/empty.
- **Fix**: create `.env` (see [installation](installation.md#configure-the-environment))
  and set `LLM_API_KEY=…`, then re-run.

### `LLM_MODEL is not configured in the project .env file.`

- **Where**: startup.
- **Cause**: `LLM_MODEL` missing/empty in `.env`.
- **Fix**: set `LLM_MODEL=` to any model name your provider accepts.

### `Unsupported LLM provider '{provider}'. Supported providers: openai, openai_compatible.`

- **Where**: startup.
- **Cause**: `LLM_PROVIDER` in `.env` has a typo.
- **Fix**: use `openai` (default) or `openai_compatible`.

### `LLM_BASE_URL is required when LLM_PROVIDER is openai_compatible.`

- **Where**: startup.
- **Cause**: `LLM_PROVIDER=openai_compatible` without `LLM_BASE_URL`.
- **Fix**: set `LLM_BASE_URL` to your endpoint's base URL (the `/v1`-style
  root the OpenAI SDK expects).

### `LLM_TIMEOUT must be greater than zero.` / `LLM_MAX_OUTPUT_TOKENS must be greater than zero.`

- **Where**: startup.
- **Cause**: the value parses but is zero or negative.
- **Fix**: use positive numbers (defaults: `60` and `2000`).

### `ValueError: could not convert string to float: '…'` (or `invalid literal for int()…`)

- **Where**: at import of the configuration — even earlier than the errors
  above; the traceback points into `config.py`.
- **Cause**: `LLM_TIMEOUT` is not numeric, or `LLM_MAX_OUTPUT_TOKENS` is
  not an integer.
- **Fix**: quote-free plain numbers only (e.g. `LLM_TIMEOUT=60`,
  `LLM_MAX_OUTPUT_TOKENS=2000`).

### `The openai package is not installed. Run: python -m pip install -r requirements.txt`

- **Where**: startup, when the OpenAI client is created.
- **Cause**: the `openai` package is missing from the active environment.
- **Fix**: run `python -m pip install -r requirements.txt` **inside the
  activated virtual environment** (the hint is accurate as of the current
  requirements file).

### `Unable to initialize the LLM client: …`

- **Where**: startup.
- **Cause**: the OpenAI SDK rejected the configuration (bad key format,
  unreachable base URL, etc.).
- **Fix**: check `LLM_API_KEY` / `LLM_BASE_URL` values.

## Understanding your request

The parser validates the request before anything runs. These messages come
from the natural-language parsing step (`status: failed`, exit code 1).
Some are replaced by a clarifying sentence when the language model supplies
one.

### `The natural-language request cannot be empty.`

- **Fix**: type a request (interactive prompt or `--text "…"`).

### `No supported irradpy2 workflow was found.` / `No supported irradpy2 workflow action was found.`

- **Cause**: the request does not map to any supported stage
  (download / clear-sky / CSD / separation / forecast).
- **Fix**: name the task explicitly, e.g. "download … and compute clear sky
  with tj".

### `Please specify at least one clear-sky model.` (also: CSD / forecast / separation model)

- **Fix**: name models in the request ("… clear sky with tj and bird").

### `The {stage} dates must use YYYY-MM-DD.`

- **Fix**: write dates as `2025-01-16` (plain `YYYYMMDD` is also accepted
  for downloads, but writing ISO dates avoids ambiguity).

### `The {stage} end date cannot be earlier than the start date.`

- **Fix**: swap the dates.

### `Unsupported {stage} metric: {name}. Supported metrics: MSE, RMSE, MAE, MBE, R2.`

- **Fix**: use one of the five metric names (the parser also accepts common
  synonyms, including Chinese terms like 均方根误差).

### `ARIMA order must contain exactly three integers.`

- **Fix**: give the ARIMA order as three integers, e.g. `(1,1,1)`.

### `Specify either a forecast duration or horizon steps, not both.`

- **Fix**: state the forecast length in one way only (e.g. "forecast 24
  hours" or "horizon 24 steps", not both).

### `The separation resolution must be greater than zero minutes.`

- **Fix**: give a positive averaging period.

### `Predicted GHI was selected for separation, but no forecast application was requested.`

- **Fix**: either add a forecast stage to the request, or let separation use
  measured GHI.

### `Forecast-to-separation dependency requires an exact phrase from the user request stating that predicted GHI is used as the separation input.`

- **Where**: parser validation — this rule is deliberately strict: the
  forecast→separation wiring is only enabled when the request text itself
  states it.
- **Fix**: restate explicitly, using words like "use the forecast GHI as the
  separation input".

## Downloads

### `The {SOURCE} download failed.` / `The download request is invalid.`

- **Where**: printed by the CLI after a download attempt; the detailed
  cause is hidden (see [How errors surface](#how-errors-surface-in-this-cli)).
- **Cause**: anything the download layer rejected or that failed on the
  network — credentials, unsupported source/mode, empty result, etc.
- **Fix**: print `result["download"]["error"]` with the snippet above; it
  contains the exception type and message. The specific causes below appear
  there.

### `Missing credentials for {source}: {names}`

- **Cause**: downloading BSRN (or MERRA-2) without credentials. MERRA-2
  also fires for the agent's *automatic* auxiliary downloads.
- **Fix**: set `BSRN_USERNAME`/`BSRN_PASSWORD`, or
  `MERRA2_USERNAME`/`MERRA2_PASSWORD` (falling back to
  `EARTHDATA_USERNAME`/`EARTHDATA_PASSWORD`) in `.env` —
  see [configuration.md](configuration.md#data-source-credentials).

### `Please provide: {params}.`

- **Cause**: the download request is incomplete (e.g. missing site name,
  coordinates, or dates, depending on the source and mode).
- **Fix**: include the listed fields in a follow-up request.

### `Output file is missing or empty: {path}` (and area-mode variants)

- **Cause**: the remote source returned nothing for the requested window
  (or the download silently failed).
- **Fix**: check the date range against the source's coverage, your network
  and credentials; retry.

### `Unsupported source '{name}'. Available sources: …`

- **Cause**: unknown source name in the request.
- **Fix**: use one of the listed sources (aliases like `merra-2` are
  accepted).

### `{Source} does not support mode '{mode}'. Supported modes: …`

- **Cause**: a gridded source requested in a mode it does not offer.
- **Fix**: use a supported mode (`point` / `area` where offered).

### `Unsupported extra arguments for {source}/{mode}: {names}.`

- **Cause**: the request asked for download options this source does not
  accept.
- **Fix**: drop the named options.

### Generic download problems

Network failures, rate limits and date windows outside a source's coverage
surface as the summary message with the detail in `download.error`. Retry;
narrow the date window; verify credentials for the source.

## Data and analysis preparation

### `No successful download is available in the workspace.`

- **Cause**: the request refers to previous data (`use previous data`) but
  no successful download is recorded in `outputs/workspace.json`.
- **Fix**: run a download request first.

### `FileNotFoundError` showing only a path

- **Cause**: a CSV named in the request does not exist at that path.
- **Fix**: correct the path or the file name in the request.

### `The downloaded period does not contain an interior day after excluding the first and last days.`

- **Cause**: analysis needs a full middle day; the download covers fewer
  than 3 days.
- **Fix**: request a longer period (at least 3 days).

### `Insufficient forecast history through {date}. …`

- **Cause**: not enough (or too gap-y) history before the forecast target.
- **Fix**: download or attach a longer, more complete period.

### `Unknown {stage} model: '{name}'. Did you mean: …?`

- **Fix**: accept one of the suggestions, or use a model name from the
  catalogs (62 clear-sky, 23 CSD, 7 separation, 5 forecast models).

### Warnings vs errors

- `location_warning: Station location resolution failed: …` — the station
  coordinate lookup (file → LLM fallback) failed; the run continues.
- `workspace_warning: Unable to save workspace file …` — the download
  itself succeeded; only the ledger write failed (permissions/disk).
- `Unable to read workspace file …` (fatal) — `outputs/workspace.json` is
  corrupt or unreadable; fix permissions or delete the file (it is a
  re-creatable ledger).

### Automatic MERRA-2 auxiliary downloads

When a stage lacks meteorological inputs the agent may fetch MERRA-2
automatically. Possible messages:

- `The requested auxiliary source '{name}' cannot provide the currently missing inputs. …`
- `Automatic auxiliary downloading currently supports MERRA-2 for this workflow. …`
- `Automatic auxiliary downloading is not yet implemented for '{source}'.`
- `No reference station is available for the auxiliary MERRA-2 download.`
  / `Station latitude and longitude are required for the auxiliary MERRA-2
  download.` / `A date range is required for the auxiliary MERRA-2 download.`
- `Automatic MERRA-2 download failed: …`

**Fixes**: allow MERRA-2 as the auxiliary source (the only automatic one),
provide the station coordinates/dates in the request, and set MERRA-2
credentials (see above) — the auxiliary download is subject to the same
credential check.

## Running the generated workflow scripts

The agent **compile-checks but never executes** the generated scripts.
Failures while running them yourself are ordinary Python errors from that
script, not agent errors.

- **Absolute input paths**: generated scripts embed absolute paths to the
  input CSVs of the machine where the agent ran. Moving the script or the
  CSVs (including to another machine) requires editing the paths at the
  top of the script.
- **Run inside the same virtual environment** — the script needs `irradpy2`
  and `pandas`/`numpy` (all installed by `requirements.txt`):

  ```bash
  python outputs/<script>.py
  ```

- **`ModuleNotFoundError: irradpy2` (or pandas/numpy)**: the environment is
  not activated, or installation was not run there.
- **`FileNotFoundError` on a CSV**: an input file was moved or deleted.
- **Model or metric errors inside the script**: consult the `irradpy2`
  documentation *(link pending publication)* for model-specific
  requirements.

## Getting help

When reporting a problem, include:

1. the verbatim error message,
2. the request text you sent (with secrets removed),
3. the contents of `result["download"]["error"]` when a download failed.
