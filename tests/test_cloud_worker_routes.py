"""What a container asks of the Web service (cloud/worker_routes.py): each of the four, asked twice, refused, and at the wrong moment.

The fields hold synthetic (合成) numbers, the smallest that give a result. The storage is one on this computer (fake_s3.py), and what a
container makes is made by the handlers of the worker in this process. tests/test_cloud_runner.py has the container itself.
"""

import http.client
import json
import threading
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from cytellect_api.cloud import tickets, worker_routes
from cytellect_api.cloud.outputs import packed_files
from cytellect_api.db import Store, attempts, jobs, revisions, uid, usage_ledger
from cytellect_api.files import StorageError, StoredFileDamaged
from cytellect_worker.cloud.run import run_bundle
from fake_containers import KEY
from fake_s3 import FakeS3
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from test_cloud_publish import analysis_of, registered
from test_saved_files import Workspace
from web_service import ORIGIN, Service, fetched

WORKER = "/v1/internal/worker/"


class Tickets:
    """Instead of a provider: keeps the tickets of the containers that are asked for."""

    def __init__(self):
        self.asked = []

    def spawn(self, pool, ticket):
        self.asked.append(ticket)
        return uid()


class Web(Service):
    def __init__(self, folder, storage, **settings):
        super().__init__(Workspace(folder / "pc"), folder / "web", storage, dispatch_mode="push", ticket_key=KEY, **settings)
        self.tickets = self.app.state.spawner = Tickets()

    def ask(self, route, ticket, status=200, **body):
        answer = self.client.post(WORKER + route, json=body, headers={"authorization": f"Bearer {ticket}"})
        assert answer.status_code == status, (route, answer.text)
        return answer.json()

    def start(self, ticket, status=200, nonce="n"):
        return self.ask("start", ticket, status, worker={"image": "im-1", "version": "0" * 40, "cpu": None, "gpu": None, "nonce": nonce})

    def analysis(self, fields=1):
        fids = [registered(self, index, "A", 2) for index in range(fields)]
        return self.post(f"workspaces/{self.id}/region-analyses", json=analysis_of(fids))

    def job(self, number):
        return self.store.one(jobs, id=number)


@pytest.fixture
def storage():
    pytest.importorskip("boto3")
    with FakeS3() as fake:
        yield fake


@pytest.fixture
def web(tmp_path, storage):
    return Web(tmp_path, storage)


def forged(ticket):
    """The ticket with another signature. One signature in 1,024 ends in AA already."""
    return ticket[:-2] + ("BB" if ticket.endswith("AA") else "AA")


def made(web, work, folder):
    """The files of a result, made with nothing but what the answer to `start` gave."""
    folder.mkdir()
    (folder / "packed").mkdir()
    ended = run_bundle(folder / "work", work, None, threading.Event(), 4096)
    assert ended.error is None
    return packed_files("analysis", web.job(work["job"])["stage"], ended.output, folder / "packed")


def described(files):
    return [{"path": name, **{what: record[what] for what in ("bytes", "sha256", "stored_bytes")}} for name, (_, record) in files.items()]


def send(uploads, files):
    for upload in uploads:
        address = urlsplit(upload["url"])
        connection = http.client.HTTPConnection(address.netloc, timeout=30)
        connection.request("PUT", f"{address.path}?{address.query}", files[upload["path"]][0].read_bytes(), upload["headers"])
        assert connection.getresponse().status == 200, upload["path"]
        connection.close()


