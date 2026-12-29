"""The files of a result in the Web service: which of them are kept, what their objects are called, and for how long
(docs/drafts/cloud-migration/contracts.md, section 6.6). A PC keeps the whole folder of an attempt.

A result is published in this order, by the API (CloudFiles.publish_run) as by the containers. Its files are packed (packed_files),
the objects that they will be are written into the row of the attempt (declare), they are sent, and the storage is asked whether all
of them are there (missing). Only then is the job finished, in one transaction, which names the attempt. Nobody sees anything of a
result before that. What stops earlier leaves objects that no result names.
"""

import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from stat import S_ISREG
from typing import Any

from cytellect_analysis.saved_files import statistics_files
from sqlalchemy import Connection, select, update

from ..db import Store, attempts, jobs, workspaces
from ..storage import read_json
from .compression import pack, unpacked
from .objects import Objects, run_key

# An experiment has as many images as there is room for, and a comparison takes over the outlines of all of them. So many files can
# be named in one request of a container, and their addresses in one answer (contracts.md, section 6.4).
MOST_FILES = 40_000
LARGEST_BODY = 8 * 1024**2  # of a request of a container (worker_routes.py)
MOST_BYTES = 512 * 1024**2  # of all files of a result as they are kept, without its ZIPs
LARGEST_ZIP = 4 * 1024**3
# An export can be made again at any time, and it may hold the originals once more. It can be saved for so many days after it was made.
# A day later its objects are deleted: whoever began to read it in time can end.
EXPORT_KINDS = ("export", "publication-package")
EXPORT_DAYS = 14

NAME = r"[A-Za-z0-9_-]{1,80}"  # the id of an image or of a colour
TABLE = r"[a-z0-9-]+\.(csv|svg|pdf|png|md|json|npz)"  # a table or a figure, what it was made of, and its texts


@dataclass(frozen=True)
class Kind:
    """The files that a kind of job leaves in its folder, by their names in it."""
    kept: str  # what a later step reads
    left_out: str = ""  # what only the job itself reads, or what is in a ZIP as well
    needed: tuple[str, ...] = ("result.json",)  # without which it is no result


# Whoever adds a file decides here which of the two it is. With a file that is neither, the job fails (kept_files): dropped without a
# word, it would be missing in the Web service alone.
FIGURES = Kind(rf"{TABLE}|figure\.zip|alternatives/[0-9]+/((revision|measurements|provenance)\.json|masks/{NAME}/labels\.npz)")
KINDS = {
    "analysis": Kind(
        rf"(measurements|provenance)\.json|{NAME}/(labels\.npy|masks\.npz|compartment-summary\.json|background-{NAME}\.npy"
        r"|engine/cellpose-((raw|anchor|signal-support)-labels\.npy|receipt\.json))",
        rf"{NAME}/engine/.+", ("measurements.json", "provenance.json")),
    "statistics": FIGURES,
    "figure-render": FIGURES,
    "table-statistics": Kind(rf"{FIGURES.kept}|analysis\.zip", r"bundle/.+", ("result.json", "analysis.zip")),
    "export": Kind(r"result\.json|methods\.md|analysis\.zip", r"bundle/.+", ("result.json", "methods.md", "analysis.zip")),
    "publication-package": Kind(
        r"result\.json|publication\.zip|publication-archive\.json", r"(figure-result|manifest)\.json|README\.md|replay-figure\.py",
        ("result.json", "publication.zip", "publication-archive.json")),
}


# What the detection on a GPU leaves for the stage after it: the answers, and the codes of the images that it failed for. There may be none.
ANSWERS = Kind(r"gpu/[0-9a-f]{64}\.(npz|json)", needed=())


def _kind(kind: str, stage: str | None) -> Kind | None:
    if stage == "gpu":
        return ANSWERS if kind == "analysis" else None
    return KINDS.get(kind) if stage in (None, "main") else None


def allowed(kind: str, stage: str | None, path: str) -> bool:
    """Whether a file of this name is kept of such a job."""
    known = _kind(kind, stage)
    return known is not None and re.fullmatch(known.kept, path) is not None


def is_zip(path: str) -> bool:
    """A ZIP is kept as it is: it is packed already, and a browser takes it from the storage."""
    return path.endswith(".zip")


def _named(kind: str, output: Path) -> set[str]:
    """The files that a result itself speaks of: whoever reads the result asks for them."""
    if kind == "analysis":
        detections = {field: record.get("detector") for field, record in read_json(output / "provenance.json").get("fields", {}).items()}
        return {f"{field}/engine/{name}" for field, detection in detections.items() if detection and detection.get("executed_this_attempt")
                for what, name in detection["engine"].items() if what.endswith("_artifact")}
    result = read_json(output / "result.json")
    figure = result.get("figure") or {}
    return {*(result.get("files") or ()), *(figure.get("source_files") or ()), *(figure.get("files") or ()),
            *(f"figure.{form}" for form in figure.get("formats") or ()), *statistics_files(result, [])}


def kept_files(kind: str, stage: str | None, output: Path) -> list[str]:
    """The names of the files in `output` that are kept, once the job has done its work there. ValueError("output_not_allowed") for a
    file of no known kind and for a link; ValueError("output_missing") where one is not there that the result needs."""
    known, found = _kind(kind, stage), []
    if known is None:
        raise ValueError("output_not_allowed")

    def failed(error: OSError) -> None:
        raise error

    for folder, folders, files in os.walk(output, onerror=failed):
        for path in (Path(folder, name) for name in (*files, *folders)):
            if path.is_dir() and not path.is_symlink():
                continue
            name = path.relative_to(output).as_posix()
            if re.fullmatch(known.kept, name) and S_ISREG(path.lstat().st_mode):
                found.append(name)
            elif path.is_symlink() or not re.fullmatch(known.left_out, name):
                raise ValueError("output_not_allowed")
    if not {*known.needed} <= {*found} or known is not ANSWERS and not _named(kind, output) <= {*found}:
        raise ValueError("output_missing")
    return sorted(found)


