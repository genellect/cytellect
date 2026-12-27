"""Private API. No patient/research content is logged or externally transmitted."""

import json
import secrets
import time
from contextlib import ExitStack
from typing import Annotated, Literal

import numpy as np
import tifffile
from cytellect_analysis import options
from cytellect_analysis.contracts import (
    AnalysisRequest,
    FieldMetadata,
    MaskEdit,
    Recipe,
    ResegmentInput,
    ReviewInput,
    StatisticsRequest,
    required_channel_roles,
)
from cytellect_analysis.descriptive_contracts import (
    DescriptiveRequestType,
    PagedDescriptiveOutput,
    PagedDescriptiveResult,
)
from cytellect_analysis.display_contracts import (
    PREVIEW_DISPLAY_HEADER,
    PREVIEW_PNG_RESPONSE,
    PreviewDisplayMetadata,
)
from cytellect_analysis.images import read_tiff, render_preview_with_display, sha256
from cytellect_analysis.masks import contours
from cytellect_analysis.plan_adoption import adopt_plan
from cytellect_analysis.planning import CandidateId, PlanInput
from cytellect_analysis.review import unresolved_nucleolar_failures
from cytellect_analysis.synthetic import synthetic_field
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import select, update
from sqlalchemy.exc import DataError
from starlette.exceptions import HTTPException as StarletteHTTPException

from .analysis_spec import register_analysis_spec_routes
from .app_update import register_app_update_routes
from .capacity import check_room, ended_by_full_disk, require_disk
from .channel_assignments import register_channel_assignment_routes
from .channel_gates import register_channel_gate_routes
from .common_statistics import register_common_statistics_routes
from .config import Settings, configure_private_tmp
from .db import (
    DIRECT_JOBS_WAITING,
    CommitUnanswered,
    Store,
    add_job,
    digest,
    direct_jobs_waiting,
    field_snapshot,
    fields,
    invitations,
    jobs,
    next_position,
    revisions,
    sessions,
    tables,
    uid,
    workspaces,
)
from .descriptive import register_descriptive_routes
from .discussions import register_discussion_routes
from .field_links import register_field_link_routes
from .field_results import register_field_result_routes
from .figure_render import register_figure_render_routes
from .files import STORAGE_FAULTS
from .imports import register_import_routes
from .intake import register_intake_routes
from .job_results import register_job_result_routes
from .live_comparison import register_live_comparison_routes
from .nucleus_tables import register_nucleus_table_routes
from .openapi import register_contract_schemas
from .planning import bind_revision_plan, inherit_plan_resolution, register_planning_routes
from .principal import Principal, make_principal
from .proposals import register_proposal_routes
from .region_cohorts import register_region_cohort_routes
from .region_comparisons import register_region_comparison_routes
from .region_partitions import register_region_partition_routes
from .regions import holds_other_workflow, is_region, register_region_routes
from .request_body import Checked
from .results import require_result, result_file
from .storage import read_json, write_json
from .upload_guard import UploadGuardMiddleware
from .views import FieldView, FileLink, JobView, MasksView, RevisionView, SessionView, WorkspaceView
from .workspace_runs import register_workspace_run_routes
from .workspace_selection import forget_wishes, register_workspace_selection_routes


class InviteInput(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class WorkspaceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="Untitled experiment", min_length=1, max_length=100)
    plan: PlanInput | None = None
    plan_candidate_id: CandidateId | None = None

    @model_validator(mode="after")
    def explicit_plan_choice(self):
        if (self.plan is None) != (self.plan_candidate_id is None):
            raise ValueError("planning_candidate_unavailable")
        return self


class WorkspaceTitle(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=100)


class RevisionInput(BaseModel):
    revision_id: str


API_CONTENT_SECURITY_POLICY = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)


