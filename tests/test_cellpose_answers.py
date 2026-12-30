"""The answers of the GPU server, kept by one container and read by another (cellpose_engine.ANSWERS). The server is the one of the
release, with another runner in the place of the model (test_cellpose_remote.py); the images are synthetic (合成) numbers."""

import json
import urllib.error

import numpy as np
import pytest
from cytellect_analysis import cellpose_engine as engine
from cytellect_analysis.cellpose_engine import (
    CellposeDetectorSpec,
    NclParentCellposeDetectorSpec,
    detect_cellpose,
)
from cytellect_analysis.compartment_engine import detect_compartments
from test_cellpose_remote import service  # noqa: F401


def field(width):
    """Two bright squares, each in a nucleus: far from each other where the field is wide."""
    image, nuclei = np.full((40, width), 50, np.uint16), np.zeros((40, width), np.uint32)
    for number, left in enumerate((4, width - 26), 1):
        nuclei[8:30, left:left + 22] = number
        image[14:20, left + 6:left + 13] = 400
    return image, nuclei


def cells(width, folder):
    return detect_cellpose(field(width)[0], CellposeDetectorSpec(), folder)


def nucleoli(width, folder):
    image, nuclei = field(width)
    masks, info = detect_compartments({"dapi": image, "ncl": image}, nuclei, NclParentCellposeDetectorSpec(), folder, "")
    return masks["nucleoli"], info


@pytest.fixture
def answers(tmp_path, monkeypatch):
    """Turns the two ways on, as the child process does (cytellect_worker.child)."""
    def turned(mode):
        monkeypatch.setenv(engine.ANSWERS, str(tmp_path / "answers"))
        monkeypatch.setenv(engine.ANSWERS_MODE, mode)
        return tmp_path / "answers"
    return turned


def nobody_answers(monkeypatch):
    asked = []

    def refused(request, timeout):
        asked.append(request.full_url)
        raise urllib.error.URLError("refused")

    monkeypatch.setattr(engine._OPENER, "open", refused)
    return asked


@pytest.mark.parametrize("detect", [cells, nucleoli])
@pytest.mark.parametrize("width, asked", [(60, 1), (4200, 2)])  # The second is more than one run is meant for.
def test_an_answer_that_was_kept_gives_what_the_server_gives(service, answers, tmp_path, monkeypatch, detect, width, asked):  # noqa: F811
    server = service.start()
    labels, info = detect(width, tmp_path / "at once")
    assert labels.max() == 2 or detect is cells
    assert len(server.runner.calls) == asked
    labels = np.array(labels)
    folder = answers("record")
    with pytest.raises(ValueError, match="^cellpose_answer_recorded$"):
        detect(width, tmp_path / "first")
    assert len(server.runner.calls) == 2 * asked and len(list(folder.iterdir())) == asked
    answers("replay")
    assert nobody_answers(monkeypatch) == []
    again, told = detect(width, tmp_path / "second")
    np.testing.assert_array_equal(again, labels)
    assert told == info
    for path in (tmp_path / "at once").rglob("*.*"):
        assert (tmp_path / "second" / path.relative_to(tmp_path / "at once")).read_bytes() == path.read_bytes(), path.name


def test_another_pixel_or_another_setting_has_no_answer(service, answers, tmp_path):  # noqa: F811
    service.start()
    image, _ = field(60)
    answers("record")
    with pytest.raises(ValueError, match="recorded"):
        detect_cellpose(image, CellposeDetectorSpec(), tmp_path / "a")
    answers("replay")
    changed = image.copy()
    changed[0, 0] += 1
    for other, detector in ((changed, CellposeDetectorSpec()), (image, CellposeDetectorSpec(flow_threshold=0.5)), (image.T.copy(), CellposeDetectorSpec())):
        with pytest.raises(ValueError, match="^cellpose_answer_missing$"):
            detect_cellpose(other, detector, tmp_path / "b")


def test_an_image_that_the_model_failed_for_fails_with_the_same_code(service, answers, tmp_path, monkeypatch):  # noqa: F811
    server = service.start()

    def exhausted(*_arguments):
        raise ValueError("cellpose_memory_exhausted")

    monkeypatch.setattr(server.runner, "infer", exhausted)
    with pytest.raises(ValueError) as at_once:
        cells(60, tmp_path / "a")
    folder = answers("record")
    with pytest.raises(ValueError, match="recorded"):
        cells(60, tmp_path / "b")
    (kept,) = folder.iterdir()
    assert json.loads(kept.read_text()) == {"error": str(at_once.value)}
    answers("replay")
    with pytest.raises(ValueError, match=f"^{at_once.value}$"):
        cells(60, tmp_path / "c")


def test_a_server_that_does_not_answer_is_no_failure_of_the_images(answers, tmp_path, monkeypatch):
    monkeypatch.setenv("CYTELLECT_CELLPOSE_REMOTE_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(engine, "RECORD_WAIT_SECONDS", 0.05)
    asked, folder = nobody_answers(monkeypatch), answers("record")
    with pytest.raises(ValueError, match="^cellpose_remote_unreachable$"):
        cells(60, tmp_path / "a")
    tries = len(asked)
    assert tries > 1 and [path.name for path in folder.iterdir()] == [engine.INTERRUPTED]
    with pytest.raises(ValueError, match="^cellpose_remote_unreachable$"):
        cells(70, tmp_path / "b")
    assert len(asked) == tries  # The next image does not wait for it again.
