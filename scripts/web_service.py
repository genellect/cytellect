"""The Web service as the tools speak to it (scripts/variety_run.py, scripts/flow_yardsticks.py): as somebody who is signed in, whose
files go straight to the storage, as those of the screens do (apps/web/src/lib/workspace/file-ways.ts).

The session is whatever the browser of a signed-in person holds. It comes from the variable CYTELLECT_WEB_SESSION or from a file outside
the checkout, never from the command line, which other programs see. It is sent to the one address that was given and to no other, over
https or to this computer, and is neither printed nor written down.
"""
from __future__ import annotations

import os
import re
import threading
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from cytellect_showcase import build

ROOT = Path(__file__).resolve().parents[1]
VARIABLE, COOKIE = "CYTELLECT_WEB_SESSION", "__Host-cytellect-session"
HERE = ("localhost", "127.0.0.1")
TRIES, WAITS = 5, (1, 2, 4, 8)  # seconds
GOOD_SECONDS = 14 * 60  # for which an address of the storage is used; the storage takes it for 15 minutes
PIECE = 1024 * 1024  # bytes of a file that are read at once
HELD = {"budget", "paused", "lab_images"}  # why jobs wait for longer than their turn, for days if need be


class Away(Exception):
    """The service does not answer, does not know the session any more, or holds its jobs back: that says nothing of an image, and the
    run ends there. It can be started again and goes on with the next one."""


def safe(url: str) -> bool:
    """Whether what is sent there is seen by nobody on the way."""
    parts = urlsplit(url)
    return parts.scheme == "https" and bool(parts.hostname) or parts.scheme == "http" and parts.hostname in HERE


class Session(httpx.Auth):
    """Goes with a request to `origin`; one to any other address is not sent at all."""

    def __init__(self, origin: str, value: str):
        parts = urlsplit(origin)
        if not safe(origin) or parts.path.strip("/") or parts.query or parts.username:
            raise SystemExit("A session goes to an address such as https://app.example or http://localhost:8970, and to no other kind")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
            raise SystemExit("What was given is not a session")  # and what it is is not said
        self.origin, self._value, self._place = f"{parts.scheme}://{parts.netloc}", value, httpx.URL(origin)

    def __repr__(self) -> str:
        return "Session()"

    def auth_flow(self, request: httpx.Request) -> Iterator[httpx.Request]:
        there, place = request.url, self._place
        if (there.scheme, there.host, there.port) != (place.scheme, place.host, place.port):
            raise SystemExit("A request would have taken the session to another address")
        request.headers["cookie"] = f"{COOKIE}={self._value}"
        yield request

    def environment(self) -> dict[str, str]:
        """For the browser of flow-researcher.mjs, which holds the same rule."""
        return {VARIABLE: self._value}


def given(origin: str, file: Path | None) -> Session | None:
    """The session from outside, or None where there is none. Programs that are started later do not get the variable."""
    value = os.environ.pop(VARIABLE, "")
    if file is not None:
        file = file.expanduser().resolve()
        if file.is_relative_to(ROOT):
            raise SystemExit("The file of the session must be outside the checkout")
        value = file.read_text(encoding="utf-8")
    return Session(origin, value.strip()) if value else None


# --- what a run asks of the service --------------------------------------------------------------------------------------

@dataclass
class Meter:
    """What one image has asked of the service. A change of a job that lies between two looks counts as half-way between them: taken at the
    later one, every job would be half a second too long. A job that is found running at the first look began just before it, when it was
    asked for; one that no look found running counts from the look before. The ledger of the service is right, and this is near it."""
    part: str = "import"
    requests: int = 0
    sent: int = 0  # bytes, those of the files among them
    received: int = 0
    jobs: dict[str, dict[str, Any]] = field(default_factory=dict)
    looked: float = field(default_factory=time.monotonic)

    def saw(self, jobs: list[dict[str, Any]]) -> None:
        now = time.monotonic()
        between = (self.looked + now) / 2
        for job in jobs:
            new = job["id"] not in self.jobs
            own = self.jobs.setdefault(job["id"], {"kind": self.part if job["kind"] == "analysis" else job["kind"], "asked": self.looked})
            if job["state"] == "running":
                own.setdefault("running", now if new else between)
            elif job["state"] != "queued":
                own.setdefault("ended", now if new else between)
        self.looked = now

    def said(self) -> dict[str, Any]:
        kinds: dict[str, dict[str, Any]] = {}
        for job in self.jobs.values():
            kind = kinds.setdefault(job["kind"], {"count": 0, "seconds": 0.0})
            kind["count"] += 1
            kind["seconds"] = round(kind["seconds"] + job.get("ended", job["asked"]) - job.get("running", job["asked"]), 1)
        return {"requests": self.requests, "sent": self.sent, "received": self.received, "jobs": kinds}


_OWN = threading.local()


