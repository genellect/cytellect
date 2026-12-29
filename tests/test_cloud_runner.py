"""A container of the Web service from its ticket to its end (cytellect_worker/cloud/runner.py): it talks over HTTP with the API and with a
storage on this computer (fake_s3.py), and has neither the address of the database nor a key.

The fields hold synthetic (合成) numbers, the smallest that give each kind of result.
"""

import errno
import json
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
import uvicorn
from cytellect_api.cloud import job_queue
from cytellect_api.db import attempts, jobs, revisions, usage_ledger
from cytellect_worker.cloud import runner as module
from cytellect_worker.cloud.runner import Runner
from fake_s3 import FakeS3
from sqlalchemy import select
from test_cloud_publish import analysis_of, registered, results
from test_cloud_worker_routes import Web
from test_common_statistics_api import common_request
from test_csv import content
from test_numeric_export import specification

QUICK = (0.01, 0.02, 0.03, 0.04)


class Lossy:
    """In front of the API: does what is asked, and loses the answers that `lose` names, or refuses to do it at all."""

    def __init__(self, app):
        self.app, self.lose, self.refuse, self.asked, self.agents = app, set(), {}, [], set()

    async def __call__(self, scope, receive, send):
        route = scope.get("path", "").rpartition("/")[2]
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        self.asked.append(route)
        self.agents.add(dict(scope["headers"]).get(b"user-agent"))
        if route in self.refuse:
            await send({"type": "http.response.start", "status": self.refuse[route], "headers": []})
            return await send({"type": "http.response.body", "body": b"{}"})
        lost, began = route in self.lose, []
        self.lose.discard(route)

        async def answered(message):
            if not lost:
                return await send(message)
            if not began:
                began.append(message)
                await send({"type": "http.response.start", "status": 503, "headers": []})
                await send({"type": "http.response.body", "body": b""})

        await self.app(scope, receive, answered)


def alone(folder, **more):
    """The environment of a runner that sees nothing of ours. Python on Windows needs SYSTEMROOT."""
    return {"CYTELLECT_DATA_DIR": str(folder / "job"), "PATH": "/usr/bin:/bin", "HOME": str(folder),
            **{name: os.environ[name] for name in ("SYSTEMROOT",) if name in os.environ}, **more}


