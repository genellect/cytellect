"""Dependency-free, versioned measurement policies."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, TypeAdapter


class RegionMeasurementPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, revalidate_instances="always")
    version: Literal["1.0.0"]
    mode: Literal["area_only"]


class RawIntensityPolicy(BaseModel):
    """Raw values, the same in all versions. 1.3.0 also records the level of the background of every colour
    (background_level.py), which is subtracted from none of them: a comparison decides that for all its images. 1.4.0 adds to
    every nucleus the brightness of the ring around it (stain_ring.py)."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, revalidate_instances="always")
    version: Literal["1.1.0", "1.3.0", "1.4.0"]
    mode: Literal["raw_intensity"]


class AutomaticBackgroundPolicy(BaseModel):
    """Raw values plus corrections from an automatic, unconfirmed background candidate."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, revalidate_instances="always")
    version: Literal["1.2.0"]
    mode: Literal["automatic_background"]


MeasurementPolicy = RegionMeasurementPolicy | RawIntensityPolicy | AutomaticBackgroundPolicy
MEASUREMENT_POLICY: TypeAdapter[MeasurementPolicy] = TypeAdapter(MeasurementPolicy)
PROTOCOL_BY_MODE = {"area_only": "2.0.0", "raw_intensity": "3.0.0", "automatic_background": "4.0.0"}
MODE_BY_PROTOCOL = {protocol: mode for mode, protocol in PROTOCOL_BY_MODE.items()}
# How the raw values of new analyses are measured; one that holds results keeps their version (workspace_runs.raw_version_of).
RAW_VERSION: Literal["1.4.0"] = "1.4.0"


def measurement_protocol(policy: MeasurementPolicy | None) -> str:
    return "1.0.0" if policy is None else PROTOCOL_BY_MODE[policy.mode]


def finds_background(policy: MeasurementPolicy | None) -> bool:
    """Whether measuring looks for the background itself: nuclei that are not among the regions are then left out of it."""
    return policy is not None and (policy.mode == "automatic_background" or policy.version in ("1.3.0", "1.4.0"))


def has_rings(policy: MeasurementPolicy | None, region_set_id: str) -> bool:
    """Whether measuring reads the ring around every region: only nuclei have one."""
    return policy is not None and policy.version == "1.4.0" and region_set_id == "nuclei"
