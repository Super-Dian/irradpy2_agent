"""GHI forecasting agent and code generator."""

from __future__ import annotations

import difflib
import inspect
import math
import re
from typing import Any

import pandas as pd
import irradpy2.forecast as forecast

from agents.data_agent import DataAgent
from generators.separation_code_generator import METRIC_FUNCTIONS, METRIC_LABELS, SeparationCodeGenerator


MODEL_LABELS = {"forecast_persistence": "Persistence", "forecast_arima": "ARIMA", "forecast_rnn": "RNN", "forecast_lstm": "LSTM", "forecast_informer": "Informer-style"}
MODEL_ALIASES = {"persistence": "forecast_persistence", "persist": "forecast_persistence", "naive": "forecast_persistence", "arima": "forecast_arima", "rnn": "forecast_rnn", "lstm": "forecast_lstm", "informer": "forecast_informer", "informermodel": "forecast_informer", "transformer": "forecast_informer"}
MIN_FORECAST_HISTORY_DAYS = {"forecast_persistence": 2, "forecast_arima": 7, "forecast_rnn": 7, "forecast_lstm": 7, "forecast_informer": 7}
MIN_TIMESTAMP_DENSITY = 0.80
MIN_VALID_GHI_RATIO = 0.70
DEEP_FORECAST_MODELS = {"forecast_rnn", "forecast_lstm", "forecast_informer"}


