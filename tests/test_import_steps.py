"""An import step by step: what a researcher does after the first reading, what one broken thing means for the others, and what may
fail on the way. The rules are those of docs/generic-regions.md, "What always holds".

The planes are synthetic (合成), numbers drawn at random; real ones are used where the values of an image matter."""
import io
import json
import threading
import time
import zipfile

import numpy as np
import pytest
import tifffile
from cytellect_analysis import importing
from cytellect_analysis.colour_identity import Colour, KnownColours
from cytellect_analysis.pixel_size import recorded_pixel_size
from cytellect_api.db import (
    fields,
    jobs,
    replaced_fields,
    revisions,
    workspace_analysis_runs,
    workspace_selections,
)
from cytellect_api.workspace_runs import advance_workspace_runs
from cytellect_worker import imports as worker
from cytellect_worker.main import cleanup, start_slots
from cytellect_worker.supervision import AnalysisSession
from PIL import Image
from sqlalchemy import select, update
from starlette.testclient import TestClient
from test_api_worker import HEADERS
from test_import_rules import Here
from test_import_worker import Lab, stack, tiff
from test_importing import FORMATS, ome_set
from test_imports import lab, send  # noqa: F401 (lab is a fixture)

RNG = np.random.default_rng(20261226)


@pytest.fixture
def bench(lab, monkeypatch):  # noqa: F811
    """The routes, the queue and the database, with the reading in this process."""
    monkeypatch.delenv("CYTELLECT_FIJI_EXECUTABLE", raising=False)
    monkeypatch.setattr(importing.readers, "_general", None)
    monkeypatch.setattr(worker, "RESERVE_BYTES", 0)
    monkeypatch.setattr(worker, "Reader", Here)
    client, store, wid = lab
    quiet = TestClient(client.app, raise_server_exceptions=False)  # what fails answers 500, as for the screen
    quiet.cookies.update(client.cookies)
    return Lab(quiet, store, wid)


def read(bench, view):
    """What the worker does with an import that waits: the reading, and nothing else."""
    while (job := bench.store.claim_import()) is not None:
        worker.run_import(bench.store, bench.client.app.state.settings, job, reader=Here())
    return bench.view(view["id"])


def chosen(bench, files, **more):
    return read(bench, bench.choose(files, **more))


def added(bench, view, files):
    """More files for the same import, sent and read."""
    path = f"/v1/workspaces/{bench.wid}/imports/{view['id']}/files"
    answer = bench.client.post(path, headers=HEADERS, json={"files": [{"path": name, "bytes": len(content)} for name, content in files]}).json()
    for one, (_, content) in zip(answer, files, strict=True):
        assert send(bench.client, bench.wid, view["id"], one["number"], content).status_code == 200
    return again(bench, view)


def again(bench, view):
    bench.start(view["id"])
    return read(bench, view)


def arranged(bench, view, **body):
    answer = bench.client.put(f"/v1/workspaces/{bench.wid}/imports/{view['id']}/arrangement", headers=HEADERS, json=body)
    assert answer.status_code == 202, answer.text
    return read(bench, view)


def rows(bench):
    return bench.client.get(f"/v1/workspaces/{bench.wid}/region-fields").json()


def pixels(bench, row):
    return tuple(bench.array(row, f"channel-{one['channel_id']}.npy").tobytes() for one in row["image_info"]["channels"])


def said(bench, **conditions):
    """What the researcher says of images, by their names."""
    there = bench.fields()
    with bench.store.transaction() as conn:
        for name, condition in conditions.items():
            row = there[name]
            conn.execute(update(fields).where(fields.c.id == row["id"]).values(metadata={**row["metadata"], "condition": condition}))


def excluded(bench, **reasons):
    there = bench.fields()
    with bench.store.transaction() as conn:
        conn.execute(workspace_selections.insert().values(workspace_id=bench.wid, version=1, entries=[
            {"id": there[name]["id"], "field_id": there[name]["id"], "revision_id": None, "exclusion_reason": reason} for name, reason in reasons.items()]))


def left_out(bench):
    names = {row["id"]: row["display_name"] for row in rows(bench)}
    with bench.store.read() as conn:
        saved = conn.execute(select(workspace_selections)).mappings().one()["entries"]
    return {names[one["field_id"]]: one["exclusion_reason"] for one in saved}


def places(*pictures, **more):
    """A file with several places: the name and the shape of each."""
    out = io.BytesIO()
    with tifffile.TiffWriter(out, ome=True) as tif:
        for name, shape in pictures:
            tif.write(RNG.integers(0, 4000, shape).astype(np.uint16), photometric="minisblack", metadata={
                "axes": more.get("axes") or ("ZYX" if len(shape) == 3 else "YX"), "Name": name, "PhysicalSizeX": 0.3, "PhysicalSizeXUnit": "um",
                "PhysicalSizeY": 0.3, "PhysicalSizeYUnit": "um"})
    return out.getvalue()


