"""Does the jobs of a container of the Web service: takes each with its ticket, lets it be done with its bundle alone (run.py), sends what
came out, and says how it ended (cytellect_api.cloud.worker_routes). It knows no address but that of the service, and no key.

Each line of the standard input is a job: {"ticket", "base", "boot_seconds"}. For each, one line comes back: `ok`, `refused` where
somebody else has the job or nobody wants it any more, or `failed`. Nothing else is written there.
"""

import http.client
import json
import os
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from cytellect_api.cloud.outputs import LARGEST_BODY, packed_files
from cytellect_api.db import uid
from cytellect_api.files import StorageError

from ..supervision import AnalysisSession
from .run import Ended, run_bundle

SENT_AT_ONCE = 16
WAITS = (0.5, 1.0, 2.0, 4.0)  # until a request that got no answer is made again
ANSWER_SECONDS = 60.0
AGENT = "Cytellect-worker/1"  # Cloudflare refuses the name that Python gives itself.
Said = Literal["ok", "refused", "failed"]


class Refused(Exception):
    """The service does not want this container to go on: 401, 409, or another answer that a second try would not change."""

    def __init__(self, status: int):
        super().__init__(str(status))
        self.status = status


def _again(status: int) -> bool:
    return status >= 500 or status == 429


class Service:
    """The four routes, for one job."""

    def __init__(self, base: str, ticket: str, waits: tuple[float, ...] = WAITS):
        self.base, self.ticket, self.waits = base.rstrip("/"), ticket, waits

    def ask(self, route: str, body: Mapping[str, Any]) -> dict[str, Any]:
        """Refused as above. StorageError where the service gives no answer after all."""
        data = json.dumps(body).encode()
        for wait in (*self.waits, None):
            request = urllib.request.Request(f"{self.base}/v1/internal/worker/{route}", data, method="POST", headers={
                "content-type": "application/json", "authorization": f"Bearer {self.ticket}", "user-agent": AGENT})
            try:
                with urllib.request.urlopen(request, timeout=ANSWER_SECONDS) as answer:
                    return json.loads(answer.read())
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


class Runner:
    """The jobs of one container, one after another. An engine that runs, and the files, stay for the next job of the same analysis."""

    def __init__(self, folder: Path, *, waits: tuple[float, ...] = WAITS, memory_mb: int = 4096, warm: bool = True):
        self.folder, self.waits, self.memory_mb = folder, waits, memory_mb
        self.worker = {"image": os.environ.get("MODAL_IMAGE_ID"), "version": os.environ.get("CYTELLECT_CODE_REVISION"), "cpu": None, "gpu": None}
        self._session = AnalysisSession(short_engine=True) if warm else None
        self._workspace: str | None = None

    def close(self) -> None:
        if self._session is not None:
            self._session.stop()

    def _begin(self, workspace: str) -> None:
        """Nothing of another analysis stays, neither in a process nor on the disk."""
        if workspace != self._workspace:
            self.close()
            shutil.rmtree(self.folder, ignore_errors=True)  # One that is a disk of its own is emptied, and stays.
            self.folder.mkdir(parents=True, exist_ok=True)
            if any(self.folder.iterdir()):
                raise OSError("folder_not_emptied")
            self._workspace = workspace

    def do(self, ticket: str, base: str, boot_seconds: float = 0.0) -> Said:
        begun, service = time.monotonic(), Service(base, ticket, self.waits)
        try:
            work = service.ask("start", {"worker": {**self.worker, "nonce": uid()}})
        except Refused:
            return "refused"
        except StorageError:
            return "failed"  # The job is taken back when its time is over.
        service.ticket = work["session"]
        cancel, superseded, over, late = threading.Event(), threading.Event(), threading.Event(), threading.Event()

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
        ended: Ended | None = None
        try:
            self._begin(work["rows"]["workspaces"][0]["id"])
            ended = run_bundle(self.folder, work, self._session, cancel, self.memory_mb)
            error = "job_cancelled" if cancel.is_set() else ended.error
            if error is None:
                error = self._send(service, work, ended, cancel)
        except Refused:
            return "refused"
        except Exception:  # Its text can hold a path. The service is told that something here went wrong.
            error = "worker_supervision_failed"
        finally:
            limit.cancel()
            over.set()
            beating.join()
        if superseded.is_set():
            return "refused"
        if late.is_set() and error == "job_cancelled":
            error = "job_time_limit"
        seconds = boot_seconds + time.monotonic() - begun
        said = {"error": error, "outcome": ended.outcome if ended is not None and error is None else None,
                "usage": {"seconds": round(seconds, 1), "peak_rss_mb": ended.peak_rss_mb if ended else 0}}
        if len(json.dumps(said)) > LARGEST_BODY:
            said["outcome"] = None  # The service reads it from the report when somebody needs it.
        try:
            service.ask("finish", said)
        except Refused:
            return "refused"
        except StorageError:
            return "failed"
        return "ok" if error is None else "failed"

    def _send(self, service: Service, work: Mapping[str, Any], ended: Ended, cancel: threading.Event) -> str | None:
        """The files of a result to their objects. The code of what went wrong, or None."""
        job = work["rows"]["jobs"][0] if len(work["rows"]["jobs"]) == 1 else next(row for row in work["rows"]["jobs"] if row["id"] == work["job"])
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


def main() -> int:
    runner = Runner(Path(os.environ.get("CYTELLECT_DATA_DIR", "/tmp/cytellect-job")))
    try:
        for line in sys.stdin:
            if line.strip():
                asked = json.loads(line)
                print(runner.do(asked["ticket"], asked["base"], float(asked.get("boot_seconds") or 0)), flush=True)
    finally:
        runner.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