def packed_files(kind: str, stage: str | None, output: Path, folder: Path) -> dict[str, tuple[Path, dict[str, Any]]]:
    """Of each file that is kept: the file to send, which is written into `folder` where it has to be packed first, and what is recorded
    of it (compression.py). ValueError("output_not_allowed") as soon as there is more than may be kept."""
    ready: dict[str, tuple[Path, dict[str, Any]]] = {}
    room = MOST_BYTES
    for number, name in enumerate(kept_files(kind, stage, output)):
        source, target = output / name, folder / str(number)
        if is_zip(name):
            if source.stat().st_size > LARGEST_ZIP:
                raise ValueError("output_not_allowed")
            ready[name] = source, unpacked(source)
            continue
        ready[name] = target, pack(source, target)
        room -= target.stat().st_size
        if room < 0:
            raise ValueError("output_not_allowed")
    return ready


def object_headers(path: str) -> dict[str, str]:
    """What the object of a file says of itself. A browser saves a ZIP under the name that stands here: it is one of ours, and says
    nothing of the laboratory or the experiment."""
    if not is_zip(path):
        return {"content-type": "application/octet-stream"}
    return {"content-type": "application/zip", "content-disposition": f'attachment; filename="Cytellect-{path}"'}


def _fits(job: Mapping[str, Any], file: Mapping[str, Any]) -> bool:
    size, stored = file["bytes"], file["stored_bytes"]
    return (allowed(job["kind"], job.get("stage"), file["path"]) and all(type(value) is int and value >= 0 for value in (size, stored))
            and re.fullmatch(r"[0-9a-f]{64}", file["sha256"]) is not None and (not is_zip(file["path"]) or size == stored <= LARGEST_ZIP))


def declare(conn: Connection, store: Store, job: Mapping[str, Any], attempt: str, files: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """In the transaction of `conn`: write down which objects the files of an attempt will be. Returns them in the form of `storage`.
    `files` has the `path`, `bytes`, `sha256` and `stored_bytes` of each. A container may have sent them: nothing else is taken from it.
    Asked again with the same files, as when the answer was lost, this returns the same; ValueError("outputs_changed") with others.
    ValueError("output_not_allowed") or ("output_missing") as kept_files, HTTPException 404 where the workspace was deleted meanwhile."""
    known, names = _kind(job["kind"], job.get("stage")), {file["path"] for file in files}
    if (known is None or not all(_fits(job, file) for file in files) or not len(names) == len(files) <= MOST_FILES
            or sum(file["stored_bytes"] for file in files if not is_zip(file["path"])) > MOST_BYTES):
        raise ValueError("output_not_allowed")
    if not {*known.needed} <= names:
        raise ValueError("output_missing")
    workspace = conn.execute(select(workspaces).where(workspaces.c.id == job["workspace_id"])).mappings().first()
    if workspace is None or not store.workspace_is_live(workspace):
        from fastapi import HTTPException

        raise HTTPException(404, "workspace_not_found")
    this = attempts.c.id == attempt, attempts.c.workspace_id == workspace["id"], attempts.c.job_id == job["id"]
    outputs = {file["path"]: {
        "key": run_key(workspace["lab_id"], workspace["id"], attempt, number, packed=not is_zip(file["path"])),
        "codec": "none" if is_zip(file["path"]) else "cyz", **{what: file[what] for what in ("sha256", "bytes", "stored_bytes")},
    } for number, file in enumerate(sorted(files, key=lambda file: file["path"]))}
    before = conn.execute(select(attempts.c.outputs).where(*this)).one()[0]
    if before is None:
        conn.execute(update(attempts).where(*this).values(outputs=outputs))
    elif before != outputs:
        raise ValueError("outputs_changed")
    return outputs


def missing(objects: Objects, storage: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The names of the files that are not in the storage as they were recorded: not there, or of another size."""
    folders = sorted({entry["key"].rpartition("/")[0] for entry in storage.values()})
    there = {key: size for folder in folders for key, size, _ in objects.list(f"{folder}/")}
    return [name for name, entry in storage.items() if there.get(entry["key"]) != entry["stored_bytes"]]


def is_expired(kind: str, created: float, now: float) -> bool:
    """Whether what an attempt has made can no longer be saved."""
    return kind in EXPORT_KINDS and now - created >= EXPORT_DAYS * 86400


def expire_exports(store: Store, objects: Objects, now: float) -> int:
    """Every night: delete the objects of the exports whose time was over a day ago, and return how many they were. An attempt whose
    objects are gone no longer names any. The others have their turn the next night: ValueError("objects_left")."""
    with store.read() as conn:
        due = conn.execute(select(attempts.c.id, attempts.c.outputs).join(jobs, jobs.c.id == attempts.c.job_id).where(
            jobs.c.kind.in_(EXPORT_KINDS), attempts.c.outputs.is_not(None), attempts.c.created <= now - (EXPORT_DAYS + 1) * 86400,
        ).order_by(attempts.c.created, attempts.c.id)).all()
    keys = {row.id: [entry["key"] for entry in row.outputs.values()] for row in due}
    left = set(objects.delete([key for some in keys.values() for key in some]))
    with store.transaction() as conn:
        for attempt, some in keys.items():
            if left.isdisjoint(some):
                conn.execute(update(attempts).where(attempts.c.id == attempt).values(outputs=None))
    if left:
        raise ValueError("objects_left")
    return sum(map(len, keys.values()))
