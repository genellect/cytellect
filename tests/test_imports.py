"""Imports: the files that a researcher chose arrive whole, whatever they are, and are kept as they were."""
import contextlib
import hashlib
import json
import ntpath
import random
import sys
import threading
from pathlib import Path, PurePosixPath, PureWindowsPath
from types import SimpleNamespace
from typing import get_args

import pytest
from cytellect_analysis.import_files import DEVICES, LONGEST, folder_of, places
from cytellect_analysis.import_words import aside_reason, axis_note, no_picture_words, reading_lines
from cytellect_api import imports as module
from cytellect_api.app import create_app
from cytellect_api.config import Settings
from cytellect_api.db import Store, imports, jobs
from cytellect_api.storage import clean
from fastapi.testclient import TestClient
from sqlalchemy import update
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
        assert other.delete(f"/v1/workspaces/{workspace}/imports/{iid}/files/0", headers=HEADERS).json() == {"detail": expected}
        assert other.put(f"/v1/workspaces/{workspace}/imports/{iid}/arrangement", headers=HEADERS, json={"version": 0}).json() == {"detail": expected}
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
    with monkeypatch.context() as full:
        full.setattr(module, "RESERVE_BYTES", 5000)
        full.setattr(module.shutil, "disk_usage", lambda _path: SimpleNamespace(total=9000, used=3900, free=5100))
        answer = send(client, wid, iid, 0, bytes(2000), offset=1000)
        assert (answer.status_code, answer.json()) == (413, {"detail": "disk_full"})
    assert send(client, wid, iid, 0, bytes(2000), offset=1000).json()["received"] == 3000


def test_the_room_on_the_disk_is_the_only_end(lab, monkeypatch):
    client, _, wid = lab
    monkeypatch.setattr(module, "RESERVE_BYTES", 5000)
    monkeypatch.setattr(module.shutil, "disk_usage", lambda _path: SimpleNamespace(total=9000, used=3900, free=5100))
    # A file that does not fit is refused by itself, at its first piece; what fits is taken.
    iid = announce(client, wid, [("large.tif", bytes(101)), ("small.tif", bytes(100))]).json()["id"]
    assert send(client, wid, iid, 0, bytes(1)).json() == {"detail": "disk_full"}
    assert send(client, wid, iid, 1, bytes(100)).json()["received"] == 100
    monkeypatch.setattr(module.shutil, "disk_usage", lambda _path: SimpleNamespace(total=9000, used=4001, free=4999))
    assert announce(client, wid, [("c.tif", bytes(1))], client_id="00000000-0000-4000-8000-0000000000ff").json() == {"detail": "disk_full"}


# --- names ---

# What a path may hold: names that lead elsewhere, by the rules of any system, and those that not every disk takes or keeps apart.
PIECES = ["..", ".", "", "...", ".. ", "C:", "c:\\", "\\\\server\\share", "/", "\\", "con", "NUL.tif", "aux.", "com1", "a:b", "a.tif:stream", "~2", "~deadbeef", "a", "A",
          "a.", "a ", "a.tif", "x" * 300, "x" * 299 + "y", "\u202e", "e\u0301", "\u00e9", "核", "核" * 90, "%2e%2e", "．．", "x.oif", "x.oif.files", "_x_", "x.vsi", "s.ets",
          "\x00", "\n", "?", "*", "<", "|"]


def lies_below(place: str) -> bool:
    """Whether a place lies below the folder that it belongs to, wherever that is, and can be written as it is: by the rules of Windows,
    where a letter with a colon names a disk, a backslash parts two names, and dots and spaces at the end of a name are dropped."""
    home, parts = PureWindowsPath("D:/data/files"), place.split("/")
    there = PureWindowsPath(ntpath.normpath(home.joinpath(*parts)))
    return there.is_relative_to(home) and there.parts[len(home.parts):] == tuple(parts) and len(place) <= LONGEST and all(
        part == part.rstrip(". ") and not set(part) & set('<>:"|?*\\') and all(ord(letter) > 31 for letter in part)
        and part.split(".")[0].rstrip().lower() not in DEVICES for part in parts)


