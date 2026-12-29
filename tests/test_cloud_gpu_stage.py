"""An analysis that detects on a GPU, in the Web service: one container detects, and another one does the rest (cloud/run.py). The server
beside the first is that of the release, with another runner in the place of the model (test_cellpose_remote.py)."""

import json
from types import SimpleNamespace

import numpy as np
import pytest
from cytellect_api.cloud import job_queue, tickets
from cytellect_api.cloud.bundle import job_bundle
from cytellect_api.db import attempts, jobs, revisions, usage_ledger
from cytellect_worker.cloud import run as running
from cytellect_worker.cloud.run import run_bundle
from fake_containers import KEY
from sqlalchemy import select, update
from test_cellpose_remote import service as gpu_server  # noqa: F401
from test_cloud_runner import container, service, web  # noqa: F401
from test_region_api import tiff_bytes


def cells(web, fields=2):  # noqa: F811
    specification = json.dumps({"channels": [{"channel_id": "marker", "label": "Marker", "identity_confirmed": True}], "metadata": {"condition": "A"}})
    fids = []
    for index in range(fields):
        image = np.full((12, 12), 10, np.uint16)
        image[4:8, 4:8] = 200 + index
        fids.append(web.post(f"workspaces/{web.id}/region-fields", 201, data={"specification": specification},
                             files={"ch0": ("image.tif", tiff_bytes(image), "image/tiff")})["id"])
    background = {"marker": {"confirmed": True, "polygon": [[0, 0], [2, 0], [2, 2], [0, 2]]}}
    return web.post(f"workspaces/{web.id}/region-analyses", json={
        "field_ids": fids, "recipe": {"version": "1.8.0", "source": "cellpose_cell", "region_set_id": "cell", "defining_channel_id": "marker"},
        "backgrounds": dict.fromkeys(fids, background)})


def told(ticket):
    return tickets.read(KEY, ticket, use="start", environment="staging", now=0)


def files(folder):
    """What a result keeps, without what says when and where it was made."""
    found = {}
    for path in sorted(folder.rglob("*.*")):
        found[path.relative_to(folder).as_posix()] = path.read_bytes()
    return found


def test_two_containers_give_the_result_of_one(web, container, gpu_server, tmp_path):  # noqa: F811
    server = gpu_server.start()
    queued = cells(web)
    job = web.job(queued["job_id"])
    assert (job["stage"], job["pool"]) == ("gpu", "gpu")
    bundle = job_bundle(web.store, {**job, "stage": "main"})
    at_once = run_bundle(tmp_path / "one", json.loads(json.dumps({
        "job": job["id"], "rows": bundle.rows, "files": web.store.files.sources(bundle.files), "absent_rows": bundle.absent_rows,
        "absent_files": ["/".join(file) for file in bundle.absent_files], "run_seconds": 180})))
    assert at_once.error is None and len(server.runner.calls) == 2
    ticket = web.tickets.asked.pop()
    assert told(ticket)["stage"] == "gpu" and container.do(ticket, web.base) == "ok"
    waiting = web.job(job["id"])
    assert (waiting["stage"], waiting["pool"], waiting["attempts"]) == ("main", "cpu", 1) and len(server.runner.calls) == 4
    ((_, kept),) = [(row["id"], row["outputs"]) for row in web.store.rows(attempts, job_id=job["id"])]
    assert len(kept) == 2 and all(name.startswith("gpu/") and name.endswith(".npz") for name in kept)
    gpu_server.httpd.shutdown()  # The second has none.
    gpu_server.httpd.server_close()
    ticket = web.tickets.asked.pop()
    assert told(ticket)["stage"] == "main" and container.do(ticket, web.base) == "ok"
    done = web.job(job["id"])
    assert done["state"] == "succeeded" and len(server.runner.calls) == 4
    alone, result = files(at_once.output), web.store.one(attempts, id=done["lease"])["outputs"]
    for name in result:
        assert web.store.files.get(done["result_dir"], name).read_bytes() == alone[name], name
    assert at_once.outcome == web.store.rows(revisions, id=queued["revision_id"])[0]["outcome"] and len(at_once.outcome["measured"]) == 2
    with web.store.read() as conn:
        paid = conn.execute(select(usage_ledger.c.pool, usage_ledger.c.state).where(usage_ledger.c.job_id == job["id"]).order_by(usage_ledger.c.pool)).all()
    assert [tuple(row) for row in paid] == [("cpu", "settled"), ("gpu", "settled")]


def test_a_stopped_gpu_stage_is_repeated_once(web, container, gpu_server, monkeypatch):  # noqa: F811
    """JB-02."""
    monkeypatch.setenv("CYTELLECT_CELLPOSE_REMOTE_URL", "http://127.0.0.1:9")  # Its server does not answer.
    job = cells(web, 1)["job_id"]
    assert container.do(web.tickets.asked.pop(), web.base) == "failed"
    row = web.job(job)
    assert (row["stage"], row["error"]) == ("gpu", None) and len(web.tickets.asked) == 1
    gpu_server.start()
    assert container.do(web.tickets.asked.pop(), web.base) == "ok" and container.do(web.tickets.asked.pop(), web.base) == "ok"
    assert web.job(job)["state"] == "succeeded"

    monkeypatch.setenv("CYTELLECT_CELLPOSE_REMOTE_URL", "http://127.0.0.1:9")
    job = cells(web, 1)["job_id"]
    assert [container.do(web.tickets.asked.pop(), web.base) for _ in range(2)] == ["failed", "failed"]
    row = web.job(job)
    assert (row["state"], row["error"]) == ("failed", "worker_interrupted") and not web.tickets.asked


