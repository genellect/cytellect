"""How the brightness of the compared images is decided (brightness/1.0.0): what is subtracted, what is divided, and which
experiments cannot be told from their settings.

Nothing is read from a file and no pixel is looked at. For one colour it takes the images with their place in the experiment,
the background that the measurement found in each and the settings that the files record, and says

- whether the brightness of all of them is taken above their background, or of none (``decide_brightness``): never a mixture;
- what every value is multiplied by: the exposure of a camera when it differs, the distance of the planes of a stack;
- in which experiments the groups were taken with other settings, and which differences have no P value for that reason
  (``settings_between_groups``). Those experiments are named and drawn; nothing is left out by itself.

The answers hold codes with their numbers and no sentences: the screen, the legend and the Methods write the words. The
definitions and the images that they were tried on: docs/methods.md, "How brightness is decided 1.0.0".
"""
from __future__ import annotations

import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Annotated, Any, Literal

from pydantic import Field, FiniteFloat

from .acquisition_record import SETTING_TOLERANCE, _groups, record_of
from .regions import Id, RegionModel

VERSION: Literal["brightness/1.0.0"] = "brightness/1.0.0"
# Two groups can be compared when at least half of their images were taken alike (as in region comparison 3.0.0).
ALIKE = .5
# A stack that shows this much less of the depth than another one lacks a part of the light (docs/methods.md).
DEPTH_TOLERANCE = .25

Positive = Annotated[FiniteFloat, Field(gt=0)]
Name = Annotated[str, Field(min_length=1, max_length=200)]
Item = Literal["exposure_ms", "gain", "binning", "detector", "light_power", "pinhole_um", "scanned", "objective_na", "objective_magnification",
               "storage", "exported", "stack", "planes", "step_um", "depth_um"]
Pair = tuple[str, str]
Held = dict[str, dict[str | None, list[str]]]  # the images by group and experiment
Other = dict[str | None, tuple[set[Item], set[str]]]  # by experiment: what was taken in another way, and of which groups
# Settings that change the numbers of an image in a way that nobody can undo afterwards.
NEVER_CORRECTED: tuple[Item, ...] = ("gain", "binning", "detector", "light_power", "pinhole_um", "scanned", "objective_na", "objective_magnification",
                                    "storage", "exported")


class ImageSettings(RegionModel):
    """What the file of an image records about one colour; None where it says nothing."""
    exposure_ms: Positive | None = None
    gain: FiniteFloat | None = None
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


class BrightnessImage(RegionModel):
    """An image with its place in the experiment. ``background``: its level in the values that were measured (for a stack that
    of the added planes), or None when none was found."""
    field_id: Id
    group: Name | None = None
    unit: Name | None = None
    background: FiniteFloat | None = None
    settings: ImageSettings = ImageSettings()
    # Whether nuclei of the image hold pixels at the upper limit of the camera or the file.
    saturated: bool = False


class ImageBrightness(RegionModel):
    """What becomes of the measured values of one image: (value - background) * factor."""
    background: FiniteFloat | None
    # "unit": no background was found in the image, and that of the images beside it is used.
    background_from: Literal["image", "unit"] | None
    factor: Positive


class SettingValue(RegionModel):
    value: FiniteFloat | bool | str
    field_ids: list[Id]


class SettingLeft(RegionModel):
    """A recorded setting that differs between the images and that the brightness is not corrected for."""
    item: Item
    values: Annotated[list[SettingValue], Field(min_length=2)]


class BrightnessNote(RegionModel):
    """One thing to be said. The words are written where it is shown (``BESIDE``, the legend, the Methods).

    ``fields``: how many images it is about, ``of`` how many are compared. ``times``: how much longer the exposure of ``units``
    was than that of the others, None when it is not one number."""
    code: Literal["settings_differ", "settings_differ_in_units", "exported_pictures", "exposure_differs", "above_background",
                  "background_of_unit", "as_recorded", "scaled_to_exposure", "saturated_where_scaled", "sum_along_z", "mean_along_z"]
    units: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    items: list[Item] = Field(default_factory=list)
    fields: int | None = None
    of: int | None = None
    times: Positive | None = None
    corrected: bool | None = None
    exposure_ms: Positive | None = None
    planes: list[int] = Field(default_factory=list)
    step_um: list[Positive] = Field(default_factory=list)


