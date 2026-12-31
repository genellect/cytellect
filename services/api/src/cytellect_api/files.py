"""The window to a Store's saved files (docs/drafts/cloud-migration/contracts.md, section 4).

A saved file is asked for by the place the database recorded and its name, never by a path built elsewhere: only this
module decides where the files are (tests/test_file_access.py). What it returns is for reading; a saved file is never
written again. New files are written into a draft or into an attempt's work folder, and published from there. Nothing here
is called inside a write transaction (docs/architecture.md, Database access).
"""

from __future__ import annotations

import secrets
import shutil
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from pathlib import Path
from stat import S_ISREG
from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:
    from fastapi import Response

    from .db import Store


class StoredLinkError(FileNotFoundError):
    """A link, or a junction on Windows, on the way to a saved file. The product makes none, so none is followed."""


class StoredFileDamaged(ValueError):
    """What is kept is not the file that was recorded. Only the Web service, which fetches its files, compares them each time."""

    def __init__(self, reason: str = "stored_file_damaged"):
        super().__init__(reason)


class ReaderChanged(ValueError):
    """The file of an image is whole, and this version reads it otherwise than the one that registered it, or not at all
    (stored_arrays.py). Only the Web service reads it again."""

    def __init__(self) -> None:
        super().__init__("image_reader_changed")


class StorageError(OSError):
    """The object storage of the Web service did not do what it was asked, or did not answer. The text is the code that it gave, or
    the kind of the fault, and nothing of its address."""


# What is wrong with the place of the files, and not with what a request asks for. The Web service has an answer for each of these
# (cloud/app.py): whoever makes another error out of all that can go wrong with a file lets these pass.
STORAGE_FAULTS = (StorageError, StoredFileDamaged, ReaderChanged)


