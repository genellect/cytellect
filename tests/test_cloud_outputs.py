"""Which files of a result the Web service keeps, and for how long; where the files of a new image and a new table go, and what is
deleted with a workspace (cytellect_api/cloud/outputs.py and files.py). test_cloud_publish.py runs the jobs themselves.

The files hold synthetic (合成) bytes: their names, their sizes and their places are tested. The storage is one on this computer
(fake_s3.py).
"""

import hashlib
import json
import os
import re
import time
import zipfile

import pytest
from cytellect_analysis.replay import replay
from cytellect_api.cloud import outputs
from cytellect_api.cloud.compression import restore
from cytellect_api.cloud.files import connect_files
from cytellect_api.cloud.objects import Objects, StorageError, incoming_key
from cytellect_api.cloud.outputs import (
    allowed,
    declare,
    expire_exports,
    kept_files,
    missing,
    packed_files,
)
from cytellect_api.config import Settings
from cytellect_api.db import (
    Store,
    attempts,
    fields,
    jobs,
    next_position,
    tables,
    uid,
    workspaces,
)
from cytellect_api.files import LocalFiles, StoredFileDamaged
from cytellect_api.stored_arrays import READER
from fake_s3 import FakeS3
from fastapi import HTTPException
from first_release import number_outlines
from sqlalchemy import update
from test_saved_files import OUTLINES, first_release

FIELD, DAY = "30000000-0000-4000-8000-00000000000a", 86400
KEPT = {
    "analysis": ["measurements.json", "provenance.json", *(f"{FIELD}/{name}" for name in (
        "labels.npy", "masks.npz", "compartment-summary.json", "background-dapi.npy", "background-alexa488-tubulin.npy",
        "engine/cellpose-raw-labels.npy", "engine/cellpose-anchor-labels.npy", "engine/cellpose-signal-support-labels.npy",
        "engine/cellpose-receipt.json"))],
    "statistics": ["result.json", "descriptive-output.json", "figure.svg", "figure-001.svg", "figure.pdf", "figure.png", "figure-caption.md",
                   "x-plot-data.csv", "figure-geometry.npz", "figure.zip", "figure-archive.json", "alternatives/0/revision.json",
                   "alternatives/0/measurements.json", "alternatives/12/provenance.json", f"alternatives/12/masks/{FIELD}/labels.npz"],
    "table-statistics": ["result.json", "figure.svg", "comparisons.csv", "figure.zip", "analysis.zip"],
    "export": ["result.json", "methods.md", "analysis.zip"],
    "publication-package": ["result.json", "publication.zip", "publication-archive.json"],
}
KEPT["figure-render"] = KEPT["statistics"]
LEFT_OUT = {
    "analysis": [f"{FIELD}/engine/cellpose-probability.npy", f"{FIELD}/engine/0/channel-dapi.tif"],
    "table-statistics": ["bundle/manifest.json", "bundle/data/input.csv"],
    "export": ["bundle/manifest.json", "bundle/raw/ch0.tif", "bundle/statistics/0/result.json"],
    "publication-package": ["figure-result.json", "manifest.json", "README.md", "replay-figure.py"],
}
UNKNOWN = {
    "analysis": ["result.json", "measurements.json.partial", "measurements.csv", "labels.npy", f"{FIELD}/outlines.json", f"{FIELD}/labels.npy.partial",
                 f"{FIELD}/background-a b.npy", f"{FIELD}/more/labels.npy", f"engine/{FIELD}/x"],
    "statistics": ["Figure.svg", "figure.tif", "figure.svg.partial", "analysis.zip", "tables/plot-data.csv", "alternatives/a/revision.json",
                   "alternatives/0/result.json", f"alternatives/0/masks/{FIELD}/labels.npy", "bundle/manifest.json"],
    "table-statistics": ["publication.zip", "raw/input.csv"],
    "export": ["figure.svg", "raw/ch0.tif", "publication.zip"],
    "publication-package": ["analysis.zip", "methods.md", "bundle/manifest.json"],
}
UNKNOWN["figure-render"] = UNKNOWN["statistics"]


