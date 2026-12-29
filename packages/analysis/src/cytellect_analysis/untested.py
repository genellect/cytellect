"""Why a comparison or an association was described and not tested, in words for figures, legends and Methods.

One reason is named: what the researcher chose about the runs, then what the files record. (An exploratory threshold is
named before both, by the callers that know the warnings.)
"""
from __future__ import annotations

from typing import Any

RUNS = {"shared": "the runs divided the same cells", "unknown": "it is not known whether the runs were prepared separately",
         "not_stated": "how the runs were prepared was not stated"}
# The screen asks for a test of separate runs whenever there are enough of them (two per group, three to correlate).
FEW = "too few runs were available for a test"
EXPLORATORY = "channel_gate_exploratory_threshold_without_negative_control"
RECORDS = {"acquisition_settings_differ": "the image files record different acquisition settings",
            "acquisition_dates_disjoint": "the compared groups were imaged on different days",
            "acquisition_pair_dates_differ": "the groups of a run were imaged on different days",
            "acquisition_pixel_sizes_differ": "the pixel size differs between images",
            "acquisition_value_types_differ": "the images hold different types of numbers, whose scales can differ",
            "acquisition_nuclear_stains_differ": "the nuclei of the images were stained with different dyes, whose brightness cannot be compared",
            "acquisition_storage_differs": "the images hold different types of numbers, whose scales can differ"}


def untested_table_reason(result: dict[str, Any]) -> str:
    """The same for a measured table (statistics.py), whose request holds the choice itself."""
    return RUNS.get(result["spec"]["runs"], FEW)


def withheld(result: dict[str, Any]) -> list[str]:
    sources = [result, result.get("x_source") or {}, result.get("y_source") or {}]
    return [code for source in sources for code in (source.get("acquisition") or {}).get("test_withheld", [])]


def runs_independent(result: dict[str, Any]) -> bool:
    """Whether the result's runs may be called independent: tested ones, and described ones prepared separately."""
    spec = result["spec"]
    tested = spec.get("test", spec.get("method")) != "none"
    return tested or (spec.get("design") or {}).get("runs") == "separate"


def untested_reason(result: dict[str, Any]) -> str:
    runs = (result["spec"].get("design") or {}).get("runs")
    if runs in RUNS:
        return RUNS[runs]
    if runs == "separate":
        codes = withheld(result)
        if codes:
            return RECORDS[codes[0]]
        if EXPLORATORY in (result.get("warnings") or []):
            return "the positivity threshold was not set from a negative control"
        return FEW
    return "the independence of the runs was not confirmed"
