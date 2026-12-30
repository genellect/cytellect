"""Real pixels, owned jobs, editable figures and versioned statistical replay."""
import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest
from cytellect_analysis.region_exports import replay_region_bundle
from cytellect_api.db import jobs, revisions
from cytellect_api.storage import read_json
from cytellect_worker.common_statistics import run_common_statistics
from cytellect_worker.figure_render import figure_images
from fastapi.testclient import TestClient
from kept_child import kept_child, process_one  # noqa: F401
from test_api_worker import HEADERS, authenticated
from test_region_comparison_api import comparison_request, reviewed_units


def common_request(association=False):
    request = comparison_request()
    if not association:
        return {**request, "version": "2.0.0", "test": "mann-whitney-u",
                "plot": {"kind": "box", "language": "en", "y_label": "Measured signal"}}
    return {key: value for key, value in {
        **request, "mode": "region-association", "version": "1.0.0",
        "x_selection": request["selection"],
        "y_selection": {**request["selection"], "metric": "integrated_corrected"},
        "acquisition_review": {**request["acquisition_review"], "spatial_sampling_confirmed": True},
        "method": "pearson", "scope": "pooled", "pooling_confirmed": True,
        "plot": {"kind": "scatter", "language": "en", "x_label": "Mean signal", "y_label": "Total signal"},
    }.items() if key not in {"selection", "comparison_family"}}


def units_request():
    """Region comparison 3.0.0: what is compared, and nothing about how, not even whether a background is subtracted."""
    request = comparison_request()
    return {"mode": request["mode"], "version": "3.0.0", "selection": {**request["selection"], "metric": "mean"}, "conditions": request["conditions"],
            "control": request["conditions"][0], "p_from": 2, "plot": {"kind": "superplot", "presentation": {"version": "1.0.0"}}}


@pytest.mark.parametrize("version", ["2.0.0", "3.0.0", "association"])
def test_common_statistics_pixel_job_download_and_replay(tmp_path, version):
    association = version == "association"
    client, app, settings = authenticated(tmp_path)
    wid, rid, _ = reviewed_units(client, app, settings)
    response = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS,
                           json=units_request() if version == "3.0.0" else common_request(association))
    assert response.status_code == 202, response.text
    jid = response.json()["job_id"]
    process_one(app.state.store, settings)
    job_response = client.get(f"/v1/jobs/{jid}")
    assert job_response.status_code == 200, job_response.text
    job = job_response.json()
    assert job["analysis_version"] == ("1.0.0" if association else version)
    assert job["state"] == "succeeded", job
    response = client.get(f"/v1/jobs/{jid}/common-statistics")
    assert response.status_code == 200, response.text
    value = response.json()
    if association:
        assert value["associations"][0]["coefficient"] == pytest.approx(1)
    elif version == "3.0.0":
        assert value["region_comparison_version"] == "3.0.0" and value["p_value"]["shown"]
        assert value["spec"]["test"] == "welch-t" and value["comparisons"][0]["n_a"] == 2
    else:
        assert value["comparisons"][0]["p_holm"] == pytest.approx(1 / 3)
    assert value["figure"]["common_statistics_methods"] == {"kind": "common-statistics", "version": "1.0.0"}
    assert client.get(f"/v1/jobs/{jid}/region-comparison").status_code == 404
    for filename in value["figure"]["source_files"]:
        downloaded = client.get(f"/v1/jobs/{jid}/files/{filename}")
        assert downloaded.status_code == 200, (filename, downloaded.text)
        assert downloaded.headers["cache-control"] == "no-store"
    assert "<text" in client.get(f"/v1/jobs/{jid}/files/figure.svg").text
    assert client.get(f"/v1/jobs/{jid}/files/figure.pdf").content.startswith(b"%PDF")
    foreign = TestClient(app)
    foreign.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    assert foreign.get(f"/v1/jobs/{jid}/common-statistics").status_code == 404
    assert foreign.get(f"/v1/jobs/{jid}/files/figure.pdf").status_code == 404
    altered = dict(app.state.store.one(jobs, id=jid))
    altered["payload"] = {**altered["payload"], "_source_review": {"revision_id": rid}}
    with pytest.raises(ValueError, match="region_comparison_source_review_mismatch"):
        run_common_statistics(app.state.store, altered, tmp_path / "bad-review")
    response = client.post(f"/v1/revisions/{rid}/export?include_raw=true", headers=HEADERS)
    export = response.json()["job_id"]
    process_one(app.state.store, settings)
    assert client.get(f"/v1/jobs/{export}").json()["state"] == "succeeded"
    archive = client.get(f"/v1/jobs/{export}/files/analysis.zip")
    bundle = tmp_path / "bundle"
    with zipfile.ZipFile(io.BytesIO(archive.content)) as opened:
        opened.extractall(bundle)
    verification = replay_region_bundle(bundle, bundle / "raw", tmp_path / "replay")
    key = "matched_saved_associations" if association else "matched_saved_comparisons"
    assert verification["matched_saved_measurements"] and verification[key]
    replayed = json.loads((tmp_path / "replay/statistics/0/result.json").read_text(encoding="utf-8"))
    assert replayed == value
    assert client.delete(f"/v1/workspaces/{wid}", headers=HEADERS).status_code == 200
    assert client.get(f"/v1/jobs/{jid}/common-statistics").status_code == 404
    assert client.get(f"/v1/jobs/{jid}/files/figure.pdf").status_code == 404


