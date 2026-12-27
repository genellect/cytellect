"""Which of the files that a researcher chose are read together, and which hold no picture (docs/drafts/open-any-image/plan.md,
section 2.1).

What is brought is seldom one file for one field. A microscope writes a file that names the others of its set, or each colour
into a file of its own; a ZIP is a folder. Only names and the first bytes are looked at here, so that thousands of files cost
little. Whether a picture is in a file is said by the readers alone.
"""
from __future__ import annotations

import errno
import json
import re
import time
import zipfile
from bisect import bisect_left
from collections import deque
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property, partial
from pathlib import Path, PurePosixPath
from typing import Any

from .import_files import digest_of, folder_of, places
from .reading_contracts import PlannedField, PlannedFile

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
# Never the name of an image: an empty one is a note, and no image that was lost on the way.
WRITING = re.compile(r"\.(?:txt|text|md|csv|tsv|log|json|xml|html?|ya?ml|ini|cfg|conf|rtf|pdf|docx?|xlsx?|pptx?|r|py|ijm|sha256|md5)$", re.I)
NESTED = 3  # a ZIP in a ZIP in a ZIP


@dataclass(frozen=True)
class File:
    path: str  # as it was chosen, with its folders. In a ZIP: "images.zip/day 1/a.tif"
    place: Path  # where it lies
    bytes: int
    mark: str = ""  # what tells it from all others of the import: two may have been chosen by the same path
    index: bool = False  # it names the others of its set
    number: int = -1  # of the chosen file, in the order in which they were announced. One in a ZIP has that of the ZIP
    packed: bool = False  # it came in a ZIP
    copy: int = 0  # how often it was chosen again, because it had given nothing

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
    lost: list[PlannedFile] = field(default_factory=list)  # files of the plan that hold nothing to read, or do not fit the others
    order: list[str | None] = field(default_factory=list)  # the words for the colours as the plan has them, when some are only in ``lost``
    said: PlannedFile | None = None  # what the plan says of one file that is read for itself
    apart: list[str] = field(default_factory=list)  # the names of files that it was to be one field with, and does not fit
    how: str | None = None  # what the pixels said where the names of the files can be read in two ways (FieldReading.how)
    own: bool = False  # read without the others that the file names: it holds none of the planes that it speaks of
    completes: list[Together] = field(default_factory=list)  # the set of an image that is there, to which files were added

    @cached_property
    def key(self) -> str:
        """Names the set, however its files are read and whatever else is chosen."""
        marks = [file.id for file in self.files] if self.plan is not None else [self.files[0].id]
        return digest_of("\n".join([*marks, *(["own"] if self.own else [])]))

    @cached_property
    def words(self) -> str:
        """What the plan says of the files, in one word: read by other words, a picture is another one. Not by another name."""
        said = [_words_of(one) for one in (*(self.plan.files if self.plan else ()), *self.lost, *filter(None, [self.said]))]
        return digest_of(json.dumps([said, self.apart], sort_keys=True)) if any(said) else ""

    @property
    def colours(self) -> list[str | None]:
        """The words of the plan for its colours, in their order, also for those that it lacks."""
        return self.order or [*dict.fromkeys(one.colour for one in (*(self.plan.files if self.plan else ()), *self.lost))]

    def of(self, marks: Collection[str], first: bool, apart: Sequence[str]) -> Together:
        """Those of its files that hold one of several images: a file of a plan that has another size is one of its own. The ``first`` one
        has the files that gave nothing, too, and still lacks what the others hold. ``apart``: the names of those."""
        if self.plan is None:
            return self
        own = [index for index, file in enumerate(self.files) if file.id in marks]
        others = [said for index, said in enumerate(self.plan.files) if index not in own]
        return replace(self, files=[self.files[index] for index in own], plan=self.plan.model_copy(update={"files": [self.plan.files[index] for index in own]}),
                       lost=[*self.lost, *others] if first else [], order=self.colours if first and (self.order or others) else [], apart=[*dict.fromkeys([*self.apart, *apart])])

    def kept(self) -> dict[str, Any] | None:
        """What an image has to know to be read again, whatever is planned for other files by then. None when its file says it all."""
        if self.plan is None and self.said is None and not self.own and not self.how:
            return None
        said = self.plan.files if self.plan else [self.said] if self.said else []
        return {"files": [file.id for file in self.files], "plan": self.plan is not None, "said": [_words_of(one) for one in said],
                "lost": [{"path": one.path, **_words_of(one)} for one in self.lost], "order": self.order, "apart": self.apart, "how": self.how, "own": self.own}

    @classmethod
    def of_kept(cls, saved: Mapping[str, Any], files: Mapping[str, File]) -> Together:
        """``files``: those that are there, by their marks: one that gave nothing may have been taken out."""
        there = [files[mark] for mark in saved["files"] if mark in files]
        said = [PlannedFile(path=files[mark].path, **words) for mark, words in zip(saved["files"], saved["said"], strict=False) if mark in files]
        return cls(there, plan=PlannedField(files=said) if saved["plan"] else None, lost=[PlannedFile(**one) for one in saved["lost"]], order=[*saved["order"]],
                   said=said[0] if said and not saved["plan"] else None, apart=[*saved["apart"]], how=saved["how"], own=saved["own"])


