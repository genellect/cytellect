"""The way of the tools to the Web service (scripts/web_access.py) and a run of many images (scripts/variety_run.py): where the session goes,
how the files reach the storage, and what becomes of a run in which something fails. Nothing here leaves this process."""
import json
import os
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import variety  # noqa: E402
import variety_run  # noqa: E402
import web_access  # noqa: E402

VALUE = "s" * 43  # of no service
ORIGIN, LOCAL = "https://app.example", "http://localhost:8970"


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(web_access, "WAITS", (0, 0, 0, 0))


def service(answer, stored=None) -> web_access.WebApi:
    """The tool's side of the service, whose answers `answer` gives, and `stored` those of the storage."""
    api = web_access.WebApi(web_access.Session(ORIGIN, VALUE))
    api.client._transport, api.client._mounts = httpx.MockTransport(answer), {}
    api.storage._transport, api.storage._mounts = httpx.MockTransport(stored or (lambda request: httpx.Response(500))), {}
    return api


@pytest.mark.parametrize("origin", ["http://app.example", "https://app.example/path", "https://me@app.example", "ftp://localhost", "app.example"])
def test_a_session_goes_to_no_address_that_others_can_read(origin):
    with pytest.raises(SystemExit) as refused:
        web_access.Session(origin, VALUE)
    assert VALUE not in str(refused.value)


def test_a_session_comes_from_outside_and_is_said_nowhere(monkeypatch, tmp_path):
    assert web_access.given(LOCAL, None) is None
    monkeypatch.setenv(web_access.VARIABLE, VALUE)
    session = web_access.given(LOCAL, None)
    assert session.environment() == {web_access.VARIABLE: VALUE} and VALUE not in repr(session)
    assert web_access.VARIABLE not in os.environ  # programs that are started later do not get it
    (tmp_path / "session").write_text(VALUE + "\n")
    assert web_access.given(LOCAL, tmp_path / "session").origin == LOCAL
    with pytest.raises(SystemExit, match="outside the checkout"):
        web_access.given(LOCAL, ROOT / "README.md")
    for nothing in ("", " \n"):  # what a shell or a workflow gives for a value that is not there
        monkeypatch.setenv(web_access.VARIABLE, nothing)
        with pytest.raises(SystemExit, match="not a session"):
            web_access.given(LOCAL, None)
    (tmp_path / "session").write_text("something else")
    with pytest.raises(SystemExit) as refused:
        web_access.given(LOCAL, tmp_path / "session")
    assert "something else" not in str(refused.value)


@pytest.mark.parametrize("origin", [ORIGIN, "https://localhost.example"])
def test_the_value_of_a_session_goes_to_this_computer_alone(monkeypatch, tmp_path, origin):
    """Nobody's own session is ever asked for: a service elsewhere is entered as the check person."""
    (tmp_path / "session").write_text(VALUE)
    with pytest.raises(SystemExit, match="this computer alone.*--session-added") as refused:
        web_access.given(origin, tmp_path / "session")
    assert VALUE not in str(refused.value)
    monkeypatch.setenv(web_access.VARIABLE, VALUE)
    with pytest.raises(SystemExit, match="this computer alone"):
        web_access.given(origin, None)
    # Nor without any: the proxy of the environment adds the session whether or not a tool speaks of it.
    with pytest.raises(SystemExit, match="--session-added"):
        web_access.given(origin, None)
    with pytest.raises(SystemExit, match="--session-added"), variety_run.product(variety_run.arguments(here=False, api=origin, invite="code", output=tmp_path)):
        pass


EMAIL, LAB = web_access.CHECK_PERSON
ME = {"user": "u1", "email": EMAIL, "lab": {"id": "l1", "name": LAB}}
OTHERS = [{**ME, "email": "somebody@example.org"}, {**ME, "lab": {"id": "l1", "name": "検証"}}, {**ME, "lab": None}, {}]


