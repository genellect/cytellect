"""Experiment design 2.0.0: the groups in the order of the figure, and the independent experiments or animals.

The design is what the folders and names say, or a pasted table, corrected by the researcher; every group and experiment
keeps where it was read. It need not be complete: an image can be without its group or its experiment. What that means for
the comparison is decided here and in experiment_comparison_result.py, once for the screen and for a saved figure:

- An image is compared when its group is known, and its level where the images have a further difference (a cell line, a
  time). A further difference is never averaged over: each of its levels has its own groups in the figure.
- A run holds what was done together, so its groups are matched. An animal matches groups only when it holds several.

See docs/methods.md, "Experiment design 2.0.0". Versions 1.0.0 and 1.1.0 are in experiment_design.py.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from typing import Annotated, Any, Literal

from pydantic import Field, field_validator, model_validator

from .region_contracts import RegionFieldMetadata
from .regions import Id, RegionModel

VERSION = "2.0.0"
SEPARATOR = " · "
Name = Annotated[str, Field(min_length=1, max_length=80)]


def _absent(value) -> bool:
    return value is None


class LabelSource(RegionModel):
    """Where a name was read, as it is written there. The researcher's own words have none."""
    place: Literal["folder", "name", "table"]
    text: Annotated[str, Field(min_length=1, max_length=200)]


class ExperimentLabel(RegionModel):
    """A group, a level of the further difference, a run or an animal."""
    id: Id
    label: Name
    read_from: LabelSource | None = Field(default=None, exclude_if=_absent)

    @field_validator("label")
    @classmethod
    def clean_label(cls, value):
        if value != value.strip() or any(ord(char) < 32 for char in value):
            raise ValueError("experiment_design_invalid_label")
        return value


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
    """One group of the figure: a group, in one level when there is a further difference."""
    group_id: Id
    level_id: Id | None = None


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
        names = [self.name_of(one) for one in self.compared(every=True)]
        if len(set(names)) != len(names):
            raise ValueError("experiment_design_duplicate")
        return self

    def compared(self, *, every: bool = False) -> list[ComparedGroup]:
        """The groups of the figure in their order, level by level: those that hold an image, or with ``every`` all."""
        held = {(place.group_id, place.level_id if self.second is not None else None) for place in self.fields.values()}
        return [ComparedGroup(group_id=group.id, level_id=level)
                for level in ([own.id for own in self.second.levels] if self.second is not None else [None])
                for group in self.groups if every or (group.id, level) in held]

    def name_of(self, compared: ComparedGroup) -> str:
        """The name of a group in the figure: the level first when there is a further difference (HeLa · Drug)."""
        group = next(one.label for one in self.groups if one.id == compared.group_id)
        if self.second is None or compared.level_id is None:
            return group
        return next(one.label for one in self.second.levels if one.id == compared.level_id) + SEPARATOR + group


def field_metadata(design: ExperimentLayout) -> dict[str, RegionFieldMetadata]:
    """What the comparison reads of every image: its group (``condition``), its experiment or animal
    (``experimental_unit``), and what matches it with other groups (``pair``). Without a group nothing is set."""
    names = {(one.group_id, one.level_id): design.name_of(one) for one in design.compared()}
    placed = {fid: name for fid, place in design.fields.items()
              if (name := names.get((place.group_id or "", place.level_id if design.second is not None else None))) is not None}
    held: dict[str, set[str]] = defaultdict(set)
    for fid, name in placed.items():
        if (unit := design.fields[fid].unit_id) is not None:
            held[unit].add(name)
    # Animals numbered anew in every group have the same names; the group then tells them apart.
    labels = {unit.id: unit.label for unit in design.units}
    alike = Counter(labels[unit] for unit in held)
    called: dict[str, str] = {}
    for unit in (one.id for one in design.units if one.id in held):
        name = labels[unit] if alike[labels[unit]] == 1 else SEPARATOR.join((labels[unit], *sorted(held[unit])))
        called[unit] = name if name not in called.values() else f"{name} ({unit})"
    metadata = {}
    for fid, place in sorted(design.fields.items()):
        name, unit_id = placed.get(fid), place.unit_id
        own = called[unit_id] if name is not None and unit_id is not None else None
        matched = unit_id is not None and (design.unit == "run" or len(held[unit_id]) > 1)
        metadata[fid] = RegionFieldMetadata(condition=name, experimental_unit=own, pair=own if matched else None)
    return metadata


def comparison_of(design: ExperimentLayout, contrasts: Sequence[Sequence[ComparedGroup]] | None = None) -> dict[str, Any]:
    """The groups, the control and the differences of a comparison request 3.0.0. ``contrasts``: the pairs [a, b] that the
    researcher chose. Without them every group is compared with the control, within each level of a further difference."""
    compared = design.compared()
    names = {(one.group_id, one.level_id): design.name_of(one) for one in compared}
    request: dict[str, Any] = {"conditions": list(names.values()), "control": None, "contrasts": None, "unit": design.unit}
    if contrasts is not None:
        pairs = [[(one.group_id, one.level_id) for one in pair] for pair in contrasts]
        return {**request, "contrasts": [[names[a], names[b]] for a, b in pairs if a in names and b in names and a != b]}
    if design.second is None:
        return {**request, "control": names.get((design.control_group_id or "", None))}
    chosen = []
    for level in design.second.levels:
        own = [one.group_id for one in compared if one.level_id == level.id]
        control = design.control_group_id if design.control_group_id in own else own[0] if len(own) == 2 else None
        chosen += [[names[group, level.id], names[control, level.id]] for group in own if control is not None and group != control]
    return {**request, "contrasts": chosen}
