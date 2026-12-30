import re
from pathlib import Path

import pytest
from cytellect_api.analysis_spec import AnalysisSpec
from cytellect_api.config import Settings
from cytellect_api.run_recipes import build_run_request

ASSIGNMENTS = {"version": 1, "assignments": [{"channel_id": "dna", "stain": "DAPI", "role": "nuclear"},
                                             {"channel_id": "marker", "stain": "FBL", "role": "measure"}]}


def spec(**settings):
    return AnalysisSpec(channel_assignment_version=1, settings=settings).model_dump(mode="json")


def nucleus(draft=None):
    request = build_run_request(draft or spec(), "nuclei", "field", {}, ASSIGNMENTS)
    return {"id": "nuclear_rev", "config": {"recipe": request.recipe.model_dump(mode="json")}}


def test_nuclear_and_compartment_defaults_preserve_source_binding():
    draft = spec()
    parent = nucleus(draft)
    recipe = parent["config"]["recipe"]
    assert recipe["version"] == "1.9.0"
    assert recipe["defining_channel_id"] == "dna"
    assert recipe["detector"]["probability"] == 0.5
    child = build_run_request(draft, "nucleoli", "field", {"nuclei": parent}, ASSIGNMENTS)
    assert child.recipe.detector.rim_exclusion_px == 4
    assert child.recipe.detector.minimum_area_px == 4
    children = {"nuclei": parent, "nucleoli": {"id": "child_rev", "config": {"recipe": child.recipe.model_dump(mode="json")}}}
    inner = build_run_request(draft, "nucleoplasm", "field", children, ASSIGNMENTS)
    assert inner.recipe.nuclear_revision_id == "nuclear_rev"
    assert inner.recipe.nucleolar_revision_id == "child_rev"


def test_a_nuclear_role_that_no_person_chose_is_recorded_as_such():
    def said(parents=None, **decided):
        return build_run_request(spec(), "nuclei", "field", parents or {}, {**ASSIGNMENTS, **decided}).recipe.nuclear_role_source
    assert (said(), said(decided="name"), said(decided="image")) == ("user_selected_role", "recorded_stain", "automatic_role")
    # A name that is none of the recorded stains (nuclei) is the product's reading of it.
    other = {**ASSIGNMENTS, "assignments": [{**one, "stain": "nuclei"} if one["role"] == "nuclear" else one for one in ASSIGNMENTS["assignments"]], "decided": "name"}
    assert build_run_request(spec(), "nuclei", "field", {}, other).recipe.nuclear_role_source == "automatic_role"
    # Detected again it stays so, until a person has said it. What an earlier version recorded is not changed.
    before = {source: {"nuclei": {"id": "r", "config": {"recipe": {**nucleus()["config"]["recipe"], "nuclear_role_source": source}}}} for source in ("automatic_role", "user_selected_role", "recorded_stain")}
    assert said(before["automatic_role"], decided="image") == "automatic_role" and said(before["automatic_role"]) == "user_selected_role"
    assert [said(before[source], decided="image") for source in ("user_selected_role", "recorded_stain")] == ["user_selected_role", "recorded_stain"]


def test_visible_settings_and_background_apply_to_nuclei():
    request = build_run_request(spec(nuclearMaxSide=1024, nuclearProbability=0.7, nuclearNms=0.2, background="automatic"), "nuclei", "field", {}, ASSIGNMENTS)
    assert request.recipe.version == "1.5.0"
    assert request.recipe.detector.probability == 0.7
    assert request.measurement.mode == "automatic_background"


def test_calibrated_marker_and_manual_overrides():
    draft = spec(nucleolarDefinition={"source": "marker", "marker": "marker", "pixelUm": 0.1, "relative": 0.6}, nucleolarSigma=3, nucleolarMinimumArea=12)
    request = build_run_request(draft, "nucleoli", "field", {"nuclei": nucleus(draft)}, ASSIGNMENTS)
    assert request.recipe.defining_channel_id == "marker"
    assert request.recipe.detector.source == "marker"
    assert request.recipe.detector.smoothing_sigma_px == 3
    assert request.recipe.detector.minimum_area_px == 12
    assert request.recipe.detector.rim_exclusion_px == 6


def test_missing_roles_and_stale_assignment_are_not_guessed():
    with pytest.raises(ValueError, match="channel_assignments_changed"):
        build_run_request(spec(), "nuclei", "field", {}, {"version": 0, "assignments": []})
    with pytest.raises(ValueError, match="nuclear_channel_required"):
        build_run_request(spec(), "nuclei", "field", {}, {"version": 1, "assignments": []})
    with pytest.raises(ValueError, match="nuclear_parent_required"):
        build_run_request(spec(), "nucleoli", "field", {}, ASSIGNMENTS)


def test_manual_cell_is_distinct_from_nucleus():
    assignments = {"version": 1, "assignments": [{"channel_id": "actin", "role": "measure", "stain": "actin"}]}
    request = build_run_request(spec(), "cell", "field", {}, assignments)
    assert request.recipe.source == "manual"
    assert request.recipe.region_set_id == "cell"
    assert request.recipe.defining_channel_id == "actin"