# The codes that stand beside the figure, in the order in which they matter, after the lines about n. All of them, and the
# others, are said in the legend and in the Methods.
BESIDE = ("settings_differ", "settings_differ_in_units", "exported_pictures", "exposure_differs")


class BrightnessDecision(RegionModel):
    version: Literal["brightness/1.0.0"] = VERSION
    # Of all compared images alike.
    basis: Literal["above_background", "as_recorded"]
    # The images in which no background was found, nor in any that was taken like them in the same experiment.
    without_background: list[Id]
    # The exposure that the values are brought to; None when they are left as they are.
    exposure_ms: Positive | None
    # The brightness of a stack is the sum over its planes times their distance (true), their plain sum or, without a background,
    # their mean (false). None: single planes.
    per_um: bool | None
    images: dict[Id, ImageBrightness]
    settings_left: list[SettingLeft]
    # Whether the same number means the same in all images: none of their recorded settings is left.
    comparable: bool
    notes: list[BrightnessNote]


class OtherSettings(RegionModel):
    """An experiment or an animal that was taken in another way: drawn hollow, and offered to be left out. ``unit`` is None
    for images of which no experiment is known."""
    unit: str | None
    items: list[Item]
    conditions: list[str]


class SettingsBetweenGroups(RegionModel):
    units: list[OtherSettings]
    # The differences [a, b] that may come from the settings alone: they have no P value.
    withheld: list[Annotated[list[str], Field(min_length=2, max_length=2)]]
    notes: list[BrightnessNote]


def settings_of(image_info: Mapping[str, Any], channel_id: str, storage: str | None = None) -> ImageSettings:
    """The settings of one colour from what is saved of an image: its acquisition record, and how it was read."""
    record = record_of(image_info)
    channel = (record.get("channels") or {}).get(channel_id) or {}
    reading = image_info.get("reading") or {}
    heights = reading.get("heights") or {}
    planes = heights["last"] - heights["first"] + 1 if heights.get("mode") == "projection" else 1
    return ImageSettings.model_validate({
        **{name: channel.get(name) for name in ("exposure_ms", "gain", "binning", "detector", "light_power", "pinhole_um", "scanned")},
        **{name: record.get(name) for name in ("objective_na", "objective_magnification")},
        "storage": storage, "planes": planes, "step_um": heights.get("step_um") if planes > 1 else None, "exported": reading.get("exported") is not None})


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
        if a is None or b is None or len(_ways({"a": a, "b": b})) > 1:
            return False
    return True


def _filled(images: Sequence[BrightnessImage], name: str) -> dict[str, float | None]:
    """A setting of every image. Where a file does not record it, that of its experiment when all the others there agree."""
    own = {image.field_id: getattr(image.settings, name) for image in images}
    units = {image.field_id: image.unit for image in images}
    held: dict[str | None, list[tuple[Any, list[str]]]] = {
        unit: _ways({fid: value for fid, value in own.items() if units[fid] == unit}) for unit in {units[fid] for fid in own}}
    return {fid: value if value is not None else held[units[fid]][0][0] if len(held[units[fid]]) == 1 else None for fid, value in own.items()}


def _backgrounds(images: Sequence[BrightnessImage]) -> dict[str, tuple[float, Literal["image", "unit"]] | None]:
    """The background of every image: its own, or the middle one of the images of its experiment that were taken like it."""
    def beside(image: BrightnessImage) -> list[float]:
        return [other.background for other in images if other.background is not None and other.unit == image.unit and _alike(other.settings, image.settings)]
    return {image.field_id: (image.background, "image") if image.background is not None else
            (statistics.median(found), "unit") if (found := beside(image)) else None for image in images}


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
    found = [(name, _ways(own, DEPTH_TOLERANCE if name == "depth_um" else SETTING_TOLERANCE)) for name, own in values.items()]
    return [SettingLeft(item=name, values=[SettingValue(value=value, field_ids=sorted(members)) for value, members in ways]) for name, ways in found if len(ways) > 1]


