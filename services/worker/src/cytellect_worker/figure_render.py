"""Presentation-only worker; never import or call statistical estimators."""
from copy import deepcopy
from functools import partial
from pathlib import Path
from typing import Any, Callable
from zipfile import ZIP_DEFLATED, ZipFile

from cytellect_analysis.common_statistics_contracts import COMMON_COMPARISONS
from cytellect_analysis.common_statistics_figures import (
    FIGURE_VERSION,
    PUBLICATION_VERSIONS,
    render_common_statistics,
)
from cytellect_analysis.descriptive_output import render_descriptive_output
from cytellect_analysis.figures import render_figures
from cytellect_analysis.images import sha256
from cytellect_analysis.region_comparison_figures import render_region_comparison
from cytellect_analysis.statistical_methods import saved_methods_template
from cytellect_api.db import jobs, revisions
from cytellect_api.figure_render import validated_plot
from cytellect_api.observations import write_result
from cytellect_api.storage import read_json, write_json

from .kept_files import keep_file, share_unchanged


def drawn_version(store, job, source, result):
    """The version of the saved publication figure this request draws again (plan FQ-07): asked with the settings of a
    figure drawn before, saving or copying gives that figure, in more formats. Other settings are a new drawing, in the
    current version."""
    plot = job["payload"]["plot"]
    drawings = [row for row in store.rows(jobs, workspace_id=job["workspace_id"], kind="figure-render", state="succeeded")
                if row["payload"].get("source_job_id") == source["id"] and row["payload"].get("plot") == plot and row["result_dir"]]
    if drawings:
        latest = max(drawings, key=lambda row: row["created"])
        figure = read_json(store.files.get(latest["result_dir"], "result.json")).get("figure") or {}
    elif validated_plot(result, {}) == plot:
        figure = result.get("figure") or {}
    else:
        return FIGURE_VERSION
    recorded = figure.get("common_statistics_figure_version")
    return recorded if recorded in PUBLICATION_VERSIONS else FIGURE_VERSION


def run_figure_render(store, job, output):
    source = store.one(jobs, id=job["payload"]["source_job_id"])
    if (source is None or source["workspace_id"] != job["workspace_id"]
            or source["revision_id"] != job["revision_id"] or source["state"] != "succeeded"):
        raise ValueError("figure_source_mismatch")
    result = deepcopy(read_json(store.files.get(source["result_dir"], "result.json")))
    recorded = {"figure": result.get("figure", {})}
    common = result.get("analysis_kind") == "region-association" or result.get("region_comparison_version") in COMMON_COMPARISONS
    version = drawn_version(store, job, source, result) if common else FIGURE_VERSION
    result.pop("figure", None)
    result.pop("source_job_id", None)
    result["spec"]["plot"] = validated_plot(result, job["payload"]["plot"])
    renderer: Callable[[Any, Path], Any]
    if common:
        revision = store.one(revisions, id=source["revision_id"])
        renderer = partial(render_common_statistics, figure_version=version, images=figure_images(store, job, result),
                           list_order=((revision or {}).get("config") or {}).get("list_order") or ())
    elif result.get("analysis_kind") == "region-comparison":
        # Edited figures keep the recorded Methods document version, as export and replay do.
        renderer = partial(render_region_comparison, methods_template=saved_methods_template(recorded))
    elif result.get("source_kind") == "measured-numerical-assay" and result.get("spec", {}).get("mode") != "descriptive":
        renderer = render_figures
    else:
        renderer = partial(render_descriptive_output, methods_template=saved_methods_template(recorded))
    manifest = renderer(result, output)
    manifest["source_files"] = list(dict.fromkeys([*manifest["source_files"], *[f"figure.{suffix}" for suffix in manifest.get("formats", []) if suffix in ("svg", "pdf", "png")]]))
    result["figure"] = manifest
    result["source_job_id"] = source["id"]
    write_result(output, result)
    if store.files.on_disk:  # A container of the Web service has not the files of the earlier result, and keeps nothing.
        share_unchanged(store.files, source["result_dir"], output)
    if manifest.get("status", "ready") == "ready":
        names = manifest["source_files"]
        if any(Path(name).name != name or not (output / name).is_file() for name in names):
            raise ValueError("figure_artifact_mismatch")
        archive = output / "figure.zip"
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
            for name in names:
                bundle.write(output / name, arcname=name)
        write_json(output / "figure-archive.json", {"sha256": sha256(archive), "bytes": archive.stat().st_size})
    return output


def figure_images(store, job, result):
    """The original channel arrays and saved label images of the fields a figure shows as
    representative images (a publication figure of the common statistics, composition images-quantification)."""
    import numpy as np
    from cytellect_analysis.figure_images import ids_in, image_channels, representative_fields
    from cytellect_analysis.regions import _array_hash

    presentation = (result.get("spec", {}).get("plot") or {}).get("presentation") or {}
    if presentation.get("composition") != "images-quantification" or result.get("analysis_kind") == "region-association":
        return None
    order = result["spec"]["plot"].get("group_order") or result["spec"]["conditions"]
    measured, counterstain, _ = image_channels(result)
    sources = {source["field_id"]: source for source in result.get("source_fields") or []}
    loaded = {}
    for field_id, _ in representative_fields(result, order, presentation.get("image_fields")).values():
        source = sources.get(field_id) or {}
        revision = store.one(revisions, id=source.get("analysis_revision_id"))
        if (revision is None or revision["workspace_id"] != job["workspace_id"] or revision["state"] != "succeeded"
                or not revision["result_dir"]):
            continue
        # Only the arrays the saved result records are shown: a field whose labels or channel are missing
        # or differ from the record is left out, and the figure is drawn without images.
        if not store.files.has(revision["result_dir"], field_id, "labels.npy"):
            continue
        labels = np.load(store.files.get(revision["result_dir"], field_id, "labels.npy"), allow_pickle=False, mmap_mode="r")
        if _array_hash(labels, "<u4") != source.get("mask_sha256"):
            continue
        records = (source.get("image_info") or {}).get("channel_arrays") or {}
        channels = {}
        for channel_id, own in zip((measured, counterstain), ids_in(source, measured, counterstain), strict=True):
            record = records.get(own) if channel_id and own else None
            name = f"channel-{own}.npy"
            if record and store.files.field_has(job["workspace_id"], field_id, name):
                path = store.files.field(job["workspace_id"], field_id, name)
                if path.stat().st_size == record["bytes"] and sha256(path) == record["sha256"]:
                    channels[channel_id] = np.load(path, allow_pickle=False, mmap_mode="r")
        if measured in channels and channels[measured].shape == labels.shape:
            loaded[field_id] = {"channels": channels, "labels": labels}
    return loaded


