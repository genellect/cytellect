"""The rules of docs/generic-regions.md, "What always holds", played: random steps on small random files, and after each of them the
workspace is compared with one fresh import of the same files with the same choices, which is told which of them came later.

The planes are synthetic (合成), numbers drawn at random: only which image is where, and with which values, is looked at. More
sequences by hand: CYTELLECT_IMPORT_SEQUENCES=100-600 pytest tests/test_import_rules.py
"""
import io
import json
import os
import random
import shutil
import zipfile
from collections import Counter

import numpy as np
import pytest
import tifffile
from cytellect_analysis import importing
from cytellect_api.db import attempts, fields, imports, jobs, workspaces
from cytellect_worker import imports as worker
from sqlalchemy import delete, select, update
from test_api_worker import HEADERS
from test_import_worker import Lab
from test_importing import ome_set
from test_imports import lab, send  # noqa: F401 (lab is a fixture)

FIRST, LAST = map(int, os.environ.get("CYTELLECT_IMPORT_SEQUENCES", "0-6").split("-"))


class Killed(BaseException):
    """The worker ends in the middle of a step, as when somebody switches the computer off."""


class Lines:
    """What the reading process said. ``trouble``: after how many lines something happens, and what: the process ends ("crash"), or the
    worker does ("kill"). A file with "cursed" in its name ends the process each time it is opened."""

    def __init__(self, trouble):
        self.lines, self.trouble, self.count, self.ended = [], trouble, 0, False

    def get(self, timeout=None):
        self.count += 1
        if self.trouble and self.count == self.trouble[0]:
            if self.trouble[1] == "kill":
                raise Killed
            self.ended = True
        if self.ended or not self.lines:
            return None
        line = self.lines.pop(0)
        self.ended = "cursed" in str(json.loads(line).get("now"))
        return line


class Here:
    """The process that reads, in this one: a sequence has dozens of steps, and each start of Python would take a second."""
    trouble = None

    def __init__(self, _settings=None):
        self.said, Here.trouble = Lines(Here.trouble), None

    def ask(self, request):
        lines = self.said.lines

        class Out:
            write = staticmethod(lines.append)
            flush = staticmethod(lambda: None)

        importing.main(io.StringIO(json.dumps(request) + "\n"), Out())

    def memory_mb(self):
        return 0.0

    def stop(self):
        pass


