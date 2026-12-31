"""The database: SQLite in the data folder, or PostgreSQL (cloud/postgres.py); CAS leases prevent stale workers publishing."""

import contextlib
import hashlib
import os
import secrets
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextvars import ContextVar
from itertools import batched
from pathlib import Path, PurePath, PureWindowsPath
from types import MappingProxyType
from typing import Any
from weakref import WeakSet

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    Connection,
    Float,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    and_,
    create_engine,
    event,
    false,
    func,
    select,
    update,
)

from .files import Files, LocalFiles

meta = MetaData()
workspaces = Table(
    "workspaces",
    meta,
    Column("id", String, primary_key=True),
    Column("owner", String, nullable=False, index=True),
    Column("title", String, nullable=False),
    Column("created", Float, nullable=False),
    Column("expires", Float, nullable=False),
    Column("deleted", Boolean, default=False, nullable=False),
    Column("active_revision", String),
    # SQLite's integers have 64 bits already.
    Column("bytes", BigInteger().with_variant(Integer, "sqlite"), default=0, nullable=False),
    Column("analysis_plan", JSON),
    # When the screen last asked to start this workspace's analysis engine ahead of a run (#317, SP-10); the worker
    # clears it when it takes the request (Store.take_engine_warm_request).
    Column("engine_warm_requested", Float),
    # Of the Web service, empty on a PC: the laboratory, the person who made the workspace, and when it was last changed.
    Column("lab_id", String, index=True),
    Column("created_by", String),
    Column("updated", Float),
    Index("ix_workspaces_deleted_expires", "deleted", "expires"),
    # Another way than the usual one to read the files of a form: {form: reading choice} (imports.py).
    Column("readings", JSON),
)
# One installation-wide row. Once manual retention is recorded, a later TTL start
# is refused even if the marker file beside the database is lost.
retention_policy = Table(
    "retention_policy",
    meta,
    Column("id", Integer, primary_key=True),
    Column("mode", String, nullable=False),
    Column("activated", Float, nullable=False),
)
workspace_selections = Table(
    "workspace_selections", meta,
    Column("workspace_id", String, primary_key=True),
    Column("version", Integer, nullable=False),
    Column("entries", JSON, nullable=False),
)
workspace_channel_assignments = Table(
    "workspace_channel_assignments", meta,
    Column("workspace_id", String, primary_key=True),
    Column("version", Integer, nullable=False),
    Column("assignments", JSON, nullable=False),
    Column("global_field_ids", JSON, nullable=False, default=list),
    Column("groups", JSON, nullable=False, default=list),
)
workspace_analysis_specs = Table(
    "workspace_analysis_specs", meta,
    Column("workspace_id", String, primary_key=True),
    Column("version", Integer, nullable=False),
    Column("spec", JSON, nullable=False),
)
workspace_analysis_runs = Table(
    "workspace_analysis_runs", meta,
    Column("id", String, primary_key=True),
    Column("workspace_id", String, nullable=False, index=True),
    Column("request_id", String, nullable=False),
    Column("request_fingerprint", String, nullable=False),
    Column("spec_version", Integer, nullable=False),
    Column("spec_snapshot", JSON, nullable=False),
    Column("selection_snapshot", JSON, nullable=False),
    Column("assignments_snapshot", JSON, nullable=False),
    Column("target", String, nullable=False),
    Column("state", String, nullable=False, index=True),
    Column("steps", JSON, nullable=False),
    Column("created", Float, nullable=False),
    Column("updated", Float, nullable=False),
    Index("uq_analysis_run_request", "workspace_id", "request_id", unique=True),
)
workspace_field_links = Table(
    "workspace_field_links", meta,
    Column("workspace_id", String, primary_key=True),
    Column("version", Integer, nullable=False),
    Column("entries", JSON, nullable=False),
)
invitations = Table(
    "invitations",
    meta,
    Column("digest", String, primary_key=True),
    Column("expires", Float, nullable=False),
    Column("used", Boolean, default=False, nullable=False),
)
sessions = Table(
    "sessions",
    meta,
    Column("digest", String, primary_key=True),
    Column("owner", String, nullable=False),
    Column("expires", Float, nullable=False, index=True),
    Column("revoked", Boolean, default=False, nullable=False),
)
fields = Table(
    "fields",
    meta,
    Column("id", String, primary_key=True),
    Column("workspace_id", String, nullable=False, index=True),
    Column("metadata", JSON, nullable=False),
    Column("image_info", JSON, nullable=False),
    Column("synthetic", Boolean, default=False, nullable=False),
    Column("client_upload_id", String),
    Column("upload_fingerprint", String),
    Column("display_name", String),
    # The place among the workspace's images, in the order they were registered (next_position).
    Column("position", Integer),
    # The import that made it (imports.py), how it was read and the name of its picture there, the form of its files, the first of
    # them, and what the picture is: the files that hold it, and all that a later reading needs to know of it (import_seen.py).
    Column("import_id", String, index=True),
    Column("import_key", String),
    Column("import_form", String),
    Column("import_path", String),
    Column("made_of", JSON),
    # Of the Web service, empty on a PC: which object is which file of the image, by the name that the file has on a PC:
    # {name: {"key", "codec", "sha256", "bytes", "stored_bytes"}} (cloud/files.py). In the other tables alike.
    Column("storage", JSON(none_as_null=True)),
    Index("uq_fields_workspace_client_upload_id", "workspace_id", "client_upload_id", unique=True),
)
# Fields that others took the place of when their files were read in another way. In a table of their own, so that no list
# of a workspace's fields can count a picture twice; results that were saved with them still find them (Store.field). A field that
# is wanted again comes back from here, with what was said of it when it left (replacement.said_of).
replaced_fields = Table(
    "replaced_fields",
    meta,
    *(Column(column.name, column.type, primary_key=column.primary_key, nullable=column.nullable) for column in fields.columns),
    Column("replaced_by", String),
    Column("replaced_at", Float),
    Column("said", JSON),
    Index("ix_replaced_fields_workspace_id", "workspace_id"),
)
# Of the Web service, empty on a PC: images that a container has read, and that take the place of others at the end of the reading
# (cloud/reading.py). Their files are stored, so that whoever goes on with the reading has them. `request`: what was asked for when they
# were read, `picture`: which one of the import each is, `found`: what else the end has to know of it.
waiting_fields = Table(
    "waiting_fields",
    meta,
    *(Column(column.name, column.type, primary_key=column.primary_key, nullable=column.nullable) for column in fields.columns),
    Column("request", String, nullable=False),
    Column("picture", String, nullable=False),
    Column("found", JSON, nullable=False),
    Index("ix_waiting_fields_workspace_id", "workspace_id"),
    Index("uq_waiting_fields_picture", "import_id", "picture", unique=True),
)
# The files that a researcher chose together, and what was read from them. A job of kind "import" does the reading; its
# `revision_id` is the import. `revised` counts what was asked for (the first reading, more files, another way to read): a
# reading that ends finds there whether more was asked meanwhile. `listed` counts the changes of the list of files, `version`
# those of the plan and of the pictures that are used: whoever changes one of these says which one it has seen.
imports = Table(
    "imports",
    meta,
    Column("id", String, primary_key=True),
    Column("workspace_id", String, nullable=False, index=True),
    Column("client_import_id", String, nullable=False),
    Column("fingerprint", String, nullable=False),
    Column("created", Float, nullable=False),
    Column("files", JSON, nullable=False),
    Column("plan", JSON),
    Column("choices", JSON, nullable=False),
    Column("receiving", Boolean, default=True, nullable=False),
    Column("revised", Integer, default=0, nullable=False),
    Column("listed", Integer, default=0, nullable=False),
    Column("version", Integer, default=0, nullable=False),
    Column("progress", JSON, nullable=False),
    Column("found", JSON, nullable=False),
    # What was seen in each set of its files, so that they are not opened again to decide about them.
    Column("seen", JSON, nullable=False),
    # Of the Web service: which object is which of the files, by its place in the list above.
    Column("storage", JSON(none_as_null=True)),
    Index("uq_imports_client_id", "workspace_id", "client_import_id", unique=True),
)
revisions = Table(
    "revisions",
    meta,
    Column("id", String, primary_key=True),
    Column("workspace_id", String, nullable=False, index=True),
    Column("parent_id", String),
    Column("config", JSON, nullable=False),
    Column("state", String, nullable=False),
    Column("reviewed", Boolean, default=False, nullable=False),
    Column("review_record", JSON),
    Column("result_dir", String),
    Column("created", Float, nullable=False),
    # What later steps ask of this result, so that a write transaction opens no file (outcomes.py). None: not finished,
    # or saved before 0015 and not yet read (outcomes.ensure_outcomes).
    Column("outcome", JSON(none_as_null=True)),
)
jobs = Table(
    "jobs",
    meta,
    Column("id", String, primary_key=True),
    Column("workspace_id", String, nullable=False, index=True),
    Column("revision_id", String, nullable=False, index=True),
    Column("kind", String, nullable=False),
    Column("state", String, nullable=False),
    Column("payload", JSON, nullable=False),
    Column("created", Float, nullable=False),
    Column("lease", String),
    Column("lease_until", Float),
    Column("attempts", Integer, default=0, nullable=False),
    Column("error", String),
    Column("result_dir", String),
    # Of the Web service, empty on a PC (cloud/job_queue.py). Written when the job is made: whose it is, the containers it is for (`cpu`,
    # `gpu`), its stage (`gpu`, then `main`), how many images its analysis measures (empty for what works on saved results), how long one
    # run may take (of an import alone: for the others the stage and the images say it), and its place in a workspace run.
    Column("lab_id", String),
    Column("pool", String),
    Column("stage", String),
    Column("images", Integer),
    Column("run_seconds", Integer),
    Column("run_created", Float),
    Column("run_field", Integer),
    Column("run_step", Integer),
    # Written meanwhile: how often it was handed over since a container last started, when it last was, when its container started, the
    # provider's number of the call, the version that ran, and why the job waits for more than its turn.
    Column("dispatches", Integer),
    Column("handed", Float),
    Column("started", Float),
    Column("call_id", String),
    Column("version", String),
    Column("waiting", String),
    Index("ix_jobs_state_created", "state", "created"),
)
attempts = Table(
    "job_attempts",
    meta,
    Column("id", String, primary_key=True),
    Column("workspace_id", String, nullable=False, index=True),
    Column("job_id", String, nullable=False),
    Column("created", Float, nullable=False),
    # Of the Web service, empty on a PC: the files of its result, as `fields.storage`, and the container that made them.
    Column("outputs", JSON(none_as_null=True)),
    Column("worker", JSON(none_as_null=True)),
)
tables = Table(
    "numerical_tables",
    meta,
    Column("id", String, primary_key=True),
    Column("workspace_id", String, nullable=False, index=True),
    Column("metadata", JSON, nullable=False),
    Column("row_count", Integer, nullable=False),
    Column("created", Float, nullable=False),
    Column("storage", JSON(none_as_null=True)),
)
proposal_drafts = Table(
    "proposal_drafts", meta,
    Column("id", String, primary_key=True),
    Column("workspace_id", String, nullable=False, index=True),
    Column("cache_key", String, nullable=False),
    Column("request_id", String, nullable=False),
    Column("state", String, nullable=False),
    Column("created", Float, nullable=False),
    Column("lease_until", Float, nullable=False),
    Column("proposal", JSON),
    Index("uq_proposal_workspace_key", "workspace_id", "cache_key", unique=True),
)
# Model-drafted discussions of one saved comparison, with the result job they discuss (requirements AC-06).
# The researcher's messages to the AI and what came back, per workspace (#284 W2). The text is research data:
# it stays in this database, is never logged, and is shown again without calling the model.
assistant_messages = Table(
    "assistant_messages", meta,
    Column("id", String, primary_key=True),
    Column("workspace_id", String, nullable=False, index=True),
    Column("field_id", String),
    Column("created", Float, nullable=False),
    Column("text", String, nullable=False),
    Column("state", String, nullable=False),
    Column("reply", String),
    Column("applicable", Boolean),
    Column("reasons", JSON),
    Column("stage", String),
    Column("request_id", String),
    Column("draft_id", String),
    Column("effect", String, nullable=False),
)
result_discussions = Table(
    "result_discussions", meta,
    Column("id", String, primary_key=True),
    Column("workspace_id", String, nullable=False, index=True),
    Column("job_id", String, nullable=False, index=True),
    Column("cache_key", String, nullable=False),
    Column("request_id", String, nullable=False),
    Column("state", String, nullable=False),
    Column("created", Float, nullable=False),
    Column("lease_until", Float, nullable=False),
    Column("discussion", JSON),
    Index("uq_result_discussion_workspace_key", "workspace_id", "cache_key", unique=True),
)
# Of the Web service: what its containers cost, one row for each attempt of a stage.
usage_ledger = Table(
    "usage_ledger", meta,
    Column("id", String, primary_key=True),
    Column("month", String, nullable=False, index=True),
    Column("lab_id", String),
    Column("workspace_id", String),
    Column("job_id", String),
    Column("pool", String, nullable=False),
    Column("state", String, nullable=False),
    Column("seconds", Float),
    Column("reserved_usd", Float),
    Column("usd", Float),
    Column("created", Float, nullable=False),
    Column("settled", Float),
)
# Of the Web service: what it does otherwise than usual, such as taking no new analysis, and when something was last done.
service_flags = Table(
    "service_flags", meta,
    Column("key", String, primary_key=True),
    Column("value", JSON, nullable=False),
    Column("reason", String),
    Column("updated", Float, nullable=False),
    Column("updated_by", String),
)
events = Table(
    "events",
    meta,
    Column("id", String, primary_key=True),
    Column("kind", String, nullable=False),
    Column("created", Float, nullable=False),
    Column("data", JSON, nullable=False),
)


