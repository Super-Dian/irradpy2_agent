# Architecture

`irradpy_agent` turns a natural-language request into (a) verified data
downloads and (b) a reproducible `irradpy2` workflow script. The design goal
is **one LLM call at the boundary, determinism everywhere else**: parsing
happens once, and every subsequent step is catalog-driven, allowlisted code.

```text
                natural language
                      │
              LLMMasterParser.parse          ← only LLM step
                      │ MasterWorkflowRequest
        ┌─────────────┼──────────────────────┐
   DownloadAgent   DataAgent            stage agents
        │         (files, stations,      ClearSkyAgent / CSDAgent /
        │          data plans)           SeparationAgent / ForecastAgent
   catalog → registry                       │ prepare → generate_code
   → executor → tools/*_tool                │
        │                                   │
   CSVs + workspace.json              generators/*.py templates
                                              │
                                     one composed workflow .py
```

## Package layers

### `main.py` — CLI entry

`argparse` with exactly two flags: `--text TEXT` (run one request and exit;
exit code 0 on success, 1 on failure/`needs_input`) and `--show-code` (print
the generated script). Without `--text` an interactive REPL loop reads
requests until `exit`/`quit`. `print_result` reports the message, any
`required_downloads` suggestions (for `clear_sky`, `csd`, `forecast`,
`separation` stages) and `csd.required_clear_sky` prerequisites.

### `parsers/` — natural-language boundary

- **`llm_master_parser.LLMMasterParser`** — the single parsing step. Sends a
  large rule prompt (`MASTER_PARSE_PROMPT`, ~95 numbered rules and 9 worked
  examples, generated from the live catalogs) to `LLMClient.parse_structured`
  and validates the answer as a `MasterWorkflowRequest`. Deterministic
  post-processing: model-name dedupe, metric alias normalization
  (`METRIC_ALIASES`, includes Chinese terms), date-order checks, stage-order
  fixes (`clear_sky` before `csd`; `forecast` before `separation` only when
  the separation GHI source is forecast-derived **and** the request text
  contains the quoted evidence substring). Parse failures raise
  `NaturalLanguageParseError`.
- **`llm_station_resolver.LLMStationResolver`** — LLM fallback for station
  coordinates when `metadata/stations.csv` and download metadata have none.
  Rule: west longitude / south latitude are negative; ambiguous cases return
  `resolved=false`. The result is tagged `location_source: "ai"`.
- **`master_schemas.py`** — the typed contract: `MasterWorkflowRequest` with
  per-stage drafts (`MasterDownloadDraft`, `MasterClearSkyDraft`,
  `MasterCSDDraft`, `MasterForecastDraft`, `MasterSeparationDraft`,
  `MasterInputFileDraft`). `ordered_applications()` fixes stage order;
  `forecast_feeds_separation()` decides whether the two stages share one
  script; `MasterForecastDraft.controls()` lists the hyperparameters the LLM
  may set (`horizon`, `test_ratio`, `order`, `seq_len`, `epochs`, `batch_size`,
  `lr`, `hidden`, `d_model`, `nhead`, `num_layers`).

The LLM is instructed **never to generate Python code** — it only fills this
schema.

### `llm/` — structured-output transport

`LLMClient` (OpenAI SDK based). `SUPPORTED_PROVIDERS = {"openai",
"openai_compatible"}`. Both providers use Chat Completions in JSON mode with local Pydantic schema
validation, three attempts, and a code-fence stripping fallback. `openai` targets
the official OpenAI endpoint and uses `max_completion_tokens`; compatible
providers such as DeepSeek use `max_tokens`. Configuration errors
raise `LLMConfigurationError`, request failures `LLMRequestError`.

### `catalogs/` — static capability metadata

