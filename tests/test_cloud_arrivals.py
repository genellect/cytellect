"""The files of an import go from the browser to the object storage (cytellect_api/cloud/arrivals.py), and all else of the import is as on a
PC. The storage is the one of the tests (fake_s3.py), the contents are synthetic (合成) bytes: nothing is read here."""

import hashlib
import http.client
import random
import re
import socket
import threading
from urllib.parse import urlsplit

import pytest
import statements
from cytellect_api.cloud import arrivals
from cytellect_api.cloud.arrivals import CloudArrivals, note
from cytellect_api.cloud.objects import Objects
from cytellect_api.db import imports, jobs, workspaces
from fake_s3 import FakeS3, Kept, Refused
from sqlalchemy import event, update
from test_cloud_app import HEADERS, operations, service, signed_in
from test_imports import CLIENT_ID

PIECE = 5 * 1024**2  # the smallest part that a storage takes
SOURCE = random.Random(20261229)
ROUTES = {("POST", f"/v1/workspaces/{{wid}}/imports/{{iid}}/{name}") for name in ("addresses", "arrived")}
PIECES = ("PUT", "/v1/workspaces/{wid}/imports/{iid}/files/{number}")


class Lab:
    """A person of a laboratory with a workspace, and a browser that sends what they choose."""

    def __init__(self, app, storage, **about):
        self.app, self.storage, self.client = app, storage, signed_in(app, **about)
        self.store = app.state.store
        self.wid = self.ask("POST", "/v1/workspaces", 201, json={"title": "Chosen files"})["id"]

    def ask(self, method, path, status=200, **request):
        answer = self.client.request(method, path, **request)
        assert answer.status_code == status, (path, answer.text)
        return answer.json()

    def of(self, iid, what, status=200, method="POST", **request):
        return self.ask(method, f"/v1/workspaces/{self.wid}/imports/{iid}{what}", status, **request)

    def choose(self, *contents, client_id=CLIENT_ID, status=202):
        self.contents = list(contents)
        return self.ask("POST", f"/v1/workspaces/{self.wid}/imports", status, json={"client_import_id": client_id, "files": [
            {"path": f"KO/日本 {number}.czi", "bytes": len(content), "modified": number} for number, content in enumerate(contents)]})

    def addresses(self, iid, *numbers, status=200):
        return self.of(iid, "/addresses", status, json={"numbers": numbers})

    def arrived(self, iid, *numbers):
        return [one["received"] for one in self.of(iid, "/arrived", json={"numbers": numbers})]

    def send(self, iid, *numbers, parts=None):
        """What the browser does with the addresses; `parts`: no more than so many of each file."""
        for one in self.addresses(iid, *numbers):
            for part in one["parts"][:parts]:
                content = self.contents[one["number"]][part["offset"]:part["offset"] + part["bytes"]]
                assert put(part, content) == 200

    def saved(self, iid):
        return self.store.one(imports, id=iid)["storage"] or {}

    def stored(self, iid, number):
        return self.storage.objects[self.saved(iid)[str(number)]["key"]].data


def put(part, content, method="PUT", headers=None):
    place = urlsplit(part["url"])
    connection = http.client.HTTPConnection(place.netloc, timeout=30)
    connection.request(method, f"{place.path}?{place.query}", body=content, headers=part["headers"] if headers is None else headers)
    answer = connection.getresponse()
    answer.read()
    connection.close()
    return answer.status


@pytest.fixture
def storage():
    pytest.importorskip("boto3")
    with FakeS3() as storage:
        yield storage


@pytest.fixture
def lab(tmp_path, storage, monkeypatch):
    monkeypatch.setattr(arrivals, "PIECE", PIECE)
    monkeypatch.setattr(arrivals.CloudArrivals, "piece_bytes", PIECE)
    app = service(tmp_path, **storage.settings)
    yield Lab(app, storage)
    app.state.store.engine.dispose()


