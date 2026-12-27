"""The rules of docs/generic-regions.md, "What always holds", played. Two workspaces get the same random steps of a researcher on the same
small random files. In one of them all goes well. In the other one the computer gets in the way: the worker or the process that reads
ends, files are held by another program, there is no room for a while, a reading is cancelled. When it is started again, both hold the
same images with the same values, the same is said of each of them, and the same of every file.

After each step it is looked at besides that no image has left for which nobody has asked, that nothing is there twice, not even as a
joined picture and its tiles, that every file is spoken of, and that no file lies on the disk that nobody needs. And an import of the same
files made anew says the same of each picture that is an image in both.

The planes are synthetic (合成), numbers drawn at random: only which image is where, and with which values, is looked at. More sequences by
hand: CYTELLECT_IMPORT_SEQUENCES=100-600 pytest tests/test_import_rules.py
"""
import contextlib
import hashlib
import io
import json
import os
import random
import shutil
import zipfile
from collections import Counter
from dataclasses import dataclass, field

import numpy as np
import pytest
import tifffile
from cytellect_analysis import importing
from cytellect_api.db import (
    attempts,
    fields,
    imports,
    jobs,
    replaced_fields,
    revisions,
    workspace_selections,
    workspaces,
)
from cytellect_worker import imports as worker
from sqlalchemy import delete, select, update
from test_api_worker import HEADERS
from test_import_worker import Lab
from test_importing import ome_set
from test_imports import lab, send  # noqa: F401 (lab is a fixture)

FIRST, LAST = map(int, os.environ.get("CYTELLECT_IMPORT_SEQUENCES", "0-5").split("-"))
ROOM = 20_000  # bytes that an image may take on the disk of these tests: some are larger
FOLDERS = ("", "", "Day 1/", "Day 2/", "Day 1/", "../", "C:\\x\\", "日ごと/", "con/", f"{'long folder ' * 8}/", "a:b/")


class Killed(BaseException):
    """The worker ends in the middle of a step, as when somebody switches the computer off."""


class Lines:
    """What the reading process said. ``trouble``: after how many lines something happens, and what: the process ends ("crash"), the
    worker does ("kill"), or the researcher cancels. A file with "cursed" in its name ends the process each time it is opened."""

    def __init__(self, trouble):
        self.lines, self.trouble, self.count, self.ended, self.now = [], trouble, 0, False, ""

    def get(self, timeout=None):
        self.count += 1
        if self.trouble and self.count >= self.trouble[0] and (self.trouble[1] != "crash" or self.now and "stitched" not in self.now):
            what, self.trouble = self.trouble[1], None
            if what == "kill":
                raise Killed
            if callable(what):
                what()
            else:
                self.ended = True
        if self.ended or not self.lines:
            return None
        line = self.lines.pop(0)
        self.now = str(json.loads(line).get("now") or self.now)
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


type Picture = tuple[int, str]  # the number of an import, and what an image of it is made of


def digest_of(content: bytes) -> str:
    """The name of a file by what is in it, as an image has it (made_of)."""
    return hashlib.sha256(content).hexdigest()[:16]


@dataclass
class Side:
    """One of the two workspaces. An image is named by its import and its files there: its id is another one in each of them."""
    bench: Lab
    troubled: bool
    imports: list[str] = field(default_factory=list)

    def rows(self) -> dict[Picture, dict]:
        with self.bench.store.read() as conn:
            found = [dict(row) for row in conn.execute(select(fields).where(fields.c.workspace_id == self.bench.wid)).mappings()]
        return {(self.imports.index(row["import_id"]), json.dumps(row["made_of"]["parts"])): row for row in found}

    def view(self, number):
        return self.bench.view(self.imports[number])

    def entries(self) -> list[dict]:
        with self.bench.store.read() as conn:
            return conn.execute(select(workspace_selections.c.entries).where(workspace_selections.c.workspace_id == self.bench.wid)).scalar_one_or_none() or []

    def said(self) -> dict[str, tuple]:
        """What was said of each image: its group, the outlines that hold for it, and why it is left out."""
        entries = {one["field_id"]: (str(one["revision_id"] or "").rpartition(":")[2], one["exclusion_reason"]) for one in self.entries()}
        return {row["id"]: (row["metadata"]["condition"], *entries.get(row["id"], ("", None))) for row in self.rows().values()}

    def pixels(self, row):
        folder = self.bench.store.root / "workspaces" / self.bench.wid / "fields" / row["id"]
        return tuple((folder / f"channel-{one['channel_id']}.npy").read_bytes() for one in row["image_info"]["channels"])

    def images(self) -> dict[Picture, dict]:
        """The images without what keeps its history: the ids of colours, and the order and the ids of images."""
        found, said = {}, self.said()
        for key, row in self.rows().items():
            facts = {name: value for name, value in row["image_info"]["reading"].items() if name not in ("import_id", "colours")}
            for lost in facts.get("not_read", ()):
                lost.pop("channel_id")
            found[key] = {"name": row["display_name"], "way": row["import_key"], "facts": facts, "pixels": self.pixels(row), "said": said[row["id"]],
                          "colours": [(one.get("name"), one.get("dye")) for one in row["image_info"]["reading"]["colours"]],
                          "labels": [one["label"] for one in row["image_info"]["channels"]]}
        return found

    def told(self, number) -> dict[str, list]:
        """What an import says of its files that are no image."""
        view = self.view(number)
        return {"aside": sorted((one["id"], one["path"], one["picture"] or "", one["why"], one["count"], one["of"] or "", one["used"]) for one in view["aside"]),
                "without": sorted((one["why"], one["kept"], path) for one in view["without_picture"] for path in one["files"]),
                "numbers": sorted({number for one in view["without_picture"] for number in one["numbers"]})}


