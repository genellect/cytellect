"""Runs the import of a workspace: the reading of its files in a process of its own (cytellect_analysis.importing), the limits of
that process, and what becomes of the images that are there (docs/generic-regions.md, "Imports").

A file may be broken in any way. The process that opens it can end, hang or take all memory, and only what it had open then is
concerned: it is read once more, with more memory and time, after all others. That it needed too much is said of the computer,
never of the file.
"""
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psutil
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
    revisions,
    uid,
    workspaces,
)
from cytellect_api.imports import RESERVE_BYTES, import_folder, moved, picture_key
from cytellect_api.replacement import Moves, carry_over, inherited
from sqlalchemy import delete, select, update

from .supervision import _stop_attempt_processes, interpreter_flags

# What a process that opens files of others gets of the environment: what a program needs to start, and of our own settings those
# of the general reader. No key, no address of a service or a database is among them.
GIVEN = frozenset("""PATH HOME USER LOGNAME SHELL LANG LANGUAGE LC_ALL LC_CTYPE LC_NUMERIC TZ TMPDIR TEMP TMP LD_LIBRARY_PATH DYLD_LIBRARY_PATH
    DYLD_FALLBACK_LIBRARY_PATH SYSTEMROOT SYSTEMDRIVE WINDIR COMSPEC PATHEXT USERPROFILE HOMEDRIVE HOMEPATH APPDATA LOCALAPPDATA PROGRAMDATA
    PROGRAMFILES NUMBER_OF_PROCESSORS PROCESSOR_ARCHITECTURE OS PYTHONPATH PYTHONHOME PYTHONUTF8 PYTHONIOENCODING PYTHONDONTWRITEBYTECODE VIRTUAL_ENV
    JAVA_HOME OMP_NUM_THREADS OPENBLAS_NUM_THREADS MKL_NUM_THREADS NUMEXPR_NUM_THREADS CYTELLECT_ENGINE_ASSETS CYTELLECT_FIJI_EXECUTABLE""".split())