def written(folder, names, **contents):
    """Files of these names, each with its own content. The JSON files are empty objects."""
    for name in names:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(json.dumps(contents.get(name.removesuffix(".json"), {})) if name.endswith(".json") else name * 3, encoding="utf-8")
    return folder


# The files of a result

@pytest.mark.parametrize("kind", sorted(KEPT))
def test_what_a_later_step_reads_is_kept_and_a_file_that_nobody_knows_ends_the_job(tmp_path, kind):
    output = written(tmp_path / "output", [*KEPT[kind], *LEFT_OUT.get(kind, ())])
    (output / "empty").mkdir()
    assert kept_files(kind, None, output) == kept_files(kind, "main", output) == sorted(KEPT[kind])
    assert all(allowed(kind, None, name) for name in KEPT[kind])
    for name in UNKNOWN[kind]:
        assert not allowed(kind, None, name), name
        there = written(tmp_path / "unknown" / name.replace("/", "-"), [*outputs.KINDS[kind].needed, name])
        with pytest.raises(ValueError, match="^output_not_allowed$"):
            kept_files(kind, None, there)
    assert not any(allowed(kind, None, name) for name in (*LEFT_OUT.get(kind, ()), "", "../result.json", "/result.json", "result.json\n", "./result.json"))


def test_a_kind_of_job_that_nobody_knows_has_no_files(tmp_path):
    output = written(tmp_path / "output", KEPT["analysis"])
    for kind, stage in (("another", None), ("analysis", "another")):
        assert not allowed(kind, stage, "measurements.json")
        with pytest.raises(ValueError, match="^output_not_allowed$"):
            kept_files(kind, stage, output)


@pytest.mark.parametrize("kind", sorted(KEPT))
def test_a_result_without_what_every_reader_asks_for_is_none(tmp_path, kind):
    output = written(tmp_path / "output", KEPT[kind])
    for name in outputs.KINDS[kind].needed:
        content = (output / name).read_bytes()
        (output / name).unlink()
        with pytest.raises((ValueError, FileNotFoundError), match="^output_missing$"):
            kept_files(kind, None, output)
        (output / name).write_bytes(content)
    assert kept_files(kind, None, output)


ENGINE = {"raw_mask_artifact": "cellpose-raw-labels.npy", "anchor_mask_artifact": "cellpose-anchor-labels.npy", "engine": "cellpose"}


@pytest.mark.parametrize("kind,says,name", [
    ("statistics", {"figure": {"source_files": ["plot-data.csv", "x-observations.csv"]}}, "x-observations.csv"),
    ("figure-render", {"figure": {"formats": ["svg", "pdf"]}}, "figure.pdf"),
    ("statistics", {"figure": {"files": ["figure-001.svg", "figure-002.svg"]}}, "figure-002.svg"),
    ("table-statistics", {"files": ["counts.csv"]}, "counts.csv"),
    ("analysis", {"fields": {FIELD: {"detector": {"executed_this_attempt": True, "engine": ENGINE}}}}, f"{FIELD}/engine/cellpose-anchor-labels.npy"),
])
def test_a_file_that_the_result_names_has_to_be_there(tmp_path, kind, says, name):
    """A new form of a figure is asked for by whoever reads the result, and would be missing in the Web service alone."""
    report = "provenance" if kind == "analysis" else "result"
    names = [*KEPT[kind], "plot-data.csv", "x-observations.csv", "figure-002.svg", "counts.csv"] if kind != "analysis" else KEPT[kind]
    output = written(tmp_path / "output", dict.fromkeys([*names, *(["figure.pdf"] if kind != "analysis" else [])]), **{report: says})
    assert name in kept_files(kind, None, output)
    (output / name).unlink()
    with pytest.raises(ValueError, match="^output_missing$"):
        kept_files(kind, None, output)


