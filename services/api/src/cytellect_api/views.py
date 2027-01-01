"""Public response contracts; paths and authentication hashes never leave storage."""

from typing import Annotated, Any, Literal

from cytellect_analysis.contracts import FieldMetadata
from cytellect_analysis.options import fast
from cytellect_analysis.plan_adoption import AdoptedPlan
from pydantic import BaseModel, ConfigDict, Field


class SessionView(BaseModel):
    authenticated: bool
    retention_mode: Literal["ttl", "manual"]
    retention_hours: float | None
    mode: Literal["local"] | None = None
    corrections: bool = Field(default_factory=lambda: fast("corrections"),
                              description="Whether the screen sends a correction as one request (region-corrections)")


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
    # In the list alone: when the workspace was last worked in (Store.last_used).
    updated: float | None = None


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


Waiting = Literal["budget", "paused", "lab_images", "large", "workers", "storage"]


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
    waiting: Waiting | None = None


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


class AddressesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    numbers: Annotated[list[Annotated[int, Field(ge=0)]], Field(min_length=1, max_length=100, description="Files of an import, by their places in its list")]


class PartAddress(BaseModel):
    offset: int
    bytes: int
    url: str = Field(description="Where to PUT these bytes of the file")
    headers: dict[str, str] = Field(description="What has to be sent with them, and nothing else")


class FileAddresses(BaseModel):
    """Where the browser sends what the object storage of the Web service lacks of a file (cloud/arrivals.py)."""
    number: int
    received: int = Field(description="Bytes that lie in the storage")
    url_expires: int = Field(description="When the addresses end, in seconds since 1970")
    parts: list[PartAddress] = Field(description="What has not come yet, some parts at a time: ask again when they are sent. Empty when all is there")


CONTENT_BLOCK = 16 * 1024**2
Content = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$", description="What a file holds, whatever it is called: its SHA-256, and of one of more "
                               "than 16 MiB the SHA-256 of the SHA-256s (32 bytes each) of its blocks of 16 MiB")]


class ArrivedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    numbers: Annotated[list[Annotated[int, Field(ge=0)]], Field(min_length=1, max_length=1000, description="Files of an import, by their places in its list")]
    contents: list[Content | None] = Field(default=[], max_length=1000, description="What the browser has sent of each, in the order of `numbers`: by it the file is "
                                           "known when it is chosen again")