def uid():
    return str(uuid.uuid4())


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


# A row that an older version of the Web service registered has no position: it comes last.
FIELD_ORDER = (fields.c.position.asc().nulls_last(), fields.c.id)


def row_order(table):
    """The order of a table's rows: images as they were registered, other rows as they were made. Without one a database
    returns them as it finds them, which changes when a row is written or an index is added."""
    if table is fields:
        return FIELD_ORDER
    return (table.c.created, table.c.id) if "created" in table.c else tuple(table.primary_key)


# The most ids one statement names (SQLite takes 32,766 values in one statement, older builds 999).
IDS_AT_ONCE = 500


def in_pieces(names: Iterable[str]) -> Iterator[list[str]]:
    """Names for one statement after the other."""
    yield from map(list, batched(names, IDS_AT_ONCE))


def next_position(conn, wid) -> int:
    """The position of the next image of the workspace; asked in the transaction that registers it."""
    count, last = conn.execute(select(func.count(), func.max(fields.c.position)).where(fields.c.workspace_id == wid)).one()
    return count if last is None else max(count, last + 1)


FIELD_SNAPSHOT = frozenset({"id", "workspace_id", "metadata", "image_info", "synthetic", "client_upload_id",
                            "upload_fingerprint", "display_name"})


def field_snapshot(row) -> dict:
    """What a revision keeps of an image and what the key of a saved AI answer is made of. These columns stay as they are:
    one more would change configurations, exports and hashes, and a question that was asked before would be charged again."""
    return {name: value for name, value in row.items() if name in FIELD_SNAPSHOT}


