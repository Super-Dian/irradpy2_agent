"""Project configuration for irradpy_agent."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

from dotenv import load_dotenv


BASE_DIR: Final[Path] = Path(__file__).resolve().parent
SUPPORTED_IRRADPY2_VERSION: Final[str] = "1.2.1"

load_dotenv(BASE_DIR / ".env")


def resolve_path(value: str | Path) -> Path:
    """Resolve a path relative to the project root."""
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (BASE_DIR / path).resolve()


OUTPUT_DIR: Final[Path] = resolve_path(os.getenv("IRRADPY_AGENT_OUTPUT_DIR", "outputs"))
WORKSPACE_FILE: Final[Path] = resolve_path(os.getenv("IRRADPY_AGENT_WORKSPACE_FILE", "outputs/workspace.json"))

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
WORKSPACE_FILE.parent.mkdir(parents=True, exist_ok=True)

LLM_PROVIDER: Final[str] = os.getenv("LLM_PROVIDER", "").strip().lower() or "openai"
LLM_API_KEY: Final[str] = os.getenv("LLM_API_KEY", "").strip()
LLM_BASE_URL: Final[str | None] = os.getenv("LLM_BASE_URL", "").strip() or None
LLM_MODEL: Final[str] = os.getenv("LLM_MODEL", "").strip()
LLM_TIMEOUT: Final[float] = float(os.getenv("LLM_TIMEOUT", "").strip() or "60")
LLM_MAX_OUTPUT_TOKENS: Final[int] = int(os.getenv("LLM_MAX_OUTPUT_TOKENS", "").strip() or "2000")


def _remove_empty(values: dict[str, str | None]) -> dict[str, str]:
    """Return only configured environment values."""
    return {key: value.strip() for key, value in values.items() if value and value.strip()}


def get_source_credentials(source: str) -> dict[str, str]:
    """Return credentials using the keyword names expected by irradpy2."""
    normalized_source = source.strip().lower().replace("-", "").replace("_", "")

    if normalized_source == "bsrn":
        return _remove_empty({
            "username": os.getenv("BSRN_USERNAME"),
            "password": os.getenv("BSRN_PASSWORD"),
        })

    if normalized_source == "merra2":
        return _remove_empty({
            "username": os.getenv("MERRA2_USERNAME") or os.getenv("EARTHDATA_USERNAME"),
            "password": os.getenv("MERRA2_PASSWORD") or os.getenv("EARTHDATA_PASSWORD"),
        })

    if normalized_source == "era5":
        return _remove_empty({
            "api_url": os.getenv("ERA5_API_URL"),
            "api_key": os.getenv("ERA5_API_KEY"),
        })

    if normalized_source == "cams":
        return _remove_empty({
            "api_url": os.getenv("CAMS_API_URL"),
            "api_key": os.getenv("CAMS_API_KEY"),
        })

    return {}