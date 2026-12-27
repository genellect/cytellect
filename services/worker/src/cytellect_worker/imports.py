"""Runs the import of a workspace: the reading of its files in a process of its own (cytellect_analysis.importing), the limits of
that process, and what becomes of the images that are there (docs/generic-regions.md, "Imports").

A file may be broken in any way. The process that opens it can end, hang or take all memory, and only what it had open then is
concerned: it is read once more, with more memory and time, after all others and when these are there. After that it is tried again
only when the researcher starts the import again. That it needed too much is said of the computer, never of the file.
"""
import contextlib
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psutil
from cytellect_analysis.import_words import MAY_HAVE_GONE
from cytellect_analysis.region_contracts import RegionFieldMetadata
from cytellect_api.capacity import RESERVE_BYTES, disk_is_full, ended_by_full_disk
from cytellect_api.channel_assignments import assignments_at, entries_of
from cytellect_api.db import (
    FIELD_ORDER,
    attempts,
    fields,
    imports,
    in_pieces,
    jobs,
    next_position,
    replaced_fields,
    revisions,
    uid,
    workspaces,
)
from cytellect_api.imports import (
    arrived_files,
    import_folder,
    moved,
    picture_key,
)
from cytellect_api.replacement import Back, Moves, carry_over, inherited, said_of
from sqlalchemy import bindparam, delete, select, update

from .supervision import _stop_attempt_processes, interpreter_flags

# What a process that opens files of others gets of the environment: what a program needs to start, and of our own settings those
# of the general reader. No key, no address of a service or a database is among them.
GIVEN = frozenset("""PATH HOME USER LOGNAME SHELL LANG LANGUAGE LC_ALL LC_CTYPE LC_NUMERIC TZ TMPDIR TEMP TMP LD_LIBRARY_PATH DYLD_LIBRARY_PATH
    DYLD_FALLBACK_LIBRARY_PATH SYSTEMROOT SYSTEMDRIVE WINDIR COMSPEC PATHEXT USERPROFILE HOMEDRIVE HOMEPATH APPDATA LOCALAPPDATA PROGRAMDATA
    PROGRAMFILES NUMBER_OF_PROCESSORS PROCESSOR_ARCHITECTURE OS PYTHONPATH PYTHONHOME PYTHONUTF8 PYTHONIOENCODING PYTHONDONTWRITEBYTECODE VIRTUAL_ENV
    JAVA_HOME OMP_NUM_THREADS OPENBLAS_NUM_THREADS MKL_NUM_THREADS NUMEXPR_NUM_THREADS CYTELLECT_ENGINE_ASSETS CYTELLECT_FIJI_EXECUTABLE""".split())
NOTHING_SAID = RegionFieldMetadata().model_dump(mode="json")  # of an image: neither condition nor sample
PROGRESS_SECONDS, FOUND_SECONDS, SEEN_SECONDS = 0.5, 2.0, 15.0  # how often the database hears of the progress, and of the longer lists
LONGEST_PAUSE = 60.0  # seconds before a process that waits ahead is started again; one that lived so long was a good one
START_SECONDS = 300.0  # for the process to load its libraries: on a busy computer that takes longer than any file
type Part = tuple[str, int]  # a file, and the number of the picture in it


class DiskFull(Exception):
    """Nothing more can be written; what was read stays."""


class GivenBack(Exception):
    """The import was cancelled or its workspace deleted, or this worker ends."""


class AskedMeanwhile(Exception):
    """Something was asked for that does not wait for what is read now."""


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
    return {name: value for name, value in environment.items() if name.upper() in GIVEN}


