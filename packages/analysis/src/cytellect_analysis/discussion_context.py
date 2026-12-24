"""What a result discussion sends, derived from one saved two-group comparison (requirements AC-03,
docs/drafts/llm-assistant/plan.md).

The model reads the result as the researcher sees it: the summary's heading and points as the workspace
shows them, the metric with its name and recorded definition, the region set and its name, the recorded
stain and the channel's label, the researcher's group and run names, the values, intervals, n with its
breakdown, and the recorded method. Numbers come only from the saved result and its summary.
"""
from __future__ import annotations

import re
from typing import Any

from .discussion_contracts import DISCUSSION_PROTOCOL, DiscussionContext, ExperimentNote, Protocol

_COUNT_KEYS = ("observations", "input_fields", "selected_fields", "samples", "experimental_units",
               "explicitly_excluded_units", "complete_pairs")

# Region sets the analysis itself defines; the researcher's name for any region set is sent as `region_label`.
_REGIONS = frozenset({"nucleus", "nuclei", "nucleoli", "nucleoplasm", "cell", "cytoplasm"})
_WARNING = r"^[a-z0-9_]{1,120}$"
# A positivity threshold set without a negative control (the summary's "探索的なしきい値").
_EXPLORATORY = frozenset({"channel_gate_exploratory_threshold_without_negative_control", "gfp_gate_exploratory"})


# The workspace's names for per-region metrics; compartment and field-summary metrics use their figure labels.
_REGION_METRICS = {
    "area_px": "面積（px²）", "area_um2": "面積", "mean": "平均輝度", "median": "輝度の中央値",
    "integrated": "積算輝度", "mean_corrected": "平均輝度（背景補正）", "median_corrected": "輝度の中央値（背景補正）",
    "integrated_corrected": "積算輝度（背景補正）",
    # nuclear-features/1.0.0, as the workspace names them.
    "solidity": "核のソリディティ", "axis_ratio": "核の長短軸比", "eccentricity": "核の離心率", "circularity": "核の円形度",
}


def _metric_text(metric: str) -> tuple[str | None, str | None]:
    """The metric's Japanese name and, when the analysis records one, its definition."""
    from .common_statistics_figures import COMPARTMENT_LABELS, FIELD_SUMMARY_LABELS
    from .field_summary_source import DEFINITIONS
    label = _REGION_METRICS.get(metric) or (COMPARTMENT_LABELS.get(metric) or FIELD_SUMMARY_LABELS.get(metric) or (None, None))[1]
    definition = DEFINITIONS.get(metric)
    return label, definition[:500] if definition else None


def _number(value: float) -> str:
    return f"{value:g}" if abs(value) < 1e5 else f"{value:.0f}"


def _automatic_background(result: dict[str, Any], metric: str, channel_id: Any) -> str | None:
    """What values corrected with the automatic estimate had subtracted, by group, from the saved result.

    The estimate is not confirmed by a person and rises in fields with few gaps between cells (docs/methods.md), so a
    difference between groups can come from it; the workspace shows the same saved values beside the result. Fields
    that gave no value to the comparison are left out, as there.
    """
    if not metric.endswith("_corrected"):
        return None
    ledger = {row.get("field_id"): row for row in result.get("source_field_ledger") or [] if isinstance(row, dict)}
    groups: dict[str, list[float]] = {}
    for field in result.get("source_fields") or []:
        row = _record(ledger.get(field.get("field_id")))
        if row and row.get("status") != "selected":
            continue
        for item in field.get("channel_provenance") or []:
            background = _record(item.get("background"))
            value = background.get("background_median")
            if (_record(item.get("channel")).get("channel_id") == channel_id and isinstance(value, (int, float))
                    and background.get("background_source") == "automatic_candidate"):
                groups.setdefault(_short(_record(field.get("metadata")).get("condition")) or "—", []).append(value)
    if not groups:
        return None
    shift = "background × region area in pixels" if metric.startswith("integrated") else "background"
    listed = "; ".join(f"{name} {_number(min(values))} to {_number(max(values))} ({len(values)} fields)"
                       for name, values in groups.items())
    return (f"Raw value minus {shift}. Background: automatic estimate per field, not confirmed by a person; it can be too "
            "high where cells leave few gaps, and a background that differs between groups changes the group difference. "
            f"Subtracted background: {listed}.")[:500]


