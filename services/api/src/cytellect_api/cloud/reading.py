"""What a container that reads an import asks of the service (docs/drafts/cloud-migration/units-web.md, W13-3, and contracts.md, section 6.4).

The container opens the files, decides what becomes of the images (import_book.Book, with what it is told here), and has no database. What
is written there is written here, for one request at a time: an image as soon as it was read, the progress, and the end of a reading.
An answer can be lost, and then the same is asked again: it changes nothing the second time.

An image has its files in the storage before any row speaks of it. One that takes the place of another waits in a table of its own until the
end, which then only moves rows: whichever container comes to it, nothing is read or sent again, and nobody waits for the storage
while the database is held. An import can have tens of thousands of images: they are told in pages, and of each no more than is needed.
"""

import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from itertools import batched
from typing import Any

from sqlalchemy import delete, func, select, update

from ..channel_assignments import assignments_at
from ..db import (
    FIELD_ORDER,
    Store,
    attempts,
    fields,
    imports,
    in_pieces,
    jobs,
    replaced_fields,
    waiting_fields,
    workspaces,
)
from ..files import StoredFileDamaged
from ..import_book import Book, GivenBack, with_facts, written
from ..stored_arrays import kept_files
from . import job_queue, originals
from .arrivals import all_copies, content_in, entries_of, note
from .objects import UUID, belongs, field_key
from .outputs import missing

# What this service and its containers say to each other here. With every change that one of the two would not understand it is another
# number: for some minutes of a release one of them is older. A container with another one gets no import (job_queue.put_off).
VERSION = 1
LARGEST_READING = 30 * 1024**2  # bytes of a request: Cloud Run takes 32 MiB
MOST_ADDRESSES = 100  # in one answer
PAGE = 500  # images in one answer
MOST_IMAGE_BYTES = 4 * 1024**3  # of the files of one image as they are kept. The reading has less memory than that
SHA256 = re.compile(r"[0-9a-f]{64}")
OWN = tuple(column.name for column in fields.columns)
COPIED = tuple(name for name in OWN if name != "position")
HELD = tuple(name for name in OWN if name != "storage")
# Of an image, what decides about it, and what is said of others by it.
OF_THE_READING = ("kind", "inputs", "channels", "reading")
OF_THE_PIXELS = ("shape", "channel_arrays", "outline_arrays")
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


def _objects_of(lab: str, wid: str, fid: str, attempt: str, names: Mapping[str, str], files: Files) -> dict[str, dict[str, Any]]:
    """The objects of the files of an image, in the form of `fields.storage`. `names`: what the object of each is called after."""
    if {file["path"] for file in files} != names.keys():
        raise ValueError("output_not_allowed")
    return {file["path"]: {"key": field_key(lab, wid, fid, attempt, names[file["path"]]), "codec": "cyz",
                           **{what: file[what] for what in ("sha256", "bytes", "stored_bytes")}} for file in files}


def storage_of(store: Store, job: Mapping[str, Any], fid: str) -> dict[str, Any] | None:
    """The files of an image that was there before, or is there already."""
    with store.read() as conn:
        for table in (fields, replaced_fields):
            found = conn.execute(select(table.c.storage).where(table.c.id == fid, table.c.workspace_id == job["workspace_id"])).scalar()
            if found:
                return found
    return None


class SentFiles:
    """The files of an image that a container has read, in the object storage (import_book.ImageFiles)."""

    def __init__(self, store: Store, job: Mapping[str, Any], files: Any = None):
        self._store, self._job, self._files = store, job, files

    def arrived(self, record: Mapping[str, Any]) -> set[int]:
        raise NotImplementedError  # the container knows it (_record)

    def there(self, row: Mapping[str, Any]) -> bool:
        return True

    def put(self, row: Mapping[str, Any]) -> dict[str, Any]:
        """The container has sent them. An image that comes back has those that it had. ValueError("output_missing") where the storage has
        not all of them."""
        if (before := storage_of(self._store, self._job, row["id"])) is not None:
            return {"storage": before}
        info = row["image_info"]
        storage = _objects_of(self._job["lab_id"], row["workspace_id"], row["id"], self._job["lease"], kept_files(info), _records(self._files))
        said = {**{f"{slot}.tif": one for slot, one in info["inputs"].items()},
                **{f"{kind}-{colour}.npy": one for kind, name in (("channel", "channel_arrays"), ("outline", "outline_arrays"))
                   for colour, one in (info.get(name) or {}).items()}}
        if any(storage[name][what] != one[what] for name, one in said.items() for what in ("sha256", "bytes")):
            raise ValueError("output_not_allowed")  # The image says other files than those that were sent.
        if missing(self._store.files.objects, storage):  # type: ignore[attr-defined]
            raise ValueError("output_missing")
        return {"storage": storage}

    def settled(self, fid: str) -> None:
        """Its row names its objects."""

    def drop(self, fid: str) -> None:
        """They stay until the workspace is deleted: what is kept cannot be deleted for some days, and the image may be wanted again."""