def entered(monkeypatch, me, session) -> list[str]:
    """What the tool asks of a service that answers so to the question who it is there."""
    asked, real = [], web_access.WebApi

    def answer(request):
        asked.append(f"{request.method} {request.url.path}")
        return httpx.Response(200, json=me)

    def api(session):
        made = real(session)
        made.client._transport, made.client._mounts = httpx.MockTransport(answer), {}
        return made

    monkeypatch.setattr(web_access, "WebApi", api)
    try:
        web_access.web_api(session)
    except SystemExit as problem:
        asked.append(str(problem))
    return asked


def test_a_session_that_is_added_is_that_of_the_check_person_alone(monkeypatch):
    added = web_access.given(ORIGIN, None, added=True)
    assert entered(monkeypatch, ME, added) == ["GET /v1/auth/web/me"]
    for me in OTHERS:
        asked, refusal = entered(monkeypatch, me, added)
        assert asked == "GET /v1/auth/web/me" and "Nothing was changed" in refusal and "somebody" not in refusal
    assert entered(monkeypatch, {**ME, "email": "yamada@example.ac.jp"}, web_access.Session(LOCAL, VALUE)) == ["GET /v1/auth/web/me"]  # the made-up people of the local stack


def test_every_request_names_the_account_and_one_that_has_changed_ends_the_run(monkeypatch, tmp_path):
    """As the entry does it (services/app-worker/src/index.ts, forwardAs)."""
    now, asked, real = {"account": "u1.l1"}, [], web_access.WebApi

    def answer(request):
        if request.url.path == "/v1/auth/web/me":
            return httpx.Response(200, json=ME)
        asked.append((request.method, request.headers.get("x-cytellect-account")))
        meant = request.headers.get("x-cytellect-account")
        return httpx.Response(409, json={"detail": "account_changed"}) if meant not in (None, now["account"]) else httpx.Response(404 if request.method == "DELETE" else 200, json={"id": "w"})

    def made(session):
        api = real(session)
        api.client._transport, api.client._mounts = httpx.MockTransport(answer), {}
        return api

    monkeypatch.setattr(web_access, "WebApi", made)
    api = web_access.web_api(web_access.given(ORIGIN, None, added=True))
    assert api.account == "u1.l1"
    tries = [lambda: api.get("/v1/workspaces"), lambda: api.post("/v1/workspaces", {}), lambda: api.put("/v1/workspaces/w/x", {}),
             lambda: api.client.delete("/v1/workspaces/w", headers={"x-cytellect-request": "1"})]
    for one in tries:
        one()
    assert {account for _, account in asked} == {"u1.l1"} and {method for method, _ in asked} == {"GET", "POST", "PUT", "DELETE"}
    now["account"] = "u2.l2"
    for one in tries:
        with pytest.raises(web_access.Replaced, match="somebody else"):
            one()
    (tmp_path / "w").touch()
    with pytest.raises(web_access.Away, match="somebody else"):
        variety_run.left_behind(api, tmp_path)
    assert (tmp_path / "w").is_file()  # it was not deleted
    assert "x-cytellect-account" not in api.storage.headers
    # Another conflict is an answer like any other.
    api.client._transport = httpx.MockTransport(lambda request: httpx.Response(409, json={"detail": "run_open"}))
    assert api.client.get("/v1/workspaces").status_code == 409


def test_the_check_person_is_that_of_the_setup():
    setup = (ROOT / "scripts/cloud_setup.py").read_text(encoding="utf-8")
    assert f'CHECK_EMAIL, CHECK_LAB = "{EMAIL}", "{LAB}"\n' in setup


def test_the_session_goes_to_its_own_address_alone():
    seen = []

    def answer(request):
        seen.append((request.url.host, request.headers.get("cookie")))
        return httpx.Response(302, headers={"location": "https://other.example/v1"})

    api = service(answer)
    assert api.client.get("/v1/ready").status_code == 302  # and it does not go there
    with pytest.raises(SystemExit, match="another address"):
        api.client.get("https://other.example/v1")
    with pytest.raises(SystemExit, match="another address"):
        api.client.get("http://app.example/v1")
    assert seen == [("app.example", f"{web_access.COOKIE}={VALUE}")]