def test_manual_cell_requires_no_channel_roles_or_nuclear_image():
    request = build_run_request(spec(), "cell", "field", {}, {"version": 1, "assignments": []})
    assert request.recipe.source == "manual"
    assert request.recipe.region_set_id == "cell"
    assert request.recipe.defining_channel_id is None
    assert request.measurement.mode == "raw_intensity"


def test_background_confirmation_is_scoped_to_each_field_images():
    draft = spec(background="confirmed_roi")
    roi = {"polygon": [[0, 0], [2, 0], [2, 2]], "confirmed": True}
    draft["backgrounds"] = {"field": {"marker": roi}, "other": {"different": roi}}
    draft["confirmed_channel_ids"] = ["marker", "different"]
    request = build_run_request(draft, "cell", "field", {}, ASSIGNMENTS)
    assert request.confirmed_channel_ids == ["marker"]
    assert set(request.backgrounds) == {"field"}
    assert request.measurement is None


def test_new_runs_use_nuclear_scale_1_3_0_and_marker_2_1_0_saved_scales_are_kept():
    """2026-12-25: nuclear-size/1.3.0 is the default and saved nuclei keep the protocol they have; marker 2.2.0 failed
    its pre-registered acceptance criteria and is not the default (explicit 2.2.0 recipes still validate)."""
    draft = spec(nucleolarDefinition={"source": "marker", "marker": "marker", "pixelUm": None, "relative": 0.7})
    fresh = nucleus(draft)
    assert fresh["config"]["recipe"]["detection_scale"] == "nuclear-size/1.3.0"
    assert fresh["config"]["recipe"]["nucleus_diameter_px"] is None
    for earlier in ("nuclear-size/1.0.0", "nuclear-size/1.1.0"):
        saved = {key: value for key, value in fresh["config"]["recipe"].items() if key != "nucleus_diameter_px"}
        old = {"id": "old", "config": {"recipe": {**saved, "version": "1.7.0", "detection_scale": earlier}}}
        rerun = build_run_request(draft, "nuclei", "field", {"nuclei": old}, ASSIGNMENTS)
        assert rerun.recipe.model_dump(mode="json") == old["config"]["recipe"]
    given = {"id": "given", "config": {"recipe": {**fresh["config"]["recipe"], "nucleus_diameter_px": 85.0}}}
    assert build_run_request(draft, "nuclei", "field", {"nuclei": given}, ASSIGNMENTS).recipe.nucleus_diameter_px == 85
    child = build_run_request(draft, "nucleoli", "field", {"nuclei": fresh}, ASSIGNMENTS)
    assert child.recipe.detector.protocol_version == "2.1.0"
    assert not hasattr(child.recipe.detector, "minimum_contrast_snr")
    explicit = build_run_request(spec(nucleolarDefinition=draft["settings"]["nucleolarDefinition"], nucleolarMinimumArea=9),
                                 "nucleoli", "field", {"nuclei": fresh}, ASSIGNMENTS)
    assert explicit.recipe.detector.minimum_area_px == 9



def test_a_setting_takes_the_earlier_way_of_sizing_nuclei_back_into_use(tmp_path, monkeypatch):
    """Roll-back RB-5: new runs use nuclear-size/1.1.0 again, without another release."""
    earlier = build_run_request(spec(), "nuclei", "field", {}, ASSIGNMENTS, "nuclear-size/1.1.0").recipe
    assert (earlier.version, earlier.detection_scale) == ("1.7.0", "nuclear-size/1.1.0")
    monkeypatch.setenv("CYTELLECT_DATA_DIR", str(tmp_path))
    assert Settings.from_env().nuclear_scale is None
    monkeypatch.setenv("CYTELLECT_NUCLEAR_SCALE", "nuclear-size/1.1.0")
    assert Settings.from_env().nuclear_scale == "nuclear-size/1.1.0"
    monkeypatch.setenv("CYTELLECT_NUCLEAR_SCALE", "nuclear-size/9.9.9")
    with pytest.raises(ValueError, match="nuclear_scale_protocol_invalid"):
        Settings.from_env()
    # The Docker edition passes on only what compose.yaml names: to the worker, which builds the runs.
    services = re.split(r"(?m)^  (\w+):\n", (Path(__file__).resolve().parents[1] / "compose.yaml").read_text(encoding="utf-8"))
    worker = services[services.index("worker") + 1]
    assert "CYTELLECT_NUCLEAR_SCALE: ${CYTELLECT_NUCLEAR_SCALE:-}" in worker.partition("volumes:")[0]


@pytest.mark.parametrize("saved", ["1.1.0", "1.3.0"])
def test_raw_values_are_measured_as_the_analysis_has_measured_them_so_far_whatever_its_settings_say(saved):
    """Settings that an earlier version saved, before anything was measured, do not keep the way of that version."""
    draft = spec(background="raw") | {"measurement": {"version": saved, "mode": "raw_intensity"}}
    assert build_run_request(draft, "nuclei", "field", {}, ASSIGNMENTS).measurement.version == "1.3.0"
    assert build_run_request(draft, "nuclei", "field", {}, ASSIGNMENTS, raw_version="1.1.0").measurement.version == "1.1.0"
