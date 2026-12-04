"""Inspect downloaded data and describe how downstream meteorological models should use it."""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any

import pandas as pd
import numpy as np
import irradpy2.clear_sky as clear_sky
import irradpy2.csd as csd
import irradpy2.forecast as forecast
import irradpy2.separation as separation
from irradpy2 import tool as irtool

from catalogs.data_catalog import (
    ATMOSPHERE_PRIORITY,
    CLEAR_SKY_PRIORITY,
    CONTROL_PARAMETERS,
    DERIVED_VARIABLES,
    GROUND_PRIORITY,
    GROUND_SOURCES,
    MERRA2_PRESSURE_SOURCE,
    MODEL_TARGET_UNITS,
    PARAMETER_ALIASES,
    PRESSURE_PRIORITY,
    PREPARE_CLEARSKY_OUTPUTS,
    SOURCE_COLUMNS,
    SOURCE_MISSING_VALUES,
    SOURCE_UNITS,
    SOURCE_VALID_RANGES,
    TIME_COLUMNS,
    VARIABLE_SOURCE_HINTS,
    MODEL_DEFAULTS,
    IGNORED_VARIABLES,
)
from core.schemas import DownloadResult
from core.workspace import WorkspaceManager
from tools.time_tool import local_utc_period, resolve_time_data, time_dates


DEFAULT_STATION_FILE = Path(__file__).resolve().parents[1] / "metadata" / "stations.csv"

MODULES = {
    "clear_sky": clear_sky,
    "csd": csd,
    "separation": separation,
    "forecast": forecast,
}


