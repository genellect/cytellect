"""How a field was read from the files that a researcher chose, and how it is to be read instead (importing.py).

``FieldReading`` is saved with the field and copied into every analysis of it, so it holds facts and no sentences: what the
screens, the figures and the methods say about it comes from import_words.py. Planes, colours and times are counted from 0.
"""
from __future__ import annotations

import re
from typing import Annotated, Any, Literal, get_args

from pydantic import BeforeValidator, ConfigDict, Field, FiniteFloat, field_validator, model_validator

from .regions import Id, Label, RegionModel

VERSION: Literal["field-reading/1.0.0"] = "field-reading/1.0.0"
Count = Annotated[int, Field(ge=1)]
Number = Annotated[int, Field(ge=0)]
Text = Annotated[str, Field(min_length=1, max_length=300)]
UNKEPT = re.compile("[\x00\ud800-\udfff]")  # signs that no database keeps: a file may hold them, and its name may, too


def plain(said: Any) -> Any:
    """What a document says, in signs that every database keeps."""
    if isinstance(said, str):
        return UNKEPT.sub("\ufffd", said)
    if isinstance(said, dict):
        return {plain(name): plain(value) for name, value in said.items()}
    return [*map(plain, said)] if isinstance(said, (list, tuple)) else said


# A file as the researcher chose it, with the folders above it. One inside of a ZIP is "images.zip/day 1/a.tif".
ChosenPath = Annotated[str, BeforeValidator(plain), Field(min_length=1, max_length=4096)]


def _absent(value) -> bool:
    return value is None


def _empty(value) -> bool:
    return not value


class Kept(RegionModel):
    """A record that nobody but Cytellect writes. A later version may know more of an image: this one reads it without the facts that it does
    not know, so that a return to it, or an analysis computer that is not replaced yet, finds every workspace open (docs/architecture.md)."""
    model_config = ConfigDict(extra="ignore", json_schema_extra={"additionalProperties": False})


class ReadingSource(Kept):
    path: ChosenPath
    sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    bytes: Number


class HeightsRead(Kept):
    """The planes along Z. In a projection the values are the sum of the planes used and the outlines come from their
    largest value; of one plane both are the same. ``middle``: the file does not say what its planes are, so the one in the
    middle is used and nothing is put together."""
    count: Count  # that the file holds
    mode: Literal["projection", "plane", "middle"]
    first: Number
    last: Number
    step_um: Annotated[FiniteFloat, Field(gt=0)] | None = None

    @model_validator(mode="after")
    def planes_of_the_file(self):
        if not self.first <= self.last < self.count or (self.mode != "projection" and self.first != self.last):
            raise ValueError("reading_planes_invalid")
        return self


class TimesRead(Kept):
    count: Count
    used: Number
    step_s: Annotated[FiniteFloat, Field(gt=0)] | None = None  # None also when it changes, as after a pause
    used_s: FiniteFloat | None = None  # from the first time point to the one that is used


class ColourRead(Kept):
    """A colour of the field, as its file names it."""
    channel_id: Id
    number: Number  # in the file
    name: Text | None = Field(default=None, exclude_if=_absent)
    dye: Text | None = Field(default=None, exclude_if=_absent)
    excitation_nm: Annotated[FiniteFloat, Field(gt=0)] | None = Field(default=None, exclude_if=_absent)
    emission_nm: Annotated[FiniteFloat, Field(gt=0)] | None = Field(default=None, exclude_if=_absent)
    # Light through the sample (bright field, DIC): a picture to look at, not a stain to measure.
    transmitted: bool = Field(default=False, exclude_if=_empty)
    # How it was recognised as the colour of this id in the fields that were there before. ``new``: the first of its kind.
    # ``shade``: one of the two files, or both, say of it only the colour in which it is shown ("Green").
    # ``number``: both files only count their colours ("CH1"). ``position``: neither of the two names it, and both hold as many
    # colours: that they are the same is taken from their order. Of one colour alone it says that nobody names it, here and there.
    matched: Literal["new", "name", "nuclear", "shade", "wavelength", "number", "position"] = "new"
    # The stain in the name of its file, which has several colours. Nobody knows which of them it is, so it is the name of none; it tells
    # them from those of a file whose name has another stain (colour_identity.py, one_colour.py).
    of_file: Label | None = Field(default=None, exclude_if=_absent)
    # It is ``new`` only because the names of the files have different stains.
    apart: bool = Field(default=False, exclude_if=_empty)

    @field_validator("matched", mode="before")
    @classmethod
    def ways_of_this_version(cls, saved):
        """It was found in a way that only a later version knows: the ID stands, and nothing more is said of it."""
        return saved if saved in get_args(cls.model_fields["matched"].annotation) else "new"


class ResolutionRead(Kept):
    """What the resolution of a TIFF amounts to for one pixel, where the file does not say that this is its size. It is told and not used."""
    size: Annotated[FiniteFloat, Field(gt=0)]
    unit: Text | None = None  # None: the file has none


class PlanesNotRead(Kept):
    """Planes that the file names and does not hold, or that are damaged. They are left out, never filled in."""
    colour: Text
    channel_id: Id | None = None  # None when no plane of the colour could be read: then the field does not have it
    planes: Annotated[list[Number], Field(min_length=1)]  # along Z