def test_outlines_that_were_taken_over_are_not_those_of_a_detection(tmp_path):
    """A corrected analysis repeats what its source says of the detection, whose files stay with the source."""
    says = {"fields": {FIELD: {"detector": {"executed_this_attempt": False, "engine": ENGINE}}, "another": {"detector": None}}}
    output = written(tmp_path / "output", ["measurements.json", "provenance.json", f"{FIELD}/labels.npy"], provenance=says)
    assert len(kept_files("analysis", None, output)) == 3


@pytest.mark.skipif(os.name == "nt", reason="needs a right that a user of Windows does not have")
@pytest.mark.parametrize("target", ["a file", "a folder", "nothing", "a file that is left out"])
def test_a_link_is_no_file_of_a_result(tmp_path, target):
    """The product makes none. Behind one there could be any file of the container."""
    output = written(tmp_path / "output", ["measurements.json", "provenance.json"])
    elsewhere = written(tmp_path / "elsewhere", ["labels.npy"])
    place = output / FIELD / "labels.npy"
    if target == "a folder":
        place = output / FIELD
    if target == "a file that is left out":
        place = output / FIELD / "engine/cellpose-probability.npy"
    place.parent.mkdir(parents=True, exist_ok=True)
    place.symlink_to({"a file": elsewhere / "labels.npy", "a file that is left out": elsewhere / "labels.npy", "a folder": elsewhere, "nothing": tmp_path / "gone"}[target])
    with pytest.raises(ValueError, match="^output_not_allowed$"):
        kept_files("analysis", None, output)


def test_a_file_is_packed_and_a_zip_is_sent_as_it_is(tmp_path, monkeypatch):
    output, folder = written(tmp_path / "output", KEPT["table-statistics"]), tmp_path / "packed"
    folder.mkdir()
    ready = packed_files("table-statistics", None, output, folder)
    assert list(ready) == sorted(KEPT["table-statistics"])
    for name, (path, record) in ready.items():
        content = (output / name).read_bytes()
        assert (record["bytes"], record["sha256"], record["stored_bytes"]) == (len(content), hashlib.sha256(content).hexdigest(), path.stat().st_size)
        assert (path == output / name) is (record["codec"] == "none") is name.endswith(".zip")
        restore([path.read_bytes()], record, tmp_path / "restored")
        assert (tmp_path / "restored").read_bytes() == content
    # No more than may be kept is packed: the folder is memory in the containers of the Web service.
    small = sorted(record["stored_bytes"] for _, record in ready.values() if record["codec"] == "cyz")
    for most, zips in ((sum(small) - 1, outputs.LARGEST_ZIP), (small[0], outputs.LARGEST_ZIP), (outputs.MOST_BYTES, 5)):
        monkeypatch.setattr(outputs, "MOST_BYTES", most)
        monkeypatch.setattr(outputs, "LARGEST_ZIP", zips)
        [path.unlink() for path in folder.iterdir()]
        with pytest.raises(ValueError, match="^output_not_allowed$"):
            packed_files("table-statistics", None, output, folder)
        assert sum(path.stat().st_size for path in folder.iterdir()) <= most + max(small)


def test_what_is_kept_of_the_first_releases_is_enough_for_an_export(tmp_path, monkeypatch):
    """They measured one stain, and repeated a comparison on corrected outlines. The Web service registers none of their images: this
    PC keeps of every result what the Web service would keep."""
    publish, left_out = LocalFiles.publish_run, []

    def publish_run(files, job, output):
        kept = kept_files(job["kind"], None, output)
        for path in [path for path in output.rglob("*") if path.is_file() and path.relative_to(output).as_posix() not in kept]:
            left_out.append(path.name)
            path.unlink()
        return publish(files, job, output)

    monkeypatch.setattr(LocalFiles, "publish_run", publish_run)
    number_outlines(monkeypatch, *OUTLINES)
    space, rid, _ = first_release(tmp_path / "data")
    _, export = space.run(f"revisions/{rid}/export?include_raw=true")
    place = space.store.root / export["result_dir"]
    assert left_out and sorted(path.name for path in place.iterdir() if path.is_file()) == ["analysis.zip", "methods.md", "result.json"]
    zipfile.ZipFile(place / "analysis.zip").extractall(tmp_path / "bundle")
    replay(tmp_path / "bundle", tmp_path / "bundle/raw", tmp_path / "replayed")
    assert len(list((tmp_path / "bundle/statistics").rglob("labels.npz"))) == 2 * 4


