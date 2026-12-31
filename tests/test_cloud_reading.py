"""An import of the Web service from the choice of its files to its images: a container reads it (cytellect_worker/cloud/reading.py), which
talks over HTTP with the API (cytellect_api/cloud/reading.py) and with a storage on this computer (fake_s3.py), and has neither the address
of the database nor a key.

What holds for an import on a PC holds here: tests of test_import_worker.py are done once more, with a container in the place of the
worker. The files of the makers are the registered public ones (fixtures/public/formats), the planes made here synthetic (合成) numbers."""

import json
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
import test_import_worker as on_a_pc
import uvicorn
from cytellect_api.cloud import job_queue, tickets, worker_routes
from cytellect_api.cloud import reading as asked
from cytellect_api.cloud.dispatch import dispatch
from cytellect_api.db import (
    attempts,
    fields,
    imports,
    jobs,
    replaced_fields,
    uid,
    usage_ledger,
    waiting_fields,
)
from cytellect_worker import imports as worker
from cytellect_worker.cloud import reading, runner
from fake_containers import KEY
from fake_s3 import FakeS3
from sqlalchemy import select, update
from test_cloud_app import service, signed_in
from test_cloud_arrivals import put
from test_cloud_runner import QUICK, Lossy, alone
from test_cloud_worker_routes import Tickets
from test_import_worker import CLIENT_ID, FORMATS, stack, tiff
from test_supervision import ended


class Client:
    """The requests of the tests of a PC, from a person of the Web service."""

    def __init__(self, app):
        self.app, self._own = app, signed_in(app)

    def __getattr__(self, method):
        def request(url, headers=None, **more):
            return getattr(self._own, method)(url, **more)
        return request


class CloudLab(on_a_pc.Lab):
    keeps = True

    def __init__(self, app, storage, front, base, folder):
        client = Client(app)
        super().__init__(client, app.state.store, client.post("/v1/workspaces", json={"title": "images"}).json()["id"])
        self.storage, self.front, self.base, self.folder = storage, front, base, folder
        self.tickets = app.state.spawner

    def choose(self, files, start=True, **more):
        self.number += 1
        view = self.client.post(f"/v1/workspaces/{self.wid}/imports", json={
            "client_import_id": f"{CLIENT_ID[:-2]}{self.number:02}", "files": [{"path": path, "bytes": len(content)} for path, content in files], **more})
        assert view.status_code == 202, view.text
        self.send(view.json()["id"], {number: content for number, (_, content) in enumerate(files) if content})
        return self.start(view.json()["id"]) if start else view.json()

    def send(self, iid, contents):
        for one in self.client.post(f"/v1/workspaces/{self.wid}/imports/{iid}/addresses", json={"numbers": [*contents]}).json():
            for part in one["parts"]:
                assert put(part, contents[one["number"]][part["offset"]:part["offset"] + part["bytes"]]) == 200
        answer = self.client.post(f"/v1/workspaces/{self.wid}/imports/{iid}/arrived", json={"numbers": [*contents]})
        assert [one["received"] for one in answer.json()] == [len(content) for content in contents.values()]

    def container(self):
        """What becomes of the next ticket."""
        own = runner.Runner(self.folder / uid(), waits=QUICK, warm=False)
        try:
            return own.do(self.tickets.asked.pop(0), self.base)
        finally:
            own.close()

    def read(self, iid):
        assert self.container() == "ok", self.job(iid)["error"]
        return self.view(iid)

    def job(self, iid):
        with self.store.read() as conn:
            return dict(conn.execute(select(jobs).where(jobs.c.revision_id == iid).order_by(jobs.c.created.desc()).limit(1)).mappings().one())

    def hand_over(self):
        """As the maintenance does."""
        dispatch(self.store, self.client.app.state.settings, self.tickets)

    def array(self, row, name):
        return np.load(self.store.files.field(self.wid, row["id"], name))

    def whole(self):
        """Every image has all its files, as its row says them."""
        rows = [*self.store.rows(fields, workspace_id=self.wid), *self.store.rows(replaced_fields, workspace_id=self.wid)]
        for row in rows:
            assert row["storage"] and not self.store.files.lacks(row["storage"])
            for name in row["storage"]:
                assert self.store.files.field(self.wid, row["id"], name).is_file()  # compared with its hash
        return len(rows)


lab, without_the_general_reader = on_a_pc.lab, on_a_pc.without_the_general_reader  # fixtures


