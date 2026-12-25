"""The import: the files that a researcher chose become fields (docs/drafts/open-any-image/plan.md, section 2).

``Reading`` opens the files set by set (import_sets.py), takes the planes that are used without asking (import_planes.py), and
writes each field as our own OME-TIFF and an array for each colour, with what was read and how (reading_contracts.py). Nothing
after this knows the format of a file. What is not used is listed with its reason.

It runs in a process of its own (``main``), because a broken file may take all memory or never end: a line of JSON on the input
says what to read, and what it finds comes out line by line.
"""
from __future__ import annotations

import errno
import hashlib
import json
import math
import re
import shutil
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from functools import cached_property, partial
from itertools import pairwise
from pathlib import Path
from typing import Any, TextIO

import numpy as np

from . import open_images as readers
from .colour_identity import Colour, KnownColours, stain_of
from .import_planes import (
    Position,
    Taken,
    View,
    colours_of,
    form_of,
    heights_of,
    holds_regions,
    positions,
    said_of,
    viewed,
)
from .import_sets import (
    OVERLAID,
    PROJECTED,
    REDUCED,
    STITCHED,
    File,
    Together,
    arranged,
    base,
    look,
    owners_of,
    stem,
)
from .open_images import (
    Channel,
    ImageFile,
    MissingPlane,
    NoPicture,
    Picture,
    open_images,
    plausible_size,
)
from .reading_contracts import FieldReading, ImportPlan, PlannedFile, ReadingChoice

NUCLEAR = {"dapi": "DAPI", "hoechst": "Hoechst", "draq5": "DRAQ5", "draq7": "DRAQ7"}
RECORD = re.compile(r"\.(?:ome|xml)$|metadata\.txt$", re.I)  # files that hold no planes, but what the others show
OPEN_AT_ONCE = 16  # files of one planned field
PACKED_ABOVE = 32 * 1024**2  # bytes of pixels


@dataclass
class Draft:
    """A field whose planes are to be read."""
    key: str  # which picture of the import it is, however it is read
    form: str
    choice: dict[str, Any]
    name: str
    position: Position
    opened: ImageFile
    views: list[View]  # one, or one for each colour that lies in a picture or a file of its own
    sources: list[File]
    of: int = 1  # pictures in the file
    words: Sequence[PlannedFile | None] = ()  # what the name of the file of each view says
    other_size: Sequence[str] = ()
    stands: dict[int, float] = field(default_factory=dict)  # where the focus stood, for each height that has a file of its own


@dataclass
class Made:
    """A field that is there, as far as another picture may only show it once more."""
    name: str
    stems: set[str]  # the names of its files
    shape: tuple[int, ...]
    size: tuple[float, float] | None
    colours: int
    heights: int
    stitched: bool


