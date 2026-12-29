"""How the files that a researcher chose for an import come to the Web service: the browser sends them to the object storage itself, at
addresses that it gets here (docs/drafts/cloud-migration/units-web.md, W13-2). All else of an import is as on a PC (imports.py).

A file up to PIECE bytes goes in one piece. A larger one is sent in parts, so that a connection that breaks costs one of them. Which
parts have come only the storage knows. It forgets those of a file that nobody finished after some days: then they are asked for again.
The database says of a file that it is there once all of it lies under its name with the size that was announced.
"""

import contextlib
import re
import time
from collections.abc import Collection, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Any

from fastapi import Depends, HTTPException
from sqlalchemy import select, update

from ..db import Store, imports, uid, workspaces
from ..files import StorageError
from ..imports import ReceivedView
from ..request_body import Checked
from ..views import AddressesRequest, ArrivedRequest, FileAddresses
from .objects import LINK_SECONDS, ObjectExists, Objects, incoming_key, incoming_prefix

PIECE = 16 * 1024**2  # bytes. On a slow line a larger piece shows no progress for minutes, and a break costs as much
MOST_PARTS = 10_000  # that the storage takes of one file: a file of more than 160 GB goes in larger ones
SHOWN_PARTS = 32  # addresses in one answer for one file
AT_ONCE = 8  # requests to the storage
HEADERS = {"content-type": "application/octet-stream"}