class Draft:
    """The folder of an image or a table that is being registered. Its files are written there and checked; then come
    publish(), the transaction that adds the row, and keep()."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.kept = False

    def publish(self) -> dict | None:
        """Put the files where they are kept, once and before the transaction. Returns what the row will hold of their place
        (`storage`, K5-1), or None where they were written in their place."""
        return None

    def keep(self) -> None:
        """The row is saved, so the files stay. Not to be called inside the transaction, which may still fail."""
        self.kept = True


class Files(Protocol):
    """What a Store offers for its files, wherever they are kept."""

    on_disk: bool  # Whether they lie on a disk of the researcher, where deleting something makes room.

    def known(self) -> AbstractContextManager[None]: ...
    def ask_ahead(self, results: Iterable[str] = (), images: Iterable[tuple[str, str]] = ()) -> None: ...
    def bring(self, files: Iterable[tuple[str, str]]) -> None: ...
    def get(self, *parts: str) -> Path: ...
    def has(self, *parts: str) -> bool: ...
    def record(self, *parts: str) -> dict[str, int | str]: ...
    def folder(self, result_dir: str, names: Iterable[str]) -> Path: ...
    def field(self, wid: str, fid: str, name: str) -> Path: ...
    def field_has(self, wid: str, fid: str, name: str) -> bool: ...
    def table(self, wid: str, tid: str, name: str) -> Path: ...
    def preview(self, wid: str, fid: str, names: Sequence[str], draw: Callable[[], Sequence[bytes]], memory: int) -> list[bytes]: ...
    def taking(self, memory: int | None) -> AbstractContextManager[None]: ...
    def work(self, *parts: str) -> Path: ...
    def send(self, *parts: str, media_type: str, filename: str) -> Response: ...
    def expired(self, result_dir: str) -> bool: ...
    def free(self) -> int | None: ...
    def draft(self, wid: str, kind: Literal["fields", "tables"], item: str,
              received: Mapping[str, str] | None = None) -> AbstractContextManager[Draft]: ...
    def publish_run(self, job: Mapping, output: Path) -> str: ...
    def delete_workspace(self, wid: str, runs: Sequence[str], legacy: Sequence[str] = ()) -> int: ...


def unanswered(error: BaseException | None) -> bool:
    """Whether nobody knows if a row was saved: the database ended the connection before it answered COMMIT. The error that says so
    may have been replaced since, as when a request is ended while it closes its files."""
    from .db import CommitUnanswered

    while error is not None and not isinstance(error, CommitUnanswered):
        error = error.__context__
    return error is not None


def _exists(folder: Path) -> bool:
    """Not Path.exists: since Python 3.14 it is False for a drive that does not answer, too."""
    try:
        folder.stat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


def delete_folder(folder: Path) -> bool:
    """Delete a folder with what is in it; False when there is none. What another process deletes first is not missed."""
    def failed(_function, _path, error):
        if not isinstance(error, FileNotFoundError):
            raise error

    if not _exists(folder):
        return False
    shutil.rmtree(folder, onexc=failed)
    return True


class LocalFiles:
    """The files below the data folder, where every version so far has saved them."""

    on_disk = True

    def __init__(self, store: Store):
        self._store = store

    def _folder(self, *names: str) -> Path:
        """A folder that is made or deleted as a whole. ValueError for a name that is empty or leads elsewhere: the folder
        would be that of every image or every workspace."""
        if any(name in ("", "..") or Path(name).name != name for name in names):
            raise ValueError("invalid_storage_path")
        return self._store.safe_path(*names)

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

    def known(self) -> AbstractContextManager[None]:
        """What the Web service needs for many files (cloud/files.py), with the next two: here no database is asked for a file, and each
        is there."""
        return nullcontext()

    def ask_ahead(self, results: Iterable[str] = (), images: Iterable[tuple[str, str]] = ()) -> None:
        pass

    def bring(self, files: Iterable[tuple[str, str]]) -> None:
        pass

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

    def preview(self, wid: str, fid: str, names: Sequence[str], draw: Callable[[], Sequence[bytes]], memory: int) -> list[bytes]:
        """What the files `names` of a preview hold, or what `draw` gives, which takes `memory` bytes. That is kept next to the field's
        own planes (#317 A7): reopening a workspace with large images drew each plane again. It goes with the field."""
        folder = self.work("workspaces", wid, "fields", fid, "previews")
        paths = [folder / name for name in names]
        if all(path.is_file() for path in paths):
            return [path.read_bytes() for path in paths]
        contents = list(draw())
        folder.mkdir(exist_ok=True)
        for path, content in zip(paths, contents, strict=True):
            # Each request writes its own file: two requests for the same preview must not rename a file the other is
            # still writing.
            partial = path.with_name(f"{path.name}.{secrets.token_hex(8)}.partial")
            try:
                partial.write_bytes(content)
                partial.replace(path)
            finally:
                partial.unlink(missing_ok=True)
        return contents

    def taking(self, memory: int | None) -> AbstractContextManager[None]:
        """Around what a request calculates from a large file: how many bytes of memory that takes at most, or None where nobody can
        say before. In the Web service, whoever does not fit into the container waits here. No file is asked for inside."""
        return nullcontext()

    def work(self, *parts: str) -> Path:
        """A place for files that are not a result: attempts, scratch, the engine cache. It need not exist."""
        return self._store.safe_path(*parts)

    def send(self, *parts: str, media_type: str, filename: str) -> Response:
        """A saved file as an answer to a request."""
        # Imported here, so that an analysis child starts without the web code.
        from fastapi.responses import FileResponse

        return FileResponse(self.get(*parts), media_type=media_type, filename=filename)

    def expired(self, result_dir: str) -> bool:
        """Whether the files of a result were kept only for a time that is over, as those of an export in the Web service."""
        return False

    def free(self) -> int | None:
        """The bytes this place still takes. None where it has no end of its own (a cloud store) or cannot say: some shared
        folders give a size of 0."""
        try:
            disk = shutil.disk_usage(self._store.root)
        except OSError:
            return None
        return disk.free if disk.total else None

    @contextmanager
    def draft(self, wid: str, kind: Literal["fields", "tables"], item: str,
              received: Mapping[str, str] | None = None) -> Iterator[Draft]:
        """The folder of a new image or table, where it stays once it is kept; without keep() it is deleted at the end of
        the block. It also stays when nobody knows whether the row was saved: files without a row take space, a row without
        its files is a lost image. Where the folder is gone, the workspace was deleted meanwhile, whatever failed for it.
        `received` names the originals that the Web service holds already."""
        from fastapi import HTTPException

        draft = Draft(self._folder("workspaces", wid, kind, item))
        draft.folder.mkdir(parents=True)
        try:
            yield draft
        except BaseException as error:
            if unanswered(error):
                draft.keep()
            elif isinstance(error, Exception) and not _exists(draft.folder):
                raise HTTPException(404, "workspace_not_found") from None
            raise
        finally:
            if not draft.kept:
                delete_folder(draft.folder)

    def publish_run(self, job: Mapping, output: Path) -> str:
        """Put the finished `output` of a job's attempt where results are kept, and return the place to record
        (`result_dir`)."""
        return self._store.relative_path(output)

    def delete_workspace(self, wid: str, runs: Sequence[str], legacy: Sequence[str] = ()) -> int:
        """Delete the folders of a workspace: its images and tables, its attempts (`runs`) and, of the recorded places in
        `legacy`, the results that the first versions saved outside an attempt. Returns how many there were. One that is
        gone is skipped, so a deletion that stopped half-way can be repeated."""
        deleted = 0
        for place in legacy:
            folder = self._store.safe_path(place)
            names = folder.parts[len(self._store.root.parts):]
            if len(names) > 1 and names[0] in {"artifacts", "results"}:
                deleted += delete_folder(folder)
        deleted += delete_folder(self._folder("workspaces", wid))
        for attempt in runs:
            deleted += delete_folder(self._folder("runs", attempt))
        return deleted
