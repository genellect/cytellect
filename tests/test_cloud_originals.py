"""The files that were chosen for an import are packed by the container that has read it, after its end (cytellect_api/cloud/originals.py,
cytellect_worker/cloud/originals.py). The files are the registered public ones of the makers, and synthetic (合成) planes."""
import hashlib
import os
import threading
import time

import numpy as np
import pytest
from cytellect_api.cloud import originals as named
from cytellect_api.cloud.arrivals import CloudArrivals
from cytellect_api.cloud.compression import restore
from cytellect_api.cloud.objects import Objects, workspace_prefix
from cytellect_api.db import (
    attempts,
    fields,
    imports,
    jobs,
    service_flags,
    uid,
    usage_ledger,
    workspaces,
)
from cytellect_api.files import StorageError
from cytellect_api.purge import purge_workspace
from cytellect_worker.cloud import originals, runner
from cytellect_worker.cloud.originals import Original
from sqlalchemy import select, update
from test_cloud_reading import added, put, web  # noqa: F401
from test_import_worker import FORMATS, stack, tiff
from test_imports import content_of


@pytest.fixture
def lab(web, monkeypatch):  # noqa: F811
    monkeypatch.setattr(originals, "RESERVE_BYTES", 0)
    monkeypatch.setattr(originals, "WAITS", (0.0,))
    return web


def chosen() -> list[tuple[str, bytes]]:
    """Two images, a file that gives none, and an empty one."""
    return [("spleen.oib", (FORMATS / "spleen.oib").read_bytes()), ("stack.tif", stack(colours=2)[0]), ("broken.tif", b"II*\0no image"), ("empty.tif", b"")]


PACKED = ("0", "1", "2")


def saved(lab, iid) -> dict[str, dict]:
    return lab.store.one(imports, id=iid)["storage"]


def sent(lab) -> list[str]:
    return [key for key in lab.storage.objects if key.startswith("incoming/")]


def packed_objects(lab) -> list[str]:
    return [key for key in lab.storage.objects if "/imports/" in key]


def told(monkeypatch, before=lambda route, body: None, after=lambda route, body: None):
    """Around each word of the container about the originals."""
    ask = runner.Service.ask

    def asked(self, route, body, *more, **named):
        about = next(iter(body), "") if route == "reading" else ""
        if about in ("pack", "packed"):
            before(about, body)
        answer = ask(self, route, body, *more, **named)
        if about in ("pack", "packed"):
            after(about, body)
        return answer

    monkeypatch.setattr(runner.Service, "ask", asked)


def test_the_chosen_files_are_packed_once_the_images_are_there(lab, monkeypatch):
    files, seen = chosen(), []

    def look(about, body):
        [job] = lab.store.rows(jobs)
        seen.append((about, job["state"], job["lease_until"], len(lab.store.rows(fields)), len(packed_objects(lab))))

    told(monkeypatch, look)
    view = lab.choose(files)
    lab.read(view["id"])
    count = len(lab.store.rows(fields))
    assert count > 1 and seen == [("pack", "succeeded", 0, count, 0), ("packed", "succeeded", 0, count, 3)]  # its place is free, too
    entries = saved(lab, view["id"])
    assert [entries[number]["codec"] for number in PACKED] == ["cyz"] * 3 and not sent(lab)
    assert {entries[number]["key"] for number in PACKED} == {*packed_objects(lab)}
    assert all(key.startswith(workspace_prefix(lab.store.rows(workspaces)[0]["lab_id"], lab.wid)) for key in packed_objects(lab))
    for number, (_, content) in enumerate(files[:3]):
        target = lab.folder / f"back-{number}"
        restore(lab.store.files._objects.stream(entries[str(number)]["key"]), entries[str(number)], target)
        assert target.read_bytes() == content
    assert not any((lab.folder / one / part).exists() for one in lab.folder.iterdir() if one.is_dir() for part in ("import", "originals"))