def test_a_file_goes_to_the_storage_in_its_parts_and_without_the_session(tmp_path):
    path, stored, lost = tmp_path / "a.tif", {}, [True]
    path.write_bytes(bytes(range(250)))

    def answer(request):
        assert request.headers["origin"] == ORIGIN and request.headers["x-cytellect-request"] == "1"
        numbers = json.loads(request.content)["numbers"]
        come = sum(map(len, stored.values()))
        if request.url.path.endswith("/arrived"):
            return httpx.Response(200, json=[{"number": numbers[0], "received": come}])
        # As the service does, it shows some of the parts that are missing, and later the others.
        parts = [{"offset": at, "bytes": min(100, 250 - at), "url": f"https://storage.example/{at}", "headers": {"if-none-match": "*"}} for at in (0, 100, 200) if at not in stored][:2]
        return httpx.Response(200, json=[{"number": numbers[0], "received": come, "parts": parts}])

    def storage(request):
        assert "cookie" not in request.headers and "origin" not in request.headers and request.headers["if-none-match"] == "*"
        at = int(request.url.path[1:])
        if at in stored:
            return httpx.Response(412)
        stored[at] = request.read()
        if at == 100 and lost.pop():  # the part has come, and its answer is lost
            raise httpx.ReadError("lost")
        return httpx.Response(200)

    web_access.new_meter()
    service(answer, storage).send_files("/v1/workspaces/w/imports/i", [path])
    assert b"".join(stored[at] for at in sorted(stored)) == path.read_bytes()


def test_a_storage_that_takes_nothing_ends_the_run_and_not_the_image(tmp_path):
    path = tmp_path / "a.tif"
    path.write_bytes(b"1234")
    part = {"offset": 0, "bytes": 4, "url": "https://storage.example/0", "headers": {}}
    with pytest.raises(web_access.Away):
        service(lambda request: httpx.Response(200, json=[{"number": 0, "received": 0, "parts": [part]}])).send_files("/p", [path])
    with pytest.raises(ValueError, match="https"):
        service(lambda request: httpx.Response(200, json=[{"number": 0, "received": 0, "parts": [{**part, "url": "http://storage.example/0"}]}])).send_files("/p", [path])


def test_a_service_that_is_away_a_session_that_has_ended_and_jobs_that_are_held_back_say_nothing_of_an_image():
    answers = [503, 503, 200]
    assert service(lambda request: httpx.Response(answers.pop(0), json=[])).get("/v1/workspaces") == []
    with pytest.raises(web_access.Away, match="does not answer"):
        service(lambda request: httpx.Response(503)).get("/v1/workspaces")
    with pytest.raises(web_access.Away, match="session has ended"):
        service(lambda request: httpx.Response(401)).get("/v1/workspaces")
    web_access.held_back([{"state": "queued", "waiting": "workers"}, {"state": "running", "waiting": None}])
    with pytest.raises(web_access.Away, match="budget"):
        web_access.held_back([{"state": "queued", "waiting": "budget"}])


def test_the_wait_for_the_jobs_ends_so_too(monkeypatch, tmp_path):
    for name in ("drain", "log"):  # the run puts its own there
        monkeypatch.setattr(web_access.build, name, getattr(web_access.build, name))
    jobs = [{"id": "j", "kind": "analysis", "state": "queued", "waiting": "workers"}]
    monkeypatch.setattr(variety_run, "JOB_SECONDS", -1)
    monkeypatch.setattr(web_access, "web_api", lambda session: SimpleNamespace(account="u1.l1", version=lambda: "1" * 40, get=lambda path: jobs if path.endswith("jobs") else []))
    with variety_run.product(variety_run.arguments(here=False, api=ORIGIN, session_added=True, output=tmp_path)) as api:
        with pytest.raises(web_access.Away, match="workers"):
            web_access.build.drain(api, "w")
        jobs[0] |= {"state": "running", "waiting": None}
        with pytest.raises(variety_run.Broken):
            web_access.build.drain(api, "w")


