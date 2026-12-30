"""Descriptive output retains the same ownership and scientific review gates."""

from typing import Annotated

from cytellect_analysis.descriptive_contracts import DescriptiveRequestType
from cytellect_analysis.gfp_selection import gate_of
from cytellect_analysis.review import unresolved_nucleolar_failures
from cytellect_analysis.saved_report import read_report
from fastapi import Depends, HTTPException

from .analysis_spec import require_preview_strata, require_source_strata
from .channel_gates import require_gate_source
from .db import statistics_under_way
from .files import STORAGE_FAULTS
from .regions import is_region, require_compartment_revision
from .request_body import Checked
from .results import result_file
from .storage import read_json


def register_descriptive_routes(api, store, owner, revision, queue):
    Owner = Annotated[str, Depends(owner)]

    @api.post("/v1/revisions/{rid}/descriptive-preview", status_code=202)
    def descriptive_preview(rid: str, body: Checked[DescriptiveRequestType], who: Owner):
        rev = revision(rid, who)
        if (rev["state"] != "succeeded" or not is_region(rev)
                or rev["config"].get("recipe", {}).get("version") not in ("1.2.0", "1.3.0", "1.4.0", "1.5.0", "1.7.0", "1.9.0")):
            raise HTTPException(409, "workspace_measurements_required")
        if body.selection.source != "region":
            raise HTTPException(422, "descriptive_source_mismatch")
        if gate_of(body.selection) is not None:
            # Control designation and gating are reviewed research decisions, not automatic previews.
            prefix = "channel_gate" if getattr(body.selection, "channel_gate", None) is not None else "gfp_gate"
            raise HTTPException(422, f"{prefix}_preview_unsupported")
        report = read_report(result_file(store, rev, "measurements.json"))
        if report["field_failures"]:
            raise HTTPException(409, "resolve_failed_fields")
        payload = body.model_dump(mode="json")
        payload["_automatic_preview"] = True
        with store.transaction() as conn:
            require_preview_strata(conn, rev)
            jid = queue(conn, rev["workspace_id"], rid, "statistics", payload)
        return {"job_id": jid}

    @api.post("/v1/revisions/{rid}/descriptive", status_code=202)
    def descriptive(rid: str, body: Checked[DescriptiveRequestType], who: Owner):
        rev = revision(rid, who)
        if rev["state"] != "succeeded" or not rev["reviewed"]:
            raise HTTPException(409, "review_required")
        report = read_report(result_file(store, rev, "measurements.json"))
        accepted = set((rev["review_record"] or {}).get("accepted_invalidated_fields", []))
        if report["field_failures"] or set(report.get("invalidated_nucleoli", [])) - accepted:
            raise HTTPException(409, "review_required")
        if not is_region(rev) and unresolved_nucleolar_failures(report, rev["config"]):
            raise HTTPException(409, "resolve_or_explicitly_exclude_failed_nucleoli")
        expected_source = ("region", "compartment-summary", "field-summary") if is_region(rev) else ("legacy-cell",)
        if body.selection.source not in expected_source:
            raise HTTPException(422, "descriptive_source_mismatch")
        from cytellect_analysis.compartment_review import assert_reviewed_compartments, confirmed_policy

        config = {**rev["config"], "review_record": rev["review_record"] or {}}
        try:
            policy = confirmed_policy(config)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        if body.selection.source == "compartment-summary":
            require_compartment_revision(rev)
        if (body.selection.source == "compartment-summary" and body.selection.version == "1.1.0") or policy is not None:
            try:
                assert_reviewed_compartments(config, report, read_json(result_file(store, rev, "provenance.json")))
            except STORAGE_FAULTS:
                raise
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from None
        if is_region(rev):
            require_gate_source(rev, body.selection)
        with store.transaction() as conn:
            if rev["config"].get("analysis_kind") == "region-2d":
                require_source_strata(conn, rev)
            payload = body.model_dump(mode="json")
            jid = statistics_under_way(conn, rid, payload) or queue(conn, rev["workspace_id"], rid, "statistics", payload)
        return {"job_id": jid}
