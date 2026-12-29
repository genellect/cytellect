"""What a container that reads an import asks of the service (docs/drafts/cloud-migration/units-web.md, W13-3, and contracts.md, section 6.4).

The container opens the files and has no database. What the reading of an import does in the database (import_book.py) is done here, for
one request at a time: which files are to be read and where they are, an image as soon as it was read, the progress, and the end of a
reading. An answer can be lost, and then the same is asked again: it changes nothing the second time.

An image has its files in the storage before its row is written. Whatever ends between the two leaves objects that no row names.
"""

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from sqlalchemy import func, select, update

from ..db import Store, attempts, fields, imports, jobs, replaced_fields, workspaces
from ..files import StoredFileDamaged
from ..import_book import Book, GivenBack
from ..stored_arrays import kept_files
from . import job_queue
from .objects import UUID, belongs, field_key
from .outputs import missing

# What this service and its containers say to each other here. With every change that one of the two would not understand it is another
# number: for some minutes of a release one of them is older. A container with another one gets no import (job_queue.put_off).
VERSION = 1
LARGEST_READING = 30 * 1024**2  # bytes of a request: Cloud Run takes 32 MiB
MOST_ADDRESSES = 100  # in one answer
MOST_IMAGE_BYTES = 4 * 1024**3  # of the files of one image as they are kept. The reading has less memory than that
SHA256 = re.compile(r"[0-9a-f]{64}")
type Files = Sequence[Mapping[str, Any]]


def _records(files: Any) -> Files:
    """The files of an image as a container tells them. ValueError for anything else."""
    wanted = {"path": str, "bytes": int, "sha256": str, "stored_bytes": int}
    if not isinstance(files, list) or not files or not all(
            isinstance(file, dict) and all(type(file.get(name)) is kind for name, kind in wanted.items())
            and min(file["bytes"], file["stored_bytes"]) >= 0 and SHA256.fullmatch(file["sha256"]) for file in files):
        raise ValueError("output_not_allowed")
    if len({file["path"] for file in files}) != len(files) or sum(file["stored_bytes"] for file in files) > MOST_IMAGE_BYTES:
        raise ValueError("output_not_allowed")
    return files


def _entries(lab: str, wid: str, fid: str, attempt: str, names: Mapping[str, str], files: Files) -> dict[str, dict[str, Any]]:
    """The objects of the files of an image, in the form of `fields.storage`. `names`: what the object of each is called after."""
    if {file["path"] for file in files} != names.keys():
        raise ValueError("output_not_allowed")
    return {file["path"]: {"key": field_key(lab, wid, fid, attempt, names[file["path"]]), "codec": "cyz",
                           **{what: file[what] for what in ("sha256", "bytes", "stored_bytes")}} for file in files}


class SentFiles:
    """The files of an import in the object storage (import_book.ImageFiles)."""

    def __init__(self, store: Store, job: Mapping[str, Any], found: Iterable[Mapping[str, Any]] = ()):
        self._store, self._job = store, job
        self._sent = {one["id"]: one for one in found}  # What the container says of the images that it has read, by their numbers.

    def arrived(self, record: Mapping[str, Any]) -> set[int]:
        return {number for number, file in enumerate(record["files"]) if entry_of(record, number, file)}

    def there(self, row: Mapping[str, Any]) -> bool:
        return bool(row["storage"])

    def put(self, row: Mapping[str, Any]) -> dict[str, Any]:
        """The container has sent them. An image that comes back has those that it had. ValueError("output_missing") where the storage has
        not all of them."""
        if (before := self.storage_of(row["id"])) is not None:
            return {"storage": before}
        found = self._sent[row["id"]]
        info, files, attempt = row["image_info"], _records(found.get("files")), found.get("attempt")
        with self._store.read() as conn:  # It may have been read by another container, whose time was over (`carried`).
            ours = conn.execute(select(attempts.c.id).where(attempts.c.id == attempt, attempts.c.job_id == self._job["id"])).first()
        if ours is None:
            raise ValueError("output_not_allowed")
        storage = _entries(self._job["lab_id"], row["workspace_id"], row["id"], ours.id, kept_files(info), files)
        said = {**{f"{slot}.tif": one for slot, one in info["inputs"].items()},
                **{f"{kind}-{colour}.npy": one for kind, name in (("channel", "channel_arrays"), ("outline", "outline_arrays"))
                   for colour, one in (info.get(name) or {}).items()}}
        if any(storage[name][what] != one[what] for name, one in said.items() for what in ("sha256", "bytes")):
            raise ValueError("output_not_allowed")  # The image says other files than those that were sent.
        if missing(self._store.files.objects, storage):  # type: ignore[attr-defined]
            raise ValueError("output_missing")
        return {"storage": storage}

    def storage_of(self, fid: str) -> dict[str, Any] | None:
        """The files of an image that was there before, or is there already."""
        with self._store.read() as conn:
            for table in (fields, replaced_fields):
                found = conn.execute(select(table.c.storage).where(table.c.id == fid, table.c.workspace_id == self._job["workspace_id"])).scalar()
                if found:
                    return found
        return None

    def settled(self, fid: str) -> None:
        """Its row names its objects."""

    def drop(self, fid: str) -> None:
        """They stay until the workspace is deleted: what is kept cannot be deleted for some days, and the image may be wanted again."""


