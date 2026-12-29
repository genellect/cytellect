"""The words of region comparison 3.0.0 on its figure, in its legend and in Methods (presentation only).

Every number comes from the saved result: ``means`` and ``counts`` are what the figure draws, ``changes`` and ``comparisons`` the
differences with their size as it is read (``change``). It says what was done, never what should have been.
"""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from typing import Any

from . import stain_place, stain_ring
from .acquisition_record import SCALES_MAY_DIFFER
from .descriptive_contracts import RING_RATIO
from .figure_style import p_stars, p_text, signed
from .group_comparison_contracts import metric_scale
from .one_colour import provenance_of
from .positive_nuclei_contracts import VERSION

# One independent unit, several, and the heading of the colours that tell them apart.
WORDS = {"run": ("experiment", "experiments", "Experiment"), "animal": ("animal", "animals", "Animal")}
TESTS = {
    "welch-t": "Welch's t test", "paired-t": "paired t test", "mann-whitney-u": "Mann–Whitney U test", "wilcoxon": "Wilcoxon signed-rank test",
    "joined-welch-t": "Welch's t test of the changes from the group that joins the two", "brown-forsythe": "Brown–Forsythe analysis of variance",
    "block-anova": "analysis of variance with the {units} as blocks and the Greenhouse–Geisser correction",
    "kruskal-wallis": "Kruskal–Wallis test", "friedman": "Friedman test"}
# The tests within experiments (or animals).
WITHIN = frozenset({"paired-t", "wilcoxon", "joined-welch-t", "block-anova", "friedman"})
# The names in the legend, for readers; Methods have the exact ones (SCALES and COUNTING).
PLAIN_SCALES = {"log": "the logarithms of the values", "arcsine": "transformed proportions", "plain": "the values"}
COUNTING, PLAIN_COUNTING = "chance in counting the cells", "random error of the cell counts"
SCALES = {"log": "the logarithms of the values", "arcsine": "the arcsines of the square roots of the values", "plain": "the values"}
VALUES = {
    "nucleus_count": "the mean number of nuclei per image", "nucleus_density_per_mm2": "all its nuclei divided by the whole area imaged",
    "positive_count": "the mean number of positive nuclei per image", "positive_fraction": "all its positive nuclei divided by all its nuclei that could be judged"}
PER_IMAGE = ("nucleus_count", "positive_count")
# Saved unit labels that say nothing beside a difference.
UNITLESS = frozenset({"", "dimensionless", "count", "log2 ratio", "fraction of evaluable nuclei"})
# How the groups were taken: the reasons for which two are not compared.
THRESHOLD = ("images that share a threshold hold different types of numbers, whose scales can differ, so that above and below the threshold can "
             "mean something else in each of them")
APART = {"threshold_types_differ": THRESHOLD,
         "storage_differs": "the images of some groups hold another type of numbers than those of others, so that their values can lie on different scales",
         "nuclear_stains_differ": "the nuclei of some groups were stained with another dye than those of others, so that their brightness cannot be compared",
         "settings_differ": "some groups were imaged with other settings of the microscope than others, so that a difference may come from the settings",
         "pixel_sizes_differ": "the images of some groups have another size of a pixel, or show another area, than those of others, so that a difference may come from this"}
NUMBERS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
MOST_NAMES = 8
BRIGHTNESS = {"mean": "mean", "median": "median", "integrated": "sum"}
SETTING_NAMES = {
    "exposure_ms": "exposure", "gain": "gain", "digital_gain": "digital gain", "binning": "binning", "detector": "detector",
    "light_power": "power of the light", "pinhole_um": "pinhole", "scanned": "kind of microscope", "objective_na": "objective NA",
    "objective_magnification": "objective magnification", "storage": "type of the numbers", "exported": "whether the image was made for viewing",
    "stack": "whether a stack was taken", "planes": "number of planes", "step_um": "distance of the planes", "depth_um": "depth of the stack"}


def over_units(result: dict[str, Any]) -> bool:
    """A comparison whose value per experiment is that of all its cells (3.0.0)."""
    return result.get("region_comparison_version") == "3.0.0"


def words(result: dict[str, Any]) -> tuple[str, str, str]:
    return WORDS[result["spec"]["unit"]]


def error_bars(result: dict[str, Any]) -> str:
    """What the intervals of the group means hold and the P values of comparisons within the experiments do not: such bars can
    overlap widely beside a small P value."""
    rows = [row for row in result["comparisons"] if row["test"] in WITHIN]
    whose = "" if len(rows) == len(result["comparisons"]) else f" of {_listed(map(_pair, rows))}" if rows else ""
    return f"; they also hold the differences between {words(result)[1]}, and the P value{'s' if len(rows) > 1 else ''}{whose} do{'' if len(rows) > 1 else 'es'} not" if rows else ""


def number_of(count: int, result: dict[str, Any]) -> str:
    return f"{count} {words(result)[count != 1]}"


def numbers(result: dict[str, Any]) -> list[dict[str, Any]]:
    """What the mean of every group is made of: n, and the images and observations behind these experiments or animals."""
    found = []
    for row in result["counts"]:
        own = [unit for unit in result["unit_summary"] if unit["condition"] == row["condition"] and unit["compared"]]
        found.append({**row, "selected_fields": sum(unit["images"] for unit in own), "observations": sum(unit["observations"] for unit in own)})
    return found


def unit_value_words(result: dict[str, Any], nouns: str) -> str:
    return VALUES.get(result["metric"], f"the mean of all its {nouns}")


def _listed(names: Iterable[str], word: str = "and") -> str:
    names = list(names)
    if len(names) > MOST_NAMES:
        names = [*names[:MOST_NAMES - 1], f"{len(names) - MOST_NAMES + 1} others"]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {word} {names[-1]}"


def _capital(text: str) -> str:
    """A clause as a sentence of its own; the name of a group keeps its letters."""
    return text[0].upper() + text[1:] if text.startswith(("the ", "in ", "on average ", "not all ", "outlines ", *(f"{number} " for number in NUMBERS))) else text


