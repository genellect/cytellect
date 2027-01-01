"""The window to saved files answers alike whether they lie in a folder of a PC or in object storage (cytellect_api/files.py and
cloud/files.py), and what only the second does: it fetches a file once, keeps it for a while, and notices when it is another one.

The images are registered public ones (BBBC013). The field of an import holds sums and largest values of their planes; the results
hold synthetic (合成) bytes. The storage is one on this computer (fake_s3.py)."""

import io
import json
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest
import statements
import tifffile
from cytellect_api import regions, stored_arrays
from cytellect_api.app import create_app
from cytellect_api.cloud import cache
from cytellect_api.cloud import files as window
from cytellect_api.cloud.files import CloudFiles, connect_files
from cytellect_api.cloud.objects import AnswerBroken, StorageError, field_key, run_key
from cytellect_api.config import Settings
from cytellect_api.db import Store, attempts, fields, next_position, tables, uid, workspaces
from cytellect_api.files import LocalFiles, StoredFileDamaged
from fake_s3 import FakeS3
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from test_api_worker import HEADERS, authenticated
from test_cloud_cache import highest, until
from test_csv import content
from test_intake_inspect import DAPI, GFP, ome_from_public
from test_region_api import tiff_bytes
from web_service import moved

PLANES = [tifffile.imread(io.BytesIO(image)) for image in (DAPI, GFP)]
# The ids of the colours of an import are made of what its file says.
TUBULIN, DNA = "alexa488-tubulin", "dapi"


class Workspace:
    """One of a PC, with an image of two files, one with outlines, an OME-TIFF, the field of an import, a table and a result."""

    def __init__(self, folder):
        client, app, _ = authenticated(folder)
        client.headers.update(HEADERS)
        self.client, self.store = client, app.state.store
        self.wid = self.send("/v1/workspaces", json={"title": "images"})["id"]
        colours = [{"channel_id": name, "label": name, "identity_confirmed": True} for name in ("dna", "reporter")]
        labels = np.zeros((640, 640), np.uint32)
        labels[100:200, 100:220], labels[300:420, 350:500] = 1, 700
        self.images = {
            "two files": self.register(colours, ch0=DAPI, ch1=GFP), "with outlines": self.register(colours[:1], ch0=DAPI, labels=tiff_bytes(labels)),
            "ome": self.send(f"/v1/workspaces/{self.wid}/region-fields/ome", files={"ome": ("image.ome.tif", ome_from_public(), "image/tiff")})["id"],
            "import": self.imported()}
        self.table = self.send(f"/v1/workspaces/{self.wid}/tables", files={"file": ("table.csv", content(), "text/csv")})["table_id"]
        self.attempt = uid()
        output = self.store.root / "runs" / self.attempt / "output"
        self.results = {"result.json": b'{"kept": 1.5}', "f/labels.npy": bytes(range(200)) * 40, "analysis.zip": b"PK" + bytes(3000)}
        for name, data in self.results.items():
            (output / name).parent.mkdir(parents=True, exist_ok=True)
            (output / name).write_bytes(data)
        with self.store.transaction() as conn:
            conn.execute(attempts.insert().values(id=self.attempt, workspace_id=self.wid, job_id="j", created=1.0))

    def send(self, route, **request):
        answer = self.client.post(route, **request)
        assert answer.is_success, answer.text
        return answer.json()

    def register(self, colours, **files):
        return self.send(f"/v1/workspaces/{self.wid}/region-fields", data={"specification": json.dumps({"channels": colours, "metadata": {}})},
                         files={slot: (f"{slot}.tif", image, "image/tiff") for slot, image in files.items()})["id"]

    def imported(self):
        """As pull request 418 leaves a stack: the sums of its planes, the largest values where outlines are detected, and an OME-TIFF."""
        fid = uid()
        folder = self.store.root / "workspaces" / self.wid / "fields" / fid
        folder.mkdir(parents=True)
        sums = {TUBULIN: PLANES[0].astype(np.uint32) * 700 + PLANES[1], DNA: PLANES[1].astype(np.uint32) * 1000}
        for name, plane in sums.items():
            np.save(folder / f"channel-{name}.npy", plane, allow_pickle=False)
        np.save(folder / f"outline-{DNA}.npy", np.maximum(*PLANES), allow_pickle=False)
        tifffile.imwrite(folder / "ome.tif", np.stack(list(sums.values())), photometric="minisblack")

        def record(name):
            return self.store.files.record("workspaces", self.wid, "fields", fid, name)

        info = {"kind": "region-2d", "shape": [640, 640], "channels": [{"channel_id": TUBULIN}, {"channel_id": DNA}], "reading": {"form": "CZI C2 Z"},
                "inputs": {"ome": record("ome.tif")}, "channel_arrays": {name: record(f"channel-{name}.npy") for name in (DNA, TUBULIN)},
                "outline_arrays": {DNA: record(f"outline-{DNA}.npy")}}
        with self.store.transaction() as conn:
            conn.execute(fields.insert().values(id=fid, workspace_id=self.wid, metadata={}, image_info=info, position=next_position(conn, self.wid)))
        return fid


@pytest.fixture(scope="module")
def pc(tmp_path_factory):
    return Workspace(tmp_path_factory.mktemp("pc"))


@pytest.fixture
def storage():
    pytest.importorskip("boto3")
    with FakeS3() as fake:
        yield fake


