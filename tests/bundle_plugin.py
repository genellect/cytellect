"""The jobs of other tests, each done with nothing but its bundle (cytellect_api.cloud.bundle). Loaded with `PYTHONPATH=tests` and
`-p bundle_plugin`: where a test lets the worker do a job, that job gets its rows and files as a container of the Web service does, and
its result goes back to the store of the test. A job that begins to read something new fails here (`bundle_incomplete`).
"""

import hashlib
import json
import shutil
import tempfile
from pathlib import Path

import pytest
from cytellect_api.cloud.bundle import job_bundle
from cytellect_api.cloud.outputs import kept_files
from cytellect_worker import supervision
from cytellect_worker.cloud.run import run_bundle

DONE: list[str] = []  # The kind of each job that was done so.


def sources(store, bundle):
    """The files of a bundle as a container gets them, here from the folder of a PC."""
    found = []
    for place, name in bundle.files:
        parts = place.split("/")
        if parts[0] == "workspaces":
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


def execute(store, settings, job, session=None, extra=None):
    """In place of supervision.execute."""
    root = Path(tempfile.mkdtemp(prefix="bundle-"))
    try:
        ended = run_bundle(root, work_of(store, job, settings.job_timeout_seconds), memory_mb=settings.worker_memory_mb)
        DONE.append(job["kind"])
        place = None
        if ended.error is None:
            attempt = store.files.work("runs", job["lease"])
            for name in kept_files(job["kind"], None, ended.output):
                target = attempt / "output" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ended.output / name, target)
            place = store.files.publish_run(job, attempt / "output")
        return store.finish(job, place, ended.error, ended.outcome)
    finally:
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture(autouse=True)
def _jobs_have_nothing_but_their_bundle(monkeypatch):
    monkeypatch.setattr(supervision, "execute", execute)


def pytest_terminal_summary(terminalreporter):
    terminalreporter.write_line(f"bundles: {len(DONE)} " + ", ".join(f"{kind} {DONE.count(kind)}" for kind in sorted({*DONE})))
