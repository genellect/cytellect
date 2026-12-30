"""What an import does in the database (docs/generic-regions.md, "Imports"): which files are to be read, the row of an image as soon as it
was read, the progress, and at the end of a reading the exchange of images in one step.

The files themselves are opened elsewhere: by the worker on a PC (cytellect_worker.imports, Pass), by a container in the Web service. What
goes to and fro is plain JSON, and nothing is remembered here between two calls but what load() reads: the Web service makes a Book for
each request.
"""
import contextlib
import json
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from typing import Any, Protocol

from cytellect_analysis.region_contracts import RegionFieldMetadata
from sqlalchemy import bindparam, delete, select, update

from .channel_assignments import assignments_at, entries_of, said_by_person
from .db import (
    FIELD_ORDER,
    fields,
    imports,
    in_pieces,
    jobs,
    next_position,
    replaced_fields,
    revisions,
    workspaces,
)
from .imports import picture_key
from .replacement import Back, Moves, carry_over, inherited, said_of

NOTHING_SAID = RegionFieldMetadata().model_dump(mode="json")  # of an image: neither condition nor sample
PIXELS = ("channel_arrays", "outline_arrays")  # what says which pixels an image has
type Part = tuple[str, int]  # a file, and the number of the picture in it


class GivenBack(Exception):
    """The import was cancelled or its workspace deleted, or this worker ends."""


class ImageFiles(Protocol):
    """Where the files are, those that were chosen and those of the images."""

    def arrived(self, record: Mapping[str, Any]) -> Collection[int]:
        """The numbers of the chosen files that are there whole."""

    def there(self, row: Mapping[str, Any]) -> bool:
        """Whether the files of an image that others took the place of are still there."""

    def put(self, row: Mapping[str, Any]) -> dict[str, Any]:
        """The files of an image go to their place, just before its row is written. What the row says of the place."""

    def settled(self, fid: str) -> None:
        """Its row is written."""

    def drop(self, fid: str) -> None:
        """Nobody needs the files of this image."""


