"""Which of the files that a researcher chose are read together, and which hold no picture (docs/drafts/open-any-image/plan.md,
section 2.1).

What is brought is seldom one file for one field. A microscope writes a file that names the others of its set, or each colour
into a file of its own; a ZIP is a folder. Only names and the first bytes are looked at here, so that thousands of files cost
little. Whether a picture is in a file is said by the readers alone.
"""
from __future__ import annotations

import errno
import hashlib
import json
import re
import zipfile
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import Any

from .import_files import folder_of, places
from .reading_contracts import ImportPlan, PlannedField, PlannedFile

# What a system puts into every folder by itself.
SYSTEM = re.compile(r"(?:^|/)(?:__MACOSX/.*|\.DS_Store|Thumbs\.db|desktop\.ini|\._[^/]*)$", re.I)
# Files that name the others of their set. They are opened first, and what they use is not opened again.
INDEX = re.compile(r"\.(?:oif|vsi|nd|htd|xdce|wpi|mlf|mea|lei|xlef|ics|mvd2|afi|ndpis|hed|nhdr|mrxs|companion\.ome|ome)$"
                   r"|(?:^|/)(?:index(?:\.idx|\.ref)?|measurementindex\.columbusidx|experiment_descriptor|measurementresult)\.xml$"
                   r"|(?:^|/)[^/]*metadata\.txt$", re.I)
ZARR = re.compile(r"^(.*?\.zarr)/", re.I)
DOCUMENTS = (b"%PDF", b"{\\rtf", b"MZ", b"SQLite format 3", b"\x7fELF")
OLD_OFFICE = frozenset({".doc", ".xls", ".ppt", ".msi", ".db", ".msg", ".pzf", ".vsd", ".pub"})
# Images whose first bytes read like a text: astronomy, Andor, NRRD, Amira, MetaImage, INRIA, and the plain ones of Unix.
WRITTEN = (b"SIMPLE  =", b"Andor Technology", b"NRRD", b"# AmiraMesh", b"# Avizo", b"ObjectType", b"#INRIMAGE", b"P1\n", b"P2\n", b"P3\n")
ARCHIVES = ((b"7z\xbc\xaf", ".7z"), (b"Rar!", ".rar"), (b"\x1f\x8b", ".gz"), (b"BZh", ".bz2"), (b"\xfd7zXZ", ".xz"))
# The endings of images, which are no part of a name.
ENDING = re.compile(r"(?:\.(?:ome|companion|tiff?|png|jpe?g|bmp|gif|webp|jp2|btf|tf[28]|czi|lif|lof|lsm|zvi|oib|oif|oir|vsi|ets|nd2?|stk|htd|dv|r3d|ims|ics|ids|svs"
                    r"|ndpis?|scn|bif|qptiff|mrxs|flex|xdce|dm[34]|mrc|sld|pic|afi|sif|spe|jpx))+$", re.I)
NESTED = 3  # a ZIP in a ZIP in a ZIP


@dataclass(frozen=True)
class File:
    path: str  # as it was chosen, with its folders. In a ZIP: "images.zip/day 1/a.tif"
    place: Path  # where it lies
    bytes: int
    mark: str = ""  # what tells it from all others of the import: two may have been chosen by the same path
    index: bool = False  # it names the others of its set
    round: int = 0  # 1 and more for what was added after a reading: what was there before keeps its place

    @property
    def id(self) -> str:
        return self.mark or self.path

    @property
    def name(self) -> str:
        return self.path.rpartition("/")[2]

    @property
    def folder(self) -> str:
        return self.path.rpartition("/")[0]

    @property
    def home(self) -> str:
        """The folder in which it lies. Two folders may have been chosen by one name."""
        return self.id.rpartition("/")[0]