@dataclass
class Reading:
    """One pass over the files of an import."""
    import_id: str
    files: list[File]
    out: Path  # each field gets a folder here
    scratch: Path
    say: Callable[[dict[str, Any]], None]
    plan: ImportPlan = field(default_factory=ImportPlan)
    use: frozenset[str] = frozenset()  # ids of what was set aside and is used all the same
    forms: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # another way to read a form
    single: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # or one field, by its key
    known: KnownColours = field(default_factory=KnownColours)
    # The fields that are there, {key: {"way", "form", "name", "image_info"}}, and the sets that were read, with how many each gave.
    done: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    settled: Mapping[str, int] = field(default_factory=dict)
    copies: dict[str, tuple[str, str]] = field(default_factory=dict)  # by the hash of its files: the key and the name of a field
    asides: Mapping[str, Sequence[str]] = field(default_factory=dict)  # the ids of what was set aside before, by its set
    absent: Mapping[str, Sequence[str]] = field(default_factory=dict)  # what the files of a set named, and was not there
    skip: frozenset[str] = frozenset()  # sets that are read another time, with more memory
    within: Path | None = None
    keep_free: int = 0  # bytes on the disk
    strict: bool = False  # for the tests: a fault of this code ends the reading
    hashes: dict[Path, str] = field(default_factory=dict)
    made: dict[str, list[Made]] = field(default_factory=dict)  # by the folder of their files
    _said: float = field(default_factory=time.monotonic)

    # --- all files ---

    def run(self) -> None:
        looked = look(self.files, self.scratch, self.room, self._alive)
        # Of the chosen files (a ZIP is one) those that are still to be opened.
        ahead = {file.place for file in self.files} & {file.place for file in looked.files}
        self.say({"read": len(self.files) - len(ahead), "without": looked.without})
        waiting = arranged(looked.files, self.plan)
        places = {file.place.resolve(): file for file in looked.files}
        for one in waiting:  # what is there counts as much as what comes
            for kept in self._there.get(one.key, {}).values():
                self._remember(one, kept)
        waiting.sort(key=lambda one: 0 if one.index else 1 if not one.late and STITCHED.search(name_of(one)) else 2 if not one.late else 3)
        used = set[Path]()

        def count(files: Sequence[File]) -> int:
            new = {file.place for file in files} & ahead
            ahead.difference_update(new)
            return len(new)

        while waiting:
            one = waiting.pop(0)
            if one.key in self.skip:
                continue
            free = [file for file in one.files if file.place.resolve() not in used]
            if len(free) < len(one.files):  # a file of the microscope has named them
                waiting[:0] = [Together([file]) for file in free]
                continue
            if self._settled(one):
                used.update(file.place.resolve() for file in one.files if one.index)
                self.say({"set": one.key, "still": True, "read": count(one.files)})
                continue
            self.say({"now": one.files[0].path, "set": one.key})
            report: dict[str, Any] = {"set": one.key, "fields": [], "aside": [], "without": [], "read": 0}
            try:
                if len(one.files) == 1 or one.index:
                    with self.open(one.files[0]) as opened:
                        taken = {Path(name).resolve() for name in opened.files}
                        report["absent"] = list(opened.absent)
                        self._file(one, opened, places, report)
                    used |= taken
                    report["read"] = count([file for place in taken if (file := places.get(place))])
                elif not self._planned(one, report):  # its files hold more than one part of a field each
                    waiting[:0] = [Together([file]) for file in one.files]
                    self.say({"set": one.key, "part": True})
                    continue
            except MemoryError as problem:
                self.say({"set": one.key, "stopped": getattr(problem, "why", "memory")})
                return
            except NoPicture as problem:
                report["without"].append(none_of(one, problem))
            except OSError as problem:
                if problem.errno in (errno.ENOSPC, errno.EDQUOT):
                    raise
                report["without"].append({"why": "damaged", "path": one.files[0].path})
            except Exception:
                if self.strict:
                    raise
                report["without"].append({"why": "failed", "path": one.files[0].path})
            used.update(file.place.resolve() for file in one.files if one.index)
            report["read"] += count(one.files)
            self.say(report)
        self.say({"end": True})

    def open(self, file: File) -> AbstractContextManager[ImageFile]:
        """What a file names is only looked for among the files of this import: beside it, or in the ZIP that it came in."""
        return open_images(file.place, self.scratch if file.place.is_relative_to(self.scratch) else self.within)

    @cached_property
    def _there(self) -> dict[str, dict[str, Mapping[str, Any]]]:
        """The fields that are there, by their sets."""
        found = dict[str, dict[str, Mapping[str, Any]]]()
        for key, kept in self.done.items():
            found.setdefault(key.rpartition("-")[0], {})[key] = kept
        return found

    @cached_property
    def _names(self) -> set[str]:
        """The names of all files that were chosen, and of the folders above them."""
        return {part for file in self.files for part in file.path.split("/")}

    def room(self, needed: int) -> bool:
        return shutil.disk_usage(self.scratch).free - needed > self.keep_free

    def _alive(self) -> None:
        """Said while much is read, so that a long stack or a large file is not taken for one that hangs."""
        if time.monotonic() - self._said > 1:
            self._said = time.monotonic()
            self.say({"alive": True})

    def _choice(self, key: str, form: str) -> dict[str, Any]:
        return dict(self.single.get(key) or self.forms.get(form) or {})

    def _settled(self, one: Together) -> bool:
        """Whether a set was read, in the way in which it is wanted now, with all that belongs to it."""
        fields = self._there.get(one.key, {})
        if self.settled.get(one.key) != len(fields) or any(kept["way"] != way_of(self._choice(key, kept["form"])) for key, kept in fields.items()):
            return False
        if any((name in self.use) != (name in fields) for name in self.asides.get(one.key, ())):
            return False
        return not any(re.split(r"[/\\]", name.rstrip("/\\"))[-1] in self._names for name in self.absent.get(one.key, ()))

    def _remember(self, one: Together, kept: Mapping[str, Any]) -> None:
        info = kept["image_info"]
        size, heights = info.get("calibration_proposal"), info["reading"].get("heights")
        self._made(one, Made(kept["name"], {stem(file.name) for file in one.files}, tuple(info["shape"]),
                             (size["pixel_size_x_um"], size["pixel_size_y_um"]) if size else None, len(info["channels"]),
                             heights["count"] if heights else 1, bool(STITCHED.search(name_of(one)))))

    def _made(self, one: Together, made: Made) -> None:
        self.made.setdefault(one.files[0].folder, []).append(made)

    # --- one file, with the others that it names ---

    def _file(self, one: Together, opened: ImageFile, places: Mapping[Path, File], report: dict[str, Any]) -> None:
        first = one.files[0]
        found, left = positions(opened.pictures, lambda number: f"{one.key}-{number}" in self.use)
        for group in left:
            report["aside"].append({"id": f"{one.key}-{group.number}", "path": first.path, "picture": position_of(group.pictures[0], first),
                                    "why": group.why, "count": len(group.pictures), "of": group.of})
        for position in found:
            picture, key = position.pictures[0], f"{one.key}-{position.number}"
            form = form_of(opened.format, position.pictures)
            choice = self._choice(key, form)
            settings = ReadingChoice.model_validate(choice)
            others = [file for name in picture.files or opened.files if (file := places.get(Path(name).resolve())) and file is not first]
            self._field(one, Draft(
                key, form, choice, field_name(one, picture if len(found) > 1 else None), position, opened,
                [viewed(partial(plane_of, opened, member), member, settings) for member in position.pictures],
                [first, *sorted(others, key=lambda file: file.path)],
                sum(not other.beside for other in opened.pictures), (one.plan.files[0] if one.plan else None,)), report)

    # --- files that are one field by their names ---

    def _planned(self, one: Together, report: dict[str, Any]) -> bool:
        """A field whose colours, heights or times lie in files of their own. False when a file holds more than one such part:
        then each is read for itself."""
        assert one.plan is not None
        said = list(zip(one.plan.files, one.files, strict=True))
        words = in_turn(list(dict.fromkeys(plan.colour for plan, _ in said)))
        heights, times = (sorted({getattr(plan, axis) or 0 for plan, _ in said}) for axis in "zt")
        heights = with_gaps(heights)
        by_place = {(plan.colour, plan.z or 0, plan.t or 0): file for plan, file in said}
        if len(by_place) < len(said):
            return False
        lead = {word: next((plan, file) for plan, file in said if plan.colour == word) for word in words}
        with OpenFiles(self.open) as files:
            parts = {word: files.only_picture(file) for word, (_, file) in lead.items()}
            pictures = {word: part[1] for word, part in parts.items() if part}
            inside = {word: (picture.sizes["Z"], picture.sizes["T"]) for word, picture in pictures.items()}
            if (len(pictures) < len(words) or any(picture.sizes["C"] != picture.samples for picture in pictures.values()) or len(set(inside.values())) > 1
                    or len(heights) * len(times) > 1 < math.prod(next(iter(inside.values())))):
                return False
            # A colour of another size in pixels is a field of its own: it would have to be stretched to fit.
            shapes = {word: (picture.sizes["Y"], picture.sizes["X"]) for word, picture in pictures.items()}
            shape = max(shapes.values(), key=list(shapes.values()).count)
            fits, others = [word for word in words if shapes[word] == shape], [word for word in words if shapes[word] != shape]
            self._joined(one, report, files, "0", {word: pictures[word] for word in fits}, lead, heights, times, by_place, [lead[word][1].name for word in others])
            for word in others:
                self._joined(one, report, files, str(1 + words.index(word)), {word: pictures[word]}, lead, heights, times, by_place, [lead[fits[0]][1].name])
        return True

    def _joined(self, one: Together, report: dict[str, Any], files: OpenFiles, number: str, pictures: Mapping[str | None, Picture],
                lead: Mapping[str | None, tuple[PlannedFile, File]], heights: Sequence[int], times: Sequence[int],
                by_place: Mapping[tuple[str | None, int, int], File], other_size: Sequence[str]) -> None:
        """One field from files that hold one plane of one colour each, or one stack of one colour each."""
        key, whole = f"{one.key}-{number}", len(heights) == len(times) == 1
        opened = files.open(lead[next(iter(pictures))][1])
        form = form_of(opened.format, list(pictures.values()), len(heights), len(times))
        choice = self._choice(key, form)
        settings = ReadingChoice.model_validate(choice)
        views, stands = [], dict[int, float]()
        for word, picture in pictures.items():
            def plane(c: int, z: int, t: int, word: str | None = word) -> np.ndarray:
                file = by_place.get((word, heights[0 if whole else z], times[0 if whole else t]))
                part = files.only_picture(file) if file else None
                if part is None:
                    raise MissingPlane("missing_file")
                if not whole and part[1].height_um is not None:
                    stands[z] = part[1].height_um
                return part[0].plane(part[1], c=c, z=z if whole else 0, t=t if whole else 0)

            views.append(viewed(plane, picture, settings) if whole else View(
                {**picture.sizes, "Z": len(heights), "T": len(times)}, picture.channels, plane, picture.samples))
        moment = times[min(settings.time or 0, len(times) - 1)]
        sources = [file for (word, _, t), file in by_place.items() if word in pictures and t == moment]
        name = named(one.plan.name if one.plan and one.plan.name else common_name([file.name for file in one.files]))
        if len(pictures) < len(lead) and number != "0":
            name = named(stem(sources[0].name))
        self._field(one, Draft(key, form, choice, name, Position(list(pictures.values()), 0), opened, views, sources,
                               words=[lead[word][0] for word in pictures], other_size=other_size, stands=stands), report)

    # --- one field ---

    def _field(self, one: Together, draft: Draft, report: dict[str, Any]) -> None:
        """Decide on the planes of a field, write it, and say so."""
        kept, view, picture, wanted = self.done.get(draft.key), draft.views[0], draft.position.pictures[0], draft.key in self.use
        if (kept is not None and kept["way"] == way_of(draft.choice) and not kept["image_info"]["reading"].get("absent")
                and draft.key not in self.asides.get(one.key, ())):
            report["fields"].append(draft.key)
            return
        first, place = draft.sources[0], position_of(picture, draft.sources[0]) if draft.of > 1 else None

        def aside(why: str, of: str | None) -> None:
            report["aside"].append({"id": draft.key, "path": first.path, "picture": place, "why": why, "count": 1, "of": of})

        together = len(one.files) > 1 and not one.index
        if shown := (None if together else self._copy_of(draft)) or self._shown_by(one, view, picture):
            aside(*shown)
            if not wanted:
                return
        settings = ReadingChoice.model_validate(draft.choice)
        moment = min(settings.time or 0, view.sizes["T"] - 1)
        mode, heights = heights_of(view, settings.heights)
        for part in draft.views:
            part.plane = self._heard(part.plane)
        taken, exported, bright = list[Taken](), None, False
        for index, part in enumerate(draft.views):
            colours, kind, light = colours_of(part, moment, heights, settings.exported)
            words = draft.words[index] if index < len(draft.words) else None
            for colour in colours:
                if words is not None and len(colours) == 1:
                    colour.written, colour.stain = words.colour, words.stain
                taken.append(replace(colour, number=len(taken)) if len(draft.views) > 1 else colour)
            exported, bright = kind or exported, bright or light
        if len(taken) == 1 and not shown and not together and view.sizes["Z"] == view.sizes["T"] == 1:
            planes = taken[0].read()
            taken[0].read = lambda: planes
            if planes.values is not None and holds_regions(planes.values):
                aside("regions", None)
                if not wanted:
                    return
        folder, pixels = self.out / draft.key, view.sizes["Y"] * view.sizes["X"] * len(taken)
        if not self.room(12 * pixels):  # twice the values, at four bytes or more, and the outlines
            raise OSError(errno.ENOSPC, "no_room")
        folder.mkdir(parents=True)
        info, before = None, self.known.copy()
        try:
            written = self._colours(draft, taken, folder, mode == "projection")
            if written.colours:
                info = self._image_info(draft, written, folder, view, moment, mode, heights, exported, bright)
        finally:
            if info is None:  # what is no field names no colours, and nothing is a copy of it
                self.known.said, self.known.orders = before.said, before.orders
                self.copies = {mark: field_ for mark, field_ in self.copies.items() if field_[0] != draft.key}
                shutil.rmtree(folder)
        if info is None:
            report["without"].append({"why": "cut_off" if draft.opened.cut else "damaged", "path": f"{first.path} / {place}" if place else first.path})
            return
        self._made(one, Made(draft.name, {stem(file.name) for file in one.files}, tuple(info["shape"]), picture.pixel_size_um,
                             view.sizes["C"], view.sizes["Z"], bool(STITCHED.search(name_of(one)))))
        report["fields"].append(draft.key)
        self.say({"field": {"key": draft.key, "way": way_of(draft.choice), "form": draft.form, "name": draft.name, "folder": folder.name, "image_info": info}})

    def _heard(self, plane: Callable[[int, int, int], np.ndarray]) -> Callable[[int, int, int], np.ndarray]:
        def read(c: int, z: int, t: int) -> np.ndarray:
            self._alive()
            return plane(c, z, t)
        return read

    def _copy_of(self, draft: Draft) -> tuple[str, str] | None:
        """The field that was made from the same bytes, here or in another import of the workspace."""
        key, name = self.copies.setdefault(mark_of([self._hash(file) for file in draft.sources], draft.position.number), (draft.key, draft.name))
        return None if key == draft.key else ("copy", name)

    def _shown_by(self, one: Together, view: View, picture: Picture) -> tuple[str, str] | None:
        """The field of another file that shows the same: joined from this tile, or with its colours laid over each other here, or
        reduced or projected here."""
        if one.index:
            return None
        file, own, shape, single = one.files[0], name_of(one), (view.sizes["Y"], view.sizes["X"]), len(one.files) == 1
        planned = self._overlays.get(file.path, set()) if single and view.samples == 3 else set[str]()
        overlaid, reduced, projected = (single and bool(word.search(own)) for word in (OVERLAID, REDUCED, PROJECTED))
        near = [made for made in self.made.get(file.folder, ()) if made.stitched or planned or overlaid or reduced or projected]
        near = [made for made in near if stem(file.name) not in made.stems]

        def begins(made: Made, word: re.Pattern[str]) -> bool:
            start = base(own, word)
            return any(plain(name).startswith(start) for name in made.stems) if start else len(self.made[file.folder]) == 1

        for made in near:
            same_scale = made.size is None or picture.pixel_size_um is None or all(
                math.isclose(a, b, rel_tol=0.01) for a, b in zip(made.size, picture.pixel_size_um, strict=True))
            if (made.stitched and any(plain(own).startswith(base(name, STITCHED)) for name in made.stems) and math.prod(shape) < math.prod(made.shape)
                    and same_scale and view.sizes["C"] == made.colours):
                return "tiles", made.name
            if view.samples == 3 and shape == made.shape and (planned & made.stems or overlaid and begins(made, OVERLAID)):
                return "overlay", made.name
            if reduced and shape[0] < made.shape[0] and shape[1] < made.shape[1] and begins(made, REDUCED):
                return "reduced", made.name
            if projected and made.heights > 1 and shape == made.shape and PROJECTED.sub("", own) in made.stems:
                return "projection", made.name
        return None

    @cached_property
    def _overlays(self) -> dict[str, set[str]]:
        """Pictures that the plan calls overlays, and the names of the files whose colours they show."""
        found = dict[str, set[str]]()
        for plan in self.plan.fields:
            for path in plan.overlays:
                found.setdefault(path, set()).update(stem(said.path) for said in plan.files)
        return found

    def _hash(self, file: File) -> str:
        if file.place not in self.hashes:
            found = hashlib.sha256()
            with file.place.open("rb") as stream:
                while piece := stream.read(8 * 1024**2):
                    found.update(piece)
                    self._alive()
            self.hashes[file.place] = found.hexdigest()
        return self.hashes[file.place]

    # --- what is written ---

    def _colours(self, draft: Draft, taken: Sequence[Taken], folder: Path, projected: bool) -> Written:
        """Read the colours one by one and write their arrays: a large mosaic never lies in memory with all of them."""
        evidence = [evidence_of(colour) for colour in taken]
        ids = self._ids(draft, taken, evidence)
        written = Written()
        for colour, (name, matched), (said, source) in zip(taken, ids, evidence, strict=True):
            planes = colour.read()
            if planes.missing:
                written.lost.append({"colour": (said.dye or said.name or f"c{colour.number + 1}")[:300], "channel_id": None if planes.values is None else name,
                                     "planes": planes.missing})
            if planes.values is None:
                continue
            channel = specification(name, said, source)
            alike = sum(one["name"] == said.name and one["dye"] == said.dye for one in written.colours)
            if alike and channel["label"] != name:  # a file may call two colours the same, as by the filter that both passed
                channel["label"] = f"{channel['label'][:112]} ({alike + 1})"
            written.shape = planes.values.shape
            written.kinds[name] = planes.values.dtype
            written.bits[name] = bits_of((planes.values if planes.outline is None else planes.outline).dtype, draft.position.pictures[0].bits)
            written.arrays[name] = saved(folder / f"channel-{name}.npy", planes.values)
            if projected and planes.outline is not planes.values and planes.outline is not None:
                written.outlines[name] = saved(folder / f"outline-{name}.npy", planes.outline)
            written.channels.append(channel)
            written.colours.append({"channel_id": name, "number": colour.number, "name": said.name, "dye": said.dye, "excitation_nm": said.excitation_nm,
                                    "emission_nm": said.emission_nm, "transmitted": said.transmitted, "matched": matched})
            written.said.append(replace(colour.said, name=channel["label"], dye=channel["stain"], transmitted=said.transmitted))
        # One OME-TIFF has one type for all colours, and the arrays are to say the same.
        if written.kinds:
            written.kind = np.result_type(*written.kinds.values())
            if written.kind.kind in "iu" and written.kind.itemsize == 8:  # OME-TIFF has none for so many digits, or for such signs
                written.kind = np.dtype(np.float64)
            for name, kind in written.kinds.items():
                if kind != written.kind:
                    written.arrays[name] = saved(folder / f"channel-{name}.npy", np.load(folder / f"channel-{name}.npy").astype(written.kind))
        return written

    def _ids(self, draft: Draft, taken: Sequence[Taken], evidence: Sequence[tuple[Colour, str]]) -> list[tuple[str, str]]:
        """The ids of the colours. A field that is only read in another way keeps those that it had."""
        kept = self.done.get(draft.key)
        old = {one["number"]: (one["channel_id"], one.get("matched", "new")) for one in kept["image_info"]["reading"]["colours"]} if kept else {}
        if old and set(old) == {colour.number for colour in taken}:
            ids = [old[colour.number] for colour in taken]
            self.known.add((name, said) for (name, _), (said, _) in zip(ids, evidence, strict=True))
            return ids
        return [*self.known.identify([said for said, _ in evidence])]

    def _image_info(self, draft: Draft, written: Written, folder: Path, view: View, moment: int, mode: str, heights: Sequence[int],
                    exported: str | None, bright: bool) -> dict[str, Any]:
        from defusedxml import ElementTree

        from .acquisition_record import record_from_ome
        from .region_contracts import RegionImageInfo

        opened, picture = draft.opened, draft.position.pictures[0]
        size = None if view.lines or not picture.pixel_size_um else plausible_size(*picture.pixel_size_um)
        # The files of a TIFF set hold other places, which this field does not lack, or the record of all of them, which it does.
        # Elsewhere they are parts of one recording.
        among_places = opened.format in ("TIFF", "OME-TIFF", "Tagged Image File Format") and not written.lost
        absent = [name for name in opened.absent if not among_places or RECORD.search(name)]
        ids, path = list(written.arrays), folder / "ome.tif"
        document = write_copy(path, [folder / f"channel-{name}.npy" for name in ids], replace(
            picture, name=draft.name, sizes={"C": len(ids), "Z": 1, "T": 1, "Y": written.shape[0], "X": written.shape[1]}, dtype=written.kind,
            bits=None if mode == "projection" and len(heights) > 1 else picture.bits, pixel_size_um=size, channels=tuple(written.said)), written.kind)
        count, times, first = view.sizes["Z"], view.sizes["T"], draft.sources[0]
        place = picture.place_um if picture.place_um and any(picture.place_um) else None
        reading = {
            "import_id": self.import_id, "sources": [{"path": file.path, "sha256": self._hash(file), "bytes": file.bytes} for file in draft.sources],
            "format": opened.format or "不明", **reader_of(opened),
            "position": position_of(picture, first) if draft.of > 1 else None, "number": draft.position.number, "of": draft.of,
            "place_um": [float(value) for value in place] if place else None, "form": draft.form, "colours": written.colours,
            "heights": {"count": count, "mode": mode, "first": heights[0], "last": heights[-1],
                        "step_um": picture.z_step_um or step_between(draft.stands)} if count > 1 else None,
            "times": {"count": times, "used": moment, "step_s": picture.time_step_s, "used_s": when(picture, moment)} if times > 1 else None,
            "axis": view.axis, "exported": exported, "bright_ground": bright, "inverted": picture.inverted, "lines_over_time": view.lines,
            "not_read": written.lost, "absent": [name[-300:] for name in absent],
            "same_place": [name for other in draft.position.same_place if (name := position_of(other, first))],
            "other_size": [name[-300:] for name in draft.other_size], "cut_off": opened.cut}
        pixel = {"pixel_size_x_um": size[0], "pixel_size_y_um": size[1]} if size else None
        return RegionImageInfo.model_validate({
            "shape": list(written.shape), "channels": written.channels, "inputs": {"ome": recorded(path)}, "channel_arrays": written.arrays,
            "outline_arrays": written.outlines, "labels_array": None, "calibration": pixel and {**pixel, "source": "file"},
            "recorded_bits": {name: bits for name, bits in written.bits.items() if bits and bits < (bits_of(written.kind) or 99)},
            "calibration_proposal": pixel and {**pixel, "source": "ome_metadata"},
            "acquisition": record_from_ome(ElementTree.fromstring(document), ids).model_dump(), "reading": FieldReading.model_validate(reading).model_dump(),
        }).model_dump(mode="json")