@pytest.fixture
def web(pc, storage, tmp_path):
    """The workspace of the PC as the Web service has it. Nothing of it lies in its folder."""
    store = moved(pc.store, tmp_path / "service", storage)
    storage.asked.clear()
    return store


@pytest.fixture(params=["a PC", "the Web service"])
def place(request, pc):
    """The window, and what is recorded of the place of the result."""
    if request.param == "a PC":
        return pc.store.files, f"runs/{pc.attempt}/output"
    store = request.getfixturevalue("web")
    lab = store.one(workspaces, id=pc.wid)["lab_id"]
    return store.files, f"labs/{lab}/{pc.wid}/runs/{pc.attempt}"


def on_the_pc(pc, *names):
    return (pc.store.root.joinpath("workspaces", pc.wid, *names)).read_bytes()


# Alike on a PC and in the Web service

@pytest.mark.parametrize("image", ["two files", "with outlines", "ome", "import"])
def test_every_file_of_an_image_is_there_to_the_byte(pc, place, image):
    files, fid = place[0], pc.images[image]
    names = sorted(path.name for path in (pc.store.root / "workspaces" / pc.wid / "fields" / fid).iterdir())
    assert len(names) == {"two files": 4, "with outlines": 4, "ome": 3, "import": 4}[image]
    for name in names:
        assert files.field_has(pc.wid, fid, name), name
        assert files.field(pc.wid, fid, name).read_bytes() == on_the_pc(pc, "fields", fid, name), name


def test_the_files_of_a_table_and_of_a_result_are_there_to_the_byte(pc, place):
    files, result_dir = place
    for name in ("input.csv", "table.json"):
        assert files.table(pc.wid, pc.table, name).read_bytes() == on_the_pc(pc, "tables", pc.table, name)
    for name, data in pc.results.items():
        for parts in ((name,), tuple(name.split("/"))):
            assert files.has(result_dir, *parts) and files.get(result_dir, *parts).read_bytes() == data
            assert files.record(result_dir, *parts) == pc.store.files.record(f"runs/{pc.attempt}/output", name)


def test_what_is_not_there_is_not_found(pc, place):
    files, result_dir = place
    first, stranger = pc.images["two files"], uid()
    for name in ("channel-other.npy", "labels.npy", "ch2.tif", "ome.tif", "previews", "outline-dna.npy"):
        assert not files.field_has(pc.wid, first, name)
        with pytest.raises(FileNotFoundError):
            files.field(pc.wid, first, name)
    for wid, item in ((stranger, first), (pc.wid, stranger)):
        assert not files.field_has(wid, item, "ch0.tif")
        with pytest.raises(FileNotFoundError):
            files.field(wid, item, "ch0.tif")
        with pytest.raises(FileNotFoundError):
            files.table(wid, item, "table.json")
    for parts in ((result_dir, "absent.json"), (result_dir, "f"), (result_dir.replace(pc.attempt, stranger), "result.json"),
                  (result_dir.replace(pc.wid, stranger).replace("/output", "/other"), "result.json")):
        assert not files.has(*parts)
        for ask in (files.get, files.record):
            with pytest.raises(FileNotFoundError):
                ask(*parts)


def test_a_name_that_leads_elsewhere_is_refused(pc, place):
    files, result_dir = place
    first = pc.images["two files"]
    for name in ("..", "../ch0.tif", "../../../../outside.json", "", str(pc.store.root / "cytellect.sqlite"), "f/../result.json"):
        for ask in (lambda: files.get(result_dir, name), lambda: files.has(result_dir, name), lambda: files.record(result_dir, name),
                    lambda: files.field(pc.wid, first, name), lambda: files.field_has(pc.wid, first, name), lambda: files.table(pc.wid, pc.table, name),
                    lambda: files.field(name, first, "ch0.tif"), lambda: files.field(pc.wid, name, "ch0.tif")):
            with pytest.raises(ValueError, match="^invalid_storage_path$"):
                ask()
    for wrong in ("", "..", "../outside"):
        for ask in (lambda: files.get(wrong, "result.json"), lambda: files.has(wrong, "result.json"), files.get, files.has):
            with pytest.raises(ValueError, match="^invalid_storage_path$"):
                ask()
        with pytest.raises(ValueError, match="^invalid_storage_path$"):
            files.work(*wrong.split("/"), "outside") if wrong else files.folder("../outside", ())


def test_a_folder_has_the_files_that_were_named_and_are_there(pc, place):
    files, result_dir = place
    folder = files.folder(result_dir, ("result.json", "f/labels.npy", "absent.json"))
    assert (folder / "result.json").read_bytes() == pc.results["result.json"]
    assert (folder / "f/labels.npy").read_bytes() == pc.results["f/labels.npy"]
    assert not (folder / "absent.json").exists() and folder == files.folder(result_dir, ())


def test_a_work_place_need_not_exist(place):
    files, _ = place
    assert not files.work("tmp", "x").exists() and files.work("tmp", "x").parts[-2:] == ("tmp", "x")