def test_an_analysis_that_is_tried_again_gets_the_answers_of_its_own_try_alone(web, container, gpu_server):  # noqa: F811
    gpu_server.start()

    def answers(job):
        return {place for place, name in job_bundle(web.store, job).files if name.startswith("gpu/")}

    job = cells(web, 1)["job_id"]
    assert container.do(web.tickets.asked.pop(), web.base) == "ok"
    first = web.job(job)
    assert answers(first) == {first["payload"]["gpu_result_dir"]}
    web.post(f"jobs/{job}/cancel", 200)
    assert container.do(web.tickets.asked.pop(), web.base) == "refused"  # and its place is free
    again = web.job(web.client.post(f"/v1/jobs/{job}/retry").json()["job_id"])
    assert again["stage"] == "gpu" and again["payload"]["gpu_result_dir"] == first["payload"]["gpu_result_dir"]
    assert answers(again) == set()  # That stage reads none.
    assert container.do(web.tickets.asked.pop(), web.base) == "ok"
    again = web.job(again["id"])
    assert answers(again) == {again["payload"]["gpu_result_dir"]} != answers(first)
    assert container.do(web.tickets.asked.pop(), web.base) == "ok" and web.job(again["id"])["state"] == "succeeded"


def test_a_container_that_fetches_its_jobs_takes_no_other_one_after_a_failure(web, container, gpu_server, monkeypatch):  # noqa: F811
    """Its server is started again first (infra/modal_analysis.py). The job that waits gets a container all the same."""
    monkeypatch.setenv("CYTELLECT_CELLPOSE_REMOTE_URL", "http://127.0.0.1:9")
    object.__setattr__(web.settings, "dispatch_mode", "pull")
    woken = []
    web.app.state.spawner = SimpleNamespace(wake=lambda pool, ticket: woken.append((pool, ticket)))
    try:
        job = cells(web, 1)["job_id"]
        [(pool, ticket)] = woken
        assert pool == "gpu" and container.pull(ticket, web.base) == "failed"
        row = web.job(job)
        assert web.front.asked.count("claim") == 1 and (row["state"], row["stage"], row["attempts"]) == ("queued", "gpu", 1)
        assert [pool for pool, _ in woken] == ["gpu"] * 2
        gpu_server.start()
        assert container.pull(woken[1][1], web.base) == "ok" and container.pull(woken[-1][1], web.base) == "ok"
        assert woken[-1][0] == "cpu" and web.job(job)["state"] == "succeeded"
    finally:
        web.app.state.spawner = web.tickets
        object.__setattr__(web.settings, "dispatch_mode", "push")


@pytest.mark.parametrize("error", [None, "job_cancelled_or_lease_lost"])
def test_a_gpu_stage_that_lost_its_lease_is_repeated(web, container, gpu_server, monkeypatch, error):  # noqa: F811
    gpu_server.start()
    job, real = cells(web, 1)["job_id"], running.execute

    def stood_still(store, _settings, job, *_arguments, **_options):
        if error:
            with store.transaction() as conn:
                conn.execute(update(jobs).where(jobs.c.id == job["id"]).values(state="failed", error=error))

    monkeypatch.setattr(running, "execute", stood_still)
    assert container.do(web.tickets.asked.pop(), web.base) == "failed"
    row = web.job(job)
    assert (row["state"], row["stage"], row["attempts"]) == ("running", "gpu", 2)
    monkeypatch.setattr(running, "execute", real)
    assert [container.do(web.tickets.asked.pop(), web.base) for _ in range(2)] == ["ok", "ok"] and web.job(job)["state"] == "succeeded"


def test_images_that_the_model_failed_for_do_not_stop_the_others(web, container, gpu_server, monkeypatch):  # noqa: F811
    server = gpu_server.start()
    real = server.runner.infer

    def second_fails(parameters, image, *arguments):
        if image.max() > 200:
            raise ValueError("of the model")
        return real(parameters, image, *arguments)

    monkeypatch.setattr(server.runner, "infer", second_fails)
    queued = cells(web)
    for _ in range(2):
        assert container.do(web.tickets.asked.pop(), web.base) == "ok"
    outcome = web.store.one(revisions, id=queued["revision_id"])["outcome"]
    assert len(outcome["measured"]) == 1 and list(outcome["failures"].values()) == ["cellpose_inference_failed"]


def test_waiting_gpu_jobs_fail_when_the_gpu_is_turned_off(web, gpu_server):  # noqa: F811
    gpu_server.start()
    queued = cells(web, 1)
    web.tickets.asked.clear()
    with web.store.transaction() as conn:
        conn.execute(update(jobs).where(jobs.c.id == queued["job_id"]).values(state="queued", lease=None, lease_until=0))
    object.__setattr__(web.settings, "gpu_containers", 0)
    try:
        with web.store.transaction() as conn:
            assert job_queue.claim(conn, web.store.now(conn), containers={"cpu": 1, "gpu": 0}) == []
        row = web.job(queued["job_id"])
        assert (row["state"], row["error"]) == ("failed", "gpu_detection_unavailable")
        assert web.store.one(revisions, id=queued["revision_id"])["state"] == "failed"
        # Nor is another one taken, neither as a new one nor again.
        again = web.client.post(f"/v1/jobs/{queued['job_id']}/retry")
        assert (again.status_code, again.json()) == (409, {"detail": "gpu_detection_unavailable"})
        assert web.store.one(revisions, id=queued["revision_id"])["state"] == "failed"
        assert web.analysis()["job_id"]  # What needs no GPU goes on.
        web.tickets.asked.clear()
    finally:
        object.__setattr__(web.settings, "gpu_containers", 4)
