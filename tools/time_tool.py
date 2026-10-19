"""Time handling for downloaded meteorological data."""

from __future__ import annotations

import re
import numpy as np
import pandas as pd

UTC_NAMES = ("UTC", "UTC_time", "UTC_Time", "utc", "utc_time", "utc_datetime", "datetime_utc", "timestamp_utc", "time_utc")
LOCAL_NAMES = ("local_time", "Local_Time", "Local_time", "local_datetime", "local_timestamp", "local_date_time", "time_local", "datetime_local")
OFFSET_NAMES = ("utc_offset", "UTC_Offset", "UTC_offset", "utcOffset", "utc_offset_hours", "utc_offset_minutes", "timezone_offset", "gmt_offset")


def _name(value):
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def _find(data, names):
    for name in names:
        if name in data.columns:
            return name
    columns = {_name(column): column for column in data.columns}
    for name in names:
        if _name(name) in columns:
            return columns[_name(name)]
    return None


def parse_utc_offset(value):
    if pd.isna(value):
        return np.nan
    if isinstance(value, pd.Timedelta):
        return value.total_seconds() / 60
    if isinstance(value, (int, float, np.integer, np.floating)):
        value = float(value)
        return value * 60 if abs(value) <= 24 else value
    text = str(value).strip().upper().replace("UTC", "").replace("GMT", "").replace("−", "-")
    try:
        value = float(text)
        return value * 60 if abs(value) <= 24 else value
    except ValueError:
        pass
    match = re.fullmatch(r"([+-]?)(\d{1,2})(?::?(\d{2}))?(?::\d{2})?", text)
    if not match:
        return np.nan
    sign = -1 if match.group(1) == "-" else 1
    return float(sign * (int(match.group(2)) * 60 + int(match.group(3) or 0)))


def detect_time_columns(data, primary_time_col=None):
    utc_col = _find(data, UTC_NAMES)
    local_col = _find(data, LOCAL_NAMES)
    offset_col = _find(data, OFFSET_NAMES)
    if utc_col is None and primary_time_col in data.columns:
        utc_col = primary_time_col
    return utc_col, local_col, offset_col


def resolve_time_data(data, primary_time_col=None):
    data = data.copy()
    utc_col, local_col, offset_col = detect_time_columns(data, primary_time_col)
    if not utc_col:
        raise ValueError("No usable UTC time column was found.")

    utc = pd.to_datetime(data[utc_col], errors="coerce", utc=True).dt.tz_convert(None)
    local = pd.to_datetime(data[local_col], errors="coerce") if local_col else None
    offset = data[offset_col].map(parse_utc_offset) if offset_col else None

    if local is not None:
        try:
            if local.dt.tz is not None:
                local = local.dt.tz_localize(None)
        except (AttributeError, TypeError):
            pass
        derived = (local - utc).dt.total_seconds() / 60
        mismatch = int((((derived - offset).abs() > 1) & derived.notna() & offset.notna()).sum()) if offset is not None else 0
        effective = derived.fillna(offset) if offset is not None else derived
        if offset is not None:
            local = local.fillna(utc + pd.to_timedelta(offset, unit="m"))
        time_basis = "local"
        time_source = "local_and_offset" if offset is not None and offset.notna().any() else "local_column"
    elif offset is not None and offset.notna().any():
        local = utc + pd.to_timedelta(offset, unit="m")
        effective = offset
        mismatch = 0
        time_basis = "local"
        time_source = "offset_derived_local"
    else:
        local = None
        effective = pd.Series(0.0, index=data.index)
        mismatch = 0
        time_basis = "utc"
        time_source = "utc_only"

    data["UTC"] = utc
    if local is not None:
        data["local_time"] = local
    data["utc_offset_minutes"] = pd.to_numeric(effective, errors="coerce")
    offsets = sorted(float(value) for value in data["utc_offset_minutes"].dropna().round(6).unique())
    info = {"local_time_col": local_col, "utc_offset_col": offset_col, "time_basis": time_basis, "time_basis_source": time_source, "utc_offset_values_minutes": offsets, "offset_mismatch_count": mismatch}
    return data, info


def time_dates(data, time_basis):
    column = "local_time" if time_basis == "local" else "UTC"
    time = pd.to_datetime(data[column], errors="coerce").dropna()
    return sorted(set(time.dt.date))


def local_utc_period(data, start, end):
    basis = "local_time" if "local_time" in data.columns else "UTC"
    selected_time = pd.to_datetime(data[basis], errors="coerce")
    utc = pd.to_datetime(data["UTC"], errors="coerce", utc=True).dt.tz_convert(None)
    period_start = pd.Timestamp(start)
    period_end = pd.Timestamp(end) + pd.Timedelta(days=1)
    selected = utc[(selected_time >= period_start) & (selected_time < period_end)].dropna()
    if selected.empty:
        raise ValueError(f"No data are available for {start} to {end}.")
    return selected.min().strftime("%Y-%m-%d"), selected.max().strftime("%Y-%m-%d")