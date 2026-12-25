"""The words of region comparison 3.0.0 on its figure, in its legend and in Methods (presentation only).

Every number comes from the saved result. The text says what was done, never what should have been.
"""
from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from .figure_style import p_stars, p_text, signed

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
# Why a difference has no P value although there are enough experiments.
WITHHELD = {"settings_differ": "their images were taken with different settings", "storage_differs": "their images are stored with different numbers of bits",
            "pixel_sizes_differ": "the size of a pixel or of the image differs between them", "no_variation": "the values, or the changes, are the same in every {unit}",
            "units_needed": "too few {units} hold both"}


def over_units(result: dict[str, Any]) -> bool:
    """A comparison whose value per experiment is that of all its cells (3.0.0)."""
    return result.get("region_comparison_version") == "3.0.0"


def words(result: dict[str, Any]) -> tuple[str, str, str]:
    return WORDS[result["spec"]["unit"]]


def number_of(count: int, result: dict[str, Any]) -> str:
    return f"{count} {words(result)[0 if count == 1 else 1]}"


def unit_value_words(result: dict[str, Any], nouns: str) -> str:
    return VALUES.get(result["metric"], f"the mean of all its {nouns}")


def _test_name(name: str, result: dict[str, Any]) -> str:
    return TESTS[name].format(units=words(result)[1])


def _listed(names) -> str:
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _amount(value: float) -> str:
    from .figure_annotations import _grouped, _signed_number

    return _grouped(_signed_number(value))


def _percent(value: float) -> str:
    return signed(value, 0 if abs(value) >= 10 else 1) + "%"


def change(result: dict[str, Any], row: dict[str, Any]) -> str:
    """What changes from the second group to the first: in percent of the second group's mean where the values are amounts,
    in percentage points for a proportion, else in the unit of the values."""
    if row["percent_change"] is not None:
        return _percent(row["percent_change"])
    points = result["metric"].endswith("_fraction")
    return _amount((row["mean_a"] - row["mean_b"]) * (100 if points else 1)) + (" percentage points" if points else "")


def effect(result: dict[str, Any], row: dict[str, Any]) -> tuple[str | None, str | None]:
    """The difference of a tested pair with its interval, on the figure and in the legend (the units as in ``change``)."""
    if row.get("estimate") is None:
        return None, None
    if row["percent_change"] is not None:
        low, high = (_percent(100 * row[key] / row["mean_b"]) for key in ("ci_low", "ci_high"))
        text = f"{_percent(row['percent_change'])} (95% CI {low} to {high})"
        return text, f"difference of {text[:-1]}, both relative to the mean of {row['group_b']})"
    points = result["metric"].endswith("_fraction")
    scale, unit = (100, " percentage points") if points else (1, "")
    middle, low, high = (_amount(row[key] * scale) for key in ("estimate", "ci_low", "ci_high"))
    return f"Δ = {middle}{' pp' if points else ''} (95% CI {low} to {high})", f"difference of {middle}{unit} (95% CI {low} to {high})"


def headline(result: dict[str, Any], title: str) -> str | None:
    """The first sentence of the legend for two compared groups; None where the figure just shows its groups."""
    if len(result["spec"]["conditions"]) != 2 or len(result["comparisons"]) != 1:
        return None
    row = result["comparisons"][0]
    a, b, clear = row["group_a"], row["group_b"], row["p_value"] < .05 if row.get("estimate") is None else row["ci_low"] > 0 or row["ci_high"] < 0
    if not clear:
        return f"{title} did not differ clearly between {a} and {b}"
    if row.get("estimate") is None:
        return f"{title} differed between {a} and {b}"
    rises, size = row["estimate"] > 0, change(result, row).lstrip("+−")
    if row["percent_change"] is not None and row["percent_change"] >= 100:
        return f"{title} was about {row['mean_a'] / row['mean_b']:.2g} times as large with {a} as with {b}"
    return f"{title} was about {size} {'higher' if rises else 'lower'} with {a} than with {b}"


def why_untested(result: dict[str, Any]) -> str:
    one, several, _ = words(result)
    reason = result["p_value"]["reason"]
    return {"one_group": "there is one group", "one_unit": f"no group holds more than one {one}", "none_chosen": "no groups were chosen to be compared",
            "units_needed": f"a group holds fewer than {result['spec']['p_from']} {several}" + (" that can be compared" if not result["method_settings"]["left_out"] else ""),
            "no_variation": f"the values, or the changes, are the same in every {one}",
            "settings_differ": "the image files record different settings of the microscope for the groups",
            "storage_differs": "the images are stored with different numbers of bits", "pixel_sizes_differ": "the size of a pixel or of the image differs between the groups"}[reason]