def test_a_preview_is_drawn_once(pc, place):
    files, fid, drawn = place[0], pc.images["two files"], []

    def draw():
        drawn.append(1)
        return b"{}", b"picture"

    for _ in range(2):
        assert files.preview(pc.wid, fid, ("key.json", "key.png"), draw, 100) == [b"{}", b"picture"]
    assert drawn == [1] and files.preview(pc.wid, fid, ("other.json", "other.png"), draw, 100) == [b"{}", b"picture"] and drawn == [1, 1]
    with files.taking(100), files.taking(None):
        pass
    for path in files._local.work("cache", "workspaces", pc.wid, "fields", fid, "previews").iterdir() if isinstance(files, CloudFiles) else (
            files.work("workspaces", pc.wid, "fields", fid, "previews").iterdir()):
        path.unlink()


# In the Web service alone

def got(storage):
    """The names of the files that the storage was asked for, without their numbers."""
    return [key.rpartition("/")[2] for method, key in storage.asked if method == "GET"]


def test_a_file_is_fetched_once_and_no_question_asks_the_storage(pc, web, storage):
    files, fid = web.files, pc.images["two files"]
    assert files.field_has(pc.wid, fid, "ch0.tif") and files.field_has(pc.wid, fid, "channel-dna.npy") and not storage.asked
    first = files.field(pc.wid, fid, "ch0.tif")
    assert files.field(pc.wid, fid, "ch0.tif") == first and got(storage) == ["ch0.tif.cyz"]
    assert first == web.root / "cache/workspaces" / pc.wid / "fields" / fid / "ch0.tif"
    # The one file of several colours is fetched and read for the first of them, and gives the arrays of all.
    folder = web.root / "cache/workspaces" / pc.wid / "fields" / pc.images["ome"]
    for name in ("channel-c1.npy", "channel-c2.npy"):
        files.field(pc.wid, pc.images["ome"], name)
        assert there(folder) == ["channel-c1.npy", "channel-c2.npy", "ome.tif"]
        (folder / "ome.tif").unlink(missing_ok=True)
        (folder / "ome.tif").touch()
    assert got(storage) == ["ch0.tif.cyz", "ome.tif.cyz"]


def test_of_an_import_only_the_plane_is_fetched_that_is_asked_for(pc, web, storage):
    """Its OME-TIFF holds all colours, however many and however large they are."""
    files, fid = web.files, pc.images["import"]
    files.field(pc.wid, fid, f"channel-{DNA}.npy")
    files.field(pc.wid, fid, f"outline-{DNA}.npy")
    assert got(storage) == ["array1.npy.cyz", "outline1.npy.cyz"]
    # It is never made again from the OME-TIFF: where it is not recorded, it is missing.
    with web.transaction() as conn:
        [kept] = conn.execute(select(fields.c.storage).where(fields.c.id == fid)).scalars()
        conn.execute(update(fields).where(fields.c.id == fid).values(storage={"ome.tif": kept["ome.tif"]}))
    assert not files.field_has(pc.wid, fid, f"channel-{TUBULIN}.npy")
    with pytest.raises(FileNotFoundError, match="^stored_file_missing$"):
        files.field(pc.wid, fid, f"channel-{TUBULIN}.npy")
    assert not [key for key in storage.objects if TUBULIN in key or DNA in key]


def test_an_image_without_its_original_has_no_arrays(pc, web, storage):
    """No question is answered with yes that ends with a missing file."""
    files, fid = web.files, pc.images["two files"]
    second = web.one(fields, id=fid)["storage"]["ch1.tif"]
    for kept in (None, {}, {"ch1.tif": second}):
        with web.transaction() as conn:
            conn.execute(update(fields).where(fields.c.id == fid).values(storage=kept))
        for name in ("ch0.tif", "channel-dna.npy"):
            assert not files.field_has(pc.wid, fid, name)
            with pytest.raises(FileNotFoundError, match="^stored_file_missing$"):
                files.field(pc.wid, fid, name)
    assert files.field_has(pc.wid, fid, "channel-reporter.npy") and not storage.asked


def test_an_array_that_is_kept_as_well_is_not_made_again(pc, web, storage, monkeypatch):
    """Of an original that was packed as a JPEG, another version of the reader may make other pixels (K5-3)."""
    fid, lab = pc.images["two files"], web.one(workspaces, id=pc.wid)["lab_id"]
    monkeypatch.setattr(window, "rebuild_arrays", None)
    array = on_the_pc(pc, "fields", fid, "channel-dna.npy")
    key, record = field_key(lab, pc.wid, fid, uid(), "array0.npy"), web.one(fields, id=fid)["image_info"]["channel_arrays"]["dna"]
    web.files._objects.put(key, array)
    with web.transaction() as conn:
        kept = conn.execute(select(fields.c.storage).where(fields.c.id == fid)).scalar_one()
        conn.execute(update(fields).where(fields.c.id == fid).values(
            storage={**kept, "channel-dna.npy": {"key": key, "codec": "none", **record, "stored_bytes": len(array)}}))
    assert web.files.field(pc.wid, fid, "channel-dna.npy").read_bytes() == array and got(storage) == ["array0.npy.cyz"]