def _pair(row: dict[str, Any]) -> str:
    return f"{row['group_a']} versus {row['group_b']}"


# ---- The size of a difference ----

def _written(kind: str, value: float) -> str:
    from .figure_annotations import _grouped, _number, _signed_number

    if kind == "percent":
        return "0%" if abs(value) < .05 else signed(value, 0 if abs(value) >= 9.95 else 1) + "%"
    return _grouped((_number if kind == "times" else _signed_number)(value))


def _size(result: dict[str, Any], row: dict[str, Any], *, figure: bool = False) -> str:
    """A difference as it is read, with its interval where it has one."""
    change, unit = row["change"], result.get("unit") or ""
    kind, value = change["kind"], _written(change["kind"], change["value"])
    behind = {"percent": "", "times": " times" if figure else " times as high", "points": " pp" if figure else " percentage points",
              "plain": "" if figure or unit in UNITLESS else f" {unit}"}[kind]
    interval = "" if change["low"] is None else f" (95% CI {_written(kind, change['low'])} to {_written(kind, change['high'])})"
    return ("Δ = " if figure and kind == "plain" else "") + value + behind + interval


def _against(row: dict[str, Any], first: float, second: float) -> bool:
    """Whether two means stand the other way round than the difference of their groups, as far as this is written with a direction."""
    kind, value = row["change"]["kind"], row["change"]["value"]
    return ((first - second) * (1 if kind == "times" else value) < 0 and abs(first - second) > 1e-9 * max(abs(first), abs(second))
            and not (kind == "percent" and _written(kind, value) == "0%"))


def _turned(result: dict[str, Any], row: dict[str, Any]) -> bool:
    """The same for the lines of two groups in the figure."""
    if {row["group_a"], row["group_b"]} & {*result["acquisition"].get("without_mean", [])}:
        return False  # They have no line.
    drawn = {own["condition"]: own["mean"] for own in result["means"]}
    return _against(row, drawn[row["group_a"]], drawn[row["group_b"]])


def headline(result: dict[str, Any], title: str) -> str | None:
    """The first sentence of the legend for two compared groups; None where the figure just shows its groups."""
    if len(result["spec"]["conditions"]) != 2 or len(result["comparisons"]) != 1:
        return None
    row = result["comparisons"][0]
    a, b, change = row["group_a"], row["group_b"], row["change"]
    if _lowest(row) >= .05:
        return None  # No values at all would have given another answer.
    if row["p_value"] >= .05:
        return f"{title} did not differ clearly between {a} and {b}"
    if change["kind"] == "times":
        return f"{title} was about {_written('times', change['value'])} times as large with {a} as with {b}"
    ranks = (row.get("effect") or 0) - (.5 if "superiority" in (row.get("effect_name") or "") else 0)
    if not change["value"] or row["estimate"] is None and ranks * change["value"] <= 0:
        return f"{title} differed between {a} and {b}"
    size = _size(result, {"change": {**change, "value": abs(change["value"]), "low": None}}).lstrip("+")
    return f"{title} was about {size} {'higher' if change['value'] > 0 else 'lower'} with {a} than with {b}"


# ---- Brightness, and positive nuclei ----

def above_background(result: dict[str, Any]) -> bool:
    """Whether the values are a brightness from which the background was subtracted (3.0.0)."""
    return result.get("metric") in BRIGHTNESS and (result.get("brightness") or {}).get("basis") == "above_background"


def _images(count: int) -> str:
    return f"{count} image{'' if count == 1 else 's'}"


def brightness_sentences(result: dict[str, Any], *, said: bool = False) -> list[str]:
    """How the brightness of the images was made comparable, and what was not. ``said``: that the background was subtracted
    has been said before."""
    found = result.get("brightness")
    if not found:
        return []
    count, sentences = len(found["images"]), []
    if found["basis"] == "above_background":
        borrowed = sum(own["background_from"] == "unit" for own in found["images"].values())
        if borrowed or not said:
            sentences.append("The background of each image was subtracted" + (
                f"; in {_images(borrowed)}, in which none was found or nuclei and their surroundings leave less than 40% of the place free, that of the images of the same {words(result)[0]} that were taken alike" if borrowed else "") + ".")
        if crowded := len(found.get("crowded") or []):
            sentences.append(f"In {_images(crowded)} the nuclei and their surroundings leave less than 40% of the place free, and no image that was taken alike shows more: the background that was subtracted there can hold light of the cells.")
    else:
        sentences.append(f"The background was not subtracted from any image, because it is not known for {len(found['without_background'])} of the {count}.")
    if exposures := found["exposures"]:
        listed = _listed(f"{own['exposure_ms']:g} ms in {_images(len(own['field_ids']))}" for own in exposures)
        sentences.append(f"The {'' if found['exposure_ms'] is not None else 'recorded '}exposure was {listed}; " + (f"the brightness above the background was scaled to {found['exposure_ms']:g} ms." if found["exposure_ms"] is not None
                                                           else "this was not corrected for."))
    if stacks := found["stacks"]:
        above = found["basis"] == "above_background"
        sentences.append("The brightness of a stack is the " + ("sum of its planes" if above else "mean of its planes") + (" times their distance." if stacks["per_um"] else "."))
    if exported := len(found["exported"]):
        sentences.append(f"{exported} of the {_images(count)} {'is a picture' if exported == 1 else 'are pictures'} made for viewing (RGB or JPEG), in which the brightness may "
                         "have been changed, and differently from image to image.")
    return sentences


def _stain(result: dict[str, Any]) -> str:
    channel = result.get("channel") or {}
    return channel.get("stain") or channel.get("label") or "stain"


def over_cells(result: dict[str, Any]) -> bool:
    """Whether a stain was measured over the nucleus and the ring around it."""
    return (result.get("place") or {}).get("place") == "cell"


