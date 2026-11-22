"""Irradiance separation agent."""

from __future__ import annotations

import difflib
import inspect
import re
from typing import Any

import pandas as pd
import irradpy2.separation as separation

from agents.data_agent import DataAgent
from catalogs.separation_catalog import MODEL_ALIASES, MODEL_LABELS, SUPPORTED_AVERAGING_PERIODS
from generators.separation_code_generator import SeparationCodeGenerator
from tools import resolve_time_resolution


class SeparationAgent:
    """Resolve separation models, prepare data requirements, and generate code."""

    def __init__(self, data_agent: DataAgent | None = None, code_generator: SeparationCodeGenerator | None = None) -> None:
        self.data_agent = data_agent or DataAgent()
        self.code_generator = code_generator or SeparationCodeGenerator()

    @staticmethod
    def available_models() -> list[str]:
        names = getattr(separation, "__all__", None)

        if names:
            return [name for name in names if hasattr(separation, name)]

        return [name for name, value in inspect.getmembers(separation, inspect.isfunction) if not name.startswith("_")]

    def model_summary(self) -> list[dict[str, Any]]:
        result = []

        for model in self.available_models():
            func = getattr(separation, model)
            result.append({
                "model": model,
                "label": MODEL_LABELS.get(model, model),
                "parameters": list(inspect.signature(func).parameters),
                "supported_resolutions": sorted(SUPPORTED_AVERAGING_PERIODS.get(model, [])),
            })

        return result

    def resolve_model_name(self, name: str) -> str:
        requested = str(name).strip()

        if not requested:
            raise ValueError("Separation model name cannot be empty.")

        models = self.available_models()

        if requested in models:
            return requested

        lookup = {self._normalize(model): model for model in models}
        lookup.update({self._normalize(label): model for model, label in MODEL_LABELS.items() if model in models})
        lookup.update({self._normalize(alias): model for alias, model in MODEL_ALIASES.items() if model in models})

        key = self._normalize(requested)

        if key in lookup:
            return lookup[key]

        matches = difflib.get_close_matches(key, list(lookup), n=3, cutoff=0.5)
        suggestions = list(dict.fromkeys(lookup[item] for item in matches))

        if suggestions:
            raise ValueError(f"Unknown separation model: {requested}. Did you mean: {', '.join(suggestions)}?")

        raise ValueError(f"Unknown separation model: {requested}")

    def prepare(self, models: list[str] | None = None, all_models: bool = False, resolution_minutes: float | None = None, preferred_sources: dict[str, str] | None = None, *, source_resolution: float | None = None) -> dict[str, Any]:
        self._ensure_data()
        selected = self.available_models() if all_models else list(models or [])

        if not selected:
            raise ValueError("Please specify at least one separation model.")

        resolved = []

        for model in selected:
            name = self.resolve_model_name(model)

            if name not in resolved:
                resolved.append(name)

        ready = []
        missing = []
        skipped = []

        reference_source = self.data_agent.reference_source()
        if source_resolution is None:
            source_resolution = self.data_agent.sources.get(reference_source, {}).get("frequency_minutes")

        for model in resolved:
            plan = self.data_agent.plan_model("separation", model, preferred_sources=preferred_sources)
            item = {"model": model, "label": MODEL_LABELS.get(model, model), "plan": plan}

            if plan.get("missing") or plan.get("ignored"):
                item["reason"] = self._missing_message(plan)
                missing.append(item)
                continue

            resolution = resolve_time_resolution(source_resolution, supported=SUPPORTED_AVERAGING_PERIODS.get(model), requested_minutes=resolution_minutes)
            item["resolution"] = resolution

            if resolution["status"] != "ready":
                item["reason"] = resolution["reason"]
                skipped.append(item)
                continue

            target = self._clean_number(resolution["target_minutes"])

            if "averaging_period" in plan.get("controls", {}):
                plan["controls"]["averaging_period"] = target

            if resolution["action"] == "resample":
                plan["operations"].append({
                    "action": "resample",
                    "from_minutes": self._clean_number(resolution["source_minutes"]),
                    "to_minutes": target,
                    "function": "tools.data_tool.resample_timeseries",
                    "method": "mean",
                })

            ready.append(item)

        return {
            "ready": bool(ready) and not missing,
            "reference_source": reference_source,
            "source_resolution": self._clean_number(source_resolution),
            "requested_resolution": self._clean_number(resolution_minutes),
            "models": ready,
            "missing": missing,
            "skipped": skipped,
        }

    def required_downloads(self, models: list[str] | None = None, all_models: bool = False, resolution_minutes: float | None = None, preferred_sources: dict[str, str] | None = None) -> dict[str, list[str]]:
        prepared = self.prepare(models=models, all_models=all_models, resolution_minutes=resolution_minutes, preferred_sources=preferred_sources)
        result: dict[str, list[str]] = {}

        for item in prepared["missing"]:
            for parameter in item["plan"].get("missing", []):
                info = item["plan"].get("inputs", {}).get(parameter, {})
                variable = info.get("variable", parameter)

                for source in info.get("suggested_sources", []):
                    if source in {"stations.csv", "download_request", "clear_sky_result"}:
                        continue

                    result.setdefault(source, [])

                    if variable not in result[source]:
                        result[source].append(variable)

        return result

    def generate_code(self, models: list[str] | None = None, all_models: bool = False,
                      resolution_minutes: float | None = None, plot: bool = True, evaluate: bool | None = None,
                      metrics: list[str] | None = None, start: str | None = None, end: str | None = None,
                      preferred_sources: dict[str, str] | None = None) -> str:
        prepared = self.prepare(models=models, all_models=all_models, resolution_minutes=resolution_minutes,
                                preferred_sources=preferred_sources)

        if prepared["missing"]:
            details = " | ".join(f"{item['model']}: {item['reason']}" for item in prepared["missing"])
            raise ValueError(f"Required separation inputs are not available. {details}")

        if not prepared["models"]:
            details = " | ".join(f"{item['model']}: {item['reason']}" for item in prepared["skipped"])
            raise ValueError("No runnable separation model is available." + (f" {details}" if details else ""))

        start, end = self._normalize_period(start, end)
        self._validate_period(prepared["reference_source"], start, end)

        return self.code_generator.generate(
            prepared,
            self.data_agent.sources,
            plot=plot,
            evaluate=evaluate,
            metrics=metrics or [],
            start=start,
            end=end,
        )

    def _ensure_data(self) -> None:
        if not self.data_agent.sources:
            self.data_agent.add_latest_download()

    def _validate_period(self, reference: str | None, start: str | None, end: str | None) -> None:
        if not start or not end or not reference:
            return

        dates = self.data_agent.available_dates(reference)

        if not dates:
            raise ValueError(f"No valid timestamps were found in the {reference} data.")

        requested_start = pd.Timestamp(start).date()
        requested_end = pd.Timestamp(end).date()

        if requested_start < min(dates) or requested_end > max(dates):
            raise ValueError(f"The requested separation period {start} to {end} is outside the available data range {min(dates).isoformat()} to {max(dates).isoformat()}.")

    @staticmethod
    def _normalize_period(start: str | None, end: str | None) -> tuple[str | None, str | None]:
        if not start and not end:
            return None, None

        start = start or end
        end = end or start

        start_date = pd.Timestamp(start).date()
        end_date = pd.Timestamp(end).date()

        if end_date < start_date:
            raise ValueError("The separation end date cannot be earlier than the start date.")

        return start_date.isoformat(), end_date.isoformat()

    @staticmethod
    def _missing_message(plan: dict[str, Any]) -> str:
        values = list(plan.get("missing", [])) + list(plan.get("ignored", []))
        return "Missing inputs: " + ", ".join(values) if values else "Missing required inputs."

    @staticmethod
    def _clean_number(value):
        if value is None:
            return None

        value = float(value)
        return int(value) if value.is_integer() else value

    @staticmethod
    def _normalize(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", str(value).lower())
