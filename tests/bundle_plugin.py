"""The jobs of other tests, each done with nothing but its bundle (cytellect_api.cloud.bundle). Loaded with `PYTHONPATH=tests` and
`-p bundle_plugin`: where a test lets the worker do a job, that job gets its rows and files as a container of the Web service does, and
its result goes back to the store of the test. A job that begins to read something new fails here (`bundle_incomplete`).
"""

import functools
import shutil
import tempfile
import threading
import time
from pathlib import Path

import pytest
from bundles import in_bundle, work_of
from cytellect_api.cloud.outputs import kept_files
from cytellect_api.db import attempts, jobs, uid
from cytellect_worker import common_statistics, descriptive, figure_render, main, regions, supervision
from cytellect_worker.cloud.bundle_store import BundleStore
from cytellect_worker.cloud.run import run_bundle
from sqlalchemy import update

DONE: list[str] = []  # The kind of each job that was done so.
# The tests that CI runs so (.github/workflows/ci.yml, job `bundle`): those in which jobs are done to their end.
FILES = (
    "test_api_worker", "test_any_image_worker", "test_automatic_background_statistics", "test_capacity", "test_channel_gate_api",
    "test_common_statistics_api", "test_compartment_missing_api", "test_compartment_observations", "test_descriptive_pages_api",
    "test_descriptive_summary_seed", "test_experiment_layout", "test_experiment_strata", "test_field_display_names", "test_figure_render",
    "test_gfp_gate_api", "test_gfp_gated_statistics_api", "test_installed_region_acceptance", "test_lifecycle", "test_live_comparison",
    "test_many_fields", "test_mask_corrections", "test_nuclear_features", "test_numeric_export", "test_outcomes", "test_planning_api",
    "test_preview_display", "test_primary_outcome", "test_region_api", "test_region_area_api", "test_region_area_exports",
    "test_region_area_worker", "test_region_cohorts", "test_region_comparison_api", "test_region_compartment_worker",
    "test_region_dependent_exports", "test_region_export", "test_region_metadata", "test_region_nuclear_worker", "test_region_ome",
    "test_region_raw_exports", "test_region_raw_measurement", "test_region_rgb_input", "test_region_scaled_nuclear",
    "test_region_sensitivity", "test_region_signal_worker", "test_region_worker", "test_resegment_consistency", "test_trial_batch",
)
# What these are about a container has not, or does otherwise.
ARRAYS = "changes an array, which a container makes again from the image's file"
READING = "an image that does not say how it was read, as every import does"
SHARED = "files that two results on one disk share"
LEFT_OUT = {
    "test_the_statistics_job_draws_the_representative_images_it_was_asked_for": ARRAYS,
    "test_images_of_any_type_have_the_same_answer_at_once_and_saved": ARRAYS,
    "test_a_lost_or_longer_source_file_is_the_failure_of_its_field": ARRAYS,
    "test_changed_source_bytes_are_rejected_without_leaking_paths": ARRAYS,
    "test_a_drive_that_does_not_answer_gives_the_code_path_is_file_gives": "a drive of a PC",
    "test_an_export_reports_a_lost_file_after_what_it_checks_first": "a drive of a PC",
    "test_a_float_image_of_many_colours_is_measured_as_it_is_and_detected_on_a_copy": READING,
    "test_a_threshold_is_given_in_values_of_the_image": READING,
    "test_every_plane_of_a_run_is_closed_before_it_is_deleted": READING,
    "test_outlines_come_from_their_own_plane_and_values_from_the_measured_one": READING,
    "test_a_comparison_of_many_fields_shares_their_outlines_and_exports_without_a_second_copy": SHARED,
    "test_a_redrawn_figure_keeps_the_values_of_its_comparison_once": SHARED,
    "test_workspace_expiry_stops_active_tree_fences_result_and_then_cleans": "starts the process of the job itself",
}


def pytest_collection_modifyitems(items):
    for item in items:
        if reason := LEFT_OUT.get(item.originalname):
            item.add_marker(pytest.mark.skip(reason=f"with bundles: {reason}"))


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


def with_bundle(kind, function):
    """The same for a job that a test does itself. What it reads may not be saved in full there: the row of a job has more."""
    @functools.wraps(function)
    def done(store, *given):
        if isinstance(store, BundleStore):
            return function(store, *given)
        *settings, job, output = given
        whole = {"id": uid(), "kind": kind, "state": "running", "payload": {}, "created": time.time(), "attempts": 1, "lease": None,
                 "lease_until": None, "error": None, "result_dir": None, **job}
        own = in_bundle(store, whole)
        DONE.append(kind)
        try:
            return function(own, *settings, whole, output)
        finally:
            assert not own.missing, own.missing
    return done


# Before a test imports them.
for module, name, kind in ((regions, "run_region_analysis", "analysis"), (regions, "run_region_export", "export"), (main, "run_export", "export"),
                           (main, "run_statistics", "statistics"), (common_statistics, "run_common_statistics", "statistics"),
                           (descriptive, "run_descriptive", "statistics"), (figure_render, "run_figure_render", "figure-render"),
                           (figure_render, "run_publication_package", "publication-package")):
    setattr(module, name, with_bundle(kind, getattr(module, name)))


@pytest.fixture(autouse=True)
def _jobs_have_nothing_but_their_bundle(monkeypatch):
    monkeypatch.setattr(supervision, "execute", execute)


def pytest_terminal_summary(terminalreporter):
    terminalreporter.write_line(f"bundles: {len(DONE)} " + ", ".join(f"{kind} {DONE.count(kind)}" for kind in sorted({*DONE})))
