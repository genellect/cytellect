"""Table reading protocol 1.0.0 (docs/drafts/researcher-flow/table-reading.md §3, §4).

A language model says what the columns of a pasted experiment table mean; groups, n and statistics are computed from the
table by the product. `TableReadingContext` is what is sent: headings, values with their number of images, places in the
names. Values of people are already replaced (`ID 1`) and measured values are left out. `TableReadingAnswer` points at
what was sent by tokens alone, so that a text in a cell has no way into it.
Tokens: `c3` a column, `c3p0` a place among the words of its cells, `n2` a place in the names, `c3v1` a value of `c3`;
`-` stands for whatever a model wrote that is no token.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

TableReadingProtocol = Literal["table-reading/1.0.0"]
TABLE_READING_PROTOCOL: TableReadingProtocol = "table-reading/1.0.0"
TABLE_READING_PROMPT_VERSION = "2026-12-27.1"
# The description of what is sent that a researcher agrees to once (table-ai.ts). A new one is asked for only when more is sent.
TABLE_READING_SCOPE = "1"
# As many UTF-8 bytes as the context has at most, as JSON without blanks. The proposal service refuses more.
TABLE_READING_BYTES = 24 * 1024

_PLAIN = r"^[^\x00-\x1f\x7f]*$"
_SOURCE = r"c[0-9]{1,3}(?:p[0-9]{1,3})?|n[0-9]{1,3}"
Text = Annotated[str, Field(max_length=80, pattern=_PLAIN)]
Count = Annotated[int, Field(ge=0, le=1_000_000)]
Source = Annotated[str, Field(pattern=rf"^(?:{_SOURCE})$")]
ValueToken = Annotated[str, Field(pattern=rf"^(?:{_SOURCE})v[0-9]{{1,6}}$")]
AnswerSource = Annotated[str, Field(pattern=rf"^(?:-|{_SOURCE})$")]
AnswerValue = Annotated[str, Field(pattern=rf"^(?:-|(?:{_SOURCE})v[0-9]{{1,6}})$")]


class TableReadingModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TableReadingValue(TableReadingModel):
    token: ValueToken
    text: Text
    images: Count


class TableReadingColumn(TableReadingModel):
    token: Source
    header: Text
    # "image": another value for nearly every image, six examples. "hidden": people and long numbers, replaced.
    # "measured": lowest and highest value only.
    kind: Literal["values", "image", "hidden", "measured"]
    # The product found the images by this column.
    finds: bool
    distinct: Count
    empty: Count
    # Images whose rows say several things here.
    several: Count
    values: list[TableReadingValue] = Field(max_length=40)
    low: FiniteFloat | None
    high: FiniteFloat | None
    # The form of hidden values: `Aa Aa`, `9-9`.
    shape: Text | None


class TableReadingPlace(TableReadingModel):
    """One place in the names of the images and folders, or among the words in the cells of a column."""
    token: Source
    # The column in whose cells it stands; null for the names.
    column: Source | None
    # The word in front of a number.
    before: Text
    distinct: Count
    empty: Count
    values: list[TableReadingValue] = Field(max_length=40)


class TableReadingPair(TableReadingModel):
    """An image and its row."""
    name: Text
    # What the row says in the columns that found the image.
    row: Text
    values: list[ValueToken] = Field(max_length=440)


class TableReadingEarlier(TableReadingModel):
    header: Text
    use: Literal["image", "group", "second", "run", "animal", "none"]


class TableReadingContext(TableReadingModel):
    protocol: TableReadingProtocol
    images: Count
    # Title, legend and notes outside the columns.
    around: Annotated[str, Field(max_length=2000, pattern=_PLAIN)]
    columns: list[TableReadingColumn] = Field(min_length=1, max_length=400)
    places: list[TableReadingPlace] = Field(max_length=40)
    pairs: list[TableReadingPair] = Field(max_length=20)
    # The columns of the table that was pasted before this one, and what they were used for.
    earlier: list[TableReadingEarlier] = Field(max_length=40)
    # Columns and places that were left out because the table is too large.
    left_out: Count


class TableReadingUnit(TableReadingModel):
    """What n counts. `not_in_table` and `unknown` both leave n open; they are kept apart."""
    state: Literal["given", "not_in_table", "unknown"]
    counts: Literal["animal", "run"] | None
    by: AnswerSource | None
    # Under each value of these (age, cage) the numbers begin anew.
    renewed_in: list[AnswerSource] = Field(max_length=440)


class TableCount(TableReadingModel):
    by: Source
    counts: Literal["animal", "run"]


class TableDivision(TableReadingModel):
    """What the columns of a table were used for in the end, in the same tokens, whoever said it."""
    uses: list[Literal["image", "group", "second", "run", "animal", "none"]] = Field(max_length=400)
    also: list[Source] = Field(max_length=440)
    unit: TableCount | None
    apart: list[Source] = Field(max_length=440)
    # n was left open on purpose: no run or animal of the names counts.
    open: bool


class TableReadingAnswer(TableReadingModel):
    image_by: list[AnswerSource] = Field(max_length=440)
    condition: list[AnswerSource] = Field(max_length=440)
    second: list[AnswerSource] = Field(max_length=440)
    unit: TableReadingUnit
    others: list[AnswerSource] = Field(max_length=440)
    nothing: list[AnswerValue] = Field(max_length=2000)


def answer_json_schema() -> dict[str, Any]:
    """The schema that is forced on the model: no patterns and no lengths, which structured outputs do not take. The
    proposal service holds the answer against `TableReadingAnswer`."""
    tokens = {"type": "array", "items": {"type": "string"}}
    unit = {"type": "object", "additionalProperties": False, "required": ["state", "counts", "by", "renewed_in"], "properties": {
        "state": {"type": "string", "enum": ["given", "not_in_table", "unknown"]},
        "counts": {"anyOf": [{"type": "string", "enum": ["animal", "run"]}, {"type": "null"}]},
        "by": {"anyOf": [{"type": "string"}, {"type": "null"}]}, "renewed_in": tokens}}
    names = ["image_by", "condition", "second", "unit", "others", "nothing"]
    return {"type": "object", "additionalProperties": False, "required": names,
            "properties": {name: unit if name == "unit" else tokens for name in names}}