def test_the_same_request_twice_gives_one_result_and_one_ledger_row(web, tmp_path):
    """JB-01. An answer can be lost each time."""
    queued = web.analysis()
    (ticket,) = web.tickets.asked
    first, again = web.start(ticket), web.start(ticket)
    assert first["rows"] == again["rows"] and first["job"] == queued["job_id"] and first["heartbeat_seconds"] == 30 and first["run_seconds"] == 180
    assert [file["path"] for file in first["files"]] == [file["path"] for file in again["files"]]
    assert all(fetched(file["url"])[0] == 200 for file in first["files"])
    session = first["session"]
    assert web.ask("heartbeat", session) == web.ask("heartbeat", session) == {"continue": True}
    files = made(web, first, tmp_path / "container")
    uploads = [web.ask("outputs", session, files=described(files))["uploads"] for _ in range(2)]
    assert [one["path"] for one in uploads[0]] == [one["path"] for one in uploads[1]] == [*files]
    send(uploads[0], files)
    assert [web.ask("finish", session, error=None, outcome=None, usage={"seconds": 12.5}) for _ in range(2)] == [{"accepted": True}] * 2
    job = web.job(queued["job_id"])
    assert job["state"] == "succeeded" and job["result_dir"].startswith(f"labs/{web.lab}/{web.id}/runs/") and job["version"] == "0" * 40
    with web.store.read() as conn:
        (row,) = conn.execute(select(usage_ledger)).mappings().all()
        (attempt,) = conn.execute(select(attempts)).mappings().all()
    assert row["seconds"] == 12.5 and attempt["worker"] == {"image": "im-1", "version": "0" * 40, "cpu": None, "gpu": None, "nonce": "n"}
    assert web.client.get(f"/v1/revisions/{queued['revision_id']}").json()["state"] == "succeeded"


def test_a_used_or_replaced_ticket_is_refused(web):
    queued = web.analysis()
    (ticket,) = web.tickets.asked
    session = web.start(ticket)["session"]
    assert web.start(ticket, 409, nonce="another container") == {"detail": "ticket_superseded"}
    # Nobody was heard of for a while: the job is another container's now.
    with web.store.transaction() as conn:
        conn.execute(update(jobs).where(jobs.c.id == queued["job_id"]).values(lease=uid()))
    for route, body in (("heartbeat", {}), ("outputs", {"files": []}), ("finish", {"error": "analysis_failed"})):
        assert web.ask(route, session, 409, **body) == {"detail": "ticket_superseded"}
    assert web.start(ticket, 409) == {"detail": "ticket_superseded"} and web.job(queued["job_id"])["state"] == "running"


def test_a_changed_signature_environment_or_use_is_refused(web, monkeypatch):
    web.analysis()
    (ticket,) = web.tickets.asked
    version, content, signature = ticket.split(".")
    said = tickets.read(KEY, ticket, use="start", environment="staging", now=0)
    other = {"signature": forged(ticket), "content": tickets.make(KEY, {**said, "job": uid()}).split(".")[1],
             "environment": tickets.make(KEY, {**said, "env": "production"}), "use": tickets.make(KEY, {**said, "use": "session"}),
             "over": tickets.make(KEY, {**said, "exp": 1}), "key": tickets.make("B" * 43, said), "form": "v1.x", "none": "", "é": "v1.é.é"}
    other["content"] = f"{version}.{other['content']}.{signature}"
    for what, wrong in other.items():
        answer = web.client.post(WORKER + "start", json={}, headers={"authorization": f"Bearer {wrong}".encode()})
        assert (answer.status_code, answer.json()) == (401, {"detail": "ticket_invalid"}), what
    for route in ("heartbeat", "outputs", "finish"):  # The ticket that starts a job does nothing else.
        assert web.ask(route, ticket, 401) == {"detail": "ticket_invalid"}
    assert web.client.post(WORKER + "start", json={}).status_code == 401
    session = web.start(ticket)["session"]
    web.start(session, 401)
    now = Store.now
    monkeypatch.setattr(Store, "now", lambda self, conn: now(self, conn) + 301)  # 180 seconds for one image, and 120 for its files
    web.ask("heartbeat", session, 401)


def test_an_undeclared_output_is_refused(web, tmp_path):
    web.analysis()
    session = web.start(web.tickets.asked[0])["session"]
    odd = {"bytes": 1, "sha256": "0" * 64, "stored_bytes": 1}
    for files in ([{"path": "../secret", **odd}], [{"path": "report.json", **odd}, {"path": "notes.txt", **odd}]):
        assert web.ask("outputs", session, 422, files=files) == {"detail": "output_not_allowed"}
    for files in (None, [1], [{"path": "report.json"}], [{"path": "report.json", **odd, "bytes": "1"}]):
        assert web.ask("outputs", session, 422, files=files) == {"detail": "invalid_request_parameters"}
    assert web.client.post(WORKER + "outputs", content=b" " * (8 * 1024**2 + 1), headers={"authorization": f"Bearer {session}"}).status_code == 413
    assert web.client.post(WORKER + "outputs", content=b"[" * 100_000, headers={"authorization": f"Bearer {session}"}).status_code == 422