def test_a_packed_file_is_known_when_it_is_chosen_again(lab):
    """Of a file of more than 16 MiB only the browser has said what it holds in the way that it says it again."""
    files = [("large.tif", tiff(3000, 3000)[0]), ("small.tif", tiff(16, 16)[0])]
    [large, small] = contents = [content_of(content) for _, content in files]
    assert len(files[0][1]) > 16 * 1024**2 and large != hashlib.sha256(files[0][1]).hexdigest()
    view = lab.choose(files, start=False)
    path = f"/v1/workspaces/{lab.wid}/imports/{view['id']}"

    def known():
        asked = [{"bytes": len(content), "content": name} for (_, content), name in zip(files, contents, strict=True)]
        return lab.client.post(f"{path}/files/known", json={"files": [*asked, {"bytes": len(files[0][1]), "content": small}]}).json()

    assert [one["received"] for one in lab.client.post(f"{path}/arrived", json={"numbers": [0, 1], "contents": contents}).json()] == [len(content) for _, content in files]
    assert known() == [[0], [1], []]
    lab.start(view["id"])
    lab.read(view["id"])
    entries = saved(lab, view["id"])
    assert [entries[number]["codec"] for number in "01"] == ["cyz", "cyz"] and entries["0"]["content"] == large
    assert known() == [[0], [1], []]


def test_a_later_reading_opens_the_packed_files_and_packs_only_what_is_new(lab):
    content, values = stack(colours=2)
    view = lab.choose([chosen()[0], ("stack.tif", content)])
    lab.read(view["id"])
    before, first = saved(lab, view["id"]), lab.fields()["stack"]
    assert lab.change({"field_id": first["id"], "reading": {"heights": {"mode": "plane", "first": 2}}}).status_code == 202
    lab.read(view["id"])
    assert saved(lab, view["id"]) == before and not sent(lab)  # nothing was packed a second time
    other = lab.fields()["stack"]
    assert other["id"] != first["id"]
    for colour, name in enumerate(other["image_info"]["channel_arrays"]):
        assert np.array_equal(lab.array(other, f"channel-{name}.npy"), values[2, colour])
    number = added(lab, view["id"], "more.tif", tiff(16, 16)[0])
    lab.start(view["id"])
    lab.read(view["id"])
    now = saved(lab, view["id"])
    assert now.pop(str(number))["codec"] == "cyz" and now == before and not sent(lab) and lab.whole()


@pytest.mark.parametrize("where", ["pack", "packed", "send", "read again", "another content", "no room", "no time"])
def test_what_goes_wrong_leaves_the_files_as_they_were_sent(lab, monkeypatch, where):
    def broken(*_, **__):
        raise StorageError("no_answer")

    if where in ("pack", "packed"):
        told(monkeypatch, lambda about, body: broken() if about == where else None)
    elif where == "send":
        real = runner.send
        monkeypatch.setattr(runner, "send", lambda upload, path, waits: broken() if "/imports/" in upload["url"] else real(upload, path, waits))
    elif where == "read again":
        monkeypatch.setattr(originals, "_pieces", broken)
    elif where == "another content":
        monkeypatch.setattr(originals, "_pieces", lambda url: iter([b"other"]))
    elif where == "no room":
        monkeypatch.setattr(originals, "RESERVE_BYTES", 1 << 60)
    else:
        monkeypatch.setattr(originals, "BYTES_PER_SECOND", 0.001)
    view = lab.choose(chosen())
    lab.read(view["id"])  # "ok": the import has ended well
    entries = saved(lab, view["id"])
    assert {entry["codec"] for entry in entries.values()} == {"none"} and {entry["key"] for entry in entries.values()} <= {*sent(lab)}
    assert lab.view(view["id"])["state"] == "done" and len(lab.fields()) >= 2