def place_sentences(result: dict[str, Any]) -> list[str]:
    """Where a stain was measured, unless it is inside the nucleus as everybody expects of it, and why there."""
    ring = f"a ring {stain_ring.GAP_UM:g} to {stain_ring.REACH_UM:g} µm around it"
    if result["metric"] == RING_RATIO:
        return [f"The ratio is the mean {_stain(result)} brightness in a nucleus over that in {ring}, both above the background of their image."]
    if not (found := result.get("place")):
        return []
    if found["found_from"] == "not_measured":
        return [f"{_stain(result)} was measured inside the nuclei; what is around them had not been measured in these images."]
    if found["place"] == "nucleus":
        return [f"The researcher chose to measure {_stain(result)} inside the nuclei."] if found["found_from"] == "researcher" else []
    why = {"researcher": "as the researcher chose", "name": "because this stain is known to be outside the nucleus"}.get(
        found["found_from"]) or f"because the nuclei that have it are {found['ratio']:.2g} times as bright as what is around them"
    return [f"{_stain(result)} was measured over each nucleus and {ring}, {why}."]


def place_methods(result: dict[str, Any]) -> list[str]:
    """How the place of a stain was decided, and what the ring is, in full."""
    found, ratio = result.get("place"), result["metric"] == RING_RATIO
    if not found and not ratio:
        return []
    lines = place_sentences(result)
    if found and found["found_from"] not in ("researcher", "not_measured"):
        lines.append(f"The place of a stain ({found['version']}) is decided once for all images together, from the nuclei that have it: those of which the inside or the ring is above the limit of "
                     f"positive nuclei, and at least the brightest tenth. " + (
                         f"In these {found['read']:,} of {found['nuclei']:,} nuclei with a ring the middle brightness inside is {found['ratio']:.2f} times that of the ring. " if found["ratio"] is not None else
                         "Their inside and their ring could not be compared. ")
                     + f"From {stain_place.NUCLEAR:g} times on a stain is in the nucleus; between {stain_place.OPEN[0]:g} and {stain_place.OPEN[1]:g} times a name that is known decides. The groups do not enter.")
    if ratio or over_cells(result):
        unsized = sum(field.get("calibration") is None for field in result["source_fields"])
        lines.append(f"The ring ({stain_ring.VERSION}) holds the pixels in no nucleus, more than {stain_ring.GAP_UM:g} and at most {stain_ring.REACH_UM:g} µm from the outline of its nucleus and nearer to it "
                     "than to every other." + (f" In {_images(unsized)} without a recorded pixel size the middle nucleus was taken to be {stain_ring.NUCLEUS_UM:g} µm wide." if unsized else "")
                     + (" A nucleus with no such pixel counts by itself." if not ratio else ""))
    if ratio:
        reasons = {"no_ring": "no ring", "not_above_background": "a nucleus or a ring that is not brighter than the background", "background_not_established": "no background in their image"}
        told = [f"{count:,} for {reasons[reason]}" for reason, count in Counter(row["reason"] for row in result["missingness"]).items() if reason in reasons]
        lines.append("The value of a group is the mean of the logarithms (log2) of its nuclei, which is read as a ratio." + (f" Nuclei without a ratio: {_listed(told)}." if told else ""))
    return lines


def _limits_named(result: dict[str, Any]) -> list[str]:
    """The experiment or animal of every limit, with what tells apart those of one name: the groups of animals with one number,
    and the settings with which the images were taken."""
    units = result["positive"]["units"]
    names, several = Counter((own["unit"], own.get("settings", 0)) for own in units), len({own.get("settings", 0) for own in units}) > 1
    return [own["unit"] + (f" ({', '.join(own['conditions'])})" if names[own["unit"], own.get("settings", 0)] > 1 else "") + (f", settings {own['settings'] + 1}" if several else "") for own in units]


def positive_sentences(result: dict[str, Any]) -> list[str]:
    """Which nuclei are positive: by which limits, and where these are from."""
    found = result.get("positive")
    if not found:
        return []
    from .figure_annotations import _grouped, _number

    one, several, _ = words(result)
    stain, units, called = _stain(result), found["units"], _limits_named(result)
    ways, sources = len({own.get("settings", 0) for own in units}), {own["found_from"] for own in units}
    how = (f"found for each {one} and each of the {ways} settings of the microscope that its images were taken with" if ways > 1 and sources != {"undivided"}
           else f"that the researcher set, for each {one} by how bright its nuclei are" if sources == {"undivided"} and not (found["one_limit"] and len(units) > 1)
           else f"the same for all {several}" if found["one_limit"] and len(units) > 1
           else f"found in each {one} between the two populations of its nuclei" if sources == {"own"}
           else f"found between the two populations that the nuclei of all {several} make together{', for each ' + one + ' by how strongly it was stained' if len({own['found'] for own in units}) > 1 else ''}"
           if sources == {"all_units"} else f"found for each {one}, the same for all its groups")
    limits = [_grouped(_number(own["limit"])) for own in units]
    values = (limits[0] if len(set(limits)) == 1 else _listed(f"{limit} in {name}" for limit, name in zip(limits, called, strict=True)) if ways == 1 or len(units) <= 4 else
              " to ".join(_grouped(_number(end(own["limit"] for own in units))) for end in (min, max)))
    what = ("cell", f"the mean {stain} brightness of its nucleus and the ring around it") if over_cells(result) else ("nucleus", f"its mean {stain} brightness")
    sentences = [f"A {what[0]} was positive when {what[1]} was above a limit {how} ({values}); {sum(own['nuclei'] for own in units):,} nuclei were judged."]
    where = {**({} if sources == {"all_units"} else {
                 "all_units": f"lies between the two populations that the nuclei of all {several}{' taken with the same settings' if ways > 1 else ''} make together"}),
             "undivided": "is the choice of the researcher"}
    for source, told in where.items():
        own = [name for name, unit in zip(called, units, strict=True) if not unit["divided"] and unit["found_from"] == source]
        if own and ways > 1:
            which = f"any of these {len(units)} limits" if len(own) == len(units) else f"{len(own)} of these {len(units)} limits"
            sentences.append(f"The nuclei do not divide into two populations for {which}; {'it' if len(own) == 1 else 'each of them'} {told}.")
        elif own:
            sentences.append(f"The nuclei of {f'every {one}' if len(own) == len(units) > 1 else _listed(own)} do not divide into two populations; the limit {told}.")
    controlled = [name for name, unit in zip(called, units, strict=True) if unit["found_from"] == "control"]
    if controlled:
        sentences.append(f"The limit {'' if len(controlled) == len(units) else f'of {_listed(controlled)} ' if ways == 1 or len(units) <= 4 else f'of {len(controlled)} of these {len(units)} '}is the upper end of the control without the first antibody.")
    for note in result["notes"]:
        inside = f"of {_listed(note['units'])} " if note["units"] else ""
        if note["code"] == "control_without_nuclei":
            sentences.append(f"The group {_listed(note['conditions'])}, named as the control without the first antibody, holds no nucleus with this stain and was not used.")
        elif note["code"] == "limit_unconfirmed" and found["version"] != VERSION and len(units) > 1:
            alone = sum(held == 1 for held in Counter(own["settings"] for own in units).values())
            sentences.append(f"{'None' if alone == len(units) else alone} of these {len(units)} limits {'is' if alone in (1, len(units)) else 'are'} {'confirmed by another' if alone == len(units) else 'confirmed by no other'} {one} that was taken with the same settings.")
        elif note["code"] == "limit_unconfirmed":
            sentences.append(f"No other {one} confirms {'the limit' if len(units) == 1 else 'any of the limits'}: " + (
                "there is none." if len(units) == 1 else "they were taken with different settings, so that their brightness cannot be compared."))
        elif note["code"] == "few_positive":
            sentences.append(f"Only {note['share']:.1%} of the nuclei {inside}were positive." if note["share"] else f"No nucleus {inside}was positive.")
    if found["shift"] and any(own["found_from"] != "undivided" for own in units):
        sentences.append(f"The researcher moved {'the limit' if len(units) == 1 else 'all limits together'}: {_written('times', 2 ** found['shift'])} times as far from the background as they were found.")
    return sentences


