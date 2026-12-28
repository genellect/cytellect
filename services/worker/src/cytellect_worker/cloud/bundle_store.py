"""The Store of a container that has nothing but the bundle of one job: the same reads as on a PC, of what the bundle holds.

What the bundle neither holds nor names as absent ends the job (`bundle_incomplete`): on a PC it might be there, and the result would be
another one. That stays noted in `missing`, for a job goes on with its other images when one cannot be read.
"""

import threading
import urllib.error
import urllib.request
from collections.abc import Iterable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import nullcontext
from http.client import HTTPException
from pathlib import Path, PurePosixPath
from typing import Any

from cytellect_analysis.steps import step_done
from cytellect_api.cloud.compression import restore
from cytellect_api.config import Settings
from cytellect_api.db import Store, fields, jobs, replaced_fields
from cytellect_api.files import LocalFiles, StorageError, StoredFileDamaged
from cytellect_api.stored_arrays import READER, arrays_of, original_of, rebuild_arrays
from sqlalchemy import Table

FOLDER = "bundle"  # In the folder of the container's database: the files, by the names that they have on a PC.
AT_ONCE = 8
PIECE = 1024**2
WAITS = (1.0, 2.0, 4.0)  # until a file is asked for again
ANSWER_SECONDS = 60.0
ANOTHER_TIME = (403, 408, 429)  # Refusals that say nothing of the file. The first is that of an address whose time is over.
# The lists of rows that jobs ask for: what else was calculated from a result, and the figures of a workspace.
LISTS = ({"revision_id", "kind", "state"}, {"workspace_id", "kind", "state"})


class AddressRefused(StorageError):
    """Asked for once more with the same address it would be refused again. The job gets another one with its next attempt."""


def _pieces(url: str) -> Iterator[bytes]:
    """A file in pieces. StorageError where it does not come, or not to its end, whose text says nothing of the address: urllib's own
    errors hold it. ValueError("bundle_file_damaged") where the storage has no such file, or takes the request for a wrong one."""
    try:
        with urllib.request.urlopen(url, timeout=ANSWER_SECONDS) as answer:
            length, read = answer.headers.get("Content-Length"), 0
            while piece := answer.read(PIECE):
                read += len(piece)
                step_done()
                yield piece
            if length is not None and read != int(length):  # read() says nothing of an answer that broke off.
                raise StorageError("bundle_file")
    except urllib.error.HTTPError as error:
        if error.code < 500 and error.code not in ANOTHER_TIME:
            raise ValueError("bundle_file_damaged") from None
        raise (AddressRefused if error.code == 403 else StorageError)("bundle_file") from None
    except (OSError, HTTPException):
        raise StorageError("bundle_file") from None


def fetch(file: Mapping[str, Any], target: Path, stopped: threading.Event | None = None) -> None:
    """Write a file of the bundle, unpacked and compared with what is recorded of it. One that is there already, from the job before, is
    compared as well. StorageError once it was asked for in vain, or `stopped` is set meanwhile. An error of writing it, as on a full
    disk, is none of the storage and stays as it is."""
    stopped = stopped or threading.Event()
    record = {"codec": "none", **{name: file[name] for name in ("codec", "bytes", "sha256") if name in file}}
    partial = target.with_name(f"{target.name}.partial")
    if target.is_file():
        try:
            restore([target.read_bytes()] if record["bytes"] < PIECE else _pieces(target.as_uri()), {**record, "codec": "none"}, partial)
            partial.replace(target)
            return
        except (StoredFileDamaged, StorageError):
            target.unlink()
    target.parent.mkdir(parents=True, exist_ok=True)
    for wait in (*WAITS, None):
        step_done()  # The storage may take a minute to not answer: the job does not hang meanwhile.
        try:
            restore(_pieces(file["url"]), record, partial)
            partial.replace(target)
            return
        except StoredFileDamaged:
            raise ValueError("bundle_file_damaged") from None
        except StorageError as error:
            if wait is None or isinstance(error, AddressRefused) or stopped.wait(wait):
                raise


def place_of(root: Path, *parts: str) -> Path:
    """Where a file lies. ValueError for a name that leads elsewhere."""
    path = PurePosixPath(*parts)
    if not parts or not all(parts) or path.is_absolute() or ".." in path.parts:
        raise ValueError("invalid_storage_path")
    return root.joinpath(FOLDER, *path.parts)


