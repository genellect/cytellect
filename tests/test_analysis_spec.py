"""Editing intent persists without creating jobs, adopting masks or inventing study design."""
from copy import deepcopy

import pytest
from cytellect_api.analysis_spec import AnalysisSpec
from cytellect_api.app import create_app
from cytellect_api.db import Store, jobs, schema_head, workspace_analysis_specs
from fastapi.testclient import TestClient
from older_database import older_database
from pydantic import ValidationError
from test_api_worker import HEADERS, authenticated


def test_channel_gate_draft_is_opt_in_and_cannot_coexist_with_legacy_gfp():
    from cytellect_api.analysis_spec import AnalysisSelectionDraft

    assert AnalysisSelectionDraft().model_dump(mode="json") == {"field_ids": [], "gfp": None}
    channel = {"version": "1.0.0", "gate_protocol": "channel-gate/1.0.0", "channel_id": "marker",
               "method": "manual", "threshold": 1.0, "keep": "negative", "reference_sha256": "a" * 64}
    assert AnalysisSelectionDraft(channel_gate=channel).model_dump(mode="json")["channel_gate"]["channel_id"] == "marker"
    legacy = {"version": "1.1.0", "gate_protocol": "gfp-gate/3.0.0", "gfp_channel_id": "gfp",
              "method": "manual", "threshold": 1.0, "keep": "positive"}
    with pytest.raises(ValidationError, match="channel_gate_conflicting_filters"):
        AnalysisSelectionDraft(channel_gate=channel, gfp=legacy)


def setup(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "settings"}).json()["id"]
    return client, app, settings, wid, f"/v1/workspaces/{wid}/analysis-spec"


def test_empty_workspace_spec_round_trip_and_cas_without_execution(tmp_path):
    client, app, settings, wid, path = setup(tmp_path)
    assert client.get(path).json() == {"version": 0, "spec": None}
    spec = AnalysisSpec(channel_assignment_version=0).model_dump(mode="json")
    spec["settings"]["nuclearProbability"] = 0.65
    spec["target"] = "nucleoli"
    response = client.put(path, headers=HEADERS, json={"version": 0, "spec": spec})
    assert response.status_code == 200, response.text
    assert response.json() == {"version": 1, "spec": spec}
    assert app.state.store.one(jobs, workspace_id=wid) is None
    assert client.get(f"/v1/workspaces/{wid}/selection").json()["entries"] == []
    restarted = TestClient(create_app(settings))
    restarted.cookies.update(client.cookies)
    assert restarted.get(path).json() == response.json()
    assert client.put(path, headers=HEADERS, json={"version": 0, "spec": spec}).status_code == 409
    assert client.get(path).json() == response.json()
    spec["settings"]["nuclearProbability"] = 0.7
    assert client.put(path, headers=HEADERS, json={"version": 1, "spec": spec}).json()["version"] == 2


def test_spec_owner_csrf_expiry_and_channel_version(tmp_path):
    client, app, _, wid, path = setup(tmp_path)
    body = {"version": 0, "spec": {"channel_assignment_version": 0}}
    foreign = TestClient(app)
    foreign.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    assert foreign.get(path).status_code == 404
    assert foreign.put(path, headers=HEADERS, json=body).status_code == 404
    assert client.put(path, json=body).status_code == 403
    stale = deepcopy(body)
    stale["spec"]["channel_assignment_version"] = 2
    assert client.put(path, headers=HEADERS, json=stale).status_code == 409
    assert client.get(path).json()["version"] == 0
    assert client.put(path, headers=HEADERS, json=body).status_code == 200
    assert client.delete(f"/v1/workspaces/{wid}", headers=HEADERS).status_code < 300
    assert client.get(path).status_code == 404
    assert client.put(path, headers=HEADERS, json=body).status_code == 404


@pytest.mark.parametrize("patch", [
    {"target": "gfp"}, {"target": "manual"}, {"arbitrary_macro": "run()"},
    {"settings": {"nuclearProbability": 2}}, {"settings": {"nuclearProbability": "0.5"}},
    {"settings": {"nucleolarMinimumArea": 20, "nucleolarMaximumArea": 5}},
    {"selection": {"field_ids": ["same", "same"]}},
    {"figure": {"plot": {"y_min": 10, "y_max": 1}}},
    {"measurement": {"version": "1.2.0", "mode": "automatic_background"}},
])
def test_invalid_drafts_are_rejected(patch):
    with pytest.raises(ValidationError):
        AnalysisSpec.model_validate({"channel_assignment_version": 0, **patch})


def test_unknown_field_is_not_saved(tmp_path):
    client, _, _, _, path = setup(tmp_path)
    response = client.put(path, headers=HEADERS, json={"version": 0, "spec": {
        "channel_assignment_version": 0, "selection": {"field_ids": ["other-workspace-field"]}}})
    assert response.status_code == 422
    assert client.get(path).json()["spec"] is None


