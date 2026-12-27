"""Collect owned, hash-bound dependency masks without including original images."""
import numpy as np
from cytellect_analysis.images import sha256
from cytellect_analysis.saved_report import read_report
from cytellect_api.db import revisions
from cytellect_api.files import STORAGE_FAULTS

from .compartment_sources import load_compartment_summaries


def bundle_file(find, output, *parts):
    """The path of a saved file that a bundle copies. The bundle checks other things first and then reports a file it
    cannot read, so that is not an error here: such a file is given as a path in the job's own folder where there is none."""
    try:
        return find(*parts)
    except STORAGE_FAULTS:
        raise
    except OSError:
        return output / "missing" / parts[-1]


def collect_dependencies(store, revision, report, provenance):
    """The bundle checks the reports of the parents before it uses them."""
    if revision["config"].get("recipe", {}).get("source") not in {"fiji_nuclear_compartment", "cellpose_cell"}:
        return {}
    recipe = revision["config"]["recipe"]
    summaries = (load_compartment_summaries(store, revision, report)
                 if recipe.get("compartment") == "nucleoplasm" and recipe.get("nucleolar_revision_id") else {})
    dependencies = {}
    parents: dict[str, tuple[dict, str]] = {}  # one analysis made the nuclei of all fields: its report is read once
    for fid in report["field_tables"]:
        identities = provenance["fields"][fid]
        entry = {}
        for kind in ("nuclear", "nucleolar"):
            identity = identities.get(kind + "_source")
            if kind == "nucleolar" and fid in summaries:
                identity = summaries[fid]["nucleolar_revision"]
            if identity is None:
                continue
            source = store.one(revisions, id=identity["revision_id"])
            if (not source or source["workspace_id"] != revision["workspace_id"]
                    or source["state"] != "succeeded" or not source["result_dir"]):
                raise ValueError("region_bundle_parent_identity_mismatch")
            if source["id"] not in parents:
                path = store.files.get(source["result_dir"], "measurements.json")
                parents[source["id"]] = read_report(path), sha256(path)
            source_report, report_sha256 = parents[source["id"]]
            mask = source_report["field_masks"][fid]
            if (mask["mask_sha256"] != identity["mask_sha256"]
                    or mask["mask_revision_id"] != identity["mask_revision_id"]
                    or store.files.record(source["result_dir"], fid, "labels.npy") != mask["file"]
                    or [item for item in source_report["exclusions"] if item["field_id"] == fid] != identity["exclusions"]):
                raise ValueError("region_bundle_parent_identity_mismatch")
            entry[kind] = {"identity": identity}
            if kind == "nuclear":
                entry[kind].update(config=source["config"], report=source_report, report_sha256=report_sha256)
            entry[kind + "_labels"] = np.load(store.files.get(source["result_dir"], fid, "labels.npy"), allow_pickle=False, mmap_mode="r")
        if fid in summaries:
            entry["summary"] = summaries[fid]
        dependencies[fid] = entry
    return dependencies