def meter() -> Meter:
    """That of the image that this thread takes through the product."""
    if not hasattr(_OWN, "meter"):
        _OWN.meter = Meter()
    return _OWN.meter


def new_meter() -> Meter:
    _OWN.meter = Meter()
    return _OWN.meter


def counted(client: httpx.Client) -> httpx.Client:
    def note(answer: httpx.Response) -> None:
        answer.read()
        own = meter()
        own.requests, own.sent, own.received = own.requests + 1, own.sent + int(answer.request.headers.get("content-length") or 0), own.received + len(answer.content)

    client.event_hooks = {**client.event_hooks, "response": [*client.event_hooks["response"], note]}
    return client


# --- the service ---------------------------------------------------------------------------------------------------------

class WebApi(build.Api):
    """The API behind its entry. What only asks is asked again when no answer comes; what may have been done is not done twice."""

    def __init__(self, session: Session):
        here = urlsplit(session.origin).hostname in HERE
        client = counted(httpx.Client(base_url=session.origin, auth=session, timeout=300, trust_env=not here))
        super().__init__(client, None, None, session.origin)
        self.storage = counted(httpx.Client(timeout=600, trust_env=not here))  # has no session
        self.client_get = client.get
        client.get = self._asked  # type: ignore[method-assign]

    def _asked(self, *given: Any, **named: Any) -> httpx.Response:
        for wait in (*WAITS, None):
            try:
                answer = self.client_get(*given, **named)
                if answer.status_code not in (429, 502, 503, 504):
                    return answer
                why = f"{answer.status_code}"
            except httpx.TransportError as problem:
                why = type(problem).__name__
            if wait is not None:
                time.sleep(wait)
        raise Away(f"the service does not answer ({why})")

    def _check(self, response, expected=(200, 201, 202)):
        if response.status_code == 401:
            raise Away("the session has ended")
        return super()._check(response, expected)

    def post(self, path: str, body: Any = None, **kwargs):
        try:
            return super().post(path, body, **kwargs)
        except httpx.TransportError as problem:
            raise Away(f"the service does not answer ({type(problem).__name__})") from None

    def put(self, path: str, body: Any):
        try:
            return super().put(path, body)
        except httpx.TransportError as problem:
            raise Away(f"the service does not answer ({type(problem).__name__})") from None

    def zip_of(self, job: str, name: str) -> bytes:
        """A ZIP comes from the storage, at an address of its own."""
        url = self.get(f"/v1/jobs/{job}/files/{name}/link")["url"]
        if not safe(url):
            raise ValueError("an address without https")
        answer = self.storage.get(url)
        answer.raise_for_status()
        return answer.content

    def send_files(self, place: str, files: list[Path]) -> None:
        """The files of an import, each by its number in the list, straight to the storage."""
        for number, path in enumerate(files):
            if path.stat().st_size:
                self._send(place, number, path)

    def _send(self, place: str, number: int, path: Path) -> None:
        size, failed = path.stat().st_size, 0
        while True:
            began, known = time.monotonic(), self.post(f"{place}/addresses", {"numbers": [number]})[0]
            broke = not known["parts"]
            for part in known["parts"]:
                if time.monotonic() - began > GOOD_SECONDS:
                    break  # the addresses are too old: new ones for the rest
                if broke := not self._put(path, part):
                    break
            else:
                # Only what the service has noted is there. It says less where the storage has not put the parts together, or has more to give.
                if self.post(f"{place}/arrived", {"numbers": [number]})[0]["received"] >= size:
                    return
            if broke:
                failed += 1
                if failed == TRIES:
                    raise Away("the storage does not take a file")
                time.sleep(WAITS[failed - 1])

    def _put(self, path: Path, part: dict[str, Any]) -> bool:
        if not safe(part["url"]):
            raise ValueError("an address without https")

        def content() -> Iterator[bytes]:
            left = part["bytes"]
            with path.open("rb") as file:
                file.seek(part["offset"])
                while left and (some := file.read(min(left, PIECE))):
                    left -= len(some)
                    yield some
        try:
            answer = self.storage.put(part["url"], content=content(), headers={**part["headers"], "content-length": str(part["bytes"])})
        except httpx.TransportError:
            return False
        return answer.is_success or answer.status_code == 412  # it had come before, and its answer was lost

    def version(self) -> str:
        """The commit of the service."""
        return self.client.get("/v1/ready").headers.get("x-cytellect-version") or "unknown"


def web_api(session: Session) -> WebApi:
    api = WebApi(session)
    if api.client.get("/v1/auth/web/me").status_code != 200:
        raise SystemExit("The service does not know this session: sign in again")
    return api


def held_back(jobs: list[dict[str, Any]]) -> None:
    """Ends the run where the service holds its jobs back: nobody waits for a new month."""
    if why := Counter(job["waiting"] for job in jobs if job["state"] == "queued" and job.get("waiting") in HELD):
        raise Away(f"the service holds its jobs back ({why.most_common(1)[0][0]})")