def test_only_the_arrays_that_are_not_kept_are_made_from_an_original(pc, web, monkeypatch):
    """One colour of a file with two is kept: the other is made, and nothing is written in the place of the first."""
    fid, made = pc.images["ome"], []
    row = web.one(fields, id=fid)
    first, second = (f"channel-{one['channel_id']}.npy" for one in row["image_info"]["channels"])
    kept = {"key": "labs/1", "codec": "none", **row["image_info"]["channel_arrays"][first.removeprefix("channel-").removesuffix(".npy")]}
    with web.transaction() as conn:
        conn.execute(update(fields).where(fields.c.id == fid).values(storage={**row["storage"], first: {**kept, "stored_bytes": kept["bytes"]}}))
    rebuild = window.rebuild_arrays
    monkeypatch.setattr(window, "rebuild_arrays", lambda info, original, source, targets, reader: made.append([*targets]) or rebuild(info, original, source, targets, reader))
    assert web.files.field(pc.wid, fid, second).read_bytes() == on_the_pc(pc, "fields", fid, second) and made == [[second]]


def test_what_came_damaged_is_fetched_once_more_and_then_refused(pc, web, storage):
    files, fid = web.files, pc.images["two files"]
    [key] = [key for key in storage.objects if fid in key and key.endswith("ch0.tif.cyz")]
    whole, asked = storage.objects[key].data, []

    def damaged(times):
        def change(method, name):
            if method == "GET" and name == key:
                asked.append(name)
                storage.objects[key].data = whole[:5000] + b"\0" + whole[5001:] if len(asked) <= times else whole
        asked.clear()
        storage.hold = change

    damaged(2)
    for name in ("ch0.tif", "channel-dna.npy"):
        with pytest.raises(StoredFileDamaged, match="^stored_file_damaged$"):
            files.field(pc.wid, fid, name)
        assert len(asked) == 2 and not [path for path in (web.root / "cache").rglob("*") if path.is_file()]
        asked.clear()
    damaged(1)
    assert files.field(pc.wid, fid, "ch0.tif").read_bytes() == DAPI and len(asked) == 2


def test_an_answer_that_breaks_off_is_asked_for_once_more(pc, web, storage):
    files, fid = web.files, pc.images["two files"]
    storage.cut = 1
    assert files.field(pc.wid, fid, "ch0.tif").read_bytes() == DAPI
    storage.cut = 2
    with pytest.raises(AnswerBroken):
        files.field(pc.wid, fid, "ch1.tif")
    assert there(web.root / "cache") == ["ch0.tif"]
    assert files.field(pc.wid, fid, "ch1.tif").read_bytes() == GFP


def test_a_storage_that_does_not_answer_is_not_called_empty(pc, web, storage, monkeypatch):
    """The reader of a report waits and asks again, but not for one that is missing (outcomes.py)."""
    monkeypatch.setattr("botocore.endpoint.time", type("Time", (), {"sleep": staticmethod(lambda seconds: None)}))
    files, fid = web.files, pc.images["two files"]
    storage.failing = 1000
    with pytest.raises(OSError, match="^SlowDown$") as failed:
        files.field(pc.wid, fid, "channel-dna.npy")
    assert isinstance(failed.value, StorageError) and storage.failing == 997  # Three tries, and no second round.
    assert files.field_has(pc.wid, fid, "channel-dna.npy")
    storage.failing = 0
    assert files.field(pc.wid, fid, "channel-dna.npy").read_bytes() == on_the_pc(pc, "fields", fid, "channel-dna.npy")


def test_an_original_that_was_packed_meanwhile_is_found_at_its_new_place(pc, web, storage):
    """The job that packs it changes the row, and then deletes the first object (K5-3)."""
    files, fid = web.files, pc.images["two files"]
    kept = web.one(fields, id=fid)["storage"]
    first, second = kept["ch0.tif"]["key"], kept["ch0.tif"]["key"].replace("ch0.tif", "ch5.tif")

    def packed(method, name):
        if name == first and first in storage.objects:
            storage.objects[second] = storage.objects.pop(first)
            with web.transaction() as conn:
                conn.execute(update(fields).where(fields.c.id == fid).values(storage={**kept, "ch0.tif": {**kept["ch0.tif"], "key": second}}))

    storage.hold = packed
    assert files.field(pc.wid, fid, "channel-dna.npy").read_bytes() == on_the_pc(pc, "fields", fid, "channel-dna.npy")
    assert files.field(pc.wid, fid, "ch0.tif").read_bytes() == DAPI
    # One that is gone, with a row that says nothing else, is lost: that says nothing of what was asked for. It is asked for once more, and not again and again.
    storage.hold = lambda method, name: None
    storage.objects.pop(kept["ch1.tif"]["key"])
    storage.asked.clear()
    with pytest.raises(StoredFileDamaged, match="^stored_file_damaged$"):
        files.field(pc.wid, fid, "ch1.tif")
    assert len(storage.asked) == 2


def test_an_object_that_is_recorded_and_gone_is_lost_and_not_missing(pc, web, storage):
    """A result, a table, the arrays of an original and a folder: whoever asks is told so, unless the workspace is being deleted."""
    files, result, table = web.files, web.one(attempts, id=pc.attempt)["outputs"], web.one(tables, id=pc.table)["storage"]
    lab, one = web.one(workspaces, id=pc.wid)["lab_id"], pc.images["two files"]
    place = f"labs/{lab}/{pc.wid}/runs/{pc.attempt}"
    asked = {
        result["result.json"]["key"]: [lambda: files.get(place, "result.json"), lambda: files.folder(place, ["result.json"])],
        next(iter(table.values()))["key"]: [lambda: files.table(pc.wid, pc.table, next(iter(table)))],
        web.one(fields, id=one)["storage"]["ch0.tif"]["key"]: [lambda: files.field(pc.wid, one, "channel-dna.npy")],
    }
    for key in asked:
        storage.objects.pop(key)
    for deleted, answer in ((False, StoredFileDamaged), (True, FileNotFoundError)):
        with web.transaction() as conn:
            conn.execute(update(workspaces).values(deleted=deleted))
        for calls in asked.values():
            for call in calls:
                with pytest.raises(answer):
                    call()
    with pytest.raises(FileNotFoundError):  # And what no row names is missing, as on a PC.
        files.get(place, "other.json")


