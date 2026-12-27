"""The files of the Web service, which lie in object storage: what LocalFiles (files.py) is on a PC.

A file is asked for by the names that it has on a PC. The database says which object it is (`storage`, `outputs`). It is fetched when
it is asked for, compared with the size and the SHA-256 that are recorded, and stays below the data folder, in `cache/`, until others
need its room (cache.py). What several ask for at the same time is fetched once.
"""

import contextlib
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import Column, Table, select

from ..config import Settings
from ..db import Store, attempts, fields, replaced_fields, tables, workspaces
from ..files import Draft, LocalFiles, StoredFileDamaged
from ..stored_arrays import (
    arrays_of,
    original_of,
    rebuild_arrays,
    rebuilding,
    recorded_array,
)
from .cache import AT_ONCE, Cache, Work, give_memory_back
from .compression import restore, unpacking
from .objects import UUID, AnswerBroken, Objects, belongs

if TYPE_CHECKING:
    from fastapi import Response

RESULT = re.compile(rf"labs/(?P<lab>{UUID.pattern})/(?P<workspace>{UUID.pattern})/runs/(?P<attempt>{UUID.pattern})")
IMAGES = (fields, replaced_fields)  # The tables that hold images.


@dataclass(frozen=True)
class Row:
    """What the database says of an image, a table or a result."""
    workspace: str
    lab: str | None
    files: Mapping[str, Mapping[str, Any]]
    info: Mapping[str, Any] = field(default_factory=dict)