MAY_BE_ABSENT = frozenset({"same_place", "other_size", "absent", "how"})  # of what a record says of the files around its picture (facts_of)
PROGRESS_SECONDS, FOUND_SECONDS, SEEN_SECONDS = 0.5, 2.0, 15.0  # how often the database hears of the progress, and of the longer lists
START_SECONDS = 300.0  # for the process to load its libraries: on a busy computer that takes longer than any file
type Part = tuple[str, int]  # a file, and the number of the picture in it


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
    rows: list[dict[str, Any]] = field(init=False)  # of the workspace
    forms: dict[str, Any] = field(init=False)
    progress: dict[str, Any] = field(init=False)
    sets: dict[str, dict[str, Any]] = field(default_factory=dict)  # what became of each set of files
    outside: list[dict[str, Any]] = field(default_factory=list)  # files that belong to no set
    new: dict[str, str] = field(default_factory=dict)  # the images that this reading made, by their pictures
    held: dict[str, dict[str, Any]] = field(default_factory=dict)  # those of them that take the place of others: they come at the end
    _said: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def __post_init__(self):
        with self.store.read() as conn:
            self.record = dict(conn.execute(select(imports).where(imports.c.id == self.job["revision_id"])).mappings().one())
            self.rows = self._rows(conn)
            self.forms = self._forms(conn)
        self.progress = {**{key: self.record["progress"][key] for key in ("files", "bytes")}, "read": 0}

    def _rows(self, conn) -> list[dict[str, Any]]:
        """The images of the workspace in their order. The colours of the first ones name those of the others."""
        return [dict(row) for row in conn.execute(select(fields).where(fields.c.workspace_id == self.record["workspace_id"]).order_by(*FIELD_ORDER)).mappings()]

    def _forms(self, conn) -> dict[str, Any]:
        return conn.execute(select(workspaces.c.readings).where(workspaces.c.id == self.record["workspace_id"])).scalar_one() or {}

    def _own(self) -> list[dict[str, Any]]:
        return [row for row in self.rows if row["import_id"] == self.record["id"]]

    # --- the request ---

    def request(self, limits: Limits, later: Iterable[str], lost: Mapping[str, str], again: bool) -> dict[str, Any]:
        """What the reading needs to know. Only files that have arrived whole are read."""
        folder = import_folder(self.store, self.record["workspace_id"], self.record["id"], "files")
        files, coming = list[dict[str, Any]](), list[str]()
        for file in self.record["files"]:
            place = folder.joinpath(*file["place"].split("/"))
            if file["bytes"] and not place.is_file():
                coming.append(file["path"])
            else:
                files.append({"path": file["path"], "place": str(place), "bytes": file["bytes"], "mark": file["place"], "round": file.get("round", 0)})
        self.outside, choices = [{"why": "not_received", "path": path} for path in coming], self.record["choices"]
        return {
            "import_id": self.record["id"], "files": files, "plan": self.record["plan"], "use": choices.get("use", []), "forms": self.forms,
            "single": choices.get("fields", {}), "known": list({json.dumps(one): one for row in self.rows if (one := brief(row["image_info"]))}.values()),
            "rows": [told_of(row) for row in self._own()],
            "others": [{"name": row["display_name"] or "", "content": content_of(row)} for row in self.rows if row["import_id"] != self.record["id"]],
            "seen": {key: one["record"] for key, one in self.record["seen"].items()}, "again": again, "coming": coming, "later": sorted(later), "lost": lost,
            "within": str(folder), "out": str(self.attempt / "output"), "scratch": str(self.attempt / "scratch"), "keep_free": RESERVE_BYTES,
            "room": {"heap_mb": limits.heap_mb, "seconds": limits.silence_s}}

    # --- the reading ---

    def run(self, reader: Reader | None) -> None:
        """Read all files. What ended the process is left for later, and then tried with more; what needs more than there is is lost
        for this time, and the others are read without it."""
        later, lost, wide, again = set[str](), dict[str, str](), False, True
        while True:
            for name in ("output", "scratch"):
                shutil.rmtree(self.attempt / name, ignore_errors=True)
                (self.attempt / name).mkdir(parents=True)
            limits = Limits.wide(self.settings) if wide else Limits.usual(self.settings)
            stopped = self._read(reader or Reader(self.settings), limits, later, lost, again)
            reader, again = None, False
            waited = set[str]()
            if stopped is None:
                if not later:
                    return
                waited, later, wide = later, set(), True  # the others are read: now those that need more
            else:
                at, why = stopped
                if not at or at in later or at in lost:
                    raise RuntimeError("import_stopped_by_no_file")
                if wide:
                    lost[at] = why
                else:
                    later.add(at)
            with self.store.read() as conn:  # images that were read before the process ended are not read again
                self.rows = self._rows(conn)
            self.record["seen"] = {key: one for key, one in self._seen().items() if waited.isdisjoint(addresses(one["record"]))}

    def _read(self, reader: Reader, limits: Limits, later: Iterable[str], lost: Mapping[str, str], again: bool) -> tuple[str, str] | None:
        """Read what is not there. None at the end; else what the process had open when it had to be stopped, and why."""
        self.progress["read"], self.sets = 0, {}
        now: dict[str, Any] = {}
        begun, heard, beat, looked = False, time.monotonic(), 0.0, 0.0

        def stopped(why: str) -> tuple[str, str]:
            # A picture whose planes lie in many files takes its memory as a whole; one file of them may break or hold the process.
            return str((now.get("of") if why == "memory" else None) or now.get("at") or ""), why

        try:
            reader.ask(self.request(limits, later, lost, again))
            while True:
                if time.monotonic() - beat >= 1:
                    beat = time.monotonic()
                    if self.ends() or not self.store.heartbeat(self.job):
                        raise GivenBack
                if time.monotonic() - looked >= 0.25:
                    looked = time.monotonic()
                    if reader.memory_mb() > limits.memory_mb:
                        return stopped("memory")
                try:
                    line = reader.said.get(timeout=0.25)
                except queue.Empty:
                    if time.monotonic() - heard > (limits.silence_s if begun else START_SECONDS):
                        return stopped("time")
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
                    now = event
                    self.progress["now"] = event["now"].rpartition("/")[2]
                elif "field" in event:
                    self._field(event["field"])
                elif "stopped" in event:
                    return stopped(event["stopped"])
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
        if (key := event.get("set")) is None:
            self.outside += event.get("without", [])
        elif event.get("gone"):
            self.sets.pop(key, None)
        elif "more" in event:
            self.sets[key]["aside"].append(event["more"])
        else:
            self.sets[key] = event

    def _seen(self) -> dict[str, Any]:
        """What was seen in the sets of files: in this reading, and before in those whose files it did not come to, or did not find."""
        now = {mark for one in self.sets.values() for mark in one["record"]["files"]}
        before = {key: one for key, one in self.record["seen"].items() if key not in self.sets and now.isdisjoint(one["record"]["files"])}
        return {**{key: {name: one[name] for name in ("record", "aside", "without")} for key, one in self.sets.items()}, **before}

    def _found(self) -> dict[str, Any]:
        """The same for the screen."""
        seen = self._seen().values()
        return {**self.record["found"], "aside": [entry for one in seen for entry in one["aside"]],
                "without": [*(entry for one in seen for entry in one["without"]), *self.outside]}

    def _save(self) -> None:
        now, (progress, found, seen) = time.monotonic(), self._said
        if now - progress < PROGRESS_SECONDS:
            return
        values: dict[str, Any] = {"progress": self.progress}
        if now - found >= FOUND_SECONDS:
            values["found"], found = self._found(), now
        if now - seen >= SEEN_SECONDS:
            values["seen"], seen = self._seen(), now
        with self.store.transaction() as conn:
            self._leased(conn)
            conn.execute(update(imports).where(imports.c.id == self.record["id"]).values(**values))
        self._said = now, found, seen

    def _leased(self, conn) -> None:
        """Nothing is written for a job that another worker has, or that nobody wants any more."""
        job = conn.execute(select(jobs.c.id).where(jobs.c.id == self.job["id"], jobs.c.lease == self.job["lease"], jobs.c.state == "running",
                                                   jobs.c.lease_until > self.store.now(conn))).first()
        if job is None or not self.store.workspace_is_live(
                conn.execute(select(workspaces).where(workspaces.c.id == self.record["workspace_id"])).mappings().first()):
            raise GivenBack

    # --- its images ---

    def _field(self, found: dict[str, Any]) -> None:
        """Take an image over: at once, or at the end when another one is there that is made of the same files."""
        fid = uid()
        target = self._folder(fid)
        target.parent.mkdir(parents=True, exist_ok=True)
        moved(self.attempt / "output" / found["folder"], target)
        self._forget(self.held.pop(found["key"], None))
        self.new[found["key"]] = fid
        parts = {(mark, number) for mark, number in found["made_of"]["parts"]}
        if any(not parts.isdisjoint(parts_of(row)) for row in self._own()):
            self.held[found["key"]] = {**found, "id": fid}
            return
        keep = False
        try:
            with self.store.transaction() as conn:
                self._leased(conn)
                row = {**self._row(found, fid), "position": next_position(conn, self.record["workspace_id"])}
                conn.execute(fields.insert().values(**row))
                conn.execute(update(imports).where(imports.c.id == self.record["id"]).values(progress=self.progress))
            keep = True
            self.rows.append(row)
        except CommitUnanswered:
            keep = True
            raise
        finally:
            if not keep:
                shutil.rmtree(target, ignore_errors=True)

    def _folder(self, fid: str) -> Path:
        return self.store.safe_path("workspaces", self.record["workspace_id"], "fields", fid)

    def _row(self, found: dict[str, Any], fid: str) -> dict[str, Any]:
        return {"id": fid, "workspace_id": self.record["workspace_id"], "metadata": RegionFieldMetadata().model_dump(mode="json"),
                "image_info": found["image_info"], "synthetic": False, "client_upload_id": None, "upload_fingerprint": None, "display_name": found["name"],
                "import_id": self.record["id"], "import_key": f"{found['way']}:{found['key']}", "made_of": found["made_of"]}

    def _forget(self, held: dict[str, Any] | None) -> None:
        if held is not None:
            shutil.rmtree(self._folder(held["id"]), ignore_errors=True)

    def finish(self) -> bool:
        """The new images take the place of the old ones, and the job ends, in one transaction. False when more was asked for
        meanwhile: then the import is read once more, and these are the old ones."""
        iid, wid = self.record["id"], self.record["workspace_id"]
        with self.store.transaction() as conn:
            self._leased(conn)
            before = self._rows(conn)
            there = {row["id"]: row for row in before if row["import_id"] == iid}
            change = Change.of(there, {found["key"]: self._row(found, found["id"]) for found in self.held.values()}, self.sets, self.new)
            rows = {row["id"]: row for row in (*before, *change.came)}
            for name, old in change.moves.made_of.items():
                rows[name] = {**rows[name], **inherited([rows[one] for one in old], rows[name])}
            for name, facts in change.facts.items():
                info = rows[name]["image_info"]
                kept = {what: value for what, value in info["reading"].items() if what not in MAY_BE_ABSENT}
                rows[name] = {**rows[name], "display_name": facts["name"], "image_info": {**info, "reading": {**kept, **facts["reading"]}}}
            order = {fid: place for place, fid in enumerate(change.order([row["id"] for row in before]))}
            if change.came:
                conn.execute(fields.insert(), [{**rows[row["id"]], "position": order[row["id"]]} for row in change.came])
            if change.gone:
                conn.execute(replaced_fields.insert(), [{**row, "replaced_by": change.instead.get(fid)} for fid, row in change.gone.items()])
                conn.execute(delete(fields).where(fields.c.id.in_(list(change.gone))))
                carry_over(conn, wid, change.moves, rows)
            for row in before if change.came or change.gone or change.facts else ():
                fid = row["id"]
                values = {name: rows[fid][name] for name in ("metadata", "image_info", "display_name") if rows[fid][name] != row[name]}
                if (change.came or change.gone) and fid in order and order[fid] != row["position"]:
                    values["position"] = order[fid]
                if values and fid not in change.gone:
                    conn.execute(update(fields).where(fields.c.id == fid).values(**values))
            self.progress.pop("now", None)
            now = conn.execute(select(imports.c.revised, imports.c.choices).where(imports.c.id == iid)).one()
            single = change.choices(now.choices.get("fields", {}))
            found = {**self._found(), "round": max((file.get("round", 0) for file in self.record["files"]), default=0)}
            conn.execute(update(imports).where(imports.c.id == iid).values(found=found, seen=self._seen(), progress=self.progress,
                                                                           choices={**now.choices, "fields": single} if single else {
                                                                               name: value for name, value in now.choices.items() if name != "fields"}))
            done = now.revised == self.record["revised"] and self._forms(conn) == self.forms
            if done:
                conn.execute(update(jobs).where(jobs.c.id == self.job["id"]).values(state="succeeded", error=None, lease_until=0))
            named = set[str]()
            for used in conn.execute(select(revisions.c.config["field_ids"]).where(revisions.c.workspace_id == wid)).scalars() if change.gone else ():
                named |= set(used or ())
        came = {row["id"] for row in change.came}
        for held in self.held.values():
            if held["id"] not in came:
                self._forget(held)
        self.held = {}
        for fid in change.gone.keys() - named:  # nothing was measured on it: only results still need the pixels of an old image
            shutil.rmtree(self._folder(fid), ignore_errors=True)
        return done

    def discard(self) -> None:
        for found in self.held.values():
            self._forget(found)


