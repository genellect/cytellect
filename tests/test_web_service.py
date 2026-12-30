"""The way of the tools to the Web service (scripts/web_service.py) and a run of many images (scripts/variety_run.py): where the session goes,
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
import web_service  # noqa: E402

VALUE = "s" * 43  # of no service
ORIGIN = "https://app.example"


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(web_service, "WAITS", (0, 0, 0, 0))


def service(answer, stored=None) -> web_service.WebApi:
    """The tool's side of the service, whose answers `answer` gives, and `stored` those of the storage."""
    api = web_service.WebApi(web_service.Session(ORIGIN, VALUE))
    api.client._transport, api.client._mounts = httpx.MockTransport(answer), {}
    api.storage._transport, api.storage._mounts = httpx.MockTransport(stored or (lambda request: httpx.Response(500))), {}
    return api


@pytest.mark.parametrize("origin", ["http://app.example", "https://app.example/path", "https://me@app.example", "ftp://localhost", "app.example"])
def test_a_session_goes_to_no_address_that_others_can_read(origin):
    with pytest.raises(SystemExit) as refused:
        web_service.Session(origin, VALUE)
    assert VALUE not in str(refused.value)


def test_a_session_comes_from_outside_and_is_said_nowhere(monkeypatch, tmp_path):
    assert web_service.given(ORIGIN, None) is None
    monkeypatch.setenv(web_service.VARIABLE, VALUE)
    session = web_service.given(ORIGIN, None)
    assert session.environment() == {web_service.VARIABLE: VALUE} and VALUE not in repr(session)
    assert web_service.VARIABLE not in os.environ  # programs that are started later do not get it
    (tmp_path / "session").write_text(VALUE + "\n")
    assert web_service.given("http://localhost:8970", tmp_path / "session").origin == "http://localhost:8970"
    with pytest.raises(SystemExit, match="outside the checkout"):
        web_service.given(ORIGIN, ROOT / "README.md")
    (tmp_path / "session").write_text("something else")
    with pytest.raises(SystemExit) as refused:
        web_service.given(ORIGIN, tmp_path / "session")
    assert "something else" not in str(refused.value)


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
    assert seen == [("app.example", f"{web_service.COOKIE}={VALUE}")]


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

    web_service.new_meter()
    service(answer, storage).send_files("/v1/workspaces/w/imports/i", [path])
    assert b"".join(stored[at] for at in sorted(stored)) == path.read_bytes()


def test_a_storage_that_takes_nothing_ends_the_run_and_not_the_image(tmp_path):
    path = tmp_path / "a.tif"
    path.write_bytes(b"1234")
    part = {"offset": 0, "bytes": 4, "url": "https://storage.example/0", "headers": {}}
    with pytest.raises(web_service.Away):
        service(lambda request: httpx.Response(200, json=[{"number": 0, "received": 0, "parts": [part]}])).send_files("/p", [path])
    with pytest.raises(ValueError, match="https"):
        service(lambda request: httpx.Response(200, json=[{"number": 0, "received": 0, "parts": [{**part, "url": "http://storage.example/0"}]}])).send_files("/p", [path])


def test_a_service_that_is_away_a_session_that_has_ended_and_jobs_that_are_held_back_say_nothing_of_an_image():
    answers = [503, 503, 200]
    assert service(lambda request: httpx.Response(answers.pop(0), json=[])).get("/v1/workspaces") == []
    with pytest.raises(web_service.Away, match="does not answer"):
        service(lambda request: httpx.Response(503)).get("/v1/workspaces")
    with pytest.raises(web_service.Away, match="session has ended"):
        service(lambda request: httpx.Response(401)).get("/v1/workspaces")
    web_service.held_back([{"state": "queued", "waiting": "workers"}, {"state": "running", "waiting": None}])
    with pytest.raises(web_service.Away, match="budget"):
        web_service.held_back([{"state": "queued", "waiting": "budget"}])


def test_what_an_image_asks_is_counted_by_the_kind_of_the_job(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(web_service.time, "monotonic", lambda: now[0])
    meter = web_service.new_meter()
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
    assert meter.said()["jobs"] == {"import": {"count": 1, "seconds": 5.5}, "nuclei": {"count": 1, "seconds": 3.0}, "statistics": {"count": 1, "seconds": 0.5}}


# --- a run of many images ------------------------------------------------------------------------------------------------

@pytest.fixture
def many(tmp_path, monkeypatch):
    """Runs images through a product that `way` stands for: what it returns or raises for the image of a name."""
    monkeypatch.setattr(variety_run, "intact", lambda path, file: True)
    monkeypatch.setattr(variety_run, "FEWEST_FREE", 0)
    monkeypatch.setattr(variety_run, "sheets", lambda output: None)
    state = SimpleNamespace(version="1", began=[], together=0, most=0)

    @contextmanager
    def product(args):
        yield SimpleNamespace(failed=[], ending=threading.Event(), version_of=state.version, tidy=lambda: None)

    monkeypatch.setattr(variety_run, "product", product)
    names = [f"T{number}" for number in range(6)]
    for name in names:
        (tmp_path / "images" / name).mkdir(parents=True)
        (tmp_path / "images" / name / "a").write_bytes(b"1")

    def go(way, **more):
        turn = threading.Lock()

        class Way:
            def __init__(self, api, image, files, output):
                self.id = image["id"]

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
                return {"id": self.id, "answer": "outline", "nuclei": [], "failures": failures, "unchecked": [], "seconds": 1}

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
            raise web_service.Away("the session has ended")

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


def test_a_folder_never_holds_the_results_of_two_products(many):
    many(lambda name: [])
    many.state.version = "2"
    with pytest.raises(SystemExit, match="another state of the product"):
        many(lambda name: [])


def test_a_few_images_say_what_all_of_them_ask_for(tmp_path):
    catalog = variety.load("catalog.json")
    count = sum(image["expect"]["answer"] == "outline" for image in catalog["images"])
    asked = [{"requests": 10, "sent": 5, "received": 7, "jobs": {"import": {"count": 1, "seconds": seconds}}} for seconds in (2.0, 4.0)]
    (tmp_path / "results.jsonl").write_text("".join(json.dumps({"id": str(number), "answer": "outline", "asked_of_service": own}) + "\n" for number, own in enumerate(asked)))
    said = variety_run.estimate(catalog, tmp_path)
    assert f"| import | {count} | {count * 3} | {count * 4} |" in said
    assert f"見積もれない {len(catalog['images']) - count} 点" in said and f"一覧の {count} 点" in said