def _windows_storage_path(path: PureWindowsPath) -> PureWindowsPath | None:
    """Compare resolved drive/UNC paths without stripping extended semantics."""
    if not path.is_absolute() or ".." in path.parts:
        return None
    drive = path.drive
    extended = drive.startswith("\\\\?\\")
    plain_drive = drive[4:] if extended else drive
    if (len(plain_drive) == 2 and plain_drive[0] in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
            and plain_drive[1] == ":"):
        return path if extended else PureWindowsPath("\\\\?\\" + str(path))
    # Do not reinterpret device paths (\\.\, GLOBALROOT, volume GUIDs) as UNC.
    if extended:
        if not plain_drive.startswith("UNC\\"):
            return None
        share = plain_drive[4:].split("\\")
    else:
        if not drive.startswith("\\\\"):
            return None
        share = drive[2:].split("\\")
    if len(share) != 2 or any(part in {"", ".", "..", "?"} for part in share):
        return None
    return path if extended else PureWindowsPath("\\\\?\\UNC\\" + str(path)[2:])


def _relative_storage_path(target: PurePath, root: PurePath) -> str:
    if isinstance(target, PureWindowsPath) or isinstance(root, PureWindowsPath):
        if not isinstance(target, PureWindowsPath) or not isinstance(root, PureWindowsPath):
            raise ValueError("invalid_storage_path")
        windows_target, windows_root = _windows_storage_path(target), _windows_storage_path(root)
        if windows_target is None or windows_root is None:
            raise ValueError("invalid_storage_path")
        target, root = windows_target, windows_root
    try:
        return target.relative_to(root).as_posix()
    except ValueError:
        raise ValueError("invalid_storage_path") from None


