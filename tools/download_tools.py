"""Deterministic wrappers around irradpy2 download functions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from irradpy2.getgridded import download_cams, download_era5, download_merra2
from irradpy2.getirrad import (
    download_bsrn,
    download_midc,
    download_solrad,
    download_srml,
    download_surfrad,
)

from catalogs import get_allowed_extra_arguments, normalize_source_name
from config import OUTPUT_DIR, get_source_credentials, resolve_path
from core.exceptions import DownloadVerificationError, MissingCredentialsError
from core.schemas import DownloadRequest, DownloadResult


def _compact_date(value: str) -> str:
    """Convert YYYY-MM-DD to YYYYMMDD."""
    return value.replace("-", "")


def _safe_name(value: str) -> str:
    """Convert a value into a safe filename component."""
    return "".join(character if character.isalnum() or character in {"-", "_"} else "_" for character in value)


def _default_file_path(request: DownloadRequest, extension: str = ".csv") -> Path:
    """Build a default file path from request metadata."""
    parts = [normalize_source_name(request.source)]

    if request.site:
        parts.append(_safe_name(request.site))
    elif request.mode == "point" and request.lat is not None and request.lon is not None:
        parts.extend([f"lat{request.lat:g}", f"lon{request.lon:g}"])

    if request.start:
        parts.append(request.start.replace("-", ""))

    if request.end:
        parts.append(request.end.replace("-", ""))

    output_dir = resolve_path(request.output_dir) if request.output_dir else OUTPUT_DIR
    return (output_dir / ("_".join(parts) + extension)).resolve()


def _default_output_dir(request: DownloadRequest) -> Path:
    """Build a default directory for area downloads."""
    start = (request.start or "start").replace("-", "")
    end = (request.end or "end").replace("-", "")
    source = normalize_source_name(request.source)

    return (OUTPUT_DIR / f"{source}_area_{start}_{end}").resolve()


def _resolve_file_path(request: DownloadRequest, extension: str = ".csv") -> Path:
    """Resolve an output file and create its parent directory."""
    path = resolve_path(request.save_path) if request.save_path else _default_file_path(request, extension)

    if extension and path.suffix.lower() != extension.lower():
        path = path.with_suffix(extension)

    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _resolve_output_dir(request: DownloadRequest) -> Path:
    """Resolve an output directory and create it."""
    path = resolve_path(request.output_dir) if request.output_dir else _default_output_dir(request)
    path.mkdir(parents=True, exist_ok=True)

    return path


def _required_credentials(source: str, names: list[str]) -> dict[str, str]:
    """Load required credentials for a data source."""
    credentials = get_source_credentials(source)
    missing_credentials = [name for name in names if not credentials.get(name)]

    if missing_credentials:
        raise MissingCredentialsError(source, missing_credentials)

    return credentials


def _validated_extra_arguments(request: DownloadRequest) -> dict[str, Any]:
    """Reject source-specific arguments not listed in the catalog."""
    allowed_arguments = set(get_allowed_extra_arguments(request.source, request.mode))
    unsupported_arguments = sorted(set(request.extra_arguments) - allowed_arguments)

    if unsupported_arguments:
        names = ", ".join(unsupported_arguments)
        raise ValueError(f"Unsupported extra arguments for {request.source}/{request.mode}: {names}.")

    return dict(request.extra_arguments)


def _verify_file(path: Path) -> None:
    """Verify that a generated file exists and is not empty."""
    if not path.exists() or not path.is_file() or path.stat().st_size == 0:
        raise DownloadVerificationError(f"Output file is missing or empty: {path}")


def _optional_result_path(value: Any) -> Path | None:
    """Convert an optional result path into an absolute Path."""
    if value is None or value == "":
        return None

    return resolve_path(value)


def _metadata_dict(value: Any) -> dict[str, Any]:
    """Return metadata as a dictionary."""
    return dict(value) if isinstance(value, dict) else {}


def _region_result(request, tool_name, paths, metadata_path, metadata):
    output_paths = [resolve_path(path) for path in paths]
    if len(output_paths) != 1:
        raise DownloadVerificationError(f"{request.source.upper()} area download must return one data file; found {len(output_paths)}.")
    _verify_file(output_paths[0])

    sidecar = _optional_result_path(metadata_path)
    if sidecar is not None:
        _verify_file(sidecar)
    return _success(request, tool_name, output_paths, sidecar, metadata=_metadata_dict(metadata))


def _success(
    request: DownloadRequest,
    tool_name: str,
    output_paths: list[Path],
    metadata_path: Path | None = None,
    rows: int | None = None,
    metadata: dict[str, Any] | None = None,
) -> DownloadResult:
    """Create a standard successful download result."""
    source = normalize_source_name(request.source)

    return DownloadResult(
        status="success",
        source=source,
        mode=request.mode,
        tool=tool_name,
        message=f"{source.upper()} download completed successfully.",
        output_paths=[str(path.resolve()) for path in output_paths],
        metadata_path=str(metadata_path.resolve()) if metadata_path else None,
        rows=rows,
        request=request.model_dump(mode="json"),
        metadata=metadata or {},
    )


def download_bsrn_tool(request: DownloadRequest) -> DownloadResult:
    """Download BSRN observations."""
    path = _resolve_file_path(request)
    credentials = _required_credentials("bsrn", ["username", "password"])

    download_bsrn(
        site=request.site,
        start=request.start,
        end=request.end,
        username=credentials["username"],
        password=credentials["password"],
        save_path=str(path),
    )

    _verify_file(path)
    return _success(request, "download_bsrn", [path])


def download_midc_tool(request: DownloadRequest) -> DownloadResult:
    """Download MIDC observations."""
    path = _resolve_file_path(request)

    download_midc(
        site=request.site,
        start=_compact_date(request.start),
        end=_compact_date(request.end),
        save_path=str(path),
    )

    _verify_file(path)
    return _success(request, "download_midc", [path])


def download_solrad_tool(request: DownloadRequest) -> DownloadResult:
    """Download SOLRAD observations."""
    path = _resolve_file_path(request)
    download_solrad(site=request.site, start=request.start, end=request.end, save_path=str(path))

    _verify_file(path)
    return _success(request, "download_solrad", [path])


def download_srml_tool(request: DownloadRequest) -> DownloadResult:
    """Download SRML observations."""
    path = _resolve_file_path(request)

    download_srml(
        site=request.site,
        start=_compact_date(request.start),
        end=_compact_date(request.end),
        save_path=str(path),
    )

    _verify_file(path)
    return _success(request, "download_srml", [path])


def download_surfrad_tool(request: DownloadRequest) -> DownloadResult:
    """Download SURFRAD observations."""
    path = _resolve_file_path(request)
    download_surfrad(site=request.site, start=request.start, end=request.end, save_path=str(path))

    _verify_file(path)
    return _success(request, "download_surfrad", [path])


def download_merra2_tool(request: DownloadRequest) -> DownloadResult:
    """Download MERRA-2 point or area data."""
    extra_arguments = _validated_extra_arguments(request)
    credentials = _required_credentials("merra2", ["username", "password"])

    common_arguments: dict[str, Any] = {
        "mode": request.mode,
        "username": credentials["username"],
        "password": credentials["password"],
        "map_variables": request.map_variables,
        "convert_units": bool(extra_arguments.get("convert_units", True)),
        "start": request.start,
        "end": request.end,
    }

    if request.variables:
        common_arguments["variables"] = request.variables

    if request.collection_names:
        common_arguments["collection_names"] = request.collection_names

    if request.mode == "point":
        path = _resolve_file_path(request)
        timeout_value = extra_arguments.get("timeout", (30, 300))

        if not isinstance(timeout_value, (list, tuple)) or len(timeout_value) != 2:
            raise ValueError("timeout must contain two values: connect timeout and read timeout.")

        timeout = (float(timeout_value[0]), float(timeout_value[1]))

        data, metadata = download_merra2(
            **common_arguments,
            lat=request.lat,
            lon=request.lon,
            save_path=str(path),
            timeout=timeout,
        )

        _verify_file(path)
        metadata_path = path.with_name(f"{path.stem}_metadata.json")
        _verify_file(metadata_path)
        return _success(request, "download_merra2", [path], metadata_path, len(data), _metadata_dict(metadata))

    output_dir = _resolve_output_dir(request)

    returned_dir = download_merra2(
        **common_arguments,
        lat_1=request.lat_1,
        lon_1=request.lon_1,
        lat_2=request.lat_2,
        lon_2=request.lon_2,
        output_dir=str(output_dir),
        merge_timelapse=extra_arguments.get("merge_timelapse", "all"),
        thread_num=int(extra_arguments.get("thread_num", 1)),
    )

    actual_dir = resolve_path(returned_dir)
    metadata_path = actual_dir / "merra2_metadata.json"
    _verify_file(metadata_path)
    metadata = json.loads(metadata_path.read_text(encoding="utf-8-sig"))
    metadata["download_directory"] = str(actual_dir)
    return _region_result(
        request, "download_merra2", [actual_dir / "merra2.nc"], metadata_path, metadata,
    )


def download_era5_tool(request: DownloadRequest) -> DownloadResult:
    """Download ERA5 point or area data."""
    extra_arguments = _validated_extra_arguments(request)

    common_arguments: dict[str, Any] = {
        "mode": request.mode,
        "start": request.start,
        "end": request.end,
        "variables": request.variables or None,
        "quiet": request.quiet,
        **get_source_credentials("era5"),
    }

    if request.mode == "point":
        path = _resolve_file_path(request)

        result = download_era5(
            **common_arguments,
            lat=request.lat,
            lon=request.lon,
            save_path=str(path),
            map_variables=request.map_variables,
            convert_units=bool(extra_arguments.get("convert_units", True)),
        )

        output_path = resolve_path(getattr(result, "csv_path", path))
        metadata_path = _optional_result_path(getattr(result, "metadata_path", None))

        _verify_file(output_path)

        if metadata_path is not None:
            _verify_file(metadata_path)

        data = getattr(result, "data", None)
        metadata = _metadata_dict(getattr(result, "metadata", None))
        rows = len(data) if data is not None else None

        return _success(request, "download_era5", [output_path], metadata_path, rows, metadata)

    output_dir = _resolve_output_dir(request)

    result = download_era5(
        **common_arguments,
        lat_1=request.lat_1,
        lon_1=request.lon_1,
        lat_2=request.lat_2,
        lon_2=request.lon_2,
        output_dir=str(output_dir),
        file_prefix=extra_arguments.get("file_prefix"),
        map_variables=request.map_variables,
        convert_units=bool(extra_arguments.get("convert_units", True)),
    )

    return _region_result(request, "download_era5", result.output_paths, result.metadata_path, result.metadata)


def download_cams_tool(request: DownloadRequest) -> DownloadResult:
    """Download CAMS point or area data."""
    extra_arguments = _validated_extra_arguments(request)

    common_arguments: dict[str, Any] = {
        "mode": request.mode,
        "quiet": request.quiet,
        "map_variables": request.map_variables,
        "convert_units": bool(extra_arguments.get("convert_units", True)),
        **get_source_credentials("cams"),
    }

    if request.mode == "point":
        file_format = str(extra_arguments.get("file_format", "csv")).strip().lower()

        if file_format not in {"csv", "netcdf", "nc"}:
            raise ValueError("file_format must be csv, netcdf, or nc.")

        extension = ".csv" if file_format == "csv" else ".nc"
        path = _resolve_file_path(request, extension)

        result = download_cams(
            **common_arguments,
            start=request.start,
            end=request.end,
            lat=request.lat,
            lon=request.lon,
            save_path=str(path),
            file_format="netcdf" if file_format == "nc" else file_format,
            sky_type=extra_arguments.get("sky_type", "observed_cloud"),
            time_step=extra_arguments.get("time_step", "1min"),
            time_ref=extra_arguments.get("time_ref", "UT"),
            altitude=extra_arguments.get("altitude"),
            parse_csv=bool(extra_arguments.get("parse_csv", True)),
        )

        output_path = resolve_path(getattr(result, "data_path", path))
        metadata_path = _optional_result_path(getattr(result, "metadata_path", None))

        _verify_file(output_path)

        if metadata_path is not None:
            _verify_file(metadata_path)

        data = getattr(result, "data", None)
        metadata = _metadata_dict(getattr(result, "metadata", None))
        rows = len(data) if data is not None else None

        return _success(request, "download_cams", [output_path], metadata_path, rows, metadata)

    output_dir = _resolve_output_dir(request)

    result = download_cams(
        **common_arguments,
        start=request.start,
        end=request.end,
        lat_1=request.lat_1,
        lon_1=request.lon_1,
        lat_2=request.lat_2,
        lon_2=request.lon_2,
        variables=request.variables or None,
        sky_type=extra_arguments.get("sky_type", "observed_cloud"),
        output_dir=str(output_dir),
        file_prefix=extra_arguments.get("file_prefix"),
        version=extra_arguments.get("version"),
    )

    return _region_result(request, "download_cams", result.netcdf_paths, result.metadata_path, result.metadata)
