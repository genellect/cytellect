"""Reject unauthorized/oversized uploads before multipart parsing or disk spooling."""
from __future__ import annotations

import asyncio
import re

from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException
from starlette.requests import Request
from starlette.responses import JSONResponse

from .db import fields, workspaces
from .principal import make_principal

# Matched as the router matches its paths, so that every path that reaches an upload passes here first.
UPLOAD_ROUTE = re.compile(r"^/v1/workspaces/([^/]+)/(fields|region-fields|region-fields/ome|tables)$")
# The intake inspection (#284 W4) names no workspace; it is authenticated and bounded like a field upload.
INTAKE_ROUTE = "/v1/intake/inspect"
INTAKE_PATH = re.compile(f"^{INTAKE_ROUTE}$")


class UploadGuardMiddleware:
    """Streaming guard for one API process; no buffering of the complete body.

    File multipart parsing happens before FastAPI endpoint dependencies. This
    outer guard therefore authenticates and checks ownership before even the
    first receive(). Starlette closes open spools on the raised multipart error.
    """
    def __init__(self, app, store, settings, *, principal=None, refused=lambda wid: None, concurrency=2,
                 field_body_limit=257 * 1024**2, table_body_limit=8 * 1024**2 + 65536,
                 idle_timeout_seconds=30):
        self.app = app
        self.store = store
        self.settings = settings
        # The function of create_app that says who asks, and what it calls when the workspace has another owner.
        self.principal = principal or make_principal(store, settings)
        self.refused = refused
        self.concurrency = concurrency
        self.field_limit = field_body_limit
        self.table_limit = table_body_limit
        self.idle_timeout = idle_timeout_seconds
        self.active = 0
        # Inspections (INTAKE_ROUTE) have their own slots: judging chosen files never refuses a registration.
        self.inspecting = 0

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        route = UPLOAD_ROUTE.match(path)
        if scope["type"] != "http" or scope.get("method") != "POST" or (route is None and not INTAKE_PATH.match(path)):
            await self.app(scope, receive, send)
            return

        async def reject(status, code):
            await JSONResponse({"detail": code}, status_code=status,
                               headers={"Cache-Control": "no-store"})(scope, receive, send)

        request = Request(scope)
        try:
            who = self.principal(request)
        except HTTPException as error:
            await reject(error.status_code, error.detail)
            return
        if route is None:
            # An inspection stores nothing, so no workspace quota applies to it; the per-file limit does.
            if self.settings.demo:
                await reject(403, "demo_uploads_disabled")
                return
            limit = self.field_limit
        else:
            wid, kind = route.groups()
            workspace = self.store.one(workspaces, id=wid)
            if not self.store.workspace_is_live(workspace) or workspace["owner"] != who.owner:
                if workspace and workspace["owner"] != who.owner:
                    self.refused(wid)
                await reject(404, "workspace_not_found")
                return
            if self.settings.demo:
                await reject(403, "demo_uploads_disabled")
                return
            # Generic uploads carry their retry key inside the multipart JSON. A
            # full workspace must still reach its atomic key/fingerprint lookup;
            # otherwise a lost success response cannot be recovered at quota.
            retryable = kind in ("region-fields", "region-fields/ome")
            if not retryable and kind != "tables" and len(self.store.rows(fields, workspace_id=wid)) >= self.settings.max_fields:
                await reject(413, "workspace_limit")
                return
            remaining = self.settings.max_upload_bytes - workspace["bytes"]
            if not retryable and remaining <= 0:
                await reject(413, "workspace_limit")
                return
            limit = self.field_limit if retryable else min(
                self.table_limit if kind == "tables" else self.field_limit, remaining + 1024**2,
            )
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