def test_the_chosen_files_lie_in_the_storage_as_they_are_whatever_their_length(lab):
    contents = [b"", b"II*\0", SOURCE.randbytes(PIECE), SOURCE.randbytes(PIECE + 1), SOURCE.randbytes(2 * PIECE + 7)]
    view = lab.choose(*contents)
    iid = view["id"]
    assert (view["state"], view["piece_bytes"], view["progress"]["bytes"]) == ("receiving", PIECE, sum(map(len, contents)))
    assert lab.choose(*contents)["id"] == iid
    given = lab.addresses(iid, *range(5))
    assert [[(part["offset"], part["bytes"]) for part in one["parts"]] for one in given] == [
        [(0, 0)], [(0, 4)], [(0, PIECE)], [(0, PIECE), (PIECE, 1)], [(0, PIECE), (PIECE, PIECE), (2 * PIECE, 7)]]
    assert [part["headers"] for one in given[2:4] for part in one["parts"]] == [{"content-type": "application/octet-stream", "if-none-match": "*"}, {}, {}]
    lab.send(iid, *range(5))
    assert lab.arrived(iid, *range(5)) == [*map(len, contents)] == lab.arrived(iid, *range(5))
    assert [lab.stored(iid, number) for number in range(5)] == contents and not lab.storage.sending
    workspace = lab.store.one(workspaces, id=lab.wid)
    assert lab.saved(iid)["4"] == {"key": f"incoming/{workspace['lab_id']}/{iid}/4", "codec": "none", "sha256": None, "bytes": 2 * PIECE + 7, "stored_bytes": 2 * PIECE + 7}
    assert workspace["bytes"] == sum(map(len, contents))
    assert [one["received"] for one in lab.of(iid, "/files", method="GET")] == [*map(len, contents)]
    assert [one["parts"] for one in lab.addresses(iid, *range(5))] == [[]] * 5
    assert lab.of(iid, "/start", 202)["state"] == "queued"
    # Nothing of the names is in the storage, and nothing of the files on this computer.
    assert not [key for key in lab.storage.objects if not re.fullmatch(r"incoming(/[0-9a-f-]{36}){2}/\d+", key)]
    assert not (lab.store.root / "workspaces").exists()


def test_what_the_browser_says_that_it_has_sent_is_known_when_it_is_chosen_again(lab):
    contents = [SOURCE.randbytes(100), SOURCE.randbytes(PIECE + 1), SOURCE.randbytes(100), SOURCE.randbytes(100)]
    said = [hashlib.sha256(content).hexdigest() for content in contents]
    iid = lab.choose(*contents)["id"]
    lab.send(iid, 0, 1, 2)
    assert [one["received"] for one in lab.of(iid, "/arrived", json={"numbers": [0, 1, 2, 3], "contents": [*said[:2], None, said[3]]})] == [100, PIECE + 1, 100, 0]
    assert [lab.saved(iid)[number].get("content") for number in "012"] == [*said[:2], None]

    def known(*files):
        return lab.of(iid, "/files/known", json={"files": [{"bytes": size, "content": content, "number": number} for size, content, number in files]})

    # Under whatever name; and of a file of which nothing was said, its path, size and time of change decide.
    assert known((100, said[0], None), (PIECE + 1, said[1], 1), (100, said[2], 2), (100, said[2], None)) == [[0], [1], [2], []]
    assert known((100, said[3], 0), (99, said[0], None), (100, said[3], None)) == [[], [], []]
    lab.of(iid, "/files/known", 422, json={"files": [{"bytes": 1, "content": "x"}]})
    lab.of(iid, "/arrived", 422, json={"numbers": [0], "contents": [None] * 1001})
    # Said later, it is noted beside what is known by then; and what was said is not taken back.
    before = lab.saved(iid)
    for contents in ([None, None, said[2]], [None, None, None], [said[3], None, said[3]]):
        assert [one["received"] for one in lab.of(iid, "/arrived", json={"numbers": [0, 1, 2], "contents": contents})] == [100, PIECE + 1, 100]
    assert lab.saved(iid) == {**before, "2": {**before["2"], "content": said[2]}} and known((100, said[2], None)) == [[2]]
    # What a container has found in a file stands, whatever is said of it after that.
    with lab.store.transaction() as conn:
        note(conn, iid, {0: {**before["0"], "sha256": said[3]}})
    before = lab.saved(iid)
    lab.of(iid, "/arrived", json={"numbers": [0], "contents": [said[0]]})
    assert lab.saved(iid) == before and known((100, said[3], None), (100, said[0], None)) == [[0], []]


