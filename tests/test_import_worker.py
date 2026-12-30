"""An import from the choice of its files to its fields: through the routes, the queue, the reading process and the database. The
planes made here are synthetic (合成), numbers drawn at random; the files of the makers are real ones (fixtures/public/formats)."""
import io
import json
import threading
import time
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile
from cytellect_analysis.region_contracts import RegionImageInfo
from cytellect_api.db import (
    fields,
    imports,
    jobs,
    replaced_fields,
    revisions,
    workspace_analysis_specs,
    workspace_channel_assignments,
    workspace_field_links,
    workspace_selections,
)
from cytellect_worker import imports as worker
from cytellect_worker.main import process_one
from sqlalchemy import select, update
from test_api_worker import HEADERS
from test_importing import NAMELESS, ome_set
from test_imports import CLIENT_ID, FORMATS, announce, lab, send  # noqa: F401 (lab is a fixture)

RNG = np.random.default_rng(20261225)


@pytest.fixture(autouse=True)
def without_the_general_reader(monkeypatch):
    monkeypatch.delenv("CYTELLECT_FIJI_EXECUTABLE", raising=False)


def tiff(*shape, **more):
    out = io.BytesIO()
    plane = RNG.integers(0, 4000, shape).astype(np.uint16)
    tifffile.imwrite(out, plane, **({"metadata": None} | more))
    return out.getvalue(), plane


def stack(heights=4, side=20, colours=1):
    return tiff(heights, *((colours,) if colours > 1 else ()), side, side, imagej=True, metadata={"axes": "ZCYX" if colours > 1 else "ZYX", "spacing": 0.5, "unit": "um"})


class Lab:
    keeps = False  # the files of images that are gone and on which nothing was measured

    def __init__(self, client, store, wid):
        self.client, self.store, self.wid, self.number = client, store, wid, 0

    def choose(self, files, **more):
        """Announce the files, send them and start: the import as the screen sees it then."""
        self.number += 1
        view = announce(self.client, self.wid, files, f"{CLIENT_ID[:-2]}{self.number:02}", **more)
        assert view.status_code == 202, view.text
        for number, (_, content) in enumerate(files):
            if content:
                assert send(self.client, self.wid, view.json()["id"], number, content).status_code == 200
        return self.start(view.json()["id"])

    def start(self, iid):
        return self.client.post(f"/v1/workspaces/{self.wid}/imports/{iid}/start", headers=HEADERS).json()

    def view(self, iid):
        answer = self.client.get(f"/v1/workspaces/{self.wid}/imports/{iid}")
        assert answer.status_code == 200, answer.text
        return answer.json()

    def read(self, iid):
        assert process_one(self.store, self.client.app.state.settings)
        return self.view(iid)

    def fields(self):
        answer = self.client.get(f"/v1/workspaces/{self.wid}/region-fields")
        assert answer.status_code == 200, answer.text
        return {row["display_name"]: row for row in answer.json()}

    def change(self, body):
        return self.client.put(f"/v1/workspaces/{self.wid}/reading", headers=HEADERS, json=body)

    def arrange(self, view, **more):
        """Put files together or apart, or use pictures, as a window does that has this view."""
        return self.client.put(f"/v1/workspaces/{self.wid}/imports/{view['id']}/arrangement", headers=HEADERS, json={"version": view["version"], **more})

    def array(self, row, name):
        return np.load(self.store.root / "workspaces" / self.wid / "fields" / row["id"] / name)


@pytest.fixture
def bench(lab, monkeypatch):  # noqa: F811
    monkeypatch.setattr(worker, "RESERVE_BYTES", 0)
    return Lab(*lab)


def test_whatever_is_chosen_becomes_fields_and_the_rest_says_why(bench):
    whole, planes = stack(colours=3)
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as out:
        out.writestr("day 1/b.tif", tiff(16, 16)[0])
    files = [("spleen.oib", (FORMATS / "spleen.oib").read_bytes()), ("Z/stack.tif", whole), ("more.zip", packed.getvalue()), ("notes.txt", b"a day"),
             ("empty.nd2", b""), ("Image1.oif", b"\xff\xfe[\0")]
    view = bench.choose(files)
    assert (view["state"], view["progress"]["fields"]) == ("queued", 0)
    view = bench.read(view["id"])
    assert (view["state"], view["problem"], view["progress"]) == ("done", None, {"files": 6, "bytes": sum(len(content) for _, content in files), "read": 6, "fields": 3, "now": None})
    assert [(one["name"], one["path"]) for one in view["fields"]] == [("spleen", "spleen.oib"), ("stack", "Z/stack.tif"), ("b", "more.zip/day 1/b.tif")]
    assert [(one["why"], one["files"], one["needs"]) for one in view["without_picture"]] == [
        ("companions_missing", ["Image1.oif"], ["Image1.oif.files"]), ("empty", ["empty.nd2"], []), ("not_an_image", ["notes.txt"], [])]
    assert view["without_picture"][0]["next"] == "「Image1.oif.files」を選んで足す。"
    rows = bench.fields()
    assert set(rows) == {"spleen", "stack", "b"} and rows["stack"]["reading_lines"] == ["Z 4 枚（間隔 0.5 µm）：明るさは合計、輪郭は最大値"] and rows["b"]["reading_lines"] == [NAMELESS]
    assert rows["stack"]["axis_note"] == "Z 4 枚の合計" and rows["spleen"]["axis_note"] is None
    assert np.array_equal(bench.array(rows["stack"], "channel-c2.npy"), planes[:, 1].sum(axis=0))
    # Both planes can be looked at, and the files are kept as they were chosen.
    pictures = {plane: bench.client.get(f"/v1/region-fields/{rows['stack']['id']}/preview?channel_id=c1&plane={plane}") for plane in ("measured", "outline")}
    assert {answer.status_code for answer in pictures.values()} == {200} and pictures["measured"].content != pictures["outline"].content
    kept = bench.store.root / "workspaces" / bench.wid / "imports" / view["id"][:8] / "files"
    assert (kept / "Z" / "stack.tif").read_bytes() == whole
    assert not list((bench.store.root / "runs").iterdir())  # nothing is left behind
    assert [one["bytes"] for one in bench.client.get("/v1/workspaces").json()] == [view["progress"]["bytes"]]


