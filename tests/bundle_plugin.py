"""The jobs of other tests, each done with nothing but its bundle (cytellect_api.cloud.bundle). Loaded with `PYTHONPATH=tests` and
`-p bundle_plugin`: where a test lets the worker do a job, that job gets its rows and files as a container of the Web service does, and
its result goes back to the store of the test. A job that begins to read something new fails here (`bundle_incomplete`).
"""

import hashlib
import json
import shutil
import tempfile
import threading
import time
from pathlib import Path

import pytest
from cytellect_api.cloud.bundle import job_bundle
from cytellect_api.cloud.outputs import kept_files
from cytellect_api.db import attempts, jobs
from cytellect_worker import supervision
from cytellect_worker.cloud.run import run_bundle
from sqlalchemy import update

DONE: list[str] = []  # The kind of each job that was done so.
# The tests that CI runs so (.github/workflows/ci.yml, job `bundle`): those that let the worker do jobs to their end.
FILES = (
    "test_api_worker", "test_automatic_background_statistics", "test_capacity", "test_channel_gate_api", "test_common_statistics_api",
    "test_compartment_missing_api", "test_descriptive_pages_api", "test_descriptive_summary_seed", "test_experiment_layout",
    "test_experiment_strata", "test_field_display_names", "test_figure_render", "test_gfp_gated_statistics_api",
    "test_installed_region_acceptance", "test_lifecycle", "test_live_comparison", "test_mask_corrections", "test_numeric_export",
    "test_outcomes", "test_planning_api", "test_preview_display", "test_primary_outcome", "test_region_api", "test_region_area_api",
    "test_region_comparison_api", "test_region_metadata", "test_region_raw_measurement", "test_region_rgb_input",
    "test_region_sensitivity", "test_resegment_consistency", "test_trial_batch")
# These change or look at files that only a PC keeps, or at the process of a job.
LEFT_OUT = {
    "test_the_statistics_job_draws_the_representative_images_it_was_asked_for": "deletes an array, which a container makes again",
    "test_images_of_any_type_have_the_same_answer_at_once_and_saved": "writes arrays that are not those of the image's file",
    "test_workspace_expiry_stops_active_tree_fences_result_and_then_cleans": "starts the process of the job itself",
}


def pytest_collection_modifyitems(items):
    for item in items:
        if reason := LEFT_OUT.get(item.originalname):
            item.add_marker(pytest.mark.skip(reason=f"with bundles: {reason}"))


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
    """In place of supervision.execute. Meanwhile the store of the test is told that the job goes on, and stops it when it does not."""
    root, ended_here, cancel = Path(tempfile.mkdtemp(prefix="bundle-")), threading.Event(), threading.Event()

    def heartbeat():
        while not ended_here.wait(1):
            if not store.heartbeat(job):
                cancel.set()
                return

    with store.transaction() as conn:  # As supervision.execute does before and after.
        conn.execute(attempts.insert().values(id=job["lease"], workspace_id=job["workspace_id"], job_id=job["id"], created=time.time()))
    beating = threading.Thread(target=heartbeat, daemon=True)
    beating.start()
    try:
        # A container finds its engine where its image says; this one has that of the test, or none.
        with pytest.MonkeyPatch.context() as place:
            place.setenv("CYTELLECT_FIJI_EXECUTABLE", settings.fiji_executable)
            ended = run_bundle(root, work_of(store, job, settings.job_timeout_seconds), cancel=cancel, memory_mb=settings.worker_memory_mb)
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
        ended_here.set()
        beating.join()
        with store.transaction() as conn:
            conn.execute(update(jobs).where(jobs.c.id == job["id"], jobs.c.lease == job["lease"]).values(lease_until=0))
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture(autouse=True)
def _jobs_have_nothing_but_their_bundle(monkeypatch):
    monkeypatch.setattr(supervision, "execute", execute)


def pytest_terminal_summary(terminalreporter):
    terminalreporter.write_line(f"bundles: {len(DONE)} " + ", ".join(f"{kind} {DONE.count(kind)}" for kind in sorted({*DONE})))
