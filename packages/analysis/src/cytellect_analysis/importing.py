"""The import: the files that a researcher chose become fields (docs/generic-regions.md, "Imports").

``Reading`` goes through the files set by set (import_sets.py). It looks at the pictures of a set, decides which of them are fields
(import_planes.py, import_seen.py), takes the planes that are used without asking, and writes each field as our own OME-TIFF and an
array for each colour, with what was read and how (reading_contracts.py). Nothing after this knows the format of a file. What is
not used is listed with its reason.

Every reading decides about all files from the beginning. What an earlier one saw in them is kept with the import, and what it made
stays where it is still what is wanted: so reading again gives what reading anew would give, and costs little.

It runs in a process of its own (``main``), because a broken file may take all memory or never end: a line of JSON on the input
says what to read, and what it finds comes out line by line.
"""
from __future__ import annotations

import errno
import hashlib
import json
import math
import os
import re
import shutil
import sys
import time
from bisect import insort
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field, replace
from functools import cached_property, partial
from itertools import pairwise
from pathlib import Path
from typing import Any, TextIO

import numpy as np

from . import open_images as readers
from .colour_identity import Colour, KnownColours, stain_of, together
from .import_planes import (
    Position,
    Taken,
    View,
    colours_in,
    colours_of,
    form_of,
    heights_of,
    holds_regions,
    positions,
    said_of,
    viewed,
)
from .import_seen import Seen, may_lie_over, shown_in
from .import_sets import STITCHED, File, Together, arranged, digest_of, look, owners_of, stem
from .open_images import (
    Channel,
    ImageFile,
    MissingPlane,
    NoPicture,
    Picture,
    open_images,
    plausible_size,
)
from .reading_contracts import (
    FieldReading,
    ImportPlan,
    PlannedField,
    PlannedFile,
    ReadingChoice,
)
from .same_place import one_place, reduced

NUCLEAR = {"dapi": "DAPI", "hoechst": "Hoechst", "draq5": "DRAQ5", "draq7": "DRAQ7"}
RECORD = re.compile(r"\.(?:ome|xml)$|metadata\.txt$", re.I)  # files that hold no planes, but what the others show
AMONG_PLACES = frozenset({"TIFF", "OME-TIFF", "Tagged Image File Format"})  # in whose sets a file may hold another place
LOSSY = frozenset({"JPEG", "WEBP"})
OPEN_AT_ONCE = 16  # files
PACKED_ABOVE = 32 * 1024**2  # bytes of pixels
COMPARED = 12  # fields, where the names can be read in two ways
WAITING_FILES, WAITING_BYTES = 48, 256 * 1024**2  # that stay open until it is their turn, and what these hold in memory
# Reasons that may have gone when an import is started again: files were added, or the computer has more to give.
MAY_CHANGE = frozenset({"companions_missing", "part_of_another", "failed", "memory", "time", "disk_full", "reader_missing"})
VERSION = 1  # of what is kept of a look at a set

type Shown = tuple[str, str | None, list[str], int]  # why a picture is set aside, for whom by name and by key, and for how many
type Held = tuple[AbstractContextManager[ImageFile], ImageFile]  # an open file, and what closes it


@dataclass
class Source:
    """Where the pixels of a picture come from, while its files can be opened."""
    opened: ImageFile
    pictures: list[Picture]  # one, or one for each colour that lies in a picture or a file of its own
    views: Callable[[ReadingChoice], list[View]]
    files: Callable[[ReadingChoice], list[File]]  # that the time which is used is read from
    words: Sequence[PlannedFile | None] = ()  # what the name of the file of each view says
    stands: Mapping[int, float] = field(default_factory=dict)  # where the focus stood, for each height with a file of its own


@dataclass
class Report:
    """What became of the pictures of a set."""
    one: Together
    record: dict[str, Any]
    fields: list[dict[str, Any]] = field(default_factory=list)
    aside: list[dict[str, Any]] = field(default_factory=list)
    without: list[dict[str, Any]] = field(default_factory=list)

    def told(self, read: int) -> dict[str, Any]:
        return {"set": self.one.key, "record": self.record, "fields": self.fields, "aside": self.aside, "without": self.without, "read": read}


