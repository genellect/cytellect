"""Reads an import in a container of the Web service (docs/drafts/cloud-migration/units-web.md, W13-3): with the code of a PC
(cytellect_worker.imports), but for the database, which only the service knows. It is asked and told (cytellect_api.cloud.reading).

All chosen files are fetched before any is opened: which of them belong together is seen by their names and by the beginning of each. The
files of an image are sent as soon as it was read, those of a few images at the same time while the next one is read, and only then the
service hears of it, of each image in its turn. When the time of the job is nearly over, the
reading stops, and says what the next container needs to go on.
"""

import dataclasses
import hashlib
import json
import shutil
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path, PurePosixPath
from typing import Any

from cytellect_api.capacity import RESERVE_BYTES, ended_by_full_disk
from cytellect_api.channel_assignments import entries_of
from cytellect_api.cloud.compression import pack
from cytellect_api.cloud.logs import described
from cytellect_api.cloud.reading import MOST_ADDRESSES, OF_THE_PIXELS, OF_THE_READING, told_info
from cytellect_api.db import Store
from cytellect_api.files import StorageError
from cytellect_api.import_book import Book, GivenBack, with_facts
from cytellect_api.stored_arrays import kept_files

from ..imports import AskedMeanwhile, Carried, DiskFull, TimeOver, read_all
from . import bundle_store
from .run import settings_of

AT_ONCE = 8  # files
IMAGES_AT_ONCE = 4  # that are sent while the next one is read
SENDING_BYTES = 256 * 1024**2  # that these may take together, of the disk above all; a larger image is sent alone
ASKED_BYTES = 1024**3  # addresses are asked for so much at a time: they are good for some minutes only
NEWS_SECONDS = 2.0  # between two words of the progress: each takes its turn among all that is written in the service
LOOK_SECONDS = 5.0  # after which it is asked whether something else is wanted by now, when there was nothing to tell
NEARLY = 0.9  # of the time of a container: a file that alone has had so much takes the next one too
IDLE = 3  # containers, one after the other, of whose time nothing came
LIST_BYTES_PER_SECOND = 100_000  # that a list of the progress may cost in all, however long it is
END_SECONDS = 600.0  # for the exchange of tens of thousands of images
END_WAITS = (5.0, 10.0, 20.0, 40.0)
FETCHES = 2  # that may end for want of time before a single file was opened
# Of the disk that is free, what the chosen files may take. The rest is for what is unpacked, and for the planes until they are sent.
FOR_FILES = 2 / 3


class FarBook(Book):
    """The import as the service has told it. It decides what the reading does as on a PC, and writes nothing."""

    def __init__(self, told: Mapping[str, Any], rows: list[dict[str, Any]], former: Sequence[dict[str, Any]]):
        self.images, self.record = self, told["record"]  # type: ignore[assignment]  # see arrived() and there()
        self.rows, self.former = rows, {row["id"]: {"metadata": None, **row} for row in former}
        self.forms, self.given, self._started = told["forms"], entries_of(told["assignments"]), told["started"]
        self._used, self._set_aside_by, self._arrived = {(iid, key) for iid, key in told["used"]}, told["aside"], set(told["arrived"])

    def arrived(self, record: Mapping[str, Any]) -> set[int]:
        return self._arrived

    def there(self, row: Mapping[str, Any]) -> bool:
        return bool(row["there"])

    def _aside(self) -> list[tuple[str, Sequence[Mapping[str, Any]]]]:
        return [(iid, aside) for iid, aside in self._set_aside_by]

    def row(self, found: Mapping[str, Any]) -> dict[str, Any]:
        return found["row"] if "row" in found else super().row(found)


def slim(row: Mapping[str, Any], names: Sequence[str] = OF_THE_READING) -> dict[str, Any]:
    """An image as the service would tell it."""
    return {**{name: row[name] for name in ("id", "display_name", "import_id", "import_key", "made_of")}, "image_info": told_info(row["image_info"], names)}


@dataclasses.dataclass
class _Sent:
    """An image that was read, while its files are on their way."""
    size: int
    files: Future[None] | None  # None for one that brings none
    tell: Callable[[], None] = lambda: None


