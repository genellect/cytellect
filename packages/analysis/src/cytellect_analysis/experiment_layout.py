"""Experiment design 2.0.0: the groups in the order of the figure, and the independent experiments or animals.

The design is what the folders and names say, or a pasted table, corrected by the researcher; every group and experiment
keeps where it was read. It need not be complete: an image can be without its group or its experiment. What that means for
the comparison is decided here and in experiment_comparison_result.py, once for the screen and for a saved figure:

- An image is compared when its group is known, and its level where the images have a further difference (a cell line, a
  time). A further difference is never averaged over: each of its levels has its own groups in the figure.
- What no image has yet does not count: a further difference without any level is not in the figure, levels alone are its
  groups, and while neither is known all images are one group. Runs and animals are counted all the same.
- A run holds what was done together, so its groups are matched. An animal matches groups only when it holds several.

See docs/methods.md, "Experiment design 2.0.0". Versions 1.0.0 and 1.1.0 are in experiment_design.py.
"""
from __future__ import annotations

import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from typing import Annotated, Any, Literal

from pydantic import Field, FiniteFloat, field_validator, model_validator

from .region_contracts import RegionFieldMetadata
from .regions import Id, RegionModel

VERSION = "2.0.0"
SEPARATOR = " · "
UNGROUPED = "All images"  # the name of the one group while neither a group nor a level is known
Name = Annotated[str, Field(min_length=1, max_length=80)]
LONGEST_UNIT = 190  # of the 200 characters that `RegionFieldMetadata` holds: a number such as " (12)" may follow


def _absent(value) -> bool:
    return value is None


def _empty(value) -> bool:
    return not value


def _written(value: str) -> str:
    """A name as it stands in a figure: nothing around it, and no line breaks or other control characters."""
    if value != value.strip() or any(ord(char) < 32 for char in value):
        raise ValueError("experiment_design_invalid_label")
    return unicodedata.normalize("NFC", value)  # a folder of a Mac and one of Windows look alike and differ in their bytes


class LabelSource(RegionModel):
    """Where a name was read, as it is written there. The researcher's own words have none."""
    place: Literal["folder", "name", "table"]
    text: Annotated[str, Field(min_length=1, max_length=200)]


class ExperimentLabel(RegionModel):
    """A group, a level of the further difference, a run or an animal."""
    id: Id
    label: Name
    read_from: LabelSource | None = Field(default=None, exclude_if=_absent)

    @field_validator("label", mode="before")
    @classmethod
    def one_form(cls, value):
        """A folder of a Mac and one of Windows look alike and differ in their bytes. Its length is that of the form that is kept."""
        return unicodedata.normalize("NFC", value) if isinstance(value, str) else value

    @field_validator("label")
    @classmethod
    def clean_label(cls, value):
        return _written(value)


class FurtherDifference(RegionModel):
    """What differs between the images beside the groups (a cell line, a genotype, a time)."""
    label: Name | None = None
    levels: Annotated[list[ExperimentLabel], Field(min_length=1, max_length=50)]


class ImagePlace(RegionModel):
    """What is known of an image; None where nothing says it."""
    group_id: Id | None = None
    level_id: Id | None = None
    unit_id: Id | None = None


class ComparedGroup(RegionModel):
    """One group of the figure: a group, in one level when there is a further difference. A level alone while no image has a
    group, and all images while no image has either."""
    group_id: Id | None = None
    level_id: Id | None = None


Contrasts = Annotated[list[Annotated[list[ComparedGroup], Field(min_length=2, max_length=2)]], Field(max_length=100)]


