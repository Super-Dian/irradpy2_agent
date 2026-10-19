"""Download capability catalog for irradpy2 1.0.3."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from core.exceptions import UnsupportedModeError, UnsupportedSourceError


SOURCE_ALIASES = {
    "bsrn": "bsrn",
    "midc": "midc",
    "sauran": "sauran",
    "solrad": "solrad",
    "srml": "srml",
    "surfrad": "surfrad",
    "merra2": "merra2",
    "merra-2": "merra2",
    "merra_2": "merra2",
    "era5": "era5",
    "era-5": "era5",
    "era_5": "era5",
    "cams": "cams",
}


DOWNLOAD_CATALOG: dict[str, dict[str, Any]] = {
    "bsrn": {
        "display_name": "BSRN",
        "category": "ground",
        "tool_name": "download_bsrn_tool",
        "required_parameters": ["site", "start", "end"],
        "optional_parameters": ["save_path"],
        "required_credentials": ["username", "password"],
        "allowed_extra_arguments": [],
        "description": "BSRN ground-based solar radiation observations.",
    },
    "midc": {
        "display_name": "MIDC",
        "category": "ground",
        "tool_name": "download_midc_tool",
        "required_parameters": ["site", "start", "end"],
        "optional_parameters": ["save_path"],
        "required_credentials": [],
        "allowed_extra_arguments": [],
        "description": "NREL MIDC solar and meteorological observations.",
    },
    "sauran": {
        "display_name": "SAURAN",
        "category": "ground",
        "tool_name": "download_sauran_tool",
        "required_parameters": ["site", "start", "end"],
        "optional_parameters": ["save_path"],
        "required_credentials": [],
        "allowed_extra_arguments": [],
        "description": "SAURAN ground-based solar radiation observations.",
    },
    "solrad": {
        "display_name": "SOLRAD",
        "category": "ground",
        "tool_name": "download_solrad_tool",
        "required_parameters": ["site", "start", "end"],
        "optional_parameters": ["save_path"],
        "required_credentials": [],
        "allowed_extra_arguments": [],
        "description": "NOAA SOLRAD solar radiation observations.",
    },
    "srml": {
        "display_name": "SRML",
        "category": "ground",
        "tool_name": "download_srml_tool",
        "required_parameters": ["site", "start", "end"],
        "optional_parameters": ["save_path"],
        "required_credentials": [],
        "allowed_extra_arguments": [],
        "description": "University of Oregon SRML observations.",
    },
    "surfrad": {
        "display_name": "SURFRAD",
        "category": "ground",
        "tool_name": "download_surfrad_tool",
        "required_parameters": ["site", "start", "end"],
        "optional_parameters": ["save_path"],
        "required_credentials": [],
        "allowed_extra_arguments": [],
        "description": "NOAA SURFRAD observations.",
    },
    "merra2": {
        "display_name": "MERRA-2",
        "category": "gridded",
        "tool_name": "download_merra2_tool",
        "supported_modes": ["point", "area"],
        "default_mode": "point",
        "required_credentials": ["username", "password"],
        "required_parameters_by_mode": {
            "point": ["start", "end", "lat", "lon"],
            "area": ["start", "end", "lat_1", "lon_1", "lat_2", "lon_2", "collection_names"],
        },
        "optional_parameters_by_mode": {
            "point": ["variables", "save_path", "map_variables"],
            "area": ["variables", "output_dir", "map_variables"],
        },
        "allowed_extra_arguments_by_mode": {
            "point": ["timeout"],
            "area": ["merge_timelapse", "thread_num"],
        },
        "description": "MERRA-2 point time series or regional NetCDF data.",
    },
    "era5": {
        "display_name": "ERA5",
        "category": "gridded",
        "tool_name": "download_era5_tool",
        "supported_modes": ["point", "area"],
        "default_mode": "point",
        "required_credentials": [],
        "required_parameters_by_mode": {
            "point": ["start", "end", "lat", "lon"],
            "area": ["start", "end", "lat_1", "lon_1", "lat_2", "lon_2"],
        },
        "optional_parameters_by_mode": {
            "point": ["variables", "save_path", "quiet", "map_variables"],
            "area": ["variables", "output_dir", "quiet"],
        },
        "allowed_extra_arguments_by_mode": {
            "point": ["convert_units"],
            "area": ["file_prefix"],
        },
        "description": "ERA5 point time series or regional GRIB data.",
    },
    "cams": {
        "display_name": "CAMS",
        "category": "gridded",
        "tool_name": "download_cams_tool",
        "supported_modes": ["point", "area"],
        "default_mode": "point",
        "required_credentials": [],
        "required_parameters_by_mode": {
            "point": ["start", "end", "lat", "lon"],
            "area": ["start", "end", "lat_1", "lon_1", "lat_2", "lon_2"],
        },
        "optional_parameters_by_mode": {
            "point": ["save_path", "quiet", "map_variables"],
            "area": ["variables", "output_dir", "quiet"],
        },
        "allowed_extra_arguments_by_mode": {
            "point": ["file_format", "sky_type", "time_step", "time_ref", "altitude", "parse_csv"],
            "area": ["sky_type", "file_prefix"],
        },
        "temporal_behavior_by_mode": {
            "point": "date_range",
            "area": "monthly_download_managed_by_irradpy2",
        },
        "description": "CAMS point time series or monthly regional NetCDF data.",
    },
}


def normalize_source_name(source: str) -> str:
    """Normalize a user-facing source name."""
    key = source.strip().lower()

    if key not in SOURCE_ALIASES:
        available = ", ".join(sorted(DOWNLOAD_CATALOG))
        raise UnsupportedSourceError(f"Unsupported source {source!r}. Available sources: {available}.")

    return SOURCE_ALIASES[key]


def get_download_spec(source: str) -> dict[str, Any]:
    """Return an independent copy of a source specification."""
    return deepcopy(DOWNLOAD_CATALOG[normalize_source_name(source)])


def resolve_download_mode(source: str, mode: str | None) -> str | None:
    """Resolve and validate the download mode for a source."""
    spec = get_download_spec(source)

    if spec["category"] == "ground":
        return None

    selected_mode = (mode or spec["default_mode"]).strip().lower()

    if selected_mode not in spec["supported_modes"]:
        supported_modes = ", ".join(spec["supported_modes"])
        raise UnsupportedModeError(
            f"{spec['display_name']} does not support mode {selected_mode!r}. Supported modes: {supported_modes}."
        )

    return selected_mode


def get_required_parameters(source: str, mode: str | None = None) -> list[str]:
    """Return required request parameters for a source and mode."""
    spec = get_download_spec(source)

    if spec["category"] == "ground":
        return list(spec["required_parameters"])

    selected_mode = resolve_download_mode(source, mode)
    return list(spec["required_parameters_by_mode"][selected_mode])


def get_allowed_extra_arguments(source: str, mode: str | None = None) -> list[str]:
    """Return allowed source-specific extra arguments."""
    spec = get_download_spec(source)

    if spec["category"] == "ground":
        return list(spec["allowed_extra_arguments"])

    selected_mode = resolve_download_mode(source, mode)
    return list(spec["allowed_extra_arguments_by_mode"][selected_mode])


def list_download_sources() -> list[str]:
    """Return all supported source keys."""
    return sorted(DOWNLOAD_CATALOG)