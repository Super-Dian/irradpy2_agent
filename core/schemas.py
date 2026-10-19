"""Shared request and result schemas for irradpy_agent."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


AgentStatus = Literal["success", "failed", "needs_input"]
DownloadMode = Literal["point", "area"]


def normalize_date(value: Any) -> str:
    """Convert a supported date value to YYYY-MM-DD."""
    if isinstance(value, datetime):
        return value.date().isoformat()

    if isinstance(value, date):
        return value.isoformat()

    text = str(value).strip()

    for date_format in ("%Y-%m-%d", "%Y%m%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, date_format).date().isoformat()
        except ValueError:
            continue

    raise ValueError(f"Invalid date {value!r}. Use YYYY-MM-DD, YYYYMMDD, or YYYY/MM/DD.")


class DownloadRequest(BaseModel):
    """Unified request accepted by the Download Agent."""

    model_config = ConfigDict(extra="forbid")

    source: str
    mode: DownloadMode | None = None

    site: str | None = None

    start: str | None = None
    end: str | None = None

    lat: float | None = None
    lon: float | None = None

    lat_1: float | None = None
    lon_1: float | None = None
    lat_2: float | None = None
    lon_2: float | None = None

    variables: list[str] = Field(default_factory=list)
    collection_names: list[str] = Field(default_factory=list)

    save_path: str | None = None
    output_dir: str | None = None

    quiet: bool = True
    map_variables: bool = True

    extra_arguments: dict[str, Any] = Field(default_factory=dict)

    @field_validator("source")
    @classmethod
    def clean_source(cls, value: str) -> str:
        """Normalize the source name before catalog alias resolution."""
        normalized = value.strip().lower()

        if not normalized:
            raise ValueError("source cannot be empty.")

        return normalized

    @field_validator("mode", mode="before")
    @classmethod
    def clean_mode(cls, value: Any) -> Any:
        """Normalize an optional download mode."""
        if value is None or value == "":
            return None

        return str(value).strip().lower()

    @field_validator("site")
    @classmethod
    def clean_site(cls, value: str | None) -> str | None:
        """Remove surrounding whitespace from a site identifier."""
        if value is None:
            return None

        normalized = value.strip()
        return normalized or None

    @field_validator("start", "end", mode="before")
    @classmethod
    def clean_dates(cls, value: Any) -> Any:
        """Normalize non-empty dates."""
        if value is None or value == "":
            return None

        return normalize_date(value)

    @field_validator("lat", "lat_1", "lat_2")
    @classmethod
    def check_latitude(cls, value: float | None) -> float | None:
        """Validate a latitude value."""
        if value is not None and not -90 <= value <= 90:
            raise ValueError("Latitude must be between -90 and 90.")

        return value

    @field_validator("lon", "lon_1", "lon_2")
    @classmethod
    def check_longitude(cls, value: float | None) -> float | None:
        """Validate a longitude value."""
        if value is not None and not -180 <= value <= 180:
            raise ValueError("Longitude must be between -180 and 180.")

        return value

    @field_validator("variables", "collection_names", mode="before")
    @classmethod
    def clean_string_lists(cls, values):
        if values is None:
            return []

        result = []
        for value in values:
            item = str(value).strip()
            if item and item not in result:
                result.append(item)

        return result

    @model_validator(mode="after")
    def check_date_order(self) -> "DownloadRequest":
        """Ensure that the end date is not earlier than the start date."""
        if self.start and self.end:
            start_date = date.fromisoformat(self.start)
            end_date = date.fromisoformat(self.end)

            if end_date < start_date:
                raise ValueError("end must not be earlier than start.")

        return self


class DownloadResult(BaseModel):
    """Standard result returned by every download operation."""

    model_config = ConfigDict(extra="forbid")

    status: AgentStatus
    source: str
    message: str

    tool: str | None = None
    mode: DownloadMode | None = None

    output_paths: list[str] = Field(default_factory=list)
    metadata_path: str | None = None

    missing_parameters: list[str] = Field(default_factory=list)

    rows: int | None = None
    elapsed_seconds: float | None = None

    request: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)

    error: str | None = None