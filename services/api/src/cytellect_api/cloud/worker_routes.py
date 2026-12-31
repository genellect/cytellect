"""What a container of the Web service asks (docs/drafts/cloud-migration/contracts.md, section 6.4): its job, whether it goes on, where its
files go, and to take its end. It shows a ticket each time, and has nothing else: no address of the database and no key of the storage.

An answer can be lost, and then the same is asked again. Each of them gives the same answer the second time and changes nothing.
"""

import json
import re
from collections.abc import Callable, Mapping
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from ..config import Settings
from ..db import Store, attempts, jobs, revisions
from ..files import STORAGE_FAULTS
from ..import_book import GivenBack
from . import job_queue, reading, tickets
from .bundle import job_bundle
from .dispatch import dispatch
from .logs import described, log
from .objects import run_place
from .outputs import LARGEST_BODY, declare

HEARTBEAT_SECONDS = 30
SESSION_SPARE = 120.0  # after the longest time that a stage may take, for its files and its end


async def _body(request: Request, most: int = LARGEST_BODY) -> dict[str, Any]:
    """The JSON object that was sent. Read here, where its size is known before it lies in memory as a whole."""
    received = bytearray()
    async for piece in request.stream():
        received += piece
        if len(received) > most:
            raise HTTPException(413, "upload_body_limit")
    try:
        body = json.loads(bytes(received) or b"{}")
    except (ValueError, RecursionError):
        body = None
    if not isinstance(body, dict):
        raise HTTPException(422, "invalid_request_parameters")
    return body


async def _long_body(request: Request) -> dict[str, Any]:
    return await _body(request, reading.LARGEST_READING)


Body = Annotated[dict[str, Any], Depends(_body)]
LongBody = Annotated[dict[str, Any], Depends(_long_body)]


def _error_of(said: Any) -> str | None:
    """What a container says of its error: one of our codes. Its words are written nowhere."""
    from cytellect_worker.errors import ERROR_CODES, RUN_ERRORS, SAFE_ERRORS

    if said is None:
        return None
    return said if isinstance(said, str) and said in ERROR_CODES | SAFE_ERRORS | RUN_ERRORS else "analysis_failed"


