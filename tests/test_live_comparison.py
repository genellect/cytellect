"""The comparison answered at once: the same numbers as a saved one, with nothing stored and no job."""
import pytest
from cytellect_api.db import fields, jobs, revisions
from cytellect_worker.main import process_one
from fastapi.testclient import TestClient
from sqlalchemy import update
from test_api_worker import HEADERS, authenticated
from test_region_comparison_api import comparison_request, reviewed_units

SELECTION = comparison_request()["selection"]


@pytest.fixture(scope="module")
def experiment(tmp_path_factory):
    client, app, settings = authenticated(tmp_path_factory.mktemp("live"))
    wid, rid, fids = reviewed_units(client, app, settings)
    return client, app, settings, wid, rid, fids


def asked(**more):
    return {"mode": "region-experimental-unit", "version": "3.0.0", "selection": SELECTION, "conditions": ["A", "B"], "control": "A", "p_from": 2, **more}


def images(rid, fids, groups="AABB", **more):
    return [{"field_id": fid, "revision_id": rid, "condition": group, "experimental_unit": f"culture-{index}", **more}
            for index, (fid, group) in enumerate(zip(fids, groups, strict=True))]


def live(experiment, *comparisons, places=None, status=200):
    client, _, _, wid, rid, fids = experiment
    response = client.post(f"/v1/workspaces/{wid}/live-comparison", headers=HEADERS,
                           json={"images": places or images(rid, fids), "comparisons": list(comparisons) or [asked()]})
    assert response.status_code == status, response.text
    return response.json()


def test_the_answer_is_the_one_a_saved_comparison_has(experiment):
    client, app, settings, wid, rid, fids = experiment
    before = [app.state.store.rows(table, workspace_id=wid) for table in (jobs, revisions)]
    answer = live(experiment)["comparisons"][0]
    assert [app.state.store.rows(table, workspace_id=wid) for table in (jobs, revisions)] == before
    job = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json=asked()).json()["job_id"]
    process_one(app.state.store, settings)
    saved = client.get(f"/v1/jobs/{job}/common-statistics").json()
    for key in ("comparisons", "counts", "omnibus", "p_value", "notes"):
        assert answer[key] == saved[key], key
    assert answer["spec"] == {**saved["spec"], "plot": answer["spec"]["plot"]}
    assert [(row["condition"], row["value"]) for row in answer["units"]] == [(row["condition"], row["value"]) for row in saved["unit_summary"]]
    shown = answer["points"]
    assert sorted((answer["images"][image], region, value) for image, region, value in zip(shown["image"], shown["region"], shown["value"], strict=True)) \
        == sorted((row["field_id"], row["region_id"], row["value"]) for row in saved["plot_data"])


def test_moving_an_image_changes_the_figure_at_once(experiment):
    *_, rid, fids = experiment
    moved = live(experiment, places=images(rid, fids, "ABBB"))["comparisons"][0]
    assert [(row["condition"], row["experimental_units"]) for row in moved["counts"]] == [("A", 1), ("B", 3)]
    assert moved["p_value"]["shown"] is False and moved["left_out"] == [{"condition": "A", "units": 1, "needed": 1}]
    # The same experiment in both groups makes pairs, and an image without a group is not shown.
    pairs = [{**place, "pair": f"day {index % 2}"} for index, place in enumerate(images(rid, fids))]
    assert live(experiment, places=pairs)["comparisons"][0]["spec"]["design"]["kind"] == "paired"
    alone = live(experiment, places=[*images(rid, fids)[:3], {"field_id": fids[3], "revision_id": rid}])["comparisons"][0]
    assert fids[3] not in alone["images"] and len(alone["units"]) == 3


def measured_anew(experiment, fids, mode, version):
    """The same outlines measured in another way, as the workspace does after a detection."""
    client, app, settings, wid, rid, _ = experiment
    response = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json={
        "field_ids": list(fids), "recipe": app.state.store.one(revisions, id=rid)["config"]["recipe"], "backgrounds": {}, "measurement": {"version": version, "mode": mode}})
    assert response.status_code == 202, response.text
    process_one(app.state.store, settings)
    return response.json()["revision_id"]