def test_whoever_waited_for_another_request_finds_the_new_place_as_well(pc, web, storage):
    """Two colours of one file are asked for while it is packed: by one request that has read the row before, and by one that has read
    it after that, and waits for the first."""
    files, fid = web.files, pc.images["ome"]
    kept = web.one(fields, id=fid)["storage"]
    first, second = kept["ome.tif"]["key"], kept["ome.tif"]["key"].replace("ome.tif", "ch5.tif")
    asked = threading.Event()

    def packed(method, name):
        if name == first and first in storage.objects:
            storage.objects[second] = storage.objects.pop(first)
            with web.transaction() as conn:
                conn.execute(update(fields).where(fields.c.id == fid).values(storage={"ome.tif": {**kept["ome.tif"], "key": second}}))
            asked.set()
            until(lambda: len(files._cache._waiting) == 1)  # The second one has read the row, and waits for the file that is under way.

    storage.hold = packed
    with ThreadPoolExecutor(2) as threads:
        before = threads.submit(files.field, pc.wid, fid, "channel-c1.npy")
        assert asked.wait(30)
        after = threads.submit(files.field, pc.wid, fid, "channel-c2.npy")
        for colour, answer in (("c1", before), ("c2", after)):
            assert answer.result(30).read_bytes() == on_the_pc(pc, "fields", fid, f"channel-{colour}.npy")


def test_an_object_of_another_laboratory_is_not_opened(pc, web, storage):
    files, fid, lab, told = web.files, pc.images["two files"], web.one(workspaces, id=pc.wid)["lab_id"], []
    files.on_lab_mismatch = lambda workspace, laboratory: told.append((workspace, laboratory))
    kept, stranger = web.one(fields, id=fid)["storage"], uid()
    others = [field_key(stranger, pc.wid, fid, uid(), "ch0.tif"), field_key(lab, stranger, fid, uid(), "ch0.tif"), "ledger/deletions/x", ""]
    for key in others:
        with web.transaction() as conn:
            conn.execute(update(fields).where(fields.c.id == fid).values(storage={**kept, "ch0.tif": {**kept["ch0.tif"], "key": key}}))
        for ask in (lambda: files.field(pc.wid, fid, "ch0.tif"), lambda: files.field_has(pc.wid, fid, "ch0.tif"), lambda: files.field(pc.wid, fid, "channel-dna.npy")):
            with pytest.raises(StoredFileDamaged, match="^lab_mismatch$"):
                ask()
    # The place of a result names its laboratory as well.
    result = f"labs/{stranger}/{pc.wid}/runs/{pc.attempt}"
    for ask in (lambda: files.get(result, "result.json"), lambda: files.has(result, "result.json"), lambda: files.folder(result, ("result.json",))):
        with pytest.raises(StoredFileDamaged, match="^lab_mismatch$"):
            ask()
    with web.transaction() as conn:
        conn.execute(update(workspaces).values(lab_id=None))
    with pytest.raises(StoredFileDamaged, match="^lab_mismatch$"):
        files.table(pc.wid, pc.table, "table.json")
    assert told == [(pc.wid, lab)] * (3 * len(others) + 3) + [(pc.wid, None)] and not storage.asked


def test_no_file_is_asked_for_inside_a_write_transaction(pc, web, storage):
    files, result_dir = web.files, f"labs/{web.one(workspaces, id=pc.wid)['lab_id']}/{pc.wid}/runs/{pc.attempt}"
    fid = pc.images["two files"]
    with web.transaction():
        for ask in (lambda: files.get(result_dir, "result.json"), lambda: files.has(result_dir, "result.json"), lambda: files.record(result_dir, "result.json"),
                    lambda: files.folder(result_dir, ()), lambda: files.field(pc.wid, fid, "ch0.tif"), lambda: files.field_has(pc.wid, fid, "ch0.tif"),
                    lambda: files.table(pc.wid, pc.table, "table.json"), lambda: files.work("tmp"), lambda: files.work("workspaces", pc.wid),
                    lambda: files.preview(pc.wid, fid, ("a",), lambda: [b""], 1), lambda: files.taking(1)):
            with pytest.raises(RuntimeError, match="^stored_file_inside_transaction$"):
                ask()
    with web.read():  # Several reads of one state may ask for a file between them.
        assert files.field(pc.wid, fid, "ch0.tif").read_bytes() == DAPI
    assert len(storage.asked) == 1


# The cache (test_cloud_cache.py)

def there(folder):
    return sorted(path.name for path in folder.rglob("*") if path.is_file())


