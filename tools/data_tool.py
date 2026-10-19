"""Shared data-processing tools for meteorological application agents."""

from __future__ import annotations

from typing import Any

import pandas as pd


def resolve_time_resolution(current_minutes: float, supported: set[int] | None = None, requested_minutes: float | None = None) -> dict[str, Any]:
    """Resolve the temporal resolution used by one model."""
    if current_minutes is None or float(current_minutes) <= 0:
        return {"status": "unsupported", "action": None, "source_minutes": current_minutes, "target_minutes": None, "requested": requested_minutes is not None, "reason": "Input time resolution could not be determined."}

    current = float(current_minutes)
    supported_values = sorted(float(value) for value in supported) if supported else []

    if requested_minutes is not None:
        target = float(requested_minutes)

        if target <= 0:
            return {"status": "unsupported", "action": None, "source_minutes": current, "target_minutes": target, "requested": True, "reason": "Requested time resolution must be greater than zero."}

        if target < current:
            return {"status": "unsupported", "action": None, "source_minutes": current, "target_minutes": target, "requested": True, "reason": f"Requested resolution {target:g} min is finer than the input resolution {current:g} min and would require upsampling."}

        if supported_values and target not in supported_values:
            allowed = ", ".join(f"{value:g}" for value in supported_values)
            return {"status": "unsupported", "action": None, "source_minutes": current, "target_minutes": target, "requested": True, "reason": f"Requested resolution {target:g} min is not supported by this model. Supported values: {allowed} min."}

        action = "direct" if target == current else "resample"
        return {"status": "ready", "action": action, "source_minutes": current, "target_minutes": target, "requested": True, "reason": None}

    if not supported_values or current in supported_values:
        return {"status": "ready", "action": "direct", "source_minutes": current, "target_minutes": current, "requested": False, "reason": None}

    candidates = [value for value in supported_values if value > current]

    if candidates:
        target = min(candidates)
        return {"status": "ready", "action": "resample", "source_minutes": current, "target_minutes": target, "requested": False, "reason": None}

    allowed = ", ".join(f"{value:g}" for value in supported_values)
    return {"status": "unsupported", "action": None, "source_minutes": current, "target_minutes": None, "requested": False, "reason": f"Input resolution is {current:g} min and the model only supports finer resolutions: {allowed} min. Automatic upsampling is not allowed."}


def resample_timeseries(data: pd.DataFrame, time_col: str, target_minutes: float, columns: list[str] | None = None, methods: dict[str, str] | None = None) -> pd.DataFrame:
    """Downsample a time series while preserving the original DataFrame."""
    frame = data.copy()
    frame[time_col] = pd.to_datetime(frame[time_col], errors="coerce", utc=True).dt.tz_convert(None)
    frame = frame.dropna(subset=[time_col]).sort_values(time_col)

    if columns is None:
        columns = [column for column in frame.columns if column != time_col and pd.api.types.is_numeric_dtype(frame[column])]
    else:
        columns = [column for column in columns if column in frame.columns]

    if not columns:
        raise ValueError("No numeric columns are available for resampling.")

    methods = dict(methods or {})
    aggregation = {column: methods.get(column, "mean") for column in columns}
    frequency = pd.to_timedelta(float(target_minutes), unit="min")

    result = frame.set_index(time_col)[columns].resample(frequency).agg(aggregation)
    result = result.dropna(how="all").reset_index()
    return result