def request_of(record: Mapping[str, Any], forms: Mapping[str, Any]) -> str:
    """How images were to be read and put together when one was read: for another request it is not what is wanted. An import that is only
    started again asks for the same, and so does one with other files: what they change of an image, the reading finds out."""
    asked = [forms, record["plan"], {name: value for name, value in record["choices"].items() if name != "out"}]
    return hashlib.sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()


class CloudBook(Book):
    """That of one request, which knows only what it is about."""

    def __init__(self, store: Store, job: Mapping[str, Any], found: Mapping[str, Any] | None = None, number: int = 0, seconds: float | None = None):
        self._found, self._number, self._seconds = found, number, seconds
        super().__init__(store, job, SentFiles(store, job, found and found.get("files")))

    def load(self) -> None:
        self.record, self.rows = {"id": self.job["revision_id"], "workspace_id": self.job["workspace_id"]}, []
        self.former = self._before([self._found["back"]]) if self._found and self._found["back"] else {}

    def _before(self, ids: Iterable[str], columns: Sequence[str] = (*OWN, "said")) -> dict[str, dict[str, Any]]:
        """Images that come back, as they were when they left."""
        with self.store.read() as conn:
            return {row["id"]: dict(row) for some in in_pieces(ids) for row in conn.execute(select(*(replaced_fields.c[name] for name in columns)).where(
                replaced_fields.c.id.in_(some), replaced_fields.c.workspace_id == self.job["workspace_id"]).order_by(replaced_fields.c.id)).mappings()}

    # --- while it is read ---

    def keep(self, request: str) -> None:
        """An image was read that takes the place of another, and waits for the end. The same picture read once more takes its place."""
        assert self._found is not None
        row = self.row(self._found)
        row |= self.images.put(row)
        slim = {name: self._found[name] for name in ("key", "id", "back", "returns", "chosen", "waits", "passing")}
        with self.store.transaction() as conn:
            self._leased(conn)
            conn.execute(delete(waiting_fields).where(waiting_fields.c.import_id == self.record["id"], waiting_fields.c.picture == self._found["key"]))
            self._there_now(conn, row["id"])
            conn.execute(waiting_fields.insert().values(**row, request=request, picture=self._found["key"], found=slim))

    def _there_now(self, conn, fid: str) -> None:
        """An image that comes back may still wait for the end of another import, which was stopped meanwhile. It has one place."""
        conn.execute(delete(waiting_fields).where(waiting_fields.c.id == fid, waiting_fields.c.workspace_id == self.record["workspace_id"]))

    def note_hashes(self, hashes: Iterable[Mapping[str, Any]]) -> None:
        """What the first container that read a file found in it. Not of one that was sent anew meanwhile."""
        with self.store.transaction() as conn:
            self._leased(conn)
            said = {one["number"]: one for one in hashes}
            if not all(type(number) is int and SHA256.fullmatch(one["sha256"]) for number, one in said.items()):
                raise ValueError("invalid_request_parameters")
            found = {number: {**entry, "sha256": said[number]["sha256"]} for some in batched(said, PAGE) for number, entry in entries_of(conn, self.record["id"], some).items()
                     if entry["sha256"] is None and entry.get("copy", 0) == said[number]["copy"]}
            for entry in found.values():
                if "content" in entry and content_in(entry) != entry["content"]:
                    del entry["content"]  # the browser has said it wrongly
            if found:
                note(conn, self.record["id"], found)

    # --- the end: rows are moved inside the database, and of each only what decides something is held here ---

    def _answered(self, conn) -> bool | None:
        self._now = self.store.now(conn)  # Nobody else can take the job while this lasts, however long that is.
        return _answer_of(conn, self.job, self._number)

    def exchange(self, plan: Mapping[str, Any], alive=lambda: None) -> bool:
        ids = plan["came"]
        self._come_in_all, self._gone = len(set(ids)), plan["gone"]
        self._coming = {row["id"]: row for some in in_pieces(ids) for row in self._waiting(some)}
        found = [self._coming[fid].pop("found") for fid in ids if fid in self._coming]
        self.former = {fid: {"id": fid, "import_id": None, "said": row["said"]} for fid, row in self._before((one["back"] for one in found if one["back"]), ("id", "said")).items()}
        return super().exchange({**plan, "came": found, "ids": ids}, alive)

    def _waiting(self, ids: Sequence[str]) -> list[dict[str, Any]]:
        with self.store.read() as conn:
            rows = conn.execute(select(*(waiting_fields.c[name] for name in (*HELD, "found"))).where(waiting_fields.c.id.in_(ids), waiting_fields.c.import_id == self.record["id"])
                                .order_by(waiting_fields.c.id)).mappings()
            return [_light(row) for row in rows]

    def _new(self, plan: Mapping[str, Any], alive) -> dict[str, dict[str, Any]]:
        return {one["id"]: self._coming[one["id"]] for one in plan["came"]}

    def _leaving(self, conn, gone: Iterable[str]) -> dict[str, dict[str, Any]]:
        if len(self._coming) != self._come_in_all:
            raise ValueError("output_missing")
        # What takes the place of an image comes now, or is in the workspace.
        there = {one["instead"] for one in self._gone.values() if one["instead"] is not None} - self._coming.keys()
        if there != {fid for some in in_pieces(there) for fid in conn.execute(select(fields.c.id).where(
                fields.c.id.in_(some), fields.c.workspace_id == self.record["workspace_id"])).scalars()}:
            raise ValueError("output_not_allowed")
        rows = [_light(row) for some in in_pieces(gone) for row in self._full(conn, some, HELD).values()]
        return {row["id"]: row for row in sorted(rows, key=lambda row: (row["position"] is None, row["position"] or 0, row["id"]))}

    def _come(self, conn, rows: Mapping[str, Mapping[str, Any]], before: Mapping[str, Mapping[str, Any]], facts: Mapping[str, Mapping[str, Any]]) -> None:
        for some in in_pieces(rows):
            conn.execute(delete(replaced_fields).where(replaced_fields.c.id.in_(some)))
            conn.execute(fields.insert().from_select(COPIED, select(*(waiting_fields.c[name] for name in COPIED)).where(waiting_fields.c.id.in_(some))))
            conn.execute(delete(waiting_fields).where(waiting_fields.c.id.in_(some)))
            written(conn, [{"field": fid, "position": rows[fid]["position"], "metadata": rows[fid]["metadata"]} for fid in some])
            sizes = {fid: {name: rows[fid]["image_info"][name] for name in ("calibration", "calibration_history") if name in rows[fid]["image_info"]} for fid in some}
            other = [fid for fid in some if fid in facts or any(before[fid]["image_info"].get(name) != value for name, value in sizes[fid].items())]
            if other:
                found = conn.execute(select(fields.c.id, fields.c.image_info).where(fields.c.id.in_(other)).order_by(fields.c.id)).all()
                written(conn, [{"field": row.id, "image_info": {**(with_facts(row.image_info, facts[row.id]) if row.id in facts else row.image_info), **sizes[row.id]}}
                               for row in found])

    def _leave(self, conn, old: Mapping[str, Mapping[str, Any]], instead: Mapping[str, str | None], said: Mapping[str, Mapping[str, Any]]) -> None:
        for some in in_pieces(old):
            conn.execute(replaced_fields.insert().from_select(OWN, select(*(fields.c[name] for name in OWN)).where(fields.c.id.in_(some))))
            conn.execute(delete(fields).where(fields.c.id.in_(some)))
            written(conn, [{"field": fid, "replaced_by": instead[fid], "replaced_at": self._now, "said": said[fid]} for fid in some], replaced_fields)

    def _without_pixels(self, ids: set[str], alive) -> None:
        """Nothing is deleted (SentFiles.drop)."""

    def ended(self, conn, more: bool, over: bool) -> None:
        """The answer stands with the attempt, for when it is lost. With the last end the job is over, and paid for, in the same
        transaction."""
        attempt = attempts.c.id == self.job["lease"]
        worker = conn.execute(select(attempts.c.worker).where(attempt)).scalar() or {}
        conn.execute(update(attempts).where(attempt).values(worker={**worker, "end": {"number": self._number, "more": more}}))
        payload = conn.execute(select(jobs.c.payload).where(jobs.c.id == self.job["id"])).scalar_one()
        # An end with which nothing came is no sign that the next stage gets on, and none that the storage is reached.
        over_with = ("carried", "pauses", "returns") if over else ("pauses", "returns") if self._coming else ()
        kept = {name: value for name, value in payload.items() if name not in over_with}
        conn.execute(update(jobs).where(jobs.c.id == self.job["id"]).values(payload=kept))
        if over:
            conn.execute(delete(waiting_fields).where(waiting_fields.c.import_id == self.record["id"]))
            if not job_queue.finish(self.store, conn, self.job["id"], self.job["lease"], self.job["stage"], result_dir=None, error=None, outcome=None,
                                    seconds=self._seconds, now=self._now):
                raise GivenBack