def test_a_folder_that_belongs_to_a_file_is_added_and_the_rest_is_not_read_again(bench):
    view = bench.read(bench.choose([("Exp/Image1.oif", b"\xff\xfe[\0"), ("a.tif", tiff(12, 12)[0])])["id"])
    assert [one["needs"] for one in view["without_picture"]] == [["Image1.oif.files"]]
    before = bench.fields()["a"]["id"]
    more = [("Exp/Image1.oif.files/s_C001.tif", tiff(12, 12)[0]), ("late.tif", tiff(12, 12)[0])]
    answer = bench.client.post(f"/v1/workspaces/{bench.wid}/imports/{view['id']}/files", headers=HEADERS, json={
        "files": [{"path": path, "bytes": len(content)} for path, content in more]}).json()
    assert bench.view(view["id"])["state"] == "receiving"
    for one, (_, content) in zip(answer, more, strict=True):
        send(bench.client, bench.wid, view["id"], one["number"], content)
    bench.start(view["id"])
    view = bench.read(view["id"])
    # The folder is there now. What it holds is no recording of the microscope; the general reader, which would say so, is not here.
    assert [one["why"] for one in view["without_picture"]] == ["reader_missing"] and bench.fields()["a"]["id"] == before and "late" in bench.fields()


def test_the_other_places_of_a_set_can_follow(bench, tmp_path):
    """Each file of the set names all of them. The first was chosen alone; the second is added to the same import."""
    planes = ome_set(tmp_path, {"s_p0.ome.tif": (0, 0), "s_p1.ome.tif": (1, 0)}, 2, ["DAPI"])
    contents = [(tmp_path / f"s_p{number}.ome.tif").read_bytes() for number in range(2)]
    view = bench.read(bench.choose([("s_p0.ome.tif", contents[0])])["id"])
    first, = bench.fields().values()
    assert not first["reading_lines"] and not view["without_picture"]
    answer = bench.client.post(f"/v1/workspaces/{bench.wid}/imports/{view['id']}/files", headers=HEADERS, json={
        "files": [{"path": "s_p1.ome.tif", "bytes": len(contents[1])}]}).json()
    send(bench.client, bench.wid, view["id"], answer[0]["number"], contents[1])
    bench.start(view["id"])
    assert bench.read(view["id"])["progress"]["read"] == 2
    rows = list(bench.fields().values())
    assert [row["id"] for row in rows][0] == first["id"] and len(rows) == 2
    assert np.array_equal(bench.array(rows[1], "channel-dapi.npy"), planes[1, 0])


def test_the_files_of_a_set_in_a_zip_find_each_other(bench, tmp_path):
    ome_set(tmp_path, {"f_C0.ome.tif": (0, 0), "f_C1.ome.tif": (0, 1)}, 1, ["DAPI", "GFP"])
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as out:
        for name in ("f_C0.ome.tif", "f_C1.ome.tif"):
            out.write(tmp_path / name, f"day 1/{name}")
    view = bench.read(bench.choose([("images.zip", packed.getvalue())])["id"])
    field, = bench.fields().values()
    assert [channel["channel_id"] for channel in field["image_info"]["channels"]] == ["dapi", "gfp"] and not view["without_picture"]


