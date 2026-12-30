"""Takes a workspace that nobody can open any more out of the files and the database. On a PC the worker calls it within seconds
(cytellect_worker.main, cleanup), in the Web service the maintenance (cloud/maintenance.py)."""

from sqlalchemy import delete, select, update

from .db import (
    assistant_messages,
    attempts,
    fields,
    imports,
    jobs,
    proposal_drafts,
    replaced_fields,
    result_discussions,
    revisions,
    tables,
    waiting_fields,
    workspace_analysis_runs,
    workspace_analysis_specs,
    workspace_channel_assignments,
    workspace_field_links,
    workspace_selections,
    workspaces,
)

# Every table with rows of a workspace, besides `workspaces` itself (purge_workspace).
WORKSPACE_ROWS = (attempts, tables, fields, replaced_fields, waiting_fields, imports, revisions, jobs, proposal_drafts, assistant_messages,
                  result_discussions, workspace_selections, workspace_channel_assignments, workspace_analysis_specs,
                  workspace_analysis_runs, workspace_field_links)


def rows_after_purge(conn) -> set[str]:
    """Purged workspaces that have rows again: a request that had passed its checks before the purge can leave one after it."""
    purged = select(workspaces.c.id).where(workspaces.c.title == "")
    return {wid for table in WORKSPACE_ROWS for wid in conn.execute(
        select(table.c.workspace_id).where(table.c.workspace_id.in_(purged)).distinct()).scalars()}


def purge_workspace(store, wid) -> bool:
    """Remove a deleted or expired workspace: its folders, then its rows. Returns whether it had any folder.

    The files go between two transactions, never inside one. The first closes the workspace, so that no request revives
    it, and reads which folders are its own. The second removes the rows and empties the title: an empty title marks a
    finished purge. A purge that stops in between keeps the title and the rows, and the next cleanup starts it again.
    """
    with store.transaction() as conn:
        now = store.now(conn)
        record = conn.execute(select(workspaces).where(workspaces.c.id == wid)).mappings().first()
        if record is None or store.workspace_is_live(record, now):
            return False
        if conn.execute(select(jobs.c.id).where(jobs.c.workspace_id == wid, jobs.c.lease_until > now)).first():
            return False  # Its worker still writes, and stops at its next heartbeat.
        conn.execute(update(workspaces).where(workspaces.c.id == wid).values(deleted=True))
        results = [value for table in (revisions, jobs) for value in conn.execute(
            select(table.c.result_dir).where(table.c.workspace_id == wid)).scalars() if value]
        runs = set(conn.execute(select(attempts.c.id).where(attempts.c.workspace_id == wid)).scalars())
    deleted = store.files.delete_workspace(wid, sorted(runs), results)
    with store.transaction() as conn:
        if set(conn.execute(select(attempts.c.id).where(attempts.c.workspace_id == wid)).scalars()) - runs:
            return deleted > 0  # An attempt recorded meanwhile: its row is needed to find its folder next time.
        for table in WORKSPACE_ROWS:
            conn.execute(delete(table).where(table.c.workspace_id == wid))
        conn.execute(update(workspaces).where(workspaces.c.id == wid)
                     .values(deleted=True, title="", bytes=0, active_revision=None))
    return deleted > 0
