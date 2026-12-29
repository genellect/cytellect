"""What starts the containers (cloud/spawner.py), with runners on threads of this computer, and with a library in the place of Modal's.

The runners ask the real routes over HTTP. Most of these jobs are not calculated: what a job does is in test_cloud_runner.py.
"""

import sys
import threading
import time
from collections import Counter
from dataclasses import replace
from types import SimpleNamespace

import pytest
from cytellect_api.cloud import cli, tickets
from cytellect_api.cloud.spawner import LocalSpawner, ModalSpawner, spawner_of
from cytellect_api.db import attempts, jobs
from cytellect_worker.cloud import runner as module
from cytellect_worker.cloud.runner import Runner
from fake_containers import KEY
from sqlalchemy import select, update
from test_cloud_publish import analysis_of, registered
from test_cloud_runner import QUICK, container, service, web  # noqa: F401


class Calculates:
    """In the place of run_bundle: notes who did what and how many were at work at once. The first waits for a second one, however slow
    the computer is."""

    def __init__(self, seconds=0.05):
        self.seconds, self.done, self.at_work, self.most, self.lock = seconds, [], 0, 0, threading.Lock()
        self.together = threading.Event()

    def __call__(self, root, work, session, cancel, memory_mb):
        with self.lock:
            self.at_work += 1
            self.most = max(self.most, self.at_work)
            self.done.append(work["job"])
            if self.at_work > 1:
                self.together.set()
        self.together.wait(30)
        time.sleep(self.seconds)
        with self.lock:
            self.at_work -= 1
        return module.Ended("job_memory_limit", None, None, 0)  # An end that needs no files.


def settled(web, ids, seconds=60):  # noqa: F811
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        states = Counter(web.job(one)["state"] for one in ids)
        if set(states) <= {"succeeded", "failed", "cancelled"}:
            return states
        time.sleep(0.05)
    raise AssertionError(states)


@pytest.mark.parametrize("mode", ["push", "pull"])
def test_eighteen_images_are_done_once_each_by_nine_containers(web, tmp_path, monkeypatch, mode):  # noqa: F811
    calculates = Calculates()
    monkeypatch.setattr(module, "run_bundle", calculates)
    object.__setattr__(web.settings, "cpu_containers", 9)
    object.__setattr__(web.settings, "dispatch_mode", mode)
    spawner = LocalSpawner(web.base, lambda folder: Runner(folder, waits=QUICK, warm=False), tmp_path / "containers", 9, idle=0.5)
    fields = [registered(web, index, "A", 2) for index in range(18)]
    try:
        web.app.state.spawner = spawner
        ids = [web.post(f"workspaces/{web.id}/region-analyses", json=analysis_of([field]))["job_id"] for field in fields]
        assert settled(web, ids) == {"failed": 18}
        assert Counter(calculates.done) == dict.fromkeys(ids, 1) and 2 <= calculates.most <= 9
        with web.store.read() as conn:
            tries = conn.execute(select(attempts.c.job_id).where(attempts.c.job_id.in_(ids))).scalars().all()
            assert conn.execute(select(jobs.c.id).where(jobs.c.id.in_(ids), jobs.c.attempts != 1)).all() == []
        assert Counter(tries) == dict.fromkeys(ids, 1)
        for thread in spawner.threads:  # None waits for ever.
            thread.join(30)
            assert not thread.is_alive()
    finally:
        web.app.state.spawner = web.tickets
        object.__setattr__(web.settings, "cpu_containers", 1)
        object.__setattr__(web.settings, "dispatch_mode", "push")


def test_a_container_that_fetches_its_jobs_does_real_ones_until_there_is_none(web, container):  # noqa: F811
    object.__setattr__(web.settings, "dispatch_mode", "pull")
    woken = []
    web.app.state.spawner = SimpleNamespace(wake=lambda pool, ticket: woken.append((pool, ticket)))
    try:
        ids = [web.analysis()["job_id"] for _ in range(3)]
        (pool, ticket) = woken[0]
        assert pool == "cpu"
        before = len(woken)
        web.front.lose.add("claim")  # Asked again it gets the job that it has.
        assert container.pull(ticket, web.base) == "ok"
        assert settled(web, ids) == {"succeeded": 3} and web.front.asked.count("claim") == 5
        # While it goes on, no other one is started for the jobs that it fetches itself.
        assert len(woken) == before
    finally:
        web.app.state.spawner = web.tickets
        object.__setattr__(web.settings, "dispatch_mode", "push")