def seconds_of(said: Any) -> float | None:
    """For how long a container says that it worked. None for what can be no such time: then the ledger finds it by its own clock."""
    return float(said) if isinstance(said, int | float) and not isinstance(said, bool) and 0 <= said < 86400 else None


def _answer_of(conn, job: Mapping[str, Any], number: int) -> bool | None:
    end = (conn.execute(select(attempts.c.worker).where(attempts.c.id == job["lease"])).scalar() or {}).get("end")
    return end["more"] if end and end["number"] == number else None


def _light(row: Mapping[str, Any]) -> dict[str, Any]:
    """An image that comes or leaves, with what the documents of the workspace and the other images have to know of it (replacement.py)."""
    info, reading = row["image_info"], row["image_info"].get("reading") or {}
    return {**{name: value for name, value in row.items() if name not in ("image_info", "storage")}, "image_info": {
        **{name: info[name] for name in ("shape", "calibration", "calibration_history") if name in info},
        "channels": [{"channel_id": one["channel_id"]} for one in info.get("channels", ())],
        "channel_arrays": {name: {"bytes": one.get("bytes", 0)} for name, one in (info.get("channel_arrays") or {}).items()},
        "reading": {name: reading[name] for name in ("heights", "not_read", "exported") if name in reading}}}


def _checked(store: Store, job: Mapping[str, Any], fid: Any, back: Any = None, waits: bool = False) -> None:
    """The number of an image comes from the container. ValueError where it is none, or is that of another image: one that another import
    has read, or one that others took the place of, unless this one is that image, which comes back (`back`), also from an import that was
    stopped before its end. One that is there already is this one, told a second time, unless it still `waits`."""
    if not isinstance(fid, str) or not UUID.fullmatch(fid):
        raise ValueError("output_not_allowed")
    with store.read() as conn:
        for table in (fields, replaced_fields, waiting_fields):
            row = conn.execute(select(table.c.workspace_id, table.c.import_id).where(table.c.id == fid)).first()
            if row is None:
                continue
            own, comes_back = row.import_id == job["revision_id"], back == fid
            allowed = {fields: own and not waits, replaced_fields: comes_back, waiting_fields: own or comes_back}[table]
            if row.workspace_id != job["workspace_id"] or not allowed:
                raise ValueError("output_not_allowed")


