"""The words of region comparison 3.0.0 on its figure, in its legend and in Methods (presentation only).

Every number comes from the saved result: ``means`` and ``counts`` are what the figure draws, ``comparisons`` and
``changes`` the differences, each with the means of both groups over the values that it compares. Where some experiments
lack a group these are not the means drawn, and the text says so. It says what was done, never what should have been.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterable
from typing import Any

from .figure_style import p_stars, p_text, signed
from .group_comparison_contracts import metric_scale

# One independent unit, several, and the heading of the colours that tell them apart.
WORDS = {"run": ("experiment", "experiments", "Experiment"), "animal": ("animal", "animals", "Animal")}
TESTS = {
    "welch-t": "Welch's t test", "paired-t": "paired t test", "mann-whitney-u": "Mann–Whitney U test", "wilcoxon": "Wilcoxon signed-rank test",
    "anova-t": "one-way analysis of variance with t tests on its residual",
    "block-anova-t": "analysis of variance with the {units} as blocks (randomised block design) and t tests on its residual",
    "anova": "one-way analysis of variance", "block-anova": "analysis of variance with the {units} as blocks", "welch-anova": "Welch's analysis of variance",
    "kruskal-wallis": "Kruskal–Wallis test", "friedman": "Friedman test"}
VALUES = {
    "nucleus_count": "the mean number of nuclei per image", "nucleus_density_per_mm2": "all its nuclei divided by the whole area imaged",
    "positive_count": "the mean number of positive nuclei per image", "positive_fraction": "all its positive nuclei divided by all its nuclei that could be judged"}
PER_IMAGE = ("nucleus_count", "positive_count")
# Saved unit labels that say nothing beside a difference.
UNITLESS = frozenset({"", "dimensionless", "count", "log2 ratio", "fraction of evaluable nuclei"})
# How the groups were taken: the reasons for which a difference has no P value.
MOSTLY = ("storage_differs", "settings_differ", "pixel_sizes_differ")
# The tests within experiments (or animals), by their saved names.
WITHIN = frozenset({"paired-t", "wilcoxon", "block-anova-t", "block-anova", "friedman"})
MOST_NAMES = 8
BRIGHTNESS = {"mean": "mean", "median": "median", "integrated": "sum"}
SETTING_NAMES = {
    "exposure_ms": "exposure", "gain": "gain", "digital_gain": "digital gain", "binning": "binning", "detector": "detector",
    "light_power": "power of the light", "pinhole_um": "pinhole", "scanned": "kind of microscope", "objective_na": "objective NA",
    "objective_magnification": "objective magnification", "storage": "number of bits", "exported": "whether the image was made for viewing",
    "stack": "whether a stack was taken", "planes": "number of planes", "step_um": "distance of the planes", "depth_um": "depth of the stack"}


def over_units(result: dict[str, Any]) -> bool:
    """A comparison whose value per experiment is that of all its cells (3.0.0)."""
    return result.get("region_comparison_version") == "3.0.0"


def words(result: dict[str, Any]) -> tuple[str, str, str]:
    return WORDS[result["spec"]["unit"]]


def number_of(count: int, result: dict[str, Any]) -> str:
    return f"{count} {words(result)[0 if count == 1 else 1]}"


def numbers(result: dict[str, Any]) -> list[dict[str, Any]]:
    """What the mean of every group is made of: n, and the images and observations behind these experiments or animals."""
    found = []
    for row in result["counts"]:
        own = [unit for unit in result["unit_summary"] if unit["condition"] == row["condition"] and unit["compared"]]
        found.append({**row, "selected_fields": sum(unit["images"] for unit in own), "observations": sum(unit["observations"] for unit in own)})
    return found


def unit_value_words(result: dict[str, Any], nouns: str) -> str:
    return VALUES.get(result["metric"], f"the mean of all its {nouns}")


def _test_name(name: str, result: dict[str, Any]) -> str:
    return TESTS[name].format(units=words(result)[1])


def _listed(names: Iterable[str], word: str = "and") -> str:
    names = list(names)
    if len(names) > MOST_NAMES:
        names = [*names[:MOST_NAMES - 1], f"{len(names) - MOST_NAMES + 1} others"]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {word} {names[-1]}"


def _reasons(clauses: list[str]) -> str:
    """Several clauses, which hold lists themselves."""
    if len(clauses) > MOST_NAMES:
        clauses = [*clauses[:MOST_NAMES - 1], f"{len(clauses) - MOST_NAMES + 1} more of these reasons hold"]
    return "; and ".join(filter(None, ("; ".join(clauses[:-1]), clauses[-1])))


def _sentence(clause: str) -> str:
    """A clause as a sentence of its own; the name of a group keeps its letters."""
    return clause[0].upper() + clause[1:] if clause.startswith(("the ", "in ", "fewer ")) else clause


# ---- Differences ----

def _amount(value: float) -> str:
    from .figure_annotations import _grouped, _signed_number

    return _grouped(_signed_number(value))


def _percent(value: float) -> str:
    return "0%" if abs(value) < .05 else signed(value, 0 if abs(value) >= 9.95 else 1) + "%"


def _times(value: float) -> str:
    """A ratio with two digits, or all in front of the point."""
    from .figure_annotations import _grouped, _number

    return _grouped(_number(value))


def _scaled(result: dict[str, Any], row: dict[str, Any], value: float) -> str:
    """A difference in percent of the second group's mean where the values are amounts, in percentage points for a
    proportion, else in the unit of the values (without the unit)."""
    if row["percent_change"] is not None:
        return _percent(100 * value / row["mean_b"])
    return _amount(value * (100 if metric_scale(result["metric"]) == "fraction" else 1))


def _unit(result: dict[str, Any], row: dict[str, Any]) -> tuple[str, str]:
    """What stands behind a difference on the figure, and in a sentence."""
    scale, unit = metric_scale(result["metric"]), result.get("unit") or ""
    return (("", "") if row["percent_change"] is not None else (" pp", " percentage points") if scale == "fraction"
            else (" log2", " log2 units") if scale == "log2" else ("", "" if unit in UNITLESS else f" {unit}"))


def _ratio(result: dict[str, Any], values: Iterable[float]) -> list[str]:
    """Differences of logarithms as what they are: ratios. Empty for other measures."""
    return [_times(2 ** value) for value in values] if metric_scale(result["metric"]) == "log2" else []


def _as_drawn(result: dict[str, Any], row: dict[str, Any]) -> tuple[bool, bool, bool]:
    """Whether the figure shows the second mean of a difference, whether it shows the difference, and whether its two lines
    stand the other way round: a group can have further experiments, which another difference compares."""
    drawn = {own["condition"]: own["mean"] for own in result["means"]}
    first, second = drawn[row["group_a"]], drawn[row["group_b"]]
    rounding, value = 1e-9 * max(map(abs, (first, second, row["mean_a"], row["mean_b"]))), row["mean_a"] - row["mean_b"]
    same = abs(first - second - value) <= rounding
    return abs(second - row["mean_b"]) <= rounding, same, not same and (first - second) * value < 0


def _base(result: dict[str, Any], row: dict[str, Any]) -> str:
    """The mean that a percentage is of."""
    return f"the mean of {row['group_b']}" + ("" if _as_drawn(result, row)[0] else f" in the {words(result)[1]} compared")


def change(result: dict[str, Any], row: dict[str, Any], *, written: bool = False, base: bool = True) -> str:
    """What changes from the second group to the first, over the values that are compared; ``written``: in a sentence, with the
    mean that a percentage is of where the figure shows another one (``base``)."""
    value = row["mean_a"] - row["mean_b"]
    ratio = _ratio(result, [value]) if written else []
    return (_scaled(result, row, value) + _unit(result, row)[written] + (f", a ratio of {ratio[0]}" if ratio else "")
            + (f" of {_base(result, row)}" if written and base and row["percent_change"] is not None and not _as_drawn(result, row)[0] else ""))


def described(result: dict[str, Any], row: dict[str, Any]) -> str:
    """A difference in a sentence, named for what it is: that of the means in the figure, or that within the experiments."""
    return f"difference {'of the means' if _as_drawn(result, row)[1] else f'within the {words(result)[1]}'} {change(result, row, written=True)}"


def effect(result: dict[str, Any], row: dict[str, Any]) -> tuple[str, str]:
    """The difference of a tested pair, on the figure and in the legend: with its interval, or, for a test of ranks, as the
    difference of the means."""
    if row.get("estimate") is None:
        return change(result, row), described(result, row)
    values = [row[key] for key in ("estimate", "ci_low", "ci_high")]
    middle, low, high = (_scaled(result, row, value) for value in values)
    short, unit = _unit(result, row)
    if row["percent_change"] is not None:
        return f"{middle} (95% CI {low} to {high})", f"difference of {middle} (95% CI {low} to {high}, both relative to {_base(result, row)})"
    ratio = _ratio(result, values)
    return (f"Δ = {middle}{short} (95% CI {low} to {high})",
            f"difference of {middle}{unit} (95% CI {low} to {high})" + (f", a ratio of {ratio[0]} (95% CI {ratio[1]} to {ratio[2]})" if ratio else ""))


def _direction(row: dict[str, Any]) -> int:
    """1 where the first group is higher, −1 where it is lower, 0 where the ranks and the means disagree."""
    value = row["estimate"] if row.get("estimate") is not None else row["mean_a"] - row["mean_b"]
    sign = (value > 0) - (value < 0)
    if row.get("estimate") is not None:
        return sign
    ranks = (row.get("effect") or 0) - (.5 if "superiority" in (row.get("effect_name") or "") else 0)
    return sign if ranks * sign > 0 else 0


def headline(result: dict[str, Any], title: str) -> str | None:
    """The first sentence of the legend for two compared groups; None where the figure just shows its groups."""
    if len(result["spec"]["conditions"]) != 2 or len(result["comparisons"]) != 1:
        return None
    row = result["comparisons"][0]
    a, b, ranks = row["group_a"], row["group_b"], row.get("estimate") is None
    if not (row["p_value"] < .05 if ranks else row["ci_low"] > 0 or row["ci_high"] < 0):
        return f"{title} did not differ clearly between {a} and {b}"
    if not (direction := _direction(row)):
        return f"{title} differed between {a} and {b}"
    higher, size = "higher" if direction > 0 else "lower", ""
    if not ranks:
        logarithms = metric_scale(result["metric"]) == "log2"
        ratio = 2 ** row["estimate"] if logarithms else row["mean_a"] / row["mean_b"] if row["percent_change"] is not None else None
        if ratio is not None and ratio >= 2:
            return f"{title} was about {_times(ratio)} times as large with {a} as with {b}"
        size = f"about {(change(result, row, written=True) if ratio is None else _percent(100 * (ratio - 1))).lstrip('+−')} "
    return f"{title} was {size}{higher} with {a} than with {b}"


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
                f"; in {_images(borrowed)}, in which none was found, that of the images of the same {words(result)[0]} that were taken alike" if borrowed else "") + ".")
    else:
        sentences.append(f"The background was not subtracted from any image, because it is not known for {len(found['without_background'])} of the {count}.")
    if exposures := found["exposures"]:
        listed = _listed(f"{own['exposure_ms']:g} ms in {_images(len(own['field_ids']))}" for own in exposures)
        sentences.append(f"The exposure was {listed}; " + (f"the brightness above the background was scaled to {found['exposure_ms']:g} ms." if found["exposure_ms"] is not None
                                                           else "this was not corrected for."))
    if stacks := found["stacks"]:
        above = found["basis"] == "above_background"
        sentences.append("The brightness of a stack is the " + ("sum of its planes" if above else "mean of its planes") + (" times their distance." if stacks["per_um"] else "."))
    if exported := len(found["exported"]):
        sentences.append(f"{exported} of the {_images(count)} {'is a picture' if exported == 1 else 'are pictures'} made for viewing (RGB or JPEG), in which the brightness may "
                         "have been changed, and differently from image to image.")
    return sentences


def positive_sentences(result: dict[str, Any]) -> list[str]:
    """Which nuclei are positive: by which limits, and where these are from."""
    found = result.get("positive")
    if not found:
        return []
    from .figure_annotations import _grouped, _number

    one, several, _ = words(result)
    channel = result.get("channel") or {}
    stain, units = channel.get("stain") or channel.get("label") or "stain", found["units"]
    names = Counter(own["unit"] for own in units)
    called = [own["unit"] if names[own["unit"]] == 1 else f"{own['unit']} ({', '.join(own['conditions'])})" for own in units]
    how = (f"the same for all {several}" if found["one_limit"] and len(units) > 1 else f"found in each {one} between the two populations of its nuclei"
           if all(own["found_from"] == "own" for own in units) else f"found for each {one}, the same for all its groups")
    limits = [_grouped(_number(own["limit"])) for own in units]
    values = limits[0] if len(set(limits)) == 1 else _listed(f"{limit} in {name}" for limit, name in zip(limits, called, strict=True))
    sentences = [f"A nucleus was positive when its mean {stain} brightness was above a limit {how} ({values}); {sum(own['nuclei'] for own in units):,} nuclei were judged."]
    where = {"other_units": f"is that of the other {several}", "control": "is the upper end of the control without the first antibody",
             "negatives": "is the upper end of their negative nuclei"}
    for source, told in where.items():
        if own := [name for name, unit in zip(called, units, strict=True) if not unit["divided"] and unit["found_from"] == source]:
            sentences.append(f"The nuclei of {f'every {one}' if len(own) == len(units) > 1 else _listed(own)} do not divide into two populations; the limit {told}.")
    if found["shift"]:
        sentences.append(f"The researcher moved {'the limit' if len(units) == 1 else 'all limits together'}: {_times(2 ** found['shift'])} times as far from the background as they were found.")
    return sentences


def _where_from(result: dict[str, Any]) -> str:
    """What the background of an image is, by the way in which its table was measured."""
    stain = (result.get("channel") or {}).get("channel_id")
    records = [item.get("background") for field in result["source_fields"] if field["field_id"] in result["brightness"]["images"]
               for item in field["channel_provenance"] if item["channel"]["channel_id"] == stain]
    if any(record is None for record in records):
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
    lines = [f"Positive nuclei ({found['version']}): the brightness inside every nucleus, as it is compared, was looked at on a scale that is linear around the background and "
             f"logarithmic above it. The nuclei of all groups of one {one} were taken together. The limit is the middle of the widest gap between two populations. A gap holds at most "
             "half as many nuclei as the top of the smaller population, and this one counts as a population only when it is improbable (below 1 in 10,000) as the end of the larger "
             f"one. Where the nuclei do not divide, the limit is that of the other {several}, or the upper end of the negative nuclei (99 in 100 of them lie below it). "
             "Neither the groups nor the share of positive nuclei enter the limit.", *positive_sentences(result)]
    if found["shift"]:
        lines.append("Limits as found: " + ", ".join(f"{own['unit']} {_grouped(_number(own['found']))}" for own in found["units"]) + ".")
    counts = ", ".join(f"{own['unit']} {own['positive']:,} of {own['nuclei']:,}" for own in found["units"])
    lines.append(f"Positive nuclei: {counts}. Every nucleus with its brightness is listed in the source tables.")
    return lines


# ---- What was not compared, and why ----

def _how_taken(result: dict[str, Any], codes: Iterable[str], *, untested: bool = False) -> list[str]:
    """What the files record about groups that were taken differently, a clause for each fact. It holds for each of its
    groups against each of the others. ``untested``: also that no P value compares them, for groups mostly taken differently."""
    clauses, area = [], result["metric"] in PER_IMAGE
    for item in result["acquisition"].get("differences", []):
        code, own, others, units = item["code"], item["conditions"], item["others"], item["units"]
        if code not in codes:
            continue
        few = len(others) < 4
        who, whom, was = _listed(own), _listed(others) if few else f"{others[0]} and {len(others) - 1} other groups", "was" if len(own) == 1 else "were"
        # Of independent experiments ``units`` are the values that differ from most; the figure draws these hollow (``_without``).
        inside, size = f"in {_listed(units)} " if units and code != "settings_differ_in_part" else "", "area" if area else "pixel size"
        settings, sizes = "settings of the microscope", f"{inside}the images of {who} do not all have the same {size} as those of {whom}"
        partly = f"{inside}the images of {who} were not all taken with the same {settings} as those of {whom}"
        clause = {
            "storage_differs": f"the images of {who} are not all stored with the same number of bits as those of {whom}",
            "settings_differ": f"{who} {was} mostly imaged with other {settings} than {whom}",
            "settings_differ_in_units": partly, "settings_differ_in_part": partly,
            "pixel_sizes_differ": f"the images of {who} mostly have another {size} than those of {whom}",
            "pixel_sizes_differ_in_part": sizes,
            "days_differ": f"{who} {was} imaged on other days than {whom}",
            "not_recorded": f"the image files of {who} record no {settings if item.get('of') == 'settings_differ' else 'pixel size'}, those of {whom} do"}[code]
        if untested:
            clause += f"; no P value compares {_listed(own, 'or')} with {_listed(others, 'or') if few else f'{others[0]} or the {len(others) - 1} other groups'}"
        clauses.append(clause)
    return clauses


def _untested(result: dict[str, Any], reason: str) -> list[str]:
    return [f"{row['group_a']} and {row['group_b']}" for row in result["method_settings"]["untested"] if row["reason"] == reason]


def why_untested(result: dict[str, Any]) -> str:
    """Why nothing has a P value: every reason that there is."""
    one, several, _ = words(result)
    single = f"no group holds more than one {one}"
    simple = {"one_group": "there is one group", "one_unit": single, "none_chosen": "no groups were chosen to be compared"}
    if (reason := result["p_value"]["reason"]) in simple:
        return simple[reason]
    least, few = result["spec"]["p_from"], [item["condition"] for item in result["method_settings"]["left_out"]]
    clauses = [single] if any(note["code"] == "one_unit" for note in result["notes"]) else [
        f"{_listed(few)} {'holds' if len(few) == 1 else 'hold'} fewer than {least} {several}"] if few else []
    clauses += [f"fewer than {least} {several} hold both {pair}" for pair in _untested(result, "units_needed")]
    clauses += _how_taken(result, MOSTLY)
    if reason == "no_variation" or _untested(result, "no_variation"):
        clauses.append(f"the values, or the changes, are the same in every {one}")
    return _reasons(clauses or [f"fewer than {least} {several} hold all groups" if reason == "units_needed" else
                               f"some groups were mostly taken differently in the {several} that hold all of them"])


def _without_test(result: dict[str, Any]) -> list[str]:
    """The differences that have no P value beside others that do, and why; and how such groups were taken."""
    one, several, _ = words(result)
    reasons: dict[str, list[str]] = defaultdict(list)
    for row in result["method_settings"]["untested"]:
        reasons[row["reason"]].append(f"{row['group_a']} versus {row['group_b']}")
    why = {"no_variation": f"the values, or the changes, are the same in every {one}", "units_needed": f"too few {several} hold both"}
    return [*(f"No P value for {_listed(rows)}, because {why[reason]}" for reason, rows in reasons.items()),
            *map(_sentence, _how_taken(result, MOSTLY, untested=True))]


def _overall(result: dict[str, Any]) -> str:
    groups = result["omnibus"]["conditions"]
    return "All groups together" if len(groups) == len(result["spec"]["conditions"]) else f"{_listed(groups)} together"


def _held(result: dict[str, Any]) -> dict[str, set[str]]:
    """The groups that have a value in every experiment (or animal) that can hold several."""
    held: dict[str, set[str]] = defaultdict(set)
    for unit in result["unit_summary"]:
        if unit["pair"] is not None:
            held[unit["pair"]].add(unit["condition"])
    return held


def _whole(result: dict[str, Any], test: str, groups: Iterable[str], sizes: Iterable[int]) -> bool:
    """Whether a test used the experiments that hold all of its groups, and only these."""
    groups = set(groups)
    return test in WITHIN and {*sizes} == {sum(own >= groups for own in _held(result).values())}


def _overall_n(result: dict[str, Any]) -> str:
    """How many experiments the test of all groups used, where the groups have more."""
    groups, sizes, own = result["omnibus"]["conditions"], result["omnibus"]["group_sizes"], {row["condition"]: row["experimental_units"] for row in result["counts"]}
    if [own[group] for group in groups] == sizes:
        return ""
    return (f"n = {number_of(sizes[0], result)} that {'holds' if sizes[0] == 1 else 'hold'} all of them" if _whole(result, result["spec"]["omnibus"], groups, sizes)
            else f"n = {_listed(map(str, sizes))}")


def _pair_n(result: dict[str, Any], row: dict[str, Any]) -> str:
    """How many experiments a difference was tested on, where its groups have more."""
    own, groups, sizes = {count["condition"]: count["experimental_units"] for count in result["counts"]}, (row["group_a"], row["group_b"]), (row["n_a"], row["n_b"])
    if tuple(own[group] for group in groups) == sizes:
        return ""
    return f"n = {number_of(sizes[0], result)} that hold both" if _whole(result, row["test"], groups, sizes) else f"n = {sizes[0]} and {sizes[1]}"


def _aside(result: dict[str, Any]) -> list[str]:
    """The experiments that are drawn and say nothing about a difference, and why."""
    one, tested = words(result)[0], defaultdict[str, set[str]](set)  # the groups that every group is tested against
    omnibus = result["omnibus"]
    for groups in [*([row["group_a"], row["group_b"]] for row in result["comparisons"]), *([omnibus["conditions"]] if omnibus else [])]:
        for group in groups:
            tested[group] |= {*groups} - {group}
    held, reasons = _held(result), defaultdict[tuple[bool, bool], list[str]](list)
    for row in sorted(result["unit_summary"], key=lambda row: result["spec"]["conditions"].index(row["condition"])):
        if not row["compared"]:
            group = row["condition"]
            others = held.get(row["pair"], set()) - {group}
            reasons[group in tested, bool(others & tested[group] if group in tested else others)].append(f"{row['experimental_unit']} ({group})")
    return [f"Drawn pale and not part of the {'test' if test else 'mean'}, because {'not every' if some else 'no'} group {'tested against' if test else 'compared with'} "
            f"{'it' if len(own) == 1 else 'them'} has a value in the same {one}: {_listed(own)}" for (test, some), own in reasons.items()]


def _within(result: dict[str, Any]) -> list[str]:
    """That tested differences are not those between the means drawn, and which of them these show the other way round."""
    several, ways, held = words(result)[1], _ways(result), _held(result)
    rows = {f"{row['group_a']} versus {row['group_b']}": row for row in result["comparisons"]}
    other = [name for name, row in rows.items() if not _as_drawn(result, row)[1]]
    if not other:
        return []
    one, both = len(other) == 1, all(ways[name] == "all" for name in other)
    sentences = [f"The difference{'' if one else 's'}{'' if len(other) == len(rows) else f' of {_listed(other)}'} {'is that' if one else 'are those'} within the {several}"
                 f"{' that hold both groups' if both else ''}, not {'that' if one else 'those'} between the means shown"]
    for name in other:
        a, b, higher = rows[name]["group_a"], rows[name]["group_b"], rows[name]["mean_a"] > rows[name]["mean_b"]
        if _as_drawn(result, rows[name])[2]:
            further = [f"{group} also has {several} without {lacking}" for group, lacking in ((b, a), (a, b))
                       if any(unit["condition"] == group and unit["compared"] and lacking not in held.get(unit["pair"], set()) for unit in result["unit_summary"])]
            sentences.append(f"Within the {several}{' that hold both' if ways[name] == 'all' else ''}, {a} is {'higher' if higher else 'lower'} than {b}, although its mean "
                             f"in the figure is {'lower' if higher else 'higher'}: {' and '.join(further)}")
    return sentences


def _tested_groups(result: dict[str, Any]) -> list[str]:
    tested = {row["condition"] for row in result["unit_summary"] if row["tested"]}
    return [group for group in result["spec"]["conditions"] if group in tested]


def _ways(result: dict[str, Any]) -> dict[str, str]:
    """How every test compared its groups: as "independent", within the experiments that hold "all" of its groups, or within
    experiments as "blocks", of which some lack a group and count for those that they hold."""
    tests = [(f"{row['group_a']} versus {row['group_b']}", row, row["test"], (row["group_a"], row["group_b"]), (row["n_a"], row["n_b"])) for row in result["comparisons"]]
    if omnibus := result["omnibus"]:
        tests.append(("", omnibus, result["spec"]["omnibus"], tuple(omnibus["conditions"]), tuple(omnibus["group_sizes"])))
    # The differences that rest on one residual are those of one calculation.
    lacking = [row["method_settings"].get("residual_groups") for _, row, test, groups, sizes in tests if test in WITHIN and not _whole(result, test, groups, sizes)]
    return {name: "independent" if test not in WITHIN else "blocks" if row["method_settings"].get("residual_groups") in lacking else "all" for name, row, test, _, _ in tests}


def _residuals(result: dict[str, Any]) -> list[str]:
    """Whose spread a common residual holds, where these are not just the groups with a P value, or where there are several."""
    found: dict[tuple[bool, tuple[str, ...]], list[str]] = defaultdict(list)
    for name, row in [*((f"{row['group_a']} versus {row['group_b']}", row) for row in result["comparisons"]), *([("all groups together", result["omnibus"])] if result["omnibus"] else [])]:
        if "residual_groups" in row["method_settings"]:
            found[row["method_settings"]["blocks"] is not None, tuple(row["method_settings"]["residual_groups"])].append(name)
    if len(found) == 1:
        return [f"The residual is that of {_listed(groups)}" for _, groups in found if list(groups) != _tested_groups(result)]
    how = {True: f" within the {words(result)[1]}", False: ", all values as independent"} if len({within for within, _ in found}) > 1 else {}
    return [f"The residual of {_listed(names)} is that of {_listed(groups)}{how.get(within, '')}" for (within, groups), names in found.items()]


def _tests(result: dict[str, Any]) -> str:
    """The names of the tests; with the differences that they belong to, where there are several."""
    rows: dict[str, list[str]] = defaultdict(list)
    for row in result["comparisons"]:
        rows[row["test"]].append(f"{row['group_a']} versus {row['group_b']}")
    if not rows:
        return _test_name(result["spec"]["omnibus"], result)
    return _test_name(next(iter(rows)), result) if len(rows) == 1 else " and ".join(f"{_test_name(test, result)} ({_listed(own)})" for test, own in rows.items())


def _lacking(result: dict[str, Any]) -> str:
    return ", ".join(f"{item['condition']} ({number_of(item['units'], result)})" for item in result["method_settings"]["left_out"])


def test_annotations(result: dict[str, Any], order: list[str], mode: str):
    """What stands above the groups, and the sentences of the legend about the tests."""
    from .figure_annotations import Annotations, Bracket

    notes, spec, rows = Annotations(), result["spec"], result["comparisons"]
    if not result["p_value"]["shown"]:
        for row in result["changes"]:
            told = f"{row['group_a']} versus {row['group_b']}: {described(result, row)}"
            notes.brackets.append(Bracket(row["group_b"], row["group_a"], [change(result, row)], told))
            notes.legend.append(told)
        notes.legend += [f"No P value is given because {why_untested(result)}", *_aside(result)]
    else:
        adjusted = len(rows) > 1
        for row in rows:
            p = row["p_holm"] if adjusted else row["p_value"]
            shown, sentence = effect(result, row)
            lines = [text for text in (shown if len(rows) == 1 and mode != "stars" else None, p_stars(p) if mode == "stars" else p_text(p)) if text]
            if _as_drawn(result, row)[2]:
                # The two lines stand the other way round: the P value never stands there without the direction of its difference.
                lines = [f"{change(result, row)}, {lines[-1]}"]
            legend = f"{row['group_a']} versus {row['group_b']}: " + "; ".join(part for part in (sentence, p_text(p), _pair_n(result, row)) if part)
            notes.brackets.append(Bracket(row["group_b"], row["group_a"], lines, legend))
            notes.legend.append(legend)
        notes.legend.append(f"Test{'s' if len({row['test'] for row in rows}) > 1 else ''}: {_tests(result)}, on the values of the {words(result)[1]}"
                            + ("; P values adjusted for the number of comparisons (Holm)" if adjusted else ""))
        if result["omnibus"]:
            named = "" if rows and all(row["test"].removesuffix("-t") == spec["omnibus"] for row in rows) else _test_name(spec["omnibus"], result)
            detail = ", ".join(part for part in (named, _overall_n(result)) if part)
            notes.legend.append(f"{_overall(result)}: {p_text(result['omnibus']['p_value'])}" + (f" ({detail})" if detail else ""))
        notes.legend += [*_within(result), *_residuals(result), *_without_test(result), *_aside(result)]
        if lacking := _lacking(result):
            notes.legend.append(f"Not tested, because of too few {words(result)[1]}: {lacking}")
        if mode == "stars":
            notes.legend.append("* P < 0.05, ** P < 0.01, *** P < 0.001; n.s., P ≥ 0.05")
    # Four or more differences are listed in the legend and the table.
    notes.brackets = [bracket for bracket in notes.brackets if {bracket.left, bracket.right} <= set(order)] if len(notes.brackets) <= 3 else []
    return notes


def left_out(result: dict[str, Any], nouns: str) -> list[str]:
    """What the figure does not show, beside missing values and excluded experiments."""
    one, found = words(result)[0], []
    if cut := result["selection"].get("cut_by_image_edge", 0):
        found.append(f"{cut:,} {nouns} cut by the edge of an image")
    if unknown := sum(row["status"] == "experiment_unknown" for row in result["source_field_ledger"]):
        found.append(f"{unknown} image{'' if unknown == 1 else 's'} whose {one} is not known")
    if empty := [row for row in result["unit_ledger"] if row["status"] == "no_values"]:
        found.append(f"{number_of(len(empty), result)} without any value: " + _listed(f"{row['experimental_unit']} ({row['condition']})" for row in empty))
    return found


def _without(result: dict[str, Any]) -> list[str]:
    """The values that are drawn hollow, and what the differences would be without them."""
    if not (without := result.get("without_other_settings")):
        return []
    moved = [f"{change(result, row, written=True, base=False)} ({row['group_a']} versus {row['group_b']})" for row in without["changes"]]
    return [f"The values of {_listed(without['units'])} are drawn hollow" + (
        f"; without them the difference{'s' if len(moved) > 1 else ''} would be {_listed(moved)}" if moved else "")]


def acquisition_sentences(result: dict[str, Any]) -> list[str]:
    """How the images shown were taken, beside the reasons why something has no P value."""
    codes = ("settings_differ_in_units", "settings_differ_in_part", "pixel_sizes_differ_in_part", "days_differ", "not_recorded")
    # Where nothing is tested for another reason, no sentence about the tests has said that groups were mostly taken differently.
    unsaid = MOSTLY if not result["p_value"]["shown"] and result["p_value"]["reason"] in ("one_group", "one_unit", "none_chosen") else ()
    sentences = [f"{_sentence(clause)}." for clause in [*_how_taken(result, (*unsaid, *codes)), *_without(result)]]
    saturated, images = result["selection"].get("saturated_observations", 0), result["selection"].get("saturated_fields", 0)
    if saturated:
        sentences.append(f"In {saturated:,} of the cells shown ({images} image{'' if images == 1 else 's'}) some pixels had reached the upper limit of the camera or the file.")
    return sentences


def methods(result: dict[str, Any], sources: list[str]) -> str:
    """The Methods document; ``sources`` are the sentences about what was measured and how, shared with earlier versions."""
    from .figure_annotations import _number

    spec, (one, several, _) = result["spec"], words(result)
    lines = ["# Cytellect common-statistics Methods", "", "Review this saved-settings draft before publication.",
             "Methods template: cytellect-common-statistics-methods 1.0.0.",
             f"Source revision: {result['revision_id']}; fingerprint: {result['source_fingerprint']}.",
             f"Comparison {result['region_comparison_version']}; inference core: {result['inference_version']}.",
             f"The unit of comparison was the {'independent experiment' if spec['unit'] == 'run' else 'animal'}. For each {one} and group one value was "
             f"calculated from all its cells together: {unit_value_words(result, 'cells')}. Cells and images were not treated as independent replicates.",
             "Groups: " + ", ".join(f"{row['condition']} ({number_of(row['experimental_units'], result)}, {row['selected_fields']} images, {row['observations']:,} observations)"
                                    for row in numbers(result)) + "."]
    lines += sources
    if missing := left_out(result, "cells"):
        lines.append(f"Not used: {'; '.join(missing)}." + (" The size and the total brightness of a cell cut by the edge would be too small."
                                                            if result["selection"].get("cut_by_image_edge") else ""))
    lines += acquisition_sentences(result)
    if not result["p_value"]["shown"]:
        lines.append(f"No hypothesis test was calculated because {why_untested(result)}.")
        lines += [f"{row['group_a']} versus {row['group_b']}: {described(result, row)}." for row in result["changes"]]
        return "\n\n".join([*lines, *(f"{sentence}." for sentence in _aside(result))]) + "\n"
    lines += [f"{sentence}." for sentence in [_compared(result), *_within(result), *_aside(result)]]
    lines.append(f"The values of the {several} were compared by {_tests(result)}. " + (
        f"The test follows from the number of groups and from whether the {several} hold several of them; neither the values nor a P value chose it."
        if spec["method"] == "automatic" else
        "The researcher chose " + ("tests with a spread of its own for every group." if spec["method"] == "separate-variance" else "tests of ranks.")))
    lines += [f"{sentence}." for sentence in _residuals(result)]
    tested = _tested_groups(result)
    if spec["p_from"] == 2 and any(row["experimental_units"] == 2 for row in result["counts"] if row["condition"] in tested):
        lines.append(f"P values were asked for from two {several} per group; with two, only very large differences are found.")
    omnibus = result["omnibus"]
    if omnibus:
        settings = omnibus["method_settings"]
        freedom = settings.get("degrees_of_freedom_denominator")
        lines.append(f"{_overall(result)}: {omnibus['method']}, statistic {_number(omnibus['statistic'])}"
                     + (f" ({settings['degrees_of_freedom_numerator']} and {_number(freedom)} degrees of freedom)" if freedom is not None else "")
                     + f", {_overall_n(result) or 'n = ' + _listed(map(str, omnibus['group_sizes']))}, {p_text(omnibus['p_value'])}.")
    for row in result["comparisons"]:
        lines.append(f"{row['group_a']} versus {row['group_b']}: {row['method']}, statistic {_number(row['statistic'])}"
                     + (f" ({_number(row['degrees_of_freedom'])} degrees of freedom)" if row.get("degrees_of_freedom") else "")
                     + f", {_pair_n(result, row) or 'n = ' + str(row['n_a']) + ' and ' + str(row['n_b'])}; {effect(result, row)[1]}; {p_text(row['p_value'])}"
                     + (f", adjusted for {len(result['comparisons'])} comparisons (Holm) {p_text(row['p_holm'])}" if len(result["comparisons"]) > 1 else "") + ".")
    lines += [f"{sentence}." for sentence in _without_test(result)]
    if lacking := _lacking(result):
        lines.append(f"Not tested, because of too few {several}: {lacking}.")
    if any(row.get("estimate") is not None for row in result["comparisons"]):
        lines.append("Intervals are those of each difference alone (95%), not adjusted for the number of comparisons.")
    lines.append("Settings of the test: " + json.dumps((result["comparisons"] or [omnibus])[0]["method_settings"], ensure_ascii=False, sort_keys=True) + ".")
    return "\n\n".join(lines) + "\n"


def _compared(result: dict[str, Any]) -> str:
    """Whether the groups were compared within the experiments, and which of these the tests used."""
    one, several, _ = words(result)
    ways = _ways(result)
    pairs = {name: way for name, way in ways.items() if name} or ways
    if {*pairs.values()} == {"independent"}:
        return "The groups were compared as independent" + (f", also those of {several} that held several of them" if any(len(own) > 1 for own in _held(result).values()) else "")
    tested, used = set(_tested_groups(result)), [{*row["units"]} for row in result["pair_ledger"]]
    how = {"all": f"each difference over the {several} that held both of its groups" if "" not in pairs else f"over the {several} that held all of them",
           "blocks": f"{several} that lacked a group counted for the groups they held", "independent": "as independent"}
    if {*pairs.values()} == {"all"} and all(own >= tested for own in used if own & tested):
        how["all"] = f"every {one} compared held all of them"
    found = list(dict.fromkeys(way for way in ("all", "blocks", "independent") if way in pairs.values()))
    told = [how[way] + (f" ({_listed(name for name, own in pairs.items() if own == way)})" if len(found) > 1 else "") for way in found]
    return f"The groups were compared within the {several}: {'; '.join(told)}"
