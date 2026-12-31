"""Imports: whatever files a researcher chooses, and the fields that are read from them (docs/generic-regions.md, "Imports").

The screen announces the files, sends each of them, and starts the reading. A job of the worker reads them and registers every
field as soon as it has it. Nothing is judged here and no answer is needed to go on: the type, the colours, the side and the
number of files have no limit; the room on the disk is the only end.
"""
import contextlib
import hashlib
import json
import os
import shutil
import time
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol

from cytellect_analysis.import_files import places
from cytellect_analysis.import_sets import settled
from cytellect_analysis.import_words import aside_reason, no_picture_words, problem_words
from cytellect_analysis.reading_contracts import ChosenPath, ImportPlan, ReadingChoice
from cytellect_analysis.region_contracts import Id
from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select, update
from starlette.concurrency import run_in_threadpool

from .capacity import RESERVE_BYTES, check_room, disk_is_full, ended_by_full_disk
from .db import (
    FIELD_ORDER,
    CommitUnanswered,
    add_job,
    fields,
    imports,
    jobs,
    replaced_fields,
    uid,
    waiting_fields,
    workspaces,
)
from .registration import holds_other_workflow
from .request_body import Checked
from .views import CONTENT_BLOCK, Content, Waiting

# The most that one request carries of a file. A larger file is sent in several, one after the other: a connection that
# breaks then costs little, and every way to the server lets it pass.
PIECE_BYTES = 64 * 1024**2
WRITTEN_AT_ONCE = 8 * 1024**2  # bytes: each writing waits for a thread, and on a busy computer longer than for the disk


class ImportFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: ChosenPath = Field(description="The name with the folders above it, as it was chosen (webkitRelativePath)")
    bytes: Annotated[int, Field(ge=0)]
    modified: int | None = Field(default=None, description="When it was last changed, in milliseconds (File.lastModified). Two files are "
                                 "one only when path, bytes and this agree: images of one camera have one size, and two folders one name")


