"""The names of the files of an import: where each may lie, whatever it is called."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Sequence

# Names that Windows keeps for devices, whatever their ending.
DEVICES = frozenset({"con", "prn", "aux", "nul", *(f"{port}{number}" for port in ("com", "lpt") for number in range(1, 10))})
# Windows takes about 260 characters for a whole path. What is left of them for the names of the researcher:
LONGEST = 130


def _piece(name: str) -> str:
    """One name of a path, as every file system takes it. Empty for one that leads elsewhere."""
    name = re.sub(r'[<>:"|?*\x00-\x1f\x7f]', "_", name).rstrip(". ")
    if name.split(".")[0].lower() in DEVICES:
        name = f"_{name}"
    if len(name) > 110 or len(name.encode("utf-8")) > 230:
        stem, dot, ending = name.rpartition(".")
        ending = f".{ending}" if dot and len(ending) < 20 else ""
        kept = name.removesuffix(ending)[:90].encode("utf-8")[:190].decode("utf-8", "ignore")
        name = f"{kept}~{hashlib.sha256(name.encode('utf-8')).hexdigest()[:6]}{ending}"
    return name


def _joined(pieces: Sequence[str], short: int) -> str:
    """The path with its first ``short`` folders written as one short name, the same for all that share them."""
    folders = pieces[:-1][:short]
    if not folders:
        return "/".join(pieces)
    return "/".join((f"~{hashlib.sha256('/'.join(folders).encode('utf-8')).hexdigest()[:8]}", *pieces[len(folders):]))


def places(paths: Sequence[str], taken: Sequence[str] = ()) -> list[str]:
    """For each chosen file its place below the folder of the import: its own names, so that a file of a microscope finds
    the others of its set, and never a way out of that folder. No two files get one place, nor one that is ``taken``.

    Two folders may have one name ("DMSO" of two days). Where a path comes again, another folder begins, and all that follows
    goes into a tree of its own: so the files of a set stay together."""
    split, tree, there = [], 1, {place.casefold() for place in taken}
    while any(place.startswith(f"~{tree + 1}/") for place in there):
        tree += 1
    here = {place.removeprefix(f"~{tree}/") for place in there if place.startswith(f"~{tree}/") or tree == 1}
    for number, path in enumerate(paths):
        pieces = [piece for part in re.split(r"[/\\]+", unicodedata.normalize("NFC", path)) if (piece := _piece(part))] or [f"file-{number + 1}"]
        name = "/".join(pieces).casefold()
        if name in here:
            tree, here = tree + 1, set()
        here.add(name)
        split.append(pieces if tree == 1 else [f"~{tree}", *pieces])
    # Long folders are shortened for all files alike, or for none.
    short = next((count for count in range(max((len(pieces) for pieces in split), default=1)) if all(len(_joined(pieces, count)) <= LONGEST for pieces in split)),
                 max((len(pieces) for pieces in split), default=1))
    files, found = {place.casefold() for place in taken}, []
    folders = {"/".join(place.split("/")[:count]) for place in files for count in range(1, place.count("/") + 1)}
    for pieces in split:
        place = _joined(pieces, short)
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
        while place.casefold() in files or place.casefold() in folders:
            number += 1
            place = "/".join(filter(None, (head, f"{stem} ({number}).{ending}" if dot else f"{name} ({number})")))
        files.add(place.casefold())
        folders.update(above)
        found.append(place)
    return found
