"""Reject unauthorized/oversized uploads before multipart parsing or disk spooling, and any other body that grows too large."""
from __future__ import annotations

import asyncio
import re

from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from starlette.formparsers import MultiPartException
from starlette.requests import Request
from starlette.responses import JSONResponse

from .capacity import disk_is_full
from .db import workspaces
from .principal import make_principal

# Matched as the router matches its paths, so that every path that reaches an upload passes here first.
UPLOAD_ROUTE = re.compile(r"^/v1/workspaces/([^/]+)/(fields|region-fields|region-fields/ome|tables)$")
# The intake inspection (#284 W4) names no workspace; it is authenticated and bounded like a field upload.
INTAKE_ROUTE = "/v1/intake/inspect"
INTAKE_PATH = re.compile(f"^{INTAKE_ROUTE}$")
# The body of any other request is held in memory whole. The largest names every image of an experiment (requirement I07).
BODY_LIMIT = 64 * 1024**2
# The records (JSON objects) of such a body: a small one takes far more memory than its place in the body. An image has up to
# six of them in one request.
RECORD_LIMIT = 500_000
# What a request without a session may send: an invitation.
SIGNED_OUT_BODY_LIMIT = 64 * 1024
# The containers of the Web service have no session. Their routes check the ticket before they read a body, and have a limit of
# their own (cloud/worker_routes.py).
WORKER_ROUTES = "/v1/internal/worker/"


class UploadGuardMiddleware:
    """Streaming guard for one API process; no buffering of the complete body.

    File multipart parsing happens before FastAPI endpoint dependencies. This
    outer guard therefore authenticates and checks ownership before even the
    first receive(). Starlette closes open spools on the raised multipart error.
    """
    def __init__(self, app, store, settings, *, principal=None, refused=lambda wid: None, concurrency=2,
                 field_body_limit=257 * 1024**2, table_body_limit=8 * 1024**2 + 65536,
                 idle_timeout_seconds=30, body_limit=BODY_LIMIT, record_limit=RECORD_LIMIT):
        self.app = app
        self.store = store
        self.settings = settings
        # The function of create_app that says who asks, and what it calls when the workspace has another owner.
        self.principal = principal or make_principal(store, settings)
        self.refused = refused
        self.concurrency = concurrency
        self.field_limit = field_body_limit
        self.table_limit = table_body_limit
        self.body_limit = body_limit
        self.record_limit = record_limit
        self.idle_timeout = idle_timeout_seconds
        self.active = 0
        # Inspections (INTAKE_ROUTE) have their own slots: judging chosen files never refuses a registration.
        self.inspecting = 0

    def counted(self, scope, receive):
        """`receive` of a request that is not an upload. FastAPI hands what it raises on as the answer."""
        received, records, signed_in = 0, 0, scope.get("path", "").startswith(WORKER_ROUTES)

        async def count():
            nonlocal received, records, signed_in
            message = await receive()
            body = message.get("body", b"")
            received += len(body)
            records += body.count(b"{")
            if received > SIGNED_OUT_BODY_LIMIT and not signed_in:
                await run_in_threadpool(self.principal, Request(scope))  # raises when nobody is signed in
                signed_in = True
            if received > self.body_limit or records > self.record_limit:
                raise HTTPException(413, "request_body_limit")
            return message

        return count

    def allowed(self, request, route):
        """How large the body of an upload may be. HTTPException when nobody is signed in, or the upload is refused already."""
        who = self.principal(request)
        workspace, kind = None, None
        if route is not None:
            wid, kind = route.groups()
            workspace = self.store.one(workspaces, id=wid)
            if not self.store.workspace_is_live(workspace) or workspace["owner"] != who.owner:
                if workspace and workspace["owner"] != who.owner:
                    self.refused(wid)
                raise HTTPException(404, "workspace_not_found")
        if self.settings.demo:
            raise HTTPException(403, "demo_uploads_disabled")
        limit = self.table_limit if kind == "tables" else self.field_limit
        # An inspection stores nothing, so no workspace quota applies to it; the per-file limit does.
        # Generic uploads carry their retry key inside the multipart JSON. A
        # full workspace or disk must still reach its atomic key/fingerprint lookup;
        # otherwise a lost success response cannot be recovered at quota.
        if workspace is None or kind in ("region-fields", "region-fields/ome"):
            return limit
        if self.settings.max_upload_bytes is not None:
            remaining = self.settings.max_upload_bytes - workspace["bytes"]
            if remaining <= 0:
                raise HTTPException(413, "workspace_limit")
            limit = min(limit, remaining + 1024**2)
        if disk_is_full(self.store):
            raise HTTPException(413, "disk_full")
        return limit

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        route = UPLOAD_ROUTE.match(path)
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if scope.get("method") != "POST" or (route is None and not INTAKE_PATH.match(path)):
            await self.app(scope, self.counted(scope, receive), send)
            return

        async def reject(status, code):
            await JSONResponse({"detail": code}, status_code=status,
                               headers={"Cache-Control": "no-store"})(scope, receive, send)

        request = Request(scope)
        try:
            # It asks the database, which can make it wait: not in the loop that answers all requests.
            limit = await run_in_threadpool(self.allowed, request, route)
        except HTTPException as error:
            if error.status_code >= 500:
                raise  # answered in app.py, where its cause is noted
            await reject(error.status_code, error.detail)
            return
        if not request.headers.get("content-type", "").lower().startswith("multipart/form-data;"):
            await reject(415, "multipart_required")
            return
        length = request.headers.get("content-length")
        if length is not None:
            try:
                declared = int(length)
                if declared < 0:
                    raise ValueError
            except ValueError:
                await reject(400, "invalid_content_length")
                return
            if declared > limit:
                await reject(413, "upload_body_limit")
                return
        # There is no await between reading and changing this per-process counter.
        slots = "inspecting" if route is None else "active"
        if getattr(self, slots) >= self.concurrency:
            await reject(429, "upload_concurrency_limit")
            return
        setattr(self, slots, getattr(self, slots) + 1)
        received = 0
        failure = None
        replacement_sent = False

        async def bounded_receive():
            nonlocal received, failure
            try:
                async with asyncio.timeout(self.idle_timeout):
                    message = await receive()
            except TimeoutError:
                failure = (408, "upload_read_timeout")
                raise MultiPartException("upload_read_timeout") from None
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    failure = (413, "upload_body_limit")
                    # Raising within the parser stream triggers its spool cleanup.
                    raise MultiPartException("upload_body_limit")
            return message

        async def bounded_send(message):
            nonlocal replacement_sent
            if failure:
                if message["type"] == "http.response.start" and not replacement_sent:
                    replacement_sent = True
                    await reject(*failure)
                return
            await send(message)

        try:
            await self.app(scope, bounded_receive, bounded_send)
        except MultiPartException:
            if failure is None:
                raise
        finally:
            setattr(self, slots, getattr(self, slots) - 1)
        if failure and not replacement_sent:
            await reject(*failure)