def _is_within_storage(target: PurePath, root: PurePath) -> bool:
    try:
        _relative_storage_path(target, root)
        return True
    except ValueError:
        return False


def recorded_retention_mode(root: Path) -> str | None:
    """Read an existing installation's recorded policy without migrating or writing."""
    database = root / "cytellect.sqlite"
    if not database.is_file():
        return None
    try:
        with contextlib.closing(sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True)) as conn:
            row = conn.execute("SELECT mode FROM retention_policy WHERE id = 1").fetchone()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def run_step(payload):
    """The position of a workspace run's step that a job executes, or None for any other job."""
    step = payload.get("run_step") if isinstance(payload, dict) else None
    return step if isinstance(step, dict) else None


# The connection each Store (by its id) has open in this context: a write transaction's or a read()'s. Every read made
# meanwhile uses it. A second one could wait for the pool while those who hold its connections wait for this lock.
_OPEN: ContextVar[Mapping[int, Connection]] = ContextVar("cytellect_open_connections", default=MappingProxyType({}))
# The Stores whose open connection is a write transaction.
_WRITING: ContextVar[frozenset[int]] = ContextVar("cytellect_writing_stores", default=frozenset())


class _SqliteConnection(sqlite3.Connection):
    """Can end what is still being read. SQLite shows a connection the database as it was for as long as one of its reads is
    not finished, also after a rollback. A loop over a result that is left early (`return`, `break`, `any()`, an error)
    leaves such a read behind until Python happens to clean it up."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._cursors: WeakSet[sqlite3.Cursor] = WeakSet()

    def cursor(self, *args, **kwargs):
        cursor = super().cursor(*args, **kwargs)
        self._cursors.add(cursor)
        return cursor

    def execute(self, *args):
        # sqlite3's own takes a cursor that nobody else gets to see.
        return self.cursor().execute(*args)

    def end_reads(self):
        for cursor in list(self._cursors):
            cursor.close()
        self._cursors.clear()


@contextlib.contextmanager
def _opened(store: "Store", conn: Connection, *, writing: bool) -> Iterator[None]:
    """Registers the open connection of `store` for the block."""
    key = id(store)
    opened = _OPEN.set({**_OPEN.get(), key: conn})
    written = _WRITING.set(_WRITING.get() | {key} if writing else _WRITING.get() - {key})
    try:
        yield
    finally:
        # A generator that is ended in another context than it was started in (a streamed response) cannot take its
        # entry back there; open_connection() does not return a connection that is closed.
        with contextlib.suppress(ValueError):
            _WRITING.reset(written)
        with contextlib.suppress(ValueError):
            _OPEN.reset(opened)


DIRECT_JOBS_WAITING = 10
"""Queued and running jobs a direct request is refused behind (`queue_full`)."""
BUDGET_JOBS_WAITING = 100
"""Direct jobs of a laboratory that the month's budget of the Web service keeps back, behind which the next one is refused."""
# Makes the originals of a workspace smaller in the Web service, which starts it on its own: nobody waits for it or behind it.
ORIGINALS_COMPRESS = "originals-compress"


def direct_jobs_waiting(conn, workspace_id=None):
    """The queued and running jobs a direct request waits behind. A step of a workspace run is not counted: the run
    bounds its queued steps on its own (`workspace_runs.run_step_limits`), and the claim keeps a slot for direct requests, so
    a run never refuses a correction, a statistic or a figure (#317 A1). Where the workspace is that of a laboratory (in the
    Web service), only the jobs of this laboratory count: the work of one refuses nothing to another. An import is not
    counted either: it is read beside the analyses. Nor is a job that the month's budget keeps back (direct_refusal)."""
    live = and_(jobs.c.state.in_(["queued", "running"]), jobs.c.kind != "import", func.coalesce(jobs.c.waiting, "") != "budget")
    lab = conn.execute(select(workspaces.c.lab_id).where(workspaces.c.id == workspace_id)).scalar()
    if lab is not None:
        return conn.execute(select(func.count()).where(
            live, jobs.c.lab_id == lab, jobs.c.run_created.is_(None), jobs.c.kind != ORIGINALS_COMPRESS)).scalar_one()
    return sum(1 for (payload,) in conn.execute(select(jobs.c.payload).where(live)).all() if run_step(payload) is None)


def direct_refusal(conn, workspace_id) -> str | None:
    """Why a direct request is refused now, or None. The jobs that the budget keeps back (cloud/job_queue.py) wait until it is larger
    or the month is over: they have a limit of their own, and a refusal that says so."""
    if direct_jobs_waiting(conn, workspace_id) >= DIRECT_JOBS_WAITING:
        return "queue_full"
    lab = select(workspaces.c.lab_id).where(workspaces.c.id == workspace_id).scalar_subquery()
    held = conn.execute(select(func.count()).where(
        jobs.c.state == "queued", jobs.c.waiting == "budget", jobs.c.lab_id.is_not_distinct_from(lab), jobs.c.run_created.is_(None),
        jobs.c.kind != ORIGINALS_COMPRESS)).scalar_one()
    return "service_budget_exhausted" if held >= BUDGET_JOBS_WAITING else None


