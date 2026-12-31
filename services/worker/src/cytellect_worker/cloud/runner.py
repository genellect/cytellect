"""Does the jobs of a container of the Web service: takes each with its ticket, lets it be done with its bundle alone (run.py), sends what
came out, and says how it ended (cytellect_api.cloud.worker_routes). It knows no address but that of the service, and no key.

Each line of the standard input is a job: {"ticket", "base", "boot_seconds"}, or with "pull": true as many jobs as the service has
until there is none. For each line one comes back: `ok`, `refused` where somebody else has the job or nobody wants it any more, or
`failed`. A job on a GPU that did not end well is `failed` in any case, and the last one of its line: the server beside may still
calculate for it, and is started again before the next line (infra/modal_analysis.py). Nothing else is written there. A SIGTERM ends the job
that runs, which the service then gives to another container.
"""

import contextlib
import http.client
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import psutil
from cytellect_api.cloud.outputs import LARGEST_BODY, packed_files
from cytellect_api.cloud.reading import VERSION as READING
from cytellect_api.db import Store, uid
from cytellect_api.files import StorageError

from ..supervision import AnalysisSession
from .originals import SECONDS as PACKING_SECONDS
from .originals import Original, pack_originals
from .reading import read_import
from .run import Ended, run_bundle, settings_of

SENT_AT_ONCE = 16
WAITS = (0.5, 1.0, 2.0, 4.0)  # until a request that got no answer is made again
ANSWER_SECONDS = 60.0
PULL_SECONDS = 600.0  # after which a container that fetches its jobs takes no other one
CLAIM_SPARE = 60.0  # before its ticket ends: whoever says that it goes on has to be able to
WARM_SECONDS = 60.0
IMPORT_SPARE = 60.0  # before the time of an import is over: for the word that it goes on in another container
OVER_SECONDS = 60.0  # after the time of a job, when this process ends itself: something does not stop
EMPTY_SECONDS = 2.0  # for a process of a runner that died to end as well, which may still be writing
AGENT = "Cytellect-worker/1"  # Cloudflare refuses the name that Python gives itself.
Said = Literal["ok", "refused", "failed"]


class Refused(Exception):
    """The service does not want this container to go on: 401, 409, or another answer that a second try would not change."""

    def __init__(self, status: int):
        super().__init__(str(status))
        self.status = status


def _again(status: int) -> bool:
    return status >= 500 or status == 429


def _job_of(work: Mapping[str, Any]) -> dict[str, Any]:
    return next(row for row in work["rows"]["jobs"] if row["id"] == work["job"])


def _on_gpu(work: Mapping[str, Any]) -> bool:
    return _job_of(work).get("stage") == "gpu"


class Service:
    """The routes of a container, for one job."""

    def __init__(self, base: str, ticket: str, waits: tuple[float, ...] = WAITS):
        self.base, self.ticket, self.waits = base.rstrip("/"), ticket, waits

    def ask(self, route: str, body: Mapping[str, Any], seconds: float | None = None, waits: Sequence[float] | None = None) -> dict[str, Any]:
        """Refused as above. StorageError where the service gives no answer after all, each time within so many `seconds`."""
        data = json.dumps(body).encode()
        for wait in (*(self.waits if waits is None else waits), None):
            request = urllib.request.Request(f"{self.base}/v1/internal/worker/{route}", data, method="POST", headers={
                "content-type": "application/json", "authorization": f"Bearer {self.ticket}", "user-agent": AGENT})
            try:
                with urllib.request.urlopen(request, timeout=seconds or ANSWER_SECONDS) as answer:
                    return json.loads(answer.read() or b"{}")  # 204: nothing to do
            except urllib.error.HTTPError as error:
                error.close()
                if not _again(error.code):
                    raise Refused(error.code) from None
            except (OSError, http.client.HTTPException, ValueError):
                pass  # No answer, or half of one.
            if wait is not None:
                time.sleep(wait)
        raise StorageError("service_unavailable")