@dataclass
class Written:
    """The colours of a field that were read, in the order of its file."""
    channels: list[dict[str, Any]] = field(default_factory=list)
    colours: list[dict[str, Any]] = field(default_factory=list)
    said: list[Channel] = field(default_factory=list)
    arrays: dict[str, dict[str, Any]] = field(default_factory=dict)
    outlines: dict[str, dict[str, Any]] = field(default_factory=dict)
    kinds: dict[str, np.dtype] = field(default_factory=dict)
    bits: dict[str, int | None] = field(default_factory=dict)
    lost: list[dict[str, Any]] = field(default_factory=list)
    shape: tuple[int, ...] = ()
    kind: np.dtype = np.dtype(np.uint8)


class OpenFiles:
    """The files of a planned field, opened when they are needed: a film of a stack may have thousands."""

    def __init__(self, opening: Callable[[File], AbstractContextManager[ImageFile]]):
        self._opening = opening
        self._held: dict[Path, tuple[AbstractContextManager[ImageFile], ImageFile]] = {}

    def __enter__(self) -> OpenFiles:
        return self

    def open(self, file: File) -> ImageFile:
        if file.place not in self._held:
            while len(self._held) >= OPEN_AT_ONCE:
                self._close(next(iter(self._held)))
            manager = self._opening(file)
            self._held[file.place] = manager, manager.__enter__()
        return self._held[file.place][1]

    def only_picture(self, file: File) -> tuple[ImageFile, Picture] | None:
        """The one picture of a file, or None when it holds several places."""
        opened = self.open(file)
        found, _ = positions(opened.pictures)
        return (opened, found[0].pictures[0]) if len(found) == len(found[0].pictures) == 1 else None

    def _close(self, place: Path) -> None:
        self._held.pop(place)[0].__exit__(None, None, None)

    def __exit__(self, *_: object) -> None:
        for place in list(self._held):
            self._close(place)


