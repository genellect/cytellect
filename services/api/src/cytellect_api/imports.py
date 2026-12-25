"""Imports: whatever files a researcher chooses, and the fields that are read from them (docs/generic-regions.md, "Imports").

The screen announces the files, sends each of them, and starts the reading. A job of the worker reads them and registers every
field as soon as it has it. Nothing is judged here and no answer is needed to go on: the type, the colours, the side and the
number of files have no limit; the room on the disk is the only end.
"""
import errno
import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from typing import Annotated, Any, Literal

from cytellect_analysis.import_files import places
from cytellect_analysis.import_words import aside_reason, no_picture_words, problem_words
from cytellect_analysis.reading_contracts import ChosenPath, ImportPlan, ReadingChoice
from cytellect_analysis.region_contracts import Id
from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, update
from starlette.concurrency import run_in_threadpool

from .db import FIELD_ORDER, CommitUnanswered, fields, imports, jobs, replaced_fields, uid, workspaces

# The most that one request carries of a file. A larger file is sent in several, one after the other: a connection that
# breaks then costs little, and every way to the server lets it pass.
PIECE_BYTES = 64 * 1024**2
# Left free on the disk, for the database, which records what happened, and for the system.
RESERVE_BYTES = 512 * 1024**2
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
    plan: ImportPlan | None = Field(default=None, description="Instead of the plan that was sent")
    use: list[Annotated[str, Field(min_length=1, max_length=100)]] | None = Field(
        default=None, description="The ids of all pictures that are used although they were set aside")


class ReadingChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field_id: Id = Field(description="The field that is looked at")
    scope: Literal["form", "field"] = Field(
        default="form", description="Every field of its form in this workspace, those that are added later too, or this one alone")
    reading: ReadingChoice | None = Field(description="Null: back to the usual way (for one field: to that of its form)")


ImportState = Literal["receiving", "queued", "reading", "done", "failed", "cancelled"]
Aside = Literal["regions", "overview", "reduced", "tiles", "overlay", "snapshot", "projection", "computed", "repeats", "reference", "copy", "instead"]
Nothing = Literal["not_an_image", "format_not_read_yet", "companions_missing", "part_of_another", "empty", "cut_off", "damaged", "failed", "memory",
                  "time", "password", "archive", "reader_missing", "not_received", "disk_full"]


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
    needs: list[str] = Field(default_factory=list, description="Names of the files or folders that belong to them and were not chosen")
    kept: bool = Field(default=False, description="An image of them is there all the same: from an earlier reading, or read in another way "
                                                  "than the one that was chosen")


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
    job_id: str | None = Field(description="The job that reads it, for cancelling")
    piece_bytes: int = Field(default=PIECE_BYTES, description="The most that one request carries of a file")
    progress: ImportProgress
    fields: list[ImportedField]
    aside: list[SetAside]
    without_picture: list[WithoutPicture]
    problem: ImportProblem | None = None


def import_folder(store, wid: str, iid: str, *more: str):
    """Short, because Windows takes about 260 characters for a path and the files keep their own names below it."""
    return store.safe_path("workspaces", wid, "imports", iid[:8], *more)


def import_file(store, record, number: int) -> Path:
    """The place of a file that has arrived whole. Until then it lies where no reader looks (arriving_file)."""
    return import_folder(store, record["workspace_id"], record["id"], "files", *record["files"][number]["place"].split("/"))


def arriving_file(store, record, number: int) -> Path:
    return import_folder(store, record["workspace_id"], record["id"], "arriving", str(number))


def received(store, record, number: int) -> int:
    for path in (import_file(store, record, number), arriving_file(store, record, number)):
        try:
            return path.stat().st_size
        except (FileNotFoundError, NotADirectoryError):
            continue
    return 0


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