| Module | Contents |
|---|---|
| `download_catalog` | `DOWNLOAD_CATALOG` per source: category (`ground`/`gridded`), `tool_name`, required parameters (per mode), required credentials, allowed extra arguments, supported modes (`point`/`area` for the gridded sources), temporal behavior. Plus `SOURCE_ALIASES` (`"merra-2"→"merra2"`, …) and lookup helpers. |
| `clear_sky_catalog` | `MODEL_LABELS` (62 labels for the 62 models), `MODEL_ALIASES`, `SINGLE_GHI_MODELS` (GHI-only outputs), `SPECIAL_OUTPUT_ORDER` (`schulze` returns `dni, dhi, ghi` instead of the standard order). |
| `csd_catalog` | `MODEL_LABELS` (23 CamelCase names), `MODEL_ALIASES`, `CLEAR_SKY_VARIABLES` (`ghi_clear`, `dni_clear`, `dhi_clear`), `MULTI_OUTPUT_MODELS` (BrightSun variants). |
| `separation_catalog` | `MODEL_LABELS` (7 models), `MODEL_ALIASES`, `SUPPORTED_AVERAGING_PERIODS` (minutes: `boland` {15,60}, `engerer2` {1,5,10,15,30,60,1440}, `yang4` {1}). |
| `data_catalog` | Column maps per source, units, missing-value sentinels, variable priority lists (`GROUND_PRIORITY`, `PRESSURE_PRIORITY`, …), `DERIVED_VARIABLES` recipes, `MODEL_TARGET_UNITS`, `MODEL_DEFAULTS`, `PREPARE_CLEARSKY_OUTPUTS`. |

Note: there is no `forecast_catalog` — the forecast stage's `MODEL_LABELS`
and `MODEL_ALIASES` live in `agents/forecast_agent.py` instead.

### `core/` — contracts and safe execution

- **`schemas`** — pydantic `DownloadRequest` (`extra="forbid"`; validators for
  source, mode, dates in `YYYY-MM-DD`/`YYYYMMDD`/`YYYY/MM/DD`, latitude
  ∈ [−90, 90], longitude ∈ [−180, 180], date order) and `DownloadResult`
  (`status, source, message, tool, mode, output_paths, metadata_path,
  missing_parameters, rows, elapsed_seconds, request, metadata, error`).
  `AgentStatus` is `"success" | "failed" | "needs_input"`.
- **`registry`** — `DOWNLOAD_TOOL_REGISTRY`, an explicit allowlist of the nine
  `download_*_tool` callables. Anything not registered raises
  `ToolNotRegisteredError`; nothing else can be executed.
- **`executor.DownloadExecutor`** — wraps a tool call, converts exceptions to
  a failed `DownloadResult`, stamps `elapsed_seconds`.
- **`workspace.WorkspaceManager`** — `outputs/workspace.json`
  (`{"version": 1, "updated_at", "latest_download", "history"}`, last 100
  entries, atomic write via temp file + replace). Later sessions can pick up
  the latest download with `DataAgent.add_latest_download()`.
- **`exceptions`** — hierarchy rooted at `IrradpyAgentError`
  (`UnsupportedSourceError`, `UnsupportedModeError`, `MissingParametersError`,
  `MissingCredentialsError`, `ToolNotRegisteredError`,
  `DownloadVerificationError`, `WorkspaceError`, `LLMConfigurationError`,
  `LLMRequestError`, `NaturalLanguageParseError`).

### `tools/` — deterministic download layer

Nine thin wrappers (`download_bsrn_tool`, `download_midc_tool`,
`download_sauran_tool`, `download_solrad_tool`, `download_srml_tool`,
`download_surfrad_tool`, `download_merra2_tool`, `download_era5_tool`,
`download_cams_tool`) around `irradpy2.getirrad` / `irradpy2.getgridded`.
Every tool verifies the file exists and is non-empty on disk
(`DownloadVerificationError` otherwise) and returns a `DownloadResult`.
Helpers: `time_tool` (UTC-offset parsing, time-column detection, local↔UTC
windows) and `data_tool` (time-resolution resolution, resampling — upsampling
is refused).

### `agents/` — orchestration and stage logic

- **`Irradpy2Agent`** — the session orchestrator. Public API:
  `parse_text(text) -> MasterWorkflowRequest` and `run_text(text) -> dict`
  with keys `status, message, actions, input_files, download, downloads,
  auxiliary_downloads, clear_sky, csd, forecast, separation, code_path, code`.
- **`DownloadAgent`** — validates a `DownloadRequest` against the catalog,
  selects the tool, executes it, records the workspace entry. Incomplete
  requests return `needs_input` with `missing_parameters`.
- **`DataAgent`** — the data ledger: registers downloads and user files,
  normalizes missing values, resolves station coordinates
  (`metadata/stations.csv` first), tracks time basis (UTC vs local),
  computes available dates, and builds **data plans** by reading the live
  `irradpy2` model signatures (`model_requirements`). It refuses to mix
  unrelated stations in one workflow and prefers ground irradiance as the
  reference series.
