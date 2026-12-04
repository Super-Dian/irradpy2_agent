"""Unified application agent for irradpy2 workflows."""

from __future__ import annotations

import re
import textwrap
from pathlib import Path
from typing import Any

import pandas as pd

from agents.clear_sky_agent import ClearSkyAgent
from agents.csd_agent import CSDAgent
from agents.data_agent import DataAgent
from agents.download_agent import DownloadAgent
from agents.forecast_agent import ForecastAgent
from agents.separation_agent import SeparationAgent
from catalogs.data_catalog import GROUND_PRIORITY, MERRA2_PRESSURE_SOURCE
from config import OUTPUT_DIR
from parsers.llm_master_parser import LLMMasterParser
from parsers.llm_station_resolver import LLMStationResolver
from parsers.master_schemas import MasterDownloadDraft, MasterWorkflowRequest


class Irradpy2Agent:
    """Coordinate downloads and meteorological applications in one session."""

    def __init__(self, download_agent: DownloadAgent | None = None, data_agent: DataAgent | None = None, clear_sky_agent: ClearSkyAgent | None = None, csd_agent: CSDAgent | None = None, forecast_agent: ForecastAgent | None = None, separation_agent: SeparationAgent | None = None, parser: LLMMasterParser | None = None, station_resolver: LLMStationResolver | None = None) -> None:
        self.download_agent = download_agent or DownloadAgent()
        self.data_agent = data_agent or DataAgent()
        self.clear_sky_agent = clear_sky_agent or ClearSkyAgent(data_agent=self.data_agent)
        self.csd_agent = csd_agent or CSDAgent(data_agent=self.data_agent, clear_sky_agent=self.clear_sky_agent)
        self.forecast_agent = forecast_agent or ForecastAgent(data_agent=self.data_agent)
        self.separation_agent = separation_agent or SeparationAgent(data_agent=self.data_agent)
        self.parser = parser or LLMMasterParser()
        self.station_resolver = station_resolver or LLMStationResolver()

        self.last_download_paths: list[str] = []
        self.last_code_path: str | None = None

    def parse_text(self, text: str) -> MasterWorkflowRequest:
        """Parse one message into one complete workflow."""
        return self.parser.parse(text)

    def run_text(self, text: str) -> dict[str, Any]:
        """Parse one message once, then execute the workflow deterministically."""
        try:
            workflow = self.parse_text(text)
        except Exception as exc:
            return self._failed(str(exc))

        if (workflow.downloads or workflow.input_files) and not workflow.use_previous_data:
            self._reset_workflow_state()

        result = {"status": "success", "message": "", "actions": workflow.actions(), "input_files": [], "download": None, "downloads": [], "auxiliary_downloads": [], "clear_sky": None, "csd": None, "forecast": None, "separation": None, "code_path": None, "code": None}

        if workflow.input_files:
            try:
                result["input_files"] = self._load_input_files(workflow)
            except Exception as exc:
                return self._failed(str(exc))

        for draft in workflow.downloads:
            download_result = self._run_download(text, workflow, draft)
            result["downloads"].append(download_result)
            if result["download"] is None:
                result["download"] = download_result
            if download_result["status"] != "success":
                result["status"] = download_result["status"]
                result["message"] = download_result["message"]
                return result

        if (workflow.clear_sky is not None or workflow.csd is not None or workflow.forecast is not None or workflow.separation is not None) and not self.data_agent.sources:
            if workflow.downloads and not workflow.use_previous_data:
                result["status"] = "failed"
                result["message"] = "The downloads were saved. The requested analysis needs a point CSV; download point data or supply a CSV."
                return result
            try:
                self.data_agent.add_latest_download()
            except Exception as exc:
                result["status"] = "failed"
                result["message"] = str(exc)
                return result

        try:
            clear_request, csd_request, separation_request = self._apply_shared_analysis_period(workflow)
        except Exception as exc:
            return self._failed(str(exc))

        if workflow.auto_download_missing_inputs:
            try:
                result["auxiliary_downloads"] = self._ensure_auxiliary_data(workflow, clear_request, csd_request, separation_request)
            except Exception as exc:
                result["status"] = "failed"
                result["message"] = str(exc)
                return result

        forecast_request = workflow.forecast
        combined_forecast_separation = workflow.forecast_feeds_separation()
        handled_stages: set[str] = set()

        for stage in workflow.ordered_applications():
            if stage in handled_stages:
                continue

            if stage == "clear_sky" and clear_request is not None:
                stage_result = self._run_clear_sky(clear_request, workflow)
                result["clear_sky"] = stage_result
            elif stage == "csd" and csd_request is not None:
                stage_result = self._run_csd(csd_request, clear_request, workflow)
                result["csd"] = stage_result
            elif stage in {"forecast", "separation"} and combined_forecast_separation:
                combined_result = self._run_forecast_separation(forecast_request, separation_request, workflow)
                result["forecast"] = combined_result["forecast"]
                result["separation"] = combined_result["separation"]
                handled_stages.update({"forecast", "separation"})
                if combined_result["status"] != "success":
                    result["status"] = combined_result["status"]
                    result["message"] = combined_result["message"]
                    return result
                continue
            elif stage == "forecast" and forecast_request is not None:
                stage_result = self._run_forecast(forecast_request, workflow)
                result["forecast"] = stage_result
            elif stage == "separation" and separation_request is not None:
                stage_result = self._run_separation(separation_request, workflow)
                result["separation"] = stage_result
            else:
                continue

            if stage_result["status"] != "success":
                result["status"] = stage_result["status"]
                result["message"] = stage_result["message"]
                return result

        try:
            self._save_workflow_code(workflow, result)
        except Exception as exc:
            result["status"] = "failed"
            result["message"] = str(exc)
            return result

        result["message"] = self._success_message(result)
        return result

    def _load_input_files(self, workflow):
        paths = []
        for item in workflow.input_files:
            path = Path(item.path).expanduser().resolve()
            if not path.exists():
                raise FileNotFoundError(path)
            request = {"site": item.site} if item.site else {}
            self.data_agent.add_file(path, item.source, request=request)
            paths.append(str(path))
        return paths

    def _run_download(self, text: str, workflow: MasterWorkflowRequest, draft: MasterDownloadDraft) -> dict[str, Any]:
        """Execute one already-parsed download request."""
        try:
            request = draft.to_download_request()
            if not request.save_path and not request.output_dir and workflow.shared_output_dir:
                request = request.model_copy(update={"output_dir": workflow.shared_output_dir})
            download_result = self.download_agent.run(request)
        except Exception as exc:
            return {"status": "failed", "message": str(exc)}

        output = download_result.model_dump(mode="json")
        if download_result.status != "success":
            return output

        try:
            analysis_input_added = self.data_agent.add_download(download_result)
        except Exception as exc:
            return {"status": "failed", "message": f"Download succeeded, but the data could not be added to the current workflow: {exc}"}

        self.last_download_paths.extend(path for path in download_result.output_paths if path not in self.last_download_paths)
        if not analysis_input_added:
            return output

        try:
            location = self._resolve_missing_location(download_result.source, text)
        except Exception as exc:
            output["location_warning"] = f"Station location resolution failed: {exc}"
            return output

        if location:
            output["location"] = location
        return output

    def _reset_workflow_state(self) -> None:
        """Start a fresh explicit-download workflow."""
        self.data_agent.clear()
        self.last_download_paths = []
        self.last_code_path = None

    def _resolve_shared_analysis_period(self, workflow: MasterWorkflowRequest) -> tuple[str | None, str | None]:
        """Resolve one complete local day when local time exists, otherwise one complete UTC day."""
        if workflow.analysis_start or workflow.analysis_end:
            start = workflow.analysis_start or workflow.analysis_end
            end = workflow.analysis_end or workflow.analysis_start
            return start, end

        if not workflow.select_one_analysis_day:
            return None, None

        source_name, _, source = self._reference_identity()
        if not source:
            raise ValueError("No reference data are available for selecting an analysis day.")

        dates = self.data_agent.available_dates(source_name)
        if workflow.exclude_boundary_days:
            if len(dates) <= 2:
                raise ValueError("The downloaded period does not contain an interior day after excluding the first and last days.")
            dates = dates[1:-1]
        if not dates:
            raise ValueError("No valid analysis day is available.")

        selected = dates[(len(dates) - 1) // 2].isoformat()
        return selected, selected

    def _apply_shared_analysis_period(self, workflow: MasterWorkflowRequest) -> tuple[Any, Any, Any]:
        """Apply a shared period to the requested observation-based stages."""
        clear_request, csd_request, separation_request = workflow.clear_sky, workflow.csd, workflow.separation
        scoped_stages = set(workflow.analysis_stages or workflow.ordered_applications())
        if workflow.forecast_feeds_separation():
            scoped_stages.discard("separation")

        if not scoped_stages.intersection({"clear_sky", "csd", "separation"}):
            return clear_request, csd_request, separation_request

        start, end = self._resolve_shared_analysis_period(workflow)
        if not start or not end:
            return clear_request, csd_request, separation_request

        if "clear_sky" in scoped_stages and clear_request is not None and not (clear_request.start or clear_request.end):
            clear_request = clear_request.model_copy(update={"start": start, "end": end})

        if "csd" in scoped_stages and csd_request is not None and not (csd_request.start or csd_request.end):
            csd_request = csd_request.model_copy(update={"start": start, "end": end})

        if "separation" in scoped_stages and separation_request is not None and not (separation_request.start or separation_request.end):
            separation_request = separation_request.model_copy(update={"start": start, "end": end})

        return clear_request, csd_request, separation_request

    def _run_clear_sky(self, request: Any, workflow: MasterWorkflowRequest) -> dict[str, Any]:
        """Generate clear-sky code from an already-parsed request."""
        plot = True if request.plot is None else request.plot

        try:
            code = self.clear_sky_agent.generate_code(models=request.models, all_models=request.all_models, plot=plot, start=request.start, end=request.end, preferred_sources=workflow.preferred_sources)
        except Exception as exc:
            suggestions = {}
            try:
                selected = self.clear_sky_agent.available_models() if request.all_models else request.models
                if selected:
                    suggestions = self.clear_sky_agent.required_downloads(selected, preferred_sources=workflow.preferred_sources)
            except Exception:
                pass
            return {"status": "needs_input" if suggestions else "failed", "message": str(exc), "models": request.models, "required_downloads": suggestions, "code_path": None, "code": None}

        return {"status": "success", "message": "Clear-sky code generated successfully.", "models": request.models, "plot": plot, "start": request.start, "end": request.end, "required_downloads": {}, "code_path": None, "code": code}

    def _resolve_csd_clear_sky_inputs(self, request: Any, clear_request: Any) -> tuple[list[str], list[str]]:
        """Resolve explicit CSD references and generic clear-sky candidates without model-specific rules."""
        explicit_references = list(dict.fromkeys(self.clear_sky_agent.resolve_model_name(model) for model in request.reference_models))

        if explicit_references:
            return [], explicit_references

        if clear_request is None:
            return [], []

        selected = self.clear_sky_agent.available_models() if clear_request.all_models else clear_request.models
        candidates = list(dict.fromkeys(self.clear_sky_agent.resolve_model_name(model) for model in selected))
        return candidates, []

    def _run_csd(self, request: Any, clear_request: Any, workflow: MasterWorkflowRequest) -> dict[str, Any]:
        """Generate a self-contained CSD stage with generic clear-sky prerequisites."""
        clear_models, reference_models = self._resolve_csd_clear_sky_inputs(request, clear_request)
        start = request.start
        end = request.end
        clear_sky_plot = False
        csd_plot = True if request.plot is None else request.plot

        try:
            code = self.csd_agent.generate_code(models=request.models, all_models=request.all_models, clear_sky_models=clear_models or None, reference_models=reference_models or None, clear_sky_plot=clear_sky_plot, csd_plot=csd_plot, start=start, end=end, preferred_sources=workflow.preferred_sources)
        except Exception as exc:
            suggestions = {}
            required_clear_sky = []
            try:
                prepared = self.csd_agent.prepare(models=request.models, all_models=request.all_models, clear_sky_models=clear_models or None, preferred_sources=workflow.preferred_sources, reference_models=reference_models or None)

                for item in prepared.get("missing", []):
                    if item.get("required_clear_sky") and "Clear-sky reference required" in item.get("reason", ""):
                        required_clear_sky.extend(item["required_clear_sky"])

                selected = self.csd_agent.available_models() if request.all_models else request.models
                if selected:
                    suggestions = self.csd_agent.required_downloads(selected, clear_sky_models=clear_models or None, preferred_sources=workflow.preferred_sources, reference_models=reference_models or None)
            except Exception:
                pass

            prerequisite_models = list(dict.fromkeys([*clear_models, *reference_models]))
            return {"status": "needs_input" if suggestions or required_clear_sky else "failed", "message": str(exc), "models": request.models, "clear_sky_models": prerequisite_models, "reference_models": reference_models, "required_downloads": suggestions, "required_clear_sky": sorted(set(required_clear_sky)), "code_path": None, "code": None}

        prerequisite_models = list(dict.fromkeys([*clear_models, *reference_models]))
        return {"status": "success", "message": "CSD code generated successfully.", "models": request.models, "clear_sky_models": prerequisite_models, "reference_models": reference_models, "clear_sky_plot": clear_sky_plot, "csd_plot": csd_plot, "start": start, "end": end, "required_downloads": {}, "required_clear_sky": [], "code_path": None, "code": code}

    def _run_forecast(self, request: Any, workflow: MasterWorkflowRequest) -> dict[str, Any]:
        """Generate a future forecast from the selected historical series."""
        plot = True if request.plot is None else request.plot

        try:
            code = self.forecast_agent.generate_code(
                models=request.models, all_models=request.all_models, controls=request.controls(),
                forecast_minutes=request.forecast_minutes, plot=plot, components=request.components,
                as_of=request.as_of, preferred_sources=workflow.preferred_sources,
            )
        except Exception as exc:
            return {"status": "failed", "message": str(exc), "models": request.models, "code": None}

        return {
            "status": "success", "message": "Forecast code generated successfully.", "models": request.models,
            "components": request.components or ["ghi"], "forecast_minutes": request.forecast_minutes,
            "horizon": request.horizon, "as_of": request.as_of, "plot": plot, "code_path": None, "code": code,
        }

    def _run_forecast_separation(self, forecast_request: Any, separation_request: Any, workflow: MasterWorkflowRequest) -> dict[str, Any]:
        """Generate one script for prediction and separation on the future grid."""
        forecast_plot = True if forecast_request.plot is None else forecast_request.plot
        separation_plot = True if separation_request.plot is None else separation_request.plot

        try:
            code = self.forecast_agent.generate_with_separation(
                self.separation_agent, forecast_models=forecast_request.models,
                forecast_all_models=forecast_request.all_models, forecast_controls=forecast_request.controls(),
                forecast_minutes=forecast_request.forecast_minutes, components=forecast_request.components,
                as_of=forecast_request.as_of, separation_models=separation_request.models,
                separation_all_models=separation_request.all_models,
                separation_resolution_minutes=separation_request.resolution_minutes,
                separation_ghi_source=separation_request.ghi_source, forecast_plot=forecast_plot,
                separation_plot=separation_plot, separation_start=separation_request.start,
                separation_end=separation_request.end, preferred_sources=workflow.preferred_sources,
            )
        except Exception as exc:
            failed = {"status": "failed", "message": str(exc), "code_path": None, "code": None}
            return {"status": "failed", "message": str(exc), "forecast": failed, "separation": failed}

        forecast_result = {
            "status": "success", "message": "Forecast code generated in the combined workflow.",
            "models": forecast_request.models, "components": list(dict.fromkeys(["ghi", *forecast_request.components])),
            "forecast_minutes": forecast_request.forecast_minutes, "horizon": forecast_request.horizon,
            "as_of": forecast_request.as_of, "plot": forecast_plot, "code_path": None, "code": code,
            "code_block_name": "forecast_separation", "combined_with_separation": True,
        }
        separation_result = {
            "status": "success", "message": "Separation code generated on the forecast time grid.",
            "models": separation_request.models, "ghi_source": separation_request.ghi_source,
            "resolution_minutes": separation_request.resolution_minutes, "plot": separation_plot,
            "start": separation_request.start, "end": separation_request.end, "code_path": None, "code": code,
            "code_block_name": "forecast_separation", "combined_with_forecast": True,
        }
        return {
            "status": "success", "message": "Forecast and separation code generated successfully.",
            "forecast": forecast_result, "separation": separation_result,
        }

    def _run_separation(self, request: Any, workflow: MasterWorkflowRequest) -> dict[str, Any]:
        """Generate irradiance separation code from an already-parsed request."""
        plot = True if request.plot is None else request.plot

        try:
            code = self.separation_agent.generate_code(
                models=request.models,
                all_models=request.all_models,
                resolution_minutes=request.resolution_minutes,
                plot=plot,
                evaluate=request.evaluate,
                metrics=request.metrics,
                start=request.start,
                end=request.end,
                preferred_sources=workflow.preferred_sources,
            )
        except Exception as exc:
            suggestions = {}

            try:
                selected = self.separation_agent.available_models() if request.all_models else request.models

                if selected:
                    suggestions = self.separation_agent.required_downloads(
                        selected,
                        resolution_minutes=request.resolution_minutes,
                        preferred_sources=workflow.preferred_sources,
                    )
            except Exception:
                pass

            return {
                "status": "needs_input" if suggestions else "failed",
                "message": str(exc),
                "models": request.models,
                "resolution_minutes": request.resolution_minutes,
                "required_downloads": suggestions,
                "code_path": None,
                "code": None,
            }

        try:
            prepared = self.separation_agent.prepare(
                models=request.models,
                all_models=request.all_models,
                resolution_minutes=request.resolution_minutes,
                preferred_sources=workflow.preferred_sources,
            )

            runnable = [item["model"] for item in prepared.get("models", [])]
            skipped = [
                {"model": item.get("model"), "reason": item.get("reason", "not runnable")}
                for item in prepared.get("skipped", [])
            ]
        except Exception:
            selected = self.separation_agent.available_models() if request.all_models else request.models
            runnable = [self.separation_agent.resolve_model_name(model) for model in selected]
            skipped = []

        return {
            "status": "success",
            "message": "Separation code generated successfully.",
            "models": runnable,
            "skipped": skipped,
            "ghi_source": request.ghi_source,
            "resolution_minutes": request.resolution_minutes,
            "plot": plot,
            "evaluate": request.evaluate,
            "metrics": request.metrics,
            "start": request.start,
            "end": request.end,
            "required_downloads": {},
            "code_path": None,
            "code": code,
        }

    def _ensure_auxiliary_data(self, workflow: MasterWorkflowRequest, clear_request: Any, csd_request: Any, separation_request: Any) -> list[str]:
        """Acquire requested missing auxiliary inputs before code generation."""
        if not workflow.auto_download_missing_inputs:
            return []

        downloaded = []
        preferred = workflow.preferred_sources

        if clear_request is not None:
            selected = self.clear_sky_agent.available_models() if clear_request.all_models else clear_request.models
            models = [self.clear_sky_agent.resolve_model_name(model) for model in selected]
            suggestions = self.clear_sky_agent.required_downloads(models, preferred_sources=preferred)
            downloaded.extend(self._download_from_suggestions(workflow, suggestions, clear_request.start, clear_request.end))

        if csd_request is not None:
            selected = self.csd_agent.available_models() if csd_request.all_models else csd_request.models
            models = [self.csd_agent.resolve_model_name(model) for model in selected]
            clear_models, reference_models = self._resolve_csd_clear_sky_inputs(csd_request, clear_request)
            suggestions = self.csd_agent.required_downloads(models, clear_sky_models=clear_models or None, reference_models=reference_models or None, preferred_sources=preferred)
            downloaded.extend(self._download_from_suggestions(workflow, suggestions, csd_request.start, csd_request.end))

        if separation_request is not None:
            selected = self.separation_agent.available_models() if separation_request.all_models else separation_request.models
            models = [self.separation_agent.resolve_model_name(model) for model in selected]
            if workflow.forecast_feeds_separation():
                if self.forecast_agent.uses_pressure(models):
                    request = workflow.forecast
                    prepared = self.forecast_agent.prepare(
                        models=request.models, all_models=request.all_models, controls=request.controls(),
                        forecast_minutes=request.forecast_minutes, preferred_sources=preferred,
                        components=request.components, as_of=request.as_of, require_ghi=True,
                    )
                    start, end = self.separation_agent._normalize_period(separation_request.start, separation_request.end)
                    targets = self.forecast_agent.separation_times(prepared, start, end)
                    if self.forecast_agent.pressure_input(targets, preferred.get("pressure")) is None:
                        padding = pd.Timedelta(hours=1)
                        utc_start = (targets.min() - padding).date().isoformat()
                        utc_end = (targets.max() + padding).date().isoformat()
                        downloaded.extend(self._download_from_suggestions(
                            workflow, {"merra2": ["pressure"]}, utc_start, utc_end, utc_dates=True,
                        ))
            else:
                suggestions = self.separation_agent.required_downloads(models, resolution_minutes=separation_request.resolution_minutes, preferred_sources=preferred)
                downloaded.extend(self._download_from_suggestions(workflow, suggestions, separation_request.start, separation_request.end))

        return list(dict.fromkeys(downloaded))

    def _download_from_suggestions(self, workflow: MasterWorkflowRequest, suggestions: dict[str, list[str]], start: str | None, end: str | None, *, utc_dates: bool = False) -> list[str]:
        """Choose and execute an allowed auxiliary download."""
        if not suggestions:
            return []

        requested = (workflow.auxiliary_source or "").strip().lower()

        if requested:
            if requested not in suggestions:
                available = ", ".join(sorted(suggestions))
                raise ValueError(f"The requested auxiliary source {requested!r} cannot provide the currently missing inputs. Available candidates: {available}.")
            source = requested
        elif "merra2" in suggestions:
            source = "merra2"
        else:
            available = ", ".join(sorted(suggestions))
            raise ValueError(f"Automatic auxiliary downloading currently supports MERRA-2 for this workflow. Candidate sources: {available}.")

        if source != "merra2":
            raise ValueError(f"Automatic auxiliary downloading is not yet implemented for {source!r}.")

        return self._download_merra2_auxiliary(workflow, start, end, suggestions.get(source, []), utc_dates=utc_dates)

    def _download_merra2_auxiliary(self, workflow: MasterWorkflowRequest, start: str | None, end: str | None, required_variables: list[str] | None = None, *, utc_dates: bool = False) -> list[str]:
        """Download the auxiliary MERRA-2 inputs without replacing the reference source."""
        reference_source, site, reference = self._reference_identity()

        if not reference:
            raise ValueError("No reference station is available for the auxiliary MERRA-2 download.")

        lat = reference.get("latitude")
        lon = reference.get("longitude")

        if lat is None or lon is None:
            raise ValueError("Station latitude and longitude are required for the auxiliary MERRA-2 download.")

        if not start or not end:
            source_request = reference.get("request", {})
            start = start or source_request.get("start")
            end = end or source_request.get("end")

        if not start or not end:
            raise ValueError("A date range is required for the auxiliary MERRA-2 download.")

        utc_start, utc_end = (start, end) if utc_dates else self.data_agent.utc_period(reference_source, start, end)

        if not utc_dates and self._source_covers_period("merra2", utc_start, utc_end, required_variables):
            return []

        if workflow.shared_output_dir:
            output_dir = Path(workflow.shared_output_dir).expanduser().resolve()
        else:
            current_path = self._current_data_path()
            output_dir = current_path.parent if current_path is not None else Path(OUTPUT_DIR).resolve()

        output_dir.mkdir(parents=True, exist_ok=True)

        save_path = output_dir / f"merra2_{self._slug(site or 'point')}_{self._date_token(utc_start)}_{self._date_token(utc_end)}.csv"

        request = {"source": "merra2", "mode": "point", "start": utc_start, "end": utc_end, "lat": float(lat), "lon": float(lon), "save_path": str(save_path), "quiet": True, "map_variables": True}
        if utc_dates:
            request.update({"collection_names": ["slv"], "variables": ["PS"]})

        result = self.download_agent.run(request, record=False)

        if result.status != "success":
            raise ValueError(f"Automatic MERRA-2 download failed: {result.message or result.error}")

        if utc_dates:
            # Pressure-only files are registered under their own source key so
            # they cannot replace the reference MERRA-2 time series.
            paths = self.data_agent._analysis_paths(result.output_paths, result.mode, result.metadata)
            if not paths:
                raise ValueError("The auxiliary MERRA-2 pressure download produced no analysable CSV.")
            for path in paths:
                self.data_agent.add_file(path, MERRA2_PRESSURE_SOURCE, result.request, result.metadata)
        else:
            self.data_agent.add_download(result)
        self.last_download_paths.extend(path for path in result.output_paths if path not in self.last_download_paths)

        return list(result.output_paths)

    def _source_covers_period(self, source: str, start: str, end: str, required_variables: list[str] | None = None) -> bool:
        """Check whether an attached source already covers the period and required variables."""
        item = self.data_agent.sources.get(source)
        if not item:
            return False

        data = item["data"]

        if required_variables:
            columns = {str(column).strip().lower() for column in data.columns}
            required = {str(variable).strip().lower() for variable in required_variables}
            if not required.issubset(columns):
                return False

        time = pd.to_datetime(data["UTC"], errors="coerce", utc=True).dropna()
        if time.empty:
            return False

        return time.min().date() <= pd.Timestamp(start).date() and time.max().date() >= pd.Timestamp(end).date()

    @staticmethod
    def _resolve_plot(workflow_value: bool | None, local_value: bool | None, default: bool = True) -> bool:
        """Resolve plot preference using workflow, local, then default precedence."""
        if workflow_value is not None:
            return workflow_value
        if local_value is not None:
            return local_value
        return default

    def _resolve_missing_location(self, source: str, text: str) -> dict[str, Any] | None:
        """Resolve coordinates from deterministic metadata first, then use the LLM fallback."""
        source = str(source).strip().lower()
        item = self.data_agent.sources.get(source)

        if not item:
            return None

        if item.get("latitude") is not None and item.get("longitude") is not None:
            return {"source": "existing_metadata", "latitude": item["latitude"], "longitude": item["longitude"], "altitude": item.get("altitude")}

        metadata_location = self._location_from_download_metadata(item.get("metadata", {}))

        if metadata_location:
            item.update(metadata_location)
            item["location_source"] = "download_metadata"
            return {"source": "download_metadata", "latitude": item["latitude"], "longitude": item["longitude"], "altitude": item.get("altitude")}

        site = item.get("site") or item.get("request", {}).get("site")
        if not site:
            return None

        resolved = self.station_resolver.resolve(source, str(site), text)
        if not resolved.resolved:
            return None

        item["latitude"] = resolved.latitude
        item["longitude"] = resolved.longitude

        if resolved.altitude_m is not None:
            item["altitude"] = resolved.altitude_m

        item["location_source"] = "ai"
        item["request"]["lat"] = resolved.latitude
        item["request"]["lon"] = resolved.longitude

        return {"source": "ai", "site": resolved.canonical_site or site, "latitude": resolved.latitude, "longitude": resolved.longitude, "altitude": resolved.altitude_m, "confidence": resolved.confidence}

    @staticmethod
    def _location_from_download_metadata(metadata: dict[str, Any]) -> dict[str, Any] | None:
        """Read coordinates supplied by a downloader when available."""
        if not isinstance(metadata, dict):
            return None

        candidates = [metadata]
        if isinstance(metadata.get("location"), dict):
            candidates.append(metadata["location"])

        for item in candidates:
            lat = item.get("lat", item.get("latitude"))
            lon = item.get("lon", item.get("longitude"))

            if lat is None or lon is None:
                continue

            altitude = item.get("altitude_m", item.get("altitude"))
            return {"latitude": float(lat), "longitude": float(lon), "altitude": None if altitude is None else float(altitude)}

        return None

    def _save_workflow_code(self, workflow: MasterWorkflowRequest, result: dict[str, Any]) -> None:
        """Save every generated application block in one executable Python file."""
        blocks = self._collect_workflow_code_blocks(workflow, result)
        if not blocks:
            return

        code = self._compose_workflow_code(blocks)
        code_path = self._resolve_workflow_code_path(workflow)

        try:
            code_path.parent.mkdir(parents=True, exist_ok=True)
            code_path.write_text(code, encoding="utf-8")
        except OSError as exc:
            raise OSError(f"Unable to save generated workflow code: {exc}") from exc

        self.last_code_path = str(code_path)
        result["code_path"] = str(code_path)
        result["code"] = code

        for stage in ("clear_sky", "csd", "forecast", "separation"):
            application = result.get(stage)
            if application and application.get("status") == "success":
                application["code_path"] = str(code_path)

    @staticmethod
    def _collect_workflow_code_blocks(workflow: MasterWorkflowRequest, result: dict[str, Any]) -> list[tuple[str, str]]:
        """Collect unique code blocks in requested execution order."""
        blocks = []
        seen_code = set()
        used_labels = set()

        for stage in workflow.ordered_applications():
            application = result.get(stage) or {}
            code = application.get("code")
            if not code or code in seen_code:
                continue

            label = application.get("code_block_name") or stage

            base_label = label
            suffix = 2
            while label in used_labels:
                label = f"{base_label}_{suffix}"
                suffix += 1

            blocks.append((label, code))
            seen_code.add(code)
            used_labels.add(label)

        return blocks

    @staticmethod
    def _compose_workflow_code(blocks: list[tuple[str, str]]) -> str:
        """Wrap independent generated blocks in functions to prevent name collisions."""
        if not blocks:
            raise ValueError("No application code is available for workflow composition.")

        lines = ['"""Generated irradpy2 workflow with independently callable application stages."""', ""]
        calls = []

        for label, block in blocks:
            function_name = f"run_{label}"
            lines.extend([f"def {function_name}() -> None:", f'    """Run the {label.replace("_", " ")} stage."""'])
            lines.append(textwrap.indent(block.rstrip(), "    "))
            lines.append("")
            calls.append(f"    {function_name}()")

        lines.extend(["def main() -> None:", '    """Run all requested application stages in order."""', *calls, "", "", 'if __name__ == "__main__":', "    main()", ""])
        code = "\n".join(lines)
        compile(code, "<generated_workflow>", "exec")
        return code

    def _resolve_workflow_code_path(self, workflow: MasterWorkflowRequest) -> Path:
        """Resolve the single output path used by all application stages."""
        return self._resolve_application_code_path(workflow, self._workflow_filename(workflow))

    def _workflow_filename(self, workflow: MasterWorkflowRequest) -> str:
        """Build one descriptive filename for the complete workflow."""
        source, site, source_item = self._reference_identity()
        resolvers = {"clear_sky": self.clear_sky_agent.resolve_model_name, "csd": self.csd_agent.resolve_model_name, "separation": self.separation_agent.resolve_model_name, "forecast": self.forecast_agent.resolve_model_name}
        names = ["workflow"]
        start = end = None

        for stage in workflow.ordered_applications():
            request = getattr(workflow, stage)
            if request.all_models:
                stage_name = f"all_{stage}"
            else:
                models = list(dict.fromkeys(resolvers[stage](model) for model in request.models))
                stage_name = "_".join(models) or stage

            if stage == "csd" and request.reference_models:
                references = list(dict.fromkeys(self.clear_sky_agent.resolve_model_name(model) for model in request.reference_models))
                stage_name += "_ref_" + "_".join(references)
            if stage == "separation" and request.resolution_minutes is not None:
                resolution = float(request.resolution_minutes)
                token = str(int(resolution)) if resolution.is_integer() else str(resolution).replace(".", "p")
                stage_name += f"_{token}min"
            names.append(stage_name)

        if source_item:
            request = source_item.get("request", {})
            start = request.get("start")
            end = request.get("end")

        if not (start or end):
            dates = self.data_agent.available_dates(source)
            if dates:
                start = min(dates).isoformat()
                end = max(dates).isoformat()

        if start or end:
            start, end = start or end, end or start

        return self._filename(source, site, names, start, end)

    def _resolve_application_code_path(self, workflow: MasterWorkflowRequest, filename: str) -> Path:
        if workflow.code_path:
            path = Path(workflow.code_path).expanduser()
            if path.suffix.lower() != ".py":
                path = path / filename
            return path.resolve()

        if workflow.shared_output_dir:
            return Path(workflow.shared_output_dir).expanduser().resolve() / filename

        if workflow.code_same_folder_as_download:
            data_path = self._current_data_path()
            if data_path is not None:
                return data_path.parent / filename

        return Path(OUTPUT_DIR).expanduser().resolve() / filename

    def _filename(self, source: str, site: str, names: list[str], start: str | None, end: str | None) -> str:
        parts = [self._slug(source), self._slug(site)] + [self._slug(name) for name in names if name]

        if start and end:
            start_token = self._date_token(start)
            end_token = self._date_token(end)
            parts.append(start_token if start_token == end_token else f"{start_token}_{end_token}")

        return "_".join(part for part in parts if part) + ".py"

    def _reference_identity(self) -> tuple[str, str, dict[str, Any] | None]:
        """Return source, site, and metadata for the current reference data."""
        for source in GROUND_PRIORITY:
            if source in self.data_agent.sources:
                item = self.data_agent.sources[source]
                return source, str(item.get("site") or "point"), item

        if self.data_agent.sources:
            source = next(iter(self.data_agent.sources))
            item = self.data_agent.sources[source]
            return source, str(item.get("site") or "point"), item

        return "data", "point", None

    def _current_data_path(self) -> Path | None:
        """Return the most recent data file used in the current session."""
        if self.last_download_paths:
            return Path(self.last_download_paths[-1]).expanduser().resolve()

        if self.data_agent.sources:
            source = next(reversed(self.data_agent.sources.values()))
            return Path(source["path"]).expanduser().resolve()

        latest = self.data_agent.workspace.get_latest_download()

        if latest and latest.get("output_paths"):
            return Path(latest["output_paths"][-1]).expanduser().resolve()

        return None

    @staticmethod
    def _success_message(result: dict[str, Any]) -> str:
        """Build a compact completion message."""
        messages = []

        downloads = result.get("downloads") or ([] if not result.get("download") else [result["download"]])

        for download in downloads:
            paths = download.get("output_paths", [])
            if paths:
                messages.append("Download completed: " + ", ".join(paths))

            location = download.get("location", {})
            if location.get("source") == "ai":
                messages.append(f"Station location resolved by AI: {location['latitude']}, {location['longitude']} (confidence: {location.get('confidence', 'unknown')}).")

        auxiliary = result.get("auxiliary_downloads") or []
        if auxiliary:
            messages.append("Auxiliary download completed: " + ", ".join(auxiliary))

        code_path = result.get("code_path")
        if code_path:
            messages.append(f"Workflow code saved to: {code_path}")

        return "\n".join(messages) if messages else "Request completed."

    @staticmethod
    def _date_token(value: str) -> str:
        digits = re.sub(r"\D", "", str(value))
        return digits[:8]

    @staticmethod
    def _slug(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", "_", str(value).lower()).strip("_")

    @staticmethod
    def _failed(message: str) -> dict[str, Any]:
        """Return a standard failed result."""
        return {"status": "failed", "message": message, "actions": [], "input_files": [], "download": None, "downloads": [], "auxiliary_downloads": [], "clear_sky": None, "csd": None, "forecast": None, "separation": None, "code_path": None, "code": None}