@pytest.mark.parametrize("path", ["common-statistics?figure=screen", "descriptive"])
def test_the_same_request_gets_the_job_that_has_not_ended(tmp_path, path):
    """In the Web service it can wait for days for the month's budget, and each opening of the statistics asks again."""
    client, app, settings = authenticated(tmp_path)
    _, rid, _ = reviewed_units(client, app, settings)
    body = common_request() if path.startswith("common") else {"mode": "descriptive", "selection": common_request()["selection"]}

    def ask(**change):
        response = client.post(f"/v1/revisions/{rid}/{path}", headers=HEADERS, json={**body, **change})
        assert response.status_code == 202, response.text
        # Reviewed again, as the screen does before each calculation.
        assert client.post(f"/v1/revisions/{rid}/review", headers=HEADERS, json={}).status_code == 200
        return response.json()["job_id"]

    first = ask()
    assert ask() == first and (other := ask(plot={**body.get("plot", {}), "y_label": "Another"})) != first
    assert process_one(app.state.store, settings) and app.state.store.one(jobs, id=first)["state"] == "succeeded"
    assert ask() not in (first, other)


def test_what_the_researcher_left_out_and_corrected_is_saved_said_and_replayed(tmp_path):
    """An image is left out and an outline is drawn by hand: both are in the result, the legend, Methods and the export, whose
    replay finds a record that somebody changed."""
    client, app, settings = authenticated(tmp_path)
    _, rid, fids = reviewed_units(client, app, settings, (2, 4, 3, 5, 7, 8, 6, 9), left_out=(3,))
    response = client.post(f"/v1/revisions/{rid}/region-edits", headers=HEADERS,
                           json={"field_id": fids[5], "region_set_id": "objects", "operation": "add", "polygon": [[8, 8], [11, 8], [11, 11], [8, 11]]})
    assert response.status_code == 202, response.text
    rid = response.json()["revision_id"]
    process_one(app.state.store, settings)
    assert client.post(f"/v1/revisions/{rid}/review", headers=HEADERS, json={}).status_code == 200
    jid = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json=units_request()).json()["job_id"]
    process_one(app.state.store, settings)
    value = client.get(f"/v1/jobs/{jid}/common-statistics").json()
    # Named by its experiment, which can hold images of several groups. The comparison is made of one analysis and not of a set of
    # results: that knows what was left out of it, and not whether the workspace holds further images, so these need not be all.
    left_out = {"unit": "culture-3", "images": 1, "kept": 0}
    assert value["record"] == {"left_out": [left_out], "left_out_complete": False, "corrected": 1, "images": 7, "detector": None}
    assert [row["experimental_units"] for row in value["counts"]] == [3, 4]
    said = "One experiment (culture-3, 1 image) was left out by the researcher; outlines were corrected by hand in 1 of 7 images."
    for name in ("methods.md", "figure-caption.md"):
        assert said in client.get(f"/v1/jobs/{jid}/files/{name}").text, name
    export = client.post(f"/v1/revisions/{rid}/export?include_raw=true", headers=HEADERS).json()["job_id"]
    process_one(app.state.store, settings)
    bundle = tmp_path / "bundle"
    with zipfile.ZipFile(io.BytesIO(client.get(f"/v1/jobs/{export}/files/analysis.zip").content)) as opened:
        opened.extractall(bundle)
    assert replay_region_bundle(bundle, bundle / "raw", tmp_path / "replay")["matched_saved_comparisons"]
    saved = next(bundle.glob("statistics/*/result.json"))
    assert json.loads(saved.read_text(encoding="utf-8")) == value

    def replayed(record, name):
        """The same bundle with another record, and with hashes that fit it."""
        saved.write_text(json.dumps({**value, "record": record}), encoding="utf-8")
        manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
        manifest["files"][saved.relative_to(bundle).as_posix()] = hashlib.sha256(saved.read_bytes()).hexdigest()
        (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return replay_region_bundle(bundle, bundle / "raw", tmp_path / name)["matched_saved_comparisons"]
    assert not replayed({**value["record"], "left_out": []}, "again")
    # As it was saved before the record told whether these are all.
    earlier = {key: own for key, own in value["record"].items() if key != "left_out_complete"}
    assert replayed(earlier, "earlier") and not replayed({**earlier, "left_out": []}, "changed")
    folder, result = app.state.store.safe_path(app.state.store.one(jobs, id=jid)["result_dir"]), {**value, "record": earlier}
    (folder / "result.json").write_text(json.dumps(result), encoding="utf-8")
    assert "left_out_complete" not in client.get(f"/v1/jobs/{jid}/common-statistics").json()["record"]
    again = client.post(f"/v1/revisions/{rid}/export?include_raw=false", headers=HEADERS).json()["job_id"]
    process_one(app.state.store, settings)
    assert client.get(f"/v1/jobs/{again}").json()["error"] is None


@pytest.mark.parametrize("kind", ["box", "superplot"])
def test_the_workspace_draws_the_screens_figure_first_and_the_other_formats_when_saved(tmp_path, kind):
    """``figure=screen`` (#317 SP-08): the statistics job draws the SVG the screen shows; the same statistics are saved,
    the SVG is the one every-format drawing makes, and a figure-render of the result draws PDF and PNG for saving."""
    client, app, settings = authenticated(tmp_path)
    _, rid, _ = reviewed_units(client, app, settings)
    request = {**common_request(), "plot": {**common_request()["plot"], "kind": kind}}
    jobs_by_figure = {}
    for figure in ("screen", "all"):
        response = client.post(f"/v1/revisions/{rid}/common-statistics?figure={figure}", headers=HEADERS, json=request)
        assert response.status_code == 202, response.text
        jobs_by_figure[figure] = response.json()["job_id"]
        process_one(app.state.store, settings)
    assert client.post(f"/v1/revisions/{rid}/common-statistics?figure=pdf", headers=HEADERS, json=request).status_code == 422
    from cytellect_analysis.common_statistics_figures import render_common_statistics
    for formats in (("pdf",), ("png", "svg"), ("svg", "svg"), ("svg", "tiff"), ()):
        with pytest.raises(ValueError, match="common_statistics_figure_formats_invalid"):
            render_common_statistics({}, tmp_path / "formats", formats=formats)
    screen, full = (client.get(f"/v1/jobs/{jobs_by_figure[name]}/common-statistics").json() for name in ("screen", "all"))
    assert screen["figure"]["formats"] == ["svg"] and full["figure"]["formats"] == ["svg", "pdf", "png"]
    assert not {"figure.pdf", "figure.png", "fields.pdf", "fields.png"} & set(screen["figure"]["source_files"])
    assert "figure.svg" in screen["figure"]["source_files"]
    for filename in screen["figure"]["source_files"]:
        assert client.get(f"/v1/jobs/{jobs_by_figure['screen']}/files/{filename}").status_code == 200, filename
    assert client.get(f"/v1/jobs/{jobs_by_figure['screen']}/files/figure.pdf").status_code == 404
    # Only the drawing differs: the saved statistics and request are the same, and so is the SVG.
    assert {key: value for key, value in screen.items() if key != "figure"} == {key: value for key, value in full.items() if key != "figure"}
    assert (client.get(f"/v1/jobs/{jobs_by_figure['screen']}/files/figure.svg").content
            == client.get(f"/v1/jobs/{jobs_by_figure['all']}/files/figure.svg").content)
    # Saving draws every format from the saved result (the figure-render job the workspace sends before a download).
    response = client.post(f"/v1/jobs/{jobs_by_figure['screen']}/figure-render", headers=HEADERS,
                           json={"request_id": "save", "plot": {}})
    assert response.status_code == 202, response.text
    rendered = response.json()["job_id"]
    process_one(app.state.store, settings)
    drawn = client.get(f"/v1/jobs/{rendered}/figure-render").json()
    assert drawn["figure"]["formats"] == ["svg", "pdf", "png"]
    assert client.get(f"/v1/jobs/{rendered}/files/figure.pdf").content.startswith(b"%PDF")
    assert client.get(f"/v1/jobs/{rendered}/files/figure.png").content.startswith(b"\x89PNG")
    assert (client.get(f"/v1/jobs/{rendered}/files/figure.svg").content
            == client.get(f"/v1/jobs/{jobs_by_figure['all']}/files/figure.svg").content)


@pytest.mark.parametrize("test", ["welch-t", "none"])
def test_common_statistics_estimate_tables_download_with_the_figure_sources(tmp_path, test):
    client, app, settings = authenticated(tmp_path)
    _, rid, _ = reviewed_units(client, app, settings)
    request = {**common_request(), "test": test, "estimates": "comparison-estimates/1.0.0"}
    response = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json=request)
    assert response.status_code == 202, response.text
    jid = response.json()["job_id"]
    process_one(app.state.store, settings)
    files = client.get(f"/v1/jobs/{jid}/common-statistics").json()["figure"]["source_files"]
    # The fixture is not paired, so it has no per-run table.
    assert {"estimates.csv", "estimates-groups.csv"} <= set(files)
    for filename in files:
        downloaded = client.get(f"/v1/jobs/{jid}/files/{filename}")
        assert downloaded.status_code == 200, (filename, downloaded.text)
    # A descriptive comparison names why the difference has no interval.
    estimates = client.get(f"/v1/jobs/{jid}/files/estimates.csv").text
    assert ("inference_not_requested" in estimates) == (test == "none")


