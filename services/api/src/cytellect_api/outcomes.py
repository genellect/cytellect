"""What later steps ask of a finished analysis, kept with its revision (`revisions.outcome`).

A run's next step, a remeasurement and a reused outline ask which fields were measured, which outlines they have and why
a field failed; the screen asks how many regions a field has, without reading each of them (`field_results.py`). The
report (measurements.json) stays the record of the result; this copy lets a write transaction decide without opening it.
A published result never changes, so the copy is written once, together with the success of its analysis
(`Store.finish`). Exclusions are not copied: a report repeats its revision's `config["exclusions"]`. Neither are the names
of the channels: a statement looks inside this document, which must hold no text of the researcher (docs/architecture.md,
Database access).
"""
import threading
import time
from collections import Counter

from cytellect_analysis.regions import LIMIT_UNKNOWN
from cytellect_analysis.saturation import saturated as reaches_limit
from cytellect_analysis.saved_report import read_report
from sqlalchemy import and_, or_, select, update

from .db import revisions
from .files import StorageError

VERSION = 2  # 2: with `fields`.
# Waits before a report that another program holds for a moment (a virus scanner on Windows) is read again.
READ_AGAIN_SECONDS = (0.2, 0.8)
_UNREADABLE = revisions.c.outcome["unreadable"].as_boolean()
_filling = threading.Lock()
# The outcomes `outcome_with_fields` has read from reports, by revision: those of a thousand fields with three regions each.
COUNTED_KEPT = 3000
_counted: dict[str, dict] = {}
_keeping = threading.Lock()


def analysis_outcome(report) -> dict:
    """The outcome of a report; the only place that makes one."""
    failures: dict[str, str | None] = {}
    for failure in report.get("field_failures", []):
        failures.setdefault(failure.get("field_id"), failure.get("reason"))
    return {"version": VERSION, "measured": list(report.get("field_tables", {})),
            "masks": report.get("field_masks", {}), "failures": failures, "fields": _field_summaries(report)}


def _field_summaries(report) -> dict:
    """Each measured field without its rows: how many regions it has, the channels measured, those with a saturated pixel
    in a region that is not excluded and how many such regions, of how many nobody can know it, and what each channel was measured from."""
    excluded = {(item.get("field_id"), item.get("region_id")) for item in report.get("exclusions", [])}
    summaries = {}
    for fid, table in report.get("field_tables", {}).items():
        regions, channels, saturated, unknown = set(), dict[str, None](), Counter[str](), Counter[str]()
        for row in table.get("rows", []):  # once: the rows of a large field are read from its file
            regions.add(row["region_id"])
            channels[row["channel_id"]] = None
            if (fid, row["region_id"]) in excluded:
                continue
            if (state := reaches_limit(row)) is True:
                saturated[row["channel_id"]] += 1
            elif state is None and row.get("storage_limit_missing_reason") == LIMIT_UNKNOWN:
                unknown[row["channel_id"]] += 1
        summaries[fid] = {"regions": len(regions),
                          "channels": list(channels),
                          "saturated": sorted(saturated),
                          "saturated_regions": dict(sorted(saturated.items())),
                          "saturation_unknown_regions": dict(sorted(unknown.items())),
                          "provenance": [{**source, "channel": {"channel_id": source["channel"]["channel_id"]}}
                                         for source in table.get("channel_provenance", [])]}
    return summaries


def attempt_outcome(job, output) -> dict | None:
    """The outcome of an attempt that is about to be published. None for a job that is not an analysis and for a report
    that is not there or cannot be read now: its result is published as before, and ensure_outcomes reads it later."""
    if job["kind"] != "analysis":
        return None
    try:
        return analysis_outcome(read_report(output / "measurements.json"))
    except Exception:  # Whatever is wrong with the report, a finished analysis does not fail here.
        return None


def outcome_of(store, revision) -> dict | None:
    """The outcome of a finished revision. A result saved before 0015 has none in the database, and one recorded as
    unreadable may be readable by now: their report is read, but never inside a write transaction, which gets what the
    database holds (None where ensure_outcomes was not called before it)."""
    saved = revision["outcome"]
    if store.writing() or (saved is not None and not saved.get("unreadable")):
        return saved
    return _read(store, revision["result_dir"])


def outcome_with_fields(store, revision) -> dict:
    """The outcome with the counts of its fields (`_field_summaries`). One of an earlier version has none: its report is read,
    once as long as the API runs, since the screen asks after each change. Saved it is not: opening an analysis writes nothing
    for it, as a full disk would refuse that. Not called inside a write transaction."""
    saved = revision["outcome"]
    if saved is not None and "fields" in saved and not saved.get("unreadable"):
        return saved
    counted = _counted.get(revision["id"])
    if counted is None:
        counted = _read(store, revision["result_dir"])
        if not counted.get("unreadable"):
            with _keeping:
                while len(_counted) >= COUNTED_KEPT:
                    del _counted[next(iter(_counted))]
                _counted[revision["id"]] = counted
    return counted


def ensure_outcomes(store, workspace_ids, starting=()) -> None:
    """Give the results of these workspaces that have no outcome theirs, before the write transaction that asks for it.
    Each report is read once. One that cannot be read is recorded as unreadable, so that nothing waits for it, but not for
    good: where a run is `starting`, it is looked at once more, since another program may have held it only for a while."""
    if not _missing(store, workspace_ids, starting):
        return
    with _filling:  # One thread reads the reports; the worker's other slots then find nothing missing.
        found = {}
        for row in _missing(store, workspace_ids, starting):
            try:
                outcome = _read(store, row.result_dir, READ_AGAIN_SECONDS if row.outcome is None else ())
            except StorageError:
                continue  # Looked at again the next time.
            if outcome != row.outcome:
                found[row.id] = outcome
        if found:
            with store.transaction() as conn:
                for rid, outcome in found.items():
                    conn.execute(update(revisions).where(
                        revisions.c.id == rid, or_(revisions.c.outcome.is_(None), _UNREADABLE)).values(outcome=outcome))


def _missing(store, workspace_ids, starting):
    again = and_(revisions.c.workspace_id.in_(list(starting)), _UNREADABLE)
    with store.read() as conn:
        return conn.execute(select(revisions.c.id, revisions.c.result_dir, revisions.c.outcome).where(
            revisions.c.workspace_id.in_(list(workspace_ids)), revisions.c.state == "succeeded",
            or_(revisions.c.outcome.is_(None), again))).all()


def _read(store, result_dir, waits=READ_AGAIN_SECONDS) -> dict:
    for wait in (*waits, None):
        try:
            return analysis_outcome(read_report(store.files.get(result_dir, "measurements.json")))
        except FileNotFoundError:
            break
        except StorageError:
            raise  # Nobody can say anything of the result: neither the researcher nor the database is told that it cannot be read.
        except OSError:
            if wait is not None:
                time.sleep(wait)
        except Exception:  # Damaged, or too large to read: the worker goes on without it.
            break
    return {**analysis_outcome({}), "unreadable": True}