class RemoteBook:
    """What Pass asks (import_book.Book): decided here with what the service has told, and written there."""

    def __init__(self, service: Any, folder: Path, attempt: str, cancel: threading.Event, end: float, waits: Sequence[float], begun: float):
        self.service, self.folder, self.attempt, self.cancel, self.end, self.waits, self.begun = service, folder, attempt, cancel, end, waits, begun
        self.pauses = {"progress": NEWS_SECONDS}
        self.fetching = True  # until all chosen files are here for the first time
        self._whole: float | None = None  # seconds for the reading itself, once the files are here
        self._told: dict[str, Any] | None = None  # what the first question was answered, until it is used
        self._seen: dict[str, Any] | None = None  # as it stands in the database
        self._infos: dict[tuple[str, str], dict[str, Any]] = {}  # of the images that were told: that part of an image does not change but here
        self._here: dict[str, tuple[int, int]] = {}  # The files that are there: which, and which copy, by their places.
        self._now: tuple[float, dict[str, Any]] = (0.0, {})
        self._hashes: list[dict[str, Any]] = []
        self._ends = 0
        self._request = ""  # how images are to be read now (cytellect_api.cloud.reading, request_of), and what waits here since it is so
        self._carried = Carried()
        self._sender = ThreadPoolExecutor(IMAGES_AT_ONCE)
        self._sending: deque[_Sent] = deque()  # in the order in which they were read, and in which the service hears of them
        self._any_told = False

    def _ask(self, seconds: float | None = None, waits: Sequence[float] | None = None, **asked: Any) -> dict[str, Any]:
        answer = self.service.ask("reading", asked, seconds, waits)
        if not answer["continue"]:
            raise GivenBack
        if "now" in answer:
            self._now = time.monotonic(), answer["now"]
        return answer

    # --- what is to be read ---

    def begin(self) -> tuple[Carried, int]:
        """What the container before has left: what is known of files that take too much, and whether it had them all."""
        self._told = self._record()
        left, unfetched = _carried(self._told["carried"])
        wanted = self._told["record"]["revised"], self._told["forms"]
        if left.request != wanted:
            left.read = 0
        left.request, left.came = wanted, False
        return left, unfetched

    def take_over(self, carried: Carried) -> None:
        """The images that wait for the end, whoever read them: their files are stored."""
        assert self._told is not None
        self._carried, self._request = carried, self._told["request"]
        for row in self._pages("waiting", self._told["record"]):
            found = row.pop("found")
            carried.ready[found["key"]] = {**found, "row": row}

    def _record(self) -> dict[str, Any]:
        told = self._ask(ask={"part": "record", "seen": self._seen is None})
        self._seen = told["record"].setdefault("seen", self._seen)
        return told

    def _pages(self, part: str, record: Mapping[str, Any], info: bool = True) -> list[dict[str, Any]]:
        found, after = list[dict[str, Any]](), 0
        while after is not None:
            if not self.goes_on():
                raise GivenBack
            page = self._ask(ask={"part": part, "after": after, "info": info})
            if (page["revised"], page["listed"]) != (record["revised"], record["listed"]):
                raise AskedMeanwhile
            found, after = [*found, *page["rows"]], page["next"]
        return found

    def _images(self, part: str, record: Mapping[str, Any]) -> list[dict[str, Any]]:
        """All images of a kind. What does not change of them is told once to a container."""
        rows = self._pages(part, record, info=not self._infos)
        if any("image_info" not in row and (part, row["id"]) not in self._infos for row in rows):
            rows = self._pages(part, record)
        for row in rows:
            row["image_info"] = self._infos.setdefault((part, row["id"]), row.get("image_info") or {})
        return rows

    def load(self) -> None:
        """It is asked each time (base)."""

    def base(self) -> dict[str, Any]:
        self._all_sent()
        told, self._told = self._told or self._record(), None
        record = told["record"]
        if told["request"] != self._request:  # The service has forgotten the images that wait: they were read in another way.
            self._request = told["request"]
            self._carried.ready.clear()
        self._far = FarBook(told, self._images("rows", record), self._images("former", record))
        self._base = self._far.base()
        self._now = time.monotonic(), {"revised": record["revised"], "listed": record["listed"], "out": record["choices"].get("out", [])}
        return self._base

    def request(self, ready: Mapping[str, Any], made: Mapping[str, str]) -> dict[str, Any]:
        """With the files in their places."""
        request = self._far.request(ready, made)
        request["files"], left = self._that_fit(request["files"])
        request["outside"] += [{"why": "too_much_at_once", "path": file["path"], "marks": [file["mark"]], "numbers": [file["number"]]} for file in left]
        self._fetch(request["files"])
        self._whole = self._whole or max(1.0, self.end - time.monotonic())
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
        self.fetching, stopped = self.fetching or bool(missing), threading.Event()
        with ThreadPoolExecutor(AT_ONCE) as threads:
            try:
                for some in _portions(missing.values()):
                    addresses = {one["number"]: one for one in self._ask(addresses=[[file["number"], file["copy"]] for file in some])["files"]}
                    if addresses.keys() != {file["number"] for file in some}:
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
            [address] = self._ask(addresses=[[file["number"], file["copy"]]])["files"] or [None]
            if address is None:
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
        self._those_sent()
        return True

    def changes(self) -> dict[str, Any]:
        if time.monotonic() - self._now[0] >= LOOK_SECONDS:
            self._ask(news={})
        return self._now[1]

    def nearly_all(self, seconds: float) -> bool:
        """Whether that is as much as any container has for a single file."""
        return self._whole is not None and seconds >= NEARLY * self._whole

    def save(self, read: int | None, now: str | None = None, **values: Any) -> None:
        """A long list is told less often: it is written anew as a whole. It says what became of the files, and so comes after their images."""
        if values:
            self._all_sent()
        for name, value in values.items():
            self.pauses[name] = len(json.dumps(value)) / LIST_BYTES_PER_SECOND
        self._seen = values.get("seen", self._seen)
        self._ask(news={**values, **({} if read is None else {"progress": {"read": read, "now": now}})})

    def bring(self, found: dict[str, Any], folder: Path | None) -> None:
        """The files of an image go to the storage, beside those of the images before it and while the next one is read."""
        kept = [*kept_files(found["image_info"])] if folder is not None else []
        size = sum((folder / name).stat().st_size for name in kept) if folder is not None else 0
        while self._sending and (len(self._sending) >= IMAGES_AT_ONCE or size + sum(one.size for one in self._sending) > SENDING_BYTES):
            self._first_sent()
        self._sending.append(_Sent(size, self._sender.submit(self._send, found, folder, kept) if folder is not None else None))

    def _send(self, found: dict[str, Any], folder: Path, kept: Sequence[str]) -> None:
        """They are not needed here any more."""
        from .runner import send

        info, packed = found["image_info"], self.folder / "packed" / found["id"]
        packed.mkdir(parents=True)
        try:
            ready = {name: (packed / str(number), pack(folder / name, packed / str(number))) for number, name in enumerate(kept)}
            shutil.rmtree(folder)
            found["attempt"] = self.attempt
            found["files"] = [{"path": name, **{what: record[what] for what in ("bytes", "sha256", "stored_bytes")}} for name, (_, record) in ready.items()]
            uploads = self.service.ask("outputs", {"field": {"id": found["id"], "back": found["back"], "channels": [one["channel_id"] for one in info["channels"]]}, "files": found["files"]})["uploads"]
            with ThreadPoolExecutor(AT_ONCE) as threads:
                for task in [threads.submit(send, upload, ready[upload["path"]][0], tuple(self.waits)) for upload in uploads]:
                    task.result()
        finally:
            shutil.rmtree(packed, ignore_errors=True)

    def _first_sent(self) -> None:
        """The first of the images that are sent is there, and the service hears of it. That it was read is not lost when the time is over."""
        one = self._sending[0]
        while one.files is not None and wait([one.files], timeout=0.5).not_done:
            if self.cancel.is_set():
                raise GivenBack
        self._sending.popleft()
        if one.files is not None:
            one.files.result()
        one.tell()

    def _all_sent(self) -> None:
        while self._sending:
            self._first_sent()

    def close(self) -> None:
        """What was not told of is not there."""
        self._sending.clear()
        self._sender.shutdown(wait=True, cancel_futures=True)

    def wait(self, found: dict[str, Any]) -> None:
        """An image that takes the place of another at the end is told once it is there, and nothing of it is needed here but what decides
        about others."""
        def tell() -> None:
            row = self._far.row(found)
            self._ask(news={"field": found, "request": self._request})
            found["row"] = slim(row, (*OF_THE_READING, *OF_THE_PIXELS))
            for name in ("image_info", "files", "made_of"):
                found.pop(name, None)

        self._told_with(tell)

    def forget(self, found: Mapping[str, Any]) -> None:
        """Nothing of it lies here."""

    def add(self, found: Mapping[str, Any], read: int, now: str | None) -> None:
        def tell() -> None:
            self._ask(news={"field": found, "progress": {"read": read, "now": now}})
            row = slim(self._far.row(found))
            self._infos["rows", row["id"]] = row["image_info"]
            self._far.rows.append(row)

        self._told_with(tell)

    def _told_with(self, tell: Callable[[], None]) -> None:
        """Said of the image that was read last. The first one of a container is waited for: somebody looks at the screen."""
        self._sending[-1].tell = tell
        if not self._any_told:
            self._any_told = True
            self._all_sent()
        self._those_sent()

    def _those_sent(self) -> None:
        """Tells of the images that are there by now."""
        while self._sending and (self._sending[0].files is None or self._sending[0].files.done()):
            self._first_sent()

    def finish(self, end: Mapping[str, Any], alive: Callable[[], object]) -> bool:
        """What was seen goes ahead, for it can be as long as all the rest. The number says which end it is, when the answer is lost and it
        is asked again. The exchange of many images takes its time: a try that comes meanwhile is told to come later."""
        self._all_sent()
        if end["seen"] != self._seen:
            self.save(None, seen=end["seen"])
        plan = {name: value for name, value in self._far.planned(end).items() if name != "seen"}
        self._ends += 1
        more = self._ask(END_SECONDS, END_WAITS, end={
            **plan, "base": {**plan["base"], "choices": {name: value for name, value in plan["base"]["choices"].items() if name in ("fields", "change", "back")}},
            "came": [found["id"] for found in plan["came"]], "number": self._ends, "seconds": round(time.monotonic() - self.begun, 1)})["more"]
        for found in plan["came"]:
            self._infos["rows", found["id"]] = self._far.row(found)["image_info"]
        for fid, facts in (*plan["facts"].items(), *((fid, one["facts"]) for fid, one in plan["changed"].items())):
            if known := self._infos.get(("rows", fid)):
                self._infos["rows", fid] = with_facts(known, facts)
        return more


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
    """Without the images: those that wait are in the database (RemoteBook.wait), and those that were added are images that are there."""
    return {**{name: value for name, value in vars(carried).items() if name not in ("ready", "made", "came")}, "unfetched": unfetched}


