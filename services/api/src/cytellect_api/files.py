"""The window to a Store's saved files (docs/drafts/cloud-migration/contracts.md, section 4).

A saved file is asked for by the place the database recorded and its name, never by a path built elsewhere: only this
module decides where the files are. What it returns is for reading; a saved file is never written again. It is not called
inside a write transaction (docs/architecture.md, Database access).
"""

from __future__ import annotations

import shutil
from collections.abc import Iterable
from pathlib import Path
from stat import S_ISREG
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from fastapi import Response

    from .db import Store


class StoredLinkError(FileNotFoundError):
    """A link, or a junction on Windows, on the way to a saved file. The product makes none, so none is followed."""


class Files(Protocol):
    """What a Store offers for its files, wherever they are kept."""

    def get(self, *parts: str) -> Path: ...
    def has(self, *parts: str) -> bool: ...
    def record(self, *parts: str) -> dict[str, int | str]: ...
    def folder(self, result_dir: str, names: Iterable[str]) -> Path: ...
    def field(self, wid: str, fid: str, name: str) -> Path: ...
    def field_has(self, wid: str, fid: str, name: str) -> bool: ...
    def table(self, wid: str, tid: str, name: str) -> Path: ...
    def work(self, *parts: str) -> Path: ...
    def send(self, *parts: str, media_type: str, filename: str) -> Response: ...
    def free(self) -> int | None: ...


class LocalFiles:
    """The files below the data folder, where every version so far has saved them."""

    def __init__(self, store: Store):
        self._store = store

    def _path(self, *parts: str) -> Path:
        """Where the file would be. StoredLinkError for a link on the way, ValueError for a name that could leave the data
        folder."""
        names = [Path(part) for part in parts]
        if not parts or not all(parts) or any(name.anchor or ".." in name.parts for name in names):
            raise ValueError("invalid_storage_path")
        place = self._store.root.joinpath(*names)
        while place != self._store.root:
            if place.is_symlink() or place.is_junction():
                raise StoredLinkError("stored_link")
            place = place.parent
        return self._store.safe_path(*parts)

    def get(self, *parts: str) -> Path:
        """The saved file: the place the database recorded and the names below it. FileNotFoundError when there is no file
        (StoredLinkError for a link), ValueError for a name that could leave the data folder. Any other OSError says
        nothing about the file: the drive cannot be asked now."""
        path = self._path(*parts)
        try:
            # Not Path.is_file: since Python 3.14 it is False for a drive that does not answer, too.
            regular = S_ISREG(path.stat().st_mode)
        except (FileNotFoundError, NotADirectoryError):
            regular = False
        if not regular:
            raise FileNotFoundError("stored_file_missing")
        return path

    def has(self, *parts: str) -> bool:
        """Whether the file is there: not for a link or a folder. A drive that does not answer gives what Path.is_file
        gives, an error, or no since Python 3.14."""
        try:
            return self._path(*parts).is_file()
        except StoredLinkError:
            return False

    def record(self, *parts: str) -> dict[str, int | str]:
        """The size and hash of a saved file, as records of files hold them."""
        # Imported here, so that loading the database does not load the image code.
        from cytellect_analysis.images import sha256

        path = self.get(*parts)
        return {"bytes": path.stat().st_size, "sha256": sha256(path)}

    def folder(self, result_dir: str, names: Iterable[str]) -> Path:
        """A result folder, for a function that takes one: `names` are the files it reads there, and it reports what is
        missing. ValueError for a place outside the data folder."""
        return self._store.safe_path(result_dir)

    def field(self, wid: str, fid: str, name: str) -> Path:
        """A file of a registered field: its original images, the arrays read from them or its imported outlines."""
        return self.get("workspaces", wid, "fields", fid, name)

    def field_has(self, wid: str, fid: str, name: str) -> bool:
        return self.has("workspaces", wid, "fields", fid, name)

    def table(self, wid: str, tid: str, name: str) -> Path:
        """A file of an imported numerical table."""
        return self.get("workspaces", wid, "tables", tid, name)

    def work(self, *parts: str) -> Path:
        """A place for files that are not a result: attempts, scratch, the engine cache, the saved previews. It need not
        exist."""
        return self._store.safe_path(*parts)

    def send(self, *parts: str, media_type: str, filename: str) -> Response:
        """A saved file as an answer to a request."""
        # Imported here, so that an analysis child starts without the web code.
        from fastapi.responses import FileResponse

        return FileResponse(self.get(*parts), media_type=media_type, filename=filename)

    def free(self) -> int | None:
        """The bytes this place still takes. None where it has no end of its own (a cloud store) or cannot say: some shared
        folders give a size of 0."""
        try:
            disk = shutil.disk_usage(self._store.root)
        except OSError:
            return None
        return disk.free if disk.total else None