# --- names and words ------------------------------------------------------------------------------------------------------

def way_of(choice: Mapping[str, Any]) -> str:
    """Names a way to read, so that a field tells whether it was read as it is wanted now."""
    return hashlib.sha256(json.dumps(choice, sort_keys=True).encode()).hexdigest()[:8] if choice else "usual"


def mark_of(hashes: Sequence[str], number: int) -> str:
    """Names a picture by the bytes of its files."""
    return hashlib.sha256("\n".join([*sorted(hashes), str(number)]).encode()).hexdigest()


def plain(name: str) -> str:
    return re.sub(r"[\W_]+", "", name).casefold()


def common_name(names: Sequence[str]) -> str:
    """What the names of the files of one field share at their beginning, without the mark that differs."""
    stems = [stem(name) for name in names]
    end = next((index for index, letters in enumerate(zip(*stems, strict=False)) if len(set(letters)) > 1), min(map(len, stems)))
    return re.sub(r"(?:[\W_]+(?:ch?|w|z|t)?0*|(?<=\d)(?:ch?|w|z|t)0*)$", "", stems[0][:end], flags=re.I) or stems[0]


def in_turn(words: list[str | None]) -> list[str | None]:
    """Colours that are only counted, by their number, in whatever order the files were chosen: "C01", "C02", "C10"."""
    found = [re.fullmatch(r"(\D*)(\d+)", word or "") for word in words]
    if len({one[1].casefold() if one else None for one in found}) != 1 or not all(found):
        return words
    return sorted(words, key=lambda word: int(re.sub(r"\D", "", word or "0")))


