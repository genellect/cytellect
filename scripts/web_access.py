"""The Web service as the tools speak to it (scripts/variety_run.py, scripts/flow_yardsticks.py): with a session, and with files that go
straight to the storage, as those of the screens do (apps/web/src/lib/workspace/file-ways.ts). Nobody's own session is ever asked for.

The test environment is entered with --session-added, as the check person alone (`check-person` of scripts/cloud_setup.py). No program
here has that session: the proxy of the development environment adds it to every request for that one host (a network secret, the header
Cookie), after the request has left this computer, and whether or not a tool speaks of one: so this is the only way to any address that is
not this computer. Whose it is, is asked before anything else, and with any other the tool stops. Every request then names that account, and
the entry refuses it once the session is another one's.

The stack of this computer (scripts/cloud_stack.py) writes a session of its made-up people into a file outside the checkout. It comes from
there or from the variable CYTELLECT_WEB_SESSION, never from the command line, which other programs see. It is sent to this computer alone,
and is neither printed nor written down.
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
ACCOUNT = "x-cytellect-account"  # whom a request is meant for: the entry answers 409 where the session is another one's (services/app-worker/src/index.ts)
ADDED = "CYTELLECT_WEB_SESSION_ADDED"  # tells the browser of flow-researcher.mjs that the session comes on the way
HERE = ("localhost", "127.0.0.1")
TRIES, WAITS = 5, (1, 2, 4, 8)  # seconds
CHECK_PERSON = ("check-a@cytellect.invalid", "確認用 A")  # the address and the laboratory: those of scripts/cloud_setup.py, which has to stand alone
GOOD_SECONDS = 14 * 60  # for which an address of the storage is used; the storage takes it for 15 minutes
PIECE = 1024 * 1024  # bytes of a file that are read at once
AGAIN = (429, 502, 503, 504)  # who answers so cannot answer now, and has done nothing
HELD = {"budget", "paused", "lab_images"}  # why jobs wait for longer than their turn, for days if need be


class Away(Exception):
    """The service does not answer, does not know the session any more, or holds its jobs back: that says nothing of an image, and the
    run ends there. It can be started again and goes on with the next one."""


class Replaced(Away):
    """The service has another version now, or the session is another one's: the same command would not go on."""


class Silent(Away):
    """The service or the storage gave no answer to what was asked of it. Mostly that is its own trouble; an image can also be the cause."""


def without_addresses(text: str) -> str:
    """For a record: an address of the storage names the account and is signed."""
    return re.sub(r"\bhttps?:/*[^\s\"'<>）」]+", "（住所）", text)


def known(version: str) -> bool:
    """Whether a version names one state of the product: a commit, with a mark for what was edited since."""
    return re.fullmatch(r"[0-9a-f]{40}(\+[0-9a-f]{8})?", version) is not None


def safe(url: str) -> bool:
    """Whether what is sent there is seen by nobody on the way."""
    parts = urlsplit(url)
    return parts.scheme == "https" and bool(parts.hostname) or parts.scheme == "http" and parts.hostname in HERE


class Session(httpx.Auth):
    """Goes with a request to `origin`; one to any other address is not sent at all. `value` None: it is added on the way."""

    def __init__(self, origin: str, value: str | None):
        parts = urlsplit(origin)
        if not safe(origin) or parts.path.strip("/") or parts.query or parts.username:
            raise SystemExit("A session goes to an address such as https://app.example or http://localhost:8970, and to no other kind")
        if value is None and parts.scheme != "https":
            raise SystemExit("A session is added on the way to an address with https alone")
        if value is not None and not re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
            raise SystemExit("What was given is not a session")  # and what it is is not said
        self.origin, self._value, self._place = f"{parts.scheme}://{parts.netloc}", value, httpx.URL(origin)

    @property
    def added(self) -> bool:
        return self._value is None

    def __repr__(self) -> str:
        return "Session()"

    def auth_flow(self, request: httpx.Request) -> Iterator[httpx.Request]:
        there, place = request.url, self._place
        if (there.scheme, there.host, there.port) != (place.scheme, place.host, place.port):
            raise SystemExit("A request would have taken the session to another address")
        request.headers.pop("cookie", None)
        if self._value is not None:
            request.headers["cookie"] = f"{COOKIE}={self._value}"
        yield request

    def environment(self) -> dict[str, str]:
        """For the browser of flow-researcher.mjs, which holds the same rule."""
        return {ADDED: "1"} if self._value is None else {VARIABLE: self._value}


def given(origin: str, file: Path | None, added: bool = False) -> Session | None:
    """The session from outside, or None where nobody speaks of one, on this computer alone. Programs that are started later do not get the
    variable."""
    value = os.environ.pop(VARIABLE, None)
    if added:
        if value is not None or file is not None:
            raise SystemExit("A session is given, or added on the way: not both")
        return Session(origin, None)
    if file is not None:
        file = file.expanduser().resolve()
        if file.is_relative_to(ROOT):
            raise SystemExit("The file of the session must be outside the checkout")
        value = file.read_text(encoding="utf-8")
    if urlsplit(origin).hostname not in HERE:
        raise SystemExit("Without --session-added the tool goes to a Cytellect of this computer alone. The test environment is entered with "
                         "--session-added, as the check person")
    return None if value is None else Session(origin, value.strip())  # an empty one is a mistake, and is refused


