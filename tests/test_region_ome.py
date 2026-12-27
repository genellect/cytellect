import io
import json
from dataclasses import replace

import numpy as np
import pytest
import tifffile
from cytellect_analysis.images import read_tiff
from cytellect_api.app import create_app
from cytellect_api.db import fields, workspaces
from fastapi.testclient import TestClient
from region_bundles import unpacked
from sqlalchemy import update
from test_api_worker import HEADERS, authenticated
from test_region_cohorts import finish_analysis


def image_bytes(dtype="uint16", count=4, axes="CYX", names=None):
    shape = (count, 12, 16) if axes == "CYX" else (2, count, 12, 16)
    pixels = np.arange(np.prod(shape), dtype=np.uint16).reshape(shape).astype(dtype)
    metadata = {"axes": axes}
    if names is not None:
        metadata["Channel"] = {"Name": names}
    stream = io.BytesIO()
    tifffile.imwrite(stream, pixels, ome=True, photometric="minisblack", metadata=metadata)
    return stream.getvalue(), pixels


def upload(client, wid, content, key="10000000-0000-0000-0000-000000000001", headers=HEADERS):
    return client.post(f"/v1/workspaces/{wid}/region-fields/ome", headers=headers,
        data={"client_upload_id": key}, files={"ome": ("private-name.ome.tif", content, "image/tiff")})


@pytest.mark.parametrize("dtype", ["uint8", "uint16"])
def test_four_channel_ome_retains_exact_planes_names_and_idempotent_retry(tmp_path, dtype):
    client, app, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "ome"}).json()["id"]
    content, pixels = image_bytes(dtype, names=["NCL", "unknown dye", "GFP", "DAPI"])
    response = upload(client, wid, content)
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["image_info"]["shape"] == [12, 16]
    channels = result["image_info"]["channels"]
    assert [item["stain"] for item in channels] == ["NCL", "unknown dye", "GFP", "DAPI"]
    assert all(item["identity_source"] == "ome_metadata" and "role" not in item for item in channels)
    for index, channel in enumerate(channels):
        array = np.load(app.state.store.safe_path("workspaces", wid, "fields", result["id"], f"channel-{channel['channel_id']}.npy"))
        np.testing.assert_array_equal(array, pixels[index])
        assert array.dtype == pixels.dtype
    assert "private-name" not in response.text
    assert upload(client, wid, content).json() == result
    assert len(app.state.store.rows(fields, workspace_id=wid)) == 1
    assert len(list(app.state.store.safe_path("workspaces", wid, "fields").iterdir())) == 1
    changed, _ = image_bytes(dtype, names=["changed", "b", "c", "d"])
    assert upload(client, wid, changed).status_code == 409
    assert upload(client, wid, content, headers={}).status_code == 403
    foreign = TestClient(app)
    foreign.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    assert upload(foreign, wid, content).status_code == 404
    # The legacy fixed-role parser still accepts at most three channels.
    original = app.state.store.safe_path("workspaces", wid, "fields", result["id"], "ome.tif")
    with pytest.raises(ValueError):
        read_tiff(original, channel_indices=[0, 1, 2, 3])


@pytest.mark.parametrize("count", [1, 2, 3])
def test_unnamed_ome_channels_do_not_invent_stains_or_nuclear_roles(tmp_path, count):
    client, _, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "unknown"}).json()["id"]
    content, _ = image_bytes(count=count)
    response = upload(client, wid, content)
    assert response.status_code == 201, response.text
    channels = response.json()["image_info"]["channels"]
    assert len(channels) == count
    assert all(channel["stain"] is None and channel["identity_source"] == "unresolved" for channel in channels)


@pytest.mark.parametrize("kind", ["ZCYX", "TCYX", "many_channels", "float", "multiple_series", "corrupt"])
def test_unsupported_ome_is_rejected_and_temporary_images_are_removed(tmp_path, kind):
    client, app, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "bad"}).json()["id"]
    if kind in ("ZCYX", "TCYX"):
        content, _ = image_bytes(count=2, axes=kind)
    elif kind == "multiple_series":
        stream = io.BytesIO()
        with tifffile.TiffWriter(stream, ome=True) as writer:
            for _ in range(2):
                writer.write(np.zeros((12, 16), np.uint16), photometric="minisblack", metadata={"axes": "YX"})
        content = stream.getvalue()
    elif kind == "corrupt":
        content = b"invalid"
    else:
        content, _ = image_bytes(dtype="float32" if kind == "float" else "uint16", count=5 if kind == "many_channels" else 2)
    response = upload(client, wid, content)
    assert response.status_code == 422, response.text
    assert not app.state.store.rows(fields, workspace_id=wid)
    assert not list(app.state.store.safe_path("workspaces", wid, "fields").iterdir())


