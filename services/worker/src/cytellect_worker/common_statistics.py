"""Run versioned common statistics without changing the reviewed source."""
import math
from typing import Any

from cytellect_analysis.common_statistics_contracts import (
    CommonStatisticsRequest,
    CommonStatisticsResult,
    RegionAssociationRequest,
    RegionComparisonRequestV2,
    RegionComparisonRequestV3,
)
from cytellect_analysis.gfp_selection import gate_of
from cytellect_analysis.saved_report import read_report
from cytellect_api.db import revisions
from cytellect_api.files import STORAGE_FAULTS
from cytellect_api.observations import write_result
from cytellect_api.storage import read_json, write_json
from cytellect_api.workspace_selection import same_sources, selection_at
from pydantic import TypeAdapter


def _features(store, rev, report, request):
    """Nuclear shape or pixel-signal values (nuclear-features/1.0.0) as a keyword, only for a request that chooses them."""
    from .feature_sources import load_nuclear_features

    features = load_nuclear_features(store, rev, report, (request,))
    return {} if features is None else {"features": features}


def run_common_statistics(store, job, output):
    from cytellect_analysis.common_statistics import analyze_region_association, analyze_region_comparison
    from cytellect_analysis.common_statistics_figures import render_common_statistics
    from cytellect_analysis.region_comparison import source_fingerprint

    from .figure_render import figure_images

    rev = store.one(revisions, id=job["revision_id"])
    if (rev is None or rev["workspace_id"] != job["workspace_id"]
            or rev["state"] != "succeeded" or not rev["reviewed"]
            or rev["config"].get("analysis_kind") != "region-2d"):
        raise ValueError("review_required")
    if rev["config"].get("workspace_selection"):
        with store.read() as conn:
            if not same_sources(rev["config"], selection_at(conn, job["workspace_id"])):
                raise ValueError("workspace_selection_changed")
    from cytellect_analysis.experiment_strata import check_source_strata
    from cytellect_api.analysis_spec import saved_experiment

    # One declared stratum per comparison, under the design saved now (experiment design 1.1.0).
    with store.read() as conn:
        check_source_strata(saved_experiment(conn, rev["workspace_id"]), rev["config"])
    report = read_report(store.files.get(rev["result_dir"], "measurements.json"))
    if report["field_failures"]:
        raise ValueError("review_required")
    config = {**rev["config"], "review_record": rev["review_record"] or {}}
    if rev["config"].get("recipe", {}).get("source") == "fiji_nuclear_compartment":
        from cytellect_analysis.compartment_review import assert_reviewed_compartments
        assert_reviewed_compartments(config, report, read_json(store.files.get(rev["result_dir"], "provenance.json")))
    payload = dict(job["payload"])
    accepted = payload.pop("_source_review", {})
    # The workspace asks for the figure it shows first (SP-08); the other formats are drawn when the figure is saved.
    formats = payload.pop("_figure_formats", None)
    timestamp = accepted.get("confirmed_at")
    if (set(accepted) != {"revision_id", "confirmed_at", "reviewed_at", "source_fingerprint"}
            or isinstance(timestamp, bool) or not isinstance(timestamp, (int, float))
            or not math.isfinite(timestamp) or timestamp <= 0
            or accepted["revision_id"] != rev["id"]
            or accepted["reviewed_at"] != config["review_record"].get("confirmed_at")
            or accepted["source_fingerprint"] != source_fingerprint(report, config)):
        raise ValueError("region_comparison_source_review_mismatch")
    request: RegionComparisonRequestV2 | RegionComparisonRequestV3 | RegionAssociationRequest = TypeAdapter(CommonStatisticsRequest).validate_python(payload)
    if not isinstance(request, RegionAssociationRequest) and (
            request.selection.source == "compartment-summary" or gate_of(request.selection) is not None):
        from .compartment_sources import load_compartment_summaries, load_nucleolar_shapes
        from .gfp_sources import load_gate_nuclear_source

        summaries = (load_compartment_summaries(store, rev, report)
                     if request.selection.source == "compartment-summary" else None)
        shapes = (load_nucleolar_shapes(store, rev, report, summaries)
                  if request.selection.metric in ("nucleolar_eccentricity", "largest_nucleolus_fraction", "nucleolar_circularity") else None)
        nuclear = load_gate_nuclear_source(store, rev, report, request.selection) if gate_of(request.selection) is not None else None
        value = analyze_region_comparison(report, config, request, summaries=summaries, nuclear=nuclear, shapes=shapes,
                                          **_features(store, rev, report, request))
    elif isinstance(request, RegionAssociationRequest) and gate_of(request.x_selection) is not None:
        from .gfp_sources import load_gate_nuclear_source
        nuclear = load_gate_nuclear_source(store, rev, report, request.x_selection)
        value = analyze_region_association(report, config, request, nuclear=nuclear, **_features(store, rev, report, request))
    else:
        calculate = analyze_region_association if request.mode == "region-association" else analyze_region_comparison
        value = calculate(report, config, request, **_features(store, rev, report, request))
    if isinstance(request, RegionComparisonRequestV3):
        from cytellect_analysis.experiment_comparison_result import with_record

        value = with_record(value, report, config, read_json(store.files.get(rev["result_dir"], "provenance.json")))
    # The measured tables are read out: the figure of a comparison of a thousand images needs their memory.
    del report, config
    result: dict[str, Any] = TypeAdapter(CommonStatisticsResult).validate_python(value).model_dump(mode="json")
    del value
    # The representative images are drawn here too, not only when the figure is drawn again (#347). A comparison never
    # fails because a stored image cannot be read: the figure is drawn without the images and says so. In the Web service
    # the storage may be silent only now: then the job ends, and is not kept without its images.
    try:
        images = figure_images(store, job, result)
    except STORAGE_FAULTS:
        raise
    except (EOFError, OSError, ValueError):
        images = {}
    result["figure"] = render_common_statistics(result, output, images=images, validated=True, list_order=rev["config"].get("list_order") or (),
                                                **({"formats": tuple(formats)} if formats else {}))
    write_json(output / "source-review.json", accepted)
    write_result(output, result)
    return output
