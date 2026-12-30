"""An import step by step: what a researcher does after the first reading, what one broken thing means for the others, and what may
fail on the way. The rules are those of docs/generic-regions.md, "What always holds".

The planes are synthetic (合成), numbers drawn at random; real ones are used where the values of an image matter."""
import contextlib
import io
import json
import ntpath
import os
import sys
import threading
import time
import zipfile
from pathlib import Path, PureWindowsPath

import numpy as np
import pytest
import tifffile
from cytellect_analysis import importing
from cytellect_analysis.colour_identity import Colour, KnownColours
from cytellect_analysis.pixel_size import recorded_pixel_size
from cytellect_api.db import (
    fields,
    imports,
    jobs,
    replaced_fields,
    revisions,
    workspace_analysis_runs,
    workspace_analysis_specs,
    workspace_channel_assignments,
    workspace_field_links,
    workspace_selections,
)
from cytellect_api.workspace_runs import advance_workspace_runs
from cytellect_worker import imports as worker
from cytellect_worker.main import cleanup, start_slots
from cytellect_worker.supervision import AnalysisSession
from PIL import Image
from sqlalchemy import delete, select, update
from starlette.testclient import TestClient
from test_api_worker import HEADERS
from test_import_rules import Here
from test_import_worker import Lab, stack, tiff
from test_importing import FORMATS, ome_set
from test_imports import lab, locked_steps, send  # noqa: F401 (lab is a fixture)

RNG = np.random.default_rng(20261226)


@pytest.fixture
def bench(lab, monkeypatch):  # noqa: F811
    """The routes, the queue and the database, with the reading in this process."""
    monkeypatch.delenv("CYTELLECT_FIJI_EXECUTABLE", raising=False)
    monkeypatch.setattr(importing.readers, "_general", None)
    monkeypatch.setattr(worker, "RESERVE_BYTES", 0)
    monkeypatch.setattr(worker, "Reader", Here)
    for name in ("PROGRESS_SECONDS", "FOUND_SECONDS", "SEEN_SECONDS"):  # all is saved after each word of the reading
        monkeypatch.setattr(worker, name, 0.0)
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


def added(bench, view, files, **arrangement):
    """More files for the same import, sent and read: with a plan for the names of all, as the screen makes it then."""
    path = f"/v1/workspaces/{bench.wid}/imports/{view['id']}/files"
    answer = bench.client.post(path, headers=HEADERS, json={"files": [{"path": name, "bytes": len(content)} for name, content in files]}).json()
    for one, (_, content) in zip(answer, files, strict=True):
        assert send(bench.client, bench.wid, view["id"], one["number"], content).status_code == 200
    if arrangement:
        assert bench.arrange(bench.view(view["id"]), **arrangement).status_code == 202
    return again(bench, view)


def again(bench, view):
    bench.start(view["id"])
    return read(bench, view)


def arranged(bench, view, change=(), **body):
    """The researcher uses pictures, or puts files together or apart. ``change``: the names of the images that this is about."""
    there = {row["display_name"]: row["id"] for row in rows(bench)}
    answer = bench.arrange(bench.view(view["id"]), change=[there[name] for name in change], **body)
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


def replaced(bench):
    """The images that are gone, by their names."""
    with bench.store.read() as conn:
        return [*conn.execute(select(replaced_fields.c.display_name).order_by(replaced_fields.c.replaced_at, replaced_fields.c.id)).scalars()]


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
    with monkeypatch.context() as full:
        full.setattr(importing.Reading, "room", lambda _self, needed: not needed)
        full.setattr(importing.Reading, "free", lambda _self: 0)
        view = again(bench, view)
    assert {row["display_name"]: row["id"] for row in rows(bench)} == before and left_out(bench) == {"a": "out of focus"}
    assert [(one["why"], one["files"], one["reason"]) for one in view["without_picture"]] == [
        ("disk_full", ["images.zip"], "ディスクの空きが足りず、読めなかった画像（必要 1 MB 未満、空き 0 MB）。前に読んだ画像は、そのまま使える")]
    view = again(bench, view)
    assert {row["display_name"]: row["id"] for row in rows(bench)} == before and not view["without_picture"]