class Play:
    """The researcher: a few imports in one workspace, whose files and choices change step by step."""

    def __init__(self, bench: Lab, seed: int, tmp):
        self.random, self.rng, self.tmp, self.seed = random.Random(seed), np.random.default_rng(seed), tmp, seed
        wid = bench.client.post("/v1/workspaces", headers=HEADERS, json={"title": "troubled"}).json()["id"]
        self.calm, self.troubled = self.sides = Side(bench, False), Side(Lab(bench.client, bench.store, wid), True)
        self.steps, self.names, self.trouble = list[str](), Counter(), None
        self.files = list[list[dict]]()  # of each import, by their numbers: path, content, modified, late, out
        self.plans, self.later = list[list[dict]](), dict[int, list]()
        self.one_place, self.replanned = seed % 2 == 0, False
        self.joined = list[tuple[str, set[str]]]()  # joined pictures and their tiles, by what is in their files

    # --- files ---

    def plane(self, *shape, side=None):
        out = io.BytesIO()
        side = side or self.random.choice((12, 14))
        tifffile.imwrite(out, self.rng.integers(1, 4000, (*shape, side, side + 2)).astype(np.uint16), metadata=None)
        return out.getvalue()

    def new_files(self, at: int) -> list[tuple[str, bytes]]:
        """A few files of one kind: what a researcher would drop at once."""
        self.names["set"] += 1
        # Now and then a name that is there already, in the same folder or in another one: two folders may be called alike.
        name = f"s{self.random.randint(1, self.names['set']) if self.random.random() < 0.15 else self.names['set']}"
        kind = self.random.choice(("one", "colours", "colours", "set", "places", "zip", "again", "joined", "joined", "stack", "open", "huge", "same folder", "heights", "copy of a folder"))
        folder = self.random.choice(FOLDERS)
        cursed = "cursed" if self.random.random() < 0.1 else ""  # one that ends the process each time it is opened
        there, plan = [one for one in (self.files[at] if at < len(self.files) else []) if not one["out"]], self.plans[at]
        if kind == "one":
            found = [(f"{folder}{name}{cursed}.tif", self.plane())]
        elif kind == "huge":
            found = [(f"{folder}{name}.tif", self.plane(side=120)), (f"{folder}{name} small.tif", self.plane())]
        elif kind in ("colours", "same folder"):
            words = self.random.choice((("DAPI", "GFP"), ("DAPI", "GFP", "CD8")))
            bad = self.random.choice(words)
            found = [(f"{folder}{name}{cursed if word == bad else ''}_{word}.tif", self.plane()) for word in words]
            if kind == "same folder":  # chosen twice by the same names, as DMSO of two days, and with a file that holds nothing
                found = [*found, *((path, self.plane()) for path, _ in found)]
                empty = self.random.randrange(len(found))
                found[empty] = (found[empty][0], self.random.choice((b"", b"%PDF-1.4 a report", found[empty][1])))
            if self.random.random() < 0.8 or kind == "same folder":
                plan += [{"name": f"{name} {turn}".strip(), "files": [{"path": path, "colour": word, "stain": word} for (path, _), word in zip(found, words, strict=False)]}
                         for turn in (("a", "b") if kind == "same folder" else ("",))]
        elif kind == "heights":
            found = [(f"{folder}{name}_z{z}.tif", self.plane(side=12)) for z in (1, 2, 3)]
            plan.append({"name": name, "files": [{"path": path, "z": z} for z, (path, _) in enumerate(found, 1)]})
        elif kind == "set":
            place = self.tmp / f"{name}-{self.random.random()}"
            place.mkdir()
            files = {f"{name}_p{p}_C{c}.ome.tif": (p, c) for p in range(self.random.choice((1, 2))) for c in range(2)}
            ome_set(place, files, 1 + max(p for p, _ in files.values()), ["DAPI", "GFP"])
            found = [(f"{folder}{file}", (place / file).read_bytes()) for file in files]
            if self.random.random() < 0.4:
                path, content = found.pop(self.random.randrange(len(found)))
                self.later[at] = [(path if self.random.random() < 0.5 else path.rpartition("/")[2], content)]  # with its folder, or without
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
                    packed.writestr(f"{self.random.choice(('in', '..', 'C:'))}/{name}_{number}{cursed if number == 1 else ''}.tif", self.plane())
            content = bytearray(out.getvalue())
            if self.random.random() < 0.3:
                content[60 + self.random.randrange(200)] ^= 255
            found = [(f"{folder}{name}.zip", bytes(content))]
        elif kind == "open":  # names that can be read in two ways. In one sequence they all mean the same.
            pattern, found = self.rng.normal(size=(64, 60)), []
            for number in (1, 2):
                out = io.BytesIO()
                shown = (3 - number) * pattern if self.one_place else self.rng.normal(size=pattern.shape)
                tifffile.imwrite(out, (2000 + 300 * shown).astype(np.uint16), metadata=None)
                found.append((f"{folder}{name}_c{number}.tif", out.getvalue()))
            plan.append({"name": name, "sure": False, "files": [{"path": path, "colour": f"c{number}"} for number, (path, _) in enumerate(found, 1)]})
            return found
        elif kind == "copy of a folder" and there:
            return self.chosen_again(at, plan, f"{name} - Copy/")
        elif kind == "again" and any(self.files):
            of_all = [one["content"] for own in self.files for one in own if one["path"].endswith(".tif") and one["content"]]
            found = [(f"{folder}{name}.tif", self.random.choice(of_all or [self.plane()]))]
        elif kind == "joined":
            shape = {"imagej": True, "metadata": {"unit": "um"}, "resolution": (2, 2)}
            found = []
            for number in range(1, 4):
                out = io.BytesIO()
                tifffile.imwrite(out, self.rng.integers(1, 4000, (12, 14)).astype(np.uint16), **shape)
                found.append((f"{folder}{name}_{number}.tif", out.getvalue()))
            out = io.BytesIO()
            tifffile.imwrite(out, self.rng.integers(1, 4000, (12, 40)).astype(np.uint16), **shape)
            self.joined.append((digest_of(out.getvalue()), {digest_of(content) for _, content in found}))
            if self.random.random() < 0.5:
                self.later[at] = [(f"{folder}{name}_stitched.tif", out.getvalue())]
            else:
                found.append((f"{folder}{name}_stitched.tif", out.getvalue()))
            return found
        else:
            out = io.BytesIO()
            tifffile.imwrite(out, self.rng.integers(1, 4000, (self.random.choice((3, 4)), 12, 14)).astype(np.uint16), imagej=True,
                             metadata={"axes": "ZYX", "spacing": 1, "unit": "um"})
            found = [(f"{folder}{name}.tif", out.getvalue())]
        assert there is not None
        return [(path, self.broken(content) if content and self.random.random() < 0.08 else content) for path, content in found]

    def chosen_again(self, of: int, plan: list[dict], folder: str = "") -> list[tuple[str, bytes]]:
        """The files of an import once more, with what the screen says of them, and maybe with what was still missing."""
        old = {one["path"]: one["content"] for one in self.files[of] if not one["out"] and one["content"]}
        files = [*old.items(), *(self.later.get(of, ()) if self.random.random() < 0.5 else ())]
        plan += [{**one, "files": [{**file, "path": f"{folder}{file['path']}"} for file in one["files"]]} for one in self.plans[of] if {file["path"] for file in one["files"]} <= old.keys()]
        return [(f"{folder}{path}", content) for path, content in files]

    def broken(self, content):
        """Cut off, or of the same length with other bytes in it."""
        if self.random.random() < 0.6:
            return content[:self.random.choice((20, 200, len(content) // 2))]
        return content[:4] + bytes(len(content) - 4)

    # --- steps ---

    def announce(self, at: int, files, part=False):
        """Announce files, and send them, in both workspaces; ``part``: one of them stays on the way."""
        self.names["file"] += 1
        own = [{"path": path, "content": content, "modified": self.names["file"] * 100 + number, "late": False, "out": False} for number, (path, content) in enumerate(files)]
        self.put(at, own, self.random.choice([one for one in own if one["content"]] or [None]) if part else None)

    def put(self, at: int, own, late=None):
        body = [{"path": one["path"], "bytes": len(one["content"]), "modified": one["modified"]} for one in own]
        for side in self.sides:
            wid, client = side.bench.wid, side.bench.client
            if at == len(side.imports):
                side.imports.append(client.post(f"/v1/workspaces/{wid}/imports", headers=HEADERS, json={
                    "client_import_id": f"00000000-0000-4000-8000-{at:012}", "files": body, "plan": {"fields": self.plans[at]}}).json()["id"])
                numbers = range(len(own))
            else:
                answer = client.post(f"/v1/workspaces/{wid}/imports/{side.imports[at]}/files", headers=HEADERS, json={"files": body}).json()
                numbers = [one["number"] for one in answer]
            for number, one in zip(numbers, own, strict=True):
                if one is late:
                    one["late"] = True
                elif one["content"]:
                    assert send(client, wid, side.imports[at], number, one["content"]).status_code == 200
        if at == len(self.files):
            self.files.append([])
        self.files[at] += [one for one in own if not any(one is other for other in self.files[at])]

    def arrange(self, at: int, change=(), **body):
        for side in self.sides:
            rows = side.rows()
            answer = side.bench.arrange(side.view(at), change=[rows[key]["id"] for key in change], **body)
            assert answer.status_code == 202, answer.text

    def say(self, key: Picture, what: str, value: str):
        """The researcher says something of an image: its group, that it is left out, or that the outlines of it are good now."""
        for side in self.sides:
            row = side.rows()[key]
            with side.bench.store.transaction() as conn:
                if what == "group":
                    conn.execute(update(fields).where(fields.c.id == row["id"]).values(metadata={**row["metadata"], "condition": value}))
                    continue
                entries = {one["field_id"]: one for one in side.entries()}
                own = entries.get(row["id"], {"id": row["id"], "field_id": row["id"], "revision_id": None, "exclusion_reason": None})
                if what == "outlines":
                    value_ = f"{side.troubled}:{value}"
                    conn.execute(revisions.insert().values(id=value_, workspace_id=side.bench.wid, config={"field_ids": [row["id"]]}, state="succeeded", created=1.0))
                    own = {**own, "revision_id": value_}
                else:
                    own = {**own, "exclusion_reason": value or None}
                conn.execute(delete(workspace_selections).where(workspace_selections.c.workspace_id == side.bench.wid))
                conn.execute(workspace_selections.insert().values(workspace_id=side.bench.wid, version=1, entries=[*({**entries, row["id"]: own}).values()]))

    def step(self) -> set[Picture] | None:
        """One thing that a researcher does. The images that it is about, which may leave; None when any may that is held by a new one."""
        rows, at = self.calm.rows(), self.random.randrange(len(self.files))
        view, plan = self.calm.view(at), self.plans[at]
        what = self.random.choice(("add", "add", "add", "import", "form", "form", "one", "use", "use", "unuse", "unuse", "apart", "together", "together", "replan", "start",
                                   "come", "say", "say", "say", "out", "copy"))
        asked: set[Picture] | None = set()
        self.steps.append(what)
        if what == "add" or what == "import" and len(self.files) < 3:
            if what == "import":  # some of the files of another import again, and some more
                at = len(self.files)
                self.plans.append([])
                of = self.random.randrange(at)
                if self.random.random() < 0.5:
                    files = self.chosen_again(of, self.plans[at])
                else:
                    old = [one for one in self.files[of] if not one["out"] and one["content"]]
                    files = [(one["path"], one["content"]) for one in self.random.sample(old, self.random.randint(0, len(old)))]
                files += self.new_files(at) if self.random.random() < 0.6 or not files else []
            else:
                files = self.later.pop(at) if at in self.later and self.random.random() < 0.6 else self.new_files(at)
            before = len(self.plans[at])
            self.announce(at, files, self.random.random() < 0.15)
            if what == "add" and len(self.plans[at]) > before:
                self.arrange(at, plan={"fields": self.plans[at]})
            asked = None
        elif what in ("form", "one") and rows:
            key = self.random.choice(sorted(rows))
            reading = self.random.choice((None, {"heights": {"mode": "plane", "first": 1}}, {"heights": {"first": 0, "last": 1}}, {"axis": "colours"}, {"exported": "largest"}))
            for side in self.sides:
                side.bench.change({"field_id": side.rows()[key]["id"], "scope": "form" if what == "form" else "field", "reading": reading})
            asked = {other for other, row in rows.items() if row["import_form"] == rows[key]["import_form"]} if what == "form" else {key}
        elif what == "use" and view["aside"]:
            chosen = [one for one in view["aside"] if one["used"] or self.random.random() < 0.5]
            self.arrange(at, use=[one["id"] for one in chosen])
            asked = {*rows} if any(one["why"] == "instead" and not one["used"] for one in chosen) else set()  # also of another import
        elif what == "unuse" and any(one["used"] for one in view["aside"]):
            left = [one["id"] for one in view["aside"] if one["used"] and self.random.random() < 0.4]
            back = {tuple(part) for one in self.record(at)["found"]["aside"] if one["id"] in {other["id"] for other in view["aside"] if other["used"]} - {*left} for part in one["parts"]}
            self.arrange(at, use=left)
            asked = {key for key in rows if key[0] == at and back.issuperset(map(tuple, json.loads(key[1])))}
        elif what in ("apart", "together"):
            own = {key: json.loads(key[1]) for key in rows if key[0] == at}
            number = {file["place"]: number for number, file in enumerate(self.record(at)["files"])}
            if what == "apart" and (several := sorted(key for key, parts in own.items() if len(parts) > 1 and (rows[key]["made_of"].get("together") or {}).get("plan"))):
                asked = {self.random.choice(several)}
                self.unplan(at, {self.files[at][number[mark]]["path"] for key in asked for mark, _ in own[key]})
                self.arrange(at, change=asked, plan={"fields": plan})
            elif what == "together" and len(single := sorted(key for key, parts in own.items() if len(parts) == 1 and parts[0][0] in number and ".ome." not in parts[0][0])) > 1:
                asked = {*self.random.sample(single, self.random.randint(2, min(4, len(single))))}
                paths = [self.files[at][number[own[key][0][0]]]["path"] for key in sorted(asked)]
                if len({one["path"] for one in self.files[at]}) == len(self.files[at]):  # else the plan would mean another file by the name
                    self.names["joined"] += 1
                    self.unplan(at, {*paths})
                    plan.append({"name": f"put together {self.names['joined']}", "files": [{"path": path, "colour": f"c{turn}"} for turn, path in enumerate(paths, 1)]})
                    self.arrange(at, change=asked, plan={"fields": plan})
                else:
                    asked = set()
        elif what == "replan" and not plan:
            pass
        elif what == "replan":  # the names of all files, read in another way, and nobody has asked for an image: no one leaves
            self.replanned = True
            paths = [one["path"] for one in self.files[at] if one["path"].endswith(".tif")]
            self.random.shuffle(paths)
            self.arrange(at, plan={"fields": [{"name": f"x{turn}", "files": [{"path": path, "colour": f"w{place}"} for place, path in enumerate(paths[turn:turn + 2])]} for turn in range(0, len(paths), 2)]})
            if self.random.random() < 0.7:
                self.arrange(at, plan={"fields": plan})
            asked = None
        elif what == "come" and (late := [(number, one) for number, one in enumerate(self.files[at]) if one["late"] and not one["out"]]):
            number, one = self.random.choice(late)
            one["late"] = False
            for side in self.sides:
                assert send(side.bench.client, side.bench.wid, side.imports[at], number, one["content"]).status_code == 200
            asked = None
        elif what == "say" and rows:
            said = self.random.choice(("group", "group", "outlines", "left out"))
            self.names["said"] += 1
            self.say(self.random.choice(sorted(rows)), said, {"group": self.random.choice(("control", "treated")), "left out": self.random.choice(("dust", ""))}.get(said, str(self.names["said"])))
        elif what == "out" and (free := [number for number in self.calm.told(at)["numbers"] if not self.files[at][number]["out"]]):
            number = self.random.choice(free)
            answers = [side.bench.client.delete(f"/v1/workspaces/{side.bench.wid}/imports/{side.imports[at]}/files/{number}", headers=HEADERS) for side in self.sides]
            assert answers[0].status_code == answers[1].status_code, [answer.text for answer in answers]
            self.files[at][number]["out"] = answers[0].status_code == 200
        elif what == "copy" and (bad := [one for one in self.files[at] if len(one["content"]) > 200 and not any(one["content"][4:]) and not one["out"]]):
            one = self.random.choice(bad)  # copied from the microscope once more: its name, size and time are the same
            good = self.plane()
            one["content"] = good if len(good) == len(one["content"]) else one["content"]
            self.put(at, [one])
            asked = None
        if self.random.random() < 0.9:
            for side in self.sides:
                side.bench.start(side.imports[at])
        return asked

    def unplan(self, at: int, paths: set[str]):
        """The plan without these files. What it said of others that were to be one field with them is known only by their images then."""
        gone = [one for one in self.plans[at] if paths & {file["path"] for file in one["files"]}]
        self.plans[at][:] = [one for one in self.plans[at] if not any(one is other for other in gone)]
        self.replanned = self.replanned or len(gone) > 1 or bool({file["path"] for one in gone for file in one["files"]} - paths)

    def record(self, at):
        with self.calm.bench.store.read() as conn:
            return conn.execute(select(imports).where(imports.c.id == self.calm.imports[at])).mappings().one()

    # --- the computer ---

    def read(self):
        self.work(self.calm)
        if self.random.random() < 0.55:
            self.trouble = self.random.choice(("kill", "kill", "crash", "cancel", "no room", "held", "planes"))
            self.steps.append(self.trouble)
            before = self.troubled.rows()
            self.work(self.troubled, self.trouble)
            self.nothing_is_lost(before)
            for side in self.sides:  # whoever sees that something is missing starts the import again
                for iid in side.imports:
                    side.bench.start(iid)
                self.work(side)
        else:
            self.trouble = None
        self.work(self.troubled)

    def work(self, side: Side, trouble=None):
        """The worker does what is asked for."""
        store, settings = side.bench.store, side.bench.client.app.state.settings
        for _ in range(12):
            if (job := store.claim_import()) is None:
                break
            with self.in_the_way(trouble, job, store):
                try:
                    worker.run_import(store, settings, job, reader=Here())
                except Killed:
                    with store.transaction() as conn:
                        conn.execute(update(jobs).where(jobs.c.id == job["id"]).values(lease_until=0.0))
                    if self.random.random() < 0.5:
                        worker.forget_attempts(store)
            trouble = None
        else:
            raise AssertionError("it never ends")
        worker.forget_attempts(store)

    @contextlib.contextmanager
    def in_the_way(self, trouble, job, store):
        opened, plane_of, room, rmtree, chance = importing.open_images, importing.plane_of, importing.Reading.room, shutil.rmtree, self.random.random

        def cancelled():
            with store.transaction() as conn:
                conn.execute(update(jobs).where(jobs.c.id == job["id"]).values(state="cancelled"))

        def holds(place, within=None):
            if trouble == "held" and "stitched" not in place.name and chance() < 0.5:
                raise PermissionError(13, "used by another process")
            return opened(place, within)

        def fails(file, picture, c, z, t):
            if trouble == "planes" and "stitched" not in str(file.files) and chance() < 0.3:
                raise OSError(5, "Input/output error")
            return plane_of(file, picture, c, z, t)

        def has_room(self, needed):
            return room(self, needed) and (trouble != "no room" or not needed or needed > 1900 or chance() < 0.6)

        if trouble in ("kill", "crash", "cancel"):
            Here.trouble = (self.random.randrange(1, 60), cancelled if trouble == "cancel" else trouble)
        importing.open_images, importing.plane_of, importing.Reading.room = holds, fails, has_room
        try:
            yield
        finally:
            importing.open_images, importing.plane_of, importing.Reading.room, Here.trouble = opened, plane_of, room, None
            assert shutil.rmtree is rmtree

    # --- what is looked at ---

    def nothing_is_lost(self, before):
        """What was shown before is shown now, or was set aside for something that is there."""
        with self.troubled.bench.store.read() as conn:
            found = dict(conn.execute(select(imports.c.id, imports.c.found).where(imports.c.workspace_id == self.troubled.bench.wid)).all())
        there = {(key[0], *part) for key in self.troubled.rows() for part in json.loads(key[1])}
        there |= {(self.troubled.imports.index(iid), *part) for iid, one in found.items() for entry in one.get("aside", ()) for part in entry["parts"]}
        for key, row in before.items():
            lost = {(key[0], *part) for part in json.loads(key[1])} - there
            assert not lost, ("lost", row["display_name"], lost)

    def check(self, before, asked):
        calm, troubled = self.calm.images(), self.troubled.images()
        assert calm.keys() == troubled.keys(), {"only where all goes well": [calm[key]["name"] for key in calm.keys() - troubled.keys()],
                                                "only in the other one": [troubled[key]["name"] for key in troubled.keys() - calm.keys()]}
        for key, one in calm.items():
            other = troubled[key]
            assert one == other, (one["name"], {name: (one[name], other[name]) for name in one if name != "pixels" and one[name] != other[name]}, one["pixels"] == other["pixels"])
        for number in range(len(self.files)):
            assert self.calm.told(number) == self.troubled.told(number), number
        for side in self.sides:
            self.holds(side)
        self.only_what_was_asked_for(before, asked)
        self.no_place_is_there_twice(before)
        # (A file that was taken out is remembered by the image that lacks it, and what nobody has started is not read yet.)
        if len(self.files) == 1 and not any(one["out"] for one in self.files[0]) and self.calm.view(0)["state"] == "done":
            self.is_as_anew(calm)

    def holds(self, side: Side):
        """Nothing twice, one name for one id, every file is spoken of, and nothing lies on the disk that nobody needs."""
        rows = side.rows()
        with side.bench.store.read() as conn:
            records = {row["id"]: row for row in conn.execute(select(imports).where(imports.c.workspace_id == side.bench.wid)).mappings()}
            old = {row.id for row in conn.execute(select(replaced_fields.c.id).where(replaced_fields.c.workspace_id == side.bench.wid))}
            named = {name for config in conn.execute(select(revisions.c.config).where(revisions.c.workspace_id == side.bench.wid)).scalars() for name in config["field_ids"]}
        used = {(iid, key) for iid, record in records.items() for key in record["choices"].get("use", ())}
        free = {key: row for key, row in rows.items() if (row["import_id"], row["import_key"].partition(":")[2]) not in used}
        parts = [(key[0], *part) for key in free for part in json.loads(key[1])]
        assert len(set(parts)) == len(parts), "a picture is there twice"
        content = {key: {tuple(part) for part in row["made_of"]["content"]} for key, row in free.items()}
        twice = [(rows[one]["display_name"], rows[other]["display_name"]) for one in content for other in content if one != other and content[one] <= content[other]]
        assert not twice, ("the same bytes twice", twice)
        called = dict[str, str]()
        for row in rows.values():
            for one in row["image_info"]["reading"]["colours"]:
                if one.get("name"):
                    assert called.setdefault(one["channel_id"], one["name"]) == one["name"], (called, one)
        assert len(set(called.values())) == len(called), called
        for number, iid in enumerate(side.imports):
            record, view = records[iid], side.view(number)
            spoken = {place for key in rows if key[0] == number for place, _ in json.loads(key[1])}
            spoken |= {place for one in record["seen"].values() if any(picture["key"] in {row["import_key"].partition(":")[2] for row in rows.values()} for picture in one.get("pictures", ()))
                       for place in one["files"]}
            told = {number for name in ("aside", "without") for one in record["found"].get(name, ()) for number in one["numbers"]}
            for place, file in enumerate(record["files"] if view["state"] == "done" else ()):
                if place not in record["choices"].get("out", ()):
                    assert place in told or any(mark == file["place"] or mark.startswith(f"{file['place']}/") for mark in spoken), ("nothing is said of", file["path"])
            assert view["state"] in ("done", "receiving") and view["progress"]["files"] == len(record["files"]) - len(record["choices"].get("out", ()))
            if {"change", "back"} & record["choices"].keys():  # only what may be possible another time is still to be done
                assert {"disk_full", "held", "failed", "time", "memory"} & {one["why"] for one in view["without_picture"]}, record["choices"]
        folder = side.bench.store.root / "workspaces" / side.bench.wid / "fields"
        there = {path.name for path in folder.iterdir()} if folder.is_dir() else set()
        assert {row["id"] for row in rows.values()} <= there <= {row["id"] for row in rows.values()} | old & named, "files that nobody needs"
        assert not list((side.bench.store.root / "runs").iterdir())

    def only_what_was_asked_for(self, before, asked):
        """An image that is there stays, with all that was said of it, unless the step was about it, or a new one holds all that it holds."""
        now, said = self.calm.rows(), self.calm.said()
        content = [{tuple(part) for part in row["made_of"]["content"]} for row in now.values()]
        for key, (row, about) in before.items():
            if key in now and (now[key]["id"] == row["id"] or key in (asked or ())):
                assert said[now[key]["id"]] == about or key in (asked or ()) and said[now[key]["id"]][::2] == about[::2], ("said of it", row["display_name"], about, said[now[key]["id"]])
                assert now[key]["display_name"] == row["display_name"] or key in (asked or ())
                continue
            held = {tuple(part) for part in row["made_of"]["content"]}
            assert key in (asked or ()) or any(held < other for other in content), ("nobody has asked for", row["display_name"], sorted(one["display_name"] for one in now.values()))

    def no_place_is_there_twice(self, before):
        """A joined picture and a tile of it are never both made images, where they lie in one folder, unless the researcher uses one of
        them beside the other."""
        with self.calm.bench.store.read() as conn:
            records = conn.execute(select(imports.c.id, imports.c.seen, imports.c.choices).where(imports.c.workspace_id == self.calm.bench.wid)).mappings().all()
        used = {(row["id"], key) for row in records for key in row["choices"].get("use", ())}
        homes = [{one["content"][0][0] for one in pictures if len(one["content"]) == 1} for pictures in self.folders(records)]
        there = {row["made_of"]["content"][0][0]: (key, row) for key, row in self.calm.rows().items() if len(row["made_of"]["content"]) == 1}
        for whole, tiles in self.joined:
            for tile in tiles & there.keys() if whole in there else ():
                (one, row), (other, whole_) = there[tile], there[whole]
                chosen = {(each["import_id"], each["import_key"].partition(":")[2]) for each in (row, whole_)} & used
                assert chosen or one in before and other in before or not any({whole, tile} <= home for home in homes), ("a tile beside its joined picture", row["display_name"], whole_["display_name"])

    @staticmethod
    def folders(records):
        """The pictures that lie together, of each folder of each import."""
        found = dict[tuple[str, str], list[dict]]()
        for record in records:
            for one in record["seen"].values():
                for picture in one.get("pictures", ()):
                    found.setdefault((record["id"], picture["home"]), []).append(picture)
        return found.values()

    def is_as_anew(self, images):
        """An import of the same files with the same plan and choices, in a workspace of its own: what is an image in both is the same, and
        every picture of the one is an image of the other, or set aside there. When the plan has changed, what it says of the names is known
        only by the images that stay: then the way to read and the values are compared."""
        store, wid, iid = self.calm.bench.store, "fresh", self.calm.imports[0]
        with store.transaction() as conn:
            space = dict(conn.execute(select(workspaces).where(workspaces.c.id == self.calm.bench.wid)).mappings().one())
            record = dict(conn.execute(select(imports).where(imports.c.id == iid)).mappings().one())
            conn.execute(workspaces.insert().values(**{**space, "id": wid}))
            conn.execute(imports.insert().values(**{**record, "id": "f" * 32, "workspace_id": wid, "found": {}, "seen": {}, "revised": 0, "progress": {"files": len(record["files"]), "bytes": 1}}))
            conn.execute(jobs.insert().values(id="fresh", workspace_id=wid, revision_id="f" * 32, kind="import", state="queued", payload={"again": 1}, created=1.0, attempts=0))
        root = store.root / "workspaces"
        shutil.copytree(root / self.calm.bench.wid / "imports" / iid[:8], root / wid / "imports" / ("f" * 8))
        fresh = Side(Lab(self.calm.bench.client, store, wid), False, ["f" * 32])
        try:
            self.work(fresh)
            anew = fresh.images()
            with store.read() as conn:
                assert conn.execute(select(jobs.c.state).where(jobs.c.id == "fresh")).scalar_one() == "succeeded"
                found = [conn.execute(select(imports.c.found).where(imports.c.id == one)).scalar_one() for one in (iid, "f" * 32)]
            aside = [{tuple(part) for entry in one["aside"] for part in entry["parts"]} for one in found]
            failed = [{mark for entry in one["without"] for mark in entry["marks"]} for one in found]
        finally:
            with store.transaction() as conn:
                for table in (fields, imports, jobs, attempts):
                    conn.execute(delete(table).where(table.c.workspace_id == wid))
                conn.execute(delete(workspaces).where(workspaces.c.id == wid))
            shutil.rmtree(root / wid)
        kept = {path.partition(" / ")[0] for _, kept, path in self.calm.told(0)["without"] if kept}
        for key in images.keys() & anew.keys():
            one, other = (({name: value for name, value in of[key].items() if name not in ("name", "said")}) for of in (images, anew))
            for facts in (one["facts"], other["facts"]):
                facts.pop("how", None)
            if self.replanned:
                if one["facts"]["form"] != other["facts"]["form"]:  # it is read as was chosen for that
                    continue
                one, other = ({"way": of["way"], "pixels": sorted(of["pixels"])} for of in (one, other))
            if images[key]["facts"]["sources"][0]["path"] not in kept:  # else it stays as it was read before
                assert one == other, (images[key]["name"], {name: (one[name], other[name]) for name in one if name != "pixels" and one[name] != other[name]})
        shown = [{tuple(part) for key in of for part in json.loads(key[1])} for of in (images, anew)]
        for one, other in ((0, 1), (1, 0)):
            lost = {part for part in shown[one] - shown[other] - aside[other] if part[0] not in failed[other]}
            assert not lost, ("an image only in the " + ("fresh one" if one else "old one"), lost)


@pytest.fixture
def bench(lab, monkeypatch):  # noqa: F811
    room = importing.Reading.room
    monkeypatch.delenv("CYTELLECT_FIJI_EXECUTABLE", raising=False)
    monkeypatch.setattr(importing.readers, "_general", None)
    monkeypatch.setattr("cytellect_analysis.import_sets.WAITS", (0.0,))
    monkeypatch.setattr(importing.Reading, "room", lambda self, needed: needed < ROOM and room(self, needed))
    monkeypatch.setattr(worker, "RESERVE_BYTES", 0)
    monkeypatch.setattr(worker, "Reader", Here)
    for name in ("PROGRESS_SECONDS", "FOUND_SECONDS", "SEEN_SECONDS"):  # all is saved after each word of the reading
        monkeypatch.setattr(worker, name, 0.0)
    return Lab(*lab)


def played(bench, seed, tmp_path, steps=7):
    play = Play(bench, seed, tmp_path)
    try:
        play.plans.append([])
        play.announce(0, play.new_files(0))
        for side in play.sides:
            side.bench.start(side.imports[0])
        play.read()
        play.check({}, None)
        for _ in range(steps):
            said = play.calm.said()
            before = {key: (row, said[row["id"]]) for key, row in play.calm.rows().items()}
            asked = play.step()
            if play.steps[-1] == "say":
                said = play.calm.said()
                before = {key: (row, said[row["id"]]) for key, row in play.calm.rows().items()}
            play.read()
            play.check(before, asked)
    except Exception as problem:
        problem.add_note(f"seed {seed}, steps {play.steps}")
        raise
    return play


@pytest.mark.parametrize("seed", range(FIRST, LAST))
def test_whatever_is_done_and_whatever_gets_in_the_way(bench, tmp_path, seed):
    played(bench, seed, tmp_path)
