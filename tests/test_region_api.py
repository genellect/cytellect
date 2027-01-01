"""Private generic 2D ingestion and API boundaries, with exact small pixel fixtures."""

import io
import json
import zipfile

import numpy as np
import pytest
import tifffile
from cytellect_analysis.region_exports import replay_region_bundle
from cytellect_worker.main import process_one
from fastapi.testclient import TestClient
from open_files import answers_close_files  # noqa: F401
from test_api_worker import HEADERS, authenticated

pytestmark = pytest.mark.usefixtures("answers_close_files")


def tiff_bytes(array):
    out = io.BytesIO()
    tifffile.imwrite(out, array, photometric="minisblack")
    return out.getvalue()


def make_field(client, wid, *, labels=True, client_upload_id=None):
    spec = {"channels": [{"channel_id": "actin", "label": "Actin", "identity_confirmed": True}],
            "metadata": {"condition": "control"}}
    if client_upload_id:
        spec |= {"version": "1.1.0", "client_upload_id": client_upload_id}
    pixels = np.full((12, 12), 10, np.uint16)
    pixels[4:6, 4:6] = np.array([[20, 30], [40, 50]], dtype=np.uint16)
    files = {"ch0": ("untrusted-original-name.tif", tiff_bytes(pixels), "image/tiff")}
    if labels:
        plane = np.zeros((12, 12), np.uint32)
        plane[4:6, 4:6] = 17
        files["labels"] = ("labels.tif", tiff_bytes(plane), "image/tiff")
    return client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS,
                       data={"specification": json.dumps(spec)}, files=files)


def region_request(fid, *, source="imported"):
    return {"field_ids": [fid], "recipe": {"region_set_id": "objects", "label": "Reviewed regions", "source": source},
            "backgrounds": {fid: {"actin": {"confirmed": True, "polygon": [[0, 0], [2, 0], [2, 2], [0, 2]]}}}}


def test_generic_upload_keeps_identity_unknown_replication_and_private_preview(tmp_path):
    client, app, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "regions"}).json()["id"]
    response = make_field(client, wid)
    assert response.status_code == 201, response.text
    field = response.json()
    assert field["metadata"]["experimental_unit"] is None
    assert field["image_info"]["channels"][0]["label"] == "Actin"
    assert field["image_info"]["channels"][0]["stain"] is None
    assert field["image_info"]["calibration"] is None
    assert "untrusted-original-name" not in response.text
    assert client.get(f"/v1/workspaces/{wid}/fields").json() == []
    assert len(client.get(f"/v1/workspaces/{wid}/region-fields").json()) == 1
    fid = field["id"]
    preview = client.get(f"/v1/region-fields/{fid}/preview?channel_id=actin")
    assert preview.status_code == 200 and preview.headers["cache-control"] == "no-store"
    assert client.get(f"/v1/fields/{fid}/preview").status_code == 404
    assert client.get(f"/v1/region-fields/{fid}/preview?channel_id=gfp").status_code == 422
    assert client.post(f"/v1/workspaces/{wid}/analyses", headers=HEADERS, json={"field_ids": [fid]}).status_code == 422
    second = TestClient(app)
    second.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    assert second.get(f"/v1/region-fields/{fid}/preview?channel_id=actin").status_code == 404
    assert second.get(f"/v1/workspaces/{wid}/region-fields").status_code == 404
    assert client.delete(f"/v1/workspaces/{wid}", headers=HEADERS).status_code == 200
    assert client.get(f"/v1/region-fields/{fid}/preview?channel_id=actin").status_code == 404


@pytest.mark.parametrize("kind", ["rgb", "float", "wrong-shape", "label-float", "unconfirmed", "partial-calibration"])
def test_generic_rejects_unsupported_input_without_leaving_field(tmp_path, kind):
    client, app, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "invalid"}).json()["id"]
    spec = {"channels": [{"channel_id": "marker", "label": "Marker", "identity_confirmed": True}]}
    image = np.zeros((12, 12), np.uint16)
    labels = np.zeros((12, 12), np.uint32)
    if kind == "rgb":
        image = np.zeros((12, 12, 3), np.uint8)
    if kind == "float":
        image = image.astype(np.float32)
    if kind == "wrong-shape":
        labels = np.zeros((10, 10), np.uint32)
    if kind == "label-float":
        labels = labels.astype(np.float32)
    if kind == "unconfirmed":
        spec["channels"][0]["identity_confirmed"] = False
    if kind == "partial-calibration":
        spec["calibration"] = {"pixel_size_x_um": 0.5, "confirmed": True}
    response = client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS,
                           data={"specification": json.dumps(spec)}, files={
                               "ch0": ("image.tif", tiff_bytes(image), "image/tiff"),
                               "labels": ("labels.tif", tiff_bytes(labels), "image/tiff")})
    assert response.status_code == 422, response.text
    assert client.get(f"/v1/workspaces/{wid}/region-fields").json() == []
    folder = app.state.store.safe_path("workspaces", wid, "fields")
    assert not folder.exists() or not list(folder.iterdir())