@pytest.fixture(scope="module")
def service(tmp_path_factory):
    pytest.importorskip("boto3")
    with FakeS3() as storage:
        web = Web(tmp_path_factory.mktemp("service"), storage, cpu_containers=1)
        web.front = Lossy(web.app)
        server = uvicorn.Server(uvicorn.Config(web.front, host="127.0.0.1", port=0, log_level="error", lifespan="off"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            time.sleep(0.01)
        web.base = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
        yield web
        server.should_exit = True
        thread.join()


@pytest.fixture
def web(service):
    service.front.lose, service.front.refuse, service.front.asked = set(), {}, []
    service.tickets.asked.clear()
    return service


@pytest.fixture
def container(tmp_path):
    runner = Runner(tmp_path / "container", waits=QUICK)
    yield runner
    runner.close()


def rows(web, job):
    with web.store.read() as conn:
        return (conn.execute(select(attempts).where(attempts.c.job_id == job)).mappings().all(),
                conn.execute(select(usage_ledger).where(usage_ledger.c.job_id == job)).mappings().all())


def test_one_container_does_each_kind_of_job_one_after_another(web, container):
    def run(url, **request):
        queued = web.post(url, **request)
        assert container.do(web.tickets.asked.pop(), web.base) == "ok", web.job(queued["job_id"])["error"]
        job = web.job(queued["job_id"])
        assert job["state"] == "succeeded" and results(web, job)
        ((_attempt,), (paid,)) = rows(web, job["id"])
        assert paid["seconds"] > 0 and paid["settled"]
        web.forget()
        return queued.get("revision_id"), job["id"]

    fids = [registered(web, index, condition, value) for index, (condition, value) in enumerate((("A", 2), ("A", 4), ("B", 5), ("B", 7)))]
    first, _ = run(f"workspaces/{web.id}/region-analyses", json=analysis_of(fids))
    web.post(f"revisions/{first}/review", 200, json={})
    corrected, _ = run(f"revisions/{first}/region-edits", json={
        "field_id": fids[0], "region_set_id": "objects", "operation": "add", "polygon": [[8, 8], [10, 8], [10, 10], [8, 10]],
        "expected_mask_revision_id": first})
    web.post(f"revisions/{corrected}/review", 200, json={})
    _, comparison = run(f"revisions/{corrected}/common-statistics", json=common_request())
    _, figure = run(f"jobs/{comparison}/figure-render", json={"request_id": "1", "plot": {"y_label": "Marker"}})
    _, export = run(f"revisions/{corrected}/export?include_raw=true")
    run(f"jobs/{figure}/publication-package", json={"request_id": "2", "analysis_job_id": export})
    table = web.post(f"workspaces/{web.id}/tables", 201, files={"file": ("table.csv", content(), "text/csv")})["table_id"]
    run(f"tables/{table}/statistics", json=specification().model_dump())


@pytest.mark.parametrize("lost", ["start", "outputs", "finish"])
def test_an_answer_that_is_lost_changes_nothing(web, container, lost):
    queued = web.analysis()
    web.front.lose.add(lost)
    assert container.do(web.tickets.asked.pop(), web.base) == "ok"
    assert web.front.asked.count(lost) == 2 and web.job(queued["job_id"])["state"] == "succeeded"
    assert web.front.agents == {b"Cytellect-worker/1"}  # Cloudflare refuses Python's own name.
    assert [len(found) for found in rows(web, queued["job_id"])] == [1, 1]


def test_a_file_whose_answer_was_lost_is_not_sent_as_another(web, container, monkeypatch):
    real, sent = module.http.client.HTTPConnection.getresponse, []

    def getresponse(connection):
        answer = real(connection)
        if connection._method == "PUT" and not sent:
            sent.append(answer.status)
            raise ConnectionResetError
        return answer

    monkeypatch.setattr(module.http.client.HTTPConnection, "getresponse", getresponse)
    queued = web.analysis()
    assert container.do(web.tickets.asked.pop(), web.base) == "ok" and sent == [200]
    assert web.job(queued["job_id"])["state"] == "succeeded"


def test_a_storage_that_does_not_answer_leaves_the_job_waiting(web, container, monkeypatch):
    monkeypatch.setattr(module, "send", lambda *_arguments: (_ for _ in ()).throw(module.StorageError("no_answer")))
    queued = web.analysis()
    web.app.state.spawner = None
    try:
        assert container.do(web.tickets.asked.pop(), web.base) == "failed"
    finally:
        web.app.state.spawner = web.tickets
    job = web.job(queued["job_id"])
    assert (job["state"], job["waiting"], job["attempts"]) == ("queued", "storage", 0)
    web.post(f"jobs/{job['id']}/cancel", 200)


def test_a_cancelled_job_stops_the_container_and_frees_its_place(web, container, monkeypatch):
    queued, following = web.analysis(), web.analysis()
    real = module.run_bundle

    def slow(root, work, session, cancel, memory_mb):
        web.post(f"jobs/{queued['job_id']}/cancel", 200)
        assert cancel.wait(20)
        return real(root, work, session, cancel, memory_mb)

    monkeypatch.setattr(module, "run_bundle", slow)
    monkeypatch.setattr("cytellect_api.cloud.worker_routes.HEARTBEAT_SECONDS", 0.05)
    assert container.do(web.tickets.asked.pop(), web.base) == "failed"
    assert web.job(queued["job_id"])["state"] == "cancelled" and len(web.tickets.asked) == 1
    monkeypatch.undo()
    assert container.do(web.tickets.asked.pop(), web.base) == "ok" and web.job(following["job_id"])["state"] == "succeeded"


def test_a_run_that_takes_too_long_in_all_says_so(web, container, monkeypatch):
    """However short each of its steps is, for which the supervision of the job looks."""
    queued = web.analysis()
    real = module.run_bundle

    def slow(root, work, session, cancel, memory_mb):
        assert cancel.wait(20)
        return real(root, work, session, cancel, memory_mb)

    monkeypatch.setattr(module, "run_bundle", slow)
    monkeypatch.setattr(job_queue, "run_seconds", lambda stage, images: 1)
    assert container.do(web.tickets.asked.pop(), web.base) == "failed"
    job = web.job(queued["job_id"])
    assert (job["state"], job["error"]) == ("failed", "job_time_limit")


def test_an_analysis_that_is_deleted_at_its_end_frees_its_place(web, container, monkeypatch):
    queued = web.analysis()
    real = module.packed_files

    def deleted(*arguments):
        web.post(f"jobs/{queued['job_id']}/cancel", 200)
        web.front.refuse = {"outputs": 404}  # as for a workspace that is gone
        return real(*arguments)

    monkeypatch.setattr(module, "packed_files", deleted)
    assert container.do(web.tickets.asked.pop(), web.base) == "failed" and web.front.asked[-1] == "finish"
    job = web.job(queued["job_id"])
    assert (job["state"], job["lease_until"]) == ("cancelled", 0)


def test_an_outcome_that_is_too_large_is_left_out(web, container, monkeypatch):
    queued = web.analysis()
    monkeypatch.setattr(module, "LARGEST_BODY", 200)
    assert container.do(web.tickets.asked.pop(), web.base) == "ok" and web.job(queued["job_id"])["state"] == "succeeded"
    assert web.store.one(revisions, id=queued["revision_id"])["outcome"] is None


def test_a_folder_that_cannot_be_removed_is_emptied(web, container, monkeypatch):
    """As that of a disk of its own."""
    folder, real = container.folder, os.rmdir
    (folder / "left").mkdir(parents=True)

    def rmdir(path, **options):
        if str(path) == str(folder):
            raise OSError(errno.EBUSY, "busy")
        real(path, **options)

    monkeypatch.setattr(os, "rmdir", rmdir)
    web.analysis()
    assert container.do(web.tickets.asked.pop(), web.base) == "ok" and not (folder / "left").exists()
    monkeypatch.setattr(module, "EMPTY_SECONDS", 0.1)
    monkeypatch.setattr(module.shutil, "rmtree", lambda *_arguments, **_options: None)
    with pytest.raises(OSError, match="folder_not_emptied"):
        container._begin("another")


def test_a_job_that_is_another_containers_by_now_is_left_to_it(web, container, monkeypatch):
    queued = web.analysis()

    def taken(root, work, session, cancel, memory_mb):
        with web.store.transaction() as conn:
            job = conn.execute(select(jobs).where(jobs.c.id == queued["job_id"])).mappings().one()
            job_queue._interrupted(conn, job)
        assert cancel.wait(20)
        return module.Ended("job_cancelled", None, None, 0)

    monkeypatch.setattr(module, "run_bundle", taken)
    monkeypatch.setattr("cytellect_api.cloud.worker_routes.HEARTBEAT_SECONDS", 0.05)
    assert container.do(web.tickets.asked.pop(), web.base) == "refused"
    assert web.job(queued["job_id"])["state"] == "queued" and "finish" not in web.front.asked
    web.post(f"jobs/{queued['job_id']}/cancel", 200)


def test_a_ticket_that_is_not_taken_starts_nothing(web, container, monkeypatch):
    monkeypatch.setattr(module, "run_bundle", None)
    queued = web.analysis()
    ticket = web.tickets.asked.pop()
    assert container.do(ticket + "A", web.base) == "refused"
    web.front.refuse = {"start": 503}
    assert container.do(ticket, web.base) == "failed" and web.front.asked.count("start") == 6
    web.post(f"jobs/{queued['job_id']}/cancel", 200)
    web.front.refuse = {}
    assert container.do(ticket, web.base) == "refused"  # and its place is free


def test_the_program_takes_its_jobs_from_its_input_and_has_no_key(web, tmp_path):
    queued = web.analysis()
    line = json.dumps({"ticket": web.tickets.asked.pop(), "base": web.base, "boot_seconds": 40})
    done = subprocess.run([sys.executable, "-m", "cytellect_worker.cloud.runner"], input=line + "\n\n" + line + "\n", capture_output=True, text=True,
                          timeout=120, env=alone(tmp_path))
    assert done.stdout == "ok\nrefused\n" and done.returncode == 0, done.stderr
    ((attempt,), (paid,)) = rows(web, queued["job_id"])
    assert paid["seconds"] > 40 and attempt["worker"]["nonce"]


@pytest.mark.parametrize("at_work", [True, False])
def test_a_container_that_is_told_to_end_gives_its_job_back(web, tmp_path, at_work):
    queued = web.analysis()
    web.app.state.spawner = None  # Whoever gets it next would change it again.
    slow = tmp_path / "slow.py"
    slow.write_text("""
import signal, sys
from cytellect_worker.cloud import runner
listen = signal.signal
def told(number, *rest):
    listen(number, *rest)
    if number == signal.SIGTERM:
        print("ready", file=sys.stderr, flush=True)
signal.signal = told
def waits(root, work, session, cancel, memory_mb):
    print("begun", file=sys.stderr, flush=True)
    assert cancel.wait(60)
    return runner.Ended("job_cancelled", None, None, 0)
runner.run_bundle = waits
sys.exit(runner.main([]))
""")
    process = subprocess.Popen([sys.executable, str(slow)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               env=alone(tmp_path))
    try:
        assert process.stderr.readline() == "ready\n"  # Before that it is ended as any other program.
        if at_work:
            process.stdin.write(json.dumps({"ticket": web.tickets.asked.pop(), "base": web.base}) + "\n")
            process.stdin.flush()
            assert process.stderr.readline() == "begun\n"
        process.terminate()
        assert process.wait(20) == 0
        job = web.job(queued["job_id"])
        assert (job["state"], job["error"], job["attempts"]) == (("queued", None, 1) if at_work else ("running", None, 1))
    finally:
        process.kill()
        web.app.state.spawner = web.tickets
        web.post(f"jobs/{queued['job_id']}/cancel", 200)
        if not at_work:  # Its place is free again.
            Runner(tmp_path / "other", waits=QUICK, warm=False).do(web.tickets.asked.pop(), web.base)


@pytest.mark.parametrize("route", ["start", "finish"])
def test_a_container_that_is_told_to_end_while_the_service_answers_hears_the_answer(web, container, monkeypatch, route):
    queued = web.analysis()
    web.app.state.spawner = None
    real, busy = module.Service.ask, []

    def ask(service, asked, body):
        if asked == route:
            busy.append(container.stop())  # What the signal does: where it is False the process ends here.
        return real(service, asked, body)

    monkeypatch.setattr(module.Service, "ask", ask)
    try:
        said = container.do(web.tickets.asked.pop(), web.base)
        job = web.job(queued["job_id"])
        assert busy == [True] and not container.stop()
        assert (said, job["state"], job["error"]) == (("ok", "succeeded", None) if route == "finish" else ("failed", "queued", None))
    finally:
        web.app.state.spawner = web.tickets
        web.client.post(f"/v1/jobs/{queued['job_id']}/cancel")


def test_a_container_that_is_told_to_end_does_not_wait_for_its_engine(web, tmp_path, monkeypatch):
    queued = web.analysis()
    web.app.state.spawner = None
    runner, waits = Runner(tmp_path / "container", waits=QUICK), threading.Event()

    def prepare(engine, settings, store, seconds, cold):
        waits.set()
        return cold.wait(seconds)

    monkeypatch.setattr(runner._session, "prepare", prepare)
    runner.warm()
    assert waits.wait(10)
    told = threading.Timer(1, runner.stop)
    told.start()
    since = time.monotonic()
    try:
        assert runner.do(web.tickets.asked.pop(), web.base) == "failed" and time.monotonic() - since < 20
        assert (web.job(queued["job_id"])["state"], web.job(queued["job_id"])["error"]) == ("queued", None)
    finally:
        told.join()
        runner.close()
        web.app.state.spawner = web.tickets
        web.post(f"jobs/{queued['job_id']}/cancel", 200)


def test_a_new_runner_finds_nothing_of_the_one_before(tmp_path):
    left = tmp_path / "job/packed"
    left.mkdir(parents=True)
    (left / "result").write_bytes(b"of another laboratory")
    done = subprocess.run([sys.executable, "-m", "cytellect_worker.cloud.runner"], input="", capture_output=True, text=True, timeout=120,
                          env=alone(tmp_path))
    assert done.returncode == 0 and not left.exists(), done.stderr


def test_a_process_that_is_left_over_may_write_for_a_moment(tmp_path, monkeypatch):
    """As one of a runner that was killed, until it ends as well."""
    folder, real, emptied = tmp_path / "job", module.shutil.rmtree, []

    def rmtree(path, **options):
        real(path, **options)
        emptied.append(path)
        if len(emptied) < 4:
            (folder / "runs").mkdir(parents=True)

    monkeypatch.setattr(module.shutil, "rmtree", rmtree)
    Runner(folder, warm=False).empty()
    assert len(emptied) == 4 and not any(folder.iterdir())


@pytest.mark.parametrize("stopped", [False, True])
def test_a_container_that_said_that_it_goes_on_asks_for_the_next_job(web, container, monkeypatch, stopped):
    """The service started one container fewer for it, though the time passed while it answered. Not where the container ends."""
    object.__setattr__(web.settings, "dispatch_mode", "pull")
    woken, said, passed, real = [], [], [0.0], module.Service.ask
    web.app.state.spawner = SimpleNamespace(wake=lambda pool, ticket: woken.append(ticket))

    def ask(service, route, body):
        answer = real(service, route, body)
        if route == "finish":
            said.append(body["next"])
            passed[0] += module.PULL_SECONDS
            if stopped:
                container.stop()
        return answer

    monkeypatch.setattr(module.Service, "ask", ask)
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: time.monotonic() + passed[0], sleep=time.sleep))
    try:
        queued = [web.analysis()["job_id"] for _ in range(3)]
        assert container.pull(woken[0], web.base) == "ok"
        # One more, and not one after it: that one was not promised.
        assert said == ([True] if stopped else [True, False])
        assert [web.job(job)["state"] for job in queued] == ["succeeded", "queued" if stopped else "succeeded", "queued"]
    finally:
        for job in queued:
            web.client.post(f"/v1/jobs/{job}/cancel")
        web.app.state.spawner = web.tickets
        object.__setattr__(web.settings, "dispatch_mode", "push")


def test_the_test_of_the_image_says_what_is_missing(tmp_path):
    done = subprocess.run([sys.executable, "-m", "cytellect_worker.cloud.runner", "--self-test"], capture_output=True, text=True, timeout=120,
                          env=alone(tmp_path, TMPDIR=str(tmp_path / "tmp"), MPLCONFIGDIR=str(tmp_path / "m")))
    found = json.loads(done.stdout)
    assert done.returncode == 1 and (found["engine"], found["folders"], found["no_model"], found["revision"]) == (False, True, True, False)