def _carried(left: Mapping[str, Any] | None) -> tuple[Carried, int]:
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
        carried, unfetched = book.begin()
        book.take_over(carried)
        read_all(store, settings, {"id": work["job"]}, folder / "attempt", cancel.is_set, None, carried, book)
        return Read(None)
    except TimeOver:
        unfetched = unfetched + 1 if book.fetching else 0
        # Neither one that cannot be fetched in time nor one of which nothing comes goes on for ever.
        return Read("job_time_limit") if unfetched >= FETCHES or carried.idle >= IDLE else Read("import_paused", _left(carried, unfetched))
    except GivenBack:
        return Read("job_cancelled", _left(carried, unfetched))
    except DiskFull as problem:
        return Read("disk_full", trouble=described(problem))
    except Refused as refused:
        trouble = {**described(refused), "status": refused.status}
        if refused.status in (413, 422):
            return Read("import_failed", trouble=trouble)
        if refused.status == 404 and not cancel.is_set():  # The entry does not know this way yet, for some minutes of a release: later.
            return Read("storage_unavailable", _left(carried, unfetched), trouble)
        raise
    except StorageError as problem:
        return Read("storage_unavailable", _left(carried, unfetched), described(problem))
    except Exception as problem:  # its message may hold names of files
        if str(problem) == "bundle_file_damaged":
            return Read("stored_file_damaged", trouble=described(problem))
        return Read("disk_full" if ended_by_full_disk(store, problem) else "import_failed", trouble=described(problem))
    finally:
        book.close()
        shutil.rmtree(folder, ignore_errors=True)