def test_one_file_that_fails_does_not_keep_the_others(lab, monkeypatch):
    real = originals.pack
    monkeypatch.setattr(originals, "pack", lambda source, target: (_ for _ in ()).throw(ValueError("compression_failed")) if target.name == "0" else real(source, target))
    view = lab.choose(chosen())
    lab.read(view["id"])
    assert [saved(lab, view["id"])[number]["codec"] for number in PACKED] == ["none", "cyz", "cyz"]
    monkeypatch.undo()
    monkeypatch.setattr(originals, "RESERVE_BYTES", 0)
    number = added(lab, view["id"], "more.tif", tiff(16, 16)[0])
    lab.start(view["id"])
    lab.read(view["id"])  # the next reading packs it
    assert [saved(lab, view["id"])[one]["codec"] for one in (*PACKED, str(number))] == ["cyz"] * 4 and not sent(lab)


def test_a_lost_answer_changes_nothing_the_second_time(lab, monkeypatch):
    ask = runner.Service.ask

    def twice(self, route, body, *more, **named):
        answer = ask(self, route, body, *more, **named)
        if route == "reading" and "packed" in body:
            for kept in lab.storage.objects.values():
                kept.written -= 15 * 86400  # The bucket would keep them from being deleted by mistake.
            assert ask(self, route, body, *more, **named) == answer and answer["kept"] == [0, 1, 2]
        return answer

    monkeypatch.setattr(runner.Service, "ask", twice)
    view = lab.choose(chosen())
    lab.read(view["id"])
    assert {saved(lab, view["id"])[number]["codec"] for number in PACKED} == {"cyz"} and len(packed_objects(lab)) == 3 and not sent(lab)
    with lab.store.read() as conn:
        assert len(conn.execute(select(usage_ledger)).all()) == 1


@pytest.mark.parametrize("what", ["taken out", "sent anew", "read again", "deleted", "switched off", "import forgotten"])
def test_what_changes_meanwhile_counts(lab, monkeypatch, what):
    """Between the packing and the word of it. `read again`: another container has the addresses of the old objects by now."""
    files = chosen()

    def meanwhile(about, body):
        if about != "packed":
            return
        with lab.store.transaction() as conn:
            if what == "read again":
                [job] = conn.execute(select(jobs)).mappings()
                conn.execute(jobs.insert().values({**job, "id": uid(), "state": "running", "lease": uid(), "lease_until": time.time() + 100}))
            elif what == "deleted":
                conn.execute(update(workspaces).values(deleted=True))
            elif what == "switched off":
                conn.execute(service_flags.insert().values(key="originals_compress", value=False, reason="-", updated=1.0, updated_by="-"))
            elif what == "import forgotten":
                conn.execute(imports.delete())
        if what == "taken out":
            assert lab.client.delete(f"/v1/workspaces/{lab.wid}/imports/{view['id']}/files/2").status_code == 200
        elif what == "sent anew":  # as add_import_files() notes it
            with lab.store.transaction() as conn:
                listed = conn.execute(select(imports.c.files)).scalar_one()
                conn.execute(update(imports).values(files=[*listed[:2], {**listed[2], "bytes": 5, "copy": 1}, *listed[3:]]))
            lab.send(view["id"], {2: b"other"})

    view = lab.choose(files)
    told(monkeypatch, meanwhile)
    assert lab.container() == "ok"
    if what == "import forgotten":
        return
    entries = saved(lab, view["id"])
    if what in ("read again", "deleted", "switched off"):
        assert {entry["codec"] for entry in entries.values()} == {"none"} and {entry["key"] for number, entry in entries.items() if number in PACKED} <= {*sent(lab)}
        return
    assert entries["0"]["codec"] == entries["1"]["codec"] == "cyz" and {entries["0"]["key"], entries["1"]["key"]} <= {*packed_objects(lab)}
    if what == "taken out":
        assert "2" not in entries and not sent(lab)
    else:
        assert (entries["2"]["codec"], entries["2"]["copy"], entries["2"]["bytes"]) == ("none", 1, 5) and sent(lab) == [entries["2"]["key"]]