def test_compartment_summary_selection_requires_a_nucleoplasm_from_adopted_nucleoli_revision(tmp_path):
    client, app, settings = authenticated(tmp_path)
    _, rid, _ = reviewed_units(client, app, settings)
    request = {**common_request(), "selection": {"source": "compartment-summary", "region_set_id": "cells",
                                                 "channel_id": "actin", "metric": "log2_nucleoplasm_over_nucleolus"}}
    for path in ("common-statistics", "descriptive"):
        body = request if path == "common-statistics" else {"mode": "descriptive", "selection": request["selection"]}
        response = client.post(f"/v1/revisions/{rid}/{path}", headers=HEADERS, json=body)
        assert response.status_code == 422 and response.json()["detail"] == "compartment_summary_source_required"


def test_the_statistics_job_draws_the_representative_images_it_was_asked_for(tmp_path, monkeypatch):
    """#347: the first figure of a comparison holds the images its composition names, as a redraw does; when the images
    cannot be read, what is recorded is what was drawn. The statistics are the same in every case."""
    client, app, settings = authenticated(tmp_path)
    wid, rid, _ = reviewed_units(client, app, settings)

    def calculated(composition):
        plot = {"kind": "superplot", "language": "en", "presentation": {"version": "1.0.0", "composition": composition}}
        response = client.post(f"/v1/revisions/{rid}/common-statistics?figure=screen", headers=HEADERS,
                               json={**common_request(), "plot": plot})
        assert response.status_code == 202, response.text
        process_one(app.state.store, settings)
        jid = response.json()["job_id"]
        return jid, client.get(f"/v1/jobs/{jid}/common-statistics").json()

    def statistics(value):
        return {key: item for key, item in value.items() if key not in ("figure", "spec")}

    jid, drawn = calculated("images-quantification")
    figure = drawn["figure"]
    assert figure["presentation"]["composition"] == "images-quantification" and figure["images"]["fields"]
    assert "images_missing" not in figure
    assert "<image" in client.get(f"/v1/jobs/{jid}/files/figure.svg").text
    # The redraw of the same settings is the same figure.
    response = client.post(f"/v1/jobs/{jid}/figure-render", headers=HEADERS,
                           json={"request_id": "again", "plot": drawn["spec"]["plot"]})
    assert response.status_code == 202, response.text
    process_one(app.state.store, settings)
    assert (client.get(f"/v1/jobs/{response.json()['job_id']}/files/figure.svg").content
            == client.get(f"/v1/jobs/{jid}/files/figure.svg").content)
    _, plain = calculated("quantification")
    assert plain["figure"]["images"] is None and "images_missing" not in plain["figure"]
    # A comparison never fails for its images.
    from cytellect_analysis import figure_images as panels

    def broken(*_args, **_options):
        raise ValueError("need at least one array to concatenate")

    with monkeypatch.context() as patched:
        patched.setattr(panels, "build_panels", broken)
        run_common_statistics(app.state.store, dict(app.state.store.one(jobs, id=jid)), tmp_path / "broken-panels")
    from cytellect_worker import figure_render
    with monkeypatch.context() as patched:
        patched.setattr(figure_render, "figure_images", broken)
        run_common_statistics(app.state.store, dict(app.state.store.one(jobs, id=jid)), tmp_path / "broken-files")
    for name in ("broken-panels", "broken-files"):
        rescued = json.loads((tmp_path / name / "result.json").read_text(encoding="utf-8"))
        assert rescued["figure"]["images_missing"] is True and statistics(rescued) == statistics(drawn)
    # A failure that is not the images' still fails: it is never told as missing images.
    from cytellect_analysis import publication_figure
    with monkeypatch.context() as patched:
        patched.setattr(publication_figure, "draw_comparison", broken)
        with pytest.raises(ValueError, match="need at least one array"):
            run_common_statistics(app.state.store, dict(app.state.store.one(jobs, id=jid)), tmp_path / "broken-figure")
    # Without the stored pixels the comparison is still calculated, and the figure says it has no images.
    for path in app.state.store.safe_path("workspaces", wid, "fields").glob("*/channel-*.npy"):
        path.unlink()
    _, missing = calculated("images-quantification")
    assert missing["figure"]["presentation"]["composition"] == "quantification"
    assert missing["figure"]["images_missing"] is True and missing["figure"]["images"] is None
    assert statistics(drawn) == statistics(plain) == statistics(missing)


def test_only_the_arrays_a_result_records_are_shown_as_its_images(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid, rid, _ = reviewed_units(client, app, settings)
    store = app.state.store
    response = client.post(f"/v1/revisions/{rid}/common-statistics?figure=screen", headers=HEADERS, json={
        **common_request(), "plot": {"kind": "superplot", "language": "en", "presentation": {
            "version": "1.0.0", "composition": "images-quantification"}}})
    assert response.status_code == 202, response.text
    process_one(store, settings)
    result = read_json(store.files.get(store.one(jobs, id=response.json()["job_id"])["result_dir"], "result.json"))

    def shown():
        return len(figure_images(store, {"workspace_id": wid}, result))

    channels = list((store.root / "workspaces" / wid / "fields").glob("*/channel-*.npy"))
    outlines = list((store.root / store.one(revisions, id=rid)["result_dir"]).glob("*/labels.npy"))
    assert shown() == 2
    for paths, change in ((channels, lambda path: path.write_bytes(path.read_bytes() + b" ")), (channels, Path.unlink), (outlines, Path.unlink)):
        saved = {path: path.read_bytes() for path in paths}
        for path in paths:
            change(path)
        assert shown() == 0
        for path, data in saved.items():
            path.write_bytes(data)
    assert shown() == 2