# The storage

class Place:
    """A database of the Web service with workspaces of one laboratory, and its storage."""

    def __init__(self, folder, storage):
        self.store, self.storage, self.lab = Store(folder), storage, uid()
        self.settings = Settings(folder, **storage.settings)
        connect_files(self.store, self.settings)
        self.files, self.objects, self.wid = self.store.files, Objects.open(self.settings), self.workspace()

    def workspace(self, lab=None):
        wid = uid()
        with self.store.transaction() as conn:
            conn.execute(workspaces.insert().values(id=wid, owner="someone", title="w", created=1.0, expires=time.time() + 3600, bytes=0, lab_id=lab or self.lab))
        return wid

    def job(self, kind, created=None, wid=None):
        """A job that runs."""
        job, wid = {"id": uid(), "kind": kind, "lease": uid()}, wid or self.wid
        with self.store.transaction() as conn:
            conn.execute(jobs.insert().values(**job, workspace_id=wid, revision_id="r", state="running", payload={}, created=1.0))
            conn.execute(attempts.insert().values(id=job["lease"], workspace_id=wid, job_id=job["id"], created=created or time.time()))
        return {**job, "workspace_id": wid}

    def result(self, folder, kind, created=None, wid=None):
        """The place of a result with every file of its kind."""
        return self.files.publish_run(self.job(kind, created, wid), written(folder / uid(), KEPT[kind]))

    def saved(self, wid, kind, item, files, received=None):
        """A new image or table, as a registration saves it."""
        with self.files.draft(wid, kind, item, received) as draft:
            for name, content in files.items():
                (draft.folder / name).write_bytes(content)
            storage = draft.publish()
            with self.store.transaction() as conn:
                conn.execute(fields.insert().values(id=item, workspace_id=wid, metadata={}, image_info={}, storage=storage, position=next_position(conn, wid))
                             if kind == "fields" else tables.insert().values(id=item, workspace_id=wid, metadata={}, row_count=1, created=1.0, storage=storage))
            draft.keep()
        return storage

    def later(self, seconds):
        """So much later: all that was made is older, the objects as well as the attempts."""
        for kept in self.storage.objects.values():
            kept.written -= seconds
        with self.store.transaction() as conn:
            conn.execute(update(attempts).values(created=attempts.c.created - seconds))


@pytest.fixture
def storage():
    pytest.importorskip("boto3")
    with FakeS3() as fake:
        yield fake


@pytest.fixture
def place(tmp_path, storage):
    return Place(tmp_path / "service", storage)


def listed(names, **changed):
    return [{"path": name, "bytes": 10, "sha256": "0" * 64, "stored_bytes": 10 if name.endswith(".zip") else 5, **changed} for name in names]


def declared(place, job, files):
    with place.store.transaction() as conn:
        return declare(conn, place.store, job, job["lease"], files)


