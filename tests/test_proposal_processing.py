"""Proposal settings must survive validation and use the real detector contracts."""
import pytest
from cytellect_analysis.compartment_engine import NucleolarDetectorV11
from cytellect_analysis.nucleolar_detector_v2 import NucleolarDetectorV20, NucleolarDetectorV21
from cytellect_analysis.proposal_contracts import (
    ContextChannel,
    DraftProcessing,
    ProposalContext,
    draft_json_schema,
)
from cytellect_analysis.proposal_validation import validate_draft
from cytellect_analysis.region_contracts import (
    NuclearDetectorSpec,
    RegionCompartmentRecipe,
    ScaledNuclearRecipe,
)
from cytellect_api.proposals import ProposalChannelLink, ProposalDraftRequest, _continuation_context
from test_proposals import CONTEXT, codes, draft


def processing():
    return {
        "version": "1.0.0",
        "nuclei": {"channel": "dapi", "detection_max_side_px": 1024,
                   "detector": NuclearDetectorSpec(probability=0.65).model_dump()},
        "nucleoli": {"channel": "dapi", "detector": NucleolarDetectorV20(relative_threshold=0.55).model_dump()},
        "signal": None,
    }


def test_exact_proposed_settings_build_registered_execution_recipes():
    raw = draft(processing=processing())
    result = validate_draft(CONTEXT, raw, model="test", prompt_version="2026-10-07.1")
    settings = result.draft.processing
    assert settings is not None and settings.nuclei is not None and settings.nucleoli is not None
    nucleus = ScaledNuclearRecipe(region_set_id="nuclei", label="nuclei", defining_channel_id=settings.nuclei.channel,
                                  nuclear_role_source="recorded_stain", detector=settings.nuclei.detector,
                                  detection_max_side_px=settings.nuclei.detection_max_side_px)
    assert nucleus.detector.probability == 0.65 and nucleus.detection_max_side_px == 1024
    child = RegionCompartmentRecipe(region_set_id="nucleoli", label="nucleoli", compartment="nucleoli",
                                    nuclear_revision_id="adopted-parent", nuclear_channel_id="dapi",
                                    defining_channel_id=settings.nucleoli.channel, detector=settings.nucleoli.detector)
    assert child.detector.relative_threshold == 0.55


def test_historical_drafts_remain_readable_without_new_settings():
    assert validate_draft(CONTEXT, draft(), model="test", prompt_version="old").draft.processing is None
    assert "processing" not in draft_json_schema(legacy=True)["properties"]
    assert "processing" in draft_json_schema()["required"]


@pytest.mark.parametrize("mutation", [
    lambda p: p["nuclei"]["detector"].update(probability=0),
    lambda p: p["nuclei"]["detector"].update(percentile_low=99.9),
    lambda p: p["nuclei"].update(detection_max_side_px=8192),
    lambda p: p["nucleoli"]["detector"].update(minimum_area_px=100, maximum_area_px=10),
    lambda p: p["nucleoli"]["detector"].update(engine="run-python"),
])
def test_invalid_settings_never_reach_execution(mutation):
    value = processing()
    mutation(value)
    assert codes(draft(processing=value)) == ["proposal_shape_invalid"]


@pytest.mark.parametrize("fbl", ["FBL", "FBL (Opal 570)"])
def test_dapi_poor_uses_nuclear_channel_and_marker_requires_actual_identity(fbl):
    value = processing()
    value["nucleoli"]["channel"] = "ncl"
    assert "proposal_processing_nucleoli_channel_invalid" in codes(draft(processing=value))
    value["nucleoli"]["detector"]["source"] = "marker"
    assert "proposal_processing_marker_not_established" in codes(draft(processing=value))
    context = CONTEXT.model_copy(update={"channels": [*CONTEXT.channels[:2],
        ContextChannel(token="c3", stain=fbl)]})
    value["nucleoli"]["channel"] = "c3"
    raw = draft(processing=value)
    raw["channels"][2]["stain"] = fbl
    assert validate_draft(context, raw, model="test", prompt_version="new").draft.processing is not None


# Images without NCL (the public demo's Hoechst, NPM1 and 5-EU scene): the researcher names NPM1 as the nucleolar
# definition and asks for the area fraction, which describes that definition rather than NCL's signal.
MARKER_CONTEXT = ProposalContext(goal="NPM1 で核小体を決めて、核小体の面積割合を比べたい", field_count=18, condition_count=2, units_known=True, units_per_condition=[3, 3],
                                 pairing_known=True, complete_pair_count=3,
                                 channels=[{"token": "c1", "stain": "Hoechst", "role": "nuclear"},
                                           {"token": "c2", "stain": "NPM1"}, {"token": "c3", "stain": "5-EU"}])


