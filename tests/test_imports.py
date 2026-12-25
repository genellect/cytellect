"""Imports: the files that a researcher chose arrive whole, whatever they are, and are kept as they were."""
import hashlib
import json
import threading
from pathlib import Path
from typing import get_args

import pytest
from cytellect_analysis.import_files import LONGEST, places
from cytellect_analysis.import_words import aside_reason, axis_note, no_picture_words, reading_lines
from cytellect_api import imports as module
from cytellect_api.app import create_app
from cytellect_api.config import Settings
from cytellect_api.db import imports, jobs
from fastapi.testclient import TestClient
from test_api_worker import HEADERS

FORMATS = Path(__file__).resolve().parents[1] / "fixtures/public/formats"
CLIENT_ID = "00000000-0000-4000-8000-000000000001"


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("CYTELLECT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CYTELLECT_APP_ORIGIN", "http://test")
    monkeypatch.setenv("CYTELLECT_SECURE_COOKIES", "false")
    monkeypatch.setattr(module, "RESERVE_BYTES", 0)  # how full the disk of the tests is does not matter
    app = create_app(Settings.from_env())
    client = TestClient(app)
    assert client.post("/v1/invitations/redeem", json={"token": app.state.store.invite()}, headers=HEADERS).status_code == 200
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "images"}).json()["id"]
    return client, app.state.store, wid


def announce(client, wid, files, client_id=CLIENT_ID, **more):
    """``files``: what is chosen, [(path, content)]."""
    return client.post(f"/v1/workspaces/{wid}/imports", headers=HEADERS, json={
        "client_import_id": client_id, "files": [{"path": path, "bytes": len(content)} for path, content in files], **more})


def send(client, wid, iid, number, content, offset=0):
    return client.put(f"/v1/workspaces/{wid}/imports/{iid}/files/{number}?offset={offset}", headers=HEADERS, content=content)


CHOSEN = [("Experiment 1/Image1.oif", b"\xff\xfe[\x00F\x00"), ("Experiment 1/Image1.oif.files/s_C001Z001.tif", b"II*\x00" + bytes(100)),
          ("notes.txt", b"stained on Monday"), ("../../outside.tif", b"II*\x00"), ("empty.czi", b"")]


def test_every_file_arrives_whole_whatever_it_is_and_wherever_it_says_it_lies(lab):
    client, store, wid = lab
    answer = announce(client, wid, CHOSEN)
    assert answer.status_code == 202, answer.text
    view = answer.json()
    assert (view["state"], view["progress"], view["fields"], view["job_id"]) == (
        "receiving", {"files": 5, "bytes": sum(len(content) for _, content in CHOSEN), "read": 0, "fields": 0, "now": None}, [], None)
    iid = view["id"]
    for number, (_, content) in enumerate(CHOSEN):
        assert send(client, wid, iid, number, content).json() == {"number": number, "received": len(content), "bytes": len(content)}
    record = store.one(imports, id=iid)
    kept = {place.relative_to(store.root).as_posix(): place.read_bytes() for place in (store.root / "workspaces").rglob("*") if place.is_file()}
    folder = f"workspaces/{wid}/imports/{iid[:8]}/files"
    assert kept == {f"{folder}/{file['place']}": content for file, (_, content) in zip(record["files"], CHOSEN, strict=True)}
    assert [file["path"] for file in record["files"]] == [path for path, _ in CHOSEN]
    assert not (store.root.parent / "outside.tif").exists()
    # The same request again is the same import; another choice under its id is not.
    assert announce(client, wid, CHOSEN).json()["id"] == iid
    assert announce(client, wid, CHOSEN[:1]).json() == {"detail": "import_id_conflict"}
    # Reading starts when the screen says so, and the import is listed with its workspace.
    started = client.post(f"/v1/workspaces/{wid}/imports/{iid}/start", headers=HEADERS)
    assert (started.status_code, started.json()["state"]) == (202, "queued")
    assert [one["id"] for one in client.get(f"/v1/workspaces/{wid}/imports").json()] == [iid]
    assert client.post(f"/v1/workspaces/{wid}/imports/{iid}/start", headers=HEADERS).json()["job_id"] == started.json()["job_id"]
    assert [job["kind"] for job in store.rows(jobs, workspace_id=wid)] == ["import"]