def test_experiment_design_persists_and_never_names_unknown_fields(tmp_path):
    client, _, _, _, path = setup(tmp_path)
    experiment = {"version": "1.0.0", "layout": "pair",
                  "groups": [{"id": "dmso", "label": "DMSO"}, {"id": "drug", "label": "Drug"}],
                  "control_group_id": "dmso", "runs": [{"id": "r1", "label": "2026-10-01", "performed_on": "2026-10-01",
                                                        "acquired_on": None}],
                  "independence_confirmed": False, "fields": {}}
    response = client.put(path, headers=HEADERS, json={"version": 0, "spec": {
        "channel_assignment_version": 0, "experiment": experiment}})
    assert response.status_code == 200, response.text
    assert response.json()["spec"]["experiment"] == experiment
    # A spec saved before experiment designs existed still reads back with no design.
    assert AnalysisSpec.model_validate({"channel_assignment_version": 0}).experiment is None
    foreign = {**experiment, "fields": {"other-workspace-field": {"group_id": "dmso", "run_id": "r1"}}}
    response = client.put(path, headers=HEADERS, json={"version": 1, "spec": {
        "channel_assignment_version": 0, "experiment": foreign}})
    assert response.status_code == 422 and response.json()["detail"] == "analysis_spec_unknown_field"
    assert client.get(path).json()["spec"]["experiment"] == experiment


@pytest.mark.parametrize("metric", ["nucleus_count", "nucleus_density_per_mm2", "nucleolar_area_px",
                                    "nucleolar_eccentricity"])
def test_group_comparison_metrics_and_run_figures_persist(tmp_path, metric):
    client, _, _, _, path = setup(tmp_path)
    draft = {"channel_assignment_version": 0, "figure": {"metric": metric, "plot": {"kind": "superplot"}},
             "statistics": {"metric": metric, "design": "paired", "comparisons": [["Drug", "DMSO"]]}}
    response = client.put(path, headers=HEADERS, json={"version": 0, "spec": draft})
    assert response.status_code == 200, response.text
    assert response.json()["spec"]["statistics"]["metric"] == metric
    assert response.json()["spec"]["figure"]["plot"]["kind"] == "superplot"


def test_scatter_and_axis_metrics_persist(tmp_path):
    client, _, _, _, path = setup(tmp_path)
    draft = {"channel_assignment_version": 0, "figure": {"plot": {"kind": "scatter"}},
             "statistics": {"metric": "mean", "x_metric": "median", "x_channel_id": "gfp"}}
    response = client.put(path, headers=HEADERS, json={"version": 0, "spec": draft})
    assert response.status_code == 200, response.text
    assert response.json()["spec"]["figure"]["plot"]["kind"] == "scatter"
    assert response.json()["spec"]["statistics"]["x_metric"] == "median"


@pytest.mark.parametrize("method,threshold", [("manual", 15), ("batch_otsu", None)])
def test_exploratory_gfp_intent_saved_without_control_fields(tmp_path, method, threshold):
    client, _, _, _, path = setup(tmp_path)
    gate = {"version": "1.1.0", "gate_protocol": "gfp-gate/3.0.0", "gfp_channel_id": "gfp",
            "method": method, "threshold": threshold, "values": "raw", "keep": "positive"}
    response = client.put(path, headers=HEADERS, json={"version": 0, "spec": {
        "channel_assignment_version": 0, "selection": {"gfp": gate}}})
    assert response.status_code == 200, response.text
    assert response.json()["spec"]["selection"]["gfp"] == gate


@pytest.mark.sqlite_only
def test_migration_creates_empty_spec_table(tmp_path):
    older_database(tmp_path, "0005")
    migrated = Store(tmp_path)
    assert migrated.one(workspace_analysis_specs, workspace_id="absent") is None
    with migrated.read() as conn:
        assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == schema_head()


def test_what_was_said_of_the_runs_is_kept_with_them(tmp_path):
    """Opened again, an analysis does not ask it again; settings saved before it was said keep their shape."""
    client, _, _, _, path = setup(tmp_path)
    draft = {"channel_assignment_version": 0, "statistics": {"conditions": ["A", "B"], "comparisons": [["A", "B"]]}}
    for version, said in enumerate([None, "separate", "unknown", None]):
        statistics = {**draft["statistics"], **({"runs": said} if said else {})}
        response = client.put(path, headers=HEADERS, json={"version": version, "spec": {**draft, "statistics": statistics}})
        assert response.status_code == 200, response.text
        assert client.get(path).json()["spec"]["statistics"].get("runs", "nothing") == (said or "nothing")
    with pytest.raises(ValidationError):
        AnalysisSpec.model_validate({"channel_assignment_version": 0, "statistics": {"runs": "not_stated"}})


def test_a_figure_without_a_drawing_stays_without_one(tmp_path):
    """#347: a plot the client did not send is not answered with a default that reads as the researcher's choice."""
    client, _, _, _, path = setup(tmp_path)
    draft = {"channel_assignment_version": 0, "figure": {"metric": "area_px", "composition_by": "proposal"},
             "figure_presentation": {"composition": "images-quantification", "legend_terms": None}}
    response = client.put(path, headers=HEADERS, json={"version": 0, "spec": draft})
    assert response.status_code == 200, response.text
    figure = client.get(path).json()["spec"]["figure"]
    assert "plot" not in figure and figure["composition_by"] == "proposal"
    # A draft saved before this reads as it was saved: its default plot stays, and it names nobody.
    earlier = AnalysisSpec.model_validate({"channel_assignment_version": 0, "figure": {"plot": {"kind": "distribution"}}})
    saved = earlier.model_dump(mode="json")["figure"]
    assert saved["plot"]["kind"] == "distribution" and "composition_by" not in saved
    with pytest.raises(ValidationError):
        AnalysisSpec.model_validate({"channel_assignment_version": 0, "figure": {"composition_by": "model"}})