def marker_draft(**changes):
    value = draft(
        channels=[{"token": "c1", "stain": "Hoechst", "role": "nuclear", "reason": "核染色"},
                  {"token": "c2", "stain": "NPM1", "role": "measure", "reason": "核小体を決めるマーカー"},
                  {"token": "c3", "stain": "5-EU", "role": "unused", "reason": "今回は測らない"}],
        processing={"version": "1.0.0",
                    "nuclei": {"channel": "c1", "detection_max_side_px": None, "detector": NuclearDetectorSpec().model_dump()},
                    "nucleoli": {"channel": "c2", "detector": NucleolarDetectorV21().model_dump()}, "signal": None},
        metrics=[{"metric": "nucleolar_area_fraction", "channel": "c2"}],
        statistics={"kind": "comparison", "test": "paired-t", "omnibus": None, "association": None},
        figures=[{"kind": "paired", "metric": "nucleolar_area_fraction", "channel": "c2"}],
        missing_information=[], reference_ids=["kodiha-2011"], rationale="NPM1 で核小体を決め、核に占める面積の割合を比べる。")
    value.update(changes)
    return value


def test_a_recorded_npm1_marker_defines_nucleoli_for_the_area_fraction_without_ncl():
    result = validate_draft(MARKER_CONTEXT, marker_draft(), model="m", prompt_version="p")
    assert result.draft.processing.nucleoli.channel == "c2"
    assert result.draft.processing.nucleoli.detector.source == "marker"
    count = marker_draft(metrics=[{"metric": "nucleolar_count", "channel": "c2"}],
                         figures=[{"kind": "paired", "metric": "nucleolar_count", "channel": "c2"}])
    assert validate_draft(MARKER_CONTEXT, count, model="m", prompt_version="p").draft.metrics[0].metric == "nucleolar_count"
    unnamed = marker_draft(metrics=[{"metric": "nucleolar_area_fraction", "channel": None}],
                           figures=[{"kind": "paired", "metric": "nucleolar_area_fraction", "channel": None}])
    assert validate_draft(MARKER_CONTEXT, unnamed, model="m", prompt_version="p").draft.metrics[0].channel is None


def test_without_ncl_the_nucleolar_metrics_still_need_a_definition_and_ncl_for_the_ratio():
    undefined = marker_draft()
    undefined["processing"]["nucleoli"] = None
    assert {"proposal_ncl_channel_not_acquired", "proposal_ncl_metric_invalid"} <= set(codes(undefined, MARKER_CONTEXT))
    ratio = marker_draft(metrics=[{"metric": "ncl_log2_nucleoplasm_over_nucleoli", "channel": "c2"}],
                         figures=[{"kind": "paired", "metric": "ncl_log2_nucleoplasm_over_nucleoli", "channel": "c2"}])
    assert "proposal_ncl_metric_invalid" in codes(ratio, MARKER_CONTEXT)
    unmeasured = marker_draft(metrics=[{"metric": "nucleolar_area_fraction", "channel": "c3"}],
                              figures=[{"kind": "paired", "metric": "nucleolar_area_fraction", "channel": "c3"}])
    assert "proposal_ncl_metric_invalid" in codes(unmeasured, MARKER_CONTEXT)


def test_a_stain_that_is_not_a_nucleolar_marker_never_defines_nucleoli():
    raw = marker_draft()
    raw["channels"][2]["role"] = "measure"
    raw["processing"]["nucleoli"]["channel"] = "c3"
    assert "proposal_processing_marker_not_established" in codes(raw, MARKER_CONTEXT)


