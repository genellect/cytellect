"""How the files that a researcher chose for an import come to the Web service: the browser sends them to the object storage itself, at
addresses that it gets here (docs/drafts/cloud-migration/units-web.md, W13-2). All else of an import is as on a PC (imports.py).

A file up to PIECE bytes goes in one piece. A larger one is sent in parts, so that a connection that breaks costs one of them. Which
parts have come only the storage knows. It forgets those of a file that nobody finished after some days: then they are asked for again.
The database says of a file that it is there once all of it lies under its name with the size that was announced.
"""

import contextlib
import json
import re
import time
from collections.abc import Collection, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Any

from fastapi import Depends, HTTPException
from sqlalchemy import JSON, Connection, Select, column, func, select, text, true, update

from ..db import Store, imports, uid, workspaces
from ..files import StorageError
from ..imports import ReceivedView
from ..request_body import Checked
from ..views import CONTENT_BLOCK, AddressesRequest, ArrivedRequest, FileAddresses
from .objects import LINK_SECONDS, ObjectExists, Objects, Part, import_prefix, incoming_key, incoming_prefix

PIECE = 16 * 1024**2  # bytes. On a slow line a larger piece shows no progress for minutes, and a break costs as much
MOST_PARTS = 10_000  # that the storage takes of one file: a file of more than 160 GB goes in larger ones
SHOWN_PARTS = 32  # addresses in one answer for one file
AT_ONCE = 8  # requests to the storage
HEADERS = {"content-type": "application/octet-stream"}


