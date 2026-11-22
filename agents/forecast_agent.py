"""Independent irradiance forecasts and forecast-driven separation."""

from __future__ import annotations

import difflib
import inspect
import re
from typing import Any

import numpy as np
import pandas as pd
import irradpy2.forecast as forecast

from agents.data_agent import DataAgent
from catalogs.data_catalog import GROUND_PRIORITY, SOURCE_COLUMNS
from generators.separation_code_generator import SeparationCodeGenerator


MODEL_LABELS = {
    "forecast_persistence": "Persistence",
    "forecast_arima": "ARIMA",
    "forecast_rnn": "RNN",
    "forecast_lstm": "LSTM",
    "forecast_informer": "Informer-style",
}
MODEL_ALIASES = {
    "persist": "forecast_persistence",
    "naive": "forecast_persistence",
    "informer": "forecast_informer",
    "informermodel": "forecast_informer",
    "transformer": "forecast_informer",
}
COMPONENTS = ("ghi", "dni", "dhi")


class ForecastCodeGenerator(SeparationCodeGenerator):
    """Save future predictions and any requested downstream separation."""

    def generate(self, prepared, sources, plot=True):
        lines, plots = self._forecast_lines(prepared, sources, plot)
        return self._compile(lines + plots)

    def generate_with_separation(self, prepared, separation, sources, *, ghi_source, start,
                                 end, forecast_plot, separation_plot):
        models = separation["models"]
        reference = prepared["reference_source"]
        lines, plots = self._forecast_lines(prepared, sources, forecast_plot)
        names = ", ".join(item["model"] for item in models)
        separation_tools = ["merge_columns"]
        if separation.get("pressure"):
            separation_tools.append("_interpolate_time")
        if separation_plot and not forecast_plot:
            separation_tools.append("plot_columns")
        lines[:0] = [
            f"from irradpy2.separation import {names}",
            f"from irradpy2.tool import {', '.join(separation_tools)}",
        ]

        lines.extend(["", "# 4. Prepare separation at forecast target times",
                      "separation_input = forecast_table.copy()"])
        site = sources[reference]
        lines.append(f"lat, lon = {site['latitude']!r}, {site['longitude']!r}")
        if start:
            lines.append(f"separation_input = separation_input[separation_input['UTC'] >= pd.Timestamp({start!r})].copy()")
        if end:
            lines.append(f"separation_input = separation_input[separation_input['UTC'] < pd.Timestamp({end!r}) + pd.Timedelta(days=1)].copy()")
        lines.extend(["if separation_input.empty:",
                      "    raise ValueError('No forecast targets fall within the separation dates.')"])

        if ghi_source == "both":
            ghi_column = prepared["components"]["ghi"]
            lines.extend([
                f"observed_ghi = pd.to_numeric({reference}_data[{ghi_column!r}], errors='coerce')",
                "observed_ghi = observed_ghi.replace([np.inf, -np.inf, -9999, -999.99, -999.9, -999, -99], np.nan)",
                f"observed_ghi.index = {reference}_data['UTC']",
                "observed_ghi = observed_ghi[~observed_ghi.index.duplicated(keep='last')]",
                "separation_input['ghi_observed'] = separation_input['UTC'].map(observed_ghi).clip(lower=0)",
                "if separation_input['ghi_observed'].isna().any():",
                "    raise ValueError('Provide measured GHI for the forecast targets to compare both separation inputs.')",
            ])

        pressure = separation.get("pressure")
        if pressure:
            source, column = pressure["source"], pressure["column"]
            if source != reference:
                lines.extend(self._read_lines(source, sources[source]))
            aligned_column = column if source == reference else f"{source}_{column}"
            lines.extend([
                f"pressure_data = {source}_data[['UTC', {column!r}]].rename(columns={{{column!r}: {aligned_column!r}}}).copy()",
                f"pressure_data[{aligned_column!r}] = pd.to_numeric(pressure_data[{aligned_column!r}], errors='coerce')",
                f"pressure_data = pressure_data[np.isfinite(pressure_data[{aligned_column!r}]) & (pressure_data[{aligned_column!r}] > 0)].dropna(subset=['UTC']).drop_duplicates('UTC', keep='last')",
                "target_times = pd.DatetimeIndex(separation_input['UTC'])",
                "if pressure_data.empty or pressure_data['UTC'].min() > target_times.min() or pressure_data['UTC'].max() < target_times.max():",
                "    raise ValueError('The pressure series must cover every forecast-driven separation target time.')",
                "pressure_aligned = _interpolate_time(pressure_data, time_col='UTC', target_index=target_times)",
                "separation_input = separation_input.merge(pressure_aligned, on='UTC', how='left', validate='one_to_one')",
            ])

        lines.extend(["", "# 5. Separate the requested GHI inputs", "separation_results = {}"])
        groups: dict[float, list[dict[str, Any]]] = {}
        for item in models:
            groups.setdefault(item["resolution"]["target_minutes"], []).append(item)

        variants = [("pred", "ghi_pred", "Forecast GHI")]
        if ghi_source == "both":
            variants.append(("obs", "ghi_observed", "Observed GHI"))

        for minutes, items in sorted(groups.items()):
            token = self._resolution_token(minutes)
            table = f"data_{token}"
            if minutes == prepared["source_resolution"]:
                lines.append(f"{table} = separation_input.copy()")
            else:
                expected = round(minutes / prepared["source_resolution"])
                lines.extend([
                    f"bins = separation_input.set_index('UTC').resample({self._frequency_literal(minutes)})",
                    f"{table} = bins.mean(numeric_only=True).loc[bins.size() == {expected}].reset_index()",
                    f"if {table}.empty:",
                    f"    raise ValueError('No complete {minutes:g}-minute separation bins are available.')",
                ])

            labels, dhi_cols, dni_cols = [], [], []
            for item in items:
                model = item["model"]
                for variant, column, label in variants:
                    args = [
                        f"{table}[{column!r}]" if value["variable"] == "ghi"
                        else self._input_expression(value, reference, table)
                        for value in item["plan"]["inputs"].values()
                    ]
                    args.extend(f"{name}={value!r}" for name, value in item["plan"]["controls"].items() if value is not None)
                    kd, dhi, dni = (f"{part}_{model}_{variant}" for part in ("kd", "dhi", "dni"))
                    lines.extend([
                        f"{kd}, {dhi}, {dni} = {model}({', '.join(args)})",
                        f"{table} = merge_columns({table}, [{kd}, {dhi}, {dni}], {[kd, dhi, dni]!r})",
                    ])
                    labels.append(f"{item['label']} ({label})")
                    dhi_cols.append(dhi)
                    dni_cols.append(dni)

            lines.append(f"separation_results[{minutes!r}] = {table}")
            lines.extend(self._save_lines(table, f"separation_{token}"))
            if separation_plot:
                plots.extend([
                    f"plot_columns({table}, {dhi_cols!r}, labels={labels!r}, x_col='UTC', title='DHI Separation ({minutes:g} min)', ylabel='Irradiance [W/m²]', marker=False)",
                    f"plot_columns({table}, {dni_cols!r}, labels={labels!r}, x_col='UTC', title='DNI Separation ({minutes:g} min)', ylabel='Irradiance [W/m²]', marker=False)",
                ])

        return self._compile(lines + plots)

    def _forecast_lines(self, prepared, sources, plot):
        reference = prepared["reference_source"]
        models = prepared["models"]
        names = ", ".join(item["model"] for item in models)
        tools = "read_csv, plot_columns" if plot else "read_csv"
        lines = [
            "from pathlib import Path",
            "import numpy as np",
            "import pandas as pd",
            f"from irradpy2.tool import {tools}",
            f"from irradpy2.forecast import {names}",
            "",
            "# 1. Read observations and select forecast history",
            *self._read_lines(reference, sources[reference]),
            f"as_of = {prepared['as_of']!r}",
            f"history_data = {reference}_data.loc[{reference}_data['UTC'] <= pd.Timestamp(as_of)]",
            "datetime = history_data['UTC'].to_numpy()",
            "output_base = Path(__file__).resolve().with_suffix('')",
            "",
            "# 2. Forecast each selected irradiance component",
            "predictions = []",
        ]
        lines.extend(f"print({warning!r})" for warning in prepared["warnings"])
        forecast_columns, labels = [], []
        for item in models:
            model = item["model"]
            args = ", ".join(f"{name}={value!r}" for name, value in item["controls"].items())
            suffix = f"_{model.removeprefix('forecast_')}" if len(models) > 1 else ""
            for component, column in prepared["components"].items():
                name = f"{component}_pred{suffix}"
                lines.extend([
                    f"values = pd.to_numeric(history_data[{column!r}], errors='coerce').to_numpy(dtype=float)",
                    f"_, future = {model}(datetime, values, as_of=as_of{', ' + args if args else ''})",
                    f"predictions.append(future.set_index('Timestamp')['pre_Global'].rename({name!r}))",
                ])
                forecast_columns.append(name)
                labels.append(f"{item['label']} {component.upper()}")

        lines.extend([
            "",
            "# 3. Export the common UTC forecast timeline",
            "if any(not series.index.equals(predictions[0].index) for series in predictions[1:]):",
            "    raise ValueError('The forecast components no longer share a time grid. Regenerate the workflow from the current input.')",
            "forecast_table = pd.concat(predictions, axis=1).rename_axis('UTC').reset_index()",
            *self._save_lines("forecast_table", "forecast"),
        ])
        plots = []
        if plot:
            plots.append(f"plot_columns(forecast_table, {forecast_columns!r}, labels={labels!r}, x_col='UTC', title='Irradiance Forecast', ylabel='Irradiance [W/m²]', marker=False)")
        return lines, plots

    def _read_lines(self, source, item):
        return [
            f"{source}_data = read_csv({self._path_literal(item['path'])})",
            *self._missing_value_lines(source, item),
            *self._time_lines(source, item, None),
        ]

    @staticmethod
    def _save_lines(table, suffix):
        return [
            f"output_path = output_base.with_name(output_base.name + '_{suffix}.csv')",
            f"{table}.to_csv(output_path, index=False)",
            "print(f'Saved {output_path}')",
        ]

    @staticmethod
    def _compile(lines):
        code = "\n".join(lines) + "\n"
        compile(code, "<generated_irradiance_forecast>", "exec")
        return code


