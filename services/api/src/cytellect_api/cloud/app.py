"""What the Web service changes in the API of create_app, which calls install() where the runtime is `cloud`."""

import asyncio
import contextlib
import functools
import re
import threading

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy import inspect, select
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..config import Settings
from ..db import Store, retention_policy, schema_head, uid
from ..files import ReaderChanged, StoredFileDamaged
from . import logs, postgres
from .dispatch import AGAIN_SECONDS, dispatch
from .files import connect_files
from .identity import IdentityLayer, load_keys
from .logs import REQUEST_ID, UUID, described, log
from .maintenance import connect_maintenance
from .objects import StorageError
from .spawner import spawner_of
from .worker_routes import connect_worker_routes

RUNS = re.compile(r"/v1/workspaces/([^/]+)/runs")

# Not in the Web service: people sign in at the relay, and nobody adds images to the earlier workflow (the screen /legacy).
# The files of an import go straight to the object storage (arrivals.py).
# So nobody sends an image through this API any more.
REGISTRATION = (
    ("POST", "/v1/intake/inspect"),
    ("POST", "/v1/workspaces/{wid}/region-fields"),
    ("POST", "/v1/workspaces/{wid}/region-fields/ome"),
)
REMOVED_ROUTES = (
    ("POST", "/v1/invitations/redeem"),
    ("DELETE", "/v1/session"),
    ("POST", "/v1/workspaces/{wid}/fields"),
    ("PUT", "/v1/workspaces/{wid}/imports/{iid}/files/{number}"),
    *REGISTRATION,
)

# Those who ask /v1/ready wait for 10 seconds, the way to this container included. It answers within READY_SECONDS, whatever the
# database does. A connection that is silent for ANSWER_SECONDS is given up, which leaves time to ask on a new one.
READY_SECONDS = 5.0
ANSWER_SECONDS = 3.0


class Numbered:
    """Puts the number of the request and the version of this code on every answer. The entry sends the number; a request that
    comes without one gets one here."""

    def __init__(self, app: ASGIApp, version: str):
        self.app, self.version = app, version

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        received = Headers(scope=scope).get("x-request-id", "")
        number = received if UUID.fullmatch(received) else uid()

        async def numbered(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Request-Id"], headers["X-Cytellect-Version"] = number, self.version
            await send(message)

        token = REQUEST_ID.set(number)
        try:
            await self.app(scope, receive, numbered)
        finally:
            REQUEST_ID.reset(token)


class HandsOver:
    """Hands the waiting jobs to containers before an answer 202 goes out: each route that queues a job answers so, and no other one
    does. After the answer this container may get no more time to do it. When it fails the answer stays 202: the job is saved, and the
    next one that ends, or the maintenance every ten minutes, hands it over."""

    def __init__(self, app: ASGIApp, api: FastAPI, settings: Settings, store: Store):
        self.app, self.api, self.settings, self.store = app, api, settings, store

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def handed_over(message: Message) -> None:
            if message["type"] == "http.response.start" and message["status"] == 202:
                await self.hand_over(scope["path"])
            await send(message)

        await self.app(scope, receive, handed_over if scope["type"] == "http" else send)

    async def hand_over(self, path: str) -> None:
        # The steps of a run that has just begun are not queued yet. Whatever else was asked for is.
        begun = RUNS.fullmatch(path)
        for wait in (AGAIN_SECONDS, None):
            try:
                await run_in_threadpool(dispatch, self.store, self.settings, self.api.state.spawner, [begun[1]] if begun else [])
                return
            except Exception as error:
                if wait is None:
                    log("dispatch_failed", "ERROR", **described(error))
                else:
                    await asyncio.sleep(wait)


def _remove(api: FastAPI, method: str, path: str) -> None:
    """A route that is not found has got another name, under which it would stay: the API does not start."""
    found = [route for route in api.router.routes
             if isinstance(route, APIRoute) and route.path == path and route.methods == {method}]
    if not found:
        raise RuntimeError(f"cloud_route_missing: {method} {path}")
    for route in found:
        api.router.routes.remove(route)


newest = functools.cache(schema_head)


def readiness(settings: Settings, store: Store) -> tuple[str | None, str | None]:
    """Why this version cannot work with its database now, or None, and the number of the schema that the database has."""
    try:
        with postgres.patience(ANSWER_SECONDS), store.read() as conn:
            schema = (conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
                      if inspect(conn).has_table("alembic_version") else None)
            # A newer database has all that this version knows: it goes on when it is put back in place of a later one.
            if schema is None or schema < newest():
                return "schema_outdated", schema
            # `cytellect cloud migrate` records the policy of the environment. Another one is no policy for this API.
            if conn.execute(select(retention_policy.c.mode).where(retention_policy.c.id == 1)).scalar() \
                    != settings.workspace_retention_mode:
                return "retention_policy_missing", schema
            if settings.database_url and not conn.exec_driver_sql(postgres.WRITABLE).scalar_one():
                return "database_read_only", schema
            return None, schema
    except (HTTPException, SQLAlchemyError):
        return "database_unreachable", None


def connect_early(store: Store) -> None:
    """Opens the first connection to the database, for which the first who asks would wait. When it fails, that request opens one."""
    with contextlib.suppress(HTTPException, SQLAlchemyError), postgres.patience(ANSWER_SECONDS), store.read() as conn:
        conn.exec_driver_sql("SELECT 1")


def install(api: FastAPI, settings: Settings, store: Store) -> None:
    """Makes the API of create_app that of the Web service."""
    for method, path in REMOVED_ROUTES:
        _remove(api, method, path)
    connect_files(store, settings)

    @api.exception_handler(StorageError)
    async def storage_unavailable(request, error):
        """The storage of the files does not answer now: as when the database is busy."""
        api.state.failed(request, error)
        return JSONResponse({"detail": "busy_try_again"}, status_code=503)

    @api.exception_handler(StoredFileDamaged)
    async def damaged(request, error):
        """Nothing that was sent is wrong, as the answer to other values that do not fit would say."""
        api.state.failed(request, error)
        return JSONResponse({"detail": "stored_file_damaged"}, status_code=500)

    @api.exception_handler(ReaderChanged)
    async def reader_changed(request, error):
        """The image is whole. Another version of this service has to open it."""
        api.state.failed(request, error)
        return JSONResponse({"detail": "image_reader_changed"}, status_code=500)

    @api.get("/v1/ready", include_in_schema=False)
    async def ready():
        """Whether this version can work with its database, asked each time. The containers are watched by /v1/health, which
        does not ask: they outlive a database that stops for a moment."""
        try:
            refused, schema = await asyncio.wait_for(asyncio.to_thread(readiness, settings, store), READY_SECONDS)
        except TimeoutError:
            refused = "database_unreachable"
        if refused:
            raise HTTPException(503, refused)
        return {"status": "ready", "version": settings.code_revision, "schema": schema}

    if settings.database_url:
        # In a thread: a database that does not answer holds no start up.
        api.router.on_startup.append(lambda: threading.Thread(target=connect_early, args=(store,), daemon=True).start())
    api.state.spawner = spawner_of(settings)
    connect_maintenance(api, settings, store)
    connect_worker_routes(api, settings, store)
    api.add_middleware(HandsOver, api=api, settings=settings, store=store)
    api.add_middleware(IdentityLayer, keys=load_keys(settings.identity_keys), environment=settings.environment)
    logs.attach(api)
    # The layer that is added last is the outermost: all others come before it.
    api.add_middleware(Numbered, version=settings.code_revision)
