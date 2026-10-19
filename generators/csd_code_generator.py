"""Generate standalone irradpy2 code for clear-sky detection workflows."""

from __future__ import annotations

import re
from typing import Any, Iterable

from catalogs.csd_catalog import CLEAR_SKY_VARIABLES, MULTI_OUTPUT_MODELS
from catalogs.data_catalog import SOURCE_COLUMNS, SOURCE_MISSING_VALUES, SOURCE_VALID_RANGES
from catalogs.clear_sky_catalog import MODEL_LABELS as CLEAR_SKY_MODEL_LABELS
from catalogs.clear_sky_catalog import SINGLE_GHI_MODELS, SPECIAL_OUTPUT_ORDER
from tools.time_tool import local_utc_period

class CSDCodeGenerator:
    """Convert DataAgent plans into ordinary irradpy2 scientific code."""

    def generate(self, prepared: dict[str, Any], sources: dict[str, dict[str, Any]], clear_sky_plot: bool = True,
                 csd_plot: bool = True, start: str | None = None, end: str | None = None) -> str:
        """Generate one complete CSD script, including clear-sky prerequisites when requested."""
        csd_models = prepared.get("models", [])
        clear_prepared = prepared.get("clear_sky") or {}
        clear_models = clear_prepared.get("models", [])
        reference = prepared.get("reference_source")

        if not csd_models:
            raise ValueError("No runnable CSD model is available for code generation.")
        if reference not in sources:
            raise ValueError("No valid reference data source is available for CSD modeling.")

        all_plans = [item["plan"] for item in clear_models] + [item["plan"] for item in csd_models]
        use_prepare = any(operation.get("action") == "prepare_clearsky" for item in clear_models for operation in item["plan"].get("operations", []))
        used_sources = self._used_sources(all_plans, reference, use_prepare)
        begin, end = self._resolve_period(sources, reference, start, end)
        utc_begin, utc_end = (None, None)
        if use_prepare and begin and end:
            utc_begin, utc_end = local_utc_period(sources[reference]["data"], begin, end)
        date_col = self._date_column(sources[reference])
        variables = self._variables(all_plans)
        need_exth = "exth" in variables
        need_zen = "zen" in variables or need_exth
        need_sza = any(item.get("variable") == "sza" for model in clear_models for item in model["plan"]["inputs"].values())

        lines = [self._build_imports(csd_models, clear_models, used_sources, use_prepare, need_exth, need_zen, need_sza,
                                     clear_sky_plot), "", ""]
        lines.extend(self._build_input_section(sources, used_sources, reference, begin, end, utc_begin, utc_end))
        lines.extend(["", ""])
        lines.extend(self._build_data_section(all_plans, sources, used_sources, reference, use_prepare, begin, end, utc_begin, utc_end, date_col, need_zen, need_sza))

        if clear_models:
            lines.extend(["", ""])
            self._build_clear_sky_section(clear_models, sources, reference, use_prepare, lines)

            if clear_sky_plot:
                lines.extend(["", ""])
                lines.extend(self._build_clear_sky_plot_section(clear_models, date_col))

        lines.extend(["", ""])
        lines.extend(self._build_derived_csd_section(csd_models, sources, reference, use_prepare))
        lines.extend(["", ""])
        outputs = self._build_csd_section(csd_models, sources, reference, use_prepare, csd_plot, date_col, lines)
        lines.extend(["", ""])
        lines.extend(self._build_output_section(outputs))

        code = "\n".join(lines).rstrip() + "\n"
        compile(code, "<generated_csd>", "exec")
        return code

    def _build_imports(self, csd_models: list[dict[str, Any]], clear_models: list[dict[str, Any]],
                       used_sources: set[str], use_prepare: bool, need_exth: bool, need_zen: bool, need_sza: bool,
                       clear_sky_plot: bool) -> str:
        tools = {"merge_columns", "read_csv"}

        if use_prepare:
            tools.add("prepare_clearsky")
        if need_sza and not use_prepare:
            tools.add("_cal_sza")
        if need_zen:
            tools.add("cal_zen")
        if need_exth:
            tools.add("cal_exth")
        if clear_sky_plot and clear_models:
            if any(item["model"] not in SINGLE_GHI_MODELS for item in clear_models):
                tools.add("plot_clearsky")

            if any(item["model"] in SINGLE_GHI_MODELS for item in clear_models):
                tools.add("plot_columns")
        if len(used_sources) > 1 and not (use_prepare and used_sources <= {self._reference_from_models(csd_models, clear_models), "merra2"}):
            tools.add("_interpolate_time")

        imports = ["import numpy as np", "import pandas as pd"]
        clear_names = [item["model"] for item in clear_models]

        if "mrmv6" in clear_names:
            imports.extend(["import os", "from pathlib import Path", "import irradpy2.clear_sky as clear_sky_package"])

        imports.extend(["", f"from irradpy2.tool import {', '.join(sorted(tools))}"])

        if clear_names:
            imports.append(f"from irradpy2.clear_sky import {', '.join(clear_names)}")

        imports.append(f"from irradpy2.csd import {', '.join(item['model'] for item in csd_models)}")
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

    def _build_data_section(self, plans, sources, used_sources, reference, use_prepare, begin, end, utc_begin, utc_end, date_col, need_zen, need_sza):
        lines = ["# 2. Read and prepare data"]
        direct_items = self._direct_items(plans)
        for source in sorted(used_sources):
            lines.append(f"{source}_data = read_csv({source}_path)")
            lines.extend(self._missing_value_lines(source, sources[source]))
            lines.extend(self._range_lines(source, direct_items))
            lines.extend(self._negative_lines(source, direct_items))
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
            lines.extend(self._alignment_lines(plans, sources, used_sources - {reference, "merra2"}, reference))
        else:
            lines.append(f"data = {reference}_data.copy()")
            lines.extend(self._alignment_lines(plans, sources, used_sources - {reference}, reference))
            if need_sza:
                lines.append("data = _cal_sza(data, latitude=lat, longitude=lon, time_col='UTC', sza_col='sza')")

        if begin and end:
            lines.append("period_start = pd.Timestamp(begin)")
            lines.append("period_end = pd.Timestamp(end) + pd.Timedelta(days=1)")
            lines.append(f"data = data[(data[{date_col!r}] >= period_start) & (data[{date_col!r}] < period_end)].copy()")
        if need_zen:
            lines.append("data = cal_zen(data, latitude=lat, longitude=lon, time_col='UTC', zen_col='zen')")
        if need_sza or use_prepare:
            lines.append("data = data[np.isfinite(data['sza']) & np.isfinite(data['ghi']) & (data['sza'] < np.deg2rad(85)) & (data['ghi'] > 20)].copy()")
        elif need_zen:
            lines.append("data = data[np.isfinite(data['zen']) & np.isfinite(data['ghi']) & (data['zen'] < 85) & (data['ghi'] > 20)].copy()")
        return lines

    def _build_clear_sky_section(self, models: list[dict[str, Any]], sources: dict[str, dict[str, Any]], reference: str, use_prepare: bool, lines: list[str]) -> None:
        lines.append("# 3. Run clear-sky prerequisite models")
        written = set()

        for model in models:
            for parameter, item in model["plan"]["inputs"].items():
                if parameter in written:
                    continue

                lines.append(f"{parameter} = {self._input_expression(item, sources, reference, use_prepare)}")
                written.add(parameter)

        for item in models:
            model = item["model"]
            plan = item["plan"]
            suffix = self._suffix(model)
            mask = f"mask_{suffix}"

            lines.append(f"{mask} = {self._mask_expression(plan, sources, reference, use_prepare)}")

            arguments = [parameter if input_plan.get("kind") in {"default", "metadata"} else f"{parameter}[{mask}]" for parameter, input_plan in plan["inputs"].items()]
            call = f"{model}({', '.join(arguments)})"

            if model in SINGLE_GHI_MODELS:
                ghi = f"ghi_{suffix}"
                lines.append(f"{ghi} = {call}")
                lines.append(f"data = merge_columns(data, values=[{ghi}], columns={[f'ghi_clear_{suffix}']!r}, mask={mask})")
                continue

            variables = {component: f"{component}_{suffix}" for component in ("ghi", "dni", "dhi")}
            order = SPECIAL_OUTPUT_ORDER.get(model, ("ghi", "dni", "dhi"))
            assignment = ", ".join(variables[component] for component in order)

            if model == "mrmv6":
                lines.append("_clear_sky_cwd = os.getcwd()")
                lines.append("os.chdir(Path(clear_sky_package.__file__).resolve().parent)")
                lines.append("try:")
                lines.append(f"    {assignment} = {call}")
                lines.append("finally:")
                lines.append("    os.chdir(_clear_sky_cwd)")
            else:
                lines.append(f"{assignment} = {call}")

            columns = [f"{component}_clear_{suffix}" for component in ("ghi", "dni", "dhi")]
            lines.append(f"data = merge_columns(data, values=[{variables['ghi']}, {variables['dni']}, {variables['dhi']}], columns={columns!r}, mask={mask})")

    def _build_clear_sky_plot_section(self, models, x_col):
        """Build plotting code for clear-sky prerequisite models."""
        lines = ["# Plot clear-sky prerequisite results"]

        triple = [item for item in models if item["model"] not in SINGLE_GHI_MODELS]
        single = [item for item in models if item["model"] in SINGLE_GHI_MODELS]

        if triple:
            model_cols = {
                item.get("label", CLEAR_SKY_MODEL_LABELS.get(item["model"], item["model"])): (
                    f"ghi_clear_{self._suffix(item['model'])}",
                    f"dni_clear_{self._suffix(item['model'])}",
                    f"dhi_clear_{self._suffix(item['model'])}",
                )
                for item in triple
            }

            lines.append(f"plot_clearsky(data, model_cols={model_cols!r}, x_col={x_col!r})")

        if single:
            cols = [f"ghi_clear_{self._suffix(item['model'])}" for item in single]
            labels = [
                item.get("label", CLEAR_SKY_MODEL_LABELS.get(item["model"], item["model"]))
                for item in single
            ]

            lines.append(
                f"plot_columns(data, y_cols={cols!r}, labels={labels!r}, x_col={x_col!r}, "
                "title='Clear-Sky GHI Comparison', ylabel='Irradiance [W/m²]')"
            )

        return lines

    def _build_derived_csd_section(self, models: list[dict[str, Any]], sources: dict[str, dict[str, Any]], reference: str, use_prepare: bool) -> list[str]:
        lines = ["# 4. Build derived CSD inputs"]
        variables = self._variables([item["plan"] for item in models])

        if "aod500" in variables:
            plan = self._first_variable_plan(models, "aod500")
            dependencies = plan.get("requires", {})
            aod550 = self._input_expression(dependencies["aod550"], sources, reference, use_prepare)
            alpha = self._input_expression(dependencies["angstrom_exponent"], sources, reference, use_prepare)
            lines.append(f"data['aod500'] = np.asarray({aod550}, dtype=float) * ((0.50 / 0.55) ** (-np.asarray({alpha}, dtype=float)))")

        if "exth" in variables:
            lines.append("data = cal_exth(data, time_col='UTC', zen_col='zen', exth_col='exth')")

        if len(lines) == 1:
            lines.append("# No additional derived CSD inputs are required.")

        return lines

    def _build_csd_section(self, models, sources, reference, use_prepare, plot, date_col, lines):
        lines.append("# 5. Run clear-sky detection models")
        outputs = []

        for item in models:
            model = item["model"]
            plan = item["plan"]
            producers = item.get("producers") or [None]

            for producer in producers:
                variant = self._suffix(model) if producer is None else f"{self._suffix(model)}_{self._suffix(producer)}"
                mask = f"mask_{variant}"
                expressions = {parameter: self._csd_input_expression(input_plan, producer, sources, reference, use_prepare, date_col) for parameter, input_plan in plan["inputs"].items()}

                terms = []

                for parameter, input_plan in plan["inputs"].items():
                    if input_plan.get("variable") == "datetime":
                        continue

                    terms.append(f"np.isfinite(np.asarray({expressions[parameter]}, dtype=float))")

                lines.append(f"{mask} = {' & '.join(terms) if terms else 'np.ones(len(data), dtype=bool)'}")

                arguments = []

                for parameter, input_plan in plan["inputs"].items():
                    expression = expressions[parameter]

                    if input_plan.get("kind") in {"default", "metadata"}:
                        arguments.append(expression)
                    else:
                        arguments.append(f"{expression}[{mask}]")

                if plot:
                    arguments.append("plot_figure=1")

                output = f"csd_{variant}"

                if model in MULTI_OUTPUT_MODELS:
                    output_names = []

                    for index, name in enumerate(MULTI_OUTPUT_MODELS[model]):
                        output_names.append(output if index == 0 else f"{name}_{variant}")

                    lines.append(f"{', '.join(output_names)} = {model}({', '.join(arguments)})")
                else:
                    lines.append(f"{output} = {model}({', '.join(arguments)})")

                outputs.append({"model": model, "producer": producer or "data", "mask": mask, "output": output, "column": output})

        return outputs

    @staticmethod
    def _build_output_section(outputs: list[dict[str, str]]) -> list[str]:
        lines = ["# 6. Merge CSD outputs"]

        for item in outputs:
            lines.append(f"data = merge_columns(data, values=[{item['output']}], columns={[item['column']]!r}, mask={item['mask']})")

        return lines

    def _csd_input_expression(self, item, producer, sources, reference, use_prepare, date_col):
        variable = item.get("variable")

        if variable == "datetime":
            return f"data[{date_col!r}]"
        if variable == "Dayth":
            return f"pd.to_datetime(data[{date_col!r}], errors='coerce').dt.dayofyear"
        if variable == "Year":
            return f"pd.to_datetime(data[{date_col!r}], errors='coerce').dt.year"
        if producer and variable in CLEAR_SKY_VARIABLES:
            component = {"ghi_clear": "ghi", "dni_clear": "dni", "dhi_clear": "dhi"}[variable]
            return f"data[{f'{component}_clear_{self._suffix(producer)}'!r}]"

        if variable == "aod500":
            return "data['aod500']"
        if variable == "exth":
            return "data['exth']"
        if variable == "zen":
            return "data['zen']"

        return self._input_expression(item, sources, reference, use_prepare)

    def _input_expression(self, item: dict[str, Any], sources: dict[str, dict[str, Any]], reference: str, use_prepare: bool) -> str:
        kind = item.get("kind")
        variable = item.get("variable")

        if kind in {"default", "metadata"}:
            return repr(item["value"])

        if variable == "datetime":
            return "data['UTC']"

        if kind == "derived":
            if item.get("prepared_column"):
                return f"data[{item['prepared_column']!r}]"

            return {
                "sza": "data['sza']",
                "zen": "data['zen']",
                "aod500": "data['aod500']",
                "exth": "data['exth']",
                "Dayth": "pd.to_datetime(data['UTC'], errors='coerce').dt.dayofyear",
                "Year": "pd.to_datetime(data['UTC'], errors='coerce').dt.year",
            }.get(variable, f"data[{item.get('output', variable)!r}]")

        if kind == "result":
            return item["name"]

        if kind != "column":
            raise ValueError(f"Unsupported CSD input kind: {kind!r}")

        if item.get("prepared_column"):
            return f"data[{item['prepared_column']!r}]"

        source = item["source"]
        column = item["column"]

        if source == reference and variable in {"ghi", "dni", "dhi"}:
            column = variable

        expression = f"data[{column!r}]" if source == reference or (
                    use_prepare and source == "merra2") else f"data[{f'{source}_{column}'!r}]"

        return self._convert_expression(expression, item.get("unit"), item.get("target_unit"))

    def _mask_expression(self, plan: dict[str, Any], sources: dict[str, dict[str, Any]], reference: str, use_prepare: bool) -> str:
        terms = []

        for item in plan["inputs"].values():
            if item.get("variable") == "datetime" or item.get("kind") in {"default", "metadata"}:
                continue

            expression = self._input_expression(item, sources, reference, use_prepare)
            terms.append(f"np.isfinite(np.asarray({expression}, dtype=float))")

        return " & ".join(terms) if terms else "np.ones(len(data), dtype=bool)"

    def _alignment_lines(self, plans: list[dict[str, Any]], sources: dict[str, dict[str, Any]], auxiliary: Iterable[str], reference: str) -> list[str]:
        auxiliary = sorted(set(auxiliary))

        if not auxiliary:
            return []

        lines = ["target_index = pd.DatetimeIndex(pd.to_datetime(data['UTC'], errors='coerce', utc=True).dt.tz_convert(None))"]
        direct = self._direct_items(plans)

        for source in auxiliary:
            columns = []

            for item in direct:
                if item.get("source") == source and item.get("column") not in columns:
                    columns.append(item["column"])

            if not columns:
                continue

            selected = ["UTC"] + columns
            lines.append(f"{source}_aligned = _interpolate_time({source}_data[{selected!r}].copy(), time_col='UTC', target_index=target_index)")

            rename_map = {column: f"{source}_{column}" for column in columns}
            lines.append(f"{source}_aligned = {source}_aligned.rename(columns={rename_map!r})")
            lines.append(f"data = data.merge({source}_aligned, on='UTC', how='left')")

        return lines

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

    @staticmethod
    def _range_lines(source: str, items: list[dict[str, Any]]) -> list[str]:
        lines = []
        seen = set()

        for item in items:
            if item.get("source") != source:
                continue

            variable = item.get("variable")
            column = item.get("column")
            valid_range = SOURCE_VALID_RANGES.get(source, {}).get(variable)

            if not valid_range or not column or column in seen:
                continue

            seen.add(column)
            low, high = valid_range
            conditions = []

            if low is not None:
                conditions.append(f"({source}_data[{column!r}] < {low!r})")
            if high is not None:
                conditions.append(f"({source}_data[{column!r}] > {high!r})")

            if conditions:
                lines.append(f"{source}_data.loc[{' | '.join(conditions)}, {column!r}] = np.nan")

        return lines

    @staticmethod
    def _negative_lines(source: str, items: list[dict[str, Any]]) -> list[str]:
        columns = []

        for item in items:
            if item.get("source") == source and item.get("variable") in {"ghi", "dni", "dhi", "ghi_clear", "dni_clear", "dhi_clear"} and item.get("column") not in columns:
                columns.append(item["column"])

        if not columns:
            return []

        return [
            f"{source}_data[{columns!r}] = {source}_data[{columns!r}].apply(pd.to_numeric, errors='coerce')",
            f"{source}_data.loc[:, {columns!r}] = {source}_data[{columns!r}].clip(lower=0)",
        ]

    @classmethod
    def _used_sources(cls, plans: list[dict[str, Any]], reference: str, use_prepare: bool) -> set[str]:
        used = {reference}

        for item in cls._direct_items(plans):
            if item.get("source"):
                used.add(item["source"])

        if use_prepare:
            used.add("merra2")

        return used

    @classmethod
    def _direct_items(cls, plans: list[dict[str, Any]]) -> list[dict[str, Any]]:
        output = []
        seen = set()

        for plan in plans:
            for item in plan.get("inputs", {}).values():
                for node in cls._walk_plan(item):
                    if node.get("kind") != "column":
                        continue

                    key = (node.get("source"), node.get("column"), node.get("variable"))

                    if key not in seen:
                        seen.add(key)
                        output.append(node)

        return output

    @classmethod
    def _variables(cls, plans: list[dict[str, Any]]) -> set[str]:
        variables = set()

        for plan in plans:
            for item in plan.get("inputs", {}).values():
                for node in cls._walk_plan(item):
                    if node.get("variable"):
                        variables.add(node["variable"])

        return variables

    @classmethod
    def _walk_plan(cls, item: dict[str, Any]):
        yield item

        for dependency in item.get("requires", {}).values():
            yield from cls._walk_plan(dependency)

    @staticmethod
    def _first_variable_plan(models: list[dict[str, Any]], variable: str) -> dict[str, Any]:
        for model in models:
            for item in model["plan"]["inputs"].values():
                if item.get("variable") == variable:
                    return item

        raise ValueError(f"No plan was found for derived variable {variable!r}.")

    @staticmethod
    def _ground_column_map(source: str, item: dict[str, Any]) -> dict[str, str]:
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
    def _convert_expression(expression: str, unit: str | None, target_unit: str | None) -> str:
        if not unit or not target_unit:
            return expression

        source = CSDCodeGenerator._normalize_unit(unit)
        target = CSDCodeGenerator._normalize_unit(target_unit)

        if source == target:
            return expression

        if source == "pa" and target == "hpa":
            return f"({expression} / 100)"

        if source == "kg/m2" and target == "cm":
            return f"({expression} / 10)"

        if source == "du" and target in {"atm-cm", "atmcm"}:
            return f"({expression} / 1000)"

        raise ValueError(f"Unsupported CSD unit conversion: {unit} -> {target_unit}")

    @staticmethod
    def _normalize_unit(unit: str) -> str:
        return str(unit).lower().replace(" ", "").replace("m-2", "/m2").replace("mbar", "hpa").replace("mb", "hpa")

    @staticmethod
    def _resolve_period(sources: dict[str, dict[str, Any]], reference: str, start: str | None, end: str | None) -> tuple[str | None, str | None]:
        if start or end:
            return start or end, end or start

        request = sources[reference].get("request", {})
        download_start = request.get("start")
        download_end = request.get("end")

        if download_start or download_end:
            return download_start or download_end, download_end or download_start

        return None, None

    @staticmethod
    def _frequency_string(minutes: float | None) -> str:
        if minutes is None:
            return "1min"

        value = float(minutes)
        return f"{int(value)}min" if value.is_integer() else f"{value:g}min"

    @staticmethod
    def _path_literal(path: str) -> str:
        return 'r"' + str(path).replace('"', '\\"') + '"'

    @staticmethod
    def _suffix(model: str) -> str:
        return re.sub(r"[^a-zA-Z0-9]+", "_", model).strip("_").lower()

    @staticmethod
    def _reference_from_models(csd_models: list[dict[str, Any]], clear_models: list[dict[str, Any]]) -> str | None:
        for group in (csd_models, clear_models):
            if group:
                return group[0]["plan"].get("reference_source")

        return None