def name_of(one: Together) -> str:
    return stem(one.files[0].name) if len(one.files) == 1 or one.index else common_name([file.name for file in one.files])


def position_of(picture: Picture, file: File) -> str | None:
    """The name of a picture in its file. A library that finds none there makes one from the name of the file and a number."""
    own = next((picture.name.removeprefix(name) for name in (file.name, stem(file.name)) if picture.name.startswith(name)), None)
    if own is None:  # ZEN counts its scenes from 1
        return re.sub(r"^Scene (\d+)", lambda found: f"Scene {int(found[1]) + 1}", picture.name)[:300] or None
    return re.sub(r"^\(?(?:series |#)?0*(\w.*?)\)?$", r"\1", own.strip(" :-_"))[:300] or None


def field_name(one: Together, picture: Picture | None) -> str:
    """What the researcher calls the field: the name of the file, and of the picture when there are several."""
    file = one.files[0]
    own = (one.plan.name if one.plan is not None else None) or stem(file.name)
    if one.index and re.fullmatch(r"(?:index(?:\.idx|\.ref)?|measurementindex\.columbusidx|.*metadata|measurementresult)(?:\.\w+)?", own, re.I):
        own = next((part for part in reversed(file.folder.split("/")) if part and part.lower() != "images"), own)
    return named(own, position_of(picture, file) if picture else None)