def test_another_way_to_read_takes_the_place_of_the_fields_and_keeps_what_was_said_about_them(bench):
    contents = [stack(), stack(), tiff(20, 20)]
    view = bench.read(bench.choose([(f"{name}.tif", content) for name, (content, _) in zip(("one", "two", "flat"), contents, strict=True)])["id"])
    old = bench.fields()
    with bench.store.transaction() as conn:
        # What a researcher decided before: groups, an exclusion, a role, a link and the settings.
        conn.execute(update(fields).where(fields.c.id == old["one"]["id"]).values(metadata={**old["one"]["metadata"], "condition": "DMSO"}))
        conn.execute(workspace_selections.insert().values(workspace_id=bench.wid, version=4, entries=[
            {"id": old["one"]["id"], "field_id": old["one"]["id"], "revision_id": "r", "exclusion_reason": None},
            {"id": old["two"]["id"], "field_id": old["two"]["id"], "revision_id": None, "exclusion_reason": "out of focus"},
            {"id": old["flat"]["id"], "field_id": old["flat"]["id"], "revision_id": "s", "exclusion_reason": None}]))
        conn.execute(workspace_channel_assignments.insert().values(
            workspace_id=bench.wid, version=2, assignments=[{"channel_id": "c1", "stain": "DAPI", "role": "nuclear"}],
            global_field_ids=sorted(row["id"] for row in old.values()), groups=[]))
        conn.execute(workspace_field_links.insert().values(workspace_id=bench.wid, version=1, entries=[
            {"field_id": old["two"]["id"], "kind": "reference", "reference_for_field_id": old["one"]["id"], "previous_exclusion": None}]))
        conn.execute(workspace_analysis_specs.insert().values(workspace_id=bench.wid, version=7, spec={
            "channel_assignment_version": 2, "selection": {"field_ids": [old["one"]["id"], old["flat"]["id"]]}, "backgrounds": {old["one"]["id"]: {"c1": "area"}},
            "statistics": {"field_metadata": {old["one"]["id"]: {"condition": "DMSO"}}}}))
        conn.execute(revisions.insert().values(id="r", workspace_id=bench.wid, config={"field_ids": [old["one"]["id"]]}, state="succeeded", created=1.0))
    changed = bench.change({"field_id": old["one"]["id"], "reading": {"heights": {"mode": "plane", "first": 2}}})
    assert changed.status_code == 202 and [one["state"] for one in changed.json()] == ["queued"] and bench.fields().keys() == old.keys()
    view = bench.read(view["id"])
    new = bench.fields()
    # Both stacks, for they are of one form; the flat image has no heights and stays as it is.
    assert new["flat"]["id"] == old["flat"]["id"] and {name for name in new if new[name]["id"] != old[name]["id"]} == {"one", "two"}
    assert np.array_equal(bench.array(new["one"], "channel-c1.npy"), contents[0][1][2]) and new["one"]["reading_lines"] == ["Z 4 枚（間隔 0.5 µm）のうち、3 枚目", NAMELESS]
    assert {one["name"]: one["replaces"] for one in view["fields"]} == {"flat": [], "one": [old["one"]["id"]], "two": [old["two"]["id"]]}
    assert new["one"]["metadata"]["condition"] == "DMSO"
    with bench.store.read() as conn:
        def saved(table):
            return conn.execute(select(table).where(table.c.workspace_id == bench.wid)).mappings().one()

        # What was measured belongs to the old images. The exclusion, the role, the link and the settings move.
        assert (saved(workspace_selections)["version"], saved(workspace_selections)["entries"]) == (5, [
            {"id": new["two"]["id"], "field_id": new["two"]["id"], "revision_id": None, "exclusion_reason": "out of focus"},
            {"id": old["flat"]["id"], "field_id": old["flat"]["id"], "revision_id": "s", "exclusion_reason": None}])
        assert set(saved(workspace_channel_assignments)["global_field_ids"]) == {row["id"] for row in new.values()}
        link = saved(workspace_field_links)["entries"][0]
        assert (link["field_id"], link["reference_for_field_id"]) == (new["two"]["id"], new["one"]["id"])
        spec = saved(workspace_analysis_specs)
        assert spec["version"] == 8 and spec["spec"] == {
            "channel_assignment_version": 3, "selection": {"field_ids": [new["one"]["id"], old["flat"]["id"]]}, "backgrounds": {},
            "statistics": {"field_metadata": {new["one"]["id"]: {"condition": "DMSO"}}}}
        assert {row.replaced_by for row in conn.execute(select(replaced_fields))} == {new["one"]["id"], new["two"]["id"]}
    # A result that was saved with an old image still shows it. Of one that nothing was measured on, no copy is kept.
    assert [bench.client.get(f"/v1/region-fields/{old[name]['id']}/preview?channel_id=c1").status_code for name in ("one", "two")] == [200, 200 if bench.keeps else 404]
    assert bench.keeps or {path.name for path in (bench.store.root / "workspaces" / bench.wid / "fields").iterdir()} == {row["id"] for row in (*new.values(), old["one"])}
    # Files of that form that are added later are read in the same way, so that one comparison never mixes two readings.
    late = bench.read(bench.choose([("late.tif", stack()[0])])["id"])
    assert late["fields"][0]["form"] == view["fields"][1]["form"] and bench.fields()["late"]["image_info"]["reading"]["heights"]["mode"] == "plane"
    # Back to the usual way, for one alone and then for all.
    assert bench.change({"field_id": new["one"]["id"], "scope": "field", "reading": {"heights": {"first": 0, "last": 1}}}).status_code == 202
    bench.read(view["id"])
    now = bench.fields()
    assert list(now) == ["one", "two", "flat", "late"]  # each stands where the one stood that it took the place of
    assert {name: now[name]["axis_note"] for name in now} == {"one": "Z 2 枚の合計", "two": "Z の 3 枚目", "flat": None, "late": "Z の 3 枚目"}
    assert len(bench.change({"field_id": now["two"]["id"], "reading": None}).json()) == 2
    bench.read(view["id"])
    bench.read(late["id"])
    assert {name: row["axis_note"] for name, row in bench.fields().items()} == {"one": "Z 4 枚の合計", "two": "Z 4 枚の合計", "flat": None, "late": "Z 4 枚の合計"}
    assert not process_one(bench.store, bench.client.app.state.settings)


