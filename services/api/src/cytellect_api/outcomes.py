"""What later steps ask of a finished analysis, kept with its revision (`revisions.outcome`).

A run's next step, a remeasurement and a reused outline ask which fields were measured, which outlines they have and why
a field failed. The report (measurements.json) stays the record of the result; this copy lets a write transaction decide
without opening it. A published result never changes, so the copy is written once, together with the success of its
analysis (`Store.finish`). Exclusions are not copied: a report repeats its revision's `config["exclusions"]`.
"""
import threading
import time

from cytellect_analysis.saved_report import read_report
from sqlalchemy import and_, or_, select, update

from .db import revisions

VERSION = 1
# Waits before a report that another program holds for a moment (a virus scanner on Windows) is read again.
READ_AGAIN_SECONDS = (0.2, 0.8)
_UNREADABLE = revisions.c.outcome["unreadable"].as_boolean()
_filling = threading.Lock()


def analysis_outcome(report) -> dict:
    """The outcome of a report; the only place that makes one."""
    failures: dict[str, str | None] = {}
    for failure in report.get("field_failures", []):
        failures.setdefault(failure.get("field_id"), failure.get("reason"))
    return {"version": VERSION, "measured": list(report.get("field_tables", {})),
            "masks": report.get("field_masks", {}), "failures": failures}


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


def ensure_outcomes(store, workspace_ids, starting=()) -> None:
    """Give the results of these workspaces that have no outcome theirs, before the write transaction that asks for it.
    Each report is read once. One that cannot be read is recorded as unreadable, so that nothing waits for it, but not for
    good: where a run is `starting`, it is looked at once more, since another program may have held it only for a while."""
    if not _missing(store, workspace_ids, starting):
        return
    with _filling:  # One thread reads the reports; the worker's other slots then find nothing missing.
        found = {}
        for row in _missing(store, workspace_ids, starting):
            outcome = _read(store, row.result_dir, READ_AGAIN_SECONDS if row.outcome is None else ())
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
        except OSError:
            if wait is not None:
                time.sleep(wait)
        except Exception:  # Damaged, or too large to read: the worker goes on without it.
            break
    return {**analysis_outcome({}), "unreadable": True}