def entry_of(record: Mapping[str, Any], number: int, file: Mapping[str, Any]) -> dict[str, Any] | None:
    """The object of a chosen file, once it has come. That of a copy that was sent before is none."""
    entry = (record["storage"] or {}).get(str(number))
    return entry if entry and entry.get("copy", 0) == file.get("copy", 0) else None


class CloudBook(Book):
    """That of one request. `whole`: with all images of the workspace, which only the beginning and the end of a reading need. `back`: the
    one of them that an image comes back as."""

    def __init__(self, store: Store, job: Mapping[str, Any], found: Sequence[Mapping[str, Any]] = (), *, whole: bool = True, back: str | None = None,
                 number: int = 0, seconds: float | None = None):
        self._whole, self._back_as, self._number, self._seconds = whole, back, number, seconds
        super().__init__(store, job, SentFiles(store, job, found))

    def load(self) -> None:
        if self._whole:
            return super().load()
        self.record, self.rows, self.former = {"id": self.job["revision_id"], "workspace_id": self.job["workspace_id"]}, [], {}
        with self.store.read() as conn:
            for row in conn.execute(select(replaced_fields).where(
                    replaced_fields.c.id == self._back_as, replaced_fields.c.workspace_id == self.job["workspace_id"])).mappings():
                self.former[row["id"]] = dict(row)

    def ended(self, conn, more: bool, over: bool) -> None:
        """The answer stands with the attempt, for when it is lost. What an earlier container left is used up. With the last end the job
        is over, and paid for, in the same transaction."""
        attempt = attempts.c.id == self.job["lease"]
        worker = conn.execute(select(attempts.c.worker).where(attempt)).scalar() or {}
        conn.execute(update(attempts).where(attempt).values(worker={**worker, "end": {"number": self._number, "more": more}}))
        payload = conn.execute(select(jobs.c.payload).where(jobs.c.id == self.job["id"])).scalar_one()
        conn.execute(update(jobs).where(jobs.c.id == self.job["id"]).values(payload={name: value for name, value in payload.items() if name not in ("carried", "pauses")}))
        if over and not job_queue.finish(self.store, conn, self.job["id"], self.job["lease"], self.job["stage"], result_dir=None, error=None, outcome=None,
                                         seconds=self._seconds, now=self.store.now(conn)):
            raise GivenBack

    def note_hashes(self, hashes: Iterable[Mapping[str, Any]]) -> None:
        """What the first container that read a file found in it. Not of one that was sent anew meanwhile."""
        with self.store.transaction() as conn:
            self._leased(conn)
            record = conn.execute(select(imports.c.files, imports.c.storage).where(imports.c.id == self.record["id"])).mappings().one()
            storage = dict(record["storage"] or {})
            for one in hashes:
                if not 0 <= one["number"] < len(record["files"]) or not SHA256.fullmatch(one["sha256"]):
                    raise ValueError("invalid_request_parameters")
                entry = entry_of(record, one["number"], record["files"][one["number"]])
                if entry is not None and entry["sha256"] is None and entry.get("copy", 0) == one["copy"]:
                    storage[str(one["number"])] = {**entry, "sha256": one["sha256"]}
            conn.execute(update(imports).where(imports.c.id == self.record["id"]).values(storage=storage))


def _checked(store: Store, job: Mapping[str, Any], found: Sequence[Mapping[str, Any]]) -> None:
    """The numbers of images come from the container. ValueError where one is no number, or that of an image of another workspace."""
    ids = [one.get("id") for one in found]
    if not all(isinstance(fid, str) and UUID.fullmatch(fid) for fid in ids):
        raise ValueError("output_not_allowed")
    with store.read() as conn:
        for table in (fields, replaced_fields):
            for start in range(0, len(ids), 500):
                if conn.execute(select(table.c.id).where(table.c.id.in_(ids[start:start + 500]), table.c.workspace_id != job["workspace_id"]).limit(1)).first():
                    raise ValueError("output_not_allowed")