class ForecastCodeGenerator(SeparationCodeGenerator):
    """Generate standalone or forecast-to-separation irradpy2 code."""

    def generate(self, prepared: dict[str, Any], sources: dict[str, dict[str, Any]], plot: bool = True, evaluate: bool | None = None, metrics: list[str] | None = None, start: str | None = None, end: str | None = None) -> str:
        models, reference = prepared.get("models", []), prepared.get("reference_source")
        if not models:
            raise ValueError("No runnable forecast model is available for code generation.")
        if reference not in sources:
            raise ValueError("No valid reference data source is available for GHI forecasting.")

        evaluation_enabled, metrics = evaluate is not False, list(metrics or [])
        target_start, target_end = self._normalize_target_period(start, end)
        history_start, history_end = self._forecast_history_period(sources, reference, target_end)
        date_col = self._date_column(sources[reference])
        lines = [self._forecast_imports(models, plot, evaluation_enabled, metrics), "", "# 1. Input data"]
        lines.extend(self._input_lines(sources, {reference}, reference, history_start, history_end))
        lines.extend(["", "# 2. Read and prepare historical data"])
        lines.extend(self._data_lines([], sources, {reference}, reference, history_start, history_end, date_col))
        lines.extend(["", "# 3. Forecast GHI", "datetime, ghi = data['UTC'].to_numpy(), data['ghi'].to_numpy(dtype=float)"])
        lines.extend(self._forecast_lines(models, plot, evaluation_enabled, metrics, target_start, target_end, date_col))
        code = "\n".join(lines).rstrip() + "\n"
        compile(code, "<generated_forecast>", "exec")
        return code

    def generate_with_separation(self, forecast_prepared: dict[str, Any], separation_prepared: dict[str, Any], sources: dict[str, dict[str, Any]], forecast_plot: bool = True, separation_plot: bool = True, forecast_evaluate: bool | None = None, forecast_metrics: list[str] | None = None, evaluate: bool | None = None, metrics: list[str] | None = None, forecast_start: str | None = None, forecast_end: str | None = None, separation_start: str | None = None, separation_end: str | None = None, separation_ghi_source: str = "both") -> str:
        forecast_models, separation_models = forecast_prepared.get("models", []), separation_prepared.get("models", [])
        reference = forecast_prepared.get("reference_source") or separation_prepared.get("reference_source")
        if len(forecast_models) != 1:
            raise ValueError("Forecast-to-separation workflows currently require exactly one forecast model.")
        if not separation_models:
            raise ValueError("No runnable separation model is available for the combined workflow.")
        if reference not in sources:
            raise ValueError("No valid reference data source is available for the combined workflow.")
        if separation_ghi_source not in {"forecast", "both"}:
            raise ValueError("A combined workflow requires separation GHI source 'forecast' or 'both'.")

        forecast_target = self._normalize_target_period(forecast_start, forecast_end)
        separation_target = self._normalize_target_period(separation_start, separation_end)
        if forecast_target == (None, None):
            forecast_target = separation_target
        if separation_target == (None, None):
            separation_target = forecast_target
        self._validate_combined_periods(forecast_target, separation_target)
        history_start, history_end = self._forecast_history_period(sources, reference, forecast_target[1])
        used_sources = self._used_sources(separation_models, reference)
        date_col = self._date_column(sources[reference])
        observed_dhi = self._observed_column(sources[reference], "dhi") is not None
        observed_dni = self._observed_column(sources[reference], "dni") is not None
        forecast_evaluation_enabled, forecast_metrics = forecast_evaluate is not False, list(forecast_metrics or [])
        evaluation_enabled, metrics = evaluate is not False, list(metrics or [])
        filter_enabled = (separation_plot or evaluation_enabled) and (observed_dhi or observed_dni)

        lines = [self._combined_imports(forecast_models, separation_models, used_sources, forecast_plot, separation_plot, forecast_evaluation_enabled, forecast_metrics, evaluation_enabled, filter_enabled, metrics, observed_dhi, observed_dni), "", "# 1. Input data"]
        lines.extend(self._input_lines(sources, used_sources, reference, history_start, history_end))
        lines.extend(["", "# 2. Read and prepare historical data"])
        lines.extend(self._data_lines(separation_models, sources, used_sources, reference, history_start, history_end, date_col))
        lines.extend(["", "# 3. Forecast GHI"])
        model = forecast_models[0]
        lines.extend(["datetime, ghi = data['UTC'].to_numpy(), data['ghi'].to_numpy(dtype=float)", f"ori_data, pre_data = {self._forecast_call(model)}", "result_data = data.merge(ori_data.merge(pre_data, on='Timestamp', how='inner'), left_on='UTC', right_on='Timestamp', how='inner').drop(columns='Timestamp')"])
        lines.extend(self._target_filter_lines("result_data", forecast_target[0], forecast_target[1], date_col, "forecast"))
        lines.append("result_data['pre_Global_for_separation'] = result_data['pre_Global'].clip(lower=0)")
        if forecast_evaluation_enabled:
            lines.extend(self._forecast_evaluation_lines("result_data", model.get("label") or MODEL_LABELS.get(model["model"], model["model"]), forecast_metrics, initialize=True, print_result=True))
        if forecast_plot:
            lines.append("plot_columns(result_data, y_cols=['Global', 'pre_Global'], labels=['Observed GHI', 'Predicted GHI'], x_col='UTC', title='GHI Forecast', ylabel='Irradiance [W/m²]', marker=False)")

        lines.extend(["", "# 4. Select forecast samples for separation", "separation_input_data = result_data.copy()"])
        lines.extend(self._target_filter_lines("separation_input_data", separation_target[0], separation_target[1], date_col, "separation"))
        lines.extend(["if not (pd.to_numeric(separation_input_data['ghi'], errors='coerce') > 50).any():", "    raise ValueError('No valid daytime GHI samples are available for forecast-to-separation modeling.')"])
        lines.extend(["", "# 5. Run separation using the requested GHI source"])
        lines.extend(self._combined_separation_lines(separation_models, separation_prepared.get("source_resolution"), reference, separation_plot, evaluation_enabled, filter_enabled, metrics, observed_dhi, observed_dni, separation_ghi_source, "separation_input_data"))
        if evaluate is True and not (observed_dhi or observed_dni):
            lines.extend(["", "print('Separation evaluation skipped: observed DHI/DNI are not available in the reference data.')"])
        code = "\n".join(lines).rstrip() + "\n"
        compile(code, "<generated_forecast_separation>", "exec")
        return code

    def _forecast_lines(self, models, plot, evaluation_enabled, metrics, target_start=None, target_end=None, date_col="UTC"):
        lines = ["forecast_results = {}"]
        if evaluation_enabled: lines.append("forecast_evaluation = {}")
        for index, item in enumerate(models):
            suffix = self._suffix(item["model"]); single = len(models) == 1; label = item.get("label") or MODEL_LABELS.get(item["model"], item["model"])
            ori, pre, result = ("ori_data", "pre_data", "result_data") if single else (f"ori_{suffix}", f"pre_{suffix}", f"result_{suffix}")
            prediction = "prediction_data" if single else f"prediction_{suffix}"
            lines.extend([f"{ori}, {pre} = {self._forecast_call(item)}", f"{prediction} = {ori}.merge({pre}, on='Timestamp', how='inner')", f"{result} = data.merge({prediction}, left_on='UTC', right_on='Timestamp', how='inner').drop(columns='Timestamp')"])
            lines.extend(self._target_filter_lines(result, target_start, target_end, date_col, "forecast"))
            lines.append(f"forecast_results[{label!r}] = {result}")
            if evaluation_enabled: lines.extend(self._forecast_evaluation_lines(result, label, metrics))
            if plot: lines.append(f"plot_columns({result}, y_cols=['Global', 'pre_Global'], labels=['Observed GHI', 'Predicted GHI'], x_col='UTC', title={label!r} + ' GHI Forecast', ylabel='Irradiance [W/m²]', marker=False)")
        if evaluation_enabled: lines.extend(["print()", "print('Forecast evaluation')","print(pd.DataFrame(forecast_evaluation).T.round(4).to_string())"])
        return lines

    @staticmethod
    def _forecast_evaluation_lines(result, label, metrics, initialize=False, print_result=False):
        lines = ["forecast_evaluation = {}"] if initialize else []
        lines.extend([f"forecast_valid = {result}[['Global', 'pre_Global']].replace([np.inf, -np.inf], np.nan).dropna()", "if len(forecast_valid) < 2:", "    raise ValueError('Forecast evaluation requires at least two valid observed/predicted pairs.')"])
        if not metrics or "r2" in metrics:
            lines.extend(["if forecast_valid['Global'].nunique() < 2:", "    raise ValueError('R2 is undefined because the selected forecast target contains no observed GHI variation; check the target period and historical coverage.')"])
        if metrics:
            values = ", ".join(f"{METRIC_LABELS[metric]!r}: {METRIC_FUNCTIONS[metric]}({result}, obs_col='Global', pred_col='pre_Global')" for metric in metrics)
            lines.append(f"forecast_evaluation[{label!r}] = {{{values}}}")
        else:
            lines.append(f"forecast_evaluation[{label!r}] = cal_metrics({result}, obs_col='Global', pred_col='pre_Global')")
        if print_result: lines.extend(["print()", "print('Forecast evaluation')",
                                       "print(pd.DataFrame(forecast_evaluation).T.round(4).to_string())"])
        return lines

    @staticmethod
    def _forecast_call(item):
        controls = item.get("controls", {}); args = ["datetime", "ghi"]
        args.extend(f"{name}={value!r}" for name, value in controls.items()); return f"{item['model']}({', '.join(args)})"

    def _combined_separation_lines(self, models, source_resolution, reference, plot, evaluation_enabled, filter_enabled, metrics, observed_dhi, observed_dni, ghi_source="both", base_data_name="result_data"):
        groups: dict[float, list[dict[str, Any]]] = {}
        for item in models: groups.setdefault(float(item["resolution"]["target_minutes"]), []).append(item)
        lines = ["separation_results = {}"]
        variants = []
        if ghi_source in {"observed", "both"}: variants.append(("obs", "Global", "observed GHI"))
        if ghi_source in {"forecast", "both"}: variants.append(("pred", "pre_Global_for_separation", "predicted GHI"))
        if evaluation_enabled and (observed_dhi or observed_dni): lines.append("evaluation = {}")
        for target in sorted(groups):
            token, data_name, eval_name = self._resolution_token(target), f"data_{self._resolution_token(target)}", f"eval_{self._resolution_token(target)}"
            lines.append(f"{data_name} = {base_data_name}.copy()" if source_resolution is not None and float(source_resolution) == target else f"{data_name} = {base_data_name}.set_index('UTC').resample({self._frequency_literal(target)}).mean(numeric_only=True).dropna(how='all').reset_index()")
            outputs = []
            for item in groups[target]:
                model, suffix, label, plan = item["model"], self._suffix(item["model"]), item.get("label") or item["model"], item["plan"]
                for variant, ghi_col, tag in variants:
                    args = [self._combined_input_expression(input_plan, reference, data_name, ghi_col) for input_plan in plan["inputs"].values()]
                    args.extend(f"{name}={value!r}" for name, value in plan.get("controls", {}).items() if value is not None)
                    kd, dhi, dni = f"kd_{suffix}_{variant}", f"dhi_{suffix}_{variant}", f"dni_{suffix}_{variant}"
                    lines.extend([f"{kd}, {dhi}, {dni} = {model}({', '.join(args)})", f"{data_name} = merge_columns({data_name}, [{kd}, {dhi}, {dni}], ['{kd}', '{dhi}', '{dni}'])"])
                    outputs.append({"label": f"{label} ({tag})", "dhi": dhi, "dni": dni})
            key = self._clean_number(target); lines.append(f"separation_results[{key!r}] = {data_name}")
            if filter_enabled: lines.extend(self._filter_lines(data_name, token, outputs, observed_dhi, observed_dni))
            if evaluation_enabled and (observed_dhi or observed_dni): lines.extend(self._evaluation_lines(eval_name, key, target, outputs, metrics, observed_dhi, observed_dni))
            if plot:
                plot_name = eval_name if filter_enabled else data_name
                dhi_cols = (["dhi"] if observed_dhi else []) + [x["dhi"] for x in outputs]; dhi_labels = (["Observed DHI"] if observed_dhi else []) + [x["label"] + " DHI" for x in outputs]
                dni_cols = (["dni"] if observed_dni else []) + [x["dni"] for x in outputs]; dni_labels = (["Observed DNI"] if observed_dni else []) + [x["label"] + " DNI" for x in outputs]
                lines.extend([f"plot_columns({plot_name}, y_cols={dhi_cols!r}, labels={dhi_labels!r}, x_col='UTC', title='DHI Separation Comparison ({self._clean_number(target)} min)', ylabel='Irradiance [W/m²]', marker=False)", f"plot_columns({plot_name}, y_cols={dni_cols!r}, labels={dni_labels!r}, x_col='UTC', title='DNI Separation Comparison ({self._clean_number(target)} min)', ylabel='Irradiance [W/m²]', marker=False)"])
        return lines

    @staticmethod
    def _normalize_target_period(start, end):
        if not (start or end):
            return None, None
        return start or end, end or start

    def _forecast_history_period(self, sources, reference, target_end):
        item = sources[reference]
        date_col = self._date_column(item)
        time = pd.to_datetime(item["data"][date_col], errors="coerce").dropna()
        if time.empty:
            raise ValueError(f"No valid timestamps were found in the {reference} data.")
        available_start = time.min().date().isoformat()
        available_end = time.max().date().isoformat()
        history_end = target_end or available_end
        if pd.Timestamp(history_end).date() > pd.Timestamp(available_end).date():
            raise ValueError(f"Forecast target end {history_end} is outside the available {reference} data ending {available_end}.")
        return available_start, history_end

    @staticmethod
    def _validate_combined_periods(forecast_target, separation_target):
        forecast_start, forecast_end = forecast_target
        separation_start, separation_end = separation_target
        if not (forecast_start and forecast_end and separation_start and separation_end):
            return
        if pd.Timestamp(separation_start) < pd.Timestamp(forecast_start) or pd.Timestamp(separation_end) > pd.Timestamp(forecast_end):
            raise ValueError("The separation period must fall within the forecast target period in a forecast-to-separation workflow.")

    @staticmethod
    def _target_filter_lines(data_name, start, end, date_col, label):
        lines = []
        if start and end:
            token = re.sub(r"[^a-zA-Z0-9]+", "_", label).strip("_").lower()
            lines.extend([f"{token}_target_start = pd.Timestamp({start!r})", f"{token}_target_end = pd.Timestamp({end!r}) + pd.Timedelta(days=1)", f"{data_name} = {data_name}[({data_name}[{date_col!r}] >= {token}_target_start) & ({data_name}[{date_col!r}] < {token}_target_end)].copy()"])
        lines.extend([f"if {data_name}.empty:", f"    raise ValueError('No {label} samples remain after timestamp alignment and period selection.')"])
        return lines

    def _combined_input_expression(self, item, reference, data_name, ghi_col):
        if item.get("kind") == "column" and item.get("variable") == "ghi": return f"{data_name}[{ghi_col!r}]"
        return self._input_expression(item, reference, data_name)

    @staticmethod
    def _forecast_imports(models, plot, evaluation_enabled, metrics):
        tools = {"_clean_negative", "read_csv"}
        if plot: tools.add("plot_columns")
        if evaluation_enabled: tools.update(METRIC_FUNCTIONS[m] for m in metrics) if metrics else tools.add("cal_metrics")
        names = ", ".join(item["model"] for item in models)
        return "\n".join(["import numpy as np", "import pandas as pd", "", f"from irradpy2.tool import {', '.join(sorted(tools))}", f"from irradpy2.forecast import {names}"])

    @staticmethod
    def _combined_imports(forecast_models, separation_models, used_sources, forecast_plot, separation_plot, forecast_evaluation_enabled, forecast_metrics, evaluation_enabled, filter_enabled, metrics, observed_dhi, observed_dni):
        tools = {"read_csv", "merge_columns", "_clean_negative"}
        if len(used_sources) > 1: tools.add("_interpolate_time")
        if forecast_plot or separation_plot: tools.add("plot_columns")
        if forecast_evaluation_enabled: tools.update(METRIC_FUNCTIONS[m] for m in forecast_metrics) if forecast_metrics else tools.add("cal_metrics")
        if filter_enabled: tools.add("filter_sep_data" if observed_dhi and observed_dni else "cal_zen")
        if evaluation_enabled and (observed_dhi or observed_dni): tools.update(METRIC_FUNCTIONS[m] for m in metrics) if metrics else tools.add("cal_metrics")
        forecast_names = ", ".join(item["model"] for item in forecast_models); separation_names = ", ".join(item["model"] for item in separation_models)
        return "\n".join(["import numpy as np", "import pandas as pd", "", f"from irradpy2.tool import {', '.join(sorted(tools))}", f"from irradpy2.forecast import {forecast_names}", f"from irradpy2.separation import {separation_names}"])