def destinations(store: Store, job: Mapping[str, Any], attempt: str, about: Any, files: Any) -> dict[str, Any]:
    """Where the files of an image go, before it is told of. None for an image that has its files already."""
    if not isinstance(about, dict) or not isinstance(about.get("channels"), list) or not all(isinstance(one, str) for one in about["channels"]):
        raise ValueError("output_not_allowed")
    _checked(store, job, about.get("id"), about.get("back"))
    with store.read() as conn:
        workspace = conn.execute(select(workspaces).where(workspaces.c.id == job["workspace_id"])).mappings().first()
    if workspace is None or not store.workspace_is_live(workspace):
        from fastapi import HTTPException

        raise HTTPException(404, "workspace_not_found")
    if storage_of(store, job, about["id"]) is not None:
        return {}
    files = _records(files)
    known = {"ome.tif": "ome.tif", **{f"{kind}-{colour}.npy": f"{name}{place}.npy" for kind, name in (("channel", "array"), ("outline", "outline"))
                                      for place, colour in enumerate(about["channels"])}}
    named = {file["path"]: known[file["path"]] for file in files if file["path"] in known}
    return _objects_of(job["lab_id"], job["workspace_id"], about["id"], attempt, named, files)


def read(store: Store, job: Mapping[str, Any], asked: Mapping[str, Any]) -> dict[str, Any]:
    """The answer to one request. GivenBack where nobody wants the import any more or another container has it, ValueError for a request
    that is none."""
    what, given = next(iter(asked.items())) if len(asked) == 1 else ("", None)
    if what == "addresses" and isinstance(given, list):
        return {"files": _addresses(store, job, given)}
    if what == "pack":  # After the end (originals.py).
        return originals.offered(store, job, given)
    if not isinstance(given, dict):
        raise ValueError("invalid_request_parameters")
    if what == "ask" and given["part"] == "record":
        return _record(store, job, given.get("seen", True))
    if what == "ask":
        return _page(store, job, given["part"], given["after"], given.get("info", True))
    if what == "news":
        return {"now": _news(store, job, given)}
    if what == "end":
        if not isinstance(given["number"], int) or not isinstance(given["came"], list):
            raise ValueError("invalid_request_parameters")
        with store.read() as conn:  # Asked again since the answer was lost, nothing is looked at anew.
            answer = _answer_of(conn, job, given["number"])
        return {"more": answer if answer is not None else CloudBook(store, job, number=given["number"], seconds=seconds_of(given.get("seconds"))).exchange(given)}
    if what == "packed":
        return originals.exchanged(store, job, given.get("files"), seconds_of(given.get("seconds")))
    raise ValueError("invalid_request_parameters")


