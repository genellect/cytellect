"""How the brightness of the compared images is decided (brightness/1.0.0): what is subtracted and what is divided.

Nothing is read from a file and no pixel is looked at. For one colour it takes the images with their experiment, the
background that the measurement found in each and the settings that the files record, and says

- whether the brightness of all of them is taken above their background, or of none: never a mixture;
- what every value is multiplied by: the exposure of a camera when it differs, the distance of the planes of a stack;
- which recorded settings differ all the same (``settings_left``). What that means for two groups is decided with
  everything else that the files say about them, in experiment_comparison_images.py.

The definitions and the images that they were tried on: docs/methods.md, "How brightness is decided 1.0.0".
"""
from __future__ import annotations

import re
import statistics
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal

from pydantic import Field, FiniteFloat

from .acquisition_record import (
    CHANNEL_ITEMS,
    FIELD_ITEMS,
    SETTING_TOLERANCE,
    _groups,
    record_of,
    tolerance_of,
)
from .acquisition_record import taken_alike as classes_of
from .import_words import for_a_screen
from .regions import Id, RegionModel

VERSION: Literal["brightness/1.0.0"] = "brightness/1.0.0"
# A stack that shows this much less of the depth than another one lacks a part of the light (docs/methods.md).
DEPTH_TOLERANCE = .25
# How far two exposure times that nothing was corrected for may lie apart for one limit between positive and negative nuclei: from
# there on an experiment is named for them (experiment_comparison_images.NAMED_EXPOSURE).
EXPOSURE_ALIKE = .10
# With less free place than this an image is crowded: in a quarter of such pieces of public images the background of a colour other than
# the nuclear one is too high by more than a tenth of the bright nuclei (docs/methods.md).
CROWDED = .4

Positive = Annotated[FiniteFloat, Field(gt=0)]
Name = Annotated[str, Field(min_length=1, max_length=200)]
Item = Literal["exposure_ms", "gain", "digital_gain", "binning", "detector", "light_power", "pinhole_um", "scanned", "objective_na", "objective_magnification",
               "storage", "exported", "stack", "planes", "step_um", "depth_um"]
# Settings that change the numbers of an image in a way that nobody can undo afterwards.
NEVER_CORRECTED: tuple[Item, ...] = ("gain", "digital_gain", "binning", "detector", "light_power", "pinhole_um", "scanned", "objective_na",
                                    "objective_magnification", "storage", "exported")


# Detectors of a scanner by the names that files give them; a camera has none of these.
_SCANNERS = re.compile(r"\b(?:PMT|HyD|GaAsP|APD|photomultiplier|Airyscan)", re.IGNORECASE)


class ImageSettings(RegionModel):
    """What the file of an image records about one colour; None where it says nothing."""
    exposure_ms: Positive | None = None
    gain: FiniteFloat | None = None
    digital_gain: Positive | None = None
    binning: Name | None = None
    detector: Name | None = None
    # Of a laser or a lamp, in the unit of the file.
    light_power: Positive | None = None
    pinhole_um: Positive | None = None
    # Whether a laser went over the sample point by point. What such a microscope writes as its exposure is the time that the
    # whole image took, and says nothing of the light of a pixel: it is neither compared nor divided by.
    scanned: bool | None = None
    objective_na: Positive | None = None
    objective_magnification: Positive | None = None
    # How the file holds a value ("uint8", "uint16", "float32").
    storage: Name | None = None
    # How many planes along Z were added up, and how far they lie apart.
    planes: Annotated[int, Field(ge=1)] = 1
    step_um: Positive | None = None
    # A picture made for looking at (RGB, JPEG): its values may have been changed when it was written.
    exported: bool = False

    @property
    def may_be_scanned(self) -> bool:
        """Whether something speaks for a scanner although the file does not say what it was: a pinhole, or a detector that only a scanner
        has. A spinning disk has a pinhole and a camera. So the exposure is not divided by, and stays a setting that can differ."""
        return self.scanned is None and (self.pinhole_um is not None or self.detector is not None and _SCANNERS.search(self.detector) is not None)


class BrightnessImage(RegionModel):
    """An image with its experiment or animal. ``background``: its level in the values that were measured (for a stack that of
    the added planes), or None when none was found."""
    field_id: Id
    unit: Name | None = None
    background: FiniteFloat | None = None
    # How much of the image is free of cells, as far as the measurement looked for its background there; None where it is not known.
    free: Annotated[FiniteFloat, Field(ge=0, le=1)] | None = None
    settings: ImageSettings = ImageSettings()

    @property
    def crowded(self) -> bool:
        return self.free is not None and self.free < CROWDED


class ImageBrightness(RegionModel):
    """What becomes of the measured values of one image: (value - background) * factor."""
    background: FiniteFloat | None
    # "unit": no background was found in the image, or cells cover most of the place there, and that of the images beside it is used.
    background_from: Literal["image", "unit"] | None
    factor: Positive


class SettingValue(RegionModel):
    value: FiniteFloat | bool | str
    field_ids: list[Id]


