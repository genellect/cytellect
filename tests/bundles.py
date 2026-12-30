"""Test helper: the bundle of a job (cytellect_api.cloud.bundle) as a container of the Web service gets it."""

import hashlib
import json
import tempfile
from pathlib import Path

from cytellect_api.cloud.bundle import job_bundle
from cytellect_api.config import Settings
from cytellect_api.db import Store
from cytellect_worker.cloud.bundle_store import BundleStore
from cytellect_worker.cloud.run import _begin


def sources(store, bundle):
    """The files of a bundle as a container gets them, here from the folder of a PC."""
    found = []
    for place, name in bundle.files:
        parts = place.split("/")
        if parts[0] == "workspaces" and parts[2] in ("fields", "tables"):
            path = (store.files.field if parts[2] == "fields" else store.files.table)(parts[1], parts[3], name)
        else:
            path = store.files.get(place, name)
        content = path.read_bytes()
        found.append({"path": f"{place}/{name}", "url": path.as_uri(), "codec": "none", "bytes": len(content),
                      "sha256": hashlib.sha256(content).hexdigest()})
    return found


def work_of(store, job, seconds=600):
    bundle = job_bundle(store, job)
    work = {"job": job["id"], "rows": bundle.rows, "files": sources(store, bundle), "absent_rows": bundle.absent_rows,
            "absent_files": ["/".join(file) for file in bundle.absent_files], "run_seconds": seconds}
    # As it comes to a container, but for the numbers that JSON has none for.
    return json.loads(json.dumps(work))


def container(root, work):
    """The store of a container that has this work."""
    root.mkdir(parents=True, exist_ok=True)
    _begin(Store(root), work)
    store = BundleStore(Settings(root), work)
    store.files.fetch_all()
    return store


def in_bundle(store, job):
    """A store that has nothing but the bundle of this job, for whoever calls what does it in the process of the test."""
    return container(Path(tempfile.mkdtemp(prefix="bundle-", dir=store.root)), work_of(store, job))
