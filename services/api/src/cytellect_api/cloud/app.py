"""What the Web service changes in the API of create_app, which calls install() where the runtime is `cloud`."""

import functools
import re
from contextvars import ContextVar

from fastapi import FastAPI, HTTPException
from fastapi.routing import APIRoute
from sqlalchemy import inspect, select
from sqlalchemy.exc import SQLAlchemyError
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..config import Settings
from ..db import Store, retention_policy, schema_head, uid

# The number of the request that this code runs for, as the X-Request-Id of its answer names it. A line of the log takes it here.
REQUEST_ID: ContextVar[str | None] = ContextVar("cytellect_request_id", default=None)
UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)

# Not in the Web service: people sign in at the relay, and nobody adds images to the earlier workflow (the screen /legacy).
REMOVED_ROUTES = (
    ("POST", "/v1/invitations/redeem"),
    ("DELETE", "/v1/session"),
    ("POST", "/v1/workspaces/{wid}/synthetic"),
    ("POST", "/v1/workspaces/{wid}/fields"),
)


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
        with store.read() as conn:
            schema = (conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
                      if inspect(conn).has_table("alembic_version") else None)
            # A newer database has all that this version knows: it goes on when it is put back in place of a later one.
            if schema is None or schema < newest():
                return "schema_outdated", schema
            # `cytellect cloud migrate` records the policy of the environment. Another one is no policy for this API.
            if conn.execute(select(retention_policy.c.mode).where(retention_policy.c.id == 1)).scalar() \
                    != settings.workspace_retention_mode:
                return "retention_policy_missing", schema
            return None, schema
    except (HTTPException, SQLAlchemyError):
        return "database_unreachable", None


def install(api: FastAPI, settings: Settings, store: Store) -> None:
    """Makes the API of create_app that of the Web service."""
    for method, path in REMOVED_ROUTES:
        _remove(api, method, path)

    @api.get("/v1/ready", include_in_schema=False)
    def ready():
        """Whether this version can work with its database, asked each time. The containers are watched by /v1/health, which
        does not ask: they outlive a database that stops for a moment."""
        refused, schema = readiness(settings, store)
        if refused:
            raise HTTPException(503, refused)
        return {"status": "ready", "version": settings.code_revision, "schema": schema}

    # The layer that is added last is the outermost: all others come before it.
    api.add_middleware(Numbered, version=settings.code_revision)