def test_ome_respects_workspace_byte_cap_without_retaining_failed_upload(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "cap"}).json()["id"]
    content = image_bytes()[0]
    limited = TestClient(create_app(replace(settings, max_upload_bytes=len(content))))
    limited.cookies.update(client.cookies)
    with app.state.store.transaction() as conn:
        conn.execute(update(workspaces).where(workspaces.c.id == wid).values(bytes=1))
    response = upload(limited, wid, content)
    assert response.status_code == 413 and response.json() == {"detail": "workspace_limit"}
    assert not list(app.state.store.safe_path("workspaces", wid, "fields").iterdir())


def test_ome_manual_region_worker_measures_all_four_original_planes(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "measure"}).json()["id"]
    content, pixels = image_bytes()
    fid = upload(client, wid, content).json()["id"]
    queued = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS,
        json={"field_ids": [fid], "recipe": {"source": "manual", "region_set_id": "cell", "label": "Cell"},
              "measurement": {"version": "1.1.0", "mode": "raw_intensity"}})
    assert queued.status_code == 202, queued.text
    rid = queued.json()["revision_id"]
    assert not finish_analysis(app, settings)["field_failures"]
    edited = client.post(f"/v1/revisions/{rid}/region-edits", headers=HEADERS,
        json={"field_id": fid, "region_set_id": "cell", "operation": "add", "expected_mask_revision_id": rid,
              "polygon": [[4, 4], [7, 4], [7, 7], [4, 7]]})
    assert edited.status_code == 202, edited.text
    report = finish_analysis(app, settings)
    assert not report["field_failures"]
    rows = report["field_tables"][fid]["rows"]
    assert {row["channel_id"] for row in rows} == {"c1", "c2", "c3", "c4"}
    from cytellect_analysis.masks import polygon_mask
    roi = polygon_mask(pixels.shape[1:], [[4, 4], [7, 4], [7, 7], [4, 7]])
    for index in range(4):
        row = next(value for value in rows if value["channel_id"] == f"c{index + 1}")
        assert row["mean"] == float(pixels[index][roi].mean())
    # The export holds the one file that was uploaded, and the replay reads the four planes from it again.
    from cytellect_analysis.region_exports import replay_region_bundle
    from cytellect_worker.regions import run_region_export
    output = tmp_path / "export-attempt"
    run_region_export(app.state.store, {"revision_id": edited.json()["revision_id"], "workspace_id": wid,
                                        "payload": {"include_raw": True}}, output)
    bundle = unpacked(output)
    raw = bundle / "raw"
    assert [path.name for path in (raw / fid).iterdir()] == ["ome.tif"]
    assert replay_region_bundle(bundle, raw, tmp_path / "replayed")["matched_saved_measurements"]


def ome_bytes(exposure=None, size=0.1625):
    stream = io.BytesIO()
    pixels = np.arange(2 * 12 * 16, dtype=np.uint16).reshape(2, 12, 16)
    tifffile.imwrite(stream, pixels, ome=True, photometric="minisblack", metadata={
        "axes": "CYX", "Channel": {"Name": ["FITC", "DAPI"]}, "AcquisitionDate": "2021-12-01T18:26:09",
        "PhysicalSizeX": size, "PhysicalSizeXUnit": "µm", "PhysicalSizeY": size * 1000, "PhysicalSizeYUnit": "nm",
        **({"Plane": {"ExposureTime": [exposure, exposure], "ExposureTimeUnit": ["ms", "ms"]}} if exposure else {})})
    return stream.getvalue()


def measured_region(client, app, settings, wid, fid):
    queued = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS,
        json={"field_ids": [fid], "recipe": {"source": "manual", "region_set_id": "cell", "label": "Cell"},
              "measurement": {"version": "1.1.0", "mode": "raw_intensity"}})
    assert queued.status_code == 202, queued.text
    finish_analysis(app, settings)
    rid = queued.json()["revision_id"]
    edited = client.post(f"/v1/revisions/{rid}/region-edits", headers=HEADERS,
        json={"field_id": fid, "region_set_id": "cell", "operation": "add", "expected_mask_revision_id": rid,
              "polygon": [[4, 4], [7, 4], [7, 7], [4, 7]]})
    assert edited.status_code == 202, edited.text
    finish_analysis(app, settings)
    return edited.json()["revision_id"]


def test_the_files_pixel_size_and_record_are_used_without_a_confirmation(tmp_path):
    client, app, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "records"}).json()["id"]
    first = upload(client, wid, ome_bytes(1000)).json()
    info = first["image_info"]
    assert info["calibration"] == {"pixel_size_x_um": 0.1625, "pixel_size_y_um": pytest.approx(0.1625), "source": "file"}
    assert info["acquisition"]["acquired_on"] == "2021-12-01"
    assert info["acquisition"]["channels"]["c1"]["exposure_ms"] == 1000
    second = upload(client, wid, ome_bytes(500), key="10000000-0000-0000-0000-000000000002").json()
    found = client.get(f"/v1/workspaces/{wid}/acquisition").json()
    assert found["settings"]["state"] == "different" and found["channels"]["c1"]["differences"][0]["item"] == "exposure_ms"
    assert found["dates"] == {first["id"]: "2021-12-01", second["id"]: "2021-12-01"}
    assert found["pixel_sizes"]["state"] == "same"
    # A file without a record is registered and used like any other; nothing is invented for it.
    plain = upload(client, wid, image_bytes()[0], key="10000000-0000-0000-0000-000000000003").json()["image_info"]
    assert plain["calibration"] is None and plain["calibration_proposal"] is None and plain["acquisition"]["acquired_on"] is None