def named(own: str, position: str | None = None) -> str:
    """At most 120 letters. What tells the pictures of a long name apart stands at its end."""
    own, position = (" ".join(re.sub(r"[\x00-\x1f\x7f]", " ", text or "").split()) for text in (own, position))
    position = position[-60:]
    room = 119 - len(position) if position else 120
    return " ".join(filter(None, (own if len(own) <= room else f"{own[:room - 31]}…{own[-30:]}", position))) or "image"


def evidence_of(colour: Taken) -> tuple[Colour, str]:
    """What is known of a colour, and from where: from its file, or from the name of its file when that says more."""
    own = said_of(colour.said)
    if own.stain or own.transmitted or not (colour.written or colour.stain):
        return own, "ome_metadata" if own.name or own.dye else "unresolved"
    named_ = said_of(Channel(name=colour.written, dye=colour.stain))
    return replace(named_, excitation_nm=own.excitation_nm, emission_nm=own.emission_nm), "filename"


def specification(name: str, said: Colour, source: str) -> dict[str, Any]:
    """The colour as the rest of the product knows it. Only what names a stain is one: not "CH1", and not "Green"."""
    text = said.dye or said.name
    stain = None if said.transmitted or said.stain is None or source == "filename" and not said.dye else text
    word = NUCLEAR.get(stain_of(stain) or "")
    if stain and word and not re.fullmatch(r"(?:dapi|hoechst|draq)\W*\d*", stain, re.I):
        stain = word  # "SD DAPI", "DAPI (dsDNA bound)": the label keeps the whole of it
    label = text if text and not (said.transmitted and said.shade) else "透過光" if said.transmitted else name
    return {"channel_id": name, "label": label[:120], "stain": stain and stain[:120], "identity_source": source if text else "unresolved"}