def test_generic_manual_initialization_needs_no_labels_but_import_does(tmp_path):
    client, _, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "manual"}).json()["id"]
    field = make_field(client, wid, labels=False)
    assert field.status_code == 201
    fid = field.json()["id"]
    imported = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json=region_request(fid))
    assert imported.status_code == 422 and imported.json()["detail"] == "region_labels_required"
    manual = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS,
                         json=region_request(fid, source="manual"))
    assert manual.status_code == 202


def test_several_edits_are_saved_with_one_request(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "several edits"}).json()["id"]
    fid = make_field(client, wid).json()["id"]
    rid = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json=region_request(fid)).json()["revision_id"]
    assert process_one(app.state.store, settings)
    edit = {"field_id": fid, "region_set_id": "objects", "operation": "add", "polygon": [[8, 8], [11, 8], [11, 11], [8, 11]],
            "expected_mask_revision_id": rid, "then": [{"operation": "delete", "ids": [17]}]}
    refused = client.post(f"/v1/revisions/{rid}/region-edits", headers=HEADERS, json={**edit, "then": [{"operation": "delete", "ids": []}]})
    assert refused.status_code == 422
    newer = client.post(f"/v1/revisions/{rid}/region-edits", headers=HEADERS, json=edit)
    assert newer.status_code == 202, newer.text
    assert process_one(app.state.store, settings)
    result = client.get(f"/v1/revisions/{newer.json()['revision_id']}/region-result?field_id={fid}").json()
    assert result["report"]["field_failures"] == []
    assert [region["id"] for region in result["masks"]["regions"]] == [18]


def corrections(tmp_path):
    """An image with saved outlines, and what the screen says of its corrections: which result they make, and which it follows."""
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "corrections"}).json()["id"]
    fid = make_field(client, wid).json()["id"]
    rid = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json=region_request(fid)).json()["revision_id"]
    assert process_one(app.state.store, settings)
    selection = client.get(f"/v1/workspaces/{wid}/selection").json()
    chosen = client.post(f"/v1/workspaces/{wid}/selection", headers=HEADERS, json={
        "version": selection["version"], "entries": [{"id": fid, "field_id": fid, "revision_id": rid, "exclusion_reason": None}]})
    assert chosen.status_code == 200, chosen.text

    def edit(name, polygon, over=(rid,), start=rid, status=202):
        response = client.post(f"/v1/revisions/{start}/region-edits", headers=HEADERS, json={
            "field_id": fid, "region_set_id": "objects", "operation": "add", "polygon": polygon, "revision_id": name, "adopt_over": list(over)})
        assert response.status_code == status, response.text
        return response.json()

    def used():
        (entry,) = client.get(f"/v1/workspaces/{wid}/selection").json()["entries"]
        return entry["revision_id"]

    def work():
        while process_one(app.state.store, settings):
            pass
    return client, app, wid, fid, rid, edit, used, work


CORNER, OTHER = [[8, 8], [11, 8], [11, 11], [8, 11]], [[8, 0], [11, 0], [11, 3], [8, 3]]
FIRST, SECOND, THIRD = (f"00000000-0000-4000-8000-00000000000{number}" for number in (1, 2, 3))