def _record(store: Store, job: Mapping[str, Any], seen: bool) -> dict[str, Any]:
    """The import, and what the workspace says beside its images. Images that wait since something else was asked for are forgotten.
    `seen`: with what was seen in its files, which only a container that has just begun does not know."""
    iid, wid = job["revision_id"], job["workspace_id"]
    names = ("id", "workspace_id", "files", "plan", "choices", "revised", "listed", "found", *(("seen",) if seen else ()))
    with store.read() as conn:
        record = conn.execute(select(*(imports.c[name] for name in names)).where(imports.c.id == iid)).mappings().first()
        if record is None:
            raise GivenBack
        copies = all_copies(conn, iid)
        others = conn.execute(select(imports.c.id, imports.c.found, imports.c.choices).where(imports.c.workspace_id == wid).order_by(imports.c.id)).all()
        forms = conn.execute(select(workspaces.c.readings).where(workspaces.c.id == wid)).scalar() or {}
        request = request_of(dict(record), forms)
        stale = waiting_fields.c.import_id == iid, waiting_fields.c.request != request
        old = conn.execute(select(waiting_fields.c.id).where(*stale).limit(1)).first() is not None
        answer = {
            "record": dict(record), "request": request, "forms": forms, "assignments": assignments_at(conn, wid),
            "arrived": [number for number, file in enumerate(record["files"]) if copies.get(number) == file.get("copy", 0)],
            "aside": [[one.id, one.found.get("aside", [])] for one in others], "used": [[one.id, key] for one in others for key in one.choices.get("use", ())]}
    if old:
        with store.transaction() as conn:
            conn.execute(delete(waiting_fields).where(*stale))
    return {**answer, "started": (job["payload"] or {}).get("again", 0), "carried": job["payload"].get("carried")}