def test_a_large_file_comes_in_pieces_and_goes_on_after_a_break(lab, monkeypatch):
    client, store, wid = lab
    monkeypatch.setattr(module, "PIECE_BYTES", 3_000_000)
    content = hashlib.sha256(b"x").digest() * 250_000  # 8 MB, as numbers
    iid = announce(client, wid, [("big.nd2", content)]).json()["id"]
    assert send(client, wid, iid, 0, content[:3_000_000]).json()["received"] == 3_000_000
    # A piece too far on, one that is too large, and one that goes past the announced end are refused; nothing is lost.
    assert send(client, wid, iid, 0, b"later", offset=5_000_000).json() == {"detail": "import_piece_missing"}
    assert send(client, wid, iid, 0, content[:3_000_001]).status_code == 413
    assert send(client, wid, iid, 0, content[-10:] + b"more", offset=3_000_000).json()["received"] == 3_000_014
    waiting = client.get(f"/v1/workspaces/{wid}/imports/{iid}/files").json()
    assert waiting == [{"number": 0, "path": "big.nd2", "bytes": len(content), "modified": None, "received": 3_000_014}]
    for offset in range(3_000_000, len(content), 3_000_000):
        answer = send(client, wid, iid, 0, content[offset:offset + 3_000_000], offset=offset)
    assert answer.json()["received"] == len(content)
    assert send(client, wid, iid, 0, b"more", offset=len(content)).json() == {"detail": "import_file_longer_than_announced"}
    place = store.root / "workspaces" / wid / "imports" / iid[:8] / "files" / "big.nd2"
    assert place.read_bytes() == content


def test_a_folder_that_was_forgotten_is_added_to_the_same_import(lab):
    client, store, wid = lab
    chosen = [{"path": path, "bytes": len(content), "modified": 1_766_000_000_000} for path, content in CHOSEN[:2]]
    iid = client.post(f"/v1/workspaces/{wid}/imports", headers=HEADERS, json={"client_import_id": CLIENT_ID, "files": chosen[:1]}).json()["id"]
    more = client.post(f"/v1/workspaces/{wid}/imports/{iid}/files", headers=HEADERS, json={"files": chosen})
    assert [(one["number"], one["path"], one["modified"]) for one in more.json()] == [
        (0, CHOSEN[0][0], 1_766_000_000_000), (1, CHOSEN[1][0], 1_766_000_000_000)]
    assert send(client, wid, iid, 1, CHOSEN[1][1]).status_code == 200
    # Beside the file that names it, so that a reader finds it there.
    found = [place.relative_to(store.root / "workspaces" / wid / "imports" / iid[:8] / "files").as_posix()
             for place in (store.root / "workspaces").rglob("*.tif")]
    assert found == ["Experiment 1/Image1.oif.files/s_C001Z001.tif"]


def test_two_folders_of_one_name_never_lose_an_image(lab):
    """Uncompressed images of one camera have one size, and a folder that is chosen by itself gives short names."""
    client, store, wid = lab
    image = {"path": "DMSO/1.tif", "bytes": 4}
    iid = client.post(f"/v1/workspaces/{wid}/imports", headers=HEADERS, json={
        "client_import_id": CLIENT_ID, "files": [{**image, "modified": 1}, image]}).json()["id"]
    more = client.post(f"/v1/workspaces/{wid}/imports/{iid}/files", headers=HEADERS, json={
        "files": [{**image, "modified": 2}, {**image, "modified": 1}, image, {**image, "modified": 2}]}).json()
    assert [one["number"] for one in more] == [2, 0, 3, 2]  # only the one that agrees in all three is there already
    for number in range(4):
        assert send(client, wid, iid, number, f"day{number}".encode()).json()["received"] == 4
    folder = store.root / "workspaces" / wid / "imports" / iid[:8] / "files"
    assert sorted(place.read_bytes() for place in folder.rglob("*.tif")) == [b"day0", b"day1", b"day2", b"day3"]


