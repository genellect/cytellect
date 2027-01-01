"""Large answers in the form that the screen asks for with the header `Accept: application/vnd.cytellect.columns+json`.

They say the same as the plain JSON of the same address, digit for digit, in a tenth of the size. What differs:

- `rows` of a table become `columns`: `same` holds what is the same in all `count` rows, and `each` a list with one value for each
  row. A null in a column of `optional` stands for a row that does not have the value at all.
- The nucleus table has such `columns` of its own, and in them those of its `channels`, in their order, and of its `nucleoli`.
- Outlines become `steps`: of each, twice the place of its first corner (x, y), and from there on the steps from corner to corner.
  Every corner lies on half a pixel, so none is moved.

Without the header every address answers as it always did. The screen has the other direction in lib/workspace/columns.ts.
"""
import json
from collections.abc import AsyncIterator, Iterable, Iterator, Mapping, Sequence
from typing import Annotated, Any

import numpy as np
from fastapi import Depends, Request
from fastapi.responses import StreamingResponse

COLUMNS = "application/vnd.cytellect.columns+json"
PIECE = 2**20  # bytes
LARGEST_ANSWER = 30 * 1024**2  # bytes with which an answer may say how long it is: Cloud Run ends one that says more than 32 MiB
VARY = {"Vary": "Accept"}  # of both forms: what is kept of one of them answers no request for the other


def _asked(request: Request) -> bool:
    return COLUMNS in request.headers.get("accept", "")


InColumns = Annotated[bool, Depends(_asked)]


class Columns:
    """The rows of a table as they come, a few at a time; the models themselves are not kept."""

    def __init__(self, *without: str) -> None:
        """`without`: what of a row is no single value, and is sent in another way."""
        self._count, self._values, self._optional, self._without = 0, dict[str, list[Any]](), list[str](), without

    def add(self, rows: Sequence[Any]) -> None:
        """`rows`: models of one class."""
        if not rows:
            return
        if not self._values:
            known = {name: field for name, field in type(rows[0]).model_fields.items() if name not in self._without}
            self._values, self._optional = {name: [] for name in known}, [name for name, field in known.items() if field.exclude_if]
        for name, values in self._values.items():
            values.extend([getattr(row, name) for row in rows])
        self._count += len(rows)

    def answer(self) -> dict[str, Any]:
        same, each = {}, {}
        for name, values in self._values.items():
            first = values[0]
            # 1, 1.0 and True are equal, and 0.0 is -0.0: as text they are not.
            if any(value is not first and (value != first or repr(value) != repr(first)) for value in values):
                each[name] = values
            elif first is not None or name not in self._optional:
                same[name] = first
        return {"count": self._count, "same": same, "each": each, "optional": [name for name in self._optional if name in each]}


def steps(corners: Iterable[tuple[int, np.ndarray]]) -> dict[str, list]:
    """Outlines, given by the number of their region and their corners."""
    ids, lines = list[int](), list[list[int]]()
    for label, points in corners:
        ids.append(label)
        lines.append(np.diff(np.rint(points * 2).astype(np.int64), axis=0, prepend=0).ravel().tolist())
    return {"ids": ids, "steps": lines}


def _pieces(value: Any) -> Iterator[bytes]:
    if not isinstance(value, Mapping) or not value:
        yield json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        return
    for number, (name, item) in enumerate(value.items()):
        yield (("," if number else "{") + json.dumps(name, ensure_ascii=False) + ":").encode()
        yield from _pieces(item)
    yield b"}"


def in_pieces(value: Mapping[str, Any]) -> StreamingResponse:
    """An answer of plain JSON values, in pieces of about a megabyte. It does not say how long it is: Cloud Run ends one
    that says more than 32 MiB. Its type is the plain one: what stands in front of the API compresses by the types that it knows."""
    ready, held = list[bytes](), list[bytes]()
    for piece in _pieces(value):
        held.append(piece)
        if sum(map(len, held)) > PIECE:
            ready.append(b"".join(held))
            held.clear()
    ready.append(b"".join(held))

    async def sent() -> AsyncIterator[bytes]:
        for piece in ready:
            yield piece

    return StreamingResponse(sent(), media_type="application/json", headers=VARY)