def test_a_correction_is_used_without_the_page_that_asked_for_it(tmp_path):
    """The page may be closed the moment after: the result takes its place when it is there. Asked for twice, it is one."""
    client, app, wid, fid, rid, edit, used, work = corrections(tmp_path)
    # Another image or result was opened meanwhile: that does not matter to it.
    first = edit(FIRST, CORNER)
    assert first["revision_id"] == FIRST and edit(FIRST, CORNER) == first and used() == rid
    work()
    assert used() == FIRST and edit(FIRST, CORNER) == first
    before = client.get(f"/v1/workspaces/{wid}/selection").json()
    work()
    assert client.get(f"/v1/workspaces/{wid}/selection").json() == before and len(client.get(f"/v1/workspaces/{wid}/revisions").json()) == 2
    # The number belongs to that correction alone, and the record of the correction is the one that it always was.
    assert edit(FIRST, OTHER, status=409)["detail"] == "revision_exists"
    record = next(row for row in client.get(f"/v1/workspaces/{wid}/revisions").json() if row["id"] == FIRST)["config"]
    assert set(record["region_edit"]) == {"field_id", "region_set_id", "operation", "ids", "polygon", "expected_mask_revision_id"} and "adopt_over" not in record


def test_the_last_wish_for_an_image_counts(tmp_path):
    client, app, wid, fid, rid, edit, used, work = corrections(tmp_path)
    edit(FIRST, CORNER)
    edit(SECOND, OTHER, over=(rid, FIRST))
    # Taken back before it was measured: it does not come back by itself afterwards.
    back = client.post(f"/v1/revisions/{rid}/adopt", headers=HEADERS, json={"field_id": fid, "over": [FIRST, SECOND]})
    assert back.status_code == 200 and back.json()["entries"][0]["revision_id"] == rid
    work()
    assert used() == rid
    # An earlier one that ends later does not take the place of the one that followed it.
    edit(THIRD, CORNER, over=(rid, FIRST, SECOND))
    work()
    assert used() == THIRD
    again = client.post(f"/v1/revisions/{FIRST}/adopt", headers=HEADERS, json={"field_id": fid, "over": [THIRD]})
    assert again.json()["entries"][0]["revision_id"] == FIRST == used()


def test_a_correction_does_not_replace_what_another_window_has_chosen(tmp_path):
    client, app, wid, fid, rid, edit, used, work = corrections(tmp_path)
    edit(FIRST, CORNER)
    work()
    edit(SECOND, OTHER)  # made on the first outlines, by a page that does not know of the first correction
    work()
    assert used() == FIRST
    refused = client.post(f"/v1/revisions/{SECOND}/adopt", headers=HEADERS, json={"field_id": fid, "over": [rid]})
    assert refused.status_code == 200 and refused.json()["entries"][0]["revision_id"] == FIRST
    # One that cannot be saved leaves the outlines that there are.
    edit(THIRD, [[5, 5], [6, 5], [6, 6], [5, 6]], over=(FIRST,), start=FIRST)
    work()
    assert used() == FIRST
    foreign = TestClient(app)
    foreign.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    assert foreign.post(f"/v1/revisions/{rid}/adopt", headers=HEADERS, json={"field_id": fid, "over": [FIRST]}).status_code == 404 and used() == FIRST


