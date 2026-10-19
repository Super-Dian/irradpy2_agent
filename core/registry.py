"""Allowlisted download tool registry."""

from __future__ import annotations

from collections.abc import Callable

from tools import (
    download_bsrn_tool,
    download_cams_tool,
    download_era5_tool,
    download_merra2_tool,
    download_midc_tool,
    download_sauran_tool,
    download_solrad_tool,
    download_srml_tool,
    download_surfrad_tool,
)

from .exceptions import ToolNotRegisteredError
from .schemas import DownloadRequest, DownloadResult


DownloadTool = Callable[[DownloadRequest], DownloadResult]


DOWNLOAD_TOOL_REGISTRY: dict[str, DownloadTool] = {
    "download_bsrn_tool": download_bsrn_tool,
    "download_midc_tool": download_midc_tool,
    "download_sauran_tool": download_sauran_tool,
    "download_solrad_tool": download_solrad_tool,
    "download_srml_tool": download_srml_tool,
    "download_surfrad_tool": download_surfrad_tool,
    "download_merra2_tool": download_merra2_tool,
    "download_era5_tool": download_era5_tool,
    "download_cams_tool": download_cams_tool,
}


def get_download_tool(tool_name: str) -> DownloadTool:
    """Return a registered download tool by name."""
    if tool_name not in DOWNLOAD_TOOL_REGISTRY:
        available = ", ".join(sorted(DOWNLOAD_TOOL_REGISTRY))
        raise ToolNotRegisteredError(f"Tool {tool_name!r} is not registered. Available tools: {available}.")

    return DOWNLOAD_TOOL_REGISTRY[tool_name]


def list_registered_tools() -> list[str]:
    """Return all registered download tool names."""
    return sorted(DOWNLOAD_TOOL_REGISTRY)


def is_tool_registered(tool_name: str) -> bool:
    """Return whether a tool exists in the registry."""
    return tool_name in DOWNLOAD_TOOL_REGISTRY