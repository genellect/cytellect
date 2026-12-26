"""The files of the Web service, which lie in object storage: what LocalFiles (files.py) is on a PC.

A file is asked for by the names that it has on a PC. The database says which object it is (`storage`, `outputs`). It is fetched when
it is asked for, compared with the size and the SHA-256 that are recorded, and stays below the data folder, in `cache/`, until others
need its room: in a container that folder is memory. What several ask for at the same time is fetched once.
"""

import contextlib
import os
import re
import secrets
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from stat import S_ISREG
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import Column, Table, select

from ..config import Settings
from ..db import Store, attempts, fields, tables, workspaces
from ..files import Draft, LocalFiles, StoredFileDamaged
from ..stored_arrays import original_of, rebuild_array, recorded_array
from .compression import restore
from .objects import UUID, AnswerBroken, Objects, belongs

if TYPE_CHECKING:
    from fastapi import Response

RESULT = re.compile(rf"labs/(?P<lab>{UUID.pattern})/(?P<workspace>{UUID.pattern})/runs/(?P<attempt>{UUID.pattern})")
IMAGES = (fields,)  # The tables that hold images.
AT_ONCE = 192 * 1024**2  # bytes of the files that are fetched or made at the same time
IN_USE = 60.0  # seconds for which a file stays after it was asked for, so that whoever asked can open it


@dataclass(frozen=True)
class Row:
    """What the database says of an image, a table or a result."""
    workspace: str
    lab: str | None
    files: Mapping[str, Mapping[str, Any]]
    info: Mapping[str, Any] = field(default_factory=dict)