def test_the_objects_of_a_result_are_written_down_once(place):
    """The names are numbers in the order of the files, whoever sends the list and in whatever order."""
    job, names = place.job("table-statistics"), KEPT["table-statistics"]
    outputs_ = declared(place, job, listed(names))
    assert [outputs_[name]["key"].removeprefix(f"labs/{place.lab}/{place.wid}/runs/{job['lease']}/") for name in sorted(names)] == [
        "0.zip", "1.cyz", "2.cyz", "3.zip", "4.cyz"]
    assert all(entry == {"key": entry["key"], "codec": "none" if name.endswith(".zip") else "cyz", "sha256": "0" * 64, "bytes": 10,
                         "stored_bytes": 10 if name.endswith(".zip") else 5} for name, entry in outputs_.items())
    assert place.store.one(attempts, id=job["lease"])["outputs"] == outputs_
    # Asked once more, because the answer was lost. What a container says beside the four values is not taken.
    assert declared(place, job, [{**file, "key": "labs/another", "codec": "gzip"} for file in reversed(listed(names))]) == outputs_
    for others in (listed(names, sha256="1" * 64), listed(names[:-2] + names[-1:]), listed([*names, "counts.csv"])):
        with pytest.raises(ValueError, match="^outputs_changed$"):
            declared(place, job, others)
    assert place.store.one(attempts, id=job["lease"])["outputs"] == outputs_ and not place.storage.objects


@pytest.mark.parametrize("wrong,reason", [
    (listed(["result.json", "Figure.svg"]), "output_not_allowed"), (listed(["result.json", "../../x.json"]), "output_not_allowed"),
    (listed(["result.json", "result.json"]), "output_not_allowed"), (listed(["result.json"], sha256="0" * 63), "output_not_allowed"),
    (listed(["result.json"], bytes=-1), "output_not_allowed"), (listed(["result.json"], stored_bytes=5.0), "output_not_allowed"),
    (listed(["result.json"], stored_bytes=True), "output_not_allowed"), (listed(["result.json", "figure.zip"], stored_bytes=9), "output_not_allowed"),
    (listed(["result.json"], stored_bytes=512 * 1024**2 + 1), "output_not_allowed"),
    (listed(["result.json"]) + listed(["figure.zip"], bytes=4 * 1024**3 + 1, stored_bytes=4 * 1024**3 + 1), "output_not_allowed"),
    (listed(["result.json", *(f"table-{number}.csv" for number in range(40_000))], stored_bytes=0), "output_not_allowed"),
    (listed(["figure.svg"]), "output_missing"), ([], "output_missing"),
])
def test_what_is_no_result_is_not_written_down(place, wrong, reason):
    job = place.job("statistics")
    with pytest.raises(ValueError, match=f"^{reason}$"):
        declared(place, job, wrong)
    assert place.store.one(attempts, id=job["lease"])["outputs"] is None


def test_the_largest_result_is_written_down(place):
    most = listed(["result.json"], stored_bytes=512 * 1024**2) + listed(["figure.zip"], bytes=4 * 1024**3, stored_bytes=4 * 1024**3)
    assert declared(place, place.job("statistics"), most)
    assert len(declared(place, place.job("statistics"), listed(["result.json", *(f"table-{number}.csv" for number in range(39_999))]))) == 40_000


def test_only_the_attempt_of_a_job_in_a_workspace_that_is_there_has_objects(place, tmp_path):
    other = place.job("statistics", wid=place.workspace())
    for job in ({**other, "workspace_id": place.wid}, {**other, "id": uid()}, {**other, "lease": uid()}):
        with pytest.raises(Exception, match="No row was found"):
            declared(place, job, listed(["result.json"]))
    with place.store.transaction() as conn:
        conn.execute(update(workspaces).where(workspaces.c.id == other["workspace_id"]).values(deleted=True))
    for publish in (lambda: declared(place, other, listed(["result.json"])),
                    lambda: place.files.publish_run(other, written(tmp_path / "output", KEPT["statistics"]))):
        with pytest.raises(HTTPException) as refused:
            publish()
        assert (refused.value.status_code, refused.value.detail) == (404, "workspace_not_found")
    assert place.store.one(attempts, id=other["lease"])["outputs"] is None and not place.storage.objects