def test_values_that_were_measured_as_they_are_or_above_an_automatic_background(experiment):
    fids = experiment[-1]
    raw = measured_anew(experiment, fids, "raw_intensity", "1.1.0")
    mean = asked(selection={**SELECTION, "metric": "mean"})
    answer = live(experiment, mean, places=images(raw, fids))
    assert [row["value"] for row in answer["comparisons"][0]["units"]] == [12, 14, 15, 17] and answer["without_result"] == []
    # One image measured in another way than the others is named, not mixed with them.
    mixed = live(experiment, mean, places=[*images(raw, fids)[:3], *images(experiment[4], fids)[3:]])
    assert mixed["without_result"] == [fids[3]] and len(mixed["comparisons"][0]["units"]) == 3


def test_several_measures_in_one_answer(experiment):
    size, count, no_scale = (live(experiment, asked(), asked(selection={**SELECTION, "metric": "area_px", "channel_id": None}),
                                  asked(selection={**SELECTION, "metric": "area_um2", "channel_id": None}))["comparisons"])
    assert size["unit_name"] != count["unit_name"] and {row["value"] for row in count["units"]} == {4}
    # Without a pixel size there is no area in µm²: this measure says so and the others are answered.
    assert no_scale == "no_valid_selected_measurements"


def test_a_corrected_pixel_size_counts_from_the_next_answer(experiment):
    _, app, _, _, _, fids = experiment
    area = asked(selection={**SELECTION, "metric": "area_um2", "channel_id": None})
    store, saved = app.state.store, {}
    with store.transaction() as conn:
        for fid in fids:
            info = saved[fid] = store.one(fields, id=fid)["image_info"]
            conn.execute(update(fields).where(fields.c.id == fid).values(
                image_info={**info, "calibration": {"pixel_size_x_um": .5, "pixel_size_y_um": .5, "source": "entered"}}))
    try:
        assert {row["value"] for row in live(experiment, area)["comparisons"][0]["units"]} == {1}
    finally:
        with store.transaction() as conn:
            for fid, info in saved.items():
                conn.execute(update(fields).where(fields.c.id == fid).values(image_info=info))


def test_only_the_owners_results_are_read(experiment):
    client, app, settings, wid, rid, fids = experiment
    foreign = TestClient(app)
    foreign.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    body = {"images": images(rid, fids), "comparisons": [asked()]}
    assert foreign.post(f"/v1/workspaces/{wid}/live-comparison", headers=HEADERS, json=body).status_code == 404
    other = foreign.post("/v1/workspaces", headers=HEADERS, json={"title": "Another"}).json()["id"]
    assert foreign.post(f"/v1/workspaces/{other}/live-comparison", headers=HEADERS, json=body).status_code == 404
    live(experiment, places=[{**images(rid, fids)[0], "field_id": "nothing"}], status=404)
    live(experiment, places=[images(rid, fids)[0]] * 2, status=422)


def test_a_measure_that_needs_the_outlines_is_left_to_the_statistics_job(experiment):
    assert live(experiment, asked(selection={**SELECTION, "region_set_id": "nuclei", "metric": "circularity", "channel_id": None}),
                status=422)["detail"] == "live_comparison_unsupported"


def test_an_image_whose_detection_failed_is_named(experiment):
    _, app, _, wid, rid, fids = experiment
    store = app.state.store
    unfinished = {**store.one(revisions, id=rid), "id": "unfinished", "state": "failed", "result_dir": None}
    with store.transaction() as conn:
        conn.execute(revisions.insert().values(**unfinished))
    places = images(rid, fids)
    answer = live(experiment, places=[*places[:3], {**places[3], "revision_id": "unfinished"}])
    assert answer["without_result"] == [fids[3]] and len(answer["comparisons"][0]["units"]) == 3
