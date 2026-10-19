"""Capability catalogs used by irradpy_agent."""

from .download_catalog import (
    DOWNLOAD_CATALOG,
    SOURCE_ALIASES,
    get_allowed_extra_arguments,
    get_download_spec,
    get_required_parameters,
    list_download_sources,
    normalize_source_name,
    resolve_download_mode,
)

from .clear_sky_catalog import (
    MODEL_ALIASES,
    MODEL_LABELS,
    SINGLE_GHI_MODELS,
    SPECIAL_OUTPUT_ORDER,
)

from .csd_catalog import (
    CLEAR_SKY_VARIABLES,
    MODEL_ALIASES as CSD_MODEL_ALIASES,
    MODEL_LABELS as CSD_MODEL_LABELS,
    MULTI_OUTPUT_MODELS as CSD_MULTI_OUTPUT_MODELS,
)
from .separation_catalog import MODEL_LABELS as SEPARATION_MODEL_LABELS
from .separation_catalog import MODEL_ALIASES as SEPARATION_MODEL_ALIASES
from .separation_catalog import SUPPORTED_AVERAGING_PERIODS as SEPARATION_SUPPORTED_AVERAGING_PERIODS

__all__ = [
    "DOWNLOAD_CATALOG",
    "SOURCE_ALIASES",
    "get_allowed_extra_arguments",
    "get_download_spec",
    "get_required_parameters",
    "list_download_sources",
    "normalize_source_name",
    "resolve_download_mode",

    "MODEL_LABELS",
    "MODEL_ALIASES",
    "SINGLE_GHI_MODELS",
    "SPECIAL_OUTPUT_ORDER",

    "CSD_MODEL_LABELS",
    "CSD_MODEL_ALIASES",
    "CSD_MULTI_OUTPUT_MODELS",
    "CLEAR_SKY_VARIABLES",
    "SEPARATION_MODEL_LABELS",
    "SEPARATION_MODEL_ALIASES",
    "SEPARATION_SUPPORTED_AVERAGING_PERIODS",
]