def create_app(settings: Settings | None = None, *, proposal_credentials=None):
    settings = settings or Settings.from_env()
    options.enabled()  # A misspelt name stops the start, not the first analysis.
    configure_private_tmp(settings)
    store = Store.open(settings)
    api = FastAPI(title="Cytellect private API", version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None)
    api.state.store, api.state.settings = store, settings
    if settings.desktop_owner:
        from .desktop import install_owner_session

        install_owner_session(api, settings, store)
    api.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.app_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-Cytellect-Request"],
        expose_headers=[PREVIEW_DISPLAY_HEADER],
    )
    principal = make_principal(store, settings)
    # Called with a workspace that someone asks for who is not its owner; the answer is as if there were none. The Web service will
    # log it (W22 of the cloud migration plan).
    api.state.refused = lambda wid: None
    api.add_middleware(UploadGuardMiddleware, store=store, settings=settings, principal=principal,
                       refused=lambda wid: api.state.refused(wid))
    attempts: dict[str, list[float]] = {}

    @api.middleware("http")
    async def security(request: Request, call_next):
        # The Web service's own callers prove who they are by a ticket or an ID token. Their routes read no cookie, which is
        # what a page of another site could misuse.
        internal = settings.runtime == "cloud" and request.scope["path"].startswith("/v1/internal/")
        if request.method not in ("GET", "HEAD", "OPTIONS") and not internal:
            if (
                request.headers.get("origin") != settings.app_origin
                or request.headers.get("x-cytellect-request") != "1"
            ):
                return JSONResponse(
                    {"detail": "origin_or_csrf_invalid"},
                    status_code=403,
                    headers={"Cache-Control": "no-store"},
                )
        try:
            response = await call_next(request)
        # These two come from another middleware (upload_guard.py); an endpoint's are answered before they get here.
        except HTTPException as error:
            response = JSONResponse({"detail": error.detail}, status_code=error.status_code)
        except DataError:
            response = JSONResponse({"detail": "invalid_request_parameters"}, status_code=422)
        except CommitUnanswered:
            response = JSONResponse({"detail": "busy_try_again"}, status_code=503)
        except Exception as error:
            # Never send exception details or request payloads to public logs.
            full = ended_by_full_disk(store, error)
            response = JSONResponse({"detail": "disk_full" if full else "internal_error"}, status_code=413 if full else 500)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        # API responses are data, never an application page: a result file (SVG) opened
        # directly as a document cannot run script or load anything from elsewhere.
        response.headers["Content-Security-Policy"] = API_CONTENT_SECURITY_POLICY
        return response

    @api.exception_handler(StarletteHTTPException)
    async def refused(request, error):
        """As FastAPI answers, but an upload that the full disk did not take while it was received is not a body it cannot
        read."""
        if error.__cause__ is not None and ended_by_full_disk(store, error.__cause__):
            error = HTTPException(413, "disk_full")
        return await http_exception_handler(request, error)

    @api.exception_handler(RequestValidationError)
    async def invalid_request(_request, _error):
        return JSONResponse({"detail": "invalid_request_parameters"}, status_code=422)

    @api.exception_handler(DataError)
    async def unusable_text(_request, _error):
        """A text that the database cannot hold, such as one with a NUL character (PostgreSQL)."""
        return JSONResponse({"detail": "invalid_request_parameters"}, status_code=422)

    @api.exception_handler(CommitUnanswered)
    async def unanswered(_request, _error):
        """Sent again, a request with a key of its own finds what the first one saved."""
        return JSONResponse({"detail": "busy_try_again"}, status_code=503)

    @api.exception_handler(ValueError)
    async def invalid_input(_request, _error):
        return JSONResponse({"detail": "invalid_analysis_input"}, status_code=422)

    def owner(request: Request):
        return principal(request).owner

    Owner = Annotated[str, Depends(owner)]

    def workspace(wid, who):
        value = store.one(workspaces, id=wid)
        if not store.workspace_is_live(value) or value["owner"] != who:
            if value and value["owner"] != who:
                api.state.refused(wid)
            raise HTTPException(404, "workspace_not_found")
        return value

    def revision(rid, who):
        value = store.one(revisions, id=rid)
        if not value:
            raise HTTPException(404, "revision_not_found")
        workspace(value["workspace_id"], who)
        return value

    def legacy_revision(rid, who):
        value = revision(rid, who)
        if is_region(value):
            raise HTTPException(409, "legacy_analysis_required")
        return value

    def touch(conn, wid):
        current = conn.execute(select(workspaces).where(workspaces.c.id == wid)).mappings().first()
        if not store.workspace_is_live(current):
            raise HTTPException(404, "workspace_not_found")
        if settings.workspace_retention_mode == "ttl":
            conn.execute(
                update(workspaces)
                .where(workspaces.c.id == wid)
                .values(expires=time.time() + settings.retention_seconds)
            )

    def queue(conn, wid, rid, kind, payload, config=None):
        # The steps of a workspace run are bounded on their own and do not hold statistics or figures back (#317 A1).
        if direct_jobs_waiting(conn, wid) >= DIRECT_JOBS_WAITING:
            raise HTTPException(429, "queue_full")
        jid = add_job(conn, settings, wid, rid, kind, payload, config)
        touch(conn, wid)
        return jid

    def field_record(fid, who):
        f = store.field(fid)
        if not f:
            raise HTTPException(404, "field_not_found")
        workspace(f["workspace_id"], who)
        return f

    def public_revision(rev):
        return {
            k: rev[k] for k in ("id", "workspace_id", "parent_id", "config", "state", "reviewed", "created")
        }

    @api.get("/v1/health")
    def health():
        return {
            "status": "ok",
            "version": "0.1.0",
            "demo": settings.demo,
            "fiji_configured": bool(settings.fiji_executable),
        }

    @api.post("/v1/invitations/redeem")
    def redeem(body: Checked[InviteInput], request: Request, response: Response):
        key = digest(request.client.host if request.client else "unknown")
        now = time.time()
        recent = [t for t in attempts.get(key, []) if t > now - 60]
        if len(recent) >= 10:
            raise HTTPException(429, "too_many_attempts")
        attempts[key] = [*recent, now]
        if len(attempts) > 1000:
            for old in list(attempts):
                if not any(t > now - 60 for t in attempts[old]):
                    attempts.pop(old, None)
        token = secrets.token_urlsafe(32)
        invited = uid()
        with store.transaction() as c:
            invitation = (
                c.execute(select(invitations).where(invitations.c.digest == digest(body.token)))
                .mappings()
                .first()
            )
            if not invitation or invitation["used"] or invitation["expires"] <= now:
                raise HTTPException(401, "invitation_invalid")
            c.execute(update(invitations).where(invitations.c.digest == digest(body.token)).values(used=True))
            c.execute(
                sessions.insert().values(
                    digest=digest(token), owner=invited, expires=now + 7 * 86400, revoked=False
                )
            )
        response.set_cookie(
            settings.cookie_name,
            token,
            httponly=True,
            secure=settings.secure_cookies,
            samesite="strict",
            max_age=7 * 86400,
            path="/",
        )
        return {"authenticated": True}

    @api.get("/v1/session", response_model=SessionView)
    def session(who: Owner):
        return {"authenticated": True, **settings.retention_policy, "demo": settings.demo}

    @api.delete("/v1/session")
    def logout(request: Request, response: Response, who: Owner):
        with store.transaction() as c:
            c.execute(
                update(sessions)
                .where(sessions.c.digest == digest(request.cookies[settings.cookie_name]))
                .values(revoked=True)
            )
        response.delete_cookie(
            settings.cookie_name, path="/", secure=settings.secure_cookies, httponly=True, samesite="strict"
        )
        return {"revoked": True}

    @api.get("/v1/workspaces", response_model=list[WorkspaceView])
    def list_workspaces(who: Owner):
        return [
            store.workspace_view(r)
            for r in store.rows(workspaces, owner=who)
            if store.workspace_is_live(r)
        ]

    @api.post("/v1/workspaces", status_code=201, response_model=WorkspaceView)
    def new_workspace(body: Checked[WorkspaceInput], who: Annotated[Principal, Depends(principal)]):
        wid = uid()
        selected_plan = None
        if body.plan is not None and body.plan_candidate_id is not None:
            try:
                selected_plan = adopt_plan(body.plan, body.plan_candidate_id, time.time()).model_dump(mode="json")
            except ValueError:
                raise HTTPException(422, "planning_candidate_unavailable") from None
        with store.transaction() as c:
            c.execute(
                workspaces.insert().values(
                    id=wid,
                    owner=who.owner,
                    lab_id=who.lab,
                    created_by=who.user,
                    title=body.title,
                    created=time.time(),
                    expires=time.time() + settings.retention_seconds,
                    deleted=False,
                    bytes=0,
                    analysis_plan=selected_plan,
                )
            )
        return store.workspace_view(store.one(workspaces, id=wid))

    @api.get("/v1/workspaces/{wid}", response_model=WorkspaceView)
    def get_workspace(wid: str, who: Owner):
        return store.workspace_view(workspace(wid, who))

    @api.patch("/v1/workspaces/{wid}", response_model=WorkspaceView)
    def rename_workspace(wid: str, body: Checked[WorkspaceTitle], who: Owner):
        workspace(wid, who)
        with store.transaction() as c:
            touch(c, wid)
            c.execute(update(workspaces).where(workspaces.c.id == wid).values(title=body.title))
        return store.workspace_view(store.one(workspaces, id=wid))

    @api.delete("/v1/workspaces/{wid}")
    def delete_workspace(wid: str, who: Owner):
        workspace(wid, who)
        with store.transaction() as c:
            c.execute(update(workspaces).where(workspaces.c.id == wid).values(deleted=True))
            c.execute(
                update(jobs)
                .where(jobs.c.workspace_id == wid, jobs.c.state.in_(["queued", "running"]))
                .values(state="cancelled")
            )
        return {"access_revoked": True, "files": "cleanup_pending"}

    @api.post("/v1/workspaces/{wid}/touch")
    def keep_alive(wid: str, who: Owner):
        workspace(wid, who)
        with store.transaction() as c:
            touch(c, wid)
        return {"expires": store.workspace_view(store.one(workspaces, id=wid))["expires"]}

    @api.post("/v1/workspaces/{wid}/engine/warm", status_code=204, response_class=Response)
    def warm_engine(wid: str, who: Owner):
        """Ask the worker to start this workspace's analysis engine before a run (#317, requirement SP-10).

        Only records the request: a worker with two or more slots may start the engine on an idle slot; nothing is
        read from the workspace and nothing is computed or saved. Without Fiji there is no engine to start.
        """
        workspace(wid, who)
        if settings.fiji_executable:
            store.request_engine_warm(wid)
        return Response(status_code=204)

    @api.get("/v1/workspaces/{wid}/fields", response_model=list[FieldView])
    def list_fields(wid: str, who: Owner):
        workspace(wid, who)
        return [dict(r) for r in store.rows(fields, workspace_id=wid) if not is_region(r)]

    @api.post("/v1/workspaces/{wid}/fields", status_code=201, response_model=FieldView)
    async def upload_field(
        wid: str,
        who: Owner,
        metadata: str = Form(...),
        legacy: bool = Form(False),
        dapi: UploadFile | None = File(None),
        ncl: UploadFile | None = File(None),
        gfp: UploadFile | None = File(None),
        ome: UploadFile | None = File(None),
        mapping: str = Form("[0,1,2]"),
        channel_roles: str = Form('["dapi","ncl","gfp"]'),
    ):
        workspace(wid, who)
        if settings.demo:
            raise HTTPException(403, "demo_accepts_synthetic_only")
        try:
            md = FieldMetadata.model_validate_json(metadata)
        except ValidationError:
            raise HTTPException(422, "invalid_field_metadata") from None
        if (ome is None and (dapi is None or (ncl is None and gfp is None))) or (
            ome is not None and any(f is not None for f in (dapi, ncl, gfp))
        ):
            raise HTTPException(422, "provide_dapi_and_ncl_or_gfp_or_one_ome")
        fid = uid()
        uploads = {"ome": ome} if ome else {r: f for r, f in {"dapi": dapi, "ncl": ncl, "gfp": gfp}.items() if f is not None}
        with store.files.draft(wid, "fields", fid) as draft:
            return await save_field(draft, wid, fid, md, uploads, legacy, mapping, channel_roles)

    async def save_field(draft, wid, fid, md, uploads, legacy, mapping, channel_roles):
        """Write what was sent into the draft, read it and add its row."""
        folder = draft.folder
        total = 0
        try:
            input_info = {}
            for role, file in uploads.items():
                if file is None:
                    raise HTTPException(422, "missing_upload")
                path = folder / f"{role}.tif"
                with path.open("wb") as output:
                    while chunk := await file.read(1024 * 1024):
                        total += len(chunk)
                        if total > 256 * 1024**2:
                            raise HTTPException(413, "field_upload_limit")
                        output.write(chunk)
                input_info[role] = {"sha256": sha256(path), "bytes": path.stat().st_size}
            if "ome" in uploads:
                indices = json.loads(mapping)
                if not isinstance(indices, list) or any(type(v) is not int for v in indices):
                    raise ValueError("invalid_mapping")
                stack = read_tiff(folder / "ome.tif", channel_indices=indices)
                roles = json.loads(channel_roles)
                if (not isinstance(roles, list) or any(r not in ("dapi", "ncl", "gfp") for r in roles)
                        or len(roles) != len(set(roles)) or "dapi" not in roles or len(roles) not in (2, 3)):
                    raise ValueError("invalid_channel_roles")
                channels = dict(zip(roles, stack, strict=True))
            else:
                channels = {c: read_tiff(folder / f"{c}.tif", legacy=legacy) for c in uploads}
            if legacy and set(channels) != {"dapi", "ncl", "gfp"}:
                raise ValueError("legacy_requires_three_channels")
            if len({a.shape for a in channels.values()}) != 1:
                raise ValueError("channel_dimensions_mismatch")
            for role, array in channels.items():
                np.save(folder / f"{role}.npy", array, allow_pickle=False)
            info = {
                "shape": list(channels["dapi"].shape),
                "dtype": str(channels["dapi"].dtype),
                "legacy": legacy,
                "inputs": input_info,
                "axes": "YX",
                "channel_mapping": json.loads(mapping) if "ome" in uploads else list(channels),
                "channel_roles": list(channels),
                "channel_dtypes": {role: str(array.dtype) for role, array in channels.items()},
            }
            require_disk(store)
            draft.publish()
            with store.transaction() as c:
                w = c.execute(select(workspaces).where(workspaces.c.id == wid)).mappings().one()
                if not store.workspace_is_live(w):
                    raise HTTPException(404, "workspace_not_found")
                if holds_other_workflow(c, wid, region=False):
                    raise HTTPException(409, "workflow_kind_mismatch")
                check_room(settings, w, total)
                c.execute(
                    fields.insert().values(
                        id=fid, workspace_id=wid, metadata=md.model_dump(), image_info=info, synthetic=False,
                        position=next_position(c, wid),
                    )
                )
                c.execute(update(workspaces).where(workspaces.c.id == wid).values(bytes=w["bytes"] + total))
                touch(c, wid)
                saved = dict(c.execute(select(fields).where(fields.c.id == fid)).mappings().one())
            draft.keep()
            return saved
        except (CommitUnanswered, HTTPException):
            raise
        except Exception as exc:
            if ended_by_full_disk(store, exc):
                raise HTTPException(413, "disk_full") from None
            raise HTTPException(422, "unsupported_or_invalid_image") from None
        finally:
            for file in uploads.values():
                if file:
                    await file.close()

    @api.post("/v1/workspaces/{wid}/synthetic", status_code=201)
    def synthetic(wid: str, who: Owner):
        workspace(wid, who)
        rows = []
        generated_bytes = 0
        drafts = []
        with ExitStack() as opened:
            # The images are complete before the write transaction opens; a refusal inside it removes them again.
            for i in range(6):
                fid = uid()
                draft = opened.enter_context(store.files.draft(wid, "fields", fid))
                drafts.append(draft)
                folder = draft.folder
                channels, nuclei, nucleoli = synthetic_field(i)
                inputs = {}
                for role, array in channels.items():
                    np.save(folder / f"{role}.npy", array, allow_pickle=False)
                    tifffile.imwrite(folder / f"{role}.tif", array)
                    size = (folder / f"{role}.tif").stat().st_size
                    inputs[role] = {"sha256": sha256(folder / f"{role}.tif"), "bytes": size}
                    generated_bytes += size
                np.savez_compressed(folder / "synthetic-truth.npz", nuclei=nuclei, nucleoli=nucleoli)
                md = FieldMetadata(
                    condition="Control" if i % 2 == 0 else "Treatment",
                    experimental_unit=f"replicate-{i // 2 + 1}",
                    sample=f"sample-{i}",
                    acquisition_date=f"batch-{i // 2 + 1}",
                    pair=f"pair-{i // 2 + 1}",
                    pixel_size_um=0.25,
                )
                info = {
                    "shape": [256, 256],
                    "dtype": "uint16",
                    "legacy": False,
                    "inputs": inputs,
                    "axes": "YX",
                    "channel_mapping": ["dapi", "ncl", "gfp"],
                    "channel_roles": ["dapi", "ncl", "gfp"],
                }
                rows.append(dict(id=fid, workspace_id=wid, metadata=md.model_dump(), image_info=info, synthetic=True))
            require_disk(store)
            for draft in drafts:
                draft.publish()
            with store.transaction() as c:
                current = c.execute(select(workspaces).where(workspaces.c.id == wid)).mappings().one()
                touch(c, wid)
                if holds_other_workflow(c, wid, region=False):
                    raise HTTPException(409, "workflow_kind_mismatch")
                check_room(settings, current, generated_bytes)
                first = next_position(c, wid)
                for index, row in enumerate(rows):
                    c.execute(fields.insert().values(**row, position=first + index))
                c.execute(
                    update(workspaces)
                    .where(workspaces.c.id == wid)
                    .values(bytes=current["bytes"] + generated_bytes)
                )
            for draft in drafts:
                draft.keep()
        return {
            "field_ids": [row["id"] for row in rows],
            "synthetic": True,
            "background_polygon": [[0, 0], [15, 0], [15, 15], [0, 15]],
        }

    @api.get("/v1/fields/{fid}/preview", response_class=Response, responses=PREVIEW_PNG_RESPONSE)
    def preview(
        fid: str, who: Owner, channel: str = "merge", low: float = 0, high: float = 100, gain: float = 1
    ):
        f = field_record(fid, who)
        if is_region(f):
            raise HTTPException(404, "field_not_found")
        if (
            channel not in ("dapi", "ncl", "gfp", "merge")
            or not 0 <= low < high <= 100
            or not 0.1 <= gain <= 10
        ):
            raise HTTPException(422, "invalid_display_settings")
        roles = f["image_info"].get("channel_roles", ["dapi", "ncl", "gfp"])
        if channel != "merge" and channel not in roles:
            raise HTTPException(422, "channel_not_acquired")
        channels = {c: np.load(store.files.field(f["workspace_id"], fid, f"{c}.npy"), allow_pickle=False) for c in roles}
        png, display = render_preview_with_display(
            channels, channel, low, high, gain, field_id=fid, legacy=bool(f["image_info"].get("legacy", False)),
        )
        return Response(png, media_type="image/png", headers={
            PREVIEW_DISPLAY_HEADER: json.dumps(display.model_dump(), ensure_ascii=True, separators=(",", ":")),
        })

    @api.post("/v1/workspaces/{wid}/analyses", status_code=202)
    def start_analysis(wid: str, body: Checked[AnalysisRequest], who: Owner):
        selected_workspace = workspace(wid, who)
        selected = [f for f in store.rows(fields, workspace_id=wid) if not is_region(f)]
        if body.field_ids is not None:
            requested = set(body.field_ids)
            if len(requested) != len(body.field_ids) or not requested.issubset({f["id"] for f in selected}):
                raise HTTPException(422, "invalid_trial_fields")
            selected = [f for f in selected if f["id"] in requested]
        if not selected:
            raise HTTPException(422, "images_required")
        selected_ids = {f["id"] for f in selected}
        parent = None
        if body.reuse_revision:
            parent = legacy_revision(body.reuse_revision, who)
            if parent["workspace_id"] != wid:
                raise HTTPException(404, "revision_not_found")
            require_result(store, parent)
            if not set(parent["config"]["field_ids"]).issubset(selected_ids):
                raise HTTPException(409, "batch_must_include_reused_fields")
            if Recipe.model_validate(parent["config"]["recipe"]) != body.recipe:
                raise HTTPException(409, "batch_reuse_requires_unchanged_recipe")
        if not set(body.recipe.gfp_negative_control_fields).issubset(selected_ids):
            raise HTTPException(422, "negative_control_fields_must_be_in_analysis")
        if any(e.field_id not in selected_ids for e in body.exclusions):
            raise HTTPException(422, "unknown_exclusion_field")
        for f in selected:
            bg = body.backgrounds.get(f["id"])
            if body.recipe.id != "ncl-legacy-rgb" and (not bg or not bg.confirmed):
                raise HTTPException(422, "confirm_background_for_every_field")
            if not required_channel_roles(body.recipe).issubset(f["image_info"].get("channel_roles", ["dapi", "ncl", "gfp"])):
                raise HTTPException(422, "recipe_required_channels_missing")
            if f["image_info"]["legacy"] != (body.recipe.id == "ncl-legacy-rgb"):
                raise HTTPException(422, "recipe_input_mode_mismatch")
        rid = uid()
        config = body.model_dump()
        config["field_ids"] = [f["id"] for f in selected]
        config["field_snapshot"] = {f["id"]: field_snapshot(f) for f in selected}
        if parent is not None and "plan_resolution" not in body.model_fields_set:
            inherit_plan_resolution(config, parent["config"])
        bind_revision_plan(config, selected_workspace["analysis_plan"],
                           parent_config=parent["config"] if parent is not None else None)
        with store.transaction() as c:
            w = c.execute(select(workspaces).where(workspaces.c.id == wid)).mappings().one()
            if parent is not None and w["active_revision"] != parent["id"]:
                raise HTTPException(409, "stale_revision")
            c.execute(
                revisions.insert().values(
                    id=rid,
                    workspace_id=wid,
                    parent_id=w["active_revision"],
                    config=config,
                    state="queued",
                    reviewed=False,
                    created=time.time(),
                )
            )
            jid = queue(c, wid, rid, "analysis", {}, config)
            c.execute(update(workspaces).where(workspaces.c.id == wid).values(active_revision=rid))
        return {"revision_id": rid, "job_id": jid}

    @api.get("/v1/workspaces/{wid}/revisions", response_model=list[RevisionView])
    def list_revisions(wid: str, who: Owner):
        workspace(wid, who)
        return [public_revision(r) for r in store.rows(revisions, workspace_id=wid)]

    @api.get("/v1/revisions/{rid}", response_model=RevisionView)
    def get_revision(rid: str, who: Owner):
        return public_revision(revision(rid, who))

    @api.get("/v1/revisions/{rid}/measurements")
    def measurements(rid: str, who: Owner):
        rev = revision(rid, who)
        return read_json(result_file(store, rev, "measurements.json"))

    @api.get("/v1/revisions/{rid}/fields/{fid}/masks", response_model=MasksView)
    def get_masks(rid: str, fid: str, who: Owner):
        rev = legacy_revision(rid, who)
        if fid not in rev["config"]["field_ids"]:
            raise HTTPException(404, "field_not_found")
        require_result(store, rev)
        if not store.files.has(rev["result_dir"], fid, "masks.npz"):
            raise HTTPException(409, "field_failed")
        with np.load(result_file(store, rev, fid, "masks.npz"), allow_pickle=False) as masks:
            return {
                "nuclei": contours(masks["nuclei"]),
                "nucleoli": contours(masks["nucleoli"]),
                "manual": contours(masks["manual"]),
            }

    @api.post("/v1/revisions/{rid}/edits", status_code=202)
    def edit(rid: str, body: Checked[MaskEdit], who: Owner):
        parent = legacy_revision(rid, who)
        require_result(store, parent)
        if body.field_id not in parent["config"]["field_ids"]:
            raise HTTPException(404, "field_not_found")
        child = uid()
        config = {k: v for k, v in parent["config"].items() if k not in {"edit", "resegment_fields"}}
        config["edit"] = body.model_dump()
        config["reuse_revision"] = rid
        with store.transaction() as c:
            w = (
                c.execute(select(workspaces).where(workspaces.c.id == parent["workspace_id"]))
                .mappings()
                .one()
            )
            if w["active_revision"] != rid:
                raise HTTPException(409, "stale_revision")
            c.execute(
                revisions.insert().values(
                    id=child,
                    workspace_id=w["id"],
                    parent_id=rid,
                    config=config,
                    state="queued",
                    reviewed=False,
                    created=time.time(),
                )
            )
            jid = queue(c, w["id"], child, "analysis", {}, config)
            c.execute(update(workspaces).where(workspaces.c.id == w["id"]).values(active_revision=child))
        return {"revision_id": child, "job_id": jid}

    @api.post("/v1/workspaces/{wid}/current")
    def choose_revision(wid: str, body: Checked[RevisionInput], who: Owner):
        workspace(wid, who)
        rev = revision(body.revision_id, who)
        if rev["workspace_id"] != wid or rev["state"] != "succeeded":
            raise HTTPException(409, "invalid_revision")
        with store.transaction() as c:
            c.execute(update(workspaces).where(workspaces.c.id == wid).values(active_revision=rev["id"]))
            touch(c, wid)
        return public_revision(rev)

    @api.get("/v1/revisions/{rid}/compartment-ledger")
    def compartment_ledger_view(rid: str, who: Owner, field_id: str | None = None):
        """Per field: all nuclei, those with an established nucleolus, the missing ones by reason and the
        explicitly excluded ones, for the confirmation before statistics (Q-05). A state that cannot be
        kept as missing is refused with its reason."""
        from cytellect_analysis.compartment_review import MISSING_POLICY, compartment_ledger
        rev = revision(rid, who)
        if rev["state"] != "succeeded" or rev["config"].get("recipe", {}).get("source") != "fiji_nuclear_compartment":
            raise HTTPException(409, "compartment_missing_policy_not_applicable")
        if field_id is not None and field_id not in rev["config"].get("field_ids", []):
            raise HTTPException(404, "field_not_found")
        require_result(store, rev)
        try:
            ledger = compartment_ledger(rev["config"], read_json(result_file(store, rev, "measurements.json")),
                                        read_json(result_file(store, rev, "provenance.json")),
                                        None if field_id is None else [field_id])
        except STORAGE_FAULTS:
            raise
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        return {"policy": MISSING_POLICY, "fields": ledger}

    @api.post("/v1/revisions/{rid}/review")
    def review(rid: str, who: Owner, body: Checked[ReviewInput] = ReviewInput()):
        rev = revision(rid, who)
        report = read_json(result_file(store, rev, "measurements.json"))
        if report["field_failures"]:
            raise HTTPException(409, "resolve_or_explicitly_exclude_failed_fields")
        if not is_region(rev) and unresolved_nucleolar_failures(report, rev["config"]):
            raise HTTPException(409, "resolve_or_explicitly_exclude_failed_nucleoli")
        missing_record = {}
        if rev["config"].get("recipe", {}).get("source") == "fiji_nuclear_compartment":
            from cytellect_analysis.compartment_review import assert_complete_compartments, compartment_ledger
            provenance = read_json(result_file(store, rev, "provenance.json"))
            chosen = rev["config"].get("compartment_missing")
            try:
                if body.compartment_missing is None:
                    if chosen is not None:
                        raise ValueError("compartment_missing_confirmation_required")
                    assert_complete_compartments(rev["config"], report, provenance)
                else:
                    # The researcher confirmed each field's missing nuclei by reason (Q-05); the list
                    # must be exactly the revision's own, so nothing is accepted blindly.
                    if chosen not in (None, body.compartment_missing.policy):
                        raise ValueError("compartment_missing_policy_unknown")
                    assert_complete_compartments(rev["config"], report, provenance, policy=body.compartment_missing.policy)
                    ledger = compartment_ledger(rev["config"], report, provenance)
                    if body.compartment_missing.confirmed != {fid: entry["missing"] for fid, entry in ledger.items() if entry["missing"]}:
                        raise ValueError("compartment_missing_confirmation_mismatch")
                    missing_record = {"compartment_missing": {"policy": body.compartment_missing.policy, "fields": ledger}}
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from None
        elif body.compartment_missing is not None:
            raise HTTPException(409, "compartment_missing_policy_not_applicable")
        invalidated = set(report.get("invalidated_nucleoli", []))
        if invalidated != set(body.accept_invalidated_fields):
            raise HTTPException(409, "explicit_review_of_invalidated_nucleoli_required")
        with store.transaction() as c:
            c.execute(
                update(revisions)
                # Immutable scientific inputs are reviewed once. A retried or
                # concurrent confirmation must not invalidate source-bound jobs.
                .where(revisions.c.id == rid, revisions.c.reviewed.is_(False))
                .values(
                    reviewed=True,
                    review_record={
                        "confirmed_at": time.time(),
                        "accepted_invalidated_fields": body.accept_invalidated_fields,
                        **missing_record,
                    },
                )
            )
            touch(c, rev["workspace_id"])
        return {"reviewed": True}

    @api.post("/v1/revisions/{rid}/statistics", status_code=202)
    def statistics(rid: str, body: Checked[StatisticsRequest], who: Owner):
        rev = legacy_revision(rid, who)
        if rev["state"] != "succeeded" or not rev["reviewed"]:
            raise HTTPException(409, "review_required")
        if unresolved_nucleolar_failures(read_json(result_file(store, rev, "measurements.json")), rev["config"]):
            raise HTTPException(409, "resolve_or_explicitly_exclude_failed_nucleoli")
        from .region_sensitivity import validate_region_revision

        for alternate_id in body.sensitivity_region_revision_ids:
            alternate = revision(alternate_id, who)
            try:
                validate_region_revision(store, rev, alternate)
            except STORAGE_FAULTS:
                raise
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from None
        with store.transaction() as c:
            jid = queue(c, rev["workspace_id"], rid, "statistics", body.model_dump())
        return {"job_id": jid}

    def export_payload(conn, rid, include_raw):
        """What an export is asked for, with what there is to gather now. It gathers what it finds when it runs, and that
        only grows: while there is no more than this, it holds what a new export would."""
        review = conn.execute(select(revisions.c.review_record).where(revisions.c.id == rid)).scalar() or {}
        found = conn.execute(select(jobs.c.id).where(jobs.c.revision_id == rid, jobs.c.kind == "statistics",
                                                     jobs.c.state == "succeeded").order_by(jobs.c.id)).scalars()
        return {"include_raw": include_raw, "reviewed_at": review.get("confirmed_at"), "statistics": list(found)}

    @api.post("/v1/revisions/{rid}/export", status_code=202)
    def export(rid: str, who: Owner, include_raw: bool = False):
        rev = revision(rid, who)
        require_result(store, rev)
        with store.transaction() as c:
            jid = queue(c, rev["workspace_id"], rid, "export", export_payload(c, rid, include_raw))
        return {"job_id": jid}

    def child_revision(parent, config, rid=None, adopt=None):
        """``rid``: the number that the caller has given it; asked for again, it is the same one. ``adopt``: the image, and the
        results in whose place this one is used as soon as it is there (workspace_selection.adopt_finished). It says itself what
        it follows, so another result may have been opened meanwhile."""
        with store.transaction() as conn:
            made = conn.execute(select(revisions).where(revisions.c.id == rid)).mappings().first() if rid else None
            if made:
                if made["parent_id"] != parent["id"] or made["config"].get("region_edit") != config.get("region_edit"):
                    raise HTTPException(409, "revision_exists")
                jid = conn.execute(select(jobs.c.id).where(jobs.c.revision_id == rid, jobs.c.kind == "analysis").order_by(jobs.c.created.desc())).scalars().first()
                return {"revision_id": rid, "job_id": jid}
            rid = rid or uid()
            w = (
                conn.execute(select(workspaces).where(workspaces.c.id == parent["workspace_id"]))
                .mappings()
                .one()
            )
            if adopt is None and w["active_revision"] != parent["id"]:
                raise HTTPException(409, "stale_revision")
            if adopt is not None:
                forget_wishes(conn, w["id"], adopt["over"])
            touch(conn, w["id"])
            conn.execute(
                revisions.insert().values(
                    id=rid,
                    workspace_id=w["id"],
                    parent_id=parent["id"],
                    config=config,
                    state="queued",
                    reviewed=False,
                    created=time.time(),
                )
            )
            jid = queue(conn, w["id"], rid, "analysis", {} if adopt is None else {"adopt": adopt}, config)
            conn.execute(update(workspaces).where(workspaces.c.id == w["id"]).values(active_revision=rid))
        return {"revision_id": rid, "job_id": jid}

    @api.post("/v1/revisions/{rid}/reconfigure", status_code=202)
    def reconfigure(rid: str, body: Checked[AnalysisRequest], who: Owner):
        parent = legacy_revision(rid, who)
        require_result(store, parent)
        previous = Recipe.model_validate(parent["config"]["recipe"])
        detection_keys = {
            "probability",
            "nms",
            "percentile_low",
            "percentile_high",
            "nucleolar_method",
            "smoothing_sigma_px",
            "minimum_area_px",
            "split_touching",
            "dapi_low_percentile",
            "id",
            "version",
        }
        if any(getattr(previous, k) != getattr(body.recipe, k) for k in detection_keys):
            raise HTTPException(409, "detection_parameters_require_explicit_resegmentation")
        selected = set(parent["config"]["field_ids"])
        if body.field_ids is not None and set(body.field_ids) != selected:
            raise HTTPException(409, "field_selection_requires_new_analysis")
        if not set(body.recipe.gfp_negative_control_fields).issubset(selected):
            raise HTTPException(422, "negative_control_fields_must_be_in_analysis")
        if previous.legacy.target_long_dimension_px != body.recipe.legacy.target_long_dimension_px:
            raise HTTPException(409, "detection_parameters_require_explicit_resegmentation")
        if any(e.field_id not in selected for e in body.exclusions):
            raise HTTPException(422, "unknown_exclusion_field")
        excluded_fields = {e.field_id for e in body.exclusions if e.nucleus_id is None}
        for fid in selected - excluded_fields:
            roles = parent["config"]["field_snapshot"][fid]["image_info"].get("channel_roles", ["dapi", "ncl", "gfp"])
            if not required_channel_roles(body.recipe).issubset(roles):
                raise HTTPException(422, "recipe_required_channels_missing")
            if body.recipe.id != "ncl-legacy-rgb" and (
                fid not in body.backgrounds or not body.backgrounds[fid].confirmed
            ):
                raise HTTPException(422, "confirm_background_for_every_field")
        config = {k: v for k, v in parent["config"].items() if k not in {"edit", "resegment_fields"}}
        config.update(body.model_dump(exclude={"field_ids"}))
        if "plan_resolution" not in body.model_fields_set:
            inherit_plan_resolution(config, parent["config"])
        config["reuse_revision"] = rid
        bind_revision_plan(config, workspace(parent["workspace_id"], who)["analysis_plan"],
                           parent_config=parent["config"])
        return child_revision(parent, config)

    @api.post("/v1/revisions/{rid}/resegment", status_code=202)
    def resegment(rid: str, body: Checked[ResegmentInput], who: Owner):
        parent = legacy_revision(rid, who)
        require_result(store, parent)
        if not set(body.field_ids).issubset(parent["config"]["field_ids"]):
            raise HTTPException(422, "unknown_resegmentation_field")
        config = {k: v for k, v in parent["config"].items() if k not in {"edit", "resegment_fields"}}
        config.update(reuse_revision=rid, resegment_fields=body.field_ids)
        if body.recipe:
            old = Recipe.model_validate(config["recipe"])
            if old != body.recipe and set(body.field_ids) != set(config["field_ids"]):
                raise HTTPException(409, "resegment_changed_recipe_requires_all_fields")
            if old.legacy.target_long_dimension_px != body.recipe.legacy.target_long_dimension_px:
                raise HTTPException(409, "nucleus_parameters_require_new_analysis")
            if not set(body.recipe.gfp_negative_control_fields).issubset(config["field_ids"]):
                raise HTTPException(422, "negative_control_fields_must_be_in_analysis")
            for key in ("id", "version", "probability", "nms", "percentile_low", "percentile_high"):
                if getattr(old, key) != getattr(body.recipe, key):
                    raise HTTPException(409, "nucleus_parameters_require_new_analysis")
            for snapshot in config["field_snapshot"].values():
                if not required_channel_roles(body.recipe).issubset(snapshot["image_info"].get("channel_roles", ["dapi", "ncl", "gfp"])):
                    raise HTTPException(422, "recipe_required_channels_missing")
            config["recipe"] = body.recipe.model_dump()
        if body.backgrounds is not None:
            if not set(body.backgrounds).issubset(config["field_ids"]):
                raise HTTPException(422, "unknown_background_field")
            config["backgrounds"] = {fid: background.model_dump() for fid, background in body.backgrounds.items()}
        if body.exclusions is not None:
            if any(entry.field_id not in config["field_ids"] for entry in body.exclusions):
                raise HTTPException(422, "unknown_exclusion_field")
            config["exclusions"] = [entry.model_dump() for entry in body.exclusions]
        excluded = {entry["field_id"] for entry in config["exclusions"] if entry["nucleus_id"] is None}
        if config["recipe"]["id"] != "ncl-legacy-rgb":
            for fid in set(config["field_ids"]) - excluded:
                if not config["backgrounds"].get(fid, {}).get("confirmed"):
                    raise HTTPException(422, "confirm_background_for_every_field")
        if "plan_resolution" in body.model_fields_set:
            config["plan_resolution"] = body.plan_resolution.model_dump(mode="json") if body.plan_resolution else None
        else:
            inherit_plan_resolution(config, parent["config"])
        bind_revision_plan(config, workspace(parent["workspace_id"], who)["analysis_plan"],
                           parent_config=parent["config"])
        return child_revision(parent, config)

    @api.post("/v1/jobs/{jid}/retry", status_code=202)
    def retry(jid: str, who: Owner):
        original = job_record(jid, who)
        if original["state"] not in ("failed", "cancelled"):
            raise HTTPException(409, "only_failed_or_cancelled_jobs_can_retry")
        payload, config = original["payload"], None
        with store.transaction() as conn:
            current = conn.execute(select(jobs).where(jobs.c.id == jid)).mappings().one()
            if current["lease_until"] and current["lease_until"] > store.now(conn):
                raise HTTPException(409, "worker_still_stopping")
            if original["kind"] == "analysis":
                rev = (
                    conn.execute(select(revisions).where(revisions.c.id == original["revision_id"]))
                    .mappings()
                    .one()
                )
                if rev["state"] not in ("failed", "cancelled"):
                    raise HTTPException(409, "revision_already_retried")
                conn.execute(update(revisions).where(revisions.c.id == rev["id"]).values(state="queued"))
                config = rev["config"]
            else:
                if original["kind"] == "export":
                    payload = export_payload(conn, original["revision_id"], payload.get("include_raw", False))
                # Another press, or another tab: the same work waits, runs or is done already.
                later = conn.execute(select(jobs).where(
                    jobs.c.workspace_id == original["workspace_id"], jobs.c.revision_id == original["revision_id"],
                    jobs.c.kind == original["kind"], jobs.c.id != jid, jobs.c.created >= original["created"],
                    jobs.c.state.notin_(("failed", "cancelled"))).order_by(jobs.c.created.desc())).mappings()
                # An export that waits still finds all there is by then.
                same = next((job["id"] for job in later if job["payload"] == payload or (
                    original["kind"] == "export" and job["state"] == "queued"
                    and job["payload"].get("include_raw", False) == payload["include_raw"])), None)
                if same:
                    return {"job_id": same, "revision_id": original["revision_id"]}
            new_id = queue(conn, original["workspace_id"], original["revision_id"], original["kind"], payload, config)
        return {"job_id": new_id, "revision_id": original["revision_id"]}

    @api.post("/v1/workspaces/{wid}/tables", status_code=201)
    async def import_table(wid: str, who: Owner, file: UploadFile = File(...),
                           mode: Literal["experimental-unit", "descriptive"] = Form("experimental-unit")):
        from cytellect_analysis.numerical_csv import parse_numeric_csv, table_design

        workspace(wid, who)
        if settings.demo:
            raise HTTPException(403, "demo_accepts_synthetic_only")
        content = await file.read(8 * 1024**2 + 1)
        await file.close()
        if len(content) > 8 * 1024**2:
            raise HTTPException(413, "table_size_limit")
        parsed = parse_numeric_csv(content, mode=mode)
        tid = uid()
        with store.files.draft(wid, "tables", tid) as draft:
            # Written before the write transaction opens; a refusal inside it removes them again.
            (draft.folder / "input.csv").write_bytes(content)
            write_json(draft.folder / "table.json", parsed)
            storage = draft.publish()
            with store.transaction() as conn:
                touch(conn, wid)
                current = conn.execute(select(workspaces).where(workspaces.c.id == wid)).mappings().one()
                check_room(settings, current, len(content))
                conn.execute(
                    tables.insert().values(
                        id=tid,
                        workspace_id=wid,
                        metadata=parsed["metadata"],
                        row_count=len(parsed["rows"]),
                        created=time.time(),
                        storage=storage,
                    )
                )
                conn.execute(
                    update(workspaces)
                    .where(workspaces.c.id == wid)
                    .values(bytes=current["bytes"] + len(content))
                )
            draft.keep()
        return {"table_id": tid, "row_count": len(parsed["rows"]), "metadata": parsed["metadata"],
                "design": table_design(parsed["rows"])}

    @api.get("/v1/workspaces/{wid}/tables")
    def list_tables(wid: str, who: Owner):
        workspace(wid, who)
        return [{name: row[name] for name in ("id", "workspace_id", "metadata", "row_count", "created")}
                for row in store.rows(tables, workspace_id=wid)]

    @api.post("/v1/tables/{tid}/statistics", status_code=202)
    def table_statistics(tid: str, body: Checked[StatisticsRequest], who: Owner):
        table = store.one(tables, id=tid)
        if table is None:
            raise HTTPException(404, "table_not_found")
        workspace(table["workspace_id"], who)
        if body.metric != "value" or body.mode != "experimental-unit":
            raise HTTPException(422, "numeric_tables_require_unit_value_analysis")
        from cytellect_analysis.numerical_csv import comparison_columns

        data = read_json(store.files.table(table["workspace_id"], tid, "table.json"))
        if any(not isinstance(row.get(key), str) or not row[key].strip()
               for row in data["rows"] for key in comparison_columns(body)):
            raise HTTPException(422, "numeric_csv_metadata_invalid")
        with store.transaction() as conn:
            jid = queue(conn, table["workspace_id"], tid, "table-statistics", body.model_dump())
        return {"job_id": jid}

    @api.post("/v1/tables/{tid}/descriptive", status_code=202)
    def table_descriptive(tid: str, body: Checked[DescriptiveRequestType], who: Owner):
        table = store.one(tables, id=tid)
        if table is None:
            raise HTTPException(404, "table_not_found")
        workspace(table["workspace_id"], who)
        if body.selection.source != "numerical":
            raise HTTPException(422, "descriptive_source_mismatch")
        with store.transaction() as conn:
            jid = queue(conn, table["workspace_id"], tid, "table-statistics", body.model_dump(mode="json"))
        return {"job_id": jid}

    def calculated_at(job, lookup):
        """The server time the statistics behind a job were calculated: a statistics job's creation, followed through
        figure re-renders to the statistics job they re-draw (#257 RP-04). None for any other job."""
        seen = set()
        while job is not None and job["kind"] == "figure-render" and job["id"] not in seen:
            seen.add(job["id"])
            source = lookup(job["payload"].get("source_job_id"))
            job = source if source is not None and source["workspace_id"] == job["workspace_id"] else None
        return job["created"] if job is not None and job["kind"] in ("statistics", "table-statistics") else None

    def job_view(r, lookup):
        return {**{k: r[k] for k in ("id", "revision_id", "kind", "state", "created", "error", "attempts")},
                "analysis_mode": r["payload"].get("mode") if r["kind"] in ("statistics", "table-statistics") else None,
                "analysis_version": r["payload"].get("version") if r["kind"] in ("statistics", "table-statistics") else None,
                "calculated_at": calculated_at(r, lookup),
                "source_job_id": r["payload"].get("source_job_id") if r["kind"] == "figure-render" else None}

    @api.get("/v1/workspaces/{wid}/jobs", response_model=list[JobView])
    def list_jobs(wid: str, who: Owner):
        workspace(wid, who)
        rows = store.rows(jobs, workspace_id=wid)
        by_id = {r["id"]: r for r in rows}
        return [job_view(r, by_id.get) for r in rows]

    def job_record(jid, who):
        j = store.one(jobs, id=jid)
        if not j:
            raise HTTPException(404, "job_not_found")
        workspace(j["workspace_id"], who)
        return j

    @api.get("/v1/jobs/{jid}", response_model=JobView)
    def get_job(jid: str, who: Owner):
        j = job_record(jid, who)
        return job_view(j, lambda source: store.one(jobs, id=source) if source else None)

    @api.post("/v1/jobs/{jid}/cancel")
    def cancel(jid: str, who: Owner):
        j = job_record(jid, who)
        with store.transaction() as c:
            result = c.execute(
                update(jobs)
                .where(jobs.c.id == jid, jobs.c.state.in_(["queued", "running"]))
                .values(state="cancelled")
            )
            if result.rowcount and j["kind"] == "analysis":
                c.execute(
                    update(revisions).where(revisions.c.id == j["revision_id"]).values(state="cancelled")
                )
        return {"cancelled": bool(result.rowcount)}

    register_job_result_routes(api, store, owner, job_record)

    def job_artifact(jid, name, who):
        """The finished job of this owner and the type of one of its files that may be saved; 404 for any other file."""
        j = job_record(jid, who)
        allowed = {
            "figure.png": "image/png",
            "figure.svg": "image/svg+xml",
            "figure-caption.md": "text/markdown; charset=utf-8",
            # The English legend draft of a publication figure (common-statistics figure 2.0.0).
            "figure-legend.md": "text/markdown; charset=utf-8",
            # The fields behind a comparison, group → run → field (genellect/cytellect#257, check of the result).
            "fields.svg": "image/svg+xml",
            "fields.png": "image/png",
            "fields.pdf": "application/pdf",
            "figure-data.json": "application/json",
            "model-predictions.csv": "text/csv",
            "figure.pdf": "application/pdf",
            "plot-data.csv": "text/csv",
            "comparisons.csv": "text/csv",
            "differences.csv": "text/csv",
            "associations.csv": "text/csv",
            "omnibus.csv": "text/csv",
            "estimates.csv": "text/csv",
            "estimates-groups.csv": "text/csv",
            "estimates-runs.csv": "text/csv",
            "compartment-missing.csv": "text/csv",
            "counts.csv": "text/csv",
            "graphical-summary.csv": "text/csv",
            "unit-summary.csv": "text/csv",
            **{f"{axis}-{table}.csv": "text/csv"
               for axis in ("x", "y")
               for table in ("plot-data", "observations", "source-fields", "field-summary",
                             "sample-summary", "unit-summary", "pair-ledger", "excluded-failed-fields")},
            "experimental-units.csv": "text/csv",
            "field-summary.csv": "text/csv",
            "sample-summary.csv": "text/csv",
            "observations.csv": "text/csv",
            "pair-ledger.csv": "text/csv",
            "positive-limits.csv": "text/csv",
            "positive-nuclei.csv": "text/csv",
            "unit-ledger.csv": "text/csv",
            "source-fields.csv": "text/csv",
            "excluded-failed-fields.csv": "text/csv",
            "source-review.json": "application/json",
            "selection.csv": "text/csv",
            "missingness.csv": "text/csv",
            "model-coefficients.csv": "text/csv",
            "repeat-trend.csv": "text/csv",
            "sensitivity-comparisons.csv": "text/csv",
            "sensitivity-counts.csv": "text/csv",
            "sensitivity-status.csv": "text/csv",
            "analysis.zip": "application/zip",
            "methods.md": "text/markdown",
        }
        if j["state"] != "succeeded" or not j["result_dir"]:
            raise HTTPException(404, "artifact_not_found")
        files, saved = store.files, j["result_dir"]
        if files.expired(saved):
            raise HTTPException(410, "export_expired")
        if name in ("figure.zip", "publication.zip"):
            record = "publication-archive.json" if name == "publication.zip" else "figure-archive.json"
            if not files.has(saved, name) or not files.has(saved, record):
                raise HTTPException(404, "artifact_not_found")
            recorded = read_json(files.get(saved, record))
            if files.record(saved, name) != {"bytes": recorded.get("bytes"), "sha256": recorded.get("sha256")}:
                raise HTTPException(404, "artifact_not_found")
            return j, "application/zip"
        if name != "analysis.zip" and (files.has(saved, "descriptive-output.json")
                                       or "figure_policy" in (j.get("payload") or {})):
            from cytellect_analysis.descriptive_output import (
                descriptive_output_file,
                read_descriptive_output_index,
            )

            try:
                index = read_descriptive_output_index(files.get(saved, "descriptive-output.json"))
                artifact = descriptive_output_file(index, name)
            except STORAGE_FAULTS:
                raise
            except (ValueError, KeyError, TypeError, OSError, RecursionError):
                raise HTTPException(404, "artifact_not_found") from None
            if (not files.has(saved, name)
                    or files.record(saved, name) != {"bytes": artifact.bytes, "sha256": artifact.sha256}):
                raise HTTPException(404, "artifact_not_found")
            return j, allowed.get(name) or {"svg": "image/svg+xml", "pdf": "application/pdf", "png": "image/png"}[name.rsplit(".", 1)[-1]]
        if name not in allowed or not files.has(saved, name):
            raise HTTPException(404, "artifact_not_found")
        return j, allowed[name]

    @api.get("/v1/jobs/{jid}/files/{name}")
    def job_file(jid: str, name: str, who: Owner):
        j, media = job_artifact(jid, name, who)
        return store.files.send(j["result_dir"], name, media_type=media, filename=name)

    register_region_routes(api, store, settings, owner, workspace, revision,
                           field_record, queue, touch, child_revision)
    register_descriptive_routes(api, store, owner, revision, queue)
    register_region_comparison_routes(api, store, owner, revision, queue, job_record)
    register_nucleus_table_routes(api, store, owner, revision)
    register_region_partition_routes(api, store, owner, revision, field_record)
    register_channel_gate_routes(api, store, owner, workspace, revision)
    register_common_statistics_routes(api, store, owner, revision, queue, job_record)
    register_live_comparison_routes(api, store, owner, workspace)
    register_planning_routes(api, owner)
    register_proposal_routes(api, store, settings, owner, workspace, credentials=proposal_credentials)
    register_discussion_routes(api, store, settings, owner, job_record, credentials=proposal_credentials)
    register_workspace_selection_routes(api, store, owner, workspace, touch)
    register_channel_assignment_routes(api, store, owner, workspace, touch)
    register_analysis_spec_routes(api, store, owner, workspace, touch)
    register_workspace_run_routes(api, store, owner, workspace, touch)
    register_field_link_routes(api, store, owner, workspace, touch)
    register_field_result_routes(api, store, owner, workspace)
    register_figure_render_routes(api, store, owner, job_record, queue)
    register_app_update_routes(api, settings, owner)
    register_region_cohort_routes(api, store, owner, workspace, revision, queue)
    register_intake_routes(api, store, settings, owner)
    register_import_routes(api, store, settings, owner, workspace, touch)
    register_contract_schemas(api, PreviewDisplayMetadata, PagedDescriptiveOutput, PagedDescriptiveResult, FileLink)
    if settings.runtime == "cloud":
        from .cloud.app import install
        from .cloud.links import register_link_routes

        install(api, settings, store)
        register_link_routes(api, store, owner, job_artifact)
    return api