def _outcome_of(said: Any, revision: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The outcome of an analysis, if it has the form of one (outcomes.py) and speaks of the images of this analysis alone. Without one it
    is read from the report when somebody needs it."""
    if revision is None or not isinstance(said, dict) or not {"version", "measured", "masks", "failures", "fields"} == said.keys():
        return None
    images = set(revision["config"]["field_ids"])
    named = [said["measured"], *(said[name] for name in ("masks", "failures", "fields"))]
    if type(said["version"]) is not int or not isinstance(named[0], list) or not all(isinstance(one, dict) for one in named[1:]):
        return None
    return said if all(isinstance(image, str) and image in images for one in named for image in one) else None


def _trouble_of(said: Any) -> dict[str, Any]:
    """What a container says of the error that stopped it, for the log: its type, the line of our code, and what the service answered.
    Nothing that has another form (logs.described)."""
    said = said if isinstance(said, dict) else {}
    forms = {"error": r"[A-Za-z_][A-Za-z0-9_]{0,60}", "where": r"cytellect_[a-z]+/[a-z0-9_/]+\.py:[0-9]{1,6}"}
    return {**{name: said[name] for name, form in forms.items() if isinstance(said.get(name), str) and re.fullmatch(form, said[name])},
            **({"status": said["status"]} if type(said.get("status")) is int else {})}


def _seconds_of(usage: Any) -> float | None:
    return reading.seconds_of(usage.get("seconds")) if isinstance(usage, dict) else None


def connect_worker_routes(api: FastAPI, settings: Settings, store: Store) -> None:
    def ticket(use: str) -> Callable[[Request], dict[str, Any]]:
        def shown(request: Request) -> dict[str, Any]:
            kind, _, text = request.headers.get("authorization", "").partition(" ")
            try:
                if kind != "Bearer":
                    raise ValueError("ticket_invalid")
                # Whether it is one of ours comes first: the database is not asked for a ticket that anybody can make up.
                claims = tickets.read(settings.ticket_key, text, use=use, environment=settings.environment, now=0)
            except ValueError:
                raise HTTPException(401, "ticket_invalid") from None
            with store.read() as conn:
                if store.now(conn) > claims["exp"]:
                    raise HTTPException(401, "ticket_invalid")
            return claims
        return shown

    Start = Annotated[dict[str, Any], Depends(ticket("start"))]
    Claim = Annotated[dict[str, Any], Depends(ticket("claim"))]
    Session = Annotated[dict[str, Any], Depends(ticket("session"))]

    def noted(event: str, job: Mapping[str, Any], attempt: str, severity: str = "INFO", **more: Any) -> None:
        log(event, severity, job_id=job["id"], attempt=attempt, stage=job["stage"], pool=job["pool"], workspace_id=job["workspace_id"],
            lab_id=job["lab_id"], **more)

    def hand_over(workspace: str | None = None, staying: str | None = None) -> None:
        """What this container leaves free goes to the next job. It has its answer in any case: the maintenance hands over as well.
        `staying`: the pool of a container that fetches its next job itself, for which no other one has to be started."""
        try:
            dispatch(store, settings, api.state.spawner, [workspace] if workspace else [], staying=staying)
        except Exception as error:
            log("dispatch_failed", "ERROR", **described(error))

    def begun(claims: Mapping[str, Any], worker: Mapping[str, Any]) -> tuple[dict[str, Any], float] | None:
        """The job, for the first container that shows its ticket, and for the same one again. And when it started."""
        with store.transaction() as conn:
            now = store.now(conn)
            if worker.get("reading") != reading.VERSION and job_queue.put_off(conn, claims["job"], claims["attempt"], now):
                return None
            job = job_queue.start(conn, claims["job"], claims["attempt"], claims["stage"], worker["version"], now, worker.get("reading") == reading.VERSION)
            if job is not None:
                conn.execute(update(attempts).where(attempts.c.id == claims["attempt"]).values(worker=dict(worker)))
                return dict(job), now
            same = conn.execute(select(jobs, attempts.c.worker).join(attempts, attempts.c.id == jobs.c.lease).where(
                jobs.c.id == claims["job"], jobs.c.lease == claims["attempt"], jobs.c.state == "running", jobs.c.started.is_not(None))).mappings().first()
            if same is None or (same["worker"] or {}).get("nonce") != worker["nonce"]:
                return None
            return {name: value for name, value in same.items() if name != "worker"}, same["started"]

    def fetched(claims: Mapping[str, Any], worker: Mapping[str, Any], probe: bool) -> tuple[dict[str, Any], float] | None:
        """The next job of the pool, for a container that fetches its jobs, or the one that it has got before."""
        pool, room = claims["pool"], {"cpu": settings.cpu_containers, "gpu": settings.gpu_containers}
        with store.transaction() as conn:
            now = store.now(conn)
            running = conn.execute(select(jobs, attempts.c.worker).join(attempts, attempts.c.id == jobs.c.lease).where(
                jobs.c.pool == pool, jobs.c.state == "running", jobs.c.started.is_not(None)).order_by(jobs.c.id)).mappings().all()
            for one in running:
                if (one["worker"] or {}).get("nonce") == worker["nonce"]:
                    return {name: value for name, value in one.items() if name != "worker"}, one["started"]
            # Without containers of this pool nothing is handed over: what waits for them is given up in dispatch(), which lets the runs go on.
            while True:
                handed = [] if settings.dispatch_mode == "off" or not room[pool] else job_queue.claim(
                    conn, now, containers={pool: room[pool]}, limit=1, probe=probe, budget=settings.budget_usd)
                if not handed:
                    return None
                if worker.get("reading") == reading.VERSION or not job_queue.put_off(conn, handed[0].job, handed[0].attempt, now):
                    break
                probe = False  # That would give the same one again.
            job = job_queue.start(conn, handed[0].job, handed[0].attempt, handed[0].stage, worker["version"], now, worker.get("reading") == reading.VERSION)
            assert job is not None  # It was handed over in this transaction.
            conn.execute(update(attempts).where(attempts.c.id == handed[0].attempt).values(worker=dict(worker)))
            return dict(job), now

    def container(body: Mapping[str, Any]) -> dict[str, Any]:
        """What it says of itself."""
        said = body.get("worker")
        worker = {name: said.get(name) for name in ("image", "version", "cpu", "gpu", "nonce")} if isinstance(said, dict) else {}
        if not isinstance(worker.get("nonce"), str) or not all(value is None or isinstance(value, str) and len(value) <= 200 for value in worker.values()):
            raise HTTPException(422, "invalid_request_parameters")
        number = said.get("reading") if isinstance(said, dict) else None
        return {**worker, **({"reading": number} if type(number) is int else {})}

    def started(claims: Mapping[str, Any], body: Mapping[str, Any]) -> dict[str, Any]:
        found = begun(claims, container(body))
        if found is None:
            hand_over()  # One that was cancelled before it started has left its place.
            raise HTTPException(409, "ticket_superseded")
        return bundled(*found)

    def claimed(claims: Mapping[str, Any], body: Mapping[str, Any]) -> dict[str, Any] | Response:
        # Only its first job may be one that waits for the storage or for containers: it would get the same one again and again.
        found = fetched(claims, container(body), claims["probe"] and body.get("next") is not True)
        if found is None:
            return Response(status_code=204)
        return {**bundled(*found), "claim_seconds": claims["exp"] - found[1]}

    def bundled(job: dict[str, Any], since: float) -> dict[str, Any]:
        """All that a container gets for the job that it has begun."""
        attempt = job["lease"]
        seconds = job_queue.seconds_of(job)
        try:
            bundle = job_bundle(store, job)
            files = store.files.sources(bundle.files)  # type: ignore[attr-defined]
        except (HTTPException, SQLAlchemyError):
            raise  # The database is busy or gone, which says nothing of the job. The container asks again.
        except Exception as error:  # After a fault of the storage the job waits for it (job_queue.finish).
            from cytellect_worker.errors import storage_code

            code = storage_code(error) or "analysis_failed"
            noted("job_failed", job, attempt, "ERROR", code=code, **described(error))
            with store.transaction() as conn:
                job_queue.finish(store, conn, job["id"], attempt, job["stage"], result_dir=None, error=code, outcome=None,
                                 seconds=None, now=store.now(conn))
            hand_over(job["workspace_id"])
            raise HTTPException(409, "ticket_superseded") from None
        noted("job_started", job, attempt)
        session = {"use": "session", "env": settings.environment, "job": job["id"], "attempt": attempt, "stage": job["stage"],
                   "exp": int(since + seconds + SESSION_SPARE)}
        return {"session": tickets.make(settings.ticket_key, session), "heartbeat_seconds": HEARTBEAT_SECONDS, "run_seconds": seconds,
                "job": job["id"], "rows": bundle.rows, "files": files, "absent_rows": bundle.absent_rows,
                "absent_files": ["/".join(file) for file in bundle.absent_files]}

    def beaten(claims: Mapping[str, Any]) -> dict[str, bool]:
        with store.transaction() as conn:
            if job_queue.heartbeat(conn, claims["job"], claims["attempt"], store.now(conn)):
                return {"continue": True}
        job = store.one(jobs, id=claims["job"])
        if job is not None and job["lease"] == claims["attempt"] and job["state"] == "cancelled":
            return {"continue": False}
        raise HTTPException(409, "ticket_superseded")

    def mine(claims: Mapping[str, Any]) -> dict[str, Any]:
        """The job, as long as it is that of this attempt. An import that a container of another version has goes back to the queue."""
        job = store.one(jobs, id=claims["job"])
        if job is None or job["lease"] != claims["attempt"]:
            raise HTTPException(409, "ticket_superseded")
        if job["kind"] == "import":
            row = store.one(attempts, id=claims["attempt"])
            if row is None or (row["worker"] or {}).get("reading") != reading.VERSION:
                with store.transaction() as conn:
                    job_queue.put_off(conn, claims["job"], claims["attempt"], store.now(conn))
                raise HTTPException(409, "ticket_superseded")
        return dict(job)

    def declared(claims: Mapping[str, Any], body: Mapping[str, Any]) -> dict[str, Any]:
        job, files = mine(claims), body.get("files")
        if job["kind"] == "import":  # Those of one image. Nothing is written down: the image is told of when they are there.
            try:
                return {"uploads": store.files.destinations(reading.destinations(store, job, claims["attempt"], body.get("field"), files))}  # type: ignore[attr-defined]
            except STORAGE_FAULTS:
                raise
            except ValueError:
                raise HTTPException(422, "output_not_allowed") from None
        wanted = {"path": str, "bytes": int, "sha256": str, "stored_bytes": int}
        if not isinstance(files, list) or not all(isinstance(file, dict) and all(type(file.get(name)) is kind for name, kind in wanted.items()) for file in files):
            raise HTTPException(422, "invalid_request_parameters")
        try:
            with store.transaction() as conn:
                outputs = declare(conn, store, job, claims["attempt"], files)
        except ValueError as refused:
            raise HTTPException(422, "output_missing" if str(refused) == "output_missing" else "output_not_allowed") from None
        return {"uploads": store.files.destinations(outputs)}  # type: ignore[attr-defined]

    def told(claims: Mapping[str, Any], body: Mapping[str, Any]) -> dict[str, Any]:
        """Of an import. `continue` is false where nobody wants it any more: the container then says that it has ended."""
        job = mine(claims)
        if job["kind"] != "import":
            raise HTTPException(422, "invalid_request_parameters")
        try:
            answer = {"continue": True, **reading.read(store, job, body)}
            if (done := answer.pop("exchanged", None)) and done["count"]:
                noted("originals_packed", job, claims["attempt"], **done)
            if answer.get("more") is False and body["end"]["last"]:
                read, left = reading.summary(store, job)
                noted("import_read", job, claims["attempt"], **read)
                for why, count in left.items():
                    noted("import_left", job, claims["attempt"], code=why, count=count)
            return answer
        except GivenBack:
            if mine(claims)["state"] in ("running", "cancelled"):
                return {"continue": False}
            raise HTTPException(409, "ticket_superseded") from None
        except STORAGE_FAULTS:
            raise
        except (KeyError, TypeError, ValueError) as refused:
            code = str(refused) if str(refused) in ("output_missing", "output_not_allowed") else "invalid_request_parameters"
            noted("reading_refused", job, claims["attempt"], "ERROR", code=code, **described(refused))
            raise HTTPException(422, code) from None

    def finished(claims: Mapping[str, Any], body: Mapping[str, Any]) -> dict[str, bool]:
        attempt, stage = claims["attempt"], claims["stage"]
        job = store.one(jobs, id=claims["job"])
        if job is None:
            raise HTTPException(409, "ticket_superseded")
        staying = ("gpu" if stage == "gpu" else "cpu") if body.get("next") is True else None
        place = run_place(job["lab_id"], job["workspace_id"], attempt)
        if job["lease"] == attempt and job["state"] in ("succeeded", "failed") or job["payload"].get("gpu_result_dir") == place:
            hand_over(job["workspace_id"], staying)  # Its end was taken before, and the answer was lost.
            return {"accepted": True}
        if job["lease"] != attempt or job["stage"] != stage:
            raise HTTPException(409, "ticket_superseded")
        error = _error_of(body.get("error"))
        if error is None:
            row = store.one(attempts, id=attempt)
            if row is None or row["outputs"] is None or store.files.lacks(row["outputs"]):  # type: ignore[attr-defined]
                error = "output_missing"
        revision = store.one(revisions, id=job["revision_id"]) if job["kind"] == "analysis" and error is None else None
        seconds = _seconds_of(body.get("usage"))
        with store.transaction() as conn:
            taken = job_queue.finish(store, conn, job["id"], attempt, stage, result_dir=None if error else place, error=error,
                                     outcome=_outcome_of(body.get("outcome"), revision), seconds=seconds, now=store.now(conn),
                                     carried=body["carried"] if isinstance(body.get("carried"), dict) else None)
        paused = error == "import_paused"  # it goes on in another container
        noted("job_paused" if paused else "job_failed" if error else "job_finished", job, attempt, "WARNING" if error and not paused else "INFO", code=error,
              seconds=seconds, **_trouble_of(body.get("trouble")))
        hand_over(job["workspace_id"], staying)
        if not taken and job["state"] != "cancelled":
            raise HTTPException(409, "ticket_superseded")
        return {"accepted": True}

    @api.post("/v1/internal/worker/start", include_in_schema=False)
    async def start(claims: Start, body: Body):
        return await run_in_threadpool(started, claims, body)

    @api.post("/v1/internal/worker/claim", include_in_schema=False, response_model=None)
    async def claim(claims: Claim, body: Body):
        return await run_in_threadpool(claimed, claims, body)

    @api.post("/v1/internal/worker/heartbeat", include_in_schema=False)
    def heartbeat(claims: Session):
        return beaten(claims)

    @api.post("/v1/internal/worker/outputs", include_in_schema=False)
    async def outputs(claims: Session, body: Body):
        return await run_in_threadpool(declared, claims, body)

    @api.post("/v1/internal/worker/reading", include_in_schema=False)
    async def read(claims: Session, body: LongBody):
        return await run_in_threadpool(told, claims, body)

    @api.post("/v1/internal/worker/finish", include_in_schema=False)
    async def finish(claims: Session, body: Body):
        return await run_in_threadpool(finished, claims, body)