def _page(store: Store, job: Mapping[str, Any], part: str, after: Any, info: bool) -> dict[str, Any]:
    """Some of the images of the workspace (`rows`), of those that others took the place of (`former`), or of those that wait (`waiting`),
    from the place `after` in their order. Without `info` for a container that has what does not change of them."""
    if type(after) is not int or after < 0:
        raise ValueError("invalid_request_parameters")
    wid, columns = job["workspace_id"], ("id", "display_name", "import_id", "import_key", "made_of", *(("image_info",) if info else ()))
    if part == "rows":
        asked = select(*(fields.c[name] for name in columns)).where(fields.c.workspace_id == wid).order_by(*FIELD_ORDER)
    elif part == "former":
        table = replaced_fields
        asked = select(*(table.c[name] for name in (*columns, "replaced_by", "said")), table.c.storage.is_not(None).label("there")).where(
            table.c.workspace_id == wid, table.c.import_id.is_not(None)).order_by(table.c.replaced_at, table.c.id)
    elif part == "waiting":
        asked = select(*(waiting_fields.c[name] for name in (*columns, "found"))).where(waiting_fields.c.import_id == job["revision_id"]).order_by(waiting_fields.c.id)
    else:
        raise ValueError("invalid_request_parameters")
    with store.read() as conn:
        rows = [dict(row) for row in conn.execute(asked.offset(after).limit(PAGE)).mappings()]
        now = conn.execute(select(imports.c.revised, imports.c.listed).where(imports.c.id == job["revision_id"])).mappings().first()
    if now is None:
        raise GivenBack
    names = OF_THE_READING if part == "rows" else (*OF_THE_READING, *OF_THE_PIXELS)
    for row in rows:
        if info:
            row["image_info"] = told_info(row["image_info"], names)
        if part == "former":
            row["said"] = {name: value for name, value in (row["said"] or {}).items() if name == "left"}
    return {"rows": rows, "next": after + PAGE if len(rows) == PAGE else None, **now}


def told_info(info: Mapping[str, Any], names: Sequence[str] = OF_THE_READING) -> dict[str, Any]:
    """The part of the record of an image that decides what a reading does."""
    return {name: info[name] for name in names if name in info}


def summary(store: Store, job: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, int]]:
    """An import that was read, in numbers for the log: its images, the bytes that were chosen, and how often each reason stands there for
    which files gave no image."""
    with store.read() as conn:
        images = conn.execute(select(func.count()).where(fields.c.import_id == job["revision_id"])).scalar_one()
        record = conn.execute(select(imports.c.progress, imports.c.found).where(imports.c.id == job["revision_id"])).one()
    return {"count": images, "bytes": record.progress.get("bytes")}, dict(sorted(Counter(one["why"] for one in record.found.get("without", ())).items()))


def _news(store: Store, job: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    found, progress = given.get("field"), given.get("progress") or {}
    if found:
        _checked(store, job, found.get("id"), found.get("back"), bool(found.get("waits")))
    book = CloudBook(store, job, found)
    if given.get("hashes"):
        book.note_hashes(given["hashes"])
    if found and found["waits"]:
        book.keep(str(given["request"]))
    elif found:
        book.add(found, progress["read"], progress.get("now"))
    values = {name: given[name] for name in ("found", "seen") if given.get(name) is not None}
    if values or progress and not found:
        book.save(progress.get("read"), progress.get("now"), **values)
    now = book.changes()
    if now is None:
        raise GivenBack
    return now


def _addresses(store: Store, job: Mapping[str, Any], asked: Sequence[Any]) -> list[dict[str, Any]]:
    """Where the container gets chosen files, each by its number and its copy. One that was taken out or sent anew meanwhile is left
    out: it asks again what is to be read."""
    if len(asked) > MOST_ADDRESSES or not all(isinstance(one, list) and len(one) == 2 and all(type(part) is int and part >= 0 for part in one) for one in asked):
        raise ValueError("invalid_request_parameters")
    with store.read() as conn:
        choices = conn.execute(select(imports.c.choices).where(imports.c.id == job["revision_id"])).scalar_one_or_none()
        entries = entries_of(conn, job["revision_id"], [number for number, _ in asked])
    if choices is None:
        raise GivenBack
    found = []
    for number, copy in asked:
        entry = entries.get(number)
        if entry is None or entry.get("copy", 0) != copy or number in choices.get("out", ()):
            continue
        if not belongs(entry["key"], job["lab_id"], job["workspace_id"]):
            raise StoredFileDamaged("lab_mismatch")
        found.append({"number": number, "copy": copy, "url": store.files.objects.url("GET", entry["key"]),  # type: ignore[attr-defined]
                      **{name: entry[name] for name in ("codec", "bytes", "sha256")}})
    return found
