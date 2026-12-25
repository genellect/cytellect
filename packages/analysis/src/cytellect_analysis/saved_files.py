"""Which saved files an export copies from a saved statistics result (exports.py, region_exports.py)."""

ALTERNATIVE = ("revision.json", "measurements.json", "provenance.json")


def statistics_files(result: dict, field_ids: list[str]) -> list[str]:
    """Their names in the result's folder; every other file of an export is written from the result itself.

    `field_ids` are the fields of the revision: the alternatives of a region sensitivity analysis have the same ones.
    """
    if "figure_policy" in result.get("spec", {}):
        return ["descriptive-output.json", *(result.get("figure") or {}).get("files", {})]
    names = (*ALTERNATIVE, *(f"masks/{fid}/labels.npz" for fid in field_ids))
    return [f"alternatives/{index}/{name}" for index in range(len(result.get("region_sensitivity_sources", [])))
            for name in names]