def run_publication_package(store, job, output):
    """Bundle one immutable analysis and its edited figure, preserving their identities."""
    records = [store.one(jobs, id=job["payload"][key]) for key in ("figure_job_id", "analysis_job_id")]
    if any(record is None or record["workspace_id"] != job["workspace_id"]
           or record["revision_id"] != job["revision_id"] or record["state"] != "succeeded"
           or not record["result_dir"] for record in records):
        raise ValueError("figure_source_mismatch")
    figure, analysis = records
    files = store.files
    result = read_json(files.get(figure["result_dir"], "result.json"))
    source_id = result.get("table_id") if result.get("source_kind") == "measured-numerical-assay" else result.get("revision_id")
    if source_id != job["revision_id"]:
        raise ValueError("figure_source_mismatch")
    manifest = result.get("figure", {})
    names = list(dict.fromkeys([*manifest.get("source_files", []), *[f"figure.{suffix}" for suffix in manifest.get("formats", []) if suffix in ("svg", "pdf", "png")]]))
    if not names or any(Path(name).name != name or not files.has(figure["result_dir"], name) for name in names):
        raise ValueError("figure_artifact_mismatch")
    if not files.has(analysis["result_dir"], "analysis.zip"):
        raise ValueError("publication_source_unavailable")
    original = files.get(analysis["result_dir"], "analysis.zip")
    drawn = {name: files.get(figure["result_dir"], name) for name in names}
    output.mkdir(parents=True, exist_ok=True)
    keep_file(files.get(figure["result_dir"], "result.json"), output / "figure-result.json")
    receipt = {"version": "1.0.0", "revision_id": job["revision_id"],
               "figure_job_id": figure["id"], "analysis_job_id": analysis["id"],
               "files": {"analysis.zip": sha256(original), "figure-result.json": sha256(output / "figure-result.json"),
                         **{f"edited-figure/{name}": sha256(path) for name, path in drawn.items()}}}
    write_json(output / "manifest.json", receipt)
    (output / "README.md").write_text(
        "# Cytellect publication package\n\n"
        "`edited-figure/` contains the figure as saved in the workspace. "
        "`figure-result.json` contains its immutable measurements, statistics and plot settings.\n\n"
        "Extract `analysis.zip` and follow its replay instructions to regenerate the masks, "
        "measurements and statistics. Use that pinned Python environment to run "
        "`python replay-figure.py output` for the edited figure. "
        "Changing its appearance does not recalculate statistics. "
        "`manifest.json` records SHA-256 hashes linking these files.\n",
        encoding="utf-8")
    (output / "replay-figure.py").write_text(REPLAY_FIGURE, encoding="utf-8")
    archive = output / "publication.zip"
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.write(original, "analysis.zip")
        for name, path in drawn.items():
            bundle.write(path, f"edited-figure/{name}")
        for name in ("figure-result.json", "manifest.json", "README.md", "replay-figure.py"):
            bundle.write(output / name, name)
    write_json(output / "publication-archive.json", {"sha256": sha256(archive), "bytes": archive.stat().st_size})
    write_json(output / "result.json", {"revision_id": job["revision_id"], "files": ["publication.zip"]})
    return output


REPLAY_FIGURE = """from pathlib import Path
from typing import Any, Callable
import json
import hashlib
import sys
from cytellect_analysis.common_statistics_figures import render_common_statistics
from cytellect_analysis.descriptive_output import render_descriptive_output
from cytellect_analysis.figures import render_figures
from cytellect_analysis.region_comparison_figures import render_region_comparison
root = Path(__file__).resolve().parent
manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
for name, digest in manifest['files'].items():
    path = root / name
    if path.resolve().is_relative_to(root) is False or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError('source file changed')
result = json.loads((root / 'figure-result.json').read_text(encoding='utf-8'))
template = result.get('figure', {}).get('methods_template')
version = result.get('figure', {}).get('common_statistics_figure_version')
result.pop('figure', None)
if result.get('analysis_kind') == 'region-association' or result.get('region_comparison_version') in ('2.0.0', '3.0.0'):
    renderer = render_common_statistics
elif result.get('analysis_kind') == 'region-comparison':
    renderer = render_region_comparison
elif result.get('source_kind') == 'measured-numerical-assay' and result.get('spec', {}).get('mode') != 'descriptive':
    renderer = render_figures
else:
    renderer = render_descriptive_output
destination = Path(sys.argv[1]) if len(sys.argv) > 1 else root / 'regenerated-figure'
if template is not None and renderer in (render_descriptive_output, render_region_comparison):
    renderer(result, destination, methods_template=template)
elif version is not None and renderer is render_common_statistics:
    renderer(result, destination, figure_version=version)
else:
    renderer(result, destination)
"""
