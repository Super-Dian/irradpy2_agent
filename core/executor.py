"""Safe execution of registered download tools."""

from __future__ import annotations

from time import perf_counter

from .registry import get_download_tool
from .schemas import DownloadRequest, DownloadResult


class DownloadExecutor:
    """Execute allowlisted tools and return a standard result."""

    def execute(self, tool_name: str, request: DownloadRequest) -> DownloadResult:
        """Execute one registered download tool."""
        started_at = perf_counter()

        try:
            tool = get_download_tool(tool_name)
            result = tool(request)

        except Exception as exc:
            elapsed_seconds = round(perf_counter() - started_at, 3)

            return DownloadResult(
                status="failed",
                source=request.source,
                mode=request.mode,
                tool=tool_name,
                message=f"{request.source.upper()} download failed.",
                elapsed_seconds=elapsed_seconds,
                request=request.model_dump(mode="json"),
                error=f"{type(exc).__name__}: {exc}",
            )

        elapsed_seconds = round(perf_counter() - started_at, 3)
        return result.model_copy(update={"elapsed_seconds": elapsed_seconds})