class ExperimentLayout(RegionModel):
    version: Literal["2.0.0"]
    # In the order of the figure; a 96-well plate can have one for every well.
    groups: Annotated[list[ExperimentLabel], Field(max_length=100)]
    control_group_id: Id | None = None
    second: FurtherDifference | None = None
    # What n counts.
    unit: Literal["run", "animal"] = "run"
    units: Annotated[list[ExperimentLabel], Field(max_length=5000)] = Field(default_factory=list)
    fields: Annotated[dict[Id, ImagePlace], Field(max_length=5000)] = Field(default_factory=dict)
    # What the researcher calls a stain, by channel, where the file has another name for it or none (Cy3: NPM1). It is a
    # name alone: outlines and values do not change with it.
    stains: Annotated[dict[Id, Name], Field(max_length=64)] = Field(default_factory=dict, exclude_if=_empty)
    # How far the researcher moved the limit of the positive nuclei, by channel: 1 is twice as bright, -1 half (positive_nuclei.py).
    shifts: Annotated[dict[Id, Annotated[FiniteFloat, Field(ge=-10, le=10)]], Field(max_length=64)] = Field(default_factory=dict, exclude_if=_empty)
    # What the figure shows, in the words of the screen (``brightness c2``): it opens again with the measure that was chosen.
    measure: Name | None = Field(default=None, exclude_if=_absent)
    # The differences a − b that the researcher chose in the figure, each as [a, b], in the place of those that follow from the
    # control. One whose group has no image any more is passed over (``comparison_of``).
    contrasts: Contrasts | None = Field(default=None, exclude_if=_absent)
    # The researcher asked for the p values that two runs or animals give; without this they need three.
    p_from: Literal[2] | None = Field(default=None, exclude_if=_absent)

    @field_validator("stains")
    @classmethod
    def clean_stains(cls, value):
        return {channel: _written(name) for channel, name in value.items()}

    @model_validator(mode="after")
    def consistent(self):
        levels = self.second.levels if self.second is not None else []
        for named in (self.groups, levels, self.units):
            if len({one.id for one in named}) != len(named):
                raise ValueError("experiment_design_duplicate")
        # Two groups of one name could not be told apart in the figure. Animals are often numbered anew in every group.
        if any(len({one.label for one in named}) != len(named) for named in (self.groups, levels)):
            raise ValueError("experiment_design_duplicate")
        groups, stages, units = ({one.id for one in named} for named in (self.groups, levels, self.units))
        if self.control_group_id is not None and self.control_group_id not in groups:
            raise ValueError("experiment_design_unknown_group")
        for place in self.fields.values():
            if place.group_id is not None and place.group_id not in groups:
                raise ValueError("experiment_design_unknown_group")
            if place.level_id is not None and place.level_id not in stages:
                raise ValueError("experiment_design_unknown_level")
            if place.unit_id is not None and place.unit_id not in units:
                raise ValueError("experiment_design_unknown_run")
        for one in (own for pair in self.contrasts or [] for own in pair):
            if one.group_id is not None and one.group_id not in groups:
                raise ValueError("experiment_design_unknown_group")
            if one.level_id is not None and one.level_id not in stages:
                raise ValueError("experiment_design_unknown_level")
        names = [level + SEPARATOR + group for level in (one.label for one in levels) for group in (one.label for one in self.groups)]
        if len(set(names)) != len(names):
            raise ValueError("experiment_design_duplicate")
        return self

    def standing(self, images: Iterable[str] = ()) -> dict[str, ComparedGroup]:
        """The group of the figure in which every image stands, of those that are placed or in ``images``. What no image has
        yet, a group or a level, does not count; an image without what others have stands in none."""
        places = {fid: self.fields.get(fid, ImagePlace()) for fid in sorted({*self.fields, *images})}
        grouped = any(place.group_id is not None for place in places.values())
        leveled = any(place.level_id is not None and (place.group_id is not None or not grouped) for place in places.values())
        return {fid: ComparedGroup(group_id=place.group_id if grouped else None, level_id=place.level_id if leveled else None)
                for fid, place in places.items() if not (grouped and place.group_id is None or leveled and place.level_id is None)}

    def compared(self) -> list[ComparedGroup]:
        """The groups of the figure in their order, level by level: those that hold an image."""
        held = {(own.group_id, own.level_id) for own in self.standing().values()}
        levels = [None, *(one.id for one in self.second.levels)] if self.second is not None else [None]
        return [ComparedGroup(group_id=group, level_id=level) for level in levels for group in [None, *(one.id for one in self.groups)]
                if (group, level) in held] or [ComparedGroup()]

    def name_of(self, compared: ComparedGroup) -> str:
        """The name of a group in the figure: the level first when there is a further difference (HeLa · Drug)."""
        levels = self.second.levels if self.second is not None else []
        names = [one.label for one in levels if one.id == compared.level_id] + [one.label for one in self.groups if one.id == compared.group_id]
        return SEPARATOR.join(names) or UNGROUPED