class BundleFiles:
    """The files of the bundle, asked for as on a PC (cytellect_api.files). Nothing is written here but by the job's own attempt."""

    on_disk = False

    def __init__(self, store: "BundleStore", bundle: Mapping[str, Any]):
        self._store, self._local = store, LocalFiles(store)
        self._files = {file["path"]: file for file in bundle["files"]}
        self._absent = {*bundle["absent_files"]}

    def fetch_all(self) -> None:
        """The first file that does not come ends it: the others are not asked for any more."""
        stopped = threading.Event()
        with ThreadPoolExecutor(AT_ONCE) as threads:
            try:
                for done in as_completed([threads.submit(fetch, file, place_of(self._store.root, path), stopped) for path, file in self._files.items()]):
                    done.result()
            except BaseException:
                stopped.set()
                threads.shutdown(wait=False, cancel_futures=True)
                raise

    def _known(self, *parts: str) -> bool:
        """Whether there is such a file. One of which the bundle says nothing ends the job."""
        path = "/".join(parts)
        place_of(self._store.root, *parts)
        if path in self._files:
            return True
        if path in self._absent:
            return False
        raise self._store.incomplete(path)

    def has(self, *parts: str) -> bool:
        return self._known(*parts)

    def get(self, *parts: str) -> Path:
        if not self._known(*parts):
            raise FileNotFoundError("stored_file_missing")
        return place_of(self._store.root, *parts)

    def record(self, *parts: str) -> dict[str, int | str]:
        self.get(*parts)
        file = self._files["/".join(parts)]
        return {"bytes": file["bytes"], "sha256": file["sha256"]}

    def folder(self, result_dir: str, names: Iterable[str]) -> Path:
        for name in names:
            self._known(result_dir, name)
        return place_of(self._store.root, result_dir)

    def _image(self, wid: str, fid: str, name: str) -> tuple[Mapping[str, Any], str | None]:
        """What is known of an image, and the file from which an array of it is made: None where it is kept as it is."""
        row = self._store.field(fid)
        info = row["image_info"] or {} if row is not None and row["workspace_id"] == wid else {}
        original = None if "/".join(("workspaces", wid, "fields", fid, name)) in self._files else original_of(info, name)
        return info, original

    def field_has(self, wid: str, fid: str, name: str) -> bool:
        _, original = self._image(wid, fid, name)
        return self._known("workspaces", wid, "fields", fid, original or name)

    def field(self, wid: str, fid: str, name: str) -> Path:
        info, original = self._image(wid, fid, name)
        if original is None:
            return self.get("workspaces", wid, "fields", fid, name)
        source = self.get("workspaces", wid, "fields", fid, original)
        made = place_of(self._store.root, "arrays", wid, fid)
        made.mkdir(parents=True, exist_ok=True)
        if (made / name) not in self._store.made:
            # All arrays of a file at once: it is read as a whole.
            targets = {one: made / one for one in arrays_of(info, original)}
            rebuild_arrays(info, original, source, targets, self._files[f"workspaces/{wid}/fields/{fid}/{original}"].get("reader", READER))
            self._store.made.update(targets.values())
        return made / name

    def table(self, wid: str, tid: str, name: str) -> Path:
        return self.get("workspaces", wid, "tables", tid, name)

    def taking(self, memory: int | None) -> nullcontext[None]:
        return nullcontext()

    def work(self, *parts: str) -> Path:
        return self._local.work(*parts)


class BundleStore(Store):
    """A Store whose rows run_bundle() has put into its database (run.py). The watchdogs of the job read its lease there."""

    def __init__(self, settings: Settings, bundle: Mapping[str, Any]):
        super().__init__(settings.data_dir, database_url=settings.database_url, workspace_retention_mode=settings.workspace_retention_mode)
        self.missing: list[str] = []
        self.made: set[Path] = set()  # Arrays that were made for this job, and compared with what is recorded.
        self._absent = {tuple(row) for row in bundle["absent_rows"]}
        self.files = BundleFiles(self, bundle)  # type: ignore[assignment]

    def incomplete(self, what: str) -> ValueError:
        self.missing.append(what)
        return ValueError("bundle_incomplete")

    def one(self, table: Table, **filters: Any) -> Any:
        found = super().one(table, **filters)
        if found is None and (table.name, filters.get("id")) not in self._absent:
            raise self.incomplete(table.name)
        return found

    def field(self, fid: str) -> Any:
        return super().one(fields, id=fid) or self.one(replaced_fields, id=fid)

    def rows(self, table: Table, **filters: Any) -> Any:
        if table is not jobs or {*filters} not in LISTS:
            raise self.incomplete(f"{table.name}: {', '.join(sorted(filters))}")
        return super().rows(table, **filters)