def decide_brightness(images: Sequence[BrightnessImage]) -> BrightnessDecision:
    """What is subtracted from the values of the compared images and what they are multiplied by, alike for all of them."""
    if not images or len({image.field_id for image in images}) != len(images):
        raise ValueError("brightness_images_invalid")
    backgrounds, count = _backgrounds(images), len(images)
    missing = sorted(fid for fid, found in backgrounds.items() if found is None)
    above, exported = not missing, [image.field_id for image in images if image.settings.exported]
    notes: list[BrightnessNote] = []

    exposures = _filled([image for image in images if not image.settings.scanned], "exposure_ms")
    taken = _ways(exposures)
    # Only a value above the background grows with the exposure. An exposure that is not known cannot be divided by, and a
    # picture made for looking at does not hold the values of the camera.
    scaled = above and not exported and len(taken) > 1 and len(exposures) == count and None not in exposures.values()
    usual = max(taken, key=lambda way: (len(way[1]), -way[0]))[0] if taken else None
    times = {fid: value / usual for value, members in taken for fid in members} if usual is not None else {}

    stacks = [image for image in images if image.settings.planes > 1]
    steps = _filled(stacks, "step_um")
    per_um = above and None not in steps.values() if stacks else None

    def factor(image: BrightnessImage) -> float:
        found = 1 / times[image.field_id] if scaled else 1.0
        if image.settings.planes > 1:
            found *= (steps[image.field_id] or 1.0) if per_um else 1.0 if above else 1 / image.settings.planes
        return found

    if exported:
        notes.append(BrightnessNote(code="exported_pictures", fields=len(exported), of=count))
    if len(taken) > 1:
        other = [image for image in images if times.get(image.field_id, 1.0) != 1.0]
        by_unit = _ways({image.field_id: times[image.field_id] for image in other})
        notes.append(BrightnessNote(code="exposure_differs", units=sorted({image.unit for image in other if image.unit is not None}), fields=len(other), of=count,
                                    times=by_unit[0][0] if len(by_unit) == 1 else None, corrected=scaled))
    borrowed = [fid for fid, found in backgrounds.items() if found is not None and found[1] == "unit"]
    if above:
        notes.append(BrightnessNote(code="above_background", of=count))
        if borrowed:
            notes.append(BrightnessNote(code="background_of_unit", fields=len(borrowed), of=count))
    else:
        notes.append(BrightnessNote(code="as_recorded", fields=len(missing), of=count))
    if scaled:
        notes.append(BrightnessNote(code="scaled_to_exposure", exposure_ms=usual))
        if cut := {str(image.unit) for image in images if image.saturated and times[image.field_id] > 1 and image.unit is not None}:
            notes.append(BrightnessNote(code="saturated_where_scaled", units=sorted(cut)))
    if stacks:
        numbers = sorted({image.settings.planes for image in stacks})
        notes.append(BrightnessNote(code="sum_along_z" if above else "mean_along_z", planes=numbers if len(numbers) < 3 else [numbers[0], numbers[-1]],
                                    step_um=[value for value, _ in _ways(steps)] if per_um else []))
    left = _left(images, above=above, exposure=not scaled, step=not per_um)
    return BrightnessDecision(
        basis="above_background" if above else "as_recorded", without_background=missing, exposure_ms=usual if scaled else None, per_um=per_um,
        images={image.field_id: ImageBrightness(background=found[0] if above and found is not None else None, background_from=found[1] if above and found is not None else None,
                                                factor=factor(image)) for image in images for found in [backgrounds[image.field_id]]},
        settings_left=left, comparable=not left, notes=notes)


def _shares(way: Mapping[str, int], units: Iterable[Iterable[str]]) -> dict[int, float]:
    """What part of a group was taken in each way. Every experiment counts alike, whatever its number of images."""
    known = [own for fields in units if (own := [way[fid] for fid in fields if fid in way])]
    shares: dict[int, float] = defaultdict(float)
    for own in known:
        for value in own:
            shares[value] += 1 / len(own) / len(known)
    return shares