def test_files_that_are_put_together_later_leave_one_field(bench):
    one, two = tiff(20, 20), tiff(20, 20)
    view = bench.read(bench.choose([("a_1.tif", one[0]), ("a_2.tif", two[0]), ("b.tif", tiff(20, 20)[0])])["id"])
    before = bench.fields()
    assert list(before) == ["a_1", "a_2", "b"]
    plan = {"fields": [{"name": "a", "files": [{"path": "a_1.tif", "colour": "DAPI", "stain": "DAPI"}, {"path": "a_2.tif", "colour": "GFP"}]}]}
    assert bench.arrange(view, plan=plan, change=[before[name]["id"] for name in ("a_1", "a_2")]).json()["state"] == "queued"
    view = bench.read(view["id"])
    after = bench.fields()
    assert list(after) == ["a", "b"] and [channel["label"] for channel in after["a"]["image_info"]["channels"]] == ["DAPI", "GFP"]
    assert set(view["fields"][0]["replaces"]) == {before[name]["id"] for name in ("a_1", "a_2")}
    # And apart again: they are the same two images as before.
    bench.arrange(view, plan={"fields": []}, change=[after["a"]["id"]])
    view = bench.read(view["id"])
    assert {name: row["id"] for name, row in bench.fields().items()} == {name: row["id"] for name, row in before.items()} and list(bench.fields()) == ["a_1", "a_2", "b"]
    assert view["progress"]["fields"] == 3


def test_a_new_image_stands_where_those_stood_whose_place_it_takes():
    """The others move only as far as they have to."""
    there = [("1", 0), ("2", 1), ("3", 2), ("4", 3)]
    # One for one: nobody else moves. Two become one: it stands where the first of them stood.
    assert worker.order_of(there, {"2", "4"}, {"2": ["8"], "4": ["9"]}, ["9", "8"]) == {"8": 1, "9": 3}
    assert worker.order_of(there, {"1", "3"}, {"1": ["8"], "3": ["8"]}, ["8"]) == {"8": 0}
    # One becomes three, and all that follow make room.
    assert worker.order_of(there, {"2"}, {"2": ["7", "8", "9"]}, ["7", "8", "9"]) == {"7": 1, "8": 2, "9": 3, "3": 4, "4": 5}
    # One that nobody has a place for comes last, and one that only leaves changes nothing.
    assert worker.order_of(there, {"2"}, {"2": []}, ["9"]) == {"9": 4} and worker.order_of(there, {"4"}, {}, []) == {}


def test_what_was_set_aside_can_be_used_and_taken_back(bench):
    content, _ = tiff(20, 20)
    view = bench.read(bench.choose([("a.tif", content), ("copy of a.tif", content)])["id"])
    assert [(one["path"], one["why"], one["of"], one["used"]) for one in view["aside"]] == [("copy of a.tif", "copy", "a", False)]
    assert bench.arrange(view, use=["nothing"]).status_code == 404
    bench.arrange(view, use=[view["aside"][0]["id"]])
    view = bench.read(view["id"])
    assert set(bench.fields()) == {"a", "copy of a"} and [one["used"] for one in view["aside"]] == [True]
    bench.arrange(view, use=[])
    view = bench.read(view["id"])
    assert set(bench.fields()) == {"a"} and [one["used"] for one in view["aside"]] == [False]
    # The same bytes in another import are the same image, too.
    other = bench.read(bench.choose([("again.tif", content)])["id"])
    assert [(one["why"], one["of"]) for one in other["aside"]] == [("copy", "a")] and not other["fields"]


def test_two_images_that_were_chosen_by_one_path_are_two_fields(bench):
    """The folder DMSO of day 1 and that of day 2, each chosen by itself."""
    first, second = tiff(16, 16), tiff(16, 16)
    view = bench.read(bench.choose([("DMSO/1.tif", first[0]), ("DMSO/1.tif", second[0])])["id"])
    assert view["progress"]["fields"] == 2 and not view["aside"]
    planes = [bench.array(row, "channel-c1.npy") for row in bench.client.get(f"/v1/workspaces/{bench.wid}/region-fields").json()]
    assert np.array_equal(planes[0], first[1]) and np.array_equal(planes[1], second[1])


def test_colours_keep_their_ids_over_the_imports_of_a_workspace(bench):
    def chosen(rep, *stains):
        plan = {"fields": [{"name": rep, "files": [{"path": f"{rep}_{stain}.tif", "colour": stain, "stain": stain} for stain in stains]}]}
        return bench.read(bench.choose([(f"{rep}_{stain}.tif", tiff(16, 16)[0]) for stain in stains], plan=plan)["id"])

    chosen("rep1", "DAPI", "GFP")
    chosen("rep2", "GFP", "Cy5", "DAPI")
    rows = bench.fields()
    assert {name: [channel["channel_id"] for channel in row["image_info"]["channels"]] for name, row in rows.items()} == {
        "rep1": ["dapi", "gfp"], "rep2": ["gfp", "cy5", "dapi"]}


# --- when something goes wrong ---

READER = """
import os, sys, time
from cytellect_analysis import importing
whole = importing.open_images
def opened(path, within=None):
    wide = importing.readers.ROOM.seconds > 5
    if path.name.startswith("crash") or path.name.startswith("large") and not wide:
        os._exit(3)
    if path.name.startswith("hang"):
        time.sleep(60)
    if path.name.startswith("greedy"):
        raise MemoryError()
    return whole(path, within)
importing.open_images = opened
importing.main()
"""