def test_after_a_break_only_what_is_missing_is_sent(lab):
    contents = [SOURCE.randbytes(3 * PIECE + 1), SOURCE.randbytes(100), SOURCE.randbytes(100)]
    iid = lab.choose(*contents)["id"]
    lab.send(iid, 0, parts=2)
    lab.send(iid, 1)  # and the page was closed before it could say so
    assert [one["received"] for one in lab.of(iid, "/files", method="GET")] == [2 * PIECE, 0, 0]
    given = lab.addresses(iid, 0, 1, 2)
    assert [(one["received"], [part["offset"] for part in one["parts"]]) for one in given] == [(2 * PIECE, [2 * PIECE, 3 * PIECE]), (100, []), (0, [0])]
    assert lab.arrived(iid, 0, 1, 2) == [2 * PIECE, 100, 0] and set(lab.saved(iid)) == {"1"}
    # A piece that is sent twice changes nothing; of a file in one piece the storage takes no second one.
    old = lab.addresses(iid, 2)[0]["parts"][0]
    assert put(old, contents[2]) == 200
    lab.storage.later += 2  # one name is written once a second
    assert put(old, contents[2]) == 412
    # The storage has thrown away what nobody finished: it is asked for from the beginning.
    lab.storage.sending.clear()
    assert [part["offset"] for part in lab.addresses(iid, 0)[0]["parts"]] == [0, PIECE, 2 * PIECE, 3 * PIECE] and put(given[0]["parts"][0], contents[0][2 * PIECE:3 * PIECE]) == 404
    lab.send(iid, 0)
    # All of it has come, and the page was closed again: whoever asks how much is there still has a reason to go on with this file.
    assert [one["received"] for one in lab.of(iid, "/files", method="GET")] == [3 * PIECE, 100, 0]
    assert [(one["received"], one["parts"]) for one in lab.addresses(iid, 0)] == [(3 * PIECE + 1, [])]
    assert lab.arrived(iid, 0, 1, 2) == [*map(len, contents)] and [lab.stored(iid, number) for number in range(3)] == contents


def test_two_windows_send_one_file_together(lab):
    content = SOURCE.randbytes(2 * PIECE + 3)
    iid = lab.choose(content, *(SOURCE.randbytes(10) for _ in range(20)))["id"]
    lab.storage.hold = lambda method, key, both=threading.Barrier(2, timeout=5): both.wait() if method == "POST" and key and not lab.storage.sending else None
    answers: list = [None, None]

    def ask(place):
        answers[place] = lab.addresses(iid, 0)[0]["parts"]

    together(ask, 2)
    lab.storage.hold = lambda method, key: None
    assert len(lab.storage.sending) == 2 and len({urlsplit(part["url"]).query.split("uploadId=")[1].split("&")[0] for parts in answers for part in parts}) == 1
    for part in answers[0][:2] + answers[1][2:]:
        assert put(part, content[part["offset"]:part["offset"] + part["bytes"]]) == 200
    lab.send(iid, *range(1, 21))
    said: list = [None] * 4

    def tell(place):
        said[place] = lab.arrived(iid, *range(21))

    together(tell, 4)
    assert said == [[len(content), *[10] * 20]] * 4 and len(lab.saved(iid)) == 21 and lab.stored(iid, 0) == content and not lab.storage.sending


