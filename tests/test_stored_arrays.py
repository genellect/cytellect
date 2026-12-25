"""Which files of an image the Web service keeps, and that the arrays it does not keep come again to the byte
(cytellect_api/stored_arrays.py). The images are registered public ones (BBBC013, BBBC039), registered as on a PC; the containers
for red, green and blue and for several colours are written from their pixels."""

import hashlib
import io
import json
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_api import stored_arrays
from cytellect_api.cloud.objects import field_key
from cytellect_api.db import uid
from cytellect_api.stored_arrays import kept_files, original_of, rebuild_array, recorded_array
from test_api_worker import HEADERS, authenticated
from test_intake_inspect import (
    DAPI,
    FIXTURE,
    GFP,
    decode_ground_truth,
    ome_from_public,
    register,
    rgb_from_public,
    verify,
)
from test_region_api import tiff_bytes

PACKED = Path(__file__).resolve().parents[1] / "fixtures/public/nuclear-scale/ds6b-30min-cis100-294-nuclear-640.tif"


def ome(*planes):
    out = io.BytesIO()
    tifffile.imwrite(out, np.stack([tifffile.imread(io.BytesIO(plane)) for plane in planes]), ome=True, photometric="minisblack",
                     metadata={"axes": "CYX"})
    return out.getvalue()


@pytest.fixture(scope="module")
def registered(tmp_path_factory):
    """What a PC has recorded of each image, and the folder with its files."""
    client, app, _ = authenticated(tmp_path_factory.mktemp("pc"))
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "images"}).json()["id"]
    public = verify()["images"][0]
    image, mask = (FIXTURE / public["image"]["path"]).read_bytes(), decode_ground_truth(FIXTURE / public["mask"]["path"])
    several = {"channels": [{"channel_id": name, "label": name, "identity_confirmed": True} for name in ("dna", "reporter-1")], "metadata": {}}
    outlined = {"channels": [{"channel_id": "dna", "label": "DNA", "identity_confirmed": True}], "metadata": {}}

    def send(specification, **files):
        return client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS, data={"specification": json.dumps(specification)},
                           files={slot: (f"{slot}.tif", content, "image/tiff") for slot, content in files.items()})

    answers = {
        "8-bit": register(client, wid, DAPI, "native"), "16-bit": register(client, wid, image, "native"),
        "packed 16-bit": register(client, wid, PACKED.read_bytes(), "native"), "rgb": register(client, wid, rgb_from_public(), "display-rgb"),
        "ome of one": register(client, wid, ome(GFP), "ome"), "ome of two": register(client, wid, ome_from_public(), "ome"),
        "ome of three": register(client, wid, ome(DAPI, GFP, DAPI), "ome"), "two files": send(several, ch0=DAPI, ch1=GFP),
        "with outlines": send(outlined, ch0=image, labels=tiff_bytes(mask.astype(np.uint16)))}
    found = {}
    for name, answer in answers.items():
        assert answer.status_code == 201, answer.text
        found[name] = (answer.json()["image_info"], app.state.store.root / "workspaces" / wid / "fields" / answer.json()["id"])
    return found


KINDS = ("8-bit", "16-bit", "packed 16-bit", "rgb", "ome of one", "ome of two", "ome of three", "two files", "with outlines")