def send(upload: Mapping[str, Any], path: Path, waits: tuple[float, ...] = WAITS) -> None:
    """One file to its object. One that is there already was written by a try whose answer was lost."""
    address = urlsplit(upload["url"])
    kind = http.client.HTTPSConnection if address.scheme == "https" else http.client.HTTPConnection
    for wait in (*waits, None):
        connection = kind(address.netloc, timeout=ANSWER_SECONDS)
        try:
            with path.open("rb") as body:
                connection.request("PUT", f"{address.path}?{address.query}", body, {**upload["headers"], "content-length": str(path.stat().st_size)})
                answer = connection.getresponse()
                said = answer.read()
            if answer.status < 300 or answer.status == 412 or answer.status == 409 and b"ObjectLockedByBucketPolicy" in said:
                return
            if not _again(answer.status):
                raise StorageError(f"http_{answer.status}")
        except (OSError, http.client.HTTPException) as error:
            if isinstance(error, StorageError):
                raise
        finally:
            connection.close()
        if wait is not None:
            time.sleep(wait)
    raise StorageError("no_answer")


def give_up() -> None:
    """The time of the job is long over, and it does not stop. Its container is paid for as long as this process runs: it ends, with all
    that it has started. The service has taken the job back by now."""
    for process in psutil.Process().children(recursive=True):
        with contextlib.suppress(psutil.Error):
            process.kill()
    os._exit(1)


