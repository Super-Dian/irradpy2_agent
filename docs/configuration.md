# Configuration and credentials

All settings are read from environment variables. `config.py` loads a `.env`
file from the project root at import time (`python-dotenv`); create `.env`
from `.env.example` if it does not already exist. Relative paths
in the variables below resolve against the project root.

## All variables at a glance

Format convention: one `NAME=value` per line in `.env`; values are plain
text with **no quotes**; numeric values must be digits only (a malformed
`LLM_TIMEOUT`/`LLM_MAX_OUTPUT_TOKENS` crashes at import — see
[troubleshooting](troubleshooting.md#startup-and-configuration)). Only two
variables are required to run at all: `LLM_API_KEY` and `LLM_MODEL`.

| Variable | Required? | Format | Purpose |
|---|---|---|---|
| `LLM_API_KEY` | **Yes — always** | Provider API key, plain text | Authenticate LLM calls; missing → agent refuses to start |
| `LLM_MODEL` | **Yes — always** | Model name, plain text (e.g. `gpt-4o-mini`) | Which model parses requests; no default |
| `LLM_PROVIDER` | No — default `openai` | `openai` \| `openai_compatible` | Official OpenAI or compatible Chat Completions JSON mode |
| `LLM_BASE_URL` | **Only when** `LLM_PROVIDER=openai_compatible` | Base URL of your endpoint | Official `https://api.openai.com/v1` for `openai`; provider URL for compatible APIs |
| `LLM_TIMEOUT` | No — default `60` | Positive number, digits only (seconds) | Per-request LLM timeout |
| `LLM_MAX_OUTPUT_TOKENS` | No — default `2000` | Positive integer, digits only | Cap on LLM output tokens |
| `BSRN_USERNAME` | Only for BSRN downloads | String | BSRN credentials; missing → download fails |
| `BSRN_PASSWORD` | Only for BSRN downloads | String | (with the username, enforced by the catalog) |
| `MERRA2_USERNAME` | Only for MERRA-2 downloads | String | MERRA-2 credentials; also required for the agent's automatic auxiliary MERRA-2 downloads |
| `MERRA2_PASSWORD` | Only for MERRA-2 downloads | String | (enforced by the catalog) |
| `EARTHDATA_USERNAME` | No — fallback alternative | String | Used only when `MERRA2_USERNAME`/`MERRA2_PASSWORD` are unset |
| `EARTHDATA_PASSWORD` | No — fallback alternative | String | Same fallback rule |
| `ERA5_API_URL` | No | URL | Forwarded to the ERA5 downloader when set |
| `ERA5_API_KEY` | No | String | (opportunistic — not enforced) |
| `CAMS_API_URL` | No | URL | Forwarded to the CAMS downloader when set |
| `CAMS_API_KEY` | No | String | (opportunistic — not enforced) |
| `IRRADPY_AGENT_OUTPUT_DIR` | No — default `outputs` | Path, relative to project root or absolute | Where downloads, scripts and `workspace.json` are written (created automatically) |
| `IRRADPY_AGENT_WORKSPACE_FILE` | No — default `outputs/workspace.json` | Path, relative to project root or absolute | Location of the download ledger |

MIDC, SAURAN, SOLRAD, SRML and SURFRAD need no credentials at all. The
sections below give per-group details, defaults and examples.

## Language model (mandatory)

The agent constructs `LLMClient` eagerly when `Irradpy2Agent` starts, so the
first two variables are required — there is no no-LLM mode and no default
model name.

| Variable | Default | Notes |
|---|---|---|
| `LLM_API_KEY` | *(none)* | Required. Missing → `LLMConfigurationError`. |
| `LLM_MODEL` | *(none)* | Required. Any model name your provider accepts; nothing is hardcoded. |
| `LLM_PROVIDER` | `openai` | Either `openai` (official OpenAI Chat Completions) or `openai_compatible` (for example, DeepSeek official API); both use JSON mode and local schema validation. |
| `LLM_BASE_URL` | *(none)* | For `openai`, leave empty or use `https://api.openai.com/v1`; **required** for `openai_compatible`. |
| `LLM_TIMEOUT` | `60` | Request timeout in seconds; must be > 0. |
| `LLM_MAX_OUTPUT_TOKENS` | `2000` | Output token cap; must be > 0. |

Example `.env` for OpenAI:

```dotenv
LLM_API_KEY=sk-...
LLM_PROVIDER=openai
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-5.4-mini
```

Example for an OpenAI-compatible endpoint:

```dotenv
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=https://api.deepseek.com
LLM_API_KEY=your-deepseek-api-key
LLM_MODEL=deepseek-flash
```

Install all runtime dependencies with
`python -m pip install -r requirements.txt`.

## Data-source credentials

Read via `config.get_source_credentials(source)` and forwarded to the
`irradpy2` downloaders. Empty values are stripped; unknown sources yield
`{}`. Enforced only where the download catalog declares them (BSRN and
MERRA-2); ERA5/CAMS credentials are passed through opportunistically.

| Source | Variables | Keys passed to irradpy2 | Enforced? |
|---|---|---|---|
| BSRN | `BSRN_USERNAME`, `BSRN_PASSWORD` | `username`, `password` | Yes — missing → `MissingCredentialsError` |
| MERRA-2 | `MERRA2_USERNAME` / `MERRA2_PASSWORD`, falling back to `EARTHDATA_USERNAME` / `EARTHDATA_PASSWORD` | `username`, `password` | Yes — missing → `MissingCredentialsError` |
| ERA5 | `ERA5_API_URL`, `ERA5_API_KEY` | `api_url`, `api_key` | No (forwarded when set) |
| CAMS | `CAMS_API_URL`, `CAMS_API_KEY` | `api_url`, `api_key` | No (forwarded when set) |

MIDC, SAURAN, SOLRAD, SRML and SURFRAD need no credentials.

## Paths

| Variable | Default | Notes |
|---|---|---|
| `IRRADPY_AGENT_OUTPUT_DIR` | `outputs` | Created automatically. Holds downloads, generated scripts, `workspace.json`. |
| `IRRADPY_AGENT_WORKSPACE_FILE` | `outputs/workspace.json` | Download ledger (`version`, `updated_at`, `latest_download`, `history` of 100). Parent directory is created automatically. |

Fixed, non-configurable paths:

- `metadata/stations.csv` — offline station table
  (`source,site,latitude,longitude,altitude_m`; `site` may list
  semicolon-separated aliases such as `BUO;BU`). Used for coordinate
  resolution; never written at runtime.
- Download filename pattern: `<source>_<site-or-coords>_<start>_<end>.csv`;
  area-mode downloads go to `<source>_area_<start>_<end>/`.
- Workflow script pattern: `<source>_<site>_workflow_<models>_<YYYYMMDD>[_<YYYYMMDD>].py`.

## Hardcoded tool defaults

- CAMS downloads: `sky_type="observed_cloud"`, `time_step="1min"`,
  `time_ref="UT"`, `file_format="csv"`, `parse_csv=True`.
- MERRA-2 downloads: timeout `(30, 300)` seconds.
- Separation evaluation in generated code: `zen < 85`, `ghi > 50` W m⁻².

## Runtime side effects to expect

1. `import config` creates the output directory if missing.
2. Every `run_text` call makes **one LLM request** (parsing), plus one
   station-coordinate fallback request per successful download that lacks
   coordinates (that fallback retries once on invalid JSON).
3. Requested downloads perform **network I/O** during `run_text`.
4. `workspace.json` is rewritten after each successful download (atomic
   temp-file replace).
5. Generated workflow scripts are compile-checked only — the agent never
   executes them.

## Version compatibility

`requirements.txt` pins `irradpy2==1.0.8` and `config.py` defines
`SUPPORTED_IRRADPY2_VERSION = "1.0.8"` (currently informational only — the
installed version is not verified at runtime). Versions up to 1.0.10 are
treated as compatible. Older docs/docstrings that mention `irradpy2 1.0.3`
predate the current pin and should be read as 1.0.8.

Startup and configuration errors are covered in
[troubleshooting.md](troubleshooting.md#startup-and-configuration).
