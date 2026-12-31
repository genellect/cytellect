"""The import: the files that a researcher chose become fields (docs/generic-regions.md, "Imports").

``Reading`` goes through the files set by set (import_sets.py). It looks at the pictures of a set, decides which of them are images
(import_planes.py, import_seen.py, import_images.py), takes the planes that are used without asking, and writes each image as our own
OME-TIFF and an array for each colour, with what was read and how (reading_contracts.py). Nothing after this knows the format of a
file. What is not used is listed with its reason.

What an earlier reading saw in the files is kept with the import, and an image that is there stays as it is until the researcher asks
for it: so reading again costs little, and what is said of all files follows from the images that there are at the end.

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
import threading
import time
from collections import Counter
from collections.abc import (
    Callable,
    Collection,
    Iterable,
    Iterator,
    Mapping,
    Sequence,
)
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field, replace
from functools import cached_property, partial
from heapq import heapify, heappop, heappush
from itertools import count, pairwise
from pathlib import Path
from typing import Any, Literal, TextIO

import numpy as np

from . import open_images as readers
from .colour_identity import DNA, Colour, KnownColours, stain_of, together
from .import_files import digest_of
from .import_images import Image, Images, Part, Shown
from .import_planes import (
    Planes,
    Position,
    Taken,
    View,
    colours_in,
    colours_of,
    form_of,
    heights_of,
    holds_regions,
    mask_of,
    positions,
    said_of,
    shown_in,
    type_of_sum,
    viewed,
)
from .import_seen import Seen, may_lie_over
from .import_sets import (
    STITCHED,
    File,
    Patience,
    Together,
    arranged,
    look,
    of_the_moment,
    owners_of,
    said_of_file,
    stem,
)
from .import_words import MAY_HAVE_GONE
from .nuclear_colour import that_shows_nuclei
from .open_images import (
    Channel,
    ImageFile,
    MissingPlane,
    NoPicture,
    Picture,
    open_images,
    plausible_size,
)
from .pixel_values import value_range
from .reading_contracts import (
    FieldReading,
    PlannedField,
    PlannedFile,
    ReadingChoice,
    plain,
)
from .same_place import one_place, reduced

NUCLEAR = {"dapi": "DAPI", "hoechst": "Hoechst", "draq5": "DRAQ5", "draq7": "DRAQ7"}
# What the plan had to say in an image when it was made.
MADE_BY = ("form", "colours", "heights", "times", "without", "how", "words", "together")
RECORD = re.compile(r"\.(?:ome|xml)$|metadata\.txt$", re.I)  # files that hold no planes, but what the others show
AMONG_PLACES = frozenset({"TIFF", "OME-TIFF", "Tagged Image File Format"})  # in whose sets a file may hold another place
LOSSY = frozenset({"JPEG", "WEBP"})
NAMES = 12  # of the files of a picture, that are kept to tell which others belong to it
OPEN_AT_ONCE = 16  # files
PACKED_ABOVE = 32 * 1024**2  # bytes of pixels
MOST_COMPARED = 8  # colours, to see which one shows the nuclei: more of them are a spectrum
COMPARED = 12  # fields, where the names can be read in two ways
WAITING_FILES, WAITING_BYTES = 48, 256 * 1024**2  # that stay open until it is their turn, and what these hold in memory
FULL = frozenset({errno.ENOSPC, errno.EDQUOT})
VERSION = 2  # of what is kept of a look at a set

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
class Group:
    """Pictures of a file that are set aside together: for another one of it, or because they show no place."""
    why: str
    of: str | None
    by: str | None  # the key of the picture that is used for them. Without an image of it, each of them is decided by itself
    members: list[Seen]


@dataclass
class Report:
    """What becomes of the pictures of a set."""
    one: Together
    record: dict[str, Any]
    pictures: list[tuple[Seen, Group | None]] = field(default_factory=list)
    failed: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # by the keys of pictures: ways to read them that gave nothing
    made: dict[str, Together] = field(default_factory=dict)  # images that are there, for which the plan says something else now: as they were made


@dataclass
class Reading:
    """One pass over the files of an import."""
    import_id: str
    files: list[File]
    out: Path  # each image gets a folder here
    scratch: Path
    say: Callable[[dict[str, Any]], None]
    plan: Mapping[str, Any] = field(default_factory=lambda: {"fields": []})  # by the numbers of the files (import_sets.settled)
    images: Images = field(default_factory=Images)
    former: Sequence[Mapping[str, Any]] = ()  # images that others took the place of. Wanted again, they come back
    forms: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # another way to read a form
    single: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # or one picture, by its key
    known: KnownColours = field(default_factory=KnownColours)
    seen: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # what earlier readings saw in each set of files
    coming: Mapping[int, str] = field(default_factory=dict)  # files that have not arrived whole, by their numbers
    again: Literal["", "moment", "ended"] = ""  # what is tried once more: nothing, what may have failed for a moment, or what ended the process
    later: Mapping[str, str] = field(default_factory=dict)  # files, sets and pictures that are read another time, with more memory, and why
    lost: Mapping[str, str] = field(default_factory=dict)  # those that took too much then, too, and why
    within: Path | None = None
    keep_free: int = 0  # bytes on the disk
    strict: bool = False  # for the tests: a fault of this code ends the reading
    hashes: dict[Path, str] = field(default_factory=dict)
    _blank: dict[str, bool] = field(default_factory=dict)  # by the first letters of their hashes: files that hold one value
    owner: dict[str, str] = field(default_factory=dict)  # the set that each file went into
    _files_of: dict[str, set[str]] = field(default_factory=dict)  # and the files of each set
    reports: dict[str, Report] = field(default_factory=dict)  # of each set
    _of_part: dict[Part, tuple[Report, Seen, Group | None]] = field(default_factory=dict)  # the picture that each part belongs to
    _waiting: set[str] = field(default_factory=set)  # sets that are read another time
    _late: dict[str, list[str]] = field(default_factory=dict)  # and the files of those that were not opened
    _decided: dict[tuple[str, ...], str] = field(default_factory=dict)  # by the words of names that can be read in two ways: how they are meant (FieldReading.how)
    _named: dict[str, str] = field(default_factory=dict)  # all that lies in a folder, in one word (_around)
    ready: dict[Path, Held] = field(default_factory=dict)  # files that were opened before their turn
    patience: Patience = field(default_factory=Patience)
    _said: float = field(default_factory=time.monotonic)
    _busy: tuple[str, str | None] = ("", None)
    _ended: bool = False  # it stopped before all was read

    # --- all files ---

    def _is_blank(self, seen: Seen, digest: str) -> bool:
        """Whether the one picture of a file holds a single value."""
        if digest not in self._blank:
            file = next((file for mark in sorted(seen.marks) if (file := self.all.get(mark)) and self._hash(file)[:16] == digest), None)
            self._blank[digest] = False
            if file is not None:
                try:
                    with OpenFiles(self) as files:
                        if (part := files.only_picture(file)) is not None and part[1].sizes["Z"] * part[1].sizes["T"] == 1:
                            planes = (part[0].plane(part[1], c=c) for c in range(part[1].sizes["C"]))
                            self._blank[digest] = all(bool(plane.min() == plane.max()) for plane in planes)
                except MemoryError:
                    raise
                except Exception:  # damaged: that is said when it is read
                    pass
        return self._blank[digest]

    def run(self) -> None:
        self.images.blank = self._is_blank
        try:
            looked = look(self.files, self.scratch, self.room, self._alive, self._skipped, self.patience)
        except MemoryError:
            self.say({"stopped": "memory"})
            return
        self.all = {file.id: file for file in looked.all}
        self._ahead = {file.id for file in self.files} & {file.id for file in looked.files}  # of the chosen files; a ZIP is one
        self.say({"read": len(self.files) - len(self._ahead), "without": [self._without(one, one["path"]) for one in looked.without]})
        sets = arranged(looked.files, self.plan, {**self.coming, **{one["number"]: one["path"] for one in looked.without}}, [
            {"marks": {*image.seen.marks, *(image.seen.together or {}).get("files", ())}, "by": image.seen.by, "together": image.seen.together}
            for image in self.images.all if image.seen and image.asked != "change" and not image.gone])
        order, joined = count(), {one.files[0].home for one in sets if STITCHED.search(name_of(one))}
        queue = [(self._turn(one, joined), number, next(order), one) for number, one in enumerate(sets)]
        heapify(queue)
        first = True
        while queue:
            if first and queue[0][0] >= (1, 0):  # what cannot be arranged anew stays, and all others are compared with it
                first = False
                self.images.settle(self._is_aside, self._is_covered, only="change")
            turn, number, _, one = heappop(queue)
            for part in self._read_set(one):
                heappush(queue, ((1, 6) if part.own else turn, number, next(order), part))
            if self._ended:
                return
        # What was set aside for a picture that is no image in the end is one itself.
        while left := [report for report in self.reports.values() if self._lacking(report)]:
            for report in left:
                self._in_turn(report)
                if self._ended:
                    return
        for manager, _held in self.ready.values():
            manager.__exit__(None, None, None)
        self._tell_all()

    def _turn(self, one: Together, joined: Collection[str]) -> tuple[int, int]:
        """When a set has its turn. A file that names others comes first, because what it uses is not opened again, and with it what the
        researcher wants to be arranged anew: others are compared with that. Then a picture that was joined from tiles, but after those
        copies of images that it may show, and before the other files of its folder (``joined``: the folders with such pictures). What may
        only show the same as another one comes after all these, and what is not to be used any more last."""
        there = [image for file in one.files for image in self.images.of_file(file.id)]
        asked, near = {image.asked for image in there}, one.files[0].home in joined
        kind = (0 if one.index else 7 if "back" in asked else 5 if one.late else 2 if STITCHED.search(name_of(one))
                else 4 if not near else 1 if there or self._is_copy(one) else 3)
        return 0 if one.index or "change" in asked else 1, kind

    def _is_copy(self, one: Together) -> bool:
        try:
            return self.images.is_copy((file.bytes for file in one.files), lambda: (self._hash(file)[:16] for file in one.files))
        except OSError:  # that is said when it has its turn
            return False

    def _read_set(self, one: Together) -> list[Together]:
        """Look at a set and read what is to be read of it. The sets that it falls into, when it is none."""
        free = {file.id for file in one.files if self.owner.get(file.id, one.key) == one.key}
        if len(free) < len(one.files):  # a file of the microscope has named them
            return split(one, "each", free)
        if one.key in self.later or any(file.id in self.later for file in one.files):
            self._waiting.add(one.key)
            self._late[one.key] = [file.id for file in one.files]
            return []
        try:
            with OpenFiles(self) as files:
                record = self._still(one) or self._look(one, files)
                self._take(one, record)
                one.how = one.how or record.get("how")
                if record.get("alone"):
                    files.leave()
                    self.say({"set": one.key, "record": record, "aside": [], "without": [], "waits": False, "read": 0})
                    return split(one, record["alone"], free, record.get("how"))
                report = self.reports[one.key] = Report(one, record)
                self._hear(report)
                self._make(report, files)
        except MemoryError as problem:
            self._stop(problem)
            return []
        except Exception as problem:  # a fault of this code: it costs this set, and what was read of it before stays
            report = self.reports[one.key] = Report(one, {**self._nothing(one), "none": self._failed(problem, one)})
        self.say({"set": one.key, "record": report.record, **self._told(report),
                  "read": self._count([*(self.all[mark] for mark in report.record["files"]), *one.files])})
        return []

    def _in_turn(self, report: Report) -> None:
        try:
            with OpenFiles(self) as files:
                self._make(report, files)
        except MemoryError as problem:
            self._stop(problem)
        else:
            self.say({"set": report.one.key, "record": report.record, **self._told(report), "read": 0})

    def _stop(self, problem: MemoryError) -> None:
        self._ended = True
        self.say({"stopped": getattr(problem, "why", "memory")})

    def _count(self, files: Sequence[File]) -> int:
        """How many of the chosen files are done with now."""
        new = {file.id for file in files} & self._ahead
        self._ahead -= new
        return len(new)

    def _of_others(self, one: Together, marks: Iterable[str]) -> set[str]:
        """Which of these files belong to another set and stay there. A set takes over another one only when it holds all of it:
        so its files never go to and fro between two that name them."""
        found, wanted, own = set[str](), {*marks}, self.owner.get(one.files[0].id, one.key)
        for key in {self.owner[mark] for mark in wanted if self.owner.get(mark, own) != own}:
            found |= set() if self._files_of[key] <= wanted else self._files_of[key] & wanted
        return found

    def _take(self, one: Together, record: Mapping[str, Any]) -> None:
        """The files of a set belong to it now. Sets that it holds as a whole are no more: only a file that names others holds more
        than itself."""
        for key in {self.owner[mark] for mark in record["files"] if self.owner.get(mark, one.key) != one.key}:
            del self._files_of[key]
            self.reports.pop(key, None)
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
        folder = within or (self.scratch if file.place.is_relative_to(self.scratch) else self.within)
        manager, opened = self.patience(partial(opened_now, file.place, folder))
        try:
            if not opened.library or opened.format == "OME-TIFF":
                # Bio-Formats says 1 µm of an image without a size: when it reads one, and in the record that it writes, as the exporter
                # of Fiji does. A step of 1 in Z or time beside it was not set either.
                opened.pictures = [replace(one, pixel_size_um=None, z_step_um=one.z_step_um if one.z_step_um != 1 else None,
                                           time_step_s=one.time_step_s if one.time_step_s != 1 else None) if one.pixel_size_um == (1, 1) else one for one in opened.pictures]
            yield opened
        finally:
            manager.__exit__(None, None, None)

    def _now(self, path: str, at: str, of: str | None = None, file: str | None = None) -> None:
        """Says what is opened or read now, ``of`` which picture: when the process ends here, that is what took too much."""
        if self._busy != (at, of):
            self._busy = at, of
            self.say({"now": path, "at": at, "of": of, "file": file or at})

    def _now_together(self, one: Together) -> None:
        """The same of files that the plan puts together, while none of them is read: what ends the process then costs this set alone."""
        self._now((one.plan.name if one.plan else None) or name_of(one), one.key, file=one.files[0].id)

    def _skipped(self, file: File) -> str | None:
        """Says that a ZIP, or an entry of one, is unpacked now. The answer is why it is not, "" when that comes another time."""
        if file.id in self.lost or file.id in self.later:
            return self.lost.get(file.id, "")
        self._now(file.path, file.id)
        return None

    def free(self) -> int:
        """Bytes that may still be written."""
        return max(0, shutil.disk_usage(self.scratch).free - self.keep_free)

    def room(self, needed: int) -> bool:
        return self.free() > needed

    def _alive(self) -> None:
        """Said while much is read, so that a long stack or a large file is not taken for one that hangs."""
        if time.monotonic() - self._said > 1:
            self._said = time.monotonic()
            self.say({"alive": True})

    # --- what is in a set ---

    def _tried_again(self, entry: Mapping[str, Any]) -> bool:
        """Whether something that gave nothing is tried once more in this reading. What took all time or memory, or the whole process
        (``ended``), is tried after all others, and with more."""
        return self.again == "ended" if entry.get("ended") else self.again == "moment" and entry["why"] in MAY_HAVE_GONE

    def _still(self, one: Together) -> dict[str, Any] | None:
        """What an earlier reading saw in a set, when it would see the same now."""
        record = self.seen.get(one.key)
        if record is None or (record["version"], record["words"]) != (VERSION, one.words) or record["around"] not in ("", self._around(one)):
            return None
        if any(mark not in self.all or self.owner.get(mark, one.key) != one.key or mark in self.lost for mark in record["files"]):
            return None
        if self._copies(record["files"]) != record["copies"] or any(self._there(one, name) for name in record["absent"]) or any(map(self._tried_again, record["none"])):
            return None
        if one.plan is not None:
            if one.plan.name not in (None, record["name"]):
                return None
            if one.plan.sure and not one.how and "how" in record:  # somebody has said since what the names left open
                if record["how"] != "one_place":
                    return None
                record = {name: value for name, value in record.items() if name != "how"}
        elif self._overlays.get(one.files[0].id) and any(saved_["samples"] == 3 and not saved_.get("carries") for saved_ in record.get("pictures", ())):
            return None  # it is called an overlay now: how many colours it shows was not asked before
        tried = {key: {way: entry for way, entry in ways.items() if not self._tried_again(entry)} for key, ways in record["tried"].items()}
        return {**record, "tried": tried, "regions": [*record["regions"]]}

    def _copies(self, marks: Iterable[str]) -> dict[str, int]:
        """Files that were chosen again since they were chosen first, and how often."""
        return {mark: file.copy for mark in marks if (file := self.all[mark]).copy}

    def _look(self, one: Together, files: OpenFiles) -> dict[str, Any]:
        """Open a set and say what is in it. ``files``: all that belong to it; ``none``: those that gave nothing, and why; ``tried``:
        ways to read a picture that failed; ``regions``: pictures that hold the numbers of regions."""
        record = self._nothing(one)
        if why := self.lost.get(one.key):
            record["none"] = [{"path": file.path, "mark": file.id, "why": why, "ended": True} for file in one.files]
            return record
        try:
            if one.plan is not None:
                self._now_together(one)
                self._look_at_plan(one, one.plan.files, files, record)
            else:
                self._look_at_file(one, files, record)
        except Exception as problem:
            record["none"] = self._failed(problem, one)
            record["absent"] = [beside_of(name) for name in getattr(problem, "absent", ())]
        if record["none"] and not any(entry.get("ended") for entry in record["none"]):  # beside others that name it, the same file may be read
            record["around"] = self._around(one)
        record["copies"] = self._copies(record["files"])
        return record

    @staticmethod
    def _nothing(one: Together) -> dict[str, Any]:
        return {"version": VERSION, "words": one.words, "name": one.plan.name if one.plan else None, "home": one.files[0].home,
                "files": [file.id for file in one.files], "copies": {}, "around": "", "absent": [], "none": [], "tried": {}, "regions": []}

    def _failure(self, problem: Exception, file: File, index: bool = False) -> dict[str, Any]:
        """Why a file, or a picture of it, gave nothing. Only what its bytes say is a fault of the file. What the computer lacks for
        all of them is none of one."""
        entry = {"path": file.path, "mark": file.id}
        if isinstance(problem, MemoryError):
            raise problem
        if isinstance(problem, OSError) and problem.errno in FULL:
            if not self.room(0):
                raise problem
            return {**entry, "why": "disk_full", "bytes_free": self.free()}
        if file.id in self.lost:
            return {**entry, "why": self.lost[file.id], "ended": True}
        if of_the_moment(problem):
            return {**entry, "why": "held"}
        if isinstance(problem, NoPicture):
            return {**none_of(file, problem, index), "mark": file.id}
        if self.strict and not isinstance(problem, OSError):
            raise problem
        return {**entry, "why": "damaged" if isinstance(problem, OSError) else "failed"}

    def _failed(self, problem: Exception, one: Together) -> list[dict[str, Any]]:
        """The same for a whole set: of files that the plan puts together each is named, else the one that names the others."""
        return [self._failure(problem, file, one.index) for file in (one.files if one.plan is not None else one.files[:1])]

    def _around(self, one: Together) -> str:
        """Names all that lies in the folder of a set, and below it: some readers look there for more than a file names."""
        home = one.files[0].home
        if home not in self._named:
            self._named[home] = digest_of("\n".join(self._below.get(home, ())))
        return self._named[home]

    @cached_property
    def _below(self) -> dict[str, list[str]]:
        found = dict[str, list[str]]()
        for mark in sorted(self.all):
            folder = mark
            while folder:
                folder = folder.rpartition("/")[0]
                found.setdefault(folder, []).append(mark)
        return found

    def _there(self, one: Together, name: str) -> bool:
        """Whether a file or a folder that a set lacked is there now."""
        beside = f"{one.files[0].home}/{name}".lstrip("/")
        return beside in self.all or beside in self._below

    @cached_property
    def _order(self) -> dict[str, int]:
        return {mark: number for number, mark in enumerate(self.all)}

    @cached_property
    def _places(self) -> dict[Path, File]:
        return {file.place.resolve(): file for file in self.all.values()}

    @cached_property
    def _overlays(self) -> dict[str, set[str]]:
        """Pictures that the plan calls overlays, and the files whose colours they show."""
        found, marks = dict[str, set[str]](), {file.number: file.id for file in self.files}
        for one in self.plan["fields"]:
            for number in one["overlays"]:
                if number in marks:
                    found.setdefault(marks[number], set()).update(marks[said["file"]] for said in one["files"] if said["file"] in marks)
        return found

    @cached_property
    def _undecided(self) -> dict[tuple[str, ...], list[Together]]:
        """The files of the plan whose names can be read in two ways, by the words in which these differ: also those of which there are
        images already. Whoever wrote the names meant the same everywhere."""
        found, files = dict[tuple[str, ...], list[Together]](), {file.number: file for file in self.files}
        for one in self.plan["fields"]:
            if not one["sure"] and (there := [said for said in one["files"] if said["file"] in files]):
                plan = PlannedField(files=[said_of_file(said, files[said["file"]].path) for said in there])
                found.setdefault(marks_of(plan), []).append(Together([files[said["file"]] for said in there], plan=plan))
        return found

    # --- one file, with the others that it names ---

    def _look_at_file(self, one: Together, files: OpenFiles, record: dict[str, Any]) -> None:
        first = one.files[0]
        opened = files.beside(first, ()) if one.own else files.open(first)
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
                opened = files.beside(first, [file for file in taken if file.id not in elsewhere])
            except NoPicture:
                raise NoPicture(why="not_an_image") from None
            taken = files.named_by(first, opened)
        record["files"] = list(dict.fromkeys([*record["files"], *(file.id for file in taken)]))
        # What lies there and belongs to another set is not missed.
        record["absent"] = [name for name in map(beside_of, opened.absent) if not (one.own or elsewhere) or f"{first.home}/{name}".lstrip("/") not in self.all]
        if one.own or elsewhere or one.index or len(taken) > 1 or opened.library == "oirfile" or re.search("_MMStack|NDTiff", first.name):
            record["around"] = self._around(one)
        # A picture is the files that hold it, with its number in each of them.
        own, turns = list[list[Part]](), Counter[str]()
        for picture in opened.pictures:
            hold = [file for name in picture.files if (file := files.places.get(Path(name).resolve()))] or (taken if len(opened.pictures) == 1 else [first])
            own.append([(file.id, turns[file.id]) for file in hold])
            turns.update(file.id for file in hold)
        own = self._numbered(one, opened.pictures, own)
        # Files that are read with this set, where nobody says for which picture.
        record["whole"] = sorted({file.id for file in taken} - turns.keys())
        found, left = positions(opened.pictures)
        of = sum(not other.beside for other in opened.pictures)
        absent = sorted(map(last_of, record["absent"]))
        told = absent if opened.format not in AMONG_PLACES else [name for name in absent if RECORD.search(name)]
        numbers = {id(picture): number for number, picture in enumerate(opened.pictures)}

        def parts_of(position: Position) -> list[Part]:
            return sorted((part for picture in position.pictures for part in own[numbers[id(picture)]]), key=lambda part: self._order[part[0]])

        def seen(position: Position, several: bool) -> dict[str, Any]:
            picture, parts = position.pictures[0], parts_of(position)
            hold = [self.all[mark] for mark in dict.fromkeys(mark for mark, _ in parts)]
            rest = [file for file in (hold if picture.files else taken) if file.id != first.id]
            called = (position_of(picture, first) or str(position.number + 1)) if of > 1 or several else None
            return self._seen(one, Seen(
                key_of(parts), parts, first.id, first.path, first.home, form_of(opened.format, position.pictures),
                field_name(one, called if several else None), position.number, (picture.sizes["Y"], picture.sizes["X"]),
                sum(member.sizes["C"] for member in position.pictures), picture.sizes["Z"], picture.sizes["T"], picture.samples, of=of, picture=called,
                called=plain_text(picture.name)[:300], size_um=picture.pixel_size_um, names=[stem(file.name) for file in hold[:NAMES]], other_size=[*one.apart],
                same_place=[name for other in position.same_place if (name := position_of(other, first))], absent=absent, told=told), hold, Source(
                    opened, position.pictures, partial(views_of, opened, position.pictures),
                    lambda _settings: [first, *sorted(rest, key=lambda file: file.path)], (one.said,)), files)

        record["pictures"] = [seen(position, len(found) > 1 or bool(elsewhere)) for position in found]
        # The picture that is used for others may be set aside for a third one.
        used = {numbers[id(picture)]: key_of(parts_of(position)) for position in found for picture in position.pictures}
        further = {numbers[id(picture)]: group.by for group in left for position in group.positions for picture in position.pictures}
        record["left"] = []
        for group in left:
            by = group.by
            while by is not None and by not in used:
                by = further.pop(by, None)
            record["left"].append({"why": group.why, "of": group.of, "by": None if by is None else used[by], "pictures": [seen(position, True) for position in group.positions]})

    def _numbered(self, one: Together, pictures: Sequence[Picture], own: list[list[Part]]) -> list[list[Part]]:
        """The parts of the pictures of a file, each with the number that it had when the file was looked at before. Another version of
        a reader may list them in another order: a picture is known again by its name and its size, when no other one has these."""
        known = [*map(Seen.of_kept, pictures_of(self.seen.get(one.key, {}))), *(image.seen for image in self.images.of_file(one.files[0].id) if image.seen)]
        before = {part: (seen.called, seen.shape, seen.colours, seen.heights, seen.times) for seen in known for part in seen.parts}
        faces = [(plain_text(picture.name)[:300], (picture.sizes["Y"], picture.sizes["X"]), *(picture.sizes[axis] for axis in "CZT")) for picture in pictures]
        now = {part: face for face, parts in zip(faces, own, strict=True) for part in parts}
        if all(now.get(part, face) == face for part, face in before.items()):
            return own
        found = dict[Part, Part]()
        for mark in {mark for mark, _ in now}:
            here, there = alone_with(now, mark), alone_with(before, mark)
            same = {here[face]: there[face] for face in here.keys() & there.keys()}
            rest = iter(sorted({part for part in now if part[0] == mark} - {*same.values()}))
            found |= {part: same[part] if part in same else next(rest) for part in sorted(now) if part[0] == mark}
        return [[found[part] for part in parts] for parts in own]

    def _seen(self, one: Together, seen: Seen, hold: Sequence[File], source: Source, files: OpenFiles) -> dict[str, Any]:
        """A picture as it is kept. ``hold``: its files that are read."""
        read = {file.id for file in hold}
        seen.words, seen.title = one.words, name_of(one if one.plan is None else replace(one, files=[*hold]))
        seen.shows = sorted(self._overlays.get(one.files[0].id, ())) if len(one.files) == 1 else []
        seen.content = [(self._hash(self.all[mark])[:16], number) for mark, number in seen.parts if mark in read]
        if seen.samples == seen.colours == 3 and seen.heights == seen.times == 1 and (seen.shows or may_lie_over(seen.names[0])):
            view, = source.views(ReadingChoice())
            try:
                seen.carries = colours_in(*(self._listened(view.plane)(part, 0, 0) for part in range(3)))
            except MemoryError:
                raise
            except Exception:  # damaged: that is said when it is read. Nobody can say of it that another picture has its colours
                seen.carries = 3
        files.sources[seen.key] = source
        return seen.kept()

    # --- files that are one field by their names ---

    def _look_at_plan(self, one: Together, plans: Sequence[PlannedFile], files: OpenFiles, record: dict[str, Any]) -> None:
        """A field whose colours, heights or times lie in files of their own. When a file holds more than one such part, each is read
        for itself. A file that is broken is named, and its plane is missing. One of another size in pixels is a field of its own: it
        would have to be stretched to fit."""
        words, times = in_turn(one.colours), sorted({plan.t or 0 for plan in plans})
        heights = with_gaps(sorted({plan.z or 0 for plan in plans} | {lost.z for lost in one.lost if lost.z is not None}))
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
                    record["how"] = self._how_names_are_meant(marks_of(one.plan))
                if record.get("how", "one_place") == "one_place":
                    self._now_together(one)
                    record["pictures"] = self._fields_of_plan(one, plans, files, parts, by_place, words, heights, times)
                else:
                    record["alone"] = "places"
                return
            record["alone"] = "apart" if len(inside) > 1 else "each"
            return
        record["alone"] = "each"

    def _how_names_are_meant(self, marks: tuple[str, ...]) -> str:
        """Whether files whose names can be read in two ways are colours of one place. It is decided once for all names that differ
        by the same words, by the pixels of some of them, spread over all: whoever wrote them meant the same everywhere."""
        if marks not in self._decided:
            there = [one for one in self._undecided.get(marks, ()) if not any(file.id in self.later or file.id in self.lost for file in one.files)]
            chosen = [there[number * len(there) // COMPARED] for number in range(COMPARED)] if len(there) > COMPARED else there
            told = one_place([pictures for one in chosen if len(pictures := self._to_compare(one)) > 1])
            self._decided[marks] = "undecided" if told is None else "one_place" if told else "several_places"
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

        there = {word for word, _ in parts}
        seen = Seen(
            key_of([(file.id, 0) for file in hold]), [(file.id, 0) for file in hold], first.id, first.path, first.home, form_of(opened.format, pictures, len(heights), len(times)),
            named((one.plan.name if one.plan else None) or common_name([file.name for file in one.files])) if main else named(stem(first.name)), 0,
            (some.sizes["Y"], some.sizes["X"]), sum(picture.sizes["C"] for picture in pictures), max(len(heights), some.sizes["Z"]), max(len(times), some.sizes["T"]),
            some.samples, without=sum(picture.sizes["C"] for word, picture in zip(words, pictures, strict=True) if word not in there), size_um=some.pixel_size_um,
            names=[stem(file.name) for file in hold[:NAMES]], other_size=[*dict.fromkeys([*other_size, *one.apart])])
        stands = {heights.index(z): picture.height_um for (_, z), (_, picture) in parts.items() if picture.height_um is not None and not whole}
        return self._seen(one, seen, sources(ReadingChoice()), Source(opened, pictures, views, sources, [plans[word] for word in words], stands), files)

    # --- which pictures are images ---

    def _hear(self, report: Report) -> None:
        """The pictures that a set holds."""
        there = [{mark for mark, _ in saved_["parts"]} for saved_ in report.record.get("pictures", ())]
        nobody = {file.id for file in report.one.files} - {mark for marks in there for mark in marks}

        def heard(saved_: Mapping[str, Any]) -> Seen:
            seen = Seen.of_kept(saved_)
            first = bool(there) and seen.marks == there[0]
            own = report.one.of(seen.marks | nobody if first else seen.marks, first, seen.other_size)
            seen.how, seen.words, seen.together = own.how, own.words, own.kept()
            if (image := self.images.of(seen)) is not None and image.seen is not None and image.asked != "change":
                seen.name = image.name  # what it is called does not change with what is chosen later
                seen.other_size = [*dict.fromkeys([*image.seen.other_size, *seen.other_size])]  # that was found out by a plan, and holds without it
                if image.seen.words != seen.words:  # and it stays what it was made of, whatever the plan says of its files by now
                    seen = replace(seen, **{name: getattr(image.seen, name) for name in MADE_BY})
                    report.made |= {seen.key: made} if (made := as_made(image.seen, self.all)) is not None else {}
            return seen

        report.pictures = [(heard(saved_), None) for saved_ in report.record.get("pictures", ())]
        for left in report.record.get("left", ()):
            group = Group(left["why"], left["of"], left["by"], [heard(saved_) for saved_ in left["pictures"]])
            report.pictures += [(seen, group) for seen in group.members]
        self._of_part |= {part: (report, seen, group) for seen, group in report.pictures for part in seen.parts}

    def _is_used(self, seen: Seen, group: Group | None) -> bool:
        """Whether the researcher uses a picture although it was set aside."""
        return seen.key in self.images.use or group is not None and group.members[0].key in self.images.use

    def _aside(self, report: Report, seen: Seen, group: Group | None) -> Shown | None:
        """Why a picture is set aside, whether the researcher uses it all the same or not."""
        if group is not None and (group.by is None or self.images.by_key(group.by)):
            return self._of_group(group)
        if seen.key in report.record["regions"]:
            return "regions", None, [], 1
        return self.images.why_not(seen, self.images.of(seen))

    def _of_group(self, group: Group) -> Shown:
        return group.why, group.of, [image for image in [group.by and self.images.by_key(group.by)] if image], len(group.members)

    def _lacking(self, report: Report) -> bool:
        """Whether a picture of a set is to be an image, and is none yet, and did not fail."""
        return any(self.images.of(seen) is None and not report.failed.get(seen.key) and seen.key not in self.later
                   and (self._is_used(seen, group) or self._aside(report, seen, group) is None) for seen, group in report.pictures)

    def _make(self, report: Report, files: OpenFiles) -> None:
        for seen, group in report.pictures:
            self._use(report, seen, group, files)

    def _chosen(self, seen: Seen) -> Mapping[str, Any] | None:
        """The way to read that was chosen for a picture alone. Where it takes the place of its parts, what was chosen for all of them
        counts; where it was a part of an image, and is one for the first time, what was chosen for that."""
        own, others = self.single.get(seen.key), [] if self.images.of(seen) else self.images.sharing(seen)
        said = [self.single.get(image.key or "") for image in others]
        if said and said[0] is not None and all(one == said[0] for one in said):
            whole = all(image.seen and {*image.seen.parts} <= {*seen.parts} for image in others)
            if whole or own is None and frozenset(seen.parts) not in self._were:
                return said[0]
        return own

    def _use(self, report: Report, seen: Seen, group: Group | None, files: OpenFiles) -> None:
        """Make an image of a picture, or leave the one that is there. When it cannot be read in the way that was chosen, it stays as
        it is, or is read in the usual one: a choice never costs an image."""
        image = self.images.of(seen)
        if image is None and not self._is_used(seen, group) and (shown := self._aside(report, seen, group)) is not None:
            self.images.laid(seen, shown[0], shown[2])
            return
        same = image is None or image.asked != "change" or image.seen is not None and image.seen.words == seen.words
        if image is not None and image.asked == "change":
            if not self._is_used(seen, group) and (left := self.images.leaves_for(image)) is not None:
                self.images.laid(seen, *left)
                return
            if same:  # arranged as it was: at most its name is another one
                image.name = seen.name
                self.images.stays_as_it_is(image)
        chosen = self._chosen(seen)
        wanted, tried, failed = dict(chosen if chosen is not None else self.forms.get(seen.form) or {}), report.record["tried"].setdefault(seen.key, {}), list[dict[str, Any]]()
        for choice in [wanted, {}] if wanted else [{}]:
            way = way_of(choice)
            if image is not None and same and (failed or image.way == way or image.asked == "back") and not (image.passing and self.again == "moment"):
                break
            if way not in tried:
                if seen.key in self.later:
                    self._waiting.add(report.one.key)
                    return
                found = self._former.get((True, frozenset(seen.parts), way)) or self._former.get((False, frozenset(seen.content), way))
                former = found if found and found["words"] == seen.words and {*map(tuple, found["content"])} == {*seen.content} else None
                made = {"back": former["id"], "lacks": former["lacks"]} if former and former["there"] else self._read(report, seen, choice, way, files, image, former)
                if made is None:
                    return
                if "why" not in made:
                    if image is None or not image.passing or image.way != way or not made.get("passing") or made["lacks"] < image.lacks:
                        self._comes(seen, way, {**made, "chosen": chosen}, self._is_used(seen, group))
                    break
                tried[way] = made
            failed.append(tried[way])
        else:
            report.failed[seen.key] = failed[-1:]
            return
        report.failed[seen.key] = [{**entry, "kept": True, "chosen": True} for entry in failed]

    def _comes(self, seen: Seen, way: str, made: Mapping[str, Any], used: bool) -> None:
        """There is a new image, or one that comes back."""
        image = self.images.add(seen, way, made["lacks"], bool(made.get("passing")), used)
        self.say({"field": {"key": seen.key, "way": way, "name": seen.name, "waits": image.takes, "form": seen.form, "path": seen.path,
                            "made_of": seen.kept(), "passing": image.passing,
                            **{name: made.get(name) for name in ("back", "folder", "image_info", "chosen")}}})

    @cached_property
    def _former(self) -> dict[tuple[bool, frozenset[Part], str], Mapping[str, Any]]:
        """By their files; those that were images of another import, which had the same files, by what is in them."""
        return {(one["own"], frozenset((name, number) for name, number in one["parts" if one["own"] else "content"]), one["way"]): one for one in self.former}

    @cached_property
    def _were(self) -> set[frozenset[Part]]:
        """What was an image of this import before."""
        return {parts for own, parts, _ in self._former if own}

    # --- what is said of them ---

    def _told(self, report: Report) -> dict[str, Any]:
        """What is said of a set: the pictures that are set aside, and what gave nothing. ``waits``: something of it takes the place of
        an image, or leaves for one, which is so only when the reading has ended."""
        aside, without = list[dict[str, Any]](), [self._without(entry, entry["path"]) for entry in report.record["none"]]
        waits, together_ = False, dict[int, Group]()
        for seen, group in report.pictures:
            image = self.images.of(seen)
            waits = waits or image is not None and (image.leaves or image.takes)
            without += [self._without(entry, entry["path"], seen) for entry in report.failed.get(seen.key, ())]
            if image is not None and image.passing:
                without.append(self._without({"why": "held", "mark": seen.by}, seen.path, seen))
            if image is None and seen.key in self.later:
                without.append(self._without({"why": self.later[seen.key], "mark": seen.by}, seen.path, seen))
                continue
            if image is None and report.failed.get(seen.key) or image is not None and image.is_in and not self._is_used(seen, group):
                continue
            if group is not None and (group.by is None or self.images.by_key(group.by)):
                together_[id(group)] = group
            elif shown := self._aside(report, seen, None):
                aside += [self._laid([seen], *shown)] if shown[0] else []
        aside += [self._laid(group.members, *self._of_group(group)) for group in together_.values()]
        return {"aside": aside, "without": without, "waits": waits}

    def _laid(self, pictures: Sequence[Seen], why: str, of: str | None, images: Sequence[Image], count_: int) -> dict[str, Any]:
        """Pictures that are set aside. ``images``: those that are used for them."""
        first, parts = pictures[0], [part for one in pictures for part in one.parts]
        return {"id": first.key, "path": first.path, "picture": first.picture, "why": why, "count": count_, "of": of, "instead": [image.key for image in images if image.key], "parts": parts,
                "content": [part for one in pictures for part in one.content], "others": [image.id for image in images if not image.key],
                "numbers": sorted({self.all[mark].number for mark, _ in parts})}

    def _without(self, entry: Mapping[str, Any], path: str, seen: Seen | None = None) -> dict[str, Any]:
        """What gave no picture, as it is told. ``kept``: an image of it is there all the same."""
        marks = [mark for mark, _ in seen.parts] if seen else [entry["mark"]]
        there = any(map(self.images.made_of, marks))
        numbers = sorted({file.number for mark in marks if (file := self.all.get(mark))} or {entry[name] for name in ("number",) if name in entry})
        return {**({"bytes_free": self.free()} if entry["why"] == "disk_full" else {}), **{name: value for name, value in entry.items() if name not in ("mark", "number")},
                "path": path, "marks": marks, "numbers": numbers, "kept": there}

    def _tell_all(self) -> None:
        """The end: which images leave and which come, in one step, and what is said of all files then."""
        self.images.settle(self._is_aside, self._is_covered)
        sets, shown = dict[str, dict[str, Any]](), dict[str, list[str]]()
        for key, report in self.reports.items():
            sets[key] = self._told(report)
            sets[key]["fields"] = [
                {"key": seen.key, "id": image.id, "name": image.name, "facts": facts_of(seen, image.lacks > 0)}
                for seen, _ in report.pictures if (image := self.images.of(seen)) is not None and image.is_in]
            for entry in sets[key]["aside"]:
                for by in entry["instead"]:
                    shown.setdefault(by, []).append(entry["picture"] or stem(entry["path"]))
        # A picture that is used instead of others is listed all the same: so it can be taken back.
        for key, report in self.reports.items():
            listed = {entry["id"] for entry in sets[key]["aside"]}
            sets[key]["aside"] += [self._laid([seen], "instead", shown[seen.key][0], [], len(shown[seen.key]))
                                   for seen, _ in report.pictures if seen.key in self.images.use and seen.key not in listed and seen.key in shown]
        for key in self._waiting - self.reports.keys():  # nothing is known of them but that they took too much
            sets[key] = {"aside": [], "fields": [], "waits": False, "without": [
                self._without({"why": why, "mark": mark}, self.all[mark].path) for mark in self._late[key] if (why := self.later.get(mark) or self.later.get(key))]}
        gone = [{"id": image.id, "key": image.key, "heirs": [new.key for new in image.heirs if new.is_in], "why": image.why, "instead": self._instead(image)}
                for image in self.images.all if image.leaves]
        self.say({"end": True, "sets": sets, "gone": gone, "came": [image.key for image in self.images.all if image.takes and image.is_in],
                  "open": [image.id for image in self.images.all if image.asked and image.stays and self._may_come(image)],
                  "missed": sorted({(report.record["home"], name) for report in self.reports.values() for name in report.record["absent"]}),
                  "waiting": sorted(self._waiting)})

    def _is_aside(self, image: Image) -> bool:
        """Whether there is a reason to set the picture of an image aside."""
        assert image.seen is not None
        found = self._of_part.get(image.seen.parts[0])
        return (self._aside(*found) if found else self.images.why_not(image.seen, image)) is not None

    def _is_covered(self, part: Part) -> bool:
        """Whether a part of an image was set aside, or was read with a set that gave images, and nobody says for which of them."""
        return part in self._of_part and self._aside(*self._of_part[part]) is not None or any(
            part[0] in report.record.get("whole", ()) and any(self.images.of(seen) for seen, _ in report.pictures) for report in self.reports.values())

    def _may_come(self, image: Image) -> bool:
        """Whether what was asked for an image, and could not be done, may be possible another time: something of it was not to be had at this
        moment, or is still to be read. Of a joined picture that is not to be used any more, any of the others may be its tile."""
        assert image.seen is not None
        marks = image.seen.marks | {*(image.seen.together or {}).get("files", ())}
        for report in self.reports.values():
            if image.asked == "back" or not marks.isdisjoint(report.record["files"]):
                entries = [*report.record["none"], *(entry for failed in report.failed.values() for entry in failed)]
                if any(entry["why"] in MAY_HAVE_GONE or entry.get("ended") for entry in entries):
                    return True
        return bool(self._waiting) and (image.asked == "back" or any(not marks.isdisjoint(self._late.get(key, ())) or key in self.reports for key in self._waiting))

    def _instead(self, image: Image) -> dict[str, str | None] | None:
        """The image that is shown for one that leaves and that no new one takes the place of."""
        found = self._of_part.get(image.seen.parts[0]) if image.seen else None
        shown = self._aside(*found) if found else image.seen and self.images.why_not(image.seen, image)
        return {"id": shown[2][0].id, "key": shown[2][0].key} if shown and shown[2] else None

    # --- how a picture is read ---

    def _read(self, report: Report, seen: Seen, choice: Mapping[str, Any], way: str, files: OpenFiles, image: Image | None,
              former: Mapping[str, Any] | None) -> dict[str, Any] | None:
        """Read a picture in one way and write its image. What became of it, or why there is none. None for a picture of numbered regions
        that nobody asked for."""
        entry = {"path": f"{seen.path} / {seen.picture}" if seen.picture else seen.path, "mark": seen.by}
        if why := self.lost.get(seen.key):
            return {**entry, "why": why, "ended": True}
        self._now(seen.path, seen.key, file=seen.by)
        folder, before, info = self.out / f"{seen.key}-{way}", self.known.copy(), None
        try:
            if seen.key not in files.sources or seen.key in report.made:
                fresh = self._look(report.made.get(seen.key, report.one), files)
                if seen.key not in files.sources:
                    return {"why": "failed", **next(iter(fresh["none"]), {}), **entry}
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
                shows = shown_in(colours) if words is not None and words.stain and kind == "three" and not light else None
                for place, colour in enumerate(colours):
                    if words is not None and shows is not None:
                        # The stain in the name of a picture is the one of red, green and blue that shows nearly all there is.
                        colour.written, colour.stain = (words.colour, words.stain) if place == shows else (None, None)
                    elif words is not None and len(colours) == 1:
                        colour.written, colour.stain = words.colour, words.stain
                    elif words is not None and len(views) > 1 and colour.said.name:
                        # A name says one thing, and nobody knows of which colour of its file: that one may be named after several stains, of
                        # which only one is known, and in another order. Among several files it still tells them apart: "DAPI Red".
                        colour.written = " ".join(filter(None, (words.colour, colour.said.name)))
                    elif words is not None and words.colour and ((said := Colour(words.colour)).stain or said.shade):  # and does not only count (ch00)
                        colour.called = " ".join(filter(None, (words.colour, colour.said.name)))  # Colour.called
                    taken.append(replace(colour, number=len(taken)) if len(views) > 1 else colour)
                exported, bright = kind or exported, bright or light
            if image is None and view.sizes["Z"] == view.sizes["T"] == 1 and seen.key not in report.record["regions"] and self._all_regions(seen, taken):
                report.record["regions"].append(seen.key)
                if seen.key not in self.images.use:
                    return None
            needed = bytes_of(view, source.pictures, len(taken), len(heights))
            if not self.room(needed):
                return {**entry, "why": "disk_full", "bytes_needed": needed, "bytes_free": self.free()}
            folder.mkdir(parents=True)
            like = image if image is not None and image.seen is not None and image.seen.words == seen.words else None
            written = self._colours(seen, taken, folder, mode == "projection", like.colours if like else former["colours"] if former else (), bright)
            if not written.colours:
                return {**entry, "why": "held" if written.passing else "cut_off" if source.opened.cut else "damaged"}
            info = self._image_info(seen, source, settings, written, folder, view, moment, mode, heights, exported, bright)
        except Exception as problem:
            return {**self._failure(problem, self.all[seen.by]), **entry}
        finally:
            if info is None:  # what is no image names no colours
                self.known.said, self.known.orders = before.said, before.orders
                shutil.rmtree(folder, ignore_errors=True)
        return {"back": former and former["id"], "folder": folder.name, "image_info": info, "lacks": sum(len(lost["planes"]) for lost in written.lost), "passing": written.passing}

    def _all_regions(self, seen: Seen, taken: Sequence[Taken]) -> bool:
        """Whether every colour of a picture holds regions: one mask, or the masks of several colours that their names put together."""
        called = all(self._is_mask_of_another(self.all[mark], seen.shape) for mark in seen.marks)
        for colour in taken:
            planes = colour.read()
            colour.read = partial(_once, [planes], colour.read)  # it is not read twice, and not held longer than until it is written
            if planes.values is None or not holds_regions(planes.values, called):
                return False
        return bool(taken)

    def _is_mask_of_another(self, file: File, shape: tuple[int, int]) -> bool:
        """Whether a file is named as the mask of an image of the same size that lies beside it."""
        if (own := mask_of(stem(file.name))) is None:
            return False
        for other in self._beside_it.get((file.folder, own), ()):
            try:
                with self.open(other) as opened:
                    if any((picture.sizes["Y"], picture.sizes["X"]) == tuple(shape) for picture in opened.pictures):
                        return True
            except MemoryError:
                raise
            except Exception:  # what cannot be opened is no image
                continue
        return False

    @cached_property
    def _beside_it(self) -> dict[tuple[str, str], list[File]]:
        found = dict[tuple[str, str], list[File]]()
        for file in self.all.values():
            found.setdefault((file.folder, stem(file.name)), []).append(file)
        return found

    def _listened(self, plane: Callable[[int, int, int], np.ndarray]) -> Callable[[int, int, int], np.ndarray]:
        def read(c: int, z: int, t: int) -> np.ndarray:
            self._alive()
            return self.patience(partial(plane, c, z, t))
        return read

    def _hash(self, file: File) -> str:
        def read() -> str:
            found = hashlib.sha256()
            with file.place.open("rb") as stream:
                while piece := stream.read(8 * 1024**2):
                    found.update(piece)
                    self._alive()
            return found.hexdigest()

        if file.place not in self.hashes:
            self.hashes[file.place] = self.patience(read)
        return self.hashes[file.place]

    # --- what is written ---

    def _colours(self, seen: Seen, taken: Sequence[Taken], folder: Path, projected: bool, before: Sequence[Sequence[Any]], bright: bool) -> Written:
        """Read the colours one by one and write their arrays: a large mosaic never lies in memory with all of them. ``before``: the
        colours that the image had when it was read in another way."""
        found = [evidence_of(colour) for colour in taken]
        written, evidence = Written(), together([replace(said, bright=bright) for said, _ in found])
        ids = self._ids(taken, evidence, before)
        for index, (colour, (name, matched), own, (_, source)) in enumerate(zip(taken, ids, evidence, found, strict=True)):
            planes = colour.read()
            self._now(seen.path, seen.key, file=seen.by)
            if planes.missing:
                written.passing = written.passing or planes.passing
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
                                    "emission_nm": own.emission_nm, "transmitted": own.transmitted, "matched": "new" if matched == "apart" else matched, "apart": matched == "apart",
                                    "of_file": own.called and own.called[:120]})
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

    def _nuclei(self, written: Written, folder: Path, bright: bool) -> str | None:
        """The colour that shows the nuclei by its pixels, where none is named after a stain of the nuclei."""
        light = [one["channel_id"] for one in written.colours if not one["transmitted"]]
        if bright or not 1 < len(light) <= MOST_COMPARED or any(stain_of(channel["stain"]) in DNA for channel in written.channels):
            return None
        return that_shows_nuclei({name: np.load(folder / f"{'outline' if name in written.outlines else 'channel'}-{name}.npy", mmap_mode="r") for name in light})

    def _ids(self, taken: Sequence[Taken], evidence: Sequence[Colour], before: Sequence[Sequence[Any]]) -> list[tuple[str, str]]:
        """The ids of the colours. An image that is only read in another way keeps those that it had."""
        old = {number: (name, matched) for number, name, matched in before}
        if old and set(old) == {colour.number for colour in taken}:
            ids = [old[colour.number] for colour in taken]
            self.known.add((name, said) for (name, _), said in zip(ids, evidence, strict=True))
            return ids
        return [*self.known.identify(evidence)]

    def _image_info(self, seen: Seen, source: Source, settings: ReadingChoice, written: Written, folder: Path, view: View, moment: int, mode: str,
                    heights: Sequence[int], exported: str | None, bright: bool) -> dict[str, Any]:
        from defusedxml import ElementTree

        from .acquisition_record import channel_record, record_from_ome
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
            "resolution": {"size": picture.resolution[0], "unit": picture.resolution[1]} if picture.resolution and not picture.pixel_size_um else None,
            "heights": {"count": count, "mode": mode, "first": heights[0], "last": heights[-1],
                        "step_um": picture.z_step_um or step_between(source.stands)} if count > 1 else None,
            "times": {"count": times, "used": moment, "step_s": picture.time_step_s, "used_s": when(picture, moment)} if times > 1 else None,
            "nuclei": self._nuclei(written, folder, bright), "axis": view.axis, "exported": exported, "bright_ground": bright, "inverted": picture.inverted, "lines_over_time": view.lines, "upright": picture.upright,
            "not_read": written.lost, "cut_off": opened.cut, **{name: value for name, value in facts_of(seen, bool(written.lost)).items() if value is not None}}
        pixel = {"pixel_size_x_um": size[0], "pixel_size_y_um": size[1]} if size else None
        acquisition = record_from_ome(ElementTree.fromstring(document), ids).model_dump()
        acquisition["channels"] = {name: channel_record(said).model_dump() for name, said in zip(ids, written.said, strict=True)}  # OME has no place for all of it
        return RegionImageInfo.model_validate({
            "shape": list(written.shape), "channels": written.channels, "inputs": {"ome": recorded(path)}, "channel_arrays": written.arrays,
            "outline_arrays": written.outlines, "labels_array": None, "calibration": pixel and {**pixel, "source": "file"},
            "recorded_bits": {name: bits for name, kind in written.own.items() if (bits := bits_of(kind, picture.bits)) and bits < (bits_of(written.kind) or 99)},
            "plane_types": {name: kind.name for name, kind in written.own.items()},
            "value_ranges": {name: found for name, kind in written.own.items() if kind.kind == "f"
                             and (found := value_range(np.load(folder / f"channel-{name}.npy", mmap_mode="r")))},
            "calibration_proposal": pixel and {**pixel, "source": "ome_metadata"},
            "acquisition": acquisition, "reading": FieldReading.model_validate(reading, extra="forbid").model_dump(),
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
    passing: bool = False  # something was lost for a reason of the moment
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

    def beside(self, first: File, others: Sequence[File]) -> ImageFile:
        """A file with only these others of its folder, in a folder of their own: so its reader finds no more of them."""
        home, folder = first.place.parent, self._reading.scratch / f"own-{digest_of(first.id)}"
        self.places = dict(self.places)
        for file in (first, *(file for file in others if file.place.is_relative_to(home))):
            target = folder / file.place.relative_to(home)
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                try:
                    os.link(file.place, target)
                except OSError:  # a disk that knows no second name for a file
                    if not self._reading.room(file.bytes):
                        raise OSError(errno.ENOSPC, "no_room") from None
                    shutil.copyfile(file.place, target)
            self.places[target.resolve()] = file
        return self.open(replace(first, place=folder / first.place.name), folder)

    def _close(self, place: Path) -> None:
        self._held.pop(place)[0].__exit__(None, None, None)

    def __exit__(self, *_: object) -> None:
        for place in list(self._held):
            self._close(place)


# --- pictures, and what is said of them ---------------------------------------------------------------------------------

def opened_now(place: Path, folder: Path | None) -> Held:
    manager = open_images(place, folder)
    return manager, manager.__enter__()


def alone(one: Together, index: int, apart: bool = False) -> Together:
    """One file of a set, read for itself. What the plan says of it still holds."""
    said = one.plan.files[index] if one.plan is not None else one.said
    return Together([one.files[index]], said=said, apart=[file.name for file in one.files if file is not one.files[index]] if apart else [])


def marks_of(plan: PlannedField) -> tuple[str, ...]:
    """The words by which the names of its files differ, as far as they may be colours."""
    return tuple(sorted({(said.colour or "").casefold() for said in plan.files}))


def split(one: Together, why: str, free: Iterable[str], how: str | None = None) -> list[Together]:
    """The sets that the files of one fall into, when they are no image together: each for itself ("each", or "apart" when they do not
    fit), or, when they are not known to show one place ("places", and ``how`` that was found out), those of one word together with all
    their heights and times. The word that was taken for a colour stays when it names a stain. One that only counts ("c1") has counted
    the places. An image that files were added to is what it was. ``own``: the file without those it names. ``free``: the files that no
    other set has."""
    if why == "own":
        return [replace(one, own=True)]
    there = {*free}
    kept = [part for part in one.completes if all(file.id in there for file in part.files)]
    there -= {file.id for part in kept for file in part.files}
    left = [index for index, file in enumerate(one.files) if file.id in there]
    if why != "places" or one.plan is None:
        return [*kept, *(alone(one, index, why == "apart") for index in left)]
    words = dict[str | None, list[int]]()
    for index in left:
        words.setdefault(one.plan.files[index].colour, []).append(index)
    colours = together([Colour(word, one.plan.files[members[0]].stain) for word, members in words.items()])
    for colour, members in zip(colours, words.values(), strict=True):
        plans = [one.plan.files[index].model_copy(update={} if colour.stain else {"colour": None, "stain": None}) for index in members]
        several = len(members) > 1
        kept.append(Together([one.files[index] for index in members], plan=PlannedField(files=plans) if several else None,
                             said=plans[0] if colour.stain and not several else None, how=how))
    return kept


def as_made(seen: Seen, files: Mapping[str, File]) -> Together | None:
    """The files of an image that is there, as they were read for it. None without the one that was opened then."""
    if seen.by not in files:
        return None
    return Together.of_kept(seen.together, files) if seen.together else Together([files[seen.by]])


def key_of(parts: Sequence[Part]) -> str:
    """Names a picture by the files that hold it, and its number in each."""
    return f"{digest_of(parts[0][0] if len(parts) == 1 else json.dumps(parts))}-{parts[0][1]}"


def pictures_of(record: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """All pictures that were seen in a set, those too that were set aside."""
    return [*record.get("pictures", ()), *(saved_ for left in record.get("left", ()) for saved_ in left["pictures"])]


def alone_with(faces: Mapping[Part, Any], mark: str) -> dict[Any, Part]:
    """The pictures of a file by what tells them from the others, as far as it does."""
    here = {part: face for part, face in faces.items() if part[0] == mark}
    times = Counter(here.values())
    return {face: part for part, face in here.items() if times[face] == 1}


def facts_of(seen: Seen, lacks: bool) -> dict[str, Any]:
    """What the record of an image says of the files around its picture; None for what there is not. That may change when others are
    added, and its pixels stay. ``lacks``: whether it misses planes. Then every file that is not there may be the one that holds them;
    else, of a set whose files hold other places, only the record of all of them is missed."""
    lists = {"same_place": seen.same_place, "other_size": seen.other_size, "absent": seen.absent if lacks else seen.told}
    return {"position": seen.picture, "number": seen.number, "of": seen.of, "how": seen.how,
            **{name: [one[-300:] for one in found] or None for name, found in lists.items()}}


def bytes_of(view: View, pictures: Sequence[Picture], colours: int, heights: int) -> int:
    """What the files of an image take on the disk at most: the values of its colours, the same once more as an OME-TIFF, and the
    planes that outlines are detected on."""
    kind = max((picture.dtype for picture in pictures), key=lambda one: one.itemsize)
    values = type_of_sum(kind, heights).itemsize if kind.kind in "iuf" else kind.itemsize
    return view.sizes["Y"] * view.sizes["X"] * colours * (2 * values + (kind.itemsize if heights > 1 else 0))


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


def _once(held: list[Planes], read: Callable[[], Planes]) -> Planes:
    return held.pop() if held else read()


def named(own: str, position: str | None = None) -> str:
    """At most 120 letters. What tells the pictures of a long name apart stands at its end."""
    own, position = plain_text(own), plain_text(position)
    position = position[-60:]
    room = 119 - len(position) if position else 120
    return " ".join(filter(None, (own if len(own) <= room else f"{own[:room - 31]}…{own[-30:]}", position))) or "image"


def evidence_of(colour: Taken) -> tuple[Colour, str]:
    """What is known of a colour, and from where: from its file, or from the name of its file when that says more."""
    own = said_of(replace(colour.said, name=plain_text(colour.said.name) or None, dye=plain_text(colour.said.dye) or None))
    if own.stain or own.transmitted:
        return own, "ome_metadata" if own.name or own.dye else "unresolved"
    own = replace(own, called=colour.called)
    if not (colour.written or colour.stain):
        return own, "ome_metadata" if own.name or own.dye else "unresolved"
    named_ = said_of(Channel(name=colour.written, dye=colour.stain))
    return replace(named_, excitation_nm=own.excitation_nm, emission_nm=own.emission_nm, called=colour.called), "filename"


def specification(name: str, said: Colour, source: str, number: int) -> dict[str, Any]:
    """The colour as the rest of the product knows it. It is called only what is recorded for it: one without a name has its number
    in the field, whatever its id is. And only what names a stain is one: not "CH1", and not "Green"."""
    marker = said.name if said.marker and said.dye else None  # "CD8", with its dye behind it: two of them may have one dye
    text = marker or said.dye or said.name
    stain = None if said.transmitted or said.stain is None or source == "filename" and not said.dye else text
    word = NUCLEAR.get(stain_of(stain) or "")
    if stain and word and not re.fullmatch(r"(?:dapi|hoechst|draq)\W*\d*", stain, re.I):
        stain = word  # "SD DAPI", "DAPI (dsDNA bound)": the label keeps the whole of it
    label = f"{marker} ({said.dye})" if marker else text if text and not (said.transmitted and said.shade) else "透過光" if said.transmitted else f"c{number + 1}"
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
    that is done with it. ``kind``: the one type of all of them, which holds the values of each."""
    import tifffile

    def fitting(plane: Path) -> np.ndarray:
        given = np.load(plane, mmap_mode="r")
        # The view: a system may have two types for the same numbers (C int and C long), and tifffile takes only the one it was told.
        kept = given.astype(kind, copy=False).view(kind)
        if given.dtype != kind and not np.array_equal(kept, given, equal_nan=kind.kind == "f" == given.dtype.kind):
            raise ValueError("values_do_not_fit_their_type")  # they would come out as others
        return kept
    sizes = {**picture.sizes, "Z": 1, "T": 1}
    size = math.prod(sizes[axis] for axis in "CYX") * kind.itemsize
    packed = size > PACKED_ABOVE
    document = readers._document(picture, sizes, kind)
    tifffile.imwrite(path, map(fitting, planes), shape=(sizes["C"], sizes["Y"], sizes["X"]), dtype=kind,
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
    whole = range(numbers[0], numbers[-1] + 1, step)  # not written out before it is known how long it is: a name may hold a date
    return [*whole] if (whole[-1] - whole[0]) // step + 1 < 2 * len(numbers) and all(number in whole for number in numbers) else numbers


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
    if source is None:
        threading.Thread(target=_end_with, args=(requests,), daemon=True).start()

    def say(event: dict[str, Any]) -> None:
        answers.write(json.dumps(plain(event)) + "\n")
        answers.flush()

    job = json.loads(line)
    readers.ROOM = readers.Room(**job["room"])
    known = KnownColours()
    for info in job["known"]:
        known.add_field(info)
    files = [File(one["path"], Path(one["place"]), one["bytes"], one["mark"], number=one["number"], copy=one["copy"]) for one in job["files"]]
    try:
        images = Images(job["rows"], job["others"], frozenset(job["use"]), job["former"], frozenset(job["copies"]), job["set_aside"])
        Reading(job["import_id"], files, Path(job["out"]), Path(job["scratch"]), say, job["plan"], images, job["former"], job["forms"], job["single"], known, job["seen"],
                {int(number): path for number, path in job["coming"].items()}, job["again"], job["later"], job["lost"], Path(job["within"]), job["keep_free"]).run()
    except OSError as problem:
        if problem.errno not in FULL:
            raise
        say({"disk_full": True})
    finally:
        readers.close_general_reader()


def _end_with(requests: TextIO) -> None:
    """End with the worker, whose end closes the input, also when a library computes for ever."""
    requests.read()
    os._exit(1)


def _own_way() -> TextIO:
    """The output for the lines alone: what a library writes there by itself goes to the errors."""
    lines = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    sys.stdout = sys.stderr
    return lines


if __name__ == "__main__":
    main()