@dataclass
class Reading:
    """One pass over the files of an import."""
    import_id: str
    files: list[File]
    out: Path  # each field gets a folder here
    scratch: Path
    say: Callable[[dict[str, Any]], None]
    plan: ImportPlan = field(default_factory=ImportPlan)
    use: frozenset[str] = frozenset()  # keys of what was set aside and is used all the same
    forms: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # another way to read a form
    single: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # or one field, by its key
    known: KnownColours = field(default_factory=KnownColours)
    rows: Sequence[Mapping[str, Any]] = ()  # the fields that are there (row_of)
    others: Sequence[Mapping[str, Any]] = ()  # images that came into the workspace in another way: "name" and "content"
    seen: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # what earlier readings saw in each set of files
    again: bool = False  # whether what failed for want of something is tried once more
    coming: Sequence[str] = ()  # paths of files that have not arrived whole
    later: frozenset[str] = frozenset()  # files and pictures that are read another time, with more memory
    lost: Mapping[str, str] = field(default_factory=dict)  # those that took too much then, too, and why
    within: Path | None = None
    keep_free: int = 0  # bytes on the disk
    strict: bool = False  # for the tests: a fault of this code ends the reading
    hashes: dict[Path, str] = field(default_factory=dict)
    owner: dict[str, str] = field(default_factory=dict)  # the set that each file went into
    _files_of: dict[str, set[str]] = field(default_factory=dict)  # and the files of each set
    pictures: list[tuple[str, Seen]] = field(default_factory=list)  # all that were seen, each with its set
    made: dict[str, list[tuple[str, Seen]]] = field(default_factory=dict)  # those that are fields, by the folder of their files
    _open: dict[tuple[str, ...], list[Together]] = field(default_factory=dict)  # sets whose names can be read in two ways, by the words
    _decided: dict[tuple[str, ...], bool] = field(default_factory=dict)  # whether they show one place
    ready: dict[Path, Held] = field(default_factory=dict)  # files that were opened before their turn
    _said: float = field(default_factory=time.monotonic)
    _busy: tuple[str, str | None] = ("", None)

    # --- all files ---

    def run(self) -> None:
        try:
            looked = look(self.files, self.scratch, self.room, self._alive, self._skipped)
        except MemoryError:
            self.say({"stopped": "memory"})
            return
        self.all = {file.id: file for file in looked.all}
        self._ahead = {file.id for file in self.files} & {file.id for file in looked.files}  # of the chosen files; a ZIP is one
        self.say({"read": len(self.files) - len(self._ahead), "without": [self._without(one, one["path"]) for one in looked.without]})
        queue = [(self._turn(one, number), one) for number, one in enumerate(
            arranged(looked.files, self.plan, [*self.coming, *(one["path"] for one in looked.without)]))]
        for _, one in queue:
            if one.plan is not None and not one.plan.sure:
                self._open.setdefault(marks_of(one.plan), []).append(one)
        queue.sort(key=first_of)
        waiting = dict[str, dict[str, Any]]()
        while queue:
            turn, one = queue.pop(0)
            free = [index for index, file in enumerate(one.files) if self.owner.get(file.id, one.key) == one.key]
            if len(free) < len(one.files):  # a file of the microscope has named them
                for index in free:
                    insort(queue, ((*turn, index), alone(one, index)), key=first_of)
                continue
            if any(file.id in self.later for file in one.files):
                continue
            try:
                with OpenFiles(self) as files:
                    record = waiting.pop(one.key, None) or self._still(one) or self._look(one, files)
                    self._take(one, record)
                    one.how = one.how or record.get("how")
                    if record.get("alone"):
                        files.leave()
                        self.say({**Report(one, record).told(0), "alone": True})
                        for index, part in enumerate(taken_apart(one, record["alone"])):
                            insort(queue, ((2, *turn[1:], index) if part.own else (*turn, index), part), key=first_of)
                        continue
                    if turn[0] == 0 and turn[1] and "pictures" in record:
                        # Added later, it takes its files first. Whether its pictures are used is seen after those that were there.
                        waiting[one.key] = record
                        insort(queue, ((1, *turn[1:]), one), key=first_of)
                        continue
                    report = Report(one, record)
                    self._decide(report, files)
            except MemoryError as problem:
                self.say({"stopped": getattr(problem, "why", "memory")})
                return
            except Exception as problem:  # a fault of this code: it costs this set, and what was read of it before stays
                fault = self._failure(problem, one.files[0])
                report = Report(one, self._nothing(one), without=[self._without(fault, fault["path"])])
            self.say(report.told(self._count([*(self.all[mark] for mark in report.record["files"]), *one.files])))
        for manager, _ in self.ready.values():
            manager.__exit__(None, None, None)
        self._tell_newer()
        self.say({"end": True})

    def _turn(self, one: Together, number: int) -> tuple[int, ...]:
        """When a set has its turn. A file that names others comes first, because what it uses is not opened again. What was added
        later comes after what was there before, unless the researcher uses it. And what may only show the same as another one comes
        after that: tiles after the picture that was joined from them, a projection after its stack."""
        kind = 1 if not one.late and STITCHED.search(name_of(one)) else 2 if not one.late else 3
        return 0 if one.index else 1, 0 if self._used & {digest_of(file.id) for file in one.files} else round_of(one), 0 if one.index else kind, number

    @cached_property
    def _used(self) -> set[str]:
        return {key.rpartition("-")[0] for key in self.use}

    def _count(self, files: Sequence[File]) -> int:
        """How many of the chosen files are done with now."""
        new = {file.id for file in files} & self._ahead
        self._ahead -= new
        return len(new)

    def _of_others(self, one: Together, marks: Iterable[str]) -> set[str]:
        """Which of these files belong to another set and stay there. A set takes over another one only when it holds all of it:
        so its files never go to and fro between two that name them."""
        found, wanted = set[str](), {*marks}
        for key in {self.owner[mark] for mark in wanted if self.owner.get(mark, one.key) != one.key}:
            found |= set() if self._files_of[key] <= wanted else self._files_of[key] & wanted
        return found

    def _take(self, one: Together, record: Mapping[str, Any]) -> None:
        """The files of a set belong to it now. Sets that it holds as a whole are no more: only a file that names others holds more
        than itself."""
        others = {self.owner[mark] for mark in record["files"] if self.owner.get(mark, one.key) != one.key}
        if others:
            self.pictures = [pair for pair in self.pictures if pair[0] not in others]
            self.made = {home: [pair for pair in there if pair[0] not in others] for home, there in self.made.items()}
            left_ = {seen.key for pairs in self.made.values() for _, seen in pairs}
            self._holding = {part: [holder for holder in holders if not holder[0] or holder[0] in left_] for part, holders in self._holding.items()}
        for key in others:
            del self._files_of[key]
            self.say({"set": key, "gone": True})
        if not record.get("alone"):
            self.owner.update(dict.fromkeys(record["files"], one.key))
            self._files_of[one.key] = {*record["files"]}

    @contextmanager
    def open(self, file: File, within: Path | None = None) -> Iterator[ImageFile]:
        """What a file names is only looked for among the files of this import: beside it, or in the ZIP that it came in."""
        if why := self.lost.get(file.id):
            raise NoPicture(why=why)
        self._now(file.path, file.id)
        with open_images(file.place, within or (self.scratch if file.place.is_relative_to(self.scratch) else self.within)) as opened:
            if not opened.library:  # Bio-Formats says 1 µm of an image without a size
                opened.pictures = [replace(one, pixel_size_um=None) if one.pixel_size_um == (1, 1) else one for one in opened.pictures]
            yield opened

    def _now(self, path: str, at: str, of: str | None = None) -> None:
        """Says what is opened or read now, ``of`` which picture: when the process ends here, that is what took too much."""
        if self._busy != (at, of):
            self._busy = at, of
            self.say({"now": path, "at": at, "of": of})

    def _skipped(self, file: File) -> str | None:
        """Says that a ZIP, or an entry of one, is unpacked now. The answer is why it is not, "" when that comes another time."""
        if file.id in self.lost or file.id in self.later:
            return self.lost.get(file.id, "")
        self._now(file.path, file.id)
        return None

    def room(self, needed: int) -> bool:
        return shutil.disk_usage(self.scratch).free - needed > self.keep_free

    def _alive(self) -> None:
        """Said while much is read, so that a long stack or a large file is not taken for one that hangs."""
        if time.monotonic() - self._said > 1:
            self._said = time.monotonic()
            self.say({"alive": True})

    # --- what is in a set ---

    def _still(self, one: Together) -> dict[str, Any] | None:
        """What an earlier reading saw in a set, when it would see the same now."""
        record = self.seen.get(one.key)
        if record is None or (record["version"], record["words"]) != (VERSION, one.words) or record["around"] not in ("", self._around(one)):
            return None
        if any(mark not in self.all or self.owner.get(mark, one.key) != one.key or mark in self.lost for mark in record["files"]):
            return None
        if any(self._there(one, name) for name in record["absent"]) or self.again and any(entry["why"] in MAY_CHANGE for entry in record["none"]):
            return None
        if one.plan is not None and one.plan.sure and "how" in record:  # somebody has said since what the names left open
            if record["how"] == "several_places":
                return None
            record = {name: value for name, value in record.items() if name != "how"}
        tried = {key: {way: entry for way, entry in ways.items() if not self.again or entry["why"] not in MAY_CHANGE} for key, ways in record["tried"].items()}
        return {**record, "tried": tried, "regions": [*record["regions"]]}

    def _look(self, one: Together, files: OpenFiles) -> dict[str, Any]:
        """Open a set and say what is in it. ``files``: all that belong to it; ``none``: those that gave nothing, and why; ``tried``:
        ways to read a picture that failed; ``regions``: pictures that hold the numbers of regions."""
        record = self._nothing(one)
        try:
            if one.plan is not None:
                self._look_at_plan(one, one.plan.files, files, record)
            else:
                self._look_at_file(one, files, record)
        except Exception as problem:
            record["none"] = [self._failure(problem, one.files[0], one.index)]
            record["absent"] = [beside_of(name) for name in getattr(problem, "absent", ())]
        return record

    @staticmethod
    def _nothing(one: Together) -> dict[str, Any]:
        return {"version": VERSION, "words": one.words, "files": [file.id for file in one.files], "around": "", "absent": [], "none": [], "tried": {}, "regions": []}

    def _failure(self, problem: Exception, file: File, index: bool = False) -> dict[str, Any]:
        """Why a file, or a picture of it, gave nothing. What the computer lacks for all of them is no fault of one."""
        if isinstance(problem, MemoryError) or isinstance(problem, OSError) and problem.errno in (errno.ENOSPC, errno.EDQUOT):
            raise problem
        if isinstance(problem, NoPicture):
            return {**none_of(file, problem, index), "mark": file.id}
        if self.strict and not isinstance(problem, OSError):
            raise problem
        return {"why": "damaged" if isinstance(problem, OSError) else "failed", "path": file.path, "mark": file.id}

    def _around(self, one: Together) -> str:
        """Names all that lies in the folder of a set, and below it: some readers look there for more than a file names."""
        return digest_of("\n".join(self._below.get(one.files[0].home, ())))

    @cached_property
    def _below(self) -> dict[str, list[str]]:
        found = dict[str, list[str]]()
        for mark in sorted(self.all):
            folder = mark
            while folder:
                folder = folder.rpartition("/")[0]
                found.setdefault(folder, []).append(mark)
        return found

    @cached_property
    def _by_top(self) -> dict[str, list[File]]:
        """The files by the first name of their paths: that of a folder that was chosen, or their own."""
        found = dict[str, list[File]]()
        for file in self.all.values():
            found.setdefault(file.path.partition("/")[0], []).append(file)
        return found

    def _there(self, one: Together, name: str) -> bool:
        """Whether a file or a folder that a set lacked is there now."""
        beside = f"{one.files[0].home}/{name}".lstrip("/")
        return beside in self.all or beside in self._below or bool(self._elsewhere(one.files[0], [name]))

    def _elsewhere(self, first: File, names: Iterable[str]) -> dict[str, File]:
        """What a file lacks beside it, when it was chosen without the folder that it lies in: "x.oif.files" for "Day 1/x.oif". By
        the paths below that folder. Nothing when there is another file of its name: nobody knows to which of them it belongs."""
        if self._named[first.name] > 1:
            return {}
        found = dict[str, File]()
        for file in (file for name in names for file in self._by_top.get(last_of(name), ())):
            if file.path in found or file.id in self.owner:
                return {}
            found[file.path] = file
        return found

    @cached_property
    def _named(self) -> Counter[str]:
        return Counter(file.name for file in self.all.values())

    @cached_property
    def _order(self) -> dict[str, int]:
        return {mark: number for number, mark in enumerate(self.all)}

    @cached_property
    def _places(self) -> dict[Path, File]:
        return {file.place.resolve(): file for file in self.all.values()}

    @cached_property
    def _overlays(self) -> dict[str, set[str]]:
        """Pictures that the plan calls overlays, and the names of the files whose colours they show."""
        found = dict[str, set[str]]()
        for plan in self.plan.fields:
            for path in plan.overlays:
                found.setdefault(path, set()).update(stem(said.path) for said in plan.files)
        return found

    # --- one file, with the others that it names ---

    def _look_at_file(self, one: Together, files: OpenFiles, record: dict[str, Any]) -> None:
        first = one.files[0]
        try:
            opened = files.gathered(first, (), {}, "own") if one.own else files.open(first)
            if opened.absent and not one.own and (more := self._elsewhere(first, map(last_of, opened.absent))):
                opened = files.gathered(first, opened.files, more)
        except NoPicture as problem:
            if one.own or not (more := self._elsewhere(first, map(last_of, problem.absent))):
                raise
            opened = files.gathered(first, (), more)
        taken = files.named_by(first, opened)
        held = {file.id for picture in opened.pictures for name in picture.files if (file := files.places.get(Path(name).resolve()))}
        if held and first.id not in held and opened.library == "tifffile" and not one.index and not one.own:
            # A copy by another name of a file of the set, whose record speaks of that one. A TIFF has planes of its own: it is read by
            # itself, when all others were.
            record["alone"], record["around"] = "own", self._around(one)
            return
        elsewhere = self._of_others(one, (file.id for file in taken))
        if elsewhere:  # a second record of the same files, or a copy of one of them by another name: it has what no other set has
            try:
                opened = files.gathered(first, (file.place for file in taken if file.id not in elsewhere), {}, "own")
            except NoPicture:
                raise NoPicture(why="not_an_image") from None
            taken = files.named_by(first, opened)
        record["files"] = list(dict.fromkeys([*record["files"], *(file.id for file in taken)]))
        # What lies there and belongs to another set is not missed.
        record["absent"] = [name for name in map(beside_of, opened.absent) if not (one.own or elsewhere) or f"{first.home}/{name}".lstrip("/") not in self.all]
        if one.own or elsewhere or one.index or len(taken) > 1 or opened.library == "oirfile" or re.search("_MMStack|NDTiff", first.name):
            record["around"] = self._around(one)
        # A picture is the files that hold it, with its number in each of them.
        own, turns = list[list[tuple[File, int]]](), Counter[str]()
        for picture in opened.pictures:
            hold = [file for name in picture.files if (file := files.places.get(Path(name).resolve()))] or (taken if len(opened.pictures) == 1 else [first])
            own.append([(file, turns[file.id]) for file in hold])
            turns.update(file.id for file in hold)
        # Files that are read with this set, where nobody says for which picture.
        record["whole"] = sorted({file.id for file in taken} - turns.keys())
        found, left = positions(opened.pictures)
        of = sum(not other.beside for other in opened.pictures)
        absent = sorted(map(last_of, record["absent"]))
        told = absent if opened.format not in AMONG_PLACES else [name for name in absent if RECORD.search(name)]

        def seen(position: Position, several: bool) -> dict[str, Any]:
            picture, numbers = position.pictures[0], [opened.pictures.index(one) for one in position.pictures]
            parts = sorted(((file, turn) for number in numbers for file, turn in own[number]), key=lambda part: self._order[part[0].id])
            hold = list({file.id: file for file, _ in parts}.values())
            rest = [file for file in (hold if picture.files else taken) if file.id != first.id]
            called = (position_of(picture, first) or str(position.number + 1)) if of > 1 or several else None
            return self._seen(one, Seen(
                key_of(parts[0][0], parts[0][1]), [(file.id, turn) for file, turn in parts], first.id, first.path, first.home, form_of(opened.format, position.pictures),
                field_name(one, called if several else None), position.number, (picture.sizes["Y"], picture.sizes["X"]),
                sum(member.sizes["C"] for member in position.pictures), picture.sizes["Z"], picture.sizes["T"], picture.samples, of, called,
                picture.pixel_size_um, [stem(file.name) for file in hold], other_size=[*one.apart],
                same_place=[name for other in position.same_place if (name := position_of(other, first))], absent=absent, told=told), hold, Source(
                    opened, position.pictures, partial(views_of, opened, position.pictures),
                    lambda _settings: [first, *sorted(rest, key=lambda file: file.path)], (one.said,)), files)

        record["pictures"] = [seen(position, len(found) > 1 or bool(elsewhere)) for position in found]
        record["left"] = [{"why": group.why, "of": group.of, "pictures": [seen(position, True) for position in group.positions]} for group in left]

    def _seen(self, one: Together, seen: Seen, hold: Sequence[File], source: Source, files: OpenFiles) -> dict[str, Any]:
        """A picture as it is kept. ``hold``: its files that are read."""
        read = {file.id for file in hold}
        seen.words, seen.title = one.words, name_of(one)
        seen.shows = sorted(self._overlays.get(seen.path, ())) if len(one.files) == 1 else []
        seen.content = [(self._hash(self.all[mark])[:16], number) for mark, number in seen.parts if mark in read]
        if seen.samples == seen.colours == 3 and seen.heights == seen.times == 1 and (seen.shows or may_lie_over(seen.names[0])):
            view, = source.views(ReadingChoice())
            seen.carries = colours_in(*(view.plane(part, 0, 0) for part in range(3)))
        files.sources[seen.key] = source
        return seen.kept()

    # --- files that are one field by their names ---

    def _look_at_plan(self, one: Together, plans: Sequence[PlannedFile], files: OpenFiles, record: dict[str, Any]) -> None:
        """A field whose colours, heights or times lie in files of their own. When a file holds more than one such part, each is read
        for itself. A file that is broken is named, and its plane is missing. One of another size in pixels is a field of its own: it
        would have to be stretched to fit."""
        words = in_turn(list(dict.fromkeys(plan.colour for plan in (*plans, *one.lost))))
        heights, times = with_gaps(sorted({plan.z or 0 for plan in plans})), sorted({plan.t or 0 for plan in plans})
        by_place = {(plan.colour, plan.z or 0, plan.t or 0): file for plan, file in zip(plans, one.files, strict=True)}
        parts = dict[tuple[str | None, int], tuple[ImageFile, Picture]]()
        for (word, z, t), file in by_place.items() if len(by_place) == len(plans) else ():
            if t != times[0]:
                continue  # the other times are opened when one of them is wanted
            try:
                part = files.only_picture(file)
            except Exception as problem:
                record["none"].append(self._failure(problem, file))
                continue
            if part is None or part[1].sizes["C"] != part[1].samples:
                break
            parts[word, z] = part
        else:
            inside = {(picture.sizes["Z"], picture.sizes["T"]) for _, picture in parts.values()}
            if len(by_place) == len(plans) and len(inside) < 2 and not len(heights) * len(times) > 1 < max((z * t for z, t in inside), default=1):
                if one.plan is not None and not one.plan.sure and len(words) > 1:
                    files.leave()  # they are compared with the others
                    record["how"] = "one_place" if self._show_one_place(marks_of(one.plan)) else "several_places"
                if record.get("how") == "several_places":
                    record["alone"] = "places"
                else:
                    record["pictures"] = self._fields_of_plan(one, plans, files, parts, by_place, words, heights, times)
                return
            record["alone"] = "apart" if len(inside) > 1 else "each"
            return
        record["alone"] = "each"

    def _show_one_place(self, marks: tuple[str, ...]) -> bool:
        """Whether files whose names can be read in two ways are colours of one place. It is decided once for all names that differ
        by the same words, by the pixels of some of them, spread over all: whoever wrote them meant the same everywhere."""
        if marks not in self._decided:
            there = [one for one in self._open[marks] if not any(file.id in self.later or file.id in self.lost for file in one.files)]
            chosen = [there[number * len(there) // COMPARED] for number in range(COMPARED)] if len(there) > COMPARED else there
            self._decided[marks] = one_place([pictures for one in chosen if len(pictures := self._to_compare(one)) > 1])
        return self._decided[marks]

    def _to_compare(self, one: Together) -> list[np.ndarray]:
        """A small copy of one plane of each colour: of a stack the one in the middle, of a film the first moment."""
        found, parts = list[np.ndarray](), dict[str | None, list[tuple[int, int, File]]]()
        for said, file in zip(one.plan.files if one.plan else (), one.files, strict=True):
            parts.setdefault(said.colour, []).append((said.t or 0, said.z or 0, file))
        with OpenFiles(self) as files:
            for members in parts.values():
                first = min(t for t, _, _ in members)
                heights = sorted(((z, file) for t, z, file in members if t == first), key=lambda pair: pair[0])
                try:
                    part = files.only_picture(heights[len(heights) // 2][1])
                    if part is not None and part[1].sizes["C"] == part[1].samples:  # else the names say no colours
                        opened, picture = part
                        planes = [reduced(opened.plane(picture, c=c, z=picture.sizes["Z"] // 2)) for c in range(picture.samples)]
                        found.append(np.maximum.reduce(planes))
                except MemoryError:
                    raise
                except Exception:  # a broken one: that is said when it has its turn
                    continue
            if one.key not in self.seen:
                files.leave()
        return found

    def _fields_of_plan(self, one: Together, plans: Sequence[PlannedFile], files: OpenFiles, parts: Mapping[tuple[str | None, int], tuple[ImageFile, Picture]],
                        by_place: Mapping[tuple[str | None, int, int], File], words: Sequence[str | None], heights: Sequence[int], times: Sequence[int]) -> list[dict[str, Any]]:
        """The files of one size, and for each other size and colour those that have it."""
        shapes = {place: (picture.sizes["Y"], picture.sizes["X"]) for place, (_, picture) in parts.items()}
        most = max(shapes.values(), key=list(shapes.values()).count, default=None)
        groups = dict[Any, list[tuple[str | None, int]]]()
        for place, shape in shapes.items():
            groups.setdefault(None if shape == most else (shape, place[0]), []).append(place)
        found, named_ = [], {place: by_place[*place, times[0]] for place in parts}
        for group, places in sorted(groups.items(), key=lambda pair: pair[0] is not None):
            others = [named_[place].name for place in parts if place not in places] if group is None else [named_[groups[None][0]].name]
            found.append(self._joined(one, files, {place: parts[place] for place in places}, by_place, words if group is None else [places[0][0]],
                                      heights if group is None else sorted(z for _, z in places), times, others, group is None,
                                      {plan.colour: plan for plan in reversed((*plans, *one.lost))}))
        return found

    def _joined(self, one: Together, files: OpenFiles, parts: Mapping[tuple[str | None, int], tuple[ImageFile, Picture]], by_place: Mapping[tuple[str | None, int, int], File],
                words: Sequence[str | None], heights: Sequence[int], times: Sequence[int], other_size: Sequence[str], main: bool,
                plans: Mapping[str | None, PlannedFile]) -> dict[str, Any]:
        """One field from files that hold one plane of one colour each, or one stack of one colour each."""
        whole, (opened, some) = len(heights) == len(times) == 1, next(iter(parts.values()))
        # A colour of which no file could be read belongs to the field all the same: it says what it lacks.
        pictures = [next((picture for (word, _), (_, picture) in parts.items() if word == wanted), replace(some, channels=(Channel(),) * some.samples)) for wanted in words]
        mine = {place: file for place, file in by_place.items() if place[:2] in parts}
        hold = sorted(mine.values(), key=lambda file: self._order[file.id])
        first = next(file for file in one.files if file in hold)

        def plane_at(word: str | None, c: int, z: int, t: int) -> np.ndarray:
            file = mine.get((word, heights[0 if whole else z], times[0 if whole else t]))
            if file is None:
                raise MissingPlane("missing_file")
            self._now(file.path, file.id, seen.key)
            part = files.only_picture(file)
            if part is None or any(part[1].sizes[axis] != some.sizes[axis] for axis in "YX"):
                raise MissingPlane("missing_file")
            return part[0].plane(part[1], c=c, z=z if whole else 0, t=t if whole else 0)

        def views(settings: ReadingChoice) -> list[View]:
            planes = [partial(plane_at, word) for word in words]
            return [viewed(plane, picture, settings) if whole else View({**picture.sizes, "Z": len(heights), "T": len(times)}, picture.channels, plane, picture.samples)
                    for plane, picture in zip(planes, pictures, strict=True)]

        def sources(settings: ReadingChoice) -> list[File]:
            moment = times[min(settings.time or 0, len(times) - 1)]
            return [file for (_, _, t), file in mine.items() if t == moment]

        seen = Seen(
            key_of(hold[0], 0), [(file.id, 0) for file in hold], first.id, first.path, first.home, form_of(opened.format, pictures, len(heights), len(times)),
            named((one.plan.name if one.plan else None) or common_name([file.name for file in one.files])) if main else named(stem(first.name)), 0,
            (some.sizes["Y"], some.sizes["X"]), sum(picture.sizes["C"] for picture in pictures), max(len(heights), some.sizes["Z"]), max(len(times), some.sizes["T"]),
            some.samples, size_um=some.pixel_size_um, names=[stem(file.name) for file in hold], other_size=[*other_size])
        stands = {heights.index(z): picture.height_um for (_, z), (_, picture) in parts.items() if picture.height_um is not None and not whole}
        return self._seen(one, seen, sources(ReadingChoice()), Source(opened, pictures, views, sources, [plans[word] for word in words], stands), files)

    # --- which pictures are fields ---

    def _decide(self, report: Report, files: OpenFiles) -> None:
        """What becomes of each picture of a set. One that is there as it is wanted stays, every other one that is used is read."""
        one, record = report.one, report.record
        report.without += [self._without(entry, entry["path"]) for entry in record["none"]]
        for saved_ in record.get("pictures", ()):
            seen = self._heard(one, saved_)
            shown = self._shown_by(seen)
            if shown is not None:
                report.aside.append(aside_of([seen], *shown))
            if shown is None or seen.key in self.use:
                self._use(report, seen, files)
        for group in record.get("left", ()):
            members = [self._heard(one, saved_) for saved_ in group["pictures"]]
            report.aside.append(aside_of(members, group["why"], group["of"], [], len(members)))
            for seen in members if members[0].key in self.use else ():
                self._use(report, seen, files)

    def _heard(self, one: Together, saved_: Mapping[str, Any]) -> Seen:
        seen = Seen.of_kept(saved_)
        seen.round, seen.how = round_of(one), one.how
        self.pictures.append((one.key, seen))
        return seen

    def _shown_by(self, seen: Seen) -> Shown | None:
        """Why a picture is not used: a field that is there holds the same, or it was added after one that it shows. That one stays
        until the researcher chooses."""
        if copy := self._copy_of(seen):
            return "copy", copy[1], [copy[0]] if copy[0] else [], 1
        there = [other for _, other in self.made.get(seen.home, ())]
        for other in there:
            if why := shown_in(seen, other, len(there) == 1):
                return why, other.name, [other.key], 1
        before = [other for other in there if other.round < seen.round and shown_in(other, seen, len(there) == 1)] if seen.key not in self.use else []
        return ("instead", before[0].name, [other.key for other in before], len(before)) if before else None

    def _tell_newer(self) -> None:
        """A picture that was added later and is used instead of others is listed all the same: so it can be taken back."""
        for key, seen in self.pictures:
            if seen.round and seen.key in self.use:
                before = [other for _, other in self.pictures if other.home == seen.home and other.round < seen.round]
                if shown := [other for other in before if shown_in(other, seen, len(before) == 1)]:
                    self.say({"set": key, "more": aside_of([seen], "instead", shown[0].name, [other.key for other in shown], len(shown))})

    def _copy_of(self, seen: Seen) -> tuple[str, str] | None:
        """A field that holds the same bytes, in this import (then with its key) or anywhere else in the workspace: "a.tif", chosen
        once more alone, is no new image where a field has it for one of its colours."""
        content = {*seen.content}
        for key, name, held in self._holding.get(seen.content[0], ()) if content else ():
            if key != seen.key and content <= held:
                return key, name
        return None

    @cached_property
    def _holding(self) -> dict[tuple[str, int], list[tuple[str, str, set[tuple[str, int]]]]]:
        """The images of the workspace, by each file that they were made of and the number of the picture in it."""
        found: dict[tuple[str, int], list[tuple[str, str, set[tuple[str, int]]]]] = {}
        for other in self.others:
            content = {(digest, number) for digest, number in other["content"]}
            for part in content:
                found.setdefault(part, []).append(("", other["name"], content))
        return found

    def _is_used(self, report: Report, seen: Seen, row: str | None, lacks: bool) -> None:
        """A picture is a field now, or still. ``row``: the one that is there; ``lacks``: whether planes of it could not be read."""
        self.made.setdefault(seen.home, []).append((report.one.key, seen))
        for part in seen.content:
            self._holding.setdefault(part, []).append((seen.key, seen.name, {*seen.content}))
        report.fields.append({"key": seen.key, "parts": seen.parts, "row": row, "name": seen.name, "facts": facts_of(seen, lacks)})

    # --- how a picture is read ---

    @cached_property
    def _by_part(self) -> dict[tuple[str, int], list[Mapping[str, Any]]]:
        """The fields that are there, by each part of what they are."""
        found = dict[tuple[str, int], list[Mapping[str, Any]]]()
        for row in self.rows:
            for mark, number in row["made_of"]["parts"]:
                found.setdefault((mark, number), []).append(row)
        return found

    def _rows_of(self, seen: Seen) -> list[Mapping[str, Any]]:
        """The fields that were made of the same files, or of one of them."""
        return list({row["id"]: row for part in seen.parts for row in self._by_part.get(part, ())}.values())

    def _way(self, seen: Seen, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """How a picture is to be read: as was chosen for it, else for its form. What was chosen for others that it is made of now
        holds when it was the same for all of them."""
        chosen = [self.single.get(row["key"]) for row in rows] or [self.single.get(seen.key)]
        own = chosen[0] if all(one == chosen[0] for one in chosen) else None
        return dict(own if own is not None else self.forms.get(seen.form) or {})

    def _use(self, report: Report, seen: Seen, files: OpenFiles) -> None:
        """Make a field of a picture, or leave the one that is there. When it cannot be read in the way that was chosen, it stays as
        it is, or is read in the usual one: a choice never costs an image."""
        rows = self._rows_of(seen)
        row = next((row for row in rows if (row["made_of"]["by"], as_parts(row["made_of"]["parts"])) == (seen.by, seen.parts)), None)
        wanted, tried, failed = self._way(seen, rows), report.record["tried"].setdefault(seen.key, {}), list[dict[str, Any]]()
        if seen.key in report.record["regions"]:
            report.aside.append(aside_of([seen], "regions", None, [], 1))
            if seen.key not in self.use:
                return
        for choice in [wanted, {}] if wanted else [wanted]:
            way = way_of(choice, seen.words)
            if row is not None and (failed or row["way"] == way):
                self._is_used(report, seen, row["id"], row["lacks"])
                break
            if way not in tried:
                if seen.key in self.later:
                    return
                info = self._read(report, seen, choice, way, files, row)
                if info is None:
                    return
                if "why" not in info:
                    self._is_used(report, seen, None, bool(info["reading"].get("not_read")))
                    break
                tried[way] = info
            failed.append(tried[way])
        else:
            report.without.append(self._without(failed[-1], failed[-1]["path"], seen))
            return
        report.without += [{**self._without(entry, entry["path"], seen), "kept": True, "chosen": True} for entry in failed]

    def _without(self, entry: Mapping[str, Any], path: str, seen: Seen | None = None) -> dict[str, Any]:
        """What gave no picture, as it is told. ``kept``: an image of it, from an earlier reading, stays."""
        marks = [mark for mark, _ in seen.parts] if seen else [entry["mark"]]
        there = any(part in self._by_part for part in seen.parts) if seen else any(
            own == mark or own.startswith(f"{mark}/") for mark in marks for own, _ in self._by_part)
        return {**{name: value for name, value in entry.items() if name != "mark"}, "path": path, "marks": marks, "kept": there}

    def _read(self, report: Report, seen: Seen, choice: Mapping[str, Any], way: str, files: OpenFiles, row: Mapping[str, Any] | None) -> dict[str, Any] | None:
        """Read a picture in one way and write its field. Its record, or why there is none. None for a picture of numbered regions
        that nobody asked for."""
        path = f"{seen.path} / {seen.picture}" if seen.picture else seen.path
        if why := self.lost.get(seen.key):
            return {"why": why, "path": path, "mark": seen.by}
        self._now(seen.path, seen.key)
        folder, before, info = self.out / f"{seen.key}-{way}", self.known.copy(), None
        try:
            if seen.key not in files.sources:
                fresh = self._look(report.one, files)
                if seen.key not in files.sources:
                    return {"why": "failed", "mark": seen.by, **next(iter(fresh["none"]), {}), "path": path}
            source, settings = files.sources[seen.key], ReadingChoice.model_validate(choice)
            views = source.views(settings)
            view = views[0]
            moment = min(settings.time or 0, view.sizes["T"] - 1)
            mode, heights = heights_of(view, settings.heights)
            taken, exported, bright = list[Taken](), None, False
            for index, part in enumerate(views):
                part.plane = self._listened(part.plane)
                colours, kind, light = colours_of(part, moment, heights, settings.exported, source.opened.format in LOSSY)
                words = source.words[index] if index < len(source.words) else None
                for colour in colours:
                    if words is not None:
                        # Of three colours that one file has, nobody knows which one is the stain in its name.
                        colour.written = " ".join(filter(None, (words.colour, colour.said.name if len(colours) > 1 else None))) or None
                        colour.stain = words.stain if len(colours) == 1 else None
                    taken.append(replace(colour, number=len(taken)) if len(views) > 1 else colour)
                exported, bright = kind or exported, bright or light
            if len(taken) == 1 and row is None and len(seen.parts) == 1 and view.sizes["Z"] == view.sizes["T"] == 1 and seen.key not in report.record["regions"]:
                planes = taken[0].read()
                taken[0].read = lambda: planes
                if planes.values is not None and holds_regions(planes.values):
                    report.record["regions"].append(seen.key)
                    report.aside.append(aside_of([seen], "regions", None, [], 1))
                    if seen.key not in self.use:
                        return None
            if not self.room(12 * view.sizes["Y"] * view.sizes["X"] * len(taken)):  # twice the values, at four bytes or more, and the outlines
                raise OSError(errno.ENOSPC, "no_room")
            folder.mkdir(parents=True)
            written = self._colours(seen, taken, folder, mode == "projection", row)
            if not written.colours:
                return {"why": "cut_off" if source.opened.cut else "damaged", "path": path, "mark": seen.by}
            info = self._image_info(seen, source, settings, written, folder, view, moment, mode, heights, exported, bright)
        except Exception as problem:
            return {**self._failure(problem, self.all[seen.by]), "path": path}
        finally:
            if info is None:  # what is no field names no colours
                self.known.said, self.known.orders = before.said, before.orders
                shutil.rmtree(folder, ignore_errors=True)
        self.say({"field": {"key": seen.key, "way": way, "name": seen.name, "folder": folder.name, "image_info": info,
                            "made_of": {"by": seen.by, "words": seen.words, "parts": seen.parts, "content": seen.content}}})
        return info

    def _listened(self, plane: Callable[[int, int, int], np.ndarray]) -> Callable[[int, int, int], np.ndarray]:
        def read(c: int, z: int, t: int) -> np.ndarray:
            self._alive()
            return plane(c, z, t)
        return read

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

    def _colours(self, seen: Seen, taken: Sequence[Taken], folder: Path, projected: bool, row: Mapping[str, Any] | None) -> Written:
        """Read the colours one by one and write their arrays: a large mosaic never lies in memory with all of them."""
        found = [evidence_of(colour) for colour in taken]
        written, evidence = Written(), together([said for said, _ in found])
        ids = self._ids(seen, taken, evidence, row)
        for index, (colour, (name, matched), own, (_, source)) in enumerate(zip(taken, ids, evidence, found, strict=True)):
            planes = colour.read()
            self._now(seen.path, seen.key)
            if planes.missing:
                written.lost.append({"colour": (own.dye or own.name or f"c{index + 1}")[:300], "channel_id": None if planes.values is None else name,
                                     "planes": planes.missing})
            if planes.values is None:
                continue
            channel = specification(name, own, source, index)
            alike = sum(one["name"] == own.name and one["dye"] == own.dye for one in written.colours)
            if alike and (own.name or own.dye):  # a file may call two colours the same, as by the filter that both passed
                channel["label"] = f"{channel['label'][:112]} ({alike + 1})"
            written.shape = planes.values.shape
            written.kinds[name] = planes.values.dtype
            written.own[name] = (planes.values if planes.outline is None else planes.outline).dtype
            written.arrays[name] = saved(folder / f"channel-{name}.npy", planes.values)
            if projected and planes.outline is not planes.values and planes.outline is not None:
                written.outlines[name] = saved(folder / f"outline-{name}.npy", planes.outline)
            written.channels.append(channel)
            written.colours.append({"channel_id": name, "number": colour.number, "name": own.name, "dye": own.dye, "excitation_nm": own.excitation_nm,
                                    "emission_nm": own.emission_nm, "transmitted": own.transmitted, "matched": matched})
            written.said.append(replace(colour.said, name=channel["label"], dye=channel["stain"], transmitted=own.transmitted))
        # One OME-TIFF has one type for all colours, and the arrays are to say the same.
        if written.kinds:
            written.kind = np.result_type(*written.kinds.values())
            if written.kind.kind in "iu" and written.kind.itemsize == 8:  # OME-TIFF has none for so many digits, or for such signs
                written.kind = np.dtype(np.float64)
            for name, kind in written.kinds.items():
                if kind != written.kind:
                    written.arrays[name] = saved(folder / f"channel-{name}.npy", np.load(folder / f"channel-{name}.npy").astype(written.kind))
        return written

    def _ids(self, seen: Seen, taken: Sequence[Taken], evidence: Sequence[Colour], row: Mapping[str, Any] | None) -> list[tuple[str, str]]:
        """The ids of the colours. A field that is only read in another way keeps those that it had."""
        old = {number: (name, matched) for number, name, matched in row["colours"]} if row is not None and row["made_of"]["words"] == seen.words else {}
        if old and set(old) == {colour.number for colour in taken}:
            ids = [old[colour.number] for colour in taken]
            self.known.add((name, said) for (name, _), said in zip(ids, evidence, strict=True))
            return ids
        return [*self.known.identify(evidence)]

    def _image_info(self, seen: Seen, source: Source, settings: ReadingChoice, written: Written, folder: Path, view: View, moment: int, mode: str,
                    heights: Sequence[int], exported: str | None, bright: bool) -> dict[str, Any]:
        from defusedxml import ElementTree

        from .acquisition_record import record_from_ome
        from .region_contracts import RegionImageInfo

        opened, picture = source.opened, source.pictures[0]
        size = None if view.lines or not picture.pixel_size_um else plausible_size(*picture.pixel_size_um)
        ids, path = list(written.arrays), folder / "ome.tif"
        document = write_copy(path, [folder / f"channel-{name}.npy" for name in ids], replace(
            picture, name=seen.name, sizes={"C": len(ids), "Z": 1, "T": 1, "Y": written.shape[0], "X": written.shape[1]}, dtype=written.kind,
            bits=None if mode == "projection" and len(heights) > 1 else picture.bits, pixel_size_um=size, channels=tuple(written.said)), written.kind)
        count, times = view.sizes["Z"], view.sizes["T"]
        place = picture.place_um if picture.place_um and any(picture.place_um) else None
        reading = {
            "import_id": self.import_id, "sources": [{"path": file.path, "sha256": self._hash(file), "bytes": file.bytes} for file in source.files(settings)],
            "format": opened.format or "不明", **reader_of(opened), "place_um": [float(value) for value in place] if place else None, "form": seen.form,
            "colours": written.colours,
            "heights": {"count": count, "mode": mode, "first": heights[0], "last": heights[-1],
                        "step_um": picture.z_step_um or step_between(source.stands)} if count > 1 else None,
            "times": {"count": times, "used": moment, "step_s": picture.time_step_s, "used_s": when(picture, moment)} if times > 1 else None,
            "axis": view.axis, "exported": exported, "bright_ground": bright, "inverted": picture.inverted, "lines_over_time": view.lines, "upright": picture.upright,
            "not_read": written.lost, "cut_off": opened.cut, **facts_of(seen, bool(written.lost))}
        pixel = {"pixel_size_x_um": size[0], "pixel_size_y_um": size[1]} if size else None
        return RegionImageInfo.model_validate({
            "shape": list(written.shape), "channels": written.channels, "inputs": {"ome": recorded(path)}, "channel_arrays": written.arrays,
            "outline_arrays": written.outlines, "labels_array": None, "calibration": pixel and {**pixel, "source": "file"},
            "recorded_bits": {name: bits for name, kind in written.own.items() if (bits := bits_of(kind, picture.bits)) and bits < (bits_of(written.kind) or 99)},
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
    own: dict[str, np.dtype] = field(default_factory=dict)  # the type of the planes, before they were added or widened
    lost: list[dict[str, Any]] = field(default_factory=list)
    shape: tuple[int, ...] = ()
    kind: np.dtype = np.dtype(np.uint8)


class OpenFiles:
    """The files of a set, opened when they are needed: a film of a stack may have thousands."""

    def __init__(self, reading: Reading):
        self._reading = reading
        self._held: dict[Path, Held] = {}
        self.places = reading._places
        self.sources: dict[str, Source] = {}  # of the pictures that were seen, by their keys

    def __enter__(self) -> OpenFiles:
        return self

    def open(self, file: File, within: Path | None = None) -> ImageFile:
        if file.place not in self._held:
            while len(self._held) >= OPEN_AT_ONCE:
                self._close(next(iter(self._held)))
            ready = self._reading.ready.pop(file.place, None)
            if ready is None:
                manager = self._reading.open(file, within)
                ready = manager, manager.__enter__()
            self._held[file.place] = ready
        return self._held[file.place][1]

    def leave(self) -> None:
        """Leave the files open for the sets that they come to next, as far as there is room: each keeps the plane that it read last."""
        ready = self._reading.ready
        for place in list(self._held):
            if len(ready) < WAITING_FILES and sum(largest_plane(opened) for _, opened in (*ready.values(), self._held[place])) <= WAITING_BYTES:
                ready[place] = self._held.pop(place)

    def only_picture(self, file: File) -> tuple[ImageFile, Picture] | None:
        """The one picture of a file, or None when it holds several places."""
        opened = self.open(file)
        found, _ = positions(opened.pictures)
        return (opened, found[0].pictures[0]) if len(found) == len(found[0].pictures) == 1 else None

    def named_by(self, first: File, opened: ImageFile) -> list[File]:
        """A file, and the others of the import that it was read with."""
        return [first, *(file for name in opened.files if (file := self.places.get(Path(name).resolve())) is not None and file.id != first.id)]

    def gathered(self, first: File, beside: Iterable[str | Path], found: Mapping[str, File], kind: str = "set") -> ImageFile:
        """A file with some of those that it names, side by side in one folder: some were chosen without the folder that they lie in
        ("set"), or it is not to have the others ("own")."""
        home, folder = first.place.parent, self._reading.scratch / f"{kind}-{digest_of(first.id)}"
        near = {Path(name).relative_to(home).as_posix(): file for name in beside if Path(name).is_relative_to(home) and (file := self.places.get(Path(name).resolve()))}
        for name, file in {first.place.name: first, **near, **found}.items():
            target = folder.joinpath(*name.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                try:
                    os.link(file.place, target)
                except OSError:  # a disk that knows no second name for a file
                    shutil.copyfile(file.place, target)
            self.places = {**self.places, target.resolve(): file}
        return self.open(replace(first, place=folder / first.place.name), folder)

    def _close(self, place: Path) -> None:
        self._held.pop(place)[0].__exit__(None, None, None)

    def __exit__(self, *_: object) -> None:
        for place in list(self._held):
            self._close(place)


# --- pictures, and what is said of them ---------------------------------------------------------------------------------

def first_of(pair: tuple[tuple[int, ...], Together]) -> tuple[int, ...]:
    return pair[0]


def round_of(one: Together) -> int:
    """Of several files the one that was there first counts: what it lacked has come."""
    return min(file.round for file in one.files)


def alone(one: Together, index: int, apart: bool = False) -> Together:
    """One file of a set, read for itself. What the plan says of it still holds."""
    said = one.plan.files[index] if one.plan is not None else one.said
    return Together([one.files[index]], said=said, apart=[file.name for file in one.files if file is not one.files[index]] if apart else [])


def marks_of(plan: PlannedField) -> tuple[str, ...]:
    """The words by which the names of its files differ, as far as they may be colours."""
    return tuple(sorted({(said.colour or "").casefold() for said in plan.files}))


def taken_apart(one: Together, why: str) -> list[Together]:
    """The files of a set that are no field together: each for itself ("each", or "apart" when they do not fit), or, when they show
    several places ("places"), those of one word together with all their heights and times. The word that was taken for a colour
    stays when it names a stain. One that only counts ("c1") has counted the places. ``own``: the file without those it names."""
    if why == "own":
        return [replace(one, own=True)]
    if why != "places" or one.plan is None:
        return [alone(one, index, why == "apart") for index in range(len(one.files))]
    words = dict[str | None, list[int]]()
    for index, said in enumerate(one.plan.files):
        words.setdefault(said.colour, []).append(index)
    found = list[Together]()
    colours = together([Colour(word, one.plan.files[members[0]].stain) for word, members in words.items()])
    for colour, members in zip(colours, words.values(), strict=True):
        plans = [one.plan.files[index].model_copy(update={} if colour.stain else {"colour": None, "stain": None}) for index in members]
        files = [one.files[index] for index in members]
        found.append(Together(files, plan=PlannedField(files=plans), how="several_places") if len(files) > 1 else
                     Together(files, said=plans[0] if colour.stain else None, how="several_places"))
    return found


def key_of(file: File, number: int) -> str:
    """Names a picture by the first file that holds it, and its number there."""
    return f"{digest_of(file.id)}-{number}"


def as_parts(saved_: Iterable[Sequence[Any]]) -> list[tuple[str, int]]:
    return [(mark, number) for mark, number in saved_]


def facts_of(seen: Seen, lacks: bool) -> dict[str, Any]:
    """What the record of a field says of the files around its picture. That may change when others are added, and its pixels stay.
    ``lacks``: whether it misses planes. Then every file that is not there may be the one that holds them; else, of a set whose
    files hold other places, only the record of all of them is missed."""
    lists = {"same_place": seen.same_place, "other_size": seen.other_size, "absent": seen.absent if lacks else seen.told}
    return {"position": seen.picture, "number": seen.number, "of": seen.of, **{name: [one[-300:] for one in found] for name, found in lists.items() if found},
            **({"how": seen.how} if seen.how else {})}


def aside_of(pictures: Sequence[Seen], why: str, of: str | None, instead: Sequence[str], count: int) -> dict[str, Any]:
    """Pictures that are set aside. ``instead``: the keys of the fields that are used for them."""
    first = pictures[0]
    return {"id": first.key, "path": first.path, "picture": first.picture, "why": why, "count": count, "of": of, "instead": [*instead],
            "parts": [part for one in pictures for part in one.parts]}


def views_of(opened: ImageFile, pictures: Sequence[Picture], settings: ReadingChoice) -> list[View]:
    return [viewed(partial(plane_of, opened, picture), picture, settings) for picture in pictures]


def last_of(name: str) -> str:
    """The name of a file or a folder without those above it: a file may name others by where they lay on another computer."""
    return re.split(r"[/\\]", name.rstrip("/\\"))[-1]


def beside_of(name: str) -> str:
    """Where a file looks for another one, from its own folder on."""
    return last_of(name) if re.match(r"(?:[a-z]:)?[/\\]", name, re.I) or ".." in name else name.replace("\\", "/").removeprefix("./").rstrip("/")


# --- names and words ------------------------------------------------------------------------------------------------------

def way_of(choice: Mapping[str, Any], words: str = "") -> str:
    """Names a way to read, so that a field tells whether it was read as it is wanted now, and by the names that its files have
    now."""
    return hashlib.sha256(json.dumps([choice, words] if words else choice, sort_keys=True).encode()).hexdigest()[:8] if choice or words else "usual"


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
    called = plain_text(picture.name)
    own = next((called.removeprefix(name) for name in (file.name, stem(file.name)) if called.startswith(name)), None)
    if own is None:  # ZEN counts its scenes from 1
        return re.sub(r"^Scene (\d+)", lambda found: f"Scene {int(found[1]) + 1}", called)[:300] or None
    return re.sub(r"^\(?(?:series |#)?0*(\w.*?)\)?$", r"\1", own.strip(" :-_"))[:300] or None


def field_name(one: Together, picture: str | None) -> str:
    """What the researcher calls the field: the name of the file, and of the picture when there are several."""
    file = one.files[0]
    own = (one.plan.name if one.plan is not None else None) or stem(file.name)
    if one.index and re.fullmatch(r"(?:index(?:\.idx|\.ref)?|measurementindex\.columbusidx|.*metadata|measurementresult)(?:\.\w+)?", own, re.I):
        own = next((part for part in reversed(file.folder.split("/")) if part and part.lower() != "images"), own)
    return named(own, picture)


def plain_text(text: str | None) -> str:
    """A text that a file holds, without what no database and no screen takes."""
    return " ".join("".join(letter if letter.isprintable() else " " for letter in text or "").split())


def named(own: str, position: str | None = None) -> str:
    """At most 120 letters. What tells the pictures of a long name apart stands at its end."""
    own, position = plain_text(own), plain_text(position)
    position = position[-60:]
    room = 119 - len(position) if position else 120
    return " ".join(filter(None, (own if len(own) <= room else f"{own[:room - 31]}…{own[-30:]}", position))) or "image"


def evidence_of(colour: Taken) -> tuple[Colour, str]:
    """What is known of a colour, and from where: from its file, or from the name of its file when that says more."""
    own = said_of(replace(colour.said, name=plain_text(colour.said.name) or None, dye=plain_text(colour.said.dye) or None))
    if own.stain or own.transmitted or not (colour.written or colour.stain):
        return own, "ome_metadata" if own.name or own.dye else "unresolved"
    named_ = said_of(Channel(name=colour.written, dye=colour.stain))
    return replace(named_, excitation_nm=own.excitation_nm, emission_nm=own.emission_nm), "filename"


def specification(name: str, said: Colour, source: str, number: int) -> dict[str, Any]:
    """The colour as the rest of the product knows it. It is called only what is recorded for it: one without a name has its number
    in the field, whatever its id is. And only what names a stain is one: not "CH1", and not "Green"."""
    text = said.dye or said.name
    stain = None if said.transmitted or said.stain is None or source == "filename" and not said.dye else text
    word = NUCLEAR.get(stain_of(stain) or "")
    if stain and word and not re.fullmatch(r"(?:dapi|hoechst|draq)\W*\d*", stain, re.I):
        stain = word  # "SD DAPI", "DAPI (dsDNA bound)": the label keeps the whole of it
    label = text if text and not (said.transmitted and said.shade) else "透過光" if said.transmitted else f"c{number + 1}"
    return {"channel_id": name, "label": label[:120], "stain": stain and stain[:120], "identity_source": source if text else "unresolved"}


def none_of(file: File, problem: NoPicture, index: bool = False) -> dict[str, Any]:
    """Why a file gave no picture. ``index``: it is called like one that names others."""
    ending = file.place.suffix.lower()
    entry: dict[str, Any] = {"why": problem.why, "path": file.path}
    if (owners := owners_of(file)) is not None:
        entry |= {"why": "part_of_another", "needs": owners}
    elif problem.why == "companions_missing":
        entry["needs"] = [last_of(name) for name in problem.absent]
    elif problem.why in ("unknown", "damaged") and index and ending in (".txt", ".xml", ".nd", ".htd", ".ome"):
        entry["why"] = "not_an_image"  # a text that is only called like one of these
    elif problem.why == "unknown":
        entry |= {"why": "format_not_read_yet", "form": ending or "拡張子なし"}
    elif problem.why == "damaged" and file.bytes < 1000:
        entry["why"] = "cut_off"
    if entry["why"] in ("cut_off", "damaged"):
        entry["bytes"] = file.bytes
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


def largest_plane(opened: ImageFile) -> int:
    """Its bytes."""
    return max((one.sizes["Y"] * one.sizes["X"] * one.samples * one.dtype.itemsize for one in opened.pictures), default=0)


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
    requests, answers = source or sys.stdin, target or _own_way()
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
    files = [File(one["path"], Path(one["place"]), one["bytes"], one["mark"], round=one["round"]) for one in job["files"]]
    try:
        Reading(job["import_id"], files, Path(job["out"]), Path(job["scratch"]), say, ImportPlan.model_validate(job["plan"] or {}), frozenset(job["use"]), job["forms"],
                job["single"], known, job["rows"], job["others"], job["seen"], job["again"], job["coming"], frozenset(job["later"]), job["lost"], Path(job["within"]),
                job["keep_free"]).run()
    except OSError as problem:
        if problem.errno not in (errno.ENOSPC, errno.EDQUOT):
            raise
        say({"disk_full": True})
    finally:
        readers.close_general_reader()


def _own_way() -> TextIO:
    """The output for the lines alone: what a library writes there by itself goes to the errors."""
    lines = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    sys.stdout = sys.stderr
    return lines


if __name__ == "__main__":
    main()