class CloudFiles:
    def __init__(self, store: Store, objects: Objects, cache_bytes: int):
        self._store, self._objects, self._cache_bytes = store, objects, cache_bytes
        self._local = LocalFiles(store)
        # Told the workspace and its laboratory when a row names an object of another one (docs/…/contracts.md §9, `lab_mismatch`).
        self.on_lab_mismatch: Callable[[str, str | None], None] = lambda workspace, lab: None
        self._changed = threading.Condition()  # held for every look at the cache and at the next four
        self._making: dict[Path, Future[None]] = {}
        self._unfinished: set[Path] = set()
        self._coming = 0  # bytes
        self._stay: Counter[Path] = Counter()
        self._turn = threading.Lock()

    # --- what is asked for ---

    def get(self, *parts: str) -> Path:
        read, path, name = self._result(parts)
        return self._file(path, read(), read, name)

    def has(self, *parts: str) -> bool:
        """Whether the result has such a file. The storage is not asked."""
        read, _, name = self._result(parts)
        return self._entry(read(), name) is not None

    def record(self, *parts: str) -> dict[str, int | str]:
        read, _, name = self._result(parts)
        entry = self._recorded(read(), name)
        return {"bytes": entry["bytes"], "sha256": entry["sha256"]}

    def folder(self, result_dir: str, names: Iterable[str]) -> Path:
        """A folder with those of the files that the result has. None of them is deleted before all are there."""
        read, path, _ = self._result((result_dir,))
        row, there = read(), []
        with contextlib.ExitStack() as together:
            for name in names:
                _, place, _ = self._result((result_dir, name))
                if self._entry(row, name) is not None:
                    together.enter_context(self._needed(place))
                    there.append(self._file(place, row, read, name))
            with self._changed:
                for place in there:
                    self._present(place)
        return path

    def field(self, wid: str, fid: str, name: str) -> Path:
        read, path = partial(self._image, wid, fid), self._place("workspaces", wid, "fields", fid, name)
        row = read()
        original = self._made_from(row, name)
        if row is None or original is None:
            return self._file(path, row, read, name)
        with self._changed:
            if self._present(path):
                return path
        # The original is fetched before the array takes its room. Else the array would hold what its original waits for.
        with self._needed(self._place("workspaces", wid, "fields", fid, original)):
            source, reader = self.field(wid, fid, original), row.files[original].get("reader")
            return self._kept(path, recorded_array(row.info, name)["bytes"], partial(rebuild_array, row.info, name, source, reader=reader))

    def field_has(self, wid: str, fid: str, name: str) -> bool:
        self._place("workspaces", wid, "fields", fid, name)
        row = self._image(wid, fid)
        return self._entry(row, name) is not None or self._made_from(row, name) is not None

    def table(self, wid: str, tid: str, name: str) -> Path:
        read = partial(self._row, tables, tables.c.storage, tid, wid)
        return self._file(self._place("workspaces", wid, "tables", tid, name), read(), read, name)

    def work(self, *parts: str) -> Path:
        """A place for files that are not a result. The previews of images are files of the cache, and make room as the others.
        Nothing else of a workspace may lie there, such as the files that were chosen for an import: it would be lost."""
        self._outside_a_transaction()
        if parts[:1] != ("workspaces",):
            return self._local.work(*parts)
        if parts[4:5] != ("previews",):
            raise NotImplementedError("cloud_files_work")
        return self._local.work("cache", *parts)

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

    def _result(self, parts: Sequence[str]) -> tuple[Callable[[], Row | None], Path, str]:
        """How the row of a result is read, where the file lies in the cache, and its name in the result."""
        found = RESULT.fullmatch(parts[0]) if parts else None
        if found is None:
            raise ValueError("invalid_storage_path")

        def read() -> Row | None:
            row = self._row(attempts, attempts.c.outputs, found["attempt"], found["workspace"])
            if row is not None and row.lab != found["lab"]:
                self._refuse(row)
            return row

        return read, self._place("runs", found["attempt"], "output", *parts[1:]), "/".join(parts[1:])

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

    # --- the cache ---

    def _file(self, path: Path, row: Row | None, read: Callable[[], Row | None], name: str) -> Path:
        entry = self._recorded(row, name)
        try:
            return self._kept(path, entry["bytes"], partial(self._fetch, entry))
        except FileNotFoundError:
            # An original that is packed gets another object, and the first one is deleted (K5-3): perhaps since the row was read, by
            # this request or by another one that asked for the same file and has told that there is none.
            newer = self._recorded(read(), name)
            return self._kept(path, newer["bytes"], partial(self._fetch, newer))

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

    def _present(self, path: Path) -> bool:
        """Whether a file is in the cache. Then it is in use from now on. Its time of change stays the same whenever it is fetched:
        a saved preview is found by that of its image."""
        if not path.is_file():
            return False
        os.utime(path, (time.time(), 0))
        return True

    def _kept(self, path: Path, size: int, make: Callable[[Path], None]) -> Path:
        """The file in the cache. When it is not there, `make` writes it, for all who ask meanwhile."""
        while True:
            with self._changed:
                if self._present(path):
                    return path
                under_way = self._making.get(path)
                if under_way is None:
                    mine = self._making[path] = Future()
                    break
            under_way.result()
        # A name of its own for each: another process that has the same folder may write the same file at the same time.
        partly = path.with_name(f"{path.name}.{secrets.token_hex(8)}.partial")
        try:
            with self._room(size):
                with self._changed:
                    self._unfinished.add(partly)
                path.parent.mkdir(parents=True, exist_ok=True)
                make(partly)
                with self._changed:
                    partly.replace(path)
                    self._present(path)
            mine.set_result(None)
            return path
        except BaseException as error:
            mine.set_exception(error)
            raise
        finally:
            with self._changed:
                del self._making[path]
                self._unfinished.discard(partly)

    @contextlib.contextmanager
    def _needed(self, path: Path) -> Iterator[None]:
        """Meanwhile a file is not deleted from the cache, however long it takes."""
        with self._changed:
            self._stay[path] += 1
        try:
            yield
        finally:
            with self._changed:
                self._stay -= Counter([path])  # Leaves none at zero.

    @contextlib.contextmanager
    def _room(self, size: int) -> Iterator[None]:
        """Waits until the files that come at the same time are together not larger than AT_ONCE. A larger one comes alone. Those
        who wait go in their turn: many small files do not pass a large one."""
        with self._turn, self._changed:
            self._changed.wait_for(lambda: not self._coming or self._coming + size <= AT_ONCE)
            self._coming += size
            self._make_room()
        try:
            yield
        finally:
            with self._changed:
                self._coming -= size
                self._changed.notify_all()

    def _make_room(self) -> None:
        """Deletes files until the others, and those that are coming, fit into the cache: those first that were not used for the
        longest time, and none that is in use."""
        now, there = time.time(), []
        for path in self._local.work("cache").rglob("*"):
            with contextlib.suppress(FileNotFoundError):
                found = path.stat()
                if S_ISREG(found.st_mode) and path not in self._unfinished:
                    there.append((max(found.st_atime, found.st_mtime), found.st_size, path))
        total = self._coming + sum(size for _, size, _ in there)
        for used, size, path in sorted(there):
            if total <= self._cache_bytes or now - used < IN_USE:
                break
            if not self._stay[path]:
                path.unlink(missing_ok=True)
                total -= size


def connect_files(store: Store, settings: Settings) -> None:
    """From here on the files of `store` are those in the object storage that the settings name. Without one they stay in the data
    folder, as the database is a file there without an address."""
    if settings.object_endpoint:
        store.files = CloudFiles(store, Objects.open(settings), settings.file_cache_bytes)
