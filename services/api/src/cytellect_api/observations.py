"""A saved statistics result without its observations.

A result holds every region it read, twice (`observation_ledger`, `plot_data`): a comparison of 200 fields is 25 MB of
them. The screen shows the rest of the result at once and asks for the observations when the researcher opens them
(`job_results.py`). The worker saves that rest beside the result (`write_result`), so that opening a workspace does not
read all its results whole; of a result of an earlier version it is made when it is asked for.
"""
import json

from .storage import read_json, write_json

SUMMARY = "result-summary.json"
AXES = ("x_source", "y_source")


def _region(record) -> int | None:
    """The region an observation describes: the last part of its identifier, or its region ID; none for a whole field."""
    try:
        last = json.loads(record["observation_id"])[-1]
        if type(last) is int:
            return last
    except (KeyError, TypeError, ValueError, IndexError):
        pass
    region = record.get("region_id")
    return region if type(region) is int else None


def excluded_regions(records) -> dict[str, list[int]]:
    """The excluded regions of every field the records name (none: an empty list)."""
    excluded: dict[str, list[int]] = {}
    for record in records:
        region, field = _region(record), record.get("field_id")
        if region is not None and field:
            regions = excluded.setdefault(field, [])
            if record.get("excluded") is True:
                regions.append(region)
    return excluded


def without_observations(result: dict) -> dict:
    """The result with `observations` (how many rows its figure is drawn from) and `excluded_regions` in their place."""
    def light(part):
        records = part.get("observation_ledger")
        kept = {key: value for key, value in part.items() if key not in ("observation_ledger", "plot_data")}
        return kept if records is None else {**kept, "excluded_regions": excluded_regions(records)}

    answer = light(result)
    for axis in AXES:
        if isinstance(result.get(axis), dict):
            answer[axis] = light(result[axis])
    selection = result.get("selection")
    if isinstance(selection, dict) and "records" in selection:
        answer["selection"] = {key: value for key, value in selection.items() if key != "records"}
        answer.setdefault("excluded_regions", excluded_regions(selection["records"]))
    return {**answer, "observations": len(plotted(result))}


def write_result(output, result: dict) -> None:
    """A result, and without its observations beside it."""
    write_json(output / "result.json", result)
    if plotted(result):
        write_json(output / SUMMARY, without_observations(result))


def saved_without_observations(files, result_dir) -> dict:
    """A saved result without its observations, which are read only where it was not saved without them as well."""
    if files.has(result_dir, SUMMARY):
        return read_json(files.get(result_dir, SUMMARY))
    return without_observations(read_json(files.get(result_dir, "result.json")))


def plotted(result: dict) -> list[dict]:
    """The rows a result's figure is drawn from (an association's, by its vertical axis)."""
    return result.get("plot_data") or (result.get("y_source") or {}).get("plot_data") or []