def _where_from(result: dict[str, Any]) -> str:
    """What the background of an image is, by the way in which its table was measured."""
    stain = (result.get("channel") or {}).get("channel_id")
    records: list[Any] = [(provenance_of(field, stain) or {}).get("background") for field in result["source_fields"] if field["field_id"] in result["brightness"]["images"]]
    if None in records:
        return "the median brightness of the place outside the cells that the researcher outlined"
    if any(record.get("background_source") == "automatic_candidate" for record in records):
        return "the median brightness of its automatic background candidate (cytellect-automatic-background 1.0.0)"
    known = next((record for record in records if record.get("background_source") == "automatic_level"), None)
    if known is None:
        return "not looked for when these images were measured"
    settings = known["constants"]
    return (f"the {settings['quantile_of_levels']:.0%} quantile of the medians of all blocks of {settings['block_px']} × {settings['block_px']} pixels of which at least half "
            f"lie more than {settings['perinuclear_margin_px']} pixels from every measured region and every nucleus ({known['algorithm']} {known['algorithm_version']})")


def brightness_methods(result: dict[str, Any]) -> list[str]:
    """How the brightness was made comparable, in full."""
    found = result.get("brightness")
    if not found:
        return []
    lines = [f"How the brightness is compared was decided for all images together ({found['version']}): above the background of every image, or as recorded, never a mixture. "
             f"The background of an image is {_where_from(result)}. " + (
                 "A sum over the pixels of a region loses it for every pixel." if result["metric"] == "integrated" else ""), *brightness_sentences(result)]
    if left := [SETTING_NAMES[own["item"]] for own in found["settings_left"]]:
        lines.append(f"Recorded settings that differ between the images and that nothing was corrected for: {_listed(left)}.")
    return [line.strip() for line in lines]


def positive_methods(result: dict[str, Any]) -> list[str]:
    """How the limits between positive and negative nuclei were found, in full."""
    found = result.get("positive")
    if not found:
        return []
    from .figure_annotations import _grouped, _number

    one, several, _ = words(result)
    alike, called = found["version"] != VERSION, _limits_named(result)
    scaled = ", after a factor for each of them that lays its nuclei on those of the others" if result["brightness"]["basis"] == "above_background" else ""
    lines = [f"Positive nuclei ({found['version']}): the brightness {'over every nucleus and its ring' if over_cells(result) else 'inside every nucleus'}, as it is compared, was looked at on a scale that is linear around the background and "
             f"logarithmic above it. {'Images that were taken with other settings were judged apart from each other, each time by the same rule. ' if alike else ''}The nuclei of all groups of one {one} were taken together. The limit is the middle of the widest gap between two populations. A gap holds at most "
             "half as many nuclei as the top of the smaller population, and this one counts as a population only when it is improbable as the end of the larger "
             f"one: below 1 in 10,000, or 1 in 1,000 where no nucleus lies between them over a fourfold distance. Where the nuclei of one {one} do not divide by themselves, the gap is looked for in the nuclei of all {several} together{scaled}; two populations that overlap count when the nuclei between them are at most 80% as dense as at the smaller top, their tops lie at least 2.5-fold apart, "
             f"and more than half of the {several} show both. One that does not show both itself keeps this limit only where half and twice the limit change its share by at most "
             "5 points. The groups do not enter the limit. Without two populations and without a control no share of positive nuclei is given until "
             "the researcher sets the limit.", *positive_sentences(result)]
    if found["shift"]:
        lines.append("Limits as found: " + ", ".join(f"{name} {_grouped(_number(own['found']))}" for name, own in zip(called, found["units"], strict=True)) + ".")
    counts = "; ".join(f"{name}: {own['positive']:,} of {own['nuclei']:,}" for name, own in zip(called, found["units"], strict=True)) if alike else ", ".join(
        f"{own['unit']} {own['positive']:,} of {own['nuclei']:,}" for own in found["units"])
    lines.append(f"Positive nuclei: {counts}. Every nucleus with its brightness is listed in the source tables.")
    return lines


# ---- What was not compared, and why ----

