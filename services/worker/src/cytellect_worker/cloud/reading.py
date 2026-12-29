"""Reads an import in a container of the Web service (docs/drafts/cloud-migration/units-web.md, W13-3): with the code of a PC
(cytellect_worker.imports), but for the database, which only the service knows. It is asked and told (cytellect_api.cloud.reading).

All chosen files are fetched before any is opened: which of them belong together is seen by their names and by the beginning of each. The
files of an image are sent as soon as it was read, and only then the service hears of it. When the time of the job is nearly over, the
reading stops, and says what the next container needs to go on.
"""

import dataclasses
import hashlib
import shutil
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path, PurePosixPath
from typing import Any

from cytellect_api.capacity import RESERVE_BYTES, ended_by_full_disk
from cytellect_api.cloud.compression import pack
from cytellect_api.cloud.logs import described
from cytellect_api.cloud.reading import MOST_ADDRESSES
from cytellect_api.db import Store
from cytellect_api.files import StorageError
from cytellect_api.import_book import GivenBack
from cytellect_api.stored_arrays import kept_files

from ..imports import AskedMeanwhile, Carried, DiskFull, TimeOver, read_all
from . import bundle_store
from .run import settings_of

AT_ONCE = 8  # files
ASKED_BYTES = 1024**3  # addresses are asked for so much at a time: they are good for some minutes only
NEWS_SECONDS = 2.0  # between two words of the progress: each takes its turn among all that is written in the service
LOOK_SECONDS = 5.0  # after which it is asked whether something else is wanted by now, when there was nothing to tell
FETCHES = 2  # that may end for want of time before a single file was opened
# Of the disk that is free, what the chosen files may take. The rest is for what is unpacked, and for the planes until they are sent.
FOR_FILES = 2 / 3


