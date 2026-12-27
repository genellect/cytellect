"""Test helper: a workspace of a PC as the Web service has it, with its files in object storage (fake_s3.py).

`moved(pc, folder, storage)` copies the rows of a Store into a new one and puts every file where the Web service keeps it: packed,
under the name that cytellect_api/cloud/objects.py gives it, and recorded in the row. What the Web service makes again is left out.
"""

from cytellect_api.cloud.compression import pack
from cytellect_api.cloud.files import CloudFiles
from cytellect_api.cloud.objects import Objects, field_key, import_key, run_key, table_key
from cytellect_api.config import Settings
from cytellect_api.db import (
    Store,
    attempts,
    fields,
    imports,
    jobs,
    replaced_fields,
    revisions,
    sessions,
    tables,
    uid,
    workspaces,
)
from cytellect_api.imports import import_file
from cytellect_api.stored_arrays import READER, kept_files


def moved(pc, folder, storage, *, lab=None, cache_bytes=256 * 1024**2):
    """The new Store, whose window is CloudFiles. `result_dir` names the results where they are now."""
    lab = lab or uid()
    store, objects, folder_of = Store(folder), Objects.open(Settings(folder, **storage.settings)), pc.root

    def sent(key, path):
        packed = folder / "packed"
        record = pack(path, packed)
        objects.put(key, packed)
        packed.unlink()
        return {"key": key, **record}

    rows = {table: [dict(row) for row in pc.rows(table)] for table in (workspaces, fields, replaced_fields, imports, tables, attempts, jobs, revisions, sessions)}
    for row in rows[workspaces]:
        row["lab_id"] = lab
    for row in rows[imports]:
        row["storage"] = {str(number): sent(import_key(lab, row["workspace_id"], row["id"], uid(), number), import_file(pc, row, number))
                          for number, chosen in enumerate(row["files"]) if chosen["bytes"]}
    for row in (*rows[fields], *rows[replaced_fields]):
        home, attempt = folder_of / "workspaces" / row["workspace_id"] / "fields" / row["id"], uid()
        read = {} if row["image_info"].get("reading") else {"reader": READER}
        row["storage"] = {name: {**sent(field_key(lab, row["workspace_id"], row["id"], attempt, called), home / name), **read}
                          for name, called in kept_files(row["image_info"]).items()}
    for row in rows[tables]:
        home = folder_of / "workspaces" / row["workspace_id"] / "tables" / row["id"]
        row["storage"] = {path.name: sent(table_key(lab, row["workspace_id"], row["id"], path.name), path) for path in sorted(home.iterdir())}
    for row in rows[attempts]:
        home = folder_of / "runs" / row["id"] / "output"
        names = sorted(path.relative_to(home).as_posix() for path in home.rglob("*") if path.is_file())
        row["outputs"] = {name: sent(run_key(lab, row["workspace_id"], row["id"], number), home / name) for number, name in enumerate(names)}
    for row in (*rows[jobs], *rows[revisions]):
        if row["result_dir"]:
            row["result_dir"] = f"labs/{lab}/{row['workspace_id']}/runs/{row['result_dir'].split('/')[1]}"
    with store.transaction() as conn:
        for table, found in rows.items():
            for row in found:
                conn.execute(table.insert().values(**row))
    store.files = CloudFiles(store, objects, cache_bytes)
    return store
