"""The files of the Web service, which lie in object storage: what LocalFiles (files.py) is on a PC.

A file is asked for by the names that it has on a PC. The database says which object it is (`storage`, `outputs`). It is fetched when
it is asked for, compared with the size and the SHA-256 that are recorded, and stays below the data folder, in `cache/`, until others
need its room (cache.py). What several ask for at the same time is fetched once.

What is written is packed (compression.py) and sent, and its row says so only when the storage has all of it: that of an image or a
table is added after draft.publish(), and that of a finished job names its result after publish_run() (outputs.py).
"""

import contextlib
import re
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import AbstractContextManager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from functools import partial
from itertools import batched, chain
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NoReturn

from sqlalchemy import Column, Table, select
from sqlalchemy.exc import SQLAlchemyError

from ..config import Settings
from ..db import Store, attempts, fields, in_pieces, jobs, meta, replaced_fields, tables, uid, workspaces
from ..files import (
    Draft,
    LocalFiles,
    StorageError,
    StoredFileDamaged,
    delete_folder,
    unanswered,
)
from ..stored_arrays import (
    READER,
    arrays_of,
    original_of,
    rebuild_arrays,
    rebuilding,
    recorded_array,
)
from .arrivals import CloudArrivals
from .cache import AT_ONCE, Cache, Work, give_memory_back
from .compression import pack, restore, unpacked, unpacking
from .objects import (
    LINK_SECONDS,
    UUID,
    AnswerBroken,
    ObjectExists,
    Objects,
    belongs,
    incoming_key,
    run_place,
    table_key,
    workspace_prefix,
)
from .outputs import declare, is_expired, is_zip, missing, object_headers, packed_files

if TYPE_CHECKING:
    from fastapi import Response

RESULT = re.compile(rf"labs/(?P<lab>{UUID.pattern})/(?P<workspace>{UUID.pattern})/runs/(?P<attempt>{UUID.pattern})")
IMAGES = (fields, replaced_fields)  # The tables that hold images.
# The tables whose rows name the objects of a workspace, those included that lie where the browser sent them (incoming/).
STORED = tuple(table for table in meta.sorted_tables if "storage" in table.c)
SENT_AT_ONCE = 8  # files
BROUGHT_AT_ONCE = 8  # files
LARGEST_ANSWER = 30 * 1024**2  # bytes with which an answer may say how long it is: Cloud Run ends one that says more than 32 MiB


@dataclass(frozen=True)
class Row:
    """What the database says of an image, a table or a result."""
    workspace: str
    lab: str | None
    files: Mapping[str, Mapping[str, Any]]
    info: Mapping[str, Any] = field(default_factory=dict)


# What the database has said within `known()`: the rows by table, number and workspace.
_known: ContextVar[dict[tuple[str, str, str], Row | None] | None] = ContextVar("known_rows", default=None)