def add_job(conn, settings, workspace_id, revision_id, kind, payload, config=None, *, finished=None, workspace=None, together=None):
    """Makes a job: nothing else does. An analysis comes with the `config` of its revision. `finished`: the `id`, the `lease` and the
    `result_dir` of one that a request has done itself (region_corrections.py), so that no worker gets it. The Web service finds out here, once,
    what its queue has to know of the job. `workspace`: its row, where the caller has read it in this transaction. `together`: the list to
    which the row is added, where the caller saves those of many jobs at once."""
    job = {"id": uid(), "workspace_id": workspace_id, "revision_id": revision_id, "kind": kind, "state": "queued", "payload": payload,
           "created": time.time(), "attempts": 0}
    if settings.runtime == "cloud":
        from .cloud.job_queue import facts

        job |= facts(conn, workspace_id, kind, payload, config, revision_id, workspace)
        if finished is None and job["pool"] == "gpu" and not settings.gpu_containers:
            from fastapi import HTTPException

            raise HTTPException(409, "gpu_detection_unavailable")
    if finished is not None:
        job |= {**finished, "state": "succeeded", "lease_until": 0, "attempts": 1}
    if together is None:
        save_jobs(conn, [job])
    else:
        together.append(job)
    return job["id"]


def save_jobs(conn, made):
    """Those that add_job has put `together`."""
    conn.execute(jobs.insert(), made)


def statistics_under_way(conn, revision_id, payload) -> str | None:
    """The job that already calculates exactly this and has not ended. In the Web service it can wait for days, and each opening of
    the statistics asks again: they all get the one."""
    def asked(value):
        return {**value, "_source_review": {**value["_source_review"], "confirmed_at": None}} if "_source_review" in value else value

    for jid, waiting in conn.execute(select(jobs.c.id, jobs.c.payload).where(
            jobs.c.revision_id == revision_id, jobs.c.kind == "statistics", jobs.c.state.in_(["queued", "running"])).order_by(*row_order(jobs))):
        if asked(waiting) == asked(payload):
            return jid
    return None


def rows_by_id(conn, table, ids, *columns) -> dict[str, dict]:
    """The rows of `table` with these ids, by id and in the order of `ids`: all columns, or only the ones given (and the
    id)."""
    wanted, found = list(dict.fromkeys(ids)), {}
    chosen = select(table) if not columns else select(table.c.id, *columns)
    for some in in_pieces(wanted):
        for row in conn.execute(chosen.where(table.c.id.in_(some))).mappings():
            found[row["id"]] = dict(row)
    return {key: found[key] for key in wanted if key in found}


def migrations():
    """The configuration of the one chain of migrations; `attributes["connection"]` takes the connection to run on."""
    from alembic.config import Config

    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    return config


def schema_head() -> str:
    """The number of the newest migration this version knows."""
    from alembic.script import ScriptDirectory

    head = ScriptDirectory.from_config(migrations()).get_current_head()
    assert head is not None
    return head


class CommitUnanswered(RuntimeError):
    """The database ended the connection before it answered COMMIT (PostgreSQL). The rows may be saved, so the files that were
    written for them stay: files without a row take space, a row without its files is a lost image."""