class DataAgent:
    """Track downloaded files and prepare data instructions for downstream agents."""

    def __init__(self, station_file: str | Path = DEFAULT_STATION_FILE, workspace: WorkspaceManager | None = None) -> None:
        self.workspace = workspace or WorkspaceManager()
        self.station_file = Path(station_file).expanduser().resolve()
        self.stations = irtool.read_csv(str(self.station_file)) if self.station_file.exists() else pd.DataFrame()
        self.sources: dict[str, dict[str, Any]] = {}
        self.results: dict[str, dict[str, Any]] = {}

    def add_download(self, result: DownloadResult) -> bool:
        """Add files returned by a successful DownloadAgent call."""
        if result.status != "success":
            raise ValueError(f"Cannot add download with status {result.status!r}.")

        paths = self._analysis_paths(result.output_paths, result.mode, result.metadata)
        for path in paths:
            self.add_file(path, result.source, result.request, result.metadata)
        return bool(paths)

    def add_latest_download(self) -> None:
        """Add the latest successful download stored in the workspace."""
        entry = self.workspace.get_latest_download()

        if not entry:
            raise ValueError("No successful download is available in the workspace.")

        metadata = entry.get("metadata", {})
        paths = self._analysis_paths(entry.get("output_paths", []), entry.get("mode"), metadata)
        if not paths:
            raise ValueError("The latest download has no UTC point CSV for analysis. Download point data or supply a CSV.")
        for path in paths:
            self.add_file(path, entry.get("source", ""), entry.get("request", {}), metadata)

    @staticmethod
    def _analysis_paths(paths, mode, metadata):
        if mode == "area" or metadata.get("parse_csv") is False or metadata.get("time_ref") == "TST":
            return []
        return [Path(path) for path in paths if Path(path).suffix.lower() == ".csv"]

    def add_file(self, path: str | Path, source: str, request: dict[str, Any] | None = None,
                 metadata: dict[str, Any] | None = None) -> None:
        """Add an existing downloaded CSV and normalize missing values in memory."""
        source = str(source).strip().lower()

        if source not in SOURCE_COLUMNS:
            raise ValueError(f"Unsupported data source: {source}")

        file_path = Path(path).expanduser().resolve()
        if not file_path.exists():
            raise FileNotFoundError(file_path)
        if file_path.suffix.lower() != ".csv":
            raise ValueError(f"Point analysis requires a CSV time series: {file_path.name}")

        request = dict(request or {})
        metadata = dict(metadata or {})
        if source in {"merra2", "era5", "cams", MERRA2_PRESSURE_SOURCE}:
            sidecar = file_path.with_name(f"{file_path.stem}_metadata.json")
            if sidecar.is_file():
                saved_metadata = json.loads(sidecar.read_text(encoding="utf-8-sig"))
                metadata = {**saved_metadata, **metadata}
        if metadata.get("time_ref") == "TST":
            raise ValueError("Analysis needs UTC timestamps. Download CAMS point data with time_ref='UT'.")

        data = irtool.read_csv(str(file_path))
        raw_columns = list(data.columns)

        time_col = self._find_time_column(source, data)
        data = self._replace_missing_values(data, source, time_col)
        data, time_info = resolve_time_data(data, time_col)

        time_columns = {
            column
            for column in (
                time_col,
                time_info["local_time_col"],
                time_info["utc_offset_col"],
            )
            if column is not None
        }

        raw_value_columns = [
            column
            for column in raw_columns
            if column in data.columns
               and column not in time_columns
               and pd.api.types.is_numeric_dtype(data[column])
        ]

        site = request.get("site")
        latitude = request.get("lat")
        longitude = request.get("lon")
        altitude = None
        if latitude is None or longitude is None:
            location = (metadata.get("request") or {}).get("location") or metadata
            if latitude is None:
                latitude = location.get("latitude", location.get("requested_latitude"))
            if longitude is None:
                longitude = location.get("longitude", location.get("requested_longitude"))
            latitude = float(latitude) if latitude is not None else None
            longitude = float(longitude) if longitude is not None else None

        station = self._find_station(source, site) if site else None

        if station:
            latitude = latitude if latitude is not None else station["latitude"]
            longitude = longitude if longitude is not None else station["longitude"]
            altitude = station["altitude"]
        elif latitude is not None and longitude is not None:
            station = self._find_station_by_coordinates(float(latitude), float(longitude))
            if station:
                site = site or station["site"]
                altitude = station["altitude"]

        self._check_location(latitude, longitude)

        self.sources[source] = {
            "source": source,
            "path": str(file_path),
            "data": data,
            "raw_columns": raw_columns,
            "raw_value_columns": raw_value_columns,
            "site": site,
            "latitude": latitude,
            "longitude": longitude,
            "altitude": altitude,
            "time_col": time_col,
            "local_time_col": time_info["local_time_col"],
            "utc_offset_col": time_info["utc_offset_col"],
            "time_basis": time_info["time_basis"],
            "time_basis_source": time_info["time_basis_source"],
            "utc_offset_values_minutes": time_info["utc_offset_values_minutes"],
            "offset_mismatch_count": time_info["offset_mismatch_count"],
            "frequency_minutes": self._frequency_minutes(data, "UTC"),
            "request": request,
            "metadata": metadata,
        }

    def register_result(self, variable: str, name: str, producer: str | None = None) -> None:
        """Register a variable produced by an earlier model in the same workflow."""
        canonical = PARAMETER_ALIASES.get(variable, variable)

        self.results[canonical] = {
            "kind": "result",
            "name": name,
            "producer": producer,
        }

    def clear_results(self) -> None:
        """Remove variables registered from previous model outputs."""
        self.results.clear()

    def clear(self) -> None:
        """Clear the current meteorological workflow."""
        self.sources.clear()
        self.results.clear()

    def reference_source(self) -> str | None:
        return self._reference_source()

    def available_dates(self, source: str | None = None) -> list:
        source = source or self._reference_source()
        if not source or source not in self.sources:
            return []
        item = self.sources[source]
        return time_dates(item["data"], item["time_basis"])

    def utc_period(self, source: str, start: str, end: str) -> tuple[str, str]:
        if source not in self.sources:
            raise ValueError(f"Unknown data source: {source}")
        return local_utc_period(self.sources[source]["data"], start, end)

    def available(self) -> dict[str, Any]:
        """Return the currently available sources and variables."""
        output: dict[str, Any] = {}

        for source, item in self.sources.items():
            variables = []

            for variable, candidates in SOURCE_COLUMNS[source].items():
                if self._find_column(item["data"], candidates):
                    variables.append(variable)

            output[source] = {
                "path": item["path"],
                "site": item["site"],
                "latitude": item["latitude"],
                "longitude": item["longitude"],
                "altitude": item["altitude"],
                "time_col": item["time_col"],
                "local_time_col": item["local_time_col"],
                "utc_offset_col": item["utc_offset_col"],
                "time_basis": item["time_basis"],
                "time_basis_source": item["time_basis_source"],
                "utc_offset_values_minutes": item["utc_offset_values_minutes"],
                "offset_mismatch_count": item["offset_mismatch_count"],
                "frequency_minutes": item["frequency_minutes"],
                "variables": variables,
            }

        if self.results:
            output["results"] = dict(self.results)

        return output

    def model_requirements(self, module: str, model: str) -> dict[str, Any]:
        """Read the actual model signature from irradpy2."""
        module = module.strip().lower()

        if module not in MODULES:
            raise ValueError(f"Unknown module {module!r}. Use clear_sky, csd, separation, or forecast.")

        model_module = MODULES[module]

        if not hasattr(model_module, model):
            raise ValueError(f"Model {model!r} was not found in irradpy2.{module}.")

        function = getattr(model_module, model)
        signature = inspect.signature(function)

        data_parameters = []
        controls = {}

        for name, parameter in signature.parameters.items():
            if name in CONTROL_PARAMETERS:
                if name == "plot_figure":
                    continue

                controls[name] = None if parameter.default is inspect.Parameter.empty else parameter.default
                continue

            canonical = PARAMETER_ALIASES.get(name, name)

            data_parameters.append({
                "parameter": name,
                "variable": canonical,
            })

        return {
            "module": module,
            "model": model,
            "data_parameters": data_parameters,
            "controls": controls,
        }

    def plan_model(self, module: str, model: str, preferred_sources: dict[str, str] | None = None) -> dict[str, Any]:
        """Create the data plan used by a downstream application agent."""
        requirements = self.model_requirements(module, model)
        preferred_sources = dict(preferred_sources or {})

        # Clear-sky models can use prepare_clearsky directly when MERRA-2 is available.
        if requirements["module"] == "clear_sky" and "merra2" in self.sources:
            for variable in ["pressure", "water_vapour", "ozone", "albedo", "aod550", "angstrom_exponent"]:
                preferred_sources.setdefault(variable, "merra2")

        inputs = {}
        missing = []
        ignored = []
        for item in requirements["data_parameters"]:
            parameter = item["parameter"]
            variable = item["variable"]

            plan = self._resolve_variable(variable, preferred_sources.get(variable))
            plan["parameter"] = parameter

            inputs[parameter] = plan

            if plan["kind"] == "missing":
                missing.append(parameter)
            if plan["kind"] == "ignored":
               ignored.append(parameter)
        controls = self._resolve_controls(requirements["controls"])
        operations = self._build_operations(inputs, module=requirements["module"])

        return {
            "module": requirements["module"],
            "model": model,
            "ready": not missing and not ignored,
            "reference_source": self._reference_source(),
            "inputs": inputs,
            "controls": controls,
            "operations": operations,
            "missing": missing,
            "ignored": ignored,
        }

    def plan_variables(self, variables: list[str], preferred_sources: dict[str, str] | None = None) -> dict[str, Any]:
        """Create a data plan from an explicit list of variables."""
        preferred_sources = preferred_sources or {}
        inputs = {}
        missing = []
        ignored = []
        for variable in variables:
            canonical = PARAMETER_ALIASES.get(variable, variable)
            plan = self._resolve_variable(canonical, preferred_sources.get(canonical))

            inputs[variable] = plan

            if plan["kind"] == "missing":
                missing.append(variable)


        return {
            "ready": not missing,
            "reference_source": self._reference_source(),
            "inputs": inputs,
            "operations": self._build_operations(inputs),
            "missing": missing,
        }

    def _resolve_variable(self, variable: str, preferred_source: str | None = None, stack: set[str] | None = None) -> dict[str, Any]:
        stack = set(stack or set())

        if variable in stack:
            return self._missing(variable)

        stack.add(variable)

        if variable in IGNORED_VARIABLES:
            return {"kind": "ignored", "variable": variable}

        if variable in MODEL_DEFAULTS and MODEL_DEFAULTS[variable] is not None:
            return {"kind": "default", "variable": variable, "value": MODEL_DEFAULTS[variable]}

        # Prefer output generated by a previous model in the same workflow.
        if variable in self.results:
            return {
                "kind": "result",
                "variable": variable,
                **self.results[variable],
            }

        # Coordinates and altitude come only from the download request or station table.
        if variable in {"latitude", "longitude", "altitude"}:
            value, source = self._metadata_value(variable)

            if value is not None:
                return {
                    "kind": "metadata",
                    "variable": variable,
                    "value": value,
                    "source": source,
                }

            return self._missing(variable)

        # Look for the variable directly in downloaded data.
        direct = self._find_direct_variable(variable, preferred_source)

        if direct:
            return direct

        # Calculate only variables that can be derived from acquired data.
        if variable in DERIVED_VARIABLES:
            rule = DERIVED_VARIABLES[variable]

            dependencies = {
                name: self._resolve_variable(name, stack=stack)
                for name in rule["requires"]
            }

            if all(item["kind"] != "missing" for item in dependencies.values()):
                return {
                    "kind": "derived",
                    "variable": variable,
                    "function": rule["function"],
                    "output": rule["output"],
                    "requires": dependencies,
                    "unit": MODEL_TARGET_UNITS.get(variable),
                }

        return self._missing(variable)

    def _replace_missing_values(self, data: pd.DataFrame, source: str, time_col: str) -> pd.DataFrame:
        """Convert source-specific missing-value codes to NaN in numeric columns."""
        missing_values = SOURCE_MISSING_VALUES.get(source, [])

        if not missing_values:
            return data

        data = data.copy()
        time_columns = {str(name).strip().lower() for name in TIME_COLUMNS}
        time_columns.add(str(time_col).strip().lower())

        for column in data.columns:
            if str(column).strip().lower() in time_columns:
                continue

            original = data[column]
            numeric = pd.to_numeric(original, errors="coerce")

            # Keep genuine text columns unchanged.
            if original.notna().any() and numeric.notna().sum() == 0:
                continue

            data[column] = numeric.replace(missing_values, np.nan)

        return data

    def _find_direct_variable(self, variable: str, preferred_source: str | None = None) -> dict[str, Any] | None:
        """Find a variable directly available in one of the loaded data sources."""
        sources = self._source_priority(variable, preferred_source)

        for source in sources:
            item = self.sources.get(source)
            if not item:
                continue

            candidates = SOURCE_COLUMNS.get(source, {}).get(variable, [])
            column = self._find_column(item["data"], candidates)
            if not column:
                continue

            unit = self._unit_for(item, variable, column)

            return {
                "kind": "column",
                "variable": variable,
                "source": source,
                "path": item["path"],
                "column": column,
                "time_col": item["time_col"],
                "unit": unit,
                "target_unit": MODEL_TARGET_UNITS.get(variable),
                "align_to": self._reference_source(),
            }

        return None

    def _build_operations(self, inputs: dict[str, Any], module: str | None = None) -> list[dict[str, Any]]:
        """Build downstream processing operations after basic missing-value normalization."""
        operations = []
        reference = self._reference_source()
        use_prepare = module in {"clear_sky", "csd"} and self._should_use_prepare_clearsky(inputs, reference)

        used_sources = {item.get("source") for item in inputs.values() if
                        item.get("kind") == "column" and item.get("source")}
        if use_prepare:
            used_sources.update({reference, "merra2"})

        for source in sorted(source for source in used_sources if source):
            operations.append({
                "action": "read",
                "source": source,
                "path": self.sources[source]["path"],
                "function": "irradpy2.tool.read_csv",
            })

        # Model-specific physical checks are kept separate from missing-value normalization.
        for item in inputs.values():
            if item.get("kind") != "column":
                continue

            source = item["source"]
            variable = item["variable"]
            valid_range = SOURCE_VALID_RANGES.get(source, {}).get(variable)

            if valid_range:
                operations.append({
                    "action": "filter_range",
                    "source": source,
                    "column": item["column"],
                    "min": valid_range[0],
                    "max": valid_range[1],
                    "replacement": "NaN",
                })

            if variable in {"ghi", "dni", "dhi", "ghi_clear", "dni_clear", "dhi_clear"}:
                operations.append({
                    "action": "clean_negative",
                    "source": source,
                    "column": item["column"],
                    "function": "irradpy2.tool._clean_negative",
                    "lower": 0,
                })

        if use_prepare:
            ref = self.sources[reference]

            operations.append({
                "action": "prepare_clearsky",
                "ground_source": reference,
                "auxiliary_source": "merra2",
                "function": "irradpy2.tool.prepare_clearsky",
                "latitude": ref["latitude"],
                "longitude": ref["longitude"],
                "begin": ref["request"].get("start"),
                "end": ref["request"].get("end"),
                "outputs": PREPARE_CLEARSKY_OUTPUTS,
            })

            for item in inputs.values():
                variable = item.get("variable")

                if variable in PREPARE_CLEARSKY_OUTPUTS:
                    item["prepared_column"] = PREPARE_CLEARSKY_OUTPUTS[variable]
                    item["prepared_source"] = "merra2" if variable != "sza" else reference

                if item.get("kind") == "derived" and variable in {"ang_beta", "aod700"}:
                    item["prepared_column"] = PREPARE_CLEARSKY_OUTPUTS[variable]
                    item["prepared_source"] = "merra2"

        for item in inputs.values():
            variable = item.get("variable")

            if item.get("kind") == "derived" and not item.get("prepared_column"):
                operations.append({
                    "action": "derive",
                    "variable": variable,
                    "function": item["function"],
                    "output": item["output"],
                })

            if item.get("kind") != "column":
                continue

            if reference and item.get("source") != reference and not item.get("prepared_column"):
                operations.append({
                    "action": "align",
                    "source": item["source"],
                    "variable": variable,
                    "column": item["column"],
                    "reference_source": reference,
                    "function": "irradpy2.tool._interpolate_time",
                })

            if not item.get("prepared_column") and item.get("unit") and item.get("target_unit"):
                if self._normalize_unit(item["unit"]) != self._normalize_unit(item["target_unit"]):
                    operations.append({
                        "action": "convert_unit",
                        "variable": variable,
                        "from": item["unit"],
                        "to": item["target_unit"],
                    })

        return self._unique_operations(operations)

    def _should_use_prepare_clearsky(self, inputs: dict[str, Any], reference: str | None) -> bool:
        if reference not in GROUND_SOURCES or "merra2" not in self.sources:
            return False

        for item in inputs.values():
            if item.get("kind") == "column" and item.get("source") == "merra2" and item.get("variable") in PREPARE_CLEARSKY_OUTPUTS:
                return True

            if item.get("kind") == "derived" and item.get("variable") in {"ang_beta", "aod700"}:
                return True

        return False

    def _resolve_controls(self, controls: dict[str, Any]) -> dict[str, Any]:
        return dict(controls)

    def _reference_source(self) -> str | None:
        """Prefer ground irradiance observations as the reference time series."""
        for source in GROUND_PRIORITY:
            if source not in self.sources:
                continue

            columns = SOURCE_COLUMNS[source].get("ghi", [])

            if self._find_column(self.sources[source]["data"], columns):
                return source

        return next(iter(self.sources), None)

    def _source_priority(self, variable: str, preferred_source: str | None = None) -> list[str]:
        if preferred_source:
            preferred_source = preferred_source.strip().lower()
            return [preferred_source] + [source for source in self.sources if source != preferred_source]

        if variable in {"ghi", "dni", "dhi", "datetime"}:
            return GROUND_PRIORITY

        if variable == "pressure":
            return PRESSURE_PRIORITY

        if variable in {"ghi_clear", "dni_clear", "dhi_clear"}:
            return CLEAR_SKY_PRIORITY

        return ATMOSPHERE_PRIORITY

    def _find_station(self, source: str, site: str) -> dict[str, Any] | None:
        if self.stations.empty or not site:
            return None

        requested = str(site).strip().upper()

        rows = self.stations[
            self.stations["source"].astype(str).str.strip().str.lower() == source
        ]

        for _, row in rows.iterrows():
            if pd.isna(row.get("site")):
                continue

            aliases = [
                part.strip().upper()
                for part in str(row["site"]).split(";")
            ]

            if requested in aliases:
                altitude = None if pd.isna(row.get("altitude_m")) else float(row["altitude_m"])

                return {
                    "latitude": float(row["latitude"]),
                    "longitude": float(row["longitude"]),
                    "altitude": altitude,
                }

        return None

    def _find_station_by_coordinates(self, latitude: float, longitude: float, tolerance: float = 0.05) -> dict[str, Any] | None:
        if self.stations.empty:
            return None

        rows = self.stations.copy()

        rows["_distance"] = (
            (pd.to_numeric(rows["latitude"], errors="coerce") - latitude) ** 2
            + (pd.to_numeric(rows["longitude"], errors="coerce") - longitude) ** 2
        ) ** 0.5

        rows = rows[
            rows["_distance"] <= tolerance
        ].sort_values("_distance")

        if rows.empty:
            return None

        row = rows.iloc[0]

        altitude = None if pd.isna(row.get("altitude_m")) else float(row["altitude_m"])
        site = None if pd.isna(row.get("site")) else str(row["site"]).split(";")[0].strip()

        return {
            "site": site,
            "latitude": float(row["latitude"]),
            "longitude": float(row["longitude"]),
            "altitude": altitude,
        }

    def _metadata_value(self, variable: str) -> tuple[Any, str | None]:
        reference = self._reference_source()

        if reference:
            item = self.sources[reference]
            value = item.get(variable)

            if value is not None:
                source = "stations.csv" if item.get("site") else "download_request"
                return value, source

        for item in self.sources.values():
            value = item.get(variable)

            if value is not None:
                source = "stations.csv" if item.get("site") else "download_request"
                return value, source

        return None, None

    def _unit_for(self, item: dict[str, Any], variable: str, column: str) -> str | None:
        units = item.get("metadata", {}).get("units", {})

        if isinstance(units, dict):
            unit = units.get(column) or units.get(variable)

            if unit:
                return str(unit)

        if variable == "pressure" and item["source"] in {"merra2", "era5", MERRA2_PRESSURE_SOURCE}:
            # Older point CSVs could store Pa under the mapped pressure name.
            pressure = pd.to_numeric(item["data"][column], errors="coerce")
            valid = pressure[np.isfinite(pressure) & (pressure > 0)]
            if not valid.empty:
                in_pa = valid > 2000
                if in_pa.any() and not in_pa.all():
                    raise ValueError("Pressure contains both Pa-scale and hPa-scale values. Supply unit metadata.")
                return "Pa" if in_pa.all() else "hPa"
        return SOURCE_UNITS.get(item["source"], {}).get(variable)

    def _find_time_column(self, source: str, data: pd.DataFrame) -> str:
        candidates = SOURCE_COLUMNS.get(source, {}).get("datetime", []) + TIME_COLUMNS
        column = self._find_column(data, candidates)

        if not column:
            raise ValueError(f"No UTC time column was found for {source}. Available columns: {list(data.columns)}")

        return column

    @staticmethod
    def _find_column(data: pd.DataFrame, candidates: list[str]) -> str | None:
        for column in candidates:
            if column in data.columns:
                return column

        return None

    @staticmethod
    def _frequency_minutes(data: pd.DataFrame, time_col: str) -> float | None:
        time = pd.to_datetime(
            data[time_col],
            errors="coerce",
            utc=True,
        ).dropna().sort_values().drop_duplicates()

        if len(time) < 2:
            return None

        mode = time.diff().dropna().mode()

        if mode.empty:
            return None

        return mode.iloc[0].total_seconds() / 60

    def _check_location(self, latitude: float | None, longitude: float | None) -> None:
        """Prevent unrelated stations from being mixed into one workflow."""
        if latitude is None or longitude is None:
            return

        for item in self.sources.values():
            old_lat = item.get("latitude")
            old_lon = item.get("longitude")

            if old_lat is None or old_lon is None:
                continue

            if abs(float(latitude) - float(old_lat)) > 0.5 or abs(float(longitude) - float(old_lon)) > 0.5:
                raise ValueError("The new data source appears to describe a different location from the current workflow.")

    @staticmethod
    def _normalize_unit(unit: str) -> str:
        unit = str(unit).lower()
        unit = unit.replace(" ", "").replace("⁻²", "-2").replace("²", "2").replace("−", "-")
        unit = unit.replace("m-2", "/m2")
        unit = unit.replace("dobsons", "du")
        unit = unit.replace("mbar", "hpa")
        unit = unit.replace("mb", "hpa")

        return unit

    @staticmethod
    def _unique_operations(operations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        output = []
        seen = set()

        for operation in operations:
            key = repr(operation)

            if key not in seen:
                seen.add(key)
                output.append(operation)

        return output

    @staticmethod
    def _missing(variable: str) -> dict[str, Any]:
        return {
            "kind": "missing",
            "variable": variable,
            "suggested_sources": VARIABLE_SOURCE_HINTS.get(variable, []),
        }