def none_of(one: Together, problem: NoPicture) -> dict[str, Any]:
    """Why the files of a set gave no picture."""
    first = one.files[0]
    ending = first.place.suffix.lower()
    entry: dict[str, Any] = {"why": problem.why, "path": first.path}
    if (owners := owners_of(first)) is not None:
        entry |= {"why": "part_of_another", "needs": owners}
    elif problem.why == "companions_missing":
        entry["needs"] = list(problem.absent)
    elif problem.why in ("unknown", "damaged") and one.index and ending in (".txt", ".xml", ".nd", ".htd", ".ome"):
        entry["why"] = "not_an_image"  # a text that is only called like one of these
    elif problem.why == "unknown":
        entry |= {"why": "format_not_read_yet", "form": ending or "拡張子なし"}
    elif problem.why == "damaged" and first.bytes < 1000:
        entry["why"] = "cut_off"
    if entry["why"] in ("cut_off", "damaged"):
        entry["bytes"] = first.bytes
    return entry


def write_copy(path: Path, planes: Sequence[Path], picture: Picture, kind: np.dtype) -> bytes:
    """The colours of a field as our own OME-TIFF, and its record. A small one is not packed: that would take longer than all else
    that is done with it."""
    import tifffile
    sizes = {**picture.sizes, "Z": 1, "T": 1}
    size = math.prod(sizes[axis] for axis in "CYX") * kind.itemsize
    packed = size > PACKED_ABOVE
    document = readers._document(picture, sizes, kind)
    tifffile.imwrite(path, (np.load(plane, mmap_mode="r") for plane in planes), shape=(sizes["C"], sizes["Y"], sizes["X"]), dtype=kind,
                     photometric="minisblack", description=document, metadata=None, software="Cytellect", bigtiff=size > 2 ** 31,
                     compression="zlib" if packed else None, compressionargs={"level": 1} if packed else None, predictor=packed and kind.kind != "f")
    return document