@pytest.fixture
def web(tmp_path, monkeypatch):
    pytest.importorskip("boto3")
    monkeypatch.setattr(worker, "RESERVE_BYTES", 0)
    monkeypatch.setattr(reading, "RESERVE_BYTES", 0)
    monkeypatch.setattr(reading, "END_WAITS", QUICK)
    with FakeS3() as storage:
        app = service(tmp_path / "web", dispatch_mode="push", ticket_key=KEY, **storage.settings)
        app.state.spawner = Tickets()
        front = Lossy(app)
        server = uvicorn.Server(uvicorn.Config(front, host="127.0.0.1", port=0, log_level="error", lifespan="off"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            time.sleep(0.01)
        yield CloudLab(app, storage, front, f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}", tmp_path / "containers")
        server.should_exit = True
        thread.join()
        app.state.store.engine.dispose()


# As on a PC

@pytest.fixture
def bench(web, monkeypatch):
    monkeypatch.setattr(on_a_pc, "send", lambda client, wid, iid, number, content: web.send(iid, {number: content}))
    return web


test_a_folder_that_belongs_to_a_file_is_added_and_the_rest_is_not_read_again = on_a_pc.test_a_folder_that_belongs_to_a_file_is_added_and_the_rest_is_not_read_again
test_the_files_of_a_set_in_a_zip_find_each_other = on_a_pc.test_the_files_of_a_set_in_a_zip_find_each_other
test_another_way_to_read_takes_the_place_of_the_fields = on_a_pc.test_another_way_to_read_takes_the_place_of_the_fields_and_keeps_what_was_said_about_them
test_files_that_are_put_together_later_leave_one_field = on_a_pc.test_files_that_are_put_together_later_leave_one_field
test_what_was_set_aside_can_be_used_and_taken_back = on_a_pc.test_what_was_set_aside_can_be_used_and_taken_back
test_two_images_that_were_chosen_by_one_path_are_two_fields = on_a_pc.test_two_images_that_were_chosen_by_one_path_are_two_fields
test_colours_keep_their_ids_over_the_imports_of_a_workspace = on_a_pc.test_colours_keep_their_ids_over_the_imports_of_a_workspace


def said(lab, iid):
    """What the database says of an import and its images, but for what is another number or time each time."""
    record = lab.store.one(imports, id=iid)
    rows = sorted(lab.store.rows(fields, workspace_id=lab.wid), key=lambda row: row["position"])
    names = {row["id"]: str(row["position"]) for row in rows} | {iid: "import"}

    def same(value):
        if isinstance(value, dict):
            return {names.get(key, key): same(one) for key, one in value.items()}
        return [same(one) for one in value] if isinstance(value, list | tuple) else names.get(value, value) if isinstance(value, str) else value

    return ([same({name: value for name, value in row.items() if name not in ("workspace_id", "storage")}) for row in rows],
            same({name: record[name] for name in ("files", "plan", "choices", "revised", "listed", "version", "progress", "found", "seen")}))


def test_a_container_makes_the_images_of_a_pc(web, lab):
    """OS-03: the files of the makers, a stack, and pictures that belong together. Every row and every value."""
    pc = on_a_pc.Lab(*lab)
    files = [(path.name, path.read_bytes()) for path in sorted(FORMATS.iterdir()) if path.suffix != ".json"]
    files += [("Z/stack.tif", stack(colours=3)[0]), ("A/one_ch00.tif", tiff(20, 24)[0]), ("A/one_ch01.tif", tiff(20, 24)[0]), ("notes.txt", b"a day")]
    there, here = pc.choose(files), web.choose(files)
    there, here = pc.read(there["id"]), web.read(here["id"])
    assert here["state"] == there["state"] == "done" and here["progress"] == there["progress"] and len(here["fields"]) > 6
    ours, theirs = said(web, here["id"]), said(pc, there["id"])
    assert ours[0] == theirs[0]
    assert ours[1] == theirs[1]
    for row, other in zip(sorted(web.store.rows(fields), key=lambda row: row["position"]), sorted(pc.store.rows(fields), key=lambda row: row["position"]), strict=True):
        for name in row["storage"]:
            assert web.store.files.field(web.wid, row["id"], name).read_bytes() == pc.store.files.field(pc.wid, other["id"], name).read_bytes(), name
    assert web.whole() == len(here["fields"])
    # The hash of each chosen file is known from now on, and nothing of an image is under a name of the researcher's.
    assert all(entry["sha256"] for entry in web.store.one(imports, id=here["id"])["storage"].values())
    assert not [key for key in web.storage.objects if "one" in key or "alexa" in key.lower()]
    [paid] = web.store.rows(usage_ledger)
    assert paid["state"] == "settled" and paid["seconds"] > 0 and web.job(here["id"])["lease_until"] == 0
    assert not [*web.folder.rglob("import/*")]


# Where it stops

def interrupted(web, iid):
    """Its container is gone without a word, and the time after which it is taken back is over."""
    with web.store.transaction() as conn:
        conn.execute(update(jobs).where(jobs.c.revision_id == iid, jobs.c.state == "running").values(lease_until=1.0))
    web.hand_over()


@pytest.mark.parametrize("lost", ["reading", "outputs", "finish", "start"])
def test_an_answer_that_is_lost_changes_nothing(web, monkeypatch, lost):
    """Each answer once: the same is asked again."""
    view = web.choose([("a.tif", tiff(16, 16)[0]), ("b.tif", tiff(16, 18)[0])])
    real, before = runner.Service.ask, []

    def ask(service, route, body, *how):
        what = (route, *body) if route == "reading" else (route,)
        if route == lost and what not in before:
            before.append(what)
            web.front.lose = {route}
        return real(service, route, body, *how)

    monkeypatch.setattr(runner.Service, "ask", ask)
    view = web.read(view["id"])
    assert (view["state"], [one["name"] for one in view["fields"]], view["progress"]["read"]) == ("done", ["a", "b"], 2)
    assert len(before) == (4 if lost == "reading" else 1) and web.whole() == 2 and len(web.store.rows(attempts)) == 1


def test_a_container_that_disappears_between_two_words_leaves_what_it_has_told(web, monkeypatch):
    view = web.choose([("a.tif", tiff(16, 16)[0]), ("b.tif", tiff(16, 18)[0]), ("c.tif", tiff(16, 20)[0])])
    real, told = reading.RemoteBook.add, []

    class Gone(BaseException):
        pass

    def add(book, found, read, now):
        if told:  # the files of the second one are sent, and nobody hears of it
            raise Gone
        told.append(found["id"])
        real(book, found, read, now)

    monkeypatch.setattr(reading.RemoteBook, "add", add)
    with pytest.raises(Gone):
        web.container()
    monkeypatch.setattr(reading.RemoteBook, "add", real)
    first = web.store.rows(fields)
    assert [row["id"] for row in first] == told and web.job(view["id"])["state"] == "running" and not web.tickets.asked
    interrupted(web, view["id"])
    view = web.read(view["id"])
    assert (view["state"], sorted(one["name"] for one in view["fields"])) == ("done", ["a", "b", "c"]) and web.whole() == 3
    assert told[0] in {row["id"] for row in web.store.rows(fields)} and web.job(view["id"])["attempts"] == 2


def test_the_words_of_a_container_whose_job_another_one_has_change_nothing(web, monkeypatch):
    view = web.choose([("a.tif", tiff(16, 16)[0])])
    real, second = reading.RemoteBook.add, []

    def add(book, found, read, now):
        if not second:
            second.append(None)
            interrupted(web, view["id"])
            monkeypatch.setattr(reading.RemoteBook, "add", real)
            second[0] = web.container()
        real(book, found, read, now)

    monkeypatch.setattr(reading.RemoteBook, "add", add)
    assert web.container() == "refused" and second == ["ok"]
    view = web.view(view["id"])
    assert (view["state"], len(view["fields"]), web.whole()) == ("done", 1, 1)


def while_it_reads(monkeypatch, what):
    """Does `what` once, after the files are there and before the first is opened."""
    real, done = reading.RemoteBook.request, []

    def request(book, ready, made):
        found = real(book, ready, made)
        if not done:
            done.append(None)
            what()
        return found

    monkeypatch.setattr(reading.RemoteBook, "request", request)
    monkeypatch.setattr(reading, "LOOK_SECONDS", 0.2)


def test_a_file_that_is_taken_out_while_it_is_read_is_no_image(web, monkeypatch):
    on_a_pc.slow_reader(monkeypatch)
    view = web.choose([("a.tif", tiff(16, 16)[0]), ("hangs.tif", tiff(16, 18)[0])])

    def take_out():
        def later():
            time.sleep(2)
            assert web.client.delete(f"/v1/workspaces/{web.wid}/imports/{view['id']}/files/1").status_code == 200
        threading.Thread(target=later, daemon=True).start()

    while_it_reads(monkeypatch, take_out)
    view = web.read(view["id"])
    assert (view["state"], [one["name"] for one in view["fields"]], view["without_picture"]) == ("done", ["a"], []) and web.whole() == 1


def test_another_arrangement_that_is_asked_for_meanwhile_is_read_by_the_same_container(web, monkeypatch):
    view = web.choose([("a.tif", tiff(16, 16)[0]), ("b.tif", tiff(16, 16)[0])])
    path = f"/v1/workspaces/{web.wid}/imports/{view['id']}/files"
    while_it_reads(monkeypatch, lambda: web.client.post(path, json={"files": [{"path": "c.tif", "bytes": 0}]}) and web.start(view["id"]))
    view = web.read(view["id"])
    assert (view["state"], [one["name"] for one in view["fields"]]) == ("done", ["a", "b"]) and web.whole() == 2 and not web.tickets.asked


@pytest.mark.parametrize("how", ["cancelled", "deleted"])
def test_an_import_that_nobody_wants_any_more_stops_and_frees_its_place(web, monkeypatch, how):
    view = web.choose([("a.tif", tiff(16, 16)[0])])

    def end():
        if how == "cancelled":
            assert web.client.post(f"/v1/jobs/{view['job_id']}/cancel").status_code == 200
        else:
            assert web.client.delete(f"/v1/workspaces/{web.wid}").status_code == 200

    while_it_reads(monkeypatch, end)
    assert web.container() == "failed" and not web.store.rows(fields)
    job = web.job(view["id"])
    assert (job["state"], job["lease_until"]) == ("cancelled", 0)


def test_a_hash_is_noted_once_and_only_for_the_copy_that_was_read(web):
    """The file is sent anew, as nothing could be read of it, while a container still has the copy before."""
    view = web.choose([("a.tif", b"II*\0" + bytes(40))])
    service = runner.Service(web.base, web.tickets.asked.pop(), QUICK)
    service.ticket = service.ask("start", {"worker": {"nonce": "n", "reading": asked.VERSION}})["session"]
    [file] = service.ask("reading", {"addresses": [[0, 0]]})["files"]
    assert (file["copy"], file["sha256"], file["codec"]) == (0, None, "none")
    record = web.store.one(imports, id=view["id"])
    with web.store.transaction() as conn:
        conn.execute(update(imports).where(imports.c.id == view["id"]).values(
            files=[{**record["files"][0], "copy": 1}], storage={"0": {**record["storage"]["0"], "copy": 1}}))

    def noted(copy, digit):
        service.ask("reading", {"news": {"hashes": [{"number": 0, "copy": copy, "sha256": digit * 64}]}})
        return web.store.one(imports, id=view["id"])["storage"]["0"]["sha256"]

    assert [noted(0, "a"), noted(1, "b"), noted(1, "b"), noted(1, "c")] == [None, "b" * 64, "b" * 64, "b" * 64]


def test_a_storage_that_does_not_answer_leaves_the_import_waiting(web, monkeypatch):
    view = web.choose([("a.tif", tiff(16, 16)[0])])
    with monkeypatch.context() as patched:
        patched.setattr(runner, "send", lambda *_arguments: (_ for _ in ()).throw(runner.StorageError("no_answer")))
        assert web.container() == "failed"
    job = web.job(view["id"])
    assert (job["state"], job["waiting"], job["attempts"]) == ("queued", "storage", 0)


def test_what_is_not_the_file_that_was_read_before_is_not_opened(web):
    view = web.read(web.choose([("a.tif", tiff(16, 16)[0])])["id"])
    [key] = [entry["key"] for entry in web.store.one(imports, id=view["id"])["storage"].values()]
    kept = web.storage.objects[key]
    kept.data = kept.data[:-1] + bytes([kept.data[-1] ^ 1])
    web.start(view["id"])
    assert web.container() == "failed" and web.job(view["id"])["error"] == "stored_file_damaged" and web.whole() == 1


# The time of a run

def short(monkeypatch, seconds):
    """So long a container may read before it has to say that another one goes on."""
    monkeypatch.setattr(runner, "IMPORT_SPARE", 540.0 - seconds)
    monkeypatch.setattr(job_queue, "import_seconds", lambda conn, iid: 540)
    monkeypatch.setattr(worker, "WIDE_SECONDS", 6.0)


def test_an_import_whose_time_is_over_goes_on_in_another_container(web, monkeypatch):
    """With the images that it has, and without the file that has taken the whole time. That one is read once more with all others done, and
    then given up: no container begins at zero for ever."""
    on_a_pc.slow_reader(monkeypatch)
    short(monkeypatch, 12)
    view = web.choose([("a.tif", tiff(16, 16)[0]), ("hangs.tif", tiff(16, 18)[0]), ("z.tif", tiff(16, 20)[0])])
    ends = []
    while web.tickets.asked:  # each end hands over what is next
        ends.append(web.container())
        job = web.job(view["id"])
        assert len(ends) < 8 and job["attempts"] <= 1
    view = web.view(view["id"])
    assert view["state"] == "done" and sorted(one["name"] for one in view["fields"]) == ["a", "z"] and web.whole() == 2
    assert [one["why"] for one in view["without_picture"]] == ["time"] and ends[-1] == "ok" and set(ends[:-1]) == {"failed"}
    assert "carried" not in web.job(view["id"])["payload"]


def program(monkeypatch, line):
    """The process that opens the files, where `line` comes first for each."""
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-c", on_a_pc.READER.replace("    return whole(path, within)", f"    {line}\n    return whole(path, within)")))


def to_the_end(web, view, most=8):
    ends = []
    while web.tickets.asked:
        ends.append(web.container())
        assert len(ends) < most
    return ends, web.view(view["id"])


def test_a_file_that_was_opened_shortly_before_the_end_is_read_by_the_next_container(web, monkeypatch):
    """It needs more than usual, and has had no time yet: nothing is said of it."""
    on_a_pc.slow_reader(monkeypatch)
    short(monkeypatch, 30)
    program(monkeypatch, "path.name.startswith('large') and time.sleep(4)")
    view, real, done = web.choose([("a.tif", tiff(16, 16)[0]), ("large.tif", tiff(16, 18)[0])]), worker.Pass.run, []

    def run(self, reader, wide=False, again=""):
        if wide and not done:
            done.append(self)
            heard = self._read

            def read(*given):
                self.book.end = time.monotonic() + 2.5  # a process has its libraries, and has just opened the file
                return heard(*given)
            self._read = read
        return real(self, reader, wide, again)

    monkeypatch.setattr(worker.Pass, "run", run)
    ends, view = to_the_end(web, view)
    assert ends == ["failed", "ok"] and sorted(one["name"] for one in view["fields"]) == ["a", "large"] and not view["without_picture"] and web.whole() == 2


def test_a_file_that_takes_all_the_time_of_a_container_is_given_up_though_it_goes_on(web, monkeypatch):
    """It is not silent. The next container would come no further with it."""
    short(monkeypatch, 8)
    monkeypatch.setattr(reading, "NEARLY", 0.4)
    alive = """[(time.sleep(0.2), print('{"alive": true}', flush=True)) for _ in range(300 if path.name.startswith('long') else 0)]"""
    program(monkeypatch, alive)
    ends, view = to_the_end(web, web.choose([("a.tif", tiff(16, 16)[0]), ("long.tif", tiff(16, 18)[0])]))
    assert view["state"] == "done" and [one["name"] for one in view["fields"]] == ["a"] and [one["why"] for one in view["without_picture"]] == ["time"]
    assert len(ends) <= 4


def test_containers_of_whose_time_nothing_comes_are_not_followed_by_others_for_ever(web, monkeypatch):
    on_a_pc.slow_reader(monkeypatch)
    short(monkeypatch, 3)
    monkeypatch.setattr(reading, "NEARLY", 2)
    ends, view = to_the_end(web, web.choose([("hangs.tif", tiff(16, 18)[0])]))
    assert len(ends) <= reading.IDLE + 1 and (view["state"], view["problem"]["code"]) == ("failed", "job_time_limit")


def another_height(web, count=3):
    """Images that are there, and the import that reads them all in another way."""
    view = web.read(web.choose([(f"s{number}.tif", stack()[0]) for number in range(count)])["id"])
    before = {row["id"] for row in web.store.rows(fields)}
    assert web.change({"field_id": min(before), "reading": {"heights": {"mode": "plane", "first": 1}}}).status_code < 300
    return view, before


def test_the_end_of_a_reading_that_does_not_come_through_is_no_reason_to_read_again(web, monkeypatch):
    """The images wait in the database: the next container reads nothing and sends nothing. The import does not go on so for ever, and says
    what to do; when it is started again, nothing is read or sent either."""
    monkeypatch.setattr(job_queue, "RETURNS", 2)
    view, before = another_height(web)
    real, brought, bring = reading.RemoteBook.finish, [], reading.RemoteBook.bring

    def unheard(book, *_arguments):
        book._all_sent()  # as the end begins
        raise runner.StorageError("no_answer")

    monkeypatch.setattr(reading.RemoteBook, "bring", lambda book, found, folder: brought.append(found["key"]) or bring(book, found, folder))
    with monkeypatch.context() as patched:
        patched.setattr(reading.RemoteBook, "finish", unheard)
        states = []
        for _ in range(3):
            assert web.container() == "failed"
            states.append((web.job(view["id"])["state"], web.job(view["id"])["waiting"], len(web.storage.objects), {row["id"] for row in web.store.rows(fields)} == before))
            dispatch(web.store, web.client.app.state.settings, web.tickets, probe=True)
    assert states[0][:2] == states[1][:2] == ("queued", "storage") and states[2][0] == "failed" and {state[2:] for state in states} == {(states[0][2], True)}
    failed = web.view(view["id"])
    assert failed["problem"]["code"] == "storage_unavailable" and "もう一度読む" in failed["problem"]["next"] and len(brought) == 3 and real is reading.RemoteBook.finish
    web.client.post(f"/v1/workspaces/{web.wid}/imports/{view['id']}/start")
    view = web.read(view["id"])
    assert len(brought) == 3 and len(web.storage.objects) == states[0][2]
    assert view["state"] == "done" and before.isdisjoint(row["id"] for row in web.store.rows(fields)) and web.whole() == 6 and not web.store.rows(waiting_fields)


def test_an_exchange_whose_answers_are_all_lost_was_done_once(web, monkeypatch):
    view, before = another_height(web)
    real = runner.Service.ask

    def ask(service, route, body, *how):
        if "end" in body:
            web.front.lose = {"reading"}
        return real(service, route, body, *how)

    front = web.front.__class__.__call__

    async def always(self, scope, receive, send):
        lose = "reading" in self.lose
        await front(self, scope, receive, send)
        if lose:
            self.lose.add("reading")

    monkeypatch.setattr(web.front.__class__, "__call__", always)
    monkeypatch.setattr(runner.Service, "ask", ask)
    assert web.container() == "failed"  # it has heard nothing
    web.front.lose = set()
    view = web.view(view["id"])
    assert (view["state"], len(view["fields"]), web.whole()) == ("done", 3, 6) and before.isdisjoint(row["id"] for row in web.store.rows(fields))
    assert web.job(view["id"])["state"] == "succeeded" and not web.tickets.asked


@pytest.mark.parametrize("waits", [False, True])
@pytest.mark.parametrize("fault", ["gone", "another"])
def test_an_image_has_a_row_only_when_its_files_are_there_and_are_its_own(web, monkeypatch, fault, waits):
    if waits:
        view, before = another_height(web, 1)
    else:
        view, before = web.choose([("a.tif", tiff(16, 16)[0])]), set()
    real, there = reading.RemoteBook.bring, {*web.storage.objects}

    def bring(book, found, folder):
        real(book, found, folder)
        if fault == "gone":
            del web.storage.objects[min(web.storage.objects.keys() - there)]
        else:
            [array, *_] = found["image_info"]["channel_arrays"].values()
            array["sha256"] = "0" * 64

    monkeypatch.setattr(reading.RemoteBook, "bring", bring)
    assert web.container() == "failed" and web.job(view["id"])["error"] == "import_failed"
    assert {row["id"] for row in web.store.rows(fields)} == before and not web.store.rows(waiting_fields)


def test_images_that_wait_for_the_end_go_from_one_container_to_the_next(web, monkeypatch):
    """Those that take the place of others are sent before the end, and named by it."""
    whole, _ = stack(heights=4)
    view = web.read(web.choose([("Z/stack.tif", whole)])["id"])
    [before] = web.store.rows(fields)
    web.change({"field_id": before["id"], "reading": {"heights": {"mode": "plane", "first": 1}}})
    real, stopped = reading.RemoteBook.finish, []

    def finish(book, end, alive):
        if not stopped:
            stopped.append(len(end["came"]))
            raise worker.TimeOver
        return real(book, end, alive)

    monkeypatch.setattr(reading.RemoteBook, "finish", finish)
    assert web.container() == "failed" and [row["picture"] for row in web.store.rows(waiting_fields)]
    sent = len(web.storage.objects)
    view = web.read(view["id"])
    [now] = web.store.rows(fields)
    assert stopped == [1] and view["state"] == "done" and now["id"] != before["id"] and len(web.storage.objects) == sent and web.whole() == 2


def test_files_that_cannot_be_fetched_in_time_are_not_fetched_for_ever(web, monkeypatch):
    view = web.choose([("a.tif", tiff(16, 16)[0])])
    monkeypatch.setattr(reading.RemoteBook, "goes_on", lambda book: (_ for _ in ()).throw(worker.TimeOver))
    assert web.container() == "failed" and web.job(view["id"])["state"] == "running" and len(web.tickets.asked) == 1
    assert web.container() == "failed"
    view = web.view(view["id"])
    assert (view["state"], view["problem"]["code"]) == ("failed", "job_time_limit") and "分けて" in view["problem"]["next"]


def test_what_has_no_room_is_named_and_the_rest_is_read(web, monkeypatch):
    files = [("a.tif", tiff(16, 16)[0]), ("large.tif", tiff(200, 200)[0]), ("b.tif", tiff(16, 18)[0])]
    monkeypatch.setattr(reading.shutil, "disk_usage", lambda folder: SimpleNamespace(total=60_000, used=30_000, free=30_000))
    view = web.read(web.choose(files)["id"])
    assert sorted(one["name"] for one in view["fields"]) == ["a", "b"]
    [left] = view["without_picture"]
    assert (left["why"], left["files"]) == ("too_much_at_once", ["large.tif"]) and "壊れ" not in left["reason"]


# What a container may say

def test_a_container_changes_no_image_of_another_workspace(web, monkeypatch):
    web.read(web.choose([("a.tif", tiff(16, 16)[0])])["id"])
    [theirs] = web.store.rows(fields, workspace_id=web.wid)
    with web.store.transaction() as conn:  # it left for another one, and could come back
        conn.execute(replaced_fields.insert().values(**theirs, replaced_by=None, replaced_at=1.0, said={}))
    web.wid = web.client.post("/v1/workspaces", json={"title": "another"}).json()["id"]
    view = web.choose([("a.tif", tiff(16, 16)[0])])
    monkeypatch.setattr(worker, "uid", lambda: theirs["id"])
    assert web.container() == "failed" and web.job(view["id"])["error"] == "import_failed"
    assert web.store.one(fields, id=theirs["id"]) == theirs and web.store.one(replaced_fields, id=theirs["id"]) is not None
    assert not web.store.rows(fields, workspace_id=web.wid)


def heights(web):
    return [row["image_info"]["reading"]["heights"]["mode"] for row in web.store.rows(fields)]


def added(web, iid, name, content):
    [one] = web.client.post(f"/v1/workspaces/{web.wid}/imports/{iid}/files", json={"files": [{"path": name, "bytes": len(content)}]}).json()
    web.send(iid, {one["number"]: content})
    return one["number"]


@pytest.mark.parametrize("how", ["taken out", "added", "another way"])
def test_images_that_wait_are_there_at_the_end_whatever_is_asked_for_meanwhile(web, monkeypatch, how):
    """The list of the files changes while the last one holds the reading: what was read for the exchange is still what is wanted, and is
    not read again. Another way to read is another request, for which nothing of it holds."""
    view, _ = another_height(web, 2)
    on_a_pc.slow_reader(monkeypatch)
    monkeypatch.setattr(worker.Limits, "usual", classmethod(lambda cls, _settings: cls(4000, 512, 8)))
    monkeypatch.setattr(worker, "WIDE_SECONDS", 6.0)
    monkeypatch.setattr(reading, "LOOK_SECONDS", 0.2)
    number = added(web, view["id"], "hang.tif", tiff(16, 16)[0])
    web.start(view["id"])
    real, waiting = reading.RemoteBook.wait, []

    def meanwhile():
        time.sleep(1.5)
        if how == "taken out":
            web.client.delete(f"/v1/workspaces/{web.wid}/imports/{view['id']}/files/{number}")
        elif how == "added":
            added(web, view["id"], "c.tif", stack()[0])
        else:
            web.change({"field_id": web.store.rows(fields)[0]["id"], "reading": {"heights": {"mode": "plane", "first": 2}}})

    def wait(book, found):
        real(book, found)
        waiting.append(found["key"])
        if len(waiting) == 2:
            threading.Thread(target=meanwhile, daemon=True).start()

    monkeypatch.setattr(reading.RemoteBook, "wait", wait)
    view = web.read(view["id"])
    assert view["state"] == ("receiving" if how == "added" else "done") and set(heights(web)) == {"plane"} and web.whole() and not web.store.rows(waiting_fields)
    assert len(waiting) == {"taken out": 2, "added": 2, "another way": 4}[how]


def test_a_later_stage_that_never_reaches_the_storage_ends_as_well(web, monkeypatch):
    """The end of the stage before it, with which nothing came, is no sign that the storage is reached."""
    on_a_pc.slow_reader(monkeypatch)
    monkeypatch.setattr(job_queue, "RETURNS", 2)
    view, real, rounds = web.choose([("a.tif", tiff(16, 16)[0]), ("large.tif", tiff(16, 18)[0])]), reading.RemoteBook.bring, []

    def bring(book, found, folder):
        if found["name"] == "large":
            raise runner.StorageError("no_answer")
        real(book, found, folder)

    monkeypatch.setattr(reading.RemoteBook, "bring", bring)
    while web.job(view["id"])["state"] != "failed" and len(rounds) < 6:
        rounds.append(web.container())
        dispatch(web.store, web.client.app.state.settings, web.tickets, probe=True)
    assert len(rounds) == 3 and web.view(view["id"])["problem"]["code"] == "storage_unavailable"


def with_the_end(web, monkeypatch, **changes):
    """A container that says something else at the end of its reading."""
    real = reading.RemoteBook._ask

    def ask(book, seconds=None, waits=None, **said):
        if "end" in said:
            said["end"] = {**said["end"], **{name: change(said["end"][name]) if callable(change) else change for name, change in changes.items()}}
        return real(book, seconds, waits, **said)

    monkeypatch.setattr(reading.RemoteBook, "_ask", ask)
    return web.container()


def elsewhere(web, table, workspace=None, **values):
    """A row like the one that is there, of another import: in another workspace, or in this one."""
    with web.store.transaction() as conn:
        row = dict(conn.execute(select(table).limit(1)).mappings().one())
        row |= {"id": uid(), "workspace_id": workspace or uid(), **({"client_import_id": uid()} if table is imports else {"import_id": uid()}), **values}
        conn.execute(table.insert().values(**row))
    return row["id"]


@pytest.mark.parametrize("own", [False, True])
def test_the_end_of_an_import_says_nothing_of_one_of_another_laboratory(web, monkeypatch, own):
    view = web.choose([("a.tif", tiff(16, 16)[0])])
    aside = {"id": "k", "why": "instead", "of": "x", "content": [], "instead": [], "others": [], "numbers": [0], "path": "p", "picture": None, "count": 1, "parts": []}
    other = elsewhere(web, imports, web.wid if own else None, found={"aside": [aside]})
    assert with_the_end(web, monkeypatch, returned=[{"of": other, "key": "k", "name": "said"}]) == "ok" and web.view(view["id"])["state"] == "done"
    assert web.store.one(imports, id=other)["found"]["aside"][0]["of"] == ("said" if own else "x")


@pytest.mark.parametrize("own", [False, True])
def test_the_end_of_an_import_changes_only_its_own_images(web, monkeypatch, own):
    """In another workspace none, and in its own those of another import only where it takes their places."""
    web.read(web.choose([("a.tif", tiff(16, 16)[0])])["id"])
    other = elsewhere(web, fields, web.wid if own else None, display_name="theirs", client_upload_id=None)
    web.choose([("b.tif", tiff(16, 18)[0])])
    facts = {"other_size": None, "absent": ["said"]}
    if own:
        assert with_the_end(web, monkeypatch, changed={other: {"name": "said", "facts": facts}}) == "ok"
    else:
        assert with_the_end(web, monkeypatch, changed={other: {"name": "said", "facts": facts}}, gone={other: {"why": "read", "instead": None}}, heirs={other: []}) == "ok"
    row = web.store.one(fields, id=other)
    assert row["display_name"] == "theirs" and not row["image_info"]["reading"].get("absent") and not web.store.rows(replaced_fields)


@pytest.mark.parametrize("what", ["came", "instead", "heirs"])
def test_an_end_that_names_images_that_are_not_there_is_refused_as_a_whole(web, monkeypatch, what):
    view, before = another_height(web, 1)
    [mine] = before
    # An image that waits for the end of another import, one of another workspace, and a number that nobody has.
    foreign = elsewhere(web, fields, client_upload_id=None)
    changes = {"came": {"came": lambda ids: [*ids, foreign]}, "instead": {"gone": {mine: {"why": "read", "instead": foreign}}}, "heirs": {"heirs": {mine: [uid()]}}}[what]
    assert with_the_end(web, monkeypatch, **changes) == "failed" and web.job(view["id"])["error"] == "import_failed"
    assert {row["id"] for row in web.store.rows(fields, workspace_id=web.wid)} == before and not web.store.rows(replaced_fields)


def test_images_that_wait_for_the_end_of_another_import_do_not_come_with_this_one(web, monkeypatch):
    view, before = another_height(web, 1)
    real, other = reading.RemoteBook.wait, []

    def wait(book, found):
        real(book, found)
        other.append(elsewhere(web, waiting_fields, web.wid))

    monkeypatch.setattr(reading.RemoteBook, "wait", wait)
    assert with_the_end(web, monkeypatch, came=lambda ids: [*ids, *other]) == "failed"
    assert {row["id"] for row in web.store.rows(fields)} == before and web.job(view["id"])["error"] == "import_failed"


@pytest.mark.parametrize("waits", [False, True])
@pytest.mark.parametrize("table", ["former", "waiting", "there"])
def test_an_image_does_not_take_the_number_of_another_one(web, monkeypatch, table, waits):
    """Not in its own workspace either: results speak of the image that has it. One that comes back says so (`back`)."""
    if waits:
        another_height(web, 1)
    else:
        web.read(web.choose([("a.tif", tiff(16, 16)[0])])["id"])
        web.choose([("b.tif", tiff(16, 18)[0])])
    if table == "waiting":
        with web.store.transaction() as conn:
            row = dict(conn.execute(select(fields).limit(1)).mappings().one())
            conn.execute(waiting_fields.insert().values(**{**row, "id": (taken := uid()), "import_id": uid()}, request="r", picture="k", found={}))
        kept = waiting_fields
    elif table == "former":
        with web.store.transaction() as conn:
            row = dict(conn.execute(select(fields).limit(1)).mappings().one())
            conn.execute(replaced_fields.insert().values(**{**row, "id": (taken := uid()), "client_upload_id": None}, replaced_by=None, replaced_at=1.0, said={}))
        kept = replaced_fields
    else:
        taken, kept = web.store.rows(fields)[0]["id"], fields
    before = web.store.one(kept, id=taken)
    monkeypatch.setattr(worker, "uid", lambda: taken)
    web.container()
    assert web.store.one(kept, id=taken) == before and len(web.store.rows(fields)) == 1


@pytest.mark.parametrize("how", ["cancelled", "failed"])
def test_an_image_that_waits_for_an_import_that_stopped_can_come_back_with_another(web, monkeypatch, how):
    """A file is read in its usual way, in another one, and is to be so again: its first image comes back, and waits when the import is
    stopped. The same file is chosen in a second import, which gives the image back. The first import goes on afterwards."""
    content = stack()[0]
    first = web.read(web.choose([("a.tif", content)])["id"])["id"]
    [image] = [row["id"] for row in web.store.rows(fields)]
    web.change({"field_id": image, "reading": {"heights": {"mode": "plane", "first": 1}}})
    web.read(first)
    web.change({"field_id": web.store.rows(fields)[0]["id"], "reading": None})
    with monkeypatch.context() as patched:
        patched.setattr(reading.RemoteBook, "finish", lambda *_arguments: (_ for _ in ()).throw(worker.TimeOver if how == "cancelled" else RuntimeError))
        assert web.container() == "failed"
    if how == "cancelled":
        assert web.client.post(f"/v1/jobs/{web.job(first)['id']}/cancel").status_code == 200 and web.container() == "refused"
    assert web.job(first)["state"] == how and [(row["id"], row["import_id"]) for row in web.store.rows(waiting_fields)] == [(image, first)]
    view = web.read(web.choose([("again.tif", content)])["id"])
    [aside] = view["aside"]
    assert web.arrange(view, use=[aside["id"]]).status_code == 202
    add, waited = reading.RemoteBook.add, []

    def twice(book, found, read, now):
        """First as an image that has to wait for the end of this import, too."""
        book._ask(news={"field": {**found, "waits": True}, "request": book._request})
        waited.append([(row["id"], row["import_id"]) for row in web.store.rows(waiting_fields)])
        add(book, found, read, now)

    with monkeypatch.context() as patched:
        patched.setattr(reading.RemoteBook, "add", twice)
        view = web.read(view["id"])
    assert waited == [[(image, view["id"])]]
    assert view["state"] == "done" and [row["import_id"] for row in web.store.rows(fields) if row["id"] == image] == [view["id"]]
    assert not web.store.rows(waiting_fields)
    # It has one place, whichever import is read next.
    for iid in (view["id"], first, view["id"]):
        web.start(iid)
        assert web.read(iid)["state"] == "done"
        there = [row["id"] for table in (fields, replaced_fields, waiting_fields) for row in web.store.rows(table)]
        assert there.count(image) == 1 and len(there) == len(set(there)) and web.whole() and not web.store.rows(waiting_fields)


@pytest.mark.parametrize("seconds", ["many", -5, 10**9, True])
def test_the_time_that_a_container_says_at_the_end_is_written_only_where_it_can_be_one(web, monkeypatch, seconds):
    web.choose([("a.tif", tiff(16, 16)[0])])
    assert with_the_end(web, monkeypatch, seconds=seconds) == "ok"
    [paid] = web.store.rows(usage_ledger)
    assert paid["seconds"] is None and paid["usd"] == paid["reserved_usd"]  # as where nobody knows it


@pytest.mark.parametrize("body", [{}, {"ask": {}, "news": {}}, {"ask": []}, {"ask": {"part": "other", "after": 0}}, {"end": {}}, {"addresses": [[-1, 0]]}, {"addresses": [[number, 0] for number in range(101)]}, {"other": {}},
                                  {"news": {"hashes": [{"number": 0, "copy": 0, "sha256": "none"}]}}, {"news": {"field": {"id": "x", "back": None}}}])
def test_a_request_that_is_none_is_refused(web, body):
    web.choose([("a.tif", tiff(16, 16)[0])])
    service = runner.Service(web.base, web.tickets.asked.pop(), QUICK)
    service.ticket = service.ask("start", {"worker": {"nonce": "n", "reading": asked.VERSION}})["session"]
    with pytest.raises(runner.Refused) as refused:
        service.ask("reading", body)
    assert refused.value.status == 422


# The queue

def test_one_import_of_a_workspace_is_read_at_a_time_and_each_has_its_own_time(web):
    first, second = (web.choose([(name, tiff(16, 16)[0])]) for name in ("a.tif", "b.tif"))
    assert len(web.tickets.asked) == 1 and [web.job(view["id"])["state"] for view in (first, second)] == ["running", "queued"]
    assert web.read(first["id"])["state"] == "done" and len(web.tickets.asked) == 1
    assert web.read(second["id"])["state"] == "done" and web.whole() == 2
    with web.store.transaction() as conn:
        def seconds(*sizes, out=()):
            conn.execute(update(imports).where(imports.c.id == first["id"]).values(files=[{"bytes": size} for size in sizes], choices={"out": [*out]}))
            return job_queue.import_seconds(conn, first["id"])
        assert seconds(1) == 1502 and seconds(*[1] * 100) == 1700 and seconds(20 * 10**9) == 3502 and seconds(20 * 10**9, 1, out=[0]) == 1502
        assert seconds(10**12) == job_queue.LONGEST_IMPORT


def test_files_that_are_added_give_a_waiting_import_more_time(web):
    first, second = (web.choose([(name, tiff(16, 16)[0])]) for name in ("a.tif", "b.tif"))
    assert web.job(second["id"])["state"] == "queued" and web.job(second["id"])["run_seconds"] == 1502
    path = f"/v1/workspaces/{web.wid}/imports/{second['id']}/files"
    [more] = web.client.post(path, json={"files": [{"path": "c.tif", "bytes": 10**9}]}).json()
    assert more["number"] == 1
    web.start(second["id"])
    assert web.job(second["id"])["run_seconds"] == 1604 and web.job(first["id"])["run_seconds"] == 1502


def test_images_are_told_in_pages_and_only_once_to_a_container(web, monkeypatch):
    monkeypatch.setattr(asked, "PAGE", 2)
    real, questions = asked.read, []
    monkeypatch.setattr(asked, "read", lambda store, job, given: questions.append(given.get("ask")) or real(store, job, given))
    view, before = another_height(web, 5)
    questions.clear()
    view = web.read(view["id"])
    assert view["state"] == "done" and len(view["fields"]) == 5 and web.whole() == 10
    rows = [one for one in questions if one and one["part"] == "rows"]
    assert [one["after"] for one in rows[:3]] == [0, 2, 4] and [one["after"] for one in rows if one["info"]] == [0, 2, 4]


def test_an_import_that_is_paused_too_often_ends(web, monkeypatch):
    monkeypatch.setattr(job_queue, "PAUSES", 2)
    view = web.choose([("a.tif", tiff(16, 16)[0])])
    monkeypatch.setattr(runner, "read_import", lambda *_arguments: reading.Read("import_paused", {"unfetched": 0}))
    for state in ("running", "running", "failed"):  # by the next container already
        assert web.container() == "failed" and web.job(view["id"])["state"] == state
    assert web.job(view["id"])["error"] == "job_time_limit" and not web.tickets.asked


# A release, and what the log says

@pytest.mark.parametrize("mode", ["push", "pull"])
@pytest.mark.parametrize("other", [None, 2])
def test_a_container_of_another_version_gets_no_import(web, other, mode):
    """The API is placed before the containers. The import waits, does not fail, and is read when a container of this version comes."""
    settings = web.client.app.state.settings
    view = web.choose([("a.tif", tiff(16, 16)[0])])
    old = runner.Runner(web.folder / "old", waits=QUICK, warm=False)
    old.worker = {name: value for name, value in old.worker.items() if name != "reading"} | ({"reading": other} if other else {})
    if mode == "push":
        assert old.do(web.tickets.asked.pop(), web.base) == "refused"
    else:
        web.tickets.asked.clear()
        with web.store.transaction() as conn:  # as if nobody had asked for a container yet
            conn.execute(update(jobs).values(state="queued", lease=None, lease_until=0, attempts=0))
        ticket = tickets.make(settings.ticket_key, {"use": "claim", "env": settings.environment, "pool": "cpu", "probe": True, "exp": int(time.time()) + 900})
        assert old.pull(ticket, web.base) == "ok"
    job = web.job(view["id"])
    assert (job["state"], job["waiting"], job["attempts"], job["error"]) == ("queued", "workers", 0, None) and not web.tickets.asked
    assert web.view(view["id"])["state"] == "queued"
    dispatch(web.store, settings, web.tickets, probe=True)
    assert web.read(view["id"])["state"] == "done" and web.whole() == 1


def test_a_release_in_the_middle_of_a_reading_gives_the_import_back(web, monkeypatch):
    view = web.choose([("a.tif", tiff(16, 16)[0])])
    while_it_reads(monkeypatch, lambda: monkeypatch.setattr(asked, "VERSION", 2))
    assert web.container() == "refused"
    job = web.job(view["id"])
    assert (job["state"], job["waiting"], job["attempts"]) == ("queued", "workers", 0)


def test_an_entry_that_does_not_know_the_route_yet_leaves_the_import_waiting(web):
    view = web.choose([("a.tif", tiff(16, 16)[0])])
    web.front.refuse = {"reading": 404}
    assert web.container() == "failed"
    job = web.job(view["id"])
    assert (job["state"], job["waiting"], job["attempts"]) == ("queued", "storage", 0)


def written(capsys):
    """What the service has written since, and the lines of it."""
    text = capsys.readouterr().out
    return text, [json.loads(line) for line in text.splitlines() if line.startswith("{")]


def test_the_log_says_why_an_import_failed_and_names_no_file(web, monkeypatch, capsys):
    view = web.choose([("secret-condition.tif", tiff(16, 16)[0])])

    def broken(*_arguments):
        raise ValueError("secret-condition.tif is broken")

    with monkeypatch.context() as patched:
        patched.setattr(reading, "pack", broken)
        assert web.container() == "failed"
    text, lines = written(capsys)
    [failed] = [line for line in lines if line["event"] == "job_failed"]
    assert (failed["code"], failed["error"]) == ("import_failed", "ValueError") and failed["where"].startswith("cytellect_worker/cloud/reading.py:")
    assert failed["job_id"] == web.job(view["id"])["id"] and "secret" not in text
    # What the service itself refuses says so with its own line.
    web.start(view["id"])
    monkeypatch.setattr(reading.RemoteBook, "add", lambda book, found, read, now: book._ask(news={"field": {**found, "files": []}, "progress": {"read": read}}))
    assert web.container() == "failed"
    text, lines = written(capsys)
    said = {line["event"]: line for line in lines}
    assert said["reading_refused"]["where"].startswith("cytellect_api/cloud/reading.py:") and said["job_failed"]["status"] == 422 and "secret" not in text


def test_the_log_counts_what_became_of_an_import(web, capsys):
    web.read(web.choose([("a.tif", tiff(16, 16)[0]), ("b.tif", tiff(16, 18)[0]), ("notes.txt", b"a day"), ("empty.nd2", b"")])["id"])
    said = [line for line in written(capsys)[1] if line["event"] in ("import_read", "import_left")]
    assert said[0]["count"] == 2 and said[0]["bytes"] > 0 and {line["code"]: line["count"] for line in said[1:]} == {"empty": 1, "not_an_image": 1}


@pytest.mark.parametrize("trouble", ["text", {"error": "KO day 1.czi", "where": "/data/KO.czi:3", "status": "422"}, {"error": 5, "where": None}])
def test_what_a_container_says_of_an_error_is_written_only_in_its_form(trouble):
    assert worker_routes._trouble_of(trouble) == {}


def test_a_job_that_does_not_stop_ends_its_container():
    """With what it has started. The time after which it does so is over at once here."""
    program = """
import subprocess, sys
from cytellect_worker.cloud import runner
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdout=subprocess.DEVNULL)
print(child.pid, flush=True)
runner.threading.Timer(0.1, runner.give_up).start()
runner.time.sleep(60)
"""
    done = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, timeout=40)
    assert done.returncode == 1, done.stderr
    child = int(done.stdout)
    deadline = time.monotonic() + 5  # the signal has been sent; the system ends the process in its own time
    while not ended(child) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert ended(child)


def test_the_program_reads_an_import_with_its_ticket_alone(web, tmp_path):
    """As in a container: a process of its own, whose environment has no key and no address."""
    view = web.choose([("spleen.oib", (FORMATS / "spleen.oib").read_bytes()), ("a.tif", tiff(16, 16)[0])])
    line = json.dumps({"ticket": web.tickets.asked.pop(), "base": web.base})
    done = subprocess.run([sys.executable, "-m", "cytellect_worker.cloud.runner"], input=line + "\n", capture_output=True, text=True, timeout=120, env=alone(tmp_path))
    assert done.stdout == "ok\n", done.stderr
    view = web.view(view["id"])
    assert view["state"] == "done" and len(view["fields"]) == 2 and web.whole() == 2


def test_each_job_has_the_time_after_which_its_container_gives_up(web, monkeypatch):
    """And none has it any more once it has ended."""
    begun, real = [], threading.Timer

    def timer(seconds, what):
        begun.append((seconds, what, real(seconds, what)))
        return begun[-1][2]

    monkeypatch.setattr(runner.threading, "Timer", timer)
    web.read(web.choose([("a.tif", tiff(16, 16)[0])])["id"])
    [(seconds, one)] = [(seconds, one) for seconds, what, one in begun if what is runner.give_up]
    assert seconds == 1502 + runner.OVER_SECONDS and one.finished.is_set()


def test_the_words_are_those_of_the_web_service(web, monkeypatch):
    from cytellect_api.imports import without_picture

    for why in ("held", "memory", "reader_missing", "disk_full"):
        [on_the_web], [there] = (without_picture({"without": [{"why": why, "path": "a", "numbers": [0]}]}, web=one) for one in (True, False))
        assert "このパソコン" not in on_the_web["reason"] + on_the_web["next"] and "アプリを閉じ" not in on_the_web["next"] and on_the_web != there
    assert asked.MOST_ADDRESSES == 100


# Several images on their way at the same time

def on_their_way(web, monkeypatch, seconds=0.4):
    """How many images send at once, at the most, when each takes so long; and the order in which the service heard of them."""
    lock, now, most, heard, send, ask = threading.Lock(), [0], [0], [], reading.RemoteBook._send, runner.Service.ask

    def slowly(book, found, folder, kept):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        try:
            time.sleep(seconds if len(heard) % 2 else seconds / 4)  # Those that began later can be there first.
            return send(book, found, folder, kept)
        finally:
            with lock:
                now[0] -= 1

    def listened(service, route, body, *rest):
        if route == "reading" and (found := (body.get("news") or {}).get("field")):
            heard.append(found["name"] if "name" in found else found["id"])
        return ask(service, route, body, *rest)

    monkeypatch.setattr(reading.RemoteBook, "_send", slowly)
    monkeypatch.setattr(runner.Service, "ask", listened)
    return most, heard


def nine(web):
    return web.choose([(f"{number}.tif", tiff(16 + number, 16)[0]) for number in range(9)])


def in_order(web):
    return [row["image_info"]["shape"][0] for row in sorted(web.store.rows(fields, workspace_id=web.wid), key=lambda row: row["position"])]


@pytest.mark.parametrize("room, at_once", [(reading.SENDING_BYTES, reading.IMAGES_AT_ONCE), (1, 1)])
def test_images_are_sent_beside_each_other_and_told_of_in_their_order(web, monkeypatch, room, at_once):
    """A large image is sent alone, as its packed copy takes room beside it."""
    monkeypatch.setattr(reading, "SENDING_BYTES", room)
    most, heard = on_their_way(web, monkeypatch)
    view = web.read(nine(web)["id"])
    assert view["state"] == "done" and most[0] == at_once and len(heard) == 9
    assert in_order(web) == [*range(16, 25)] and web.whole() == 9


def test_an_image_whose_files_do_not_come_leaves_those_before_it_and_is_read_again(web, monkeypatch):
    view, send = nine(web), runner.send

    def lost(upload, path, waits):
        if number_of[path.parent] == 4:
            raise runner.StorageError("no_answer")
        send(upload, path, waits)

    number_of, own = {}, reading.RemoteBook._send

    def numbered(book, found, folder, kept):
        number_of[book.folder / "packed" / found["id"]] = found["image_info"]["shape"][0] - 16
        return own(book, found, folder, kept)

    with monkeypatch.context() as patched:
        patched.setattr(reading.RemoteBook, "_send", numbered)
        patched.setattr(runner, "send", lost)
        assert web.container() == "failed"
    assert (web.job(view["id"])["state"], web.job(view["id"])["waiting"]) == ("queued", "storage") and in_order(web) == [16, 17, 18, 19] and web.whole() == 4
    dispatch(web.store, web.client.app.state.settings, web.tickets, probe=True)
    assert web.read(view["id"])["state"] == "done" and in_order(web) == [*range(16, 25)] and web.whole() == 9


def test_an_import_that_is_called_off_while_its_images_are_sent_ends_soon(web, monkeypatch):
    view, begun, own = nine(web), threading.Event(), reading.RemoteBook._send

    def slowly(book, found, folder, kept):
        if found["image_info"]["shape"][0] > 17:
            begun.set()
            time.sleep(3)
        return own(book, found, folder, kept)

    monkeypatch.setattr(reading.RemoteBook, "_send", slowly)
    monkeypatch.setattr(worker_routes, "HEARTBEAT_SECONDS", 0.2)
    calling = threading.Thread(target=lambda: begun.wait(60) and web.client.post(f"/v1/jobs/{view['job_id']}/cancel"))
    calling.start()
    since = time.monotonic()
    web.container()
    calling.join()
    assert time.monotonic() - since < 30 and web.job(view["id"])["state"] == "cancelled" and in_order(web) in ([16], [16, 17]) and web.whole() == len(in_order(web))
