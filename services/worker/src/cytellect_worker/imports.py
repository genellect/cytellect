"""Runs the import of a workspace: the reading of its files in a process of its own (cytellect_analysis.importing), the limits of
that process, and what becomes of the fields that it finds (docs/generic-regions.md, "Imports").

A file may be broken in any way. The process that opens it can end, hang or take all memory, and only the files that were open
then are concerned: they are read once more, with more memory and time, after all others. That they needed too much is said of
the computer, never of the files.
"""
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psutil
from cytellect_analysis.importing import mark_of
from cytellect_analysis.region_contracts import RegionFieldMetadata
from cytellect_api.db import (
    FIELD_ORDER,
    CommitUnanswered,
    attempts,
    fields,
    imports,
    jobs,
    next_position,
    replaced_fields,
    uid,
    workspaces,
)
from cytellect_api.imports import RESERVE_BYTES, import_folder, picture_key
from cytellect_api.replacement import carry_over, inherited
from sqlalchemy import delete, select, update

from .supervision import _stop_attempt_processes, interpreter_flags

# A process that opens files of others gets no key, no address of a service or a database, and of our own settings only those
# that the general reader needs.
SECRETS = re.compile(r"TOKEN|SECRET|PASS|KEY|CREDENTIAL|PROXY|DATABASE|DSN|AUTH|COOKIE|_UR[LI]$|^(?:PG|AWS|GOOGLE|AZURE)", re.I)
NEEDED = frozenset({"CYTELLECT_ENGINE_ASSETS", "CYTELLECT_FIJI_EXECUTABLE"})
PROGRESS_SECONDS, FOUND_SECONDS = 0.5, 2.0  # how often the database hears of the progress, and of the longer lists
START_SECONDS = 300.0  # for the process to load its libraries: on a busy computer that takes longer than any file
# Reasons that may have gone when an import is started again: the files were added, or the computer has more to give.
MAY_CHANGE = frozenset({"companions_missing", "part_of_another", "failed", "memory", "time", "disk_full", "reader_missing"})


class DiskFull(Exception):
    """Nothing more can be written; what was read stays."""


class GivenBack(Exception):
    """The import was cancelled or its workspace deleted, or this worker ends."""


