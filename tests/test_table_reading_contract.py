"""The reading of a pasted table: one contract for the web client, the API and the proposal service."""
import re
from pathlib import Path

import pytest
from cytellect_analysis.table_reading_contracts import (
    TABLE_READING_BYTES,
    TABLE_READING_PROMPT_VERSION,
    TABLE_READING_PROTOCOL,
    TableReadingAnswer,
    answer_json_schema,
)
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
RELAY = (ROOT / "services/proposal-worker/src/table-reading.ts").read_text(encoding="utf-8")
WEB = (ROOT / "apps/web/src/lib/flow/table-asked.ts").read_text(encoding="utf-8")
ANSWER = {"image_by": ["c0"], "condition": ["c1", "c2p0"], "second": ["n3"], "others": [], "nothing": ["c1v0", "-"],
          "unit": {"state": "given", "counts": "animal", "by": "c4", "renewed_in": ["-"]}}


def test_the_versions_and_the_limit_are_the_same_everywhere():
    assert f'TABLE_PROMPT_VERSION = "{TABLE_READING_PROMPT_VERSION}"' in RELAY
    assert f'"{TABLE_READING_PROTOCOL}"' in WEB
    limits = [re.search(r"BYTES = (\d+) \* (\d+);", text).groups() for text in (RELAY, WEB)]
    assert [int(a) * int(b) for a, b in limits] == [TABLE_READING_BYTES] * 2


def test_an_answer_holds_tokens_and_no_text():
    assert TableReadingAnswer.model_validate(ANSWER).model_dump() == ANSWER
    for change in ({"condition": ["Genotype"]}, {"condition": ["c1\n"]}, {"nothing": ["c1"]}, {"others": ["c1v0"]},
                   {"unit": {**ANSWER["unit"], "state": "yes"}}, {"note": "WT is the control"}):
        with pytest.raises(ValidationError):
            TableReadingAnswer.model_validate({**ANSWER, **change})


def test_the_forced_schema_asks_for_the_fields_of_the_answer():
    schema = answer_json_schema()
    assert set(schema["required"]) == set(TableReadingAnswer.model_fields) == set(schema["properties"])
    assert not re.search(r"pattern|maxItems|maxLength|minimum", str(schema))
