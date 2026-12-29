"""One field is registered by one function (cytellect_api/registration.py), whoever holds its files.

The images are the registered public ones of BBBC013 (8 bits, two stains), BBBC039 (16 bits, with the published outlines) and
fixtures/public/nuclear-size, as they were published. The OME files are written from their pixels. What the windows answer to
files that cannot be read is in test_region_intake_errors.py, and to a disk that is full in test_capacity.py.
"""
import asyncio
import errno
import hashlib
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
import numpy as np
import pytest
import tifffile
from cytellect_analysis.region_contracts import RegionFieldInput
from cytellect_api import registration
from cytellect_api.config import Settings
from cytellect_api.db import CommitUnanswered, fields, uid, workspaces
from cytellect_api.files import Draft, StorageError
from cytellect_api.registration import OmeInput, register_field
from fastapi import HTTPException
from sqlalchemy.exc import OperationalError
from test_api_worker import HEADERS, authenticated
from test_intake_inspect import FIXTURE, ROOT, decode_ground_truth, ome_from_public
from test_region_api import tiff_bytes

PUBLIC = ROOT / "fixtures/public"
WELLS = [(PUBLIC / f"bbbc013/{name}.tif").read_bytes() for name in ("A01-dapi", "A01-gfp", "A06-dapi", "A06-gfp")]
NUCLEI = sorted((FIXTURE / "image").glob("*.tif"))[0]
OUTLINES = tiff_bytes(decode_ground_truth(FIXTURE / "mask" / f"{NUCLEI.stem}.png").astype(np.uint16))
KEY = "10000000-0000-4000-8000-000000000001"


def stains(count, key=KEY, **said):
    return RegionFieldInput.model_validate({"client_upload_id": key, "channels": [
        {"channel_id": f"stain{i}", "label": f"Stain {i}", "identity_confirmed": True} for i in range(count)], **said})


def one_file(name):
    return stains(1), {"ch0": (PUBLIC / name).read_bytes()}


# What is sent, and the files that come with it.
FIELDS = {
    "16 bits with outlines": (stains(1, display_name="視野 1"), {"ch0": NUCLEI.read_bytes(), "labels": OUTLINES}),
    "two stains": (stains(2), dict(zip(("ch0", "ch1"), WELLS, strict=False))),
    "four stains": (stains(4), {f"ch{i}": content for i, content in enumerate(WELLS)}),
    "ome": (OmeInput(KEY, "視野 1"), {"ome": ome_from_public()}),
    "embryo": one_file("nuclear-size/embryo.tif"),
    "organoid": one_file("nuclear-size/organoid.tif"),
    "small": one_file("nuclear-size/one-small-nucleus.tif"),
}
TWO = {name: FIELDS[name] for name in ("16 bits with outlines", "ome")}


@pytest.fixture
def place(tmp_path):
    client, app, _ = authenticated(tmp_path)
    return client, app.state.store, client.post("/v1/workspaces", headers=HEADERS, json={"title": "fields"}).json()["id"]


def send(client, wid, sent, files):
    """Through the window for it."""
    if isinstance(sent, OmeInput):
        route, data = "region-fields/ome", {name: value for name, value in vars(sent).items() if value is not None}
    else:
        route, data = "region-fields", {"specification": sent.model_dump_json()}
    return client.post(f"/v1/workspaces/{wid}/{route}", headers=HEADERS, data=data,
                       files={slot: ("a.tif", content, "image/tiff") for slot, content in files.items()})