def test_every_place_is_made_of_names_alone_and_none_is_given_twice():
    """Whatever is chosen, in up to three steps, and whatever a file says that it looks for."""
    names = random.Random(20261226)

    def path(most):
        return names.choice(("", "/", "\\", "C:\\", "//", "../")) + names.choice("/\\").join(names.choice(PIECES) for _ in range(names.randint(1, most)))

    for _ in range(2000):
        there = list[tuple[str, str]]()
        for _ in range(names.randint(1, 3)):
            chosen = [path(6) for _ in range(names.randint(1, 8))]
            missed = [(names.choice(["", *(place.rpartition("/")[0] for _, place in there)]), path(4)) for _ in range(names.randint(0, 3))]
            there += zip(chosen, places(chosen, there, missed), strict=True)
        found = [place.casefold() for _, place in there]  # not every disk keeps A.TIF apart from a.tif
        folders = {place.rpartition("/")[0] for place in found}
        assert all(map(lies_below, (place for _, place in there))), there
        assert len(set(found)) == len(found) and not {*found} & {folder[:end] for folder in folders for end in range(1, len(folder) + 1) if folder[end:end + 1] in ("", "/")}


def test_an_image_keeps_the_folder_that_belongs_to_it():
    """Whatever both are called, however long the folders above them are, whether they are chosen at once or one after the other, and also
    when the folder is chosen by itself."""
    names = random.Random(20261226)
    words = ("Exp", "Day 1", "2025-12-24 NPM1 knockdown siRNA no2 replicate 3", "DAPI GFP 60x oil z-stack 0.3um step", "日ごとの画像", "w" * 60)
    for turn in range(6000):
        main = names.choice(("x", "spleen 2", "a.b", "名前" * names.randint(1, 30), "n" * names.randint(1, 140))) + names.choice((".oif", ".vsi", ".OIF", ".mrxs"))
        above = "/".join(names.choice(words) for _ in range(names.randint(0, 8)))[:250].rstrip("/ .")
        own, kind = folder_of(PurePosixPath(main)).name, PurePosixPath(main).suffix.lower()
        parts = [f"{own}/{name}" for name in {".oif": ("s_C001Z001.tif", "s_C002Z001.tif"), ".vsi": ("stack1/frame_t_0.ets",), ".mrxs": ("Slidedat.ini", "Data0000.dat")}[kind]]
        whole = [f"{above}/{name}".lstrip("/") for name in (main, *parts)]
        ways = [(whole, []), (whole[::-1], []), (whole[:1], whole[1:]), (whole[1:], whole[:1])]
        first, second = (*ways, (whole[:1], parts), (parts, whole[:1]), (whole[:2], whole[2:]))[turn % 7]
        # Other files that lie there already, in the folders above it.
        folders = above.split("/")
        others = ["/".join(filter(None, (*folders[:names.randint(0, len(folders))], names.choice(words), f"{number}{'o' * names.randint(0, 70)}.tif")))
                  for number in range(names.randint(0, 3))]
        found = dict(zip([*others, *first], places([*others, *first]), strict=True))
        found |= zip(second, places(second, [*found.items()]), strict=True)
        inside = f"{folder_of(PurePosixPath(found[whole[0]])).as_posix()}/".lower()
        assert all(place.lower().startswith(inside) for path, place in found.items() if path not in (whole[0], *others)) and max(map(len, found.values())) <= LONGEST, found


def test_a_file_that_another_one_looks_for_is_placed_where_it_looks():
    """Chosen later, without the folder that it was in."""
    there = [("Day 1/f_C0.ome.tif", "Day 1/f_C0.ome.tif"), ("Day 2/f_C0.ome.tif", "Day 2/f_C0.ome.tif")]
    assert places(["f_C1.ome.tif", "a.tif"], there, [("Day 1", "f_C1.ome.tif")]) == ["Day 1/f_C1.ome.tif", "a.tif"]
    # Below it, and the files of a folder that is missed.
    assert places(["well 1/b.tif", "Images/c.tif"], there, [("Day 1", "data/well 1/b.tif"), ("Day 2", "Images")]) == ["Day 1/data/well 1/b.tif", "Day 2/Images/c.tif"]
    # Nobody knows which of two is meant.
    assert places(["f_C1.ome.tif"], there, [("Day 1", "f_C1.ome.tif"), ("Day 2", "f_C1.ome.tif")]) == ["f_C1.ome.tif"]