@dataclass
class Together:
    """Files that are read together. The first is the one that is opened; in a planned field each holds a part."""
    files: list[File]
    plan: PlannedField | None = None  # with one entry for each of the files
    index: bool = False
    # Read after the others, because it may only show what one of them holds.
    late: bool = False
    lost: list[PlannedFile] = field(default_factory=list)  # files of the plan that hold nothing to read
    said: PlannedFile | None = None  # what the plan says of one file that is read for itself
    apart: list[str] = field(default_factory=list)  # the names of files that it was to be one field with, and does not fit
    how: str | None = None  # what the pixels said where the names of the files can be read in two ways (FieldReading.how)
    own: bool = False  # read without the others that the file names: it holds none of the planes that it speaks of

    @cached_property
    def key(self) -> str:
        """Names the set, however its files are read and whatever else is chosen."""
        marks = [file.id for file in self.files] if self.plan is not None else [self.files[0].id]
        return digest_of("\n".join([*marks, *(["own"] if self.own else [])]))

    @cached_property
    def words(self) -> str:
        """What the plan says of the files, in one word: read by other names, a picture is another one."""
        said = [one.model_dump(mode="json", exclude_none=True) for one in (*(self.plan.files if self.plan else ()), *self.lost, *filter(None, [self.said]))]
        return digest_of(json.dumps([self.plan and self.plan.name, said, self.apart], sort_keys=True)) if said else ""


def digest_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:12]


@dataclass
class Looked:
    """What was chosen, looked at from the outside."""
    files: list[File] = field(default_factory=list)  # that may hold a picture
    all: list[File] = field(default_factory=list)  # and every other one that lies there: a reader may ask for it
    without: list[dict[str, Any]] = field(default_factory=list)  # files that hold no picture, each with its reason
    overlooked: int = 0  # files of the system, of which nothing is said

    def none(self, file: File, why: str, path: str | None = None, **more: Any) -> None:
        self.without.append({"why": why, "path": path or file.path, "mark": file.id, **more})


def _head(place: Path, length: int = 4096) -> bytes:
    with place.open("rb") as stream:
        return stream.read(length)


def _is_text(head: bytes) -> bool:
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return True
    if head.startswith(WRITTEN) or any(byte < 32 and byte not in (9, 10, 12, 13, 27) for byte in head):
        return False
    for code in ("utf-8", "cp932"):
        try:
            head.decode(code)
            return True
        except UnicodeDecodeError as problem:
            if problem.start >= len(head) - 4:  # a letter that the piece cut apart
                return True
    return sum(byte > 127 for byte in head) < len(head) / 10


def nature(file: File) -> str:
    """What a file is by its first bytes: "picture" for whatever may hold one, "index" for a file that names others, "nothing"
    for a text or a document, "zip", or the ending of another kind of archive."""
    head = _head(file.place)
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    if found := next((ending for magic, ending in ARCHIVES if head.startswith(magic)), None):
        return found
    if head[257:262] == b"ustar":
        return ".tar"
    if INDEX.search(file.path):
        return "index"
    if head.startswith(DOCUMENTS) or head.startswith(b"\xd0\xcf\x11\xe0") and file.place.suffix.lower() in OLD_OFFICE:
        return "nothing"
    if _is_text(head) and re.search(rb"<(?:\w+:)?OME[\s>]", head):
        return "index"
    # A text that is called like an image is one that broke off, or that somebody named wrongly: a reader is to say so.
    return "nothing" if _is_text(head) and not ENDING.search(file.name) else "picture"


