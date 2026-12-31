"""The files that a researcher chose for an import, packed in the place of what the browser sent (docs/drafts/cloud-migration/units-worker.md,
K5-3), and what a laboratory keeps in the storage.

The container that has read an import has these files on its disk. When the import has ended, and its images are on the screen, it packs
them, sends each to an object of its own, compares what the storage then has, and says so here. The database names the new object in the
place of the old one, and only then the old one is deleted. What stops on the way leaves the files as they were sent, which can be read
as well. The next reading of the import packs them then.
"""

import re
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import Connection, select

from ..db import Store, attempts, jobs, meta, service_flags, workspaces
from . import ledger
from .arrivals import entries_of, note
from .objects import import_key
from .outputs import EXPORT_KINDS, missing, object_headers

SWITCH = "originals_compress"
MOST = 100  # files in one request
SHA256 = re.compile(r"[0-9a-f]{64}")
type Entries = dict[int, dict[str, Any]]


def _files(asked: Any, wanted: Mapping[str, type]) -> Sequence[Mapping[str, Any]]:
    """A list of files as a container tells it. ValueError for anything else."""
    if not isinstance(asked, list) or len(asked) > MOST or not all(
            isinstance(one, dict) and all(type(one.get(name)) is kind for name, kind in wanted.items())
            and all(one[name] >= 0 for name, kind in wanted.items() if kind is int) for one in asked):
        raise ValueError("invalid_request_parameters")
    if len({one["number"] for one in asked}) != len(asked):
        raise ValueError("invalid_request_parameters")
    return asked


def _sent(store: Store, conn: Connection, job: Mapping[str, Any], files: Sequence[Mapping[str, Any]]) -> Entries:
    """Of these files those that still are as the browser sent them, and may be exchanged now. None while another container reads the import:
    it has the addresses of the old objects."""
    off = conn.execute(select(service_flags.c.value).where(service_flags.c.key == SWITCH)).scalar() is False
    workspace = conn.execute(select(workspaces).where(workspaces.c.id == job["workspace_id"])).mappings().first()
    now = conn.execute(select(jobs.c.state).where(jobs.c.id == job["id"], jobs.c.lease == job["lease"])).scalar()
    reading = conn.execute(select(jobs.c.id).where(jobs.c.revision_id == job["revision_id"], jobs.c.kind == "import", jobs.c.state == "running")).first()
    if off or now != "succeeded" or reading is not None or workspace is None or not store.workspace_is_live(workspace):
        return {}
    entries = entries_of(conn, job["revision_id"], [one["number"] for one in files])
    return {one["number"]: entry for one in files if (entry := entries.get(one["number"])) is not None
            and entry["codec"] == "none" and entry["sha256"] is not None and entry.get("copy", 0) == one["copy"]}


def _key(job: Mapping[str, Any], number: int) -> str:
    return import_key(job["lab_id"], job["workspace_id"], job["revision_id"], job["lease"], number)


def offered(store: Store, job: Mapping[str, Any], asked: Any) -> dict[str, Any]:
    """Where the container sends the packed files, and where it reads them again."""
    files = _files(asked, {"number": int, "copy": int})
    with store.read() as conn:
        entries = _sent(store, conn, job, files)
    headers, objects = object_headers(""), store.files.objects  # type: ignore[attr-defined]
    return {"files": [{"number": number, "put": objects.url("PUT", _key(job, number), headers=headers),
                       "headers": {"if-none-match": "*", **headers}, "get": objects.url("GET", _key(job, number))} for number in entries]}


def exchanged(store: Store, job: Mapping[str, Any], asked: Any, seconds: float | None) -> dict[str, Any]:
    """The database names the packed files that are there. Said a second time, as when the answer was lost, it changes nothing. `seconds`:
    for which the container has worked by now, in all."""
    files = _files(asked, {"number": int, "copy": int, "bytes": int, "stored_bytes": int, "sha256": str})
    if not all(SHA256.fullmatch(one["sha256"]) for one in files):
        raise ValueError("invalid_request_parameters")
    new = {one["number"]: {"key": _key(job, one["number"]), "codec": "cyz", **{what: one[what] for what in ("sha256", "bytes", "stored_bytes")},
                           **({"copy": one["copy"]} if one["copy"] else {})} for one in files}
    objects = store.files.objects  # type: ignore[attr-defined]
    lacks = {int(number) for number in missing(objects, {str(number): entry for number, entry in new.items()})} if new else set()
    with store.transaction() as conn:  # One writer at a time: a container that begins to read now gets the new addresses, or is seen here.
        ledger.extend(conn, job["lease"], job["stage"], seconds)
        before = _sent(store, conn, job, files)
        old = {number: entry["key"] for number, entry in before.items()
               if number not in lacks and all(entry[what] == new[number][what] for what in ("sha256", "bytes"))}
        if old:
            # What the browser has said that the file holds stays: by it the file is known when it is chosen again (arrivals.py, content_in).
            note(conn, job["revision_id"], {number: new[number] | {what: before[number][what] for what in ("content",) if what in before[number]} for number in old})
        named = {entry["key"] for entry in entries_of(conn, job["revision_id"], new).values()}
    objects.delete_quietly([*old.values(), *(entry["key"] for entry in new.values() if entry["key"] not in named)])
    kept = sorted(number for number, entry in new.items() if entry["key"] in named)
    return {"kept": kept, "exchanged": {"count": len(old), "bytes": sum(new[number]["bytes"] - new[number]["stored_bytes"] for number in old)}}


def stored_bytes(store: Store, workspace: str | None = None) -> int:
    """The bytes of all objects that the rows name, each counted once: of a workspace, or of all. Without the exports, which go after some
    days (outputs.py)."""
    results = select(attempts.c.outputs).join(jobs, jobs.c.lease == attempts.c.id).where(jobs.c.state == "succeeded", jobs.c.kind.not_in(EXPORT_KINDS))
    asked: list[tuple[Any, Any, Any]] = [(table, table.c.storage, select(table.c.storage)) for table in meta.sorted_tables if "storage" in table.c]
    asked.append((attempts, attempts.c.outputs, results))
    found: dict[str, int] = {}
    with store.read() as conn:
        for table, column, rows in asked:
            rows = rows.where(column.is_not(None))
            answer: Any = conn.execute(rows if workspace is None else rows.where(table.c.workspace_id == workspace))
            for files in answer.scalars():
                found |= {entry["key"]: entry["stored_bytes"] for entry in files.values()}
    return sum(found.values())