def _without_test(result: dict[str, Any]) -> list[str]:
    """The differences that have no P value beside others that do, and why."""
    one, several, _ = words(result)
    reasons = defaultdict(list)
    for row in [*result["method_settings"]["withheld"], *result["method_settings"]["untested"]]:
        reasons[row["reason"]].append(f"{row['group_a']} versus {row['group_b']}")
    return [f"No P value for {_listed(rows)}, because {WITHHELD[reason].format(unit=one, units=several)}" for reason, rows in reasons.items()]


def _overall(result: dict[str, Any]) -> str:
    groups = result["omnibus"]["conditions"]
    return "All groups together" if len(groups) == len(result["spec"]["conditions"]) else f"{_listed(groups)} together"


def _aside(result: dict[str, Any]) -> list[str]:
    """The experiments that are drawn and say nothing in the test."""
    one, several, _ = words(result)
    rows = [row for row in result["unit_summary"] if result["p_value"]["shown"] and not row["tested"] and row["condition"] in _tested_groups(result)]
    if not rows:
        return []
    own = _listed(f"{row['experimental_unit']} ({row['condition']})" for row in rows)
    return [f"Drawn pale and not part of the test, because {'it holds' if len(rows) == 1 else 'they hold'} no other group: {own}"]


def _adjusted(result: dict[str, Any]) -> list[str]:
    several = words(result)[1]
    return [f"The means shown are those that the groups would have if all {several} held all of them (least squares)"] if result["method_settings"]["adjusted_means"] else []


def _tested_groups(result: dict[str, Any]) -> list[str]:
    tested = {row["condition"] for row in result["unit_summary"] if row["tested"]}
    return [group for group in result["spec"]["conditions"] if group in tested]


def test_annotations(result: dict[str, Any], order: list[str], mode: str):
    """What stands above the groups, and the sentences of the legend about the tests."""
    from .figure_annotations import Annotations, Bracket

    notes, spec, rows = Annotations(), result["spec"], result["comparisons"]
    if not result["p_value"]["shown"]:
        for row in result["changes"][:3]:
            told = f"{row['group_a']} versus {row['group_b']}: difference of the means {change(result, row)}"
            notes.brackets.append(Bracket(row["group_b"], row["group_a"], [change(result, row)], told))
            notes.legend.append(told)
        notes.legend.append(f"No P value is given because {why_untested(result)}")
        return notes
    adjusted = len(rows) > 1
    for row in rows:
        p = row["p_holm"] if adjusted else row["p_value"]
        shown, sentence = effect(result, row)
        lines = [text for text in (shown if len(rows) == 1 and mode != "stars" else None, p_stars(p) if mode == "stars" else p_text(p)) if text]
        legend = f"{row['group_a']} versus {row['group_b']}: " + "; ".join(part for part in (sentence, p_text(p)) if part)
        notes.brackets.append(Bracket(row["group_b"], row["group_a"], lines, legend))
        notes.legend.append(legend)
    test = _test_name(spec["test"], result) if rows else _test_name(spec["omnibus"], result)
    notes.legend.append(f"Test: {test}, on the values of the {words(result)[1]}"
                        + ("; P values adjusted for the number of comparisons (Holm)" if adjusted else ""))
    if result["omnibus"]:
        notes.legend.append(f"{_overall(result)}: {p_text(result['omnibus']['p_value'])}"
                            + ("" if rows and spec["test"].removesuffix("-t") == spec["omnibus"] else f" ({_test_name(spec['omnibus'], result)})"))
    notes.legend += [*_without_test(result), *_aside(result), *_adjusted(result)]
    lacking = result["method_settings"]["left_out"]
    if lacking:
        notes.legend.append("Not tested, because of too few " + words(result)[1] + ": "
                            + ", ".join(f"{item['condition']} ({number_of(item['units'], result)})" for item in lacking))
    if mode == "stars":
        notes.legend.append("* P < 0.05, ** P < 0.01, *** P < 0.001; n.s., P ≥ 0.05")
    if len(notes.brackets) > 3:
        notes.brackets = []
    notes.brackets = [bracket for bracket in notes.brackets if {bracket.left, bracket.right} <= set(order)]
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