def test_a_window_that_notes_a_file_late_leaves_the_packed_one(lab, monkeypatch):
    """It has seen the file where the browser sent it. While it waits for the storage, another window notes the file, and a container reads
    and packs it."""
    real, files = CloudArrivals._note, chosen()
    view = lab.client.post(f"/v1/workspaces/{lab.wid}/imports", json={
        "client_import_id": uid(), "files": [{"path": path, "bytes": len(content)} for path, content in files]}).json()

    def tell(numbers):
        return [one["received"] for one in lab.client.post(f"/v1/workspaces/{lab.wid}/imports/{view['id']}/arrived", json={"numbers": numbers}).json()]

    def late(self, *given):
        monkeypatch.setattr(CloudArrivals, "_note", real)
        assert tell([0, 1, 2, 3]) == [len(content) for _, content in files]
        lab.start(view["id"])
        lab.read(view["id"])
        for kept in lab.storage.objects.values():
            kept.written -= 15 * 86400  # Later than the bucket keeps them from being deleted.
        packed.update(saved(lab, view["id"]))
        return real(self, *given)

    packed = {}
    monkeypatch.setattr(CloudArrivals, "_note", late)
    for one in lab.client.post(f"/v1/workspaces/{lab.wid}/imports/{view['id']}/addresses", json={"numbers": [0, 1, 2, 3]}).json():
        assert [put(part, files[one["number"]][1]) for part in one["parts"]] == [200]
    assert tell([0, 1, 2]) == [len(content) for _, content in files[:3]]  # They count as noted.
    assert {packed[number]["codec"] for number in PACKED} == {"cyz"} and saved(lab, view["id"]) == packed
    assert all(packed[number]["key"] in lab.storage.objects for number in PACKED)


@pytest.mark.parametrize("packed", [True, False])
def test_the_next_copy_of_a_file_takes_the_place_of_the_noted_one(lab, monkeypatch, packed):
    """The database names the new one first. Then the old one is deleted, packed or not."""
    if not packed:
        with lab.store.transaction() as conn:
            conn.execute(service_flags.insert().values(key="originals_compress", value=False, reason="-", updated=1.0, updated_by="-"))
    view = lab.choose(chosen())
    lab.read(view["id"])
    before = saved(lab, view["id"])
    old = before["2"]["key"]
    assert (before["2"]["codec"], old in packed_objects(lab)) == (("cyz", True) if packed else ("none", False))
    for kept in lab.storage.objects.values():
        kept.written -= 15 * 86400  # Later than the bucket keeps them from being deleted.
    with lab.store.transaction() as conn:  # as add_import_files() notes it
        files = conn.execute(select(imports.c.files)).scalar_one()
        conn.execute(update(imports).values(files=[*files[:2], {**files[2], "bytes": 5, "copy": 1}, *files[3:]]))
    delete, seen = Objects.delete_quietly, []

    def looked(self, keys):
        keys = [*keys]
        seen.append((keys, saved(lab, view["id"])["2"]["key"], old in lab.storage.objects))
        delete(self, keys)

    monkeypatch.setattr(Objects, "delete_quietly", looked)
    lab.send(view["id"], {2: b"other"})
    now = saved(lab, view["id"])
    new = now["2"]["key"]
    assert (now["2"]["copy"], now["2"]["codec"], now["2"]["bytes"], now["2"]["sha256"]) == (1, "none", 5, None) and new != old
    assert seen == [([old], new, True)] and old not in lab.storage.objects and lab.storage.objects[new].data == b"other"
    assert {number: entry for number, entry in now.items() if number != "2"} == {number: entry for number, entry in before.items() if number != "2"}


