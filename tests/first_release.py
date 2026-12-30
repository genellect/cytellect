"""Fields for the workflow of the first releases (the screen /legacy), and outlines for its analyses without Fiji.

`public_wells` registers real images: wells of BBBC013 (CC BY 3.0), DRAQ nuclei and FKHR-EGFP. `recorded_outlines` answers
with the outlines that Fiji drew on them (fixtures/public/baseline). No registered image that may be kept here has the NCL
stain, so what needs nucleoli uses `number_fields`: synthetic (合成) numbers, two squares with a square inside each. They
check versions, records and arithmetic, and say nothing about detection or biology.
"""

import io
import json
from pathlib import Path

import numpy as np
import tifffile
from cytellect_showcase._executor import run_job

HEADERS = {"origin": "http://test", "x-cytellect-request": "1"}
PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"
WELLS = ("A01", "A06", "A12")
CORNER = {"confirmed": True, "polygon": [[0, 0], [3, 0], [3, 3], [0, 3]]}
GFP = {"id": "gfp-nuclear-2d"}

NUCLEI, NUCLEOLI = np.zeros((2, 16, 32), np.uint32)
NUCLEI[5:11, 5:11], NUCLEI[5:11, 21:27] = 1, 2
NUCLEOLI[7:9, 7:9], NUCLEOLI[7:9, 23:25] = 1, 2


def add_field(client, wid, planes, **record):
    """Registers one field from the bytes of its stains, and returns its number."""
    metadata = {"condition": "A", "experimental_unit": "u", "sample": "s", "acquisition_date": "d", **record}
    answer = client.post(f"/v1/workspaces/{wid}/fields", headers=HEADERS, data={"metadata": json.dumps(metadata)},
                         files={role: (f"{role}.tif", body, "image/tiff") for role, body in planes.items()})
    assert answer.status_code == 201, answer.text
    return answer.json()["id"]


def public_wells(client, wid, wells=WELLS):
    return [add_field(client, wid, {role: (PUBLIC / f"bbbc013/{well}-{role}.tif").read_bytes() for role in ("dapi", "gfp")},
                      condition=well, sample=well, experimental_unit=well) for well in wells]


def number_fields(client, wid, count=6):
    """合成: Control and Treatment in turn, each pair one batch. Every value differs from field to field."""
    made = []
    for index in range(count):
        planes = {"dapi": 4 + 36 * (NUCLEI > 0), "ncl": 10 + (20, 25, 26, 30, 32, 39)[index] * (NUCLEI > 0) + 30 * (NUCLEOLI > 0),
                  "gfp": 2 + (6 + index) * (NUCLEI > 0)}
        files = {role: io.BytesIO() for role in planes}
        for role, plane in planes.items():
            tifffile.imwrite(files[role], plane.astype(np.uint16))
        pair = index // 2 + 1
        made.append(add_field(client, wid, {role: file.getvalue() for role, file in files.items()},
                              condition=("Control", "Treatment")[index % 2], sample=f"sample-{index}",
                              experimental_unit=f"replicate-{pair}", acquisition_date=f"batch-{pair}", pair=f"pair-{pair}"))
    return made


def recorded_outlines(monkeypatch):
    """Analyses in this process get the outlines that Fiji drew on the wells, in place of a run of Fiji."""
    with np.load(PUBLIC / "baseline/outlines.npz") as saved:
        drawn = {tifffile.imread(PUBLIC / f"bbbc013/{well}-dapi.tif").tobytes(): saved[f"bbbc013/{well}/nuclei"] for well in WELLS}

    def answer(channels, recipe, settings, destination, nuclei=None):
        labels = drawn[channels["dapi"].tobytes()] if nuclei is None else nuclei
        return labels, np.zeros_like(labels), np.zeros_like(labels), {"engine": "recorded-outlines"}

    monkeypatch.setattr("cytellect_worker.main._initial_masks", answer)


def number_outlines(monkeypatch, outlines=NUCLEI, nucleoli=NUCLEOLI):
    """The same for `number_fields`. Nucleoli are found only in the nuclei that are there."""

    def answer(channels, recipe, settings, destination, nuclei=None):
        labels = outlines if nuclei is None else nuclei
        return labels, np.where(labels > 0, nucleoli, 0).astype(np.uint32), np.zeros_like(labels), {"engine": "given-outlines"}

    monkeypatch.setattr("cytellect_worker.main._initial_masks", answer)


def analyse(store, settings):
    """Runs the waiting job in this process, where the outlines are given. Other jobs run as ever, in the worker's child."""
    return run_job(store, settings, store.claim())