def test_a_file_that_ends_or_holds_the_reader_costs_only_itself(bench, monkeypatch):
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-c", READER))
    monkeypatch.setattr(worker.Limits, "usual", classmethod(lambda cls, _settings: cls(4000, 512, 4)))
    monkeypatch.setattr(worker.Limits, "wide", classmethod(lambda cls, _settings: cls(4000, 512, 6)))
    names = ("crash", "a", "hang", "large", "greedy", "b")
    view = bench.read(bench.choose([(f"{name}.tif", tiff(16, 16)[0]) for name in names])["id"])
    # The others are there first, then the one that only needed more; of the rest it is said what the computer lacked.
    assert view["state"] == "done" and [one["name"] for one in view["fields"]] == ["a", "b", "large"]
    assert {tuple(one["files"]): one["why"] for one in view["without_picture"]} == {("crash.tif",): "failed", ("hang.tif",): "time", ("greedy.tif",): "memory"}
    # Reading once more tries them again, and only them.
    ids = {row["id"] for row in bench.fields().values()}
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-m", "cytellect_analysis.importing"))
    bench.start(view["id"])
    view = bench.read(view["id"])
    assert set(bench.fields()) == set(names) and ids < {row["id"] for row in bench.fields().values()} and not view["without_picture"]


@pytest.mark.parametrize("trouble", ["memory", "ended", "fault"])
def test_files_that_cannot_be_put_together_cost_only_their_set(bench, monkeypatch, trouble):
    """Each of them is named, the others are read, and it is tried again when the import is started again."""
    happens = {"memory": "raise MemoryError", "ended": "os._exit(3)", "fault": "raise ValueError('a fault')"}[trouble]
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-c", f"""
import os
from cytellect_analysis import importing
whole = importing.with_gaps
def gaps(numbers):
    if 77 in numbers:
        {happens}
    return whole(numbers)