def test_a_picture_without_room_is_named_and_can_be_taken_out(bench, monkeypatch):
    """Larger than what is free: how much it needs is said, and every other image is there."""
    room = lambda _self, needed: needed < 400_000  # noqa: E731
    monkeypatch.setattr(importing.Reading, "room", room)
    files = [("1.tif", tiff(20, 20)[0]), ("2 large.tif", tiff(400, 400)[0]), *((f"{number}.tif", tiff(20, 20)[0]) for number in range(3, 6))]
    view = chosen(bench, files)
    assert view["state"] == "done" and [row["display_name"] for row in rows(bench)] == ["1", "3", "4", "5"]
    said_, = view["without_picture"]
    assert (said_["why"], said_["files"], said_["numbers"]) == ("disk_full", ["2 large.tif"], [1]) and said_["reason"].startswith("ディスクの空きが足りず") and "必要 1 MB 未満" in said_["reason"]
    # Everything goes on beside it: one more file, another way to read, and the start of all.
    view = added(bench, view, [("6.tif", tiff(20, 20)[0])])
    bench.change({"field_id": rows(bench)[0]["id"], "reading": {"axis": "times"}})
    view = again(bench, read(bench, view))
    assert len(rows(bench)) == 5 and [one["why"] for one in view["without_picture"]] == ["disk_full"]
    view = bench.client.delete(f"/v1/workspaces/{bench.wid}/imports/{view['id']}/files/1", headers=HEADERS).json()
    assert not view["without_picture"] and view["state"] == "done" and view["progress"]["files"] == 5
    assert bench.client.delete(f"/v1/workspaces/{bench.wid}/imports/{view['id']}/files/0", headers=HEADERS).json() == {"detail": "import_file_has_fields"}
    view = again(bench, view)
    assert view["state"] == "done" and len(rows(bench)) == 5 and not view["without_picture"]
    # Only when nothing at all may be written any more, the reading ends. What is there stays.
    monkeypatch.setattr(importing.Reading, "room", lambda _self, _needed: False)
    monkeypatch.setattr(importing, "saved", lambda _path, _plane: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    bench.change({"field_id": rows(bench)[0]["id"], "reading": None})
    monkeypatch.setattr(importing, "bytes_of", lambda *_: 0)
    monkeypatch.setattr(importing.Reading, "room", lambda _self, needed, asked=iter((True,)): next(asked, False))
    before = [row["id"] for row in rows(bench)]
    view = read(bench, view)
    assert (view["state"], view["problem"]["code"]) == ("failed", "disk_full") and [row["id"] for row in rows(bench)] == before


@pytest.mark.parametrize("trouble", ["empty", "late", "no image"])
def test_two_folders_of_one_name_keep_their_colours_apart(bench, trouble):
    """DMSO of day 1 and of day 2, and one file of the first day that holds nothing: that image has one colour less, and says so."""
    days = [{word: tiff(20, 20) for word in ("DAPI", "GFP")} for _ in range(2)]
    files = [(f"DMSO/cell_{word}.tif", day[word][0]) for day in days for word in ("DAPI", "GFP")]
    plan = {"fields": [{"name": f"day {day}", "files": [{"path": f"DMSO/cell_{word}.tif", "colour": word, "stain": word} for word in ("DAPI", "GFP")]} for day in (1, 2)]}
    given = [*files]
    given[1] = (files[1][0], {"empty": b"", "late": files[1][1], "no image": b"%PDF-1.4 a report"}[trouble])
    view = bench.client.post(f"/v1/workspaces/{bench.wid}/imports", headers=HEADERS, json={
        "client_import_id": "00000000-0000-4000-8000-0000000000aa", "plan": plan,
        "files": [{"path": name, "bytes": len(content), "modified": number} for number, (name, content) in enumerate(given)]}).json()
    for number, (_, content) in enumerate(given):
        if content and not (trouble == "late" and number == 1):
            send(bench.client, bench.wid, view["id"], number, content)
    view = again(bench, view)

    def told():
        whose = {day[word][1].tobytes(): (number, word) for number, day in enumerate(days, 1) for word in day}
        return {row["display_name"]: [whose[plane] for plane in pixels(bench, row)] for row in rows(bench)}

    assert told() == {"day 1": [(1, "DAPI")], "day 2": [(2, "DAPI"), (2, "GFP")]}
    assert bench.fields()["day 1"]["reading_lines"] == ["ファイルから読めなかった面：GFP"] and [one["numbers"] for one in view["without_picture"]] == [[1]]
    if trouble == "late":
        first = bench.fields()["day 1"]["id"]
        send(bench.client, bench.wid, view["id"], 1, files[1][1])
        view = again(bench, view)
        assert told() == {"day 1": [(1, "DAPI"), (1, "GFP")], "day 2": [(2, "DAPI"), (2, "GFP")]} and not view["without_picture"]
        assert view["fields"][0]["replaces"] == [first]


def test_what_is_held_for_a_moment_is_tried_again(bench, monkeypatch):
    """By a scanner for viruses, or by a disk that does not answer. That says nothing about the file."""
    whole, tries, held = importing.open_images, [], [3]

    def opened(path, within=None):
        if path.name == "a.tif":
            tries.append(path)
            if held[0]:
                held[0] -= 1
                raise PermissionError(13, "The process cannot access the file because it is being used by another process")
        return whole(path, within)

    monkeypatch.setattr("cytellect_analysis.import_sets.WAITS", (0.0, 0.0, 0.0))
    monkeypatch.setattr(importing, "open_images", opened)
    contents = {name: tiff(20, 20)[0] for name in ("a.tif", "b.tif")}
    files = [{"path": name, "bytes": len(content), "modified": 5} for name, content in contents.items()]
    view = bench.client.post(f"/v1/workspaces/{bench.wid}/imports", headers=HEADERS, json={"client_import_id": "00000000-0000-4000-8000-0000000000aa", "files": files}).json()
    for number, content in enumerate(contents.values()):
        send(bench.client, bench.wid, view["id"], number, content)
    # For a moment: nobody notices.
    view = again(bench, view)
    assert [row["display_name"] for row in rows(bench)] == ["a", "b"] and not view["without_picture"] and len(tries) == 4


def test_what_is_held_for_longer_is_tried_at_every_start_and_a_new_copy_is_taken(bench, monkeypatch):
    whole, held = importing.open_images, [True]

    def opened(path, within=None):
        if path.name.startswith("a") and held[0]:
            raise PermissionError(13, "The process cannot access the file because it is being used by another process")
        return whole(path, within)

    monkeypatch.setattr("cytellect_analysis.import_sets.WAITS", (0.0,))
    monkeypatch.setattr(importing, "open_images", opened)
    files = {name: tiff(20, 20)[0] for name in ("a.tif", "a2.tif", "b.tif")}
    body = [{"path": name, "bytes": len(content), "modified": 5} for name, content in files.items()]
    view = bench.client.post(f"/v1/workspaces/{bench.wid}/imports", headers=HEADERS, json={"client_import_id": "00000000-0000-4000-8000-0000000000aa", "files": body}).json()
    for number, content in enumerate(files.values()):
        send(bench.client, bench.wid, view["id"], number, content)
    for _ in range(2):
        view = again(bench, view)
        assert [row["display_name"] for row in rows(bench)] == ["b"]
        assert [(one["why"], one["files"], one["numbers"], one["kept"]) for one in view["without_picture"]] == [("held", ["a.tif", "a2.tif"], [0, 1], False)]
    # The researcher chooses one of them again: the same name, size and time. The new copy is what is read, and the other one is tried, too.
    path = f"/v1/workspaces/{bench.wid}/imports/{view['id']}/files"
    assert [(one["number"], one["received"]) for one in bench.client.post(path, headers=HEADERS, json={"files": body[:1]}).json()] == [(0, 0)]
    other = tiff(20, 20)
    assert send(bench.client, bench.wid, view["id"], 0, other[0]).status_code == 200
    held[0] = False
    view = again(bench, view)
    there = bench.fields()
    assert set(there) == {"a", "a2", "b"} and not view["without_picture"] and pixels(bench, there["a"]) == (other[1].tobytes(),)


def test_planes_that_could_not_be_read_for_a_moment_come_with_the_next_start(bench, monkeypatch):
    content, planes = stack()
    whole, broken = importing.plane_of, [True]

    def plane_of(opened, picture, c, z, t):
        if z == 2 and broken[0]:
            raise OSError(5, "Input/output error")
        return whole(opened, picture, c, z, t)

    monkeypatch.setattr("cytellect_analysis.import_sets.WAITS", (0.0,))
    monkeypatch.setattr(importing, "plane_of", plane_of)
    view = chosen(bench, [("a.tif", content), ("b.tif", tiff(20, 20)[0])])
    row, right = bench.fields()["a"], planes.sum(axis=0).astype(np.uint32).tobytes()
    assert "ファイルから読めなかった面" in "".join(row["reading_lines"]) and pixels(bench, row)[0] != right
    assert [(one["why"], one["files"], one["kept"], one["next"]) for one in view["without_picture"]] == [("held", ["a.tif"], True, "もう一度読む。")]
    said(bench, a="treated")
    excluded(bench, a="dust")
    # Still broken: nothing is made anew. No other step tries it.
    assert bench.fields()["a"]["id"] == row["id"] and again(bench, view)["without_picture"][0]["kept"] and bench.fields()["a"]["id"] == row["id"]
    broken[0] = False
    bench.change({"field_id": bench.fields()["b"]["id"], "reading": {"axis": "times"}})
    assert read(bench, view)["without_picture"] and bench.fields()["a"]["id"] == row["id"]
    view = again(bench, view)
    now = bench.fields()["a"]
    assert not view["without_picture"] and pixels(bench, now)[0] == right and now["metadata"]["condition"] == "treated" and left_out(bench) == {"a": "dust"}


def test_a_new_image_that_lacks_planes_for_a_moment_is_whole_when_the_reading_ends(bench, monkeypatch):
    """The same job tries it once more, when everything else is there: nobody has to start the import again."""
    content, planes = stack()
    whole, broken, finish = importing.plane_of, [True], worker.Pass.finish

    def plane_of(opened, picture, c, z, t):
        if z == 2 and broken[0]:
            raise OSError(5, "Input/output error")
        return whole(opened, picture, c, z, t)

    def finished(reading, last):
        broken[0] = False
        return finish(reading, last)

    monkeypatch.setattr("cytellect_analysis.import_sets.WAITS", (0.0,))
    monkeypatch.setattr(importing, "plane_of", plane_of)
    monkeypatch.setattr(worker.Pass, "finish", finished)
    view = chosen(bench, [("a.tif", content)])
    assert not view["without_picture"] and pixels(bench, bench.fields()["a"])[0] == planes.sum(axis=0).astype(np.uint32).tobytes()


def refusing(monkeypatch, **reasons):
    """A reading that gives no image for these names, and says why. The names it was asked for, in their order."""
    calls, whole = [], importing.Reading._read

    def read_one(self, report, seen, *more):
        calls.append(seen.name)
        found = next((said for name, said in reasons.items() if seen.name.endswith(name)), None)
        return {"path": seen.path, "mark": seen.by, **found} if found else whole(self, report, seen, *more)
    monkeypatch.setattr(importing.Reading, "_read", read_one)
    return calls


def wide_and_of_many_colours():
    """Seven colours in one file, and a picture of 4,200 pixels a side, with their pixels (synthetic numbers)."""
    out, colours = io.BytesIO(), RNG.integers(0, 4000, (7, 20, 20)).astype(np.uint16)
    tifffile.imwrite(out, colours, ome=True, photometric="minisblack", metadata={"axes": "CYX"})
    wide, plane = tiff(16, 4200)
    return [("seven.ome.tif", out.getvalue()), ("wide.tif", wide)], {"seven": colours, "wide": plane}


def test_an_image_has_as_many_colours_and_pixels_as_its_file(bench):
    files, planes = wide_and_of_many_colours()
    view = chosen(bench, files)
    assert not view["without_picture"] and sorted(bench.fields()) == ["seven", "wide"]
    for name, row in bench.fields().items():
        assert b"".join(pixels(bench, row)) == planes[name].tobytes()
        assert len(row["image_info"]["channels"]) == (7 if name == "seven" else 1) and row["image_info"]["shape"] == [*np.shape(planes[name])[-2:]]


def test_what_an_earlier_version_did_not_take_is_read_when_the_import_is_started_again(bench, monkeypatch):
    files, _ = wide_and_of_many_colours()
    with monkeypatch.context() as earlier:
        calls = refusing(earlier, seven={"why": "too_many_colours", "count": 7}, wide={"why": "too_large", "size": [4200, 16]})
        view = chosen(bench, files)
        assert [(one["why"], one["reason"].split("。")[0], one["next"]) for one in view["without_picture"]] == [
            ("too_many_colours", "7 色の画像", "もう一度読む。"), ("too_large", "4,200 × 16 画素の画像", "もう一度読む。")]
        view = added(bench, view, [("a.tif", stack()[0])])
        calls.clear()  # a step that is about another image does not try them
        bench.change({"field_id": rows(bench)[0]["id"], "reading": {"heights": {"mode": "plane", "first": 1}}})
        read(bench, view)
        assert calls == ["a"]
    view = again(bench, view)
    assert not view["without_picture"] and sorted(bench.fields()) == ["a", "seven", "wide"]


# --- rule 2: what is there stays as it is until the researcher asks for that image ---

def test_an_image_stays_when_its_file_is_used_in_a_second_import(bench):
    content = stack()[0]
    first = chosen(bench, [("a.tif", content), ("b.tif", stack()[0])])
    said(bench, a="treated", b="control")
    excluded(bench, a="bleached")
    before = {row["display_name"]: row["id"] for row in rows(bench)}
    second = chosen(bench, [("day 2/a.tif", content)])
    second = arranged(bench, second, use=[second["aside"][0]["id"]])
    added(bench, first, [("c.tif", tiff(20, 20)[0])])
    there = [(row["display_name"], row["id"], row["metadata"]["condition"]) for row in rows(bench)]
    assert [one[1:] for one in there if one[0] == "a"][0] == (before["a"], "treated") and [one[0] for one in there] == ["a", "b", "a", "c"]
    # Another height is chosen for all of the form: each of them is read so, and what was said of it stays.
    bench.change({"field_id": before["b"], "reading": {"heights": {"mode": "plane", "first": 1}}})
    read(bench, first)
    assert [(row["display_name"], row["metadata"]["condition"], row["axis_note"]) for row in rows(bench)] == [
        ("a", "treated", "Z の 2 枚目"), ("b", "control", "Z の 2 枚目"), ("a", None, "Z の 2 枚目"), ("c", None, None)]


def outlined(bench, name, revision):
    """The researcher corrects the outlines of an image and takes them: a result with this image, and the entry that names it."""
    fid = bench.fields()[name]["id"]
    with bench.store.transaction() as conn:
        conn.execute(revisions.insert().values(id=revision, workspace_id=bench.wid, config={"field_ids": [fid], "recipe": {}}, state="succeeded", created=1.0))
        saved = conn.execute(select(workspace_selections.c.entries).where(workspace_selections.c.workspace_id == bench.wid)).scalar_one_or_none()
        if saved is None:
            conn.execute(workspace_selections.insert().values(workspace_id=bench.wid, version=1, entries=[]))
        entries = [one for one in saved or [] if one["field_id"] != fid]
        old = next((one for one in saved or [] if one["field_id"] == fid), {"id": fid, "field_id": fid, "exclusion_reason": None})
        conn.execute(update(workspace_selections).where(workspace_selections.c.workspace_id == bench.wid).values(entries=[*entries, {**old, "revision_id": revision}]))


def state(bench):
    """Each image with all that was said of it."""
    with bench.store.read() as conn:
        saved = conn.execute(select(workspace_selections.c.entries).where(workspace_selections.c.workspace_id == bench.wid)).scalar_one_or_none() or []
        roles = conn.execute(select(workspace_channel_assignments).where(workspace_channel_assignments.c.workspace_id == bench.wid)).mappings().first() or {}
        links = conn.execute(select(workspace_field_links.c.entries).where(workspace_field_links.c.workspace_id == bench.wid)).scalar_one_or_none() or []
        spec = conn.execute(select(workspace_analysis_specs.c.spec).where(workspace_analysis_specs.c.workspace_id == bench.wid)).scalar_one_or_none() or {}
    entries = {one["field_id"]: (one["revision_id"], one["exclusion_reason"]) for one in saved}
    return {row["display_name"]: (
        row["id"], row["metadata"]["condition"], entries.get(row["id"], (None, None)), row["id"] in roles.get("global_field_ids", ()),
        [group["id"] for group in roles.get("groups", ()) if row["id"] in group["field_ids"]], [one["reference_for_field_id"] for one in links if one["field_id"] == row["id"]],
        row["id"] in spec.get("selection", {}).get("field_ids", ()), spec.get("backgrounds", {}).get(row["id"])) for row in rows(bench)}


def documents(bench, everywhere, group, link, selected, drawn):
    """The roles of the colours for these images, a link between two of them, and settings that name some."""
    there = {name: row["id"] for name, row in bench.fields().items()}
    with bench.store.transaction() as conn:
        role = [{"channel_id": "c1", "stain": "DAPI", "role": "nuclear"}]
        conn.execute(workspace_channel_assignments.insert().values(workspace_id=bench.wid, version=1, assignments=role, global_field_ids=[there[name] for name in everywhere], groups=[
            {"id": "g", "field_ids": [there[name] for name in group], "channel_ids": ["c1"], "assignments": [{**role[0], "stain": "SOX2"}]}]))
        conn.execute(workspace_field_links.insert().values(workspace_id=bench.wid, version=1, entries=[
            {"field_id": there[link[0]], "kind": "reference", "reference_for_field_id": there[link[1]], "previous_exclusion": None}]))
        conn.execute(workspace_analysis_specs.insert().values(workspace_id=bench.wid, version=1, spec={
            "channel_assignment_version": 1, "selection": {"field_ids": [there[name] for name in selected]}, "backgrounds": {there[drawn]: {"c1": "area"}}}))


def test_what_was_not_read_is_not_read_again_when_it_is_taken_back(bench):
    """The Web service can hold a reading back for days: a press that ends it must not leave another one that waits."""
    plane = {"heights": {"mode": "plane", "first": 2}}
    first = chosen(bench, [("a.tif", stack()[0]), ("notes.pdf", b"text")])
    [image], store = bench.fields().values(), bench.store
    whole = {"field_id": image["id"], "scope": "form", "reading": None}

    def stop(view):
        assert view["state"] == "queued" and view["job_id"] != first["job_id"]
        assert bench.client.post(f"/v1/jobs/{view['job_id']}/cancel", headers=HEADERS).json() == {"cancelled": True}
        assert bench.view(first["id"])["state"] == "cancelled"
        return view["job_id"]

    def waits():
        return [job["id"] for job in store.rows(jobs) if job["state"] == "queued"]

    # One change, and two that one reading was to follow: it is over once both are taken back. An answer that was lost is asked for again.
    stopped = stop(bench.change({**whole, "reading": plane}).json()[0])
    for _ in range(2):
        [back] = bench.change({**whole, "stopped": [stopped]}).json()
        assert back == bench.view(first["id"]) == first and waits() == []
    bench.change({**whole, "reading": plane})
    stopped = stop(bench.change({**whole, "reading": {"heights": {"mode": "plane", "first": 1}}}).json()[0])
    for _ in range(2):  # The older change is still recorded and not read: the import does not say that it is done.
        assert bench.change({**whole, "reading": plane, "stopped": [stopped]}).json()[0]["state"] == "cancelled" and waits() == []
    assert bench.change({**whole, "stopped": [stopped]}).json() == [first] and waits() == []
    assert [row["id"] for row in store.rows(fields)] == [image["id"]]
    # Files that came meanwhile were to be read as well, and so was what had begun: these are read.
    bench.change({**whole, "reading": plane})
    stopped = stop(bench.start(first["id"]))
    assert bench.change({**whole, "stopped": [stopped]}).json()[0]["state"] == "queued" and len(waits()) == 1
    read(bench, first)
    stopped = bench.change({**whole, "reading": plane}).json()[0]["job_id"]
    assert store.claim_import()["id"] == stopped and bench.client.post(f"/v1/jobs/{stopped}/cancel", headers=HEADERS).json() == {"cancelled": True}
    assert bench.change({**whole, "stopped": [stopped]}).json()[0]["state"] == "queued" and len(waits()) == 1


def test_the_likely_colour_is_kept_where_an_earlier_version_does_not_look(bench, monkeypatch):
    """The record of a reading is closed: with a field that it does not know, an earlier version answers nothing of the whole workspace."""
    monkeypatch.setattr(importing, "nuclei_among", lambda planes: (None, [*planes][-1]))

    def likely():
        found, = rows(bench)
        with bench.store.read() as conn:
            row = conn.execute(select(fields.c.image_info, fields.c.made_of).where(fields.c.id == found["id"])).mappings().one()
        assert "nuclei_likely" not in row["image_info"]["reading"] and "made_of" not in found
        assert row["made_of"]["nuclei_likely"] == found["nuclei_likely"]
        return found["nuclei_likely"]

    view = chosen(bench, [("a.tif", stack(colours=2)[0])])
    row, = rows(bench)
    assert likely() == row["image_info"]["channels"][-1]["channel_id"]
    # Read in another way, and as before again: an image that was measured comes back unread, with what was known of it.
    outlined(bench, "a", "r1")
    assert bench.change({"field_id": row["id"], "reading": LAST}).status_code == 202
    view = read(bench, view)
    assert likely()
    now, = rows(bench)
    monkeypatch.setattr(importing, "nuclei_among", lambda planes: (None, None))
    assert bench.change({"field_id": now["id"], "reading": None}).status_code == 202
    read(bench, view)
    assert likely()


def test_a_choice_that_is_taken_back_gives_the_same_images_back(bench):
    """With their groups, which differed, and the exclusion, outlines, roles, links and settings of each."""
    view = chosen(bench, [joined(bench, 16, f"well1_{number}.tif") for number in (1, 2, 3)])
    said(bench, well1_1="control", well1_2="treated", well1_3="treated")
    excluded(bench, well1_2="bleached")
    outlined(bench, "well1_1", "r1")
    outlined(bench, "well1_2", "r2")
    documents(bench, ("well1_1",), ("well1_2", "well1_3"), ("well1_3", "well1_1"), ("well1_1", "well1_2"), "well1_1")
    before = state(bench)
    assert before["well1_2"][2] == ("r2", "bleached") and before["well1_3"][5] == [before["well1_1"][0]]
    view = added(bench, view, [joined(bench, 60, "well1_stitched.tif")])
    assert state(bench) == before
    view = arranged(bench, view, use=[view["aside"][0]["id"]])
    assert list(state(bench)) == ["well1_stitched"] and state(bench)["well1_stitched"][1] is None
    view = arranged(bench, view, use=[])
    assert state(bench) == before and [(one["why"], one["used"]) for one in view["aside"]] == [("instead", False)]
    # Once more, and a group that is given to the joined picture is newer than what its tiles had.
    view = arranged(bench, view, use=[view["aside"][0]["id"]])
    said(bench, well1_stitched="recovered")
    arranged(bench, view, use=[])
    assert {name: (one[0], one[1]) for name, one in state(bench).items()} == {name: (one[0], "recovered") for name, one in before.items()}


def test_an_image_that_comes_back_beside_the_others_has_its_pixels(bench):
    """One tile is used beside the joined picture: it takes the place of none, and is the image that it was."""
    view = chosen(bench, [joined(bench, 16, f"well1_{number}.tif") for number in (1, 2)])
    said(bench, well1_1="control")
    before = {row["display_name"]: (row["id"], pixels(bench, row), row["metadata"]["condition"]) for row in rows(bench)}
    view = added(bench, view, [joined(bench, 40, "well1_stitched.tif")])
    whole = view["aside"][0]["id"]
    view = arranged(bench, view, use=[whole])
    assert [row["display_name"] for row in rows(bench)] == ["well1_stitched"]
    tile = next(one["id"] for one in view["aside"] if one["path"] == "well1_1.tif")
    view = arranged(bench, view, use=[whole, tile])
    for _ in range(2):
        there = {row["display_name"]: (row["id"], pixels(bench, row), row["metadata"]["condition"]) for row in rows(bench)}
        assert there.keys() == {"well1_stitched", "well1_1"} and there["well1_1"] == before["well1_1"]
        view = again(bench, view)
    view = arranged(bench, view, use=[])
    assert {row["display_name"]: (row["id"], pixels(bench, row), row["metadata"]["condition"]) for row in rows(bench)} == before


@pytest.mark.parametrize("meanwhile", ["nothing", "a file is added", "its files are still there"])
def test_four_images_that_are_joined_and_taken_apart_again_are_the_same_four(bench, meanwhile):
    """The screen joins images by a plan, and one step back sends the plan from before."""
    files = [(f"a_{word}.tif", tiff(20, 20)[0]) for word in ("405", "488", "561", "640")]
    view = chosen(bench, files)
    said(bench, a_405="control", a_488="control", a_561="treated")
    excluded(bench, a_640="out of focus")
    outlined(bench, "a_405", "corrected")
    if meanwhile == "its files are still there":  # results were saved with all of them
        for number, name in enumerate(("a_488", "a_561", "a_640")):
            outlined(bench, name, f"r{number}")
    documents(bench, ("a_405", "a_488"), ("a_561",), ("a_640", "a_405"), ("a_405",), "a_405")
    before = state(bench)
    plan = {"fields": [{"name": "a", "files": [{"path": name, "colour": name[2:5]} for name, _ in files]}]}
    view = arranged(bench, view, plan=plan, change=list(before))
    whole, = rows(bench)
    assert (whole["display_name"], len(whole["image_info"]["channels"]), whole["metadata"]["condition"]) == ("a", 4, None)
    assert sorted(view["fields"][0]["replaces"]) == sorted(one[0] for one in before.values())
    if meanwhile == "a file is added":
        view = added(bench, view, [("b.tif", tiff(20, 20)[0])], plan=plan)
    view = arranged(bench, view, plan={"fields": []}, change=["a"])
    now = state(bench)
    assert {name: now[name] for name in before} == before and list(now) == [*before, *(["b"] if meanwhile == "a file is added" else [])]
    # And joined once more, it is the one that it was before.
    arranged(bench, view, plan=plan, change=list(before))
    assert rows(bench)[0]["id"] == whole["id"]


def test_a_new_plan_and_a_new_name_leave_what_is_there(bench):
    """The screen makes a plan of all names when files are added, and it may say something else about the first ones."""
    words, contents = ("ch1", "ch2"), {f"ctrl-{number}-{word}.tif": tiff(20, 20)[0] for number in (1, 2) for word in ("ch1", "ch2")}

    def plan(*fields_):
        return {"fields": [{"name": name, "files": [{"path": path, "colour": colour} for path, colour in files]} for name, files in fields_]}

    first = plan(*((f"ctrl-{number}", [(f"ctrl-{number}-{word}.tif", word) for word in words]) for number in (1, 2)))
    view = chosen(bench, list(contents.items()), plan=first)
    said(bench, **{"ctrl-1": "control"})
    outlined(bench, "ctrl-1", "r")
    before = state(bench)
    others = [("ctrl-1-c1.tif", tiff(20, 20)[0]), ("ctrl-1-c2.tif", tiff(20, 20)[0])]
    view = added(bench, view, others, plan=plan())
    assert {name: one for name, one in state(bench).items() if name in before} == before and len(rows(bench)) == 4
    # The same files by another name, in another order, or in other company: nothing was asked for these images.
    for other in (plan(("day 1 ctrl-1", [("ctrl-1-ch2.tif", "ch2"), ("ctrl-1-ch1.tif", "ch1")])), plan(("x", [("ctrl-1-ch1.tif", "a"), ("ctrl-2-ch1.tif", "b")])),
                  plan(("y", [("ctrl-1-ch1.tif", "ch1"), ("ctrl-1-c1.tif", "c1")]))):
        view = arranged(bench, view, plan=other)
        assert {name: one for name, one in state(bench).items() if name in before} == before and len(rows(bench)) == 4
    # The researcher asks for this image: then it is called so, and is the same one with all that was said of it.
    arranged(bench, view, plan=plan(("day 1 ctrl-1", [("ctrl-1-ch1.tif", "ch1"), ("ctrl-1-ch2.tif", "ch2")])), change=["ctrl-1"])
    assert state(bench)["day 1 ctrl-1"] == before["ctrl-1"]


def test_what_was_asked_for_is_done_when_it_becomes_possible(bench, monkeypatch):
    """Two images are to be joined, and there is no room for the joined one. It says so, and is done with the next start."""
    files = [(f"a_{word}.tif", tiff(20, 20)[0]) for word in ("DAPI", "GFP")]
    plan = {"fields": [{"name": "a", "files": [{"path": path, "colour": path[2:-4], "stain": path[2:-4]} for path, _ in files]}]}
    view = chosen(bench, files)
    before = [row["id"] for row in rows(bench)]
    with monkeypatch.context() as full:
        full.setattr(importing.Reading, "room", lambda _self, needed: needed < 3000)
        view = arranged(bench, view, plan=plan, change=("a_DAPI", "a_GFP"))
        for _ in range(2):
            assert [row["id"] for row in rows(bench)] == before and [(one["why"], one["kept"]) for one in view["without_picture"]] == [("disk_full", True)]
            view = again(bench, view)
    view = again(bench, view)
    assert [(row["display_name"], len(row["image_info"]["channels"])) for row in rows(bench)] == [("a", 2)] and not view["without_picture"]
    # What this computer cannot do is said, and is not asked for any more.
    refusing(monkeypatch, b={"why": "memory"})
    view = added(bench, view, [(f"b_{number}.tif", tiff(20, 20)[0]) for number in range(5)])
    plan["fields"].append({"name": "b", "files": [{"path": f"b_{number}.tif", "colour": f"c{number}"} for number in range(5)]})
    view = arranged(bench, view, plan=plan, change=[f"b_{number}" for number in range(5)])
    assert len(rows(bench)) == 6 and [(one["why"], one["kept"], one["reason"].split("。")[0]) for one in view["without_picture"]] == [("memory", True, "画像が大きく、このパソコンのメモリーでは開き切れなかったファイル")]
    assert not again(bench, view)["without_picture"] and len(rows(bench)) == 6


def test_files_that_are_added_complete_one_image_and_join_no_two(bench):
    contents = {f"a_{word}.tif": tiff(20, 20)[0] for word in ("DAPI", "GFP", "CD8")}

    def plan(*names):
        return {"fields": [{"name": "a", "files": [{"path": f"a_{word}.tif", "colour": word, "stain": word} for word in names]}]}

    view = chosen(bench, [("a_DAPI.tif", contents["a_DAPI.tif"])], plan=plan("DAPI"))
    said(bench, a="treated")
    first, = rows(bench)
    view = added(bench, view, [("a_GFP.tif", contents["a_GFP.tif"])], plan=plan("DAPI", "GFP"))
    row, = rows(bench)
    assert [one["channel_id"] for one in row["image_info"]["channels"]] == ["dapi", "gfp"] and row["metadata"]["condition"] == "treated"
    assert view["fields"][0]["replaces"] == [first["id"]]
    # A file of another size does not fit: the image is what it was.
    view = added(bench, view, [("a_CD8.tif", tiff(30, 30)[0])], plan=plan("DAPI", "GFP", "CD8"))
    assert [(one["id"] == row["id"], len(one["image_info"]["channels"])) for one in rows(bench)] == [(True, 2), (False, 1)]
    other = rows(bench)[1]
    # Each of the two is arranged for itself: the first is taken apart, and the other one stays, with its colour.
    view = arranged(bench, view, plan={"fields": []}, change=["a"])
    assert {one["display_name"]: len(one["image_info"]["channels"]) for one in rows(bench)} == {"a_DAPI": 1, "a_GFP": 1, other["display_name"]: 1}
    assert again(bench, view)["progress"]["fields"] == 3 and next(one for one in rows(bench) if one["id"] == other["id"]) == other


@pytest.mark.parametrize("before", ["another import", "the older route", "the same import"])
def test_a_choice_that_holds_more_takes_the_place_of_what_was_there(bench, before):
    """First only the DAPI files, to see whether it works, and then the whole folder."""
    files = {f"Exp/{number}_{word}.tif": tiff(20, 20)[0] for number in (1, 2, 3) for word in ("DAPI", "GFP")}
    plan = {"fields": [{"name": f"{number}", "files": [{"path": f"Exp/{number}_{word}.tif", "colour": word, "stain": word} for word in ("DAPI", "GFP")]} for number in (1, 2, 3)]}
    dapi = [(path, content) for path, content in files.items() if "DAPI" in path]
    first = None
    if before == "the older route":
        for path, content in dapi:
            spec = {"version": "1.1.0", "channels": [{"channel_id": "ch0", "label": "DAPI", "stain": "DAPI", "identity_source": "filename"}], "display_name": path[4:-4]}
            assert bench.client.post(f"/v1/workspaces/{bench.wid}/region-fields", headers=HEADERS, data={"specification": json.dumps(spec)},
                                     files={"ch0": ("a.tif", content, "image/tiff")}).status_code == 201
    else:
        first = chosen(bench, dapi)
    said(bench, **{"1_DAPI": "control", "2_DAPI": "treated", "3_DAPI": "treated"})
    excluded(bench, **{"2_DAPI": "bleached"})
    old = [row["id"] for row in rows(bench)]
    if before == "the same import":
        view = added(bench, first, [(path, content) for path, content in files.items() if "GFP" in path], plan=plan)
    else:
        view = chosen(bench, list(files.items()), plan=plan)
    assert [(row["display_name"], len(row["image_info"]["channels"]), row["metadata"]["condition"]) for row in rows(bench)] == [("1", 2, "control"), ("2", 2, "treated"), ("3", 2, "treated")]
    assert left_out(bench) == {"2": "bleached"} and [one["replaces"] for one in view["fields"]] == [[fid] for fid in old]
    if before == "another import":  # its files are not forgotten: they are said to be copies, and reading it again changes nothing
        now, told = [row["id"] for row in rows(bench)], bench.view(first["id"])
        first = again(bench, first)
        assert told["aside"] == first["aside"] and not told["fields"]
        assert [row["id"] for row in rows(bench)] == now and not first["fields"] and [(one["why"], one["of"]) for one in first["aside"]] == [("copy", "1"), ("copy", "2"), ("copy", "3")]


def test_a_file_and_its_set_are_one_image_in_whatever_order_they_were_chosen(bench):
    dapi, gfp = tiff(20, 20)[0], tiff(20, 20)[0]
    plan = {"fields": [{"name": "cell", "files": [{"path": f"b/cell_{word}.tif", "colour": word, "stain": word} for word in ("DAPI", "GFP")]}]}
    for title, files in (("before it", [("a/n.tif", dapi), ("b/cell_DAPI.tif", dapi), ("b/cell_GFP.tif", gfp)]), ("after it", [("b/cell_DAPI.tif", dapi), ("b/cell_GFP.tif", gfp), ("c/n.tif", dapi)])):
        bench.wid = bench.client.post("/v1/workspaces", headers=HEADERS, json={"title": title}).json()["id"]
        view = chosen(bench, files, plan=plan)
        assert [one["name"] for one in view["fields"]] == ["cell"] and [(one["why"], one["of"]) for one in view["aside"]] == [("copy", "cell")], title


@pytest.mark.parametrize("ends", ["as it should", "cancelled", "the worker is ended", "nobody hears the answer"])
def test_images_are_exchanged_in_one_step(bench, monkeypatch, ends):
    """The joined picture for its tiles, and another height for all: until the end the old ones are there, and then the new ones."""
    from cytellect_api.db import CommitUnanswered
    from test_import_rules import Killed
    view = chosen(bench, [*(joined(bench, 16, f"well1_{number}.tif") for number in (1, 2, 3)), ("s.tif", stack()[0])])
    view = added(bench, view, [joined(bench, 60, "well1_stitched.tif")])
    folder, before, during, whole = bench.store.root / "workspaces" / bench.wid / "fields", state(bench), [], worker.Pass._field
    finish, transaction, now = worker.Pass.finish, type(bench.store).transaction, []

    def field(self, found):
        whole(self, found)
        during.append(list(state(bench)))
        if ends == "cancelled" and len(during) == 2:
            with self.store.transaction() as conn:
                conn.execute(update(jobs).where(jobs.c.id == self.job["id"]).values(state="cancelled"))

    @contextlib.contextmanager
    def unanswered(self):
        with transaction(self) as conn:
            yield conn
        if now:
            now.clear()
            raise CommitUnanswered

    def finishes(self, last):
        if ends == "the worker is ended":
            raise Killed
        if ends == "nobody hears the answer":
            now.append(1)
        return finish(self, last)

    assert bench.arrange(view, use=[view["aside"][0]["id"]]).status_code == 202
    bench.change({"field_id": bench.fields()["s"]["id"], "reading": {"heights": {"mode": "plane", "first": 1}}})
    with monkeypatch.context() as patched:
        patched.setattr(worker.Pass, "_field", field)
        patched.setattr(worker.Pass, "finish", finishes)
        patched.setattr(type(bench.store), "transaction", unanswered)
        job = bench.store.claim_import()
        if ends == "the worker is ended":
            patched.setattr(worker.shutil, "rmtree", lambda *_args, **_more: None)  # nothing runs after that, no cleaning either
            with pytest.raises(Killed):
                worker.run_import(bench.store, bench.client.app.state.settings, job, reader=Here())
        else:
            worker.run_import(bench.store, bench.client.app.state.settings, job, reader=Here())
    assert during == [list(before)] * 2
    new = [("s", "Z の 2 枚目"), ("well1_stitched", None)]
    there = sorted((row["display_name"], row["axis_note"]) for row in rows(bench))
    assert there == new if ends in ("as it should", "nobody hears the answer") else state(bench) == before
    if ends == "the worker is ended":
        with bench.store.transaction() as conn:
            conn.execute(update(jobs).values(lease_until=0.0))
        cleanup(bench.store)
    # Of every image that is there its files are there, and no others; and started again, all is as it was asked for.
    again(bench, view)
    assert sorted((row["display_name"], row["axis_note"]) for row in rows(bench)) == new
    assert {path.name for path in folder.iterdir()} == {row["id"] for row in rows(bench)} and not list((bench.store.root / "runs").iterdir())
    assert all((folder / row["id"] / "ome.tif").is_file() and pixels(bench, row) for row in rows(bench))


def test_an_earlier_way_to_read_gives_the_same_image_with_what_was_said_since(bench):
    """Its ID and its outlines are its own; the group, the pixel size and the exclusion are those of today."""
    view = chosen(bench, [("a.tif", stack()[0])])
    first, = rows(bench)
    outlined(bench, "a", "r")
    bench.change({"field_id": first["id"], "reading": {"heights": {"mode": "plane", "first": 1}}})
    read(bench, view)
    second, = rows(bench)
    assert second["id"] != first["id"] and state(bench)["a"][2] == (None, None)
    said(bench, a="treated")
    assert bench.client.put(f"/v1/workspaces/{bench.wid}/region-fields/{second['id']}/calibration", headers=HEADERS, json={"pixel_size_x_um": 0.5, "pixel_size_y_um": 0.5}).status_code == 200
    with bench.store.transaction() as conn:
        conn.execute(update(workspace_selections).values(entries=[{"id": second["id"], "field_id": second["id"], "revision_id": None, "exclusion_reason": "dust"}]))
    bench.change({"field_id": second["id"], "reading": None})
    read(bench, view)
    now, = rows(bench)
    assert now["id"] == first["id"] and state(bench)["a"][1:3] == ("treated", ("r", "dust")) and now["image_info"]["calibration"]["pixel_size_x_um"] == 0.5


def test_the_work_for_an_exchange_grows_with_the_number_of_its_images_alone(bench, monkeypatch):
    """Every document of the workspace speaks of all of them: each is gone through once, there and back."""
    for name in ("PROGRESS_SECONDS", "FOUND_SECONDS", "SEEN_SECONDS"):
        monkeypatch.setattr(worker, name, 60.0)

    def most(count):
        bench.wid = bench.client.post("/v1/workspaces", headers=HEADERS, json={"title": "many"}).json()["id"]
        stacks = [io.BytesIO() for _ in range(count)]
        for out in stacks:
            tifffile.imwrite(out, RNG.integers(0, 4000, (2, 12, 12)).astype(np.uint16), imagej=True, metadata={"axes": "ZYX"})
        view = chosen(bench, [(f"day {number % 4}/s{number}.tif", out.getvalue()) for number, out in enumerate(stacks)])
        names = [row["display_name"] for row in rows(bench)]
        excluded(bench, **dict.fromkeys(names, "x"))
        documents(bench, names[::2], names[1::2], names[:2], names, names[0])
        before = state(bench)
        with locked_steps(monkeypatch) as there:
            bench.change({"field_id": before[names[0]][0], "reading": {"heights": {"mode": "plane", "first": 1}}})
            view = read(bench, view)
        assert len(rows(bench)) == count and not {row["id"] for row in rows(bench)} & {one[0] for one in before.values()}
        with locked_steps(monkeypatch) as back:
            bench.change({"field_id": rows(bench)[0]["id"], "reading": None})
            read(bench, view)
        assert state(bench) == before
        return max(there), max(back)

    few, many = most(15), most(60)
    assert all(after < 4.4 * once for once, after in zip(few, many, strict=True)), (few, many)


def test_a_way_to_read_that_was_chosen_for_one_image_goes_with_its_parts(bench):
    """And nothing is read once more for that afterwards."""
    def plan(*names):
        return {"fields": [{"name": name, "files": [{"path": f"{name}_{word}.tif", "colour": word, "stain": word} for word in ("DAPI", "GFP")]} for name in names]}

    files = [(f"{name}_{word}.tif", stack()[0]) for name in "ab" for word in ("DAPI", "GFP")]
    view = chosen(bench, files, plan=plan("a", "b"))
    bench.change({"field_id": bench.fields()["a"]["id"], "scope": "field", "reading": {"heights": {"mode": "plane", "first": 2}}})
    read(bench, view)
    whole = bench.fields()["a"]["id"]
    # Its parts are images for the first time: they are read as was chosen for it.
    view = arranged(bench, view, plan=plan("b"), change=["a"])
    before = {row["display_name"]: (row["id"], row["axis_note"]) for row in rows(bench)}
    assert {name: note for name, (_, note) in before.items()} == {"a_DAPI": "Z の 3 枚目", "a_GFP": "Z の 3 枚目", "b": "Z 4 枚の合計"}
    again(bench, view)
    assert {row["display_name"]: (row["id"], row["axis_note"]) for row in rows(bench)} == before
    # What is chosen for both of them holds for the whole; and when that is taken back, it is the one that it was.
    for word in ("DAPI", "GFP"):
        bench.change({"field_id": bench.fields()[f"a_{word}"]["id"], "scope": "field", "reading": {"heights": {"mode": "plane", "first": 0}}})
    read(bench, view)
    view = arranged(bench, view, plan=plan("a", "b"), change=("a_DAPI", "a_GFP"))
    assert bench.fields()["a"]["axis_note"] == "Z の 1 枚目"
    bench.change({"field_id": bench.fields()["a"]["id"], "scope": "field", "reading": {"heights": {"mode": "plane", "first": 2}}})
    read(bench, view)
    assert bench.fields()["a"]["id"] == whole


def test_the_end_of_a_reading_holds_the_others_only_while_it_writes(bench, monkeypatch):
    """The steps that are taken while nobody else can write do not grow with what has not changed."""
    found = []
    for count in (4, 24):
        bench.wid = bench.client.post("/v1/workspaces", headers=HEADERS, json={"title": str(count)}).json()["id"]
        view = bench.choose([(f"s{number}.tif", stack(side=12)[0]) for number in range(count)])
        with locked_steps(monkeypatch) as first:
            read(bench, view)
        bench.change({"field_id": rows(bench)[1]["id"], "scope": "field", "reading": {"heights": {"mode": "plane", "first": 1}}})
        with locked_steps(monkeypatch) as second:
            read(bench, view)
        found.append((max(first), max(second)))
    assert found[1][0] < found[0][0] + 20 and found[1][1] < found[0][1] + 20, found


def test_the_progress_goes_on_with_every_image_while_others_wait_for_the_end(bench, monkeypatch):
    view = chosen(bench, [(f"s{number}.tif", stack()[0]) for number in range(5)])
    whole, seen = worker.Pass._heard, []

    def heard(self, event):
        whole(self, event)
        if "record" in event:
            self._said = (0.0, *self._said[1:])
            self._save()
            seen.append((bench.view(view["id"])["progress"]["read"], len(rows(bench))))

    monkeypatch.setattr(worker.Pass, "_heard", heard)
    bench.change({"field_id": rows(bench)[0]["id"], "reading": {"heights": {"mode": "plane", "first": 1}}})
    view = read(bench, view)
    assert seen == [(number, 5) for number in range(1, 6)] and view["progress"] == {**view["progress"], "files": 5, "read": 5, "fields": 5}


def test_two_windows_do_not_take_back_what_the_other_one_chose(bench):
    one, two = tiff(20, 20)[0], tiff(21, 21)[0]
    view = chosen(bench, [("a.tif", one), ("a copy.tif", one), ("b.tif", two), ("b copy.tif", two)])
    first, second = (entry["id"] for entry in view["aside"])
    assert bench.arrange(view, use=[first]).status_code == 202
    late = bench.arrange(view, use=[second])  # it has not seen that yet
    assert (late.status_code, late.json()) == (409, {"detail": "import_arrangement_changed"})
    now = read(bench, view)
    assert now["version"] == view["version"] + 1 and sorted(row["display_name"] for row in rows(bench)) == ["a", "a copy", "b"]
    # Files that are added change nothing that the other window has seen of this.
    assert added(bench, now, [("c.tif", tiff(20, 20)[0])])["version"] == now["version"]
    assert bench.arrange(now, use=[first, second]).status_code == 202 and len(rows(bench)) == 4


def test_a_picture_is_known_again_when_its_file_lists_them_in_another_order(bench, monkeypatch):
    """As another version of a reader may do."""
    view = chosen(bench, [("plate.ome.tif", places(("Well A1", (20, 20)), ("Well B1", (21, 21)), ("Well C1", (22, 22))))])
    said(bench, **{"plate Well A1": "control", "plate Well B1": "treated"})
    before, whole = {name: (one[0], one[1]) for name, one in state(bench).items()}, importing.open_images

    class Turned:
        def __init__(self, *given):
            self.inner = whole(*given)

        def __enter__(self):
            opened = self.inner.__enter__()
            opened.pictures = list(reversed(opened.pictures))
            return opened

        def __exit__(self, *given):
            return self.inner.__exit__(*given)

    monkeypatch.setattr(importing, "open_images", Turned)
    monkeypatch.setattr(importing, "VERSION", importing.VERSION + 1)
    view = added(bench, view, [("more.tif", tiff(16, 16)[0])])
    assert {name: (one[0], one[1]) for name, one in state(bench).items() if name != "more"} == before
    # Read in another way, each of them is still the picture that it was.
    bench.change({"field_id": bench.fields()["plate Well B1"]["id"], "reading": {"axis": "times"}})
    read(bench, view)
    assert {name: (row["image_info"]["shape"][0], row["metadata"]["condition"]) for name, row in bench.fields().items()} == {
        "plate Well A1": (20, "control"), "plate Well B1": (21, "treated"), "plate Well C1": (22, None), "more": (16, None)}


# --- rule 3: nothing is there twice, however often it is read ---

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
        assert [row["metadata"]["condition"] for row in rows(bench)] == ["treated", None]  # rule 4: what was said of both files of the well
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

    def finish(self, last):
        before.update({row["id"]: row["image_info"] for row in rows(bench)})
        return whole(self, last)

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


@pytest.mark.parametrize("letters", [60, 87, 101, 116, 160, 250])
@pytest.mark.parametrize("order", ["the image first", "its folder first", "its folder by itself"])
def test_a_set_of_a_microscope_stays_together_in_folders_of_every_length(bench, tmp_path, letters, order):
    """The image, and then its folder, as the app asks for it: one image with both colours, and nothing more to ask for."""
    parts = olympus(tmp_path)
    main = next(name for name in parts if name.endswith(".oif"))
    folder = "Exp/2025-12-24 NPM1 knockdown siRNA no2/" + "/".join(["DAPI GFP 60x oil z-stack 0.3um step"] * 8)
    folder = folder[:letters - 1].rstrip("/ .") + "x"
    image, rest = [(f"{folder}/{main}", parts[main])], [(name if order == "its folder by itself" else f"{folder}/{name}", content) for name, content in parts.items() if name != main]
    first, second = (rest, image) if order == "its folder first" else (image, rest)
    view = added(bench, chosen(bench, first), second)
    row, = [row for row in rows(bench) if len(row["image_info"]["channels"]) == 2]
    assert [one["channel_id"] for one in row["image_info"]["channels"]] == ["dapi", "alexa594"] and len(rows(bench)) == 1 and not view["without_picture"]


# --- where the files of an import lie ---

WRITTEN, WATCHED = list[str](), list[Path]()  # what is written now, while somebody watches


def _watch(event, given):
    if WATCHED and event in ("open", "os.mkdir", "os.link", "os.symlink", "os.rename", "shutil.copyfile"):
        name = given[1] if event in ("os.link", "os.symlink", "os.rename", "shutil.copyfile") else given[0]
        if isinstance(name, (str, Path)) and (event != "open" or given[2] and given[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)):
            WRITTEN.append(str(name))


sys.addaudithook(_watch)  # (one that was added stays for as long as Python runs; it does nothing while nobody watches)

ELSEWHERE = ["../../../../x.tif", "..\\..\\..\\x.tif", "folder/../../../../../x.tif", "/x.tif", "//server/share/x.tif", "C:\\x.tif", "C:x.tif", "\\\\server\\share\\x.tif",
             "folder/C:/x.tif", "folder./x.tif", "folder/ ../../x.tif", "folder/.. /../x.tif", "CON/x.tif", "folder/x.tif:stream", "~2/../../x.tif", "x" * 300 + ".tif"]


def naming(other):
    """An OME-TIFF whose record says that its second colour lies in another file."""
    from xml.sax.saxutils import quoteattr
    record = ('<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="urn:uuid:0"><Image ID="Image:0"><Pixels ID="Pixels:0" '
              'DimensionOrder="XYCZT" Type="uint16" SizeX="12" SizeY="12" SizeC="2" SizeZ="1" SizeT="1"><Channel ID="Channel:0:0" Name="DAPI" SamplesPerPixel="1"/>'
              '<Channel ID="Channel:0:1" Name="GFP" SamplesPerPixel="1"/><TiffData FirstC="0" IFD="0" PlaneCount="1"><UUID FileName="a.ome.tif">urn:uuid:0</UUID></TiffData>'
              f'<TiffData FirstC="1" IFD="0" PlaneCount="1"><UUID FileName={quoteattr(other)}>urn:uuid:1</UUID></TiffData></Pixels></Image></OME>')
    out = io.BytesIO()
    tifffile.imwrite(out, RNG.integers(1, 4000, (12, 12)).astype(np.uint16), description=record.encode(), metadata=None)
    return out.getvalue()


@pytest.mark.parametrize("way", ["chosen", "added to an import", "named by a file", "named by a file and added", "packed in a ZIP", "packed twice", "named by a file in a ZIP"])
def test_every_file_of_an_import_lies_in_its_folder(bench, way):
    """Whatever a path says, the name of the file and what stands above it, wherever it comes from, and by the rules of each system."""
    store = bench.store.root.resolve()
    small = tiff(8, 8)[0]
    named_ = [(name, small) for name in ELSEWHERE]

    def zipped(entries):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as archive:
            for name, content in entries:
                archive.writestr(name, content)
        return out.getvalue()

    WRITTEN.clear()
    WATCHED.append(store)
    try:
        if way == "chosen":
            views = [chosen(bench, named_)]
        elif way == "added to an import":
            views = [added(bench, chosen(bench, [("a.tif", tiff(9, 9)[0])]), named_)]
        elif way == "packed in a ZIP":
            views = [chosen(bench, [("images.zip", zipped(named_))])]
        elif way == "packed twice":
            views = [chosen(bench, [("images.zip", zipped([("../inner.zip", zipped(named_))]))])]
        else:
            views = []
            for name in ("folder", *ELSEWHERE):
                there, more = [("a.ome.tif", naming(name))], [(one, small) for one in ({name} if name != "folder" else {"folder/../../../../../x.tif", "folder/x.tif"})]
                if way == "named by a file and added":
                    views.append(added(bench, chosen(bench, there), more))
                elif way == "named by a file":
                    views.append(chosen(bench, [*there, *more]))
                else:
                    views.append(chosen(bench, [("images.zip", zipped([*there, *more]))]))
    finally:
        WATCHED.clear()
    assert all(view["state"] == "done" for view in views) and rows(bench)
    homes = [store / "workspaces" / bench.wid / "imports" / view["id"][:8] for view in views] + [store / "workspaces" / bench.wid / "fields", store / "runs"]
    written = [name for name in WRITTEN if not Path(name).name.startswith("cytellect.") and "sqlite" not in Path(name).name]
    assert len(written) > len(ELSEWHERE)
    for name in written:
        place = Path(os.path.normpath(name))
        assert any(place.is_relative_to(home) or home.is_relative_to(place) for home in homes), name  # there, or a folder on the way there
        # And as Windows reads the same names: below the same folder, and each of them what it says.
        below = Path(name).relative_to(store).parts
        there = PureWindowsPath(ntpath.normpath(PureWindowsPath("D:/data").joinpath(*below)))
        assert there.parts == ("D:\\", "data", *below) and not any(set(part) & set('<>:"|?*\\') or part != part.rstrip(". ") for part in below), name


def test_texts_of_files_are_kept_in_signs_that_every_database_takes(bench, tmp_path):
    out = io.BytesIO()
    tifffile.imwrite(out, RNG.integers(0, 4000, (2, 20, 20)).astype(np.uint16), ome=True, photometric="minisblack", metadata={"axes": "CYX", "Channel": {"Name": ["DAPI", "GFP"]}})
    # Names as a computer may give them: half of a letter, and a sign that ends a text.
    body = json.dumps({"client_import_id": "00000000-0000-4000-8000-0000000000aa", "files": [{"path": "day\ud83d/a\x00.ome.tif", "bytes": len(out.getvalue())}, {"path": "b\x00.tif", "bytes": 5}],
                       "plan": {"fields": [{"name": "x", "files": [{"path": "b\x00.tif"}]}]}})
    answer = bench.client.post(f"/v1/workspaces/{bench.wid}/imports", headers={**HEADERS, "Content-Type": "application/json"}, content=body)
    assert answer.status_code == 202, answer.text
    view = answer.json()
    send(bench.client, bench.wid, view["id"], 0, out.getvalue())
    send(bench.client, bench.wid, view["id"], 1, b"II*\0x")
    view = again(bench, view)
    assert view["state"] == "done" and len(rows(bench)) == 1 and view["fields"][0]["path"] == "day\ufffd/a\ufffd.ome.tif"
    with bench.store.read() as conn:
        for table in (fields, imports):
            for row in conn.execute(select(table)).mappings():
                assert not {"\\u0000", "\\ud83d"} & {sign for sign in ("\\u0000", "\\ud83d") if sign in json.dumps(dict(row))}


# --- what shows the same: the rule decides within one reading, and what is there stays ---

def joined(bench, side, name, more=()):
    out = io.BytesIO()
    tifffile.imwrite(out, RNG.integers(0, 4000, (16, side)).astype(np.uint16), imagej=True, resolution=(2, 2), metadata={"unit": "um"})
    return (name, out.getvalue())


def test_tiles_are_used_when_their_joined_picture_cannot_be(bench, monkeypatch):
    """In one file, as LAS X saves them, and in files of their own."""
    refusing(monkeypatch, _Merged={"why": "memory"}, t_stitched={"why": "memory"})
    view = chosen(bench, [("scan.ome.tif", places(("TileScan 1 Pos1", (16, 900)), ("TileScan 1 Pos2", (16, 901)), ("TileScan 1_Merged", (16, 4200)), ("Other", (20, 20))))])
    assert sorted(one["name"] for one in view["fields"]) == ["scan Other", "scan TileScan 1 Pos1", "scan TileScan 1 Pos2"] and not view["aside"]
    assert [(one["why"], one["files"]) for one in view["without_picture"]] == [("memory", ["scan.ome.tif"])]
    view = chosen(bench, [joined(bench, 900, "t_1.tif"), joined(bench, 901, "t_2.tif"), joined(bench, 4200, "t_stitched.tif")])
    assert [one["name"] for one in view["fields"]] == ["t_1", "t_2"] and not view["aside"] and [one["files"] for one in view["without_picture"]] == [["t_stitched.tif"]]


def views(shape, *endings):
    """A picture of two colours with two heights, and what is made of it: files that only show it once more."""
    planes = RNG.integers(1, 4000, (2, 2, *shape)).astype(np.uint16)
    whole = io.BytesIO()
    tifffile.imwrite(whole, planes, imagej=True, metadata={"axes": "ZCYX"})
    colours = np.zeros((*shape, 3), dtype=np.uint8)
    colours[..., :2] = np.moveaxis(planes.max(axis=0) // 16, 0, -1)
    found = [("cell 1.tif", whole.getvalue())]
    for ending in endings:
        out = io.BytesIO()
        if ending == "MAX":
            tifffile.imwrite(out, planes.max(axis=0), imagej=True, metadata={"axes": "CYX"})
        else:
            Image.fromarray(colours if ending == "overlay" else colours[::4, ::4]).save(out, "PNG")
        found.append(("MAX_cell 1.tif" if ending == "MAX" else f"cell 1_{ending}.png", out.getvalue()))
    return found


@pytest.mark.parametrize("chosen_again", ["in another import", "as a copied folder"])
@pytest.mark.parametrize("kind", ["tiles", "tiles in one file", "views"])
def test_files_that_are_chosen_again_bring_no_new_image(bench, kind, chosen_again):
    """A copy of a joined picture stands for that, and so do its tiles, wherever they lie: also in the file itself."""
    files = {"tiles": [joined(bench, 16, "well1_1.tif"), joined(bench, 17, "well1_2.tif"), joined(bench, 40, "well1_stitched.tif")],
             "tiles in one file": [("scan.ome.tif", places(("TileScan 1", (16, 20)), ("TileScan 1", (16, 21)), ("TileScan 1_Merged", (16, 40)), ("Other", (20, 20))))],
             "views": views((40, 44), "overlay", "thumb", "MAX")}[kind]
    if chosen_again == "as a copied folder":
        view = chosen(bench, [(f"{folder}/{name}", content) for folder in ("Exp", "Exp - Copy") for name, content in files])
        own = {one["why"] for one in view["aside"] if one["path"].startswith("Exp/")}
        there = {row["id"] for row in rows(bench)}
    else:
        first = chosen(bench, files)
        own, there = {one["why"] for one in first["aside"]}, {row["id"] for row in rows(bench)}
        view = chosen(bench, files)
        for _ in range(2):
            assert {row["id"] for row in rows(bench)} == there and not view["fields"]
            view = again(bench, view)
        assert again(bench, first)["aside"] == first["aside"]
    assert len(there) == len(rows(bench)) == (2 if kind == "tiles in one file" else 1) and not view["without_picture"]
    # Of each copy it is said what it is a copy of, and of the others what they are to that.
    copies = [one["why"] for one in view["aside"] if chosen_again == "in another import" or one["path"].startswith("Exp - Copy/")]
    assert own == {"tiles": {"tiles"}, "tiles in one file": {"tiles"}, "views": {"overlay", "reduced", "projection"}}[kind] and {*copies} == own | {"copy"}


@pytest.mark.parametrize("later", [False, True])
def test_the_joined_picture_may_lie_in_the_copy_of_the_folder_alone(bench, later):
    tiles = [joined(bench, 16, f"w_{number}.tif") for number in (1, 2)]
    copied = [(f"Copy/{name}", content) for name, content in (*tiles, joined(bench, 40, "w_stitched.tif"))]
    view = chosen(bench, tiles if later else [*tiles, *copied])
    view = added(bench, view, copied) if later else again(bench, view)
    told = {one["path"]: one["why"] for one in view["aside"]}
    if later:  # what was there stays until the researcher chooses
        assert {row["display_name"] for row in rows(bench)} == {"w_1", "w_2"} and told == {"Copy/w_1.tif": "copy", "Copy/w_2.tif": "copy", "Copy/w_stitched.tif": "instead"}
        # It is used, and the copy of one tile beside it: the others leave, wherever their files lie.
        ids = {one["path"]: one["id"] for one in view["aside"]}
        view = arranged(bench, view, use=[ids["Copy/w_stitched.tif"], ids["Copy/w_1.tif"]])
        for _ in range(2):
            assert sorted(one["path"] for one in view["fields"]) == ["Copy/w_1.tif", "Copy/w_stitched.tif"] and not view["without_picture"]
            view = again(bench, view)
    else:
        assert [row["display_name"] for row in rows(bench)] == ["w_stitched"] and told == dict.fromkeys(("w_1.tif", "w_2.tif", "Copy/w_1.tif", "Copy/w_2.tif"), "tiles")


@pytest.mark.parametrize("first", ["other.tif", "w_stitched.tif"])
def test_a_joined_picture_that_was_put_together_with_another_file_is_still_a_joined_one(bench, first):
    """The two do not fit, and each stays an image. The other tiles are still in the joined picture."""
    files = [*(joined(bench, 16, f"w_{number}.tif") for number in (1, 2)), joined(bench, 20, "other.tif"), joined(bench, 40, "w_stitched.tif")]
    view = chosen(bench, files)
    assert {row["display_name"] for row in rows(bench)} == {"other", "w_stitched"}
    both = sorted(("other.tif", "w_stitched.tif"), key=lambda path: path != first)
    view = arranged(bench, view, plan={"fields": [{"name": "both", "files": [{"path": path, "colour": colour} for path, colour in zip(both, "ab", strict=True)]}]}, change=("other", "w_stitched"))
    assert len(rows(bench)) == 2 and [(one["path"], one["why"]) for one in view["aside"]] == [("w_1.tif", "tiles"), ("w_2.tif", "tiles")]


def test_a_joined_picture_of_another_import_takes_the_place_of_the_tiles_when_it_is_chosen(bench):
    """Each import says so of its files, whichever of them is read again; and when it is taken back, the tiles are the images that they were."""
    tiles = [joined(bench, 16, f"well1_{number}.tif") for number in (1, 2)]
    first = chosen(bench, tiles)
    said(bench, well1_1="control", well1_2="treated")
    excluded(bench, well1_2="bleached")
    outlined(bench, "well1_1", "r1")
    before = state(bench)
    second = chosen(bench, [*tiles, joined(bench, 40, "well1_stitched.tif")])

    def told(view):
        return {(one["path"], one["why"], one["of"], one["count"], one["used"]) for one in bench.view(view["id"])["aside"]}

    copies = {("well1_1.tif", "copy", "well1_1", 1, False), ("well1_2.tif", "copy", "well1_2", 1, False)}
    waits = {*copies, ("well1_stitched.tif", "instead", "well1_1", 2, False)}
    for _ in range(2):
        assert state(bench) == before and told(second) == waits and not told(first)
        again(bench, second)
        again(bench, first)
    # The researcher uses it.
    whole = next(one["id"] for one in second["aside"] if one["why"] == "instead")
    second = arranged(bench, second, use=[whole])
    shown = {("well1_1.tif", "tiles", "well1_stitched", 1, False), ("well1_2.tif", "tiles", "well1_stitched", 1, False)}
    for _ in range(2):
        assert list(state(bench)) == ["well1_stitched"] and told(first) == shown
        assert told(second) == {*shown, ("well1_stitched.tif", "instead", "well1_1", 2, True)}
        again(bench, first)
        again(bench, second)
    # Read in another way, it is still the only one.
    bench.change({"field_id": rows(bench)[0]["id"], "scope": "field", "reading": {"exported": "largest"}})
    read(bench, second)
    again(bench, first)
    assert list(state(bench)) == ["well1_stitched"] and told(first) == shown
    # And back.
    second = arranged(bench, second, use=[])
    for _ in range(2):
        assert state(bench) == before and {one[:3] for one in told(first)} <= {("well1_1.tif", "copy", "well1_1"), ("well1_2.tif", "copy", "well1_2")}
        assert ("well1_stitched.tif", "instead", "well1_1", 2, False) in told(second)
        again(bench, second)
        again(bench, first)


@pytest.mark.parametrize("kind", ["tiles", "views"])
def test_a_picture_that_another_import_shows_is_set_aside_also_when_it_is_chosen_alone(bench, kind):
    """The first import knows of the same bytes why they are not used. The researcher can use the picture all the same."""
    files = [joined(bench, 16, "w_1.tif"), joined(bench, 17, "w_2.tif"), joined(bench, 40, "w_stitched.tif")] if kind == "tiles" else views((40, 44), "MAX", "overlay", "thumb")
    first = chosen(bench, files)
    there, told = state(bench), {one["path"]: (one["why"], one["of"]) for one in first["aside"]}
    assert len(there) == 1 and len(told) == len(files) - 1
    for path, content in files:
        if path in told:
            view = chosen(bench, [(f"slides/{path}", content)])
            for _ in range(2):
                assert state(bench) == there and [(one["why"], one["of"], one["count"]) for one in view["aside"]] == [(*told[path], 1)]
                again(bench, first)
                view = again(bench, view)
    why = view["aside"][0]["why"]
    view = arranged(bench, view, use=[view["aside"][0]["id"]])
    assert len(rows(bench)) == 2 and state(bench).items() >= there.items()
    assert [(one["why"], one["used"]) for one in view["aside"]] == [(why, True)]
    view = arranged(bench, view, use=[])
    assert state(bench) == there and [one["used"] for one in view["aside"]] == [False]


def test_a_joined_picture_that_waits_in_another_import_waits_also_when_it_is_chosen_alone(bench):
    """Used there, it takes the place of the tiles, and both imports say so."""
    tiles, whole = [joined(bench, 16, f"w_{number}.tif") for number in (1, 2)], joined(bench, 40, "w_stitched.tif")
    first = added(bench, chosen(bench, tiles), [whole])
    there = state(bench)
    second = chosen(bench, [(f"slides/{whole[0]}", whole[1])])
    assert state(bench) == there and there.keys() == {"w_1", "w_2"} and [(one["why"], one["count"]) for one in second["aside"]] == [("instead", 2)]
    second = arranged(bench, second, use=[second["aside"][0]["id"]])
    for _ in range(2):
        assert [*state(bench)] == ["w_stitched"]
        assert {(one["path"], one["why"], one["of"]) for one in bench.view(first["id"])["aside"]} == {
            ("w_1.tif", "tiles", "w_stitched"), ("w_2.tif", "tiles", "w_stitched"), ("w_stitched.tif", "copy", "w_stitched")}
        again(bench, first)
        second = again(bench, second)
    # The tiles lie in the first import, and can be used there.
    first = bench.view(first["id"])
    arranged(bench, first, use=[one["id"] for one in first["aside"] if one["why"] == "tiles"])
    now = state(bench)
    assert now.keys() == {"w_1", "w_2", "w_stitched"} and {name: now[name] for name in there} == there


def test_an_image_stays_what_it_was_made_of_when_a_plan_names_it_with_a_file_that_does_not_fit(bench):
    """Alone it is a stack of one colour, and was read as was chosen for those. With the plan it would be one of two colours, of which
    one is missing: nobody has asked for that, neither now nor when it is read in another way."""
    view = chosen(bench, [("a.tif", stack()[0]), ("b.tif", stack(side=26)[0])])
    bench.change({"field_id": bench.fields()["a"]["id"], "scope": "form", "reading": {"heights": {"mode": "plane", "first": 1}}})
    view, plan = read(bench, view), {"fields": [{"name": "both", "files": [{"path": "a.tif", "colour": "w0"}, {"path": "late.tif", "colour": "w1"}]}]}
    before = state(bench)
    view = added(bench, view, [("late.tif", stack(side=30)[0])], plan=plan)
    now = state(bench)
    assert now.keys() == {"a", "b", "late"} and {name: now[name] for name in before} == before
    made = bench.fields()["a"]["image_info"]["reading"]
    assert made["other_size"] == ["late.tif"]  # what was found out by the plan is said also when the import is started again
    view = again(bench, view)
    assert state(bench) == now and bench.fields()["a"]["image_info"]["reading"] == made
    bench.change({"field_id": bench.fields()["a"]["id"], "scope": "form", "reading": None})
    view = read(bench, view)
    reading = bench.fields()["a"]["image_info"]["reading"]
    assert (reading["form"], reading["heights"]["mode"], reading.get("not_read")) == (made["form"], "projection", None) and len(reading["colours"]) == 1
    assert reading["other_size"] == ["late.tif"] and not view["without_picture"]


def test_a_file_that_gave_nothing_alone_is_looked_at_again_when_others_of_its_folder_come(bench, tmp_path):
    """Each file of the set names both. The first one is cut off: alone it gives nothing, beside the other one it says what belongs to it."""
    ome_set(tmp_path, {"s_C0.ome.tif": (0, 0), "s_C1.ome.tif": (0, 1)}, 1, ["DAPI", "GFP"])
    whole, other = ((tmp_path / f"s_C{number}.ome.tif").read_bytes() for number in range(2))
    cut = whole[:len(whole) // 2]
    view = chosen(bench, [("Day/s_C0.ome.tif", cut)])
    assert not rows(bench) and len(view["without_picture"]) == 1
    view = added(bench, view, [("Day/s_C1.ome.tif", other)])
    step_by_step = {row["display_name"]: (row["image_info"]["reading"]["sources"], pixels(bench, row)) for row in rows(bench)}
    bench.wid = bench.client.post("/v1/workspaces", headers=HEADERS, json={"title": "at once"}).json()["id"]
    chosen(bench, [("Day/s_C0.ome.tif", cut), ("Day/s_C1.ome.tif", other)])
    assert step_by_step and step_by_step == {row["display_name"]: (row["image_info"]["reading"]["sources"], pixels(bench, row)) for row in rows(bench)}


@pytest.mark.parametrize("step", ["all are read in another way", "a tile gets another colour"])
def test_a_joined_picture_waits_also_when_its_tiles_get_new_images(bench, step):
    """What takes the place of an image that was there is no newer than that."""
    tiles = [joined(bench, 16, f"w_{number}.tif") for number in (1, 2)]
    view = added(bench, chosen(bench, tiles), [joined(bench, 40, "w_stitched.tif")])
    if step == "all are read in another way":
        bench.change({"field_id": rows(bench)[0]["id"], "scope": "form", "reading": {"axis": "colours"}})
        view = read(bench, view)
    else:
        plan = {"fields": [{"name": "w_1", "files": [{"path": "w_1.tif", "colour": "DAPI"}, {"path": "w_1_GFP.tif", "colour": "GFP"}]}]}
        view = added(bench, view, [joined(bench, 16, "w_1_GFP.tif")], plan=plan)
    for _ in range(2):
        assert sorted(row["display_name"] for row in rows(bench)) == ["w_1", "w_2"] and [(one["path"], one["why"]) for one in view["aside"]] == [("w_stitched.tif", "instead")]
        view = again(bench, view)


def test_a_tile_stays_aside_when_a_plan_says_something_else_of_its_name(bench):
    """It is to be one of two colours, and the file of the other one gives no picture."""
    view = chosen(bench, [joined(bench, 16, "w_1.tif"), joined(bench, 17, "w_2.tif"), joined(bench, 40, "w_stitched.tif"), ("x.tif", b"II*\0x")])
    before = state(bench)
    view = arranged(bench, view, plan={"fields": [{"name": "x0", "files": [{"path": "x.tif", "colour": "a"}, {"path": "w_1.tif", "colour": "b"}]}]})
    assert state(bench) == before and before.keys() == {"w_stitched"}
    assert {(one["path"], one["why"]) for one in view["aside"]} == {("w_1.tif", "tiles"), ("w_2.tif", "tiles")} and [one["files"] for one in view["without_picture"]] == [["x.tif"]]


def test_a_tile_that_is_used_beside_its_joined_picture_stays_when_that_is_read_in_another_way(bench):
    def stacked(side):
        out = io.BytesIO()
        tifffile.imwrite(out, RNG.integers(0, 4000, (3, 16, side)).astype(np.uint16), imagej=True, metadata={"axes": "ZYX"})
        return out.getvalue()

    view = chosen(bench, [("w_1.tif", stacked(16)), ("w_2.tif", stacked(17)), ("w_stitched.tif", stacked(40))])
    tile = next(one["id"] for one in view["aside"] if one["path"] == "w_1.tif")
    view = arranged(bench, view, use=[tile])
    there = {row["display_name"]: row["id"] for row in rows(bench)}
    assert there.keys() == {"w_1", "w_stitched"}
    bench.change({"field_id": there["w_stitched"], "scope": "field", "reading": {"heights": {"mode": "plane", "first": 1}}})
    view = read(bench, view)
    now = {row["display_name"]: row["id"] for row in rows(bench)}
    assert now.keys() == there.keys() and now["w_1"] == there["w_1"] and now["w_stitched"] != there["w_stitched"] and replaced(bench) == ["w_stitched"]


def test_images_that_were_taken_apart_stay_apart_when_another_import_of_their_files_is_read(bench):
    """The other import holds the same files as one image, and set it aside as a copy. That it is one no more is what the researcher chose."""
    files = [(f"a_{word}.tif", tiff(20, 20)[0]) for word in ("DAPI", "GFP")]
    plan = {"fields": [{"name": "a", "files": [{"path": path, "colour": path[2:-4], "stain": path[2:-4]} for path, _ in files]}]}
    first, second = chosen(bench, files, plan=plan), chosen(bench, files, plan=plan)
    assert [one["why"] for one in second["aside"]] == ["copy"]
    first = arranged(bench, first, plan={"fields": []}, change=["a"])
    before = {row["display_name"]: row["id"] for row in rows(bench)}
    assert before.keys() == {"a_DAPI", "a_GFP"}
    for _ in range(2):
        second = again(bench, second)
        assert {row["display_name"]: row["id"] for row in rows(bench)} == before and [(one["why"], one["count"], one["used"]) for one in second["aside"]] == [("instead", 2, False)]
    # It can be used all the same, and then both of them leave.
    second = arranged(bench, second, use=[second["aside"][0]["id"]])
    for view in (first, second, first):
        assert [(row["display_name"], len(row["image_info"]["channels"])) for row in rows(bench)] == [("a", 2)]
        again(bench, view)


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
    """Rule 7. Stitching by registration gives a slightly different size for each well."""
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
    view = arranged(bench, view, plan=unsure(("WT", counted, one_stain(0, 1)), ("KO", counted, one_stain(2, 3)), sure=True)[1], change=("WT_c1", "WT_c2", "KO_c1", "KO_c2"))
    assert [(row["display_name"], len(row["image_info"]["channels"]), row["image_info"]["reading"].get("how")) for row in rows(bench)] == [("WT", 2, None), ("KO", 2, None)]


def test_what_neither_names_nor_pixels_tell_stays_apart_and_is_said(bench):
    """Single nuclei in the middle of small pictures (BBBC039): they agree where they lie on each other, whichever cells they are."""
    plane, counted, contents = tifffile.imread(min((PUBLIC / "bbbc039/image").glob("*.tif"))), ("c1", "c2"), []
    for down, across in ((350, 427), (324, 472), (399, 146), (272, 371)):
        tifffile.imwrite(out := io.BytesIO(), plane[down - 32:down + 32, across - 32:across + 32], metadata=None)
        contents.append(out.getvalue())
    pairs = ("WT", counted, contents[:2]), ("KO", counted, contents[2:])
    files, plan = unsure(*pairs)
    view = chosen(bench, files, plan=plan)
    told = "名前でも画素でも、同じ場所の別の色か、別の場所の画像かが決まらないため、別々の画像にした"
    apart = [(name, [("c1", None)], "undecided", True) for name in ("WT_c1", "WT_c2", "KO_c1", "KO_c2")]
    def seen():
        return [(row["display_name"], [(one["channel_id"], one["stain"]) for one in row["image_info"]["channels"]], row["image_info"]["reading"].get("how"), told in row["reading_lines"])
                for row in rows(bench)]
    assert seen() == apart
    again(bench, view)
    assert seen() == apart
    arranged(bench, view, plan=unsure(*pairs, sure=True)[1], change=("WT_c1", "WT_c2", "KO_c1", "KO_c2"))
    assert [(name, len(colours), how) for name, colours, how, _ in seen()] == [("WT", 2, None), ("KO", 2, None)]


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
    added(bench, view, day2, plan={"fields": plan1["fields"] + plan2["fields"]})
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


# --- rule 4: what was decided belongs to a picture ---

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
    bench.arrange(view, use=[])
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
    whole, = rows(bench)
    view = arranged(bench, view, plan={"fields": []}, change=("a",))
    assert {row["display_name"]: row["metadata"]["condition"] for row in rows(bench)} == {"a_1": "Drug", "a_2": "Drug"} and left_out(bench) == {"a_1": "bleached", "a_2": "bleached"}
    said(bench, a_2="control")
    view = arranged(bench, view, plan=plan, change=("a_1", "a_2"))
    row, = rows(bench)  # the same image again, and what was said of its parts meanwhile counts
    assert row["id"] == whole["id"] and row["metadata"]["condition"] is None and left_out(bench) == {"a": "bleached"}


# --- rule 5: one broken thing costs that thing alone ---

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


# --- rule 6: a colour is called what is recorded for it ---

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


# --- rule 8: a colour picture loses nothing by itself ---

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


@pytest.mark.parametrize("name", ["day 1 cells.tif", "day 2 merged.tif"])
def test_a_damaged_picture_costs_no_other_one_of_its_file(bench, name):
    """Whatever the file is called: in one that is called an overlay the colours of each picture are looked at first."""
    out = io.BytesIO()
    with tifffile.TiffWriter(out) as tif:
        for side in (40, 41, 42):
            tif.write(RNG.integers(0, 255, (side, side, 3)).astype(np.uint8), photometric="rgb", compression="zlib", metadata=None)
    content = bytearray(out.getvalue())
    with tifffile.TiffFile(io.BytesIO(bytes(content))) as tif:
        start = tif.pages[1].dataoffsets[0]
    content[start:start + 60] = b"\xff" * 60
    view = chosen(bench, [(name, bytes(content))])
    assert [one["name"] for one in view["fields"]] == [f"{name[:-4]} 1", f"{name[:-4]} 3"] and [(one["why"], one["files"]) for one in view["without_picture"]] == [("damaged", [f"{name} / 2"])]


def test_what_was_said_of_one_of_two_images_does_not_hold_for_the_one_that_both_become(bench):
    """Roles of colours, links and settings: said of both, they hold; said of one, nobody has said it of the other."""
    for both in (False, True):
        bench.wid = bench.client.post("/v1/workspaces", headers=HEADERS, json={"title": str(both)}).json()["id"]
        view = chosen(bench, [(f"a_{number}.tif", tiff(20, 20)[0]) for number in (1, 2)] + [("b.tif", tiff(20, 20)[0])])
        some = ("a_1", "a_2") if both else ("a_1",)
        documents(bench, some, (), ("a_1", "b"), some, "b")
        if both:
            with bench.store.transaction() as conn:
                there = bench.fields()
                conn.execute(update(workspace_field_links).values(entries=[
                    {"field_id": there[name]["id"], "kind": "reference", "reference_for_field_id": there["b"]["id"], "previous_exclusion": None} for name in some]))
        # They are put together as two heights of one colour, so that the role could hold.
        arranged(bench, view, plan={"fields": [{"name": "a", "files": [{"path": f"a_{number}.tif", "z": number} for number in (1, 2)]}]}, change=("a_1", "a_2"))
        now = state(bench)
        assert (now["a"][3], bool(now["a"][5]), now["a"][6]) == (both, both, both) and now["b"][7] == {"c1": "area"}


# --- rule 10: nothing in an import ends the worker or an analysis ---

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
    old, asked = [row["id"] for row in rows(bench)], f"/v1/workspaces/{bench.wid}/runs/{run}"
    known = bench.client.get(asked).json()["sequence"]
    bench.change({"field_id": old[0], "reading": {"heights": {"mode": "plane", "first": 1}}})
    view = read(bench, view)
    new = [row["id"] for row in rows(bench)]
    assert not set(old) & set(new)
    advance_workspace_runs(bench.store, bench.client.app.state.settings)
    assert [step["field_id"] for step in steps(bench, run)] == new and {step["state"] for step in steps(bench, run)} == {"queued", "pending"}
    # A window that follows the run gets all steps, as at its first reading, and then again only what changes.
    renewed = bench.client.get(asked, params={"since": known}).json()
    assert [step["field_id"] for step in renewed["steps"]] == new and "sequence" not in renewed
    known = bench.client.get(asked).json()["sequence"]
    assert "sequence" in (later := bench.client.get(asked, params={"since": known}).json()) and {step["state"] for step in later["steps"]} <= {"queued"}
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


def test_a_step_whose_image_is_not_there_says_so_and_the_worker_goes_on(bench):
    """However that came: here its row is gone, and nothing has told the analysis."""
    chosen(bench, [(f"s{number}.tif", tiff(20, 20)[0]) for number in range(12)])
    run = started(bench)
    waiting = next(step["field_id"] for step in steps(bench, run) if step["state"] == "pending")
    with bench.store.transaction() as conn:
        conn.execute(delete(fields).where(fields.c.id == waiting))
        conn.execute(update(jobs).where(jobs.c.kind == "analysis").values(state="succeeded"))
        conn.execute(update(revisions).values(state="succeeded"))
    advance_workspace_runs(bench.store, bench.client.app.state.settings)
    found = {step["field_id"]: (step["state"], step["error"]) for step in steps(bench, run)}
    assert found[waiting][0] == "failed" and [name for name, (_, error) in found.items() if error == "analysis_run_image_gone"] == [waiting]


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


@pytest.mark.parametrize("name", ["channel_gate", "gfp"])
def test_a_threshold_that_was_typed_in_stays_only_while_the_values_can_be_compared(bench, name):
    """From one plane to another one it stays. From the sum of planes to one plane it is found automatically, and the settings say why
    until the researcher types another one."""
    view = chosen(bench, [("a.tif", stack()[0]), ("b.tif", stack()[0])])
    path = f"/v1/workspaces/{bench.wid}/analysis-spec"
    gate = {"channel_gate": {"version": "1.0.0", "gate_protocol": "channel-gate/1.0.0", "channel_id": "c1", "reference_sha256": "0" * 64},
            "gfp": {"version": "1.1.0", "gate_protocol": "gfp-gate/3.0.0", "gfp_channel_id": "c1"}}[name] | {"method": "manual", "threshold": 1500.0, "keep": "positive"}

    def typed(version):
        spec = {"channel_assignment_version": 0, "selection": {name: gate}, "threshold_reset": "values_not_comparable"}
        answer = bench.client.put(path, headers=HEADERS, json={"version": version, "spec": spec}).json()
        assert "threshold_reset" not in answer["spec"] and "threshold_note" not in answer

    def in_way(view, *names, **heights):
        for one in names:
            bench.change({"field_id": bench.fields()[one]["id"], "scope": "field", "reading": {"heights": heights} if heights else None})
        view, saved = read(bench, view), bench.client.get(path).json()
        assert name == "gfp" or (saved["spec"]["selection"][name]["reference_sha256"] is None) == (saved["spec"]["selection"][name]["method"] != "manual")
        return view, (saved["spec"]["selection"][name]["method"], saved["spec"]["selection"][name]["threshold"]), saved.get("threshold_note"), saved["version"]

    typed(0)
    view, now, note, version = in_way(view, "a", mode="plane", first=1)
    assert now == ("batch_otsu", None) and note == "画像の読み方が変わって明るさを比べられないため、入力したしきい値を自動に戻しました。"
    typed(version)
    view, now, note, version = in_way(view, "a", mode="plane", first=2)
    assert now == ("manual", 1500.0) and note is None
    view, now, note, version = in_way(view, "b", first=0, last=2)
    assert now == ("batch_otsu", None) and note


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

    def finish(self, last):
        if fails == "the end of an import" and not failed:
            failed.append(time.monotonic())
        return whole(self, last)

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


# --- rule 11: the older routes stay as they are ---

def test_a_recorded_pixel_size_of_one_micrometre_is_one(tmp_path):
    plane = RNG.integers(0, 4000, (64, 64)).astype(np.uint16)
    tifffile.imwrite(tmp_path / "o.ome.tif", plane, ome=True, metadata={"axes": "YX", "PhysicalSizeX": 1.0, "PhysicalSizeXUnit": "um", "PhysicalSizeY": 1.0, "PhysicalSizeYUnit": "um"})
    tifffile.imwrite(tmp_path / "i.tif", plane, imagej=True, resolution=(1, 1), metadata={"unit": "um"})
    for name in ("o.ome.tif", "i.tif"):
        assert recorded_pixel_size(tmp_path / name)["pixel_size_x_um"] == 1.0


def test_an_import_doubts_a_size_of_one_micrometre_in_an_ome_record(bench):
    """Bio-Formats writes 1 for an image without a size, for its steps in Z, too. What ImageJ says in its own words is taken."""
    def ome(size, step):
        tifffile.imwrite(into := io.BytesIO(), RNG.integers(0, 4000, (3, 20, 24)).astype(np.uint16), ome=True, metadata={
            "axes": "ZYX", **{f"PhysicalSize{axis}": value for axis, value in (("X", size), ("Y", size), ("Z", step))}, **{f"PhysicalSize{axis}Unit": "um" for axis in "XYZ"}})
        return into.getvalue()
    tifffile.imwrite(own := io.BytesIO(), RNG.integers(0, 4000, (20, 24)).astype(np.uint16), imagej=True, resolution=(1, 1), metadata={"unit": "um"})
    chosen(bench, [("unset.ome.tif", ome(1.0, 1.0)), ("only steps.ome.tif", ome(1.0, .5)), ("set.ome.tif", ome(.25, 1.0)), ("own words.tif", own.getvalue())])
    found = {row["display_name"]: ((row["image_info"]["calibration"] or {}).get("pixel_size_x_um"), (row["image_info"]["reading"].get("heights") or {}).get("step_um")) for row in rows(bench)}
    assert found == {"unset": (None, None), "only steps": (None, .5), "set": (.25, 1.0), "own words": (1.0, None)}


# --- what stays behind ---

def test_heights_that_were_only_tried_leave_no_copy(bench):
    view = chosen(bench, [("a.tif", stack()[0])])
    folder = bench.store.root / "workspaces" / bench.wid / "fields"
    for height in (0, 1, 2, 1):
        bench.change({"field_id": rows(bench)[0]["id"], "reading": {"heights": {"mode": "plane", "first": height}}})
        read(bench, view)
        assert [path.name for path in folder.iterdir()] == [rows(bench)[0]["id"]]
    with bench.store.read() as conn:
        # Which one took the place of which is still known. The second height was wanted twice: it is one image.
        assert len(conn.execute(select(replaced_fields.c.id)).all()) == 3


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


# --- a set and a copy of one of its files (rule 3) ---

@pytest.mark.parametrize(("kind", "folder"), [("heights", "other/"), ("colours", "")])
@pytest.mark.parametrize("change", ["all", "the set", "the copy", "none"])
@pytest.mark.parametrize("copy_first", [False, True])
@pytest.mark.parametrize("read_before", [False, True])
def test_a_set_that_is_completed_takes_the_place_of_a_copy(bench, kind, folder, change, copy_first, read_before):
    """The file that was missing comes after a copy of it had become an image. Whichever of the two is arranged anew, in whatever order
    the files were chosen, its plane is there once."""
    files = [(f"s_{number}.tif", tiff(12, 12)[0]) for number in (1, 2, 3)]
    copy = (f"{folder}copy of s_1.tif", files[0][1])
    plan = {"fields": [{"name": "s", "files": [{"path": path, **({"z": number} if kind == "heights" else {"colour": word, "stain": word})}
                                               for number, ((path, _), word) in enumerate(zip(files, ("DAPI", "GFP", "CD8"), strict=True))]}]}
    view = chosen(bench, [copy, *files[1:]] if copy_first else [*files[1:], copy], plan=plan)
    assert set(bench.fields()) == {"s", "copy of s_1"}
    said(bench, **{name: "treated" for name in bench.fields()})
    if read_before:
        view = added(bench, view, files[:1])
    ids = {name: row["id"] for name, row in bench.fields().items()}
    named = {"all": [*ids.values()], "the set": [ids["s"]], "the copy": [ids["copy of s_1"]], "none": []}[change]
    if not read_before:
        bench.client.post(f"/v1/workspaces/{bench.wid}/imports/{view['id']}/files", headers=HEADERS, json={"files": [{"path": files[0][0], "bytes": len(files[0][1])}]})
        send(bench.client, bench.wid, view["id"], 3, files[0][1])
    assert bench.arrange(bench.view(view["id"]), plan=plan, change=named).status_code == 202
    view = again(bench, view)
    for _ in range(2):
        there = bench.fields()
        planes = [one for row in there.values() for one in pixels(bench, row)]
        assert len(planes) == len(set(planes))
        if change in ("all", "the set"):  # else the images that are there stay as they are
            assert set(there) == {"s"} and there["s"]["metadata"]["condition"] == "treated" and [one["why"] for one in view["aside"]] == ["copy"]
            info = there["s"]["image_info"]
            assert (info["reading"]["heights"] or {}).get("count") == 3 if kind == "heights" else len(info["channels"]) == 3
        view = again(bench, view)
    view = arranged(bench, view, change=[*bench.fields()], plan=plan)
    assert set(bench.fields()) == {"s"} and not view["without_picture"]


def test_a_joined_picture_that_is_arranged_as_it_was_stays_and_its_tiles_do_not_come_beside_it(bench):
    """Two tiles were put together as heights by mistake, beside the picture that was joined from them. All are named, and the tiles
    are taken apart: now they are tiles of it."""
    files = [(f"t_{number}.tif", tiff(12, side)[0]) for number, side in ((1, 14), (2, 14))] + [("t_stitched.tif", tiff(12, 40)[0])]
    view = chosen(bench, files, plan={"fields": [{"name": "t", "files": [{"path": files[z][0], "z": z} for z in (0, 1)]}]})
    before = {name: row["id"] for name, row in bench.fields().items()}
    assert set(before) == {"t", "t_stitched"}
    view = arranged(bench, view, change=[*before], plan={"fields": []})
    for _ in range(2):
        assert {name: row["id"] for name, row in bench.fields().items()} == {"t_stitched": before["t_stitched"]}
        assert sorted((one["path"], one["why"]) for one in view["aside"]) == [("t_1.tif", "tiles"), ("t_2.tif", "tiles")]
        view = again(bench, view)