def test_the_files_of_the_storage_make_room_for_each_other(pc, web):
    files, fid, cache, size = web.files, pc.images["two files"], web.root / "cache", len(DAPI)
    files._cache.most = 2 * size + 1000
    first = files.field(pc.wid, fid, "ch0.tif")
    for one in ((fid, "ch1.tif"), (pc.images["import"], f"outline-{DNA}.npy")):
        files.field(pc.wid, *one)
    assert there(cache) == ["ch0.tif", f"outline-{DNA}.npy"] and first.read_bytes() == DAPI
    # An array brings its original with it, and both are larger than what is left beside the one that is in use.
    del first
    assert files.field(pc.wid, fid, "channel-reporter.npy").is_file() and there(cache) == ["ch1.tif", "channel-reporter.npy"]


def test_the_files_of_a_folder_stay_as_long_as_it_is_needed(pc, web):
    files, result_dir = web.files, f"labs/{web.one(workspaces, id=pc.wid)['lab_id']}/{pc.wid}/runs/{pc.attempt}"
    files._cache.most = 1
    folder = files.folder(result_dir, pc.results)
    assert {name: (folder / name).read_bytes() for name in pc.results} == pc.results
    del folder
    files.table(pc.wid, pc.table, "table.json")
    assert there(web.root / "cache") == ["table.json"]


def test_an_image_has_the_same_size_and_time_whenever_it_is_fetched(pc, web):
    """The API finds a preview by them (regions.py)."""
    def seen():
        found = web.files.field(pc.wid, pc.images["two files"], "channel-dna.npy").stat()
        return found.st_size, found.st_mtime_ns

    first = seen()
    for path in (web.root / "cache").rglob("*.npy"):
        path.unlink()
    assert seen() == first