importing.with_gaps = gaps
importing.main()
"""))
    files = [("s_1.tif", tiff(16, 16)[0]), ("s_77.tif", tiff(16, 16)[0]), ("a.tif", tiff(16, 16)[0]), ("r_1.tif", tiff(16, 16)[0]), ("r_2.tif", tiff(16, 16)[0])]
    plan = {"fields": [{"name": name, "files": [{"path": f"{name}_{z}.tif", "z": z} for z in heights]} for name, heights in (("s", (1, 77)), ("r", (1, 2)))]}
    view = bench.read(bench.choose(files, plan=plan)["id"])
    assert view["state"] == "done" and view["problem"] is None and {one["name"] for one in view["fields"]} == {"a", "r"}
    assert {one["why"] for one in view["without_picture"]} == {"memory" if trouble == "memory" else "failed"}
    assert sorted(name for one in view["without_picture"] for name in one["files"]) == ["s_1.tif", "s_77.tif"]
    ids = {row["id"] for row in bench.fields().values()}
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-m", "cytellect_analysis.importing"))
    bench.start(view["id"])
    view = bench.read(view["id"])
    assert set(bench.fields()) == {"a", "r", "s"} and ids < {row["id"] for row in bench.fields().values()} and not view["without_picture"]


def until(true, seconds=60):
    deadline = time.monotonic() + seconds
    while not true() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert true()


def test_a_process_that_cannot_start_is_tried_again_ever_more_seldom_and_an_import_at_once(bench, monkeypatch):
    """The clock of the worker stands still unless the test moves it, so that a busy computer changes nothing."""
    clock, begun, ended = [100.0], [], []
    begin, stop = worker.Reader.__init__, worker.Reader.stop
    monkeypatch.setattr(worker, "time", SimpleNamespace(**{**vars(time), "monotonic": lambda: clock[0]}))
    monkeypatch.setattr(worker.Reader, "__init__", lambda self, settings: begun.append(clock[0] - 100) or begin(self, settings))
    monkeypatch.setattr(worker.Reader, "stop", lambda self: (stop(self), ended.append(clock[0] - 100))[0])
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-c", "raise SystemExit(1)"))
    stopped = threading.Event()
    thread = threading.Thread(target=worker.import_loop, args=(bench.store, bench.client.app.state.settings, stopped, 0.01))
    thread.start()
    try:
        for tries, after in enumerate((0, 1, 3), 1):
            clock[0] = 100.0 + after
            until(lambda: len(ended) == tries)  # it has ended, and the pause until the next one has begun
            clock[0] += {1: 0.9, 2: 1.9, 3: 3.9}[tries]
            time.sleep(0.2)  # some rounds of the loop, in which nothing may start
            assert begun == [0, 1, 3][:tries]
        monkeypatch.setattr(worker.Reader, "PROGRAM", ("-m", "cytellect_analysis.importing"))
        view = bench.choose([("a.tif", tiff(16, 16)[0])])
        until(lambda: bench.view(view["id"])["state"] in ("done", "failed"))
        assert bench.view(view["id"])["state"] == "done" and set(bench.fields()) == {"a"}
        assert begun[3] == pytest.approx(6.9)  # before the next try, which would have come after 7 seconds
    finally:
        stopped.set()
        thread.join(20)
    assert not thread.is_alive()


def slow_reader(monkeypatch):
    """A file that never ends, in the real process, with seconds for the minutes. How often one had to be ended, and why."""
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-c", READER))
    monkeypatch.setattr(worker.Limits, "usual", classmethod(lambda cls, _settings: cls(4000, 512, 4)))
    monkeypatch.setattr(worker.Limits, "wide", classmethod(lambda cls, _settings: cls(4000, 512, 6)))
    whole, stops = worker.Pass._read, []
    monkeypatch.setattr(worker.Pass, "_read", lambda self, *more: stops.append(whole(self, *more)) or stops[-1])
    return stops


def test_a_file_that_never_ends_is_tried_again_only_when_the_import_is_started_again(bench, monkeypatch):
    stops, there = slow_reader(monkeypatch), []
    finish = worker.Pass.finish

    def finishes(self, last):
        more = finish(self, last)
        there.append((last, {row["display_name"]: row["axis_note"] for row in bench.client.get(f"/v1/workspaces/{bench.wid}/region-fields").json()}, len(stops)))
        return more

    monkeypatch.setattr(worker.Pass, "finish", finishes)
    view = bench.read(bench.choose([("a.tif", stack()[0]), ("hang.tif", tiff(16, 16)[0]), ("b.tif", stack()[0])])["id"])
    assert [(one["why"], one["files"], one["kept"]) for one in view["without_picture"]] == [("time", ["hang.tif"], False)] and set(bench.fields()) == {"a", "b"}
    # The others are there, and what was asked for is done, before it is tried once more with more time.
    assert there[0][:2] == (False, {"a": "Z 4 枚の合計", "b": "Z 4 枚の合計"}) and [one for one in stops if one] == [("hang.tif", "time")] * 2
    # Another height, a file that is added, a picture that is used: each step is for the images that it is about.
    stops.clear()
    bench.change({"field_id": bench.fields()["a"]["id"], "reading": {"heights": {"mode": "plane", "first": 1}}})
    view = bench.read(view["id"])
    assert stops == [None] and {row["axis_note"] for row in bench.fields().values()} == {"Z の 2 枚目"} and [one["why"] for one in view["without_picture"]] == ["time"]
    # At the next start it is tried again, once, and when all others are done.
    there.clear()
    bench.start(view["id"])
    view = bench.read(view["id"])
    assert [one for one in stops if one] == [("hang.tif", "time")] and there[0][0] is False and [one["why"] for one in view["without_picture"]] == ["time"]


def test_a_file_that_never_ends_is_remembered_when_the_reading_is_cancelled(bench, monkeypatch):
    stops = slow_reader(monkeypatch)
    view, whole = bench.choose([("a.tif", stack()[0]), ("hang.tif", tiff(16, 16)[0])]), worker.Pass.run

    def run(self, reader, wide=False, again=""):
        if wide:  # the researcher has waited long enough
            with self.store.transaction() as conn:
                conn.execute(update(jobs).where(jobs.c.id == self.job["id"]).values(state="cancelled"))
        return whole(self, reader, wide, again)

    monkeypatch.setattr(worker.Pass, "run", run)
    assert bench.read(view["id"])["state"] == "cancelled" and set(bench.fields()) == {"a"}
    stops.clear()
    bench.change({"field_id": bench.fields()["a"]["id"], "reading": {"heights": {"mode": "plane", "first": 1}}})
    view = bench.read(view["id"])
    assert view["state"] == "done" and stops == [None] and bench.fields()["a"]["axis_note"] == "Z の 2 枚目"
    assert [(one["why"], one["files"]) for one in view["without_picture"]] == [("time", ["hang.tif"])]


def test_a_file_that_is_taken_out_while_it_is_read_holds_nobody_any_more(bench, monkeypatch):
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-c", READER))
    view = bench.choose([("a.tif", tiff(16, 16)[0]), ("hang.tif", tiff(16, 16)[0]), ("b.tif", tiff(16, 16)[0])])
    reading = threading.Thread(target=process_one, args=(bench.store, bench.client.app.state.settings))
    reading.start()
    try:
        until = time.monotonic() + 90
        while bench.view(view["id"])["progress"]["now"] != "hang.tif" and time.monotonic() < until:
            time.sleep(0.1)
        answer = bench.client.delete(f"/v1/workspaces/{bench.wid}/imports/{view['id']}/files/1", headers=HEADERS)
        assert answer.status_code == 200 and answer.json()["state"] == "reading" and answer.json()["progress"]["files"] == 2, answer.text
    finally:
        reading.join(120)
    view = bench.view(view["id"])
    assert not reading.is_alive() and view["state"] == "done" and set(bench.fields()) == {"a", "b"} and not view["without_picture"] and view["progress"]["read"] == 2


def test_what_failed_makes_way_for_what_is_asked_for_meanwhile(bench, monkeypatch):
    """While a file is tried with more time, another height is chosen: the images come first, and the file after them."""
    stops, whole, order = slow_reader(monkeypatch), worker.Pass.run, []

    def run(self, reader, wide=False, again=""):
        order.append("with more" if wide else "as usual")
        if order == ["as usual", "with more"]:
            bench.change({"field_id": bench.fields()["a"]["id"], "reading": {"heights": {"mode": "plane", "first": 1}}})
        return whole(self, reader, wide, again)

    monkeypatch.setattr(worker.Pass, "run", run)
    view = bench.read(bench.choose([("a.tif", stack()[0]), ("hang.tif", tiff(16, 16)[0])])["id"])
    assert order == ["as usual", "with more", "as usual", "with more"] and stops[-1] is None
    assert view["state"] == "done" and bench.fields()["a"]["axis_note"] == "Z の 2 枚目" and [one["why"] for one in view["without_picture"]] == ["time"]


def test_the_process_that_reads_ends_with_the_worker(bench, monkeypatch, tmp_path):
    """Also while a library holds it: nobody would stop it any more."""
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-c", READER))
    bench.choose([("hang.tif", tiff(16, 16)[0])])
    settings = bench.client.app.state.settings
    reading = worker.Pass(bench.store, settings, bench.store.claim_import(), tmp_path / "attempt", lambda: False)
    for name in ("output", "scratch"):
        (tmp_path / "attempt" / name).mkdir(parents=True)
    reader = worker.Reader(settings)
    try:
        reader.ask(reading.request(worker.Limits.usual(settings), False, ""))
        while "hang.tif" not in str(json.loads(reader.said.get(timeout=60)).get("now")):
            pass
        time.sleep(0.5)
        assert reader.process.poll() is None
        reader.process.stdin.close()  # as when the worker is gone
        assert reader.process.wait(20) == 1
    finally:
        reader.stop()


def test_the_process_that_opens_the_files_gets_no_secret():
    kept = {"PATH": "/bin", "SystemRoot": "C:\\Windows", "LANG": "ja_JP.UTF-8", "CYTELLECT_FIJI_EXECUTABLE": "/fiji", "CYTELLECT_ENGINE_ASSETS": "/engines"}
    secret = ("CYTELLECT_DATABASE_URL", "CYTELLECT_PROPOSAL_URL", "CYTELLECT_DATA_DIR", "ANTHROPIC_API_KEY", "GITHUB_TOKEN", "PGPASSFILE", "AWS_PROFILE",
              "https_proxy", "SENTRY_DSN", "REDIS_URL", "SUPABASE_DB_PASSWORD", "GH_PAT", "MY_JWT", "CONNECTION_STRING", "SOMETHING_THAT_NOBODY_KNOWS")
    assert worker.given({**kept, **dict.fromkeys(secret, "x")}) == kept


# A library that writes into the output, before and while files are read; also what would be a word of ours.
TALKING = """
import os
print("hello")
print(3, flush=True)
from cytellect_analysis import importing
whole = importing.Reading._look
def look(self, *more):
    print("a tag that nobody knows", flush=True)
    os.write(1, b'{"end": true}\\n{"stopped": "memory"}\\n')
    return whole(self, *more)