def test_a_result_can_be_sent_before_its_job_is_written_down(place, tmp_path):
    """A correction that one request calculates is a job from the moment on in which it is finished (K13-2). Its attempt has a row before."""
    job = {"id": uid(), "kind": "analysis", "workspace_id": place.wid, "lease": uid()}
    with place.store.transaction() as conn:
        conn.execute(attempts.insert().values(id=job["lease"], workspace_id=place.wid, job_id=job["id"], created=time.time()))
    run = place.files.publish_run(job, written(tmp_path / "output", KEPT["analysis"]))
    assert run == f"labs/{place.lab}/{place.wid}/runs/{job['lease']}" and not place.files.expired(run)
    assert place.files.get(run, FIELD, "labels.npy").read_text() == f"{FIELD}/labels.npy" * 3


def test_what_is_not_in_the_storage_as_it_was_recorded_is_missing(place, tmp_path):
    place.result(tmp_path, "table-statistics")
    [recorded] = [row["outputs"] for row in place.store.rows(attempts)]
    assert missing(place.objects, recorded) == [] and missing(place.objects, {}) == []
    place.storage.page = 2  # A result of many files comes in many answers.
    assert missing(place.objects, recorded) == []
    place.storage.objects.pop(recorded["figure.svg"]["key"])
    place.storage.objects[recorded["result.json"]["key"]].data += b"x"
    assert sorted(missing(place.objects, recorded)) == ["figure.svg", "result.json"]


# For how long

def test_an_export_can_be_read_for_14_days_and_is_deleted_a_day_later(place, tmp_path):
    exports = {kind: place.result(tmp_path, kind) for kind in ("export", "publication-package")}
    figure, table = place.result(tmp_path, "statistics"), place.result(tmp_path, "table-statistics")
    everything = {*place.storage.objects}

    def of(*places):
        return {key for key in everything if key.startswith(tuple(f"{one}/" for one in places))}

    def nightly():
        return expire_exports(place.store, place.objects, time.time())

    place.later(14 * DAY - 60)
    assert not any(place.files.expired(one) for one in exports.values()) and nightly() == 0
    place.later(120)
    assert all(place.files.expired(one) for one in exports.values()) and not place.files.expired(figure) and not place.files.expired(table)
    # Whoever began to read it goes on for a day.
    assert nightly() == 0 and {*place.storage.objects} == everything and place.files.has(exports["export"], "analysis.zip")
    place.later(DAY)
    assert nightly() == 3 + 3 and {*place.storage.objects} == everything - of(*exports.values()) == of(figure, table)
    assert not place.files.has(exports["export"], "analysis.zip") and place.files.expired(exports["export"])
    assert [row["outputs"] is None for row in place.store.rows(attempts)].count(True) == 2 and nightly() == 0
    place.later(1000 * DAY)
    assert nightly() == 0 and place.files.has(figure, "figure.zip") and place.files.get(table, "analysis.zip").read_text() == "analysis.zip" * 3


def test_an_export_whose_objects_stay_is_deleted_the_next_night(place, tmp_path):
    """The bucket keeps every object for 14 days after it was written, by its own clock."""
    first, second = (place.result(tmp_path, kind) for kind in ("export", "publication-package"))
    place.later(15 * DAY + 60)
    held = next(key for key in place.storage.objects if key.startswith(first) and key.endswith(".zip"))
    place.storage.objects[held].written += 10 * DAY
    with pytest.raises(ValueError, match="^objects_left$"):
        expire_exports(place.store, place.objects, time.time())
    # The one that is whole is done. Of the other nothing is forgotten: its row still names the objects.
    assert {*place.storage.objects} == {held}
    assert {row["id"]: row["outputs"] is None for row in place.store.rows(attempts)} == {first[-36:]: False, second[-36:]: True}
    place.later(10 * DAY)
    expire_exports(place.store, place.objects, time.time())
    assert not place.storage.objects and all(row["outputs"] is None for row in place.store.rows(attempts))


# New images and tables