class Book:
    """An import as the database has it, for the attempt that reads it (``job``, with its lease)."""

    def __init__(self, store: Any, job: Mapping[str, Any], images: ImageFiles):
        self.store, self.job, self.images = store, job, images
        self.load()

    def ended(self, conn, more: bool, over: bool) -> None:
        """Called in the transaction of each end. ``over``: with it the job ends, so that nothing is asked of a job that has ended."""
        if over:
            conn.execute(update(jobs).where(jobs.c.id == self.job["id"]).values(state="succeeded", error=None, lease_until=0))

    def load(self) -> None:
        iid = self.job["revision_id"]
        with self.store.read() as conn:
            self.record = dict(conn.execute(select(imports).where(imports.c.id == iid)).mappings().one())
            wid = self.record["workspace_id"]
            # In their order: the colours of the first images name those of the others.
            self.rows = [dict(row) for row in conn.execute(select(fields).where(fields.c.workspace_id == wid).order_by(*FIELD_ORDER)).mappings()]
            self.former = {row["id"]: dict(row) for row in conn.execute(
                select(replaced_fields).where(replaced_fields.c.workspace_id == wid, replaced_fields.c.import_id.is_not(None))
                .order_by(replaced_fields.c.replaced_at, replaced_fields.c.id)).mappings()}
            self._used = {(row.id, key) for row in conn.execute(select(imports.c.id, imports.c.choices).where(imports.c.workspace_id == wid).order_by(imports.c.id))
                          for key in row.choices.get("use", ())}
            self.forms = self._forms(conn)
            self.given = entries_of(said_by_person(assignments_at(conn, wid)))
            self._started = (conn.execute(select(jobs.c.payload).where(jobs.c.id == self.job["id"])).scalar_one() or {}).get("again", 0)

    def _forms(self, conn) -> dict[str, Any]:
        return conn.execute(select(workspaces.c.readings).where(workspaces.c.id == self.record["workspace_id"])).scalar_one() or {}

    def base(self) -> dict[str, Any]:
        """What is known when a reading begins. It is given back at the end (finish)."""
        own = [row for row in self.rows if row["import_id"] == self.record["id"]]
        return {
            **{name: self.record[name] for name in ("revised", "listed", "choices", "found", "seen")}, "forms": self.forms, "started": self._started,
            "marks": {file["place"]: number for number, file in enumerate(self.record["files"])}, "passing": any(row["made_of"]["read"]["passing"] for row in own),
            "pixels": {row["id"]: {name: row["image_info"].get(name) for name in PIXELS} for row in self.former.values()}}

    # --- the request ---

    def request(self, ready: Mapping[str, Mapping[str, Any]], made: Mapping[str, str]) -> dict[str, Any]:
        """What the reading needs to know, but for the places on its computer. Only files that have arrived whole are read. ``ready``:
        images that are read and wait for the end, ``made``: those that were added since the last end, both by their pictures."""
        iid, choices = self.record["id"], self.record["choices"]
        files, coming, out = list[dict[str, Any]](), dict[int, str](), set(choices.get("out", ()))
        there = self.images.arrived(self.record)
        for number, file in enumerate(self.record["files"]):
            if number in out:
                continue
            if file["bytes"] and number not in there:
                coming[number] = file["path"]
            else:
                files.append({"path": file["path"], "bytes": file["bytes"], "mark": file["place"],
                              "number": number, "copy": file.get("copy", 0)})
        outside = [{"why": "not_received", "path": path, "marks": [self.record["files"][number]["place"]], "numbers": [number]} for number, path in coming.items()]
        asked = {**dict.fromkeys(choices.get("change", ()), "change"), **dict.fromkeys(choices.get("back", ()), "back")}
        new = {*made.values()}
        rows = [{**told_of(row), "asked": asked.get(row["id"], ""), "new": row["id"] in new, "waits": False} for row in self.rows if row["import_id"] == iid]
        return {
            "import_id": iid, "files": files, "coming": coming, "plan": self.record["plan"], "use": choices.get("use", []), "forms": self.forms,
            "single": choices.get("fields", {}), "known": list({json.dumps(one): one for row in self.rows if (one := brief(row["image_info"], self.given(row["id"])))}.values()),
            "rows": [*rows, *({**told_of(self.row(found)), "asked": "", "new": True, "waits": True} for found in ready.values())],
            "others": [{"id": row["id"], "name": row["display_name"] or "", "content": content_of(row), "bytes": bytes_of(row),
                        "used": row["import_key"] is not None and (row["import_id"], picture_key(row)) in self._used} for row in self.rows if row["import_id"] != iid],
            "former": [{**told_of(row), "own": row["import_id"] == iid, "left_for": self._left_for(row), "parts": row["made_of"]["parts"], "content": row["made_of"]["content"],
                        "words": row["made_of"].get("words", ""), "there": self.images.there(row)} for row in self.former.values() if not row["made_of"]["read"]["passing"]],
            "set_aside": self._set_aside(),
            "copies": [one["id"] for one in self.record["found"].get("aside", ()) if one["why"] in ("copy", "instead")],
            "outside": outside}

    def _set_aside(self) -> list[dict[str, Any]]:
        """What the imports of the workspace set aside, with the images that show it: the same bytes are set aside for these again, also in
        another import, and when the plan says something else of their names. (What waits for images of this import, it finds by itself.)"""
        iid = self.record["id"]
        by_key = {(row["import_id"], picture_key(row)): row for row in self.rows if row["import_id"] is not None}
        by_id, told = {row["id"]: row for row in self.rows}, list[dict[str, Any]]()
        for own, aside in self._aside():
            for one in aside:
                images = [*(by_key.get((own, key)) for key in one["instead"]), *(by_id.get(fid) for fid in one["others"])]
                there = [{"id": row["id"], "made_of": row["made_of"]} for row in images if row is not None and row["made_of"]]
                if there and one["content"] and one["why"] not in ("copy", "regions", *(("instead",) if own == iid else ())):
                    told.append({"why": one["why"], "content": one["content"], "images": there})
        return told

    def _aside(self) -> list[tuple[str, Sequence[Mapping[str, Any]]]]:
        """What each import of the workspace says of the pictures that it set aside."""
        with self.store.read() as conn:
            saved = conn.execute(select(imports.c.id, imports.c.found).where(imports.c.workspace_id == self.record["workspace_id"]).order_by(imports.c.id)).all()
        return [(own, found.get("aside", ())) for own, found in saved]

    def _left_for(self, row: Mapping[str, Any]) -> dict[str, Any] | None:
        """The image of another import that has the place of one of this import now, and what this was to that."""
        name, there, passed = row["replaced_by"], {one["id"]: one["import_id"] for one in self.rows}, set[str]()
        while name in self.former and name not in passed:
            passed.add(name)
            name = self.former[name]["replaced_by"]
        if row["import_id"] != self.record["id"] or name not in there or there[name] == row["import_id"]:
            return None
        return {"id": name, "why": (row["said"] or {}).get("left", "copy")}

    # --- while it is read ---

    def changes(self) -> dict[str, Any] | None:
        """What was asked for by now, to be compared with `base`. None where there is no such import any more."""
        with self.store.read() as conn:
            now = conn.execute(select(imports.c.revised, imports.c.listed, imports.c.choices).where(imports.c.id == self.record["id"])).first()
        return None if now is None else {"revised": now.revised, "listed": now.listed, "out": now.choices.get("out", [])}

    def _progress(self, conn, read: int, now: str | None) -> dict[str, Any]:
        saved = conn.execute(select(imports.c.progress).where(imports.c.id == self.record["id"])).scalar_one()
        return {**{key: value for key, value in saved.items() if key != "now"}, "read": min(read, saved["files"]), **({"now": now} if now else {})}

    def save(self, read: int | None, now: str | None = None, **values: Any) -> None:
        """The progress (``read``: files that are done with, ``now``: the one that is open), and what was found and seen so far."""
        with self.store.transaction() as conn:
            self._leased(conn)
            if read is not None:
                values["progress"] = self._progress(conn, read, now)
            conn.execute(update(imports).where(imports.c.id == self.record["id"]).values(**values))

    def add(self, found: Mapping[str, Any], read: int, now: str | None) -> None:
        """An image that takes the place of no other is there at once. The same once more changes nothing."""
        former, row = self.former.get(found["back"]) if found["back"] else None, self.row(found)
        row |= self.images.put(row)
        with self.store.transaction() as conn:
            self._leased(conn)
            if conn.execute(select(fields.c.id).where(fields.c.id == row["id"])).first() is None:
                row["position"] = next_position(conn, self.record["workspace_id"])
                conn.execute(delete(replaced_fields).where(replaced_fields.c.id == row["id"]))
                conn.execute(fields.insert().values(**row))
                self._there_now(conn, row["id"])
                if former is not None:
                    carry_over(conn, self.record["workspace_id"], Moves({}), {row["id"]: row}, {row["id"]: self._back(found, former, False)})
            conn.execute(update(imports).where(imports.c.id == self.record["id"]).values(progress=self._progress(conn, read, now)))
        self.images.settled(row["id"])
        self.rows.append(row)

    def _there_now(self, conn, fid: str) -> None:
        """This image has its row, in the transaction that writes it."""

    def _leased(self, conn) -> None:
        """Nothing is written for a job that another worker has, or that nobody wants any more."""
        job = conn.execute(select(jobs.c.id).where(jobs.c.id == self.job["id"], jobs.c.lease == self.job["lease"], jobs.c.state == "running",
                                                   jobs.c.lease_until > self.store.now(conn))).first()
        if job is None or not self.store.workspace_is_live(
                conn.execute(select(workspaces).where(workspaces.c.id == self.record["workspace_id"])).mappings().first()):
            raise GivenBack

    def row(self, found: Mapping[str, Any]) -> dict[str, Any]:
        """The row of an image. One that comes back has its own."""
        former = self.former.get(found["back"]) if found["back"] else None
        info = found["image_info"] or (former and former["image_info"]) or {}
        if former is not None and former["image_info"]["shape"] == info["shape"]:  # with the pixel size that was entered for it
            info = {**info, **{name: former["image_info"][name] for name in ("calibration", "calibration_history") if name in former["image_info"]}}
        reading = info["reading"]
        return {
            "id": found["id"], "workspace_id": self.record["workspace_id"], "synthetic": False, "client_upload_id": None, "upload_fingerprint": None,
            "metadata": former["metadata"] if former else NOTHING_SAID, "image_info": info,
            "display_name": former["display_name"] if former and found["returns"] else found["name"], "import_id": self.record["id"], "import_key": f"{found['way']}:{found['key']}",
            "import_form": found["form"], "import_path": found["path"],
            # The colour that is most like nuclei stands here and not in the record of the reading, which no earlier version opens with a field
            # that it does not know. An image that comes back unread keeps its own.
            "made_of": {**({"nuclei_likely": likely} if not found["image_info"] and former and (likely := former["made_of"].get("nuclei_likely")) else {}),
                        **found["made_of"], "read": {
                "lacks": sum(len(lost["planes"]) for lost in reading.get("not_read", ())), "passing": found["passing"],
                "colours": [[one["number"], one["channel_id"], "apart" if one.get("apart") else one.get("matched", "new")] for one in reading["colours"]]}}}

    @staticmethod
    def _back(found: Mapping[str, Any], former: Mapping[str, Any], same: bool) -> Back:
        """What was said of an image that comes back. Of one with other pixels its outlines do not hold any more."""
        said = former["said"] or {}
        if not found["returns"]:
            said = Moves({former["id"]: [found["id"]]}).document(said)
            entry = said.get("selection") and {**said["selection"], "id": found["id"], "revision_id": None, "target_revisions": None}
            said = {**said, "selection": entry, "settings": [one for one in said.get("settings", ()) if one["at"][:1] != ["backgrounds"]]}
        return Back(said, same)

    # --- the end ---

    def finish(self, end: Mapping[str, Any], alive: Callable[[], object] = lambda: None) -> bool:
        """What was read takes the place of what was there, in one step, and with the ``last`` reading the job ends. True when more
        was asked for meanwhile: then the import is read once more, and these are the images that are there. ``end`` (Pass.finish): what
        was known when it began, the images that waited for this moment, and what it says of all files."""
        return self.exchange(self.planned(end), alive)

    def planned(self, end: Mapping[str, Any]) -> dict[str, Any]:
        """Which image takes the place of which, and what is said of them now, by their numbers. The database is not asked."""
        iid, told, came = self.record["id"], end["told"], end["came"]
        ids = {**end["made"], **{found["key"]: found["id"] for found in came}}
        gone = {str(one["id"] or ids[one["key"]]): one for one in told["gone"] if one["id"] or one["key"] in ids}
        heirs = {fid: [ids[key] for key in one["heirs"] if key in ids] for fid, one in gone.items()}
        before, new = {row["id"]: row for row in self.rows}, {found["id"]: self.row(found) for found in came}
        said = {one["id"] or ids[one["key"]]: one for told_ in told["sets"].values() for one in told_["fields"] if one["id"] or one["key"] in ids}
        facts = {fid: one["facts"] for fid, one in said.items() if fid in new and with_facts(new[fid]["image_info"], one["facts"]) != new[fid]["image_info"]}
        changed = {fid: {"name": one["name"], "facts": one["facts"]} for fid, one in said.items() if fid in before and fid not in gone and (
            with_facts(before[fid]["image_info"], one["facts"]) != before[fid]["image_info"] or one["name"] != before[fid]["display_name"])}
        shown = {**{picture_key(row): fid for fid, row in before.items() if row["import_id"] == iid and fid not in gone}, **ids}
        by = {fid: one["instead"] or {"id": None, "key": None} for fid, one in gone.items()}
        return {
            **{name: end[name] for name in ("last", "base", "came", "found", "seen", "read")}, "open": told["open"], "heirs": heirs, "facts": facts, "changed": changed,
            "gone": {fid: {"why": one["why"], "instead": next(iter(heirs[fid]), None) or by[fid]["id"] or shown.get(by[fid]["key"])} for fid, one in gone.items()},
            # Images of this import now that were of another one before.
            "returned": [{"of": former["import_id"], "key": picture_key(former), "name": row["display_name"]} for row in (*self.rows, *new.values())
                         if (former := self.former.get(row["id"])) and row["import_id"] == iid and former["import_id"] != iid]}

    def exchange(self, plan: Mapping[str, Any], alive: Callable[[], object] = lambda: None) -> bool:
        """What was planned, in one step."""
        iid, wid, last, base, came, gone, heirs, changed = (self.record["id"], self.record["workspace_id"], *(plan[name] for name in (
            "last", "base", "came", "gone", "heirs", "changed")))
        new = self._new(plan, alive)
        with self.store.transaction() as conn:
            if (answer := self._answered(conn)) is not None:
                return answer
            self._leased(conn)
            old = self._leaving(conn, gone)
            elsewhere = self._of_other_imports(conn, old, gone, heirs, new, plan["returned"])
            left = Moves({fid: heirs[fid] for fid in old}).made_of
            moves, back = self._moves(came, heirs, left, old, new)
            rows = {**old, **new}
            for name, sources in moves.made_of.items():
                rows[name] = {**rows[name], **inherited([rows[one] for one in sources], rows[name], again=name in back)}
            for name in back.keys() - moves.made_of.keys():
                rows[name] = {**rows[name], "metadata": last_said([rows[fid]["metadata"] for fid in left.get(name, ())], rows[name]["metadata"])}
            said = {fid: one if old[fid]["import_id"] == iid else {**one, "left": gone[fid]["why"]} for fid, one in said_of(conn, wid, old).items()}
            places = order_of(self._standing(conn, old, heirs, new), old, heirs, new)
            rows |= {fid: {**rows[fid], "position": position} for fid, position in places.items() if fid in new}
            written(conn, [{"field": fid, "position": position} for fid, position in places.items() if fid not in new])
            self._come(conn, {fid: rows[fid] for fid in new}, new, plan["facts"])
            if old:
                self._leave(conn, old, {fid: gone[fid]["instead"] for fid in old}, said)
            if old or back:
                carry_over(conn, wid, moves, rows, back)
            for some in in_pieces(changed):
                written(conn, [{"field": fid, "display_name": changed[fid]["name"], "image_info": with_facts(row["image_info"], changed[fid]["facts"]),
                                "made_of": {**row["made_of"], "other_size": changed[fid]["facts"]["other_size"] or []}} for fid, row in self._full(conn, some).items() if row["import_id"] == iid])
            for other, found in elsewhere.items():
                conn.execute(update(imports).where(imports.c.id == other).values(found=found))
            now_ = conn.execute(select(imports.c.revised, imports.c.choices, imports.c.version).where(imports.c.id == iid)).one()
            more = now_.revised != base["revised"] or self._forms(conn) != base["forms"]
            choices = self._choices(now_.choices, plan, old, new, moves)
            conn.execute(update(imports).where(imports.c.id == iid).values(
                found=plan["found"], progress=self._progress(conn, plan["read"], None), choices=choices, **({"seen": plan["seen"]} if "seen" in plan else {}),
                version=now_.version + (choices.get("use") != now_.choices.get("use"))))
            self.ended(conn, more, last and not more)
        for fid in new:
            self.images.settled(fid)
        self._without_pixels({*old, *(fid for fid, row in self.former.items() if row["import_id"] == iid and fid not in new and self.images.there(row))}, alive)
        return more

    def _answered(self, conn) -> bool | None:
        """What this same end was told before, where it may be asked twice."""
        return None

    def _new(self, plan: Mapping[str, Any], alive: Callable[[], object]) -> dict[str, dict[str, Any]]:
        """The rows of the images that waited, whose files go to their place."""
        new = {found["id"]: self.row(found) for found in plan["came"]}
        for fid, row in new.items():
            new[fid] = {**row, "image_info": with_facts(row["image_info"], plan["facts"][fid])} if fid in plan["facts"] else row
            new[fid] |= self.images.put(new[fid])
            alive()
        return new

    def _leaving(self, conn, gone: Iterable[str]) -> dict[str, dict[str, Any]]:
        """The images that leave."""
        return self._full(conn, gone)

    def _come(self, conn, rows: Mapping[str, Mapping[str, Any]], before: Mapping[str, Mapping[str, Any]], facts: Mapping[str, Mapping[str, Any]]) -> None:
        """Write the new images. ``before``: as they were read (_new), ``facts``: of those that something else is said of since."""
        for some in in_pieces(rows):
            conn.execute(delete(replaced_fields).where(replaced_fields.c.id.in_(some)))
            conn.execute(fields.insert(), [rows[fid] for fid in some])

    def _leave(self, conn, old: Mapping[str, Mapping[str, Any]], instead: Mapping[str, str | None], said: Mapping[str, Mapping[str, Any]]) -> None:
        now = self.store.now(conn)
        conn.execute(replaced_fields.insert(), [{**row, "replaced_by": instead[fid], "replaced_at": now, "said": said[fid]} for fid, row in old.items()])
        for some in in_pieces(old):
            conn.execute(delete(fields).where(fields.c.id.in_(some)))

    def _standing(self, conn, old: Mapping[str, Mapping[str, Any]], heirs: Mapping[str, list[str]], new: Collection[str]) -> list[tuple[str, int | None]]:
        """The images whose places have to be known: those that leave, when one new one stands for each of them, else all of the workspace."""
        first = dict[str, str]()
        for fid in old:
            for name in heirs[fid]:
                first.setdefault(name, fid)
        if len({*first.values()}) == len(first) == len(new) and all(row["position"] is not None for row in old.values()):
            return [(fid, row["position"]) for fid, row in old.items()]
        rows = conn.execute(select(fields.c.id, fields.c.position).where(fields.c.workspace_id == self.record["workspace_id"]).order_by(*FIELD_ORDER))
        return [(row.id, row.position) for row in rows]

    def _full(self, conn, ids: Iterable[str], columns: Sequence[str] = ()) -> dict[str, dict[str, Any]]:
        """Images as they are now, in their order: the researcher may have said something of them since the reading began. ``columns``: no
        others are needed."""
        rows = [dict(row) for some in in_pieces(ids) for row in conn.execute(select(*(fields.c[name] for name in columns or fields.c.keys())).where(
            fields.c.id.in_(some), fields.c.workspace_id == self.record["workspace_id"]).order_by(*FIELD_ORDER)).mappings()]
        return {row["id"]: row for row in sorted(rows, key=lambda row: (row["position"] is None, row["position"] or 0, row["id"]))}

    def _moves(self, came: Iterable[Mapping[str, Any]], heirs: Mapping[str, list[str]], left: Mapping[str, list[str]], old: Mapping[str, Mapping[str, Any]],
               new: Mapping[str, Mapping[str, Any]]) -> tuple[Moves, dict[str, Back]]:
        """Which new image takes over what was decided about which old one. One that comes back in the place of the same picture, or of all
        its parts, takes over what was decided last, and only its outlines are its own. One that comes back as a part of what leaves has
        its own state: of a whole nobody has said what holds for each of its parts."""
        back = dict[str, Back]()
        for found in came:
            if former := self.former.get(found["back"]) if found["back"] else None:
                leaves = [parts_of(old[fid]) for fid in left.get(found["id"], ())]
                back[found["id"]] = self._back(found, former, bool(leaves) and all(parts <= parts_of(new[found["id"]]) for parts in leaves))
        return Moves({fid: [name for name in heirs[fid] if name not in back or back[name].same] for fid in old}), back

    def _of_other_imports(self, conn, old: Mapping[str, Mapping[str, Any]], gone: Mapping[str, Mapping[str, Any]], heirs: Mapping[str, list[str]],
                          new: Mapping[str, Mapping[str, Any]], returned: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
        """What other imports of the workspace say now of files whose image leaves for one of this import, or came back as one of this
        import. Only one import of a workspace is read at a time: nobody else writes this."""
        left = {fid: row for fid, row in old.items() if row["import_id"] not in (None, self.record["id"]) and heirs.get(fid)}
        asked = {row["import_id"] for row in left.values()} | {one["of"] for one in returned}
        if not asked:
            return {}
        saved = conn.execute(select(imports.c.id, imports.c.files, imports.c.found).where(
            imports.c.id.in_(asked), imports.c.workspace_id == self.record["workspace_id"]).order_by(imports.c.id)).mappings().all()
        now = {frozenset(map(tuple, row["made_of"]["content"])): row["display_name"] for row in new.values()}
        found = {}
        for record in saved:
            numbers = {file["place"]: number for number, file in enumerate(record["files"])}
            came = {one["key"]: one["name"] for one in returned if one["of"] == record["id"]}
            leave = {picture_key(row): {
                "id": picture_key(row), "path": row["import_path"], "picture": row["made_of"].get("picture"), "why": gone[fid]["why"], "count": 1,
                "of": new[heirs[fid][0]]["display_name"], "instead": [], "parts": row["made_of"]["parts"], "set": f"{fid} left",
                "content": row["made_of"]["content"], "others": heirs[fid][:1],
                "numbers": sorted({numbers[place] for place, _ in row["made_of"]["parts"] if place in numbers})} for fid, row in left.items() if row["import_id"] == record["id"]}
            there = [{**one, "why": "copy", "of": name} if (name := came.get(one["id"]) or one["why"] == "instead" and now.get(frozenset(map(tuple, one["content"])))) else one
                     for one in record["found"].get("aside", ()) if one["id"] not in leave]
            found[record["id"]] = {**record["found"], "aside": [*there, *leave.values()]}
        return found

    def _choices(self, choices: Mapping[str, Any], plan: Mapping[str, Any], old: Mapping[str, Mapping[str, Any]], new: Mapping[str, Mapping[str, Any]],
                 moves: Moves) -> dict[str, Any]:
        """What was chosen for single pictures, by the pictures that there are now. What was asked for once is done with the last reading,
        except what may be possible another time."""
        keys = {fid: picture_key(row) for fid, row in (*old.items(), *new.items()) if row["import_id"] == self.record["id"]}
        use, before = set(choices.get("use", ())), plan["base"]["choices"].get("fields", {})
        # A new image was read as it was chosen for those whose place it takes. (Nothing that was chosen meanwhile is lost.)
        single = {**choices.get("fields", {}), **{found["key"]: found["chosen"] for found in plan["came"] if found["chosen"] is not None
                                                  and choices.get("fields", {}).get(found["key"]) == before.get(found["key"])}}
        use |= {keys[name] for fid in old if keys.get(fid) in use for name in moves.heirs[fid] if name in keys and parts_of(old[fid]) < parts_of(new[name])}
        asked = {name: [fid for fid in choices.get(name, ()) if fid not in old and (
            not plan["last"] or fid in plan["open"] or fid not in plan["base"]["choices"].get(name, ()))] for name in ("change", "back")}
        found = {**choices, "fields": single, "use": sorted(use), **asked}
        return {name: value for name, value in found.items() if value}

    def _without_pixels(self, ids: set[str], alive: Callable[[], object]) -> None:
        """Delete the files of images that are gone and on which nothing was measured. Results still need those of the others. When such
        an image is wanted again, its files are read again; then it has a row, and its files stay."""
        if not ids:
            return
        with self.store.read() as conn:
            named = {one for some in in_pieces(ids) for one in conn.execute(select(fields.c.id).where(fields.c.id.in_(some))).scalars()}
            # The whole documents: PostgreSQL does not look inside one whose texts hold a NUL character.
            for config in conn.execute(select(revisions.c.config).where(revisions.c.workspace_id == self.record["workspace_id"])).scalars():
                named |= set(config.get("field_ids") or ())
        for fid in ids - named:
            self.images.drop(fid)
            with contextlib.suppress(GivenBack):  # what was written stays
                alive()


def written(conn, changes: Sequence[Mapping[str, Any]], table=fields) -> None:
    """The same columns of many images, each with its own values: one statement for all of them."""
    if changes:
        conn.execute(update(table).where(table.c.id == bindparam("field")).values({name: bindparam(name) for name in changes[0] if name != "field"}), [*changes])


def order_of(there: Sequence[tuple[str, int | None]], gone: Collection[str], heirs: Mapping[str, Sequence[str]], new: Collection[str]) -> dict[str, int]:
    """The places of the images that change: a new one stands where the first of those stood whose place it takes, and the others move
    only as far as they have to."""
    waiting, last, found = {*new}, -1, dict[str, int]()

    def put(fid: str, at: int | None, own: bool) -> None:
        nonlocal last
        last = max(last + 1, at or 0)
        if not own or last != at:
            found[fid] = last

    for fid, position in there:
        for name in heirs.get(fid, ()) if fid in gone else ():
            if name in waiting:
                waiting.remove(name)
                put(name, position, False)
        if fid not in gone:
            put(fid, position, True)
    for name in new:
        if name in waiting:
            put(name, None, False)
    return found


def with_facts(info: Mapping[str, Any], facts: Mapping[str, Any]) -> dict[str, Any]:
    """The record of an image with what it says now of the files around its picture."""
    reading = {name: value for name, value in info["reading"].items() if value is None or facts.get(name, value) is not None}
    return {**info, "reading": {**reading, **{name: value for name, value in facts.items() if value is not None}}}


def same_pixels(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Whether two images have the same colours with the same values: then what was outlined on one of them holds for the other."""
    return all((one.get(name) or {}) == (other.get(name) or {}) for name in PIXELS)


def last_said(leaves: Sequence[Mapping[str, Any]], own: Mapping[str, Any]) -> dict[str, Any]:
    """The condition and the sample of an image that comes back as a part of what leaves: what was said of the whole, else its own."""
    return {name: next((one[name] for one in leaves if one.get(name) is not None), value) for name, value in own.items()}


def as_parts(saved: Iterable[Iterable[Any]]) -> set[Part]:
    return {(mark, number) for mark, number in saved}


def parts_of(row: Mapping[str, Any]) -> set[Part]:
    """What an image is: the files that hold it, each with the number of its picture there."""
    return as_parts((row["made_of"] or {}).get("parts", ()))


def content_of(row: Mapping[str, Any]) -> list[Part]:
    """The files of an image by what is in them (the beginnings of their hashes), however it came into the workspace."""
    if row["made_of"]:
        return row["made_of"]["content"]
    return [(one["sha256"][:16], 0) for one in (row["image_info"].get("inputs") or {}).values() if one.get("sha256")]


def bytes_of(row: Mapping[str, Any]) -> list[int]:
    """How large the files are that an image was read from."""
    info = row["image_info"]
    files = info["reading"]["sources"] if row["made_of"] else (info.get("inputs") or {}).values()
    return [one["bytes"] for one in files if one.get("bytes")]


def told_of(row: Mapping[str, Any]) -> dict[str, Any]:
    """An image of the import, as the reading needs to know it."""
    return {"id": row["id"], "name": row["display_name"], "way": row["import_key"].partition(":")[0], "made_of": row["made_of"], "bytes": bytes_of(row), **row["made_of"]["read"]}


def brief(info, given=()) -> dict[str, Any] | None:
    """What tells the colours of a field apart (colour_identity.py). ``given``: what the researcher said of them."""
    if info.get("kind") != "region-2d":
        return None
    reading = info.get("reading") or {}
    return {"channels": info["channels"], "reading": {"colours": reading.get("colours", []), "bright_ground": bool(reading.get("bright_ground")),
                                                         "files": len(reading.get("sources", ()))},
            "given": {one["channel_id"]: {"stain": one["stain"], "role": one["role"]} for one in given}}