class SettingLeft(RegionModel):
    """A recorded setting that differs between the images and that the brightness is not corrected for."""
    item: Item
    values: Annotated[list[SettingValue], Field(min_length=2)]


class ExposureTaken(RegionModel):
    exposure_ms: Positive
    field_ids: list[Id]


class StacksTaken(RegionModel):
    """The stacks among the images: the numbers of their planes and the distances of these, where they are known."""
    planes: Annotated[list[int], Field(min_length=1)]
    step_um: list[Positive]
    # True: the brightness is the sum over the planes times their distance. False: their plain sum, or without a background
    # their mean.
    per_um: bool


class BrightnessDecision(RegionModel):
    version: Literal["brightness/1.0.0"] = VERSION
    # Of all compared images alike.
    basis: Literal["above_background", "as_recorded"]
    # The images in which no background was found, nor in any that was taken like them in the same experiment. While there is
    # one, no image has its background subtracted.
    without_background: list[Id]
    # The images in which cells cover most of the place, and no image that was taken like them in the same experiment shows more:
    # their background can hold light of the cells.
    crowded: list[Id] = Field(default_factory=list, exclude_if=lambda images: not images)
    # The exposures where they differ, and the one that all values are brought to: None when they are left as they are.
    exposures: list[ExposureTaken]
    exposure_ms: Positive | None
    exported: list[Id]
    stacks: StacksTaken | None
    images: dict[Id, ImageBrightness]
    settings_left: list[SettingLeft]
    # Whether the same number means the same in all images: none of their recorded settings is left.
    comparable: bool


def taken_alike(decision: BrightnessDecision) -> dict[str, int]:
    """The images in classes that were taken with the same settings, the largest class as 0: by ``settings_left``, so that what
    was corrected for divides nothing, in the combinations in which the comparison of the groups looks at them
    (acquisition_record.taken_alike). An image whose file records none of them contradicts nothing and is in the largest class. An
    automatic exposure is hardly ever the same twice: where it is left, times within ``EXPOSURE_ALIKE`` are one setting."""
    ways = []
    for own in decision.settings_left:
        groups = [(value.value, value.field_ids) for value in own.values]
        if own.item == "exposure_ms":
            groups = _groups({fid: value for value, members in groups for fid in members}, EXPOSURE_ALIKE)
        ways.append({fid: index for index, (_, members) in enumerate(groups) for fid in members})
    return {**dict.fromkeys(decision.images, 0), **classes_of(decision.images, ways)}


def settings_of(image_info: Mapping[str, Any], channel_id: str, storage: str | None = None) -> ImageSettings:
    """The settings of one colour from what is saved of an image: its acquisition record, and how it was read."""
    record = record_of(image_info)
    channel = (record.get("channels") or {}).get(channel_id) or {}
    reading = image_info.get("reading") or {}
    heights = reading.get("heights") or {}
    planes = heights["last"] - heights["first"] + 1 if heights.get("mode") == "projection" else 1
    return ImageSettings.model_validate({
        **{name: channel.get(name) for name in CHANNEL_ITEMS}, **{name: record.get(name) for name in FIELD_ITEMS},
        "storage": storage, "planes": planes, "step_um": heights.get("step_um") if planes > 1 else None,
        "exported": image_info.get("input_mode") == "display-rgb" or for_a_screen(reading)})


def brightness(measured: float, of: ImageBrightness, pixels: float = 1.0) -> float:
    """A measured mean or median, or a sum over ``pixels`` pixels, as it is compared."""
    return (measured - pixels * of.background if of.background is not None else measured) * of.factor


def _ways(values: Mapping[str, Any], tolerance: float = SETTING_TOLERANCE) -> list[tuple[Any, list[str]]]:
    """The images by equal value; those without one are left out."""
    return _groups({fid: value for fid, value in values.items() if value is not None}, tolerance)


def _alike(first: ImageSettings, second: ImageSettings) -> bool:
    """Whether two images were taken with the same settings, as far as their files say the same things."""
    for name in ImageSettings.model_fields:
        a, b = getattr(first, name), getattr(second, name)
        if name == "exposure_ms" and first.scanned and second.scanned or a == b:
            continue
        if a is None or b is None or len(_ways({"a": a, "b": b}, tolerance_of(name, bool(first.scanned)))) > 1:
            return False
    return True


def _filled(images: Sequence[BrightnessImage], name: str) -> dict[str, float | None]:
    """A setting of every image. Where a file does not record it, that of its experiment when all the others there agree."""
    own = {image.field_id: getattr(image.settings, name) for image in images}
    units = {image.field_id: image.unit for image in images}
    held: dict[str | None, list[tuple[Any, list[str]]]] = {
        unit: _ways({fid: value for fid, value in own.items() if units[fid] == unit}) for unit in {units[fid] for fid in own}}
    return {fid: value if value is not None else held[units[fid]][0][0] if len(held[units[fid]]) == 1 else None for fid, value in own.items()}