def test_a_large_body_needs_no_more_than_the_ticket(web):
    """A container is nobody who has signed in, as whoever asks with web.client is."""
    queued = web.analysis()
    headers = {"authorization": f"Bearer {web.start(web.tickets.asked[0])['session']}"}
    container = TestClient(web.app, base_url=ORIGIN, headers=headers)
    one = {"bytes": 1, "sha256": "0" * 64, "stored_bytes": 1}
    files = [{"path": name, **one} for name in ("measurements.json", "provenance.json", *(f"{number}/labels.npy" for number in range(1000)))]
    assert len(json.dumps(files)) > 64 * 1024
    answer = container.post(WORKER + "outputs", json={"files": files})
    assert answer.status_code == 200 and len(answer.json()["uploads"]) == 1002
    assert container.post(WORKER + "outputs", content=b" " * (8 * 1024**2 + 1)).status_code == 413
    assert container.post(WORKER + "finish", json={"error": "analysis_failed", "outcome": "a" * 100_000}).json() == {"accepted": True}
    assert web.job(queued["job_id"])["state"] == "failed"


def test_the_database_is_not_asked_for_a_ticket_that_is_not_ours(web, monkeypatch):
    web.analysis()
    (ticket,) = web.tickets.asked
    monkeypatch.setattr(Store, "now", lambda *_arguments: pytest.fail("asked"))
    for wrong in ("v1.a.b", forged(ticket), ""):
        for route in ("start", "heartbeat", "outputs", "finish"):
            assert web.ask(route, wrong, 401) == {"detail": "ticket_invalid"}


def test_a_missing_output_fails_the_job(web, tmp_path):
    queued = web.analysis()
    work = web.start(web.tickets.asked[0])
    files = made(web, work, tmp_path / "container")
    uploads = web.ask("outputs", work["session"], files=described(files))["uploads"]
    send(uploads[1:], files)
    assert web.ask("finish", work["session"], error=None) == {"accepted": True}
    job = web.job(queued["job_id"])
    assert (job["state"], job["error"], job["result_dir"]) == ("failed", "output_missing", None)
    assert web.store.one(revisions, id=queued["revision_id"])["state"] == "failed"


def test_nothing_that_a_container_says_of_its_error_is_kept(web):
    queued = web.analysis()
    session = web.start(web.tickets.asked[0])["session"]
    web.ask("finish", session, error="/home/somebody/their images/cell.tif", usage={"seconds": "many"})
    assert web.job(queued["job_id"])["error"] == "analysis_failed"


@pytest.mark.parametrize("error, waiting, tried", [("worker_interrupted", None, 1), ("storage_unavailable", "storage", 0)])
def test_an_interrupted_attempt_goes_back_to_the_queue_at_once(web, error, waiting, tried):
    queued = web.analysis()
    web.app.state.spawner = None  # Whoever gets it next would change it again.
    web.ask("finish", web.start(web.tickets.asked[0])["session"], error=error, usage={"seconds": 3})
    job = web.job(queued["job_id"])
    assert (job["state"], job["waiting"], job["attempts"]) == ("queued", waiting, tried)


def test_the_place_of_a_cancelled_job_goes_to_the_next_one(tmp_path, storage):
    web = Web(tmp_path, storage, cpu_containers=1)
    ones = [web.analysis() for _ in range(3)]
    assert len(web.tickets.asked) == 1
    web.post(f"jobs/{ones[0]['job_id']}/cancel", 200)
    web.start(web.tickets.asked[0], 409)  # Cancelled before it started.
    assert len(web.tickets.asked) == 2
    session = web.start(web.tickets.asked[1])["session"]
    web.post(f"jobs/{ones[1]['job_id']}/cancel", 200)
    assert web.ask("heartbeat", session) == {"continue": False} and len(web.tickets.asked) == 2  # It still calculates.
    for _ in range(2):
        assert web.ask("finish", session, error="job_cancelled") == {"accepted": True}
    assert len(web.tickets.asked) == 3 and web.job(ones[1]["job_id"])["state"] == "cancelled"