def register(store, wid, sent, files, touch=lambda conn, wid: None):
    """By whoever has put the files into a draft in another way. The answer, and whether the field is new."""
    fid = uid()
    with store.files.draft(wid, "fields", fid) as draft:
        for slot, content in files.items():
            (draft.folder / f"{slot}.tif").write_bytes(content)
        inputs = {slot: {"sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)} for slot, content in files.items()}
        return register_field(store, Settings(store.root), touch, wid, fid, draft, sent, inputs), draft.kept


def kept(store, wid):
    """The fields, with each file of theirs. No folder is without its row, no row without its folder, and all bytes are counted."""
    rows, root = store.rows(fields, workspace_id=wid), store.root / "workspaces" / wid / "fields"
    folders = {folder.name: {path.name: path.read_bytes() for path in folder.iterdir()} for folder in root.glob("*")}
    assert folders.keys() == {row["id"] for row in rows}
    assert store.one(workspaces, id=wid)["bytes"] == sum(entry["bytes"] for row in rows for entry in row["image_info"]["inputs"].values())
    return [(row, folders[row["id"]]) for row in rows]


@pytest.mark.parametrize("kind", FIELDS)
def test_what_is_saved_of_a_field_was_measured_in_its_files(place, kind):
    client, store, wid = place
    sent, files = FIELDS[kind]
    answer = send(client, wid, sent, files)
    assert answer.status_code == 201, answer.text
    [(row, saved)] = kept(store, wid)
    info = row["image_info"]
    planes = tifffile.imread(store.files.field(wid, row["id"], "ome.tif")) if "ome" in files else [
        tifffile.imread(store.files.field(wid, row["id"], f"{slot}.tif")) for slot in files if slot != "labels"]
    channels = [channel["channel_id"] for channel in info["channels"]]
    arrays = {f"channel-{channel}.npy": plane for channel, plane in zip(channels, planes, strict=True)}
    if "labels" in files:
        arrays["labels.npy"] = decode_ground_truth(FIXTURE / "mask" / f"{NUCLEI.stem}.png")
    assert saved.keys() == {f"{slot}.tif" for slot in files} | arrays.keys()
    assert {slot: saved[f"{slot}.tif"] for slot in files} == files  # The pixels that were sent, untouched.
    for name, plane in arrays.items():
        array = np.load(store.files.field(wid, row["id"], name))
        assert np.array_equal(array, plane) and (name == "labels.npy" or array.dtype == plane.dtype)
    recorded = {**{f"{slot}.tif": entry for slot, entry in info["inputs"].items()},
                **{f"channel-{channel}.npy": entry for channel, entry in info["channel_arrays"].items()},
                **({"labels.npy": info["labels_array"]} if info["labels_array"] else {})}
    assert recorded == {name: {"sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)} for name, content in saved.items()}
    assert info["shape"] == list(planes[0].shape)
    assert (row["client_upload_id"], row["display_name"], row["position"], row["storage"]) == (KEY, sent.display_name, 0, None)
    # Whoever has the files already saves the same, and is told whether the field is new.
    other = client.post("/v1/workspaces", headers=HEADERS, json={"title": "again"}).json()["id"]
    assert [new for _, new in (register(store, other, sent, files), register(store, other, sent, files))] == [True, False]
    [(again, same)] = kept(store, other)
    assert same == saved and {**again, "id": 0, "workspace_id": 0} == {**row, "id": 0, "workspace_id": 0}


def refusing(error):
    def refused(*_args, **_options):
        raise error
    return refused


def busy():
    error = sqlite3.OperationalError("database is locked")
    error.sqlite_errorcode = sqlite3.SQLITE_BUSY
    return OperationalError("INSERT", {}, error)


# Where it ends, by what, and the answer; None for that of an image that cannot be read.
ENDS = {
    "measuring": (registration, "sha256", OSError(errno.EIO, "/private/path"), None),
    "reading": (registration, "field_pixel_size", ValueError("/private/path"), None),
    "too little memory": (registration.np, "save", MemoryError(), None),
    "a full disk": (registration.np, "save", OSError(errno.ENOSPC, "/private/path"), (413, "disk_full")),
    "a silent storage": (Draft, "publish", StorageError("SlowDown"), (500, "internal_error")),
    "the row": (registration, "next_position", busy(), None),
    "a refusal": (registration, "check_room", HTTPException(413, "workspace_limit"), (413, "workspace_limit")),
}


@pytest.mark.parametrize("end", ENDS)
@pytest.mark.parametrize("kind", TWO)
def test_a_registration_that_ends_at_any_step_leaves_nothing_and_can_be_repeated(place, monkeypatch, kind, end):
    client, store, wid = place
    module, name, error, answer = ENDS[end]
    client._transport.raise_server_exceptions = False
    with monkeypatch.context() as broken:
        broken.setattr(module, name, refusing(error))
        refused = send(client, wid, *TWO[kind])
    unreadable = (422, "unsupported_or_invalid_region_ome" if kind == "ome" else "unsupported_or_invalid_region_image")
    assert (refused.status_code, refused.json()["detail"]) == (answer or unreadable)
    assert kept(store, wid) == []
    assert send(client, wid, *TWO[kind]).status_code == 201 and len(kept(store, wid)) == 1


def test_the_files_stay_where_nobody_knows_whether_the_row_was_saved(place, monkeypatch):
    client, store, wid = place
    monkeypatch.setattr(registration, "next_position", refusing(CommitUnanswered()))
    assert send(client, wid, *TWO["ome"]).json() == {"detail": "busy_try_again"}
    [folder] = (store.root / "workspaces" / wid / "fields").iterdir()
    assert (folder / "ome.tif").read_bytes() == TWO["ome"][1]["ome"]


@pytest.mark.parametrize("different", [False, True])
@pytest.mark.parametrize("kind", TWO)
def test_the_same_upload_twice_at_the_same_time_is_one_field(place, monkeypatch, kind, different):
    _, store, wid = place
    sent, files = TWO[kind]
    other = {**files, **({"ome": ome_from_public(("GFP", "DAPI"))} if kind == "ome" else {"ch0": sorted((FIXTURE / "image").glob("*.tif"))[1].read_bytes()})}
    # Neither has found the other by its key when both have read their files.
    both, publish = threading.Barrier(2), Draft.publish
    monkeypatch.setattr(Draft, "publish", lambda draft: both.wait(30) and None or publish(draft))

    def one(files):
        try:
            return register(store, wid, sent, files)
        except HTTPException as refused:
            return refused.detail

    with ThreadPoolExecutor(2) as threads:
        answers = list(threads.map(one, [files, other if different else files]))
    [(row, _)] = kept(store, wid)
    if different:
        assert sorted(isinstance(answer, str) for answer in answers) == [False, True] and "region_upload_id_conflict" in answers
    else:
        assert [answer for answer, _ in answers] == [row, row] and sorted(new for _, new in answers) == [False, True]


def test_the_bytes_and_the_places_of_fields_that_come_together_are_all_counted(place):
    _, store, wid = place

    def one(number):
        return register(store, wid, stains(1, key=f"{number:08}-0000-4000-8000-000000000000"), {"ch0": WELLS[number % len(WELLS)]})

    with ThreadPoolExecutor(18) as threads:
        answers = list(threads.map(one, range(18)))
    assert all(new for _, new in answers) and [row["position"] for row, _ in kept(store, wid)] == list(range(18))


@pytest.mark.parametrize("kind", TWO)
def test_other_requests_are_answered_while_an_image_is_read(place, monkeypatch, kind):
    client, store, wid = place
    begun, go_on, publish = threading.Event(), threading.Event(), Draft.publish

    def slow(draft):
        begun.set()
        assert go_on.wait(30)
        return publish(draft)

    monkeypatch.setattr(Draft, "publish", slow)
    with client, ThreadPoolExecutor(2) as threads:  # One event loop for both.
        sent = threads.submit(send, client, wid, *TWO[kind])
        assert begun.wait(30)
        try:
            assert threads.submit(client.get, f"/v1/workspaces/{wid}/region-fields").result(timeout=10).json() == []
        finally:
            go_on.set()
        assert sent.result(30).status_code == 201


def test_a_request_that_is_cancelled_leaves_a_whole_field_or_none(place, monkeypatch):
    """What the thread has begun it ends: the files are never without their row, nor the row without its files."""
    client, store, wid = place
    begun, go_on, publish = threading.Event(), threading.Event(), Draft.publish

    def slow(draft):
        begun.set()
        assert go_on.wait(30)
        return publish(draft)

    monkeypatch.setattr(Draft, "publish", slow)
    sent, files = TWO["16 bits with outlines"]

    async def cancelled():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(client.app), base_url="http://test", cookies=dict(client.cookies)) as caller:
            request = asyncio.create_task(caller.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS,
                                                      data={"specification": sent.model_dump_json()}, files=files))
            assert await asyncio.to_thread(begun.wait, 30)
            request.cancel()
            await asyncio.sleep(0.1)
            go_on.set()
            with pytest.raises(asyncio.CancelledError):
                await request

    asyncio.run(cancelled())
    assert len(kept(store, wid)) == 1
    assert send(client, wid, sent, files).json()["id"] == kept(store, wid)[0][0]["id"]