def part_bytes(size: int) -> int:
    """How long the parts of a file are; the last one may be shorter."""
    return max(PIECE, -(-size // MOST_PARTS // 1024**2) * 1024**2)


def _come(parts: Mapping[int, Part]) -> int:
    return sum(part.size for part in parts.values())


def _short(come: int, size: int) -> int:
    """How much is said to be there of a file that is not noted: never all of it, or nobody would ask for it again."""
    return max(0, min(come, size - 1))


# --- the two lists of an import, its files and what came of them ---
# Both have a row for each file, and there may be 10,000: the database takes out and puts in what a request is about, and no list travels.

def _postgres(conn: Connection) -> bool:
    return conn.dialect.name == "postgresql"


def chosen(conn: Connection, iid: str, numbers: Iterable[int]) -> dict[int, dict[str, Any]]:
    """Of these files of the import those that are in its list. They are taken as they lie there, and not looked into: PostgreSQL would end
    a statement that does as soon as a name holds a NUL character."""
    if _postgres(conn):
        each = func.json_array_elements(imports.c.files).table_valued(column("value", JSON), with_ordinality="place").render_derived(name="each_file")
        number: Any = each.c.place - 1
    else:
        each = func.json_each(imports.c.files).table_valued("key", column("value", JSON)).alias("each_file")
        number = each.c.key
    rows: Iterable[Any] = conn.execute(select(number, each.c.value).select_from(imports.join(each, true()))
                                        .where(imports.c.id == iid, number.in_([*numbers])))
    return {place: file for place, file in rows}  # noqa: C416 (a result has keys(), those of its columns)


def _of_storage(*columns: Any) -> tuple[Any, Select[Any]]:
    each = func.json_each(imports.c.storage).table_valued("key", column("value", JSON)).alias("each_entry")
    return each, select(*(make(each) for make in columns)).select_from(imports.join(each, true()))


def entries_of(conn: Connection, iid: str, numbers: Iterable[int]) -> dict[int, dict[str, Any]]:
    """What is noted of these files (contracts.md, section 5.1)."""
    each, query = _of_storage(lambda each: each.c.key, lambda each: each.c.value)
    rows: Iterable[Any] = conn.execute(query.where(imports.c.id == iid, each.c.key.in_([str(number) for number in numbers])))
    return {int(name): entry for name, entry in rows}


def all_copies(conn: Connection, iid: str) -> dict[int, int]:
    """Which copy is noted of each file, in one short text."""
    _, query = _of_storage(lambda each: func.aggregate_strings(
        each.c.key + ":" + func.coalesce(each.c.value["copy"].as_string(), "0"), ","))
    said = conn.execute(query.where(imports.c.id == iid)).scalar()
    return {int(number): int(copy) for number, copy in (one.split(":") for one in said.split(","))} if said else {}


def content_in(entry: Mapping[str, Any]) -> str | None:
    """What a file holds (views.py, Content): as a container has found it, where that is the same value, and else as the browser has said."""
    return entry["sha256"] if entry["sha256"] and entry["bytes"] <= CONTENT_BLOCK else entry.get("content")


def note(conn: Connection, iid: str, entries: Mapping[int, Mapping[str, Any]]) -> None:
    """Puts these entries in the place of those of the same files, and leaves the others as they are now."""
    merged = "(coalesce(storage::jsonb, '{}'::jsonb) || cast(:entries as jsonb))::json" if _postgres(conn) else (
        "(select json_group_object(key, json(value)) from (select key, value from json_each(storage) where key not in (select key from json_each(:entries))"
        " union all select key, value from json_each(:entries)))")
    conn.execute(update(imports).where(imports.c.id == iid).values(
        storage=text(merged).bindparams(entries=json.dumps({str(number): entry for number, entry in entries.items()}))))


def _strike(conn: Connection, iid: str, number: int) -> None:
    left = text("(storage::jsonb - cast(:name as text))::json").bindparams(name=str(number)) if _postgres(conn) else text(
        "json_remove(storage, :name)").bindparams(name=f'$."{number}"')
    conn.execute(update(imports).where(imports.c.id == iid, imports.c.storage.is_not(None)).values(storage=left))


class CloudArrivals:
    piece_bytes = PIECE

    def __init__(self, store: Store, objects: Objects):
        self._store, self._objects = store, objects

    # --- as on a PC (imports.py, Arrivals) ---

    def make(self, wid: str) -> str:
        return uid()

    def there(self, record: Mapping[str, Any]) -> dict[int, tuple[int, bool]]:
        with self._store.read() as conn:
            lab, copies = self._lab(conn, record["workspace_id"]), all_copies(conn, record["id"])
        found = {number: (file["bytes"], True) for number, file in enumerate(record["files"]) if copies.get(number) == file.get("copy", 0)}
        late = {self._key(lab, record, number): number for number, file in enumerate(record["files"]) if number not in found and file["bytes"] > PIECE}
        sending = self._sending(lab, record["id"]) if late else {}
        coming = [(number, key) for key, number in late.items() if key in sending]

        def one(which: tuple[int, str]) -> int:
            number, key = which
            return _come(self._parts(key, sending[key][0], record["files"][number]["bytes"]))

        # Another window sees by it that a large file is on its way.
        for (number, _), come in zip(coming, self._together(one, coming), strict=True):
            found[number] = _short(come, record["files"][number]["bytes"]), False
        return found

    def contents(self, record: Mapping[str, Any], numbers: Iterable[int]) -> dict[int, str]:
        """The API does not read the files for it."""
        with self._store.read() as conn:
            entries = entries_of(conn, record["id"], numbers)
        return {number: content for number, entry in entries.items() if (content := content_in(entry)) and entry.get("copy", 0) == record["files"][number].get("copy", 0)}

    def expect(self, record: Mapping[str, Any], numbers: Iterable[int]) -> None:
        """The copy that comes has a name of its own."""

    def remove(self, record: Mapping[str, Any], number: int) -> None:
        with self._store.transaction() as conn:
            lab, packed = self._lab(conn, record["workspace_id"]), entries_of(conn, record["id"], [number])
            _strike(conn, record["id"], number)
        own = re.compile(re.escape(incoming_key(lab, record["id"], number)) + r"(-[0-9]+)?")
        self._delete(lab, record["id"], lambda key: own.fullmatch(key) is not None)
        self._objects.delete_quietly([entry["key"] for entry in packed.values() if entry["codec"] != "none"])

    def forget(self, wid: str, iid: str) -> None:
        with self._store.read() as conn:
            lab = self._lab(conn, wid)
        self._delete(lab, iid, lambda key: True)
        with contextlib.suppress(StorageError):
            self._objects.delete([key for key, *_ in self._objects.list(import_prefix(lab, wid, iid))])

    # --- the way of the bytes ---

    def addresses(self, record: Mapping[str, Any], numbers: Iterable[int]) -> list[dict[str, Any]]:
        """`record["files"]`: the files of these numbers, by them."""
        asked = list(dict.fromkeys(numbers))
        lab, there = self._known(record, asked)
        sending = self._sending(lab, record["id"]) if any(record["files"][number]["bytes"] > PIECE for number in asked if number not in there) else {}

        def one(number: int) -> dict[str, Any]:
            size, key, ends = record["files"][number]["bytes"], self._key(lab, record, number), int(time.time()) + LINK_SECONDS
            answer: dict[str, Any] = {"number": number, "received": size, "url_expires": ends, "parts": []}
            if number in there or self._whole(key, size):
                return answer
            if size <= PIECE:
                url = self._objects.url("PUT", key, headers=HEADERS, size=size)
                return {**answer, "received": 0, "parts": [{"offset": 0, "bytes": size, "url": url, "headers": {**HEADERS, "if-none-match": "*"}}]}
            upload = sending[key][0] if key in sending else self._begin(lab, record["id"], key)
            come, length = self._parts(key, upload, size), part_bytes(size)
            missing = [at for at in range(0, size, length) if at not in come][:SHOWN_PARTS]
            return {**answer, "received": _come(come), "parts": [
                {"offset": at, "bytes": min(length, size - at), "headers": {},
                 "url": self._objects.part_url(key, upload, at // length + 1, min(length, size - at))} for at in missing]}

        return self._together(one, asked)

    def arrived(self, record: Mapping[str, Any], numbers: Iterable[int], contents: Mapping[int, str | None]) -> list[dict[str, Any]]:
        """Notes which of these files are there whole, and says of no other one that all of it is there. What came with another size than
        it was announced with is not there. `contents`: what the browser says that they hold. Where the storage refuses one file, the others are noted all the same."""
        asked = list(dict.fromkeys(numbers))
        lab, there = self._known(record, asked)
        sending = self._sending(lab, record["id"]) if any(record["files"][number]["bytes"] > PIECE for number in asked if number not in there) else {}

        def one(number: int) -> int | StorageError:
            """How much of it is there; all of it means that it lies under its name."""
            size, key = record["files"][number]["bytes"], self._key(lab, record, number)
            if number in there:
                return size
            come = 0
            try:
                if self._whole(key, size):
                    self._give_up(key, sending.get(key, ()))
                    return size
                for upload in sending.get(key, ()):
                    parts = self._parts(key, upload, size)
                    come = max(come, _come(parts))
                    if _come(parts) == size:
                        with contextlib.suppress(FileNotFoundError, ObjectExists):  # another window has just put it together
                            self._objects.join(key, upload, parts.values())
                        break
                # (Looked at also where no part is there: another window may have put them together since the first look.)
                if key in sending and self._whole(key, size):
                    self._give_up(key, sending[key])
                    return size
            except StorageError as refusal:
                return _short(come, size) if come else refusal
            return _short(come, size)

        found = dict(zip(asked, self._together(one, asked), strict=True))
        # Said below as not there, but where nothing was answered at all, or of an empty file, which no number can call missing.
        refused = [answer for answer in found.values() if isinstance(answer, StorageError)]
        new = [number for number in asked if number not in there and found[number] == record["files"][number]["bytes"]]
        said = [number for number in asked if number in there and contents.get(number)]
        noted = there | (self._note(lab, record, [*new, *said], contents) if new or said else set())
        if refused and (len(refused) == len(asked) or any(isinstance(found[number], StorageError) and not record["files"][number]["bytes"] for number in asked)):
            raise refused[0]
        return [{"number": number, "bytes": (size := record["files"][number]["bytes"]),
                 "received": size if number in noted else 0 if isinstance(come := found[number], StorageError) else _short(come, size)} for number in asked]

    def _note(self, lab: str, record: Mapping[str, Any], new: Collection[int], contents: Mapping[int, str | None]) -> set[int]:
        """Returns the files that are noted: one may have been taken out meanwhile, or is to come once more. Where the same copy is noted
        already, that stands, and only what the browser says of it is added: a container may have read the file, and
        put a packed one in its place (originals.py)."""
        iid, there = record["id"], set[int]()
        with self._store.transaction() as conn:
            choices = conn.execute(select(imports.c.choices).where(imports.c.id == iid)).scalar_one_or_none()
            if choices is None:
                raise HTTPException(404, "import_not_found")
            now, before = chosen(conn, iid, new), entries_of(conn, iid, new)
            kept, told = dict[int, dict[str, Any]](), dict[int, dict[str, Any]]()
            for number in new:
                size, copy = record["files"][number]["bytes"], record["files"][number].get("copy", 0)
                if number not in now or now[number].get("copy", 0) != copy or number in choices.get("out", ()):
                    continue
                said = {"content": content} if (content := contents.get(number)) else {}
                if number in before and before[number].get("copy", 0) == copy:
                    there.add(number)
                    if said and content_in(before[number]) is None:
                        told[number] = {**before[number], **said}
                else:
                    kept[number] = {"key": self._key(lab, record, number), "codec": "none", "sha256": None, "bytes": size, "stored_bytes": size,
                                    **({"copy": copy} if copy else {}), **said}
            if kept or told:
                note(conn, iid, {**kept, **told})
        useless = {before[number]["key"] for number in kept if number in before} | {self._key(lab, record, number) for number in new if number not in there and number not in kept}
        self._objects.delete_quietly(sorted(useless - {entry["key"] for entry in ({**before, **kept}).values()}))
        return {*kept, *there}

    # --- one file ---

    def _lab(self, conn: Connection, wid: str) -> str:
        return conn.execute(select(workspaces.c.lab_id).where(workspaces.c.id == wid)).scalar_one()

    def _known(self, record: Mapping[str, Any], numbers: Collection[int]) -> tuple[str, set[int]]:
        """The laboratory, and which of these files are noted."""
        with self._store.read() as conn:
            entries = entries_of(conn, record["id"], numbers)
            return self._lab(conn, record["workspace_id"]), {number for number, entry in entries.items() if entry.get("copy", 0) == record["files"][number].get("copy", 0)}

    def _key(self, lab: str, record: Mapping[str, Any], number: int) -> str:
        return incoming_key(lab, record["id"], number, record["files"][number].get("copy", 0))

    def _whole(self, key: str, size: int) -> bool:
        there = self._objects.size(key)
        if there is not None and there != size:
            self._objects.delete([key])
        return there == size

    def _sending(self, lab: str, iid: str) -> dict[str, list[str]]:
        """The files that come in parts, each with what the storage calls its sending. When two windows began one at the same time, all go
        on with the first."""
        found: dict[str, list[str]] = {}
        for _, upload, key in sorted((begun, upload, key) for key, upload, begun in self._objects.uploads(incoming_prefix(lab, iid))):
            found.setdefault(key, []).append(upload)
        return found

    def _begin(self, lab: str, iid: str, key: str) -> str:
        upload = self._objects.begin(key)
        return self._sending(lab, iid).get(key, [upload])[0]

    def _parts(self, key: str, upload: str, size: int) -> dict[int, Part]:
        """The parts that are there, by where they begin. One of another size is sent again."""
        length = part_bytes(size)
        return {at: part for part in self._objects.parts(key, upload) if part.size == min(length, size - (at := (part.number - 1) * length))}

    def _give_up(self, key: str, uploads: Iterable[str]) -> None:
        """The file is there: what else began to come of it is not needed. What stays, the storage throws away."""
        with contextlib.suppress(StorageError):
            for upload in uploads:
                self._objects.abort(key, upload)

    def _together(self, work, all_: Collection[Any]) -> list[Any]:
        with ThreadPoolExecutor(AT_ONCE) as threads:
            return list(threads.map(work, all_))

    def _delete(self, lab: str, iid: str, which) -> None:
        """What stays is swept away later."""
        with contextlib.suppress(StorageError):
            prefix = incoming_prefix(lab, iid)
            for key, upload, _ in list(self._objects.uploads(prefix)):
                if which(key):
                    self._objects.abort(key, upload)
            self._objects.delete([key for key, *_ in self._objects.list(prefix) if which(key)])


def connect_arrival_routes(api, store, owner, workspace, touch) -> None:
    Owner = Annotated[str, Depends(owner)]

    def arrivals() -> CloudArrivals:
        if store.files.on_disk:  # an environment without a storage, as the one of the browser tests
            raise StorageError("NotConfigured")
        return store.files.arrivals

    def one_import(wid: str, iid: str, numbers: Collection[int]) -> dict[str, Any]:
        with store.read() as conn:
            choices = conn.execute(select(imports.c.choices).where(imports.c.id == iid, imports.c.workspace_id == wid)).scalar_one_or_none()
            files = chosen(conn, iid, numbers) if choices is not None else {}
        if choices is None:
            raise HTTPException(404, "import_not_found")
        if not {*numbers} <= files.keys() - {*choices.get("out", ())}:
            raise HTTPException(404, "import_file_not_found")
        return {"id": iid, "workspace_id": wid, "files": files}

    @api.post("/v1/workspaces/{wid}/imports/{iid}/addresses", response_model=list[FileAddresses])
    def give_addresses(wid: str, iid: str, body: Checked[AddressesRequest], who: Owner):
        """Where the browser sends what the storage lacks of these files. Asked again, it goes on from what has come."""
        workspace(wid, who)
        record = one_import(wid, iid, body.numbers)
        return arrivals().addresses(record, body.numbers)

    @api.post("/v1/workspaces/{wid}/imports/{iid}/arrived", response_model=list[ReceivedView])
    def note_arrived(wid: str, iid: str, body: Checked[ArrivedRequest], who: Owner):
        """The browser has sent these files. The answer says how much of each is there: one with less than all is sent on."""
        workspace(wid, who)
        record = one_import(wid, iid, body.numbers)
        with store.transaction() as conn:
            touch(conn, wid)
        return arrivals().arrived(record, body.numbers, dict(zip(body.numbers, body.contents, strict=False)))
