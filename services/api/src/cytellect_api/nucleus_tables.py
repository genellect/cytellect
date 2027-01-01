"""Nucleus table 1.1.0: every channel and the nucleoli (candidates or adopted) of each nucleus, read-only.

The API joins what the worker already measured and saved (rows and label images);
the browser never computes these values. The CSV download is the same table.
"""
import io
import zipfile
from typing import Annotated, Any

import numpy as np
from cytellect_analysis.field_bands import closing_files
from cytellect_analysis.nucleus_table import NucleusRow, NucleusTable, nucleus_table, nucleus_table_files
from cytellect_analysis.regions import _array_hash
from fastapi import Depends, HTTPException, Query, Response

from .columns import LARGEST_ANSWER, VARY, Columns, InColumns, in_pieces
from .regions import is_region, report_of_field
from .results import result_file
from .storage import read_json
from .workspace_runs import adopted_for
from .workspace_selection import selection_at


@closing_files()
def joining(*paths):
    """How many bytes of memory reading and joining these saved label images takes at most (tests/test_nucleus_table.py measures it)."""
    def pixels(path):
        try:
            return np.load(path, allow_pickle=False, mmap_mode="r").size
        except (AttributeError, EOFError, OSError, ValueError):  # It is no label image, as _labels() will say.
            return 0

    return sum(map(pixels, paths)) * 12 + 1024**2


def _saved_field(store, rev, field_id):
    """Of one field: its saved table with the rows of one region alone, the same table in parts with all rows, read strictly (areas in
    µm² for the field's current pixel size), mask record, label image (its file) and exclusions."""
    _, report, parts = report_of_field(store, rev, field_id)
    table, mask = report.field_tables.get(field_id), report.field_masks.get(field_id)
    if table is None or mask is None or not store.files.has(rev["result_dir"], field_id, "labels.npy"):
        raise HTTPException(409, "field_not_measured")
    exclusions = [item.model_dump(mode="json") for item in report.exclusions]
    return table, parts, mask, store.files.get(rev["result_dir"], field_id, "labels.npy"), exclusions


def _labels(path, mask):
    """The hash-checked labels."""
    labels = np.load(path, allow_pickle=False, mmap_mode="r")
    if not isinstance(labels, np.ndarray) or labels.ndim != 2 or _array_hash(labels, "<u4") != mask.mask_sha256:
        raise HTTPException(409, "nucleus_table_mask_mismatch")
    return labels


def _in_parts(parts):
    """A row that cannot be read is told as it is everywhere, not as a fault of the join."""
    try:
        yield from parts
    except ValueError:
        raise HTTPException(422, "invalid_analysis_input") from None


class _Rows:
    """The rows of the table as they come, in columns (columns.py)."""

    def __init__(self) -> None:
        self._own, self._channels, self._nucleoli = Columns("channels", "nucleoli"), list[Columns](), Columns()

    def add(self, rows: list[NucleusRow]) -> None:
        self._own.add(rows)
        self._nucleoli.add([row.nucleoli for row in rows])
        for index in range(len(rows[0].channels) if rows else 0):
            if index == len(self._channels):
                self._channels.append(Columns())
            self._channels[index].add([row.channels[index] for row in rows])

    def answer(self) -> dict[str, Any]:
        return {**self._own.answer(), "channels": [one.answer() for one in self._channels], "nucleoli": self._nucleoli.answer()}


def _outcome(ask):
    """What `ask` gives, and the error with which it ended instead: for whoever has something to say before that error. Without where
    it came from: that would lead back to whoever keeps it, and hold the label images open that he reads."""
    try:
        return ask(), None
    except Exception as error:
        return None, error.with_traceback(None)