class CloudFiles:
    on_disk = False

    def __init__(self, store: Store, objects: Objects, cache_bytes: int):
        self._store, self._objects = store, objects
        self.arrivals = CloudArrivals(store, objects)
        self._local = LocalFiles(store)
        self._cache = Cache(self._local.work("cache"), cache_bytes)
        # Told the workspace and its laboratory when a row names an object of another one (docs/…/contracts.md §9, `lab_mismatch`).
        self.on_lab_mismatch: Callable[[str, str | None], None] = lambda workspace, lab: None

    @property
    def objects(self) -> Objects:
        return self._objects

    # --- many files for one answer ---

    @contextlib.contextmanager
    def known(self) -> Iterator[None]:
        """Within it the database is asked once for each image and each result, however many of their files are asked for."""
        if _known.get() is not None:
            yield
            return
        before = _known.set({})
        try:
            yield
        finally:
            _known.reset(before)

    def ask_ahead(self, results: Iterable[str] = (), images: Iterable[tuple[str, str]] = ()) -> None:
        """Within `known()`: what the database says of these results (by their places) and images (workspace and number), asked together."""
        kept = _known.get()
        assert kept is not None
        with self._store.read() as conn:
            def ask(table: Table, wanted: Iterable[tuple[str, str]], column: Column, *info: Column) -> list[tuple[str, str]]:
                """Gives back those that are not there."""
                new = dict.fromkeys(one for one in wanted if (table.name, one[1], one[0]) not in kept)
                kept.update({(table.name, item, wid): None for wid, item in new})
                for some in in_pieces([item for _, item in new]):
                    for found in conn.execute(select(table.c.id, table.c.workspace_id, workspaces.c.lab_id, column, *info).join(
                            workspaces, workspaces.c.id == table.c.workspace_id).where(table.c.id.in_(some))):
                        if (found[1], found[0]) in new:
                            kept[table.name, found[0], found[1]] = Row(found[1], found[2], found[3] or {}, *found[4:])
                return [(wid, item) for wid, item in new if kept[table.name, item, wid] is None]

            places = [match for place in results if (match := RESULT.fullmatch(place)) is not None]
            ask(attempts, [(match["workspace"], match["attempt"]) for match in places], attempts.c.outputs)
            left: Iterable[tuple[str, str]] = images
            for table in IMAGES:
                left = ask(table, left, table.c.storage, table.c.image_info)

    def bring(self, files: Iterable[tuple[str, str]]) -> None:
        """Files of results that are asked for next, several at a time. One that does not come is no fault yet: whoever asks for it hears why."""
        def one(place: str, name: str) -> None:
            with contextlib.suppress(OSError, ValueError, SQLAlchemyError):
                self.get(place, name)

        with ThreadPoolExecutor(BROUGHT_AT_ONCE) as threads:
            for done in [threads.submit(copy_context().run, partial(one, *file)) for file in files]:
                done.result()

    # --- what is asked for. A path that is given out keeps its file here (cache.py, Held): whoever turns it into a text keeps the path. ---

    def get(self, *parts: str) -> Path:
        read, place = self._result(parts)
        return self._file(read, place, "/".join(parts[1:]))

    def has(self, *parts: str) -> bool:
        """Whether the result has such a file. The storage is not asked."""
        return self._entry(*self._saved(parts)) is not None

    def record(self, *parts: str) -> dict[str, int | str]:
        entry = self._recorded(*self._saved(parts))
        return {"bytes": entry["bytes"], "sha256": entry["sha256"]}

    def folder(self, result_dir: str, names: Iterable[str]) -> Path:
        """A folder with those of the files that the result has. All of them stay as long as it is needed."""
        read, place = self._result((result_dir,))
        row = read()
        files = {place(name): entry for name in names if (entry := self._entry(row, name)) is not None}
        held = self._cache.hold(place(), files)
        for path, entry in files.items():
            try:
                self._cache.get(path, self._fetched(path, entry))
            except FileNotFoundError:
                self._lost(row)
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

    def send(self, *parts: str, media_type: str, filename: str) -> "Response":
        """A saved file as an answer to a request. Not a ZIP, which may hold the originals of an experiment: a browser takes it from the
        storage (link), and not through the memory of this container."""
        from fastapi import HTTPException
        from fastapi.responses import FileResponse

        if is_zip(parts[-1]):
            raise HTTPException(404, "artifact_not_found")
        path = self.get(*parts)
        found = path.stat()
        answer = FileResponse(path, media_type=media_type, filename=filename, stat_result=found)
        if found.st_size > LARGEST_ANSWER:
            del answer.headers["content-length"]
        return answer

    def sources(self, files: Iterable[tuple[str, str]]) -> list[dict[str, Any]]:
        """Where a container gets each file of a bundle (bundle.py), given by its place and its name, and what it has to be."""
        rows: dict[str, Row | None] = {}
        found = []
        for place, name in files:
            if place not in rows:
                kind = re.fullmatch(r"workspaces/([^/]+)/(fields|tables)/([^/]+)", place)
                rows[place] = (self._result((place,))[0]() if kind is None else self._image(kind[1], kind[3]) if kind[2] == "fields"
                               else self._row(tables, tables.c.storage, kind[3], kind[1]))
            entry = self._recorded(rows[place], name)
            found.append({"path": f"{place}/{name}", "url": self._objects.url("GET", entry["key"]),
                          **{what: entry[what] for what in ("codec", "bytes", "sha256", "reader") if what in entry}})
        return found

    def destinations(self, outputs: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
        """Where a container sends each file that it has declared (outputs.py), and what it has to say of it."""
        return [{"path": name, "url": self._objects.url("PUT", entry["key"], headers=object_headers(name)),
                 "headers": {"if-none-match": "*", **object_headers(name)}} for name, entry in outputs.items()]

    def lacks(self, outputs: Mapping[str, Mapping[str, Any]]) -> bool:
        """Whether the storage has not all of what an attempt declared."""
        return bool(missing(self._objects, outputs))

    def link(self, *parts: str) -> dict[str, Any]:
        """An address from which a browser takes a saved file as it is kept, and when it ends (seconds since 1970)."""
        entry, ends = self._recorded(*self._saved(parts)), int(time.time()) + LINK_SECONDS
        return {"url": self._objects.url("GET", entry["key"]), "expires": ends}

    def expired(self, result_dir: str) -> bool:
        found = self._attempt(result_dir)
        with self._store.read() as conn:
            made = conn.execute(select(jobs.c.kind, attempts.c.created).join(jobs, jobs.c.id == attempts.c.job_id).where(
                attempts.c.id == found["attempt"], attempts.c.workspace_id == found["workspace"])).one_or_none()
            return made is not None and is_expired(made.kind, made.created, self._store.now(conn))

    # --- what is written ---

    @contextlib.contextmanager
    def draft(self, wid: str, kind: Literal["fields", "tables"], item: str,
              received: Mapping[str, str] | None = None) -> Iterator[Draft]:
        """A folder of this container for the files of a new image or table. publish() sends them; after keep() they are in the cache.
        `received` says in which objects the originals of an image have come already (incoming/): they stay there until a container
        packs them, and nothing is sent. However the block ends, nothing is deleted from the storage. What no row names is swept up
        later, and the files of a row that may be saved are there."""
        from fastapi import HTTPException

        self._outside_a_transaction()
        place = self._local._folder("cache", "workspaces", wid, kind, item)
        with self._scratch() as folder:
            try:
                yield _Draft(folder, partial(self._publish, wid, kind, item, received), partial(self._take, place))
            except Exception as error:
                if not unanswered(error) and self._deleted(wid):
                    raise HTTPException(404, "workspace_not_found") from None
                raise

    def publish_run(self, job: Mapping, output: Path) -> str:
        """Send the finished `output` of a job's attempt (its `lease`), and return the place to record (`result_dir`). Nobody sees
        anything of it before that is recorded. `output` stays with whoever made it."""
        self._outside_a_transaction()
        with self._scratch() as folder:
            ready = packed_files(job["kind"], job.get("stage"), output, folder)
            with self._store.transaction() as conn:
                outputs = declare(conn, self._store, job, job["lease"], [{"path": name, **record} for name, (_, record) in ready.items()])
            self._send({name: path for name, (path, _) in ready.items()}, outputs)
        return run_place(self._laboratory(job["workspace_id"]), job["workspace_id"], job["lease"])

    def delete_workspace(self, wid: str, runs: Sequence[str], legacy: Sequence[str] = ()) -> int:
        """Delete all objects of a workspace, and return how many there were: before its rows, which say what lies under incoming/.
        ValueError("objects_left") where the storage keeps some: then it is to be asked again. There is no `legacy` place here."""
        self._outside_a_transaction()
        here = [self._local._folder("cache", *names) for names in (("workspaces", wid), *(("runs", run) for run in runs))]
        lab = self._laboratory(wid)
        prefix, deleted, left = workspace_prefix(lab, wid), 0, 0
        rows: list[Mapping[str, Mapping[str, Any]]] = []
        with self._store.read() as conn:
            for table in STORED:
                rows += conn.execute(select(table.c.storage).where(
                    table.c.workspace_id == wid, table.c.storage.is_not(None)).order_by(table.c.id)).scalars()
        named = {entry["key"] for row in rows for entry in row.values()}
        if not all(belongs(key, lab, wid) for key in named):
            self._refuse(Row(wid, lab, {}))
        sent = sorted(key for key in named if not key.startswith(prefix))
        for some in batched(chain((key for key, _, _ in self._objects.list(prefix)), sent), 1000):
            kept = len(self._objects.delete(some))
            deleted, left = deleted + len(some) - kept, left + kept
        for folder in here:
            self._cache.forget(folder)
        for run in runs:
            delete_folder(self._local._folder("runs", run))
        if left:
            raise ValueError("objects_left")
        return deleted

    def _publish(self, wid: str, kind: str, item: str, received: Mapping[str, str] | None, folder: Path) -> dict[str, Any]:
        """Send the files of a draft, and return what its row holds of them (`storage`)."""
        self._outside_a_transaction()
        lab, names = self._laboratory(wid), sorted(path.name for path in folder.iterdir())
        if kind == "tables":
            with self._scratch() as packed:
                storage = {name: {"key": table_key(lab, wid, item, name), **pack(folder / name, packed / name)} for name in names}
                self._send({name: packed / name for name in names}, storage)
            return storage
        # The arrays beside the originals are made again when they are asked for, by the reader that has made them now (stored_arrays.py).
        originals = [name for name in names if name.endswith(".tif")]
        if received is not None and (sorted(received) != originals or not all(belongs(key, lab, wid) for key in received.values())):
            raise ValueError("received_files_mismatch")
        keys = received or {name: incoming_key(lab, item, name) for name in originals}
        storage = {name: {"key": keys[name], "reader": READER, **unpacked(folder / name)} for name in originals}
        if received is None:
            self._send({name: folder / name for name in originals}, storage)
        return storage

    def _send(self, files: Mapping[str, Path], storage: Mapping[str, Mapping[str, Any]]) -> None:
        """Send files to the objects that `storage` says, and see that all of them have come."""
        def put(name: str) -> None:
            headers = object_headers(name)
            with contextlib.suppress(ObjectExists):  # It has come before, and the answer was lost. Its size is compared below.
                self._objects.put(storage[name]["key"], files[name], content_type=headers["content-type"],
                                  disposition=headers.get("content-disposition"))

        with ThreadPoolExecutor(SENT_AT_ONCE) as threads:
            try:
                for one in as_completed([threads.submit(put, name) for name in files]):
                    one.result()
            finally:
                threads.shutdown(wait=False, cancel_futures=True)  # After a fault nothing more is begun.
        if missing(self._objects, storage):
            raise StorageError("output_missing")

    def _take(self, place: Path, folder: Path) -> None:
        """The files of a draft go into the cache: the screen asks for the image next. Its row is saved by now, so that a file which
        cannot be moved is no fault of the request."""
        with contextlib.suppress(OSError):
            self._cache.take({place / path.name: path for path in folder.iterdir()})

    @contextlib.contextmanager
    def _scratch(self) -> Iterator[Path]:
        """A folder of this container that is gone after the block."""
        folder = self._local.work("tmp", f"files-{uid()}")
        folder.mkdir(parents=True)
        try:
            yield folder
        finally:
            delete_folder(folder)

    # --- what the database says ---

    def _laboratory(self, wid: str) -> str:
        """Whose the workspace is. Without one, or without a row, no name of an object can be made (objects.py)."""
        row = self._store.one(workspaces, id=wid)
        return "" if row is None else row["lab_id"] or ""

    def _deleted(self, wid: str) -> bool:
        """Whether the workspace is known to be gone."""
        from fastapi import HTTPException

        with contextlib.suppress(HTTPException, SQLAlchemyError):
            return not self._store.workspace_is_live(self._store.one(workspaces, id=wid))
        return False

    def _outside_a_transaction(self) -> None:
        if self._store.writing():
            raise RuntimeError("stored_file_inside_transaction")

    def _place(self, *parts: str) -> Path:
        """Where a file lies in the cache: under the names of a PC. ValueError for a name that leads elsewhere."""
        self._outside_a_transaction()
        return self._local._path("cache", *parts)

    def _attempt(self, result_dir: str) -> re.Match[str]:
        """The numbers in the place of a result."""
        self._outside_a_transaction()
        found = RESULT.fullmatch(result_dir)
        if found is None:
            raise ValueError("invalid_storage_path")
        return found

    def _result(self, parts: Sequence[str]) -> tuple[Callable[[], Row | None], Callable[..., Path]]:
        """How the row of a result is read, and where its files lie in the cache."""
        found = self._attempt(parts[0] if parts else "")

        def read() -> Row | None:
            row = self._row(attempts, attempts.c.outputs, found["attempt"], found["workspace"])
            if row is not None and row.lab != found["lab"]:
                self._refuse(row)
            return row

        return read, partial(self._place, "runs", found["attempt"], "output")

    def _saved(self, parts: Sequence[str]) -> tuple[Row | None, str]:
        """The row of a result, and the name of a file in it, which leads nowhere else."""
        read, place = self._result(parts)
        place(*parts[1:])
        return read(), "/".join(parts[1:])

    def _image(self, wid: str, fid: str) -> Row | None:
        return next(filter(None, (self._row(table, table.c.storage, fid, wid, table.c.image_info) for table in IMAGES)), None)

    def _row(self, table: Table, column: Column, item: str, wid: str, *info: Column) -> Row | None:
        kept, key = _known.get(), (table.name, item, wid)
        if kept is not None and key in kept:
            return kept[key]
        with self._store.read() as conn:
            found = conn.execute(select(workspaces.c.lab_id, column, *info).join(workspaces, workspaces.c.id == table.c.workspace_id)
                                 .where(table.c.id == item, table.c.workspace_id == wid)).one_or_none()
        row = None if found is None else Row(wid, found[0], found[1] or {}, *found[2:])
        if kept is not None:
            kept[key] = row
        return row

    @staticmethod
    def _anew(read: Callable[[], Row | None]) -> Row | None:
        """What the database says now, whatever it said within `known()`."""
        _known.set(None)
        return read()

    def _refuse(self, row: Row) -> None:
        self.on_lab_mismatch(row.workspace, row.lab)
        raise StoredFileDamaged("lab_mismatch")

    def _lost(self, row: Row | None) -> NoReturn:
        """The storage has no object that the row names. That is no answer about the image or the result, unless they are being deleted."""
        if row is None or self._deleted(row.workspace):
            raise FileNotFoundError("stored_file_missing") from None
        raise StoredFileDamaged from None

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
            row = copy_context().run(self._anew, read)
            works = self._works(row, place, name)
            try:
                return self._cache.get(path, *works)
            except FileNotFoundError:
                self._lost(row)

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
                Work({path: recorded_array(info, one)["bytes"] for path, one in names.items()}, partial(rebuilding, info, original, source), make)]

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


class _Draft(Draft):
    """`send` gives what the row holds of the files in the folder, and `take` has them once the row is saved."""

    def __init__(self, folder: Path, send: Callable[[Path], dict[str, Any]], take: Callable[[Path], None]):
        super().__init__(folder)
        self._send, self._take = send, take

    def publish(self) -> dict[str, Any]:
        return self._send(self.folder)

    def keep(self) -> None:
        super().keep()
        self._take(self.folder)


def connect_files(store: Store, settings: Settings) -> None:
    """From here on the files of `store` are those in the object storage that the settings name. Without one they stay in the data
    folder, as the database is a file there without an address."""
    if settings.object_endpoint:
        give_memory_back()
        store.files = CloudFiles(store, Objects.open(settings), settings.file_cache_bytes)