- **`ClearSkyAgent` / `CSDAgent` / `SeparationAgent` / `ForecastAgent`** —
  per stage: `resolve_model_name` (aliases + difflib suggestions),
  `available_models` / `model_summary`, `prepare` (data plan),
  `required_downloads` (suggestions when inputs are missing),
  `generate_code`. `CSDAgent.prepare` resolves clear-sky prerequisites;
  `ForecastAgent.generate_with_separation` emits a combined
  forecast→separation script when the forecast feeds separation.

### `generators/` — deterministic code emission

Template-driven script builders: `DownloadCodeGenerator`,
`ClearSkyCodeGenerator`, `CSDCodeGenerator`, `SeparationCodeGenerator` (also
the base of `ForecastCodeGenerator`). Each `generate(...)` returns a complete
Python source string (imports, `read_csv` cleaning, model calls, optional
plots/evaluation). Evaluation metrics map canonically
(`mse→cal_mse`, `rmse→cal_rmse`, `mae→cal_mae`, `mbe→cal_mbe`,
`r2→cal_r2`; empty list means `cal_metrics`). The orchestrator wraps the
stage blocks in `run_<stage>()` functions, adds `main()`, and `compile()`s
the result before saving.

## Execution chain (one request)

1. **Input** — `main.py` builds `Irradpy2Agent` (constructs `DownloadAgent`,
   `DataAgent`, the four stage agents, `LLMMasterParser`,
   `LLMStationResolver`).
2. **Parse** — `run_text` → `parse_text` → `LLMMasterParser.parse` →
   validated `MasterWorkflowRequest`.
3. **Downloads** — each `MasterDownloadDraft.to_download_request()` →
   `DownloadAgent.run` → registry/executor/tools → network fetch →
   `WorkspaceManager.record_download`. Missing station coordinates trigger
   `LLMStationResolver` as the last fallback. User-supplied CSVs enter via
   `DataAgent.add_file`.
4. **Auxiliary data** — if an application stage lacks meteorological inputs,
   `_ensure_auxiliary_data` may download **MERRA-2 only** (by design; no
   other auxiliary source is suggested).
5. **Applications** — for each stage in `ordered_applications()` order
   (with `forecast_feeds_separation()` merging the two when applicable):
   pick one analysis day (middle interior day — boundary days are excluded),
   `prepare` a data plan, `generate_code`.
6. **Output** — `_save_workflow_code` composes the blocks into one `.py`
   (filename `<source>_<site>_workflow_<models>_<YYYYMMDD>[_<YYYYMMDD>].py`),
   saves it under `outputs/`, and returns the result dict.

## Data contracts and conventions

- **Units** (`MODEL_TARGET_UNITS`): irradiance `W/m2`; `sza` **radians**,
  `zen` **degrees**; `pressure` → hPa (the only unit conversion the
  generators perform is `Pa → hPa`, `/100`); `water_vapour` → cm;
  `ozone` → atm-cm; AOD/albedo dimensionless.
- **Time** — canonical column `UTC` (timezone-naive; source variants like
  `UTC_time` are renamed). Local time is preserved when the source provides
  it (`time_basis = "local"`), and analysis-day selection then works on local
  dates. A local-day window maps to a UTC interval for MERRA-2 auxiliary
  downloads. Accepted date formats: `YYYY-MM-DD`, `YYYYMMDD`, `YYYY/MM/DD`.
- **Evaluation conventions** — generated separation filters require
  `zen < 85` (degrees) and `ghi > 50` W/m2; forecast evaluation compares
  observed `Global` against predicted `pre_Global` (clipped at 0 into
  `pre_Global_for_separation` before separation).
- **Coordinates** — latitude ∈ [−90, 90], longitude ∈ [−180, 180]; west and
  south are negative.
- **Separation resolutions** — see `SUPPORTED_AVERAGING_PERIODS`; the
  requested `resolution_minutes` is user input only, never inferred, and
  upsampling is refused. MERRA-2 DNI/DHI must not be treated as ground truth
  for separation evaluation.
- **Metric names** — canonical set exactly `mse, rmse, mae, mbe, r2`;
  "all metrics" is not expanded into a list.

## Side effects

During `run_text` the agent: calls the LLM — once for parsing, then once per
successful download whose station coordinates are missing (the station
resolver itself retries once on invalid JSON, so N unresolved stations cost
at most 1+2N requests), performs **network downloads** for requested
sources, creates `outputs/` if needed (also at import of `config`), and
writes `workspace.json` after every successful download. Generated scripts
are never executed by the agent.