def _how_taken(result: dict[str, Any], codes: Iterable[str]) -> list[str]:
    """What the files record about groups that were taken differently, a clause for each fact."""
    clauses, size = [], "area" if result["metric"] in PER_IMAGE else "pixel size"
    for item in result["acquisition"].get("differences", []):
        if item["code"] in codes:
            who, whom, settings = _listed(item["conditions"]), _listed(item["others"]), "settings of the microscope"
            # Of independent experiments ``units`` are the values that differ from most; the figure draws these hollow (``_without``).
            inside = f"in {_listed(item['units'])} " if item["units"] and item["code"] != "settings_differ_in_part" else ""
            partly = f"{inside}not all images of {who} were taken with the same {settings} as those of {whom}"
            sized = f"{inside}not all images of {who} have the same {size} as those of {whom}"
            was = "was" if len(item["conditions"]) == 1 else "were"
            clause = {
                "threshold_types_differ": THRESHOLD,
                "storage_differs": f"the type of the numbers is not the same in all images of {who} and of {whom}, so that their values can lie on different scales",
                "nuclear_stains_differ": f"not all nuclei of {who} were stained with the same dye as those of {whom}, so that their brightness cannot be compared",
                "settings_differ": f"{partly}, so that a difference may come from the settings",
                "settings_differ_in_units": partly, "settings_differ_in_part": partly,
                "pixel_sizes_differ": f"{sized}, so that a difference may come from this",
                "pixel_sizes_differ_in_part": sized,
                "days_differ": f"{who} {was} imaged on other days than {whom}",
                "not_recorded": f"the image files of {who} record no {settings if item.get('of') == 'settings_differ' else 'pixel size'}, those of {whom} do"}[item["code"]]
            clauses += [clause] if clause not in clauses else []
    return clauses


def _on_average(result: dict[str, Any]) -> list[str]:
    """What differs on average between the settings of two groups, also where they are compared."""
    size = "with another area" if result["metric"] in PER_IMAGE else "with another pixel size"
    found = []
    for item in result["acquisition"].get("shifts", []):
        percent = f"{abs(item['percent']):.{0 if abs(item['percent']) >= 9.95 else 1}f}".removesuffix(".0") + "%"
        found.append(f"on average the exposure time of {item['condition']} was {percent} {'longer' if item['percent'] > 0 else 'shorter'} than that of {item['other']}" if item["of"] == "exposure_ms"
                     else f"on average {percent} of the images of {item['condition']} were taken {'with other settings of the microscope' if item['of'] == 'settings_differ' else size} than those of {item['other']}")
    return found


def _untested(result: dict[str, Any]) -> list[str]:
    """Why single differences have no P value, a clause for each reason but the settings; the groups with too few first."""
    one, several, _ = words(result)
    settings, reasons = result["method_settings"], defaultdict[str, list[str]](list)
    for row in settings["untested"]:
        reasons[row["reason"]].append(_pair(row))
    lacking = [f"{item['condition']} has {number_of(item['units'], result)}" for item in settings["left_out"]]
    return [*([f"{_listed(lacking)}, and a P value needs {result['spec']['p_from']}"] if lacking else []),
            *([f"too few {several} hold both groups ({_listed(reasons['units_needed'])})"] if reasons["units_needed"] else []),
            *([f"the values, or the changes, are the same in every {one} ({_listed(reasons['no_variation'])})"] if reasons["no_variation"] else [])]


def why_untested(result: dict[str, Any]) -> str:
    """Why nothing has a P value: every reason that there is."""
    one, several, _ = words(result)
    reason, codes = result["p_value"]["reason"], {note["code"]: note for note in result["notes"]}
    simple = {"one_group": "there is one group", "none_chosen": "no groups were chosen to be compared"}
    if reason in simple:
        return simple[reason]
    single = [f"no group holds more than one {one}"] if "one_unit" in codes else _untested(result)
    flat = codes.get("no_variation", {}).get("conditions")
    return "; and ".join([*single, *_how_taken(result, APART)]) or APART.get(reason) or (
        f"the values{f' of {_listed(flat)}' if flat else ', or the changes,'} are the same in every {one}" if reason == "no_variation"
        else f"fewer than {result['spec']['p_from']} {several} hold all groups")


def _pale(result: dict[str, Any]) -> list[str]:
    """The experiments that are drawn and that no comparison rests on, and why."""
    from .publication_figure import natural_order

    one, several, _ = words(result)
    held, against = defaultdict[Any, set[str]](set), defaultdict[str, set[str]](set)
    for row in result["unit_summary"]:
        held[row["pair"]].add(row["condition"])
    whole: list[str] = (result["omnibus"] or {}).get("conditions", [])
    sizes = Counter(row["condition"] for row in result["unit_summary"])
    if result["method_settings"]["omnibus_untested"] in ("units_needed", "no_variation"):
        # The values are those that this test would rest on, so that asking for P values from two moves no line.
        whole = next((own for enough in (3, 2) if len(own := [group for group, count in sizes.items() if count >= enough]) > 2), [])
    for groups in [whole, *((row["group_a"], row["group_b"]) for row in result["changes"] if row["change"])]:
        for group in groups:
            against[group].update({*groups} - {group})
    apart = f"no group that they are compared with has a value in the same {one}"
    together = f"{'the' if result['omnibus'] else 'a'} test of all groups uses only the {several} that hold all of them"
    drawn: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for row in result["unit_summary"]:
        if not row["compared"]:
            group, beside = row["condition"], held[row["pair"]] if row["pair"] else set()
            thirds = [third for change in result["changes"] if group in (change["group_a"], change["group_b"]) for third in change["through"] if third not in beside]
            # A value beside one of the other group can lack the third one through which too few of such pairs are compared.
            reason = apart if not beside & against[group] else together if group in whole or not thirds else f"they are compared through {thirds[0]}, which has no value in the same {one}"
            drawn[reason][group].append(row["experimental_unit"])
    return [f"Drawn pale and not compared, because {reason}: " + "; ".join(f"{_listed(natural_order(units))} ({group})" for group in result["spec"]["conditions"]
                                                                          if (units := own.get(group))) for reason, own in sorted(drawn.items(), key=lambda item: (item[0] != apart, item[0] != together, item[0]))]


# ---- The tests ----