def test_an_import_is_reached_by_its_owner_only(lab, tmp_path):
    client, store, wid = lab
    iid = announce(client, wid, CHOSEN).json()["id"]
    other = TestClient(client.app)
    assert other.get(f"/v1/workspaces/{wid}/imports").status_code == 401
    assert other.post("/v1/invitations/redeem", json={"token": store.invite()}, headers=HEADERS).status_code == 200
    own = other.post("/v1/workspaces", headers=HEADERS, json={"title": "other"}).json()["id"]
    assert send(client, wid, iid, 0, CHOSEN[0][1]).status_code == 200  # the list of files is known now
    for workspace, expected in ((wid, "workspace_not_found"), (own, "import_not_found")):
        assert send(other, workspace, iid, 0, b"x").json() == {"detail": expected}
        assert other.get(f"/v1/workspaces/{workspace}/imports/{iid}").json() == {"detail": expected}
        assert other.post(f"/v1/workspaces/{workspace}/imports/{iid}/start", headers=HEADERS).json() == {"detail": expected}
    assert client.put(f"/v1/workspaces/{wid}/imports/{iid}/files/0", content=b"x").json() == {"detail": "origin_or_csrf_invalid"}


def test_an_import_without_fields_can_be_forgotten(lab):
    client, store, wid = lab
    iid = announce(client, wid, CHOSEN).json()["id"]
    assert send(client, wid, iid, 0, CHOSEN[0][1]).status_code == 200
    assert client.delete(f"/v1/workspaces/{wid}/imports/{iid}", headers=HEADERS).json() == {"deleted": True}
    assert client.get(f"/v1/workspaces/{wid}/imports").json() == []
    assert not (store.root / "workspaces" / wid / "imports" / iid[:8]).exists()
    assert client.get("/v1/workspaces").json()[0]["bytes"] == 0


@pytest.mark.parametrize("place", ["before its next byte", "before it takes its place", "while it takes its place"])
def test_an_import_can_be_forgotten_while_another_window_still_sends_it(lab, monkeypatch, place):
    """The other window is held at a place of its request until the import is gone."""
    client, store, wid = lab
    iid = announce(client, wid, [("day/1.tif", bytes(3000)), ("day/2.tif", bytes(3000))]).json()["id"]
    assert [send(client, wid, iid, number, bytes(1000 + 2000 * (number == 0))).status_code for number in (0, 1)] == [200, 200]
    held, gone, answers = threading.Event(), threading.Event(), []

    def hold():
        held.set()
        assert gone.wait(60)

    def rest():
        if place == "before its next byte":
            hold()
        yield bytes(2000)

    for name, where in (("arrived", "before it takes its place"), ("moved", "while it takes its place")):
        if place == where:
            monkeypatch.setattr(module, name, lambda *more, whole=getattr(module, name): (hold(), whole(*more))[1])
    window = threading.Thread(target=lambda: answers.append(send(client, wid, iid, 1, rest(), offset=1000)))
    window.start()
    try:
        assert held.wait(60)
        assert client.delete(f"/v1/workspaces/{wid}/imports/{iid}", headers=HEADERS).json() == {"deleted": True}
    finally:
        gone.set()
        window.join(60)
    assert [(answer.status_code, answer.json()) for answer in answers] == [(404, {"detail": "import_not_found"})]
    assert not list((store.root / "workspaces" / wid / "imports").iterdir()) and client.get("/v1/workspaces").json()[0]["bytes"] == 0


def test_only_a_number_that_was_announced_is_a_file(lab):
    client, _, wid = lab
    iid = announce(client, wid, [("a.tif", b"II*\0")]).json()["id"]
    assert {number: send(client, wid, iid, number, b"x").json()["detail"] for number in (-1, 1, 10**9)} == dict.fromkeys((-1, 1, 10**9), "import_file_not_found")


def test_the_room_is_looked_at_for_every_piece(lab, monkeypatch):
    client, _, wid = lab
    iid = announce(client, wid, [("a.tif", bytes(3000))]).json()["id"]
    assert send(client, wid, iid, 0, bytes(1000)).json()["received"] == 1000
    free = module.shutil.disk_usage(".")
    with monkeypatch.context() as full:
        full.setattr(module, "RESERVE_BYTES", 5000)
        full.setattr(module.shutil, "disk_usage", lambda _path: free._replace(free=5100))
        answer = send(client, wid, iid, 0, bytes(2000), offset=1000)
        assert (answer.status_code, answer.json()) == (413, {"detail": "disk_full"})
    assert send(client, wid, iid, 0, bytes(2000), offset=1000).json()["received"] == 3000