def together(work, count):
    threads = [threading.Thread(target=work, args=(place,)) for place in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def test_what_came_with_another_length_is_not_there_and_comes_again(lab):
    contents = [SOURCE.randbytes(100), SOURCE.randbytes(2 * PIECE)]
    iid = lab.choose(*contents)["id"]
    small, large = lab.addresses(iid, 0, 1)
    # An address is signed for the size as well: nobody fills the storage with more than was announced.
    assert [put(small["parts"][0], contents[0][:60]), put(small["parts"][0], contents[0] + b"more"), put(large["parts"][0], contents[1][:PIECE]), put(large["parts"][1], b"short")] == [403, 403, 200, 403]
    # Were the storage not to look at that, it would be seen here.
    workspace, [sending] = lab.store.one(workspaces, id=lab.wid), lab.storage.sending.values()
    lab.storage.objects[f"incoming/{workspace['lab_id']}/{iid}/0"] = Kept(contents[0][:60], {}, lab.storage.now())
    sending.parts[2] = b"short"
    assert lab.arrived(iid, 0, 1) == [0, PIECE] and not lab.saved(iid) and not lab.storage.objects
    lab.storage.later += 2  # one name is written once a second
    assert [[part["offset"] for part in one["parts"]] for one in lab.addresses(iid, 0, 1)] == [[0], [PIECE]]
    lab.send(iid, 0, 1)
    assert lab.arrived(iid, 0, 1) == [100, 2 * PIECE] and [lab.stored(iid, number) for number in (0, 1)] == contents


def test_a_file_that_is_not_put_together_is_never_said_to_be_there(lab, monkeypatch):
    contents = [SOURCE.randbytes(3 * PIECE), SOURCE.randbytes(2 * PIECE), b"small"]
    iid = lab.choose(*contents)["id"]
    lab.send(iid, 0, 1, 2)
    part, join = lab.addresses(iid, 0), Objects.join

    def meanwhile(self, key, upload, parts):
        """Another window sends a part once more, and its connection breaks: the storage has neither."""
        if key.endswith("/0"):
            lab.storage.sending[upload].parts.pop(3)
        join(self, key, upload, parts)

    with monkeypatch.context() as patched:
        patched.setattr(Objects, "join", meanwhile)
        assert lab.arrived(iid, 0, 1, 2) == [3 * PIECE - 1, 2 * PIECE, 5]
    # The others are noted. What has come of this one stays, and only the part that is missing is asked for.
    assert part[0]["parts"] == [] and set(lab.saved(iid)) == {"1", "2"} and len(lab.storage.sending) == 1
    assert [one["offset"] for one in lab.addresses(iid, 0)[0]["parts"]] == [2 * PIECE]
    lab.send(iid, 0)
    with monkeypatch.context() as patched:  # The storage has just thrown it away.
        patched.setattr(Objects, "join", lambda *_: (_ for _ in ()).throw(FileNotFoundError("stored_file_missing")))
        assert lab.arrived(iid, 0) == [3 * PIECE - 1] and "0" not in lab.saved(iid)
    assert lab.arrived(iid, 0) == [3 * PIECE] and lab.stored(iid, 0) == contents[0]


def test_a_part_that_is_sent_again_and_breaks_off_is_asked_for_again(lab):
    content = SOURCE.randbytes(2 * PIECE + 1)
    iid = lab.choose(content)["id"]
    first = lab.addresses(iid, 0)[0]["parts"][0]
    lab.send(iid, 0)
    place = urlsplit(first["url"])
    with socket.create_connection((place.hostname, place.port)) as connection:
        connection.sendall(f"PUT {place.path}?{place.query} HTTP/1.1\r\nHost: {place.netloc}\r\nContent-Length: {PIECE}\r\n\r\nhalf".encode())
        connection.shutdown(socket.SHUT_WR)
        assert b"IncompleteBody" in b"".join(iter(lambda: connection.recv(1000), b""))
    assert lab.arrived(iid, 0) == [PIECE + 1]
    lab.send(iid, 0)
    assert lab.arrived(iid, 0) == [len(content)] and lab.stored(iid, 0) == content


def test_a_storage_that_is_busy_with_one_file_holds_up_no_other(lab):
    content = SOURCE.randbytes(2 * PIECE)
    iid = lab.choose(content, b"one", b"two")["id"]
    lab.send(iid, 0, 1, 2)
    lab.storage.busy = 3  # as often as the library asks
    assert lab.arrived(iid, 0, 1, 2) == [2 * PIECE - 1, 3, 3] and set(lab.saved(iid)) == {"1", "2"}
    lab.storage.busy = 1
    assert lab.arrived(iid, 0) == [2 * PIECE] and lab.stored(iid, 0) == content
    more = lab.choose(b"one", b"two", b"", client_id=CLIENT_ID[:-1] + "2")["id"]
    lab.send(more, 0, 1, 2)

    def refuse(method, key):
        if key.endswith(refused):
            raise Refused(403, "AccessDenied")

    lab.storage.hold, refused = refuse, f"{more}/0"
    assert lab.arrived(more, 0, 1) == [0, 3] and set(lab.saved(more)) == {"1"}
    refused = f"{more}/2"  # No number says of an empty file that it is not there.
    assert lab.of(more, "/arrived", 503, json={"numbers": [0, 2]}) == {"detail": "busy_try_again"} and set(lab.saved(more)) == {"0", "1"}


def test_what_happens_to_the_import_meanwhile_counts(lab):
    """While the storage is asked for a file, others are noted, one is taken out and one is to come once more."""
    iid = lab.choose(b"zero", b"one", b"two", b"three")["id"]
    lab.send(iid, 0, 1, 2, 3)
    done = []

    def meanwhile(method, key):
        if method != "HEAD" or not key.endswith("/0") or done:
            return
        done.append(key)
        assert lab.arrived(iid, 3) == [5]
        lab.of(iid, "/files/1", method="DELETE")
        with lab.store.transaction() as conn:
            row = conn.execute(imports.select().where(imports.c.id == iid)).mappings().one()
            conn.execute(update(imports).where(imports.c.id == iid).values(files=[{**file, "copy": 1} if number == 2 else file for number, file in enumerate(row["files"])]))

    lab.storage.hold = meanwhile
    assert lab.arrived(iid, 0, 1, 2) == [4, 2, 2]
    lab.storage.hold = lambda method, key: None
    assert set(lab.saved(iid)) == {"0", "3"} and sorted(key.rsplit("/", 1)[1] for key in lab.storage.objects) == ["0", "3"]
    assert [part["bytes"] for part in lab.addresses(iid, 2)[0]["parts"]] == [3]


def test_the_storage_tells_of_what_comes_in_pages(lab):
    contents = [SOURCE.randbytes(4 * PIECE + 3) for _ in range(5)]
    iid = lab.choose(*contents)["id"]
    lab.storage.page = 2
    lab.send(iid, *range(5), parts=4)
    assert [one["received"] for one in lab.of(iid, "/files", method="GET")] == [4 * PIECE] * 5
    assert [[part["offset"] for part in one["parts"]] for one in lab.addresses(iid, *range(5))] == [[4 * PIECE]] * 5 and len(lab.storage.sending) == 5
    lab.send(iid, *range(5))
    assert lab.arrived(iid, *range(5)) == [*map(len, contents)] and [lab.stored(iid, number) for number in range(5)] == contents


def test_a_name_may_hold_any_character(lab):
    """PostgreSQL ends a statement that looks into a document with a NUL character."""
    lab.contents = [b"one", b"two"]
    iid = lab.ask("POST", f"/v1/workspaces/{lab.wid}/imports", 202, json={"client_import_id": CLIENT_ID, "files": [
        {"path": f"KO\0/{name}.czi", "bytes": 3, "modified": 1} for name in ("日本", "\U0001f600")]})["id"]
    lab.send(iid, 0, 1)
    assert lab.arrived(iid, 0) == [3]
    assert [one["received"] for one in lab.of(iid, "/files", method="GET")] == [3, 0] and lab.arrived(iid, 0, 1) == [3, 3]


def test_an_import_says_why_its_reading_waits_as_every_other_job_does(lab):
    """The budget of the month is used up: the reading can wait for days, and the screen says so."""
    iid = lab.choose(b"small")["id"]
    lab.send(iid, 0)
    lab.arrived(iid, 0)
    started = lab.of(iid, "/start", 202)
    assert (started["state"], started["waiting"]) == ("queued", None)
    for changed, said in (({"waiting": "budget"}, ("queued", "budget")), ({"state": "running"}, ("reading", None))):
        with lab.store.transaction() as conn:
            conn.execute(update(jobs).where(jobs.c.id == started["job_id"]).values(**changed))
        [listed], alone = lab.ask("GET", f"/v1/workspaces/{lab.wid}/imports"), lab.of(iid, "", method="GET")
        assert (listed["state"], listed["waiting"]) == (alone["state"], alone["waiting"]) == said
        if said[1]:
            assert lab.ask("GET", f"/v1/jobs/{started['job_id']}")["waiting"] == said[1]


def test_no_request_moves_the_lists_of_the_import(lab):
    """They hold a row for each of up to 10,000 files, and a request is about a few of them."""
    iid = lab.choose(*(b"%d" % number for number in range(30)))["id"]
    lab.send(iid, *range(30))
    lab.arrived(iid, *range(20))
    asked = []
    event.listen(lab.store.engine, "before_cursor_execute", lambda conn, cursor, statement, parameters, *_: asked.append((statement, str(parameters))))
    lab.addresses(iid, 3, 25)
    assert lab.arrived(iid, 3, 25) == [1, 2]
    assert asked and not [statement for statement, _ in asked if re.search(r"SELECT [^()]*\bimports\.(files|storage)\b", statement)]
    assert not [given for _, given in asked if f"{iid}/4" in given or f"{iid}/26" in given] and len(lab.saved(iid)) == 21


def test_another_copy_of_a_file_has_a_name_of_its_own_and_the_one_before_goes_when_it_is_there(lab):
    iid = lab.choose(b"cut off", b"whole")["id"]
    lab.send(iid, 0, 1)
    lab.arrived(iid, 0, 1)
    before = lab.saved(iid)["0"]["key"]
    with lab.store.transaction() as conn:  # as the reading says it
        conn.execute(update(imports).where(imports.c.id == iid).values(found={"without": [{"why": "cut_off", "numbers": [0], "path": "KO/日本 0.czi"}]}))
    [asked] = lab.of(iid, "/files", 202, json={"files": [{"path": "KO/日本 0.czi", "bytes": 7, "modified": 0}]})
    assert (asked["number"], asked["received"]) == (0, 0) and lab.saved(iid)["0"]["key"] == before
    lab.send(iid, 0)
    assert set(lab.storage.objects) >= {before, f"{before}-1"}
    assert lab.arrived(iid, 0) == [7]
    entry = lab.saved(iid)["0"]
    assert (entry["key"], entry["copy"]) == (f"{before}-1", 1) and before not in lab.storage.objects
    assert lab.arrived(iid, 0, 1) == [7, 5]


def test_a_window_that_notes_a_file_late_changes_nothing_that_is_noted(lab, monkeypatch):
    """Another window has noted the file since. The first one is of the same copy; then of the copy before the one that is to come."""
    real, seen = CloudArrivals._note, []
    iid = lab.choose(b"first", b"other")["id"]
    lab.send(iid, 0, 1)

    def late(self, *given):
        monkeypatch.setattr(CloudArrivals, "_note", real)
        lab.arrived(iid, 0, 1)
        with lab.store.transaction() as conn:
            storage = lab.saved(iid)
            storage["0"]["sha256"] = storage["1"]["sha256"] = "a" * 64  # A container has read them.
            files = conn.execute(imports.select().where(imports.c.id == iid)).mappings().one()["files"]
            conn.execute(update(imports).where(imports.c.id == iid).values(storage=storage, files=[files[0], {**files[1], "copy": 1}]))
        seen.append(storage)
        return real(self, *given)

    monkeypatch.setattr(CloudArrivals, "_note", late)
    assert lab.arrived(iid, 0, 1) == [5, 4]  # The other one has to come once more.
    assert lab.saved(iid) == seen[0] and {entry["key"] for entry in seen[0].values()} == {*lab.storage.objects}


def test_what_is_taken_out_or_forgotten_leaves_the_storage_and_only_that(lab):
    contents = [SOURCE.randbytes(9) for _ in range(12)]
    iid = lab.choose(*contents, SOURCE.randbytes(2 * PIECE))["id"]
    lab.send(iid, *range(12))
    lab.send(iid, 12, parts=1)
    lab.arrived(iid, *range(12))
    lab.of(iid, "/files/1", method="DELETE")
    assert sorted(int(key.rsplit("/", 1)[1]) for key in lab.storage.objects) == [0, *range(2, 12)] and "1" not in lab.saved(iid)
    assert lab.addresses(iid, 0, 1, status=404) == {"detail": "import_file_not_found"} == lab.addresses(iid, 99, status=404)
    lab.of(iid, "/files/12", method="DELETE")
    assert not lab.storage.sending
    # A storage that does not answer keeps nobody from putting an import away. What stays is swept away later.
    lab.storage.failing = 3
    assert lab.of(iid, "", method="DELETE") == {"deleted": True}
    assert lab.storage.objects and lab.addresses(iid, 0, status=404) == {"detail": "import_not_found"}
    lab.storage.failing = 0
    again = lab.choose(b"other", client_id=CLIENT_ID[:-1] + "2")["id"]
    lab.send(again, 0)
    lab.of(again, "", method="DELETE")
    assert not [key for key in lab.storage.objects if again in key]


def test_an_address_is_good_for_one_piece_of_one_file_and_for_a_time(lab, storage):
    content = SOURCE.randbytes(2 * PIECE)
    iid = lab.choose(b"small", content)["id"]
    small, large = lab.addresses(iid, 0, 1)
    [one], [first, second] = small["parts"], large["parts"]
    assert put(one, b"small", headers={"content-type": "application/octet-stream"}) == 403  # else it could write over what is there
    assert put({**one, "url": one["url"].replace(f"/{iid}/0?", f"/{iid}/2?")}, b"small") == 403
    assert put({**first, "url": first["url"].replace("partNumber=1", "partNumber=3")}, content[:PIECE]) == 403
    assert put(one, None, method="GET") == 403
    storage.later = 901
    assert [put(one, b"small"), put(second, content[PIECE:])] == [403, 403]
    storage.later = 0
    # Someone of another laboratory gets no address, whichever workspace they name.
    other = Lab(lab.app, storage, lab=statements.OTHER_LAB)
    assert lab.wid != other.wid
    for path in (f"/v1/workspaces/{lab.wid}/imports/{iid}", f"/v1/workspaces/{other.wid}/imports/{iid}"):
        for what in ("addresses", "arrived"):
            other.ask("POST", f"{path}/{what}", 404, json={"numbers": [0]})


def test_a_file_of_any_length_fits_in_the_parts_that_the_storage_takes():
    for size in (17 * 1024**2, 160 * 1024**3, 160 * 1024**3 + 1, 5 * 1024**4):
        length = arrivals.part_bytes(size)
        assert length >= 16 * 1024**2 and -(-size // length) <= 10_000 and length <= 5 * 1024**3
    assert arrivals.part_bytes(16 * 1024**2 * 10_000) == 16 * 1024**2


def test_no_more_than_32_addresses_of_one_file_come_at_once(lab, monkeypatch):
    monkeypatch.setattr(arrivals, "SHOWN_PARTS", 2)
    content = SOURCE.randbytes(4 * PIECE + 5)
    iid = lab.choose(content)["id"]
    for shown in (2, 2, 1, 0):
        assert len(lab.addresses(iid, 0)[0]["parts"]) == shown
        lab.send(iid, 0)
    assert lab.arrived(iid, 0) == [len(content)] and hashlib.sha256(lab.stored(iid, 0)).digest() == hashlib.sha256(content).digest()


def test_a_storage_that_does_not_answer_is_said_as_such(lab):
    iid = lab.choose(b"small")["id"]
    lab.send(iid, 0)
    for what in ("addresses", "arrived"):
        lab.storage.failing = 3
        assert lab.of(iid, f"/{what}", 503, json={"numbers": [0]}) == {"detail": "busy_try_again"}
    assert lab.arrived(iid, 0) == [5]


def test_each_edition_has_its_own_way_and_no_other(lab, tmp_path):
    from cytellect_api.app import create_app
    from cytellect_api.config import Settings

    pc = create_app(Settings(tmp_path / "pc", app_origin="http://test"))
    assert operations(lab.app) >= ROUTES and PIECES not in operations(lab.app)
    assert not operations(pc) & ROUTES and PIECES in operations(pc)
    assert lab.client.put(f"/v1/workspaces/{lab.wid}/imports/x/files/0", headers=HEADERS, content=b"").status_code == 405
