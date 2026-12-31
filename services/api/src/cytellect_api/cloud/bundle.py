"""What a container needs to do one job: its bundle, the rows and the files that the job reads, and nothing else
(docs/drafts/cloud-migration/units-worker.md, K12-1).

A container has no database and no key of the storage. It gets the bundle, puts the rows into a database of its own and the files into a
folder, and does the job there with the code of a PC (cytellect_worker.cloud). So this module says for each kind of job what that
code will ask for. What it leaves out ends the job there as `bundle_incomplete`: nothing is ever calculated without it.

A bundle holds rows of one workspace alone. A revision of another one that a condition names stands under `absent`, like what is not
there at all, and the job answers as it does on a PC, which finds nothing.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from cytellect_analysis.nuclear_features import selections_of
from cytellect_analysis.saved_files import statistics_files
from cytellect_analysis.saved_report import read_report
from sqlalchemy import Table

from ..db import (
    Store,
    attempts,
    fields,
    jobs,
    replaced_fields,
    revisions,
    rows_by_id,
    tables,
    workspace_analysis_specs,
    workspace_selections,
    workspaces,
)
from ..files import STORAGE_FAULTS
from ..observations import SUMMARY
from ..outcomes import outcome_of
from ..storage import read_json
from ..stored_arrays import kept_files, original_of
from ..workspace_selection import selection_at

SOURCES = ("nuclear_revision_id", "nucleolar_revision_id")
# The nucleoli of a nucleus are described from the outlines of both, and not from the summary alone.
SHAPES = ("nucleolar_eccentricity", "largest_nucleolus_fraction", "nucleolar_circularity")
GATES = ("gfp_gate", "channel_gate", "positivity")
OURS = ("lab_id", "storage")  # Columns of the Web service: whose a row is, and where its files are kept. No job reads them.


@dataclass
class Bundle:
    """`rows` by the name of their table. `files` by the names that they have on a PC, as Files is asked for them (files.py): the place of
    a result, or "workspaces/<number>/fields/<number>", and the name there. `absent` is what a PC does not find either."""
    rows: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    files: list[tuple[str, str]] = field(default_factory=list)
    absent_rows: list[tuple[str, str]] = field(default_factory=list)
    absent_files: list[tuple[str, str]] = field(default_factory=list)


def image_place(workspace: str, image: str) -> str:
    return f"workspaces/{workspace}/fields/{image}"


def table_place(workspace: str, table: str) -> str:
    return f"workspaces/{workspace}/tables/{table}"


def _selections(spec: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [spec[name] for name in ("selection", "x_selection", "y_selection") if isinstance(spec.get(name), Mapping)]


class _Collected:
    """The bundle of one job while it is put together. Each row and file is in it once."""

    def __init__(self, store: Store, job: Mapping[str, Any]):
        self.store, self.workspace = store, job["workspace_id"]
        self._rows: dict[tuple[str, str], dict[str, Any]] = {}
        self._ahead: dict[tuple[str, str], dict[str, Any]] = {}
        self._gone: dict[tuple[str, str], None] = {}
        self._files: dict[tuple[str, str], bool] = {}
        self._reports: dict[tuple[str, str], Any] = {}

    def bundle(self) -> Bundle:
        rows: dict[str, list[dict[str, Any]]] = {}
        for (table, _), row in self._rows.items():
            rows.setdefault(table, []).append({name: None if name in OURS else value for name, value in row.items()})
        return Bundle(rows, [file for file, there in self._files.items() if there], list(self._gone),
                      [file for file, there in self._files.items() if not there])

    # --- rows ---

    def add(self, table: Table, row: Mapping[str, Any], key: str = "id") -> dict[str, Any]:
        return self._rows.setdefault((table.name, row[key]), dict(row))

    def ask_ahead(self, images: Iterable[str], results: Iterable[Any]) -> None:
        """What is asked for one by one below, asked for together: a job can be about a thousand images. A result brings those that its regions
        were found with. What the database does not have is asked for again, and then is `absent`."""
        images = [*images]
        wanted = {number for number in results if isinstance(number, str)}
        places = []
        with self.store.read() as conn:
            self._ahead.update({(fields.name, number): row for number, row in rows_by_id(conn, fields, images).items()})
            while wanted := {number for number in wanted if (revisions.name, number) not in self._ahead}:
                found = rows_by_id(conn, revisions, wanted)
                self._ahead.update({(revisions.name, number): row for number, row in found.items()})
                places += [row["result_dir"] for row in found.values() if row["result_dir"]]
                wanted = {number for row in found.values() for name in SOURCES if isinstance(number := (row["config"].get("recipe") or {}).get(name), str)}
        self.store.files.ask_ahead(places, [(self.workspace, image) for image in images])

    def row(self, table: Table, number: Any) -> dict[str, Any] | None:
        """A row of this workspace by its number. None, and `absent`, for one of another workspace or of none."""
        if not isinstance(number, str):
            return None
        if (known := self._rows.get((table.name, number))) is not None:
            return known
        found = self._ahead.pop((table.name, number), None) or self.store.one(table, id=number)
        if found is None or found["workspace_id"] != self.workspace:
            self._gone[table.name, number] = None
            return None
        return self.add(table, found)

    def revision(self, number: Any) -> dict[str, Any] | None:
        """A result that can be read, or None. Its row has the outcome, for which its report would be read otherwise."""
        row = self.row(revisions, number)
        if row is None or row["state"] != "succeeded" or not row["result_dir"]:
            return None
        if row["outcome"] is None or row["outcome"].get("unreadable"):
            row["outcome"] = outcome_of(self.store, row)
        return row

    def image(self, number: str) -> dict[str, Any] | None:
        """The row of an image, also of one that a later reading took the place of (Store.field)."""
        row = self.row(fields, number)
        if row is None and self.row(replaced_fields, number) is not None:
            return self._rows[replaced_fields.name, number]
        self._gone.pop((replaced_fields.name, number), None)
        if row is None:
            self._gone[replaced_fields.name, number] = None
        return row

    # --- files ---

    def files(self, place: str, names: Iterable[str]) -> None:
        """Files of a result, or of an image or a table."""
        for name in names:
            if (place, name) not in self._files:
                self._files[place, name] = self._has(place, name)

    def _has(self, place: str, name: str) -> bool:
        parts, files = place.split("/"), self.store.files
        if parts[0] != "workspaces" or parts[2] not in ("fields", "tables"):
            return files.has(place, name)
        if parts[2] == "fields":
            return files.field_has(parts[1], parts[3], name)
        try:
            files.table(parts[1], parts[3], name)
        except FileNotFoundError:
            return False
        return True

    def pixels(self, number: str, saved: Mapping[str, Any] | None = None, only: str = "") -> None:
        """An image with the files that are kept of it. An array that is made from one of them is made again in the container. `saved`:
        what the revision says of the image, whose files the job asks for. `only`: those whose names begin so."""
        row = self.image(number)
        if row is None:
            return
        info, place = row["image_info"] or {}, image_place(self.workspace, number)
        if info.get("kind") == "region-2d":
            names = [*kept_files(info), *kept_files((saved or {}).get("image_info") or info)]
        else:  # An image of the first releases, whose arrays nobody makes again.
            names = [*(f"{role}.tif" for role in info.get("inputs", ())),
                     *(f"{role}.npy" for role in info.get("channel_roles", ("dapi", "ncl", "gfp")))]
        self.files(place, [name for name in names if name.startswith(only)])

    def array(self, number: str, name: str) -> None:
        """One array of an image, or the file that it is made from."""
        if (row := self.image(number)) is not None:
            self.files(image_place(self.workspace, number), [original_of(row["image_info"] or {}, name) or name])

    def report(self, revision: Mapping[str, Any]) -> Mapping[str, Any]:
        return self._read(revision, "measurements.json", read_report)

    def provenance(self, revision: Mapping[str, Any]) -> Mapping[str, Any]:
        return self._read(revision, "provenance.json", read_json).get("fields", {})

    def _read(self, revision: Mapping[str, Any], name: str, read: Any) -> Mapping[str, Any]:
        """A file that decides what else is needed. Where it is not there the job will say so, and needs nothing more."""
        place = revision["result_dir"]
        if (place, name) not in self._reports:
            self._reports[place, name] = self._opened(place, name, read)
        return self._reports[place, name]

    def _opened(self, place: str, name: str, read: Any) -> Mapping[str, Any]:
        """The same of one that is not kept. Of a file that cannot be read the job will say so as well: it gets it as it is."""
        self.files(place, [name])
        if not self._files[place, name]:
            return {}
        try:
            found = read(self.store.files.get(place, name))
        except STORAGE_FAULTS:
            raise
        except ValueError:
            return {}
        return found if isinstance(found, Mapping) else {}

    def comparison(self, job: Mapping[str, Any]) -> Mapping[str, Any]:
        """A saved comparison without its observations, where it was saved so (observations.py). An export asks for all those of an
        analysis, so none is kept here."""
        place = job["result_dir"]
        self.files(place, ["result.json", SUMMARY])
        return self._opened(place, SUMMARY if self._files[place, SUMMARY] else "result.json", read_json)

    # --- what several kinds of jobs need ---

    def outlines(self, revision: Mapping[str, Any] | None, images: Iterable[str]) -> None:
        """A result from which the outlines of these images are taken, as a source or as the version before."""
        if revision is not None:
            self.files(revision["result_dir"], ["measurements.json", "provenance.json", *(
                f"{image}/{'labels.npy' if revision['config'].get('analysis_kind') == 'region-2d' else 'masks.npz'}" for image in images)])

    def sources(self, recipe: Mapping[str, Any], images: Sequence[str]) -> None:
        """The nuclei and the nucleoli that a compartment, or a cell, was found with."""
        for name in SOURCES:
            if recipe.get(name) and (source := self.revision(recipe[name])) is not None:
                self.outlines(source, images)
                # Whether other nuclei are the same ones is told by what they were found with (mask_dependencies.py).
                self.sources(source["config"].get("recipe") or {}, images)

    def origin(self, report: Mapping[str, Any], image: str, *names: str) -> None:
        """Files of the result in which the outlines of an image were made: a later one can have kept them."""
        mask = report.get("field_masks", {}).get(image)
        if mask and (origin := self.revision(mask["mask_revision_id"])) is not None:
            self.files(origin["result_dir"], [f"{image}/{name}" for name in names])

    def nuclei_of(self, revision: Mapping[str, Any], report: Mapping[str, Any]) -> None:
        """The nuclei by whose brightness the regions of a result are chosen (gfp_sources.py)."""
        provenance = self.provenance(revision)
        for image in report.get("field_tables", {}):
            source = (provenance.get(image) or {}).get("nuclear_source")
            if isinstance(source, dict) and (nuclear := self.revision(source.get("revision_id"))) is not None:
                self.files(nuclear["result_dir"], ["measurements.json"])

    def summaries(self, revision: Mapping[str, Any], report: Mapping[str, Any], *, shapes: bool) -> None:
        """What was measured of the nucleoli of each nucleus (compartment_sources.py), and the outlines for their `shapes`."""
        pins = revision["config"].get("cohort_sources") or {}
        for image in report.get("field_tables", {}):
            self.files(revision["result_dir"], [f"{image}/labels.npy", f"{image}/compartment-summary.json"])
            self.origin(report, image, "labels.npy", "compartment-summary.json")
            if shapes:
                source = self.revision(pins[image]["revision_id"]) if image in pins else revision
                if source is not None:
                    self.sources(source["config"].get("recipe") or {}, [image])

    def features(self, report: Mapping[str, Any], specs: Iterable[Mapping[str, Any]]) -> None:
        """The outlines, and the stains, from which the shape and the texture of nuclei are calculated (feature_sources.py)."""
        channels = {channel for spec in specs for _, channel in selections_of(dict(spec))}
        for image in report.get("field_tables", {}) if channels else ():
            self.origin(report, image, "labels.npy")
            for channel in channels - {None}:
                self.array(image, f"channel-{channel}.npy")

    def pictures(self, revision: Mapping[str, Any] | None, result: Mapping[str, Any]) -> None:
        """Images that a figure can show: which of them it does is known only after the calculation. `result`: with its spec, and, where it
        is saved already, with the images that it was calculated from."""
        presentation = ((result.get("spec") or {}).get("plot") or {}).get("presentation") or {}
        if presentation.get("composition") != "images-quantification":
            return
        shown: list[tuple[str, Mapping[str, Any] | None]] = [(source["field_id"], self.revision(source.get("analysis_revision_id"))) for source in result.get("source_fields") or ()]
        if revision is not None:
            shown += [(image, revision) for image in self.report(revision).get("field_tables", {})]
        for image, origin in shown:
            if origin is not None:
                self.files(origin["result_dir"], [f"{image}/labels.npy"])
            self.pixels(image)


def _analysis(found: _Collected, job: Mapping[str, Any]) -> None:
    revision = found.row(revisions, job["revision_id"])
    if revision is None:
        return
    config = revision["config"]
    images, recipe = config["field_ids"], config.get("recipe") or {}
    found.ask_ahead(images, [config.get("reuse_revision"), *(recipe.get(name) for name in SOURCES),
                             *(pin.get("revision_id") for pin in (config.get("cohort_sources") or {}).values())])
    # What the stage before has left (cloud/outputs.py, ANSWERS). An analysis that is tried again begins with the GPU, which makes them anew.
    if job.get("stage") != "gpu" and (answers := (job["payload"] or {}).get("gpu_result_dir")):
        attempt = found.store.one(attempts, id=answers.rpartition("/")[2])
        if attempt is not None and attempt["workspace_id"] == found.workspace:
            found.files(answers, sorted(attempt["outputs"] or ()))
    for image in images:
        found.pixels(image, config.get("field_snapshot", {}).get(image))
    if config.get("reuse_revision"):
        if (before := found.revision(config["reuse_revision"])) is not None:
            found.outlines(before, [image for image in images if image in before["config"].get("field_snapshot", {})])
            found.sources(before["config"].get("recipe") or {}, images)
    for image, pin in (config.get("cohort_sources") or {}).items():
        if (source := found.revision(pin.get("revision_id"))) is not None:
            found.outlines(source, [image])
            found.files(source["result_dir"], [f"{image}/compartment-summary.json"])
            found.sources(source["config"].get("recipe") or {}, [image])
    found.sources(recipe, images)


def _statistics(found: _Collected, job: Mapping[str, Any]) -> None:
    revision, request = found.row(revisions, job["revision_id"]), job["payload"]
    if revision is None:
        return
    if (spec := found.store.one(workspace_analysis_specs, workspace_id=found.workspace)) is not None:
        found.add(workspace_analysis_specs, spec, "workspace_id")
    if revision["config"].get("workspace_selection"):
        with found.store.read() as conn:
            found.add(workspace_selections, {"workspace_id": found.workspace, **selection_at(conn, found.workspace)}, "workspace_id")
    if revision["state"] != "succeeded" or not revision["result_dir"]:
        return
    report = found.report(revision)
    found.provenance(revision)
    if revision["config"].get("analysis_kind") != "region-2d":
        others = [found.revision(number) for number in request.get("sensitivity_region_revision_ids") or ()]
        for one in [revision, *others] if others else []:
            found.outlines(one, revision["config"]["field_ids"])
        return
    chosen = _selections(request)
    if any(selection.get(gate) for selection in chosen for gate in GATES):
        found.nuclei_of(revision, report)
    if any(selection.get("source") == "compartment-summary" for selection in chosen):
        found.summaries(revision, report, shapes=any(selection.get("metric") in SHAPES for selection in chosen))
    found.features(report, [request])
    found.pictures(revision, {"spec": request})


def _table_statistics(found: _Collected, job: Mapping[str, Any]) -> None:
    if found.row(tables, job["revision_id"]) is not None:
        found.files(table_place(found.workspace, job["revision_id"]), ["table.json", "input.csv"])


def _finished_job(found: _Collected, number: Any) -> dict[str, Any] | None:
    row = found.row(jobs, number)
    return row if row is not None and row["result_dir"] else None


def _figure(found: _Collected, job: Mapping[str, Any]) -> None:
    source = _finished_job(found, job["payload"]["source_job_id"])
    if source is None:
        return
    # The newest drawing with the same settings says in which version the figure is drawn again (figure_render.py, drawn_version).
    same = [row for row in found.store.rows(jobs, workspace_id=found.workspace, kind="figure-render", state="succeeded")
            if row["payload"].get("source_job_id") == source["id"] and row["payload"].get("plot") == job["payload"].get("plot") and row["result_dir"]]
    for row in (source, *([max(same, key=lambda row: row["created"])] if same else [])):
        found.add(jobs, row)
        found.files(row["result_dir"], ["result.json"])
    result = found._read(source, "result.json", read_json)
    found.pictures(None, {**result, "spec": {"plot": job["payload"].get("plot")}})


def _figure_names(result: Mapping[str, Any]) -> list[str]:
    figure = result.get("figure") or {}
    return [*(figure.get("source_files") or ()), *(f"figure.{form}" for form in figure.get("formats") or ())]


def _package(found: _Collected, job: Mapping[str, Any]) -> None:
    figure, analysis = (_finished_job(found, job["payload"][name]) for name in ("figure_job_id", "analysis_job_id"))
    if figure is not None:
        found.files(figure["result_dir"], _figure_names(found._read(figure, "result.json", read_json)))
    if analysis is not None:
        found.files(analysis["result_dir"], ["analysis.zip"])


def _export(found: _Collected, job: Mapping[str, Any]) -> None:
    revision = found.row(revisions, job["revision_id"])
    if revision is None or revision["state"] != "succeeded" or not revision["result_dir"]:
        return
    config, report, provenance = revision["config"], found.report(revision), found.provenance(revision)
    region = config.get("analysis_kind") == "region-2d"
    found.outlines(revision, report.get("field_masks", {}) if region else config["field_ids"])
    for image in config["field_ids"]:
        if job["payload"].get("include_raw") or region:
            found.pixels(image, config.get("field_snapshot", {}).get(image), only="" if job["payload"].get("include_raw") else "outline-")
    specs = []
    for row in found.store.rows(jobs, revision_id=revision["id"], kind="statistics", state="succeeded"):
        found.add(jobs, row)
        result = found.comparison(row)
        found.files(row["result_dir"], statistics_files(dict(result), config["field_ids"]))
        specs.append(result.get("spec") or {})
    if not region:
        return
    recipe = config.get("recipe") or {}
    if recipe.get("compartment") == "nucleoplasm" and recipe.get("nucleolar_revision_id"):
        found.summaries(revision, report, shapes=False)
    for image in report.get("field_tables", {}):
        named = [(provenance.get(image) or {}).get(f"{kind}_source") for kind in ("nuclear", "nucleolar")]
        for identity in named:
            if isinstance(identity, dict):
                found.outlines(found.revision(identity.get("revision_id")), [image])
        found.sources(recipe, [image])
        pin = (config.get("cohort_sources") or {}).get(image)
        if pin and (source := found.revision(pin.get("revision_id"))) is not None:
            found.sources(source["config"].get("recipe") or {}, [image])
    found.features(report, specs)


KINDS = {"analysis": _analysis, "statistics": _statistics, "table-statistics": _table_statistics, "figure-render": _figure,
         "publication-package": _package, "export": _export}


def job_bundle(store: Store, job: Mapping[str, Any]) -> Bundle:
    """What the job reads. It asks for saved results, so it is not called inside a write transaction. ValueError for a job of another
    kind. That of an import is empty: its container asks which files were chosen, and what is there (reading.py)."""
    if job["kind"] not in KINDS and job["kind"] != "import":
        raise ValueError("job_kind_not_allowlisted")
    found = _Collected(store, job)
    own = store.one(workspaces, id=job["workspace_id"])
    if own is not None:
        # Whose it is, and what they call it, is nobody's business there. The number of the laboratory is still in the places of the
        # results, which are the names of their files (objects.py).
        found.add(workspaces, {**own, "owner": "", "title": "", "created_by": None, "analysis_plan": None})
    if job["kind"] == "import":
        found.add(jobs, {**job, "payload": {}})
        return found.bundle()
    found.add(jobs, job)
    with store.files.known():
        KINDS[job["kind"]](found, job)
    return found.bundle()
