"""Clear-sky application agent for irradpy2."""

from __future__ import annotations

import difflib
import inspect
import re
from typing import Any

import pandas as pd
import irradpy2.clear_sky as clear_sky

from agents.data_agent import DataAgent
from catalogs.clear_sky_catalog import MODEL_ALIASES, MODEL_LABELS
from generators.clear_sky_code_generator import ClearSkyCodeGenerator

class ClearSkyAgent:
    """Resolve clear-sky models, inspect data requirements, and generate code."""

    def __init__(self, data_agent: DataAgent | None = None,
                 code_generator: ClearSkyCodeGenerator | None = None) -> None:
        self.data_agent = data_agent or DataAgent()
        self.code_generator = code_generator or ClearSkyCodeGenerator()

    @staticmethod
    def available_models() -> list[str]:
        """Return clear-sky functions exported by irradpy2."""
        names = getattr(clear_sky, "__all__", None)

        if names:
            return [name for name in names if hasattr(clear_sky, name)]

        return [name for name, value in inspect.getmembers(clear_sky, inspect.isfunction) if not name.startswith("_")]

    def model_summary(self) -> list[dict[str, Any]]:
        """Return model names, labels, parameters, and TL2 support state."""
        summary = []

        for model in self.available_models():
            parameters = list(inspect.signature(getattr(clear_sky, model)).parameters)
            summary.append({
                "model": model,
                "label": MODEL_LABELS.get(model, model),
                "parameters": parameters,
                "supported": "TL2_series" not in parameters,
            })

        return summary

    def resolve_model_name(self, name: str) -> str:
        """Resolve function names, full labels, and common aliases."""
        requested = str(name).strip()

        if not requested:
            raise ValueError("Clear-sky model name cannot be empty.")

        models = self.available_models()

        if requested in models:
            return requested

        lookup = {self._normalize(model): model for model in models}
        lookup.update({self._normalize(label): model for model, label in MODEL_LABELS.items() if model in models})
        lookup.update({self._normalize(alias): target for alias, target in MODEL_ALIASES.items() if target in models})

        normalized = self._normalize(requested)

        if normalized in lookup:
            return lookup[normalized]

        matches = difflib.get_close_matches(normalized, list(lookup), n=5, cutoff=0.55)
        suggestions = list(dict.fromkeys(lookup[item] for item in matches))
        suffix = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""

        raise ValueError(f"Unknown clear-sky model: {requested!r}.{suffix}")



    def prepare(
        self,
        models: list[str] | None = None,
        all_models: bool = False,
        preferred_sources: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Resolve models and obtain data plans from DataAgent."""
        self._ensure_data()

        selected = self.available_models() if all_models else list(models or [])

        if not selected:
            raise ValueError("Please select at least one clear-sky model.")

        resolved = []

        for name in selected:
            model = self.resolve_model_name(name)

            if model not in resolved:
                resolved.append(model)

        ready_models, missing_models, skipped_models = [], [], []

        for model in resolved:
            plan = self.data_agent.plan_model("clear_sky", model, preferred_sources=preferred_sources)
            item = {"model": model, "label": MODEL_LABELS.get(model, model), "plan": plan}

            if plan.get("ignored"):
                item["reason"] = f"Ignored input: {', '.join(plan['ignored'])}"
                skipped_models.append(item)
            elif plan.get("missing"):
                item["reason"] = self._missing_message(plan)
                missing_models.append(item)
            else:
                ready_models.append(item)

        reference = None

        for group in (ready_models, missing_models, skipped_models):
            if group:
                reference = group[0]["plan"].get("reference_source")
                break

        return {
            "ready": bool(ready_models) and not missing_models,
            "reference_source": reference,
            "models": ready_models,
            "missing": missing_models,
            "skipped": skipped_models,
        }

    def required_downloads(
        self,
        models: list[str],
        preferred_sources: dict[str, str] | None = None,
    ) -> dict[str, list[str]]:
        """Summarize candidate download sources for currently missing inputs."""
        prepared = self.prepare(models=models, preferred_sources=preferred_sources)
        suggestions: dict[str, list[str]] = {}

        for item in prepared["missing"]:
            for parameter in item["plan"].get("missing", []):
                input_plan = item["plan"]["inputs"].get(parameter, {})
                variable = input_plan.get("variable", parameter)

                for source in input_plan.get("suggested_sources", []):
                    if source in {"download_request", "stations.csv", "clear_sky_result"}:
                        continue

                    suggestions.setdefault(source, [])

                    if variable not in suggestions[source]:
                        suggestions[source].append(variable)

        return suggestions

    def generate_code(
        self,
        models: list[str] | None = None,
        all_models: bool = False,
        plot: bool = True,
        start: str | None = None,
        end: str | None = None,
        preferred_sources: dict[str, str] | None = None,
    ) -> str:
        """Generate a clear-sky script for the requested application period."""
        prepared = self.prepare(models=models, all_models=all_models, preferred_sources=preferred_sources)

        if prepared["missing"]:
            details = " | ".join(f"{item['model']}: {item['reason']}" for item in prepared["missing"])
            raise ValueError(f"Required clear-sky inputs are not available. {details}")

        if not prepared["models"]:
            skipped = ", ".join(item["model"] for item in prepared["skipped"])
            message = f" No runnable model remains; skipped: {skipped}." if skipped else ""
            raise ValueError("No runnable clear-sky model is available." + message)

        start, end = self._normalize_period(start, end)
        self._validate_period(prepared["reference_source"], start, end)

        return self.code_generator.generate(
            prepared,
            self.data_agent.sources,
            plot=plot,
            start=start,
            end=end,
        )


    def _ensure_data(self) -> None:
        """Load the latest successful download when no source is attached."""
        if not self.data_agent.sources:
            self.data_agent.add_latest_download()

    def _validate_period(self, reference: str | None, start: str | None, end: str | None) -> None:
        """Ensure the requested application period exists in the reference data."""
        if not start or not end or not reference or reference not in self.data_agent.sources:
            return

        source = self.data_agent.sources[reference]
        time = pd.to_datetime(source["data"][source["time_col"]], errors="coerce", utc=True).dropna()

        if time.empty:
            raise ValueError(f"No valid timestamps were found in the {reference} data.")

        available_start = time.min().date()
        available_end = time.max().date()
        requested_start = pd.Timestamp(start).date()
        requested_end = pd.Timestamp(end).date()

        if requested_start < available_start or requested_end > available_end:
            raise ValueError(
                f"The requested clear-sky period {start} to {end} is outside the downloaded data range "
                f"{available_start.isoformat()} to {available_end.isoformat()}."
            )

    @staticmethod
    def _normalize_period(start: str | None, end: str | None) -> tuple[str | None, str | None]:
        if not start and not end:
            return None, None

        start = start or end
        end = end or start

        start_date = pd.Timestamp(start).date()
        end_date = pd.Timestamp(end).date()

        if end_date < start_date:
            raise ValueError("The clear-sky end date cannot be earlier than the start date.")

        return start_date.isoformat(), end_date.isoformat()

    @staticmethod
    def _normalize(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", str(value).lower())

    @staticmethod
    def _missing_message(plan: dict[str, Any]) -> str:
        parts = []

        for parameter in plan.get("missing", []):
            item = plan["inputs"].get(parameter, {})
            sources = item.get("suggested_sources", [])

            if sources:
                parts.append(f"{parameter} (try {', '.join(sources)})")
            else:
                parts.append(parameter)

        return "Missing " + ", ".join(parts)