def _called(design: ExperimentLayout, held: dict[str, set[tuple[str | None, str | None]]]) -> dict[str, str]:
    """The name of every run or animal that holds an image. Animals numbered anew in every group have the same names: the
    groups then tell them apart, the first of them where there are many; where they are numbered anew in every level too, the
    level as well, where the name has room for it. What is still alike gets a number. ``held``: where each of them stands, by
    group and level."""
    units = [unit for unit in design.units if unit.id in held]
    alike, names = Counter(unit.label for unit in units), {}
    for unit in units:
        own = [group.label for group in design.groups if any(group.id == held_in for held_in, _ in held[unit.id])] if alike[unit.label] > 1 else []
        names[unit.id] = SEPARATOR.join((unit.label, own[0])) + (f" +{len(own) - 1}" if len(own) > 1 else "") if own else unit.label
    alike = Counter(names.values())
    used: set[str] = set()
    numbered: Counter[str] = Counter()
    for unit in units:
        first, levels = names[unit.id], {level for _, level in held[unit.id]}
        if alike[first] > 1 and len(levels) == 1 and None not in levels:
            longer = SEPARATOR.join((unit.label, design.name_of(ComparedGroup(level_id=levels.pop())))) + first[len(unit.label):]
            first = longer if len(longer) <= LONGEST_UNIT else first
        name = first
        while name in used:
            numbered[first] += 1
            name = f"{first} ({numbered[first] + 1})"
        used.add(name)
        names[unit.id] = name
    return names


def field_metadata(design: ExperimentLayout, images: Iterable[str] = ()) -> dict[str, RegionFieldMetadata]:
    """What the comparison reads of every image: its group (``condition``), its experiment or animal
    (``experimental_unit``), and what matches it with other groups (``pair``). Nothing is set for an image whose group is not
    known while others have one. ``images``: those of the analysis, also what the design does not name."""
    standing = design.standing(images)
    units = {fid: place.unit_id for fid, place in design.fields.items() if place.unit_id is not None and fid in standing}
    held: dict[str, set[tuple[str | None, str | None]]] = defaultdict(set)
    for fid, unit in units.items():
        held[unit].add((standing[fid].group_id, standing[fid].level_id))
    called = _called(design, held)
    names = {(one.group_id, one.level_id): design.name_of(one) for one in design.compared()}
    metadata = {fid: RegionFieldMetadata() for fid in sorted({*design.fields, *images})}
    for fid, group in standing.items():
        condition, unit_id = names[group.group_id, group.level_id], units.get(fid)
        if unit_id is None:
            metadata[fid] = RegionFieldMetadata(condition=condition)
            continue
        matched = design.unit == "run" or len(held[unit_id]) > 1
        metadata[fid] = RegionFieldMetadata(condition=condition, experimental_unit=called[unit_id], pair=called[unit_id] if matched else None)
    return metadata


def comparison_of(design: ExperimentLayout, contrasts: Sequence[Sequence[ComparedGroup]] | None = None) -> dict[str, Any]:
    """The groups, the control and the differences of a comparison request 3.0.0. ``contrasts``: the pairs [a, b] that the
    researcher chose, each once; those of the design where none are given. Without them every group is compared with the
    control, within each level of a further difference."""
    compared, contrasts = design.compared(), design.contrasts if contrasts is None else contrasts
    names = {(one.group_id, one.level_id): design.name_of(one) for one in compared}
    request: dict[str, Any] = {"conditions": list(names.values()), "control": None, "contrasts": None, "unit": design.unit}
    if contrasts is not None:
        pairs = {frozenset(pair): pair for pair in reversed([[(one.group_id, one.level_id) for one in pair] for pair in contrasts])}
        return {**request, "contrasts": [[names[a], names[b]] for a, b in reversed(pairs.values()) if a in names and b in names and a != b]}
    if design.second is None or compared[0].level_id is None or compared[0].group_id is None:
        return {**request, "control": names.get((design.control_group_id, None)) if design.control_group_id is not None else None}
    chosen = []
    for level in design.second.levels:
        own = [one.group_id for one in compared if one.level_id == level.id]
        control = design.control_group_id if design.control_group_id in own else own[0] if len(own) == 2 else None
        chosen += [[names[group, level.id], names[control, level.id]] for group in own if control is not None and group != control]
    return {**request, "contrasts": chosen}
