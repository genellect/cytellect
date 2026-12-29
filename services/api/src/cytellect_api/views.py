"""Public response contracts; paths and authentication hashes never leave storage."""

from typing import Any, Literal

from cytellect_analysis.contracts import FieldMetadata
from cytellect_analysis.plan_adoption import AdoptedPlan
from pydantic import BaseModel, Field


class SessionView(BaseModel):
    authenticated: bool
    retention_mode: Literal["ttl", "manual"]
    retention_hours: float | None
    demo: bool = False
    mode: Literal["local"] | None = None


class LocalSetupView(BaseModel):
    mode: Literal["local"]
    ready: bool
    fiji_configured: bool
    retention_mode: Literal["ttl", "manual"]
    retention_hours: float | None
    # The installed release (Windows); the in-app update confirms the version it switched to.
    version: str | None = None


class PreviousStopView(BaseModel):
    """The previous launcher run's end, when it was abnormal (a reason code and time, no research data)."""
    abnormal: bool
    reason: Literal["local_worker_stopped", "local_worker_start_failed", "parent_process_gone",
                    "server_stopped", "unhandled_exception", "unrecorded"] | None
    time: float | None


class WorkspaceView(BaseModel):
    id: str
    owner: str
    title: str
    created: float
    expires: float | None
    deleted: bool
    active_revision: str | None
    bytes: int
    analysis_plan: AdoptedPlan | None = None


def _default_channel_roles() -> list[Literal["dapi", "ncl", "gfp"]]:
    return ["dapi", "ncl", "gfp"]


class ImageInfo(BaseModel):
    shape: list[int]
    dtype: str
    legacy: bool
    inputs: dict[str, dict[str, Any]]
    axes: str
    channel_mapping: list[str | int]
    channel_roles: list[Literal["dapi", "ncl", "gfp"]] = Field(default_factory=_default_channel_roles)
    channel_dtypes: dict[str, str] = Field(default_factory=dict)


class FieldView(BaseModel):
    id: str
    workspace_id: str
    metadata: FieldMetadata
    image_info: ImageInfo
    synthetic: bool


class RevisionView(BaseModel):
    id: str
    workspace_id: str
    parent_id: str | None
    config: dict[str, Any]
    state: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    reviewed: bool
    created: float


class JobView(BaseModel):
    id: str
    revision_id: str
    kind: Literal["analysis", "statistics", "table-statistics", "export", "figure-render", "publication-package", "import"]
    state: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    created: float
    error: str | None
    attempts: int
    analysis_mode: Literal["experimental-unit", "exploratory", "descriptive", "region-experimental-unit", "region-association"] | None = None
    analysis_version: str | None = None
    # When the statistics behind a result were calculated (server time): a statistics job's own creation, and for a
    # figure re-render the creation of the statistics job it re-draws, never the re-render's (#257 RP-04).
    calculated_at: float | None = None
    # The statistics job whose result a figure re-render draws, so that a result redrawn many times is read once.
    source_job_id: str | None = None
    # In the Web service: why a queued job waits for more than its turn (cloud/job_queue.py).
    waiting: Literal["budget", "paused", "lab_images", "workers", "storage"] | None = None


class ContourView(BaseModel):
    id: int
    points: list[tuple[float, float]]


class MasksView(BaseModel):
    nuclei: list[ContourView]
    nucleoli: list[ContourView]
    manual: list[ContourView]


class FileLink(BaseModel):
    """Where a browser takes a ZIP of the Web service: from its storage, at an address that is good for a few minutes."""
    url: str
    expires: int = Field(description="When the address ends, in seconds since 1970")