def test_a_container_that_fetches_its_jobs_ends_before_its_ticket_does(web, container):  # noqa: F811
    """Its last end says that it does not go on: another container is started for the jobs that wait."""
    object.__setattr__(web.settings, "dispatch_mode", "pull")
    woken = []
    web.app.state.spawner = SimpleNamespace(wake=lambda pool, ticket: woken.append(ticket))
    try:
        first, second = (web.analysis()["job_id"] for _ in range(2))
        with web.store.transaction() as conn:
            now = web.store.now(conn)
        short = tickets.make(KEY, {"use": "claim", "env": "staging", "pool": "cpu", "probe": False, "exp": int(now + 30)})
        woken.clear()
        assert container.pull(short, web.base) == "ok" and web.front.asked.count("claim") == 1
        assert (web.job(first)["state"], web.job(second)["state"], len(woken)) == ("succeeded", "queued", 1)
        assert container.pull(woken[0], web.base) == "ok" and web.job(second)["state"] == "succeeded"
    finally:
        web.app.state.spawner = web.tickets
        object.__setattr__(web.settings, "dispatch_mode", "push")


def test_a_container_that_tries_the_storage_tries_it_once(web, container, monkeypatch):  # noqa: F811
    object.__setattr__(web.settings, "dispatch_mode", "pull")
    monkeypatch.setattr(module, "send", lambda *_arguments: (_ for _ in ()).throw(module.StorageError("no_answer")))
    web.app.state.spawner = None
    try:
        queued = web.analysis()["job_id"]
        with web.store.transaction() as conn:
            conn.execute(update(jobs).where(jobs.c.id == queued).values(waiting="storage"))
            now = web.store.now(conn)
        probe = tickets.make(KEY, {"use": "claim", "env": "staging", "pool": "cpu", "probe": True, "exp": int(now + 900)})
        assert container.pull(probe, web.base) == "ok"
        assert web.front.asked.count("claim") == 2 and web.front.asked.count("finish") == 1
        assert (web.job(queued)["state"], web.job(queued)["waiting"]) == ("queued", "storage")
    finally:
        web.app.state.spawner = web.tickets
        object.__setattr__(web.settings, "dispatch_mode", "push")
        web.post(f"jobs/{queued}/cancel", 200)


class Library:
    """As much of `modal` as is used."""

    def __init__(self):
        self.calls, self.placed = [], {"Cpu", "Gpu"}
        library = self

        class Method:
            def __init__(self, name):
                self.name = name

            def spawn(self, *arguments):
                library.calls.append((self.name, *arguments))
                return SimpleNamespace(object_id="fc-1")

        class Cls:
            def __init__(self, app, name):
                self.app, self.name = app, name

            @classmethod
            def from_name(cls, app, name):
                return cls(app, name)

            def __call__(self):
                return SimpleNamespace(run=Method(f"{self.app}/{self.name}.run"), pull=Method(f"{self.app}/{self.name}.pull"))

            def hydrate(self):
                if self.name not in library.placed:
                    raise LookupError(f"{self.name} of the account a-secret-name")

        self.Cls = Cls


def test_modal_gets_a_ticket_and_an_address_and_is_loaded_when_it_is_needed(web, monkeypatch):  # noqa: F811
    monkeypatch.delenv("MODAL_TOKEN_ID", raising=False)
    assert spawner_of(web.settings) is None
    monkeypatch.setenv("MODAL_TOKEN_ID", "ak-of-nobody")
    monkeypatch.setitem(sys.modules, "modal", None)
    spawner = spawner_of(web.settings)
    assert isinstance(spawner, ModalSpawner)
    library = Library()
    monkeypatch.setitem(sys.modules, "modal", library)
    assert spawner.spawn("cpu", "a ticket") == "fc-1"
    spawner.wake("cpu", "another")
    address = web.settings.app_origin
    assert library.calls == [("cytellect-analysis/Cpu.run", "a ticket", address), ("cytellect-analysis/Cpu.pull", "another", address)]


def test_the_check_says_whether_the_containers_are_placed(web, monkeypatch):  # noqa: F811
    library = Library()
    monkeypatch.setitem(sys.modules, "modal", library)
    monkeypatch.delenv("MODAL_TOKEN_ID", raising=False)
    with pytest.raises(cli.NotReady, match="modal_token_missing"):
        cli.check_workers(web.settings)
    monkeypatch.setenv("MODAL_TOKEN_ID", "ak-of-nobody")
    cli.check_workers(web.settings)
    library.placed.remove("Gpu")
    cli.check_workers(replace(web.settings, gpu_containers=0))  # Nothing asks for one there.
    with pytest.raises(LookupError) as missing:
        cli.check_workers(web.settings)
    assert cli.described(missing.value) == "LookupError"  # and nothing of the account