def bits_of(kind: np.dtype, detector: int | None = None) -> int | None:
    """How many bits the largest number of a colour has: those of its detector, or of the type of its planes. None for fractions and
    for numbers beyond 16 bits, which no detector gives."""
    return min(detector or 16, 8 * kind.itemsize - (kind.kind == "i")) if kind.kind in "iu" and kind.itemsize <= 2 else None


def recorded(path: Path) -> dict[str, Any]:
    with path.open("rb") as stream:
        return {"sha256": hashlib.file_digest(stream, "sha256").hexdigest(), "bytes": path.stat().st_size}


def saved(path: Path, plane: np.ndarray) -> dict[str, Any]:
    np.save(path, plane, allow_pickle=False)
    return recorded(path)


def plane_of(opened: ImageFile, picture: Picture, c: int, z: int, t: int) -> np.ndarray:
    return opened.plane(picture, c=c, z=z, t=t)


def with_gaps(numbers: list[int]) -> list[int]:
    """The heights that the names of files count, with those that are missing between them: 1, 2 and 4 are four, 0, 2 and 4 three."""
    step = min((after - before for before, after in pairwise(numbers)), default=1)
    whole = list(range(numbers[0], numbers[-1] + 1, step))
    return whole if set(numbers) <= set(whole) and len(whole) < 2 * len(numbers) else numbers


def step_between(stands: Mapping[int, float]) -> float | None:
    """The step of a stack whose planes lie in files of their own, by where the focus stood for each of them."""
    steps = [abs(there - here) / (after - before) for (before, here), (after, there) in pairwise(sorted(stands.items()))]
    middle = sorted(steps)[len(steps) // 2] if steps else 0.0
    return round(middle, 6) if middle > 0 and all(math.isclose(step, middle, rel_tol=0.1) for step in steps) else None


def when(picture: Picture, moment: int) -> float | None:
    """Seconds from the first time point to this one, also when they do not follow each other evenly."""
    if picture.moments_s:
        return picture.moments_s[moment]
    return picture.time_step_s and round(moment * picture.time_step_s, 6)


def reader_of(opened: ImageFile) -> dict[str, Any]:
    """The library that read the file, and its version."""
    said = _versions.get(opened.library) or opened.version or "Bio-Formats"
    if opened.library:  # to ask the system for it takes longer than to read a small file
        _versions[opened.library] = said
    name, _, version = said.rpartition(" ")
    return {"reader": name or version, "reader_version": version if name else None}


_versions = dict[str, str]()


# --- the process ----------------------------------------------------------------------------------------------------------

def main(source: TextIO | None = None, target: TextIO | None = None) -> None:
    """Read one import, which a line on the input describes. A process may wait for it with everything loaded."""
    import tifffile  # noqa: F401 (what the first file would wait for)
    from defusedxml import ElementTree  # noqa: F401

    from . import region_contracts  # noqa: F401
    requests, answers = source or sys.stdin, target or sys.stdout
    line = requests.readline()
    if not line.strip():
        return

    def say(event: dict[str, Any]) -> None:
        answers.write(json.dumps(event) + "\n")
        answers.flush()

    job = json.loads(line)
    readers.ROOM = readers.Room(**job["room"])
    known = KnownColours()
    for info in job["known"]:
        known.add_field(info)
    try:
        Reading(job["import_id"], [File(one["path"], Path(one["place"]), one["bytes"], one["mark"]) for one in job["files"]], Path(job["out"]), Path(job["scratch"]), say,
                ImportPlan.model_validate(job["plan"] or {}), frozenset(job["use"]), job["forms"], job["single"], known, job["done"], job["settled"],
                {mark: (key, name) for mark, (key, name) in job["copies"].items()}, job["asides"], job["absent"], frozenset(job["skip"]), Path(job["within"]),
                job["keep_free"]).run()
    except OSError as problem:
        if problem.errno not in (errno.ENOSPC, errno.EDQUOT):
            raise
        say({"disk_full": True})
    finally:
        readers.close_general_reader()


if __name__ == "__main__":
    main()
