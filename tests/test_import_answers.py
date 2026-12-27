"""What the import of the API answers to the requests of the screens, step by step. The browser's tests use an imitation of it
(apps/web/src/lib/workspace/import-service.fixture.ts), which is held to the same file (import-service.test.ts): it answers like
this one, or neither test passes. After an intended change: CYTELLECT_WRITE_ANSWERS=1 pytest tests/test_import_answers.py"""
import io
import json
import os
import re
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_api.app import create_app
from cytellect_api.config import Settings
from cytellect_worker.main import process_one
from fastapi.testclient import TestClient
from test_api_worker import HEADERS

ANSWERS = Path(__file__).resolve().parents[1] / "apps/web/src/lib/workspace/import-answers.json"
BOOK = json.loads(ANSWERS.read_text(encoding="utf-8"))
# How the ids of an answer are called in the file: by their kind, in the order in which they come.
KINDS = {"id": "import", "job_id": "job", "field_id": "field", "replaces": "field", "form": "form"}


def content(name: str) -> bytes:
    kind, _, number = name.partition(" ")
    if kind in ("text", "empty"):
        return b"stained on Monday" if kind == "text" else b""
    if kind == "cut":  # an image that broke off when it was copied
        return content(f"image {number}")[:100]
    number, _, colour = number.partition(" ")  # "place 1 2": what lies at place 1, in colour 2
    values = np.random.default_rng(int(number)).integers(0, 4000, {"stack": (4, 16, 16), "place": (64, 64)}.get(kind, (16, 16))).astype(np.uint16) * int(colour or 1)
    out = io.BytesIO()
    if kind == "stack":
        tifffile.imwrite(out, values, imagej=True, metadata={"axes": "ZYX"})
    else:
        tifffile.imwrite(out, values, metadata=None)
    return out.getvalue()


class Names:
    """Ids as the file calls them: ``{import 1}``."""

    def __init__(self):
        self.known: dict[str, str] = {}

    def of(self, kind: str, value: str) -> str:
        return self.known.setdefault(value, f"{{{kind} {sum(name.startswith(f'{{{kind} ') for name in self.known.values()) + 1}}}")

    def written(self, answer, kind: str | None = None):
        if isinstance(answer, dict):
            aside = "picture" in answer and "why" in answer
            return {key: self.written(value, "aside" if aside and key == "id" else KINDS.get(key)) for key, value in answer.items()
                    if key not in ("created", "piece_bytes")}
        if isinstance(answer, list):
            return [self.written(value, kind) for value in answer]
        return self.of(kind, answer) if kind and isinstance(answer, str) else answer

    @staticmethod
    def sorted(answer):
        """The images that one took the place of, and the pictures that lie aside, come in no order."""
        if isinstance(answer, dict):
            return {key: sorted(value) if key == "replaces" else sorted(value, key=lambda one: one["path"]) if key == "aside" else Names.sorted(value)
                    for key, value in answer.items()}
        return [Names.sorted(value) for value in answer] if isinstance(answer, list) else answer

    def read(self, asked):
        """What is asked, with the ids of this run, and with the sizes of the files in place of what they hold."""
        ids = {name: value for value, name in self.known.items()}
        text = re.sub(r"\{[a-z]+ \d+\}", lambda found: ids[found[0]], json.dumps(asked))
        return json.loads(text, object_hook=lambda one: {**{key: value for key, value in one.items() if key != "content"}, "bytes": len(content(one["content"]))} if "content" in one else one)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    from cytellect_api import imports as api
    from cytellect_worker import imports as worker
    monkeypatch.setenv("CYTELLECT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CYTELLECT_APP_ORIGIN", "http://test")
    monkeypatch.setenv("CYTELLECT_SECURE_COOKIES", "false")
    for module in (api, worker):  # how full the disk of the tests is does not matter
        monkeypatch.setattr(module, "RESERVE_BYTES", 0)
    app = create_app(Settings.from_env())
    client = TestClient(app)
    assert client.post("/v1/invitations/redeem", json={"token": app.state.store.invite()}, headers=HEADERS).status_code == 200
    return client, app.state, client.post("/v1/workspaces", headers=HEADERS, json={"title": "images"}).json()["id"]


@pytest.mark.parametrize("scenario", BOOK["scenarios"], ids=lambda scenario: scenario["name"])
def test_the_api_answers_as_the_file_says(lab, scenario):
    client, state, wid = lab
    names, said = Names(), []
    for step in scenario["steps"]:
        if step == "read":
            while process_one(state.store, state.settings):
                pass
            said.append("read")
            continue
        method, _, path = names.read(step["ask"]).partition(" ")
        more = {"json": names.read(step["json"])} if "json" in step else {}
        if "piece" in step:
            name, start, end = step["piece"]
            more["content"] = content(name)[start:end]
        answer = client.request(method, path if path.startswith("/v1") else f"/v1/workspaces/{wid}{path}", headers=HEADERS, **more)
        said.append({**{key: value for key, value in step.items() if key not in ("status", "answer")}, "status": answer.status_code,
                     "answer": names.sorted(names.written(answer.json()))})
    if os.environ.get("CYTELLECT_WRITE_ANSWERS"):
        book = json.loads(ANSWERS.read_text(encoding="utf-8"))
        next(one for one in book["scenarios"] if one["name"] == scenario["name"])["steps"] = said
        used = set(re.findall(r'"(?:image|stack|place|cut|empty|text)(?: \d+)*"', json.dumps(book["scenarios"])))
        book["bytes"] = {name.strip('"'): len(content(name.strip('"'))) for name in sorted(used)}
        ANSWERS.write_text(json.dumps(book, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    assert said == scenario["steps"] or os.environ.get("CYTELLECT_WRITE_ANSWERS")