def test_the_originals_that_have_come_are_not_sent_again(place):
    fid, originals = uid(), {"ch0.tif": b"II*" + bytes(5000), "labels.tif": b"II*" + bytes(100)}
    received = {name: incoming_key(place.lab, uid(), name) for name in originals}
    for name, key in received.items():
        place.objects.put(key, originals[name])
    place.storage.asked.clear()
    arrays = {"channel-dapi.npy": b"made again when it is asked for", "labels.npy": b"as well"}
    storage = place.saved(place.wid, "fields", fid, {**originals, **arrays}, received)
    assert not place.storage.asked and {*place.storage.objects} == {*received.values()}
    assert storage == {name: {"key": received[name], "reader": READER, "codec": "none", "sha256": hashlib.sha256(content).hexdigest(),
                              "bytes": len(content), "stored_bytes": len(content)} for name, content in originals.items()}
    # The screen asks for the image next: what was read a moment ago is here.
    assert {name: place.files.field(place.wid, fid, name).read_bytes() for name in originals} == originals and not place.storage.asked
    assert not list(place.store.root.glob("tmp/*"))


def test_only_the_originals_of_this_image_are_taken_as_come(place):
    own, foreign = incoming_key(place.lab, uid(), "ch0.tif"), incoming_key(uid(), uid(), "ch0.tif")
    for received in ({"ch0.tif": foreign}, {"ch1.tif": own}, {"ch0.tif": own, "ch1.tif": own}, {}):
        with pytest.raises(ValueError, match="^received_files_mismatch$"):
            place.saved(place.wid, "fields", uid(), {"ch0.tif": b"pixels", "channel-dapi.npy": b""}, received)
    assert not place.store.rows(fields) and not list(place.store.root.glob("tmp/*"))


def test_originals_that_came_through_the_api_and_tables_are_sent_before_their_row(place):
    fid, tid = uid(), uid()
    pixels, table = b"II*" + bytes(5000), {"table.json": b'{"rows": []}' * 50, "input.csv": b"value\n1\n" * 50}
    storage = place.saved(place.wid, "fields", fid, {"ch0.tif": pixels, "channel-dapi.npy": b""})
    assert storage["ch0.tif"]["key"] == incoming_key(place.lab, fid, "ch0.tif") and {*storage} == {"ch0.tif"}
    kept = place.saved(place.wid, "tables", tid, table)
    assert {name: entry["key"] for name, entry in kept.items()} == {name: f"labs/{place.lab}/{place.wid}/tables/{tid}/{name}.cyz" for name in table}
    assert all(entry["codec"] == "cyz" and entry["stored_bytes"] < entry["bytes"] for entry in kept.values())
    assert {*place.storage.objects} == {entry["key"] for entry in (*storage.values(), *kept.values())}
    [path.unlink() for path in place.store.root.glob("cache/**/*") if path.is_file()]
    assert place.files.field(place.wid, fid, "ch0.tif").read_bytes() == pixels
    assert {name: place.files.table(place.wid, tid, name).read_bytes() for name in table} == table


def test_a_table_that_did_not_come_whole_has_no_row(place, monkeypatch):
    monkeypatch.setattr("botocore.endpoint.time", type("Time", (), {"sleep": staticmethod(lambda seconds: None)}))
    place.storage.failing = 1000
    with pytest.raises(StorageError, match="^SlowDown$"):
        place.saved(place.wid, "tables", uid(), {"table.json": b"{}", "input.csv": b"1"})
    assert not place.store.rows(tables) and not list(place.store.root.glob("tmp/*")) and not list(place.store.root.glob("cache/**/*.json"))


def test_a_workspace_of_no_laboratory_has_no_objects(place, tmp_path):
    with place.store.transaction() as conn:
        conn.execute(update(workspaces).values(lab_id=None))
    for write in (lambda: place.saved(place.wid, "tables", uid(), {"table.json": b"{}"}), lambda: place.saved(place.wid, "fields", uid(), {"ch0.tif": b"1"}),
                  lambda: place.result(tmp_path, "export"), lambda: place.files.delete_workspace(place.wid, ()),
                  lambda: place.files.delete_workspace(uid(), ()), lambda: place.files.delete_workspace("", ())):
        with pytest.raises(ValueError, match="^(object_name_invalid|invalid_storage_path)$"):
            write()
    assert not place.storage.objects and ("GET", "") not in place.storage.asked


