"""Clear-sky detection application agent for irradpy2."""

from __future__ import annotations

import difflib
import inspect
import re
from typing import Any

import pandas as pd
import irradpy2.csd as csd

from agents.clear_sky_agent import ClearSkyAgent
from agents.data_agent import DataAgent
from catalogs.clear_sky_catalog import SINGLE_GHI_MODELS
from catalogs.csd_catalog import CLEAR_SKY_VARIABLES, MODEL_ALIASES, MODEL_LABELS
from generators.csd_code_generator import CSDCodeGenerator


class CSDAgent:
    """Resolve CSD models, inspect prerequisites, and generate standalone code."""

    def __init__(self, data_agent: DataAgent | None = None, clear_sky_agent: ClearSkyAgent | None = None,
                 code_generator: CSDCodeGenerator | None = None) -> None:
        self.data_agent = data_agent or DataAgent()
        self.clear_sky_agent = clear_sky_agent or ClearSkyAgent(data_agent=self.data_agent)
        self.code_generator = code_generator or CSDCodeGenerator()

    @staticmethod
    def available_models() -> list[str]:
        """Return CSD functions exported by irradpy2."""
        names = getattr(csd, "__all__", None)

        if names:
            return [name for name in names if hasattr(csd, name)]

        return [name for name, value in inspect.getmembers(csd, inspect.isfunction) if not name.startswith("_")]

    def model_summary(self) -> list[dict[str, Any]]:
        """Return names, labels, and actual function parameters."""
        return [{
            "model": model,
            "label": MODEL_LABELS.get(model, model),
            "parameters": list(inspect.signature(getattr(csd, model)).parameters),
        } for model in self.available_models()]

    def resolve_model_name(self, name: str) -> str:
        """Resolve function names, labels, and common aliases."""
        requested = str(name).strip()

        if not requested:
            raise ValueError("CSD model name cannot be empty.")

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

        raise ValueError(f"Unknown CSD model: {requested!r}.{suffix}")

    def prepare(self, models=None, all_models=False, clear_sky_models=None, reference_models=None,
                preferred_sources=None):
        self._ensure_data()
        selected = self.available_models() if all_models else list(models or [])

        if not selected:
            raise ValueError("Please select at least one CSD model.")

        resolved = []
        for name in selected:
            model = self.resolve_model_name(name)
            if model not in resolved:
                resolved.append(model)

        resolved_clear = []
        resolved_reference = []

        for name in clear_sky_models or []:
            model = self.clear_sky_agent.resolve_model_name(name)
            if model not in resolved_clear:
                resolved_clear.append(model)

        for name in reference_models or []:
            model = self.clear_sky_agent.resolve_model_name(name)
            if model not in resolved_reference:
                resolved_reference.append(model)
            if model not in resolved_clear:
                resolved_clear.append(model)

        clear_prepared = None
        if resolved_clear:
            clear_prepared = self.clear_sky_agent.prepare(models=resolved_clear, preferred_sources=preferred_sources)

            if clear_prepared["missing"]:
                details = " | ".join(f"{item['model']}: {item['reason']}" for item in clear_prepared["missing"])
                raise ValueError(f"Required clear-sky inputs are not available. {details}")

            if not clear_prepared["models"]:
                skipped = ", ".join(item["model"] for item in clear_prepared["skipped"])
                raise ValueError(f"No runnable clear-sky prerequisite is available. Skipped: {skipped}")

        ready_models = []
        missing_models = []

        for model in resolved:
            plan = self.data_agent.plan_model("csd", model, preferred_sources=preferred_sources)
            required_clear = {item.get("variable") for item in plan["inputs"].values() if
                              item.get("variable") in CLEAR_SKY_VARIABLES}
            non_clear_missing = [parameter for parameter in plan["missing"] if
                                 plan["inputs"].get(parameter, {}).get("variable") not in CLEAR_SKY_VARIABLES]

            producers = [None]
            reason = None

            if required_clear and resolved_clear:
                producer_pool = resolved_reference or resolved_clear
                producers = [producer for producer in producer_pool if
                             self._producer_supports(producer, required_clear)]

                if not producers:
                    reason = f"Selected clear-sky models do not provide: {', '.join(sorted(required_clear))}"

            elif required_clear:
                missing_clear = [parameter for parameter in plan["missing"] if
                                 plan["inputs"].get(parameter, {}).get("variable") in CLEAR_SKY_VARIABLES]

                if missing_clear:
                    reason = f"Clear-sky reference required: {', '.join(missing_clear)}"

            item = {"model": model, "label": MODEL_LABELS.get(model, model), "plan": plan, "producers": producers,
                    "required_clear_sky": sorted(required_clear)}

            if non_clear_missing:
                item["reason"] = self._missing_message(plan, include_clear=False)
                missing_models.append(item)
            elif reason:
                item["reason"] = reason
                missing_models.append(item)
            else:
                ready_models.append(item)

        reference = None
        for group in (ready_models, missing_models):
            if group:
                reference = group[0]["plan"].get("reference_source")
                break

        return {"ready": bool(ready_models) and not missing_models, "reference_source": reference,
                "models": ready_models, "missing": missing_models, "clear_sky": clear_prepared,
                "clear_sky_models": resolved_clear, "reference_models": resolved_reference}

    def required_downloads(self, models, clear_sky_models=None, reference_models=None, preferred_sources=None):
        """Summarize downloadable sources for non-clear-sky missing inputs."""
        prepared = self.prepare(models=models, clear_sky_models=clear_sky_models, reference_models=reference_models, preferred_sources=preferred_sources)
        suggestions: dict[str, list[str]] = {}

        for item in prepared["missing"]:
            for parameter in item["plan"].get("missing", []):
                input_plan = item["plan"]["inputs"].get(parameter, {})
                variable = input_plan.get("variable", parameter)

                if variable in CLEAR_SKY_VARIABLES:
                    continue

                for source in input_plan.get("suggested_sources", []):
                    if source in {"download_request", "stations.csv", "clear_sky_result"}:
                        continue

                    suggestions.setdefault(source, [])

                    if variable not in suggestions[source]:
                        suggestions[source].append(variable)

        return suggestions

    def generate_code(self, models=None, all_models=False, clear_sky_models=None, reference_models=None,
                      clear_sky_plot=True, csd_plot=True, start=None, end=None, preferred_sources=None):
        """Generate one standalone script containing prerequisites and CSD calls."""
        prepared = self.prepare(models=models, all_models=all_models, clear_sky_models=clear_sky_models,
                                reference_models=reference_models, preferred_sources=preferred_sources)

        if prepared["missing"]:
            details = " | ".join(f"{item['model']}: {item['reason']}" for item in prepared["missing"])
            raise ValueError(f"Required CSD inputs are not available. {details}")

        if not prepared["models"]:
            raise ValueError("No runnable CSD model is available.")

        start, end = self._normalize_period(start, end)
        self._validate_period(prepared["reference_source"], start, end)

        return self.code_generator.generate(
            prepared,
            self.data_agent.sources,
            clear_sky_plot=clear_sky_plot,
            csd_plot=csd_plot,
            start=start,
            end=end,
        )


    def _ensure_data(self) -> None:
        if not self.data_agent.sources:
            self.data_agent.add_latest_download()

    def _validate_period(self, reference: str | None, start: str | None, end: str | None) -> None:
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
            raise ValueError(f"The requested CSD period {start} to {end} is outside the downloaded data range {available_start.isoformat()} to {available_end.isoformat()}.")

    @staticmethod
    def _normalize_period(start: str | None, end: str | None) -> tuple[str | None, str | None]:
        if not start and not end:
            return None, None

        start = start or end
        end = end or start

        start_date = pd.Timestamp(start).date()
        end_date = pd.Timestamp(end).date()

        if end_date < start_date:
            raise ValueError("The CSD end date cannot be earlier than the start date.")

        return start_date.isoformat(), end_date.isoformat()

    @staticmethod
    def _producer_supports(model: str, required: set[str]) -> bool:
        available = {"ghi_clear"} if model in SINGLE_GHI_MODELS else {"ghi_clear", "dni_clear", "dhi_clear"}
        return required.issubset(available)

    @staticmethod
    def _missing_message(plan: dict[str, Any], include_clear: bool = True) -> str:
        missing = []

        for parameter in plan.get("missing", []):
            variable = plan["inputs"].get(parameter, {}).get("variable")

            if not include_clear and variable in CLEAR_SKY_VARIABLES:
                continue

            missing.append(parameter)

        return f"Missing inputs: {', '.join(missing)}" if missing else "Missing required inputs."

    @staticmethod
    def _normalize(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", str(value).lower())