def test_what_an_image_asks_is_counted_by_the_kind_of_the_job(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(web_access.time, "monotonic", lambda: now[0])
    meter = web_access.new_meter()
    for at, state in ((1, "queued"), (2, "running"), (6, "running"), (8, "succeeded"), (9, "succeeded")):
        now[0] = at
        meter.saw([{"id": "a", "kind": "import", "state": state}])
    meter.part = "nuclei"
    now[0] = 12
    meter.saw([{"id": "b", "kind": "analysis", "state": "succeeded"}])  # no look found it running
    now[0] = 13
    meter.saw([{"id": "c", "kind": "statistics", "state": "running"}])  # asked for just before
    now[0] = 14
    meter.saw([{"id": "c", "kind": "statistics", "state": "succeeded"}])
    meter.saw([{"id": "d", "kind": "statistics", "state": "running"}])
    now[0] = 22
    meter.saw([{"id": "d", "kind": "statistics", "state": "succeeded"}])
    assert meter.said()["jobs"] == {"import": {"count": 1, "seconds": 5.5, "longest": 5.5}, "nuclei": {"count": 1, "seconds": 3.0, "longest": 3.0},
                                    "statistics": {"count": 2, "seconds": 4.5, "longest": 4.0}}


def test_a_session_that_is_added_on_the_way_is_nowhere_here(monkeypatch):
    session = web_access.given(ORIGIN, None, added=True)
    assert session.added and session.environment() == {web_access.ADDED: "1"}
    seen = []

    def answer(request):
        seen.append(request.headers)
        return httpx.Response(200, json={}, headers={"set-cookie": "other=1; Path=/"})

    api = service(answer)
    api.client.auth = session
    api.get("/v1/workspaces")
    api.post("/v1/workspaces", {})
    assert all("cookie" not in headers for headers in seen)  # two of them could be put together in a way that the service does not read
    assert seen[1]["origin"] == ORIGIN and seen[1]["x-cytellect-request"] == "1"
    with pytest.raises(SystemExit, match="another address"):
        api.client.get("https://other.example/v1")
    with pytest.raises(SystemExit, match="https alone"):
        web_access.given("http://localhost:8970", None, added=True)
    monkeypatch.setenv(web_access.VARIABLE, VALUE)
    with pytest.raises(SystemExit, match="not both"):
        web_access.given(ORIGIN, None, added=True)


SIGNED = "https://0123456789abcdef.storage.example/bucket/labs/l/analysis.zip?X-Amz-Credential=key&X-Amz-Signature=5f"


def linked(stored):
    return service(lambda request: httpx.Response(200, json={"url": SIGNED}), stored)


def test_no_address_of_the_storage_gets_into_a_record():
    with pytest.raises(web_access.build.ApiError) as refused:
        linked(lambda request: httpx.Response(404)).zip_of("j", "analysis.zip")
    assert "404" in str(refused.value) and "storage.example" not in str(refused.value)
    way = variety_run.Way(None, {"id": "T1"}, [], Path())
    way.fails("stopped", f"HTTPStatusError: Client error '403' for url '{SIGNED}'\nFor more")
    assert way.failures == [{"kind": "stopped", "said": "HTTPStatusError: Client error '403' for url '（住所）'\nFor more"}]


@pytest.mark.parametrize("status", [429, 502, 503, 504])
def test_who_cannot_answer_now_ends_the_run_and_not_the_image(status):
    api = service(lambda request: httpx.Response(status, json={"detail": "busy_try_again"}))
    for ask in (lambda: api.post("/v1/workspaces", {}), lambda: api.put("/v1/workspaces/w/channel-assignments", {}), lambda: linked(lambda request: httpx.Response(status)).zip_of("j", "a.zip")):
        with pytest.raises(web_access.Away, match=str(status)):
            ask()


def test_a_zip_that_breaks_off_is_asked_for_again():
    def cut(request):
        raise httpx.RemoteProtocolError("peer closed connection")

    with pytest.raises(web_access.Away, match="storage does not answer"):
        linked(cut).zip_of("j", "analysis.zip")
    answers = [httpx.Response(503), httpx.Response(200, content=b"zip")]
    assert linked(lambda request: answers.pop(0)).zip_of("j", "analysis.zip") == b"zip"


def test_a_job_that_waits_for_a_container_until_the_time_is_over_is_the_trouble_of_the_service():
    for why in ("workers", "storage"):
        jobs = [{"state": "queued", "waiting": why}]
        web_access.held_back(jobs)
        with pytest.raises(web_access.Away, match=why):
            web_access.held_back(jobs, late=True)
    web_access.held_back([{"state": "running", "waiting": None}], late=True)  # that one hangs: the product's fault


# --- a run of many images ------------------------------------------------------------------------------------------------

@pytest.fixture
def many(tmp_path, monkeypatch):
    """Runs images through a product that `way` stands for: what it returns or raises for the image of a name."""
    monkeypatch.setattr(variety_run, "intact", lambda path, file: True)
    monkeypatch.setattr(variety_run, "FEWEST_FREE", 0)
    monkeypatch.setattr(variety_run, "sheets", lambda output: None)
    monkeypatch.setattr(variety_run, "READY_SECONDS", 0)
    state = SimpleNamespace(version="1" * 40, place="here", deleted=[], ready=lambda: None, began=[], unchecked=[], together=0, most=0)

    @contextmanager
    def product(args):
        yield SimpleNamespace(failed=[], ending=threading.Event(), version_now=lambda: state.ready() or f"{state.version} {state.place}", tidy=lambda: None, origin=ORIGIN,
                              client=SimpleNamespace(delete=lambda path, headers: state.deleted.append(path) or httpx.Response(204)))

    monkeypatch.setattr(variety_run, "product", product)
    names = [f"T{number}" for number in range(6)]
    for name in names:
        (tmp_path / "images" / name).mkdir(parents=True)
        (tmp_path / "images" / name / "a").write_bytes(b"1")

    def go(way, **more):
        turn = threading.Lock()

        class Way:
            def __init__(self, api, image, files, output):
                self.id, self.keep = image["id"], False

            def fails(self, kind, said):
                self.failures = [{"kind": kind, "said": said}]

            def said(self, started):
                return {"id": self.id, "answer": "refused", "nuclei": [], "failures": self.failures, "unchecked": [], "seconds": 1}

            def go(self):
                with turn:
                    state.began.append(self.id)
                    state.together += 1
                    state.most = max(state.most, state.together)
                try:
                    failures = way(self.id) or []
                finally:
                    with turn:
                        state.together -= 1
                return {"id": self.id, "answer": "outline", "nuclei": [], "failures": failures, "unchecked": state.unchecked, "seconds": 1}

        monkeypatch.setattr(variety_run, "Way", Way)
        return variety_run.run(variety_run.arguments(images=tmp_path / "images", output=tmp_path / "out", **more), [{"id": name, "files": [{"name": "a"}]} for name in names])

    go.state, go.results = state, tmp_path / "out/results.jsonl"
    return go


def test_several_images_go_at_once_and_one_that_fails_does_not_stop_the_others(many):
    assert many(lambda name: time.sleep(0.05) or ([{"kind": "names"}] if name == "T1" else []), at_once=3) == 1
    assert sorted(variety_run.newest(many.results)) == [f"T{number}" for number in range(6)]
    assert 1 < many.state.most <= 3


def test_a_run_that_was_stopped_goes_on_with_the_images_that_have_no_record(many):
    def away(name):
        if name == "T2":
            raise web_access.Away("the session has ended")

    with pytest.raises(SystemExit, match="Stopped: the session has ended"):
        many(away)
    assert list(variety_run.newest(many.results)) == ["T0", "T1"]
    assert many.state.began == ["T0", "T1", "T2"]
    many.state.began.clear()
    assert many(lambda name: []) == 0
    assert many.state.began == ["T2", "T3", "T4", "T5"]
    many.state.began.clear()
    many(lambda name: [], again=True)
    assert len(many.state.began) == 6


def silent(name):
    if name == "T2":
        raise web_access.Silent("the service does not answer (503)")


def test_an_image_that_never_gets_an_answer_does_not_keep_the_others_from_their_turn(many):
    with pytest.raises(SystemExit, match="Stopped"):
        many(silent)
    assert list(variety_run.newest(many.results)) == ["T0", "T1"]  # the first time it may be the service
    assert many(silent) == 1
    records = variety_run.newest(many.results)
    assert len(records) == 6 and "原因は分からない" in records["T2"]["failures"][0]["said"] and "asked_of_service" not in records["T2"]
    with pytest.raises(SystemExit, match="Stopped"):  # begun anew, it counts anew
        many(silent, again=True)


def test_only_an_image_that_was_alone_is_blamed(many):
    """T1 brings the service down, and those beside it get no answer either. T0 is the first to notice."""
    together = threading.Barrier(3)

    def beside(name):
        together.wait(5)
        time.sleep({"T0": 0, "T1": 0.1, "T2": 0.2}[name])
        raise web_access.Silent("the service does not answer (503)")

    with pytest.raises(SystemExit, match="Stopped"):
        many(beside, at_once=3)
    seen = []

    def way(name):
        seen.append((name, many.state.together))
        time.sleep(0.02)
        if name == "T1":
            raise web_access.Silent("the service does not answer (503)")

    assert many(way, at_once=3) == 1
    records = variety_run.newest(many.results)
    assert [name for name, one in records.items() if one["failures"]] == ["T1"] and len(records) == 6
    assert seen[:3] == [("T0", 1), ("T1", 1), ("T2", 1)]  # each of them alone, before the others


def test_while_the_service_is_away_no_image_is_blamed(many):
    with pytest.raises(SystemExit, match="Stopped"):
        many(silent)

    def away():
        if "T2" in many.state.began:
            raise web_access.Silent("the service does not answer (503)")

    many.state.began.clear()
    many.state.ready = away
    with pytest.raises(SystemExit, match="Stopped"):
        many(silent)
    assert "T2" not in variety_run.newest(many.results)


def test_a_run_that_holds_the_service_back_blames_no_image_either(many):
    def held(name):
        raise web_access.Away("the service holds its jobs back (budget)")

    for _ in range(2):
        with pytest.raises(SystemExit, match="budget"):
            many(held)
    assert not many.results.is_file()


def test_open_analyses_are_deleted_at_their_own_address_also_after_a_new_version(many):
    def left(name):
        opened = many.results.parent / "open"
        opened.mkdir(exist_ok=True)
        (opened / "w1").touch()
        raise web_access.Away("stopped")

    with pytest.raises(SystemExit, match="Stopped"):  # no image has a record: only the open analysis is there
        many(left)
    many.state.place = "elsewhere"
    with pytest.raises(SystemExit, match="another address"):
        many(lambda name: [])
    assert many.state.deleted == [] and (many.results.parent / "open/w1").is_file()
    many.state.place, many.state.version = "here", "2" * 40
    many.results.write_text(json.dumps({"id": "T0", "answer": "outline"}) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="another state of the product"):
        many(lambda name: [])
    assert many.state.deleted == ["/v1/workspaces/w1"] and not (many.results.parent / "open/w1").exists()


def test_a_folder_never_holds_the_results_of_two_products(many):
    many(lambda name: [])
    many.state.version = "2" * 40
    with pytest.raises(SystemExit, match="another state of the product"):
        many(lambda name: [])


@pytest.mark.parametrize("version", ["development", "unknown", "docker", "server"])
def test_a_product_that_does_not_say_which_it_is_is_not_gone_on_with(many, version):
    many.state.version = version
    many(lambda name: [])
    with pytest.raises(SystemExit, match="cannot be told"):
        many(lambda name: [])


def test_an_image_is_not_recorded_when_the_service_was_replaced_meanwhile(many):
    def replaced(name):
        if name == "T1":
            many.state.version = "2" * 40

    with pytest.raises(SystemExit, match="another version now"):
        many(replaced)
    assert list(variety_run.newest(many.results)) == ["T0"]


def test_what_was_not_checked_and_what_could_not_be_deleted_is_counted(many, capsys):
    many.state.unchecked = ["LIF：別の読み手がここにない（Fiji）"]

    def left(name):
        (many.results.parent / "open").mkdir(exist_ok=True)
        (many.results.parent / "open" / name).touch()

    many(left)
    said = capsys.readouterr().out
    assert "0 with a failure, 6 with something that was not checked" in said and "6 analyses could not be deleted" in said


def test_without_another_reader_the_colour_of_the_nuclei_is_not_checked(monkeypatch):
    monkeypatch.setattr(variety_run, "screen", lambda **asked: {"f": "dapi"})

    class Api:
        engine = True

        def put(self, *given):
            raise variety_run.Broken("stopped", "as far as this test goes")

    way = variety_run.Way(Api(), {"id": "T1", "nuclei": 0, "expect": {"answer": "automatic"}}, [], Path())
    field = {"id": "f", "display_name": "f", "image_info": {"channels": [{"channel_id": "dapi", "stain": "DAPI"}]}}
    with pytest.raises(variety_run.Broken):  # the detection goes on, on the colour that the screen takes
        way.detected(SimpleNamespace(wid="w", assignments_version=1), field, [], {})
    assert way.failures == [] and "別の読み手" in way.unchecked[0]
    assert [one["verdict"] for one in way.record["chosen"]] == ["unread"]


# --- the estimate --------------------------------------------------------------------------------------------------------

def record(image: dict, answer: str, seconds: float, longest: float, count: int = 1) -> str:
    return json.dumps({"id": image["id"], "answer": answer, "asked_of_service": {"requests": 10, "sent": 5, "received": 7, "jobs": {
        "import": {"count": count, "seconds": seconds, "longest": longest}}}}) + "\n"


def test_a_few_images_say_what_all_of_them_ask_for(tmp_path):
    catalog = variety.load("catalog.json")
    outlined = [image for image in catalog["images"] if image["expect"]["answer"] == "outline"]
    count, results = len(outlined), tmp_path / "results.jsonl"
    results.write_text(record(outlined[0], "outline", 2.0, 2.0) + record(outlined[1], "outline", 4.0, 3.5, count=2))
    said = variety_run.estimate(catalog, tmp_path)
    assert f"| import | {count * 1.5:,.0f} | {count * 3:,} | {count * 1.5 * 3.5:,.0f} |" in said  # the longest job, not the longest average
    assert f"見積もれない {len(catalog['images']) - count} 点" in said and f"一覧の {count} 点" in said
    assert f"送る {sum(file['bytes'] for image in outlined for file in image['files']) / 1e6:,.0f} MB" in said  # not those of the images that are left out
    assert "GPU の仕事は見積もらない" in said and "535" not in said


def test_an_answer_that_nobody_expects_is_not_left_out_of_the_cost(tmp_path):
    catalog = variety.load("catalog.json")
    (tmp_path / "results.jsonl").write_text(record(catalog["images"][0], "refused", 9.0, 9.0))
    assert "| import |" in variety_run.estimate(catalog, tmp_path)


def test_an_estimate_from_the_results_of_the_earlier_tool_says_that_they_are_too_old(tmp_path):
    catalog = variety.load("catalog.json")
    (tmp_path / "results.jsonl").write_text(record(catalog["images"][0], "outline", 2.0, 2.0).replace(', "longest": 2.0', ""))
    assert "前の版の道具" in variety_run.estimate(catalog, tmp_path)


def test_an_estimate_from_nothing_says_so(tmp_path):
    assert "動かした画像がない" in variety_run.estimate(variety.load("catalog.json"), tmp_path)


def way_of(tmp_path, through, keep=True):
    """One image on its way, with what the service was asked to delete."""
    deleted = []
    api = SimpleNamespace(origin=ORIGIN, post=lambda path, body: {"id": "w1"}, client=SimpleNamespace(delete=lambda path, headers: deleted.append(path) or httpx.Response(204)))
    way = variety_run.Way(api, {"id": "T1"}, [], tmp_path)
    way.keep, way.through = keep, through
    return way, deleted


def test_an_analysis_that_is_to_stay_is_named_in_its_record_and_goes_where_there_is_none(tmp_path):
    def stopped(wid):
        raise web_access.Away("the run was stopped")

    way, deleted = way_of(tmp_path, lambda wid: None)
    assert way.go()["analysis"] == "w1" and not deleted and [path.name for path in (tmp_path / "open").iterdir()] == ["w1"]  # until the record is written
    way, deleted = way_of(tmp_path, stopped)
    with pytest.raises(web_access.Away):
        way.go()
    assert deleted == ["/v1/workspaces/w1"] and not [*(tmp_path / "open").iterdir()]
    way, deleted = way_of(tmp_path, lambda wid: None, keep=False)
    assert "analysis" not in way.go() and deleted == ["/v1/workspaces/w1"]


def test_the_next_run_leaves_the_kept_analyses_alone(many, monkeypatch, tmp_path):
    many(lambda name: None, keep=True)
    go = variety_run.Way.go
    opened = tmp_path / "out/open"

    def keeping(way):
        opened.mkdir(exist_ok=True)
        (opened / f"w-{way.id}").touch()
        return {**go(way), "analysis": f"w-{way.id}"}

    monkeypatch.setattr(variety_run.Way, "go", keeping)
    variety_run.run(variety_run.arguments(images=tmp_path / "images", output=tmp_path / "out", keep=True, again=True), [{"id": "T1", "files": [{"name": "a"}]}])
    assert not [*opened.iterdir()] and many.state.deleted == [] and variety_run.newest(many.results)["T1"]["analysis"] == "w-T1"


def test_a_change_of_the_version_leaves_no_analysis_that_no_record_names(many, monkeypatch, tmp_path, capsys):
    many(lambda name: None, keep=True)  # puts the stand-in in place
    capsys.readouterr()
    go, opened = variety_run.Way.go, tmp_path / "out/open"

    def replaced(way):
        opened.mkdir(exist_ok=True)
        (opened / f"w-{way.id}").touch()
        many.state.version = "2" * 40
        return {**go(way), "analysis": f"w-{way.id}"}

    monkeypatch.setattr(variety_run.Way, "go", replaced)
    before = many.results.read_text(encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        variety_run.run(variety_run.arguments(images=tmp_path / "images", output=tmp_path / "out", keep=True, again=True), [{"id": "T1", "files": [{"name": "a"}]}])
    assert "another folder" in str(stopped.value) and "The same command" not in str(stopped.value) and "could not be deleted" not in capsys.readouterr().out
    assert many.state.deleted == ["/v1/workspaces/w-T1"] and not [*opened.iterdir()] and many.results.read_text(encoding="utf-8") == before


def test_what_a_record_names_is_not_cleared_away(many):
    many(lambda name: None)
    with many.results.open("a", encoding="utf-8") as results:
        for number in ("w1", "w2"):  # of one image that ran twice: both are named
            results.write(json.dumps({"id": "T0", "answer": "outline", "failures": [], "unchecked": [], "nuclei": [], "analysis": number}) + "\n")
    opened = many.results.parent / "open"
    opened.mkdir(exist_ok=True)
    for number in ("w1", "w2", "w3"):  # the run ended after the record was written, and before its number was taken away here
        (opened / number).touch()
    many(lambda name: None)
    assert many.state.deleted == ["/v1/workspaces/w3"] and not [*opened.iterdir()]


@pytest.mark.parametrize(("reason", "again"), [
    (web_access.Replaced("the service has another version now: give another folder"), False), (web_access.Away("the disk is nearly full"), True),
    (web_access.Silent("the service does not answer (503)"), True), (ValueError("a fault of the tool"), None)])
def test_what_ended_the_run_is_said_and_not_what_it_did_to_the_others(many, reason, again):
    """The run waits for the first image first. That one only hears that the run has ended."""
    begun, ended = threading.Event(), threading.Event()

    def way(name):
        if name == "T0":
            begun.set()
            ended.wait(10)
            time.sleep(0.2)
            raise web_access.Away("the run was stopped")
        begun.wait(10)
        ended.set()
        raise reason

    with pytest.raises(SystemExit if again is not None else ValueError) as stopped:
        many(way, at_once=2)
    assert str(reason) in str(stopped.value) and "the run was stopped" not in str(stopped.value)
    assert ("The same command" in str(stopped.value)) == bool(again)
