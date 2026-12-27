"""No answer of the API leaves a file open: Windows neither deletes nor replaces one that is, and an analysis could not be deleted."""
import gc
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

MAPS = Path("/proc/self/maps")


def mapped(folder) -> list[str]:
    """The files under this folder that are mapped into the memory of this process. Only Linux tells it."""
    return sorted({line.split(maxsplit=5)[5].rstrip() for line in MAPS.read_text(encoding="utf-8").splitlines() if f" {folder}/" in line})


@pytest.fixture
def answers_close_files(tmp_path, monkeypatch):
    """Looks after every answer, an error too, and before Python has looked for arrays that only a circle of objects keeps."""
    if not MAPS.exists():
        yield
        return
    request, folder = TestClient.request, tmp_path.resolve()

    def asked(client, *args, **options):
        before = mapped(folder)
        answer = request(client, *args, **options)
        assert mapped(folder) == before, f"{answer.status_code} {answer.text[:200]}"
        return answer

    monkeypatch.setattr(TestClient, "request", asked)
    gc.disable()
    try:
        yield
    finally:
        gc.enable()