def test_two_processes_with_one_folder_do_not_write_into_one_file(pc, web, storage):
    """Each container has one process. Neither of two would know what the other one is writing."""
    first, fid = web.files, pc.images["two files"]
    second, stream = CloudFiles(web, first._objects, first._cache.most), first._objects.stream
    begun, go = threading.Event(), threading.Event()

    class All:  # The first has written all of it when the second begins.
        def stream(self, key):
            yield b"".join(stream(key))
            answers.append(threads.submit(second.field, pc.wid, fid, "ch0.tif"))
            assert begun.wait(30)

    class Half:
        def stream(self, key):
            data = b"".join(stream(key))
            yield data[:len(data) // 2]
            begun.set()
            assert go.wait(30)
            yield data[len(data) // 2:]

    answers, first._objects, second._objects = [], All(), Half()
    with ThreadPoolExecutor(1) as threads:
        assert first.field(pc.wid, fid, "ch0.tif").read_bytes() == DAPI
        go.set()
        assert answers[0].result(30).read_bytes() == DAPI and there(web.root / "cache") == ["ch0.tif"]


def test_eight_who_ask_at_once_get_one_answer(pc, web, storage):
    files, fid = web.files, pc.images["two files"]
    begin = threading.Barrier(8)

    def ask(_number):
        begin.wait(30)
        return files.field(pc.wid, fid, "channel-dna.npy").read_bytes()

    with ThreadPoolExecutor(8) as threads:
        assert set(threads.map(ask, range(8))) == {on_the_pc(pc, "fields", fid, "channel-dna.npy")}
    assert got(storage) == ["ch0.tif.cyz"]


def test_eight_files_come_at_the_same_time(pc, web, storage):
    """And a fault of one of them is told to all who asked for that one, and to nobody else."""
    files, names = web.files, [(pc.images["two files"], "ch0.tif"), (pc.images["two files"], "ch1.tif"), (pc.images["with outlines"], "ch0.tif"),
                               (pc.images["with outlines"], "labels.tif"), (pc.images["ome"], "ome.tif"), (pc.images["import"], "ome.tif"),
                               (pc.images["import"], f"channel-{DNA}.npy"), (pc.images["import"], f"outline-{DNA}.npy")]
    together = threading.Barrier(8)
    storage.hold = lambda method, key: together.wait(30)  # None is answered before all have been asked for.
    with ThreadPoolExecutor(8) as threads:
        found = list(threads.map(lambda one: files.field(pc.wid, *one).read_bytes(), names))
    assert found == [on_the_pc(pc, "fields", fid, name) for fid, name in names]

    held = iter(range(2))
    # The two that ask the storage first get no answer before the six others wait for them.
    storage.hold = lambda method, key: None if next(held, None) is None else until(lambda: len(files._cache._waiting) == 6)
    for path in (web.root / "cache").rglob("ch0.tif"):
        path.unlink()
    storage.objects.pop(web.one(fields, id=names[0][0])["storage"]["ch0.tif"]["key"])

    def ask(one):
        try:
            return files.field(pc.wid, *one).read_bytes()
        except StoredFileDamaged:
            return None

    with ThreadPoolExecutor(8) as threads:
        assert list(threads.map(ask, [names[0]] * 4 + [names[2]] * 4)) == [None] * 4 + [DAPI] * 4


# How the service gets there

def test_the_settings_say_where_the_files_are(tmp_path, storage):
    store = Store(tmp_path)
    for settings, kind in ((Settings(tmp_path), LocalFiles), (Settings(tmp_path, file_cache_bytes=5, **storage.settings), CloudFiles)):
        connect_files(store, settings)
        assert type(store.files) is kind
    assert store.files._cache.most == 5


@pytest.mark.skipif(sys.platform != "linux", reason="the containers of the Web service run on Linux")
def test_a_container_gives_the_memory_of_an_array_back(tmp_path, storage):
    """What the C library keeps for the next array would stand beside the two limits of the cache."""
    script = f"""if True:
        import sys
        import numpy as np
        from pathlib import Path
        from cytellect_api.cloud.files import connect_files
        from cytellect_api.config import Settings
        from cytellect_api.db import Store
        def there():
            return int(next(line for line in open("/proc/self/status") if line.startswith("VmRSS")).split()[1]) * 1024
        store, settings = Store(Path(sys.argv[1])), {{"object_endpoint": None}}
        if sys.argv[2] == "cloud":
            settings = {storage.settings!r}
        connect_files(store, Settings(Path(sys.argv[1]), **settings))
        before = there()
        for _ in range(3):
            np.ones(20_000_000, np.uint8)
        print(there() - before)"""

    def left(kind):
        return int(subprocess.run([sys.executable, "-c", script, str(tmp_path / kind), kind], capture_output=True, text=True, check=True, timeout=300).stdout)

    assert left("cloud") < 5_000_000 < left("pc")


def test_nothing_is_written_where_it_would_be_lost(web, tmp_path):
    """A folder of the container ends with it. The files that a researcher chose for an import are not given a place in the cache,
    which deletes those that were not used for the longest time."""
    before = sorted(tmp_path.rglob("*"))
    for place in (("workspaces", "w", "imports", "i", "files"), ("workspaces", "w", "fields", "f", "previews"), ("workspaces",)):
        with pytest.raises(NotImplementedError):
            web.files.work(*place)
    assert sorted(tmp_path.rglob("*")) == before
    assert web.files.free() is None  # Nobody can say how much an object storage still takes.


def entered(folder, storage, **settings):
    """The service on what was moved there, which is the laboratory's now, and someone of the laboratory."""
    app = create_app(Settings(folder, app_origin="https://app.example", runtime="cloud", environment="staging", code_revision="0" * 40,
                              identity_keys=statements.KEYS, **settings, **storage.settings))
    with app.state.store.transaction() as conn:
        conn.execute(update(workspaces).values(owner=f"lab:{statements.LAB}"))
    return app, TestClient(app, base_url="https://app.example",
                           headers={**HEADERS, statements.HEADER: statements.statement(environment="staging")})


def test_the_api_shows_the_images_that_are_in_the_storage(pc, storage, tmp_path, monkeypatch):
    """The same pictures as on a PC. What is wrong with the storage is not said to be wrong with the request."""
    moved(pc.store, tmp_path / "service", storage).engine.dispose()
    app, client = entered(tmp_path / "service", storage)
    assert isinstance(app.state.store.files, CloudFiles)

    def picture(who, image, colour):
        return who.get(f"/v1/region-fields/{pc.images[image]}/preview", params={"channel_id": colour})

    for image, colour in (("two files", "reporter"), ("ome", "c2")):
        assert picture(client, image, colour).status_code == 200
        assert picture(client, image, colour).content == picture(pc.client, image, colour).content
    asked = len(storage.asked)
    [key] = [key for key in storage.objects if pc.images["with outlines"] in key and "ch0.tif" in key]
    storage.failing = 3
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("botocore.endpoint.time", type("Time", (), {"sleep": staticmethod(lambda seconds: None)}))
        busy = picture(client, "with outlines", "dna")
    assert (busy.status_code, busy.json()) == (503, {"detail": "busy_try_again"}) and len(storage.asked) == asked
    storage.objects[key].data = storage.objects[key].data[:-1]
    damaged = picture(client, "with outlines", "dna")
    assert (damaged.status_code, damaged.json()) == (500, {"detail": "stored_file_damaged"})
    # A version that cannot read an image any more as the one before it did does not say that the image is damaged.
    monkeypatch.setattr(stored_arrays, "READERS", {2: stored_arrays.READERS[1]})
    changed = picture(client, "two files", "dna")
    assert (changed.status_code, changed.json()) == (500, {"detail": "image_reader_changed"})


def test_a_workspace_is_opened_within_the_limits_and_shows_the_pictures_of_a_pc(tmp_path, storage, monkeypatch):
    """The screen asks for every colour of every image at the same moment. There is room for three of these images, and for the drawing
    of one picture at a time."""
    client, app, _ = authenticated(tmp_path / "pc")
    client.headers.update(HEADERS)
    wid, images = client.post("/v1/workspaces", json={"title": "images"}).json()["id"], []
    colours = {"channels": [{"channel_id": name, "label": name, "identity_confirmed": True} for name in ("c1", "c2")], "metadata": {}}
    for number in range(12):
        answer = (client.post(f"/v1/workspaces/{wid}/region-fields/ome", files={"ome": ("image.ome.tif", ome_from_public(), "image/tiff")}) if number % 2 else
                  client.post(f"/v1/workspaces/{wid}/region-fields", data={"specification": json.dumps(colours)},
                              files={slot: (f"{slot}.tif", image, "image/tiff") for slot, image in (("ch0", DAPI), ("ch1", GFP))}))
        images.append(answer.json()["id"])
    most, at_once = 5_000_000, 11_000_000
    moved(app.state.store, tmp_path / "service", storage).engine.dispose()
    monkeypatch.setattr(cache, "AT_ONCE", at_once)
    service, reader = entered(tmp_path / "service", storage, file_cache_bytes=most)
    files, asked = service.state.store.files, [(image, colour) for image in images for colour in ("c1", "c2")]
    draw = regions.render_preview_with_display

    def picture(one):
        return reader.get(f"/v1/region-fields/{one[0]}/preview", params={"channel_id": one[1]})

    with highest(files._cache, tmp_path / "service/cache") as taken, ThreadPoolExecutor(len(asked)) as threads, monkeypatch.context() as patch:
        patch.setattr(regions, "render_preview_with_display", lambda *planes, **options: taken.look() or draw(*planes, **options))
        answers = list(threads.map(picture, asked))
    for one, answer in zip(asked, answers, strict=True):
        assert (answer.status_code, answer.content) == (200, client.get(f"/v1/region-fields/{one[0]}/preview", params={"channel_id": one[1]}).content)
    # All originals and arrays together are 20 MB.
    assert 2_000_000 < taken.files <= most and 5_000_000 < taken.memory <= at_once
    assert files._cache._size <= most and files._cache._memory == files._cache._coming == 0


def test_the_pictures_of_rgb_originals_wait_for_memory_as_well(tmp_path, storage, monkeypatch):
    """They are drawn from the file itself, and nothing of them is kept. There is memory for two of them at a time."""
    client, app, _ = authenticated(tmp_path / "pc")
    client.headers.update(HEADERS)
    wid, stream = client.post("/v1/workspaces", json={"title": "images"}).json()["id"], io.BytesIO()
    rgb = np.stack([(plane >> 4).clip(0, 255).astype(np.uint8) for plane in (*PLANES, PLANES[0])], -1)
    tifffile.imwrite(stream, rgb, photometric="rgb")
    colours = {"input_mode": "display-rgb", "channels": [{"channel_id": "c1", "label": "c1", "identity_confirmed": True}]}
    images = [client.post(f"/v1/workspaces/{wid}/region-fields", data={"specification": json.dumps(colours)},
                          files={"ch0": ("rgb.tif", stream.getvalue(), "image/tiff")}).json()["id"] for _ in range(8)]
    moved(app.state.store, tmp_path / "service", storage).engine.dispose()
    one, draw, taken = 4 * rgb.size + 1024**2, regions.drawing_original, []
    monkeypatch.setattr(cache, "AT_ONCE", 2 * one)
    service, reader = entered(tmp_path / "service", storage)
    counts, drawn_now = service.state.store.files._cache, []

    def drawing(series):
        drawn_now.append(series)
        try:
            taken.append((len(drawn_now), counts._memory))
            time.sleep(0.01)
            return draw(series)
        finally:
            drawn_now.pop()

    monkeypatch.setattr(regions, "drawing_original", drawing)
    with ThreadPoolExecutor(8) as threads:
        answers = list(threads.map(lambda image: reader.get(f"/v1/region-fields/{image}/preview", params={"channel_id": "c1"}), images))
    monkeypatch.setattr(regions, "drawing_original", draw)
    for image, answer in zip(images, answers, strict=True):
        assert (answer.status_code, answer.content) == (200, client.get(f"/v1/region-fields/{image}/preview", params={"channel_id": "c1"}).content)
    assert len(taken) == 8 and all(at_once <= 2 and at_once * one <= memory <= 2 * one for at_once, memory in taken)
    assert counts._memory == 0


def test_the_outlines_of_one_image_are_made_at_a_time(web, monkeypatch):
    """How much memory they take depends on how long they are."""
    together, most = set(), []

    def outline_corners(labels, every=1, only=None):  # as cytellect_analysis.masks.outline_corners: each is made in its turn
        assert every == 1 and only is None  # a small image is drawn with every pixel
        together.add(threading.get_ident())
        most.append(len(together))
        time.sleep(0.01)
        yield from ((label, np.array([[label, .5]])) for label in labels.tolist())
        together.discard(threading.get_ident())

    monkeypatch.setattr(regions, "outline_corners", outline_corners)
    np.save(web.root / "labels.npy", np.arange(3))
    with ThreadPoolExecutor(8) as threads:
        assert list(threads.map(lambda _: regions.outlines(web, web.root / "labels.npy"), range(8))) == [[{"id": label, "points": [[label, .5]]} for label in range(3)]] * 8
    assert most == [1] * 8


def test_the_helper_has_moved_every_table(pc, web):
    """As a check of the tests above: the rows are those of the PC, but for the places of the files."""
    for table in (workspaces, fields, tables, attempts):
        ours, theirs = web.rows(table), pc.store.rows(table)
        assert len(ours) == len(theirs) > 0
        for mine, other in zip(ours, theirs, strict=True):
            assert {name for name in mine if mine[name] != other[name]} <= {"storage", "outputs", "lab_id"}
    kept = [entry for row in web.rows(fields) for entry in row["storage"].values()]
    assert len(kept) == 2 + 2 + 1 + 4 and all(entry["codec"] == "cyz" and entry["stored_bytes"] < entry["bytes"] for entry in kept)
    # The first file of the result is a ZIP, which is kept as it is.
    assert {run_key(web.one(workspaces, id=pc.wid)["lab_id"], pc.wid, pc.attempt, number, packed=number > 0) for number in (0, 1)} <= {*storage_names(web)}
    assert not [path for path in Path(web.root).rglob("*") if path.is_file() and not path.name.startswith("cytellect.sqlite")]


def storage_names(store):
    return [entry["key"] for row in store.rows(attempts) for entry in row["outputs"].values()]
