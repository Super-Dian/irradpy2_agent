"""Structured Download Agent for irradpy2."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from catalogs import (
    get_download_spec,
    get_required_parameters,
    list_download_sources,
    normalize_source_name,
    resolve_download_mode,
)
from core.exceptions import IrradpyAgentError, WorkspaceError
from core.executor import DownloadExecutor
from core.schemas import DownloadRequest, DownloadResult
from core.workspace import WorkspaceManager
from generators import DownloadCodeGenerator

class DownloadAgent:
    """Validate requests, select tools, execute downloads, and record outputs."""

    def __init__(self, executor: DownloadExecutor | None = None, workspace: WorkspaceManager | None = None,
                 code_generator: DownloadCodeGenerator | None = None) -> None:
        self.executor = executor or DownloadExecutor()
        self.workspace = workspace or WorkspaceManager()
        self.code_generator = code_generator or DownloadCodeGenerator()

    def prepare_request(self, request: DownloadRequest | dict[str, Any]) -> DownloadRequest:
        """Normalize source aliases and resolve the default mode."""
        parsed_request = request if isinstance(request, DownloadRequest) else DownloadRequest.model_validate(request)
        source = normalize_source_name(parsed_request.source)
        mode = resolve_download_mode(source, parsed_request.mode)

        return parsed_request.model_copy(update={"source": source, "mode": mode})

    @staticmethod
    def find_missing_parameters(request: DownloadRequest) -> list[str]:
        """Return source-specific required parameters that are missing."""
        missing_parameters: list[str] = []

        for parameter_name in get_required_parameters(request.source, request.mode):
            value = getattr(request, parameter_name, None)

            if value is None or value == "" or value == []:
                missing_parameters.append(parameter_name)

        return missing_parameters



    def generate_code(self, request: DownloadRequest | dict[str, Any]) -> str:
        """Generate Python code from a structured download request."""
        prepared_request = self.prepare_request(request)
        return self.code_generator.generate(prepared_request)


    def run(self, request: DownloadRequest | dict[str, Any], *, record: bool = True) -> DownloadResult:
        """Validate and execute a structured download request.

        Callers whose results should not become the workspace's latest
        download can pass ``record=False``.
        """
        raw_request = request.model_dump(mode="json") if isinstance(request, DownloadRequest) else dict(request)
        source_hint = str(raw_request.get("source", "unknown")).strip().lower() or "unknown"

        try:
            prepared_request = self.prepare_request(request)
        except (ValidationError, IrradpyAgentError, ValueError, TypeError) as exc:
            return DownloadResult(
                status="failed",
                source=source_hint,
                message="The download request is invalid.",
                request=raw_request,
                error=f"{type(exc).__name__}: {exc}",
            )

        missing_parameters = self.find_missing_parameters(prepared_request)

        if missing_parameters:
            return DownloadResult(
                status="needs_input",
                source=prepared_request.source,
                mode=prepared_request.mode,
                message=f"Please provide: {', '.join(missing_parameters)}.",
                missing_parameters=missing_parameters,
                request=prepared_request.model_dump(mode="json"),
            )

        tool_name = get_download_spec(prepared_request.source)["tool_name"]
        result = self.executor.execute(tool_name, prepared_request)

        if record and result.status == "success":
            try:
                self.workspace.record_download(result)
            except WorkspaceError as exc:
                metadata = dict(result.metadata)
                metadata["workspace_warning"] = str(exc)
                result = result.model_copy(update={"metadata": metadata})

        return result

    @staticmethod
    def source_summary() -> list[dict[str, Any]]:
        """Return a compact summary of supported sources."""
        summary: list[dict[str, Any]] = []

        for source in list_download_sources():
            spec = get_download_spec(source)

            summary.append({
                "source": source,
                "name": spec["display_name"],
                "category": spec["category"],
                "modes": spec.get("supported_modes", []),
                "description": spec["description"],
            })

        return summary