class Runner:
    """The jobs of one container, one after another. An engine that runs, and the files, stay for the next job of the same analysis."""

    def __init__(self, folder: Path, *, waits: tuple[float, ...] = WAITS, memory_mb: int = 4096, warm: bool = True):
        self.folder, self.waits, self.memory_mb = folder, waits, memory_mb
        self.worker = {"image": os.environ.get("CYTELLECT_WORKER_IMAGE"), "version": os.environ.get("CYTELLECT_CODE_REVISION"), "cpu": None, "gpu": None,
                       "reading": READING}
        self._session = AnalysisSession(short_engine=True) if warm else None
        self._workspace: str | None = None
        self._emptied = False  # Whether what is in the folder is of this runner.
        self.stopping = threading.Event()
        self._busy = False  # From before a ticket is shown until the end of its job is taken.
        self._cancel: threading.Event | None = None
        self._warming: threading.Thread | None = None
        self._cold = threading.Event()

    def empty(self) -> None:
        """Nothing of before stays in the folder: a runner that died in this container leaves the files of its last job. A folder that is
        a disk of its own is emptied, and stays."""
        end = time.monotonic() + EMPTY_SECONDS
        while True:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder.mkdir(parents=True, exist_ok=True)
            if not any(self.folder.iterdir()):
                break
            if time.monotonic() >= end:
                raise OSError("folder_not_emptied")
            time.sleep(0.05)
        self._emptied = True

    def warm(self) -> None:
        """Start the engine beside, before it is known which job comes first."""
        session = self._session
        if session is None:
            return
        if not self._emptied:
            self.empty()
        settings = settings_of(self.folder, 540, self.memory_mb)
        self._warming = threading.Thread(daemon=True, target=lambda: session.prepare(
            None, settings, Store(self.folder, database_url=settings.database_url), WARM_SECONDS, self._cold))
        self._warming.start()

    def _warmed(self, analysis: bool) -> None:
        """The folder and the session are free for a job. Only an analysis waits for the engine: for another job it is stopped."""
        if self._warming is not None:
            if not analysis:
                self._cold.set()
            self._warming.join()
            self._warming = None

    def stop(self) -> bool:
        """This container ends. Whether a job runs, which has to be given back first."""
        self.stopping.set()
        self._cold.set()  # A job may be waiting for the engine.
        cancel = self._cancel
        if cancel is not None:
            cancel.set()
        return self._busy

    def close(self) -> None:
        self._cold.set()
        self._warmed(False)
        if self._session is not None:
            self._session.stop()

    def _begin(self, workspace: str) -> None:
        """Nothing of another analysis stays, neither in a process nor on the disk."""
        if self._workspace is None and self._emptied:
            pass  # The engine that was started beside has its files there.
        elif workspace != self._workspace:
            self.close()
            self.empty()
        self._workspace = workspace

    def do(self, ticket: str, base: str, boot_seconds: float = 0.0) -> Said:
        self._busy = True
        try:
            return self._start(ticket, base, boot_seconds)
        finally:
            self._busy = False

    def pull(self, ticket: str, base: str, boot_seconds: float = 0.0) -> Said:
        """One job after another, as long as there are any."""
        self._busy = True
        try:
            return self._fetch(ticket, base, boot_seconds)
        finally:
            self._busy = False

    def _start(self, ticket: str, base: str, boot_seconds: float) -> Said:
        begun, service = time.monotonic(), Service(base, ticket, self.waits)
        try:
            work = service.ask("start", {"worker": {**self.worker, "nonce": uid()}})
        except Refused:
            return "refused"
        except StorageError:
            return "failed"  # The job is taken back when its time is over.
        return self._do(service, work, begun, boot_seconds, lambda: False)

    def _fetch(self, ticket: str, base: str, boot_seconds: float) -> Said:
        end, following, promised = time.monotonic() + PULL_SECONDS, False, False

        def goes_on() -> bool:
            """What `finish` says. The service then starts one container fewer, so the next job is asked for, however long the answer takes."""
            nonlocal promised
            promised = time.monotonic() < end and not self.stopping.is_set()
            return promised

        while (promised or time.monotonic() < end) and not self.stopping.is_set():
            promised = False
            begun, service = time.monotonic(), Service(base, ticket, self.waits)
            try:
                work = service.ask("claim", {"worker": {**self.worker, "nonce": uid()}, "next": following})
            except Refused as refused:
                following = True
                if refused.status == 409:
                    continue  # The files of that job could not be found. It has failed, and is not the next one again.
                return "refused"
            except StorageError:
                return "failed"
            if not work:
                break
            following, end = True, min(end, begun + work["claim_seconds"] - CLAIM_SPARE)
            how = self._do(service, work, begun, boot_seconds, goes_on)
            if how == "failed" and _on_gpu(work):
                return how
            boot_seconds = 0.0
        return "ok"

    def _do(self, service: Service, work: dict[str, Any], begun: float, boot_seconds: float, goes_on: Callable[[], bool]) -> Said:
        service.ticket = work["session"]
        cancel, superseded, over, late = threading.Event(), threading.Event(), threading.Event(), threading.Event()
        self._cancel = cancel
        if self.stopping.is_set():
            cancel.set()

        def beat() -> None:
            while not over.wait(work["heartbeat_seconds"]):
                try:
                    if service.ask("heartbeat", {})["continue"]:
                        continue
                except Refused:
                    superseded.set()
                except StorageError:
                    continue  # It may answer the next time. If not, the end is refused.
                cancel.set()
                return

        def end() -> None:
            late.set()
            cancel.set()

        beating = threading.Thread(target=beat, daemon=True)
        beating.start()
        # For the run as a whole: the job's own limit (supervision.py) begins anew with each step. A minute later the lease ends.
        limit = threading.Timer(work["run_seconds"], end)
        limit.daemon = True
        limit.start()
        hanging = threading.Timer(work["run_seconds"] + OVER_SECONDS, give_up)
        hanging.daemon = True
        hanging.start()
        ended: Ended | None = None
        carried: dict[str, Any] | None = None
        trouble: dict[str, Any] | None = None
        originals: Sequence[Original] = ()
        shutil.rmtree(self.folder / "import", ignore_errors=True)  # of an import whose end was not taken
        job, on_gpu = _job_of(work), _on_gpu(work)
        try:
            self._warmed(job["kind"] == "analysis")
            self._begin(work["rows"]["workspaces"][0]["id"])
            if job["kind"] == "import":  # It has sent its images one by one.
                read = read_import(service, work, job["lease"], self.folder / "import", cancel, begun + work["run_seconds"] - IMPORT_SPARE,
                                   begun - boot_seconds, self.waits, self.memory_mb)
                error, carried, trouble, originals = read.error, read.carried, read.trouble, read.originals
            else:
                ended = run_bundle(self.folder, work, self._session, cancel, self.memory_mb)
                error = "job_cancelled" if cancel.is_set() else ended.error
                if error is None:
                    error = self._send(service, job, ended, cancel)
        except Refused:
            hanging.cancel()
            return "refused"
        except Exception:  # Its text can hold a path. The service is told that something here went wrong.
            error = "worker_supervision_failed"
        finally:
            limit.cancel()
            over.set()
            beating.join()
            self._cancel = None
        if superseded.is_set():
            hanging.cancel()
            return "failed" if on_gpu else "refused"
        if late.is_set() and error == "job_cancelled":
            error = "import_paused" if carried is not None else "job_time_limit"
        elif error is not None and self.stopping.is_set():
            error = "worker_interrupted"
        seconds = boot_seconds + time.monotonic() - begun
        said = {"error": error, "outcome": ended.outcome if ended is not None and error is None else None,
                "usage": {"seconds": round(seconds, 1), "peak_rss_mb": ended.peak_rss_mb if ended else 0}, "next": not (on_gpu and error) and not originals and goes_on(),  # Nobody shall wait until those are packed.
                **({"carried": carried} if carried is not None and error in ("import_paused", "storage_unavailable") else {}), **({"trouble": trouble} if trouble else {})}
        if len(json.dumps(said)) > LARGEST_BODY:
            said["outcome"] = None  # The service reads it from the report when somebody needs it.
        try:
            service.ask("finish", said)
        except Refused:
            return "failed" if on_gpu and error else "refused"
        except StorageError:
            return "failed"
        finally:
            hanging.cancel()
        if originals:
            self._pack(service, originals, lambda: boot_seconds + time.monotonic() - begun)
        return "ok" if error is None else "failed"

    def _pack(self, service: Service, originals: Sequence[Original], worked: Callable[[], float]) -> None:
        """The import has ended, and its place is free for others. What goes wrong here is told to nobody."""
        hanging = threading.Timer(PACKING_SECONDS + OVER_SECONDS, give_up)
        hanging.daemon = True
        hanging.start()
        try:
            pack_originals(service, originals, self.folder / "originals", worked, self.stopping)
        except Exception:
            pass
        finally:
            hanging.cancel()
            shutil.rmtree(self.folder / "import", ignore_errors=True)

    def _send(self, service: Service, job: Mapping[str, Any], ended: Ended, cancel: threading.Event) -> str | None:
        """The files of a result to their objects. The code of what went wrong, or None."""
        folder = self.folder / "packed"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        assert ended.output is not None
        try:
            ready = packed_files(job["kind"], job.get("stage"), ended.output, folder)
        except ValueError as refused:
            return str(refused) if str(refused) in ("output_not_allowed", "output_missing", "compression_failed") else "worker_supervision_failed"
        try:
            uploads = service.ask("outputs", {"files": [{"path": name, **{what: record[what] for what in ("bytes", "sha256", "stored_bytes")}}
                                                        for name, (_, record) in ready.items()]})["uploads"]
        except Refused as refused:
            if refused.status == 422:
                return "output_not_allowed"
            if refused.status == 404:  # The workspace was deleted. Its job is cancelled, and `finish` frees the place.
                return "job_cancelled"
            raise
        with ThreadPoolExecutor(SENT_AT_ONCE) as threads:
            tasks = [threads.submit(send, upload, ready[upload["path"]][0], self.waits) for upload in uploads]
            try:
                for task in tasks:
                    task.result()
                    if cancel.is_set():
                        return "job_cancelled"
            except StorageError:
                return "storage_unavailable"
            finally:
                threads.shutdown(wait=True, cancel_futures=True)
        return None