def look(chosen: Iterable[File], scratch: Path, room: Callable[[int], bool], alive: Callable[[], None] = lambda: None,
         skipped: Callable[[File], str | None] = lambda _file: None) -> Looked:
    """The files that may hold a picture, those in ZIPs among them, and those that hold none. ``scratch``: where a ZIP is
    unpacked; ``room`` says whether so many bytes more may be written there; ``alive`` is called again and again meanwhile.
    ``skipped`` is told of each ZIP and each entry before it is unpacked, and says why it is not: "" when it waits."""
    looked = Looked()
    waiting = deque((file, 0) for file in chosen)
    folders = set[str]()
    while waiting:
        file, depth = waiting.popleft()
        alive()
        if SYSTEM.search(file.path):
            looked.overlooked += 1
            continue
        if found := ZARR.match(file.path):
            if found[1] not in folders:
                folders.add(found[1])
                looked.none(file, "format_not_read_yet", found[1], form=".zarr")
            continue
        if not file.bytes:
            looked.none(file, "empty")
            continue
        if not file.place.exists() and skipped(file) == "":  # an entry of a ZIP that waits, as all that is read with it does
            looked.all.append(file)
            looked.files.append(file)
            continue
        try:
            kind = nature(file)
        except OSError:  # taken away or held by a program that looks for viruses, or on a broken disk
            looked.none(file, "damaged", bytes=file.bytes)
            continue
        looked.all.append(file)
        if kind == "zip" and depth < NESTED:
            if (why := skipped(file)) is None:
                waiting.extendleft((one, depth + 1) for one in reversed(_unpacked(file, scratch, room, looked, alive, skipped)))
            elif why:
                looked.none(file, why)
            else:
                looked.files.append(file)
        elif kind.startswith(".") or kind == "zip":
            looked.none(file, "archive", form=kind if kind.startswith(".") else ".zip")
        elif kind == "nothing":
            looked.none(file, "not_an_image")
        else:
            looked.files.append(replace(file, index=kind == "index"))
    # The settings that a microscope writes into the folder of an image are a part of it, and nothing to tell.
    homes = [folder for file in looked.files if (folder := folder_of(PurePosixPath(file.path)))]
    beside, alone = tuple(f"{folder.as_posix()}/" for folder in homes), tuple(f"{folder.name}/" for folder in homes)
    looked.without = [one for one in looked.without if one["why"] != "not_an_image" or not one["path"].startswith((*beside, *alone))]
    return looked


def _unpacked(archive: File, scratch: Path, room: Callable[[int], bool], looked: Looked, alive: Callable[[], None],
              skipped: Callable[[File], str | None]) -> list[File]:
    """The files of a ZIP. An Office document is one, too, and so are the outlines of ImageJ: they are named as a whole. An entry
    that is damaged or has a password is named by itself, and the others are read."""
    try:
        opened = zipfile.ZipFile(archive.place)
        entries = [entry for entry in opened.infolist() if not entry.is_dir()]
        names = [_entry_name(entry) for entry in entries]
    except MemoryError:
        raise
    except Exception:  # its list is broken in one way or another
        with archive.place.open("rb") as stream:
            stream.seek(max(0, archive.bytes - 70_000))
            whole = b"PK\x05\x06" in stream.read()
        looked.none(archive, "damaged" if whole else "cut_off", bytes=archive.bytes)
        return []
    found = list[File]()
    with opened:
        if "[Content_Types].xml" in names or names and all(name.lower().endswith(".roi") for name in names):
            looked.none(archive, "not_an_image")
            return []
        locked = [bool(entry.flag_bits & 1) for entry in entries]
        if locked and all(locked):
            looked.none(archive, "password")
            return []
        if not room(sum(entry.file_size for entry in entries)):
            looked.none(archive, "disk_full")
            return []
        folder = scratch / f"zip-{digest_of(archive.id)}"
        for entry, name, place, closed in zip(entries, names, places(names), locked, strict=True):
            file = File(f"{archive.path}/{name}", folder.joinpath(*place.split("/")), entry.file_size, f"{archive.id}/{place}", round=archive.round)
            if closed or (why := skipped(file)):
                looked.none(file, "password" if closed else str(why))
                continue
            if why == "":
                found.append(file)
                continue
            file.place.parent.mkdir(parents=True, exist_ok=True)
            try:
                with opened.open(entry) as source, file.place.open("wb") as out:
                    while piece := source.read(8 * 1024**2):
                        out.write(piece)
                        alive()
            except NotImplementedError:  # a way to pack that this Python does not know: Windows uses one for more than 2 GB
                looked.none(file, "archive", form=".zip")
            except MemoryError:
                raise
            except Exception as problem:
                if isinstance(problem, OSError) and problem.errno in (errno.ENOSPC, errno.EDQUOT):
                    raise
                looked.none(file, "damaged", bytes=entry.compress_size)
            else:
                found.append(file)
                continue
            file.place.unlink(missing_ok=True)
    return found


