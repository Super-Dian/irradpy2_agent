"""Structured schemas for one-shot irradpy2 workflow parsing."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.schemas import DownloadRequest


DownloadSource = Literal["bsrn", "midc", "solrad", "srml", "surfrad", "merra2", "era5", "cams"]
DownloadMode = Literal["point", "area"]
ApplicationStage = Literal["clear_sky", "csd", "separation", "forecast"]
SeparationGHISource = Literal["observed", "forecast", "both"]
IrradianceComponent = Literal["ghi", "dni", "dhi"]

DEFAULT_APPLICATION_ORDER: tuple[ApplicationStage, ...] = ("clear_sky", "csd", "separation", "forecast")


class MasterInputFileDraft(BaseModel):
    """Existing input file supplied by the user."""

    model_config = ConfigDict(extra="forbid")

    source: DownloadSource
    path: str
    site: str | None = None


class MasterDownloadDraft(BaseModel):
    """One explicit download requested by the user."""

    model_config = ConfigDict(extra="forbid")

    source: DownloadSource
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

    @field_validator("variables", "collection_names", mode="before")
    @classmethod
    def clean_lists(cls, value):
        return [] if value is None else value

    def to_download_request(self) -> DownloadRequest:
        payload = self.model_dump()
        payload["extra_arguments"] = {}
        return DownloadRequest.model_validate(payload)


class MasterClearSkyDraft(BaseModel):
    """Clear-sky application requested in the workflow."""

    model_config = ConfigDict(extra="forbid")

    models: list[str] = Field(default_factory=list)
    all_models: bool = False
    start: str | None = None
    end: str | None = None
    plot: bool | None = None


class MasterCSDDraft(BaseModel):
    """Clear-sky detection application requested in the workflow."""

    model_config = ConfigDict(extra="forbid")

    models: list[str] = Field(default_factory=list)
    all_models: bool = False
    reference_models: list[str] = Field(default_factory=list)
    start: str | None = None
    end: str | None = None
    plot: bool | None = None


class MasterForecastDraft(BaseModel):
    """Forecast available irradiance components as independent series."""

    model_config = ConfigDict(extra="forbid")

    models: list[str] = Field(default_factory=list)
    all_models: bool = False
    components: list[IrradianceComponent] = Field(default_factory=list)
    as_of: str | None = None
    plot: bool | None = None
    forecast_minutes: float | None = Field(default=None, gt=0)
    horizon: int | None = Field(default=None, gt=0)
    order: list[int] | None = None
    seq_len: int | None = Field(default=None, gt=0)
    epochs: int | None = Field(default=None, gt=0)
    batch_size: int | None = Field(default=None, gt=0)
    lr: float | None = Field(default=None, gt=0)
    hidden: int | None = Field(default=None, gt=0)
    d_model: int | None = Field(default=None, gt=0)
    nhead: int | None = Field(default=None, gt=0)
    num_layers: int | None = Field(default=None, gt=0)

    @field_validator("components", mode="before")
    @classmethod
    def normalize_components(cls, value):
        if value is None:
            return []
        return [str(item).strip().lower() for item in value] if isinstance(value, list) else value

    def controls(self) -> dict:
        names = ("horizon", "order", "seq_len", "epochs", "batch_size", "lr", "hidden", "d_model", "nhead", "num_layers")
        return {name: getattr(self, name) for name in names if getattr(self, name) is not None}


class MasterSeparationDraft(BaseModel):
    """Irradiance separation application requested in the workflow."""

    model_config = ConfigDict(extra="forbid")

    models: list[str] = Field(default_factory=list)
    all_models: bool = False
    ghi_source: SeparationGHISource = "observed"
    ghi_source_evidence: str | None = None
    resolution_minutes: float | None = None
    start: str | None = None
    end: str | None = None
    plot: bool | None = None
    evaluate: bool | None = None
    metrics: list[str] = Field(default_factory=list)

    @field_validator("metrics", mode="before")
    @classmethod
    def clean_metrics(cls, value):
        return [] if value is None else value


class MasterWorkflowRequest(BaseModel):
    """Complete structured interpretation of one natural-language request."""

    model_config = ConfigDict(extra="forbid")

    is_supported_request: bool

    downloads: list[MasterDownloadDraft] = Field(default_factory=list)
    input_files: list[MasterInputFileDraft] = Field(default_factory=list)

    clear_sky: MasterClearSkyDraft | None = None
    csd: MasterCSDDraft | None = None
    forecast: MasterForecastDraft | None = None
    separation: MasterSeparationDraft | None = None

    analysis_start: str | None = None
    analysis_end: str | None = None
    select_one_analysis_day: bool = False
    exclude_boundary_days: bool = False
    analysis_stages: list[ApplicationStage] = Field(default_factory=list)

    application_order: list[ApplicationStage] = Field(default_factory=list)

    auto_download_missing_inputs: bool = False
    auxiliary_source: str | None = None
    preferred_sources: dict[str, str] = Field(default_factory=dict)

    shared_output_dir: str | None = None
    code_path: str | None = None
    code_same_folder_as_download: bool = False

    use_previous_data: bool = False
    clarification: str | None = None

    def ordered_applications(self) -> list[ApplicationStage]:
        """Return requested applications in user-requested order."""

        requested = {stage for stage, value in (("clear_sky", self.clear_sky), ("csd", self.csd), ("separation", self.separation), ("forecast", self.forecast)) if value is not None}
        ordered: list[ApplicationStage] = []

        for stage in [*self.application_order, *DEFAULT_APPLICATION_ORDER]:
            if stage in requested and stage not in ordered:
                ordered.append(stage)

        return ordered

    def forecast_feeds_separation(self) -> bool:
        """Return whether predicted GHI is explicitly used by separation."""

        return bool(self.forecast is not None and self.separation is not None and self.separation.ghi_source in {"forecast", "both"})

    def actions(self) -> list[str]:
        """Return deterministic workflow actions."""

        actions = []

        if self.input_files:
            actions.append("input_files")

        if self.downloads:
            actions.append("download")

        actions.extend(self.ordered_applications())
        return actions