class ForecastAgent:
    """Resolve independent univariate forecasts and their future UTC grid."""

    def __init__(self, data_agent: DataAgent | None = None, code_generator: ForecastCodeGenerator | None = None) -> None:
        self.data_agent = data_agent or DataAgent()
        self.code_generator = code_generator or ForecastCodeGenerator()

    @staticmethod
    def available_models() -> list[str]:
        return list(forecast.__all__)

    def model_summary(self) -> list[dict[str, Any]]:
        return [
            {"model": model, "label": MODEL_LABELS[model],
             "parameters": list(inspect.signature(getattr(forecast, model)).parameters)}
            for model in self.available_models()
        ]

    def resolve_model_name(self, name: str) -> str:
        lookup = {self._normalize(model): model for model in self.available_models()}
        lookup.update({self._normalize(label): model for model, label in MODEL_LABELS.items()})
        lookup.update(MODEL_ALIASES)
        key = self._normalize(name)
        if key in lookup:
            return lookup[key]
        suggestions = list(dict.fromkeys(lookup[item] for item in difflib.get_close_matches(key, lookup)))
        hint = f" Did you mean {', '.join(suggestions)}?" if suggestions else ""
        raise ValueError(f"Unknown forecast model: {name}.{hint}")

    @staticmethod
    def _normalize(value):
        return re.sub(r"[^a-z0-9]+", "", str(value).lower())

    def prepare(self, models=None, all_models=False, controls=None, forecast_minutes=None,
                preferred_sources=None, *, components=None, as_of=None, require_ghi=False):
        if not self.data_agent.sources:
            self.data_agent.add_latest_download()

        selected = self.available_models() if all_models else list(models or [])
        if not selected:
            raise ValueError("Please specify at least one forecast model.")

        requested = list(dict.fromkeys(str(item).strip().lower() for item in (components or ["ghi"])))
        if set(requested) - set(COMPONENTS):
            raise ValueError("Forecast components must be GHI, DNI, or DHI.")
        if require_ghi:
            requested = list(dict.fromkeys(["ghi", *requested]))

        controls = {name: value for name, value in (controls or {}).items() if value is not None}
        control_as_of = controls.pop("as_of", None)
        as_of = as_of if as_of is not None else control_as_of
        if forecast_minutes is not None:
            if "forecast_duration" in controls:
                raise ValueError("Specify the forecast duration once.")
            controls["forecast_duration"] = f"{forecast_minutes}min"
        if "horizon" in controls and "forecast_duration" in controls:
            raise ValueError("Specify either a forecast duration or a step count.")
        if isinstance(controls.get("forecast_duration"), pd.Timedelta):
            controls["forecast_duration"] = str(controls["forecast_duration"])
        if "order" in controls:
            controls["order"] = tuple(controls["order"])
            if len(controls["order"]) != 3 or any(type(value) is not int or value < 0 for value in controls["order"]):
                raise ValueError("ARIMA order must contain three nonnegative integers.")

        ready, accepted = [], set()
        minimum_samples = 1
        for model in dict.fromkeys(self.resolve_model_name(name) for name in selected):
            parameters = inspect.signature(getattr(forecast, model)).parameters
            model_controls = {name: value for name, value in controls.items()
                              if name in parameters and name not in {"datetime", "ghi"}}
            accepted.update(model_controls)
            if model == "forecast_arima":
                order = model_controls.get("order", parameters["order"].default)
                minimum_samples = max(minimum_samples, 20, sum(order) + 2)
            if "seq_len" in parameters:
                seq_len = model_controls.get("seq_len", parameters["seq_len"].default)
                minimum_samples = max(minimum_samples, seq_len + 1)
            ready.append({"model": model, "label": MODEL_LABELS[model], "controls": model_controls})

        unsupported = set(controls) - accepted
        if unsupported:
            raise ValueError("Unsupported forecast parameter(s): " + ", ".join(sorted(unsupported)))

        sources = self.data_agent.sources
        preferred = preferred_sources or {}
        reference = self.data_agent.reference_source()
        candidates = [preferred.get(requested[0]), reference, *GROUND_PRIORITY, *sources]
        if require_ghi:
            candidates = [reference]
        for source in dict.fromkeys(candidates):
            if source not in sources:
                continue
            item = sources[source]
            columns = {
                component: self.data_agent._find_column(item["data"], SOURCE_COLUMNS[source].get(component, []))
                for component in requested
            }
            if (columns.get("ghi") if require_ghi else any(columns.values())):
                break
        else:
            raise ValueError("The input file has no data columns for the requested irradiance components.")

        data = sources[source]["data"]
        time = data["UTC"].to_numpy()
        duration, horizon = controls.get("forecast_duration"), controls.get("horizon")
        windows, warnings = {}, []
        for component, column in columns.items():
            if column is None:
                warnings.append(f"Skipped {component.upper()}: no input column.")
                continue
            values = pd.to_numeric(data[column], errors="coerce").to_numpy(dtype=float)
            try:
                unit = self.data_agent._unit_for(sources[source], component, column)
                if unit and self.data_agent._normalize_unit(unit) != "w/m2":
                    raise ValueError("Forecasting requires irradiance in W/m². Use the standardized point CSV.")
                history, prediction = forecast.forecast_persistence(
                    time, values, horizon=horizon, forecast_duration=duration, as_of=as_of,
                )
                interval = prediction["Timestamp"].iloc[0] - history["Timestamp"].iloc[-1]
                future = pd.DatetimeIndex(prediction["Timestamp"], freq=interval)
                if len(history) < minimum_samples:
                    raise ValueError(f"The selected models require at least {minimum_samples} contiguous samples.")
            except ValueError as exc:
                warnings.append(f"Skipped {component.upper()}: {exc}")
                continue
            windows[component] = (history["Timestamp"].iloc[-1], future)

        if not windows or (require_ghi and "ghi" not in windows):
            raise ValueError(" ".join(warnings) or "No usable forecast history is available.")

        origin, future = windows["ghi"] if require_ghi else max(windows.values(), key=lambda window: window[0])
        components = {}
        for component, (component_origin, grid) in windows.items():
            if component_origin == origin and grid.equals(future):
                components[component] = columns[component]
            else:
                warnings.append(f"Skipped {component.upper()}: its last usable observation differs from the common forecast origin.")

        return {
            "ready": True, "reference_source": source, "components": components, "models": ready,
            "as_of": origin.isoformat(), "future": future, "warnings": warnings,
            "source_resolution": pd.Timedelta(future.freq).total_seconds() / 60,
        }

    def generate_code(self, models=None, all_models=False, controls=None, forecast_minutes=None,
                      plot=True, preferred_sources=None, *, components=None, as_of=None):
        prepared = self.prepare(models, all_models, controls, forecast_minutes, preferred_sources,
                                components=components, as_of=as_of)
        return self.code_generator.generate(prepared, self.data_agent.sources, plot=plot)

    @staticmethod
    def separation_times(prepared, start=None, end=None):
        times = prepared["future"]
        if start:
            times = times[times >= pd.Timestamp(start)]
        if end:
            times = times[times < pd.Timestamp(end) + pd.Timedelta(days=1)]
        if times.empty:
            raise ValueError("No forecast targets fall within the requested UTC separation dates.")
        return times

    def pressure_input(self, times, preferred=None):
        for source in self.data_agent._source_priority("pressure", preferred):
            item = self.data_agent.sources.get(source)
            if item is None:
                continue
            column = self.data_agent._find_column(item["data"], SOURCE_COLUMNS[source].get("pressure", []))
            if column is None:
                continue
            values = pd.to_numeric(item["data"][column], errors="coerce")
            time = item["data"].loc[np.isfinite(values) & (values > 0), "UTC"].dropna()
            if not time.empty and time.min() <= times.min() and time.max() >= times.max():
                return {"source": source, "column": column}
        return None

    def uses_pressure(self, models):
        return any(
            item["variable"] == "pressure"
            for model in models
            for item in self.data_agent.model_requirements("separation", model)["data_parameters"]
        )

    def generate_with_separation(self, separation_agent, forecast_models=None, forecast_all_models=False,
                                 forecast_controls=None, forecast_minutes=None, separation_models=None,
                                 separation_all_models=False, separation_resolution_minutes=None,
                                 separation_ghi_source="forecast", forecast_plot=True, separation_plot=True,
                                 separation_start=None, separation_end=None, preferred_sources=None, *,
                                 components=None, as_of=None):
        prepared = self.prepare(forecast_models, forecast_all_models, forecast_controls, forecast_minutes,
                                preferred_sources, components=components, as_of=as_of, require_ghi=True)
        if len(prepared["models"]) != 1:
            raise ValueError("Choose one forecast model to supply GHI for separation.")
        if separation_ghi_source not in {"forecast", "both"}:
            raise ValueError("Forecast-driven separation requires a forecast GHI input.")
        site = self.data_agent.sources[prepared["reference_source"]]
        if site.get("latitude") is None or site.get("longitude") is None:
            raise ValueError("Provide the station identity or coordinates for forecast-driven separation.")

        start, end = separation_agent._normalize_period(separation_start, separation_end)
        times = self.separation_times(prepared, start, end)
        if separation_ghi_source == "both":
            reference = self.data_agent.sources[prepared["reference_source"]]["data"]
            ghi = prepared["components"]["ghi"]
            measured = reference.drop_duplicates("UTC", keep="last").set_index("UTC")[ghi]
            measured = pd.to_numeric(measured, errors="coerce").replace([np.inf, -np.inf, -9999, -999.99, -999.9, -999, -99], np.nan)
            if measured.reindex(times).isna().any():
                raise ValueError("Comparing measured and predicted GHI requires measured GHI at the forecast target times. Use an earlier as_of with matching observations.")

        selected = separation_agent.available_models() if separation_all_models else list(separation_models or [])
        selected = [separation_agent.resolve_model_name(name) for name in selected]
        preferred = dict(preferred_sources or {})
        pressure = None
        if self.uses_pressure(selected):
            pressure = self.pressure_input(times, preferred.get("pressure"))
            if pressure is None:
                raise ValueError("DISC requires pressure data covering the forecast target times. Attach a matching pressure series or request available MERRA-2 pressure.")
            preferred["pressure"] = pressure["source"]

        separation = separation_agent.prepare(
            models=selected, resolution_minutes=separation_resolution_minutes, preferred_sources=preferred,
            source_resolution=prepared["source_resolution"],
        )
        unavailable = separation["missing"] + separation["skipped"]
        if unavailable:
            raise ValueError(" | ".join(f"{item['model']}: {item['reason']}" for item in unavailable))

        interval = pd.Timedelta(minutes=prepared["source_resolution"])
        for item in separation["models"]:
            minutes = item["resolution"]["target_minutes"]
            target = pd.Timedelta(minutes=minutes)
            if target % interval:
                raise ValueError(f"{item['label']} requires a separation interval that is a multiple of the forecast cadence.")
            if target > interval and not pd.Series(1, index=times).resample(target).size().eq(target // interval).any():
                raise ValueError(f"No complete {minutes:g}-minute bins are available for {item['label']}; increase the forecast duration.")

        separation["pressure"] = pressure
        return self.code_generator.generate_with_separation(
            prepared, separation, self.data_agent.sources, ghi_source=separation_ghi_source,
            start=start, end=end, forecast_plot=forecast_plot, separation_plot=separation_plot,
        )
