# irradpy_agent

A natural-language workflow agent on top of the **irradpy2**
<!-- POST-UPLOAD TODO: replace "**irradpy2**" with a markdown link titled
     "irradpy2" pointing to the published irradpy2 repo/docs URL -->
solar-irradiance library.

One sentence of plain language — for example *"download BSRN cab data for
January 2025 and run the Bird and REST2 clear-sky models, then detect clear
sky with Gueymard 2013"* — is parsed by a language model into a structured
workflow request. Everything after that point is deterministic: downloads run
through an allowlisted tool registry, and each application stage emits a
standalone, reproducible Python script built from fixed templates. The LLM
never writes code and never executes anything.

## Features

- **One-shot workflow parsing** — a single LLM call turns a request into a
  validated `MasterWorkflowRequest` (downloads + clear-sky + CSD + separation
  + forecast stages). Parsing rules live in [`parsers/`](parsers/), with
  deterministic post-validation (metric aliases, date-order checks,
  stage-order fixes); model aliases live in
  [`catalogs/`](catalogs/) (forecast aliases in `agents/forecast_agent.py`).
- **Deterministic execution** — downloads go through catalog validation →
  allowlisted registry → executor → thin `irradpy2` wrappers; outputs are
  verified on disk and recorded in `outputs/workspace.json`.
- **Code generation, not code generation by LLM** — each stage produces a
  self-contained script (`run_<stage>()` + `main()`) that calls `irradpy2`
  directly and can be re-run independently of the agent.
- **Nine data sources** — ground: BSRN, MIDC, SAURAN, SOLRAD, SRML, SURFRAD;
  gridded: MERRA-2, ERA5, CAMS (point and area modes).
- **Full model coverage** — 62 clear-sky models, 23 clear-sky detection
  methods, 7 separation models, 5 forecasting methods, with alias resolution
  and "did you mean" suggestions.

## Requirements

- Python **3.10+** (the floor is set by the `irradpy2` dependency).
- The packages in [`requirements.txt`](requirements.txt) — `irradpy2==1.0.8`,
  `pydantic>=2.7,<3`, `python-dotenv>=1.0,<2`, `openai>=1.66,<3`,
  `pandas>=2.0,<4`, `numpy>=1.24,<3` — installed from PyPI with
  `python -m pip install -r requirements.txt`.
- Network access: to PyPI at install time, to the data sources at run time.
- An LLM API key (needed to **run** the agent, not to install it).
- `irradpy2` 1.0.8 is the pinned dependency; versions up to 1.0.10 are
  treated as compatible.

## Installation

```bash
python3 -m venv .venv                  # Windows: python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
```

Full steps — platform-specific activation, installation verification and a
first smoke test — are in [`docs/installation.md`](docs/installation.md).

## Configuration

The agent reads settings and data-source credentials from a `.env` file in
this directory (create it yourself; the minimal content is shown here and in
[`docs/installation.md`](docs/installation.md)). Only the LLM settings are
mandatory — the agent refuses to start without them:

```dotenv
LLM_API_KEY=sk-...
LLM_MODEL=gpt-...            # any model name your provider accepts
# LLM_PROVIDER=openai        # or: openai_compatible
# LLM_BASE_URL=...           # required for openai_compatible
```

Data-source credentials (`BSRN_USERNAME`/`BSRN_PASSWORD`,
`MERRA2_USERNAME`/`MERRA2_PASSWORD` or `EARTHDATA_USERNAME`/`EARTHDATA_PASSWORD`,
`ERA5_API_URL`/`ERA5_API_KEY`, `CAMS_API_URL`/`CAMS_API_KEY`) are only needed
when you actually download from those sources. See
[docs/configuration.md](docs/configuration.md) for every variable.

## Quick start

Interactive session (type requests at the `> ` prompt; `exit` or `quit` to
leave):

```bash
python main.py
```

One-shot request:

```bash
python main.py --text "Download MIDC BMS data for 2025-01-16 to 2025-01-18 and compute clear sky with tj and bird"
```

Add `--show-code` to print the generated workflow script to the terminal:

```bash
python main.py --text "..." --show-code
```

What success looks like: exit code `0`, a result message, and the artifacts
described below appearing in `outputs/`. Exit code is `1` when the request
failed or needs more input.

## Using your own data

Name your file in the request — for example *"… and use my file
my_data.csv"*. The essentials for that CSV:

- a recognizable time column — canonical name `UTC` (source variants such as
  `UTC_time` are detected and renamed);
- numeric measurement columns; missing values as the source convention
  dictates (see the data contract);
- units follow the project conventions: irradiance W m⁻², `sza` in radians,
  `zen` in degrees, pressure in hPa; west longitude / south latitude are
  negative.

The full contract (columns, units, missing-value handling) is in
[docs/architecture.md](docs/architecture.md#data-contracts-and-conventions).
`metadata/stations.csv` is the agent's internal station table — not user
input.

## Outputs

Everything lands in `outputs/` (override with `IRRADPY_AGENT_OUTPUT_DIR`):

```text
outputs/
├── <source>_<site>_<start>_<end>.csv           # downloaded data
│                                               #   (area modes: a folder of NetCDF/GRIB files)
├── <source>_<site>_workflow_<models>_<dates>.py  # composed workflow script,
│                                               #   one run_<stage>() per stage
└── workspace.json                              # download ledger for later sessions
```

| Artifact | Description |
|---|---|
| `<source>_<site>_<start>_<end>.csv` | Downloaded data (area modes use a folder of NetCDF/GRIB files) |
| `<source>_<site>_workflow_<models>_<dates>.py` | Composed workflow script, one `run_<stage>()` per stage |
| `workspace.json` | Record of the latest download + history (last 100), for later sessions |

The generated scripts are compile-checked but **not executed** by the agent —
run them yourself when you want the plots and metrics.

## Troubleshooting

- Startup fails with `LLMConfigurationError` → check `.env`
  (`LLM_API_KEY`, `LLM_MODEL`).
- `Please provide: …` → the request is incomplete; add the listed fields.
- `X download failed.` → the detailed cause is hidden in
  `result["download"]["error"]`; see the guide for how to print it.

Everything else — parse errors, credentials, empty downloads, generated
script problems — is in
[docs/troubleshooting.md](docs/troubleshooting.md).

## Documentation

| Document | Contents |
|---|---|
| [docs/installation.md](docs/installation.md) | Step-by-step setup, verification, first smoke test |
| [docs/configuration.md](docs/configuration.md) | `.env` variables, credentials, paths, side effects |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Common errors and fixes, by stage |
| [docs/architecture.md](docs/architecture.md) | Package layers, execution chain, data contracts, conventions |
| [docs/index.md](docs/index.md) | Documentation home |

## Project layout

```text
irradpy_agent/
├── main.py            # CLI entry point (argparse: --text, --show-code)
├── config.py          # .env loading, paths, credentials
├── agents/            # Irradpy2Agent orchestrator + per-stage agents
├── catalogs/          # source/model metadata, aliases, data rules
├── core/              # schemas, exceptions, executor, registry, workspace
├── generators/        # deterministic script templates per stage
├── llm/               # provider-neutral structured-output client
├── parsers/           # NL → MasterWorkflowRequest (+ station fallback)
├── tools/             # deterministic download + time/data helpers
├── metadata/
│   └── stations.csv   # offline station coordinates
└── outputs/           # downloads, workflow scripts, workspace.json
```