def _by_counting(row: dict[str, Any]) -> bool:
    """Whether the P value is that of chance in counting the cells, because the test gives a smaller one."""
    return row["method_settings"].get("chance_in_counting") == "gives the P value"


def _named(result: dict[str, Any], row: dict[str, Any], test: str) -> str:
    """What gave a P value, in the words of the legend."""
    return PLAIN_COUNTING if _by_counting(row) else TESTS[test].format(units=words(result)[1])


def _tests(result: dict[str, Any], *, calculated: bool = False) -> list[str]:
    """The names of the tests and the scale; with their differences, where there are several. ``calculated``: for Methods, with the
    exact names, and also the test whose P value is not given, because that of chance in counting the cells is larger."""
    told: dict[str, list[str]] = defaultdict(list)
    for row in result["comparisons"] or [{**result["omnibus"], "test": result["spec"]["omnibus"], "group_a": "", "group_b": ""}]:
        both = calculated and _by_counting(row)
        told[(TESTS[row["test"]].format(units=words(result)[1]) if both else _named(result, row, row["test"]))
             + ("" if row["test"] in ("mann-whitney-u", "kruskal-wallis", "friedman") or _by_counting(row) and not both else f" on {(SCALES if calculated else PLAIN_SCALES)[row['method_settings']['scale']]}")
             + (f", but with the P value of {COUNTING}, which is larger" if both else "")].append(_pair(row))
    return [*told] if len(told) == 1 else [f"{name} ({_listed(own)})" for name, own in told.items()]


def _behind(result: dict[str, Any], row: dict[str, Any]) -> str:
    """The experiments that a difference rests on, where these are not all of both groups."""
    if row["through"]:
        return f"compared through {_listed(row['through'])}, because too few {words(result)[1]} hold both"
    counts = {own["condition"]: own["experimental_units"] for own in result["counts"]}
    if (counts[row["group_a"]], counts[row["group_b"]]) == (row["n_a"], row["n_b"]):
        return ""
    return f"n = {number_of(row['n_a'], result)} that hold both" if row["test"] in WITHIN else f"n = {row['n_a']} and {row['n_b']}"


def _lowest(row: dict[str, Any]) -> float:
    """The smallest P value that a test of ranks gives with so many experiments, whatever their values are; 0 for other tests."""
    ways = {"wilcoxon": 2 ** row["n_a"], "mann-whitney-u": math.comb(row["n_a"] + row["n_b"], row["n_a"])}.get(row["test"])
    return 2 / ways if ways else 0.0


def _limits(result: dict[str, Any]) -> list[str]:
    """What a test of ranks can say at best where this is never P < 0.05."""
    found: dict[tuple[str, float], list[str]] = defaultdict(list)
    for row in (row for row in result["comparisons"] if _lowest(row) >= .05):
        n = f"{row['n_a']} experiments" if row["test"] in WITHIN else f"{row['n_a']} and {row['n_b']} experiments"
        found[n.replace("experiments", words(result)[1]), _lowest(row)].append(_pair(row))
    return [f"With {n} a test of ranks never gives a P value below {lowest:.3g}" + (f" ({_listed(pairs)})" if len(pairs) < len(result["comparisons"]) else "")
            for (n, lowest), pairs in found.items()]


def _overall(result: dict[str, Any]) -> list[str]:
    if not (omnibus := result["omnibus"]):
        return []
    groups, told = omnibus["conditions"], f" ({_named(result, omnibus, result['spec']['omnibus'])})"
    return [f"{'All groups' if len(groups) == len(result['spec']['conditions']) else _listed(groups)} together: {p_text(omnibus['p_value'])}{told}"]


def _turns(result: dict[str, Any], scales: dict[str, str] = PLAIN_SCALES) -> list[str]:
    # Either already the plain means of the values compared do so, or those of other experiments do it.
    return [f"In the figure the means of {row['group_a']} and {row['group_b']} stand the other way round, because "
            + (f"the difference is calculated from {scales[row['method_settings']['scale']]}, and the lines are plain means" if not row["through"] and _against(row, row["mean_a"], row["mean_b"])
               else f"the two also have values in different {words(result)[1]}")
            for row in result["comparisons"] if _turned(result, row)]


def test_annotations(result: dict[str, Any], order: list[str], mode: str):
    """What stands above the groups, and the sentences of the legend about the tests."""
    from .figure_annotations import Annotations, Bracket

    notes, rows, adjusted = Annotations(), result["comparisons"], len(result["comparisons"]) > 1
    for row in rows if result["p_value"]["shown"] else [row for row in result["changes"] if row["change"]]:
        sentence, short = _size(result, row), _size(result, row, figure=True)
        if "p_value" in row:
            p = row["p_holm"] if adjusted else row["p_value"]
            lines = [(p_stars(p) if mode == "stars" else p_text(p)) or ""]
            if len(rows) == 1 and mode != "stars":
                lines.insert(0, short)
            elif _turned(result, row):
                # The two lines stand the other way round: the P value never stands there without the size.
                lines = [f"{short.split(' (95%')[0]}, {lines[0]}"]
            sentence = "; ".join(filter(None, (sentence, p_text(p), _behind(result, row))))
        else:
            lines = [short]
        notes.brackets.append(Bracket(row["group_b"], row["group_a"], lines, f"{_pair(row)}: {sentence}"))
        notes.legend.append(notes.brackets[-1].legend)
    if not result["p_value"]["shown"]:
        notes.legend += [f"No P value is given because {why_untested(result)}", *_pale(result)]
    else:
        notes.legend.append(f"Test{'s' if len(tests := _tests(result)) > 1 else ''}: {'; '.join(tests)}"
                            + ("; P values adjusted for the number of comparisons (Holm), confidence intervals not adjusted" if adjusted else ""))
        notes.legend += [*_limits(result), *_overall(result), *_turns(result), *(f"Without a P value, because {clause}" for clause in (*_untested(result), *_how_taken(result, APART))), *_pale(result)]
        if mode == "stars":
            notes.legend.append("* P < 0.05, ** P < 0.01, *** P < 0.001; n.s., P ≥ 0.05")
    # Four or more differences are listed in the legend and the table.
    notes.brackets = [bracket for bracket in notes.brackets if {bracket.left, bracket.right} <= set(order)] if len(notes.brackets) <= 3 else []
    return notes


