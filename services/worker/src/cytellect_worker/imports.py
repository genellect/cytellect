"""Runs the import of a workspace: the reading of its files in a process of its own (cytellect_analysis.importing), the limits of
that process, and what becomes of the images that are there (docs/generic-regions.md, "Imports").

A file may be broken in any way. The process that opens it can end, hang or take all memory, and only what it had open then is
concerned: it is read once more, with more memory and time, after all others and when these are there. After that it is tried again
only when the researcher starts the import again. That it needed too much is said of the computer, never of the file.
"""
import dataclasses
import json
import os
import queue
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
from cytellect_analysis.import_words import MAY_HAVE_GONE
from cytellect_api.capacity import RESERVE_BYTES, disk_is_full, ended_by_full_disk
from cytellect_api.db import (
    attempts,
    fields,
    in_pieces,
    jobs,
    uid,
)
from cytellect_api.import_book import (  # noqa: F401 (order_of is asked for here)
    Book,
    GivenBack,
    order_of,
    same_pixels,
)
from cytellect_api.imports import arrived_files, import_folder, moved
from sqlalchemy import select, update

from .supervision import _stop_attempt_processes, interpreter_flags

# What a process that opens files of others gets of the environment: what a program needs to start, and of our own settings those
# of the general reader. No key, no address of a service or a database is among them.
GIVEN = frozenset("""PATH HOME USER LOGNAME SHELL LANG LANGUAGE LC_ALL LC_CTYPE LC_NUMERIC TZ TMPDIR TEMP TMP LD_LIBRARY_PATH DYLD_LIBRARY_PATH
    DYLD_FALLBACK_LIBRARY_PATH SYSTEMROOT SYSTEMDRIVE WINDIR COMSPEC PATHEXT USERPROFILE HOMEDRIVE HOMEPATH APPDATA LOCALAPPDATA PROGRAMDATA
    PROGRAMFILES NUMBER_OF_PROCESSORS PROCESSOR_ARCHITECTURE OS PYTHONPATH PYTHONHOME PYTHONUTF8 PYTHONIOENCODING PYTHONDONTWRITEBYTECODE VIRTUAL_ENV
    JAVA_HOME OMP_NUM_THREADS OPENBLAS_NUM_THREADS MKL_NUM_THREADS NUMEXPR_NUM_THREADS CYTELLECT_ENGINE_ASSETS CYTELLECT_FIJI_EXECUTABLE""".split())
PROGRESS_SECONDS, FOUND_SECONDS, SEEN_SECONDS = 0.5, 2.0, 15.0  # how often the database hears of the progress, and of the longer lists
LONGEST_PAUSE = 60.0  # seconds before a process that waits ahead is started again; one that lived so long was a good one
WIDE_SECONDS = 1200.0  # without a word from the process, for files that needed more than usual
START_SECONDS = 300.0  # for the process to load its libraries: on a busy computer that takes longer than any file


class DiskFull(Exception):
    """Nothing more can be written; what was read stays."""


class AskedMeanwhile(Exception):
    """Something was asked for that does not wait for what is read now."""


class TimeOver(GivenBack):
    """The time of a container is nearly over. Another one goes on with the import. On a PC nothing has such an end."""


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
        return cls(memory, int(memory * 0.6), WIDE_SECONDS)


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
    came: bool = False  # whether anything came of the time of this container
    idle: int = 0  # containers, one after the other, whose time was over before anything did