def test_folders_of_one_name_keep_their_sets_apart():
    """Day 1 and day 2, each with a folder DMSO that was chosen by itself, and in the second one more height."""
    day = ["DMSO/Image1.oif", "DMSO/Image1.oif.files/s_C001.tif"]
    found = places([*day, *day, "DMSO/Image1.oif.files/s_C002.tif", "DMSO/Image2.oif"])
    assert found == [*day, *(f"~2/{path}" for path in day), "~2/DMSO/Image1.oif.files/s_C002.tif", "~2/DMSO/Image2.oif"]
    # What is there keeps its place.
    assert places(["a.tif"], [("a.tif", "a.tif")]) == ["~2/a.tif"] and places(["b.tif"], [("a.tif", "a.tif"), ("a.tif", "~2/a.tif")]) == ["~2/b.tif"]
    assert places(["a.tif", "b.tif"], [("a.tif", "a.tif"), ("a.tif", "~2/a.tif")]) == ["~3/a.tif", "~3/b.tif"]


OF_THE_DATABASE = clean.__code__.co_filename, clean.__name__


class Steps:
    """Counts the lines of our own code that are run: how much work something is, on a computer of any speed."""
    TOOL = 4

    def __enter__(self):
        self.count = 0
        events = sys.monitoring.events
        sys.monitoring.use_tool_id(self.TOOL, "steps")
        sys.monitoring.register_callback(self.TOOL, events.LINE, self._line)
        sys.monitoring.set_events(self.TOOL, events.LINE)
        return self

    def _line(self, code, _line):
        if "cytellect_" not in code.co_filename or (code.co_filename, code.co_qualname.partition(".")[0]) == OF_THE_DATABASE:  # how PostgreSQL writes a document: for SQLite a library does it
            return sys.monitoring.DISABLE
        self.count += 1

    def __exit__(self, *_):
        sys.monitoring.set_events(self.TOOL, 0)
        sys.monitoring.register_callback(self.TOOL, sys.monitoring.events.LINE, None)
        sys.monitoring.free_tool_id(self.TOOL)
        sys.monitoring.restart_events()


@contextlib.contextmanager
def locked_steps(monkeypatch):
    """How many steps each write transaction takes: the whole service waits for it."""
    found, transaction = list[int](), Store.transaction

    @contextlib.contextmanager
    def counted(self):
        with transaction(self) as conn:
            before = steps.count
            yield conn
            found.append(steps.count - before)

    with Steps() as steps, monkeypatch.context() as patched:
        patched.setattr(Store, "transaction", counted)
        yield found