class FieldReading(Kept):
    version: Literal["field-reading/1.0.0"] = VERSION
    import_id: Id
    sources: Annotated[list[ReadingSource], Field(min_length=1)]
    format: Text  # of the file, as its reader calls it: "CZI", "OME-TIFF", "Nikon ND2"
    reader: Text
    reader_version: Text | None = None
    # Which picture of the file: its name there and its number among all of them.
    position: Text | None = None
    number: Number = 0
    of: Count = 1
    place_um: Annotated[list[FiniteFloat], Field(min_length=2, max_length=2)] | None = None  # of the stage, X and Y
    # Files of one form are read in one way, until somebody chooses another one for a field of that form.
    form: Text
    colours: Annotated[list[ColourRead], Field(min_length=1)]
    resolution: ResolutionRead | None = Field(default=None, exclude_if=_absent)
    heights: HeightsRead | None = None  # None: the file holds one plane
    times: TimesRead | None = None  # None: one moment
    # Whether the file says what differs between its planes (colour, height or time), nobody does, or the researcher did.
    axis: Literal["recorded", "not_recorded", "chosen"] = "recorded"
    # A picture of red, green and blue: three colours, or one: because the three are equal, because every pixel has the same
    # hue, or because the researcher wants the largest of the three as one.
    exported: Literal["three", "equal", "one_hue", "largest"] | None = None
    # A colour picture on a bright ground (DAB, H&E, a photograph): its values do not say how much stain there is, so only
    # number and area mean something.
    bright_ground: bool = Field(default=False, exclude_if=_empty)
    # The file shows its large values as dark. Here they are bright, and the values are those of the file.
    inverted: bool = Field(default=False, exclude_if=_empty)
    # The rows are not places but moments: one line, scanned again and again.
    lines_over_time: bool = Field(default=False, exclude_if=_empty)
    # The rows are heights: a section that stands upright (XZ). Its pixels have the size along X and that of the step along Z.
    upright: bool = Field(default=False, exclude_if=_empty)
    cut_off: bool = Field(default=False, exclude_if=_empty)  # the file ends before all of its planes do
    not_read: list[PlanesNotRead] = Field(default_factory=list, exclude_if=_empty)
    # Files that were not chosen, by the names that this one gives them, and that hold planes of the field or the rest of its
    # recording. Of a set whose files hold other places each, only what this field lacks.
    absent: list[Text] = Field(default_factory=list, exclude_if=_empty)
    # Other fields of the same file that show the same place: the same cells would be counted twice.
    same_place: list[Text] = Field(default_factory=list, exclude_if=_empty)
    # Files that the plan put into one field with this one and that have another size in pixels, or another number of planes: fields
    # of their own.
    other_size: list[Text] = Field(default_factory=list, exclude_if=_empty)
    # The names of the files could be read in two ways, and their pixels were asked (same_place.py): they are the colours of this one
    # place, or pictures of several places, of which this is one. Undecided: the pixels do not tell, and the files stay apart.
    how: Literal["one_place", "several_places", "undecided"] | None = Field(default=None, exclude_if=_absent)
    # Where no name says which colour shows the nuclei: the one that does by its pixels (nuclear_colour.py), if they tell.
    nuclei: Id | None = Field(default=None, exclude_if=_absent)
    # Where they do not: the colour that is most like nuclei. It counts only where nothing else says which one it is.
    nuclei_likely: Id | None = Field(default=None, exclude_if=_absent)


class HeightsChoice(RegionModel):
    """``projection`` puts planes together: all of them, or from ``first`` to ``last``. ``plane`` uses the one of ``first``. A
    file with fewer planes gives its nearest ones."""
    mode: Literal["projection", "plane"] = "projection"
    first: Number | None = None
    last: Number | None = None

    @model_validator(mode="after")
    def one_plane_or_a_range(self):
        if self.mode == "plane" and (self.first is None or self.last not in (None, self.first)):
            raise ValueError("reading_plane_required")
        if self.first is not None and self.last is not None and self.first > self.last:
            raise ValueError("reading_range_invalid")
        return self


class ReadingChoice(RegionModel):
    """Another way to read than the usual one. What is None stays as usual, and so does what a file does not have."""
    heights: HeightsChoice | None = None
    time: Number | None = None
    # What differs between the planes of a file that does not say it.
    axis: Literal["colours", "heights", "times"] | None = None
    # Red, green and blue of an exported picture: three colours, or their largest value as one.
    exported: Literal["three", "largest"] | None = None


class PlannedFile(RegionModel):
    """One file of a field whose colours, heights or times lie in files of their own."""
    path: ChosenPath
    colour: Label | None = None  # the part of its name that says the colour, as it is written: "DAPI", "ch1", "w2"
    stain: Label | None = None  # only when that part names one
    z: int | None = None
    t: int | None = None


class PlannedField(RegionModel):
    name: Text | None = None
    files: Annotated[list[PlannedFile], Field(min_length=1)]
    # Pictures that lay the colours of this field over each other. They are set aside.
    overlays: list[ChosenPath] = Field(default_factory=list)
    # False where the names can be read in two ways, as the colours of one place or as several places (WT_c1 and WT_c2, GFP_1 and
    # RFP_1, a word nobody knows beside a dye). The pixels decide.
    sure: bool = Field(default_factory=lambda: True)  # a plan may leave it out: with a plain default the browser would have to write it


class ImportPlan(RegionModel):
    """Which files are one field, read from their names. A file that is not named here, or that a file of the microscope
    names as its own, needs no plan. Where several files have one path, the first mention means the first of them."""
    fields: list[PlannedField] = Field(default_factory=list)