# What the researcher can do something about comes first.
REASONS = ("companions_missing", "part_of_another", "not_received", "cut_off", "empty", "damaged", "failed", "memory", "time", "disk_full", "password",
           "archive", "reader_missing", "format_not_read_yet", "not_an_image")


def without_picture(found) -> list[dict[str, Any]]:
    """Files that gave no picture, one entry for each reason."""
    groups: dict[tuple, dict[str, Any]] = {}
    for one in found.get("without", []):
        size = one.get("bytes") if (one.get("bytes") or 1000) < 1000 else None
        kept, chosen = bool(one.get("kept")), bool(one.get("chosen"))
        entry = groups.setdefault((one["why"], one.get("form"), tuple(one.get("needs", ())), size, kept, chosen),
                                  {"why": one["why"], "files": [], "needs": one.get("needs", []), "kept": kept})
        entry["files"].append(one["path"])
    for (why, form, needs, size, kept, chosen), entry in groups.items():
        entry["reason"], entry["next"] = no_picture_words(why, names=entry["files"], needs=needs, form=form, size=size, kept=kept, chosen=chosen)
    return sorted(groups.values(), key=lambda entry: REASONS.index(entry["why"]))


def ask_for_reading(conn, wid: str, iid: str) -> None:
    """Queue the reading of an import. While one runs it is only noted: that one goes on with what was asked meanwhile."""
    conn.execute(update(imports).where(imports.c.id == iid).values(revised=imports.c.revised + 1))
    waiting = select(jobs.c.id).where(jobs.c.revision_id == iid, jobs.c.kind == "import", jobs.c.state.in_(["queued", "running"]))
    if conn.execute(waiting).first() is None:
        conn.execute(jobs.insert().values(id=uid(), workspace_id=wid, revision_id=iid, kind="import", state="queued", payload={},
                                          created=time.time(), attempts=0))


def import_view(conn, record, fields_from: int = 0) -> dict[str, Any]:
    """An import as the API answers it. ``record`` needs no list of files."""
    iid = record["id"]
    job = conn.execute(select(jobs.c.id, jobs.c.state, jobs.c.error).where(jobs.c.revision_id == iid, jobs.c.kind == "import")
                       .order_by(jobs.c.created.desc(), jobs.c.id)).first()
    states: dict[str, ImportState] = {"queued": "queued", "running": "reading", "succeeded": "done", "failed": "failed", "cancelled": "cancelled"}
    reading = fields.c.image_info["reading"]
    live = conn.execute(select(fields.c.id, fields.c.display_name, reading["form"].as_string().label("form"),
                               reading["sources"][0]["path"].as_string().label("path"))
                        .where(fields.c.import_id == iid).order_by(*FIELD_ORDER)).all()
    after = {row.id: row.replaced_by for row in conn.execute(
        select(replaced_fields.c.id, replaced_fields.c.replaced_by).where(replaced_fields.c.import_id == iid)
        .order_by(replaced_fields.c.position, replaced_fields.c.id))}
    replaces: dict[str | None, list[str]] = {}
    for old, new in after.items():
        while new in after:
            new = after[new]
        replaces.setdefault(new, []).append(old)
    progress, found, used = record["progress"], record["found"], set(record["choices"].get("use", []))
    return {
        "id": iid, "client_import_id": record["client_import_id"], "created": record["created"], "job_id": job.id if job else None,
        "state": "receiving" if record["receiving"] or job is None else states[job.state],
        "progress": {"read": 0, **progress, "fields": len(live)},
        "fields": [{"field_id": row.id, "name": row.display_name, "path": row.path, "form": row.form, "replaces": replaces.get(row.id, [])}
                   for row in live[fields_from:]],
        "aside": [{**one, "reason": aside_reason(one["why"], one.get("of"), one.get("count", 1)), "used": one["id"] in used}
                  for one in found.get("aside", [])],
        "without_picture": without_picture(found),
        "problem": (dict(zip(("code", "reason", "next"), (job.error, *problem_words(job.error)), strict=True))
                    if job is not None and job.state == "failed" else None),
    }