@dataclass(frozen=True)
class Limits:
    memory_mb: int  # of the process and all that it starts
    heap_mb: int  # of the general reader
    silence_s: float  # without a word from it

    @classmethod
    def usual(cls, settings) -> "Limits":
        memory = min(settings.worker_memory_mb, 4096)
        return cls(memory, min(2048, memory // 2), 300)

    @classmethod
    def wide(cls, settings) -> "Limits":
        """For files that needed more: most of what the computer has free now."""
        memory = max(settings.worker_memory_mb, int(psutil.virtual_memory().available * 0.75) // 1024**2)
        return cls(memory, int(memory * 0.6), 1200)


def given(environment: Mapping[str, str]) -> dict[str, str]:
    """What the reading process gets of the environment."""
    return {name: value for name, value in environment.items()
            if name in NEEDED or not name.upper().startswith("CYTELLECT_") and not SECRETS.search(name)}


class Reader:
    """The process that reads one import. It may be started ahead: it loads its libraries and waits."""
    PROGRAM = ("-m", "cytellect_analysis.importing")

    def __init__(self, settings):
        environment = given(os.environ)
        if settings.fiji_executable:
            environment["CYTELLECT_FIJI_EXECUTABLE"] = str(settings.fiji_executable)
        self.process = subprocess.Popen(
            [sys.executable, *interpreter_flags(), *self.PROGRAM], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", env=environment,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0, start_new_session=sys.platform != "win32")
        self.said: queue.Queue[str | None] = queue.Queue()
        self._observed: dict[int, psutil.Process] = {}
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self) -> None:
        for line in self.process.stdout or ():
            self.said.put(line)
        self.said.put(None)

    def ask(self, request: dict[str, Any]) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(request) + "\n")
        self.process.stdin.flush()

    def memory_mb(self) -> float:
        try:
            parent = psutil.Process(self.process.pid)
            tree = [parent, *parent.children(recursive=True)]
            self._observed.update({child.pid: child for child in tree[1:]})
            return sum(one.memory_info().rss for one in tree) / 1024**2
        except psutil.Error:
            return 0.0  # it has ended meanwhile

    def stop(self) -> None:
        if self.process.stdin is not None:
            try:
                self.process.stdin.close()
            except OSError:
                pass
        _stop_attempt_processes(self.process, self._observed)


@dataclass
class Pass:
    """One reading of an import: with the files, the plan and the choices that it has now."""
    store: Any
    settings: Any
    job: dict[str, Any]
    attempt: Path
    ends: Callable[[], bool]
    record: dict[str, Any] = field(init=False)
    rows: list[Any] = field(init=False)  # of the workspace, before
    progress: dict[str, Any] = field(init=False)
    sets: dict[str, dict[str, Any]] = field(default_factory=dict)  # what each set gave: fields, aside, without
    outside: list[dict[str, Any]] = field(default_factory=list)  # files that belong to no set
    held: dict[str, dict[str, Any]] = field(default_factory=dict)  # fields that take the place of others, by their keys
    given_up: dict[str, dict[str, Any]] = field(default_factory=dict)  # sets that needed more than there is
    _said: tuple[float, float] = (0.0, 0.0)

    def __post_init__(self):
        with self.store.read() as conn:
            self.record = dict(conn.execute(select(imports).where(imports.c.id == self.job["revision_id"])).mappings().one())
            self.rows = self._rows(conn)
            self.forms = conn.execute(select(workspaces.c.readings).where(workspaces.c.id == self.record["workspace_id"])).scalar_one() or {}
        self.own = {picture_key(row): row for row in self.rows if row["import_id"] == self.record["id"]}
        self.progress = {**{key: self.record["progress"][key] for key in ("files", "bytes")}, "read": 0}

    def _rows(self, conn) -> list[dict[str, Any]]:
        """The fields of the workspace in their order. The colours of the first ones name those of the others."""
        return [dict(row) for row in conn.execute(select(fields).where(fields.c.workspace_id == self.record["workspace_id"]).order_by(*FIELD_ORDER)).mappings()]

    # --- the request ---

    def request(self, limits: Limits, skip: set[str]) -> dict[str, Any]:
        """What the reading needs to know. Only files that have arrived whole are read."""
        folder = import_folder(self.store, self.record["workspace_id"], self.record["id"], "files")
        files, waiting = list[dict[str, Any]](), list[dict[str, Any]]()
        for file in self.record["files"]:
            place = folder.joinpath(*file["place"].split("/"))
            whole = not file["bytes"] or place.is_file() and place.stat().st_size == file["bytes"]
            (files if whole else waiting).append({"path": file["path"], "place": str(place), "bytes": file["bytes"], "mark": file["place"]})
        self.outside = [{"why": "not_received", "path": one["path"]} for one in waiting]
        choices, found = self.record["choices"], self.record["found"]
        copies, asides = dict[str, tuple[str, str]](), dict[str, list[str]]()
        again = {one.get("set") for one in found.get("without", []) if one["why"] in MAY_CHANGE}
        for one in found.get("aside", []):
            asides.setdefault(one["set"], []).append(one["id"])
        for row in self.rows:
            if reading := row["image_info"].get("reading"):
                name = picture_key(row) if row["import_id"] == self.record["id"] else row["id"]
                copies.setdefault(mark_of([one["sha256"] for one in reading["sources"]], reading["number"]), (name, row["display_name"] or ""))
        return {
            "import_id": self.record["id"], "files": files, "plan": self.record["plan"], "use": choices.get("use", []), "forms": self.forms,
            "single": choices.get("fields", {}), "known": list({json.dumps(one): one for row in self.rows if (one := brief(row["image_info"]))}.values()),
            "done": {key: {"way": row["import_key"].partition(":")[0], "form": row["image_info"]["reading"]["form"], "name": row["display_name"],
                           "image_info": {**row["image_info"], "reading": {**row["image_info"]["reading"], "sources": []}}} for key, row in self.own.items()},
            "settled": {key: count for key, count in found.get("sets", {}).items() if key not in again}, "asides": asides,
            "absent": found.get("absent", {}), "skip": sorted(skip), "copies": copies, "within": str(folder), "out": str(self.attempt / "output"),
            "scratch": str(self.attempt / "scratch"), "keep_free": RESERVE_BYTES, "room": {"heap_mb": limits.heap_mb, "seconds": limits.silence_s}}

    # --- the reading ---

    def run(self, reader: Reader | None) -> None:
        later, wide = set[str](), False
        while True:
            for name in ("output", "scratch"):
                shutil.rmtree(self.attempt / name, ignore_errors=True)
                (self.attempt / name).mkdir(parents=True)
            limits = Limits.wide(self.settings) if wide else Limits.usual(self.settings)
            stopped = self._read(reader or Reader(self.settings), limits, later | set(self.given_up))
            reader = None
            if stopped is None and not later:
                return
            if stopped is None:
                later, wide = set(), True  # the others are read: now those that need more
            elif wide or not stopped[0]:
                if not stopped[0]:
                    raise RuntimeError("import_stopped_before_its_files")
                self.given_up[stopped[0]] = {"why": stopped[2], "path": stopped[1]}
            else:
                later.add(stopped[0])
            self._remember_what_is_there()

    def _remember_what_is_there(self) -> None:
        """Fields that were read before the process was stopped are not read again."""
        with self.store.read() as conn:
            self.rows = self._rows(conn)
        self.own = {picture_key(row): row for row in self.rows if row["import_id"] == self.record["id"]}
        self.record["found"] = self._found()

    def _read(self, reader: Reader, limits: Limits, skip: set[str]) -> tuple[str, str, str] | None:
        """Read what is not there. None at the end; else the set at which the process had to be stopped, its file, and why."""
        self.progress["read"] = 0
        now, path, begun, heard, beat, looked = "", "", False, time.monotonic(), 0.0, 0.0
        try:
            reader.ask(self.request(limits, skip))
            while True:
                if time.monotonic() - beat >= 1:
                    beat = time.monotonic()
                    if self.ends() or not self.store.heartbeat(self.job):
                        raise GivenBack
                if time.monotonic() - looked >= 0.25:
                    looked = time.monotonic()
                    if reader.memory_mb() > limits.memory_mb:
                        return now, path, "memory"
                try:
                    line = reader.said.get(timeout=0.25)
                except queue.Empty:
                    if time.monotonic() - heard > (limits.silence_s if begun else START_SECONDS):
                        return now, path, "time"
                    continue
                heard, begun = time.monotonic(), True
                if line is None:
                    return now, path, "failed"
                event = json.loads(line)
                if "now" in event:
                    now, path = event["set"], event["now"]
                    self.progress["now"] = path.rpartition("/")[2]
                elif "field" in event:
                    self._field(event["field"])
                elif "stopped" in event:
                    return event["set"], path, event["stopped"]
                elif "disk_full" in event:
                    raise DiskFull
                elif "end" in event:
                    return None
                elif "alive" not in event:
                    self._heard(event)
                self._save()
        finally:
            reader.stop()

    def _heard(self, event: dict[str, Any]) -> None:
        self.progress["read"] += event.get("read", 0)
        key = event.get("set")
        if key is None:
            self.outside += event.get("without", [])
        elif event.get("still"):
            self.sets.setdefault(key, self._before(key))
        elif event.get("part"):
            self.sets.pop(key, None)
        else:
            self.sets[key] = {name: event.get(name, []) for name in ("fields", "aside", "without", "absent")}

    def _before(self, key: str) -> dict[str, Any]:
        """What an earlier reading said of a set that needs no other."""
        found = self.record["found"]
        return {"fields": [name for name in self.own if name.rpartition("-")[0] == key],
                **{kind: [one for one in found.get(kind, []) if one.get("set") == key] for kind in ("aside", "without")},
                "absent": found.get("absent", {}).get(key, [])}

    def _found(self) -> dict[str, Any]:
        return {"sets": {key: len(one["fields"]) for key, one in self.sets.items()},
                "absent": {key: one["absent"] for key, one in self.sets.items() if one["absent"]},
                "aside": [{**item, "set": key} for key, one in self.sets.items() for item in one["aside"]],
                "without": [*({**item, "set": key} for key, one in self.sets.items() for item in one["without"]),
                            *({**one, "set": key} for key, one in self.given_up.items()), *self.outside]}

    def _save(self) -> None:
        now, (progress, found) = time.monotonic(), self._said
        if now - progress < PROGRESS_SECONDS:
            return
        values: dict[str, Any] = {"progress": self.progress}
        if now - found >= FOUND_SECONDS:
            values["found"], found = self._found(), now
        with self.store.transaction() as conn:
            self._leased(conn)
            conn.execute(update(imports).where(imports.c.id == self.record["id"]).values(**values))
        self._said = now, found

    def _leased(self, conn) -> None:
        """Nothing is written for a job that another worker has, or that nobody wants any more."""
        job = conn.execute(select(jobs.c.id).where(jobs.c.id == self.job["id"], jobs.c.lease == self.job["lease"], jobs.c.state == "running",
                                                   jobs.c.lease_until > self.store.now(conn))).first()
        if job is None or not self.store.workspace_is_live(
                conn.execute(select(workspaces).where(workspaces.c.id == self.record["workspace_id"])).mappings().first()):
            raise GivenBack

    # --- its fields ---

    def _field(self, found: dict[str, Any]) -> None:
        """Take a field over: at once, or at the end when it takes the place of others."""
        fid = uid()
        target = self.store.safe_path("workspaces", self.record["workspace_id"], "fields", fid)
        target.parent.mkdir(parents=True, exist_ok=True)
        (self.attempt / "output" / found["folder"]).rename(target)
        sources = {one["path"] for one in found["image_info"]["reading"]["sources"]}
        if found["key"] in self.own or any(sources & {one["path"] for one in row["image_info"]["reading"]["sources"]} for row in self.own.values()
                                           if picture_key(row).rpartition("-")[0] != found["key"].rpartition("-")[0]):
            self._forget(self.held.pop(found["key"], None))
            self.held[found["key"]] = {**found, "id": fid}
            return
        keep = False
        try:
            with self.store.transaction() as conn:
                self._leased(conn)
                conn.execute(fields.insert().values(**self._row(found, fid), position=next_position(conn, self.record["workspace_id"])))
                conn.execute(update(imports).where(imports.c.id == self.record["id"]).values(progress=self.progress))
            keep = True
        except CommitUnanswered:
            keep = True
            raise
        finally:
            if not keep:
                shutil.rmtree(target, ignore_errors=True)

    def _row(self, found: dict[str, Any], fid: str) -> dict[str, Any]:
        return {"id": fid, "workspace_id": self.record["workspace_id"], "metadata": RegionFieldMetadata().model_dump(mode="json"),
                "image_info": found["image_info"], "synthetic": False, "client_upload_id": None, "upload_fingerprint": None,
                "display_name": found["name"], "import_id": self.record["id"], "import_key": f"{found['way']}:{found['key']}"}

    def _forget(self, held: dict[str, Any] | None) -> None:
        if held is not None:
            shutil.rmtree(self.store.safe_path("workspaces", self.record["workspace_id"], "fields", held["id"]), ignore_errors=True)

    def finish(self) -> bool:
        """The new fields take the place of the old ones, and the job ends, in one transaction. False when more was asked for
        meanwhile: then the import is read once more, and these are the old ones."""
        iid, there = self.record["id"], {key for one in self.sets.values() for key in one["fields"]}
        came = [self._row(found, found["id"]) for found in self.held.values()]
        with self.store.transaction() as conn:
            self._leased(conn)
            before = self._rows(conn)
            kept = [*(row for row in before if row["import_id"] == iid and picture_key(row) not in self.held and (
                picture_key(row) in there or picture_key(row).rpartition("-")[0] in self.given_up)), *came]
            stays = {row["id"] for row in kept}
            gone = {row["id"]: row for row in before if row["import_id"] == iid and row["id"] not in stays}
            after = successors(gone, kept)
            places = {fid: position for position, fid in enumerate(in_place(before, gone, came))}
            rows = {row["id"]: row for row in kept}
            for fid, name in after.items():
                if name is not None:
                    rows[name] = {**rows[name], **inherited(gone[fid], rows[name])}
            if came:
                conn.execute(fields.insert(), [{**rows[row["id"]], "position": places[row["id"]]} for row in came])
            if gone:
                conn.execute(replaced_fields.insert(), [{**row, "replaced_by": after[fid]} for fid, row in gone.items()])
                conn.execute(delete(fields).where(fields.c.id.in_(list(gone))))
                carry_over(conn, self.record["workspace_id"], after, {**gone, **rows})
            for row in before:  # what was there: a condition that it takes over, and its place among the images
                values = {name: rows[row["id"]][name] for name in ("metadata", "image_info") if row["id"] in rows and rows[row["id"]][name] != row[name]}
                if came and row["id"] in places and places[row["id"]] != row["position"]:
                    values["position"] = places[row["id"]]
                if values:
                    conn.execute(update(fields).where(fields.c.id == row["id"]).values(**values))
            self.progress.pop("now", None)
            conn.execute(update(imports).where(imports.c.id == iid).values(found=self._found(), progress=self.progress))
            self.held = {}
            if conn.execute(select(imports.c.revised).where(imports.c.id == iid)).scalar_one() != self.record["revised"]:
                return False
            conn.execute(update(jobs).where(jobs.c.id == self.job["id"]).values(state="succeeded", error=None, lease_until=0))
            return True

    def discard(self) -> None:
        for found in self.held.values():
            self._forget(found)


def brief(info) -> dict[str, Any] | None:
    """What tells the colours of a field apart (colour_identity.py)."""
    if info.get("kind") != "region-2d":
        return None
    return {"channels": info["channels"], "reading": {"colours": (info.get("reading") or {}).get("colours", [])}}


def made_of(row) -> set[str]:
    return {one["path"] for one in row["image_info"]["reading"]["sources"]}


def successors(gone, kept) -> dict[str, str | None]:
    """The field that takes the place of each old one: the same picture, or the one that is made of the most of its files."""
    same, files = {picture_key(row): row["id"] for row in kept}, {row["id"]: made_of(row) for row in kept}
    after: dict[str, str | None] = {}
    for fid, row in gone.items():
        after[fid] = same.get(picture_key(row))
        if after[fid] is None:
            mine = made_of(row)
            best = max(files, key=lambda name: len(mine & files[name]), default=None)
            after[fid] = best if best is not None and mine & files[best] else None
    return after


def in_place(before, gone, came) -> list[str]:
    """The order of the images of a workspace after another reading: a new field stands where that one stood which was made of the
    same picture, or of the same files."""
    keys, order = {picture_key(row) for row in gone.values()}, list[str]()
    waiting = {row["id"]: row for row in came}
    same = {picture_key(row): row["id"] for row in came}
    others = {fid: made_of(row) for fid, row in waiting.items() if picture_key(row) not in keys}
    for row in before:
        if row["id"] not in gone:
            order.append(row["id"])
            continue
        own = same.get(picture_key(row))
        here = [own] if own is not None and own in waiting else [fid for fid, files in others.items() if fid in waiting and files & made_of(row)]
        order += here
        for fid in here:
            del waiting[fid]
    return [*order, *waiting]


def run_import(store, settings, job, ends: Callable[[], bool] = lambda: False, reader: Reader | None = None) -> None:
    """Run a job of kind "import" to its end, and say in the database how it ended."""
    attempt, error, reading = store.safe_path("runs", job["lease"]), "import_failed", None
    try:
        with store.transaction() as conn:
            conn.execute(attempts.insert().values(id=job["lease"], workspace_id=job["workspace_id"], job_id=job["id"], created=time.time()))
        attempt.mkdir(parents=True)
        while True:
            if shutil.disk_usage(store.root).free < RESERVE_BYTES:
                raise DiskFull
            reading = Pass(store, settings, job, attempt, ends)
            reading.run(reader)
            reader = None
            if reading.finish():
                return
    except DiskFull:
        error = "disk_full"
    except GivenBack:
        error = ""
    except Exception:
        pass  # its message may hold names of files
    finally:
        if reader is not None:
            reader.stop()
        if reading is not None:
            reading.discard()
        shutil.rmtree(attempt, ignore_errors=True)
    with store.transaction() as conn:
        mine = (jobs.c.id == job["id"], jobs.c.lease == job["lease"])
        if error:
            conn.execute(update(jobs).where(*mine, jobs.c.state == "running").values(state="failed", error=error))
        elif ends():  # the next worker goes on with it
            conn.execute(update(jobs).where(*mine, jobs.c.state == "running").values(state="queued", lease=None, attempts=job["attempts"] - 1))
        conn.execute(update(jobs).where(*mine).values(lease_until=0))


def import_loop(store, settings, stopped, poll_seconds=0.1) -> None:
    """Read the imports one after the other, beside the analyses, until the worker ends."""
    reader = None
    try:
        while not stopped.is_set():
            if reader is None or reader.process.poll() is not None:
                reader = Reader(settings)  # ahead: a researcher waits for the first picture
            job = store.claim_import()
            if job is None:
                stopped.wait(poll_seconds)
                continue
            ready, reader = reader, None
            run_import(store, settings, job, stopped.is_set, ready)
    finally:
        if reader is not None:
            reader.stop()