class OnDisk:
    """The files of an import on a PC. Those of an image lie with the attempt until its row is written."""

    def __init__(self, store: Any, wid: str, attempt: Path):
        self.store, self.wid, self.attempt = store, wid, attempt

    def _folder(self, fid: str) -> Path:
        return self.store.files.work("workspaces", self.wid, "fields", fid)

    def _note(self, fid: str) -> Path:
        return self.attempt / "made" / fid

    def arrived(self, record: Mapping[str, Any]) -> set[int]:
        return {number for number, (_, there) in arrived_files(self.store, record).items() if there}

    def there(self, row: Mapping[str, Any]) -> bool:
        return self._folder(row["id"]).is_dir()

    def put(self, row: Mapping[str, Any]) -> dict[str, Any]:
        """The files of an image go to their place just before its row is written. That is noted: when the row does not come, for
        whatever reason, they are removed (without_rows)."""
        ready, target = self.attempt / "ready" / row["id"], self._folder(row["id"])
        if ready.is_dir() and not target.is_dir():
            self._note(row["id"]).parent.mkdir(exist_ok=True)
            self._note(row["id"]).touch()
            target.parent.mkdir(parents=True, exist_ok=True)
            moved(ready, target)
        return {}

    def settled(self, fid: str) -> None:
        self._note(fid).unlink(missing_ok=True)

    def drop(self, fid: str) -> None:
        shutil.rmtree(self._folder(fid), ignore_errors=True)


class OwnBook(Book):
    """That of the database of this computer, with the files on its disk."""
    images: OnDisk
    pauses: Mapping[str, float] = {}  # seconds between two words of the progress, of what was found and what was seen, where longer than for the screen

    def within(self) -> Path:
        """Where the chosen files lie, each at its place."""
        return import_folder(self.store, self.record["workspace_id"], self.record["id"], "files")

    def goes_on(self) -> bool:
        return self.store.heartbeat(self.job)

    def bring(self, found: Mapping[str, Any], folder: Path | None) -> None:
        """An image was read into this folder."""
        if folder is not None:
            (self.images.attempt / "ready").mkdir(exist_ok=True)
            moved(folder, self.images.attempt / "ready" / found["id"])

    def wait(self, found: Mapping[str, Any]) -> None:
        """It takes the place of another, at the end. Until then it is known here alone."""

    def forget(self, found: Mapping[str, Any]) -> None:
        """What was read is not needed, or has its place."""
        shutil.rmtree(self.images.attempt / "ready" / found["id"], ignore_errors=True)