class RemoteBook:
    """What Pass asks (import_book.Book), asked of the service."""
    pause = NEWS_SECONDS

    def __init__(self, service: Any, folder: Path, attempt: str, cancel: threading.Event, end: float, waits: Sequence[float], begun: float):
        self.service, self.folder, self.attempt, self.cancel, self.end, self.waits, self.begun = service, folder, attempt, cancel, end, waits, begun
        self.carried: dict[str, Any] | None = None
        self.fetching = False
        self._here: dict[str, tuple[int, int]] = {}  # The files that are there: which, and which copy, by their places.
        self._now: tuple[float, dict[str, Any]] = (0.0, {})
        self._hashes: list[dict[str, Any]] = []
        self._ends = 0

    def _ask(self, **asked: Any) -> dict[str, Any]:
        answer = self.service.ask("reading", asked)
        if not answer["continue"]:
            raise GivenBack
        if "now" in answer:
            self._now = time.monotonic(), answer["now"]
        return answer

    # --- what is to be read ---

    def load(self) -> None:
        """It is asked each time."""

    def base(self) -> dict[str, Any]:
        answer = self._ask(ask={})
        self._base, self.carried = answer["base"], answer["carried"]
        self._now = time.monotonic(), {"revised": self._base["revised"], "listed": self._base["listed"], "out": self._base["choices"].get("out", [])}
        return self._base

    def request(self, ready: Mapping[str, Any], made: Mapping[str, str]) -> dict[str, Any]:
        """With the files in their places."""
        answer = self._ask(ask={"ready": ready, "made": made})
        if any(answer["base"][name] != self._base[name] for name in ("revised", "listed", "forms")):
            raise AskedMeanwhile
        request = answer["request"]
        request["files"], left = self._that_fit(request["files"])
        request["outside"] += [{"why": "too_much_at_once", "path": file["path"], "marks": [file["mark"]], "numbers": [file["number"]]} for file in left]
        self._fetch(request["files"])
        return request

    def _that_fit(self, files: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """In their order. Those that are there already have their room."""
        here = sum(file["bytes"] for file in files if self._here.get(file["mark"]) == (file["number"], file["copy"]))
        room = max(0, shutil.disk_usage(self.folder).free + here - RESERVE_BYTES) * FOR_FILES
        fit, left = list[dict[str, Any]](), list[dict[str, Any]]()
        for file in files:
            room -= file["bytes"]
            (fit if room >= 0 else left).append(file)
            if room < 0:
                room += file["bytes"]
        return fit, left

    def within(self) -> Path:
        return self.folder / "files"

    def _place(self, mark: str) -> Path:
        path = PurePosixPath(mark)
        if path.is_absolute() or ".." in path.parts or not path.parts:
            raise ValueError("invalid_storage_path")
        return self.within().joinpath(*path.parts)

    def _fetch(self, files: Sequence[Mapping[str, Any]]) -> None:
        """What is there and is not asked for any more goes: the reading looks around in the folder."""
        wanted = {file["mark"]: (file["number"], file["copy"]) for file in files}
        for mark in [mark for mark, which in self._here.items() if wanted.get(mark) != which]:
            self._place(mark).unlink(missing_ok=True)
            del self._here[mark]
        missing = {file["number"]: file for file in files if file["mark"] not in self._here}
        for file in [file for file in missing.values() if not file["bytes"]]:  # nothing of it was sent
            self._place(file["mark"]).parent.mkdir(parents=True, exist_ok=True)
            self._place(file["mark"]).touch()
            self._here[file["mark"]] = file["number"], file["copy"]
            del missing[file["number"]]
        self.fetching, stopped = bool(missing), threading.Event()
        with ThreadPoolExecutor(AT_ONCE) as threads:
            try:
                for some in _portions(missing.values()):
                    addresses = {one["number"]: one for one in self._ask(addresses=[file["number"] for file in some])["files"]}
                    if any(number not in addresses or addresses[number]["copy"] != missing[number]["copy"] for number in (file["number"] for file in some)):
                        raise AskedMeanwhile  # taken out, or sent anew
                    left = {threads.submit(self._fetch_one, missing[number], address, stopped) for number, address in addresses.items()}
                    while left:
                        done, left = wait(left, timeout=0.5, return_when=FIRST_COMPLETED)
                        for one in done:
                            one.result()
                        if not self.goes_on():
                            raise GivenBack
                    self._tell_hashes()
            except BaseException:
                stopped.set()
                threads.shutdown(wait=True, cancel_futures=True)
                raise
        self.fetching = False

    def _fetch_one(self, file: Mapping[str, Any], address: Mapping[str, Any], stopped: threading.Event) -> None:
        """One file to its place. Its SHA-256 is that of the first container that has read it: a later one compares. An address that is too
        old is asked for once more."""
        target = self._place(file["mark"])
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            digest = self._written(address, target, stopped)
        except bundle_store.AddressRefused:
            [address] = self._ask(addresses=[file["number"]])["files"] or [None]
            if address is None or address["copy"] != file["copy"]:
                raise AskedMeanwhile from None
            digest = self._written(address, target, stopped)
        if address["sha256"] is None:
            self._hashes.append({"number": file["number"], "copy": file["copy"], "sha256": digest})
        self._here[file["mark"]] = file["number"], file["copy"]

    def _written(self, address: Mapping[str, Any], target: Path, stopped: threading.Event) -> str | None:
        if address["sha256"] is not None:
            bundle_store.fetch(address, target, stopped)
            return None
        for pause in (*self.waits, None):
            digest, read = hashlib.sha256(), 0
            try:
                with target.open("wb") as file:
                    for piece in bundle_store._pieces(address["url"]):
                        if stopped.is_set():
                            raise StorageError("stopped")
                        digest.update(piece)
                        read += len(piece)
                        file.write(piece)
                if read != address["bytes"]:
                    raise ValueError("bundle_file_damaged")
                return digest.hexdigest()
            except StorageError as error:
                if pause is None or isinstance(error, bundle_store.AddressRefused) or stopped.wait(pause):
                    raise
        raise AssertionError

    def _tell_hashes(self) -> None:
        hashes, self._hashes = self._hashes, []
        if hashes:
            self._ask(news={"hashes": hashes})

    # --- while it is read ---

    def goes_on(self) -> bool:
        if self.cancel.is_set():
            return False
        if time.monotonic() >= self.end:
            raise TimeOver
        return True

    def changes(self) -> dict[str, Any]:
        if time.monotonic() - self._now[0] >= LOOK_SECONDS:
            self._ask(news={})
        return self._now[1]

    def save(self, read: int | None, now: str | None = None, **values: Any) -> None:
        self._ask(news={**values, **({} if read is None else {"progress": {"read": read, "now": now}})})

    def bring(self, found: dict[str, Any], folder: Path | None) -> None:
        """The files of an image to the storage. They are not needed here any more."""
        from .runner import send

        if folder is None:
            return
        info, packed = found["image_info"], self.folder / "packed"
        shutil.rmtree(packed, ignore_errors=True)
        packed.mkdir()
        ready = {name: (packed / str(number), pack(folder / name, packed / str(number))) for number, name in enumerate(kept_files(info))}
        shutil.rmtree(folder)
        found["attempt"] = self.attempt
        found["files"] = [{"path": name, **{what: record[what] for what in ("bytes", "sha256", "stored_bytes")}} for name, (_, record) in ready.items()]
        uploads = self.service.ask("outputs", {"field": {"id": found["id"], "channels": [one["channel_id"] for one in info["channels"]]}, "files": found["files"]})["uploads"]
        with ThreadPoolExecutor(AT_ONCE) as threads:
            for task in [threads.submit(send, upload, ready[upload["path"]][0], tuple(self.waits)) for upload in uploads]:
                task.result()
        shutil.rmtree(packed)

    def forget(self, found: Mapping[str, Any]) -> None:
        """Nothing of it lies here."""

    def add(self, found: Mapping[str, Any], read: int, now: str | None) -> None:
        self._ask(news={"field": found, "progress": {"read": read, "now": now}})

    def finish(self, end: Mapping[str, Any], alive: Callable[[], object]) -> bool:
        """The number says which end it is, when the answer is lost and it is asked again."""
        self._ends += 1
        return self._ask(end={**end, "number": self._ends, "seconds": round(time.monotonic() - self.begun, 1)})["more"]


def _portions(files: Iterable[Mapping[str, Any]]) -> Iterator[list[Mapping[str, Any]]]:
    some: list[Mapping[str, Any]] = []
    for file in files:
        if some and (len(some) == MOST_ADDRESSES or sum(one["bytes"] for one in some) + file["bytes"] > ASKED_BYTES):
            yield some
            some = []
        some.append(file)
    if some:
        yield some


def _left(carried: Carried, unfetched: int) -> dict[str, Any]:
    return {**dataclasses.asdict(carried), "unfetched": unfetched}


def _carried(left: Mapping[str, Any] | None) -> tuple[Carried, int]:
    """What the container before has left."""
    if not left:
        return Carried(), 0
    known = {name: value for name, value in left.items() if name != "unfetched"}
    return Carried(**{**known, "request": tuple(known["request"])}), left["unfetched"]


@dataclasses.dataclass(frozen=True)
class Read:
    """How it ended: a code, or None; what the next container needs to go on; and what is known of the error, for the log (logs.described)."""
    error: str | None
    carried: dict[str, Any] | None = None
    trouble: dict[str, Any] | None = None


def read_import(service: Any, work: Mapping[str, Any], attempt: str, folder: Path, cancel: threading.Event, end: float, begun: float, waits: Sequence[float],
                memory_mb: int) -> Read:
    """Read the import of this job, until `end` (time.monotonic()) at most. That another container has the job by now goes to the caller."""
    from .runner import Refused

    shutil.rmtree(folder, ignore_errors=True)
    (folder / "files").mkdir(parents=True)
    settings = settings_of(folder, work["run_seconds"], memory_mb)
    store = Store(folder, database_url=settings.database_url)  # Only asked for the room on the disk.
    book, carried, unfetched = RemoteBook(service, folder, attempt, cancel, end, waits, begun), Carried(), 0
    try:
        book.base()
        carried, unfetched = _carried(book.carried)
        read_all(store, settings, {"id": work["job"]}, folder / "attempt", cancel.is_set, None, carried, book)
        return Read(None)
    except TimeOver:
        unfetched = unfetched + 1 if book.fetching else 0
        return Read("job_time_limit") if unfetched >= FETCHES else Read("import_paused", _left(carried, unfetched))
    except GivenBack:
        return Read("job_cancelled", _left(carried, unfetched))
    except DiskFull as problem:
        return Read("disk_full", trouble=described(problem))
    except Refused as refused:
        trouble = {**described(refused), "status": refused.status}
        if refused.status in (413, 422):
            return Read("import_failed", trouble=trouble)
        if refused.status == 404 and not cancel.is_set():  # The entry does not know this way yet, for some minutes of a release: later.
            return Read("storage_unavailable", trouble=trouble)
        raise
    except StorageError as problem:
        return Read("storage_unavailable", trouble=described(problem))
    except Exception as problem:  # its message may hold names of files
        if str(problem) == "bundle_file_damaged":
            return Read("stored_file_damaged", trouble=described(problem))
        return Read("disk_full" if ended_by_full_disk(store, problem) else "import_failed", trouble=described(problem))
    finally:
        shutil.rmtree(folder, ignore_errors=True)