@dataclass
class Change:
    """What becomes of the images of an import after a reading. An old one leaves only when all that it is made of is shown by others
    or was set aside. Else it stays as it was, and a new one that would show a part of it once more does not come."""
    came: list[dict[str, Any]]  # new images that take the place of others
    gone: dict[str, dict[str, Any]]
    moves: Moves
    instead: dict[str, str | None]  # for each that is gone, the one that is shown for it now
    facts: dict[str, dict[str, Any]]  # the name of each that is there, and what its record says of the files around it
    keys: dict[str, str]

    @classmethod
    def of(cls, there: Mapping[str, dict[str, Any]], held: Mapping[str, dict[str, Any]], sets: Mapping[str, Mapping[str, Any]], new: Mapping[str, str]) -> "Change":
        """``there``: the images of the import by their ids; ``held``: new ones by their pictures; ``sets``: what became of each set
        of files; ``new``: all images that this reading made, by their pictures."""
        used = {one["key"]: (one["row"] or new.get(one["key"], ""), one) for told in sets.values() for one in told["fields"]}
        aside = [entry for told in sets.values() for entry in told["aside"]]
        put_aside = {part for entry in aside for part in as_parts(entry["parts"])}
        # Files that were read with a set, where no reader says for which of its pictures.
        whole = {mark for told in sets.values() if told["fields"] for mark in told["record"].get("whole", ())}
        stays = {fid for fid, _ in used.values()}
        came = [row for row in held.values() if row["id"] in stays]
        while True:
            shown = put_aside | {part for fid, one in used.values() if fid in there or any(row["id"] == fid for row in came) for part in as_parts(one["parts"])}
            stuck = [row for fid, row in there.items() if fid not in stays and any(part not in shown and part[0] not in whole for part in parts_of(row))]
            lost = {part for row in stuck for part in parts_of(row)}
            kept = [row for row in came if lost.isdisjoint(parts_of(row))]
            if len(kept) == len(came):
                break
            came = kept
        stuck_ids, fresh = {row["id"] for row in stuck}, set(new.values())
        gone = {fid: row for fid, row in there.items() if fid not in stays and fid not in stuck_ids}
        newcomers = [*(row for fid, row in there.items() if fid in stays and fid in fresh), *came]
        heirs, instead = dict[str, list[str]](), dict[str, str | None]()
        left = {part for row in gone.values() for part in parts_of(row)}
        # A new image that is no other reading of an old one: what was decided about those that it shows holds for it.
        only_shows = {one["id"] for one in newcomers if left.isdisjoint(parts_of(one))}
        for fid, row in gone.items():
            parts = parts_of(row)
            others = [used[key][0] for entry in aside if not parts.isdisjoint(as_parts(entry["parts"])) for key in entry["instead"] if key in used]
            heirs[fid] = [one["id"] for one in newcomers if not parts.isdisjoint(parts_of(one))] or [*only_shows.intersection(others)]
            instead[fid] = next(iter([*heirs[fid], *others]), None)
        now = {**there, **{row["id"]: row for row in came}}
        return cls(came, gone, Moves(heirs), instead, {fid: {"name": one["name"], "reading": one["facts"]} for fid, one in used.values() if fid in now},
                   {fid: picture_key(row) for fid, row in now.items()})

    def order(self, before: Iterable[str]) -> list[str]:
        """The images of the workspace in their order: a new one stands where the first of those stood whose place it takes."""
        waiting, found = set(self.moves.made_of), list[str]()
        for fid in before:
            here = [new for new in self.moves.heirs.get(fid, ()) if new in waiting] if fid in self.gone else [] if fid in self.moves.made_of else [fid]
            waiting.difference_update(here)
            found += here
        return [*found, *(row["id"] for row in self.came if row["id"] not in found)]

    def choices(self, single: Mapping[str, Any]) -> dict[str, Any]:
        """What was chosen for one image alone, by the pictures that there are now."""
        moved = self.moves.decided({fid: single.get(self.keys[fid]) for fid in self.gone})
        gone = {self.keys[fid] for fid, new in self.moves.heirs.items() if new}
        return {**{key: choice for key, choice in single.items() if key not in gone}, **{self.keys[fid]: choice for fid, choice in moved.items() if choice is not None}}