class CloudFiles:
    def __init__(self, store: Store, objects: Objects, cache_bytes: int):
        self._store, self._objects = store, objects
        self._local = LocalFiles(store)
        self._cache = Cache(self._local.work("cache"), cache_bytes)
        # Told the workspace and its laboratory when a row names an object of another one (docs/…/contracts.md §9, `lab_mismatch`).
        self.on_lab_mismatch: Callable[[str, str | None], None] = lambda workspace, lab: None

    # --- what is asked for. A path that is given out keeps its file here (cache.py, Held): whoever turns it into a text keeps the path. ---

    def get(self, *parts: str) -> Path:
        read, place = self._result(parts)
        return self._file(read, place, "/".join(parts[1:]))

    def has(self, *parts: str) -> bool:
        """Whether the result has such a file. The storage is not asked."""
        read, place = self._result(parts)
        place(*parts[1:])
        return self._entry(read(), "/".join(parts[1:])) is not None

    def record(self, *parts: str) -> dict[str, int | str]:
        read, place = self._result(parts)
        place(*parts[1:])
        entry = self._recorded(read(), "/".join(parts[1:]))
        return {"bytes": entry["bytes"], "sha256": entry["sha256"]}

    def folder(self, result_dir: str, names: Iterable[str]) -> Path:
        """A folder with those of the files that the result has. All of them stay as long as it is needed."""
        read, place = self._result((result_dir,))
        row = read()
        files = {place(name): entry for name in names if (entry := self._entry(row, name)) is not None}
        held = self._cache.hold(place(), files)
        for path, entry in files.items():
            self._cache.get(path, self._fetched(path, entry))
        return held

    def field(self, wid: str, fid: str, name: str) -> Path:
        return self._file(partial(self._image, wid, fid), partial(self._place, "workspaces", wid, "fields", fid), name)

    def field_has(self, wid: str, fid: str, name: str) -> bool:
        self._place("workspaces", wid, "fields", fid, name)
        row = self._image(wid, fid)
        return self._entry(row, name) is not None or self._made_from(row, name) is not None

    def table(self, wid: str, tid: str, name: str) -> Path:
        return self._file(partial(self._row, tables, tables.c.storage, tid, wid), partial(self._place, "workspaces", wid, "tables", tid), name)

    def preview(self, wid: str, fid: str, names: Sequence[str], draw: Callable[[], Sequence[bytes]], memory: int) -> list[bytes]:
        return self._cache.again([self._place("workspaces", wid, "fields", fid, "previews", name) for name in names], draw, memory)

    def taking(self, memory: int | None) -> AbstractContextManager[None]:
        """Of those who cannot say how much it will be, one goes at a time: more than half of what all have together is taken for it."""
        self._outside_a_transaction()
        return self._cache.memory(AT_ONCE // 2 + 1 if memory is None else memory)

    def work(self, *parts: str) -> Path:
        """A place for files that are not a result. Nothing of a workspace may lie there, such as the files that were chosen for an
        import: it would be lost with the container."""
        self._outside_a_transaction()
        if parts[:1] == ("workspaces",):
            raise NotImplementedError("cloud_files_work")
        return self._local.work(*parts)

    def free(self) -> int | None:
        """The storage has no end that it would tell. What a laboratory may keep is counted in the database."""
        return None

    # What is written follows with K5-2. Until then nothing is left in a folder that ends with its container.

    def send(self, *parts: str, media_type: str, filename: str) -> "Response":
        raise NotImplementedError("cloud_files_send")

    def draft(self, wid: str, kind: Literal["fields", "tables"], item: str,
              received: Mapping[str, str] | None = None) -> AbstractContextManager[Draft]:
        raise NotImplementedError("cloud_files_draft")

    def publish_run(self, job: Mapping, output: Path) -> str:
        raise NotImplementedError("cloud_files_publish_run")

    def delete_workspace(self, wid: str, runs: Sequence[str], legacy: Sequence[str] = ()) -> int:
        raise NotImplementedError("cloud_files_delete_workspace")

    # --- what the database says ---

    def _outside_a_transaction(self) -> None:
        if self._store.writing():
            raise RuntimeError("stored_file_inside_transaction")

    def _place(self, *parts: str) -> Path:
        """Where a file lies in the cache: under the names of a PC. ValueError for a name that leads elsewhere."""
        self._outside_a_transaction()
        return self._local._path("cache", *parts)

    def _result(self, parts: Sequence[str]) -> tuple[Callable[[], Row | None], Callable[..., Path]]:
        """How the row of a result is read, and where its files lie in the cache."""
        found = RESULT.fullmatch(parts[0]) if parts else None
        if found is None:
            raise ValueError("invalid_storage_path")

        def read() -> Row | None:
            row = self._row(attempts, attempts.c.outputs, found["attempt"], found["workspace"])
            if row is not None and row.lab != found["lab"]:
                self._refuse(row)
            return row

        return read, partial(self._place, "runs", found["attempt"], "output")

    def _image(self, wid: str, fid: str) -> Row | None:
        return next(filter(None, (self._row(table, table.c.storage, fid, wid, table.c.image_info) for table in IMAGES)), None)

    def _row(self, table: Table, column: Column, item: str, wid: str, *info: Column) -> Row | None:
        with self._store.read() as conn:
            found = conn.execute(select(workspaces.c.lab_id, column, *info).join(workspaces, workspaces.c.id == table.c.workspace_id)
                                 .where(table.c.id == item, table.c.workspace_id == wid)).one_or_none()
        return None if found is None else Row(wid, found[0], found[1] or {}, *found[2:])

    def _refuse(self, row: Row) -> None:
        self.on_lab_mismatch(row.workspace, row.lab)
        raise StoredFileDamaged("lab_mismatch")

    def _entry(self, row: Row | None, name: str) -> Mapping[str, Any] | None:
        entry = None if row is None else row.files.get(name)
        if row is not None and entry is not None and not belongs(entry["key"], row.lab, row.workspace):
            self._refuse(row)
        return entry

    def _recorded(self, row: Row | None, name: str) -> Mapping[str, Any]:
        entry = self._entry(row, name)
        if entry is None:
            raise FileNotFoundError("stored_file_missing")
        return entry

    def _made_from(self, row: Row | None, name: str) -> str | None:
        """The original from which an array is made again, where the array is not kept and the original is."""
        if row is None or name in row.files:
            return None
        original = original_of(row.info, name)
        return original if original in row.files else None

    # --- how a file comes into the cache ---

    def _file(self, read: Callable[[], Row | None], place: Callable[[str], Path], name: str) -> Path:
        path, works = place(name), self._works(read(), place, name)
        try:
            return self._cache.get(path, *works)
        except FileNotFoundError:
            # An original that is packed gets another object, and the first one is deleted (K5-3): perhaps since the row was read, by
            # this request or by another one that asked for the same file and has told that there is none.
            return self._cache.get(path, *self._works(read(), place, name))

    def _works(self, row: Row | None, place: Callable[[str], Path], name: str) -> list[Work]:
        """What has to be done for a file that is not there. All arrays of an original are made together: the screen shows every
        colour of an image, and a file that holds several of them is read as a whole."""
        original = self._made_from(row, name)
        if row is None or original is None:
            return [self._fetched(place(name), self._recorded(row, name))]
        info, reader, source = row.info, row.files[original].get("reader"), place(original)
        names = {place(one): one for one in arrays_of(info, original) if one not in row.files}

        def make(targets: Mapping[Path, Path]) -> None:
            rebuild_arrays(info, original, source, {names[path]: target for path, target in targets.items()}, reader)

        return [self._fetched(source, self._recorded(row, original)),
                Work({path: recorded_array(info, one)["bytes"] for path, one in names.items()}, rebuilding(info, original), make)]

    def _fetched(self, path: Path, entry: Mapping[str, Any]) -> Work:
        return Work({path: entry["bytes"]}, unpacking(entry), lambda targets: self._fetch(entry, targets[path]))

    def _fetch(self, entry: Mapping[str, Any], target: Path) -> None:
        """What comes damaged or not to its end may come whole when it is asked for once more."""
        for last in (False, True):
            try:
                with contextlib.closing(self._objects.stream(entry["key"])) as pieces:
                    restore(pieces, entry, target)
                return
            except (StoredFileDamaged, AnswerBroken):
                if last:
                    raise


def connect_files(store: Store, settings: Settings) -> None:
    """From here on the files of `store` are those in the object storage that the settings name. Without one they stay in the data
    folder, as the database is a file there without an address."""
    if settings.object_endpoint:
        give_memory_back()
        store.files = CloudFiles(store, Objects.open(settings), settings.file_cache_bytes)