class Play:
    """One workspace with one import, whose files and choices change step by step."""

    def __init__(self, bench: Lab, seed: int, tmp):
        self.bench, self.random, self.rng, self.tmp = bench, random.Random(seed), np.random.default_rng(seed), tmp
        self.steps, self.iid, self.plan, self.names = list[str](), None, list[dict](), Counter()
        self.files, self.later, self.waiting = list[tuple[str, bytes]](), list[tuple[str, bytes]](), list[tuple[int, bytes]]()
        self.one_place = seed % 2 == 0

    # --- files ---

    def plane(self, *shape, name=None):
        out = io.BytesIO()
        side = self.random.choice((12, 14))
        tifffile.imwrite(out, self.rng.integers(1, 4000, (*shape, side, side + 2)).astype(np.uint16), metadata=None)
        return out.getvalue()

    def broken(self, content):
        return content[:self.random.choice((20, 200, len(content) // 2))]

    def new_files(self) -> list[tuple[str, bytes]]:
        """A few files of one kind: what a researcher would drop at once."""
        self.names["set"] += 1
        # Now and then a name that is there already, in the same folder or in another one: two folders may be called alike.
        name, kind = f"s{self.random.randint(1, self.names['set']) if self.random.random() < 0.15 else self.names['set']}", self.random.choice(
            ("one", "colours", "set", "places", "zip", "again", "joined", "stack", "open"))
        folder = self.random.choice(("", "Day 1/", "Day 2/"))
        cursed = "cursed" if self.random.random() < 0.15 else ""  # one that ends the process each time it is opened
        if kind == "one":
            found = [(f"{folder}{name}{cursed}.tif", self.plane())]
        elif kind == "colours":
            words = self.random.choice((("DAPI", "GFP"), ("DAPI", "GFP", "CD8")))
            bad = self.random.choice(words)
            found = [(f"{folder}{name}{cursed if word == bad else ''}_{word}.tif", self.plane()) for word in words]
            if self.random.random() < 0.8:
                self.plan.append({"name": name, "files": [{"path": path, "colour": word, "stain": word} for (path, _), word in zip(found, words, strict=True)]})
        elif kind == "set":
            place = self.tmp / f"{name}-{self.random.random()}"
            place.mkdir()
            files = {f"{name}_p{p}_C{c}.ome.tif": (p, c) for p in range(self.random.choice((1, 2))) for c in range(2)}
            ome_set(place, files, 1 + max(p for p, _ in files.values()), ["DAPI", "GFP"])
            found = [(f"{folder}{file}", (place / file).read_bytes()) for file in files]
            if self.random.random() < 0.4:
                self.later = [found.pop(self.random.randrange(len(found)))]
        elif kind == "places":
            out = io.BytesIO()
            with tifffile.TiffWriter(out, ome=True) as tif:
                for number in range(self.random.choice((2, 3))):
                    deep = self.random.random() < 0.3
                    tif.write(self.rng.integers(1, 4000, (*((3,) if deep else ()), 12, 14 + number)).astype(np.uint16), photometric="minisblack",
                              metadata={"axes": "ZYX" if deep else "YX", "Name": f"Pos{number}"})
            found = [(f"{folder}{name}.ome.tif", out.getvalue())]
        elif kind == "zip":
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as packed:
                for number in range(self.random.choice((1, 3))):
                    packed.writestr(f"in/{name}_{number}{cursed if number == 1 else ''}.tif", self.plane())
            content = bytearray(out.getvalue())
            if self.random.random() < 0.3:
                content[60 + self.random.randrange(200)] ^= 255
            found = [(f"{folder}{name}.zip", bytes(content))]
        elif kind == "open":  # names that can be read in two ways. In one sequence they all mean the same: what is there would stay.
            pattern, found = self.rng.normal(size=(64, 60)), []
            for number in (1, 2):
                out = io.BytesIO()
                shown = (3 - number) * pattern if self.one_place else self.rng.normal(size=pattern.shape)
                tifffile.imwrite(out, (2000 + 300 * shown).astype(np.uint16), metadata=None)
                found.append((f"{folder}{name}_c{number}.tif", out.getvalue()))
            self.plan.append({"name": name, "sure": False, "files": [{"path": path, "colour": f"c{number}"} for number, (path, _) in enumerate(found, 1)]})
            return found
        elif kind == "again" and self.files:
            found = [(f"{folder}{name}.tif", self.random.choice([content for path, content in self.files if path.endswith(".tif")] or [self.plane()]))]
        elif kind == "joined":
            shape = {"imagej": True, "metadata": {"unit": "um"}, "resolution": (2, 2)}
            found = []
            for number in range(1, 4):
                out = io.BytesIO()
                tifffile.imwrite(out, self.rng.integers(1, 4000, (12, 14)).astype(np.uint16), **shape)
                found.append((f"{folder}{name}_{number}.tif", out.getvalue()))
            out = io.BytesIO()
            tifffile.imwrite(out, self.rng.integers(1, 4000, (12, 40)).astype(np.uint16), **shape)
            joined = (f"{folder}{name}_stitched.tif", out.getvalue())
            if self.random.random() < 0.5:
                self.later = [joined]
            else:
                found.append(joined)
        else:
            out = io.BytesIO()
            tifffile.imwrite(out, self.rng.integers(1, 4000, (self.random.choice((3, 4)), 12, 14)).astype(np.uint16), imagej=True,
                             metadata={"axes": "ZYX", "spacing": 1, "unit": "um"})
            found = [(f"{folder}{name}.tif", out.getvalue())]
        return [(path, self.broken(content) if self.random.random() < 0.08 else content) for path, content in found]

    # --- steps ---

    def send(self, files, part=False):
        """Announce files, and send them; ``part``: one of them stays on the way."""
        client, wid = self.bench.client, self.bench.wid
        body = [{"path": path, "bytes": len(content), "modified": self.names["file"] * 100 + number} for number, (path, content) in enumerate(files)]
        self.names["file"] += 1
        if self.iid is None:
            self.iid = client.post(f"/v1/workspaces/{wid}/imports", headers=HEADERS, json={
                "client_import_id": "00000000-0000-4000-8000-000000000001", "files": body, "plan": {"fields": self.plan}}).json()["id"]
            numbers = range(len(files))
        else:
            numbers = [one["number"] for one in client.post(f"/v1/workspaces/{wid}/imports/{self.iid}/files", headers=HEADERS, json={"files": body}).json()]
        skipped = self.random.randrange(len(files)) if part else None
        for index, (number, (_, content)) in enumerate(zip(numbers, files, strict=True)):
            if index != skipped:
                assert send(client, wid, self.iid, number, content).status_code == 200
            else:
                self.waiting.append((number, content))
        self.files = [*self.files, *files]

    def arrange(self, **body):
        answer = self.bench.client.put(f"/v1/workspaces/{self.bench.wid}/imports/{self.iid}/arrangement", headers=HEADERS, json=body)
        assert answer.status_code == 202, answer.text

    def step(self):
        """One thing that a researcher or the computer does."""
        rows, view = self.rows(), self.bench.view(self.iid)
        what = self.random.choice(("add", "add", "form", "one", "use", "unuse", "apart", "together", "start", "come", "say", "say"))
        self.steps.append(what)
        if what == "add":
            before = len(self.plan)
            files, self.later = (self.later, []) if self.later and self.random.random() < 0.6 else (self.new_files(), self.later)
            self.send(files, self.random.random() < 0.15)
            if len(self.plan) > before:
                self.arrange(plan={"fields": self.plan})
        elif what in ("form", "one") and rows:
            reading = self.random.choice((None, {"heights": {"mode": "plane", "first": 1}}, {"heights": {"first": 0, "last": 1}}, {"axis": "colours"}, {"exported": "largest"}))
            self.bench.change({"field_id": self.random.choice(rows)["id"], "scope": "form" if what == "form" else "field", "reading": reading})
        elif what == "use" and view["aside"]:
            self.arrange(use=[one["id"] for one in view["aside"] if one["used"] or self.random.random() < 0.5])
        elif what == "unuse":
            self.arrange(use=[one["id"] for one in view["aside"] if one["used"] and self.random.random() < 0.5])
        elif what == "apart" and self.plan:
            self.plan.pop(self.random.randrange(len(self.plan)))
            self.arrange(plan={"fields": self.plan})
        elif what == "together":
            planned = {file["path"] for one in self.plan for file in one["files"]}
            free = [path for path, _ in self.files if path.endswith(".tif") and "ome" not in path and path not in planned]
            if len(free) > 1:
                pair = self.random.sample(free, 2)
                self.plan.append({"name": f"put together {len(self.steps)}", "files": [{"path": path, "colour": f"c{number}"} for number, path in enumerate(pair)]})
                self.arrange(plan={"fields": self.plan})
        elif what == "come" and self.waiting:
            number, content = self.waiting.pop()
            assert send(self.bench.client, self.bench.wid, self.iid, number, content).status_code == 200
        elif what == "say" and rows:
            with self.bench.store.transaction() as conn:
                row = self.random.choice(rows)
                said = self.random.choice(("control", "treated"))
                conn.execute(update(fields).where(fields.c.id == row["id"]).values(metadata={**row["metadata"], "condition": said}))
        self.bench.start(self.iid)

    def read(self, trouble=True):
        """The worker does what is asked for. With trouble, now and then: then nothing may be lost, and it is started again."""
        store, settings, before, troubled = self.bench.store, self.bench.client.app.state.settings, self.rows(), False
        for _ in range(12):
            if (job := store.claim_import()) is None:
                break
            chance = self.random.random() if trouble else 1.0
            Here.trouble = (self.random.randrange(1, 60), "kill" if chance < 0.12 else "crash") if chance < 0.2 else None
            whole, full = importing.Reading.room, 0.2 <= chance < 0.28
            if full:
                importing.Reading.room = lambda _self, _needed: self.random.random() < 0.6
            try:
                worker.run_import(store, settings, job, reader=Here())
            except Killed:
                with store.transaction() as conn:
                    conn.execute(update(jobs).where(jobs.c.id == job["id"]).values(lease_until=0.0))
            finally:
                importing.Reading.room = whole
            if chance < 0.28:
                self.steps.append("killed" if chance < 0.12 else "crashed" if chance < 0.2 else "no room")
                self.nothing_is_lost(before)
                troubled = True
        else:
            raise AssertionError("it never ends")
        if troubled:
            self.bench.start(self.iid)
            self.read(trouble=False)
        assert self.bench.view(self.iid)["state"] == "done"

    def nothing_is_lost(self, before):
        """Rule 1: what was shown before is shown now, or was set aside for something that is there."""
        with self.bench.store.read() as conn:
            seen = conn.execute(select(imports.c.seen).where(imports.c.id == self.iid)).scalar_one()
        there = {tuple(part) for row in self.rows() for part in row["made_of"]["parts"]}
        aside = {tuple(part) for one in seen.values() for entry in one["aside"] for part in entry["parts"]}
        for row in before:
            lost = {tuple(part) for part in row["made_of"]["parts"]} - there - aside
            assert not lost, (self.steps[-6:], "lost", row["display_name"], lost)

    def what_was_said_moves(self, before):
        """Rule 3: an image that is still there has what was said of it. A new one has what was said of all that it was made of."""
        with self.bench.store.read() as conn:
            seen = conn.execute(select(imports.c.seen).where(imports.c.id == self.iid)).scalar_one()
        instead = [({tuple(part) for part in entry["parts"]}, entry["instead"]) for one in seen.values() for entry in one["aside"]]
        now, old = self.rows(), {row["id"]: row for row in before}
        for row in now:
            if row["id"] in old:
                assert row["metadata"] == old[row["id"]]["metadata"]
                continue
            parts, key = {tuple(part) for part in row["made_of"]["parts"]}, row["import_key"].partition(":")[2]
            gone = [(one, {tuple(part) for part in one["made_of"]["parts"]}) for one in before if one["id"] not in {other["id"] for other in now}]
            made_of = [one for one, mine in gone if mine & parts] or [one for one, mine in gone if any(mine & put and key in keys for put, keys in instead)]
            said = {one["metadata"]["condition"] for one in made_of}
            assert row["metadata"]["condition"] == (said.pop() if len(said) == 1 else None), (self.steps[-6:], row["display_name"], [one["display_name"] for one in made_of])

    # --- what is compared ---

    def rows(self):
        with self.bench.store.read() as conn:
            return [dict(row) for row in conn.execute(select(fields).where(fields.c.workspace_id == self.bench.wid)).mappings()]

    def pixels(self, row):
        folder = self.bench.store.root / "workspaces" / self.bench.wid / "fields" / row["id"]
        return tuple((folder / f"channel-{one['channel_id']}.npy").read_bytes() for one in row["image_info"]["channels"])

    def state(self):
        """The images, the pictures set aside and the files without one, without what keeps its history: the ids of colours, the order
        and the ids of images."""
        view, found = self.bench.view(self.iid), {}
        for row in self.rows():
            reading = row["image_info"]["reading"]
            facts = {name: value for name, value in reading.items() if name not in ("import_id", "colours")}
            for lost in facts.get("not_read", ()):
                lost.pop("channel_id")
            found[json.dumps(row["made_of"]["parts"])] = {
                "name": row["display_name"], "way": row["import_key"], "facts": facts, "pixels": self.pixels(row),
                "colours": [(one.get("name"), one.get("dye")) for one in reading["colours"]], "labels": [one["label"] for one in row["image_info"]["channels"]]}
        aside = sorted((one["id"], one["path"], one["picture"] or "", one["why"], one["count"], one["of"] or "", one["used"]) for one in view["aside"])
        without = sorted((one["why"], path) for one in view["without_picture"] for path in one["files"])
        return {"fields": found, "aside": aside, "without": without, "kept": {path for one in view["without_picture"] if one["kept"] for path in one["files"]}}

    def fresh(self):
        """One import of the same files with the same choices, in a workspace of its own on the same disk."""
        store, wid = self.bench.store, "fresh"
        with store.transaction() as conn:
            space = dict(conn.execute(select(workspaces).where(workspaces.c.id == self.bench.wid)).mappings().one())
            record = dict(conn.execute(select(imports).where(imports.c.id == self.iid)).mappings().one())
            conn.execute(workspaces.insert().values(**{**space, "id": wid}))
            conn.execute(imports.insert().values(**{**record, "id": "f" * 32, "workspace_id": wid, "found": {}, "seen": {}, "revised": 0,
                                                    "progress": {"files": len(record["files"]), "bytes": 1}}))
            conn.execute(jobs.insert().values(id="fresh", workspace_id=wid, revision_id="f" * 32, kind="import", state="queued", payload={}, created=1.0, attempts=0))
        root = store.root / "workspaces"
        shutil.copytree(root / self.bench.wid / "imports" / self.iid[:8], root / wid / "imports" / ("f" * 8))
        other = Play(Lab(self.bench.client, store, wid), 0, self.tmp)
        other.iid = "f" * 32
        try:
            worker.run_import(store, self.bench.client.app.state.settings, store.claim_import(), reader=Here())
            with store.read() as conn:
                assert conn.execute(select(jobs.c.state).where(jobs.c.id == "fresh")).scalar_one() == "succeeded"
            other.bench.view = lambda iid: importing_view(store, iid)
            return other.state()
        finally:
            with store.transaction() as conn:
                for table in (fields, imports, jobs, attempts):
                    conn.execute(delete(table).where(table.c.workspace_id == wid))
                conn.execute(delete(workspaces).where(workspaces.c.id == wid))
            shutil.rmtree(root / wid)


def importing_view(store, iid):
    from cytellect_api.imports import LIGHT, import_view
    with store.read() as conn:
        return {"aside": [], **json.loads(json.dumps(import_view(conn, conn.execute(select(*LIGHT).where(imports.c.id == iid)).mappings().one())))}


def check(play: Play):
    """Rule 2: what a fresh import gives, and nothing twice. Rule 5: one name, one id."""
    now, fresh, said = play.state(), play.fresh(), play.steps[-8:]
    for key, one in fresh["fields"].items():
        there = now["fields"].get(key)
        assert there is not None, (said, "missing", one["name"], [other["name"] for other in now["fields"].values()], now["aside"], now["without"])
        if one["facts"]["sources"][0]["path"] in {path.partition(" / ")[0] for path in now["kept"]}:
            # Rule 1 before rule 2: it cannot be read as it was chosen, and stays as it was read before.
            there = {**there, **{name: one[name] for name in ("way", "pixels", "facts", "colours", "labels")}}
        assert there == one, (said, {name: (there[name], one[name]) for name in one if name != "pixels" and there[name] != one[name]}, there["pixels"] == one["pixels"])
    assert now["fields"].keys() == fresh["fields"].keys(), (said, [now["fields"][key]["name"] for key in now["fields"].keys() - fresh["fields"].keys()])
    assert now["aside"] == fresh["aside"], (said, set(now["aside"]) ^ set(fresh["aside"]))
    assert now["without"] == fresh["without"], (said, now["without"], fresh["without"])
    parts = [tuple(part) for key in now["fields"] for part in json.loads(key)]
    assert len(set(parts)) == len(parts), (said, "twice")
    called = dict[str, str]()
    for row in play.rows():
        for one in row["image_info"]["reading"]["colours"]:
            if one.get("name"):
                assert called.setdefault(one["channel_id"], one["name"]) == one["name"], (said, called, one)
    assert len(set(called.values())) == len(called), (said, called)


@pytest.fixture
def bench(lab, monkeypatch):  # noqa: F811
    monkeypatch.delenv("CYTELLECT_FIJI_EXECUTABLE", raising=False)
    monkeypatch.setattr(importing.readers, "_general", None)
    monkeypatch.setattr(worker, "RESERVE_BYTES", 0)
    monkeypatch.setattr(worker, "Reader", Here)
    return Lab(*lab)


def played(bench, seed, tmp_path, steps=7):
    play = Play(bench, seed, tmp_path)
    try:
        play.send(play.new_files())
        bench.start(play.iid)
        play.read()
        check(play)
        for _ in range(steps):
            play.step()
            before = play.rows()
            play.read()
            play.nothing_is_lost(before)
            if not {"killed", "crashed", "no room"} & {*play.steps[-3:]}:
                play.what_was_said_moves(before)
            check(play)
    except Exception as problem:
        problem.add_note(f"seed {seed}, steps {play.steps}")
        raise
    return play


@pytest.mark.parametrize("seed", range(FIRST, LAST))
def test_after_any_steps_the_images_are_those_of_a_fresh_import(bench, tmp_path, seed):
    played(bench, seed, tmp_path)