def addresses(record: Mapping[str, Any]) -> list[str]:
    """What a set of files is named by when the process ends while it is read: its files and its pictures."""
    pictures = [*record.get("pictures", ()), *(one for group in record.get("left", ()) for one in group["pictures"])]
    return [*record["files"], *(one["key"] for one in pictures)]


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


def told_of(row: Mapping[str, Any]) -> dict[str, Any]:
    """An image that is there, as the reading needs to know it."""
    reading = row["image_info"]["reading"]
    return {"id": row["id"], "key": picture_key(row), "way": row["import_key"].partition(":")[0], "made_of": row["made_of"], "lacks": bool(reading.get("not_read")),
            "colours": [[one["number"], one["channel_id"], one.get("matched", "new")] for one in reading["colours"]]}


def brief(info) -> dict[str, Any] | None:
    """What tells the colours of a field apart (colour_identity.py)."""
    if info.get("kind") != "region-2d":
        return None
    return {"channels": info["channels"], "reading": {"colours": (info.get("reading") or {}).get("colours", [])}}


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
    """Read the imports one after the other, beside the analyses, until the worker ends. What fails here, such as a process that
    cannot be started now or a database that cannot be written, costs no analysis: it is tried again a little later, and a job that
    was taken goes on when its lease has run out."""
    reader, wait = None, 0.0
    try:
        while not stopped.is_set():
            try:
                if reader is None or reader.process.poll() is not None:
                    reader = Reader(settings)  # ahead: a researcher waits for the first picture
                job = store.claim_import()
                if job is not None:
                    ready, reader = reader, None
                    run_import(store, settings, job, stopped.is_set, ready)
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
    """Delete what a worker left that was killed while it read an import: the files that it had unpacked."""
    left = {path.name for path in store.safe_path("runs").iterdir() if path.is_dir()}
    with store.read() as conn:
        now = store.now(conn)
        live = (jobs.c.lease == attempts.c.id) & (jobs.c.lease_until > now)
        ended = conn.execute(select(attempts.c.id).join(jobs, jobs.c.id == attempts.c.job_id).where(jobs.c.kind == "import", ~live)).scalars().all()
    for name in left.intersection(ended):
        shutil.rmtree(store.safe_path("runs", name), ignore_errors=True)