def test_import_measure_edit_background_recovery_and_review(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "region workflow"}).json()["id"]
    fid = make_field(client, wid).json()["id"]
    config = region_request(fid)
    queued = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json=config)
    assert queued.status_code == 202
    rid = queued.json()["revision_id"]
    assert process_one(app.state.store, settings)
    original = client.get(f"/v1/revisions/{rid}/measurements").json()
    assert original["field_failures"] == []
    row = original["field_tables"][fid]["rows"][0]
    assert row["area_px"] == 4 and row["mean"] == 35 and row["mean_corrected"] == 25
    assert row["integrated"] == 140 and row["integrated_corrected"] == 100
    assert row["area_um2"] is None
    assert client.post(f"/v1/revisions/{rid}/review", headers=HEADERS).status_code == 200
    assert client.get(f"/v1/revisions/{rid}/fields/{fid}/masks").status_code == 409
    assert client.get(f"/v1/revisions/{rid}/region-masks?field_id={fid}").json()["regions"][0]["id"] == 17
    edit = {"field_id": fid, "region_set_id": "objects", "operation": "add",
            "polygon": [[0, 0], [2, 0], [2, 2], [0, 2]], "expected_mask_revision_id": rid}
    stale_mask = client.post(f"/v1/revisions/{rid}/region-edits", headers=HEADERS,
                             json={**edit, "expected_mask_revision_id": "previous-mask"})
    assert stale_mask.status_code == 409 and stale_mask.json()["detail"] == "stale_region_mask"
    assert client.get(f"/v1/workspaces/{wid}").json()["active_revision"] == rid
    response = client.post(f"/v1/revisions/{rid}/region-edits", headers=HEADERS, json=edit)
    assert response.status_code == 202
    newer = response.json()["revision_id"]
    assert client.post(f"/v1/revisions/{rid}/region-edits", headers=HEADERS, json=edit).status_code == 409
    assert process_one(app.state.store, settings)
    failed = client.get(f"/v1/revisions/{newer}/measurements").json()
    assert failed["field_failures"][0]["reason"] == "region_background_overlaps_measured_regions"
    assert client.post(f"/v1/revisions/{newer}/review", headers=HEADERS).status_code == 409
    assert len(client.get(f"/v1/revisions/{newer}/region-masks?field_id={fid}").json()["regions"]) == 2
    config["backgrounds"][fid]["actin"]["polygon"] = [[9, 9], [11, 9], [11, 11], [9, 11]]
    response = client.post(f"/v1/revisions/{newer}/region-reconfigure", headers=HEADERS, json=config)
    assert response.status_code == 202
    latest = response.json()["revision_id"]
    assert process_one(app.state.store, settings)
    report = client.get(f"/v1/revisions/{latest}/measurements").json()
    assert report["field_failures"] == []
    assert report["field_masks"][fid]["mask_revision_id"] == newer
    assert len(report["field_tables"][fid]["rows"]) == 2
    assert client.post(f"/v1/revisions/{latest}/review", headers=HEADERS).status_code == 200
    assert client.get(f"/v1/revisions/{rid}/measurements").json() == original


def test_one_field_descriptive_export_replay_and_ownership(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "description"}).json()["id"]
    fid = make_field(client, wid).json()["id"]
    rid = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS,
                      json=region_request(fid)).json()["revision_id"]
    assert process_one(app.state.store, settings)
    typed = client.get(f"/v1/revisions/{rid}/region-measurements")
    assert typed.status_code == 200 and typed.json()["field_tables"][fid]["rows"][0]["mean"] == 35
    body = {"mode": "descriptive", "selection": {"source": "region", "region_set_id": "objects",
            "channel_id": "actin", "metric": "mean_corrected"},
            "plot": {"preset": "nature-double", "language": "en"}}
    assert client.post(f"/v1/revisions/{rid}/descriptive", headers=HEADERS, json=body).status_code == 409
    assert client.post(f"/v1/revisions/{rid}/review", headers=HEADERS).status_code == 200
    wrong = {**body, "selection": {"source": "legacy-cell", "metric": "gfp_mean"}}
    assert client.post(f"/v1/revisions/{rid}/descriptive", headers=HEADERS, json=wrong).status_code == 422
    queued = client.post(f"/v1/revisions/{rid}/descriptive", headers=HEADERS, json=body)
    assert queued.status_code == 202
    jid = queued.json()["job_id"]
    assert process_one(app.state.store, settings)
    job = client.get(f"/v1/jobs/{jid}").json()
    assert job["state"] == "succeeded", job
    assert job["analysis_mode"] == "descriptive"
    result = client.get(f"/v1/jobs/{jid}/result").json()
    assert result["counts"]["observations"] == 1 and result["counts"]["input_fields"] == 1
    assert result["counts"]["experimental_units"] is None
    assert result["plot_data"][0]["value"] == 25
    assert not {"comparisons", "model", "pvalue"}.intersection(result)
    assert client.get(f"/v1/jobs/{jid}/files/figure.svg").status_code == 200
    assert client.get(f"/v1/jobs/{jid}/files/selection.csv").status_code == 200
    foreign = TestClient(app)
    foreign.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    assert foreign.get(f"/v1/jobs/{jid}/files/figure.svg").status_code == 404
    assert foreign.get(f"/v1/revisions/{rid}/region-measurements").status_code == 404
    export = client.post(f"/v1/revisions/{rid}/export", headers=HEADERS).json()["job_id"]
    assert process_one(app.state.store, settings)
    export_job = client.get(f"/v1/jobs/{export}").json()
    assert export_job["state"] == "succeeded", export_job
    archive = client.get(f"/v1/jobs/{export}/files/analysis.zip")
    assert archive.status_code == 200 and archive.headers["cache-control"] == "no-store"
    extracted = tmp_path / "downloaded-bundle"
    with zipfile.ZipFile(io.BytesIO(archive.content)) as opened:
        assert not any(name.startswith("raw/") for name in opened.namelist())
        assert any(name.endswith("figure.svg") for name in opened.namelist())
        opened.extractall(extracted)
    replay = replay_region_bundle(extracted, app.state.store.safe_path("workspaces", wid, "fields"),
                                  tmp_path / "replayed")
    assert replay["matched_saved_measurements"] and replay["matched_saved_descriptions"]
    assert client.delete(f"/v1/workspaces/{wid}", headers=HEADERS).status_code == 200
    assert client.get(f"/v1/jobs/{export}/files/analysis.zip").status_code == 404