def packed(**entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(f"{name}.tif", content)
    return out.getvalue()


def in_heights(*names, broken=()):
    """Images whose four heights lie in files of their own, and the plan for them. Of the broken ones the last file is cut off: three
    planes can be read, and not the one of LAST."""
    files = [(f"{name}_z{z}.tif", tiff(20, 20)[0][:200 if name in broken and z == 4 else None]) for name in names for z in (1, 2, 3, 4)]
    return files, {"fields": [{"name": name, "files": [{"path": f"{name}_z{z}.tif", "z": z} for z in (1, 2, 3, 4)]} for name in names]}


LAST = {"heights": {"mode": "plane", "first": 3}}


# --- rule 1: an image never disappears by a reading ---

def test_images_stay_when_they_cannot_be_read_as_chosen_and_the_choice_can_be_taken_back(bench):
    names = ("cell0", "cell1", "cell2")
    files, plan = in_heights(*names, broken=names)
    view = chosen(bench, files, plan=plan)
    before = {name: row["id"] for name, row in bench.fields().items()}
    excluded(bench, cell1="out of focus")
    assert bench.change({"field_id": before["cell0"], "reading": LAST}).status_code == 202
    view = read(bench, view)
    assert {name: row["id"] for name, row in bench.fields().items()} == before and left_out(bench) == {"cell1": "out of focus"} and view["state"] == "done"
    told, = (one for one in view["without_picture"] if one["kept"])
    assert (told["reason"], told["next"], len(told["files"])) == ("選んだ読み方では読めず、ほかの読み方で読んだ画像", "読み方を選び直す。", 3)
    # A file of that form that comes later is an image, too. The choice holds for whatever can be read with it.
    files, plan = in_heights("late", "whole", broken=["late"])
    later = chosen(bench, files, plan=plan)
    assert [bench.fields()[name]["image_info"]["reading"]["heights"]["mode"] for name in ("late", "whole")] == ["projection", "plane"]
    assert [one["files"] for one in later["without_picture"] if one["kept"]] == [["late_z1.tif"]]
    assert bench.change({"field_id": before["cell0"], "reading": None}).status_code == 202
    view = read(bench, view)
    assert not [one for one in view["without_picture"] if one["kept"]] and {name: bench.fields()[name]["id"] for name in names} == before
    assert bench.fields()["whole"]["image_info"]["reading"]["heights"]["mode"] == "projection"


def test_a_picture_that_fails_in_its_new_way_leaves_the_others_of_its_file_alone(bench, monkeypatch):
    view = chosen(bench, [("day.ome.tif", places(("One", (3, 20, 20)), ("Two", (21, 21)), ("Three", (22, 22))))])
    before = {row["display_name"]: row["id"] for row in rows(bench)}
    whole = importing.write_copy

    def fails(path, planes, picture, kind):
        if "One" in picture.name:
            raise ValueError("no_copy")
        return whole(path, planes, picture, kind)

    monkeypatch.setattr(importing, "write_copy", fails)
    bench.change({"field_id": before["day One"], "scope": "field", "reading": {"heights": {"mode": "plane", "first": 0}}})
    view = read(bench, view)
    assert {row["display_name"]: row["id"] for row in rows(bench)} == before and [one["files"] for one in view["without_picture"]] == [["day.ome.tif / One"]]


def test_a_zip_that_finds_no_room_the_second_time_keeps_its_images(bench, monkeypatch):
    view = chosen(bench, [("images.zip", packed(a=tiff(40, 40)[0], b=tiff(41, 41)[0])), ("flat.tif", tiff(20, 20)[0])])
    before = {row["display_name"]: row["id"] for row in rows(bench)}
    excluded(bench, a="out of focus")
    room = importing.Reading.room
    monkeypatch.setattr(importing.Reading, "room", lambda _self, _needed: False)
    view = again(bench, view)
    assert {row["display_name"]: row["id"] for row in rows(bench)} == before and left_out(bench) == {"a": "out of focus"}
    assert [(one["why"], one["files"], one["reason"]) for one in view["without_picture"]] == [
        ("disk_full", ["images.zip"], "ディスクの空きが足りず、読めなかったファイル。前に読んだ画像は、そのまま使える")]
    monkeypatch.setattr(importing.Reading, "room", room)
    view = again(bench, view)
    assert {row["display_name"]: row["id"] for row in rows(bench)} == before and not view["without_picture"]


# --- rule 2: reading again gives what reading anew would give ---

def test_sets_whose_files_name_each_other_are_read_once_however_often(bench, tmp_path):
    planes = ome_set(tmp_path, {f"exp_Pos{number}.ome.tif": (number, 0) for number in range(3)}, 3, ["DAPI"])
    view = chosen(bench, [(f"exp_Pos{number}.ome.tif", (tmp_path / f"exp_Pos{number}.ome.tif").read_bytes()) for number in range(3)])
    before = {row["display_name"]: row["id"] for row in rows(bench)}
    assert len(before) == 3
    view = again(bench, view)
    assert {row["display_name"]: row["id"] for row in rows(bench)} == before and not view["aside"] and view["progress"]["read"] == 3
    view = added(bench, view, [("forgotten.tif", tiff(16, 16)[0])])
    assert [row["id"] for row in rows(bench)][:3] == [*before.values()] and len(rows(bench)) == 4 and not view["aside"]
    assert {pixels(bench, row)[0] for row in rows(bench)[:3]} == {plane.tobytes() for plane in planes.values()}


def companion(names):
    """A record beside the files of a plate: which of them holds which colour of which well."""
    images = "".join(
        f'<Image ID="Image:{well}" Name="Well {well}"><Pixels ID="Pixels:{well}" DimensionOrder="XYCZT" Type="uint16" SizeX="20" SizeY="20" SizeC="2" SizeZ="1" SizeT="1">'
        f'<Channel ID="Channel:{well}:0" Name="DAPI" SamplesPerPixel="1"/><Channel ID="Channel:{well}:1" Name="GFP" SamplesPerPixel="1"/>'
        + "".join(f'<TiffData IFD="0" FirstC="{c}" FirstZ="0" FirstT="0" PlaneCount="1"><UUID FileName="{names[2 * well + c]}">urn:uuid:{2 * well + c}</UUID></TiffData>'
                  for c in range(2)) + "</Pixels></Image>" for well in range(len(names) // 2))
    return f'<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">{images}</OME>'.encode()


@pytest.mark.parametrize("trouble", ["none", "with more memory", "added later"])
def test_a_plate_with_its_record_is_its_wells(bench, monkeypatch, trouble):
    """Also when the record takes the second, larger try, or when it was forgotten at first: then it takes the place of what the
    files gave by themselves."""
    names = ["w0_c0.tif", "w0_c1.tif", "w1_c0.tif", "w1_c1.tif"]
    files, record = [(name, tiff(20, 20)[0]) for name in names], ("plate.companion.ome", companion(names))
    whole = importing.open_images

    def opened(path, within=None):
        if path.name.endswith("companion.ome") and importing.readers.ROOM.seconds < 1000:
            raise MemoryError
        return whole(path, within)

    if trouble == "with more memory":
        monkeypatch.setattr(importing, "open_images", opened)
    if trouble == "added later":
        view = chosen(bench, files)
        assert len(rows(bench)) == 4
        said(bench, w0_c0="treated", w0_c1="treated", w1_c0="control")
        view = added(bench, view, [record])
        assert [row["metadata"]["condition"] for row in rows(bench)] == ["treated", None]  # rule 3: what was said of both files of the well
    else:
        view = chosen(bench, [record, *files])
    for _ in range(2):
        assert [(one["name"], one["path"]) for one in view["fields"]] == [("plate Well 0", "plate.companion.ome"), ("plate Well 1", "plate.companion.ome")]
        assert all([one["channel_id"] for one in row["image_info"]["channels"]] == ["dapi", "gfp"] for row in rows(bench)) and not view["without_picture"]
        view = again(bench, view)


def test_a_set_whose_record_lies_in_its_first_file(bench, tmp_path):
    names = [f"exp_MMStack_Pos{number}.ome.tif" for number in range(3)]
    planes = ome_set(tmp_path, {name: (number, 0) for number, name in enumerate(names)}, 3, ["DAPI"])
    for number, name in enumerate(names[1:], 1):
        record = ('<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:%d">'
                  '<BinaryOnly MetadataFile="exp_MMStack_Pos0.ome.tif" UUID="urn:uuid:0"/></OME>' % number)
        tifffile.imwrite(tmp_path / name, planes[number, 0], description=record, metadata=None)
    view = chosen(bench, [(name, (tmp_path / name).read_bytes()) for name in names])
    before = [row["id"] for row in rows(bench)]
    view = again(bench, view)
    assert len(before) == 3 and [row["id"] for row in rows(bench)] == before and not view["without_picture"] and not view["aside"]


@pytest.mark.parametrize("name", ["s_p0_C0 - Copy.ome.tif", "Copy of s_p0_C0.ome.tif"])
@pytest.mark.parametrize("later", [False, True])
def test_a_copy_of_a_file_of_a_set_does_not_take_the_others(bench, tmp_path, name, later):
    """It names the same other files as the one that it was copied from."""
    files = {f"s_p{p}_C{c}.ome.tif": (p, c) for p in range(2) for c in range(2)}
    ome_set(tmp_path, files, 2, ["DAPI", "GFP"])
    chosen_, copy = [(one, (tmp_path / one).read_bytes()) for one in files], (name, (tmp_path / "s_p0_C0.ome.tif").read_bytes())
    view = chosen(bench, chosen_ if later else sorted([*chosen_, copy]))
    before = [row["id"] for row in rows(bench)]
    view = added(bench, view, [copy]) if later else again(bench, view)
    assert [row["id"] for row in rows(bench)] == before and [len(row["image_info"]["channels"]) for row in rows(bench)] == [2, 2]
    assert [(one["path"], one["why"], one["of"]) for one in view["aside"]] == [(name, "copy", rows(bench)[0]["display_name"])] and not view["without_picture"]


def test_the_other_files_of_a_set_may_have_been_chosen_without_their_folder(bench, tmp_path):
    names = {"f_C0.ome.tif": (0, 0), "f_C1.ome.tif": (0, 1)}
    ome_set(tmp_path, names, 1, ["DAPI", "GFP"])
    first, second = ((tmp_path / name).read_bytes() for name in names)
    view = chosen(bench, [("Day 1/f_C0.ome.tif", first), ("f_C1.ome.tif", second)])
    assert [[one["channel_id"] for one in row["image_info"]["channels"]] for row in rows(bench)] == [["dapi", "gfp"]] and not view["aside"]


def test_a_file_that_was_renamed_and_changed_is_an_image_of_its_own(bench, tmp_path):
    """Its record still speaks of the file that it was made from, and nobody has its planes but itself."""
    files = {f"s_p{p}_C{c}.ome.tif": (p, c) for p in range(2) for c in range(2)}
    ome_set(tmp_path, files, 2, ["DAPI", "GFP"])
    with tifffile.TiffFile(tmp_path / "s_p0_C0.ome.tif") as file:
        plane, record = file.pages[0].asarray() // 2, file.ome_metadata
    tifffile.imwrite(tmp_path / "darker.ome.tif", plane, description=record, metadata=None)
    view = chosen(bench, [(name, (tmp_path / name).read_bytes()) for name in ("darker.ome.tif", *files)])
    assert [len(row["image_info"]["channels"]) for row in rows(bench)] == [2, 2, 1] and not view["aside"] and not view["without_picture"]
    assert rows(bench)[2]["display_name"] == "darker" and pixels(bench, rows(bench)[2]) == (plane.tobytes(),)


def test_a_second_record_of_a_plate_gives_only_what_the_first_one_does_not_have(bench):
    names = [f"w{well}_c{c}.tif" for well in range(3) for c in range(2)]
    files = [(name, tiff(20, 20)[0]) for name in names]
    view = chosen(bench, [("day 1.companion.ome", companion(names[:4])), ("day 1 - Copy.companion.ome", companion(names[:4])), *files])
    assert [one["name"] for one in view["fields"]] == ["day 1 Well 0", "day 1 Well 1", "w2_c0", "w2_c1"] and not view["aside"]
    assert [(one["why"], one["files"]) for one in view["without_picture"]] == [("not_an_image", ["day 1 - Copy.companion.ome"])]
    # Exported again when there were more wells: what is there stays, and the new well comes.
    before = [row["id"] for row in rows(bench)][:2]
    view = added(bench, view, [("day 2.companion.ome", companion(names))])
    assert [row["display_name"] for row in rows(bench)] == ["day 1 Well 0", "day 1 Well 1", "day 2 Well 2"] and [row["id"] for row in rows(bench)][:2] == before
    assert [one["files"] for one in again(bench, view)["without_picture"]] == [["day 1 - Copy.companion.ome"]] and len(rows(bench)) == 3


def test_a_namesake_in_another_folder_changes_nothing(bench, tmp_path):
    names = {"f_C0.ome.tif": (0, 0), "f_C1.ome.tif": (0, 1)}
    for day in ("day1", "day2"):
        (tmp_path / day).mkdir()
        ome_set(tmp_path / day, names, 1, ["DAPI", "GFP"])
    files = [("day1/f_C0.ome.tif", (tmp_path / "day1/f_C0.ome.tif").read_bytes()), *((f"day2/{name}", (tmp_path / "day2" / name).read_bytes()) for name in names)]
    view = chosen(bench, files)
    before = {one["path"]: one["field_id"] for one in view["fields"]}
    view = added(bench, view, [("more.tif", tiff(16, 16)[0])])
    assert len(before) == 2 and {one["path"]: one["field_id"] for one in view["fields"]}.items() >= before.items()


def test_two_zips_of_one_name_hold_the_images_of_both(bench):
    """The folder DMSO of day 1 and that of day 2, each chosen by itself, with a ZIP in each."""
    days = [[tiff(16, 16) for _ in range(2)] for _ in range(2)]
    view = chosen(bench, [("DMSO/images.zip", packed(cell1=day[0][0], cell2=day[1][0])) for day in days])
    assert {pixels(bench, row)[0] for row in rows(bench)} == {plane.tobytes() for day in days for _, plane in day} and not view["aside"] and not view["without_picture"]


def test_the_same_images_chosen_twice_are_counted_once(bench):
    files = [(f"Exp/{number}_{word}.tif", tiff(20, 20)[0]) for number in (1, 2) for word in ("DAPI", "GFP")]
    plan = {"fields": [{"name": f"Exp {number}", "files": [{"path": f"Exp/{number}_{word}.tif", "colour": word, "stain": word} for word in ("DAPI", "GFP")]} for number in (1, 2)]}
    chosen(bench, files, plan=plan)
    twice = chosen(bench, files, plan=plan)
    assert not twice["fields"] and [(one["why"], one["of"]) for one in twice["aside"]] == [("copy", "Exp 1"), ("copy", "Exp 2")] and len(rows(bench)) == 2
    # So is a file that came in by the older route.
    content = tiff(20, 20)[0]
    spec = {"version": "1.1.0", "channels": [{"channel_id": "ch0", "label": "DAPI", "stain": "DAPI", "identity_source": "filename"}], "display_name": "old"}
    assert bench.client.post(f"/v1/workspaces/{bench.wid}/region-fields", headers=HEADERS, data={"specification": json.dumps(spec)},
                             files={"ch0": ("a.tif", content, "image/tiff")}).status_code == 201
    view = chosen(bench, [("a.tif", content)])
    assert not view["fields"] and [(one["path"], one["why"], one["of"]) for one in view["aside"]] == [("a.tif", "copy", "old")]


def test_a_way_to_read_that_is_chosen_meanwhile_holds_for_what_is_being_read(bench, monkeypatch):
    first = chosen(bench, [("a.tif", stack()[0])])
    second, asked, whole = bench.choose([("flat.tif", tiff(20, 20)[0]), ("b.tif", stack()[0]), ("c.tif", stack()[0])]), [], worker.Pass._field

    def field(self, found):
        whole(self, found)
        if found["name"] == "flat" and not asked:  # its stacks come later
            asked.append(bench.change({"field_id": first["fields"][0]["field_id"], "reading": {"heights": {"mode": "plane", "first": 1}}}).status_code)

    monkeypatch.setattr(worker.Pass, "_field", field)
    read(bench, second)
    assert asked == [202] and {name: row["axis_note"] for name, row in bench.fields().items()} == {"a": "Z の 2 枚目", "flat": None, "b": "Z の 2 枚目", "c": "Z の 2 枚目"}


def test_an_image_is_the_same_when_the_reading_ends_as_when_it_appeared(bench, monkeypatch):
    """It can be analysed as soon as it is there."""
    before, whole = {}, worker.Pass.finish

    def finish(self):
        before.update({row["id"]: row["image_info"] for row in rows(bench)})
        return whole(self)

    monkeypatch.setattr(worker.Pass, "finish", finish)
    view = chosen(bench, [("a.tif", stack()[0]), ("day.ome.tif", places(("One", (20, 20)), ("Two", (3, 20, 20))))])
    assert len(before) == 3 and {row["id"]: row["image_info"] for row in rows(bench)} == before
    again(bench, view)
    assert {row["id"]: row["image_info"] for row in rows(bench)} == before


def test_files_that_arrive_after_a_start_are_read_as_if_they_had_been_there(bench, tmp_path):
    ome_set(tmp_path, {"f_C0.ome.tif": (0, 0), "f_C1.ome.tif": (0, 1)}, 1, ["DAPI", "GFP"])
    files = [(name, (tmp_path / name).read_bytes()) for name in ("f_C0.ome.tif", "f_C1.ome.tif")]
    body = {"client_import_id": "00000000-0000-4000-8000-0000000000aa", "files": [{"path": name, "bytes": len(content)} for name, content in files]}
    view = bench.client.post(f"/v1/workspaces/{bench.wid}/imports", headers=HEADERS, json=body).json()
    send(bench.client, bench.wid, view["id"], 0, files[0][1])
    send(bench.client, bench.wid, view["id"], 1, files[1][1][:300])  # the rest is on its way
    view = again(bench, view)
    assert [one["why"] for one in view["without_picture"]] == ["not_received"] and [len(row["image_info"]["channels"]) for row in rows(bench)] == [1]
    assert send(bench.client, bench.wid, view["id"], 1, files[1][1][300:], 300).json()["received"] == len(files[1][1])
    view = again(bench, view)
    assert not view["without_picture"] and [[one["channel_id"] for one in row["image_info"]["channels"]] for row in rows(bench)] == [["dapi", "gfp"]]


def olympus(tmp_path):
    """A real image of an FV1000 (spleen.oib), as its microscope saves it: a file, and a folder with its planes."""
    import oiffile
    folder = tmp_path / "olympus"
    folder.mkdir()
    oiffile.oib2oif(FORMATS / "spleen.oib", folder, verbose=0)
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


def test_a_set_of_a_microscope_stays_together_beside_long_names(bench, tmp_path):
    parts = olympus(tmp_path)
    long = "Exp/2025-12-24 NPM1 knockdown siRNA no2 replicate 3 U2OS fixed PFA/DAPI GFP NPM1 60x oil zoom 2 z-stack 0.3um step/overview of the coverslip.tif"
    view = chosen(bench, [*((f"Exp/{name}", content) for name, content in parts.items()), (long, tiff(30, 30)[0])])
    assert [len(row["image_info"]["channels"]) for row in rows(bench)] == [2, 1] and not view["without_picture"]


def test_the_folder_of_an_image_may_be_added_by_itself(bench, tmp_path):
    """The app asks for "x.oif.files". A browser gives the files of a chosen folder by the name of that folder on, and not by those above."""
    parts = olympus(tmp_path)
    main = next(name for name in parts if name.endswith(".oif"))
    view = chosen(bench, [(f"Exp/{main}", parts[main]), ("Exp/other.tif", tiff(30, 30)[0])])
    assert [one["needs"] for one in view["without_picture"]] == [[f"{main}.files"]]
    view = added(bench, view, [(name, content) for name, content in parts.items() if name != main])
    assert sorted(len(row["image_info"]["channels"]) for row in rows(bench)) == [1, 2] and not view["without_picture"]
    assert [one["channel_id"] for row in rows(bench) for one in row["image_info"]["channels"]][-2:] == ["dapi", "alexa594"]


# --- what shows the same: the rule decides within one reading, and what is there stays ---

def joined(bench, side, name, more=()):
    out = io.BytesIO()
    tifffile.imwrite(out, RNG.integers(0, 4000, (16, side)).astype(np.uint16), imagej=True, resolution=(2, 2), metadata={"unit": "um"})
    return (name, out.getvalue())


def test_a_joined_picture_that_is_added_later_waits_until_it_is_chosen(bench):
    tiles = [joined(bench, 16, f"well1_{number}.tif") for number in (1, 2)]
    whole = joined(bench, 40, "well1_stitched.tif")
    together = chosen(bench, [*tiles, whole])  # all at once: the joined picture is used
    assert [row["display_name"] for row in rows(bench)] == ["well1_stitched"] and {one["why"] for one in together["aside"]} == {"tiles"}
    client = bench.client.post("/v1/workspaces", headers=HEADERS, json={"title": "two"}).json()["id"]
    bench.wid = client
    view = chosen(bench, tiles)
    said(bench, well1_1="treated", well1_2="treated")
    before = {row["display_name"]: row["id"] for row in rows(bench)}
    view = added(bench, view, [whole])
    assert {row["display_name"]: row["id"] for row in rows(bench)} == before
    newer, = view["aside"]
    assert (newer["path"], newer["why"], newer["count"], newer["used"]) == ("well1_stitched.tif", "instead", 2, False) and "2 枚は外れる" in newer["reason"]
    # The researcher uses it: the tiles leave in the same step, and it has the group that both of them had.
    view = arranged(bench, view, use=[newer["id"]])
    row, = rows(bench)
    assert (row["display_name"], row["metadata"]["condition"]) == ("well1_stitched", "treated")
    assert {(one["path"], one["why"], one["used"]) for one in view["aside"]} == {
        ("well1_1.tif", "tiles", False), ("well1_2.tif", "tiles", False), ("well1_stitched.tif", "instead", True)}
    # And back.
    arranged(bench, view, use=[])
    assert {row["display_name"]: row["metadata"]["condition"] for row in rows(bench)} == {"well1_1": "treated", "well1_2": "treated"}


def test_names_that_only_begin_alike_belong_to_other_images(bench):
    """Rule 6. Stitching by registration gives a slightly different size for each well."""
    view = chosen(bench, [joined(bench, 40 - number, f"well{number}_stitched.tif") for number in (1, 2, 10, 11, 12)])
    assert len(rows(bench)) == 5 and not view["aside"]
    view = chosen(bench, [("Mosaic.tif", tiff(60, 60)[0]), ("control cell 1.tif", tiff(20, 20)[0]), ("treated cell 1.tif", tiff(20, 21)[0])])
    assert len(view["fields"]) == 3 and not view["aside"]
    colours = np.zeros((20, 20, 3), np.uint8)
    colours[..., 0], colours[..., 1] = RNG.integers(0, 255, (2, 20, 20))
    out = io.BytesIO()
    tifffile.imwrite(out, colours, photometric="rgb", metadata=None)
    plan = {"fields": [{"name": "10", "files": [{"path": f"10_CH{number}.tif", "colour": f"CH{number}"} for number in (1, 2)]}]}
    files = [("1_Overlay.tif", out.getvalue()), ("10_CH1.tif", tiff(20, 20)[0]), ("10_CH2.tif", tiff(20, 20)[0])]
    view = chosen(bench, files, plan=plan)
    assert {one["name"] for one in view["fields"]} == {"1_Overlay", "10"} and not view["aside"]
    view = chosen(bench, [("10_Overlay.tif", files[0][1] + b"\0"), *((f"new/{name}", content + b"\0") for name, content in files[1:])])
    assert {one["name"] for one in view["fields"]} == {"10_Overlay", "10_CH1", "10_CH2"}  # not in the folder of that image


def test_a_picture_is_only_set_aside_for_one_that_holds_what_it_holds(bench):
    """An overlay of two colours beside the file of one of them is where the other one can be seen."""
    first, second = RNG.integers(60, 255, (2, 20, 20)).astype(np.uint8)
    out = io.BytesIO()
    tifffile.imwrite(out, np.dstack([first, second, first * 0]), photometric="rgb", metadata=None)
    single, other = io.BytesIO(), io.BytesIO()
    tifffile.imwrite(single, first.astype(np.uint16) * 16, metadata=None)
    tifffile.imwrite(other, second.astype(np.uint16) * 16, metadata=None)
    view = chosen(bench, [("1_CH1.tif", single.getvalue()), ("1_Overlay.tif", out.getvalue())])
    assert len(view["fields"]) == 2 and not view["aside"]
    plan = {"fields": [{"name": "1", "files": [{"path": f"both/1_CH{number}.tif", "colour": f"CH{number}"} for number in (1, 2)]}]}
    view = chosen(bench, [("both/1_CH1.tif", single.getvalue() + b"\0"), ("both/1_CH2.tif", other.getvalue()), ("both/1_Overlay.tif", out.getvalue() + b"\0")], plan=plan)
    assert [one["name"] for one in view["fields"]] == ["1"] and [(one["path"], one["why"]) for one in view["aside"]] == [("both/1_Overlay.tif", "overlay")]


# --- names that can be read in two ways: the pixels decide ---

PUBLIC = FORMATS.parent
ONE, SEVERAL = (f"名前だけでは決まらないため、画素を比べて、{what}と判断した" for what in ("同じ場所の別の色", "別の場所の画像"))


def two_stains(well):
    """DNA and GFP of one place (BBBC013)."""
    return [(PUBLIC / f"bbbc013/{well}-{stain}.tif").read_bytes() for stain in ("dapi", "gfp")]


def one_stain(*numbers):
    """Several places in one stain (BBBC039), without the record of the filter that the files hold."""
    found, contents = sorted((PUBLIC / "bbbc039/image").glob("*.tif")), []
    for number in numbers:
        out = io.BytesIO()
        tifffile.imwrite(out, tifffile.imread(found[number]), metadata=None)
        contents.append(out.getvalue())
    return contents


def unsure(*fields_, sure=False):
    """Files, and the plan that takes each group for one field: (its name, the words that differ, the contents)."""
    files = [(f"{name}_{word}.tif", content) for name, words, contents in fields_ for word, content in zip(words, contents, strict=True)]
    return files, {"fields": [{"name": name, "sure": sure, "files": [{"path": f"{name}_{word}.tif", "colour": word, **({} if word[0] == "c" else {"stain": word})} for word in words]}
                              for name, words, _ in fields_]}


def test_what_the_names_leave_open_is_decided_by_the_pixels(bench):
    counted = ("c1", "c2")
    files, plan = unsure(("WT", counted, two_stains("A01")), ("KO", counted, two_stains("A06")))
    chosen(bench, files, plan=plan)
    assert [(row["display_name"], [one["channel_id"] for one in row["image_info"]["channels"]], ONE in row["reading_lines"]) for row in rows(bench)] == [
        ("WT", ["c1", "c2"], True), ("KO", ["c1", "c2"], True)]
    # The same names on coverslips: every file is an image, and its number is none of a colour.
    bench.wid = bench.client.post("/v1/workspaces", headers=HEADERS, json={"title": "two"}).json()["id"]
    files, plan = unsure(("WT", counted, one_stain(0, 1)), ("KO", counted, one_stain(2, 3)))
    view = chosen(bench, files, plan=plan)
    assert [(row["display_name"], [one["channel_id"] for one in row["image_info"]["channels"]], SEVERAL in row["reading_lines"]) for row in rows(bench)] == [
        (name, ["c1"], True) for name in ("WT_c1", "WT_c2", "KO_c1", "KO_c2")] and view["progress"]["read"] == 4
    before = [row["id"] for row in rows(bench)]
    view = again(bench, view)
    assert [row["id"] for row in rows(bench)] == before
    # The researcher knows it better, and can say so.
    view = arranged(bench, view, plan=unsure(("WT", counted, one_stain(0, 1)), ("KO", counted, one_stain(2, 3)), sure=True)[1])
    assert [(row["display_name"], len(row["image_info"]["channels"]), row["image_info"]["reading"].get("how")) for row in rows(bench)] == [("WT", 2, None), ("KO", 2, None)]


def test_a_stain_in_the_name_stays_with_its_file(bench):
    """GFP_1 and RFP_1 may be two cell lines."""
    files, plan = unsure(("1", ("GFP", "RFP"), one_stain(0, 1)))
    chosen(bench, files, plan=plan)
    assert [(row["display_name"], row["image_info"]["channels"][0]["channel_id"], row["image_info"]["channels"][0]["stain"]) for row in rows(bench)] == [
        ("1_GFP", "gfp", "GFP"), ("1_RFP", "rfp", "RFP")]


def test_heights_stay_with_the_place_that_they_belong_to(bench):
    planes = {(place, z): one_stain(place)[0] + bytes(z) for place in (0, 1) for z in (1, 2, 3)}
    plan = {"fields": [{"name": "WT", "sure": False, "files": [{"path": f"WT_c{place + 1}_z{z}.tif", "colour": f"c{place + 1}", "z": z} for place, z in planes]}]}
    view = chosen(bench, [(f"WT_c{place + 1}_z{z}.tif", content) for (place, z), content in planes.items()], plan=plan)
    assert [(row["display_name"], row["image_info"]["reading"]["heights"]["count"], len(row["image_info"]["channels"])) for row in rows(bench)] == [("WT_c1", 3, 1), ("WT_c2", 3, 1)]
    before = [row["id"] for row in rows(bench)]
    again(bench, view)
    assert [row["id"] for row in rows(bench)] == before


def test_files_that_come_later_are_decided_by_all_and_change_nothing_that_is_there(bench):
    counted = ("c1", "c2")
    day1, plan1 = unsure(("WT", counted, one_stain(0, 1)))
    view = chosen(bench, day1, plan=plan1)
    before = {row["display_name"]: row["id"] for row in rows(bench)}
    day2, plan2 = unsure(*((well, counted, two_stains(well)) for well in ("A01", "A06", "A12")))
    arranged(bench, view, plan={"fields": plan1["fields"] + plan2["fields"]})
    added(bench, view, day2)
    assert [(row["display_name"], len(row["image_info"]["channels"])) for row in rows(bench)] == [("WT_c1", 1), ("WT_c2", 1), ("A01", 2), ("A06", 2), ("A12", 2)]
    assert before.items() <= {row["display_name"]: row["id"] for row in rows(bench)}.items()


def test_a_file_that_ends_the_process_or_is_broken_does_not_decide_for_the_others(bench):
    pairs = {well: two_stains(well) for well in ("A01", "A06", "A12")}
    files, plan = unsure(*((name, ("c1", "c2"), pair) for name, pair in zip(("cursed", "broken", "whole"), pairs.values(), strict=True)))
    files[3] = (files[3][0], files[3][1][:300])  # the second colour of the second one
    view = chosen(bench, files, plan=plan)
    assert {row["display_name"]: (len(row["image_info"]["channels"]), row["image_info"]["reading"]["how"]) for row in rows(bench)} == {
        "broken": (1, "one_place"), "whole": (2, "one_place")}
    assert sorted((one["why"], one["files"]) for one in view["without_picture"]) == [("cut_off", ["broken_c2.tif"]), ("failed", ["cursed_c1.tif", "cursed_c2.tif"])]


@pytest.mark.parametrize("contents", [[two_stains(well) for well in ("A01", "A06", "A12")], [one_stain(0, 1), one_stain(2, 3)]])
def test_a_file_that_was_compared_is_not_opened_again(bench, monkeypatch, contents):
    opened, whole = [], importing.open_images

    def opens(path, within=None):
        opened.append(path.name)
        return whole(path, within)

    monkeypatch.setattr(importing, "open_images", opens)
    files, plan = unsure(*((f"n{number}", ("c1", "c2"), pair) for number, pair in enumerate(contents)))
    chosen(bench, files, plan=plan)
    assert len(rows(bench)) in (3, 4) and sorted(opened) == sorted(name for name, _ in files)


# --- rule 3: what was decided belongs to a picture ---

def test_a_picture_that_leaves_gives_nothing_to_another_one_of_its_file(bench):
    view = chosen(bench, [("plate.ome.tif", places(("Well A1", (20, 30)), ("Well B1", (3, 20, 20)), ("Well B1_MaxProj", (20, 20))))])
    aside, = view["aside"]
    view = arranged(bench, view, use=[aside["id"]])
    with bench.store.transaction() as conn:
        for name, condition in (("plate Well A1", "control"), ("plate Well B1", "treated"), ("plate Well B1_MaxProj", "treated")):
            row = bench.fields()[name]
            conn.execute(update(fields).where(fields.c.id == row["id"]).values(metadata={**row["metadata"], "condition": condition, "sample": name[-2:]}))
    excluded(bench, **{"plate Well B1_MaxProj": "only a projection"})
    arranged(bench, view, use=[])
    assert {row["display_name"]: (row["metadata"]["condition"], row["metadata"]["sample"]) for row in rows(bench)} == {
        "plate Well A1": ("control", "A1"), "plate Well B1": ("treated", "B1")} and left_out(bench) == {}


def test_what_was_decided_for_a_picture_counts_more_than_what_was_for_those_that_it_shows(bench):
    def pieces(side):
        out = io.BytesIO()
        tifffile.imwrite(out, RNG.integers(0, 4000, (3, 16, side)).astype(np.uint16), imagej=True, resolution=(2, 2), metadata={"axes": "ZYX", "unit": "um"})
        return out.getvalue()

    view = chosen(bench, [("w_1.tif", pieces(16)), ("w_2.tif", pieces(16)), ("w_stitched.tif", pieces(40))])
    view = arranged(bench, view, use=[one["id"] for one in view["aside"]])  # all three are images
    said(bench, w_1="control", w_2="control", w_stitched="treated")
    # The joined picture is read in another way, and in the same reading its tiles leave.
    bench.client.put(f"/v1/workspaces/{bench.wid}/imports/{view['id']}/arrangement", headers=HEADERS, json={"use": []})
    bench.change({"field_id": bench.fields()["w_stitched"]["id"], "scope": "field", "reading": {"heights": {"mode": "plane", "first": 1}}})
    for _ in range(2):
        view = read(bench, view)
        row, = rows(bench)
        assert (row["display_name"], row["metadata"]["condition"], row["axis_note"]) == ("w_stitched", "treated", "Z の 2 枚目")
        bench.start(view["id"])


def test_what_was_decided_goes_to_every_part_and_to_the_whole_only_from_all_of_them(bench):
    files = [("a_1.tif", tiff(20, 20)[0]), ("a_2.tif", tiff(20, 20)[0])]
    plan = {"fields": [{"name": "a", "files": [{"path": "a_1.tif", "colour": "DAPI", "stain": "DAPI"}, {"path": "a_2.tif", "colour": "GFP", "stain": "GFP"}]}]}
    view = chosen(bench, files, plan=plan)
    said(bench, a="Drug")
    excluded(bench, a="bleached")
    view = arranged(bench, view, plan={"fields": []})
    assert {row["display_name"]: row["metadata"]["condition"] for row in rows(bench)} == {"a_1": "Drug", "a_2": "Drug"} and left_out(bench) == {"a_1": "bleached", "a_2": "bleached"}
    said(bench, a_2="control")
    view = arranged(bench, view, plan=plan)
    row, = rows(bench)
    assert row["metadata"]["condition"] is None and left_out(bench) == {"a": "bleached"}


# --- rule 4: one broken thing costs that thing alone ---

def damaged(content, at=0.5):
    broken = bytearray(content)
    start = int(len(broken) * at)
    broken[start:start + 20] = bytes(byte ^ 255 for byte in broken[start:start + 20])
    return bytes(broken)


def test_a_damaged_zip_costs_what_is_damaged_in_it(bench):
    plane = np.zeros((300, 300), np.uint16)
    plane[::7, ::5] = np.arange(43 * 60).reshape(43, 60)
    out = io.BytesIO()
    tifffile.imwrite(out, plane, metadata=None)
    archive = bytearray(packed(a=out.getvalue(), b=tiff(20, 20)[0]))
    archive[80:100] = bytes(byte ^ 255 for byte in archive[80:100])  # within the first entry
    view = chosen(bench, [("whole1.tif", tiff(20, 20)[0]), ("day 2.zip", bytes(archive)), ("whole2.tif", tiff(20, 20)[0])])
    assert view["state"] == "done" and [one["name"] for one in view["fields"]] == ["whole1", "b", "whole2"]
    assert [(one["why"], one["files"]) for one in view["without_picture"]] == [("damaged", ["day 2.zip/a.tif"])]


def test_a_picture_that_fails_does_not_take_the_next_ones_of_its_file_with_it(bench, monkeypatch):
    whole = importing.write_copy

    def fails(path, planes, picture, kind):
        if "Tile scan" in picture.name:
            raise ValueError("no_copy")
        return whole(path, planes, picture, kind)

    monkeypatch.setattr(importing, "write_copy", fails)
    view = chosen(bench, [("day 1.ome.tif", places(("Control 1", (20, 20)), ("Tile scan", (16, 42)), ("Control 2", (20, 20)), ("Drug 1", (20, 20))))])
    assert [one["name"] for one in view["fields"]] == ["day 1 Control 1", "day 1 Control 2", "day 1 Drug 1"]
    assert [(one["why"], one["files"]) for one in view["without_picture"]] == [("failed", ["day 1.ome.tif / Tile scan"])]


def test_a_broken_file_of_a_set_is_named_and_the_others_are_read(bench):
    plan = {"fields": [{"name": "s1", "files": [{"path": f"s1_{word}.tif", "colour": word, "stain": word} for word in ("DAPI", "GFP")]}]}
    whole, broken = tiff(80, 80), tiff(80, 80)[0]
    view = chosen(bench, [("s1_DAPI.tif", whole[0]), ("s1_GFP.tif", broken[:200])], plan=plan)
    row, = rows(bench)
    assert [one["channel_id"] for one in row["image_info"]["channels"]] == ["dapi"] and pixels(bench, row) == (whole[1].tobytes(),)
    assert row["reading_lines"] == ["ファイルから読めなかった面：GFP"] and [(one["why"], one["files"]) for one in view["without_picture"]] == [("cut_off", ["s1_GFP.tif"])]
    # The same with the first of them, with one that is empty, and with a height of a stack.
    plan["fields"] = [{"name": "s2", "files": [{"path": f"s2_{word}.tif", "colour": word, "stain": word} for word in ("DAPI", "GFP")]}]
    view = chosen(bench, [("s2_DAPI.tif", b""), ("s2_GFP.tif", tiff(80, 80)[0])], plan=plan)
    assert bench.fields()["s2"]["reading_lines"] == ["ファイルから読めなかった面：DAPI"] and [one["files"] for one in view["without_picture"]] == [["s2_DAPI.tif"]]
    planes = [tiff(80, 80) for _ in range(3)]
    plan["fields"] = [{"name": "c", "files": [{"path": f"c_z{z}.tif", "z": z} for z in (1, 2, 3)]}]
    view = chosen(bench, [("c_z1.tif", planes[0][0][:200]), ("c_z2.tif", planes[1][0]), ("c_z3.tif", planes[2][0])], plan=plan)
    row = bench.fields()["c"]
    assert pixels(bench, row) == ((planes[1][1].astype(np.uint32) + planes[2][1]).tobytes(),) and "ファイルから読めなかった面：c1 の Z 1 枚目" in row["reading_lines"]
    assert [(one["why"], one["files"]) for one in view["without_picture"]] == [("cut_off", ["c_z1.tif"])]


def test_heights_of_two_sizes_are_two_images(bench):
    plan = {"fields": [{"name": "c", "files": [{"path": f"c_z{z}.tif", "z": z} for z in (1, 2, 3)]}]}
    view = chosen(bench, [("c_z1.tif", tiff(30, 40)[0]), ("c_z2.tif", tiff(40, 40)[0]), ("c_z3.tif", tiff(40, 40)[0])], plan=plan)
    assert {row["display_name"]: row["image_info"]["shape"] for row in rows(bench)} == {"c": [40, 40], "c_z1": [30, 40]} and not view["without_picture"]
    assert all(any("別の視野にした画像" in line for line in row["reading_lines"]) for row in rows(bench))


# --- rule 5: a colour is called what is recorded for it ---

def test_words_that_end_in_a_number_are_names(bench):
    def stained(*colours):
        out = io.BytesIO()
        tifffile.imwrite(out, RNG.integers(0, 4000, (len(colours), 20, 20)).astype(np.uint16), ome=True, photometric="minisblack",
                         metadata={"axes": "CYX", "Channel": {"Name": [*colours]}})
        return out.getvalue()

    chosen(bench, [(f"panel {number}.ome.tif", stained("DAPI", name)) for number, name in enumerate(("CD8", "PD-L1", "CD68", "SMC3"))])
    assert [[(one["channel_id"], one["stain"]) for one in row["image_info"]["channels"]] for row in rows(bench)] == [
        [("dapi", "DAPI"), ("cd8", "CD8")], [("dapi", "DAPI"), ("pdl1", "PD-L1")], [("dapi", "DAPI"), ("cd68", "CD68")], [("dapi", "DAPI"), ("smc3", "SMC3")]]


def test_one_colour_without_a_name_is_called_by_no_name(bench):
    out = io.BytesIO()
    tifffile.imwrite(out, RNG.integers(0, 4000, (1, 20, 20)).astype(np.uint16), ome=True, photometric="minisblack", metadata={"axes": "CYX", "Channel": {"Name": ["DAPI"]}})
    chosen(bench, [("1_nuclei.ome.tif", out.getvalue()), ("2_actin.tif", tiff(20, 20)[0]), ("3_tubulin.tif", tiff(20, 20)[0])])
    assert [(one["channel_id"], one["label"], one["stain"]) for row in rows(bench) for one in row["image_info"]["channels"]] == [("dapi", "DAPI", "DAPI"), ("c1", "c1", None), ("c1", "c1", None)]
    assert [any("名前の記録がない" in line for line in row["reading_lines"]) for row in rows(bench)] == [False, True, True]


def test_the_words_of_the_plan_stay_with_files_that_are_read_one_by_one(bench):
    """DAPI is one plane and GFP a stack: they are no field together. What their names say is still true."""
    plan = {"fields": [{"name": "s1", "files": [{"path": f"s1_{word}.tif", "colour": word, "stain": word} for word in ("DAPI", "GFP")]}]}
    chosen(bench, [("s1_DAPI.tif", tiff(20, 20)[0]), ("s1_GFP.tif", stack()[0])], plan=plan)
    assert {row["display_name"]: [one["channel_id"] for one in row["image_info"]["channels"]] for row in rows(bench)} == {"s1_DAPI": ["dapi"], "s1_GFP": ["gfp"]}


def test_two_colours_of_one_name_are_told_apart_by_their_light():
    first, second = Colour("488/640 1x", None, 488), Colour("488/640 1x", None, 640)
    known = KnownColours()
    one, two = (name for name, _ in known.identify([first, second]))
    assert one != two and [name for name, _ in known.identify([second, first])] == [two, one] and known.identify([second])[0][0] == two


def test_the_time_for_a_name_does_not_grow_with_its_length(bench):
    begun = time.perf_counter()
    for text in ("1" * 300 + "z", "ch" * 150 + "z", "2025-12-25 15:30:12.123456 Z", "1 " * 150 + "z"):
        assert Colour(name=text).stain != "" and KnownColours().identify([Colour(name=text), Colour(name="GFP")])[1] == ("gfp", "new")
    assert time.perf_counter() - begun < 1


# --- rule 7: a colour picture loses nothing by itself ---

def test_a_dark_picture_is_measured_where_it_carries_something(bench):
    """The red colour of a real image (septin.lsm), shown with one setting for a bright and a dark image of an experiment."""
    with importing.open_images(FORMATS / "septin.lsm") as file:
        plane = file.plane(file.pictures[0], c=1).astype(float)
    files, truth = [], {}
    for name, top in (("treated", 255), ("control", 11)):
        shown, out = np.clip(plane / plane.max() * top, 0, 255).astype(np.uint8), io.BytesIO()
        Image.fromarray(np.dstack([shown, shown * 0, shown * 0])).save(out, "PNG")
        files.append((f"{name}_CH2.png", out.getvalue()))
        truth[f"{name}_CH2"] = (shown.tobytes(),)
    chosen(bench, files)
    assert {row["display_name"]: pixels(bench, row) for row in rows(bench)} == truth and {row["image_info"]["channels"][0]["channel_id"] for row in rows(bench)} == {"red"}


def test_a_sparse_second_stain_is_no_noise(bench):
    """Two real colours laid over each other (spleen.oib), the second one with few bright pixels."""
    with importing.open_images(FORMATS / "spleen.oib") as file:
        blue, green = (file.plane(file.pictures[0], c=c).astype(float) for c in range(2))

    def shown(plane, low, high):
        first, last = np.percentile(plane, low), np.percentile(plane, high)
        return np.clip((plane - first) / max(last - first, 1) * 255, 0, 255).astype(np.uint8)

    first, second = shown(blue, 5, 99.65), shown(green, 97, 100)
    assert 0 < (second > 60).sum() < second.size // 200
    out = io.BytesIO()
    Image.fromarray(np.dstack([second * 0, second, first])).save(out, "PNG")
    chosen(bench, [("merge.png", out.getvalue())])
    row, = rows(bench)
    assert [one["label"] for one in row["image_info"]["channels"]] == ["Red", "Green", "Blue"] and pixels(bench, row)[1] == second.tobytes()


# --- rule 8: nothing in an import ends the worker or an analysis ---

def started(bench, target="cell", **more):
    """An analysis, of all images if no others are named."""
    assert bench.client.put(f"/v1/workspaces/{bench.wid}/analysis-spec", headers=HEADERS, json={
        "version": 0, "spec": {"channel_assignment_version": 0, "target": target}}).status_code == 200
    answer = bench.client.post(f"/v1/workspaces/{bench.wid}/runs", headers=HEADERS, json={
        "request_id": "r", "spec_version": 1, "target": target, **({"field_ids": [row["id"] for row in rows(bench)]} | more)})
    assert answer.status_code == 202, answer.text
    advance_workspace_runs(bench.store, bench.client.app.state.settings)
    return answer.json()["id"]


def steps(bench, run):
    return bench.client.get(f"/v1/workspaces/{bench.wid}/runs/{run}").json()["steps"]


def test_an_analysis_goes_on_with_the_images_that_are_there_now(bench):
    view = chosen(bench, [(f"s{number:02}.tif", stack()[0]) for number in range(10)])
    run = started(bench)
    assert {step["state"] for step in steps(bench, run)} == {"queued", "pending"}
    old = [row["id"] for row in rows(bench)]
    bench.change({"field_id": old[0], "reading": {"heights": {"mode": "plane", "first": 1}}})
    view = read(bench, view)
    new = [row["id"] for row in rows(bench)]
    assert not set(old) & set(new)
    advance_workspace_runs(bench.store, bench.client.app.state.settings)
    assert [step["field_id"] for step in steps(bench, run)] == new and {step["state"] for step in steps(bench, run)} == {"queued", "pending"}
    with bench.store.read() as conn:  # nothing is computed for the images that are gone
        waiting = {row.revision_id for row in conn.execute(select(jobs).where(jobs.c.kind == "analysis", jobs.c.state == "queued"))}
        assert {name for row in conn.execute(select(revisions).where(revisions.c.id.in_(waiting))) for name in row.config["field_ids"]} <= set(new)


def test_a_step_whose_image_is_gone_says_so_and_the_others_go_on(bench):
    content = tiff(20, 20)[0]
    view = chosen(bench, [("a.tif", content), ("copy of a.tif", content), ("b.tif", tiff(20, 20)[0])])
    view = arranged(bench, view, use=[view["aside"][0]["id"]])
    run = started(bench)
    arranged(bench, view, use=[])
    advance_workspace_runs(bench.store, bench.client.app.state.settings)
    names = {row["id"]: row["display_name"] for row in rows(bench)}
    assert {names.get(step["field_id"], "gone"): (step["state"], step["error"]) for step in steps(bench, run)} == {
        "a": ("queued", None), "b": ("queued", None), "gone": ("failed", "analysis_run_image_gone")}


def test_outlines_of_an_image_that_was_read_anew_are_not_adopted(bench):
    view = chosen(bench, [("a.tif", stack()[0]), ("b.tif", tiff(20, 20)[0])])
    excluded(bench, b="dust")
    run = started(bench, field_ids=[bench.fields()["a"]["id"]])
    with bench.store.transaction() as conn:  # the analysis is done
        done = [{**step, "state": "succeeded"} for step in conn.execute(select(workspace_analysis_runs.c.steps)).scalar_one()]
        conn.execute(update(workspace_analysis_runs).values(state="succeeded", steps=done))
    bench.change({"field_id": bench.fields()["a"]["id"], "reading": {"heights": {"mode": "plane", "first": 0}}})
    read(bench, view)
    answer = bench.client.post(f"/v1/workspaces/{bench.wid}/runs/{run}/accept", headers=HEADERS)
    assert (answer.status_code, answer.json()["detail"]) == (409, "workspace_selection_changed")


def test_settings_whose_only_control_image_is_gone_can_be_read_and_saved(bench):
    content = tiff(20, 20)[0]
    view = chosen(bench, [("a.tif", content), ("copy of a.tif", content)])
    view = arranged(bench, view, use=[view["aside"][0]["id"]])
    control = bench.fields()["copy of a"]["id"]
    gate = {"version": "1.0.0", "gate_protocol": "channel-gate/1.0.0", "channel_id": "c1", "method": "negative_control", "keep": "positive", "control_field_ids": [control]}
    path = f"/v1/workspaces/{bench.wid}/analysis-spec"
    assert bench.client.put(path, headers=HEADERS, json={"version": 0, "spec": {"channel_assignment_version": 0, "selection": {"channel_gate": gate}}}).status_code == 200
    arranged(bench, view, use=[])
    answer = bench.client.get(path)
    # Without the control every cell would pass: the settings still name it, and whoever classifies with them finds that it is gone.
    assert answer.status_code == 200 and answer.json()["spec"]["selection"]["channel_gate"]["control_field_ids"] == [control]
    assert bench.client.put(path, headers=HEADERS, json={"version": answer.json()["version"], "spec": {**answer.json()["spec"], "target": "cell"}}).status_code == 200


@pytest.mark.parametrize("fails", ["the start of the process", "the end of an import"])
def test_what_fails_beside_an_import_ends_no_worker(bench, monkeypatch, fails):
    """The worker as it runs: its slots, and the thread that reads the imports."""
    failed, view = [], bench.choose([("a.tif", tiff(16, 16)[0])])

    class Once(Here):
        def __init__(self, settings=None):
            self.process = type("Running", (), {"poll": staticmethod(lambda: None)})
            if fails == "the start of the process" and not failed:
                failed.append(1)
                raise OSError(11, "Resource temporarily unavailable")
            super().__init__(settings)

    whole = worker.Pass.finish

    def finish(self):
        if fails == "the end of an import" and not failed:
            failed.append(time.monotonic())
        return whole(self)

    def answers(self):
        """The database cannot be written for a while, also not to note that the import failed."""
        if failed and fails == "the end of an import" and time.monotonic() - failed[0] < 1 and threading.current_thread().name == "cytellect-imports":
            raise OSError("database or disk is full")
        return transaction(self)

    transaction = type(bench.store).transaction
    monkeypatch.setattr(type(bench.store), "transaction", answers)
    monkeypatch.setattr(worker, "Reader", Once)
    monkeypatch.setattr(worker.Pass, "finish", finish)
    monkeypatch.setattr(AnalysisSession, "start", lambda self: None)
    stopped = threading.Event()
    threads, failures = start_slots(bench.store, bench.client.app.state.settings, stopped)
    try:
        end = time.monotonic() + 20
        while time.monotonic() < end and bench.view(view["id"])["state"] != "done" and not stopped.is_set():
            time.sleep(0.1)
            if failed and fails == "the end of an import" and time.monotonic() - failed[0] > 1:
                with bench.store.transaction() as conn:  # as after a minute without a sign of life
                    conn.execute(update(jobs).where(jobs.c.state == "running").values(lease_until=0.0))
        assert failed and not stopped.is_set() and not failures and bench.view(view["id"])["state"] == "done"
    finally:
        stopped.set()
        for thread in threads:
            thread.join(20)


# --- rule 9: the older routes stay as they are ---

def test_a_recorded_pixel_size_of_one_micrometre_is_one(tmp_path):
    plane = RNG.integers(0, 4000, (64, 64)).astype(np.uint16)
    tifffile.imwrite(tmp_path / "o.ome.tif", plane, ome=True, metadata={"axes": "YX", "PhysicalSizeX": 1.0, "PhysicalSizeXUnit": "um", "PhysicalSizeY": 1.0, "PhysicalSizeYUnit": "um"})
    tifffile.imwrite(tmp_path / "i.tif", plane, imagej=True, resolution=(1, 1), metadata={"unit": "um"})
    for name in ("o.ome.tif", "i.tif"):
        assert recorded_pixel_size(tmp_path / name)["pixel_size_x_um"] == 1.0


# --- what stays behind ---

def test_heights_that_were_only_tried_leave_no_copy(bench):
    view = chosen(bench, [("a.tif", stack()[0])])
    folder = bench.store.root / "workspaces" / bench.wid / "fields"
    for height in (0, 1, 2, 1):
        bench.change({"field_id": rows(bench)[0]["id"], "reading": {"heights": {"mode": "plane", "first": height}}})
        read(bench, view)
        assert [path.name for path in folder.iterdir()] == [rows(bench)[0]["id"]]
    with bench.store.read() as conn:
        assert len(conn.execute(select(replaced_fields.c.id)).all()) == 4  # which one took the place of which is still known


def test_a_killed_worker_leaves_nothing_that_stays(bench, monkeypatch):
    from test_import_rules import Killed
    view = bench.choose([("images.zip", packed(a=tiff(40, 40)[0]))])
    whole = worker.Pass._field
    monkeypatch.setattr(worker.Pass, "_field", lambda self, found: (_ for _ in ()).throw(Killed()))
    monkeypatch.setattr(worker.shutil, "rmtree", lambda *_args, **_more: None)  # nothing runs after a kill, no cleaning either
    job = bench.store.claim_import()
    with pytest.raises(Killed):
        worker.run_import(bench.store, bench.client.app.state.settings, job, reader=Here())
    monkeypatch.undo()
    left = bench.store.root / "runs" / job["lease"]
    assert list(left.rglob("a.tif"))
    with bench.store.transaction() as conn:
        conn.execute(update(jobs).values(lease_until=0.0, state="cancelled"))
    cleanup(bench.store)
    assert not left.exists() and worker.Pass._field is whole and view["id"]


def test_what_a_file_says_is_not_taken_for_a_place_on_this_computer(bench, tmp_path):
    record = ('<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:0"><Image ID="Image:0"><Pixels ID="Pixels:0" DimensionOrder="XYCZT" '
              'Type="uint16" SizeX="12" SizeY="12" SizeC="2" SizeZ="1" SizeT="1"><Channel ID="Channel:0:0" Name="DAPI" SamplesPerPixel="1"/><Channel ID="Channel:0:1" Name="GFP" '
              'SamplesPerPixel="1"/><TiffData FirstC="0" IFD="0" PlaneCount="1"><UUID FileName="a_C0.ome.tif">urn:uuid:0</UUID></TiffData>'
              '<TiffData FirstC="1" IFD="0" PlaneCount="1"><UUID FileName="D:\\Users\\someone\\a project\\a_C1.ome.tif">urn:uuid:1</UUID></TiffData></Pixels></Image></OME>')
    tifffile.imwrite(tmp_path / "a_C0.ome.tif", RNG.integers(0, 4000, (12, 12)).astype(np.uint16), description=record, metadata=None)
    chosen(bench, [("a_C0.ome.tif", (tmp_path / "a_C0.ome.tif").read_bytes())])
    row, = rows(bench)
    assert row["image_info"]["reading"]["absent"] == ["a_C1.ome.tif"] and "someone" not in json.dumps(row)
    with bench.store.read() as conn:
        from cytellect_api.db import imports
        assert "someone" not in json.dumps(conn.execute(select(imports.c.seen, imports.c.found)).one()._asdict())


def test_letters_that_no_database_takes_are_left_out_of_names(bench):
    out = io.BytesIO()
    tifffile.imwrite(out, RNG.integers(0, 4000, (2, 20, 20)).astype(np.uint16), imagej=True, metadata={"axes": "CYX", "Labels": ["DAPI\0", "GFP\1x"]})
    view = chosen(bench, [("a.tif", out.getvalue())])
    row, = rows(bench)
    assert [one["label"] for one in row["image_info"]["channels"]][0].startswith("DAPI") and "\\u0000" not in json.dumps(row) and not view["without_picture"]


def test_pictures_without_names_are_counted(bench):
    out = io.BytesIO()
    with tifffile.TiffWriter(out) as tif:
        for side in (20, 21, 22):
            tif.write(RNG.integers(0, 4000, (side, side)).astype(np.uint16), photometric="minisblack", metadata=None)
    view = chosen(bench, [("day.tif", out.getvalue())])
    assert [one["name"] for one in view["fields"]] == ["day 1", "day 2", "day 3"]