def test_npm1_defines_nucleoli_only_when_the_researcher_chose_it():
    # NPM1 can leave nucleoli under stress, so the model may not pick it as the definition on its own.
    unasked = MARKER_CONTEXT.model_copy(update={"goal": "核小体の面積割合を比べたい"})
    assert "proposal_processing_marker_not_established" in codes(marker_draft(), unasked)
    # Nor with the dye that a slide's record writes behind it.
    dyed = unasked.model_copy(update={"channels": [ContextChannel(token="c1", stain="Hoechst", role="nuclear"), ContextChannel(token="c2", stain="NPM1 (Opal 570)"), ContextChannel(token="c3", stain="5-EU")]})
    raw = marker_draft()
    raw["channels"][1]["stain"] = "NPM1 (Opal 570)"
    assert "proposal_processing_marker_not_established" in codes(raw, dyed)
    assert validate_draft(dyed.model_copy(update={"goal": MARKER_CONTEXT.goal}), raw, model="m", prompt_version="p").draft.processing is not None
    asked_before = unasked.model_copy(update={"previous_goal": "核小体は nucleophosmin で決めてください"})
    assert validate_draft(asked_before, marker_draft(), model="m", prompt_version="p").draft.processing is not None
    saved = validate_draft(MARKER_CONTEXT, marker_draft(), model="m", prompt_version="p").draft.processing
    follow_up = unasked.model_copy(update={"current_processing": saved})
    assert validate_draft(follow_up, marker_draft(), model="m", prompt_version="p").draft.processing is not None
    # A UBF or FBL marker keeps its earlier rule: a recorded stain is enough.
    fbl = ProposalContext(goal="核小体の面積割合を比べたい", field_count=18, condition_count=2, units_known=True,
                          units_per_condition=[3, 3], pairing_known=True, complete_pair_count=3,
                          channels=[{"token": "c1", "stain": "Hoechst", "role": "nuclear"},
                                    {"token": "c2", "stain": "FBL"}, {"token": "c3", "stain": "5-EU"}])
    raw = marker_draft()
    raw["channels"][1]["stain"] = "FBL"
    assert validate_draft(fbl, raw, model="m", prompt_version="p").draft.processing is not None


@pytest.mark.parametrize("ncl", ["NCL", "Nucleolin (Opal 570)"])
def test_an_ncl_metric_needs_its_ncl_channel_measured(ncl):
    # NCL acquired but marked unused: the plan measures no NCL, so the NCL log2 ratio cannot be proposed on it.
    context = MARKER_CONTEXT.model_copy(update={"background_available": True, "channels": [
        *MARKER_CONTEXT.channels, ContextChannel(token="c4", stain=ncl)]})
    raw = marker_draft(metrics=[{"metric": "ncl_log2_nucleoplasm_over_nucleoli", "channel": "c4"}],
                       figures=[{"kind": "paired", "metric": "ncl_log2_nucleoplasm_over_nucleoli", "channel": "c4"}])
    raw["channels"].append({"token": "c4", "stain": ncl, "role": "unused", "reason": "今回は測らない"})
    assert "proposal_ncl_metric_invalid" in codes(raw, context)
    raw["channels"][3]["role"] = "measure"
    assert validate_draft(context, raw, model="m", prompt_version="p").draft.metrics[0].channel == "c4"


def test_legacy_ncl_definition_is_explicit_not_silently_upgraded():
    value = processing()
    value["nucleoli"] = {"channel": "ncl", "detector": NucleolarDetectorV11().model_dump()}
    assert validate_draft(CONTEXT, draft(processing=value), model="test", prompt_version="new").draft.processing.nucleoli.detector.protocol_version == "1.1.0"


def test_signal_is_a_registered_pixel_detector_not_gfp_cell_classification():
    value = processing()
    value["signal"] = {"channel": "c3", "detector": {"threshold_method": "manual", "threshold": 420}}
    assert DraftProcessing.model_validate(value).signal.detector.threshold == 420
    value["signal"]["channel"] = "unacquired"
    assert "proposal_processing_signal_channel_invalid" in codes(draft(processing=value))


def test_follow_up_carries_actual_settings_and_last_turn_with_opaque_channels():
    links = [ProposalChannelLink(token="ch1", channel_id="dapi", stain="DAPI"),
             ProposalChannelLink(token="ch2", channel_id="ncl", stain="NCL"),
             ProposalChannelLink(token="ch3", channel_id="c3", stain=None)]
    body = ProposalDraftRequest(goal="もう少し細かく", current_processing=processing(),
                                previous_goal="核小体を検出", previous_proposal=draft())
    continued = _continuation_context(CONTEXT, links, body)
    assert continued.current_processing.nuclei.channel == "ch1"
    assert continued.current_processing.nuclei.detector.probability == 0.65
    assert continued.previous_proposal.metrics[1].channel == "ch2"
    assert continued.previous_goal == "核小体を検出"
    assert continued.current_processing.nucleoli.channel == "ch1"
    with pytest.raises(ValueError):
        _continuation_context(CONTEXT, links[:1], body)
    malicious = processing()
    malicious["nuclei"]["file_path"] = "private-file"
    with pytest.raises(ValueError):
        _continuation_context(CONTEXT, links, ProposalDraftRequest(current_processing=malicious))