def test_the_room_on_the_disk_is_the_only_end(lab, monkeypatch):
    client, _, wid = lab
    free = module.shutil.disk_usage(".")
    monkeypatch.setattr(module, "RESERVE_BYTES", 5000)
    monkeypatch.setattr(module.shutil, "disk_usage", lambda _path: free._replace(free=5100))
    assert announce(client, wid, [("a.tif", bytes(101))]).json() == {"detail": "disk_full"}
    assert announce(client, wid, [("a.tif", bytes(100))]).status_code == 202


def test_names_from_outside_never_leave_the_folder_and_never_meet():
    chosen = ["../../etc/passwd", "C:\\x\\..\\a.tif", "a.tif", "A.TIF", "a", "a/b.tif", "con.tif", "x/nul", "a:b?.tif", "..", "/", "dir ./b .tif ",
              "名前/データ.lif", "e\u0301.tif", "\u00e9.tif", "x" * 300 + ".tif", "x" * 299 + "y.tif", "a.tif"]
    found = places(chosen)
    assert len({place.casefold() for place in found}) == len(chosen)
    for place in found:
        parts = place.split("/")
        assert parts == [part for part in parts if part not in ("", ".", "..")] and len(place) <= LONGEST
        assert not any(set(part) & set('<>:"|?*\\') or part != part.rstrip(". ") or part.split(".")[0].lower() in ("con", "nul") for part in parts)
    assert found[2] == "a.tif" and found[12] == "~2/名前/データ.lif"  # after A.TIF, which not every disk keeps apart from a.tif
    # What is there keeps its place, and a set keeps the names that its files know each other by, however long its folders are.
    assert places(["a.tif"], [("a.tif", "a.tif")]) == ["~2/a.tif"]
    assert places(["a.tif", "b.tif"], [("a.tif", "a.tif"), ("a.tif", "~2/a.tif")]) == ["~3/a.tif", "~3/b.tif"]
    assert places(["b.tif"], [("a.tif", "a.tif"), ("a.tif", "~2/a.tif")]) == ["~2/b.tif"]
    deep = "/".join(["experiment " + "x" * 60] * 3)
    first, second = places([f"{deep}/Image1.oif", f"{deep}/Image1.oif.files/s_C001.tif"])
    assert second == f"{first}.files/s_C001.tif" and len(second) <= LONGEST


def test_folders_of_one_name_keep_their_sets_apart():
    """Day 1 and day 2, each with a folder DMSO that was chosen by itself, and in the second one more height."""
    day = ["DMSO/Image1.oif", "DMSO/Image1.oif.files/s_C001.tif"]
    found = places([*day, *day, "DMSO/Image1.oif.files/s_C002.tif", "DMSO/Image2.oif"])
    assert found == [*day, *(f"~2/{path}" for path in day), "~2/DMSO/Image1.oif.files/s_C002.tif", "~2/DMSO/Image2.oif"]


def test_every_answer_has_words():
    for why in get_args(module.Aside):
        assert aside_reason(why, "a.tif", 2) and aside_reason(why)
    assert set(module.REASONS) == set(get_args(module.Nothing))
    for why in module.REASONS:
        reason, _ = no_picture_words(why, names=["a.oif"], needs=["a.oif.files"], form=".mrxs", size=8)
        assert reason
    reading = {"heights": {"count": 14, "mode": "projection", "first": 0, "last": 13, "step_um": 0.5}, "times": {"count": 3, "used": 0}, "colours": []}
    assert reading_lines(reading) == ["Z 14 枚（間隔 0.5 µm）：明るさは合計、輪郭は最大値", "時刻 3 のうち、1 番目（0 分）"]
    assert axis_note(reading) == "Z 14 枚の合計、0 分"
    assert axis_note({"colours": []}) is None
    assert json.dumps(reading)  # facts only