class Store:
    def __init__(self, root: Path, *, workspace_retention_mode: str = "ttl", database_url: str = ""):
        if workspace_retention_mode not in {"ttl", "manual"}:
            raise ValueError("workspace_retention_mode_invalid")
        self.workspace_retention_mode = workspace_retention_mode
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.files: Files = LocalFiles(self)
        # How long each write transaction waited for the lock, in seconds, whether it got it or not.
        self.on_lock_wait: Callable[[float], None] = lambda seconds: None
        self._postgres = bool(database_url)
        if database_url:
            from .cloud import postgres

            # Nothing is asked of the database yet, so that the API starts while it is stopped. `cytellect cloud migrate`
            # prepares it and records the retention policy.
            self.engine = postgres.connect(database_url)
            self._begin_write, self._begin_read, self._now = postgres.BEGIN_WRITE, postgres.BEGIN_READ, postgres.NOW
            self._busy: Callable[[], contextlib.AbstractContextManager[None]] = postgres.busy
            self._commit: Callable[[], contextlib.AbstractContextManager[None]] = postgres.commit
            self._other_policy: Callable[[], Exception] = postgres.other_policy
            self._policy_recorded = True
            return
        self._begin_write, self._begin_read, self._now = "BEGIN IMMEDIATE", "BEGIN", ""
        self._busy = self._commit = contextlib.nullcontext
        self._other_policy = lambda: ValueError("workspace_retention_manual_to_ttl_forbidden")
        # A permanent, empty marker prevents a later TTL launch from deleting
        # workspaces with dormant historical deadlines. Never auto-remove it.
        marker = self.root / ".manual-workspace-retention"
        if workspace_retention_mode == "manual":
            if marker.is_symlink() or (marker.exists() and not marker.is_file()):
                raise ValueError("workspace_retention_marker_invalid")
            try:
                fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                pass
            else:
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            if os.name == "posix":
                directory_fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
        self.assert_retention_mode()
        self.engine = create_engine(
            "sqlite:///" + (self.root / "cytellect.sqlite").as_posix(),
            connect_args={"check_same_thread": False, "timeout": 30, "factory": _SqliteConnection},
        )

        @event.listens_for(self.engine, "checkin")
        def end_reads(dbapi, record):
            # Whoever takes the connection next has to see what was saved meanwhile. None: it was given up.
            if dbapi is not None:
                try:
                    dbapi.end_reads()
                except (sqlite3.Error, RuntimeError):
                    # Somebody still reads there: nobody else gets this connection, and the pool opens another.
                    record.invalidate()

        @event.listens_for(self.engine, "connect")
        def pragma(dbapi, _):
            dbapi.execute("PRAGMA journal_mode=WAL")
            dbapi.execute("PRAGMA foreign_keys=ON")
            dbapi.execute("PRAGMA busy_timeout=30000")

        from alembic import command

        migration = migrations()
        with self.transaction() as conn:
            migration.attributes["connection"] = conn
            command.upgrade(migration, "head")
        self._activate_retention_mode()

    @classmethod
    def open(cls, settings) -> "Store":
        """The database that the settings name."""
        return cls(settings.data_dir, workspace_retention_mode=settings.workspace_retention_mode,
                   database_url=settings.database_url)

    def _activate_retention_mode(self):
        now = time.time()
        with self.transaction() as conn:
            recorded = conn.execute(select(retention_policy.c.mode).where(retention_policy.c.id == 1)).scalar()
            if recorded == "manual" and self.workspace_retention_mode == "ttl":
                raise ValueError("workspace_retention_manual_to_ttl_forbidden")
            if recorded is None and self.workspace_retention_mode == "manual":
                # A deadline that already passed under TTL stays expired: switching to
                # manual retention never revives it, and cleanup removes its files.
                conn.execute(update(workspaces)
                             .where(workspaces.c.deleted.is_(False), workspaces.c.expires <= now)
                             .values(deleted=True))
                conn.execute(retention_policy.insert().values(id=1, mode="manual", activated=now))
        self._policy_recorded = True

    def assert_retention_mode(self):
        if self._postgres:
            return  # The policy is recorded in the database alone (transaction()).
        marker = self.root / ".manual-workspace-retention"
        if marker.is_symlink() or (marker.exists() and not marker.is_file()):
            raise ValueError("workspace_retention_marker_invalid")
        if self.workspace_retention_mode == "ttl" and marker.exists():
            raise ValueError("workspace_retention_manual_to_ttl_forbidden")

    def workspace_expired_filter(self, now):
        self.assert_retention_mode()
        return workspaces.c.expires <= now if self.workspace_retention_mode == "ttl" else false()

    def workspace_is_live(self, record, now=None):
        self.assert_retention_mode()
        return bool(record and not record["deleted"] and (
            self.workspace_retention_mode == "manual"
            or record["expires"] > (time.time() if now is None else now)))

    def workspace_view(self, record):
        self.assert_retention_mode()
        return {**dict(record), "expires": None if self.workspace_retention_mode == "manual" else record["expires"]}

    def last_used(self, owner: str, retention_seconds: float) -> dict[str, float]:
        """When each workspace of `owner` was last worked in, in one statement and from what is saved already: the newest of its
        images, runs, results and AI answers, and where a workspace expires, the change that moved its end (`touch`), which is
        also a saved setting. Until `workspaces.updated` is written with every change (cloud migration plan, unit K16-1),
        nothing tells when a setting was saved in a workspace that is kept."""
        moments = [imports.c.created, jobs.c.created, revisions.c.created, workspace_analysis_runs.c.updated,
                   assistant_messages.c.created, proposal_drafts.c.created, result_discussions.c.created]
        columns: list[Any] = [workspaces.c.id, workspaces.c.expires - retention_seconds, workspaces.c.created, workspaces.c.updated, *(
            select(func.max(moment)).where(moment.table.c.workspace_id == workspaces.c.id).scalar_subquery() for moment in moments)]
        with self._statement() as conn:
            rows: Any = conn.execute(select(*columns).where(workspaces.c.owner == owner)).all()
        used, now = {}, time.time()
        for wid, touched, *others in rows:
            known = [moment for moment in others if moment is not None]
            # A period of keeping that was made shorter meanwhile would put a change into the future.
            used[wid] = max([*known, touched] if self.workspace_retention_mode == "ttl" and touched <= now else known)
        return used

    def open_connection(self) -> Connection | None:
        """The connection of the transaction or read() open in this context, or None."""
        conn = _OPEN.get().get(id(self))
        # A task started inside a block keeps its copy of the context after the block, and a later Store can have the
        # same id: neither may use a connection that is closed or another Store's.
        return conn if conn is not None and conn.engine is self.engine and not conn.closed else None

    def writing(self) -> bool:
        """Whether a write transaction of this Store is open in this context."""
        return id(self) in _WRITING.get() and self.open_connection() is not None

    def _connection(self) -> Connection:
        with self._busy():
            return self.engine.connect()

    @contextlib.contextmanager
    def transaction(self) -> Iterator[Connection]:
        """The write transaction: short, and database only. The whole service waits for it, so nothing in it opens a
        stored file, calls the network, starts a thread or opens another transaction (docs/architecture.md)."""
        if self.open_connection() is not None:
            raise RuntimeError("nested_store_transaction")
        with self._connection() as conn:
            asked = time.perf_counter()
            try:
                with self._busy():
                    conn.exec_driver_sql(self._begin_write)
            finally:
                self.on_lock_wait(time.perf_counter() - asked)
            with _opened(self, conn, writing=True):
                self.assert_retention_mode()
                # With SQLite a `manual` process need not ask: its start has recorded `manual`, or found it there.
                if getattr(self, "_policy_recorded", False) and (self._postgres or self.workspace_retention_mode == "ttl"):
                    recorded = conn.execute(select(retention_policy.c.mode).where(retention_policy.c.id == 1)).scalar()
                    if recorded not in (None, self.workspace_retention_mode):
                        raise self._other_policy()
                try:
                    yield conn
                    with self._commit():
                        conn.commit()
                except BaseException:
                    conn.rollback()
                    raise

    @contextlib.contextmanager
    def read(self) -> Iterator[Connection]:
        """Several reads of one state of the database, without the write lock. Inside a transaction or another read()
        it is that one's connection, so a transaction also sees what it has written itself."""
        current = self.open_connection()
        if current is not None:
            yield current
            return
        with self._connection() as conn:
            conn.exec_driver_sql(self._begin_read)
            with _opened(self, conn, writing=False):
                try:
                    yield conn
                finally:
                    conn.rollback()

    @contextlib.contextmanager
    def _statement(self) -> Iterator[Connection]:
        """A connection for one statement: the open one, or its own."""
        current = self.open_connection()
        if current is not None:
            yield current
            return
        with self._connection() as conn:
            yield conn

    def one(self, table, **filters):
        with self._statement() as conn:
            return conn.execute(select(table).filter_by(**filters)).mappings().first()

    def field(self, fid):
        """A field by its id, also one that a later reading of its files took the place of."""
        return self.one(fields, id=fid) or self.one(replaced_fields, id=fid)

    def rows(self, table, **filters):
        with self._statement() as conn:
            return list(conn.execute(select(table).filter_by(**filters).order_by(*row_order(table))).mappings())

    def now(self, conn: Connection) -> float:
        """The time that leases are given and compared with: the database's, where several machines share one."""
        return conn.exec_driver_sql(self._now).scalar_one() if self._now else time.time()

    def invite(self, ttl=86400):
        token = secrets.token_urlsafe(32)
        with self.transaction() as c:
            c.execute(
                invitations.insert().values(digest=digest(token), expires=time.time() + ttl, used=False)
            )
        return token

    def claim(self, capacity=1, run_steps: bool | Callable[[str], bool] = True):
        """Lease the next queued job when fewer than `capacity` jobs are live across all worker processes.

        Order (#317 A1, A2): a job that is not a step of a workspace run (statistics, figures, a correction, a single
        field) comes first, in creation order, so it does not wait behind a batch. Run steps follow by run, then by the
        field's position and the step's position in the run, so one field's nuclei, nucleoli and nucleoplasm finish
        before the next field starts. With three or more slots, run steps leave one slot for other jobs.
        `run_steps=False` leaves run steps to other slots (a slot whose engine is cold while another one warms up); a
        function of a workspace id takes only the run steps of the workspaces it accepts (a slot whose engine is warm
        for one workspace and cold for the others).
        """
        with self.transaction() as c:
            now = self.now(c)
            self._recover_leases(c, now)
            # At most `capacity` live scientific tasks across multiple accidental worker processes. The reading of an
            # import runs beside them (claim_import).
            live = c.execute(
                select(jobs.c.payload).where(jobs.c.lease_until > now, jobs.c.state.in_(["running", "cancelled"]),
                                             jobs.c.kind != "import")
            ).all()
            if len(live) >= capacity:
                return None
            run_slots = capacity - 1 if capacity >= 3 else capacity
            steps_full = sum(1 for (payload,) in live if run_step(payload)) >= run_slots
            queued = (
                c.execute(
                    select(jobs)
                    .join(workspaces, jobs.c.workspace_id == workspaces.c.id)
                    .where(
                        jobs.c.state == "queued", workspaces.c.deleted.is_(False), ~self.workspace_expired_filter(now),
                        jobs.c.kind != "import"
                    )
                    .order_by(jobs.c.created)
                )
                .mappings()
                .all()
            )
            accepts = run_steps if callable(run_steps) else (lambda _: run_steps)
            candidates = [job for job in queued
                          if not (run_step(job["payload"]) and (steps_full or not accepts(job["workspace_id"])))]
            if not candidates:
                return None

            def order(job):
                step = run_step(job["payload"])
                if step is None:
                    return (0, job["created"], 0, 0)
                return (1, step["created"], step["field"], step["step"])

            job = min(candidates, key=order)
            lease = uid()
            c.execute(
                update(jobs)
                .where(jobs.c.id == job["id"])
                .values(state="running", lease=lease, lease_until=now + 60, attempts=job["attempts"] + 1)
            )
            if job["kind"] == "analysis":
                c.execute(
                    update(revisions).where(revisions.c.id == job["revision_id"]).values(state="running")
                )
            return {**dict(job), "lease": lease, "attempts": job["attempts"] + 1}

    def claim_import(self):
        """Lease the next import: its files are read beside the analyses, so that neither waits for the other. In one
        workspace one at a time, because the colours of a new field are named by those of the fields before it."""
        with self._statement() as c:
            waiting = (jobs.c.state == "queued") | (jobs.c.state == "running") & (jobs.c.lease_until < self.now(c))
            if c.execute(select(jobs.c.id).where(jobs.c.kind == "import", waiting).limit(1)).first() is None:
                return None  # asked often, so that a researcher does not wait: no lock is taken for nothing
        with self.transaction() as c:
            now = self.now(c)
            self._recover_leases(c, now)
            busy = select(jobs.c.workspace_id).where(jobs.c.kind == "import", jobs.c.lease_until > now)
            job = (
                c.execute(
                    select(jobs)
                    .join(workspaces, jobs.c.workspace_id == workspaces.c.id)
                    .where(jobs.c.kind == "import", jobs.c.state == "queued", workspaces.c.deleted.is_(False),
                           ~self.workspace_expired_filter(now), jobs.c.workspace_id.not_in(busy))
                    .order_by(jobs.c.created)
                )
                .mappings()
                .first()
            )
            if job is None:
                return None
            lease = uid()
            c.execute(update(jobs).where(jobs.c.id == job["id"])
                      .values(state="running", lease=lease, lease_until=now + 60, attempts=job["attempts"] + 1))
            return {**dict(job), "lease": lease, "attempts": job["attempts"] + 1}

    @staticmethod
    def _recover_leases(c, now):
        """Queue again, or fail, the jobs whose worker went away. An import goes on from the fields that it has, so it may
        be started more often."""
        for job in c.execute(select(jobs).where(jobs.c.state == "running", jobs.c.lease_until < now)).mappings().all():
            state = "queued" if job["attempts"] < (10 if job["kind"] == "import" else 2) else "failed"
            c.execute(
                update(jobs)
                .where(jobs.c.id == job["id"])
                .values(
                    state=state, lease=None, error="worker_interrupted" if state == "failed" else None
                )
            )
            if state == "failed" and job["kind"] == "analysis":
                c.execute(
                    update(revisions).where(revisions.c.id == job["revision_id"]).values(state="failed")
                )

    # A request older than this is dropped: the researcher has had time to start the run, which warms the engine.
    ENGINE_WARM_REQUEST_SECONDS = 120

    def request_engine_warm(self, workspace_id, now=None):
        """Record that the screen asks to start the workspace's analysis engine ahead of a run (#317, SP-10)."""
        with self.transaction() as c:
            c.execute(update(workspaces).where(workspaces.c.id == workspace_id)
                      .values(engine_warm_requested=time.time() if now is None else now))

    def take_engine_warm_request(self, now=None, wanted=None):
        """The workspace of the newest fresh warm request that the caller takes, whose request is cleared, or None.

        One transaction (BEGIN IMMEDIATE) reads and clears, so one slot takes each request once. Stale requests and
        those of deleted or expired workspaces are cleared without being taken. `wanted(workspace_id)` is asked for
        each fresh request, newest first: True takes it, False leaves it for another slot and goes on with the next,
        None clears it without taking it (no slot needs to act on it). It runs inside the transaction, so it must only
        read memory. Without `wanted` the newest fresh request is taken. Fresh requests that are not reached stay for
        the next idle slot.
        """
        now = time.time() if now is None else now
        with self.transaction() as c:
            pending = (
                c.execute(select(workspaces).where(workspaces.c.engine_warm_requested.is_not(None))
                          .order_by(workspaces.c.engine_warm_requested.desc()))
                .mappings()
                .all()
            )
            taken, cleared = None, []
            for record in pending:
                fresh = (now - record["engine_warm_requested"] <= self.ENGINE_WARM_REQUEST_SECONDS
                         and self.workspace_is_live(record, now))
                if not fresh:
                    cleared.append(record["id"])
                    continue
                if taken is not None:
                    continue
                answer = True if wanted is None else wanted(record["id"])
                if answer is True:
                    taken = record["id"]
                if answer is not False:
                    cleared.append(record["id"])
            if cleared:
                c.execute(update(workspaces).where(workspaces.c.id.in_(cleared)).values(engine_warm_requested=None))
            return taken

    def heartbeat(self, job):
        with self.transaction() as c:
            workspace = (
                c.execute(select(workspaces).where(workspaces.c.id == job["workspace_id"])).mappings().first()
            )
            if not self.workspace_is_live(workspace):
                return False
            now = self.now(c)
            result = c.execute(
                update(jobs)
                .where(
                    jobs.c.id == job["id"],
                    jobs.c.lease == job["lease"],
                    jobs.c.state == "running",
                    jobs.c.lease_until > now,
                )
                .values(lease_until=now + 60)
            )
            return result.rowcount == 1

    def finish(self, job, result_dir=None, error=None, outcome=None):
        """Publish one attempt, once and only while its lease is live. `outcome` (outcomes.attempt_outcome) is kept with
        the revision of an analysis, together with its success and never without it."""
        with self.transaction() as c:
            return self.finish_in(c, job, result_dir, error, outcome)

    def finish_in(self, c, job, result_dir=None, error=None, outcome=None, now=None):
        """finish() in a write transaction that is open, for a caller that writes more in it. `now` is the time its lease is
        compared with, where the caller has read it."""
        state = "failed" if error else "succeeded"
        workspace = (
            c.execute(select(workspaces).where(workspaces.c.id == job["workspace_id"])).mappings().first()
        )
        if not self.workspace_is_live(workspace):
            return False
        # Adoption and successful publication share this SQLite write lock.
        # An already completed artifact stays immutable; only the running
        # attempt is rejected when another tab changed its selected inputs.
        if not error and job["kind"] == "statistics" and job["payload"].get("mode") in ("region-experimental-unit", "region-association"):
            from .workspace_selection import same_sources, selection_at

            source = c.execute(select(revisions).where(revisions.c.id == job["revision_id"])).mappings().first()
            if source and source["config"].get("workspace_selection") and not same_sources(source["config"], selection_at(c, job["workspace_id"])):
                state, error, result_dir = "failed", "workspace_selection_changed", None
        result = c.execute(
            update(jobs)
            .where(
                jobs.c.id == job["id"],
                jobs.c.lease == job["lease"],
                jobs.c.state == "running",
                jobs.c.lease_until > (self.now(c) if now is None else now),
            )
            .values(state=state, result_dir=result_dir, error=error)
        )
        if result.rowcount != 1:
            return False
        if job["kind"] == "analysis":
            c.execute(
                update(revisions)
                .where(revisions.c.id == job["revision_id"])
                .values(state=state, result_dir=result_dir, outcome=outcome if state == "succeeded" else None)
            )
            edit = job["payload"].get("adopt")
            if edit and not error and edit["field_id"] not in (outcome or {}).get("failures", {}):
                from .workspace_selection import adopt_edit

                if adopt_edit(c, job["workspace_id"], edit, job["revision_id"]):
                    c.execute(update(jobs).where(jobs.c.id == job["id"]).values(payload={**job["payload"], "adopt": {**edit, "kept": True}}))
        c.execute(
            events.insert().values(
                id=uid(),
                kind="job_finished",
                created=time.time(),
                data={"kind": job["kind"], "state": state, "attempt": job["attempts"]},
            )
        )
        return True

    def safe_path(self, *parts):
        target = self.root.joinpath(*parts).resolve()
        # Windows realpath may retain \\?\ if a missing parent appears between
        # lookups. Compare both resolved paths in one namespace, but keep the
        # resolved I/O path (including junction resolution) unchanged.
        if not _is_within_storage(target, self.root):
            raise ValueError("invalid_storage_path")
        return target

    def relative_path(self, path: Path) -> str:
        """Return a checked POSIX artifact name without altering its I/O path."""
        return _relative_storage_path(path.resolve(), self.root)