@pytest.mark.parametrize("kind", KINDS)
def test_what_is_not_kept_is_made_again_to_the_byte(registered, tmp_path, kind):
    info, folder = registered[kind]
    kept, there = kept_files(info), {path.name for path in folder.iterdir()}
    again = there - set(kept)
    assert set(kept) < there and all(name.endswith(".npy") for name in again) and len(again) == len(info["channels"]) + (kind == "with outlines")
    for name in again:
        rebuild_array(info, name, folder / original_of(info, name), tmp_path / "again")
        content = (folder / name).read_bytes()
        assert (tmp_path / "again").read_bytes() == content
        assert recorded_array(info, name) == {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    # Every file that is kept has the name of an object, and nothing is made again from what is not kept.
    assert all(field_key(uid(), uid(), uid(), uid(), name) for name in kept.values())
    assert {original_of(info, name) for name in again} <= set(kept) and {original_of(info, name) for name in kept} == {None}


# What an import records of a stack of two colours (docs/generic-regions.md, "Imports"). The ids are made of what the files say.
IMPORTED = {"kind": "region-2d", "input_mode": "native", "shape": [512, 512], "inputs": {"ome": {"sha256": "0" * 64, "bytes": 1}},
            "channels": [{"channel_id": "alexa488-tubulin"}, {"channel_id": "dapi"}, {"channel_id": "c3"}], "reading": {"version": "field-reading/1.0.0"},
            "channel_arrays": {name: {"sha256": "0" * 64, "bytes": 1} for name in ("c3", "dapi", "alexa488-tubulin")},
            "outline_arrays": {"dapi": {"sha256": "0" * 64, "bytes": 1}}}


def test_every_plane_of_an_import_is_kept_under_its_number():
    kept = kept_files(IMPORTED)
    assert kept == {"ome.tif": "ome.tif", "channel-alexa488-tubulin.npy": "array0.npy", "channel-dapi.npy": "array1.npy", "channel-c3.npy": "array2.npy",
                    "outline-dapi.npy": "outline1.npy"}
    assert {original_of(IMPORTED, name) for name in kept} == {None}
    many = {**IMPORTED, "channels": [{"channel_id": f"c{number}"} for number in range(40)],
            "channel_arrays": {f"c{number}": {} for number in range(40)}, "outline_arrays": {}}
    names = [field_key(uid(), uid(), uid(), uid(), name).rpartition("/")[2] for name in kept_files(many).values()]
    assert len(set(names)) == 41 and names[-1] == "array39.npy.cyz"


def test_only_an_array_of_the_image_is_made_again(registered):
    info, _ = registered["two files"]
    assert [original_of(info, f"channel-{name}.npy") for name in ("dna", "reporter-1")] == ["ch0.tif", "ch1.tif"]
    for name in ("ch0.tif", "channel-c9.npy", "channel-.npy", "channel-dna", "outline-dna.npy", "xchannel-dna.npy", "labels.npy", "labels.tif", "", "previews"):
        assert original_of(info, name) is None, name
    assert original_of(registered["with outlines"][0], "labels.npy") == "labels.tif"
    earlier = {"channel_roles": ["dapi"], "inputs": {"dapi": {}}}  # An image of the earlier workflow.
    assert {original_of(earlier, name) for name in ("dapi.npy", "channel-dapi.npy", "labels.npy")} == {None}


def test_another_array_than_the_recorded_one_is_refused(registered, tmp_path):
    info, folder = registered["8-bit"]
    record = info["channel_arrays"]["c1"]
    for other in ({**record, "sha256": "0" * 64}, {**record, "bytes": record["bytes"] + 1}):
        with pytest.raises(ValueError, match="^stored_file_damaged$"):
            rebuild_array({**info, "channel_arrays": {"c1": other}}, "channel-c1.npy", folder / "ch0.tif", tmp_path / "again")
    for other in (GFP, DAPI[:1000], b""):  # Another image, a part of the image, and nothing.
        (tmp_path / "ch0.tif").write_bytes(other)
        with pytest.raises(ValueError, match="^stored_file_damaged$") as refused:
            rebuild_array(info, "channel-c1.npy", tmp_path / "ch0.tif", tmp_path / "again")
        assert refused.value.__cause__ is None and (refused.value.__context__ is None or refused.value.__suppress_context__)
    assert not (tmp_path / "again").exists()


@pytest.mark.parametrize("fault", [MemoryError(), OSError("no space left")], ids=["memory", "disk"])
@pytest.mark.parametrize("kind", ["8-bit", "ome of two", "with outlines"])
def test_a_fault_of_this_computer_is_not_called_a_damaged_file(registered, tmp_path, monkeypatch, kind, fault):
    info, folder = registered[kind]
    name = "labels.npy" if kind == "with outlines" else "channel-c1.npy"

    def fail(*_arguments, **_options):
        raise fault

    for place in ("cytellect_api.region_inputs.read_tiff", "cytellect_api.region_ome.read_tiff", "cytellect_api.region_inputs.read_pixels"):
        monkeypatch.setattr(place, fail)
    with pytest.raises(type(fault)):
        rebuild_array(info, name, folder / original_of(info, name), tmp_path / "again")
    monkeypatch.undo()
    monkeypatch.setattr(stored_arrays.np, "save", fail)
    with pytest.raises(type(fault)):
        rebuild_array(info, name, folder / original_of(info, name), tmp_path / "again")
    assert not (tmp_path / "again").exists()


@pytest.mark.parametrize(("name", "length", "digest"), [
    ("uint8", 143, "30207ebe7fc6d18fef91173a9e3a2f8a6e6f41869fcff79a9fa1b58e0c9b18fa"),
    ("uint16", 158, "58505ecce97519cf2fa6d1e3e69b75916520e64829fffea643ab920674314dbb"),
    ("uint32", 188, "fabe44a826c9fc1f8b7fabcc3312d77b71be89c87c6225fe3bd222d15feac17f"),
    ("bool", 143, "ba748a273916b6795ecd1b49a85b48a032494fc8156eeb55b19c3e577d48d21f"),
])
def test_numpy_writes_its_files_as_before(name, length, digest):
    """An array that is made again has to be the file of the day on which the image was registered. When a new numpy writes another
    header, the arrays have to be kept as well before it is taken."""
    file = io.BytesIO()
    np.save(file, np.zeros((3, 5), name), allow_pickle=False)
    assert (len(file.getvalue()), hashlib.sha256(file.getvalue()).hexdigest()) == (length, digest)