def _clip(value: Any, limit: int) -> str | None:
    """A recorded text without surrounding space, cut to `limit` characters; None when it is not text or is blank."""
    return value.strip()[:limit] if isinstance(value, str) and value.strip() else None


def _short(value: Any) -> str | None:
    return _clip(value, 80)


def _record(value: Any) -> dict[str, Any]:
    """A saved record that should be an object; anything else reads as empty instead of failing."""
    return value if isinstance(value, dict) else {}


class DiscussionUnsupported(ValueError):
    """The saved result is not one comparison of two groups with saved estimates."""


def _setting(value: Any) -> str | None:
    return _clip(value, 300)


def _counts(result: dict[str, Any], groups: set[str]) -> list[dict[str, Any]]:
    """The n breakdown of the two compared groups (observations, fields, samples, units, pairs)."""
    counts = result.get("counts")
    rows: list[Any] = counts if isinstance(counts, list) else []
    return [{"condition": row["condition"], **{key: row[key] for key in _COUNT_KEYS
                                                if type(row.get(key)) is int and row[key] >= 0}}
            for row in rows if isinstance(row, dict) and row.get("condition") in groups][:2]


_RUN_WORDS = {"separate": "the cells of each run were prepared separately", "shared": "the runs divided the same cells",
              "unknown": "it is not known whether the cells of the runs were prepared separately",
              "not_stated": "how the cells of the runs were prepared was not stated"}


def _unit_text(design: dict[str, Any]) -> str | None:
    text, chosen = design.get("unit_definition"), _RUN_WORDS.get(design.get("runs") or "")
    return f"{text}; {chosen}" if chosen and isinstance(text, str) else text


def _acquisition_text(result: dict[str, Any], review: dict[str, Any]) -> str | None:
    """What the files record, in a sentence, for a result that compared them; else the researcher's statement."""
    acquisition = _record(result.get("acquisition"))
    if "test_withheld" not in acquisition:
        return review.get("basis")
    from .common_statistics_figures import acquisition_line
    from .untested import RECORDS

    withheld = [RECORDS[code] for code in acquisition["test_withheld"]]
    line = acquisition_line("The outcome's", acquisition)
    return line + (f" Not tested because {withheld[0]}." if withheld and design_separate(result) else "")


def design_separate(result: dict[str, Any]) -> bool:
    return _record(_record(result.get("spec")).get("design")).get("runs") == "separate"


def _method(result: dict[str, Any], comparison: dict[str, Any]) -> dict[str, Any]:
    """The recorded aggregation and test settings, and the design the researcher declared."""
    spec = _record(result.get("spec"))
    design = _record(spec.get("design"))
    settings = {**_record(result.get("method_settings")), **_record(comparison.get("method_settings"))}
    review = _record(_record(result.get("acquisition")).get("review")) or _record(spec.get("acquisition_review"))
    level = comparison.get("confidence_level")
    method = {
        "comparison": _setting(comparison.get("method")),
        "aggregation": _setting(settings.get("aggregation") or spec.get("aggregation")),
        "correction": _setting(settings.get("correction")),
        "alternative": _setting(settings.get("alternative") or comparison.get("alternative")),
        "confidence_level": level if isinstance(level, (int, float)) and 0 < level < 1 else None,
        "inferential_unit": _setting(settings.get("inferential_unit")),
        "p_value_method": _setting(settings.get("p_value_method")),
        "test_selection": _setting(settings.get("selection")),
        "unit_definition": _setting(_unit_text(design)),
        "pairing_basis": _setting(design.get("pairing_basis")),
        "acquisition_basis": _setting(_acquisition_text(result, review)),
    }
    return {key: value for key, value in method.items() if value is not None}