def test_a_field_registered_before_records_were_kept_is_read_once_from_its_original(tmp_path):
    from cytellect_api.db import fields

    client, app, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "earlier"}).json()["id"]
    field = upload(client, wid, ome_bytes(1000)).json()
    earlier = {key: value for key, value in field["image_info"].items() if key != "acquisition"}
    with app.state.store.transaction() as conn:
        conn.execute(update(fields).where(fields.c.id == field["id"]).values(image_info={**earlier, "calibration": None}))
    assert client.get(f"/v1/workspaces/{wid}/region-fields").json()[0]["image_info"] == field["image_info"]
    # A size confirmed earlier is kept as it was saved.
    confirmed = {"pixel_size_x_um": 0.2, "pixel_size_y_um": 0.2, "confirmed": True}
    with app.state.store.transaction() as conn:
        conn.execute(update(fields).where(fields.c.id == field["id"]).values(image_info={**earlier, "calibration": confirmed}))
    assert client.get(f"/v1/workspaces/{wid}/region-fields").json()[0]["image_info"]["calibration"] == confirmed


def test_a_pixel_size_corrected_after_the_analysis_changes_only_the_areas_in_um2(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "correct"}).json()["id"]
    fid = upload(client, wid, ome_bytes(1000)).json()["id"]
    rid = measured_region(client, app, settings, wid, fid)
    path = f"/v1/revisions/{rid}/region-measurements"
    before = client.get(path).json()["field_tables"][fid]
    assert client.put(f"/v1/workspaces/{wid}/calibration", headers=HEADERS,
                      json={"field_ids": [fid], "pixel_size_x_um": -1, "pixel_size_y_um": 1}).status_code == 422
    changed = client.put(f"/v1/workspaces/{wid}/calibration", headers=HEADERS,
                         json={"field_ids": [fid], "pixel_size_x_um": 0.2, "pixel_size_y_um": 0.2})
    assert changed.status_code == 200, changed.text
    info = changed.json()[0]["image_info"]
    assert info["calibration"] == {"pixel_size_x_um": 0.2, "pixel_size_y_um": 0.2, "source": "entered"}
    assert info["calibration_history"][0]["source"] == "file" and info["calibration_proposal"]["pixel_size_x_um"] == 0.1625
    after = client.get(path).json()["field_tables"][fid]
    for old, new in zip(before["rows"], after["rows"], strict=True):
        assert new["area_um2"] == old["area_px"] * (0.2 * 0.2) != old["area_um2"]
        assert {**new, "area_um2": 0} == {**old, "area_um2": 0}
    assert after["mask_sha256"] == before["mask_sha256"]
    # The saved measurement itself is unchanged, and a cohort for the statistics takes the corrected size.
    from cytellect_api.db import revisions
    saved = app.state.store.one(revisions, id=rid)
    stored = json.loads(app.state.store.safe_path(saved["result_dir"], "measurements.json").read_text(encoding="utf-8"))
    assert stored["field_tables"][fid]["calibration"]["pixel_size_x_um"] == 0.1625
    active = client.get(f"/v1/workspaces/{wid}").json()["active_revision"]
    cohort = client.post(f"/v1/workspaces/{wid}/region-cohorts", headers=HEADERS, json={
        "expected_active_revision_id": active, "sources": [{"field_id": fid, "revision_id": rid}],
        "metadata": {fid: {"condition": "A", "experimental_unit": "1", "sample": "1"}}})
    assert cohort.status_code == 202, cohort.text
    report = finish_analysis(app, settings)
    assert not report["field_failures"]
    assert report["field_tables"][fid]["calibration"] == info["calibration"]
    assert [row["area_um2"] for row in report["field_tables"][fid]["rows"]] == [row["area_um2"] for row in after["rows"]]
    # Correcting it again leaves the cohort, and any result calculated from it, with the size it was calculated with.
    client.put(f"/v1/workspaces/{wid}/calibration", headers=HEADERS,
               json={"field_ids": [fid], "pixel_size_x_um": 0.3, "pixel_size_y_um": 0.3})
    kept = client.get(f"/v1/revisions/{cohort.json()['revision_id']}/region-measurements").json()
    assert kept["field_tables"][fid]["calibration"]["pixel_size_x_um"] == 0.2
    assert client.put(f"/v1/workspaces/{wid}/calibration", headers=HEADERS,
                      json={"field_ids": [fid, "unknown"], "pixel_size_x_um": 1, "pixel_size_y_um": 1}).status_code == 404