def test_an_analysis_that_is_deleted_for_good_while_its_files_are_packed(lab, monkeypatch):
    """What the container sends afterwards belongs to nobody. The bucket keeps it for 14 days, from the service as well: only the sweep of
    unused files can delete it (units-database.md, K16-2)."""
    def gone(about, body):
        if about == "pack":
            for kept in lab.storage.objects.values():
                kept.written -= 15 * 86400
            with lab.store.transaction() as conn:
                conn.execute(update(workspaces).values(deleted=True))
            assert purge_workspace(lab.store, lab.wid) and not lab.storage.objects and not lab.store.rows(jobs)

    told(monkeypatch, after=gone)
    lab.choose(chosen())
    assert lab.container() == "ok"
    left = [*lab.storage.objects]
    assert len(left) == 3 and left == packed_objects(lab) and named.stored_bytes(lab.store) == 0
    lab.store.files._objects.delete_quietly(left)
    assert [*lab.storage.objects] == left and all(lab.storage.locked(key) for key in left)


def test_nothing_is_begun_while_it_is_switched_off(lab, monkeypatch):
    with lab.store.transaction() as conn:
        conn.execute(service_flags.insert().values(key="originals_compress", value=False, reason="-", updated=1.0, updated_by="-"))
    monkeypatch.setattr(originals, "pack", None)
    view = lab.choose(chosen())
    lab.read(view["id"])
    assert {entry["codec"] for entry in saved(lab, view["id"]).values()} == {"none"}


def test_a_container_that_says_more_than_is_true_is_not_believed(lab, monkeypatch):
    """Another file, another size, one that is not there, and a request that is none."""
    view, asked = lab.choose(chosen()), []
    told(monkeypatch, after=lambda about, body: asked.append(body))
    monkeypatch.setattr(originals, "_packed", lambda *_: None)
    lab.read(view["id"])
    [job] = lab.store.rows(jobs)
    entry = saved(lab, view["id"])["1"]
    right = {"number": 1, "copy": 0, "sha256": entry["sha256"], "bytes": entry["bytes"], "stored_bytes": 5}
    key = named._key(job, 1)
    lab.store.files._objects.put(key, b"12345")
    for wrong in ({"sha256": "0" * 64}, {"bytes": 1}, {"stored_bytes": 6}, {"copy": 1}, {"number": 7}):
        assert named.exchanged(lab.store, job, [{**right, **wrong}], None)["kept"] == []
        assert saved(lab, view["id"])["1"] == entry and entry["key"] in lab.storage.objects
    for none in (None, [1], [right, right], [{**right, "number": -1}], [{**right, "sha256": "x"}], [{**right, "bytes": "1"}]):
        with pytest.raises(ValueError, match="invalid_request_parameters"):
            named.exchanged(lab.store, job, none, None)


def test_the_seconds_after_the_end_are_paid_for_as_well(lab, monkeypatch):
    real = originals._packed
    monkeypatch.setattr(originals, "_packed", lambda *given: time.sleep(0.6) or real(*given))
    seconds = []

    def look(about, body):
        with lab.store.read() as conn:
            seconds.append(conn.execute(select(usage_ledger.c.seconds, usage_ledger.c.usd, usage_ledger.c.state)).one())

    told(monkeypatch, look)
    lab.read(lab.choose(chosen()[:2])["id"])
    look("", {})
    (first, _, _), _, (last, usd, state) = seconds
    assert last - first > 0.5 and state == "settled" and usd == pytest.approx(last * 0.00002198)


def test_a_container_that_ends_begins_nothing_more(lab, monkeypatch, tmp_path):
    files = [Original(number, 0, tmp_path / str(number), 10) for number in range(3)]
    for file in files:
        file.path.write_bytes(b"0123456789")
    monkeypatch.setattr(originals, "TOGETHER", 10)
    stopped, asked = threading.Event(), []

    class Service:
        def ask(self, route, body, waits):
            asked.append(next(iter(body)))
            stopped.set()
            return {"files": []} if "packed" in body else {"files": [{"number": one["number"], "put": "", "get": "", "headers": {}} for one in body["pack"]]}

    monkeypatch.setattr(originals, "_packed", lambda *_: None)
    originals.pack_originals(Service(), files, tmp_path / "work", lambda: 1.0, stopped)
    assert asked == ["pack", "packed"] and not (tmp_path / "work").exists()