class ForecastAgent:
    """Resolve GHI forecast models, prepare data, and generate code."""

    def __init__(self, data_agent: DataAgent | None = None, code_generator: ForecastCodeGenerator | None = None) -> None: self.data_agent = data_agent or DataAgent(); self.code_generator = code_generator or ForecastCodeGenerator()

    @staticmethod
    def available_models() -> list[str]:
        names = getattr(forecast, "__all__", None); return [name for name in names if hasattr(forecast, name)] if names else [name for name, value in inspect.getmembers(forecast, inspect.isfunction) if name.startswith("forecast_")]

    def model_summary(self) -> list[dict[str, Any]]: return [{"model": model, "label": MODEL_LABELS.get(model, model), "parameters": list(inspect.signature(getattr(forecast, model)).parameters)} for model in self.available_models()]

    def resolve_model_name(self, name: str) -> str:
        requested = str(name).strip()
        if not requested: raise ValueError("Forecast model name cannot be empty.")
        models = self.available_models()
        if requested in models: return requested
        lookup = {self._normalize(model): model for model in models}; lookup.update({self._normalize(label): model for model, label in MODEL_LABELS.items() if model in models}); lookup.update({self._normalize(alias): model for alias, model in MODEL_ALIASES.items() if model in models}); key = self._normalize(requested)
        if key in lookup: return lookup[key]
        matches = difflib.get_close_matches(key, list(lookup), n=3, cutoff=0.5); suggestions = list(dict.fromkeys(lookup[item] for item in matches))
        raise ValueError(f"Unknown forecast model: {requested}." + (f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""))

    def prepare(self, models: list[str] | None = None, all_models: bool = False, controls: dict[str, Any] | None = None, forecast_minutes: float | None = None, preferred_sources: dict[str, str] | None = None) -> dict[str, Any]:
        self._ensure_data(); selected = self.available_models() if all_models else list(models or [])
        if not selected: raise ValueError("Please specify at least one forecast model.")
        resolved = []
        for model in selected:
            name = self.resolve_model_name(model)
            if name not in resolved: resolved.append(name)
        reference = self.data_agent.reference_source(); source_resolution = self.data_agent.sources.get(reference, {}).get("frequency_minutes") if reference else None; controls = dict(controls or {}); ready, missing, accepted = [], [], set()
        for model in resolved:
            plan = self.data_agent.plan_model("forecast", model, preferred_sources=preferred_sources); signature = inspect.signature(getattr(forecast, model)); model_controls = {}
            for key, value in controls.items():
                if key in signature.parameters: model_controls[key] = tuple(value) if key == "order" and isinstance(value, list) else value; accepted.add(key)
            if forecast_minutes is not None:
                if "horizon" not in signature.parameters: raise ValueError(f"{MODEL_LABELS.get(model, model)} does not expose a fixed horizon parameter in the current irradpy2 implementation.")
                if source_resolution is None: raise ValueError("The source time resolution is required to convert forecast minutes into horizon steps.")
                steps = float(forecast_minutes) / float(source_resolution)
                if abs(steps - round(steps)) > 1e-9: raise ValueError(f"Forecast period {forecast_minutes} min is not an integer multiple of the source resolution {source_resolution} min.")
                model_controls["horizon"] = int(round(steps))
            item = {"model": model, "label": MODEL_LABELS.get(model, model), "plan": plan, "controls": model_controls}
            if plan.get("missing") or plan.get("ignored"): item["reason"] = self._missing_message(plan); missing.append(item)
            else: ready.append(item)
        unsupported = [key for key in controls if key not in accepted]
        if unsupported: raise ValueError("Unsupported forecast parameter(s): " + ", ".join(unsupported))
        return {"ready": bool(ready) and not missing, "reference_source": reference, "source_resolution": self._clean_number(source_resolution), "forecast_minutes": self._clean_number(forecast_minutes), "models": ready, "missing": missing}

    def required_downloads(self, models: list[str] | None = None, all_models: bool = False, controls: dict[str, Any] | None = None, forecast_minutes: float | None = None, preferred_sources: dict[str, str] | None = None) -> dict[str, list[str]]:
        prepared = self.prepare(models=models, all_models=all_models, controls=controls, forecast_minutes=forecast_minutes, preferred_sources=preferred_sources); result: dict[str, list[str]] = {}
        for item in prepared["missing"]:
            for parameter in item["plan"].get("missing", []):
                info = item["plan"].get("inputs", {}).get(parameter, {}); variable = info.get("variable", parameter)
                for source in info.get("suggested_sources", []):
                    if source in {"stations.csv", "download_request", "clear_sky_result"}: continue
                    result.setdefault(source, [])
                    if variable not in result[source]: result[source].append(variable)
        return result

    def generate_code(self, models: list[str] | None = None, all_models: bool = False, controls: dict[str, Any] | None = None, forecast_minutes: float | None = None, plot: bool = True, evaluate: bool | None = None, metrics: list[str] | None = None, start: str | None = None, end: str | None = None, preferred_sources: dict[str, str] | None = None) -> str:
        prepared = self.prepare(models=models, all_models=all_models, controls=controls, forecast_minutes=forecast_minutes, preferred_sources=preferred_sources)
        if prepared["missing"]: raise ValueError("Required forecast inputs are not available. " + " | ".join(f"{item['model']}: {item['reason']}" for item in prepared["missing"]))
        start, end = self._normalize_period(start, end); self._validate_period(prepared["reference_source"], start, end); self._validate_history_requirements(prepared, end); return self.code_generator.generate(prepared, self.data_agent.sources, plot=plot, evaluate=evaluate, metrics=metrics or [], start=start, end=end)

    def generate_with_separation(self, separation_agent, forecast_models: list[str] | None = None, forecast_all_models: bool = False, forecast_controls: dict[str, Any] | None = None, forecast_minutes: float | None = None, separation_models: list[str] | None = None, separation_all_models: bool = False, separation_resolution_minutes: float | None = None, separation_ghi_source: str = "both", forecast_plot: bool = True, separation_plot: bool = True, forecast_evaluate: bool | None = None, forecast_metrics: list[str] | None = None, evaluate: bool | None = None, metrics: list[str] | None = None, forecast_start: str | None = None, forecast_end: str | None = None, separation_start: str | None = None, separation_end: str | None = None, preferred_sources: dict[str, str] | None = None) -> str:
        f_prepared = self.prepare(models=forecast_models, all_models=forecast_all_models, controls=forecast_controls, forecast_minutes=forecast_minutes, preferred_sources=preferred_sources)
        s_prepared = separation_agent.prepare(models=separation_models, all_models=separation_all_models, resolution_minutes=separation_resolution_minutes, preferred_sources=preferred_sources)
        if f_prepared["missing"]: raise ValueError("Required forecast inputs are not available. " + " | ".join(f"{item['model']}: {item['reason']}" for item in f_prepared["missing"]))
        if s_prepared["missing"]: raise ValueError("Required separation inputs are not available. " + " | ".join(f"{item['model']}: {item['reason']}" for item in s_prepared["missing"]))
        if not s_prepared["models"]: raise ValueError("No runnable separation model is available.")
        f_start, f_end = self._normalize_period(forecast_start, forecast_end); s_start, s_end = self._normalize_period(separation_start, separation_end); self._validate_period(f_prepared["reference_source"], f_start, f_end); self._validate_period(s_prepared["reference_source"], s_start, s_end); self._validate_history_requirements(f_prepared, f_end or s_end)
        return self.code_generator.generate_with_separation(f_prepared, s_prepared, self.data_agent.sources, forecast_plot=forecast_plot, separation_plot=separation_plot, forecast_evaluate=forecast_evaluate, forecast_metrics=forecast_metrics or [], evaluate=evaluate, metrics=metrics or [], forecast_start=f_start, forecast_end=f_end, separation_start=s_start, separation_end=s_end, separation_ghi_source=separation_ghi_source)

    def _ensure_data(self) -> None:
        if not self.data_agent.sources: self.data_agent.add_latest_download()

    def _validate_period(self, reference: str | None, start: str | None, end: str | None) -> None:
        if not start or not end or not reference: return
        dates = self.data_agent.available_dates(reference)
        if not dates: raise ValueError(f"No valid timestamps were found in the {reference} data.")
        requested_start, requested_end = pd.Timestamp(start).date(), pd.Timestamp(end).date()
        if requested_start < min(dates) or requested_end > max(dates): raise ValueError(f"Requested forecast period {start} to {end} is outside the available {reference} dates {min(dates)} to {max(dates)}.")

    def _validate_history_requirements(self, prepared: dict[str, Any], target_end: str | None) -> None:
        """Reject short or sparse forecast histories before generating unusable code."""
        reference = prepared.get("reference_source")
        if not reference or reference not in self.data_agent.sources:
            raise ValueError("No reference data source is available for forecast history validation.")

        source = self.data_agent.sources[reference]
        date_col = "local_time" if source.get("time_basis") == "local" else "UTC"
        ghi_col = self._forecast_ghi_column(prepared, reference)
        if date_col not in source["data"].columns or ghi_col not in source["data"].columns:
            raise ValueError(f"Forecast history validation requires {date_col!r} and {ghi_col!r} in the {reference} data.")

        timestamps = pd.to_datetime(source["data"][date_col], errors="coerce", utc=True).dt.tz_convert(None)
        ghi = pd.to_numeric(source["data"][ghi_col], errors="coerce").replace([float("inf"), float("-inf")], float("nan"))
        history = pd.DataFrame({"timestamp": timestamps, "ghi": ghi}).dropna(subset=["timestamp"])
        if target_end:
            history = history[history["timestamp"] < pd.Timestamp(target_end) + pd.Timedelta(days=1)]
        history = history.sort_values("timestamp").drop_duplicates("timestamp", keep="last")
        if history.empty:
            raise ValueError("No timestamped samples are available in the forecast history.")

        frequency = source.get("frequency_minutes") or self._infer_frequency_minutes(history["timestamp"])
        if frequency is None or float(frequency) <= 0:
            raise ValueError("The forecast history frequency could not be determined.")

        frequency = float(frequency)
        sample_count = len(history)
        span_minutes = max(0.0, (history["timestamp"].iloc[-1] - history["timestamp"].iloc[0]).total_seconds() / 60.0)
        coverage_days = (span_minutes + frequency) / 1440.0
        expected_samples = max(1, int(math.floor(span_minutes / frequency + 1e-9)) + 1)
        timestamp_density = min(1.0, sample_count / expected_samples)
        valid_ghi = history["ghi"].dropna()
        valid_ghi_ratio = len(valid_ghi) / sample_count
        problems = []

        for item in prepared.get("models", []):
            model = item["model"]
            required_days = MIN_FORECAST_HISTORY_DAYS.get(model, 7)
            required_samples = self._minimum_model_samples(item)
            if coverage_days + 1e-9 < required_days or sample_count < required_samples:
                label = item.get("label") or MODEL_LABELS.get(model, model)
                problems.append(f"{label} requires at least {required_days} days and {required_samples} timestamped samples; available history is {coverage_days:.2f} days and {sample_count} samples")

        if timestamp_density < MIN_TIMESTAMP_DENSITY:
            problems.append(f"timestamp density is {timestamp_density:.1%}, below the required {MIN_TIMESTAMP_DENSITY:.0%}")
        if valid_ghi_ratio < MIN_VALID_GHI_RATIO:
            problems.append(f"valid GHI coverage is {valid_ghi_ratio:.1%}, below the required {MIN_VALID_GHI_RATIO:.0%}")
        if valid_ghi.empty or valid_ghi.max() <= 0:
            problems.append("the forecast history contains no positive GHI value")
        if valid_ghi.nunique() < 2:
            problems.append("the forecast history contains no usable GHI variation")

        if problems:
            history_end = history["timestamp"].iloc[-1].date().isoformat()
            raise ValueError("Insufficient forecast history through " + history_end + ". " + " | ".join(problems) + ". Forecasting uses all downloaded history up to the target end; download or attach a longer and more complete period.")

    @staticmethod
    def _forecast_ghi_column(prepared: dict[str, Any], reference: str) -> str:
        """Return the reference-data column selected for the GHI input."""
        for model in prepared.get("models", []):
            for item in model.get("plan", {}).get("inputs", {}).values():
                if item.get("kind") == "column" and item.get("variable") == "ghi" and item.get("source") == reference:
                    return item["column"]
        return "ghi"

    @staticmethod
    def _infer_frequency_minutes(timestamps: pd.Series) -> float | None:
        """Infer the median positive timestamp interval in minutes."""
        differences = timestamps.sort_values().diff().dt.total_seconds().div(60).dropna()
        differences = differences[differences > 0]
        return None if differences.empty else float(differences.median())

    @staticmethod
    def _minimum_model_samples(item: dict[str, Any]) -> int:
        """Calculate the implementation-level sample minimum for one model."""
        model = item["model"]
        controls = item.get("controls", {})
        signature = inspect.signature(getattr(forecast, model))

        def parameter(name: str, fallback: Any) -> Any:
            if name in controls:
                return controls[name]
            value = signature.parameters[name].default if name in signature.parameters else fallback
            return fallback if value is inspect.Parameter.empty else value

        horizon = int(parameter("horizon", 1))
        if model == "forecast_persistence":
            test_ratio = float(parameter("test_ratio", 0.15))
            size = max(2, horizon + 1)
            while max(int(size * (1 - test_ratio)), horizon) >= size:
                size += 1
            return size

        if model == "forecast_arima":
            test_ratio = float(parameter("test_ratio", 0.15))
            size = 21
            while int(size * (1 - test_ratio)) < 20 or size - int(size * (1 - test_ratio)) < 1:
                size += 1
            return size

        if model in DEEP_FORECAST_MODELS:
            window = int(parameter("seq_len", 72)) + horizon
            size = max(3, window * 3)
            while True:
                temporary = int(math.ceil(size * 0.3))
                training = size - temporary
                testing = int(math.ceil(temporary * 0.5))
                validation = temporary - testing
                if min(training, validation, testing) >= window:
                    return size
                size += 1

        return max(2, horizon + 1)

    @staticmethod
    def _normalize_period(start, end): return (start or end, end or start) if start or end else (None, None)

    @staticmethod
    def _missing_message(plan): return ", ".join(plan.get("missing", []) + plan.get("ignored", [])) or "missing inputs"

    @staticmethod
    def _normalize(value): return re.sub(r"[^a-z0-9]+", "", str(value).lower())

    @staticmethod
    def _clean_number(value):
        if value is None: return None
        value = float(value); return int(value) if value.is_integer() else value