def register_nucleus_table_routes(api, store, owner, revision):
    Owner = Annotated[str, Depends(owner)]

    def measured(rid, who):
        rev = revision(rid, who)
        if not is_region(rev):
            raise HTTPException(409, "region_analysis_required")
        if rev["state"] != "succeeded" or not rev["result_dir"]:
            raise HTTPException(409, "revision_not_succeeded")
        return rev

    @closing_files()
    def build(rid, field_id, who, nucleolar_revision_id, take=None):
        rev = measured(rid, who)
        recipe = rev["config"].get("recipe", {})
        # Only detected nuclei with a confirmed nuclear stain are nuclei; another region set
        # (cells, positive regions, compartments, drawn regions) is never read as nuclei here.
        if recipe.get("source") != "stardist_nuclear" or not recipe.get("defining_channel_id"):
            raise HTTPException(422, "nucleus_table_nuclear_source_required")
        if field_id not in rev["config"].get("field_ids", []):
            raise HTTPException(404, "field_not_found")
        table, parts, mask, path, exclusions = _saved_field(store, rev, field_id)
        with store.read() as conn:
            selection = selection_at(conn, rev["workspace_id"])
            adopted = adopted_for(conn, rev["workspace_id"], field_id, selection)
        # A field excluded on the workspace's selection screen is excluded in the table too, with that
        # reason, unless the revision itself already excludes the whole field.
        workspace_reason = next((entry.get("exclusion_reason") for entry in (selection or {}).get("entries", [])
                                 if entry.get("field_id") == field_id and entry.get("exclusion_reason")), None)
        if workspace_reason and not any(item.get("region_id") is None for item in exclusions):
            exclusions = [*exclusions, {"field_id": field_id, "region_id": None, "reason": workspace_reason}]
        found = failed = record = unrecorded = nucleoli = states = source = None
        child_exclusions: list = []
        calibration_matches, missing_reason = True, "nucleolar_revision_not_selected"

        def nucleolar():
            """The nucleolar revision and its _saved_field(), without that where this field was not measured."""
            child = measured(nucleolar_revision_id, who)
            child_recipe = child["config"].get("recipe", {})
            if (child["workspace_id"] != rev["workspace_id"] or child_recipe.get("source") != "fiji_nuclear_compartment"
                    or child_recipe.get("compartment") != "nucleoli" or child_recipe.get("nuclear_revision_id") != rid
                    or field_id not in child["config"].get("field_ids", [])):
                raise HTTPException(422, "nucleus_table_nucleolar_source_invalid")
            try:
                saved = _saved_field(store, child, field_id)
            except HTTPException as exc:
                if exc.detail != "field_not_measured":
                    raise
                return child, None
            for _ in saved[1]:
                pass  # Its rows are not used, but all of them have to be right.
            return child, saved

        # All files are asked for before the labels are read, for which the Web service waits until so much memory is free. What is wrong
        # with the first rows of the nuclei is told first all the same, then with the nucleoli and with their record, then with later rows.
        if nucleolar_revision_id is not None:
            found, failed = _outcome(nucleolar)
            if found and found[1]:
                record, unrecorded = _outcome(lambda: read_json(result_file(store, found[0], "provenance.json"))
                                              .get("fields", {}).get(field_id, {}))
        with store.files.taking(joining(path, *([found[1][3]] if found and found[1] else []))):
            labels = _labels(path, mask)
            if failed is not None:
                raise failed
            if found is not None:
                # Where this field's nucleoli cannot be read (not measured or a damaged mask), the nuclei
                # are still shown, with the nucleolar values marked unavailable, never zero.
                missing_reason = "nucleolar_revision_unavailable"
                child, saved = found
                if saved is not None:
                    child_table, _, child_mask, child_path, of_the_child = saved
                    try:
                        nucleoli = _labels(child_path, child_mask)
                    except HTTPException:
                        pass
            if nucleoli is not None:
                if unrecorded is not None:
                    raise unrecorded
                child_exclusions, missing_reason = of_the_child, "nucleolar_revision_not_selected"
                record = record or {}
                pinned = record.get("nuclear_source") or {}
                # The nucleoli must have been derived from exactly these saved nuclei.
                if pinned.get("revision_id") != rid or pinned.get("mask_sha256") != mask.mask_sha256:
                    raise HTTPException(409, "nucleus_table_nucleolar_source_mismatch")
                states = (record.get("detector") or {}).get("engine", {}).get("nucleolar_states") or {}
                source = {"revision_id": child["id"], "mask_revision_id": child_mask.mask_revision_id,
                          "mask_sha256": child_mask.mask_sha256,
                          "adopted": adopted.get("nucleoli", {}).get("id") == child["id"]}
                calibration_matches = child_table.calibration == table.calibration
            try:
                return nucleus_table(
                    field_id=field_id, nuclear_revision_id=rid, nuclear_mask=mask.model_dump(mode="json"),
                    nuclear_table=table, nuclear_labels=labels, exclusions=exclusions,
                    nuclear_channel_id=recipe["defining_channel_id"],
                    nuclear_adopted=adopted.get("nuclei", {}).get("id") == rid,
                    nucleoli=nucleoli, nucleolar_states=states, nucleolar_exclusions=child_exclusions,
                    nucleolar_source=source, nucleolar_calibration_matches=calibration_matches,
                    nucleolar_missing_reason=missing_reason, parts=_in_parts(parts), take=take)
            except ValueError as exc:
                code = str(exc)
                raise HTTPException(409, code if code.startswith(("nucleus_table_", "nucleolus_", "nucleolar_"))
                                    else "nucleus_table_invalid") from None

    @api.get("/v1/revisions/{rid}/nucleus-table", response_model=NucleusTable)
    def get_nucleus_table(rid: str, field_id: str, who: Owner,
                          response: Response, compact: InColumns, nucleolar_revision_id: Annotated[str | None, Query()] = None):
        """One row per nucleus of a nuclear revision; with `nucleolar_revision_id`, the
        nucleolar revision built on it adds each nucleus's confirmed nucleoli. The screen asks for it in columns (columns.py)."""
        if not compact:
            response.headers.update(VARY)
            return build(rid, field_id, who, nucleolar_revision_id)
        rows = _Rows()
        table = build(rid, field_id, who, nucleolar_revision_id, rows.add)
        return in_pieces({**table.model_dump(mode="json", exclude={"rows"}), "columns": rows.answer()})

    @api.get("/v1/revisions/{rid}/nucleus-table.zip", response_class=Response,
             responses={200: {"content": {"application/zip": {}}}})
    def download_nucleus_table(rid: str, field_id: str, who: Owner,
                               nucleolar_revision_id: Annotated[str | None, Query()] = None):
        """The same table as `nucleus-table.csv`, `columns.csv` (units and definitions) and JSON."""
        table = build(rid, field_id, who, nucleolar_revision_id)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in nucleus_table_files(table).items():
                archive.writestr(zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)), data)
        filename = f"nucleus-table-{field_id}.zip"
        answer = Response(buffer.getvalue(), media_type="application/zip",
                          headers={"Content-Disposition": f'attachment; filename="{filename}"'})
        if len(answer.body) > LARGEST_ANSWER:
            del answer.headers["content-length"]
        return answer
