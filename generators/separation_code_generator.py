"""Generate standalone irradpy2 code for irradiance separation models."""

from __future__ import annotations

import re
from typing import Any

from catalogs.data_catalog import SOURCE_COLUMNS, SOURCE_MISSING_VALUES
from catalogs.separation_catalog import MODEL_LABELS


METRIC_FUNCTIONS = {"mse": "cal_mse", "rmse": "cal_rmse", "mae": "cal_mae", "mbe": "cal_mbe", "r2": "cal_r2"}
METRIC_LABELS = {"mse": "MSE", "rmse": "RMSE", "mae": "MAE", "mbe": "MBE", "r2": "R2"}


class SeparationCodeGenerator:
    """Convert separation plans into standalone irradpy2 code."""

    def generate(self, prepared: dict[str, Any], sources: dict[str, dict[str, Any]], plot: bool = True, evaluate: bool | None = None, metrics: list[str] | None = None, start: str | None = None, end: str | None = None) -> str:
        models = prepared.get("models", [])
        reference = prepared.get("reference_source")

        if not models:
            raise ValueError("No runnable separation model is available for code generation.")
        if reference not in sources:
            raise ValueError("No valid reference data source is available for separation modeling.")

        used_sources = self._used_sources(models, reference)
        begin, finish = self._resolve_period(sources, reference, start, end)
        date_col = self._date_column(sources[reference])
        observed_dhi = self._observed_column(sources[reference], "dhi") is not None
        observed_dni = self._observed_column(sources[reference], "dni") is not None
        evaluation_enabled = evaluate is not False
        filter_enabled = (plot or evaluation_enabled) and (observed_dhi or observed_dni)
        metrics = list(metrics or [])

        lines = [self._build_imports(models, plot, used_sources, evaluation_enabled, filter_enabled, metrics, observed_dhi,observed_dni), "", "# 1. Input data"]
        lines.extend(self._input_lines(sources, used_sources, reference, begin, finish))
        lines.extend(["", "# 2. Read and prepare data"])
        lines.extend(self._data_lines(models, sources, used_sources, reference, begin, finish, date_col))
        lines.extend(["", "# 3. Run separation models"])
        lines.extend(self._model_lines(models, prepared.get("source_resolution"), reference, plot, evaluation_enabled,
                                       filter_enabled, metrics, observed_dhi, observed_dni))

        if evaluate is True and not (observed_dhi or observed_dni):
            lines.extend(["", "# Evaluation", "print('Separation evaluation skipped: observed DHI/DNI are not available in the reference data.')"])

        skipped = prepared.get("skipped", [])

        if skipped:
            lines.extend(["", "# Skipped models"])
            lines.extend(f"# {item['model']}: {item.get('reason', 'not runnable')}" for item in skipped)

        code = "\n".join(lines).rstrip() + "\n"
        compile(code, "<generated_separation>", "exec")
        return code

    def _build_imports(self, models, plot, used_sources, evaluation_enabled, filter_enabled, metrics, observed_dhi,
                       observed_dni):
        tools = {"read_csv", "merge_columns", "_clean_negative"}

        if len(used_sources) > 1:
            tools.add("_interpolate_time")

        if plot:
            tools.add("plot_columns")

        if filter_enabled:
            if observed_dhi and observed_dni:
                tools.add("filter_sep_data")
            else:
                tools.add("cal_zen")

        if evaluation_enabled and (observed_dhi or observed_dni):
            if metrics:
                tools.update(METRIC_FUNCTIONS[metric] for metric in metrics)
            else:
                tools.add("cal_metrics")

        model_names = ", ".join(item["model"] for item in models)

        return "\n".join([
            "import numpy as np",
            "import pandas as pd",
            "",
            f"from irradpy2.tool import {', '.join(sorted(tools))}",
            f"from irradpy2.separation import {model_names}",
        ])

    def _input_lines(self, sources, used_sources, reference, begin, end):
        lines = [f"{source}_path = {self._path_literal(sources[source]['path'])}" for source in sorted(used_sources)]
        ref = sources[reference]

        if ref.get("latitude") is not None and ref.get("longitude") is not None:
            lines.append(f"lat, lon = {float(ref['latitude'])!r}, {float(ref['longitude'])!r}")

        if begin and end:
            lines.append(f"begin, end = {begin!r}, {end!r}")

        return lines

    def _data_lines(self, models, sources, used_sources, reference, begin, end, date_col):
        lines = []

        for source in sorted(used_sources):
            lines.append(f"{source}_data = read_csv({source}_path)")
            lines.extend(self._missing_value_lines(source, sources[source]))
            lines.extend(self._time_lines(source, sources[source], reference))

        rename_map = self._ground_column_map(reference, sources[reference])

        if rename_map:
            lines.append(f"{reference}_data = {reference}_data.rename(columns={rename_map!r})")

        lines.append(f"data = {reference}_data.copy()")

        if begin and end:
            lines.extend([
                "period_start = pd.Timestamp(begin)",
                "period_end = pd.Timestamp(end) + pd.Timedelta(days=1)",
                f"data = data[(data[{date_col!r}] >= period_start) & (data[{date_col!r}] < period_end)].copy()",
            ])

        lines.append("data = data[data['UTC'].notna()].copy()")
        lines.append("data = _clean_negative(data, cols=['ghi', 'dni', 'dhi'], lower=0)")
        lines.extend(self._alignment_lines(models, used_sources, reference))
        lines.append("data = data.sort_values('UTC').reset_index(drop=True)")
        return lines

    def _model_lines(self, models, source_resolution, reference, plot, evaluation_enabled, filter_enabled, metrics,
                     observed_dhi, observed_dni):
        groups: dict[float, list[dict[str, Any]]] = {}

        for item in models:
            target = float(item["resolution"]["target_minutes"])
            groups.setdefault(target, []).append(item)

        lines = ["results = {}"]

        if evaluation_enabled and (observed_dhi or observed_dni):
            lines.append("evaluation = {}")

        for target in sorted(groups):
            group = groups[target]
            token = self._resolution_token(target)
            data_name = f"data_{token}"
            eval_name = f"eval_{token}"

            if source_resolution is not None and float(source_resolution) == target:
                lines.append(f"{data_name} = data.copy()")
            else:
                lines.append(
                    f"{data_name} = data.set_index('UTC').resample({self._frequency_literal(target)}).mean(numeric_only=True).dropna(how='all').reset_index()")

            outputs = []

            for item in group:
                model = item["model"]
                suffix = self._suffix(model)
                label = item.get("label") or MODEL_LABELS.get(model, model)
                plan = item["plan"]

                args = [self._input_expression(input_plan, reference, data_name) for input_plan in
                        plan["inputs"].values()]
                args.extend(
                    f"{name}={value!r}" for name, value in plan.get("controls", {}).items() if value is not None)

                kd = f"kd_{suffix}"
                dhi = f"dhi_{suffix}"
                dni = f"dni_{suffix}"

                lines.append(f"{kd}, {dhi}, {dni} = {model}({', '.join(args)})")
                lines.append(
                    f"{data_name} = merge_columns({data_name}, [{kd}, {dhi}, {dni}], ['{kd}', '{dhi}', '{dni}'])")
                outputs.append({"label": label, "dhi": dhi, "dni": dni})

            key = self._clean_number(target)
            lines.append(f"results[{key!r}] = {data_name}")

            if filter_enabled:
                lines.extend(self._filter_lines(data_name, token, outputs, observed_dhi, observed_dni))

            if evaluation_enabled and (observed_dhi or observed_dni):
                lines.extend(
                    self._evaluation_lines(eval_name, key, target, outputs, metrics, observed_dhi, observed_dni))

            if plot:
                plot_name = eval_name if filter_enabled else data_name

                dhi_cols = (["dhi"] if observed_dhi else []) + [item["dhi"] for item in outputs]
                dhi_labels = (["Observed DHI"] if observed_dhi else []) + [f"{item['label']} DHI" for item in outputs]
                dni_cols = (["dni"] if observed_dni else []) + [item["dni"] for item in outputs]
                dni_labels = (["Observed DNI"] if observed_dni else []) + [f"{item['label']} DNI" for item in outputs]

                lines.append(
                    f"plot_columns({plot_name}, y_cols={dhi_cols!r}, labels={dhi_labels!r}, x_col='UTC', title='DHI Separation Comparison ({self._clean_number(target)} min)', ylabel='Irradiance [W/m²]', marker=False)")
                lines.append(
                    f"plot_columns({plot_name}, y_cols={dni_cols!r}, labels={dni_labels!r}, x_col='UTC', title='DNI Separation Comparison ({self._clean_number(target)} min)', ylabel='Irradiance [W/m²]', marker=False)")

        return lines

    def _filter_lines(self, data_name, token, outputs, observed_dhi, observed_dni):
        eval_name = f"eval_{token}"
        pred_cols = []

        if observed_dhi:
            pred_cols.extend(item["dhi"] for item in outputs)

        if observed_dni:
            pred_cols.extend(item["dni"] for item in outputs)

        if observed_dhi and observed_dni:
            return [
                f"{eval_name} = filter_sep_data({data_name}, latitude=lat, longitude=lon, time_col='UTC', zen_col='zen', ghi_col='ghi', dni_col='dni', dhi_col='dhi', pred_cols={pred_cols!r})"
            ]

        obs_col = "dhi" if observed_dhi else "dni"
        required = ["ghi", obs_col, *pred_cols]

        return [
            f"{eval_name} = cal_zen({data_name}, latitude=lat, longitude=lon, time_col='UTC', zen_col='zen')",
            f"{eval_name} = {eval_name}.dropna(subset={required!r}).copy()",
            f"{eval_name} = {eval_name}[np.isfinite({eval_name}['zen']) & ({eval_name}['zen'] < 85) & ({eval_name}['ghi'] > 50) & ({eval_name}[{obs_col!r}] > 0)].copy()",
        ]

    def _evaluation_lines(self, eval_name, key, target, outputs, metrics, observed_dhi, observed_dni):
        lines = [f"evaluation[{key!r}] = {{}}"]

        for item in outputs:
            for component, observed in (("DHI", observed_dhi), ("DNI", observed_dni)):
                if not observed:
                    continue

                obs_col = component.lower()
                pred_col = item[obs_col]
                name = f"{item['label']} {component}"

                if metrics:
                    values = ", ".join(
                        f"{METRIC_LABELS[metric]!r}: {METRIC_FUNCTIONS[metric]}({eval_name}, obs_col={obs_col!r}, pred_col={pred_col!r})"
                        for metric in metrics
                    )
                    lines.append(f"evaluation[{key!r}][{name!r}] = {{{values}}}")
                else:
                    lines.append(
                        f"evaluation[{key!r}][{name!r}] = cal_metrics({eval_name}, obs_col={obs_col!r}, pred_col={pred_col!r})")

        lines.append(f"print('\\nSeparation evaluation ({self._clean_number(target)} min)')")
        lines.append(f"print(pd.DataFrame(evaluation[{key!r}]).T.round(4).to_string())")

        return lines

    def _alignment_lines(self, models, used_sources, reference):
        auxiliary = sorted(source for source in used_sources if source != reference)

        if not auxiliary:
            return []

        lines = ["target_index = pd.DatetimeIndex(data['UTC'])"]

        for source in auxiliary:
            columns = []

            for model in models:
                for item in model["plan"]["inputs"].values():
                    if item.get("kind") == "column" and item.get("source") == source and item.get("column") not in columns:
                        columns.append(item["column"])

            if not columns:
                continue

            selected = ["UTC", *columns]
            rename_map = {column: f"{source}_{column}" for column in columns}

            lines.append(f"{source}_aligned = _interpolate_time({source}_data[{selected!r}].copy(), time_col='UTC', target_index=target_index)")
            lines.append(f"{source}_aligned = {source}_aligned.rename(columns={rename_map!r})")
            lines.append(f"data = data.merge({source}_aligned, on='UTC', how='left')")

        return lines

    def _input_expression(self, item, reference, data_name):
        kind = item.get("kind")
        variable = item.get("variable")

        if kind == "metadata":
            if variable == "latitude":
                return "lat"

            if variable == "longitude":
                return "lon"

            return repr(item["value"])

        if kind == "default":
            return repr(item["value"])

        if kind == "result":
            return item["name"]

        if kind != "column":
            raise ValueError(f"Unsupported separation input kind: {kind!r}")

        if variable == "datetime":
            return f"{data_name}['UTC']"

        source = item["source"]
        column = item["column"]

        if source == reference and variable in {"ghi", "dni", "dhi"}:
            expression = f"{data_name}[{variable!r}]"
        elif source == reference:
            expression = f"{data_name}[{column!r}]"
        else:
            expression = f"{data_name}[{f'{source}_{column}'!r}]"

        return self._convert_expression(expression, item.get("unit"), item.get("target_unit"))

    def _missing_value_lines(self, source, item):
        missing = SOURCE_MISSING_VALUES.get(source, [])
        columns = list(item.get("raw_value_columns", []))

        if not missing or not columns:
            return []

        name = f"{source}_value_cols"

        return [
            f"{name} = {columns!r}",
            f"{source}_data[{name}] = {source}_data[{name}].apply(pd.to_numeric, errors='coerce')",
            f"{source}_data[{name}] = {source}_data[{name}].replace({missing!r}, np.nan)",
        ]

    @staticmethod
    def _time_lines(source, item, reference):
        data_name = f"{source}_data"
        time_col = item["time_col"]
        lines = []

        if time_col != "UTC":
            lines.append(f"{data_name} = {data_name}.rename(columns={{{time_col!r}: 'UTC'}})")

        lines.append(f"{data_name}['UTC'] = pd.to_datetime({data_name}['UTC'], errors='coerce', utc=True).dt.tz_convert(None)")

        if source != reference or item.get("time_basis") != "local":
            return lines

        local_col = item.get("local_time_col")
        offsets = item.get("utc_offset_values_minutes", [])

        if local_col:
            lines.append(f"{data_name}['local_time'] = pd.to_datetime({data_name}[{local_col!r}], errors='coerce')")
        elif len(offsets) == 1:
            lines.append(f"{data_name}['local_time'] = {data_name}['UTC'] + pd.Timedelta(minutes={offsets[0]!r})")
        else:
            raise ValueError(f"Local time is required for {source}, but the generated script cannot reconstruct it safely.")

        return lines

    @staticmethod
    def _ground_column_map(source, item):
        mapping = {}

        for variable in ("ghi", "dni", "dhi"):
            if variable in item["data"].columns:
                continue

            for column in SOURCE_COLUMNS.get(source, {}).get(variable, []):
                if column in item["data"].columns:
                    mapping[column] = variable
                    break

        return mapping

    @staticmethod
    def _observed_column(item, variable):
        for column in SOURCE_COLUMNS.get(item["source"], {}).get(variable, []):
            if column in item["data"].columns:
                return column

        return None

    @staticmethod
    def _convert_expression(expression, unit, target_unit):
        if not unit or not target_unit:
            return expression

        source = SeparationCodeGenerator._normalize_unit(unit)
        target = SeparationCodeGenerator._normalize_unit(target_unit)

        if source == target:
            return expression

        if source == "pa" and target == "hpa":
            return f"({expression} / 100)"

        raise ValueError(f"Unsupported separation unit conversion: {unit} -> {target_unit}")

    @staticmethod
    def _normalize_unit(unit):
        return str(unit).lower().replace(" ", "").replace("mbar", "hpa").replace("mb", "hpa")

    @staticmethod
    def _date_column(item):
        return "local_time" if item.get("time_basis") == "local" else "UTC"

    @staticmethod
    def _resolve_period(sources, reference, start, end):
        if start or end:
            return start or end, end or start

        request = sources[reference].get("request", {})
        download_start = request.get("start")
        download_end = request.get("end")

        return (download_start or download_end, download_end or download_start) if download_start or download_end else (None, None)

    @staticmethod
    def _used_sources(models, reference):
        used = {reference}

        for model in models:
            for item in model["plan"]["inputs"].values():
                if item.get("kind") == "column" and item.get("source"):
                    used.add(item["source"])

        return used

    @staticmethod
    def _frequency_literal(minutes):
        value = float(minutes)
        return repr(f"{int(value)}min") if value.is_integer() else f"pd.Timedelta(minutes={value!r})"

    @staticmethod
    def _resolution_token(minutes):
        value = float(minutes)
        return f"{int(value)}min" if value.is_integer() else str(value).replace(".", "p") + "min"

    @staticmethod
    def _clean_number(value):
        value = float(value)
        return int(value) if value.is_integer() else value

    @staticmethod
    def _path_literal(path):
        return 'r"' + str(path).replace('"', '\\"') + '"'

    @staticmethod
    def _suffix(model):
        return re.sub(r"[^a-zA-Z0-9]+", "_", model).strip("_").lower()