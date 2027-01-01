"""Publication figures of saved comparisons (common-statistics figure 2.0.0).

A comparison is drawn in four layers: every observation (nucleus, region or field), the
value of each run, the mean of runs, and the annotation of the saved effect. Every plotted
number is a saved value. The summaries a form draws over them (box quartiles, a kernel density,
histogram counts) are display summaries of those values and are written to ``graphical-summary``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

import numpy as np
from matplotlib.lines import Line2D
from matplotlib.text import Text
from matplotlib.ticker import MaxNLocator

from .experiment_comparison_text import above_background, over_units, words
from .figure_annotations import Annotations, association_label, comparison_annotations
from .figure_forms import figure_forms
from .figure_layout import beeswarm
from .figure_names import beside, broken, make_room, slot_mm
from .figure_sources import bind_points
from .figure_style import (
    BAR_FILL,
    DENSITY_FILL,
    FONT_FAMILY,
    FONT_FILES,
    INK,
    MM,
    MUTED,
    OKABE_ITO,
    SHAPE_EDGE,
    SIZES_MM,
    fit_axis_title,
    run_colors,
    run_marker,
    tick_locator,
    value_formatter,
    wrap_label,
)
from .group_comparison_contracts import metric_scale

REGION_ADJECTIVES = {
    "nuclei": "Nuclear", "nucleus": "Nuclear", "nucleoli": "Nucleolar", "nucleolus": "Nucleolar",
    "nucleoplasm": "Nucleoplasmic", "cytoplasm": "Cytoplasmic", "cell": "Cellular", "cells": "Cellular",
}
OBSERVATION_NOUNS = {
    "nuclei": ("nucleus", "nuclei"), "nucleus": ("nucleus", "nuclei"), "nucleoli": ("nucleolus", "nucleoli"),
    "nucleolus": ("nucleolus", "nucleoli"), "nucleoplasm": ("nucleus", "nuclei"), "cytoplasm": ("cell", "cells"),
    "cell": ("cell", "cells"), "cells": ("cell", "cells"),
}
COUNT_METRICS = {"nucleus_count", "positive_count", "nucleolar_count"}
INTENSITY = {"mean": "mean intensity", "median": "median intensity", "integrated": "integrated intensity"}


def _ascii(text: str | None) -> str | None:
    return text if text and text.isascii() and text.isprintable() else None


def stain_name(source) -> str | None:
    channel = source.get("channel") or {}
    return _ascii(channel.get("stain")) or _ascii(channel.get("label")) or channel.get("label")


def region_adjective(source) -> str | None:
    region = source.get("region") or {}
    return REGION_ADJECTIVES.get(region.get("region_set_id", "")) or _ascii(region.get("label"))


def observation_noun(source) -> tuple[str, str]:
    selection = (source.get("spec") or {}).get("selection") or source.get("selection") or {}
    if selection.get("source") == "field-summary":
        return "field", "fields"
    if str(selection.get("source", "")).startswith("compartment-summary"):
        return "nucleus", "nuclei"
    return OBSERVATION_NOUNS.get((source.get("region") or {}).get("region_set_id", ""), ("region", "regions"))


def axis_title(source) -> tuple[str, str]:
    """An English axis title (without the unit) and its unit, from the saved source."""
    metric = source["metric"]
    stain = stain_name(source)
    region = region_adjective(source)
    unit = source.get("unit") or ""
    corrected = metric.endswith("_corrected") or above_background(source)
    base = metric.removesuffix("_corrected")
    if base in INTENSITY:
        words = " ".join(part for part in (region, stain, INTENSITY[base]) if part)
        unit = ("background-subtracted, " if corrected else "") + (unit or "a.u.")
        return words[:1].upper() + words[1:], unit
    if base in ("area_px", "area_um2"):
        return f"{region or 'Region'} area", "µm²" if base == "area_um2" else "pixel²"
    titles = {
        "nucleolar_count": ("Nucleoli per nucleus", ""),
        "nucleolar_area_px": ("Nucleolar area per nucleus", "pixel²"),
        "nucleolar_area_um2": ("Nucleolar area per nucleus", "µm²"),
        "nucleolar_area_fraction": ("Nucleolar area fraction of nucleus", ""),
        "nucleolar_eccentricity": ("Nucleolar eccentricity", ""),
        "nucleolar_circularity": ("Nucleolar circularity", ""),
        "largest_nucleolus_fraction": ("Largest nucleolus fraction", ""),
        "log2_nucleoplasm_over_nucleolus": (" ".join(p for p in (stain, "nucleoplasm/nucleolus ratio") if p), "log2"),
        "nucleus_count": ("Nuclei per field", ""),
        "nucleus_density_per_mm2": ("Nuclear density", "nuclei per mm²"),
        "positive_count": (f"{stain}-positive nuclei per field" if stain else "Positive nuclei per field", ""),
        "positive_fraction": (f"{stain}-positive nuclei" if stain else "Positive nuclei", ""),
        # nuclear-features/1.0.0: nuclei only.
        "solidity": ("Nuclear solidity", ""),
        "axis_ratio": ("Nuclear axis ratio", ""),
        "eccentricity": ("Nuclear eccentricity", ""),
        "circularity": ("Nuclear circularity", ""),
    }
    if base in titles:
        return titles[base]
    return metric.replace("_", " ").capitalize(), unit


def fit_line(line: str, width_mm: float, font_size: float) -> list[str]:
    """Put a confidence interval (or another parenthesis, such as the runs a change holds in) on its
    own line when the annotation does not fit the panel."""
    if len(line) * font_size * .52 * 25.4 / 72 <= width_mm:
        return [line]
    if " (95% CI " in line:
        head, _, tail = line.partition(" (95% CI ")
        return [head, "(95% CI " + tail]
    if " (" in line:
        head, _, tail = line.rpartition(" (")
        return [head, "(" + tail]
    return [line]


def _scale(source) -> str:
    try:
        return metric_scale(source.get("metric", ""))
    except ValueError:
        return "difference"


def _full_title(title: str, unit: str, extra: str) -> str:
    units = ", ".join(part for part in (extra, unit) if part)
    return f"{title} ({units})" if units else title


@dataclass
class Layout:
    width_mm: float
    height_mm: float
    size: str
    font_size: float
    png_dpi: int = 600

    def style(self) -> dict[str, Any]:
        return {"preset": self.size, "width_inches": self.width_mm * MM, "height_inches": self.height_mm * MM,
                "width_mm": self.width_mm, "height_mm": self.height_mm, "font_size_pt": self.font_size,
                "line_width_pt": .5, "png_dpi": self.png_dpi}


def default_size(plot) -> str:
    """A request that names no presentation (an earlier client, or a figure saved before the publication
    figure) keeps the width and height it asked for; the 「グラフ」 view names one and opens on the panel."""
    return "panel" if plot.get("presentation") else "custom"


def group_slot(names, font: float) -> float:
    """Millimetres each group takes in a panel: at least 11, or its name's longest word (a group name
    wraps between words, never inside one)."""
    per_char_mm = font * .52 * 25.4 / 72
    return max([11.0, *(max(len(word) for word in str(name).split()) * per_char_mm + 3 for name in names if str(name).split())])


def natural_order(values) -> list:
    """Run names in reading order (Rep2 before Rep10)."""
    return sorted(values, key=lambda value: [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", str(value))])


def run_names(result) -> list[str]:
    """The runs that a paired figure tells apart by colour and lists beside the panel. In a comparison 3.0.0 these are the
    experiments whose values are joined; one that holds a single group stands grey."""
    if result["spec"]["design"]["kind"] != "paired":
        return []
    return natural_order([row["pair"] for row in result["pair_ledger"]] if over_units(result) else {row["pair"] for row in result["unit_summary"] if row.get("pair")})


def layout(plot, presentation, groups: int, *, legend: bool, bracket_levels: int, names=(), listed: list[str] | None = None) -> Layout:
    """``listed``: the experiments named beside the panel of a comparison 3.0.0, whose names take the room that they need."""
    size = presentation.get("size", "panel")
    font = float(plot.get("font_size") or 7)
    height: float = 50 + 4 * max(0, bracket_levels - 1)
    # The figure is as high as the list of the experiments at least.
    _, _, list_mm, least = beside(listed, max(5.0, font - .5)) if legend and listed else ([], 1, 1.0, 0.0)
    if size == "custom":
        # A journal preset fixes the width, as in the earlier figures.
        width = {"nature-single": 89.0, "nature-double": 183.0}.get(plot.get("preset"), plot["width_inches"] * 25.4)
        return Layout(width, max(plot["height_inches"] * 25.4, least), size, font)
    height = max(height, least)
    if size in SIZES_MM:
        return Layout(SIZES_MM[size], max(height, 60 if size == "single-column" else 78), size, font)
    if listed is not None:
        width = 15 + slot_mm(names, font) * groups + list_mm + 2
    else:
        width = 15 + group_slot(names, font) * groups + (13 if legend else 3)
    return Layout(max(width, 36), height, "panel", font)


@dataclass
class Drawn:
    glyphs: list[dict[str, Any]] = field(default_factory=list)
    summary: list[dict[str, Any]] = field(default_factory=list)
    annotations: Annotations = field(default_factory=Annotations)
    description: dict[str, Any] = field(default_factory=dict)


MOST_RUN_COLOURS = 12
# How little below 0 an amount may lie, by its share of the largest one, for the axis to begin at 0 all the same; and how much
# room there is below the end of the axis, by the share of its length: enough for these values and for half a symbol.
NOTHING, END_MARGIN = .02, .03


def resolve_presentation(result, plot) -> dict[str, Any]:
    """The presentation actually drawn, with the result-dependent defaults filled in."""
    saved = dict(plot.get("presentation") or {})
    forms = figure_forms(result)
    # More experiments or animals than colours tell apart are joined by their lines alone.
    by_run = result["spec"]["design"]["kind"] == "paired" and not (over_units(result) and len(result["pair_ledger"]) > MOST_RUN_COLOURS)
    observations = saved.get("observations") or forms["default"].get("observations") or "points"
    return {"version": "1.0.0", "observations": observations,
            "color_by": saved.get("color_by") or ("run" if by_run else "group"),
            "annotation": saved.get("annotation") or "value", "size": saved.get("size") or default_size(plot),
            "composition": saved.get("composition") or "quantification",
            "image_fields": dict(saved.get("image_fields") or {}), "outlines": saved.get("outlines", True)}


def _font_for(text: str, bold: bool):
    """The bundled face when it has every glyph, else the shared fallback (e.g. Japanese names)."""
    from matplotlib import font_manager

    from .figures import select_font

    path = FONT_FILES["bold" if bold else "regular"]
    loaded = font_manager.get_font(str(path))
    if {ord(c) for c in text if not c.isspace()}.issubset(loaded.get_charmap()):
        return FONT_FAMILY, path
    fallback = select_font("en", text)
    return fallback.family, fallback.path


def bind_fonts(figure):
    for item in figure.findobj(match=Text):
        text = item.get_text()
        if not text:
            continue
        bold = item.get_fontweight() in ("bold", 700, "heavy")
        family, path = _font_for(text, bold)
        properties = item.get_fontproperties().copy()
        properties.set_file(str(path))
        properties.set_family(family)
        item.set_fontproperties(properties)


def _observations(canonical, order):
    units = {(u["condition"], u["experimental_unit"]) for u in canonical["unit_summary"]}
    rows = [row for row in canonical.get("plot_data") or []
            if row.get("selection_status", "selected") == "selected" and row.get("value") is not None
            and row["condition"] in order and (row["condition"], row["experimental_unit"]) in units]
    return rows


def _reach(values: list[float], scale: str) -> list[float]:
    """The values by which the axis of a comparison 3.0.0 ends. What a subtracted background leaves of nothing lies around 0,
    and the interval of a share can reach beyond what a share can be: neither makes the axis go on to the next number below 0,
    or above 100%."""
    if scale == "fraction":
        return [min(max(value, 0.0), 1.0) for value in values]
    if scale == "ratio" and -NOTHING * max(values) <= min(values) < 0:
        return [max(value, 0.0) for value in values]
    return values


def _y_range(values, scale, plot):
    values = np.asarray(values, dtype=float)
    low, high = float(values.min()), float(values.max())
    nonnegative = low >= 0
    if scale in ("ratio", "fraction") and nonnegative:
        low = 0.0
    if high == low:
        high = low + (abs(low) or 1.0)
    locator = tick_locator()
    if plot.get("y_min") is not None:
        low = float(plot["y_min"])
    if plot.get("y_max") is not None:
        high = float(plot["y_max"])
    # The same checks as the earlier figures (figures.apply_plot_controls), before any array is made.
    if not np.isfinite([low, high]).all() or low >= high:
        raise ValueError("figure_y_range_invalid")
    if plot.get("y_tick_step"):
        step = float(plot["y_tick_step"])
        if not np.isfinite(step) or step <= 0 or (high - low) / step > 99:
            raise ValueError("figure_tick_count_exceeded")
        ticks = low + np.arange(int(np.floor((high - low) / step + 1e-9)) + 1) * step
        bottom, top = low, high
    else:
        ticks = locator.tick_values(low, high)
        # The axis ends on the ticks that enclose every value: no observation or interval lies outside it.
        below = ticks[ticks <= low + 1e-12 * max(1, abs(low))]
        above = ticks[ticks >= high - 1e-12 * max(1, abs(high))]
        bottom = float(below.max()) if len(below) else float(ticks.min())
        top = float(above.min()) if len(above) else float(ticks.max())
        if plot.get("y_min") is not None:
            bottom = low
        if plot.get("y_max") is not None:
            top = high
        ticks = ticks[(ticks >= bottom - 1e-12) & (ticks <= top + 1e-12)]
        if scale == "fraction" and top > 1 and high <= 1:
            top = 1.0
            ticks = ticks[ticks <= 1 + 1e-12]
    return bottom, top, ticks


# The mean, its interval, how many values it is from, and what the interval is.
Summary = tuple[float | None, float | None, float | None, int, str]


def _pooled_summary(row: dict[str, Any] | None, values, interval: bool, without: bool = False) -> Summary:
    """The saved mean of a group in a comparison 3.0.0 (``row``) and n, with an interval of the values that it is the mean
    of, from three of them on. A group can be without any, and without a mean where its values lie on different scales (``without``)."""
    if row is None or without:
        return None, None, None, row["n"] if row else 0, "not computed"
    if len(values) < 3 or not interval:
        return row["mean"], None, None, row["n"], "not computed"
    from scipy import stats

    half = float(stats.t.ppf(.975, len(values) - 1) * values.std(ddof=1) / np.sqrt(len(values)))
    return row["mean"], row["mean"] - half, row["mean"] + half, row["n"], "95% t interval of the values"


def pooled_summaries(canonical, order) -> dict[str, Summary]:
    """The mean of every group of a comparison 3.0.0 as its figure draws it, with the interval."""
    units, means = canonical["unit_summary"], {row["condition"]: row for row in canonical["means"]}
    spread, apart = any(u["tested"] for u in units), canonical["acquisition"].get("without_mean", [])
    # The experiments that no mean and no test holds are left aside.
    return {group: _pooled_summary(means.get(group), np.array([u["value"] for u in units if u["condition"] == group and u["compared"]], dtype=float), spread, group in apart)
            for group in order}


def drawn_interval(summary: Summary, scale: str) -> tuple[float, float] | None:
    """The ends of the interval as they are drawn: a share has none beyond 0% and 100%."""
    _, low, high, *_ = summary
    if low is None or high is None:
        return None
    return (max(low, 0.0), min(high, 1.0)) if scale == "fraction" else (low, high)


def comparison_axis(canonical, order, plot, summaries, rows) -> tuple[float, float, Any]:
    """Where the value axis of a comparison begins and ends, and its ticks."""
    scale, units = _scale(canonical), canonical["unit_summary"]
    candidates = [r["value"] for r in rows] + [u["value"] for u in units if u["condition"] in order]
    candidates += [v for s in summaries.values() for v in (s[0], s[1], s[2]) if v is not None]
    return _y_range(_reach(candidates, scale) if over_units(canonical) else candidates, scale, plot)


def counted_ticks(canonical, plot, bottom, top, ticks):
    """Numbers of cells have whole numbers on their axis; its end can move up with them."""
    if canonical.get("metric") in COUNT_METRICS and plot.get("y_tick_step") is None:
        counted = MaxNLocator(nbins=5, integer=True, min_n_ticks=3).tick_values(bottom, top)
        ticks = counted[(counted >= bottom - 1e-9) & (counted <= top + 1e-9)]
        top = max(top, float(ticks.max()))
    return top, ticks


def screen_figure(canonical) -> dict[str, Any]:
    """What the screen draws beside the points and the values of the experiments: the same axis, intervals, names of the experiments and
    texts of the brackets as in the figure that is saved. Where the points stand depends on the width of the window; the screen finds it
    by the rule of ``figure_layout.beeswarm``."""
    order, plot = canonical["spec"]["conditions"], canonical["spec"]["plot"]
    summaries, scale = pooled_summaries(canonical, order), _scale(canonical)
    bottom, top, ticks = comparison_axis(canonical, order, plot, summaries, _observations(canonical, order))
    top, ticks = counted_ticks(canonical, plot, bottom, top, ticks)
    formatter, multiplier = value_formatter(scale, ticks)
    by_run = resolve_presentation(canonical, plot)["color_by"] == "run"
    return {"axis": {"bottom": bottom, "top": top, "ticks": [{"value": float(tick), "text": formatter(tick) + ("%" if scale == "fraction" else "")} for tick in ticks],
                     "multiplier": multiplier if scale != "fraction" else ""},
            "intervals": {group: drawn_interval(own, scale) for group, own in summaries.items()}, "runs": run_names(canonical) if by_run else [],
            "brackets": [{"left": own.left, "right": own.right, "lines": own.lines} for own in comparison_annotations(canonical, order, "value").brackets]}


def draw_comparison(fig, ax, canonical, plot, presentation, order, *, effects=True, room_mm: float | None = None) -> Drawn:
    """The run hierarchy: observations, runs, mean of runs and the saved effect. Without ``effects`` only the P values
    stand on the brackets, where a figure of a fixed width has no room for more; the legend has the rest.
    ``room_mm``: the width of this panel, where images stand beside it."""
    from scipy import stats

    drawn = Drawn()
    spec = canonical["spec"]
    units = canonical["unit_summary"]
    paired = spec["design"]["kind"] == "paired"
    descriptive = spec.get("test") == "none"
    bars = plot.get("kind") == "unit-mean-bar"
    scale = _scale(canonical)
    rows = _observations(canonical, order)
    runs = run_names(canonical)
    overrides = (plot.get("style") or {}).get("series_colors") or {}
    by_run = presentation["color_by"] == "run" and bool(runs)
    colours = run_colors(runs, overrides) if by_run else {
        group: overrides.get(group, OKABE_ITO[index % len(OKABE_ITO)]) for index, group in enumerate(order)}
    notes = comparison_annotations(canonical, order, presentation["annotation"])
    drawn.annotations = notes
    brackets = notes.brackets if presentation["annotation"] != "none" else []
    if not effects:
        for bracket in brackets:
            bracket.lines = bracket.lines[-1:]
    text_size = max(5.0, (plot.get("font_size") or 7) - .5)
    pooled = over_units(canonical)
    room_mm = room_mm if room_mm is not None and pooled else fig.get_figwidth() / MM
    for bracket in brackets:
        bracket.lines = [part for line in bracket.lines for part in fit_line(line, room_mm - 8, text_size)]

    # Group summaries: the saved two-group estimates, else the mean of the saved run values.
    saved_groups = {g["condition"]: g for g in ((canonical.get("estimates") or {}).get("groups") or [])}
    summaries: dict[str, Summary] = {}
    # The experiments that no mean and no test holds are drawn pale.
    aside = {(u["condition"], u["experimental_unit"]) for u in units if pooled and not u["compared"]}
    apart = canonical["acquisition"].get("without_mean", []) if pooled else []
    if pooled:
        summaries = pooled_summaries(canonical, order)
    for group in order if not pooled else ():
        values = np.array([u["value"] for u in units if u["condition"] == group], dtype=float)
        saved = saved_groups.get(group)
        centre = float(saved["mean"]) if saved and saved.get("mean") is not None else float(values.mean())
        low = high = None
        interval = "not computed (descriptive comparison)" if descriptive else "95% t interval of run values"
        if not descriptive:
            if saved and saved.get("ci_low") is not None:
                low, high = float(saved["ci_low"]), float(saved["ci_high"])
            elif len(values) >= 2:
                half = float(stats.t.ppf(.975, len(values) - 1) * values.std(ddof=1) / np.sqrt(len(values)))
                low, high = centre - half, centre + half
        summaries[group] = (centre, low, high, len(values), interval)

    bottom, top, ticks = comparison_axis(canonical, order, plot, summaries, rows)
    span = top - bottom
    # In a comparison 3.0.0 the symbols at the end of the axis are drawn whole, and so is what lies just below 0.
    margin = END_MARGIN if pooled and plot.get("y_min") is None else .01 if bottom != 0 else 0
    line_step = .085 * span
    # Adjacent contrasts sit lowest; brackets that do not overlap share a level.
    position = {group: i for i, group in enumerate(order)}
    brackets.sort(key=lambda b: (abs(position[b.left] - position[b.right]), min(position[b.left], position[b.right])))
    occupied: list[list[tuple[float, float]]] = []
    level_of = []
    for bracket in brackets:
        first, last = sorted((position[bracket.left], position[bracket.right]))
        lo, hi = first + .08, last - .08
        for k, taken in enumerate(occupied):
            if all(hi <= a or lo >= b for a, b in taken):
                taken.append((lo, hi))
                level_of.append(k)
                break
        else:
            occupied.append([(lo, hi)])
            level_of.append(len(occupied) - 1)
    heights = [max(len(b.lines) for b, k in zip(brackets, level_of, strict=True) if k == level) * line_step + .06 * span
               for level in range(len(occupied))]
    levels = [top + .05 * span + sum(heights[:k]) for k in level_of]
    headroom = (sum(heights) + .03 * span) if brackets else .02 * span
    ax.set_xlim(-.6, len(order) - .4)
    ax.set_ylim(bottom - margin * span, top + headroom)
    top, ticks = counted_ticks(canonical, plot, bottom, top, ticks)
    ax.set_yticks(ticks)
    formatter, multiplier = value_formatter(scale, ticks)
    ax.yaxis.set_major_formatter(formatter)
    ax.spines["left"].set_bounds(bottom, top)
    ax.spines["bottom"].set_visible(False)
    ax.tick_params(axis="x", length=0, pad=3)
    if scale in ("difference", "log2") and bottom < 0 < top:
        ax.axhline(0, color=MUTED, linewidth=.4, linestyle=(0, (2, 2)), zorder=0)

    # Freeze the layout so marker sizes can be converted to data units for the swarm.
    title, unit = axis_title(canonical)
    noun, nouns = observation_noun(canonical)
    unit_note = "%" if scale == "fraction" else unit
    if multiplier:
        unit_note = f"{multiplier} {unit}".strip()
    counts = {g: sum(r["condition"] == g for r in rows) for g in order}
    run_word = "runs" if paired and not over_units(canonical) else ""
    # The width each group's label has: the figure less the value axis and the run legend (as the panel is laid out).
    legend_mm = 13 if by_run and (plot.get("style") or {}).get("show_legend", True) else 3
    group_width = (fig.get_figwidth() / MM - 15 - legend_mm) / max(1, len(order))

    def group_labels(width_mm: float) -> list[str]:
        names = [wrap_label(group, width_mm, plot.get("font_size") or 7) for group in order]
        depth = max(name.count("\n") for name in names) + 1
        # Every group takes as many name lines as the longest, so the n row reads across at one height.
        return [name + "\n" * (depth - name.count("\n")) + f"n = {summaries[group][3]}" + (f" {run_word}" if run_word else "")
                for name, group in zip(names, order, strict=True)]

    font, narrows = float(plot.get("font_size") or 7), presentation.get("size", "panel") == "panel"
    full_title = plot.get("y_label") or _full_title(title, unit_note, "")
    if pooled:
        # The names and the title are written once it is known how much room they have (``make_room``).
        ax.set_xticks(range(len(order)), [f"n = {summaries[group][3]}" for group in order])
    else:
        ax.set_xticks(range(len(order)), group_labels(max(9.0, group_width)))
        # The title runs along the value axis: about the figure's height less the group labels.
        ax.set_ylabel(plot.get("y_label") or fit_axis_title(full_title, max(24.0, fig.get_figheight() / MM - 16), plot.get("font_size") or 7))
    # A panel takes the width of each axis-title line past the second, so the group labels keep theirs.
    extra = ax.get_ylabel().count("\n") - 1
    if extra > 0 and narrows:
        fig.set_figwidth(fig.get_figwidth() + extra * 3.2 * MM)
    if plot.get("x_label"):
        ax.set_xlabel("\n".join(broken(plot["x_label"], room_mm - 24, font)) if pooled else plot["x_label"])
    legend = None
    if by_run and (plot.get("style") or {}).get("show_legend", True):
        # Beside a figure of a fixed width the names of the experiments leave the groups their room.
        listed, columns, *_ = beside(runs, max(5.0, font - .5), 24.0 if narrows else min(24.0, max(12.0, room_mm - 20 - 9 * len(order)))) if pooled else (runs, 1)
        handles = [Line2D([], [], marker=run_marker(i) if i >= len(OKABE_ITO) else "o", linestyle="",
                          markerfacecolor=colours[run], markeredgecolor=INK, markeredgewidth=.4, markersize=3.8,
                          label=str(name)) for i, (run, name) in enumerate(zip(runs, listed, strict=True))]
        legend = ax.legend(handles=handles, title=words(canonical)[2] if over_units(canonical) else "Run", loc="upper left", bbox_to_anchor=(1.0, 1.0),
                           alignment="left", handlelength=.8, **({"ncols": columns, "columnspacing": .8} if columns > 1 else {}))
        legend.get_title().set_fontsize(max(5.0, (plot.get("font_size") or 7) - .5))
    tick_height = .025 * span
    for bracket, y in zip(brackets, levels, strict=True):
        left, right = sorted((position[bracket.left], position[bracket.right]))
        ax.plot([left, left, right, right], [y - tick_height, y, y, y - tick_height], color=INK, linewidth=.5,
                clip_on=False, zorder=6)
        ax.text((left + right) / 2, y + .015 * span, "\n".join(bracket.lines), ha="center", va="bottom",
                fontsize=max(5.0, (plot.get("font_size") or 7) - .5), linespacing=1.15, zorder=6)
    bind_fonts(fig)
    fig.canvas.draw()
    # A panel keeps its proportions; a column or custom width is the groups' (each mark keeps its printed size).
    # A group whose name has a long word keeps the room the layout gave that word.
    slot = slot_mm(order, font) if pooled else group_slot(order, font)
    widest = ((16 + max(0.0, slot - 11)) * len(order) + 8) * MM * fig.dpi

    def spare() -> float:
        """The least room between neighbouring names, in millimetres, at the spacing the groups will have."""
        width = ax.get_window_extent().width
        spacing = (min(width, widest) if narrows else width) / np.diff(ax.get_xlim())[0]
        widths = [label.get_window_extent().width for label in ax.get_xticklabels()]
        return min((spacing - (a + b) / 2 for a, b in pairwise(widths)), default=np.inf) / fig.dpi / MM

    # Beside representative images the groups have less room than the figure's width says (#347): names that would run into
    # each other wrap to the room there is, measured as drawn. Names that fit keep their lines, so no figure drawn before
    # changes.
    if pooled:
        make_room(fig, ax, order, [summaries[group][3] for group in order], full_title, font, bind_fonts, narrowed=widest if narrows else None,
                  panel=narrows, custom=presentation.get("size") == "custom")
    elif spare() <= 0:
        for width_mm in np.arange(group_width, 3, -1.5):
            ax.set_xticks(range(len(order)), group_labels(width_mm))
            bind_fonts(fig)
            fig.canvas.draw()
            if spare() >= .7:
                break
    fig.set_layout_engine("none")
    current = ax.get_window_extent()
    if narrows and current.width > widest:
        x0, y0, w, h = ax.get_position().bounds
        new_w = w * widest / current.width
        ax.set_position([x0 + (w - new_w) / 2, y0, new_w, h])
        fig.canvas.draw()
    box = ax.get_window_extent()
    xspan, yspan = np.diff(ax.get_xlim())[0], np.diff(ax.get_ylim())[0]
    to_dx = lambda points: points / 72 * fig.dpi / box.width * xspan  # noqa: E731
    to_dy = lambda points: points / 72 * fig.dpi / box.height * yspan  # noqa: E731

    run_size = float(plot.get("point_size") or 26)
    total = max(counts.values() or [0])
    observation_size = 7.0 if total <= 40 else 4.5 if total <= 150 else 2.6 if total <= 600 else 1.4
    observation_size = min(observation_size, run_size / 3)
    obs_d = np.sqrt(observation_size)
    run_d = np.sqrt(run_size)
    # Each mark keeps its printed size whatever the width of a group (a column-wide figure spaces the
    # groups apart instead of stretching them): widths in data units, at most these millimetres.
    mm = lambda value: to_dx(value / 25.4 * 72)  # noqa: E731
    half_mean, half_swarm, half_runs = min(.27, mm(5.0)), min(.33, mm(9.0)), min(.18, mm(4.5))
    half_shape, box_width, bar_width = min(.36, mm(6.0)), min(.5, mm(9.0)), min(.62, mm(11.0))
    # The form names what the figure summarises: the observations (points, density, box), the runs (the bar, or a
    # run-value box, violin or histogram at ten or more runs).
    kind = plot.get("kind")
    run_level = kind in ("box", "violin", "histogram", "paired")
    shape = {"box": "box", "violin": "violin", "histogram": "histogram"}.get(kind) if run_level else presentation["observations"]
    show_points = not run_level and presentation["observations"] != "none"
    # A summary drawn over the observations makes them a faint background; a dense one leaves them out.
    faint = shape in ("violin", "box") or bars
    if (shape == "violin" and total > 300) or (bars and total > 150):
        show_points = False
    edges = None
    if shape == "histogram":
        every = np.array([u["value"] for u in units if u["condition"] in order and (u["condition"], u["experimental_unit"]) not in aside], dtype=float)
        edges = np.linspace(every.min(), every.max(), int(plot.get("histogram_bins") or 10) + 1) if np.ptp(every) > 0 else None
    shapes_drawn: set[str] = set()
    bin_rows: list[dict[str, Any]] = []

    for i, group in enumerate(order):
        mean, low, high, n_units, interval = summaries[group]
        group_rows = [r for r in rows if r["condition"] == group]
        values = np.array([r["value"] for r in group_rows], dtype=float)
        group_units = [u for u in units if u["condition"] == group]
        unit_values = np.array([u["value"] for u in group_units], dtype=float)
        # A summary holds the runs that are compared, and their observations: the others are drawn beside it.
        behind = values[[(group, r.get("experimental_unit")) not in aside for r in group_rows]] if aside else values
        summarised = np.array([u["value"] for u in group_units if (group, u["experimental_unit"]) not in aside], dtype=float) if run_level else behind
        of = "run values" if run_level else "observations"
        shown: dict[str, Any] = {}
        if bars and mean is not None:
            ax.bar(i, mean, width=bar_width, color=BAR_FILL, edgecolor=INK, linewidth=.5, zorder=.5)
        if group in apart:
            summarised = summarised[:0]  # Nothing sums up values on different scales.
        if shape == "violin" and len(summarised) >= 3 and np.ptp(summarised) > 0:
            grid = np.linspace(summarised.min(), summarised.max(), 120)
            density = stats.gaussian_kde(summarised, bw_method="scott")(grid)
            width = density / density.max() * half_shape
            ax.fill_betweenx(grid, i - width, i + width, facecolor=DENSITY_FILL, edgecolor=SHAPE_EDGE,
                             linewidth=.5, zorder=1)
            drawn.description.setdefault("density", "Gaussian kernel density, Scott bandwidth, observed range")
            shown = {"shape": "violin", "of": of, "kde": "Gaussian", "bandwidth": "Scott", "grid_points": 120,
                     "min": float(summarised.min()), "max": float(summarised.max())}
        elif shape == "box" and len(summarised) >= 3:
            q1, median, q3 = np.quantile(summarised, [.25, .5, .75], method="linear")
            inside = summarised[(summarised >= q1 - 1.5 * (q3 - q1)) & (summarised <= q3 + 1.5 * (q3 - q1))]
            # Drawn over the observations, with a translucent face, so the box reads first.
            ax.bxp([{"med": median, "q1": q1, "q3": q3, "whislo": float(inside.min()), "whishi": float(inside.max())}],
                   positions=[i], widths=box_width, showfliers=False, manage_ticks=False, zorder=3.6, patch_artist=True,
                   boxprops={"facecolor": (1, 1, 1, .55), "edgecolor": SHAPE_EDGE, "linewidth": .6},
                   medianprops={"color": SHAPE_EDGE, "linewidth": .9},
                   whiskerprops={"color": SHAPE_EDGE, "linewidth": .55}, capprops={"color": SHAPE_EDGE, "linewidth": .55})
            shown = {"shape": "box", "of": of, "q1": float(q1), "median": float(median), "q3": float(q3),
                     "whisker_low": float(inside.min()), "whisker_high": float(inside.max())}
        elif shape == "histogram" and edges is not None and len(summarised):
            heights, _ = np.histogram(summarised, bins=edges)
            if heights.max() > 0:
                # Only the bins that hold a value are drawn: an empty bin is no mark, not a line.
                filled = heights > 0
                lengths = heights / heights.max() * half_shape * 2
                ax.barh(((edges[:-1] + edges[1:]) / 2)[filled], lengths[filled], height=(np.diff(edges) * .92)[filled],
                        left=i - half_shape, color=DENSITY_FILL, edgecolor=SHAPE_EDGE, linewidth=.4, zorder=1)
                drawn.description.setdefault("histogram", f"run values in {len(heights)} shared equal-width bins")
                shown = {"shape": "histogram", "of": of, "bins": len(heights)}
                bin_rows.extend({"condition": group, "bin_left": float(lo), "bin_right": float(hi), "count": int(n),
                                 "last_bin_includes_right": j == len(heights) - 1}
                                for j, (lo, hi, n) in enumerate(zip(edges[:-1], edges[1:], heights, strict=True)))
        if show_points and len(values):
            offsets = beeswarm(values, dx=to_dx(obs_d * 1.05), dy=to_dy(obs_d * 1.05), half_width=half_swarm)
            colour = [colours.get(r.get("pair"), MUTED) if by_run else colours[group] for r in group_rows]
            collection = ax.scatter(i + offsets, values, s=observation_size, c=colour, alpha=.3 if faint and (shown or bars) else .55,
                                    linewidths=0, zorder=2, rasterized=False)
            bind_points(collection, group_rows, keys=("field_id", "region_id", "nucleus_id"), focusable=False)
        unit_offsets = beeswarm(unit_values, dx=to_dx(run_d), dy=to_dy(run_d), half_width=half_runs)
        if not bars and mean is not None:
            ax.hlines(mean, i - half_mean, i + half_mean, color=INK, linewidth=1.1, zorder=4.5)
        if mean is not None and low is not None and high is not None:
            ends = (pooled and drawn_interval(summaries[group], scale)) or (low, high)
            if ends != (low, high):
                drawn.description["interval_cut"] = True
            ax.errorbar(i, mean, yerr=[[mean - ends[0]], [ends[1] - mean]], fmt="none", ecolor=INK, elinewidth=.7,
                        capsize=2.2, capthick=.7, zorder=4.4)
        for j, unit in enumerate(group_units):
            index = runs.index(unit["pair"]) if unit.get("pair") in runs else j
            colour = colours.get(unit["pair"], MUTED) if by_run else colours[group]
            marker = run_marker(index) if by_run else "o"
            pale = {"alpha": .35} if (group, unit["experimental_unit"]) in aside else {}
            # Hollow: its groups were taken with other settings (3.0.0).
            face = {"facecolor": "white", "edgecolor": colour, "linewidth": 1.1} if unit.get("other_settings") else {
                "color": colour, "edgecolor": INK, "linewidth": .5}
            collection = ax.scatter([i + unit_offsets[j]], [unit["value"]], s=run_size, marker=marker, zorder=5, **face, **pale)
            bind_points(collection, [unit])
            drawn.glyphs.append({**unit, "display_x": float(i + unit_offsets[j]), "display_y": unit["value"]})
        if shown:
            shapes_drawn.add(shown["shape"])
        drawn.summary.append({"condition": group, "mean": mean, "ci_low": low, "ci_high": high,
                              "n_units": n_units, "observations": int(len(behind)), "interval": interval, **shown})
    drawn.summary.extend(bin_rows)
    if paired:
        positions = {(g["condition"], g["experimental_unit"]): g["display_x"] for g in drawn.glyphs}
        for pair in canonical["pair_ledger"]:
            if pair["status"] != "selected":
                continue
            # An experiment that lacks a group joins those it holds.
            held = [c for c in order if c in pair["units"]] if pooled else order
            members = [(positions.get((c, pair["units"][c])),
                        next((u["value"] for u in units if u["condition"] == c and u["experimental_unit"] == pair["units"][c]), None))
                       for c in held]
            if any(x is None or y is None for x, y in members):
                continue
            ax.plot([x for x, _ in members], [y for _, y in members], color=colours.get(pair["pair"], MUTED) if by_run else MUTED,
                    linewidth=.6, alpha=.9, zorder=3.8)
    bind_fonts(fig)
    drawn.description.update(observation=noun, observations=nouns, paired=paired, by_run=by_run, bars=bars,
                             points=show_points, shape=shape if shape in shapes_drawn else None,
                             shape_in_every_group=len([row for row in drawn.summary if row.get("shape")]) == len(order),
                             run_level=run_level,
                             counts=counts, runs=runs, title=title, unit=unit_note, scale=scale)
    if legend is not None:
        drawn.description["legend"] = "run colours"
    return drawn


def draw_association(fig, ax, canonical, plot, order) -> Drawn:
    drawn = Drawn()
    rows = canonical["unit_summary"]
    overrides = (plot.get("style") or {}).get("series_colors") or {}
    labels = {row.get("scope"): association_label(canonical, row) for row in canonical.get("associations") or []}
    handles = []
    for i, group in enumerate(order):
        points = [r for r in rows if r["condition"] == group]
        colour = overrides.get(group, OKABE_ITO[i % len(OKABE_ITO)])
        bind_points(ax.scatter([r["x"] for r in points], [r["y"] for r in points], s=float(plot.get("point_size") or 22),
                               color=colour, edgecolor=INK, linewidth=.4, zorder=3), points)
        drawn.glyphs.extend({**r, "display_x": r["x"], "display_y": r["y"]} for r in points)
        stat = labels.get(group) or labels.get("pooled")
        handles.append(Line2D([], [], marker="o", linestyle="", markerfacecolor=colour, markeredgecolor=INK,
                              markeredgewidth=.4, markersize=4,
                              label=f"{group} (n = {len(points)})" + (f"\n{stat}" if stat and group in labels else "")))
    if "pooled" in labels:
        ax.text(.02, .98, labels["pooled"] + " (pooled)", transform=ax.transAxes, ha="left", va="top")
    for axis, source in (("x", canonical["x_source"]), ("y", canonical["y_source"])):
        title, unit = axis_title(source)
        label = plot.get(f"{axis}_label") or _full_title(title, "%" if _scale(source) == "fraction" else unit, "")
        getattr(ax, f"set_{axis}label")(fit_axis_title(label, 34, plot.get("font_size") or 7))
        values = [r[axis] for r in rows]
        formatter, _ = value_formatter(_scale(source), values)
        getattr(ax, f"{axis}axis").set_major_formatter(formatter)
        getattr(ax, f"{axis}axis").set_major_locator(MaxNLocator(5))
    if (plot.get("style") or {}).get("show_legend", True):
        ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(1.0, 1.0), handlelength=.8)
    bind_fonts(fig)
    drawn.annotations.legend = [f"{scope}: {text}" for scope, text in labels.items()]
    drawn.description.update(observation="run", observations="runs")
    return drawn