def _entry_name(entry: zipfile.ZipInfo) -> str:
    """Its name. Without the mark for UTF-8 it is in the code of the computer that packed it: that of Windows in Japan, or
    UTF-8 all the same, from a Mac."""
    if entry.flag_bits & 0x800:
        return entry.filename
    for code in ("utf-8", "cp932"):
        try:
            return entry.filename.encode("cp437").decode(code)
        except UnicodeError:
            continue
    return entry.filename


# Words in the name of a picture that only shows others.
OVERLAID = re.compile(r"(?:^|[^a-z])(?:overlay|overlaid|merged?|composite|rgb|combined)(?![a-z])|重ね合わせ|合成|マージ", re.I)
STITCHED = re.compile(r"(?:^|[^a-z])(?:stitch(?:ed|ing)?|merg(?:ed|ing)|fused|mosaic|montage)(?![a-z])|つなぎ合わせ|連結", re.I)
REDUCED = re.compile(r"(?:^|[^a-z])(?:thumb(?:nail)?s?)(?![a-z])", re.I)
PROJECTED = re.compile(r"^(?:max|avg|sum|med|min|std)_", re.I)


def stem(name: str) -> str:
    """The name of a file without the endings of an image."""
    name = name.rpartition("/")[2]
    return ENDING.sub("", name) or name


def arranged(files: Sequence[File], plan: ImportPlan | None = None, lost: Sequence[str] = ()) -> list[Together]:
    """The files that are read together, in the order in which they were chosen, a set at its first file. ``lost``: paths of
    files that were chosen and hold nothing to read."""
    sets, taken, gone = [], set[int](), set(lost)
    by_path: dict[str, list[int]] = {}
    for number, file in enumerate(files):
        by_path.setdefault(file.path, []).append(number)

    def member(path: str) -> int | None:
        """The next file of this path that no planned field has yet."""
        return next((number for number in by_path.get(path, ()) if number not in taken), None)

    overlays, lower = {path for one in (plan.fields if plan else ()) for path in one.overlays}, [file.place.as_posix().casefold() for file in files]
    for number, file in enumerate(files):
        if not file.index:
            continue
        inside = f"{folder.as_posix()}/".casefold() if (folder := folder_of(file.place)) else None
        beside = [other for other, path in enumerate(lower) if inside and path.startswith(inside)]
        taken |= {number, *beside}
        sets.append((-1, Together([file, *(files[other] for other in beside)], index=True)))
    for one in plan.fields if plan else ():
        found, missing = [], []
        for said in one.files:
            place = member(said.path)
            if place is not None:
                taken.add(place)
                found.append((said, place))
            elif said.path in gone:
                missing.append(said)
        if found:
            kept = one.model_copy(update={"files": [said for said, _ in found]})
            sets.append((min(place for _, place in found), Together([files[place] for _, place in found], plan=kept, lost=missing)))
    for number, file in enumerate(files):
        if number not in taken:
            late = file.path in overlays or bool(OVERLAID.search(stem(file.name)) or REDUCED.search(stem(file.name)) or PROJECTED.search(file.name))
            sets.append((number, Together([file], late=late)))
    return [one for _, one in sorted(sets, key=lambda pair: pair[0])]


def owners_of(file: File) -> list[str] | None:
    """The files of whose set this is a part that no reader opens alone, or none when its name says only that. None for a file
    that stands for itself."""
    ending = file.place.suffix.lower()
    if ending == ".ets":
        found = re.search(r"(?:^|/)_([^/]+)_/[^/]+/[^/]+$", file.path)
        return [f"{found[1]}.vsi"] if found else []
    return [f"{file.name[:-4]}{owner}"] if (owner := {".ids": ".ics", ".img": ".hdr"}.get(ending)) else None