def acquisition_sentences(result: dict[str, Any]) -> list[str]:
    sentences, days = [], [note["conditions"] for note in result["notes"] if note["code"] == "days_differ"]
    if other := result["acquisition"]["units_with_other_settings"]:
        sentences.append(f"In {_listed(other)} the groups were imaged with different settings.")
    if days:
        sentences.append(f"{_listed(days[0])} {'was' if len(days[0]) == 1 else 'were'} imaged on other days than the group compared with.")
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
                                    for row in result["counts"]) + "."]
    lines += sources
    if missing := left_out(result, "cells"):
        lines.append(f"Not used: {'; '.join(missing)}." + (" The size and the total brightness of a cell cut by the edge would be too small."
                                                            if result["selection"].get("cut_by_image_edge") else ""))
    lines += acquisition_sentences(result)
    if not result["p_value"]["shown"]:
        lines.append(f"No hypothesis test was calculated because {why_untested(result)}.")
        lines += [f"{row['group_a']} versus {row['group_b']}: difference of the means {change(result, row)}." for row in result["changes"]]
        return "\n\n".join(lines) + "\n"
    groups, blocks = _tested_groups(result), {row["pair"]: set(row["units"]) for row in result["pair_ledger"]}
    if spec["design"]["kind"] == "paired":
        whole = all(own.issuperset(groups) for own in blocks.values())
        lines.append(f"The groups were compared within the {several}: " + (f"every {one} compared held all of them." if whole else
                     f"{one}s that lacked a group counted for the groups they held."))
    else:
        lines.append("The groups were compared as independent" + (f", also those of {several} that held several of them." if any(
            len({row["condition"] for row in result["unit_summary"] if row["pair"] == pair}) > 1 for pair in {row["pair"] for row in result["unit_summary"]} - {None})
            else "."))
    lines += [f"{sentence}." for sentence in [*_aside(result), *_adjusted(result)]]
    name = _test_name(spec["test"] if result["comparisons"] else spec["omnibus"], result)
    lines.append(f"The values of the {several} were compared by {name}. " + (
        f"The test follows from the number of groups and from whether the {several} hold several of them; neither the values nor a P value chose it."
        if spec["method"] == "automatic" else
        "The researcher chose " + ("tests with a spread of its own for every group." if spec["method"] == "separate-variance" else "tests of ranks.")))
    if spec["p_from"] == 2 and any(row["experimental_units"] == 2 for row in result["counts"] if row["condition"] in groups):
        lines.append(f"P values were asked for from two {several} per group; with two, only very large differences are found.")
    omnibus = result["omnibus"]
    if omnibus:
        settings = omnibus["method_settings"]
        freedom = settings.get("degrees_of_freedom_denominator")
        lines.append(f"{_overall(result)}: {omnibus['method']}, statistic {_number(omnibus['statistic'])}"
                     + (f" ({settings['degrees_of_freedom_numerator']} and {_number(freedom)} degrees of freedom)" if freedom is not None else "")
                     + f", {p_text(omnibus['p_value'])}.")
    for row in result["comparisons"]:
        _, sentence = effect(result, row)
        lines.append(f"{row['group_a']} versus {row['group_b']}: {row['method']}, statistic {_number(row['statistic'])}"
                     + (f" ({_number(row['degrees_of_freedom'])} degrees of freedom)" if row.get("degrees_of_freedom") else "")
                     + f", n = {row['n_a']} and {row['n_b']}"
                     + (f"; {sentence}" if sentence else "") + f"; {p_text(row['p_value'])}"
                     + (f", adjusted for {len(result['comparisons'])} comparisons (Holm) {p_text(row['p_holm'])}" if len(result["comparisons"]) > 1 else "") + ".")
    lines += [f"{sentence}." for sentence in _without_test(result)]
    if any(row.get("estimate") is not None for row in result["comparisons"]):
        lines.append("Intervals are those of each difference alone (95%), not adjusted for the number of comparisons.")
    lines.append("Settings of the test: " + json.dumps((result["comparisons"] or [omnibus])[0]["method_settings"], ensure_ascii=False, sort_keys=True) + ".")
    return "\n\n".join(lines) + "\n"
