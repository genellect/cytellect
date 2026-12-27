"""The names of the files of an import: where each may lie, whatever it is called.

A file gets its place once, when it is announced, and keeps it. A place is made of cleaned names alone, so that it lies below the
folder of the import on every system. What may belong together keeps its places to each other: the files of a chosen folder, and
whatever belongs to an image and comes by itself, which is placed beside that image. The files are gone through once.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Iterable, Sequence
from pathlib import PurePath, PurePosixPath

# Names that Windows keeps for devices, whatever their ending.
DEVICES = frozenset({"con", "prn", "aux", "nul", "conin$", "conout$", *(f"{port}{number}" for port in ("com", "lpt") for number in "123456789¹²³")})
# Windows takes about 260 characters for a whole path. What is left of them for the names of the researcher:
LONGEST = 130
HOME = 40  # letters of a folder, so that what is added to it later, or belongs to a file in it, has room behind it
DEEPEST = 24  # folders above a file
INSIDE = 36  # letters that a file has in the folder of an image: "stack10001/frame_t_0.ets"
# Letters of a name without its ending, and of one that comes twice in a path: that of a folder, or of a file with a folder of its own.
NAME, TWICE, ENDING = 100, 55, 12
# The folder that belongs to a file, whether the file names it or not.
FOLDERS = {".oif": "{name}.files", ".vsi": "_{stem}_", ".mrxs": "{stem}"}
# The folder of a slide is called like the slide: only what lies in it tells it from others.
IN_A_SLIDE = re.compile(r"slidedat\.ini|index\.dat|data\d+\.dat", re.I)

type Folder = tuple[str, ...]


def folder_of[Place: PurePath](path: Place) -> Place | None:
    """The folder whose files belong to this one, whether it names them or not."""
    pattern = FOLDERS.get(path.suffix.lower())
    return path.parent / pattern.format(name=path.name, stem=path.stem) if pattern else None


def digest_of(text: str, letters: int = 12) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:letters]


def _short(stem: str, most: int) -> str:
    if len(stem) <= most and len(stem.encode("utf-8", "surrogatepass")) <= 2 * most:
        return stem
    return f"{stem[:most - 10].encode('utf-8', 'ignore')[:2 * most - 10].decode('utf-8', 'ignore')}~{digest_of(stem, 6)}"


def _piece(name: str, folder: bool) -> str:
    """One name of a path, as every file system takes it. Empty for one that leads elsewhere. A long one is shortened, and the
    folder of an image like the image, so that they still find each other. None begins like those that are given here (~)."""
    name = re.sub(r'[<>:"|?*\x00-\x1f\x7f]', "_", unicodedata.normalize("NFC", name)).rstrip(". ")
    if name[:1] == "~" or name.split(".")[0].rstrip().lower() in DEVICES:
        name = f"_{name}"
    if folder:
        if name.lower().endswith(".oif.files"):
            return f"{_short(name[:-10], TWICE)}{name[-10:]}"
        return f"_{_short(name[1:-1], TWICE)}_" if _is_of_an_image(name) else _short(name, TWICE)
    stem, dot, ending = name.rpartition(".")
    if not stem or len(ending) >= ENDING:
        stem, dot, ending = name, "", ""
    return f"{_short(stem, TWICE if f'.{ending.lower()}' in FOLDERS else NAME)}{dot}{ending}"


def _is_of_an_image(folder: str) -> bool:
    """Whether a folder is called like one that belongs to an image, which looks for it by this name."""
    return folder.lower().endswith(".oif.files") or len(folder) > 2 and folder[0] == folder[-1] == "_"


def _pieces(path: str) -> Folder:
    """The names of a path, without those that lead elsewhere. Of very many folders the first ones are one name."""
    parts = path.replace("\\", "/").split("/")
    above, parts = parts[:-1 - DEEPEST], parts[-1 - DEEPEST:]
    folders = [piece for part in parts[:-1] if (piece := _piece(part, True))]
    return (*((f"~{digest_of('/'.join(above), 8)}",) if above else ()), *folders, _piece(parts[-1], False) or "file")


def _tree_of(place: str) -> tuple[int, str]:
    """The number of the tree in which a place lies, and the place in it."""
    found = re.match(r"~(\d{1,7})/", place)
    return (int(found[1]), place[found.end():]) if found else (1, place)


class _Trees:
    """The files of an import that have a place. Two folders may have one name ("DMSO" of two days): where a path comes again,
    another tree begins, and all that follows goes there, so that the files of a set stay together."""

    def __init__(self, before: Sequence[tuple[str, str]], paths: Sequence[Folder]):
        self.tree = 1
        self.files, self.folders = set[str](), set[str]()  # places that are taken, without regard to capitals
        self.homes = dict[tuple[int, Folder], str]()  # where a folder lies in a tree
        self.mains = dict[str, dict[tuple[int, Folder], None]]()  # images with a folder of their own, by the name of that
        self.alone = dict[str, dict[tuple[int, Folder], None]]()  # such folders that came without the one above them
        self.slides = {pieces[:-1] for pieces in paths if IN_A_SLIDE.fullmatch(pieces[-1])}
        self.meant = dict[str, tuple[int, Folder] | None]()  # to which image such a folder of the new files belongs
        self.named = {own.name.casefold() for pieces in paths if (own := folder_of(PurePosixPath(pieces[-1])))}  # folders of the new images
        for path, place in before:
            tree, rest = _tree_of(place)
            pieces, home = _pieces(path), rest.rpartition("/")[0]
            self.tree = max(self.tree, tree)
            self._lies(tree, pieces[:-1], home)
            self._take(place)
            self._known(tree, pieces)
        # Folders that hold one of the new files, and how long the longest path below each folder is, with what may still be added to
        # the folder of an image.
        self.holding, self.longest = {pieces[:-1] for pieces in paths}, dict[Folder, int]()
        for pieces in paths:
            self._reaches(pieces, 0)
            if own := folder_of(PurePosixPath(pieces[-1])):
                self._reaches((*pieces[:-1], own.name), INSIDE)
            elif (count := self._of_an_image(pieces[:-1])) is not None:
                self._reaches(pieces[:count + 1], INSIDE)

    def _reaches(self, pieces: Folder, length: int) -> None:
        for count in range(len(pieces) - 1, -1, -1):
            length += len(pieces[count]) + 1
            if self.longest.get(pieces[:count], 0) < length:
                self.longest[pieces[:count]] = length

    def _of_an_image(self, folder: Folder) -> int | None:
        """Which one of these folders is the first that belongs to an image."""
        return next((count for count, name in enumerate(folder) if _is_of_an_image(name) or folder[:count + 1] in self.slides
                     or name.casefold() in self.named or name.casefold() in self.mains), None)

    def _lies(self, tree: int, folder: Folder, home: str) -> None:
        """Note where a folder lies, and with it those above it. A file that lies beside another one says nothing of its folder."""
        named = folder and home.rpartition("/")[2] == folder[-1]
        if named or re.fullmatch(r"~[0-9a-f]{8}", home):
            while folder and self.homes.setdefault((tree, folder), home) == home and home.rpartition("/")[2] == folder[-1]:
                folder, home = folder[:-1], home.rpartition("/")[0]

    def _known(self, tree: int, pieces: Folder) -> None:
        folder, name = pieces[:-1], pieces[-1]
        if own := folder_of(PurePosixPath(name)):
            self.mains.setdefault(own.name.casefold(), {})[tree, folder] = None
        if folder and (_is_of_an_image(folder[0]) or len(folder) == 1 and IN_A_SLIDE.fullmatch(name)):
            self.alone.setdefault(folder[0].casefold(), {})[tree, ()] = None

    def _take(self, place: str) -> None:
        place = place.casefold()
        self.files.add(place)
        while "/" in place:
            place = place.rpartition("/")[0]
            if place in self.folders:
                break
            self.folders.add(place)

    def _free(self, place: str) -> bool:
        place = place.casefold()
        if place in self.files or place in self.folders:
            return False
        while "/" in place:
            place = place.rpartition("/")[0]
            if place in self.files:
                return False
        return True

    def _home(self, tree: int, folder: Folder, room: int) -> str:
        """Where a folder lies: below the next folder above it that has a place or gets one now, so that whatever names the
        others finds them. Else by its own names, the first ones as one short name where all of them are too long."""
        if not folder or (tree, folder) in self.homes:
            return self.homes[tree, folder] if folder else ""
        behind = self.longest.get(folder, 0)
        for count in range(len(folder) - 1, 0, -1):
            if (tree, folder[:count]) in self.homes or folder[:count] in self.holding:
                home = "/".join((self._home(tree, folder[:count], room), *folder[count:]))
                if len(home) + behind <= room:
                    self.homes[tree, folder] = home
                    return home
                break
        above = len(folder) if (found := self._of_an_image(folder)) is None else found
        for count in (*range(above + 1), len(folder)):
            home = "/".join((*((f"~{digest_of('/'.join(folder[:count]), 8)}",) if count else ()), *folder[count:]))
            if (len(home) <= HOME or count == above) and len(home) + behind <= room:
                break
        self._lies(tree, folder, home)
        return home

    def put(self, tree: int, pieces: Folder) -> str | None:
        """Give a file its place in a tree, by its own names. None when something else lies there."""
        prefix = f"~{tree}/" if tree > 1 else ""
        room = LONGEST - len(prefix)
        own = folder_of(PurePosixPath(pieces[-1]))
        there = self.homes.get((tree, (*pieces[:-1], own.name)), "") if own else ""
        # An image goes beside the folder that belongs to it, when that is there.
        home = there.rpartition("/")[0] if own and there.rpartition("/")[2] == own.name else self._home(tree, pieces[:-1], room)
        if home and len(home) + 1 + len(pieces[-1]) > room:  # added to a folder that lies deep
            home = f"~{digest_of('/'.join(pieces[:-1]), 8)}"
        return self.at(f"{prefix}{home}/{pieces[-1]}" if home else f"{prefix}{pieces[-1]}", tree, pieces)

    def at(self, place: str, tree: int, pieces: Folder) -> str | None:
        if len(place) > LONGEST or not self._free(place):
            return None
        self._take(place)
        self._known(tree, pieces)
        return place

    def next(self, pieces: Folder) -> str:
        """The place of a file in the tree where all others go now, or in a new one."""
        place = self.put(self.tree, pieces)
        while place is None:
            self.tree += 1
            place = self.put(self.tree, pieces)
        return place

    def beside(self, pieces: Folder) -> tuple[int, Folder] | None:
        """Where a file belongs that came without the folder above it: beside the one image whose folder it lies in, or beside
        the one folder that is its own. None when nothing says it, or several could be meant."""
        folder, name = pieces[:-1], pieces[-1]
        if folder and (images := [*self.mains.get(folder[0].casefold(), {})]):
            if folder[0] not in self.meant:
                without = [where for where in images if (where[0], (*where[1], folder[0])) not in self.homes]
                self.meant[folder[0]] = next((few[0] for few in (images, without) if len(few) == 1), None)
            image = self.meant[folder[0]]
            return image and (image[0], (*image[1], *pieces))
        own = folder_of(PurePosixPath(name))
        if own is None or (*folder, own.name) in self.holding or any((tree, (*folder, own.name)) in self.homes for tree in {1, self.tree}):
            return None
        found = [*self.alone.get(own.name.casefold(), {})]
        return (found[0][0], (*found[0][1], name)) if len(found) == 1 else None


def places(paths: Sequence[str], before: Sequence[tuple[str, str]] = (), missed: Iterable[tuple[str, str]] = ()) -> list[str]:
    """For each chosen file its place below the folder of the import: its own names, so that a file of a microscope finds the
    others of its set. No two files get one place. ``before``: the paths and places of the files that are there already.
    ``missed``: names that a file there looks for and does not find, each with the folder in which it does."""
    pieces = [_pieces(path) for path in paths]
    trees = _Trees(before, pieces)
    wanted = dict[str, dict[tuple[str, Folder], None]]()
    for home, name in missed:
        names = _pieces(name)
        for last in {names[-1], _piece(re.split(r"[/\\]", name)[-1], True)}:  # a file, or a folder
            wanted.setdefault(last.casefold(), {})[home, (*names[:-1], last)] = None
    found = list[str | None]([None] * len(paths))
    later = list[int]()
    for number, own in enumerate(pieces):
        if missing := _missing(own, wanted):
            home, names = missing
            found[number] = trees.at("/".join(filter(None, (home, *names))), _tree_of(f"{home}/")[0], own)
        if found[number] is None:
            if len(own) > 1 and (own[0].casefold() in trees.mains or _is_of_an_image(own[0])):
                later.append(number)  # its image may come now, too
            else:
                found[number] = _own(trees, own)
    for number in later:
        found[number] = _own(trees, pieces[number])
    return [str(place) for place in found]


def _own(trees: _Trees, pieces: Folder) -> str:
    where = trees.beside(pieces)
    return (trees.put(*where) if where else None) or trees.next(pieces)


def _missing(pieces: Folder, wanted: dict[str, dict[tuple[str, Folder], None]]) -> tuple[str, Folder] | None:
    """The folder and the names by which a file is looked for, when it is one that is missed, or lies in a folder that is."""
    if not wanted:
        return None
    small = tuple(piece.casefold() for piece in pieces)
    files = [one for one in wanted.get(small[-1], ()) if tuple(piece.casefold() for piece in one[1])[-len(small):] == small]
    folders = [(home, (*names, *pieces[1:])) for home, names in wanted.get(small[0], ())] if len(small) > 1 else []
    found = files or folders
    return found[0] if len(found) == 1 else None