def test_same_workspace_preserves_separate_acquisition_channel_identities(tmp_path):
    client, _, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "identity"}).json()["id"]
    assert make_field(client, wid).status_code == 201
    changed = {"channels": [{"channel_id": "actin", "label": "DNA", "identity_confirmed": True}]}
    response = client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS,
                           data={"specification": json.dumps(changed)}, files={
                               "ch0": ("image.tif", tiff_bytes(np.ones((12, 12), np.uint16)), "image/tiff")})
    assert response.status_code == 201
    imported = client.get(f"/v1/workspaces/{wid}/region-fields").json()
    assert len(imported) == 2
    assert {field["image_info"]["channels"][0]["label"] for field in imported} == {"Actin", "DNA"}


@pytest.mark.parametrize("order", [(1, 4), (4, 1)])
def test_workspace_accepts_channel_subsets_without_discarding_or_renaming(tmp_path, order):
    client, _, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "partial fields"}).json()["id"]
    for count in order:
        spec = {"channels": [{"channel_id": f"c{i}", "label": f"Channel {i}",
                              "identity_confirmed": True} for i in range(count)]}
        files = {f"ch{i}": ("arbitrary.tif", tiff_bytes(np.full((12, 12), i + 1, np.uint16)), "image/tiff")
                 for i in range(count)}
        result = client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS,
                             data={"specification": json.dumps(spec)}, files=files)
        assert result.status_code == 201, result.text
        assert [c["channel_id"] for c in result.json()["image_info"]["channels"]] == [f"c{i}" for i in range(count)]
    stored = client.get(f"/v1/workspaces/{wid}/region-fields").json()
    assert len(stored) == 2
    assert sorted(len(f["image_info"]["channels"]) for f in stored) == [1, 4]
    changed = {"channels": [{"channel_id": "c0", "label": "Unchanged", "stain": "different",
                             "identity_confirmed": True}]}
    separate = client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS,
                           data={"specification": json.dumps(changed)},
                           files={"ch0": ("x.tif", tiff_bytes(np.ones((12, 12), np.uint16)), "image/tiff")})
    assert separate.status_code == 201
    assert separate.json()["image_info"]["channels"][0]["stain"] == "different"
    assert len(client.get(f"/v1/workspaces/{wid}/region-fields").json()) == 3


def test_preview_is_rendered_once_per_display_and_kept_with_the_field(tmp_path, monkeypatch):
    """#317 A7: reopening a workspace serves each plane's preview without rendering it again."""
    import io

    from cytellect_api import regions
    from PIL import Image

    client, app, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "preview"}).json()["id"]
    fid = make_field(client, wid, labels=False).json()["id"]
    url = f"/v1/region-fields/{fid}/preview?channel_id=actin&gain=1"
    first = client.get(url)
    assert first.status_code == 200
    image = Image.open(io.BytesIO(first.content))
    assert image.mode == "L" and image.size == (12, 12)

    def refuse(*args, **kwargs):
        raise AssertionError("the preview was rendered again")

    monkeypatch.setattr(regions, "render_preview_with_display", refuse)
    again = client.get(url)
    assert again.content == first.content
    assert again.headers["x-cytellect-preview-display"] == first.headers["x-cytellect-preview-display"]
    cached = app.state.store.safe_path("workspaces", wid, "fields", fid, "previews")
    assert len(list(cached.glob("*.png"))) == 1 and not list(cached.glob("*.partial"))
    # Other display settings are rendered for themselves.
    monkeypatch.undo()
    other = client.get(f"/v1/region-fields/{fid}/preview?channel_id=actin&gain=2")
    assert other.status_code == 200 and other.content != first.content
    assert len(list(cached.glob("*.png"))) == 2
