"""Which files of an image the Web service keeps, and that the arrays it does not keep come again to the byte
(cytellect_api/stored_arrays.py). The images are registered public ones (BBBC013, BBBC039), registered as on a PC; the containers
for red, green and blue and for several colours are written from their pixels."""

import hashlib
import io
import json
import tracemalloc
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_api import stored_arrays
from cytellect_api.cloud.objects import field_key
from cytellect_api.db import uid
from cytellect_api.files import ReaderChanged
from cytellect_api.stored_arrays import (
    READER,
    READERS,
    arrays_of,
    kept_files,
    original_of,
    rebuild_arrays,
    rebuilding,
    recorded_array,
)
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
from traced_memory import start_tracing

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


def rebuild(info, name, original, target, reader=READER):
    """One of the arrays, as it comes when the others of the same file are there."""
    rebuild_arrays(info, original_of(info, name), original, {name: target}, reader)


KINDS = ("8-bit", "16-bit", "packed 16-bit", "rgb", "ome of one", "ome of two", "ome of three", "two files", "with outlines")


@pytest.mark.parametrize("kind", KINDS)
def test_what_is_not_kept_is_made_again_to_the_byte(registered, tmp_path, kind):
    info, folder = registered[kind]
    kept, there = kept_files(info), {path.name for path in folder.iterdir()}
    again = there - set(kept)
    assert set(kept) < there and all(name.endswith(".npy") for name in again) and len(again) == len(info["channels"]) + (kind == "with outlines")
    for name in again:
        rebuild(info, name, folder / original_of(info, name), tmp_path / "again")
        content = (folder / name).read_bytes()
        assert (tmp_path / "again").read_bytes() == content
        assert recorded_array(info, name) == {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    # Every file that is kept has the name of an object, and nothing is made again from what is not kept.
    assert all(field_key(uid(), uid(), uid(), uid(), name) for name in kept.values())
    assert {original_of(info, name) for name in again} <= set(kept) and {original_of(info, name) for name in kept} == {None}
    # An original gives all of its arrays at once.
    assert sorted(name for original in kept for name in arrays_of(info, original)) == sorted(again)
    for original in kept:
        targets = {name: tmp_path / f"{name}.all" for name in arrays_of(info, original)}
        rebuild_arrays(info, original, folder / original, targets, READER)
        assert all(target.read_bytes() == (folder / name).read_bytes() for name, target in targets.items())


# The size and the SHA-256 of the arrays that each reader has made of these files. Their pixels are public ones, and how the file around
# them is written does not count.
DNA, REPORTER = (409728, "e886adbdb44f2ae2fb90cca3cbe3911ecd9cba2a8086ab67cfd9782563d3978f"), (409728, "a5f1072d24c835f2d0b2a1ca8bcf46054b304fe17b50e0b4091b87df96551597")
NUCLEI = (723968, "1bff0dd76f5b66a43a160c903810a2823d461b298273400977ebbd9eddd39c99")
MADE = {1: {
    "8-bit": {"channel-c1.npy": DNA}, "16-bit": {"channel-c1.npy": NUCLEI},
    "packed 16-bit": {"channel-c1.npy": (819328, "c73d37737599622bf62bb8d0923e2001cc65a5074afd4705c5cb7ec334638798")},
    "rgb": {"channel-c1.npy": (409728, "ee4711f62e40861c9d7e7b22ef953b7e5ff958f495625ac26012703fe275d404")},
    "ome of one": {"channel-c1.npy": REPORTER}, "ome of two": {"channel-c1.npy": DNA, "channel-c2.npy": REPORTER},
    "ome of three": {"channel-c1.npy": DNA, "channel-c2.npy": REPORTER, "channel-c3.npy": DNA},
    "two files": {"channel-dna.npy": DNA, "channel-reporter-1.npy": REPORTER},
    "with outlines": {"channel-dna.npy": NUCLEI, "labels.npy": (1447808, "d2a631cdeff50b62554007f1742c766822328c44f2ab81bdb6de329c1fd549f0")},
}}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("reader", READERS)
def test_a_reader_gives_what_it_gave_on_the_day_of_the_registration(registered, tmp_path, kind, reader):
    """Images that this reader has read can be opened only as long as this holds. When it fails, a reader or a library reads or writes
    otherwise than before. A new reader of ours gets the next number, and the one before stays in READERS. Where the old way cannot
    stay, as with another version of a library, the arrays of the images with this number are kept before the new version is taken."""
    info, folder = registered[kind]
    assert MADE[reader][kind].keys() == {path.name for path in folder.glob("*.npy")}
    records = {name: {"bytes": size, "sha256": digest} for name, (size, digest) in MADE[reader][kind].items()}
    then = {**info, "labels_array": records.pop("labels.npy", None), "channel_arrays": {name[8:-4]: record for name, record in records.items()}}
    for name in MADE[reader][kind]:
        rebuild(then, name, folder / original_of(info, name), tmp_path / "again", reader)
        if reader == READER:  # The one that registers images today.
            assert recorded_array(info, name) == recorded_array(then, name)


def test_an_image_of_a_reader_that_is_gone_is_not_called_damaged(registered, tmp_path):
    info, folder = registered["8-bit"]
    for reader in (0, max(READERS) + 1, None):
        with pytest.raises(ReaderChanged, match="^image_reader_changed$"):
            rebuild(info, "channel-c1.npy", folder / "ch0.tif", tmp_path / "again", reader)
    assert not (tmp_path / "again").exists()


def test_of_several_arrays_none_stays_when_one_is_not_the_recorded_one(registered, tmp_path):
    info, folder = registered["ome of three"]
    arrays = {**info["channel_arrays"], "c3": {"bytes": 1, "sha256": "0" * 64}}
    with pytest.raises(ReaderChanged):
        rebuild_arrays({**info, "channel_arrays": arrays}, "ome.tif", folder / "ome.tif", {f"channel-{name}.npy": tmp_path / name for name in arrays}, READER)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("kind", [*KINDS, "ome of four"])
def test_making_arrays_takes_no_more_memory_than_is_counted_for_it(registered, tmp_path, kind):
    """In a container it waits until so much is free (cytellect_api/cloud/cache.py)."""
    info, folder = registered[kind if kind in registered else "ome of two"]
    if kind == "ome of four":
        folder = tmp_path
        (tmp_path / "ome.tif").write_bytes(ome(DAPI, GFP, DAPI, GFP))
        colours = {f"c{number + 1}": info["channel_arrays"][f"c{number % 2 + 1}"] for number in range(4)}
        info = {**info, "channels": [{"channel_id": name} for name in colours], "channel_arrays": colours}
    for original in kept_files(info):
        targets = {name: tmp_path / f"{name}.all" for name in arrays_of(info, original)}
        start_tracing()
        try:
            rebuild_arrays(info, original, folder / original, targets, READER)
            taken = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        assert taken <= rebuilding(info, original, folder / original) <= 4 * taken + 1024**2


@pytest.mark.parametrize("what", ["three colours", "four colours", "outlines"])
def test_a_file_that_is_packed_badly_takes_no_more_memory_than_is_counted_either(tmp_path, what):
    """Numbers without any order, in one strip: the file, what is unpacked and the array are there at the same time."""
    original, many = "labels.tif" if what == "outlines" else "ch0.tif", 4 if what == "four colours" else 3
    if what == "outlines":
        plane = values = np.random.default_rng(1).integers(0, 2**32, (640, 640), np.uint32)
    else:
        values = np.random.default_rng(1).integers(0, 256, (640, 640, many), np.uint8)
        plane = values[..., :3].max(axis=-1)
    options = {} if what == "outlines" else {"photometric": "rgb", "extrasamples": [2] * (many - 3)}
    tifffile.imwrite(tmp_path / original, values, rowsperstrip=640, compression="zlib", **options)
    np.save(tmp_path / "array.npy", plane)
    array = {"bytes": (tmp_path / "array.npy").stat().st_size, "sha256": hashlib.sha256((tmp_path / "array.npy").read_bytes()).hexdigest()}
    info = {"kind": "region-2d", "input_mode": "display-rgb", "shape": [640, 640], "channels": [{"channel_id": "c1"}], "inputs": {"ch0": {}, "labels": {}},
            "channel_arrays": {"c1": array}, "labels_array": array}
    [name] = arrays_of(info, original)
    start_tracing()
    try:
        rebuild_arrays(info, original, tmp_path / original, {name: tmp_path / "again"}, READER)
        taken = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert taken <= rebuilding(info, original, tmp_path / original) <= 2 * taken + 1024**2


@pytest.mark.parametrize("tile", [1024, 2048])
@pytest.mark.parametrize("what", ["colours", "grey", "outlines", "ome"])
def test_a_tile_that_is_larger_than_the_image_is_counted(tmp_path, what, tile):
    """It is unpacked as a whole: here numbers without any order, of which the image is a corner."""
    original, mode = {"outlines": "labels.tif", "ome": "ome.tif"}.get(what, "ch0.tif"), "display-rgb" if what == "colours" else "native"
    kind = {"colours": np.uint8, "outlines": np.uint32}.get(what, np.uint16)
    values = np.random.default_rng(1).integers(0, np.iinfo(kind).max, (tile, tile, 3) if what == "colours" else (tile, tile), kind)
    options = {"tile": (tile, tile), "compression": "zlib"}
    if what == "ome":
        values = values[:100, :100]
        tifffile.imwrite(tmp_path / original, np.stack([values, values]), ome=True, photometric="minisblack", metadata={"axes": "CYX"}, **options)
    else:
        tifffile.imwrite(tmp_path / original, values, metadata=None, photometric="rgb" if what == "colours" else "minisblack", **options)
        with tifffile.TiffFile(tmp_path / original, mode="r+b") as tif:
            for side in ("ImageWidth", "ImageLength"):
                tif.pages[0].tags[side].overwrite(100)
        values = values[:100, :100]
    plane = values.max(axis=-1) if what == "colours" else values
    np.save(tmp_path / "array.npy", plane)
    array = {"bytes": (tmp_path / "array.npy").stat().st_size, "sha256": hashlib.sha256((tmp_path / "array.npy").read_bytes()).hexdigest()}
    colours = ["c1", "c2"] if what == "ome" else ["c1"]
    info = {"kind": "region-2d", "input_mode": mode, "shape": [100, 100], "channels": [{"channel_id": name} for name in colours],
            "inputs": {"ome": {}} if what == "ome" else {"ch0": {}, "labels": {}}, "channel_arrays": dict.fromkeys(colours, array), "labels_array": array}
    targets = {name: tmp_path / f"{name}.again" for name in arrays_of(info, original)}
    start_tracing()
    try:
        rebuild_arrays(info, original, tmp_path / original, targets, READER)
        taken = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    # Of an OME-TIFF with two such planes one is unpacked after the other or both at once.
    assert taken <= rebuilding(info, original, tmp_path / original) <= (8 if what == "ome" else 3) * taken + 1024**2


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
        with pytest.raises(ReaderChanged, match="^image_reader_changed$"):
            rebuild({**info, "channel_arrays": {"c1": other}}, "channel-c1.npy", folder / "ch0.tif", tmp_path / "again")
    for other in (GFP, DAPI[:1000], b""):  # Other values, and files that the reader refuses.
        (tmp_path / "ch0.tif").write_bytes(other)
        with pytest.raises(ReaderChanged, match="^image_reader_changed$") as refused:
            rebuild(info, "channel-c1.npy", tmp_path / "ch0.tif", tmp_path / "again")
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
        rebuild(info, name, folder / original_of(info, name), tmp_path / "again")
    monkeypatch.undo()
    monkeypatch.setattr(stored_arrays.np, "save", fail)
    with pytest.raises(type(fault)):
        rebuild(info, name, folder / original_of(info, name), tmp_path / "again")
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