@dataclass
class Pass:
    """One reading of an import: with the files, the plan and the choices that it has now."""
    store: Any
    settings: Any
    job: dict[str, Any]
    attempt: Path
    ends: Callable[[], bool]
    carried: Carried = field(default_factory=Carried)
    book: Any = None  # what the database knows of it (cytellect_api.import_book), and where the files are
    base: dict[str, Any] = field(init=False)  # what was known when this reading began
    slow: dict[str, str] = field(init=False)  # files and pictures that the usual limits were not enough for, and why
    sets: dict[str, dict[str, Any]] = field(default_factory=dict)  # what was seen in each set of files, and what became of it so far
    outside: list[dict[str, Any]] = field(default_factory=list)  # files that belong to no set
    told: dict[str, Any] = field(default_factory=dict)  # what the reading said at its end
    _said: tuple[float, float, float] = (0.0, 0.0, 0.0)
    _beat: float = 0.0
    _now: dict[str, Any] = field(default_factory=dict)
    _counted: int = 0
    _brought: int = 0  # images
    _holding: tuple[str, float] = ("", 0.0)  # the file or picture that is open now, and since when
    _unsaved: bool = False
    _passing: bool = False  # whether an image lacks something for a reason that may have gone

    def __post_init__(self):
        self.book = self.book or OwnBook(self.store, self.job, OnDisk(self.store, self.job["workspace_id"], self.attempt))
        self._begin()
        wanted = (self.base["revised"], self.base["forms"])
        if self.carried.request != wanted:  # what was read for another request is not what is wanted now
            for found in self.carried.ready.values():
                self.book.forget(found)
            self.carried.request, self.carried.ready, self.carried.made, self.carried.read = wanted, {}, {}, 0
        if self.carried.started != self.base["started"]:
            self.carried.started, self.carried.lost = self.base["started"], {}

    def _begin(self) -> None:
        self.base = self.book.base()
        self.slow, self._passing = self.base["found"].get("slow", {}), self.base["passing"]

    # --- the request ---

    def request(self, limits: Limits, wide: bool, again: str) -> dict[str, Any]:
        """What the reading needs to know."""
        asked = self.book.request(self.carried.ready, self.carried.made)
        self.outside, within = asked.pop("outside"), self.book.within()
        return {
            **asked, "files": [{**file, "place": str(within.joinpath(*file["mark"].split("/")))} for file in asked["files"]],
            "seen": self.base["seen"], "again": again, "later": {} if wide else self.slow, "lost": self.carried.lost,
            "within": str(within), "out": str(self.attempt / "output"),
            "scratch": str(self.attempt / "scratch"), "keep_free": RESERVE_BYTES, "room": {"heap_mb": limits.heap_mb, "seconds": limits.silence_s}}

    # --- the reading ---

    def run(self, reader: Reader | None, wide: bool = False, again: str = "") -> None:
        """Read all files. What ended the process is left for later, when there is more memory and time for it, also by another job; what
        needs more than there is, is lost for this time. The others are read without it."""
        while True:
            for name in ("output", "scratch"):
                shutil.rmtree(self.attempt / name, ignore_errors=True)
                (self.attempt / name).mkdir(parents=True)
            try:
                stopped = self._read(reader or Reader(self.settings), self._limits(wide), wide, again)
            except TimeOver:
                self._stopped_by_the_time(wide)
                raise
            reader = None
            self._look_back()
            if stopped is None:
                return
            at, why = stopped
            if not at or at in self.carried.lost or not wide and at in self.slow:
                raise RuntimeError("import_stopped_by_no_file")
            if wide:
                self.carried.lost[at] = why
            else:
                self.carried.stopped, self.slow = True, {**self.slow, at: why}
            self.carried.came = True
            self.book.save(None, found={**self._found(), "slow": self.slow}, seen=self._seen())  # images that were read before the process ended are not read again
            self.book.load()
            self._begin()

    def _limits(self, wide: bool) -> Limits:
        if not wide:
            return Limits.usual(self.settings)
        # A container sees the memory of the whole computer that it runs on, and has only its own.
        return Limits.wide(self.settings) if isinstance(self.book, OwnBook) else dataclasses.replace(Limits.usual(self.settings), silence_s=WIDE_SECONDS)

    def _stopped_by_the_time(self, wide: bool) -> None:
        """What was seen is kept for the next container, which comes to what is left early. A file, or a picture of many, that alone has had
        nearly the whole time would take the next one as well: it is left for later, and then for lost, as one that does not answer. Nothing
        else is said to be slow: it had not the time that it has on a PC."""
        self._look_back()
        what = self._holding[0]
        if what and self.book.nearly_all(time.monotonic() - self._holding[1]):
            self.carried.came = True
            if wide or what in self.slow:
                self.carried.lost[what] = "time"
            else:
                self.carried.stopped, self.slow = True, {**self.slow, what: "time"}
        self.carried.idle = 0 if self.carried.came else self.carried.idle + 1
        self.book.save(None, found={**self._found(), "slow": self.slow}, seen=self._seen())

    def _look_back(self) -> None:
        """Whether anything came of this reading: an image, or something that was seen in a set."""
        self.carried.came = self.carried.came or bool(self._brought) or self._seen() != self.base["seen"]

    def _read(self, reader: Reader, limits: Limits, wide: bool, again: str) -> tuple[str, str] | None:
        """Read what is not there. None at the end; else what the process had open when it had to be stopped, and why."""
        self.sets, self.told, self._now, self._counted, self._brought, self._holding = {}, {}, {}, 0, 0, ("", 0.0)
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
                    if (what := str(event.get("of") or event.get("at") or "")) != self._holding[0]:
                        self._holding = what, time.monotonic()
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
        if self.ends() or not self.book.goes_on():
            raise GivenBack
        return True

    def _look_out(self, gives_way: bool) -> None:
        """Whether something was asked for meanwhile that is not to wait: while only what had failed is tried again, everything; else that
        the file that is read now was taken out."""
        now, marks = self.book.changes(), self.base["marks"]
        if now is None or gives_way and now["revised"] != self.base["revised"]:
            raise AskedMeanwhile
        if now["listed"] != self.base["listed"] and self._now:
            mark = self._now.get("file") or self._now["at"]
            while mark and mark not in marks:
                mark = mark.rpartition("/")[0]  # what was packed in a ZIP
            if marks.get(mark) in now["out"]:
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
                **{key: record for key, record in self.base["seen"].items() if key not in self.sets and now.isdisjoint(record["files"])}}

    def _found(self) -> dict[str, Any]:
        """What is said of the files, for the screen. While they are read, a set that has to do with an exchange is told as it was before:
        its images are still there."""
        before, sets = self.base["found"], {key: one for key, one in self.sets.items() if not one["waits"]}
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
                       not ended and self._passing) or (
                           not ended and any(entry["why"] in MAY_HAVE_GONE for entry in self.outside))

    def _name(self) -> str | None:
        """Of the file that is open now, for the screen."""
        return self._now["now"].rpartition("/")[2] if self._now else None

    def _save(self) -> None:
        now, (progress, found, seen) = time.monotonic(), self._said
        if now - progress < max(PROGRESS_SECONDS, self.book.pauses.get("progress", 0)):
            return
        values = dict[str, Any]()
        if now - found >= max(FOUND_SECONDS, self.book.pauses.get("found", 0)):
            values["found"], found = self._found(), now
        if now - seen >= max(SEEN_SECONDS, self.book.pauses.get("seen", 0)):
            values["seen"], seen = self._seen(), now
        self.book.save(self.carried.read, self._name(), **values)
        self._said, self._unsaved = (now, found, seen), False

    # --- its images ---

    def _field(self, found: dict[str, Any]) -> None:
        """An image was read, or comes back. One that takes the place of no other is there at once; else it waits for the end. The files
        that come back may have been deleted: with the same pixels it is the same image all the same."""
        former = self.base["pixels"].get(found["back"]) if found["back"] else None
        found["returns"] = former is not None and (found["folder"] is None or same_pixels(former, found["image_info"]))
        found["id"] = found["back"] if found["returns"] else uid()
        self._brought += 1
        self.book.bring(found, self.attempt / "output" / found["folder"] if found["folder"] is not None else None)
        if before := self.carried.ready.pop(found["key"], None):
            self.book.forget(before)
        if found["waits"]:
            self.carried.ready[found["key"]] = found
            self.book.wait(found)
            return
        self.book.add(found, self.carried.read, self._name())
        self.carried.made[found["key"]] = found["id"]
        self._passing = self._passing or bool(found["passing"])

    # --- the end ---

    def finish(self, last: bool) -> bool:
        """What was read takes the place of what was there, in one step, and with the ``last`` reading the job ends. True when more
        was asked for meanwhile: then the import is read once more, and these are the images that are there."""
        came = [self.carried.ready[key] for key in self.told["came"] if key in self.carried.ready]
        more = self.book.finish({
            "last": last, "base": {name: self.base[name] for name in ("revised", "choices", "forms")}, "came": came, "made": self.carried.made, "told": self.told,
            "found": self._found_at_the_end(last), "seen": self._seen(), "read": self.carried.read}, self._beats)
        for found in came:
            self.book.forget(self.carried.ready.pop(found["key"]))
        self.carried.made = {}  # for the next reading they are images that are there
        return more


def read_all(store, settings, job, attempt: Path, ends: Callable[[], bool], reader: Reader | None, carried: Carried | None = None, book: Any = None) -> None:
    """Read an import until nothing is left to do. What was asked for and what is new comes first, and is there when it is read. Only then
    is tried again what had failed: what may have been of the moment, and at last what needed more time or memory than usual, with all
    that there is. That gives way as soon as something else is asked for. A container has a ``book`` of its own, and may go on with what
    another one has ``carried`` so far."""
    carried = carried or Carried()

    def one(wide: bool = False, again: str = "") -> Pass:
        nonlocal reader
        if disk_is_full(store, RESERVE_BYTES):
            raise DiskFull
        reading, own, reader = Pass(store, settings, job, attempt, ends, carried, book), reader, None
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