# --- what a run asks of the service --------------------------------------------------------------------------------------

@dataclass
class Meter:
    """What one image has asked of the service. A change of a job that lies between two looks counts as half-way between them: taken at the
    later one, every job would be half a second too long. A job that is found running at the first look began just before it, when it was
    asked for; one that no look found running counts from the look before. A job is `running` from when it is handed to a container: where one
    has to start for it, the start is in these seconds, as it is in those of the ledger, which is right where the two differ."""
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
            kind, seconds = kinds.setdefault(job["kind"], {"count": 0, "seconds": 0.0, "longest": 0.0}), job.get("ended", job["asked"]) - job.get("running", job["asked"])
            kind["count"] += 1
            kind["seconds"], kind["longest"] = round(kind["seconds"] + seconds, 1), max(kind["longest"], round(seconds, 1))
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
        self.account = ""
        client.event_hooks = {**client.event_hooks, "response": [*client.event_hooks["response"], self._still]}
        self.client_get = client.get
        client.get = self._asked  # type: ignore[method-assign]

    @staticmethod
    def _still(answer: httpx.Response) -> None:
        if answer.status_code == 409 and "account_changed" in answer.text:
            raise Replaced("the session is that of somebody else now, and nothing more is sent")

    def who(self) -> str:
        """The account that is signed in now, as the header names it."""
        me = self.get("/v1/auth/web/me")
        return f"{me['user']}.{me['lab']['id']}"

    def _asked(self, *given: Any, **named: Any) -> httpx.Response:
        for wait in (*WAITS, None):
            try:
                answer = self.client_get(*given, **named)
                if answer.status_code == 401:
                    raise Away("the session has ended")
                if answer.status_code not in AGAIN:
                    return answer
                why = f"{answer.status_code}"
            except httpx.TransportError as problem:
                why = type(problem).__name__
            if wait is not None:
                time.sleep(wait)
        raise Silent(f"the service does not answer ({why})")

    def _check(self, response, expected=(200, 201, 202)):
        if response.status_code == 401:
            raise Away("the session has ended")
        if response.status_code in AGAIN:
            raise Silent(f"the service does not answer ({response.status_code})")
        return super()._check(response, expected)

    def post(self, path: str, body: Any = None, **kwargs):
        try:
            return super().post(path, body, **kwargs)
        except httpx.TransportError as problem:
            raise Silent(f"the service does not answer ({type(problem).__name__})") from None

    def put(self, path: str, body: Any):
        try:
            return super().put(path, body)
        except httpx.TransportError as problem:
            raise Silent(f"the service does not answer ({type(problem).__name__})") from None

    def zip_of(self, job: str, name: str) -> bytes:
        """A ZIP comes from the storage, at an address of its own."""
        url = self.get(f"/v1/jobs/{job}/files/{name}/link")["url"]
        if not safe(url):
            raise ValueError("an address without https")
        for wait in (*WAITS, None):
            try:
                answer = self.storage.get(url)
                if answer.status_code not in AGAIN:
                    break
                why = f"{answer.status_code}"
            except httpx.TransportError as problem:
                why = type(problem).__name__
            if wait is not None:
                time.sleep(wait)
        else:
            raise Silent(f"the storage does not answer ({why})")
        if not answer.is_success:
            raise build.ApiError(f"the storage gives no {name}: {answer.status_code}")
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
                    raise Silent("the storage does not take a file")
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
    """The service, once it has taken the session: where that is added on the way, only as the check person. Until then nothing is sent there
    but this one question."""
    api = WebApi(session)
    try:
        me = api.get("/v1/auth/web/me")
    except (Away, build.ApiError) as problem:
        raise SystemExit(f"The service does not take this session: {without_addresses(str(problem))}" + (
            ". Is it saved as a network secret of this environment, for this host?" if session.added else "")) from None
    if session.added and (me.get("email"), (me.get("lab") or {}).get("name")) != CHECK_PERSON:  # and who it is is not said
        raise SystemExit("The session that is added is not that of the check person in its own laboratory. Nothing was changed. Make one with "
                         "`cloud_setup.py check-person` (docs/varied-images.md)")
    api.account = api.client.headers[ACCOUNT] = f"{me['user']}.{me['lab']['id']}"
    return api


def held_back(jobs: list[dict[str, Any]], late: bool = False) -> None:
    """Ends the run where the service holds its jobs back: nobody waits for a new month. `late`: the time for the jobs is over, and no
    reason is good any more, not even that all containers are taken."""
    if why := Counter(job["waiting"] for job in jobs if job["state"] == "queued" and (job.get("waiting") in HELD or late and job.get("waiting"))):
        raise Away(f"the service holds its jobs back ({why.most_common(1)[0][0]})")