def _interval(value: dict[str, Any] | None) -> dict[str, float] | None:
    if not value or value.get("estimate") is None:
        return None
    return {"estimate": value["estimate"], "ci_low": value["ci_low"], "ci_high": value["ci_high"]}


def discussion_context(result: dict[str, Any], experiment: ExperimentNote | None = None, *,
                       heading: str | None = None, points: list[str] | None = None,
                       protocol: Protocol = DISCUSSION_PROTOCOL) -> DiscussionContext:
    """Build the context from a saved `region-comparison` 2.0.0 result (`result.json` as stored).

    `heading` and `points`: the summary the workspace shows above this result (its conclusion in one line and
    the lines of values), so that the discussion starts from the same reading as the researcher.
    `protocol`: the one the prompt version sent reads (`discussion_protocol`); 1.1.0 and 1.2.0 carry the same context.
    """
    estimates = result.get("estimates")
    if result.get("analysis_kind") != "region-comparison" or not estimates:
        raise DiscussionUnsupported("discussion_requires_saved_estimates")
    comparisons = result.get("comparisons") or []
    # A descriptive comparison saves no test (no p value); a tested one saves exactly one contrast.
    if len(comparisons) != (0 if estimates.get("test") == "none" else 1):
        raise DiscussionUnsupported("discussion_requires_one_comparison")
    comparison = _record(comparisons[0]) if comparisons else {}
    selection = _record(_record(result.get("spec")).get("selection"))
    region = selection.get("region_set_id")
    channel = _record(result.get("channel"))
    stain = channel.get("stain") if isinstance(channel.get("stain"), str) and channel.get("stain") else None
    warnings = [code for code in result.get("warnings") or [] if isinstance(code, str) and re.match(_WARNING, code)]
    # The researcher's run names (the pairing key); `run N` only when a run has none.
    runs = [{"run": _short(run.get("pair")) or f"run {index + 1}", "control": run["control"], "treatment": run["treatment"],
             "difference": run["difference"], "ratio": run.get("ratio")}
            for index, run in enumerate(estimates.get("runs") or [])]
    p_value = comparison.get("p_value")
    effect = comparison.get("effect")
    metric_label, metric_definition = _metric_text(estimates["metric"])
    metric_definition = metric_definition or _automatic_background(result, estimates["metric"], channel.get("channel_id"))
    recorded_region = result.get("region")
    region_record: dict[str, Any] = recorded_region if isinstance(recorded_region, dict) else {}
    method = _method(result, comparison)
    return DiscussionContext.model_validate({
        "protocol": protocol,
        "experiment": (experiment or ExperimentNote()).model_dump(),
        "result": {
            "metric": estimates["metric"],
            "metric_label": metric_label,
            "metric_definition": metric_definition,
            "channel_label": _short(channel.get("label")),
            "region": region if region in _REGIONS else None,
            "region_label": _short(region_record.get("label")),
            "stain": stain,
            "unit": result.get("unit") or "",
            "scale": estimates["scale"],
            "control": estimates["control"],
            "treatment": estimates["treatment"],
            "design": estimates["design"],
            "test": estimates["test"],
            "exploratory_threshold": any(code in _EXPLORATORY for code in warnings),
            "n_control": estimates["n_control"],
            "n_treatment": estimates["n_treatment"],
            "n_runs": estimates.get("n_pairs"),
            # A descriptive result carries no p value or effect even if a field happens to be present.
            "p_value": p_value if estimates["test"] != "none" and isinstance(p_value, (int, float)) else None,
            "effect": effect if estimates["test"] != "none" and isinstance(effect, (int, float)) else None,
            "groups": [{"condition": group["condition"], "mean": group.get("mean")} for group in estimates["groups"]],
            "difference": _interval(estimates.get("difference")),
            "ratio": _interval(estimates.get("ratio")),
            "runs": runs,
            "warnings": warnings,
            "heading": heading.strip()[:500] if heading and heading.strip() else None,
            "summary_points": [point.strip()[:500] for point in points or [] if point.strip()][:8],
            "counts": _counts(result, {estimates["control"], estimates["treatment"]}),
            "method": method or None,
        },
    })