def _words_of(said: PlannedFile) -> dict[str, Any]:
    return said.model_dump(mode="json", exclude_none=True, exclude={"path"})


def settled(plan: Mapping[str, Any] | None, paths: Mapping[int, str]) -> dict[str, Any]:
    """A plan of the browser by the numbers of the files. It knows them by their paths, and two files may have one: the first
    mention of a path means the first file that was announced by it, whether that one has arrived, or holds something, or not.
    ``paths``: of all files that are not taken out."""
    by_path = dict[str, list[int]]()
    for own, path in paths.items():
        by_path.setdefault(path, []).append(own)
    turns, laid = ({path: iter(numbers) for path, numbers in by_path.items()} for _ in range(2))
    fields = []
    for one in (plan or {}).get("fields", ()):
        files = [{"file": number, **{name: value for name, value in said.items() if name != "path" and value is not None}} for said in one["files"]
                 if (number := next(turns.get(said["path"], iter(())), None)) is not None]
        overlays = [number for path in one.get("overlays", ()) if (number := next(laid.get(path, iter(())), None)) is not None]
        if files:
            fields.append({"name": one.get("name"), "sure": one.get("sure", True), "files": files, "overlays": overlays})
    return {"fields": fields}


@dataclass
class Looked:
    """What was chosen, looked at from the outside."""
    files: list[File] = field(default_factory=list)  # that may hold a picture
    all: list[File] = field(default_factory=list)  # and every other one that lies there: a reader may ask for it
    without: list[dict[str, Any]] = field(default_factory=list)  # files that hold no picture, each with its reason

    def none(self, file: File, why: str, path: str | None = None, **more: Any) -> None:
        self.without.append({"why": why, "path": path or file.path, "mark": file.id, "number": file.number, **more})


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


# What a system says when a file cannot be had at this moment: another program holds it, the disk or the network does not answer.
OF_THE_MOMENT = frozenset(getattr(errno, name) for name in (
    "EACCES", "EPERM", "EBUSY", "EIO", "EAGAIN", "EINTR", "ETIMEDOUT", "ETXTBSY", "ENFILE", "EMFILE", "ENOLCK", "ESTALE", "EREMOTEIO", "EHOSTDOWN",
    "EHOSTUNREACH", "ENETDOWN", "ENETUNREACH", "ECONNRESET", "ENOTCONN", "ENODEV", "ENXIO", "ENOENT") if hasattr(errno, name))
WAITS = (0.05, 0.3, 1.0)  # seconds between the tries


def of_the_moment(problem: BaseException) -> bool:
    """Whether something with a file failed for a reason that has nothing to do with its bytes: it may work another time. A reader
    that tried several ways tells what each of them said (NoPicture.tried)."""
    if isinstance(problem, OSError):
        return problem.errno in OF_THE_MOMENT
    said = " ".join(getattr(problem, "tried", {}).values())
    return any(int(number) in OF_THE_MOMENT for number in re.findall(r"\[Errno (\d+)\]", said)) or bool(re.search(r"\[WinError (?:5|21|32|33|55|59|64|1117)\]", said))


class Patience:
    """Tries something again a little later, a few times, when it failed for a reason of the moment. Not for ever: when a disk is
    gone, thousands of planes would each be waited for."""

    def __init__(self, seconds: float = 20.0):
        self.left = seconds

    def __call__[Found](self, action: Callable[[], Found]) -> Found:
        for wait in WAITS:
            try:
                return action()
            except Exception as problem:
                if not of_the_moment(problem) or isinstance(problem, FileNotFoundError) or self.left < wait:
                    raise
                self.left -= wait
                time.sleep(wait)
        return action()


def look(chosen: Iterable[File], scratch: Path, room: Callable[[int], bool], alive: Callable[[], None] = lambda: None,
         skipped: Callable[[File], str | None] = lambda _file: None, patience: Patience | None = None) -> Looked:
    """The files that may hold a picture, those in ZIPs among them, and those that hold none. ``scratch``: where a ZIP is
    unpacked; ``room`` says whether so many bytes more may be written there; ``alive`` is called again and again meanwhile.
    ``skipped`` is told of each ZIP and each entry before it is unpacked, and says why it is not: "" when it waits."""
    looked, patience = Looked(), patience or Patience()
    waiting = deque((file, 0) for file in chosen)
    folders = set[str]()
    while waiting:
        file, depth = waiting.popleft()
        alive()
        if SYSTEM.search(file.path):  # nothing is said of those
            continue
        if found := ZARR.match(file.path):
            if found[1] not in folders:
                folders.add(found[1])
                looked.none(file, "format_not_read_yet", found[1], form=".zarr")
            continue
        if not file.bytes:
            looked.none(file, "not_an_image" if WRITING.search(file.path) and not INDEX.search(file.path) else "empty")
            continue
        if not file.place.exists() and skipped(file) == "":  # an entry of a ZIP that waits, as all that is read with it does
            looked.all.append(file)
            looked.files.append(file)
            continue
        try:
            kind = patience(partial(nature, file))
        except OSError:  # taken away or held by a program that looks for viruses, or on a disk that does not answer
            looked.none(file, "held")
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
    except Exception as problem:  # its list is broken in one way or another
        if of_the_moment(problem):
            looked.none(archive, "held")
            return []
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
        if not room(needed := sum(entry.file_size for entry in entries)):
            looked.none(archive, "disk_full", bytes_needed=needed)
            return []
        folder = scratch / f"zip-{digest_of(archive.id)}"
        for entry, name, place, closed in zip(entries, names, places(names), locked, strict=True):
            alive()
            file = File(f"{archive.path}/{name}", folder.joinpath(*place.split("/")), entry.file_size, f"{archive.id}/{place}", number=archive.number,
                        packed=True, copy=archive.copy)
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


