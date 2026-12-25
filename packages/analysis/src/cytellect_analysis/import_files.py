"""The names of the files of an import: where each may lie, whatever it is called."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Sequence
from pathlib import PurePath

# Names that Windows keeps for devices, whatever their ending.
DEVICES = frozenset({"con", "prn", "aux", "nul", *(f"{port}{number}" for port in ("com", "lpt") for number in range(1, 10))})
# Windows takes about 260 characters for a whole path. What is left of them for the names of the researcher:
LONGEST = 130
DEEPEST = 24  # folders above a file
# The folder that belongs to a file, whether the file names it or not.
FOLDERS = {".oif": "{name}.files", ".vsi": "_{stem}_", ".mrxs": "{stem}"}

type Folder = tuple[str, ...]


def folder_of[Place: PurePath](path: Place) -> Place | None:
    """The folder whose files belong to this one, whether it names them or not."""
    pattern = FOLDERS.get(path.suffix.lower())
    return path.parent / pattern.format(name=path.name, stem=path.stem) if pattern else None


def _shorter(name: str) -> str:
    """A name that is too long. The folder of an image is shortened like the image, so that they still find each other."""
    if name.lower().endswith(".oif.files"):
        return f"{_shorter(name[:-6])}{name[-6:]}"
    if len(name) > 2 and name[0] == name[-1] == "_":
        return f"_{_shorter(name[1:-1])}_"
    stem, dot, ending = name.rpartition(".")
    stem, ending = (stem, f".{ending}") if dot and len(ending) < 20 else (name, "")
    if len(stem) <= 100 and len(stem.encode("utf-8", "surrogatepass")) <= 200:
        return name
    kept = stem[:90].encode("utf-8", "ignore")[:190].decode("utf-8", "ignore")
    return f"{kept}~{_digest(stem)[:6]}{ending}"


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _piece(name: str) -> str:
    """One name of a path, as every file system takes it. Empty for one that leads elsewhere."""
    name = re.sub(r'[<>:"|?*\x00-\x1f\x7f]', "_", name).rstrip(". ")
    return _shorter(f"_{name}" if name.split(".")[0].lower() in DEVICES else name)


def _pieces(path: str, number: int) -> Folder:
    """The names of a path, without those that lead elsewhere. Of very many folders the first ones are one name."""
    parts = path.replace("\\", "/").split("/")
    above, parts = parts[:-1 - DEEPEST], parts[-1 - DEEPEST:]
    found = [piece for part in parts if (piece := _piece(unicodedata.normalize("NFC", part)))] or [f"file-{number + 1}"]
    return (f"~{_digest('/'.join(above))[:8]}", *found) if above else tuple(found)


def _tree_of(place: str) -> tuple[int, str]:
    """The number of the tree in which a place lies, and the place in it."""
    found = re.match(r"~(\d{1,4})/", place)
    return (int(found[1]), place[found.end():]) if found else (1, place)


def _settled(folders: dict[Folder, int], there: dict[Folder, str]) -> dict[Folder, str]:
    """Where each folder lies. ``folders``: how long the longest name of a file in it is; ``there``: folders that have a place.

    The whole path keeps its names where it is short enough. Else the folders above are written as one short name: as few of them
    as needed, and always for all that lies below them, so that what a file names stays where the file looks for it."""
    longest, below = dict[Folder, int](), dict[Folder, set[Folder]]()
    for folder, length in folders.items():
        for count in range(len(folder), -1, -1):
            here = folder[:count]
            longest[here] = max(longest.get(here, 0), length + sum(len(name) + 1 for name in folder[count:]))
            if count:
                below.setdefault(folder[:count - 1], set()).add(here)
    found = dict[Folder, str]()
    waiting: list[tuple[Folder, str]] = [((), "")]
    while waiting:
        folder, place = waiting.pop()
        fixed = there.get(folder)
        place = place if fixed is None else fixed
        if folder and fixed is None and len(place) + 1 + longest[folder] > LONGEST:
            place = f"~{_digest('/'.join(folder))[:8]}"
        found[folder] = place
        waiting += [(child, f"{place}/{child[-1]}" if place else child[-1]) for child in below.get(folder, ())]
    return found


def places(paths: Sequence[str], before: Sequence[tuple[str, str]] = ()) -> list[str]:
    """For each chosen file its place below the folder of the import: its own names, so that a file of a microscope finds
    the others of its set, and never a way out of that folder. No two files get one place. ``before``: the paths and places of
    the files that are there already; what is added to one of their folders comes to lie beside them.

    Two folders may have one name ("DMSO" of two days). Where a path comes again, another folder begins, and all that follows
    goes into a tree of its own: so the files of a set stay together."""
    split: list[tuple[int, Folder]] = []
    earlier = [(*_tree_of(place), _pieces(path, number)) for number, (path, place) in enumerate(before)]
    tree = max((number for number, _, _ in earlier), default=1)
    here = {"/".join(pieces).casefold() for number, _, pieces in earlier if number == tree}
    for number, path in enumerate(paths, len(before)):
        pieces = _pieces(path, number)
        name = "/".join(pieces).casefold()
        if name in here:
            tree, here = tree + 1, set()
        here.add(name)
        split.append((tree, pieces))
    settled = dict[int, dict[Folder, str]]()
    for tree in {number for number, _ in split}:
        folders, there = dict[Folder, int](), dict[Folder, str]()
        for number, pieces in split:
            if number == tree:
                folders[pieces[:-1]] = max(folders.get(pieces[:-1], 0), len(pieces[-1]))
        for number, place, pieces in earlier:
            folder, home = pieces[:-1], place.rpartition("/")[0]
            while number == tree and there.setdefault(folder, home) == home and folder and home.rpartition("/")[2] == folder[-1]:
                folder, home = folder[:-1], home.rpartition("/")[0]  # what lies above it is known by that, too
        settled[tree] = _settled(folders, there)
    files = {place.casefold() for _, place in before}
    taken, found = {"/".join(place.split("/")[:count]) for place in files for count in range(1, place.count("/") + 1)}, []
    for tree, pieces in split:
        place = "/".join(filter(None, (f"~{tree}" if tree > 1 else "", settled[tree][pieces[:-1]], pieces[-1])))
        head, _, name = place.rpartition("/")
        above = ["/".join(head.split("/")[:count]).casefold() for count in range(1, head.count("/") + 2)] if head else []
        number = 1
        while any(folder in files for folder in above):  # a file stands where this one needs a folder
            number += 1
            first, _, rest = place.partition("/")
            place = f"{first} ({number})/{rest}"
            head, _, name = place.rpartition("/")
            above = ["/".join(head.split("/")[:count]).casefold() for count in range(1, head.count("/") + 2)]
        stem, dot, ending = name.rpartition(".")
        number = 1
        while place.casefold() in files or place.casefold() in taken:
            number += 1
            place = "/".join(filter(None, (head, f"{stem} ({number}).{ending}" if dot else f"{name} ({number})")))
        files.add(place.casefold())
        taken.update(above)
        found.append(place)
    return found