def part_bytes(size: int) -> int:
    """How long the parts of a file are; the last one may be shorter."""
    return max(PIECE, -(-size // MOST_PARTS // 1024**2) * 1024**2)


class CloudArrivals:
    piece_bytes = PIECE

    def __init__(self, store: Store, objects: Objects):
        self._store, self._objects = store, objects

    # --- as on a PC (imports.py, Arrivals) ---

    def make(self, wid: str) -> str:
        return uid()

    def there(self, record: Mapping[str, Any]) -> dict[int, tuple[int, bool]]:
        lab, storage = self._saved(record["workspace_id"], record["id"])
        found = {number: (entry["bytes"], True) for number, file in enumerate(record["files"]) if (entry := self._entry(storage, file, number))}
        late = {self._key(lab, record, number): number for number, file in enumerate(record["files"]) if number not in found and file["bytes"] > PIECE}
        # Another window sees by it that a large file is on its way.
        for key, sending in self._sending(lab, record["id"]).items() if late else ():
            if (number := late.get(key)) is not None:
                size = record["files"][number]["bytes"]
                # All parts are not yet the file: whoever sent the last one may have gone before `arrived`, and the next one has to ask for that.
                found[number] = min(sum(self._parts(key, sending[0], size).values()), size - 1), False
        return found

    def expect(self, record: Mapping[str, Any], numbers: Iterable[int]) -> None:
        """The copy that comes has a name of its own."""

    def remove(self, record: Mapping[str, Any], number: int) -> None:
        lab, _ = self._saved(record["workspace_id"], record["id"])
        with self._store.transaction() as conn:
            storage: dict[str, Any] = conn.execute(select(imports.c.storage).where(imports.c.id == record["id"])).scalar_one_or_none() or {}
            if str(number) in storage:
                conn.execute(update(imports).where(imports.c.id == record["id"]).values(storage={name: entry for name, entry in storage.items() if name != str(number)}))
        own = re.compile(re.escape(incoming_key(lab, record["id"], number)) + r"(-[0-9]+)?")
        self._delete(lab, record["id"], lambda key: own.fullmatch(key) is not None)

    def forget(self, wid: str, iid: str) -> None:
        with self._store.read() as conn:
            lab: str = conn.execute(select(workspaces.c.lab_id).where(workspaces.c.id == wid)).scalar_one()
        self._delete(lab, iid, lambda key: True)

    # --- the way of the bytes ---

    def addresses(self, record: Mapping[str, Any], numbers: Iterable[int]) -> list[dict[str, Any]]:
        lab, storage = self._saved(record["workspace_id"], record["id"])
        asked = list(dict.fromkeys(numbers))
        large = any(record["files"][number]["bytes"] > PIECE and not self._entry(storage, record["files"][number], number) for number in asked)
        sending = self._sending(lab, record["id"]) if large else {}

        def one(number: int) -> dict[str, Any]:
            file, key = record["files"][number], self._key(lab, record, number)
            size, ends = file["bytes"], int(time.time()) + LINK_SECONDS
            answer: dict[str, Any] = {"number": number, "received": size, "url_expires": ends, "parts": []}
            if self._entry(storage, file, number) or self._whole(key, size):
                return answer
            if size <= PIECE:
                url = self._objects.url("PUT", key, headers=HEADERS)
                return {**answer, "received": 0, "parts": [{"offset": 0, "bytes": size, "url": url, "headers": {**HEADERS, "if-none-match": "*"}}]}
            upload = sending[key][0] if key in sending else self._begin(lab, record["id"], key)
            there, length = self._parts(key, upload, size), part_bytes(size)
            missing = [at for at in range(0, size, length) if at not in there][:SHOWN_PARTS]
            return {**answer, "received": sum(there.values()), "parts": [
                {"offset": at, "bytes": min(length, size - at), "url": self._objects.part_url(key, upload, at // length + 1), "headers": {}} for at in missing]}

        return self._together(one, asked)

    def arrived(self, record: Mapping[str, Any], numbers: Iterable[int]) -> list[dict[str, Any]]:
        """Notes which of these files are there whole. What came with another size than it was announced with is not there."""
        lab, storage = self._saved(record["workspace_id"], record["id"])
        asked = list(dict.fromkeys(numbers))
        sending = self._sending(lab, record["id"]) if any(record["files"][number]["bytes"] > PIECE and not self._entry(storage, record["files"][number], number) for number in asked) else {}

        def one(number: int) -> tuple[int, dict[str, Any] | None]:
            file, key = record["files"][number], self._key(lab, record, number)
            if self._entry(storage, file, number):
                return file["bytes"], None
            if not self._whole(key, file["bytes"]):
                there = 0
                for upload in sending.get(key, ()):
                    parts = self._parts(key, upload, file["bytes"])
                    there = max(there, sum(parts.values()))
                    if sum(parts.values()) == file["bytes"]:
                        with contextlib.suppress(FileNotFoundError, ObjectExists):  # another window has just put it together
                            self._objects.join(key, upload)
                        break
                if not self._whole(key, file["bytes"]):
                    return there, None
            for upload in sending.get(key, ()):
                self._objects.abort(key, upload)
            entry = {"key": key, "codec": "none", "sha256": None, "bytes": file["bytes"], "stored_bytes": file["bytes"]}
            return file["bytes"], entry | ({"copy": file["copy"]} if file.get("copy") else {})

        found = dict(zip(asked, self._together(one, asked), strict=True))
        if new := {str(number): entry for number, (_, entry) in found.items() if entry}:
            self._note(record["id"], new)
        return [{"number": number, "received": received, "bytes": record["files"][number]["bytes"]} for number, (received, _) in found.items()]

    def _note(self, iid: str, new: Mapping[str, dict[str, Any]]) -> None:
        with self._store.transaction() as conn:
            now = conn.execute(select(imports.c.storage, imports.c.files, imports.c.choices).where(imports.c.id == iid)).mappings().first()
            if now is None:
                raise HTTPException(404, "import_not_found")
            before, out = now["storage"] or {}, set(now["choices"].get("out", []))
            # A file was taken out meanwhile, or is to come once more.
            kept = {name: entry for name, entry in new.items() if int(name) not in out and entry.get("copy", 0) == now["files"][int(name)].get("copy", 0)}
            conn.execute(update(imports).where(imports.c.id == iid).values(storage={**before, **kept}))
        old = [before[name]["key"] for name, entry in kept.items() if name in before and before[name]["key"] != entry["key"]]
        self._objects.delete_quietly([*old, *(entry["key"] for name, entry in new.items() if name not in kept)])

    # --- one file ---

    def _saved(self, wid: str, iid: str) -> tuple[str, dict[str, Any]]:
        with self._store.read() as conn:
            row = conn.execute(select(workspaces.c.lab_id, imports.c.storage).join_from(workspaces, imports, imports.c.workspace_id == workspaces.c.id)
                               .where(workspaces.c.id == wid, imports.c.id == iid)).first()
        if row is None:
            raise HTTPException(404, "import_not_found")
        return row.lab_id, row.storage or {}

    def _entry(self, storage: Mapping[str, Any], file: Mapping[str, Any], number: int) -> dict[str, Any] | None:
        entry = storage.get(str(number))
        return entry if entry and entry.get("copy", 0) == file.get("copy", 0) else None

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

    def _parts(self, key: str, upload: str, size: int) -> dict[int, int]:
        """The bytes of each part that is there, by where it begins. One of another size is sent again."""
        length = part_bytes(size)
        return {at: there for number, there in self._objects.parts(key, upload) if there == min(length, size - (at := (number - 1) * length))}

    def _together(self, work, numbers: Collection[int]) -> list[Any]:
        with ThreadPoolExecutor(AT_ONCE) as threads:
            return list(threads.map(work, numbers))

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

    def one_import(wid: str, iid: str, numbers: Iterable[int]) -> dict[str, Any]:
        with store.read() as conn:
            row = conn.execute(select(imports.c.files, imports.c.choices).where(imports.c.id == iid, imports.c.workspace_id == wid)).mappings().first()
        if row is None:
            raise HTTPException(404, "import_not_found")
        out = set(row["choices"].get("out", []))
        if any(number >= len(row["files"]) or number in out for number in numbers):
            raise HTTPException(404, "import_file_not_found")
        return {"id": iid, "workspace_id": wid, "files": row["files"]}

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
        return arrivals().arrived(record, body.numbers)