def backgrounds_of(images: Sequence[BrightnessImage]) -> tuple[dict[str, tuple[float, Literal["image", "unit"]] | None], list[str]]:
    """The background of every image: its own, or the middle one of the images of its experiment that were taken like it. Where cells
    cover most of the place, what looks like the background holds light of the cells: such an image takes the background of
    the images beside it that show more, unless its own is lower. Also those for which there is no such image."""
    def beside(image: BrightnessImage) -> list[float]:
        alike = [other for other in images if other.background is not None and other.unit == image.unit and _alike(other.settings, image.settings)]
        return [other.background for other in alike if not other.crowded and other.background is not None]

    def any_beside(image: BrightnessImage) -> list[float]:
        return beside(image) or [other.background for other in images
                                 if other.background is not None and other.unit == image.unit and _alike(other.settings, image.settings)]
    found: dict[str, tuple[float, Literal["image", "unit"]] | None] = {}
    crowded = []
    for image in images:
        if image.background is None:
            found[image.field_id] = (statistics.median(others), "unit") if (others := any_beside(image)) else None
        else:
            found[image.field_id] = image.background, "image"
            if image.crowded and not (others := beside(image)):
                crowded.append(image.field_id)
            elif image.crowded and (level := statistics.median(others)) < image.background:
                found[image.field_id] = level, "unit"
    return found, sorted(crowded)


def _left(images: Sequence[BrightnessImage], *, above: bool, exposure: bool, step: bool) -> list[SettingLeft]:
    """The settings that differ and that nothing makes up for."""
    values: dict[Item, dict[str, Any]] = {name: {image.field_id: getattr(image.settings, name) for image in images} for name in NEVER_CORRECTED}
    if exposure:
        values["exposure_ms"] = {image.field_id: image.settings.exposure_ms for image in images if not image.settings.scanned}
    stacks = [image for image in images if image.settings.planes > 1]
    values["stack"] = {image.field_id: image.settings.planes > 1 for image in images}
    if not above:
        values["planes"] = {image.field_id: image.settings.planes for image in stacks}
    else:
        steps = _filled(stacks, "step_um")
        if step:
            values["step_um"] = dict(steps)
        values["depth_um"] = {image.field_id: own * (image.settings.planes - 1) for image in stacks if (own := steps[image.field_id]) is not None}
    scanned = any(image.settings.scanned for image in images)
    found = [(name, _ways(own, DEPTH_TOLERANCE if name == "depth_um" else tolerance_of(name, scanned))) for name, own in values.items()]
    return [SettingLeft(item=name, values=[SettingValue(value=value, field_ids=sorted(members)) for value, members in ways]) for name, ways in found if len(ways) > 1]


def decide_brightness(images: Sequence[BrightnessImage]) -> BrightnessDecision:
    """What is subtracted from the values of the compared images and what they are multiplied by, alike for all of them."""
    if not images or len({image.field_id for image in images}) != len(images):
        raise ValueError("brightness_images_invalid")
    backgrounds, crowded = backgrounds_of(images)
    missing = sorted(fid for fid, found in backgrounds.items() if found is None)
    above, exported = not missing, [image.field_id for image in images if image.settings.exported]

    exposures = _filled([image for image in images if not image.settings.scanned], "exposure_ms")
    taken = _ways(exposures)
    # Only a value above the background grows with the exposure. An exposure that is not known cannot be divided by, and a
    # picture made for looking at does not hold the values of the camera.
    scaled = above and not exported and not any(image.settings.may_be_scanned for image in images) and len(taken) > 1 and len(exposures) == len(images) and None not in exposures.values()
    usual = max(taken, key=lambda way: (len(way[1]), -way[0]))[0] if scaled else None
    times = {fid: value / usual for value, members in taken for fid in members} if usual is not None else {}

    stacks = [image for image in images if image.settings.planes > 1]
    steps = _filled(stacks, "step_um")
    per_um = bool(stacks) and above and None not in steps.values()

    def factor(image: BrightnessImage) -> float:
        found = 1 / times.get(image.field_id, 1.0)
        if image.settings.planes > 1:
            found *= (steps[image.field_id] or 1.0) if per_um else 1.0 if above else 1 / image.settings.planes
        return found

    left = _left(images, above=above, exposure=not scaled, step=not per_um)
    return BrightnessDecision(
        basis="above_background" if above else "as_recorded", without_background=missing, crowded=crowded if above else [],
        exposures=[ExposureTaken(exposure_ms=value, field_ids=sorted(members)) for value, members in taken] if len(taken) > 1 else [],
        exposure_ms=usual, exported=sorted(exported),
        stacks=StacksTaken(planes=sorted({image.settings.planes for image in stacks}), step_um=[value for value, _ in _ways(steps)], per_um=per_um) if stacks else None,
        images={image.field_id: ImageBrightness(background=found[0] if above and found is not None else None, background_from=found[1] if above and found is not None else None,
                                                factor=factor(image)) for image in images for found in [backgrounds[image.field_id]]},
        settings_left=left, comparable=not left)