# ---- What the figure does not show, and how it came about ----

def left_out(result: dict[str, Any], nouns: str) -> list[str]:
    """What the figure does not show, beside missing values and images that the researcher left out."""
    one, found = words(result)[0], []
    if cut := result["selection"].get("cut_by_image_edge", 0):
        found.append(f"{cut:,} {nouns} cut by the edge of an image")
    if unknown := sum(row["status"] == "experiment_unknown" for row in result["source_field_ledger"]):
        found.append(f"{unknown} image{'' if unknown == 1 else 's'} whose {one} is not known")
    if empty := [row for row in result["unit_ledger"] if row["status"] == "no_values"]:
        found.append(f"{number_of(len(empty), result)} without any value: " + _listed(f"{row['experimental_unit']} ({row['condition']})" for row in empty))
    return found


def _count(number: int, one: str, several: str) -> str:
    return f"{NUMBERS[number] if number < len(NUMBERS) else f'{number:,}'} {one if number == 1 else several}"


def by_hand(result: dict[str, Any], *, always: bool = False) -> list[str]:
    """What the researcher left out and corrected, from the saved record; ``always``: also that there was nothing, where that is known."""
    if not (record := result.get("record")):
        return []
    one, several, _ = words(result)
    known = [own for own in record["left_out"] if own["unit"] is not None]
    whole, part = ([own for own in known if bool(own["kept"]) == kept] for kept in (False, True))
    names = [f"{own['unit']}, {own['images']} image{'' if own['images'] == 1 else 's'}" for own in whole]
    told = [f"{_count(len(whole), one, several)} ({'; '.join(names)}) {'was' if len(whole) == 1 else 'were'} left out by the researcher"] if whole else []
    for places in ([(own["unit"], own["images"]) for own in part], [(own["condition"], own["images"]) for own in record["left_out"] if own["unit"] is None and own.get("condition")]):
        if images := sum(count for _, count in places):
            told.append(f"{_count(images, 'image', 'images')} of {_listed(name for name, _ in places)} {'was' if images == 1 else 'were'} left out by the researcher")
    if images := sum(own["images"] for own in record["left_out"] if own["unit"] is None and not own.get("condition")):
        told.append(f"{_count(images, 'further image' if told else 'image', 'further images' if told else 'images')} {'was' if images == 1 else 'were'} left out by the researcher")
    # That there was nothing is said only where it is known, and in Methods.
    if not told and always and record.get("left_out_complete"):
        told.append("no image was left out by the researcher")
    if record["corrected"]:
        told.append(f"outlines were corrected by hand in {record['corrected']} of {record['images']} images")
    elif record["corrected"] == 0 and always:
        told.append("no outline was corrected by hand")
    return [_capital("; ".join(told))] if told and (always or record["left_out"] or record["corrected"]) else []


def _without(result: dict[str, Any]) -> list[str]:
    """The values that are drawn hollow, and what the differences would be without them."""
    if not (without := result.get("without_other_settings")):
        return []
    moved = [f"{_size(result, {'change': {**row['change'], 'low': None}})} ({_pair(row)})" for row in without["changes"] if row["change"]]
    return [f"The values of {_listed(without['units'])} are drawn hollow" + (
        f"; without them the difference{'s' if len(moved) > 1 else ''} would be {_listed(moved)}" if moved else "")]


def acquisition_sentences(result: dict[str, Any]) -> list[str]:
    """How the images shown were taken, beside the reasons why something has no P value, and what the researcher left out."""
    codes = ("settings_differ_in_units", "settings_differ_in_part", "pixel_sizes_differ_in_part", "days_differ", "not_recorded")
    # Where nothing is tested for another reason, no sentence about the tests has said that groups were taken differently.
    unsaid = tuple(APART) if result["p_value"]["reason"] in ("one_group", "one_unit", "none_chosen") else ()
    sentences = [f"{_capital(clause)}." for clause in (*_how_taken(result, (*unsaid, *codes)), *_on_average(result), *_without(result))]
    saturated, images = result["selection"].get("saturated_observations", 0), result["selection"].get("saturated_fields", 0)
    apart, within = result["acquisition"].get("without_mean"), words(result)[1]
    for name, why in (("types_differ_between_units", "The type of the numbers is not the same in all images of {}"),
                      ("nuclear_stains_differ_between_units", "The nuclei were not stained with the same dye in all images of {}, and dyes differ in brightness")):
        if apart and name in result["acquisition"]:
            sentences.append(why.format(_listed(apart)) + f", so that no mean is drawn for {'it' if len(apart) == 1 else 'them'}"
                             + (f"; the groups are compared within the {within}." if result["acquisition"][name] else "."))
    if result["acquisition"].get("scales_may_differ"):
        sentences.append(SCALES_MAY_DIFFER)
    # Of results that were saved before this was counted for every group (saturation.methods_lines).
    if saturated and "saturation" not in result["selection"]:
        sentences.append(f"In {saturated:,} of the cells shown ({images} image{'' if images == 1 else 's'}) some pixels had reached the upper limit of the camera or the file.")
    return sentences + [f"{sentence}." for sentence in by_hand(result)]


def _detected(result: dict[str, Any]) -> str:
    """How the nuclei were found, in a sentence for a paper; empty where another way than StarDist found the regions."""
    if not (own := (result.get("record") or {}).get("detector")):
        return ""
    version = f"version {_listed(own['versions'])} for Fiji, " if own["versions"] else ""
    sized = f", on copies reduced so that a nucleus is about {own['diameter_px']} pixels wide" if own["diameter_px"] else ""
    return f"Nuclei were outlined with StarDist ({version}model “{own['model']}”) in the {own['stain']} channel{sized}; all values were measured in the original pixels."


