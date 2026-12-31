"""Source-bound, non-inferential statistics inside the supervised worker."""

import zipfile
from pathlib import Path

from cytellect_analysis.descriptive import describe_legacy, describe_regions
from cytellect_analysis.descriptive_contracts import parse_descriptive_request
from cytellect_analysis.descriptive_output import render_descriptive_output
from cytellect_analysis.gfp_selection import gate_of
from cytellect_analysis.images import sha256
from cytellect_analysis.list_order import described_as_listed
from cytellect_analysis.review import unresolved_nucleolar_failures
from cytellect_analysis.saved_report import read_report
from cytellect_analysis.statistical_methods import CURRENT_METHODS_TEMPLATE
from cytellect_api.db import revisions
from cytellect_api.observations import write_result
from cytellect_api.storage import read_json, write_json


def _gfp_source(store, rev, report, request):
    if gate_of(request.selection) is None:
        return None
    from .gfp_sources import load_gate_nuclear_source

    return load_gate_nuclear_source(store, rev, report, request.selection)


def run_descriptive(store, job, output):
    rev = store.one(revisions, id=job["revision_id"])
    preview = job["payload"].get("_automatic_preview") is True
    preview_allowed = (preview and rev is not None
                       and rev["config"].get("analysis_kind") == "region-2d"
                       and rev["config"].get("recipe", {}).get("version") in ("1.2.0", "1.3.0", "1.4.0", "1.5.0", "1.7.0", "1.9.0"))
    if (rev is None or rev["workspace_id"] != job["workspace_id"]
            or rev["state"] != "succeeded" or (not rev["reviewed"] and not preview_allowed)):
        raise ValueError("review_required")
    report = read_report(store.files.get(rev["result_dir"], "measurements.json"))
    accepted = set((rev["review_record"] or {}).get("accepted_invalidated_fields", []))
    if report["field_failures"] or set(report.get("invalidated_nucleoli", [])) - accepted:
        raise ValueError("review_required")
    payload = {key: value for key, value in job["payload"].items() if key != "_automatic_preview"}
    request = parse_descriptive_request(payload)
    generic = rev["config"].get("analysis_kind") == "region-2d"
    if not generic and unresolved_nucleolar_failures(report, rev["config"]):
        raise ValueError("nucleolar_processing_failed")
    snapshot = rev["config"]["field_snapshot"]
    if set(snapshot) != set(rev["config"]["field_ids"]):
        raise ValueError("descriptive_field_snapshot_mismatch")
    from cytellect_analysis.compartment_review import (
        assert_reviewed_compartments,
        confirmed_policy,
        with_compartment_missing,
    )

    config = {**rev["config"], "review_record": rev["review_record"] or {}}
    # Unresolved nucleoli kept as missing (Q-05): the confirmed ledger must still hold for any selection.
    if not preview and confirmed_policy(config) is not None:
        assert_reviewed_compartments(config, report, read_json(store.files.get(rev["result_dir"], "provenance.json")))
    if request.selection.source == "compartment-summary":
        from cytellect_analysis.compartment_observations import describe_compartment_summary

        from .compartment_sources import load_compartment_summaries, load_nucleolar_shapes

        if not generic or preview:
            raise ValueError("descriptive_source_mismatch")
        if request.selection.version == "1.1.0":
            assert_reviewed_compartments(config, report, read_json(store.files.get(rev["result_dir"], "provenance.json")))
        summaries = load_compartment_summaries(store, rev, report)
        shapes = (load_nucleolar_shapes(store, rev, report, summaries)
                  if request.selection.metric in ("nucleolar_eccentricity", "largest_nucleolus_fraction", "nucleolar_circularity") else None)
        result = describe_compartment_summary(report, snapshot, request, summaries,
                                              nuclear=_gfp_source(store, rev, report, request), shapes=shapes)
    elif request.selection.source == "field-summary":
        from cytellect_analysis.field_summary_source import describe_field_summary

        if not generic or preview:
            raise ValueError("descriptive_source_mismatch")
        result = describe_field_summary(report, snapshot, request, nuclear=_gfp_source(store, rev, report, request))
    elif generic:
        if preview and gate_of(request.selection) is not None:
            prefix = "channel_gate" if getattr(request.selection, "channel_gate", None) is not None else "gfp_gate"
            raise ValueError(f"{prefix}_preview_unsupported")
        from .feature_sources import load_nuclear_features

        features = load_nuclear_features(store, rev, report, (request,))
        result = describe_regions(report, snapshot, request, nuclear=_gfp_source(store, rev, report, request),
                                  **({} if features is None else {"features": features}))
    else:
        result = describe_legacy(report, snapshot, request)
    result["revision_id"] = rev["id"]
    if generic and preview:
        from cytellect_analysis.experiment_strata import check_preview_strata
        from cytellect_api.analysis_spec import saved_experiment

        with store.read() as conn:
            check_preview_strata(saved_experiment(conn, rev["workspace_id"]), rev["config"])
    if generic and not preview:
        from cytellect_analysis.experiment_strata import check_source_strata, with_stratum
        from cytellect_api.analysis_spec import saved_experiment

        # The saved design may have changed after the request was accepted (one declared stratum, never pooled).
        with store.read() as conn:
            check_source_strata(saved_experiment(conn, rev["workspace_id"]), rev["config"])
        with_stratum(result, config)
    if generic:
        from cytellect_analysis.mask_corrections import with_mask_corrections

        # Hand edits are part of the measured masks' provenance, not exclusions (requirements U05).
        with_mask_corrections(result, report, read_json(store.files.get(rev["result_dir"], "provenance.json")))
    if preview:
        result["source_review"] = "automatic_unreviewed"
    else:
        with_compartment_missing(result, config)
    described_as_listed(result, config)
    result["figure"] = render_descriptive_output(result, output, methods_template=CURRENT_METHODS_TEMPLATE)
    write_result(output, result)
    if result["figure"].get("status", "ready") == "ready":
        files = result["figure"]["source_files"]
        if not files or any(Path(name).name != name or (output / name).is_symlink()
                            or not (output / name).is_file() for name in files):
            raise ValueError("descriptive_output_artifact_mismatch")
        archive = output / "figure.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for name in files:
                bundle.write(output / name, arcname=name)
        write_json(output / "figure-archive.json", {"sha256": sha256(archive), "bytes": archive.stat().st_size})
    return output
