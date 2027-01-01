"""Explicit common statistics on an owned, reviewed region revision."""
import json
import time
from typing import Annotated, Any, Literal

from cytellect_analysis.common_statistics_contracts import (
    COMMON_COMPARISON_REQUESTS,
    CommonStatisticsRequest,
    RegionAssociationResult,
    RegionComparisonResultV2,
    RegionComparisonResultV3,
    result_tag,
)
from cytellect_analysis.older_results import as_before, latest_time_of
from cytellect_analysis.saved_report import read_report
from fastapi import Depends, HTTPException, Response
from pydantic import Discriminator, Tag, TypeAdapter

from .analysis_spec import require_source_strata
from .channel_gates import require_gate_source
from .files import STORAGE_FAULTS
from .regions import is_region, require_compartment_revision
from .request_body import Checked
from .results import result_file
from .storage import read_json
from .workspace_selection import assert_selection


class CommonComparisonView(RegionComparisonResultV2):
    figure: dict[str, Any]


class ExperimentComparisonView(RegionComparisonResultV3):
    figure: dict[str, Any]


class AssociationView(RegionAssociationResult):
    figure: dict[str, Any]


CommonStatisticsView = Annotated[
    Annotated[CommonComparisonView, Tag("comparison")] | Annotated[ExperimentComparisonView, Tag("comparison-3")]
    | Annotated[AssociationView, Tag("association")], Discriminator(result_tag)
]


def register_common_statistics_routes(api, store, owner, revision, queue, job_record):
    Owner = Annotated[str, Depends(owner)]

    @api.post("/v1/revisions/{rid}/common-statistics", status_code=202)
    def calculate(rid: str, body: Checked[CommonStatisticsRequest], who: Owner, figure: Literal["all", "screen"] = "all"):
        """``figure=screen``: draw only the SVG the workspace shows first; the PDF and PNG are drawn when the figure is
        saved (``figure-render``), from the same saved result (genellect/cytellect#317 SP-08). The statistics and the
        saved request are the same either way."""
        from cytellect_analysis.common_statistics_figures import SCREEN_FORMATS
        from cytellect_analysis.region_source import source_fingerprint

        rev = revision(rid, who)
        if not is_region(rev):
            raise HTTPException(422, "region_analysis_required")
        if rev["state"] != "succeeded" or not rev["reviewed"]:
            raise HTTPException(409, "review_required")
        if getattr(getattr(body, "selection", None), "source", None) == "compartment-summary":
            require_compartment_revision(rev)
        require_gate_source(rev, getattr(body, "selection", None))
        require_gate_source(rev, getattr(body, "x_selection", None))
        require_gate_source(rev, getattr(body, "y_selection", None))
        report = read_report(result_file(store, rev, "measurements.json"))
        if report["field_failures"]:
            raise HTTPException(409, "review_required")
        config = {**rev["config"], "review_record": rev["review_record"] or {}}
        if rev["config"].get("recipe", {}).get("source") == "fiji_nuclear_compartment":
            from cytellect_analysis.compartment_review import assert_reviewed_compartments, confirmed_policy
            try:
                assert_reviewed_compartments(config, report, read_json(result_file(store, rev, "provenance.json")))
                if confirmed_policy(config) is not None and body.mode != "region-experimental-unit":
                    raise ValueError("compartment_missing_association_unsupported")
            except STORAGE_FAULTS:
                raise
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from None
        accepted = {
            "revision_id": rid,
            "confirmed_at": time.time(),
            "reviewed_at": config["review_record"].get("confirmed_at"),
            "source_fingerprint": source_fingerprint(report, config),
        }
        with store.transaction() as conn:
            require_source_strata(conn, rev)
            if config.get("workspace_selection"):
                assert_selection(conn, rev["workspace_id"], config["workspace_selection"])
            jid = queue(conn, rev["workspace_id"], rid, "statistics",
                        {**body.model_dump(mode="json"), "_source_review": accepted,
                         **({"_figure_formats": list(SCREEN_FORMATS)} if figure == "screen" else {})})
        return {"job_id": jid}

    @api.get("/v1/jobs/{jid}/common-statistics", response_model=CommonStatisticsView)
    def result(jid: str, who: Owner):
        job = job_record(jid, who)
        payload = job["payload"]
        supported = (
            payload.get("mode") == "region-association" and payload.get("version") in ("1.0.0", "1.1.0", "1.2.0")
        ) or (
            payload.get("mode") == "region-experimental-unit" and payload.get("version") in COMMON_COMPARISON_REQUESTS
        )
        if job["kind"] != "statistics" or not supported or job["state"] != "succeeded" or not job["result_dir"]:
            raise HTTPException(404, "artifact_not_found")
        saved = read_json(store.files.get(job["result_dir"], "result.json"))
        with as_before(latest_time_of(saved)):
            value: CommonComparisonView | ExperimentComparisonView | AssociationView = TypeAdapter(CommonStatisticsView).validate_json(json.dumps(saved))
        if value.revision_id != job["revision_id"]:
            raise HTTPException(409, "region_comparison_source_review_mismatch")
        # As it was checked: checking it once more would hold an earlier result against the rules of today.
        return Response(value.model_dump_json(), media_type="application/json")