def methods(result: dict[str, Any], sources: list[str]) -> str:
    """The Methods document: first the sentences for a paper, then the protocol. ``sources`` are the sentences about what was
    measured and how, shared with earlier versions."""
    from .figure_annotations import _number

    spec, one, rows, omnibus = result["spec"], words(result)[0], result["comparisons"], result["omnibus"]
    n = _listed(f"{row['experimental_units']} for {row['condition']}" for row in numbers(result))
    paper = [_detected(result), *(f"{sentence}." for sentence in by_hand(result, always=True)),
             f"For each {one} and group one value was calculated from all its cells together: {unit_value_words(result, 'cells')}. n is the number of "
             f"{'independent experiments' if spec['unit'] == 'run' else 'animals'} ({n}); cells and images were not treated as independent replicates."]
    if result["p_value"]["shown"]:
        paper.append(f"The groups were compared {_way(result)} ({'; '.join(_tests(result, calculated=True))})"
                     + ("; P values were adjusted for the number of comparisons (Holm), confidence intervals were not." if len(rows) > 1 else "."))
        if rows and omnibus:
            groups = "All groups" if len(omnibus["conditions"]) == len(spec["conditions"]) else _listed(omnibus["conditions"])
            paper.append(f"{groups} together were compared by the {TESTS[spec['omnibus']].format(units=words(result)[1])}"
                         + (f", and the P value is that of {COUNTING}, which is larger." if _by_counting(omnibus) else "."))
        if any("chance_in_counting" in row["method_settings"] for row in (*rows, omnibus or rows[0])):
            paper.append("No P value is smaller, and no confidence interval narrower, than chance in counting so many cells allows.")
        paper += [f"{sentence}." for sentence in _limits(result)]
    else:
        paper.append(f"No hypothesis test was calculated because {why_untested(result)}.")
    lines = ["# Methods", "", " ".join(filter(None, paper)), "", "## Protocol", "", "This part records the calculation; the sentences above are for the paper.",
             f"Source revision: {result['revision_id']}; fingerprint: {result['source_fingerprint']}.",
             f"Comparison {result['region_comparison_version']}; inference core: {result['inference_version']}; template: cytellect-common-statistics-methods 1.0.0.",
             "Groups: " + ", ".join(f"{row['condition']} ({number_of(row['experimental_units'], result)}, {row['selected_fields']} image{'' if row['selected_fields'] == 1 else 's'}, {row['observations']:,} observation{'' if row['observations'] == 1 else 's'})"
                                    for row in numbers(result)) + ".", *sources]
    if missing := left_out(result, "cells"):
        lines.append(f"Not used: {'; '.join(missing)}." + (" The size and the total brightness of a cell cut by the edge would be too small."
                                                            if result["selection"].get("cut_by_image_edge") else ""))
    lines += [sentence for sentence in acquisition_sentences(result) if sentence.rstrip(".") not in by_hand(result)]
    lines += [f"{sentence}." for sentence in (*_turns(result, SCALES), *_pale(result))]
    if not result["p_value"]["shown"]:
        return "\n\n".join([*lines, *(f"{_pair(row)}: {_size(result, row)}." for row in result["changes"] if row["change"])]) + "\n"
    lines.append(_how(result))
    if omnibus:
        settings = omnibus["method_settings"]
        freedom = settings.get("degrees_of_freedom_denominator")
        lines.append(f"{_overall(result)[0].split(':')[0]}: {omnibus['method']}, statistic {_number(omnibus['statistic'])}"
                     + (f" ({settings['degrees_of_freedom_numerator']:.3g} and {freedom:.3g} degrees of freedom)" if freedom is not None else "")
                     + f", n = {_listed(map(str, omnibus['group_sizes']))}, {p_text(omnibus['p_value'])}.")
    for row in rows:
        lines.append(f"{_pair(row)}: {row['method']}, statistic {_number(row['statistic'])}"
                     + (f" ({row['degrees_of_freedom']:.3g} degrees of freedom)" if row.get("degrees_of_freedom") else "")
                     + f", {_behind(result, row) or 'n = ' + str(row['n_a']) + ' and ' + str(row['n_b'])}; {_size(result, row)}; {p_text(row['p_value'])}"
                     + (f", adjusted for {len(rows)} comparisons (Holm) {p_text(row['p_holm'])}" if len(rows) > 1 else "") + ".")
    lines += [f"Without a P value, because {clause}." for clause in (*_untested(result), *_how_taken(result, APART))]
    lines.append("Settings of the test: " + json.dumps((rows or [omnibus])[0]["method_settings"], ensure_ascii=False, sort_keys=True) + ".")
    return "\n\n".join(lines) + "\n"


def _way(result: dict[str, Any]) -> str:
    """Within the experiments, as independent, or both, in front of the names of the tests."""
    ways = {row["test"] in WITHIN for row in result["comparisons"]} or {result["spec"]["omnibus"] in WITHIN}
    return "as independent" if ways == {False} else f"within the {words(result)[1]}" + ("" if ways == {True} else ", or as independent where too few hold both")


def _how(result: dict[str, Any]) -> str:
    """What the sizes and intervals are, and what chose the test."""
    spec, several, rows = result["spec"], words(result)[1], result["comparisons"]
    # A ratio, or beside a group near zero the plain difference: how a percentage came about.
    said = {(row["change"]["kind"], row["method_settings"]["scale"] == "log" or metric_scale(result["metric"]) == "log2") for row in rows}
    return " ".join(filter(None, (
        f"Within the {several}, a difference is the mean over those that hold both groups." if any(row["test"] in ("paired-t", "wilcoxon") for row in rows) else "",
        "Percentages are ratios of geometric means." if ("percent", True) in said else "",
        "Beside a group near zero a percentage is the plain difference in percent of the other group." if ("percent", False) in said else "",
        "Percentage points are carried back from the scale of the test at the mean of the second group." if any(kind == "points" for kind, _ in said) else "",
        f"P values were asked for from two {several} per group; with two, only very large differences are found." if spec["p_from"] == 2
        and any(min(row["n_a"], row["n_b"]) == 2 for row in rows) else "",
        f"The test follows from whether the {several} hold several of the groups; no P value chose it." if spec["method"] == "automatic"
        else "The researcher chose tests of ranks.")))