def destinations(store: Store, job: Mapping[str, Any], attempt: str, about: Any, files: Any) -> dict[str, Any]:
    """Where the files of an image go, before it is told of. None for an image that has its files already."""
    if not isinstance(about, dict) or not isinstance(about.get("channels"), list) or not all(isinstance(one, str) for one in about["channels"]):
        raise ValueError("output_not_allowed")
    _checked(store, job, [about])
    with store.read() as conn:
        workspace = conn.execute(select(workspaces).where(workspaces.c.id == job["workspace_id"])).mappings().first()
    if workspace is None or not store.workspace_is_live(workspace):
        from fastapi import HTTPException

        raise HTTPException(404, "workspace_not_found")
    if SentFiles(store, job).storage_of(about["id"]) is not None:
        return {}
    files = _records(files)
    known = {"ome.tif": "ome.tif", **{f"{kind}-{colour}.npy": f"{name}{place}.npy" for kind, name in (("channel", "array"), ("outline", "outline"))
                                      for place, colour in enumerate(about["channels"])}}
    named = {file["path"]: known[file["path"]] for file in files if file["path"] in known}
    return _entries(job["lab_id"], job["workspace_id"], about["id"], attempt, named, files)


def read(store: Store, job: Mapping[str, Any], asked: Mapping[str, Any]) -> dict[str, Any]:
    """The answer to one of the four requests. GivenBack where nobody wants the import any more or another container has it, ValueError
    for a request that is none."""
    what, given = next(iter(asked.items())) if len(asked) == 1 else ("", None)
    if what == "addresses" and isinstance(given, list):
        return {"files": _addresses(store, job, given)}
    if not isinstance(given, dict):
        raise ValueError("invalid_request_parameters")
    if what == "ask":
        if store.one(imports, id=job["revision_id"]) is None:
            raise GivenBack
        book = CloudBook(store, job)
        answer = {"base": book.base(), "carried": job["payload"].get("carried")}
        return {**answer, "request": book.request(given["ready"], given["made"])} if "ready" in given else answer
    if what == "news":
        return {"now": _news(store, job, given)}
    if what == "end":
        with store.read() as conn:
            worker = conn.execute(select(attempts.c.worker).where(attempts.c.id == job["lease"])).scalar() or {}
        if (before := worker.get("end")) and before["number"] == given["number"]:
            return {"more": before["more"]}
        _checked(store, job, [*given["came"], *({"id": fid} for fid in given["made"].values())])
        return {"more": CloudBook(store, job, given["came"], number=given["number"], seconds=given.get("seconds")).finish(given)}
    raise ValueError("invalid_request_parameters")


def _news(store: Store, job: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    found, progress = given.get("field"), given.get("progress") or {}
    book = CloudBook(store, job, [found] if found else (), whole=False, back=found["back"] if found else None)
    if given.get("hashes"):
        book.note_hashes(given["hashes"])
    if found:
        _checked(store, job, [found])
        book.add(found, progress["read"], progress.get("now"))
    values = {name: given[name] for name in ("found", "seen") if given.get(name) is not None}
    if values or progress and not found:
        book.save(progress.get("read"), progress.get("now"), **values)
    now = book.changes()
    if now is None:
        raise GivenBack
    return now


def _addresses(store: Store, job: Mapping[str, Any], numbers: Sequence[Any]) -> list[dict[str, Any]]:
    """Where the container gets chosen files. One that was taken out or sent anew meanwhile is left out: it asks again what is to be read."""
    if len(numbers) > MOST_ADDRESSES or not all(type(number) is int and number >= 0 for number in numbers):
        raise ValueError("invalid_request_parameters")
    record = store.one(imports, id=job["revision_id"])
    if record is None:
        raise GivenBack
    found = []
    for number in numbers:
        entry = entry_of(record, number, record["files"][number]) if number < len(record["files"]) and number not in record["choices"].get("out", ()) else None
        if entry is None:
            continue
        if not belongs(entry["key"], job["lab_id"], job["workspace_id"]):
            raise StoredFileDamaged("lab_mismatch")
        found.append({"number": number, "copy": entry.get("copy", 0), "url": store.files.objects.url("GET", entry["key"]),  # type: ignore[attr-defined]
                      **{name: entry[name] for name in ("codec", "bytes", "sha256")}})
    return found


def summary(store: Store, job: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, int]]:
    """An import that was read, in numbers for the log: its images, the bytes that were chosen, and how often each reason stands there for
    which files gave no image."""
    with store.read() as conn:
        images = conn.execute(select(func.count()).where(fields.c.import_id == job["revision_id"])).scalar_one()
        record = conn.execute(select(imports.c.progress, imports.c.found).where(imports.c.id == job["revision_id"])).one()
    return {"count": images, "bytes": record.progress.get("bytes")}, dict(sorted(Counter(one["why"] for one in record.found.get("without", ())).items()))