# What goes with a workspace

def test_everything_of_a_workspace_is_deleted_and_nothing_else(place, tmp_path):
    def filled(wid):
        """An image that is not packed yet, one that is, a table and a result, and an object that no row names."""
        run = place.result(tmp_path, "statistics", wid=wid)
        place.saved(wid, "fields", uid(), {"ch0.tif": b"waits below incoming/"})
        place.saved(wid, "tables", uid(), {"table.json": b"{}", "input.csv": b"1"})
        place.objects.put(f"{run}/99.cyz", b"of an attempt that stopped")
        return run[-36:]

    others = [filled(place.workspace()), filled(place.workspace(lab=uid()))]
    stays = {*place.storage.objects}
    run = filled(place.wid)
    own = {*place.storage.objects} - stays
    assert len({key.split("/")[0] for key in own}) == 2 and len(others) == 2
    # The bucket keeps for 14 days what lies under labs/. What could go is gone, and the next night goes on.
    with pytest.raises(ValueError, match="^objects_left$"):
        place.files.delete_workspace(place.wid, [run])
    assert {key for key in place.storage.objects if key.startswith("incoming/")} == {key for key in stays if key.startswith("incoming/")}
    assert not list(place.store.root.glob(f"cache/workspaces/{place.wid}/**/*")) and list(place.store.root.glob("cache/workspaces/*"))
    place.later(14 * DAY + 60)
    assert place.files.delete_workspace(place.wid, [run]) == len(own)  # What is gone already counts as deleted.
    assert {*place.storage.objects} == stays
    assert place.files.delete_workspace(place.wid, [run]) == 1  # Its row still names the object under incoming/.


def test_the_object_of_another_laboratory_is_not_deleted(place):
    """A row that names one is wrong, whoever wrote it. The deletion stops before anything is deleted."""
    foreign, told = incoming_key(uid(), uid(), "ch0.tif"), []
    place.objects.put(foreign, b"not ours")
    place.saved(place.wid, "fields", uid(), {"ch0.tif": b"ours"})
    with place.store.transaction() as conn:
        conn.execute(fields.insert().values(id=uid(), workspace_id=place.wid, metadata={}, image_info={}, position=2, storage={"ch0.tif": {"key": foreign}}))
    place.files.on_lab_mismatch = lambda *found: told.append(found)
    with pytest.raises(StoredFileDamaged, match="^lab_mismatch$"):
        place.files.delete_workspace(place.wid, ())
    assert len(place.storage.objects) == 2 and told == [(place.wid, place.lab)]


# What a browser gets

def test_an_answer_says_its_length_only_where_it_may(place, tmp_path, monkeypatch):
    """Cloud Run ends an answer that says that it is longer than 32 MiB. A ZIP is not sent by the API at all."""
    run = place.result(tmp_path, "table-statistics")
    sent = place.files.send(run, "figure.svg", media_type="image/svg+xml", filename="figure.svg")
    assert sent.headers["content-length"] == str(len("figure.svg") * 3) and sent.headers["content-disposition"] == 'attachment; filename="figure.svg"'
    monkeypatch.setattr("cytellect_api.cloud.files.LARGEST_ANSWER", 29)
    sent = place.files.send(run, "figure.svg", media_type="image/svg+xml", filename="figure.svg")
    assert "content-length" not in sent.headers and sent.headers["etag"] and sent.media_type == "image/svg+xml"
    for name in ("figure.zip", "analysis.zip"):
        with pytest.raises(HTTPException) as refused:
            place.files.send(run, name, media_type="application/zip", filename=name)
        assert (refused.value.status_code, refused.value.detail) == (404, "artifact_not_found")
    with pytest.raises(FileNotFoundError):
        place.files.link(run, "publication.zip")
    link = place.files.link(run, "analysis.zip")
    assert re.search(r"/0\.zip\?", link["url"]) and 890 < link["expires"] - time.time() <= 900