def arranged(files: Sequence[File], plan: Mapping[str, Any], lost: Mapping[int, str], images: Sequence[Mapping[str, Any]] = ()) -> list[Together]:
    """The files that are read together, in the order in which they were chosen, a set at its first file. ``plan``: by the numbers of
    the files (settled); ``lost``: files that hold nothing to read, by their numbers, with their paths. ``images``: those that are
    there and stay as they are, each with the ``marks`` of its files, the one that was opened (``by``) and ``together``
    (Together.kept). They keep their files: a plan may complete one of them with files that are new. It never takes one apart, and
    joins no two of them."""
    sets, taken = list[tuple[int, Together]](), set[int]()
    at = {file.id: number for number, file in enumerate(files)}
    chosen = {file.number: number for number, file in enumerate(files) if not file.packed}  # nobody saw the names in a ZIP
    overlays = {number for one in plan["fields"] for number in one["overlays"]}
    by_place = sorted((file.place.as_posix().casefold(), number) for number, file in enumerate(files))
    for number, file in enumerate(files):
        if file.index:
            beside = _below(by_place, folder.as_posix().casefold()) if (folder := folder_of(file.place)) else []
            taken |= {number, *beside}
            sets.append((-1, Together([file, *(files[other] for other in beside)], index=True)))
    of_image, waiting = dict[int, int](), dict[int, set[int]]()
    for index, image in enumerate(images):
        waiting[index] = {at[mark] for mark in image["marks"] if mark in at}
        of_image.update(dict.fromkeys(waiting[index], index))

    def own(index: int) -> Together:
        """The files of an image as they were read."""
        image = images[index]
        return Together.of_kept(image["together"], {mark: files[at[mark]] for mark in image["together"]["files"] if mark in at}) if image["together"] else Together([files[at[image["by"]]]])

    for one in plan["fields"]:
        found = [(said, place) for said in one["files"] if (place := chosen.get(said["file"])) is not None and place not in taken]
        whole = {place for _, place in found}
        there = {of_image[place] for place in whole if place in of_image}
        completes = [index for index in there if len(there) == 1 and waiting[index] < whole and images[index]["by"] in at]
        found = [(said, place) for said, place in found if place not in of_image or of_image[place] in completes]
        if found:
            said_ = {place: said_of_file(said, files[place].path) for said, place in found}
            missing = [said_of_file(said, lost[said["file"]]) for said in one["files"] if said["file"] in lost]
            taken.update(said_)
            sets.append((min(said_), Together([files[place] for place in said_], plan=PlannedField(name=one["name"], sure=one["sure"], files=[*said_.values()]),
                                              lost=missing, completes=[*map(own, completes)])))
    for index, image in enumerate(images):
        members = [at[mark] for mark in image["together"]["files"] if mark in at] if image["together"] else []
        if members and taken.isdisjoint(members):
            taken.update(members)
            sets.append((min(members), own(index)))
    for number, file in enumerate(files):
        if number not in taken:
            late = file.number in overlays and not file.packed or bool(OVERLAID.search(stem(file.name)) or REDUCED.search(stem(file.name)) or PROJECTED.search(file.name))
            sets.append((number, Together([file], late=late)))
    return [one for _, one in sorted(sets, key=lambda pair: pair[0])]


def _below(by_place: Sequence[tuple[str, int]], folder: str) -> list[int]:
    """The files that lie below a folder, of all files in the order of their places."""
    first = bisect_left(by_place, (f"{folder}/",))
    return sorted(number for _, number in by_place[first:bisect_left(by_place, (f"{folder}0",))])  # the sign behind "/"


def said_of_file(said: Mapping[str, Any], path: str) -> PlannedFile:
    return PlannedFile(path=path, **{name: value for name, value in said.items() if name != "file"})


def owners_of(file: File) -> list[str] | None:
    """The files of whose set this is a part that no reader opens alone, or none when its name says only that. None for a file
    that stands for itself."""
    ending = file.place.suffix.lower()
    if ending == ".ets":
        found = re.search(r"(?:^|/)_([^/]+)_/[^/]+/[^/]+$", file.path)
        return [f"{found[1]}.vsi"] if found else []
    return [f"{file.name[:-4]}{owner}"] if (owner := {".ids": ".ics", ".img": ".hdr"}.get(ending)) else None