def _common(way: Mapping[str, int], first: Iterable[Iterable[str]], second: Iterable[Iterable[str]]) -> float:
    """The part of two groups that was taken alike: 1 for all of it, 0 for none, 1 also where one of them records nothing."""
    a, b = _shares(way, first), _shares(way, second)
    return math.fsum(min(share, b.get(value, 0)) for value, share in a.items()) if a and b else 1.0


def settings_between_groups(images: Sequence[BrightnessImage], decision: BrightnessDecision, pairs: Sequence[Pair], *, matched: bool) -> SettingsBetweenGroups:
    """Which experiments hold groups that were taken with other settings, and which differences that leaves without a P value.

    ``pairs``: the differences [a, b] that are asked for. ``matched``: whether the groups are compared within the experiments
    (or animals); else over all of them. ``images``: those that the comparison uses."""
    ways: dict[Item, dict[str, int]] = {left.item: {fid: index for index, value in enumerate(left.values) for fid in value.field_ids}
                                        for left in decision.settings_left}
    held: Held = defaultdict(lambda: defaultdict(list))
    for image in images:
        if image.group is not None:
            held[image.group][image.unit].append(image.field_id)
    other: Other = defaultdict(lambda: (set(), set()))
    withheld: list[Pair] = []
    for a, b in pairs:
        if a not in held or b not in held:
            continue
        units_of = {unit: ([held[a][unit]], [held[b][unit]]) for unit in held[a] if unit in held[b]} if matched else {None: (list(held[a].values()), list(held[b].values()))}
        alike = {unit: {item: _common(way, *sides) for item, way in ways.items()} for unit, sides in units_of.items()}
        if alike and max(min(own.values(), default=1.0) for own in alike.values()) < ALIKE:
            withheld.append((a, b))
        for unit, own in alike.items():
            if matched and (items := {item for item, share in own.items() if share < 1 - 1e-9}):
                other[unit][0].update(items)
                other[unit][1].update((a, b))
    if not matched:
        _apart(ways, held, {group for pair in pairs if pair not in withheld for group in pair}, other)
    order = list(held)
    units = [OtherSettings(unit=unit, items=sorted(items), conditions=sorted(conditions, key=order.index))
             for unit, (items, conditions) in sorted(other.items(), key=lambda own: (own[0] is None, own[0]))]
    notes: list[BrightnessNote] = []
    if withheld:
        named = {left.item for left in decision.settings_left} if not matched else {item for unit in units for item in unit.items}
        notes.append(BrightnessNote(code="settings_differ", conditions=sorted({a for a, _ in withheld}, key=order.index), items=sorted(named)))
    partly = [unit for unit in units if any({a, b} <= set(unit.conditions) and (a, b) not in withheld for a, b in pairs)] if matched else units
    if partly:
        notes.append(BrightnessNote(code="settings_differ_in_units", units=[unit.unit for unit in partly if unit.unit is not None],
                                    items=sorted({item for unit in partly for item in unit.items}),
                                    conditions=sorted({group for unit in partly for group in unit.conditions}, key=order.index)))
    return SettingsBetweenGroups(units=units, withheld=[[a, b] for a, b in withheld], notes=notes)


def _apart(ways: Mapping[Item, Mapping[str, int]], held: Held, groups: set[str], other: Other) -> None:
    """Animals that hold one group each: those that were not taken like most of the others."""
    for item, way in ways.items():
        shares = {(group, unit): _shares(way, [fields]) for group in groups for unit, fields in held[group].items()}
        total: Counter[int] = Counter()
        for own in shares.values():
            total.update(own)
        ranked = total.most_common(2)
        if len(ranked) > 1 and ranked[0][1] > ranked[1][1] + 1e-9:
            for (group, unit), own in shares.items():
                if own and own.get(ranked[0][0], 0) < 1 - 1e-9:
                    other[unit][0].add(item)
                    other[unit][1].add(group)