@pytest.mark.parametrize("kind", ["of one name", "of many names", "that become one name"])
def test_the_work_for_names_grows_with_their_number_alone(kind):
    def chosen(count):
        if kind == "of one name":
            return ["a.tif"] * count
        if kind == "of many names":
            return [f"day {number % 40}/well {number % 7}/{number}.tif" for number in range(count)]
        return ["a" + "".join("<>:?*"[number // 5 ** place % 5] for place in range(7)) for number in range(count)]

    found = []
    for count in (5000, 20_000):
        with Steps() as steps:
            assert len(set(places(chosen(count)))) == count
        found.append(steps.count)
    assert found[1] < 4.4 * found[0] and found[1] < 150 * 20_000


@pytest.mark.parametrize("name", ["a.tif", "day {0}/{1}.tif"])
def test_no_one_waits_while_many_names_are_placed(lab, monkeypatch, name):
    client, _, wid = lab
    iid = announce(client, wid, [("first.tif", b"II*\0")]).json()["id"]
    body = {"files": [{"path": name.format(number % 50, number), "bytes": 0} for number in range(20_000)]}
    with locked_steps(monkeypatch) as found:
        answer = client.post(f"/v1/workspaces/{wid}/imports/{iid}/files", headers=HEADERS, json=body)
    assert answer.status_code == 202 and len({one["number"] for one in answer.json()}) == 20_000 and found and max(found) < 300


# --- one file ---

def test_a_file_that_gave_nothing_is_taken_once_more_when_it_is_chosen_again(lab):
    """The researcher copies it from the microscope again: its name, size and time are the same."""
    client, store, wid = lab
    body = {"files": [{"path": f"{name}.tif", "bytes": 4, "modified": 5} for name in "ab"]}
    iid = client.post(f"/v1/workspaces/{wid}/imports", headers=HEADERS, json={"client_import_id": CLIENT_ID, **body}).json()["id"]
    path, folder = f"/v1/workspaces/{wid}/imports/{iid}/files", store.root / "workspaces" / wid / "imports" / iid[:8] / "files"
    assert [send(client, wid, iid, number, b"old!").json()["received"] for number in (0, 1)] == [4, 4]
    assert [one["received"] for one in client.post(path, headers=HEADERS, json=body).json()] == [4, 4]  # nothing is known of them yet
    with store.transaction() as conn:  # as the reading says it
        conn.execute(update(imports).where(imports.c.id == iid).values(found={"without": [
            {"why": "held", "path": "a.tif", "marks": ["a.tif"], "numbers": [0], "kept": False, "set": "s"}]}, receiving=False))
    again = client.post(path, headers=HEADERS, json=body).json()
    assert [(one["number"], one["received"]) for one in again] == [(0, 0), (1, 4)] and client.get(f"/v1/workspaces/{wid}/imports/{iid}").json()["state"] == "receiving"
    # Until the new copy is there whole, the old one lies at its place; and asking twice begins nothing twice.
    assert send(client, wid, iid, 0, b"ne").json()["received"] == 2 and (folder / "a.tif").read_bytes() == b"old!"
    assert client.post(path, headers=HEADERS, json=body).json()[0]["received"] == 2 and client.get(path).json()[0]["received"] == 2
    assert send(client, wid, iid, 0, b"w!", offset=2).json()["received"] == 4 and (folder / "a.tif").read_bytes() == b"new!"
    assert client.get("/v1/workspaces").json()[0]["bytes"] == 8


def content_of(content, block=16 * 1024**2):
    """As the browser says it (apps/web/src/lib/workspace/file-content.ts)."""
    parts = [hashlib.sha256(content[at:at + block]) for at in range(0, len(content), block)]
    return parts[0].hexdigest() if len(parts) == 1 else hashlib.sha256(b"".join(part.digest() for part in parts)).hexdigest()


def test_files_that_are_chosen_again_are_known_by_what_they_hold(lab, monkeypatch):
    client, _, wid = lab
    monkeypatch.setattr(module, "CONTENT_BLOCK", 4)
    contents = [b"day1", b"day2", b"long file", b"long", b"gone", b"day1"]
    iid = announce(client, wid, [(f"{number}.tif", content) for number, content in enumerate(contents)]).json()["id"]
    for number in (0, 1, 2, 4, 5):
        assert send(client, wid, iid, number, contents[number]).status_code == 200
    assert client.delete(f"/v1/workspaces/{wid}/imports/{iid}/files/4", headers=HEADERS).status_code == 200

    def known(*files):
        answer = client.post(f"/v1/workspaces/{wid}/imports/{iid}/files/known", headers=HEADERS, json={"files": [
            {"bytes": len(content), "content": content_of(content, 4), "number": number} for content, number in files]})
        assert answer.status_code == 200, answer.text
        return answer.json()

    before = module.content_of.cache_info().misses
    assert known((b"day2", 1)) == [[1]] and module.content_of.cache_info().misses == before + 1  # the others are not read for it
    assert known((b"day2", None), (b"long file", None), (b"day1", 0), (b"day1", None)) == [[1], [2], [0], [0, 5]]  # all that hold the same
    # One other byte makes another file, also under the same name. What was taken out is not there.
    assert known((b"day3", 0), (b"Long file", 2), (b"gone", None), (b"gone", 4)) == [[], [], [], []]
    assert known((b"long", 3)) == [[3]] and known((b"long", None)) == [[]]  # nobody knows what that one holds
    assert module.content_of.cache_info().misses == before + 4  # each is read once


def test_a_file_can_be_taken_out_of_an_import(lab):
    client, store, wid = lab
    iid = announce(client, wid, [("a.tif", b"II*\0"), ("huge.czi", bytes(900)), ("b.tif", b"II*\0")]).json()["id"]
    path = f"/v1/workspaces/{wid}/imports/{iid}/files"
    assert send(client, wid, iid, 1, bytes(500)).json()["received"] == 500  # not even whole
    view = client.delete(f"{path}/1", headers=HEADERS).json()
    assert view["progress"] == {"files": 2, "bytes": 8, "read": 0, "fields": 0, "now": None} and client.get("/v1/workspaces").json()[0]["bytes"] == 8
    assert [one["number"] for one in client.get(path).json()] == [0, 2]  # the others keep their numbers
    assert not [one for one in (store.root / "workspaces" / wid / "imports" / iid[:8]).rglob("*") if one.is_file()]
    for answer in (client.delete(f"{path}/1", headers=HEADERS), client.delete(f"{path}/3", headers=HEADERS), send(client, wid, iid, 1, b"x", offset=500)):
        assert (answer.status_code, answer.json()) == (404, {"detail": "import_file_not_found"})
    # Its place is free again: the right file of that name is found where the wrong one was.
    more, = client.post(path, headers=HEADERS, json={"files": [{"path": "huge.czi", "bytes": 3}]}).json()
    assert (more["number"], more["received"]) == (3, 0) and send(client, wid, iid, 3, b"new").json()["received"] == 3
    assert store.one(imports, id=iid)["files"][3]["place"] == "huge.czi"
    assert (store.root / "workspaces" / wid / "imports" / iid[:8] / "files/huge.czi").read_bytes() == b"new"


def test_every_answer_has_words():
    for why in get_args(module.Aside):
        assert aside_reason(why, "a.tif", 2) and aside_reason(why)
    assert set(module.REASONS) == set(get_args(module.Nothing))
    for why in module.REASONS:
        reason, helps = no_picture_words(why, names=["a.oif"], needs=["a.oif.files"], form=".mrxs", size=8, count=5, pixels=[10_000, 1024], needed=19 * 1024**3, free=4 * 1024**3)
        assert reason and "None" not in f"{reason}{helps or ''}"
        # "Read it again" is said only where that can help.
        assert ("もう一度読む" in (helps or "")) == (why in {"held", "failed", "memory", "time", "disk_full", "too_many_colours", "too_large"})
    assert no_picture_words("too_many_colours", count=5)[0].startswith("5 色") and "10,000 × 1,024" in no_picture_words("too_large", pixels=[10_000, 1024])[0]
    assert "必要 19 GB、空き 4.0 GB" in no_picture_words("disk_full", needed=19 * 1024**3, free=4 * 1024**3)[0]
    reading = {"heights": {"count": 14, "mode": "projection", "first": 0, "last": 13, "step_um": 0.5}, "times": {"count": 3, "used": 0}, "colours": []}
    assert reading_lines(reading) == ["Z 14 枚（間隔 0.5 µm）：明るさは合計、輪郭は最大値", "時刻 3 のうち、1 番目（0 分）"]
    assert axis_note(reading) == "Z 14 枚の合計、0 分"
    assert axis_note({"colours": []}) is None
    assert json.dumps(reading)  # facts only


def test_many_files_of_one_reason_are_one_line():
    """Each file differs in its length, the room that it needs or the folder that belongs to it: with many of them the line speaks of all."""
    def line(count, **more):
        found = {"without": [{"path": f"{n}.vsi", "numbers": [n], **{name: value(n) for name, value in more.items()}} for n in range(count)]}
        return [(one["reason"], one["files"], one["numbers"]) for one in module.without_picture(found)]
    files = [f"{n}.vsi" for n in range(12)]
    assert line(12, why=lambda n: "cut_off", bytes=lambda n: 10 + n) == [("途中で切れているファイル", files, [*range(12)])]
    assert line(2, why=lambda n: "cut_off", bytes=lambda n: 40)[0][0] == "途中で切れているファイル（40 バイトしかない）"
    assert line(3, why=lambda n: "disk_full", bytes_needed=lambda n: (n + 1) * 1024**3, bytes_free=lambda n: 0) == [
        ("ディスクの空きが足りず、読めなかった画像（必要 3.0 GB、空き 0 MB）", files[:3], [0, 1, 2])]
    assert len(line(6, why=lambda n: "companions_missing", needs=lambda n: [f"_{n}_"])) == 6
    (reason, own, _), = line(12, why=lambda n: "companions_missing", needs=lambda n: [f"_{n}_"])
    assert own == files and "ほか" in reason and "_0_" in reason