importing.Reading._look = look
importing.main()
"""


def test_what_a_library_writes_is_no_word_of_the_reading(bench, monkeypatch):
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-c", TALKING))
    view = bench.read(bench.choose([(f"{name}.tif", tiff(16, 16)[0]) for name in "ab"])["id"])
    assert view["state"] == "done" and [one["name"] for one in view["fields"]] == ["a", "b"] and not view["without_picture"]


def test_the_disk_is_the_only_end_and_what_was_read_stays(bench, monkeypatch):
    view = bench.choose([("a.tif", tiff(16, 16)[0])])
    with monkeypatch.context() as short:
        short.setattr(worker, "RESERVE_BYTES", 5000)
        short.setattr(worker.shutil, "disk_usage", lambda _path: SimpleNamespace(total=9000, used=8000, free=1000))
        view = bench.read(view["id"])
    assert (view["state"], view["problem"]) == ("failed", {
        "code": "disk_full", "reason": "ディスクの空きが足りない", "next": "空きを作って、もう一度読む。読めた画像は、そのまま使える。"})
    bench.start(view["id"])
    assert bench.read(view["id"])["state"] == "done"


def test_an_import_that_is_cancelled_keeps_what_it_has_and_goes_on_when_it_is_started_again(bench, monkeypatch):
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-c", READER))
    view = bench.choose([("a.tif", tiff(16, 16)[0]), ("hang.tif", tiff(16, 16)[0])])
    thread = threading.Thread(target=process_one, args=(bench.store, bench.client.app.state.settings))
    thread.start()
    deadline = time.monotonic() + 30
    while bench.view(view["id"])["progress"]["now"] != "hang.tif" and time.monotonic() < deadline:
        time.sleep(0.1)
    now = bench.view(view["id"])
    assert (now["state"], now["progress"]["fields"]) == ("reading", 1)  # each field as soon as it is read
    assert bench.client.post(f"/v1/jobs/{now['job_id']}/cancel", headers=HEADERS).status_code == 200
    thread.join(20)
    assert not thread.is_alive() and bench.view(view["id"])["state"] == "cancelled" and set(bench.fields()) == {"a"}
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-m", "cytellect_analysis.importing"))
    bench.start(view["id"])
    assert bench.read(view["id"])["state"] == "done" and set(bench.fields()) == {"a", "hang"}


def test_a_worker_that_ends_gives_its_import_back(bench, monkeypatch):
    monkeypatch.setattr(worker.Reader, "PROGRAM", ("-c", READER))
    view = bench.choose([("hang.tif", tiff(16, 16)[0])])
    stopped = threading.Event()
    thread = threading.Thread(target=worker.import_loop, args=(bench.store, bench.client.app.state.settings, stopped, 0.05))
    thread.start()
    deadline = time.monotonic() + 30
    while bench.view(view["id"])["state"] != "reading" and time.monotonic() < deadline:
        time.sleep(0.05)
    stopped.set()
    thread.join(20)
    job = bench.store.one(jobs, revision_id=view["id"])
    assert not thread.is_alive() and (job["state"], job["attempts"], job["lease"]) == ("queued", 0, None)


def test_an_import_waits_for_no_analysis_and_no_analysis_for_it(bench):
    view = bench.choose([("a.tif", tiff(16, 16)[0])])
    assert bench.store.claim(1) is None  # the slots leave it alone
    job = bench.store.claim_import()
    assert (job["kind"], job["revision_id"]) == ("import", view["id"])
    bench.choose([("b.tif", tiff(16, 16)[0])])
    assert bench.store.claim_import() is None  # one after the other in one workspace
    now = time.time()
    with bench.store.transaction() as conn:
        conn.execute(jobs.insert().values(id="x", workspace_id=bench.wid, revision_id="r", kind="statistics", state="queued", payload={}, created=now, attempts=0))
    assert bench.store.claim(1)["id"] == "x"


def test_more_that_is_asked_for_while_an_import_is_read_is_read_as_well(bench, monkeypatch):
    view = bench.choose([("a.tif", stack()[0])])
    finish, asked = worker.Pass.finish, []

    def ask_once_more(self, last):
        if not asked:
            asked.append(bench.change({"field_id": bench.fields()["a"]["id"], "reading": {"heights": {"mode": "plane", "first": 1}}}).json())
        return finish(self, last)

    monkeypatch.setattr(worker.Pass, "finish", ask_once_more)
    view = bench.read(view["id"])
    assert view["state"] == "done" and bench.fields()["a"]["axis_note"] == "Z の 2 枚目" and len(bench.store.rows(jobs, revision_id=view["id"])) == 1
    assert bench.store.one(imports, id=view["id"])["revised"] == 2


# --- what the rest of the product does with these fields ---

def test_fields_that_appear_change_nothing_that_was_selected(bench):
    bench.read(bench.choose([("a.tif", tiff(16, 16)[0])])["id"])
    path = f"/v1/workspaces/{bench.wid}/selection"
    first = bench.client.get(path).json()
    kept = [{**first["entries"][0], "exclusion_reason": "out of focus"}]
    assert bench.client.post(path, headers=HEADERS, json={"version": first["version"], "entries": kept}).status_code == 200
    bench.read(bench.choose([("b.tif", tiff(16, 16)[0])])["id"])
    now = bench.client.get(path).json()
    assert now["version"] == first["version"] + 1  # the import wrote nothing there
    # The screen does not have to know of the new field to save, nor to name it.
    answer = bench.client.post(path, headers=HEADERS, json={"version": now["version"], "entries": [{**kept[0], "exclusion_reason": "dust"}]})
    assert answer.status_code == 200, answer.text
    # What says something about a field cannot be lost that way.
    assert bench.client.post(path, headers=HEADERS, json={"version": now["version"] + 1, "entries": []}).json() == {"detail": "workspace_entries_cannot_disappear"}


def test_the_list_of_fields_opens_no_file(bench, monkeypatch):
    bench.read(bench.choose([("spleen.oib", (FORMATS / "spleen.oib").read_bytes())])["id"])
    row = bench.store.rows(fields, workspace_id=bench.wid)[0]
    with bench.store.transaction() as conn:
        for number in range(300):
            conn.execute(fields.insert().values(**{**row, "id": f"f{number}"}))
    monkeypatch.setattr("pathlib.Path.open", lambda *_args, **_more: pytest.fail("a file was opened"))
    start = time.perf_counter()
    assert len(bench.client.get(f"/v1/workspaces/{bench.wid}/region-fields").json()) == 301
    assert time.perf_counter() - start < 3


def test_what_is_registered_is_a_field_like_any_other(bench):
    bench.read(bench.choose([("spleen.oib", (FORMATS / "spleen.oib").read_bytes())])["id"])
    info = RegionImageInfo.model_validate(bench.fields()["spleen"]["image_info"])
    assert set(info.inputs) == {"ome"} and info.acquisition.acquired_on == "2020-02-10" and info.calibration.source == "file"
    assert json.loads(info.model_dump_json())["reading"]["sources"][0]["sha256"] == bench.store.files.record(
        "workspaces", bench.wid, "imports", bench.store.rows(imports)[0]["id"][:8], "files", "spleen.oib")["sha256"]


def test_a_workspace_that_is_deleted_ends_its_import(bench):
    view = bench.choose([("a.tif", tiff(16, 16)[0])])
    assert bench.client.delete(f"/v1/workspaces/{bench.wid}", headers=HEADERS).status_code == 200
    assert not process_one(bench.store, bench.client.app.state.settings)
    from cytellect_worker.main import cleanup

    cleanup(bench.store)
    assert not bench.store.rows(imports) and not bench.store.rows(jobs) and not (bench.store.root / "workspaces" / bench.wid).exists() and view
