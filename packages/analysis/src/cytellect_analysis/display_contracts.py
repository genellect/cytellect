"""Display-only provenance; never an input to measurement or detection."""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, RootModel

PREVIEW_DISPLAY_HEADER = "X-Cytellect-Preview-Display"


def _without_default(schema: dict[str, Any]) -> None:
    """A field that is left out has no default: the generated types then have it as optional."""
    schema.pop("default", None)


class PreviewPlaneDisplay(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_id: str
    dtype: str
    value_basis: Literal["native-grayscale", "legacy-imported"]
    source_min: FiniteFloat
    source_max: FiniteFloat
    percentile_low_value: FiniteFloat
    percentile_high_value: FiniteFloat
    normalization_span: FiniteFloat = Field(gt=0)  # at least 1 for planes of 8 and 16 bits
    display_black_value: FiniteFloat
    display_white_value: FiniteFloat
    constant_plane: bool
    # Of a plane beyond 4,096 px, whose pictures are all smaller: every pixel is the mean of a square of so many pixels a side.
    pixels_per_picture_pixel: int | None = Field(default=None, ge=2, exclude_if=lambda value: value is None,
                                                 json_schema_extra=_without_default)


class PreviewDisplayMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal["1.0.0"] = "1.0.0"
    field_id: str
    requested_channel: str
    composite: bool
    scope: Literal["whole-plane"] = "whole-plane"
    mode: Literal["per-plane-percentile"] = "per-plane-percentile"
    low_percentile: FiniteFloat = Field(ge=0, lt=100)
    high_percentile: FiniteFloat = Field(gt=0, le=100)
    gain: FiniteFloat = Field(ge=0.1, le=10)
    planes: list[PreviewPlaneDisplay] = Field(min_length=1, max_length=3)


class OriginalRgbPreviewMetadata(BaseModel):
    """Unscaled display-code samples, not recovered acquisition intensities."""

    model_config = ConfigDict(extra="forbid")

    version: Literal["2.0.0"] = "2.0.0"
    field_id: str
    requested_channel: str
    composite: Literal[False] = False
    scope: Literal["whole-plane"] = "whole-plane"
    mode: Literal["original-display-rgb"] = "original-display-rgb"
    value_basis: Literal["display-rgb-code"] = "display-rgb-code"
    dtype: Literal["uint8"] = "uint8"
    source_axes: Literal["YXS", "SYX"]
    source_shape: tuple[int, int, int]
    rendered_shape: tuple[int, int, int]
    color_mode: Literal["RGB", "RGBA"]
    alpha_preserved: bool
    contrast_applied: Literal[False] = False
    sample_values_unchanged: Literal[True] = True
    source_file_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class RegionPreviewDisplayMetadata(RootModel[PreviewDisplayMetadata | OriginalRgbPreviewMetadata]):
    """Generic previews distinguish scaled grayscale from original RGB display codes."""


PREVIEW_PNG_RESPONSE: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {"image/png": {"schema": {"type": "string", "format": "binary"}}},
        "headers": {
            PREVIEW_DISPLAY_HEADER: {
                "description": "ASCII-escaped JSON for the exact rendered PNG; display only.",
                "content": {"application/json": {"schema": {
                    "$ref": "#/components/schemas/PreviewDisplayMetadata",
                }}},
            },
        },
    },
}

REGION_PREVIEW_PNG_RESPONSE: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {"image/png": {"schema": {"type": "string", "format": "binary"}}},
        "headers": {
            PREVIEW_DISPLAY_HEADER: {
                "description": "Exact PNG display transform, including unscaled original RGB display codes. "
                               "The pixels of a smaller picture are means of the pixels that this transform gives (docs/display.md).",
                "content": {"application/json": {"schema": {
                    "$ref": "#/components/schemas/RegionPreviewDisplayMetadata",
                }}},
            },
        },
    },
}