# Everything but what can be long: the list of files, the plan, and what was seen in the files.
LIGHT = [column for column in imports.c if column.name not in ("files", "plan", "seen")]


def register_import_routes(api, store, settings, owner, workspace, touch):
    Owner = Annotated[str, Depends(owner)]
    lists: dict[tuple[str, str], list[dict]] = {}  # the files of the imports that arrive now: every piece asks for one of them

    def light(conn, wid, iid):
        record = conn.execute(select(*LIGHT).where(imports.c.id == iid, imports.c.workspace_id == wid)).mappings().first()
        if record is None:
            raise HTTPException(404, "import_not_found")
        return record

    def answer(wid, iid, fields_from=0):
        with store.read() as conn:
            return import_view(conn, light(conn, wid, iid), fields_from)

    def listed(wid, iid):
        record = store.one(imports, id=iid, workspace_id=wid)
        if record is None:
            raise HTTPException(404, "import_not_found")
        return {"id": iid, "workspace_id": wid, "files": record["files"]}

    def announced(files, before=(), round_=0):
        """``round_``: how many readings there were before these files came. What was there before keeps its place (rule 2)."""
        found = places([file.path for file in files], [(file["path"], file["place"]) for file in before])
        return [{**file.model_dump(), "place": place, "round": round_} for file, place in zip(files, found, strict=True)]

    def file_view(store, record, number):
        file = record["files"][number]
        return {"number": number, "path": file["path"], "bytes": file["bytes"], "modified": file["modified"], "received": received(store, record, number)}

    def require_room(needed: int) -> None:
        if shutil.disk_usage(store.root).free - needed < RESERVE_BYTES:
            raise HTTPException(413, "disk_full")

    @api.post("/v1/workspaces/{wid}/imports", status_code=202, response_model=ImportView)
    def add_import(wid: str, body: ImportRequest, who: Owner):
        """Announce the files that were chosen. The same `client_import_id` with the same files gives the same import."""
        workspace(wid, who)
        if settings.demo:
            raise HTTPException(403, "demo_uploads_disabled")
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
                return import_view(conn, earlier)
        total = sum(file.bytes for file in body.files)
        require_room(total)
        iid = uid()
        while import_folder(store, wid, iid).exists():
            iid = uid()
        folder = import_folder(store, wid, iid)
        files = announced(body.files)
        for part in ("files", "arriving"):
            (folder / part).mkdir(parents=True)
        keep = False
        try:
            with store.transaction() as conn:
                touch(conn, wid)
                earlier = known(conn)
                if earlier is not None:
                    return import_view(conn, earlier)
                if any(info.get("kind") != "region-2d" for info in conn.execute(select(fields.c.image_info).where(fields.c.workspace_id == wid)).scalars()):
                    raise HTTPException(409, "workflow_kind_mismatch")
                conn.execute(imports.insert().values(
                    id=iid, workspace_id=wid, client_import_id=body.client_import_id, fingerprint=fingerprint, created=time.time(),
                    files=files, plan=asked["plan"], choices={}, receiving=True, revised=0, progress={"files": len(files), "bytes": total}, found={}, seen={}))
                conn.execute(update(workspaces).where(workspaces.c.id == wid).values(bytes=workspaces.c.bytes + total))
                result = import_view(conn, light(conn, wid, iid))
            keep = True
            return result
        except CommitUnanswered:
            keep = True
            raise
        finally:
            if not keep:
                shutil.rmtree(folder, ignore_errors=True)

    @api.get("/v1/workspaces/{wid}/imports", response_model=list[ImportView])
    def list_imports(wid: str, who: Owner):
        workspace(wid, who)
        with store.read() as conn:
            rows = conn.execute(select(*LIGHT).where(imports.c.workspace_id == wid).order_by(imports.c.created, imports.c.id)).mappings().all()
            return [import_view(conn, row) for row in rows]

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
        return [file_view(store, record, number) for number in range(len(record["files"]))]

    @api.post("/v1/workspaces/{wid}/imports/{iid}/files", status_code=202, response_model=list[ImportFileView])
    def add_import_files(wid: str, iid: str, body: MoreFiles, who: Owner):
        """Add files to an import, such as a folder that one of them needs. A file that is there already (the same path, bytes
        and time of change) keeps its number; one without a time of change is always another file. Answers the asked files in
        their order; start the reading again when they have been sent."""
        workspace(wid, who)
        require_room(sum(file.bytes for file in body.files))
        with store.transaction() as conn:
            touch(conn, wid)
            record = conn.execute(select(imports).where(imports.c.id == iid, imports.c.workspace_id == wid)).mappings().first()
            if record is None:
                raise HTTPException(404, "import_not_found")
            files = list(record["files"])
            known = {(file["path"], file["bytes"], file["modified"]): number for number, file in enumerate(files) if file["modified"] is not None}
            asked, new = list[int](), list[ImportFile]()
            for file in body.files:
                number = known.get((file.path, file.bytes, file.modified), len(files) + len(new))
                if number == len(files) + len(new):
                    new.append(file)
                    if file.modified is not None:
                        known[file.path, file.bytes, file.modified] = number
                asked.append(number)
            files += announced(new, files, record["found"].get("round", -1) + 1)
            if new:
                more = sum(file.bytes for file in new)
                progress = {**record["progress"], "files": len(files), "bytes": record["progress"]["bytes"] + more}
                conn.execute(update(imports).where(imports.c.id == iid).values(files=files, receiving=True, progress=progress))
                conn.execute(update(workspaces).where(workspaces.c.id == wid).values(bytes=workspaces.c.bytes + more))
        changed = {"id": iid, "workspace_id": wid, "files": files}
        return [file_view(store, changed, number) for number in asked]

    @api.put("/v1/workspaces/{wid}/imports/{iid}/files/{number}", response_model=ReceivedView, openapi_extra={"requestBody": {
        "required": True, "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}})
    async def receive_file(wid: str, iid: str, number: int, request: Request, who: Owner, offset: int = Query(0, ge=0)):
        """The bytes of a file from `offset` on, at most `piece_bytes` in one request. The answer says how much has arrived;
        a piece that is sent twice changes nothing."""

        def place():
            workspace(wid, who)
            files = lists.get((wid, iid), [])
            if not 0 <= number < len(files):
                if len(lists) > 15:
                    lists.clear()
                files = lists[wid, iid] = listed(wid, iid)["files"]
            if not 0 <= number < len(files):
                raise HTTPException(404, "import_file_not_found")
            record = {"id": iid, "workspace_id": wid, "files": files}
            return record, files[number]["bytes"], received(store, record, number)

        record, size, here = await run_in_threadpool(place)
        if offset > here:
            raise HTTPException(409, "import_piece_missing")

        def write(content: bytearray, at: int) -> None:
            """Two windows may send the same file: they write the same bytes, and the one that is first at the end is done with it."""
            if not content and size or import_file(store, record, number).is_file():
                return
            require_room(len(content))
            path = arriving_file(store, record, number)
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
            if problem.errno in (errno.ENOSPC, errno.EDQUOT):
                raise HTTPException(413, "disk_full") from None
            raise
        return {"number": number, "received": max(here, at + len(kept)), "bytes": size}

    @api.post("/v1/workspaces/{wid}/imports/{iid}/start", status_code=202, response_model=ImportView)
    def start_import(wid: str, iid: str, who: Owner):
        """Read what has arrived. A file that has not arrived whole is listed as such, and read after the next start. Starting
        again reads what is new and keeps what was read."""
        workspace(wid, who)
        with store.transaction() as conn:
            touch(conn, wid)
            light(conn, wid, iid)
            conn.execute(update(imports).where(imports.c.id == iid).values(receiving=False))
            ask_for_reading(conn, wid, iid)
            result = import_view(conn, light(conn, wid, iid))
        lists.pop((wid, iid), None)
        return result

    @api.put("/v1/workspaces/{wid}/imports/{iid}/arrangement", status_code=202, response_model=ImportView)
    def change_arrangement(wid: str, iid: str, body: ImportArrangement, who: Owner):
        """Put files together or apart, or use a picture that was set aside. Fields that are no longer made leave the list when
        the new ones are there; results that were saved with them stay."""
        workspace(wid, who)
        with store.transaction() as conn:
            touch(conn, wid)
            record = light(conn, wid, iid)
            changed: dict[str, Any] = {} if body.plan is None else {"plan": body.plan.model_dump(mode="json")}
            if body.use is not None:
                if set(body.use) - {one["id"] for one in record["found"].get("aside", [])}:
                    raise HTTPException(404, "import_aside_not_found")
                changed["choices"] = {**record["choices"], "use": sorted(set(body.use))}
            if changed:
                conn.execute(update(imports).where(imports.c.id == iid).values(**changed))
                ask_for_reading(conn, wid, iid)
            return import_view(conn, light(conn, wid, iid))

    @api.put("/v1/workspaces/{wid}/reading", status_code=202, response_model=list[ImportView])
    def change_reading(wid: str, body: ReadingChange, who: Owner):
        """Read fields in another way. New fields take the place of the old ones when all of them are read; until then, and in
        the results that were saved with them, the old ones stay. Answers the imports that are read again."""
        workspace(wid, who)
        with store.transaction() as conn:
            touch(conn, wid)
            rows = conn.execute(select(fields).where(fields.c.workspace_id == wid).order_by(*FIELD_ORDER)).mappings().all()
            forms = {row["id"]: row["image_info"]["reading"]["form"] for row in rows if row["import_id"] is not None}
            if body.field_id not in {row["id"] for row in rows}:
                raise HTTPException(404, "field_not_found")
            if body.field_id not in forms:
                raise HTTPException(409, "field_was_not_imported")
            form = forms[body.field_id]
            choice = None if body.reading is None else body.reading.model_dump(mode="json", exclude_none=True)
            alike = [row for row in rows if forms.get(row["id"]) == form and (body.scope == "form" or row["id"] == body.field_id)]
            if body.scope == "form":
                saved = conn.execute(select(workspaces.c.readings).where(workspaces.c.id == wid)).scalar_one() or {}
                readings = {name: value for name, value in saved.items() if name != form} | ({} if choice is None else {form: choice})
                conn.execute(update(workspaces).where(workspaces.c.id == wid).values(readings=readings))
            asked = sorted({row["import_id"] for row in alike})
            for iid in asked:
                record = light(conn, wid, iid)
                # One way for the form: what was chosen for a single field of it before gives way.
                own = {name: value for name, value in record["choices"].get("fields", {}).items()
                       if name not in {picture_key(row) for row in alike if row["import_id"] == iid}}
                if body.scope == "field" and choice is not None:
                    own[picture_key(alike[0])] = choice
                conn.execute(update(imports).where(imports.c.id == iid).values(choices={**record["choices"], "fields": own}))
                ask_for_reading(conn, wid, iid)
            return [import_view(conn, light(conn, wid, iid)) for iid in asked]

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
            conn.execute(delete(imports).where(imports.c.id == iid))
            conn.execute(update(workspaces).where(workspaces.c.id == wid).values(bytes=workspaces.c.bytes - record["progress"]["bytes"]))
        lists.pop((wid, iid), None)
        forgotten(import_folder(store, wid, iid))
        return {"deleted": True}


def picture_key(row) -> str:
    """Which picture of its import a field is, however it was read."""
    return row["import_key"].partition(":")[2]
