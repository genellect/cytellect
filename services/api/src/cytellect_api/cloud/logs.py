"""The log of the Web service: the one place that decides what may be written (docs/drafts/cloud-migration/contracts.md, section 9).

A line is one JSON object with names from FIELDS alone, whose values have a form that no research has: numbers, UUIDs, short codes. The
text of an error, of a warning or of a library's own line is never written, because it can hold the name of a file, a condition or a row.
What is left of an error is its type and the line of our code where it arose.
"""

import atexit
import contextlib
import functools
import json
import logging
import math
import os
import queue
import re
import secrets
import sys
import threading
import time
import traceback
import warnings
from collections.abc import Mapping
from contextvars import Context, ContextVar, copy_context
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..principal import PRINCIPAL

# The number of the request that this code runs for, as the X-Request-Id of its answer names it.
REQUEST_ID: ContextVar[str | None] = ContextVar("cytellect_request_id", default=None)

UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
TEXT = re.compile(r"[A-Za-z0-9_.:/{}-]{1,200}")
# What may be written, in this order. services/app-worker/src/log.ts has the same names (tests/test_cloud_logs.py).
NUMBERED = ("request_id", "job_id", "attempt", "workspace_id", "lab_id")
WRITTEN = ("time", "severity", "event", "route", "method", "stage", "pool", "code", "version", "instance", "error", "where")
COUNTED = ("status", "ms", "count", "bytes", "seconds", "returned", "handed", "expired", "running", "waiting", "originals", "uploads_expired")
FIELDS = (*WRITTEN[:3], *NUMBERED, *WRITTEN[3:], *COUNTED)
INSTANCE = secrets.token_hex(4)  # This process, among those that run at once.
OUR_CODE = re.compile(r"(?:^|/)(cytellect_[a-z]+/[a-z0-9_/]+\.py)$")
FAILED = "cytellect.failed"  # In the scope of a request: the error that its answer does not name.
SLOW_LOCK = 0.1  # Seconds for which a transaction waits before that is worth a line.
FLUSH_SECONDS = 1.5  # For the last errors to be sent: Cloud Run ends a container 2 seconds after the server's own 8 (cli.py).


def _in_service() -> bool:
    return os.environ.get("CYTELLECT_RUNTIME") == "cloud"


def _kept(name: str, value: Any) -> Any:
    if name in COUNTED:
        fits = isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
    else:
        fits = isinstance(value, str) and (UUID if name in NUMBERED else TEXT).fullmatch(value) is not None
    return value if fits else "invalid"