class ImportRequest(BaseModel):
    """What was chosen. The files themselves follow, each by its place in this list, counted from 0."""
    model_config = ConfigDict(extra="forbid")
    client_import_id: Annotated[str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")]
    files: Annotated[list[ImportFile], Field(min_length=1)]
    plan: ImportPlan | None = None


class MoreFiles(BaseModel):
    """Files that are added to an import, such as the folder that belongs to one of its files."""
    model_config = ConfigDict(extra="forbid")
    files: Annotated[list[ImportFile], Field(min_length=1)]


class KnownFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bytes: Annotated[int, Field(ge=0)]
    content: Content
    number: Annotated[int, Field(ge=0)] | None = Field(default=None, description="The file of the import with its path, size and time of change: it is taken "
                                                       "for this one where nobody has noted what that holds")


class KnownFiles(BaseModel):
    """Files that were chosen again."""
    model_config = ConfigDict(extra="forbid")
    files: Annotated[list[KnownFile], Field(min_length=1, max_length=1000)]


class ImportFileView(BaseModel):
    number: int
    path: str
    bytes: int
    modified: int | None = None
    received: int = Field(description="Bytes that have arrived: the next piece begins there")


class ReceivedView(BaseModel):
    number: int
    received: int
    bytes: int


class ImportArrangement(BaseModel):
    """Which files are one field, and what is used of the pictures that were set aside. What is not given stays."""
    model_config = ConfigDict(extra="forbid")
    version: Annotated[int, Field(ge=0)] = Field(description="`version` of the import as the window has it: another one may have changed it meanwhile")
    plan: ImportPlan | None = Field(default=None, description="Instead of the plan that was sent, for the files that are announced by now. It speaks of "
                                    "those that are no field yet, and of those of the fields in `change`: every other field stays as it is, whatever "
                                    "the plan says of its files. It may complete a field with new files")
    use: list[Annotated[str, Field(min_length=1, max_length=100)]] | None = Field(
        default=None, description="The ids of all pictures that are used although they were set aside")
    change: list[Id] = Field(default_factory=list, description="The fields whose files the plan puts together or takes apart")
    stopped: list[Id] = Field(default_factory=list, max_length=10_000, description="Takes a change back: the jobs that were to read it, "
                              "stopped before they began. What nobody has read is not read once more")


class ReadingChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field_id: Id = Field(description="The field that is looked at")
    scope: Literal["form", "field"] = Field(
        default="form", description="Every field of its form in this workspace, those that are added later too, or this one alone")
    reading: ReadingChoice | None = Field(description="Null: back to the usual way (for one field: to that of its form)")
    stopped: list[Id] = Field(default_factory=list, max_length=10_000, description="Takes a change back: the jobs that were to read it, "
                              "stopped before they began. What nobody has read is not read once more")


ImportState = Literal["receiving", "queued", "reading", "done", "failed", "cancelled"]
Aside = Literal["regions", "overview", "reduced", "tiles", "overlay", "snapshot", "projection", "computed", "repeats", "reference", "copy", "instead"]
Nothing = Literal["not_an_image", "format_not_read_yet", "companions_missing", "part_of_another", "empty", "cut_off", "damaged", "held", "failed", "memory",
                  "time", "too_many_colours", "too_large", "password", "archive", "reader_missing", "not_received", "too_much_at_once", "disk_full"]


class ImportProgress(BaseModel):
    files: int
    bytes: int
    read: int = Field(description="Files that the reading is done with, whether they gave a picture or not")
    fields: int = Field(description="Fields so far. Each is registered, and listed with the others of the workspace, as soon as it is read")
    now: str | None = Field(default=None, description="The file that is being read")


class ImportedField(BaseModel):
    field_id: str
    name: str | None
    path: str = Field(description="The first file that it was read from")
    form: str = Field(description="Fields of one form are read in one way; see the scope of a change")
    replaces: list[str] = Field(default_factory=list, description="Fields that this one took the place of when the reading was changed")


class SetAside(BaseModel):
    """A picture that was found and is not a field, because another one shows the same, or because it is none to measure. `instead`: it
    was added later and shows what others show that were there before; they leave when it is used."""
    id: str
    path: str
    picture: str | None = Field(description="Its name in a file that holds several")
    why: Aside
    reason: str = Field(description="In words, for the screen")
    count: int = Field(default=1, description="Pictures of the file that are set aside for this reason; for `instead`, how many would leave")
    of: str | None = Field(default=None, description="The picture that is used instead, or that it belongs to")
    used: bool = Field(default=False, description="The researcher uses it all the same")


class WithoutPicture(BaseModel):
    """Files that gave no picture, for one reason."""
    why: Nothing
    reason: str = Field(description="In words, for the screen")
    next: str | None = Field(description="What helps, in words; null where nothing is to be done")
    files: list[str]
    numbers: list[int] = Field(description="The files of the import that they are, to take one out or to choose it again. A file in a ZIP has the number of that")
    needs: list[str] = Field(default_factory=list, description="Names of the files or folders that belong to them and were not chosen")
    kept: bool = Field(default=False, description="An image of them is there all the same: from an earlier reading, read in another way than the one "
                                                  "that was chosen, or without the planes that could not be read now (`held`)")


class ImportProblem(BaseModel):
    """What stopped the whole reading. What was read before stays, and starting again goes on from there."""
    code: str
    reason: str
    next: str


class ImportView(BaseModel):
    id: str
    client_import_id: str
    created: float
    state: ImportState
    version: int = Field(description="Counts the changes of the plan and of the pictures that are used. Whoever changes them says which one it has seen")
    job_id: str | None = Field(description="The job that reads it, for cancelling")
    piece_bytes: int = Field(default=PIECE_BYTES, description="The most that one request carries of a file")
    progress: ImportProgress
    fields: list[ImportedField]
    aside: list[SetAside]
    without_picture: list[WithoutPicture]
    problem: ImportProblem | None = None
    waiting: Waiting | None = Field(default=None, description="In the Web service: why the reading waits for more than its turn, as of a job")


def import_folder(store, wid: str, iid: str, *more: str):
    """Short, because Windows takes about 260 characters for a path and the files keep their own names below it."""
    return store.files.work("workspaces", wid, "imports", iid[:8], *more)


def import_file(store, record, number: int) -> Path:
    """The place of a file that has arrived whole. Until then it lies where no reader looks (arriving_file)."""
    return import_folder(store, record["workspace_id"], record["id"], "files", *record["files"][number]["place"].split("/"))


def arriving_file(store, record, number: int) -> Path:
    return import_folder(store, record["workspace_id"], record["id"], "arriving", str(number))


def arrived_files(store, record) -> dict[int, tuple[int, bool]]:
    """How much is there of each file of an import, and whether it lies at its place, by the numbers of the files. The folder is gone
    through once: to ask for thousands of files one by one takes long."""
    home, found = import_folder(store, record["workspace_id"], record["id"]), dict[int, tuple[int, bool]]()
    numbers = {file["place"].casefold(): number for number, file in enumerate(record["files"])}

    def below(folder: Path, name: str = "") -> Iterator[tuple[str, int]]:
        with contextlib.suppress(FileNotFoundError), os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    yield from below(folder / entry.name, f"{name}{entry.name}/")
                else:
                    with contextlib.suppress(FileNotFoundError):  # it has just gone to its place
                        yield f"{name}{entry.name}", entry.stat().st_size

    for name, size in below(home / "files"):
        if (number := numbers.get(name.casefold())) is not None:
            found[number] = size, True
    for name, size in below(home / "arriving"):  # a new copy of a file that is there counts from its beginning
        found[int(name)] = size, False
    return found


def received(store, record, number: int) -> int:
    """How much of a file is there. A new copy of one that gave nothing counts from its beginning."""
    for path in (arriving_file(store, record, number), import_file(store, record, number)):
        try:
            return path.stat().st_size
        except (FileNotFoundError, NotADirectoryError):
            continue
    return 0


@lru_cache(maxsize=65536)
def content_of(path: Path, _size: int, _changed: int) -> str:
    """What a file holds (views.py, Content). Each is read once, as long as it is as it was."""
    with open(path, "rb") as file:
        blocks = [hashlib.sha256(block) for block in iter(lambda: file.read(CONTENT_BLOCK), b"")] or [hashlib.sha256()]
    return blocks[0].hexdigest() if len(blocks) == 1 else hashlib.sha256(b"".join(block.digest() for block in blocks)).hexdigest()


def moved(source: Path, target: Path) -> None:
    """Move a file or a folder. On Windows somebody may look into it at that moment, such as a virus scanner: then once more."""
    for wait in (0.05, 0.1, 0.2, 0.4, 0.8, None):
        try:
            source.replace(target)
            return
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def arrived(store, record, number: int) -> None:
    """A file is there whole and takes its place among the others."""
    target, below = import_file(store, record, number), import_folder(store, record["workspace_id"], record["id"], "files")
    for folder in reversed([folder for folder in target.parents if folder.is_relative_to(below) and folder != below]):
        folder.mkdir(exist_ok=True)  # one by one: an import that was deleted meanwhile does not come back
    try:
        moved(arriving_file(store, record, number), target)
    except FileNotFoundError:
        if not target.is_file():  # else the same piece was sent twice, and the other one was first
            raise


def forgotten(folder: Path) -> None:
    """Delete the files of an import. Another window may still be sending one of them: it finds no folder then."""
    gone = folder.with_name(f"~{uid()[:8]}")
    try:
        folder.rename(gone)
    except FileNotFoundError:
        return
    except OSError:  # Windows, while a file in it is open
        gone = folder
    shutil.rmtree(gone, ignore_errors=True)


class Arrivals(Protocol):
    """Where the files lie that were chosen for imports: in the data folder, or in the object storage (cloud/arrivals.py). ``record``: the
    number, the workspace and the list of files of an import."""

    piece_bytes: int

    def make(self, wid: str) -> str:
        """The number of a new import, and the place for its files."""
        ...

    def there(self, record: Mapping[str, Any]) -> dict[int, tuple[int, bool]]:
        """How much is there of each file, and whether it lies at its place."""
        ...

    def contents(self, record: Mapping[str, Any], numbers: Iterable[int], wanted: Collection[str] | None = None) -> dict[int, str]:
        """What these files hold (views.py, Content), of those that are there whole and of which that is known. `wanted`: not all of
        them where these are found before."""
        ...

    def expect(self, record: Mapping[str, Any], numbers: Iterable[int]) -> None:
        """Another copy of these files comes. The one before stays at its place until then."""
        ...

    def remove(self, record: Mapping[str, Any], number: int) -> None: ...

    def forget(self, wid: str, iid: str) -> None:
        """Delete all files of an import."""
        ...


class LocalArrivals:
    piece_bytes = PIECE_BYTES

    def __init__(self, store):
        self._store = store

    def make(self, wid: str) -> str:
        iid = uid()
        while import_folder(self._store, wid, iid).exists():
            iid = uid()
        for part in ("files", "arriving"):
            (import_folder(self._store, wid, iid) / part).mkdir(parents=True)
        return iid

    def there(self, record: Mapping[str, Any]) -> dict[int, tuple[int, bool]]:
        return arrived_files(self._store, record)

    def contents(self, record: Mapping[str, Any], numbers: Iterable[int], wanted: Collection[str] | None = None) -> dict[int, str]:
        found = dict[int, str]()
        for number in numbers:
            if wanted is not None and {*wanted} <= {*found.values()}:
                break
            with contextlib.suppress(FileNotFoundError):  # it does not lie at its place, or was taken out at this moment
                state = (path := import_file(self._store, record, number)).stat()
                found[number] = content_of(path, state.st_size, state.st_mtime_ns)
        return found

    def expect(self, record: Mapping[str, Any], numbers: Iterable[int]) -> None:
        for number in numbers:
            arriving_file(self._store, record, number).write_bytes(b"")

    def remove(self, record: Mapping[str, Any], number: int) -> None:
        for path in (arriving_file(self._store, record, number), import_file(self._store, record, number)):
            with contextlib.suppress(OSError):  # it is open now (Windows): it is not listed any more, and goes with the import
                path.unlink(missing_ok=True)

    def forget(self, wid: str, iid: str) -> None:
        forgotten(import_folder(self._store, wid, iid))


# What the researcher can do something about comes first.
REASONS = ("companions_missing", "part_of_another", "not_received", "too_much_at_once", "cut_off", "empty", "damaged", "held", "failed", "memory", "time", "disk_full",
           "too_many_colours", "too_large", "password", "archive", "reader_missing", "format_not_read_yet", "not_an_image")
APART = 6  # so many files are told apart by the folders that belong to them
# Reasons for which another copy of the same file may help.
OF_THE_COPY = frozenset({"cut_off", "damaged", "held", "failed", "time"})


def without_picture(found, out=frozenset(), web: bool = False) -> list[dict[str, Any]]:
    """Files that gave no picture, one entry for each reason. ``out``: files that were taken out since. What differs from file to file
    (its length, the room that it needs) makes no entry of its own; the folders that belong to them do, for a few files."""
    folders = {tuple(one.get("needs", ())) for one in found.get("without", []) if one["why"] == "companions_missing"}
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for one in found.get("without", []):
        if not (one["numbers"] and out.issuperset(one["numbers"])):
            folder = () if one["why"] == "companions_missing" and len(folders) > APART else tuple(one.get("needs", ()))
            groups.setdefault((one["why"], one.get("form"), folder, bool(one.get("kept")), bool(one.get("chosen")), one.get("count")), []).append(one)
    listed = []
    for (why, form, _, kept, chosen, count), alike in groups.items():
        names, free = [one["path"] for one in alike], min(one.get("bytes_free", 0) for one in alike)
        needs, sizes = list(dict.fromkeys(name for one in alike for name in one.get("needs", ()))), {one.get("bytes") for one in alike}
        size, needed = sizes.pop() if len(sizes) == 1 else None, max((one.get("bytes_needed") or 0 for one in alike), default=0) or None
        reason, helps = no_picture_words(why, names=names, needs=needs, form=form, size=size, kept=kept, chosen=chosen, count=count,
                                         pixels=max(one.get("size", ()) for one in alike), needed=needed, free=free, web=web)
        listed.append({"why": why, "reason": reason, "next": helps, "files": names, "needs": [*needs], "kept": kept,
                       "numbers": sorted({number for one in alike for number in one["numbers"]})})
    return sorted(listed, key=lambda entry: REASONS.index(entry["why"]))


TAKEN_BACK = "import_change_taken_back"  # the `error` of a job that nothing is said of any more


def ask_for_reading(conn, settings, wid: str, iid: str, again: bool = False, change: bool = False) -> None:
    """Queue the reading of an import. While one runs it is only noted: that one goes on with what was asked meanwhile. ``again``:
    what failed before is tried once more, too. The researcher asks for that, and no step that is about other images. ``change``: only
    another way to read what was read before is asked for. The job counts them, as long as nothing else is."""
    conn.execute(update(imports).where(imports.c.id == iid).values(revised=imports.c.revised + 1))
    waiting = conn.execute(select(jobs.c.id, jobs.c.payload).where(
        jobs.c.revision_id == iid, jobs.c.kind == "import", jobs.c.state.in_(["queued", "running"])).order_by(jobs.c.created, jobs.c.id)).first()
    if waiting is None:
        add_job(conn, settings, wid, iid, "import", {"again": int(again), **({"changes": 1} if change else {})})
        return
    if settings.runtime == "cloud":  # it may have more files by now. A run that has begun keeps its time, and goes on in another one
        from .cloud.job_queue import import_seconds

        conn.execute(update(jobs).where(jobs.c.id == waiting.id, jobs.c.state == "queued").values(run_seconds=import_seconds(conn, iid)))
    payload = {**(waiting.payload or {}), **({"again": (waiting.payload or {}).get("again", 0) + 1} if again else {})}
    before = payload.pop("changes", 0)
    if change and before:
        payload["changes"] = before + 1
    if payload != waiting.payload:
        conn.execute(update(jobs).where(jobs.c.id == waiting.id).values(payload=payload))


def never_read(conn, iid: str, stopped: Collection[str], news: bool = True) -> bool:
    """A change is taken back whose reading was stopped before it began: whether the import is again as it was read. The Web service can
    hold a reading back for days, and one of images that did not change would wait as well. ``news``: whether the request changed anything. One
    whose answer was lost comes twice, and does not count for another change that the same job was to read."""
    last = conn.execute(select(jobs).where(jobs.c.revision_id == iid, jobs.c.kind == "import").order_by(jobs.c.created.desc(), jobs.c.id)).mappings().first()
    if last is None or last["id"] not in stopped or last["state"] != "cancelled":
        return False
    changes = last["payload"].get("changes", 0)
    if last["error"] != TAKEN_BACK:
        if not changes or last["attempts"] or last["payload"].keys() & {"pauses", "returns", "carried"}:
            return False
        if not news and (changes > 1 or "taken" in last["payload"]):
            return True
        conn.execute(update(jobs).where(jobs.c.id == last["id"]).values(
            payload={**last["payload"], "changes": changes - 1, "taken": True}, error=TAKEN_BACK if changes == 1 else None))
    return True


def import_view(conn, record, fields_from: int = 0, web: bool = False) -> dict[str, Any]:
    """An import as the API answers it. ``record`` needs no list of files. ``web``: in the words of the Web service."""
    iid = record["id"]
    job = conn.execute(select(jobs.c.id, jobs.c.state, jobs.c.error, jobs.c.waiting).where(
        jobs.c.revision_id == iid, jobs.c.kind == "import", func.coalesce(jobs.c.error, "") != TAKEN_BACK).order_by(jobs.c.created.desc(), jobs.c.id)).first()
    states: dict[str, ImportState] = {"queued": "queued", "running": "reading", "succeeded": "done", "failed": "failed", "cancelled": "cancelled"}
    live = conn.execute(select(fields.c.id, fields.c.display_name, fields.c.import_form, fields.c.import_path)
                        .where(fields.c.import_id == iid).order_by(*FIELD_ORDER)).all()
    after = {row.id: row.replaced_by for row in conn.execute(
        select(replaced_fields.c.id, replaced_fields.c.replaced_by).where(replaced_fields.c.workspace_id == record["workspace_id"])
        .order_by(replaced_fields.c.position, replaced_fields.c.id))}
    replaces: dict[str | None, list[str]] = {}
    for old, new in after.items():
        while new in after:
            new = after[new]
        replaces.setdefault(new, []).append(old)
    progress, found = record["progress"], record["found"]
    used, out = set(record["choices"].get("use", [])), set(record["choices"].get("out", []))
    return {
        "id": iid, "client_import_id": record["client_import_id"], "created": record["created"], "job_id": job.id if job else None,
        "state": "receiving" if record["receiving"] or job is None else states[job.state], "version": record["version"],
        "progress": {"read": 0, **progress, "fields": len(live)},
        "fields": [{"field_id": row.id, "name": row.display_name, "path": row.import_path, "form": row.import_form, "replaces": replaces.get(row.id, [])}
                   for row in live[fields_from:]],
        "aside": [{**one, "reason": aside_reason(one["why"], one.get("of"), one.get("count", 1)), "used": one["id"] in used}
                  for one in found.get("aside", []) if not out.issuperset(one["numbers"])],
        "without_picture": without_picture(found, out, web),
        "problem": (dict(zip(("code", "reason", "next"), (job.error, *problem_words(job.error, web)), strict=True))
                    if job is not None and job.state == "failed" else None),
        "waiting": job.waiting if job is not None and job.state == "queued" else None,
    }


# Everything but what can be long: the list of files, the plan, and what was seen in the files.
LIGHT = [column for column in imports.c if column.name not in ("files", "plan", "seen", "storage")]


def announced(files: Sequence[ImportFile], before: Sequence[Mapping[str, Any]] = (), out: Collection[int] = (), missed: Iterable[Sequence[str]] = ()) -> list[dict[str, Any]]:
    """The files as an import lists them, each with its place, which it keeps. ``before``: those that are listed already, some of them
    taken ``out``: their places are free again. ``missed``: names that a file looks for in a folder, and does not find."""
    there = [(file["path"], file["place"]) for number, file in enumerate(before) if number not in out]
    free = {before[number]["place"].casefold(): before[number].get("copy", 0) + 1 for number in sorted(out)}
    found = places([file.path for file in files], there, [(home, name) for home, name in missed])
    return [{**file.model_dump(), "place": place, **({"copy": copy} if (copy := free.get(place.casefold())) else {})} for file, place in zip(files, found, strict=True)]


def register_import_routes(api, store, settings, owner, workspace, touch):
    Owner = Annotated[str, Depends(owner)]
    lists: dict[tuple[str, str], dict[str, Any]] = {}  # the imports whose files arrive now: every piece asks for one of them
    on_disk = LocalArrivals(store)

    def arrivals() -> Arrivals:
        return on_disk if store.files.on_disk else store.files.arrivals

    def shown(conn, record, fields_from=0):
        return {**import_view(conn, record, fields_from, web=not store.files.on_disk), "piece_bytes": arrivals().piece_bytes}

    def one_import(conn, wid, iid, *columns):
        record = conn.execute(select(*columns).where(imports.c.id == iid, imports.c.workspace_id == wid)).mappings().first()
        if record is None:
            raise HTTPException(404, "import_not_found")
        return record

    def light(conn, wid, iid):
        return one_import(conn, wid, iid, *LIGHT)

    def answer(wid, iid, fields_from=0):
        with store.read() as conn:
            return shown(conn, light(conn, wid, iid), fields_from)

    def listed(wid, iid):
        with store.read() as conn:
            record = one_import(conn, wid, iid, imports.c.files, imports.c.choices)
        return {"id": iid, "workspace_id": wid, "files": record["files"], "out": set(record["choices"].get("out", []))}

    def file_views(record, numbers):
        there = arrivals().there(record)
        return [{"number": number, **{name: record["files"][number][name] for name in ("path", "bytes", "modified")}, "received": there.get(number, (0, False))[0]}
                for number in numbers]

    def require_room(needed: int) -> None:
        if disk_is_full(store, RESERVE_BYTES + needed):
            raise HTTPException(413, "disk_full")

    @api.post("/v1/workspaces/{wid}/imports", status_code=202, response_model=ImportView)
    def add_import(wid: str, body: Checked[ImportRequest], who: Owner):
        """Announce the files that were chosen. The same `client_import_id` with the same files gives the same import."""
        workspace(wid, who)
        asked = body.model_dump(mode="json", exclude={"client_import_id"})
        fingerprint = hashlib.sha256(json.dumps(asked, sort_keys=True).encode("ascii")).hexdigest()

        def known(conn):
            row = conn.execute(select(*LIGHT).where(imports.c.workspace_id == wid, imports.c.client_import_id == body.client_import_id)).mappings().first()
            if row is not None and row["fingerprint"] != fingerprint:
                raise HTTPException(409, "import_id_conflict")
            return row

        with store.read() as conn:
            earlier = known(conn)
            if earlier is not None:
                return shown(conn, earlier)
        total = sum(file.bytes for file in body.files)
        require_room(0)
        files, plan = announced(body.files), settled(asked["plan"], dict(enumerate(file.path for file in body.files)))
        iid = arrivals().make(wid)
        keep = False
        try:
            with store.transaction() as conn:
                touch(conn, wid)
                earlier = known(conn)
                if earlier is not None:
                    return shown(conn, earlier)
                check_room(settings, conn.execute(select(workspaces.c.bytes).where(workspaces.c.id == wid)).mappings().one(), total)
                if holds_other_workflow(conn, wid, region=True):
                    raise HTTPException(409, "workflow_kind_mismatch")
                conn.execute(imports.insert().values(
                    id=iid, workspace_id=wid, client_import_id=body.client_import_id, fingerprint=fingerprint, created=time.time(), files=files, plan=plan,
                    choices={}, receiving=True, revised=0, listed=0, version=0, progress={"files": len(files), "bytes": total}, found={}, seen={}))
                conn.execute(update(workspaces).where(workspaces.c.id == wid).values(bytes=workspaces.c.bytes + total))
                result = shown(conn, light(conn, wid, iid))
            keep = True
            return result
        except CommitUnanswered:
            keep = True
            raise
        finally:
            if not keep:
                arrivals().forget(wid, iid)

    @api.get("/v1/workspaces/{wid}/imports", response_model=list[ImportView])
    def list_imports(wid: str, who: Owner):
        workspace(wid, who)
        with store.read() as conn:
            rows = conn.execute(select(*LIGHT).where(imports.c.workspace_id == wid).order_by(imports.c.created, imports.c.id)).mappings().all()
            return [shown(conn, row) for row in rows]

    @api.get("/v1/workspaces/{wid}/imports/{iid}", response_model=ImportView)
    def get_import(wid: str, iid: str, who: Owner,
                   fields_from: int = Query(0, ge=0, description="Leaves out the first fields, which the screen has: `progress.fields` counts all")):
        workspace(wid, who)
        return answer(wid, iid, fields_from)

    @api.get("/v1/workspaces/{wid}/imports/{iid}/files", response_model=list[ImportFileView])
    def list_import_files(wid: str, iid: str, who: Owner):
        """How much of each file has arrived, to go on after a break."""
        workspace(wid, who)
        record = listed(wid, iid)
        return file_views(record, [number for number in range(len(record["files"])) if number not in record["out"]])

    @api.post("/v1/workspaces/{wid}/imports/{iid}/files", status_code=202, response_model=list[ImportFileView])
    def add_import_files(wid: str, iid: str, body: Checked[MoreFiles], who: Owner):
        """Add files to an import, such as a folder that one of them needs. A file that is there already (the same path, bytes
        and time of change) keeps its number; one without a time of change is always another file. One that gave no picture is
        taken once more: it has its number, and 0 bytes of it have arrived. Answers the asked files in their order; start the reading
        again when they have been sent."""
        workspace(wid, who)
        while True:  # another window may change the list while the names are placed
            with store.read() as conn:
                record = one_import(conn, wid, iid, imports.c.files, imports.c.listed, imports.c.choices, imports.c.found)
            files, out = [*record["files"]], set(record["choices"].get("out", []))
            nothing = {number for one in record["found"].get("without", []) if one["why"] in OF_THE_COPY for number in one["numbers"]}
            known = {(file["path"], file["bytes"], file["modified"]): number for number, file in enumerate(files)
                     if file["modified"] is not None and number not in out}
            whole = {number for number, (_, there) in arrivals().there({"id": iid, "workspace_id": wid, "files": files}).items() if there} if nothing else set()
            asked, new, again = list[int](), list[ImportFile](), dict[int, dict[str, Any]]()
            for file in body.files:
                number = known.get((file.path, file.bytes, file.modified), len(files) + len(new))
                if number == len(files) + len(new):
                    new.append(file)
                    if file.modified is not None:
                        known[file.path, file.bytes, file.modified] = number
                elif number < len(files) and number in nothing & whole:  # else another copy of it is on its way
                    again[number] = {**files[number], "copy": files[number].get("copy", 0) + 1}
                asked.append(number)
            for number, other in again.items():
                files[number] = other
            files += announced(new, files, out, record["found"].get("missed", ()))
            more = sum(file.bytes for file in new)
            require_room(0)
            with store.transaction() as conn:
                touch(conn, wid)
                now = one_import(conn, wid, iid, imports.c.listed, imports.c.progress)
                if now["listed"] != record["listed"]:
                    continue
                check_room(settings, conn.execute(select(workspaces.c.bytes).where(workspaces.c.id == wid)).mappings().one(), more)
                if new or again:
                    progress = {**now["progress"], "files": now["progress"]["files"] + len(new), "bytes": now["progress"]["bytes"] + more}
                    conn.execute(update(imports).where(imports.c.id == iid).values(files=files, listed=now["listed"] + 1, receiving=True, progress=progress))
                    conn.execute(update(workspaces).where(workspaces.c.id == wid).values(bytes=workspaces.c.bytes + more))
            break
        lists.pop((wid, iid), None)
        changed = {"id": iid, "workspace_id": wid, "files": files}
        # Another copy lies at its place until this one is there whole.
        arrivals().expect(changed, [number for number in sorted({*again, *range(len(files) - len(new), len(files))}) if files[number].get("copy") and files[number]["bytes"]])
        return file_views(changed, asked)

    @api.post("/v1/workspaces/{wid}/imports/{iid}/files/known", response_model=list[int | None])
    def find_known_files(wid: str, iid: str, body: Checked[KnownFiles], who: Owner):
        """Which of the files that were chosen again have arrived already: the number of each in the import, or null. They are known by what
        they hold, and not by their names or times."""
        workspace(wid, who)
        record, sizes = listed(wid, iid), {file.bytes for file in body.files}
        numbers = {number for number, file in enumerate(record["files"]) if file["bytes"] in sizes and number not in record["out"]}
        signs = numbers & {file.number for file in body.files if file.number is not None}
        contents = arrivals().contents(record, sorted(signs))
        contents |= arrivals().contents(record, sorted(numbers - signs), {file.content for file in body.files} - {*contents.values()})
        known = {(record["files"][number]["bytes"], content): number for number, content in contents.items()}

        def found(file: KnownFile) -> int | None:
            if file.number in signs and contents.get(file.number, file.content) == file.content:
                return file.number  # also where another one holds the same, or nobody knows what this one holds
            return known.get((file.bytes, file.content))

        return [found(file) for file in body.files]

    @api.delete("/v1/workspaces/{wid}/imports/{iid}/files/{number}", response_model=ImportView)
    def take_out_file(wid: str, iid: str, number: int, who: Owner):
        """Take a file out of an import: one that is too large, or that nobody can read. The others stay as they are, and keep their
        numbers. A reading that has it open goes on with the others."""
        workspace(wid, who)
        with store.transaction() as conn:  # an image may be made of the file at this moment
            touch(conn, wid)
            now = one_import(conn, wid, iid, imports.c.files, imports.c.choices, imports.c.seen, imports.c.progress, imports.c.listed)
            images = conn.execute(select(fields.c.import_key, fields.c.made_of).where(fields.c.import_id == iid).order_by(*FIELD_ORDER)).mappings().all()
            if not 0 <= number < len(now["files"]) or number in now["choices"].get("out", []):
                raise HTTPException(404, "import_file_not_found")
            file = now["files"][number]
            if is_used(file["place"], now["seen"], images):
                raise HTTPException(409, "import_file_has_fields")
            out = {*now["choices"].get("out", []), number}
            progress = {**now["progress"], "files": now["progress"]["files"] - 1, "bytes": now["progress"]["bytes"] - file["bytes"]}
            conn.execute(update(imports).where(imports.c.id == iid).values(
                choices={**now["choices"], "out": sorted(out)}, listed=now["listed"] + 1, progress={**progress, "read": min(progress.get("read", 0), progress["files"])}))
            conn.execute(update(workspaces).where(workspaces.c.id == wid).values(bytes=workspaces.c.bytes - file["bytes"]))
            result = shown(conn, light(conn, wid, iid))
        lists.pop((wid, iid), None)
        arrivals().remove({"id": iid, "workspace_id": wid, "files": now["files"]}, number)
        return result

    @api.put("/v1/workspaces/{wid}/imports/{iid}/files/{number}", response_model=ReceivedView, openapi_extra={"requestBody": {
        "required": True, "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}})
    async def receive_file(wid: str, iid: str, number: int, request: Request, who: Owner, offset: int = Query(0, ge=0)):
        """The bytes of a file from `offset` on, at most `piece_bytes` in one request. The answer says how much has arrived;
        a piece that is sent twice changes nothing."""

        def place():
            workspace(wid, who)
            record = lists.get((wid, iid))
            if record is None or number >= len(record["files"]):
                if len(lists) > 15:
                    lists.clear()
                record = lists[wid, iid] = listed(wid, iid)
            if not 0 <= number < len(record["files"]) or number in record["out"]:
                raise HTTPException(404, "import_file_not_found")
            return record, record["files"][number]["bytes"], received(store, record, number)

        record, size, here = await run_in_threadpool(place)
        if offset > here:
            raise HTTPException(409, "import_piece_missing")

        def write(content: bytearray, at: int) -> None:
            """Two windows may send the same file: they write the same bytes, and the one that is first at the end is done with it."""
            path = arriving_file(store, record, number)
            if not content and at < size or not path.exists() and import_file(store, record, number).is_file():
                return
            # The rest of this file has to fit. One that does not is refused at its first piece, and what fits beside it is taken.
            require_room(size - at)
            try:
                with open(path, "r+b", opener=lambda name, flags: os.open(name, flags | (0 if at else os.O_CREAT), 0o644)) as stream:
                    stream.seek(at)
                    stream.write(content)
                if at + len(content) == size:
                    arrived(store, record, number)
            except FileNotFoundError:
                if import_file(store, record, number).is_file():
                    return
                there = path.parent.is_dir()  # else the import was deleted meanwhile
                raise HTTPException(409 if there else 404, "import_piece_missing" if there else "import_not_found") from None

        kept, at = bytearray(), offset
        try:
            async for chunk in request.stream():
                kept += chunk
                if at + len(kept) - offset > PIECE_BYTES:
                    raise HTTPException(413, "import_piece_too_large")
                if at + len(kept) > size:
                    raise HTTPException(409, "import_file_longer_than_announced")
                if len(kept) >= WRITTEN_AT_ONCE:
                    await run_in_threadpool(write, kept, at)
                    kept, at = bytearray(), at + len(kept)
            await run_in_threadpool(write, kept, at)
        except OSError as problem:
            if ended_by_full_disk(store, problem):
                raise HTTPException(413, "disk_full") from None
            raise
        return {"number": number, "received": max(here, at + len(kept)), "bytes": size}

    @api.post("/v1/workspaces/{wid}/imports/{iid}/start", status_code=202, response_model=ImportView)
    def start_import(wid: str, iid: str, who: Owner):
        """Read what has arrived. A file that has not arrived whole is listed as such, and read after the next start. Starting
        again reads what is new, tries again what failed, and keeps what was read."""
        workspace(wid, who)
        with store.transaction() as conn:
            touch(conn, wid)
            light(conn, wid, iid)
            conn.execute(update(imports).where(imports.c.id == iid).values(receiving=False))
            ask_for_reading(conn, settings, wid, iid, again=True)
            result = shown(conn, light(conn, wid, iid))
        lists.pop((wid, iid), None)
        return result

    @api.put("/v1/workspaces/{wid}/imports/{iid}/arrangement", status_code=202, response_model=ImportView)
    def change_arrangement(wid: str, iid: str, body: Checked[ImportArrangement], who: Owner):
        """Put files together or apart, or use a picture that was set aside. Fields that are no longer made leave the list when
        the new ones are there, all in one step; results that were saved with them stay. A field that is wanted again is the same
        one, with all that was said of it. 409 `import_arrangement_changed` when the import has another `version` by now."""
        workspace(wid, who)
        with store.read() as conn:
            record = one_import(conn, wid, iid, *LIGHT, imports.c.files, imports.c.plan)
            images = conn.execute(select(fields.c.id, fields.c.made_of).where(fields.c.import_id == iid).order_by(*FIELD_ORDER)).mappings().all()
        choices, aside = record["choices"], {one["id"]: one for one in record["found"].get("aside", [])}
        if set(body.change) - {row["id"] for row in images}:
            raise HTTPException(404, "field_not_found")
        out, used = set(choices.get("out", [])), set(choices.get("use", []))
        plan = record["plan"] if body.plan is None else settled(
            body.plan.model_dump(mode="json"), {number: file["path"] for number, file in enumerate(record["files"]) if number not in out})
        use = used if body.use is None else set(body.use)
        if use - used - aside.keys():
            raise HTTPException(404, "import_aside_not_found")

        def made_of(keys: Iterable[str]) -> set[str]:
            """The fields that are made of these pictures."""
            parts = {(mark, at) for key in keys if key in aside for mark, at in aside[key]["parts"]}
            return {row["id"] for row in images if parts.issuperset((mark, at) for mark, at in row["made_of"]["parts"])} if parts else set()

        asked = {"change": sorted({*choices.get("change", []), *body.change} & {row["id"] for row in images}), "use": sorted(use),
                 "back": sorted({*choices.get("back", []), *made_of(used - use)} - made_of(use - used))}
        wanted = {**{name: value for name, value in choices.items() if name not in asked}, **{name: value for name, value in asked.items() if value}}
        with store.transaction() as conn:
            touch(conn, wid)
            now = one_import(conn, wid, iid, imports.c.version, imports.c.listed, imports.c.choices)
            if now["version"] != body.version or now["version"] != record["version"]:
                raise HTTPException(409, "import_arrangement_changed")
            if (plan, wanted) != (record["plan"], choices):
                wanted = {**wanted, **{name: now["choices"][name] for name in ("out", "fields") if name in now["choices"]}}
                conn.execute(update(imports).where(imports.c.id == iid).values(plan=plan, choices=wanted, version=now["version"] + 1))
                if not never_read(conn, iid, body.stopped):
                    ask_for_reading(conn, settings, wid, iid, change=not body.plan)
            return shown(conn, light(conn, wid, iid))

    @api.put("/v1/workspaces/{wid}/reading", status_code=202, response_model=list[ImportView])
    def change_reading(wid: str, body: Checked[ReadingChange], who: Owner):
        """Read fields in another way. New fields take the place of the old ones when all of them are read; until then, and in
        the results that were saved with them, the old ones stay. Answers the imports that are read again."""
        workspace(wid, who)
        choice = None if body.reading is None else body.reading.model_dump(mode="json", exclude_none=True)
        with store.transaction() as conn:
            touch(conn, wid)

            def alike(table):
                """The fields of the form that is asked for, or the one field."""
                own = table.c.import_form == row.import_form if body.scope == "form" else table.c.id == body.field_id
                return conn.execute(select(table.c.import_id, table.c.import_key).where(table.c.workspace_id == wid, table.c.import_id.is_not(None), own)
                                    .order_by(table.c.position, table.c.id)).mappings().all()

            row = conn.execute(select(fields.c.import_id, fields.c.import_form).where(fields.c.workspace_id == wid, fields.c.id == body.field_id)).first()
            if row is None:
                raise HTTPException(404, "field_not_found")
            if row.import_id is None:
                raise HTTPException(409, "field_was_not_imported")
            saved = readings = None
            if body.scope == "form":
                saved = conn.execute(select(workspaces.c.readings).where(workspaces.c.id == wid)).scalar_one() or {}
                readings = {name: value for name, value in saved.items() if name != row.import_form} | ({} if choice is None else {row.import_form: choice})
                conn.execute(update(workspaces).where(workspaces.c.id == wid).values(readings=readings))
            now = alike(fields)
            # One way for the form: what was chosen for a single field of it before gives way, also for one that may come back.
            named = {(one["import_id"], picture_key(one)) for one in (*now, *(alike(replaced_fields) if body.scope == "form" else ()))}
            asked = sorted({one["import_id"] for one in now})
            for iid in asked:
                choices = one_import(conn, wid, iid, imports.c.choices)["choices"]
                own = {name: value for name, value in choices.get("fields", {}).items() if (iid, name) not in named}
                if body.scope == "field" and choice is not None:
                    own[picture_key(now[0])] = choice
                conn.execute(update(imports).where(imports.c.id == iid).values(choices={**choices, "fields": own}))
                if not never_read(conn, iid, body.stopped, news=readings != saved or own != choices.get("fields", {})):
                    ask_for_reading(conn, settings, wid, iid, change=True)
            return [shown(conn, light(conn, wid, iid)) for iid in asked]

    @api.delete("/v1/workspaces/{wid}/imports/{iid}")
    def delete_import(wid: str, iid: str, who: Owner):
        """Forget an import that gave no field, with its files: chosen by mistake, or stopped."""
        workspace(wid, who)
        with store.transaction() as conn:
            record = light(conn, wid, iid)
            if conn.execute(select(fields.c.id).where(fields.c.import_id == iid)).first() is not None:
                raise HTTPException(409, "import_has_fields")
            if conn.execute(select(jobs.c.id).where(jobs.c.revision_id == iid, jobs.c.lease_until > store.now(conn))).first() is not None:
                raise HTTPException(409, "import_is_being_read")
            conn.execute(update(jobs).where(jobs.c.revision_id == iid, jobs.c.state == "queued").values(state="cancelled"))
            conn.execute(delete(waiting_fields).where(waiting_fields.c.import_id == iid))
            conn.execute(delete(imports).where(imports.c.id == iid))
            conn.execute(update(workspaces).where(workspaces.c.id == wid).values(bytes=workspaces.c.bytes - record["progress"]["bytes"]))
        lists.pop((wid, iid), None)
        arrivals().forget(wid, iid)
        return {"deleted": True}


def picture_key(row) -> str:
    """Which picture of its import a field is, however it was read."""
    return row["import_key"].partition(":")[2]


def is_used(place: str, seen: Mapping[str, Any], images: Iterable[Mapping[str, Any]]) -> bool:
    """Whether an image was made of a file, or of what was packed in it, or was read with it."""
    def is_it(mark: str) -> bool:
        return mark == place or mark.startswith(f"{place}/")

    images = [*images]
    if any(is_it(mark) for image in images for mark, _ in image["made_of"]["parts"]):
        return True
    keys = {picture_key(image) for image in images}
    return any(any(map(is_it, record["files"])) and not any(is_it(entry["mark"]) for entry in record["none"])
               and any(picture["key"] in keys for picture in record.get("pictures", ())) for record in seen.values())