def test_a_container_that_fetches_its_job_gets_one_at_a_time_and_none_while_all_are_busy(tmp_path, storage):
    web = Web(tmp_path, storage, cpu_containers=1)
    web.app.state.spawner = None
    ones = [web.analysis()["job_id"] for _ in range(2)]

    def claim(status=200, nonce="n", following=False, **changed):
        ticket = tickets.make(KEY, {"use": "claim", "env": "staging", "pool": "cpu", "probe": False, "exp": 9e9, **changed})
        answer = web.client.post(WORKER + "claim", json={"worker": {"nonce": nonce}, "next": following}, headers={"authorization": f"Bearer {ticket}"})
        assert answer.status_code == status, answer.text
        return answer.json() if status != 204 else None

    first, again = claim(), claim()
    assert first["job"] == again["job"] == ones[0] and web.job(ones[1])["state"] == "queued"
    claim(204, nonce="another container")  # One runs at once.
    for wrong in ({"use": "start"}, {"env": "production"}, {"exp": 1}):
        claim(401, **wrong)
    web.ask("finish", first["session"], error="job_memory_limit", next=True)
    following = claim(nonce="the next")
    assert following["job"] == ones[1]
    # Those that wait for the storage are tried only by a container that the maintenance has started.
    web.ask("finish", following["session"], error="storage_unavailable", next=True)
    claim(204, nonce="third")
    claim(204, nonce="third", following=True, probe=True)  # and by it only once
    assert claim(nonce="third", probe=True)["job"] == ones[1]


def test_the_jobs_that_become_free_with_an_end_get_containers_besides_the_one_that_goes_on(tmp_path, storage):
    web = Web(tmp_path, storage, cpu_containers=3)
    ones = [web.analysis()["job_id"] for _ in range(3)]
    session = web.start(web.tickets.asked[0])["session"]
    with web.store.transaction() as conn:  # The other two are ready again.
        conn.execute(update(jobs).where(jobs.c.id.in_(ones[1:])).values(state="queued", lease=None, lease_until=None, started=None))
    object.__setattr__(web.settings, "dispatch_mode", "pull")
    woken = []
    web.app.state.spawner = SimpleNamespace(wake=lambda pool, ticket: woken.append(pool))
    web.ask("finish", session, error="job_memory_limit", next=True)
    assert woken == ["cpu"]


def test_a_job_whose_bundle_cannot_be_made_fails_and_says_why(web, monkeypatch):
    def damaged(store, job):
        raise StoredFileDamaged("lab_mismatch")

    queued = web.analysis()
    monkeypatch.setattr(worker_routes, "job_bundle", damaged)
    web.start(web.tickets.asked[0], 409)
    job = web.job(queued["job_id"])
    assert job["state"] == "failed" and job["error"] == "stored_file_damaged"


@pytest.mark.parametrize("fault, status", [(HTTPException(503, "busy_try_again"), 503), (OperationalError("", {}, Exception()), 500)])
def test_a_database_that_is_busy_ends_no_job(web, monkeypatch, fault, status):
    def busy(store, job):
        raise fault

    queued = web.analysis()
    (ticket,) = web.tickets.asked
    with monkeypatch.context() as patched:
        patched.setattr(worker_routes, "job_bundle", busy)
        web.start(ticket, status)
    assert web.job(queued["job_id"])["state"] == "running" and web.start(ticket)["job"] == queued["job_id"]


def test_a_job_whose_bundle_the_storage_does_not_give_waits_for_it(web, monkeypatch):
    def silent(store, job):
        raise StorageError("ReadTimeoutError")

    queued = web.analysis()
    monkeypatch.setattr(worker_routes, "job_bundle", silent)
    web.start(web.tickets.asked[0], 409)
    job = web.job(queued["job_id"])
    assert (job["state"], job["waiting"], job["attempts"]) == ("queued", "storage", 0)


def test_an_outcome_speaks_of_the_images_of_its_analysis_alone():
    revision = {"config": {"field_ids": ["a", "b"]}}
    right = {"version": 1, "measured": ["a"], "masks": {"a": "m"}, "failures": {"b": "code"}, "fields": {"a": {}}}
    assert worker_routes._outcome_of(right, revision) == right
    for wrong in (None, [], {}, {**right, "more": 1}, {**right, "measured": ["c"]}, {**right, "masks": {"c": "m"}}, {**right, "failures": []},
                  {**right, "measured": [["a"]]}, {**right, "version": "1"}):
        assert worker_routes._outcome_of(wrong, revision) is None
    assert worker_routes._outcome_of(right, None) is None