def log(event: str, severity: str = "INFO", **fields: Any) -> None:
    """One line on the standard output. A field without a value is left out. One with another name is a mistake of the code: the tests
    stop at it, the service drops it and says so."""
    unknown = fields.keys() - set(FIELDS)
    if unknown and not _in_service():
        raise ValueError(f"log_field_unknown: {', '.join(sorted(unknown))}")
    given = {"severity": severity, "event": event, "request_id": REQUEST_ID.get(), "version": os.environ.get("CYTELLECT_CODE_REVISION") or None,
             "instance": INSTANCE, **fields}
    line = {"time": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")}
    line |= {name: _kept(name, given[name]) for name in FIELDS if given.get(name) is not None}
    # In one piece: other threads write too.
    sys.stdout.write(json.dumps(line) + "\n")
    sys.stdout.flush()
    if unknown:
        log("log_field_dropped", "WARNING", count=len(unknown))


def described(error: BaseException) -> dict[str, str]:
    """The type of an error, and the last line of our code that it went through."""
    where = [f"{ours[1]}:{frame.lineno}" for frame in traceback.extract_tb(error.__traceback__)
             if (ours := OUR_CODE.search(frame.filename.replace("\\", "/")))]
    return {"error": type(error).__name__, **({"where": where[-1]} if where else {})}


def told(_event: Any, hint: Mapping[str, Any]) -> Any:
    """What the service for errors is told, made anew and not of what it would have been told: that holds names of files, and lines of the
    code with what they were working on. None: nothing."""
    if not (given := hint.get("exc_info")):
        return None
    known = described(given[1])
    file, _, line = known.get("where", "").rpartition(":")
    return {
        "event_id": secrets.token_hex(16), "timestamp": datetime.now(UTC).isoformat(), "platform": "python", "level": "error",
        "release": _kept("version", os.environ.get("CYTELLECT_CODE_REVISION") or "unknown"),
        "environment": _kept("code", os.environ.get("CYTELLECT_ENVIRONMENT") or "unknown"),
        "exception": {"values": [{"type": known["error"], **({"stacktrace": {"frames": [{"filename": file, "lineno": int(line), "in_app": True}]}}
                                                               if file else {})}]},
        **({"tags": {"request_id": _kept("request_id", number)}} if (number := REQUEST_ID.get()) else {}),
    }


def report(error: BaseException) -> object:
    """To the service for errors too, where there is one (report_to())."""


def flush() -> None:
    """Waits until that service has the errors, which a thread sends that ends with the process."""


def report_to(address: str, **options: Any) -> None:
    """From here on, the errors that nobody caught go to this address as well."""
    global report, flush
    import sentry_sdk

    sentry_sdk.init(
        address, default_integrations=False, auto_enabling_integrations=False, max_breadcrumbs=0, server_name="", before_send=told,
        data_collection={"user_info": False, "stack_frame_variables": False, "frame_context_lines": 0},
        send_client_reports=False, auto_session_tracking=False, **options)
    report = sentry_sdk.capture_exception
    flush = functools.partial(sentry_sdk.flush, timeout=FLUSH_SECONDS)
    atexit.register(flush)


class Libraries(logging.Handler):
    """Says that a library has written something, and which: never what."""

    def emit(self, record: logging.LogRecord) -> None:
        known = record.levelname if record.levelname in ("WARNING", "ERROR", "CRITICAL") else "INFO"
        error = record.exc_info[1] if isinstance(record.exc_info, tuple) else None
        log("library", known, code=record.name, **(described(error) if error else {}))


def install() -> None:
    """Lets the lines of the libraries, the warnings and the errors that nobody caught go through log(). Before anything else of the
    service begins."""
    root = logging.getLogger()
    root.handlers = [Libraries()]
    root.setLevel(logging.WARNING)

    def warned(_message: Warning | str, category: type[Warning], *_rest: Any, **_options: Any) -> None:
        log("library", "WARNING", code="warnings", error=category.__name__)

    def uncaught(error: BaseException | None) -> None:
        if error is not None and not isinstance(error, SystemExit | KeyboardInterrupt):
            log("process_error", "ERROR", **described(error))
            report(error)

    warnings.showwarning = warned  # type: ignore[assignment]
    sys.excepthook = lambda _type, error, _traceback: uncaught(error)
    threading.excepthook = lambda given: uncaught(given.exc_value)
    sys.unraisablehook = lambda given: uncaught(given.exc_value)


def connect() -> None:
    """Begins to tell the service for errors, where CYTELLECT_ERROR_DSN has its address. After read_secrets(), which brings it. Its library
    is loaded for the first error, for which no start waits, and in a thread, for which no request waits: not that of the error, nor one
    that fails while the library is loaded, which can be this thread's own (`__del__`)."""
    global report
    address, before = os.environ.get("CYTELLECT_ERROR_DSN"), report
    if not address:
        return
    # Its put() may be interrupted by another one of the same thread. Never released, the lock lets one thread through.
    noted: queue.SimpleQueue[tuple[Context, BaseException]] = queue.SimpleQueue()
    once = threading.Lock()

    def pass_on() -> None:
        with contextlib.suppress(queue.Empty):
            while True:
                context, error = noted.get_nowait()
                context.run(report, error)

    def load() -> None:
        global report
        try:
            report_to(address)
        except Exception as failed:  # Of an address that is none: the service works without.
            report = before
            log("process_error", "ERROR", **described(failed))
        pass_on()

    def first(error: BaseException) -> None:
        noted.put((copy_context(), error))  # With the number of the request.
        if once.acquire(blocking=False):
            threading.Thread(target=load).start()  # The end of the process waits for it.
        elif report is not first:  # It was loaded a moment ago.
            pass_on()

    report = first


class Requests:
    """One line for each request, when its answer has ended: which route, for whom, how long, and what went wrong."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            async def ending(message: Message) -> None:
                # Here and not only at the exit: uvicorn ends the process by the signal that it was sent.
                if message["type"].startswith("lifespan.shutdown."):
                    await run_in_threadpool(flush)
                await send(message)

            await self.app(scope, receive, ending)
            return
        begun, status, broken = time.perf_counter(), 500, None

        async def seen(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, seen)
        except Exception as raised:  # Nobody could answer it any more: the answer had begun.
            broken = raised.__cause__ or raised
            raise
        finally:
            numbers: Mapping[str, Any] = scope.get("path_params") or {}
            who, error = scope.get(PRINCIPAL), broken or scope.get(FAILED)
            log("request", "ERROR" if broken or status >= 500 else "INFO", route=getattr(scope.get("route"), "path", "unmatched"), method=scope["method"],
                status=status, ms=round((time.perf_counter() - begun) * 1000), workspace_id=numbers.get("wid"), job_id=numbers.get("jid"),
                lab_id=who.lab if who else None, **(described(error) if error else {}))
            if error and (broken or status >= 500):
                report(error)


def attach(api: FastAPI) -> None:
    """Joins the log to the places that the API has for it. Before the layer that gives a request its number, which goes around this."""
    def failed(request: Request, error: BaseException) -> None:
        request.scope[FAILED] = error

    def waited(seconds: float) -> None:
        if seconds >= SLOW_LOCK:
            log("db_lock_wait", ms=round(seconds * 1000))

    api.state.failed = failed
    api.state.refused = lambda wid: log("cross_lab_refused", "WARNING", workspace_id=wid)
    api.state.store.on_lock_wait = waited
    api.add_middleware(Requests)