def self_test(folder: Path) -> dict[str, bool]:
    """What the image has to have, asked from inside (infra/Dockerfile.python, stage cloud-worker). Nothing is sent anywhere."""
    def writable(place: str) -> bool:
        try:
            Path(place).mkdir(parents=True, exist_ok=True)
            (Path(place) / ".try").write_bytes(b"")
            (Path(place) / ".try").unlink()
            return True
        except OSError:
            return False

    session, settings = AnalysisSession(short_engine=True), settings_of(folder, 540, 4096)
    try:
        engine = session.prepare(None, settings, Store(folder, database_url=settings.database_url), WARM_SECONDS)
    finally:
        session.stop()
    return {"engine": engine, "folders": all(writable(os.environ[name]) for name in ("CYTELLECT_DATA_DIR", "TMPDIR", "MPLCONFIGDIR")),
            # Modal's own part looks for these two in PATH.
            "pip": subprocess.run(["python", "-m", "pip", "--version"], capture_output=True).returncode == 0,
            "no_model": not Path("/opt/cellpose-models").exists(), "revision": bool(os.environ.get("CYTELLECT_CODE_REVISION"))}


def main(arguments: list[str]) -> int:
    folder = Path(os.environ.get("CYTELLECT_DATA_DIR", "/tmp/cytellect-job"))
    if arguments == ["--self-test"]:
        found = self_test(folder)
        print(json.dumps(found))
        return 0 if all(found.values()) else 1
    runner = Runner(folder)
    runner.empty()

    def ended(*_signal: Any) -> None:
        if not runner.stop():
            raise SystemExit(0)

    signal.signal(signal.SIGTERM, ended)
    try:
        if os.environ.get("CYTELLECT_FIJI_EXECUTABLE"):
            runner.warm()
        for line in sys.stdin:
            if line.strip():
                asked = json.loads(line)
                how = runner.pull if asked.get("pull") is True else runner.do
                print(how(asked["ticket"], asked["base"], float(asked.get("boot_seconds") or 0)), flush=True)
            if runner.stopping.is_set():
                break
    finally:
        runner.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