def test_a_file_that_would_take_too_long_is_left_and_the_others_are_packed(lab, monkeypatch):
    monkeypatch.setattr(originals, "SECONDS", 10.0)
    monkeypatch.setattr(originals, "BYTES_PER_SECOND", len(chosen()[0][1]) // 20)
    view = lab.choose(chosen())
    lab.read(view["id"])
    assert [saved(lab, view["id"])[number]["codec"] for number in ("0", "1")] == ["none", "cyz"]


def test_a_file_that_is_taken_out_and_an_import_that_is_forgotten_take_the_packed_ones_along(lab):
    def later():
        """The bucket keeps for 14 days what lies under labs/."""
        for kept in lab.storage.objects.values():
            kept.written -= 15 * 86400

    view, other = lab.choose(chosen()), lab.choose([("broken.tif", b"II*\0no image either")])
    for one in (view, other):
        lab.read(one["id"])
    entry = saved(lab, view["id"])["2"]
    assert entry["key"] in lab.storage.objects and [key for key in packed_objects(lab) if other["id"] in key]
    later()
    assert lab.client.delete(f"/v1/workspaces/{lab.wid}/imports/{view['id']}/files/2").status_code == 200
    assert "2" not in saved(lab, view["id"]) and entry["key"] not in lab.storage.objects
    assert lab.client.delete(f"/v1/workspaces/{lab.wid}/imports/{other['id']}").status_code == 200
    assert not [key for key in lab.storage.objects if other["id"] in key] and len(packed_objects(lab)) == 2


def test_what_is_kept_is_counted_once_and_without_exports(lab):
    view = lab.choose(chosen())
    lab.read(view["id"])
    everything = sum(len(lab.storage.objects[key].data) for key in lab.storage.objects)
    assert named.stored_bytes(lab.store) == named.stored_bytes(lab.store, lab.wid) == everything
    entry = {"key": "k", "codec": "cyz", "sha256": "0" * 64, "bytes": 9, "stored_bytes": 7}
    with lab.store.transaction() as conn:
        for kind, state, outputs in (("analysis", "succeeded", {"a": entry, "b": entry}), ("export", "succeeded", {"a": {**entry, "key": "x"}}), ("analysis", "failed", {"a": {**entry, "key": "y"}})):
            lease = uid()
            conn.execute(jobs.insert().values(id=uid(), workspace_id=lab.wid, revision_id="r", kind=kind, state=state, payload={}, created=1.0, attempts=1, lease=lease, lease_until=0))
            conn.execute(attempts.insert().values(id=lease, workspace_id=lab.wid, job_id="j", created=1.0, outputs=outputs))
    assert named.stored_bytes(lab.store, lab.wid) == everything + 7 and named.stored_bytes(lab.store, uid()) == 0


def test_public_images_take_no_more_than_40_mb_for_25_mb_that_were_chosen(lab):
    """CO-08 (docs/drafts/cloud-migration/tests.md), for what an import keeps: the packed files, the planes and the pictures. The results of
    analyses are in the value that is measured each month, and not here. Six files hold seven images; that of the ND2 needs the reader of Fiji."""
    files = [(path.name, path.read_bytes()) for path in sorted(FORMATS.glob("*.*")) if path.suffix != ".json"]
    view = lab.choose(files)
    lab.read(view["id"])
    assert len(files) == 6 and len(lab.store.rows(fields)) == (7 if os.environ.get("CYTELLECT_FIJI_EXECUTABLE") else 6) and not sent(lab)
    assert named.stored_bytes(lab.store) <= 40 / 25 * sum(len(content) for _, content in files)
