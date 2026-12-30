"""A record of an image that a later version wrote (Kept in reading_contracts.py): this version reads what it knows of it, measures and compares the
image, and keeps the rest where it saves the record again. What comes from outside is as strict as ever. The pixels are synthetic."""
import io
import json

import numpy as np
import pytest
import tifffile
from cytellect_analysis.experiment_layout import ExperimentLayout, field_metadata
from cytellect_analysis.reading_contracts import ImportPlan, ReadingChoice
from cytellect_analysis.region_contracts import RegionFieldInput, RegionImageInfo
from cytellect_api.db import fields, jobs
from kept_child import kept_child, process_one  # noqa: F401
from pydantic import ValidationError
from sqlalchemy import update
from test_api_worker import HEADERS
from test_import_worker import bench  # noqa: F401 (a fixture)
from test_imports import lab  # noqa: F401 (a fixture)
from test_live_comparison import SELECTION, images, layout, measure

CHANNEL = {"channel_id": "c1", "label": "c1", "stain": None, "identity_source": "unresolved"}


def later(info):
    """The record as a later version would have written it: facts beside the record, of how the image was read, and of a colour as it was
    read, and a way to recognise a colour that this version does not have."""
    info = json.loads(json.dumps(info))
    info["a_later_fact"] = {"any": ["thing"]}
    info["reading"]["a_later_fact"], info["reading"]["sources"][0]["a_later_fact"] = {"size": 0.26}, 1
    for colour in info["reading"]["colours"]:
        colour["a_later_fact"], colour["matched"] = "GFP", "in a later way"
    return info


def test_only_what_says_how_an_image_was_read_may_hold_more(bench):  # noqa: F811
    file = io.BytesIO()
    tifffile.imwrite(file, np.arange(288, dtype=np.uint16).reshape(2, 12, 12), imagej=True, metadata={"axes": "CYX"})
    bench.read(bench.choose([("a.tif", file.getvalue())])["id"])
    [info] = [row["image_info"] for row in bench.fields().values()]
    assert RegionImageInfo.model_validate(later(info)) == RegionImageInfo.model_validate({**info, "reading": {**info["reading"]}})
    # A channel is compared with that of every result, and a size with the current one: they hold no more than every version knows.
    size = {"pixel_size_x_um": .2, "pixel_size_y_um": .2, "source": "entered"}
    for wrong in ({"channels": [{**one, "a_later_fact": 1} for one in info["channels"]]}, {"calibration": {**size, "a_later_fact": 1}},
                  {"calibration_history": [{**size, "a_later_fact": 1}]}, {"inputs": {"ome": {**info["inputs"]["ome"], "a_later_fact": 1}}},
                  {"axes": "ZYX"}, {"reading": {**info["reading"], "axis": "a guess"}}, {"reading": {**info["reading"], "form": None}}):
        with pytest.raises(ValidationError):
            RegionImageInfo.model_validate({**info, **wrong})


def test_what_comes_from_outside_is_as_strict_as_ever(bench):  # noqa: F811
    with pytest.raises(ValidationError, match="Extra inputs"):
        RegionFieldInput.model_validate({"version": "1.1.0", "channels": [{**CHANNEL, "a_later_fact": "GFP"}]})
    for asked in (ReadingChoice, ImportPlan):
        with pytest.raises(ValidationError, match="Extra inputs"):
            asked.model_validate({"a_later_fact": 1})
    answer = bench.client.put(f"/v1/workspaces/{bench.wid}/channel-assignments", headers=HEADERS, json={"version": 0, "assignments": [], "new": 1})
    assert answer.status_code == 422


def test_images_of_a_later_version_are_opened_measured_compared_and_kept(bench):  # noqa: F811
    client, store, wid = bench.client, bench.store, bench.wid
    settings, chosen, values = client.app.state.settings, [], (200, 230, 185, 260, 280, 235)
    for place, value in enumerate(values):
        planes, file = np.full((2, 12, 12), 10, np.uint16), io.BytesIO()
        planes[1, 4:6, 4:6] = value
        tifffile.imwrite(file, planes, imagej=True, metadata={"axes": "CYX"})
        chosen.append((f"{place}.tif", file.getvalue()))
    assert bench.read(bench.choose(chosen)["id"])["state"] == "done"
    fids = [row["id"] for _, row in sorted(bench.fields().items())]
    design = layout(fids, "AAABBB", "123123")
    with store.transaction() as conn:
        for fid, place in field_metadata(ExperimentLayout.model_validate(design), fids).items():
            conn.execute(update(fields).where(fields.c.id == fid).values(image_info=later(store.one(fields, id=fid)["image_info"]), metadata=place.model_dump(mode="json")))
    before = {fid: store.one(fields, id=fid)["image_info"] for fid in fids}

    rows = client.get(f"/v1/workspaces/{wid}/region-fields")
    assert rows.status_code == 200, rows.text
    [first, *_] = [row["image_info"] for row in rows.json()]
    assert "a_later_fact" not in json.dumps(first) and {one["matched"] for one in first["reading"]["colours"]} == {"new"}
    assert client.get(f"/v1/region-fields/{fids[0]}/preview?channel_id=c1").status_code == 200

    def queued(url, body):
        response = client.post(f"/v1/{url}", headers=HEADERS, json=body)
        assert response.status_code == 202, response.text
        assert process_one(store, settings)
        return response.json()
    result = queued(f"workspaces/{wid}/region-analyses", {"field_ids": fids, "backgrounds": {}, "measurement": {"version": "1.1.0", "mode": "raw_intensity"},
                    "recipe": {"region_set_id": "objects", "label": "Drawn regions", "source": "manual"}})["revision_id"]
    for fid in fids:
        result = queued(f"revisions/{result}/region-edits", {"field_id": fid, "region_set_id": "objects", "operation": "add", "polygon": [[4, 4], [6, 4], [6, 6], [4, 6]]})["revision_id"]
    # The size that is entered goes into the record, and what this version does not know stays there.
    size = {"pixel_size_x_um": .2, "pixel_size_y_um": .2}
    assert client.put(f"/v1/workspaces/{wid}/calibration", headers=HEADERS, json={"field_ids": fids, **size}).status_code == 200
    for fid in fids:
        now = store.one(fields, id=fid)["image_info"]
        assert now.pop("calibration_history") == [None] and now == {**before[fid], "calibration": {**size, "source": "entered"}}

    selection = {**SELECTION, "channel_id": "c2"}
    live = client.post(f"/v1/workspaces/{wid}/live-comparison", headers=HEADERS, json={
        "experiment": design, "images": images(result, fids), "measures": [measure(selection=selection, p_from=3)]})
    assert live.status_code == 200, live.text
    [compared] = live.json()["comparisons"]
    assert compared["p_value"]["shown"] and sorted(compared["points"]["value"]) == sorted(values)
    assert client.post(f"/v1/revisions/{result}/review", headers=HEADERS, json={}).status_code == 200
    done = [queued(f"revisions/{result}/common-statistics", compared["spec"]), queued(f"revisions/{result}/descriptive", {"mode": "descriptive", "selection": selection}),
            queued(f"revisions/{result}/export?include_raw=true", None)]
    assert [(job["state"], job["error"]) for job in (store.one(jobs, id=one["job_id"]) for one in done)] == [("succeeded", None)] * 3