class Reader:
    """The process that reads one import. It may be started ahead: it loads its libraries and waits."""
    PROGRAM = ("-m", "cytellect_analysis.importing")

    def __init__(self, settings):
        environment = given(os.environ)
        if settings.fiji_executable:
            environment["CYTELLECT_FIJI_EXECUTABLE"] = str(settings.fiji_executable)
        self.process = subprocess.Popen(
            [sys.executable, *interpreter_flags(), *self.PROGRAM], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", env=environment,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0, start_new_session=sys.platform != "win32")
        self.started = time.monotonic()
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
class Carried:
    """What a job knows from one reading of its import to the next."""
    request: tuple[Any, ...] = ()  # what was asked for when they were read
    stopped: bool = False  # something in it needed more than the usual limits, and is still to be read with more
    lost: dict[str, str] = field(default_factory=dict)  # files and pictures that nothing is enough for, and why
    ready: dict[str, dict[str, Any]] = field(default_factory=dict)  # images that are read and wait for the end, by their pictures
    made: dict[str, str] = field(default_factory=dict)  # images that were added since the last end, by their pictures
    read: int = 0  # files that it is done with
    started: int = 0  # how often the researcher has started the import
    tried: int = 0  # and for which of these starts all that had failed was tried again


@dataclass
class Pass:
    """One reading of an import: with the files, the plan and the choices that it has now."""
    store: Any
    settings: Any
    job: dict[str, Any]
    attempt: Path
    ends: Callable[[], bool]
    carried: Carried = field(default_factory=Carried)
    record: dict[str, Any] = field(init=False)
    rows: list[dict[str, Any]] = field(init=False)  # of the workspace
    former: dict[str, dict[str, Any]] = field(init=False)  # images that others took the place of
    forms: dict[str, Any] = field(init=False)
    slow: dict[str, str] = field(init=False)  # files and pictures that the usual limits were not enough for, and why
    sets: dict[str, dict[str, Any]] = field(default_factory=dict)  # what was seen in each set of files, and what became of it so far
    outside: list[dict[str, Any]] = field(default_factory=list)  # files that belong to no set
    told: dict[str, Any] = field(default_factory=dict)  # what the reading said at its end
    _said: tuple[float, float, float] = (0.0, 0.0, 0.0)
    _beat: float = 0.0
    _now: dict[str, Any] = field(default_factory=dict)
    _counted: int = 0
    _unsaved: bool = False

    def __post_init__(self):
        self._load()
        if self.carried.request != (self.record["revised"], self.forms):  # what was read for another request is not what is wanted now
            for found in self.carried.ready.values():
                self._forget(found)
            self.carried.request, self.carried.ready, self.carried.made, self.carried.read = (self.record["revised"], self.forms), {}, {}, 0
        if self.carried.started != self._started:
            self.carried.started, self.carried.lost = self._started, {}

    def _load(self) -> None:
        iid = self.job["revision_id"]
        with self.store.read() as conn:
            self.record = dict(conn.execute(select(imports).where(imports.c.id == iid)).mappings().one())
            wid = self.record["workspace_id"]
            # In their order: the colours of the first images name those of the others.
            self.rows = [dict(row) for row in conn.execute(select(fields).where(fields.c.workspace_id == wid).order_by(*FIELD_ORDER)).mappings()]
            self.former = {row["id"]: dict(row) for row in conn.execute(
                select(replaced_fields).where(replaced_fields.c.workspace_id == wid, replaced_fields.c.import_id.is_not(None))
                .order_by(replaced_fields.c.replaced_at, replaced_fields.c.id)).mappings()}
            self._used = {(row.id, key) for row in conn.execute(select(imports.c.id, imports.c.choices).where(imports.c.workspace_id == wid).order_by(imports.c.id))
                          for key in row.choices.get("use", ())}
            self.forms = self._forms(conn)
            self.given = entries_of(assignments_at(conn, wid))
            self._started = (conn.execute(select(jobs.c.payload).where(jobs.c.id == self.job["id"])).scalar_one() or {}).get("again", 0)
        self.slow = self.record["found"].get("slow", {})
        self.places = {file["place"]: number for number, file in enumerate(self.record["files"])}

    def _forms(self, conn) -> dict[str, Any]:
        return conn.execute(select(workspaces.c.readings).where(workspaces.c.id == self.record["workspace_id"])).scalar_one() or {}

    # --- the request ---

    def request(self, limits: Limits, wide: bool, again: str) -> dict[str, Any]:
        """What the reading needs to know. Only files that have arrived whole are read."""
        iid, choices = self.record["id"], self.record["choices"]
        files, coming, out = list[dict[str, Any]](), dict[int, str](), set(choices.get("out", ()))
        there, below = arrived_files(self.store, self.record), import_folder(self.store, self.record["workspace_id"], iid, "files")
        for number, file in enumerate(self.record["files"]):
            if number in out:
                continue
            if file["bytes"] and not there.get(number, (0, False))[1]:
                coming[number] = file["path"]
            else:
                files.append({"path": file["path"], "place": str(below.joinpath(*file["place"].split("/"))), "bytes": file["bytes"], "mark": file["place"],
                              "number": number, "copy": file.get("copy", 0)})
        self.outside = [{"why": "not_received", "path": path, "marks": [self.record["files"][number]["place"]], "numbers": [number]} for number, path in coming.items()]
        asked = {**dict.fromkeys(choices.get("change", ()), "change"), **dict.fromkeys(choices.get("back", ()), "back")}
        made = {*self.carried.made.values()}
        rows = [{**told_of(row), "asked": asked.get(row["id"], ""), "new": row["id"] in made, "waits": False} for row in self.rows if row["import_id"] == iid]
        return {
            "import_id": iid, "files": files, "coming": coming, "plan": self.record["plan"], "use": choices.get("use", []), "forms": self.forms,
            "single": choices.get("fields", {}), "known": list({json.dumps(one): one for row in self.rows if (one := brief(row["image_info"], self.given(row["id"])))}.values()),
            "rows": [*rows, *({**told_of(self._row(found)), "asked": "", "new": True, "waits": True} for found in self.carried.ready.values())],
            "others": [{"id": row["id"], "name": row["display_name"] or "", "content": content_of(row), "bytes": bytes_of(row),
                        "used": row["import_key"] is not None and (row["import_id"], picture_key(row)) in self._used} for row in self.rows if row["import_id"] != iid],
            "former": [{**told_of(row), "own": row["import_id"] == iid, "left_for": self._left_for(row), "parts": row["made_of"]["parts"], "content": row["made_of"]["content"],
                        "words": row["made_of"].get("words", ""), "there": self._folder(row["id"]).is_dir()} for row in self.former.values() if not row["made_of"]["read"]["passing"]],
            "set_aside": self._set_aside(),
            "copies": [one["id"] for one in self.record["found"].get("aside", ()) if one["why"] in ("copy", "instead")],
            "seen": self.record["seen"], "again": again, "later": {} if wide else self.slow, "lost": self.carried.lost,
            "within": str(below), "out": str(self.attempt / "output"),
            "scratch": str(self.attempt / "scratch"), "keep_free": RESERVE_BYTES, "room": {"heap_mb": limits.heap_mb, "seconds": limits.silence_s}}

    def _set_aside(self) -> list[dict[str, Any]]:
        """What the imports of the workspace set aside, with the images that show it: the same bytes are set aside for these again, also in
        another import, and when the plan says something else of their names. (What waits for images of this import, it finds by itself.)"""
        iid, wid = self.record["id"], self.record["workspace_id"]
        with self.store.read() as conn:
            saved = conn.execute(select(imports.c.id, imports.c.found).where(imports.c.workspace_id == wid).order_by(imports.c.id)).all()
        by_key = {(row["import_id"], picture_key(row)): row for row in self.rows if row["import_id"] is not None}
        by_id, told = {row["id"]: row for row in self.rows}, list[dict[str, Any]]()
        for own, found in saved:
            for one in found.get("aside", ()):
                images = [*(by_key.get((own, key)) for key in one["instead"]), *(by_id.get(fid) for fid in one["others"])]
                there = [{"id": row["id"], "made_of": row["made_of"]} for row in images if row is not None and row["made_of"]]
                if there and one["content"] and one["why"] not in ("copy", "regions", *(("instead",) if own == iid else ())):
                    told.append({"why": one["why"], "content": one["content"], "images": there})
        return told

    def _left_for(self, row: Mapping[str, Any]) -> dict[str, Any] | None:
        """The image of another import that has the place of one of this import now, and what this was to that."""
        name, there, passed = row["replaced_by"], {one["id"]: one["import_id"] for one in self.rows}, set[str]()
        while name in self.former and name not in passed:
            passed.add(name)
            name = self.former[name]["replaced_by"]
        if row["import_id"] != self.record["id"] or name not in there or there[name] == row["import_id"]:
            return None
        return {"id": name, "why": (row["said"] or {}).get("left", "copy")}

    # --- the reading ---

    def run(self, reader: Reader | None, wide: bool = False, again: str = "") -> None:
        """Read all files. What ended the process is left for later, when there is more memory and time for it, also by another job; what
        needs more than there is, is lost for this time. The others are read without it."""
        while True:
            for name in ("output", "scratch"):
                shutil.rmtree(self.attempt / name, ignore_errors=True)
                (self.attempt / name).mkdir(parents=True)
            stopped = self._read(reader or Reader(self.settings), Limits.wide(self.settings) if wide else Limits.usual(self.settings), wide, again)
            reader = None
            if stopped is None:
                return
            at, why = stopped
            if not at or at in self.carried.lost or not wide and at in self.slow:
                raise RuntimeError("import_stopped_by_no_file")
            if wide:
                self.carried.lost[at] = why
            else:
                self.carried.stopped, self.slow = True, {**self.slow, at: why}
            with self.store.transaction() as conn:  # images that were read before the process ended are not read again
                self._leased(conn)
                conn.execute(update(imports).where(imports.c.id == self.record["id"]).values(found={**self._found(), "slow": self.slow}, seen=self._seen()))
            self._load()

    def _read(self, reader: Reader, limits: Limits, wide: bool, again: str) -> tuple[str, str] | None:
        """Read what is not there. None at the end; else what the process had open when it had to be stopped, and why."""
        self.sets, self.told, self._now, self._counted = {}, {}, {}, 0
        begun, heard, looked, self._beat = False, time.monotonic(), 0.0, 0.0

        def stopped(why: str) -> tuple[str, str]:
            # A picture whose planes lie in many files takes its memory as a whole; one file of them may break or hold the process.
            return str((self._now.get("of") if why == "memory" else None) or self._now.get("at") or ""), why

        try:
            reader.ask(self.request(limits, wide, again))
            while True:
                if self._beats():
                    self._look_out(bool(wide or again))
                if time.monotonic() - looked >= 0.25:
                    looked = time.monotonic()
                    if reader.memory_mb() > limits.memory_mb:
                        return stopped("memory")
                try:
                    line = reader.said.get(timeout=0.25)
                except queue.Empty:
                    if time.monotonic() - heard > (limits.silence_s if begun else START_SECONDS):
                        return stopped("time")
                    if self._unsaved:  # which file it is that takes so long
                        self._save()
                    continue
                heard, begun = time.monotonic(), True
                if line is None:
                    return stopped("failed")
                try:
                    event = json.loads(line)
                except ValueError:
                    continue  # no word of ours
                if not isinstance(event, dict):
                    continue
                if "now" in event:
                    self._now = event
                elif "field" in event:
                    self._field(event["field"])
                elif "stopped" in event:
                    return stopped(event["stopped"])
                elif "disk_full" in event:
                    raise DiskFull
                elif "end" in event:
                    self.told = event
                    return None
                elif "alive" not in event:
                    self._heard(event)
                self._unsaved = True
                self._save()
        finally:
            reader.stop()

    def _beats(self) -> bool:
        """Once in a second: the job is still ours, and goes on. Not when it was cancelled, or this worker ends."""
        if time.monotonic() - self._beat < 1:
            return False
        self._beat = time.monotonic()
        if self.ends() or not self.store.heartbeat(self.job):
            raise GivenBack
        return True

    def _look_out(self, gives_way: bool) -> None:
        """Whether something was asked for meanwhile that is not to wait: while only what had failed is tried again, everything; else that
        the file that is read now was taken out."""
        with self.store.read() as conn:
            now = conn.execute(select(imports.c.revised, imports.c.listed, imports.c.choices).where(imports.c.id == self.record["id"])).first()
        if now is None or gives_way and now.revised != self.record["revised"]:
            raise AskedMeanwhile
        if now.listed != self.record["listed"] and self._now:
            mark = self._now.get("file") or self._now["at"]
            while mark and mark not in self.places:
                mark = mark.rpartition("/")[0]  # what was packed in a ZIP
            if self.places.get(mark) in now.choices.get("out", ()):
                raise AskedMeanwhile

    def _heard(self, event: dict[str, Any]) -> None:
        self._counted += event.get("read", 0)
        self.carried.read = max(self.carried.read, self._counted)
        if (key := event.get("set")) is None:
            self.outside += event.get("without", [])
        elif event.get("gone"):
            self.sets.pop(key, None)
        else:
            self.sets[key] = event

    def _seen(self) -> dict[str, Any]:
        """What was seen in the sets of files: in this reading, and before in those whose files it did not come to."""
        now = {mark for one in self.sets.values() for mark in one["record"]["files"]}
        return {**{key: one["record"] for key, one in self.sets.items()},
                **{key: record for key, record in self.record["seen"].items() if key not in self.sets and now.isdisjoint(record["files"])}}

    def _found(self) -> dict[str, Any]:
        """What is said of the files, for the screen. While they are read, a set that has to do with an exchange is told as it was before:
        its images are still there."""
        before, sets = self.record["found"], {key: one for key, one in self.sets.items() if not one["waits"]}
        found = {name: [{**entry, "set": key} for key, one in sets.items() for entry in one[name]] for name in ("aside", "without")}
        for name, entries in found.items():
            entries += [entry for entry in before.get(name, ()) if entry.get("set") and entry["set"] not in sets]
        return {**before, "aside": found["aside"], "without": [*found["without"], *self.outside]}

    def _found_at_the_end(self, last: bool) -> dict[str, Any]:
        """The same for all files. Of what is still to be read by this job nothing is said yet."""
        sets = {key: one for key, one in self.told["sets"].items() if last or key not in self.told["waiting"]}
        found = {name: [{**entry, "set": key} for key, one in sets.items() for entry in one[name]] for name in ("aside", "without")}
        return {"aside": found["aside"], "without": [*found["without"], *self.outside], "missed": self.told["missed"], "slow": self.slow}

    def forget_slow(self) -> None:
        """They are read with all that there is now: whether that was enough is said of each."""
        self.slow = {}

    def failed(self, ended: bool) -> bool:
        """Whether something gave nothing for a reason that may have gone: one of the moment, or that it ``ended`` the process."""
        return any(bool(entry.get("ended")) if ended else entry["why"] in MAY_HAVE_GONE and not entry.get("ended")
                   for record in self._seen().values() for entry in (*record["none"], *(one for ways in record["tried"].values() for one in ways.values()))) or (
                       not ended and any(row["made_of"]["read"]["passing"] for row in self.rows if row["import_id"] == self.record["id"])) or (
                           not ended and any(entry["why"] in MAY_HAVE_GONE for entry in self.outside))

    def _progress(self, conn, now: bool = True) -> dict[str, Any]:
        saved = conn.execute(select(imports.c.progress).where(imports.c.id == self.record["id"])).scalar_one()
        name = self._now["now"].rpartition("/")[2] if now and self._now else None
        return {**{key: value for key, value in saved.items() if key != "now"}, "read": min(self.carried.read, saved["files"]), **({"now": name} if name else {})}

    def _save(self) -> None:
        now, (progress, found, seen) = time.monotonic(), self._said
        if now - progress < PROGRESS_SECONDS:
            return
        values = dict[str, Any]()
        if now - found >= FOUND_SECONDS:
            values["found"], found = self._found(), now
        if now - seen >= SEEN_SECONDS:
            values["seen"], seen = self._seen(), now
        with self.store.transaction() as conn:
            self._leased(conn)
            conn.execute(update(imports).where(imports.c.id == self.record["id"]).values(progress=self._progress(conn), **values))
        self._said, self._unsaved = (now, found, seen), False

    def _leased(self, conn) -> None:
        """Nothing is written for a job that another worker has, or that nobody wants any more."""
        job = conn.execute(select(jobs.c.id).where(jobs.c.id == self.job["id"], jobs.c.lease == self.job["lease"], jobs.c.state == "running",
                                                   jobs.c.lease_until > self.store.now(conn))).first()
        if job is None or not self.store.workspace_is_live(
                conn.execute(select(workspaces).where(workspaces.c.id == self.record["workspace_id"])).mappings().first()):
            raise GivenBack

    # --- its images ---

    def _field(self, found: dict[str, Any]) -> None:
        """An image was read, or comes back. One that takes the place of no other is there at once; else it waits for the end. The files
        that come back may have been deleted: with the same pixels it is the same image all the same."""
        former = self.former.get(found["back"]) if found["back"] else None
        found["returns"] = former is not None and (found["folder"] is None or same_pixels(former["image_info"], found["image_info"]))
        found["id"] = found["back"] if found["returns"] else uid()
        if found["folder"] is not None:
            (self.attempt / "ready").mkdir(exist_ok=True)
            moved(self.attempt / "output" / found["folder"], self.attempt / "ready" / found["id"])
        self._forget(self.carried.ready.pop(found["key"], None))
        if found["waits"]:
            self.carried.ready[found["key"]] = found
            return
        row = self._row(found)
        self._put(found)
        with self.store.transaction() as conn:
            self._leased(conn)
            row["position"] = next_position(conn, self.record["workspace_id"])
            conn.execute(delete(replaced_fields).where(replaced_fields.c.id == row["id"]))
            conn.execute(fields.insert().values(**row))
            if former is not None:
                carry_over(conn, self.record["workspace_id"], Moves({}), {row["id"]: row}, {row["id"]: self._back(found, former, False)})
            conn.execute(update(imports).where(imports.c.id == self.record["id"]).values(progress=self._progress(conn)))
        self._note(found["id"]).unlink(missing_ok=True)
        self.carried.made[found["key"]] = row["id"]
        self.rows.append(row)

    def _folder(self, fid: str) -> Path:
        return self.store.files.work("workspaces", self.record["workspace_id"], "fields", fid)

    def _note(self, fid: str) -> Path:
        return self.attempt / "made" / fid

    def _put(self, found: Mapping[str, Any]) -> None:
        """The files of an image go to their place just before its row is written. That is noted: when the row does not come, for
        whatever reason, they are removed (without_rows)."""
        ready, target = self.attempt / "ready" / found["id"], self._folder(found["id"])
        if ready.is_dir() and not target.is_dir():
            self._note(found["id"]).parent.mkdir(exist_ok=True)
            self._note(found["id"]).touch()
            target.parent.mkdir(parents=True, exist_ok=True)
            moved(ready, target)

    def _forget(self, found: Mapping[str, Any] | None) -> None:
        if found is not None:
            shutil.rmtree(self.attempt / "ready" / found["id"], ignore_errors=True)

    def _row(self, found: Mapping[str, Any]) -> dict[str, Any]:
        """The row of an image. One that comes back has its own."""
        former = self.former.get(found["back"]) if found["back"] else None
        info = found["image_info"] or (former and former["image_info"]) or {}
        if former is not None and former["image_info"]["shape"] == info["shape"]:  # with the pixel size that was entered for it
            info = {**info, **{name: former["image_info"][name] for name in ("calibration", "calibration_history") if name in former["image_info"]}}
        reading = info["reading"]
        return {
            "id": found["id"], "workspace_id": self.record["workspace_id"], "synthetic": False, "client_upload_id": None, "upload_fingerprint": None,
            "metadata": former["metadata"] if former else NOTHING_SAID, "image_info": info,
            "display_name": former["display_name"] if former and found["returns"] else found["name"], "import_id": self.record["id"], "import_key": f"{found['way']}:{found['key']}",
            "import_form": found["form"], "import_path": found["path"],
            "made_of": {**found["made_of"], "read": {
                "lacks": sum(len(lost["planes"]) for lost in reading.get("not_read", ())), "passing": found["passing"],
                "colours": [[one["number"], one["channel_id"], one.get("matched", "new")] for one in reading["colours"]]}}}

    @staticmethod
    def _back(found: Mapping[str, Any], former: Mapping[str, Any], same: bool) -> Back:
        """What was said of an image that comes back. Of one with other pixels its outlines do not hold any more."""
        said = former["said"] or {}
        if not found["returns"]:
            said = Moves({former["id"]: [found["id"]]}).document(said)
            entry = said.get("selection") and {**said["selection"], "id": found["id"], "revision_id": None, "target_revisions": None}
            said = {**said, "selection": entry, "settings": [one for one in said.get("settings", ()) if one["at"][:1] != ["backgrounds"]]}
        return Back(said, same)

    # --- the end ---

    def finish(self, last: bool) -> bool:
        """What was read takes the place of what was there, in one step, and with the ``last`` reading the job ends. True when more
        was asked for meanwhile: then the import is read once more, and these are the images that are there."""
        iid, wid, told = self.record["id"], self.record["workspace_id"], self.told
        came = [self.carried.ready[key] for key in told["came"] if key in self.carried.ready]
        ids = {**self.carried.made, **{found["key"]: found["id"] for found in came}}
        gone = {str(one["id"] or ids[one["key"]]): one for one in told["gone"] if one["id"] or one["key"] in ids}
        heirs = {fid: [ids[key] for key in one["heirs"] if key in ids] for fid, one in gone.items()}
        before, new = {row["id"]: row for row in self.rows}, {found["id"]: self._row(found) for found in came}
        facts = {one["id"] or ids[one["key"]]: one for told_ in told["sets"].values() for one in told_["fields"] if one["id"] or one["key"] in ids}
        for fid, row in new.items():
            new[fid] = {**row, "image_info": with_facts(row["image_info"], facts[fid]["facts"])} if fid in facts else row
        changed = {fid: one for fid, one in facts.items() if fid in before and fid not in gone and (
            with_facts(before[fid]["image_info"], one["facts"]) != before[fid]["image_info"] or one["name"] != before[fid]["display_name"])}
        found_, seen, elsewhere = self._found_at_the_end(last), self._seen(), self._of_other_imports(gone, heirs, new)
        shown = {**{picture_key(row): fid for fid, row in before.items() if row["import_id"] == iid and fid not in gone}, **ids}
        for found in came:
            self._put(found)
            self._beats()
        with self.store.transaction() as conn:
            self._leased(conn)
            old = self._full(conn, gone)
            left = Moves({fid: heirs[fid] for fid in old}).made_of
            moves, back = self._moves(came, heirs, left, old, new)
            rows = {**old, **new}
            for name, sources in moves.made_of.items():
                rows[name] = {**rows[name], **inherited([rows[one] for one in sources], rows[name], again=name in back)}
            for name in back.keys() - moves.made_of.keys():
                rows[name] = {**rows[name], "metadata": last_said([rows[fid]["metadata"] for fid in left.get(name, ())], rows[name]["metadata"])}
            said = {fid: one if old[fid]["import_id"] == iid else {**one, "left": gone[fid]["why"]} for fid, one in said_of(conn, wid, old).items()}
            places = order_of(self._standing(conn, old, heirs, new), old, heirs, new)
            rows |= {fid: {**rows[fid], "position": position} for fid, position in places.items() if fid in new}
            written(conn, [{"field": fid, "position": position} for fid, position in places.items() if fid not in new])
            for some in in_pieces(new):
                conn.execute(delete(replaced_fields).where(replaced_fields.c.id.in_(some)))
                conn.execute(fields.insert(), [rows[fid] for fid in some])
            if old:
                now, by = self.store.now(conn), {fid: gone[fid]["instead"] or {"id": None, "key": None} for fid in old}
                instead = {fid: next(iter(heirs[fid]), None) or one["id"] or shown.get(one["key"]) for fid, one in by.items()}
                conn.execute(replaced_fields.insert(), [{**row, "replaced_by": instead[fid], "replaced_at": now, "said": said[fid]} for fid, row in old.items()])
                for some in in_pieces(old):
                    conn.execute(delete(fields).where(fields.c.id.in_(some)))
            if old or back:
                carry_over(conn, wid, moves, rows, back)
            written(conn, [{"field": fid, "display_name": changed[fid]["name"], "image_info": with_facts(row["image_info"], changed[fid]["facts"]),
                            "made_of": {**row["made_of"], "other_size": changed[fid]["facts"]["other_size"] or []}} for fid, row in self._full(conn, changed).items()])
            for other, found in elsewhere.items():
                conn.execute(update(imports).where(imports.c.id == other).values(found=found))
            now_ = conn.execute(select(imports.c.revised, imports.c.choices, imports.c.version).where(imports.c.id == iid)).one()
            more = now_.revised != self.record["revised"] or self._forms(conn) != self.forms
            choices = self._choices(now_.choices, came, old, new, moves, last)
            conn.execute(update(imports).where(imports.c.id == iid).values(
                found=found_, seen=seen, progress=self._progress(conn, now=False), choices=choices,
                version=now_.version + (choices.get("use") != now_.choices.get("use"))))
            if last and not more:
                conn.execute(update(jobs).where(jobs.c.id == self.job["id"]).values(state="succeeded", error=None, lease_until=0))
        for found in came:
            self._note(found["id"]).unlink(missing_ok=True)
            self._forget(self.carried.ready.pop(found["key"]))
        self._without_pixels({*old, *(fid for fid, row in self.former.items() if row["import_id"] == iid and fid not in new and self._folder(fid).is_dir())})
        self.carried.made = {}  # for the next reading they are images that are there
        return more

    def _standing(self, conn, old: Mapping[str, Mapping[str, Any]], heirs: Mapping[str, list[str]], new: Collection[str]) -> list[tuple[str, int | None]]:
        """The images whose places have to be known: those that leave, when one new one stands for each of them, else all of the workspace."""
        first = dict[str, str]()
        for fid in old:
            for name in heirs[fid]:
                first.setdefault(name, fid)
        if len({*first.values()}) == len(first) == len(new) and all(row["position"] is not None for row in old.values()):
            return [(fid, row["position"]) for fid, row in old.items()]
        rows = conn.execute(select(fields.c.id, fields.c.position).where(fields.c.workspace_id == self.record["workspace_id"]).order_by(*FIELD_ORDER))
        return [(row.id, row.position) for row in rows]

    def _full(self, conn, ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        """Images as they are now, in their order: the researcher may have said something of them since the reading began."""
        rows = [dict(row) for some in in_pieces(ids) for row in conn.execute(select(fields).where(fields.c.id.in_(some)).order_by(*FIELD_ORDER)).mappings()]
        return {row["id"]: row for row in sorted(rows, key=lambda row: (row["position"] is None, row["position"] or 0, row["id"]))}

    def _moves(self, came: Iterable[Mapping[str, Any]], heirs: Mapping[str, list[str]], left: Mapping[str, list[str]], old: Mapping[str, Mapping[str, Any]],
               new: Mapping[str, Mapping[str, Any]]) -> tuple[Moves, dict[str, Back]]:
        """Which new image takes over what was decided about which old one. One that comes back in the place of the same picture, or of all
        its parts, takes over what was decided last, and only its outlines are its own. One that comes back as a part of what leaves has
        its own state: of a whole nobody has said what holds for each of its parts."""
        back = dict[str, Back]()
        for found in came:
            if former := self.former.get(found["back"]) if found["back"] else None:
                leaves = [parts_of(old[fid]) for fid in left.get(found["id"], ())]
                back[found["id"]] = self._back(found, former, bool(leaves) and all(parts <= parts_of(new[found["id"]]) for parts in leaves))
        return Moves({fid: [name for name in heirs[fid] if name not in back or back[name].same] for fid in old}), back

    def _of_other_imports(self, gone: Mapping[str, Mapping[str, Any]], heirs: Mapping[str, list[str]], new: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
        """What other imports of the workspace say now of files whose image leaves for one of this import, or came back as one of this
        import. Only one import of a workspace is read at a time: nobody else writes this."""
        iid = self.record["id"]
        left = {row["id"]: row for row in self.rows if row["id"] in gone and row["import_id"] not in (None, iid) and heirs.get(row["id"])}
        back = {fid: row for row in (*self.rows, *new.values()) if (fid := row["id"]) in self.former and row["import_id"] == iid and self.former[fid]["import_id"] != iid}
        asked = {row["import_id"] for row in left.values()} | {self.former[fid]["import_id"] for fid in back}
        if not asked:
            return {}
        with self.store.read() as conn:
            saved = conn.execute(select(imports.c.id, imports.c.files, imports.c.found).where(imports.c.id.in_(asked)).order_by(imports.c.id)).mappings().all()
        now = {frozenset(map(tuple, row["made_of"]["content"])): row["display_name"] for row in new.values()}
        found = {}
        for record in saved:
            numbers = {file["place"]: number for number, file in enumerate(record["files"])}
            came = {picture_key(self.former[fid]): row["display_name"] for fid, row in back.items() if self.former[fid]["import_id"] == record["id"]}
            leave = {picture_key(row): {
                "id": picture_key(row), "path": row["import_path"], "picture": row["made_of"].get("picture"), "why": gone[fid]["why"], "count": 1,
                "of": new[heirs[fid][0]]["display_name"], "instead": [], "parts": row["made_of"]["parts"], "set": f"{fid} left",
                "content": row["made_of"]["content"], "others": heirs[fid][:1],
                "numbers": sorted({numbers[place] for place, _ in row["made_of"]["parts"] if place in numbers})} for fid, row in left.items() if row["import_id"] == record["id"]}
            there = [{**one, "why": "copy", "of": name} if (name := came.get(one["id"]) or one["why"] == "instead" and now.get(frozenset(map(tuple, one["content"])))) else one
                     for one in record["found"].get("aside", ()) if one["id"] not in leave]
            found[record["id"]] = {**record["found"], "aside": [*there, *leave.values()]}
        return found

    def _choices(self, choices: Mapping[str, Any], came: Iterable[Mapping[str, Any]], old: Mapping[str, Mapping[str, Any]], new: Mapping[str, Mapping[str, Any]],
                 moves: Moves, last: bool) -> dict[str, Any]:
        """What was chosen for single pictures, by the pictures that there are now. What was asked for once is done with the last reading,
        except what may be possible another time."""
        keys = {fid: picture_key(row) for fid, row in (*old.items(), *new.items()) if row["import_id"] == self.record["id"]}
        use, before = set(choices.get("use", ())), self.record["choices"].get("fields", {})
        # A new image was read as it was chosen for those whose place it takes. (Nothing that was chosen meanwhile is lost.)
        single = {**choices.get("fields", {}), **{found["key"]: found["chosen"] for found in came if found["chosen"] is not None
                                                  and choices.get("fields", {}).get(found["key"]) == before.get(found["key"])}}
        use |= {keys[name] for fid in old if keys.get(fid) in use for name in moves.heirs[fid] if name in keys and parts_of(old[fid]) < parts_of(new[name])}
        asked = {name: [fid for fid in choices.get(name, ()) if fid not in old and (
            not last or fid in self.told["open"] or fid not in self.record["choices"].get(name, ()))] for name in ("change", "back")}
        found = {**choices, "fields": single, "use": sorted(use), **asked}
        return {name: value for name, value in found.items() if value}

    def _without_pixels(self, ids: set[str]) -> None:
        """Delete the files of images that are gone and on which nothing was measured. Results still need those of the others. When such
        an image is wanted again, its files are read again; then it has a row, and its files stay."""
        if not ids:
            return
        with self.store.read() as conn:
            named = {one for some in in_pieces(ids) for one in conn.execute(select(fields.c.id).where(fields.c.id.in_(some))).scalars()}
            # The whole documents: PostgreSQL does not look inside one whose texts hold a NUL character.
            for config in conn.execute(select(revisions.c.config).where(revisions.c.workspace_id == self.record["workspace_id"])).scalars():
                named |= set(config.get("field_ids") or ())
        for fid in ids - named:
            shutil.rmtree(self._folder(fid), ignore_errors=True)
            with contextlib.suppress(GivenBack):  # what was written stays
                self._beats()


def written(conn, changes: Sequence[Mapping[str, Any]]) -> None:
    """The same columns of many images, each with its own values: one statement for all of them."""
    if changes:
        conn.execute(update(fields).where(fields.c.id == bindparam("field")).values({name: bindparam(name) for name in changes[0] if name != "field"}), [*changes])


def order_of(there: Sequence[tuple[str, int | None]], gone: Collection[str], heirs: Mapping[str, Sequence[str]], new: Collection[str]) -> dict[str, int]:
    """The places of the images that change: a new one stands where the first of those stood whose place it takes, and the others move
    only as far as they have to."""
    waiting, last, found = {*new}, -1, dict[str, int]()

    def put(fid: str, at: int | None, own: bool) -> None:
        nonlocal last
        last = max(last + 1, at or 0)
        if not own or last != at:
            found[fid] = last

    for fid, position in there:
        for name in heirs.get(fid, ()) if fid in gone else ():
            if name in waiting:
                waiting.remove(name)
                put(name, position, False)
        if fid not in gone:
            put(fid, position, True)
    for name in new:
        if name in waiting:
            put(name, None, False)
    return found


def with_facts(info: Mapping[str, Any], facts: Mapping[str, Any]) -> dict[str, Any]:
    """The record of an image with what it says now of the files around its picture."""
    reading = {name: value for name, value in info["reading"].items() if value is None or facts.get(name, value) is not None}
    return {**info, "reading": {**reading, **{name: value for name, value in facts.items() if value is not None}}}


def same_pixels(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Whether two images have the same colours with the same values: then what was outlined on one of them holds for the other."""
    return all((one.get(name) or {}) == (other.get(name) or {}) for name in ("channel_arrays", "outline_arrays"))


def last_said(leaves: Sequence[Mapping[str, Any]], own: Mapping[str, Any]) -> dict[str, Any]:
    """The condition and the sample of an image that comes back as a part of what leaves: what was said of the whole, else its own."""
    return {name: next((one[name] for one in leaves if one.get(name) is not None), value) for name, value in own.items()}


def as_parts(saved: Iterable[Iterable[Any]]) -> set[Part]:
    return {(mark, number) for mark, number in saved}


def parts_of(row: Mapping[str, Any]) -> set[Part]:
    """What an image is: the files that hold it, each with the number of its picture there."""
    return as_parts((row["made_of"] or {}).get("parts", ()))


def content_of(row: Mapping[str, Any]) -> list[Part]:
    """The files of an image by what is in them (the beginnings of their hashes), however it came into the workspace."""
    if row["made_of"]:
        return row["made_of"]["content"]
    return [(one["sha256"][:16], 0) for one in (row["image_info"].get("inputs") or {}).values() if one.get("sha256")]


def bytes_of(row: Mapping[str, Any]) -> list[int]:
    """How large the files are that an image was read from."""
    info = row["image_info"]
    files = info["reading"]["sources"] if row["made_of"] else (info.get("inputs") or {}).values()
    return [one["bytes"] for one in files if one.get("bytes")]


def told_of(row: Mapping[str, Any]) -> dict[str, Any]:
    """An image of the import, as the reading needs to know it."""
    return {"id": row["id"], "name": row["display_name"], "way": row["import_key"].partition(":")[0], "made_of": row["made_of"], "bytes": bytes_of(row), **row["made_of"]["read"]}


def brief(info, given=()) -> dict[str, Any] | None:
    """What tells the colours of a field apart (colour_identity.py). ``given``: what the researcher said of them."""
    if info.get("kind") != "region-2d":
        return None
    reading = info.get("reading") or {}
    return {"channels": info["channels"], "reading": {"colours": reading.get("colours", []), "bright_ground": bool(reading.get("bright_ground"))},
            "given": {one["channel_id"]: {"stain": one["stain"], "role": one["role"]} for one in given}}


def read_all(store, settings, job, attempt: Path, ends: Callable[[], bool], reader: Reader | None) -> None:
    """Read an import until nothing is left to do. What was asked for and what is new comes first, and is there when it is read. Only then
    is tried again what had failed: what may have been of the moment, and at last what needed more time or memory than usual, with all
    that there is. That gives way as soon as something else is asked for."""
    carried = Carried()

    def one(wide: bool = False, again: str = "") -> Pass:
        nonlocal reader
        if disk_is_full(store, RESERVE_BYTES):
            raise DiskFull
        reading, own, reader = Pass(store, settings, job, attempt, ends, carried), reader, None
        reading.run(own, wide, again)
        return reading

    while True:
        try:
            now = one()
            started = carried.started > carried.tried
            stages = [(False, "moment")] if started and now.failed(ended=False) else []
            if carried.stopped or started and (now.told["waiting"] or now.failed(ended=True)):
                stages.append((True, "ended" if started else ""))
            more = now.finish(last=not stages)
            while stages and not more:
                wide, again = stages.pop(0)
                reading = one(wide, again)
                if wide:
                    carried.stopped = False
                    reading.forget_slow()
                elif carried.stopped and not stages:
                    stages.append((True, ""))
                more = reading.finish(last=not stages)
            if not stages:
                carried.tried = carried.started
            if not more:
                return
        except AskedMeanwhile:
            continue


def run_import(store, settings, job, ends: Callable[[], bool] = lambda: False, reader: Reader | None = None) -> None:
    """Run a job of kind "import" to its end, and say in the database how it ended."""
    attempt, error = store.files.work("runs", job["lease"]), "import_failed"
    try:
        with store.transaction() as conn:
            conn.execute(attempts.insert().values(id=job["lease"], workspace_id=job["workspace_id"], job_id=job["id"], created=time.time()))
        attempt.mkdir(parents=True)
        read_all(store, settings, job, attempt, ends, reader)
        error = ""
    except DiskFull:
        error = "disk_full"
    except GivenBack:
        error = ""
    except Exception as problem:  # its message may hold names of files
        error = "disk_full" if ended_by_full_disk(store, problem) else error
    finally:
        if reader is not None:
            reader.stop()
        without_rows(store, job["workspace_id"], attempt)
        shutil.rmtree(attempt, ignore_errors=True)
    with store.transaction() as conn:
        mine = (jobs.c.id == job["id"], jobs.c.lease == job["lease"])
        if error:
            conn.execute(update(jobs).where(*mine, jobs.c.state == "running").values(state="failed", error=error))
        elif ends():  # the next worker goes on with it
            conn.execute(update(jobs).where(*mine, jobs.c.state == "running").values(state="queued", lease=None, attempts=job["attempts"] - 1))
        conn.execute(update(jobs).where(*mine).values(lease_until=0))


def without_rows(store, wid: str, attempt: Path) -> None:
    """Delete the files that an attempt has brought to their place for images whose rows did not come. Only the database knows that,
    also when its answer was lost."""
    names = [note.name for note in (attempt / "made").glob("*")]
    if names:
        with store.read() as conn:
            known = {one for some in in_pieces(names) for one in conn.execute(select(fields.c.id).where(fields.c.id.in_(some))).scalars()}
        for name in set(names) - known:
            shutil.rmtree(store.files.work("workspaces", wid, "fields", name), ignore_errors=True)


def import_loop(store, settings, stopped, poll_seconds=0.1) -> None:
    """Read the imports one after the other, beside the analyses, until the worker ends. What fails here, such as a process that
    cannot be started now or a database that cannot be written, costs no analysis: it is tried again a little later, and a job that
    was taken goes on when its lease has run out. A process that waits ahead and ends soon is started again after a pause, which grows
    each time. An import does not wait for that: it gets a process of its own at once."""
    reader, wait, pause, again = None, 0.0, 0.0, 0.0
    try:
        while not stopped.is_set():
            try:
                now = time.monotonic()
                if reader is not None and reader.process.poll() is not None:
                    pause = min(LONGEST_PAUSE, max(1.0, 2 * pause)) if now - reader.started < LONGEST_PAUSE else 0.0
                    ended, reader, again = reader, None, now + pause
                    ended.stop()
                if reader is None and now >= again:
                    reader = Reader(settings)  # ahead: a researcher waits for the first picture
                job = store.claim_import()
                if job is not None:
                    ready, reader = reader, None
                    run_import(store, settings, job, stopped.is_set, ready)
                    pause = again = 0.0
                elif wait == 0:
                    stopped.wait(poll_seconds)
                wait = 0.0
            except Exception as problem:
                wait = min(30.0, max(1.0, 2 * wait))
                print(f"import_loop_failed: {type(problem).__name__}", file=sys.stderr, flush=True)  # its message may hold names of files
                stopped.wait(wait)
    finally:
        if reader is not None:
            reader.stop()


def forget_attempts(store) -> None:
    """Delete what a worker left that was killed while it read an import: the files that it had unpacked, and those of images that did
    not come."""
    left = {path.name for path in store.files.work("runs").iterdir() if path.is_dir()}
    with store.read() as conn:
        now = store.now(conn)
        live = (jobs.c.lease == attempts.c.id) & (jobs.c.lease_until > now)
        ended = conn.execute(select(attempts.c.id, attempts.c.workspace_id).join(jobs, jobs.c.id == attempts.c.job_id)
                             .where(jobs.c.kind == "import", ~live).order_by(attempts.c.created, attempts.c.id)).all()
    for name, wid in ended:
        if name in left:
            without_rows(store, wid, store.files.work("runs", name))
            shutil.rmtree(store.files.work("runs", name), ignore_errors=True)
