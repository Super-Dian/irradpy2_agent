"""Generate executable Python code from structured download requests."""

from __future__ import annotations

from typing import Any

from catalogs import (
    get_required_parameters,
    normalize_source_name,
    resolve_download_mode,
)
from core.exceptions import MissingParametersError
from core.schemas import DownloadRequest


class DownloadCodeGenerator:
    """Generate code that executes a request through DownloadAgent."""

    def generate(
        self,
        request: DownloadRequest | dict[str, Any],
    ) -> str:
        """Generate valid Python source code without executing it."""
        prepared_request = self._prepare_request(request)

        missing_parameters = self._find_missing_parameters(
            prepared_request
        )

        if missing_parameters:
            raise MissingParametersError(missing_parameters)

        payload = self._build_payload(prepared_request)
        request_code = self._format_request(payload)

        code = self._generate_irradpy2_code(prepared_request)

        compile(
            code,
            "<generated_download>",
            "exec",
        )

        return code

    def _generate_irradpy2_code(self, request: DownloadRequest) -> str:
        """Generate a direct irradpy2 function call."""
        if request.source == "midc":
            return self._generate_midc_code(request)

        raise NotImplementedError(
            f"Direct code generation is not implemented for {request.source!r}."
        )

    @staticmethod
    def _generate_midc_code(request: DownloadRequest) -> str:
        """Generate direct irradpy2 MIDC download code."""
        start = request.start.replace("-", "")
        end = request.end.replace("-", "")

        return (
            "from irradpy2.getirrad import download_midc\n\n\n"
            "result = download_midc(\n"
            f"    site={request.site!r},\n"
            f"    start={start!r},\n"
            f"    end={end!r},\n"
            f"    save_path={request.save_path!r},\n"
            ")\n"
        )

    @staticmethod
    def _prepare_request(
        request: DownloadRequest | dict[str, Any],
    ) -> DownloadRequest:
        """Normalize source aliases and resolve the default mode."""
        if isinstance(request, DownloadRequest):
            parsed_request = request
        else:
            parsed_request = DownloadRequest.model_validate(request)

        source = normalize_source_name(parsed_request.source)

        mode = resolve_download_mode(
            source,
            parsed_request.mode,
        )

        return parsed_request.model_copy(
            update={
                "source": source,
                "mode": mode,
            }
        )

    @staticmethod
    def _find_missing_parameters(
        request: DownloadRequest,
    ) -> list[str]:
        """Return required parameters that are absent."""
        missing_parameters: list[str] = []

        required_parameters = get_required_parameters(
            request.source,
            request.mode,
        )

        for parameter_name in required_parameters:
            value = getattr(
                request,
                parameter_name,
                None,
            )

            if value is None or value == "" or value == []:
                missing_parameters.append(parameter_name)

        return missing_parameters

    @staticmethod
    def _build_payload(
        request: DownloadRequest,
    ) -> dict[str, Any]:
        """Build a concise request dictionary for generated code."""
        payload = request.model_dump(
            mode="python",
            exclude_none=True,
        )

        if not payload.get("variables"):
            payload.pop("variables", None)

        if not payload.get("collection_names"):
            payload.pop("collection_names", None)

        if not payload.get("extra_arguments"):
            payload.pop("extra_arguments", None)

        if payload.get("quiet") is True:
            payload.pop("quiet", None)

        if payload.get("map_variables") is True:
            payload.pop("map_variables", None)

        return payload

    @staticmethod
    def _format_request(
        payload: dict[str, Any],
    ) -> str:
        """Format a request dictionary as readable Python code."""
        lines = ["request = {"]

        for key, value in payload.items():
            lines.append(
                f"    {key!r}: {value!r},"
            )

        lines.append("}")

        return "\n".join(lines)