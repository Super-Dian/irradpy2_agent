"""Generate standalone irradpy2 code for clear-sky models."""

from __future__ import annotations

import re
from typing import Any

from catalogs.clear_sky_catalog import MODEL_LABELS, SINGLE_GHI_MODELS, SPECIAL_OUTPUT_ORDER
from catalogs.data_catalog import SOURCE_COLUMNS, SOURCE_MISSING_VALUES
from tools.time_tool import local_utc_period


class ClearSkyCodeGenerator:
    """Convert DataAgent plans into normal irradpy2 scientific code."""

    def _missing_value_lines(self, source: str, item: dict[str, Any]) -> list[str]:
        missing_values = SOURCE_MISSING_VALUES.get(source, [])

        if not missing_values:
            return []

        value_columns = list(item.get("raw_value_columns", []))

        if not value_columns:
            return []

        data_name = f"{source}_data"
        columns_name = f"{source}_value_cols"

        return [
            f"{columns_name} = {value_columns!r}",
            f"{data_name}[{columns_name}] = {data_name}[{columns_name}].apply(pd.to_numeric, errors='coerce')",
            f"{data_name}[{columns_name}] = {data_name}[{columns_name}].replace({missing_values!r}, np.nan)",
        ]

    def generate(self, prepared: dict[str, Any], sources: dict[str, dict[str, Any]], plot: bool = True, start: str | None = None, end: str | None = None) -> str:
        models = prepared.get("models", [])
        reference = prepared.get("reference_source")
        if not models:
            raise ValueError("No runnable clear-sky model is available for code generation.")
        if reference not in sources:
            raise ValueError("No valid reference data source is available for clear-sky modeling.")

        operations = self._collect_operations(models)
        use_prepare = any(item.get("action") == "prepare_clearsky" for item in operations)
        used_sources = self._used_sources(models, reference, use_prepare)
        begin, end = self._resolve_period(sources, reference, start, end)
        utc_begin, utc_end = (None, None)
        if use_prepare and begin and end:
            utc_begin, utc_end = local_utc_period(sources[reference]["data"], begin, end)

        date_col = self._date_column(sources[reference])
        lines = [self._build_imports(models, plot, use_prepare, used_sources), "", ""]
        lines.extend(self._build_input_section(sources, used_sources, reference, begin, end, utc_begin, utc_end))
        lines.extend(["", ""])
        lines.extend(self._build_data_section(models, sources, operations, used_sources, reference, use_prepare, begin, end, utc_begin, utc_end, date_col))
        lines.extend(["", ""])
        lines.extend(self._build_variable_section(models, sources, reference, use_prepare))
        lines.extend(["", ""])
        outputs = self._build_model_section(models, lines)
        lines.extend(["", ""])
        lines.extend(self._build_output_section(outputs, plot, date_col))

        skipped = prepared.get("skipped", [])
        if skipped:
            lines.extend(["", "", f"# Skipped models: {', '.join(item['model'] for item in skipped)}"])

        code = "\n".join(lines).rstrip() + "\n"
        compile(code, "<generated_clear_sky>", "exec")
        return code

    def _build_imports(self, models, plot, use_prepare, used_sources):
        variables = {item.get("variable") for model in models for item in model["plan"]["inputs"].values()}
        tools = {"read_csv", "merge_columns"}
        if use_prepare:
            tools.add("prepare_clearsky")
        else:
            tools.add("_cal_sza")
        if {"Dayth", "Year"} & variables:
            tools.add("cal_doy_year")
        if len(used_sources) > 1 and not use_prepare:
            tools.add("_interpolate_time")
        if plot:
            if any(item["model"] not in SINGLE_GHI_MODELS for item in models):
                tools.add("plot_clearsky")
            if any(item["model"] in SINGLE_GHI_MODELS for item in models):
                tools.add("plot_columns")

        imports = ["import numpy as np", "import pandas as pd"]
        if any(item["model"] == "mrmv6" for item in models):
            imports.extend(["import os", "from pathlib import Path", "import irradpy2.clear_sky as clear_sky_package"])
        model_names = ", ".join(item["model"] for item in models)
        imports.extend(["", f"from irradpy2.tool import {', '.join(sorted(tools))}", f"from irradpy2.clear_sky import {model_names}"])
        return "\n".join(imports)

    def _build_input_section(self, sources, used_sources, reference, begin, end, utc_begin, utc_end):
        lines = ["# 1. Input data"]
        for source in sorted(used_sources):
            lines.append(f"{source}_path = {self._path_literal(sources[source]['path'])}")
        ref = sources[reference]
        if ref.get("latitude") is not None and ref.get("longitude") is not None:
            lines.append(f"lat, lon = {float(ref['latitude'])!r}, {float(ref['longitude'])!r}")
        if begin and end:
            lines.append(f"begin, end = {begin!r}, {end!r}")
        if utc_begin and utc_end:
            lines.append(f"utc_begin, utc_end = {utc_begin!r}, {utc_end!r}")
        return lines

    @staticmethod
    def _date_column(item):
        return "local_time" if item.get("time_basis") == "local" else "UTC"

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
        offset_col = item.get("utc_offset_col")
        offsets = item.get("utc_offset_values_minutes", [])
        if local_col:
            lines.append(f"{data_name}['local_time'] = pd.to_datetime({data_name}[{local_col!r}], errors='coerce')")
        elif offset_col and len(offsets) == 1:
            lines.append(f"{data_name}['local_time'] = {data_name}['UTC'] + pd.Timedelta(minutes={offsets[0]!r})")
        else:
            raise ValueError(f"Local time is required for {source}, but the generated script cannot reconstruct it safely.")
        return lines

    def _build_data_section(self, models, sources, operations, used_sources, reference, use_prepare, begin, end, utc_begin, utc_end, date_col):
        lines = ["# 2. Read and prepare data"]
        for source in sorted(used_sources):
            lines.append(f"{source}_data = read_csv({source}_path)")
            lines.extend(self._missing_value_lines(source, sources[source]))

        lines.extend(self._cleaning_lines(operations, sources))
        for source in sorted(used_sources):
            lines.extend(self._time_lines(source, sources[source], reference))

        if use_prepare:
            rename_map = self._ground_column_map(reference, sources[reference])
            if rename_map:
                lines.append(f"{reference}_data = {reference}_data.rename(columns={rename_map!r})")

            if date_col == "local_time":
                lines.append(f"local_time_map = {reference}_data[['UTC', 'local_time']].dropna(subset=['UTC']).drop_duplicates('UTC')")

            if not utc_begin or not utc_end:
                lines.append(f"utc_begin = pd.to_datetime({reference}_data['UTC'], errors='coerce').min().strftime('%Y-%m-%d')")
                lines.append(f"utc_end = pd.to_datetime({reference}_data['UTC'], errors='coerce').max().strftime('%Y-%m-%d')")

            freq = self._frequency_string(sources[reference].get("frequency_minutes"))
            lines.append(f"data = prepare_clearsky({reference}_data, merra2_data, lat, lon, utc_begin, utc_end, freq={freq!r})")
            if date_col == "local_time":
                lines.append("data = data.merge(local_time_map, on='UTC', how='left')")
        else:
            lines.append(f"data = {reference}_data.copy()")
            lines.extend(self._alignment_lines(models, sources, used_sources, reference))
            lines.append("data = _cal_sza(data, latitude=lat, longitude=lon, time_col='UTC', sza_col='sza')")

        if begin and end:
            lines.append("period_start = pd.Timestamp(begin)")
            lines.append("period_end = pd.Timestamp(end) + pd.Timedelta(days=1)")
            lines.append(f"data = data[(data[{date_col!r}] >= period_start) & (data[{date_col!r}] < period_end)].copy()")

        lines.append("data = data[np.isfinite(data['sza']) & np.isfinite(data['ghi']) & (data['sza'] < np.deg2rad(85)) & (data['ghi'] > 20)].copy()")
        variables = {item.get("variable") for model in models for item in model["plan"]["inputs"].values()}
        if {"Dayth", "Year"} & variables:
            lines.append("data = cal_doy_year(data, time_col='UTC', doy_col='doy', year_col='year')")
        return lines

    def _build_variable_section(self, models, sources, reference, use_prepare):
        lines = ["# 3. Extract model inputs"]
        written = set()
        for model in models:
            for parameter, item in model["plan"]["inputs"].items():
                if parameter in written:
                    continue
                lines.append(f"{parameter} = {self._input_expression(item, sources, reference, use_prepare)}")
                written.add(parameter)
        return lines

    def _build_model_section(self, models, lines):
        lines.append("# 4. Run clear-sky models")
        outputs = []
        for item in models:
            model = item["model"]
            plan = item["plan"]
            suffix = self._suffix(model)
            mask = f"mask_{suffix}"
            label = item.get("label") or MODEL_LABELS[model]
            lines.append(f"{mask} = {self._mask_expression(plan)}")

            arguments = []
            for parameter, input_plan in plan["inputs"].items():
                arguments.append(parameter if input_plan.get("kind") in {"default", "metadata"} else f"{parameter}[{mask}]")
            call = f"{model}({', '.join(arguments)})"

            if model in SINGLE_GHI_MODELS:
                ghi = f"ghi_{suffix}"
                lines.append(f"{ghi} = {call}")
                outputs.append({"model": model, "label": label, "mask": mask, "ghi": ghi, "dni": None, "dhi": None})
                continue

            variables = {component: f"{component}_{suffix}" for component in ("ghi", "dni", "dhi")}
            order = SPECIAL_OUTPUT_ORDER.get(model, ("ghi", "dni", "dhi"))
            assignment = ", ".join(variables[component] for component in order)
            if model == "mrmv6":
                lines.extend(["_clear_sky_cwd = os.getcwd()", "os.chdir(Path(clear_sky_package.__file__).resolve().parent)", "try:", f"    {assignment} = {call}", "finally:", "    os.chdir(_clear_sky_cwd)"])
            else:
                lines.append(f"{assignment} = {call}")
            outputs.append({"model": model, "label": label, "mask": mask, **variables})
        return outputs

    def _build_output_section(self, outputs, plot, x_col):
        lines = ["# 5. Merge model outputs"]
        for output in outputs:
            suffix = self._suffix(output["model"])
            values, columns = [], []
            for component in ("ghi", "dni", "dhi"):
                if output.get(component):
                    values.append(output[component])
                    columns.append(f"{component}_clear_{suffix}")
            lines.append(f"data = merge_columns(data, values=[{', '.join(values)}], columns={columns!r}, mask={output['mask']})")

        if not plot:
            return lines
        triple = [item for item in outputs if item.get("dni") and item.get("dhi")]
        single = [item for item in outputs if not item.get("dni") or not item.get("dhi")]
        if triple:
            model_cols = {item["label"]: tuple(f"{component}_clear_{self._suffix(item['model'])}" for component in ("ghi", "dni", "dhi")) for item in triple}
            lines.extend(["", "# 6. Plot clear-sky results", f"plot_clearsky(data, model_cols={model_cols!r}, x_col={x_col!r})"])
        if single:
            cols = [f"ghi_clear_{self._suffix(item['model'])}" for item in single]
            labels = [item["label"] for item in single]
            lines.append(f"plot_columns(data, y_cols={cols!r}, labels={labels!r}, x_col={x_col!r}, title='Clear-Sky GHI Comparison', ylabel='Irradiance [W/m²]')")
        return lines

    @staticmethod
    def _mask_expression(plan):
        inputs = plan["inputs"]
        sza_parameter = next((name for name, item in inputs.items() if item.get("variable") == "sza"), None)
        terms = []
        if sza_parameter:
            terms.extend([f"np.isfinite(np.asarray({sza_parameter}, dtype=float))", f"(np.asarray({sza_parameter}, dtype=float) < np.pi / 2)"])
        for parameter, item in inputs.items():
            if item.get("variable") in {"datetime", "sza"}:
                continue
            terms.append(f"np.isfinite(np.asarray({parameter}, dtype=float))")
        return " & ".join(terms) if terms else "np.ones(len(data), dtype=bool)"

    def _alignment_lines(self, models, sources, used_sources, reference):
        auxiliary = sorted(source for source in used_sources if source != reference)
        if not auxiliary:
            return []
        lines = ["target_index = pd.DatetimeIndex(pd.to_datetime(data['UTC'], errors='coerce', utc=True).dt.tz_convert(None))"]
        for source in auxiliary:
            columns = []
            for model in models:
                for item in model["plan"]["inputs"].values():
                    if item.get("kind") == "column" and item.get("source") == source and item.get("column") not in columns:
                        columns.append(item["column"])
            if not columns:
                continue
            selected = ["UTC"] + columns
            lines.append(f"{source}_aligned = _interpolate_time({source}_data[{selected!r}].copy(), time_col='UTC', target_index=target_index)")
            rename_map = {column: f"{source}_{column}" for column in columns}
            lines.append(f"{source}_aligned = {source}_aligned.rename(columns={rename_map!r})")
            lines.append(f"data = data.merge({source}_aligned, on='UTC', how='left')")
        return lines

    def _input_expression(self, item, sources, reference, use_prepare):
        kind = item.get("kind")
        variable = item.get("variable")
        if kind in {"default", "metadata"}:
            return repr(item["value"])
        if kind == "derived":
            if item.get("prepared_column"):
                return f"data[{item['prepared_column']!r}]"
            return {"sza": "data['sza']", "Dayth": "data['doy']", "Year": "data['year']"}.get(variable, f"data[{item['output']!r}]")
        if kind == "result":
            return item["name"]
        if kind != "column":
            raise ValueError(f"Unsupported clear-sky input kind: {kind!r}")
        if variable == "datetime":
            return "data['UTC']"
        if item.get("prepared_column"):
            return f"data[{item['prepared_column']!r}]"

        source = item["source"]
        column = item["column"]
        if source == reference and variable in {"ghi", "dni", "dhi"}:
            column = variable
        expression = f"data[{column!r}]" if source == reference or use_prepare else f"data[{f'{source}_{column}'!r}]"
        return self._convert_expression(expression, item.get("unit"), item.get("target_unit"))

    def _cleaning_lines(self, operations, sources):
        lines, seen = [], set()
        for operation in operations:
            if operation.get("action") != "filter_range":
                continue
            source = operation.get("source")
            column = operation.get("column")
            if source not in sources or not column:
                continue
            key = (source, column, operation.get("min"), operation.get("max"))
            if key in seen:
                continue
            seen.add(key)
            data_name = f"{source}_data"
            conditions = []
            if operation.get("min") is not None:
                conditions.append(f"({data_name}[{column!r}] < {operation['min']!r})")
            if operation.get("max") is not None:
                conditions.append(f"({data_name}[{column!r}] > {operation['max']!r})")
            if conditions:
                lines.append(f"{data_name}.loc[{' | '.join(conditions)}, {column!r}] = np.nan")
        return lines

    @staticmethod
    def _ground_column_map(source, item):
        data = item["data"]
        mapping = {}
        for variable in ("ghi", "dni", "dhi"):
            for column in SOURCE_COLUMNS.get(source, {}).get(variable, []):
                if column in data.columns:
                    if column != variable:
                        mapping[column] = variable
                    break
        return mapping

    @staticmethod
    def _convert_expression(expression, unit, target_unit):
        if not unit or not target_unit:
            return expression
        source = ClearSkyCodeGenerator._normalize_unit(unit)
        target = ClearSkyCodeGenerator._normalize_unit(target_unit)
        if source == target:
            return expression
        if source == "pa" and target == "hpa":
            return f"({expression} / 100)"
        if source in {"kg/m2", "kgm-2"} and target == "cm":
            return f"({expression} / 10)"
        if source == "du" and target in {"atm-cm", "atmcm"}:
            return f"({expression} / 1000)"
        raise ValueError(f"Unsupported clear-sky unit conversion: {unit} -> {target_unit}")

    @staticmethod
    def _normalize_unit(unit):
        return str(unit).lower().replace(" ", "").replace("m-2", "/m2").replace("mbar", "hpa").replace("mb", "hpa")

    @staticmethod
    def _resolve_period(sources, reference, start, end):
        if start or end:
            return start or end, end or start
        request = sources[reference].get("request", {})
        download_start = request.get("start")
        download_end = request.get("end")
        if download_start or download_end:
            return download_start or download_end, download_end or download_start
        return None, None

    @staticmethod
    def _used_sources(models, reference, use_prepare):
        used = {reference}
        for model in models:
            for item in model["plan"]["inputs"].values():
                if item.get("kind") == "column" and item.get("source"):
                    used.add(item["source"])
        if use_prepare:
            used.add("merra2")
        return used

    @staticmethod
    def _collect_operations(models):
        operations, seen = [], set()
        for model in models:
            for operation in model["plan"].get("operations", []):
                key = repr(operation)
                if key not in seen:
                    seen.add(key)
                    operations.append(operation)
        return operations

    @staticmethod
    def _frequency_string(minutes):
        if minutes is None:
            return "1min"
        value = float(minutes)
        return f"{int(value)}min" if value.is_integer() else f"{value:g}min"

    @staticmethod
    def _path_literal(path):
        return 'r"' + str(path).replace('"', '\\"') + '"'

    @staticmethod
    def _suffix(model):
        return re.sub(r"[^a-zA-Z0-9]+", "_", model).strip("_").lower()