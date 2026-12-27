"""Region comparison 3.0.0 where images were not all taken alike: what is compared with what, and what the figure says of it.

First the shapes that once gave a wrong answer or an untrue sentence, by hand; then every sentence of the legend and Methods
against the raw images of random experiments. The numbers are written by hand or drawn at random; no image is imitated."""
import gc
import itertools
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction

import numpy as np
import pytest
from comparison_rules import Rules, size
from cytellect_analysis import experiment_comparison_text as text
from cytellect_analysis.common_statistics import analyze_region_comparison
from cytellect_analysis.common_statistics_figures import render_common_statistics
from cytellect_analysis.experiment_comparison import Unit, compare_units
from cytellect_analysis.experiment_comparison_images import PIXELS, SETTINGS, STORAGE, Taken
from scipy import stats
from test_region_comparison import comparison_fixture, comparison_request

SELECTION = comparison_request(metric="mean").model_dump(mode="json")["selection"]


@dataclass(frozen=True)
class Image:
    """An image: its group, the experiment that can hold other groups as well (None where it does not say one), its value, what
    its file records, and the name of its culture, where that is not the experiment. ``gain``: nothing makes up for it."""
    group: str
    experiment: str | None
    value: float
    gain: float | None = 100
    bits: str = "uint16"
    day: str = "2026-03-02"
    culture: str | None = None


# Images with these mean brightnesses are measured once, each with two cells one below and one above it.
VALUES = [*range(-14, 60), *range(60, 660, 5), *range(700, 2300, 50)]
MEASURED = comparison_fixture((("", VALUES),))[0]["field_tables"]


def compared(images, conditions=None, **more):
    """The saved result for these images. The measured image with the nearest value stands for each of them."""
    free, tables, snapshot = defaultdict(list), {}, {}
    for index, value in enumerate(VALUES):
        free[value].append(str(index))
    for image in images:
        fid = free[min((value for value, left in free.items() if left), key=lambda value: abs(value - image.value))].pop()
        tables[fid] = MEASURED[fid]
        if image.bits != "uint16":
            tables[fid] = {**MEASURED[fid], "channel_provenance": [{**item, "dtype": image.bits} for item in MEASURED[fid]["channel_provenance"]]}
        snapshot[fid] = {
            "metadata": {"condition": image.group, "experimental_unit": f"{image.group} {image.culture or image.experiment}", "pair": image.experiment,
                         "sample": None, "acquisition_date": image.day},
            "image_info": {"shape": [5, 5], "calibration": None, "channels": [item["channel"] for item in MEASURED[fid]["channel_provenance"]],
                           "acquisition": image.gain and {"version": "acquisition-record/1.0.0", "channels": {SELECTION["channel_id"]: {"gain": image.gain}}}}}
    recipe = {"id": "region-2d", "version": "1.0.0", "region_set_id": "regions", "label": "Cell interiors", "source": "manual", "defining_channel_id": None}
    report = {"analysis_kind": "region-2d", "revision_id": "analysis_1", "recipe": recipe, "field_tables": tables, "field_failures": [], "excluded_failed_fields": [],
              "exclusions": []}
    config = {"field_ids": list(snapshot), "field_snapshot": snapshot, "recipe": recipe, "backgrounds": {}, "exclusions": [], "review_record": {"confirmed_at": 123.0}}
    return analyze_region_comparison(report, config, {"mode": "region-experimental-unit", "version": "3.0.0", "selection": SELECTION,
                                                      "conditions": conditions or list(dict.fromkeys(image.group for image in images)), **more})


def told(result, order=None):
    """The sentences of the legend and of Methods about the comparison, without their last point."""
    legend = [*text.test_annotations(result, order or result["spec"]["conditions"], "value").legend, *text.acquisition_sentences(result)]
    return [sentence.rstrip(".") for sentence in legend], [line.rstrip(".") for line in text.methods(result, []).strip().split("\n\n")]


def noted(result):
    return [(note["code"], note["conditions"]) for note in result["notes"]]


def runs(group, values, first=1, **more):
    """An image of this group in each of these experiments."""
    return [Image(group, f"R{index}", value, **more) for index, value in enumerate(values, first)]


@pytest.mark.parametrize("respect", [STORAGE, SETTINGS, PIXELS])
def test_two_batches_meet_only_through_the_control(respect):
    """The control in six experiments, A in the first three and B in the others, which were taken in another way and are four times
    as bright. Every ratio is one within an experiment, where all was taken alike, so A and B meet through the control; side by
    side they are not compared."""
    days = [100, 112, 95, 400, 455, 390]
    values = {"DMSO": days, "A": [day * 1.2 + index for index, day in enumerate(days[:3])], "B": [None] * 3 + [day * 1.3 - 2 * index for index, day in enumerate(days[3:])]}
    units = [Unit(group, f"{group}{index}", float(value), f"run {index}") for group, own in values.items() for index, value in enumerate(own) if value is not None]
    taken = Taken({(unit.group, unit.unit): [unit.unit] for unit in units}, {respect: [{unit.unit: int(unit.unit[-1]) < 3 for unit in units}]})
    found = compare_units(units, list(values), contrasts=[("A", "DMSO"), ("B", "DMSO"), ("B", "A")], taken=taken, scale="log")
    ratios = {"A": np.log(values["A"]) - np.log(days[:3]), "B": np.log(values["B"][3:]) - np.log(days[3:])}
    assert [(row["n_a"], row["n_b"], row["test"]) for row in found["comparisons"]] == [(3, 3, "paired-t"), (3, 3, "paired-t"), (3, 3, "joined-welch-t")] and found["taken"] == []
    assert [row["estimate"] for row in found["comparisons"]] == pytest.approx([ratios["A"].mean(), ratios["B"].mean(), ratios["B"].mean() - ratios["A"].mean()])
    assert found["differences"]["B", "A"].own.through == "DMSO" and (found["omnibus"], found["omnibus_state"]) == (None, None)
    alone = compare_units([unit for unit in units if unit.group != "DMSO"], ["A", "B"], contrasts=[("B", "A")], taken=taken, scale="log")
    assert (alone["comparisons"], alone["reason"], [(item["code"], item["conditions"], item["others"]) for item in alone["taken"]]) == ([], respect, [(respect, ["B"], ["A"])])


def test_the_images_of_other_days_never_turn_a_difference_round():
    """The control in ten experiments, A in the first five and a fifth higher in each; the later images of the control were taken
    with another setting. Side by side A would be about half as bright."""
    days = [200, 230, 185, 215, 240, 800, 900, 750, 850, 950]
    result = compared([*runs("DMSO", days[:5]), *runs("DMSO", days[5:], 6, gain=400), *runs("A", [day * 1.2 + 5 * index for index, day in enumerate(days[:5])])], control="DMSO")
    row, = result["comparisons"]
    assert (row["test"], row["n_a"], row["n_b"]) == ("paired-t", 5, 5) and 15 < row["change"]["value"] < 30 and row["change"]["low"] > 0
    assert [unit["compared"] for unit in result["unit_summary"]].count(False) == 5 and noted(result) == [("units_not_compared", ["DMSO"])]
    # It is the same where all were taken alike: the experiments that hold both are compared.
    alike = compared([*runs("DMSO", days), *runs("A", [day * 1.2 for day in days[:5]])], control="DMSO")
    assert alike["comparisons"][0]["n_b"] == 5 == alike["counts"][0]["experimental_units"] and alike["changes"][0]["change"]["value"] == pytest.approx(20, abs=1)


def test_every_difference_that_was_taken_differently_in_part_is_named():
    """In R1 the gain was higher for A, in R2 lower for B: each of them has a P value against the control, but none against the other,
    which was dimmer both times. Of A and B it is said only where they are to be compared."""
    images = [Image(group, f"R{run}", value * (1 + .1 * run) + 5 * index, {1: 400, 2: 50}[run] if run == other else 100) for run in (1, 2, 3)
              for group, value, other in (("DMSO", 200, 0), ("A", 300, 1), ("B", 150, 2)) for index in (0, 1)]
    asked, all_three = compared(images, control="DMSO"), compared(images, contrasts=[["A", "DMSO"], ["B", "DMSO"], ["B", "A"]])
    apart = "Without a P value, because in R1 and R2 not all images of B were taken with the same settings of the microscope as those of A, so that a difference may come from the settings"
    for result in (asked, all_three):
        assert [row["group_a"] for row in result["comparisons"]] == ["A", "B"] and result["omnibus"] is None
        for sentences in told(result):
            assert (apart in sentences) == (result is all_three)
            assert {f"In {run} not all images of {group} were taken with the same settings of the microscope as those of DMSO" for run, group in (("R1", "A"), ("R2", "B"))} <= {*sentences}


def test_why_all_groups_are_not_tested_together_is_said():
    """No difference was asked for, and all experiments hold all groups, but B was taken otherwise than A. It is not for too few
    experiments that there is no P value. The groups are named beside the first one, where its files record the setting."""
    for control, why in ((None, "some groups were imaged with other settings of the microscope than others, so that a difference may come from the settings"), (100, "in R1, R2 and R3 not all images of B were taken with the same settings of the microscope as those of DMSO, so that a difference may come from the settings")):
        result = compared([*runs("DMSO", [200, 220, 210], gain=control), *runs("A", [280, 300, 295]), *runs("B", [240, 255, 250], gain=400)])
        assert result["p_value"]["reason"] == SETTINGS and result["omnibus"] is None and told(result)[0][0] == f"No P value is given because {why}"


def test_no_sentence_denies_a_p_value_that_is_there():
    """C is in files with other bits; the control and A are compared, and only of C it is said that nothing compares it."""
    result = compared([*runs("DMSO", [200, 220, 210]), *runs("A", [280, 300, 295]), *runs("C", [90, 101, 95], bits="uint8")], control="DMSO")
    assert [row["group_a"] for row in result["comparisons"]] == ["A"] and result["omnibus"] is None
    for sentences in told(result):
        assert "Without a P value, because the type of the numbers is not the same in all images of C and of DMSO, so that their values can lie on different scales" in sentences


def test_why_a_value_is_pale_is_true_for_a_test_of_all_groups_alone():
    """R5 holds A and B, but not C, and R6 A alone: the test of all groups rests on the others."""
    result = compared([*runs("A", [200, 215, 190, 230, 210, 250]), *runs("B", [240, 262, 231, 270, 255]), *runs("C", [300, 311, 280, 322])])
    assert (result["spec"]["omnibus"], result["omnibus"]["group_sizes"], result["comparisons"]) == ("block-anova", [4, 4, 4], [])
    legend, methods = told(result)
    assert "Drawn pale and not compared, because no group that they are compared with has a value in the same experiment: R6 (A)" in legend
    assert "Drawn pale and not compared, because the test of all groups uses only the experiments that hold all of them: R5 (A); R5 (B)" in legend
    assert "The groups were compared within the experiments (analysis of variance with the experiments as blocks and the Greenhouse–Geisser correction on the logarithms of the values)" in methods[2]


def test_a_value_that_lacks_the_group_in_between_is_pale_for_that():
    """R4 holds the control and B, but not A, through which these two are compared: no test of all groups is concerned."""
    result = compared([*runs("DMSO", [200, 215, 190, 230]), *runs("A", [280, 310, 262]), *runs("A", [300, 290, 330], 5), *runs("B", [290], 4), *runs("B", [410, 400, 455], 5)], contrasts=[["B", "DMSO"]])
    assert result["comparisons"][0]["through"] == ["A"]
    assert "Drawn pale and not compared, because they are compared through A, which has no value in the same experiment: R4 (DMSO); R4 (B)" in told(result)[0]


def test_images_of_one_culture_are_one_value_when_only_some_name_the_experiment():
    """Three cultures in each group, with names of their own as the product writes them, and two images of each."""
    values, found = {"DMSO": [(200, 210), (220, 240), (180, 190)], "drug": [(250, 265), (300, 310), (215, 235)]}, []
    for named in (lambda index: True, lambda index: index == 0, lambda index: index == 1):
        images = [(group, run, index, value) for group, own in values.items() for run, pair in enumerate(own, 1) for index, value in enumerate(pair)]
        found.append(compared([Image(group, f"Rep{run}" if named(index) else None, value, culture=f"Rep{run}") for group, run, index, value in images], control="DMSO"))
        assert [row["experimental_units"] for row in found[-1]["counts"]] == [3, 3] and found[-1]["spec"]["test"] == "paired-t"
    assert found[0]["comparisons"] == found[1]["comparisons"] == found[2]["comparisons"]


def test_an_image_of_a_culture_from_two_experiments_is_not_guessed_to_be_from_one():
    """Two images say that the culture "thawed" is from R1 and from R2. Which one the third is from nobody knows."""
    images = [*runs("DMSO", [200, 220, 210]), Image("drug", "R1", 280, culture="thawed"), Image("drug", "R2", 300, culture="thawed"), Image("drug", "R3", 295)]
    known, found = compared(images, control="DMSO"), compared([*images, Image("drug", None, 900, culture="thawed")], control="DMSO")
    assert found["comparisons"] == known["comparisons"] and [row["experimental_units"] for row in found["counts"]] == [3, 3]
    assert noted(known) == [] and [(note["code"], note["fields"]) for note in found["notes"]] == [("images_without_unit", 1)]


@pytest.mark.parametrize("runs_of,codes", [
    ((1, 1), ["one_unit", "settings_differ"]), ((2, 2), ["groups_not_tested", "settings_differ"]), ((2, 3), ["groups_not_tested", "settings_differ"]), ((3, 3), ["settings_differ"])])
def test_too_few_experiments_are_said_before_the_settings(runs_of, codes):
    """Every difference is withheld for the settings: taken alike, the groups would have no P value either."""
    result = compared([*runs("Mock", [100, 120, 110][:runs_of[0]]), *runs("Infected", [300, 350, 320][:runs_of[1]], gain=400)], control="Mock")
    assert [code for code, _ in noted(result) if code != "units_not_compared"] == codes and result["p_value"] == {"shown": False, "reason": "settings_differ", "from_two": False}
    few = [name for name, count in zip(("Mock", "Infected"), runs_of, strict=True) if count < 3]
    assert codes[0] != "groups_not_tested" or noted(result)[0] == ("groups_not_tested", few)
    said = next(sentence for sentence in told(result)[0] if sentence.startswith("No P value is given because "))
    runs_named = {1: "R1", 2: "R1 and R2", 3: "R1, R2 and R3"}[min(runs_of)]
    clause = f"in {runs_named} not all images of Infected were taken with the same settings of the microscope as those of Mock, so that a difference may come from the settings"
    assert said.endswith(clause)
    lacking = " and ".join(f"{name} has {count} experiments" for name, count in zip(("Mock", "Infected"), runs_of, strict=True) if count < 3)
    assert said.startswith("No P value is given because " + ("no group holds more than one experiment; and " if runs_of == (1, 1) else f"{lacking}, and a P value needs 3; and " if lacking else clause))


def test_the_group_whose_equal_values_leave_no_test_is_named():
    """Groups without any spread cannot be tested together; one that has none beside others can."""
    flat = [*runs("Mock", (380, 375, 370)), *runs("Mock", (385, 390, 395))]
    others = [*runs("A", (120, 150, 190), first=4), *runs("B", (300, 220, 270), first=7)]
    assert compared([*flat, *others])["p_value"]["shown"]
    result = compared([*flat, *(Image(group, f"R{run}", value + sign * step) for group, first, value in (("A", 4, 200), ("B", 7, 300)) for run in range(first, first + 3)
                                for step in (5 * (run - first + 1) + .5 * (group == "B"),) for sign in (-1, 1))])
    assert noted(result) == [("no_variation", ["Mock", "A", "B"])]
    assert told(result)[0][0] == "No P value is given because the values of Mock, A and B are the same in every experiment"


def test_a_line_never_leaves_the_values_of_its_group():
    """Organoids on two days, each with a control in fewer runs that shows nothing, and taken with another setting: nothing is
    tested, and the line of the control lies on its values."""
    images = [*runs("Day1 Mock", [60, 60]), *runs("Day1 Infected", [300, 350, 500], gain=400), *runs("Day3 Mock", [60]), *runs("Day3 Infected", [700, 800, 1200], gain=400)]
    result = compared(images, contrasts=[["Day1 Infected", "Day1 Mock"], ["Day3 Infected", "Day3 Mock"]])
    of = {group: [row["value"] for row in result["unit_summary"] if row["condition"] == group] for group in result["spec"]["conditions"]}
    assert not result["p_value"]["shown"] and all(row["mean"] == pytest.approx(np.mean(of[row["condition"]])) for row in result["means"])
    assert noted(result) == [("groups_not_tested", ["Day1 Mock", "Day3 Mock"]), ("settings_differ", ["Day1 Infected", "Day3 Infected"])]
    # The means of the difference are those of the runs that hold both, and it has no size, because it was not compared.
    assert result["changes"][0]["mean_a"] == pytest.approx(np.mean(of["Day1 Infected"][:2])) and result["changes"][0]["change"] is None
    assert told(result)[0][0].startswith("No P value is given because Day1 Mock has 2 experiments and Day3 Mock has 1 experiment, and a P value needs 3; and in R1 and R2 not all images of Day1 Infected were")


@pytest.mark.parametrize("form", ["box", "violin"])
def test_a_summary_of_the_cells_holds_those_of_the_mean(tmp_path, form):
    """R4 has no drug and is pale: its cells are drawn, and are not in the box, the outline or their number."""
    result = compared([*runs("DMSO", [200, 220, 210, 900]), *runs("drug", [280, 300, 295])], control="DMSO",
                      plot={"kind": "superplot", "presentation": {"version": "1.0.0", "observations": form}})
    render_common_statistics(result, tmp_path, formats=("svg",))
    row = json.loads((tmp_path / "figure-data.json").read_text(encoding="utf-8"))["graphical_summary"][0]
    cells = [cell["value"] for cell in result["plot_data"] if cell["condition"] == "DMSO" and cell["experimental_unit"] != "R4"]
    assert (row["n_units"], row["observations"]) == (3, 6) == (3, len(cells))
    assert row["median"] == pytest.approx(np.median(cells)) if form == "box" else row["max"] == pytest.approx(max(cells))


def test_the_first_sentence_has_the_unit_of_an_amount_without_a_percentage():
    """There is no percentage of a group near zero."""
    result = compared([Image("DMSO", None, value, culture=str(index)) for index, value in enumerate((1, 2, 600))] +
                      [Image("drug", None, value, culture=str(index)) for index, value in enumerate((1900, 2000, 2100))], control="DMSO")
    assert result["comparisons"][0]["change"]["kind"] == "plain" and result["comparisons"][0]["p_value"] == pytest.approx(stats.ttest_ind([1900, 2000, 2100], [1, 2, 600], equal_var=False).pvalue)
    assert re.search(r"was about 1,799 a\.u\. higher with drug than with DMSO", text.headline(result, "Brightness"))


# ---- Every sentence against the raw images ----

SEED, EXPERIMENTS = 20261225, 1200
GROUPS = ["DMSO", "Ax", "Bx", "Cx", "Dx"]
ONE, RUN = r"(?:DMSO|[A-D]x)", r"R\d"
PAIR = rf"{ONE} versus {ONE}"
NAMES, RUNS, PAIRS = (rf"({one}(?:(?:, | and ){one})*{end})" for one, end in ((ONE, ""), (RUN, ""), (PAIR, r"(?: and \d others)?")))
SIZE = r"([+−]?[\d.,]+)(%| times as high| a\.u\.?|)"
TESTS = {"welch-t": "Welch's t test", "paired-t": "paired t test", "mann-whitney-u": "Mann–Whitney U test", "wilcoxon": "Wilcoxon signed-rank test",
         "joined-welch-t": "Welch's t test of the changes from the group that joins the two", "brown-forsythe": "Brown–Forsythe analysis of variance",
         "block-anova": "analysis of variance with the experiments as blocks and the Greenhouse–Geisser correction",
         "kruskal-wallis": "Kruskal–Wallis test", "friedman": "Friedman test"}
SCALES = {"log": "the logarithms of the values", "plain": "the values"}


def random_images(rng):
    """Images of up to five groups in up to six experiments, with gaps and cultures of their own; or half of the groups in the
    first and half in the later experiments (two cell lines with runs of their own), the first group in all of them as well (a
    control for two batches) or not. A group can be a knock-out near zero, or many times dimmer or brighter than the others. What
    the files record is the same for all, or differs between groups, experiments, values or images."""
    names, count, halves = GROUPS[:int(rng.choice([1, 2, 2, 3, 3, 4, 5]))], int(rng.integers(1, 7)), str(rng.choice(["none"] * 5 + ["batches", "batches", "lines"]))
    keep, lone, free = float(rng.choice([1, 1, .85, .7])), float(rng.choice([0, 0, 0, .15, .4, 1])) * (halves == "none"), set(VALUES)
    days, effects = np.exp(rng.normal(size=count) * float(rng.choice([0, .1, .4]))), {name: float(rng.choice([1, 1, 1.2, 1.5])) for name in names}
    heights = {name: float(rng.choice([1] * 14 + [0, .08, 7])) for name in names}
    days[count // 2:] *= 1.6 if halves == "batches" else 1  # the later batch is brighter

    def recorded(*choices):
        by, found = int(rng.choice([0, 0, 1, 2, 3, 4])), {}
        return lambda *place: found.setdefault([(), place[:1], place[1:2], place[:2], place][by], choices[int(rng.integers(len(choices)))])

    gain, day = recorded(100, 100, 100, 400, 400, None), recorded("2026-03-02", "2026-03-03", "2026-03-04")
    bits, images = recorded("uint16", "uint16", "uint8") if rng.random() < .15 else lambda *_: "uint16", []
    for name, run in itertools.product(names, range(1, count + 1)):
        if rng.random() < keep and (halves == "none" or halves == "batches" and name == names[0] or (run > count / 2) == (names.index(name) % 4 > 1)):
            own = rng.random() < lone
            for place in ((name, run, number) for number in range(int(rng.choice([1, 1, 2])))):
                wanted = 260 * days[run - 1] * effects[name] * heights[name] * np.exp(rng.normal() * .06) + rng.normal() * 3
                free.remove(value := min(free, key=lambda value: (abs(value - wanted), value)))
                images.append(Image(name, None if own else f"R{run}", value, gain(*place), bits(*place), day(*place), str(run) if own else None))
    return images


def random_request(rng, names):
    roll, pairs = rng.random(), [list(pair) for pair in itertools.permutations(names, 2) if pair[0] > pair[1]]
    return {**({"control": names[0]} if roll < .6 else {"contrasts": [pair for pair in pairs if rng.random() < .5]} if roll < .85 else {}),
            "method": str(rng.choice(["automatic", "automatic", "automatic", "rank"])), "p_from": int(rng.choice([3, 3, 2]))}


def pairs_in(listed):
    return [tuple(pair.split(" versus ")) for pair in re.findall(PAIR, listed or "")]


class Raw:
    """What docs/methods.md says of these images, worked out from them alone (comparison_rules.py), and the claims of the sentences
    held against it."""

    def __init__(self, images, result, again):
        """``again``: the result for other images of the same request."""
        self.raw_images, self.again = images, again
        self.result, self.least, self.groups = result, result["spec"]["p_from"], result["spec"]["conditions"]
        of = defaultdict(list)
        for image in images:
            of[image.group, image.experiment or f"{image.group} {image.culture}"].append(image)
        units = [Unit(group, name, float(np.mean([image.value for image in own])), own[0].experiment) for (group, name), own in of.items()]
        self.images, self.count = of, Counter(group for group, _ in of)
        self.held = {group: {unit.block for unit in units if unit.group == group and unit.block} for group in self.groups}
        gains = {image: image.gain for image in images if image.gain is not None}
        self.rules = Rules(units, self.groups, scale="log", method=result["spec"]["method"], least=self.least, images=of,
                           ways={STORAGE: [{image: image.bits for image in images}], SETTINGS: [gains]})
        self.wanted = [tuple(pair) for pair in result["spec"]["contrasts"] or ()] or ([(group, result["spec"]["control"]) for group in self.groups if group != result["spec"]["control"]]
                                                                                       if result["spec"]["control"] else [(self.groups[1], self.groups[0])] if len(self.groups) == 2 and result["spec"]["contrasts"] is None else [])
        self.right = self.rules.answer(self.wanted)
        self.given, self.all, self.together = self.right.given, self.right.differences, self.right.together
        self.line = {group: np.mean([unit.value for unit in own]) for group, own in self.right.full.items()}
        self.pale = {(unit.group, unit.unit) for unit in units if unit not in self.right.full[unit.group]}
        self.turned = {pair for pair, own in self.given.items() if own.estimate * (self.line[pair[0]] - self.line[pair[1]]) < 0 and (own.scale == "plain" or not -.0005 < np.exp(own.estimate) - 1 < .0005)}
        self.apart = {group for group, own in self.right.full.items() if self.mixed(own)}
        self.turned = {pair for pair in self.turned if not {*pair} & self.apart}
        self.known = {group for (group, _), own in of.items() if any(image.gain is not None for image in own)}
        self.said = defaultdict(list)

    def mixed(self, units):
        """Whether the images of these values hold more than one type of numbers."""
        return len({image.bits for unit in units for image in self.images[unit.group, unit.unit]}) > 1

    def without_mean(self, listed, within):
        """The groups whose values lie on more than one scale; and whether such values are compared within the experiments."""
        assert {*self.names(listed)} == self.apart
        values = [[*own.first, *own.second] for own in self.all.values() if own.why is None and own.within]
        values += [[unit for group in self.together.core for unit in self.right.full[group]]] if self.together.groups is not None and self.together.test in ("friedman", "block-anova") else []
        assert bool(within) == any(map(self.mixed, values))
        self.said["without a mean"].append(listed)

    def names(self, listed):
        return re.findall(ONE, listed)

    # How the images were taken: what has to be said of a pair, by the kind of the sentence, with the experiments that it names.

    def to_say(self):
        found = defaultdict(set)
        for (a, b), own in (self.all or {(group, self.groups[0]): self.rules.pair(group, self.groups[0]) for group in self.groups[1:]}).items():
            if own.through:
                continue
            runs = frozenset(self.rules.named(SETTINGS, own, own.why == SETTINGS)) if own.within else frozenset()
            days = [self.a_day(pair) for pair in (zip(own.first, own.second, strict=True) if own.within else [[*own.first, *own.second]])]
            if own.why == STORAGE:
                found[STORAGE].add((a, b, frozenset()))
            if own.why == SETTINGS:
                found[SETTINGS].add((a, b, runs))
            elif runs:
                found["settings_differ_in_units"].add((a, b, runs))
            elif not own.within and self.rules.aside([SETTINGS], own):
                found["settings_differ_in_part"].add((a, b, frozenset()))
            if not any(days):
                found["days_differ"].add((a, b, frozenset()))
        if self.known:
            found["not_recorded"].update((a, b, frozenset()) for a in self.groups if a not in self.known for b in self.groups if b in self.known)
        return {code: own for code, own in found.items() if own}

    def on_average(self, value, group, other):
        self.said["on average"].append((group, other, float(value)))

    def a_day(self, units):
        """Whether the two groups of these values have a day in common."""
        days = defaultdict(set)
        for unit in units:
            days[unit.group] |= {image.day for image in self.images[unit.group, unit.unit]}
        return len(days) < 2 or bool(set.intersection(*days.values()))

    def taken(self, code, who, whom, inside=None):
        self.said[code].append((self.names(who), self.names(whom), frozenset(re.findall(RUN, inside or ""))))

    def partly(self, inside, who, whom, withheld):
        self.taken(SETTINGS if withheld else "settings_differ_in_units" if inside else "settings_differ_in_part", who, whom, inside)

    # The differences and the tests.

    def number(self, written, right):
        told_value = float(written.replace("−", "-").replace(",", ""))
        assert abs(told_value - right) <= (.0501 if abs(right) < 9.95 else .501 + .05 * abs(right) * (abs(right) < 10)), (written, right)

    def difference(self, a, b, value, behind, low, high, rest):
        own = self.all[a, b]
        kind, (right, *ends) = size(own)
        assert own.why is None and {"percent": "%", "times": " times as high", "plain": " a.u"}[kind] == behind.rstrip("."), (a, b, kind)
        given = (a, b) in self.given
        assert (low is not None) == (given and own.low is not None), (a, b)
        for written, exact in zip((value, low, high), (right, *ends), strict=True):
            if written is not None:
                self.number(written.rstrip("%"), exact)
        self.said["difference"].append((a, b))
        parts = [part for part in rest.split("; ") if part]
        assert bool(parts) == given
        if given:
            self.p_value(parts.pop(0), own.holm if len(self.given) > 1 else own.p)
            counts = tuple(len(self.right.full[group]) for group in (a, b))
            if own.through:
                assert self.names(re.fullmatch(rf"compared through {NAMES}, because too few experiments hold both", parts.pop())[1]) == [own.through] and len(self.held[a] & self.held[b]) < 3
                self.said["through"].append((a, b))
            elif counts != (len(own.first), len(own.second)):
                assert parts.pop() == (f"n = {len(own.first)} experiments that hold both" if own.within else f"n = {len(own.first)} and {len(own.second)}")
            assert not parts

    def p_value(self, written, right):
        if written == "P < 0.001":
            assert right < .001
        else:
            assert float(written.removeprefix("P = ")) == pytest.approx(right, rel=.051 if right < .1 else 0, abs=.00501 if right >= .1 else 0) and right >= .001 - 1e-9

    def tests(self, listed, holm):
        """The name of the test of every difference, and the scale."""
        assert (len(self.given) > 1) == bool(holm)
        right = {pair: TESTS[own.test] + ("" if own.test in ("mann-whitney-u", "kruskal-wallis", "friedman") else f" on {SCALES[own.scale if self.given else 'log']}")
                 for pair, own in (self.given or {(): self.together}).items()}
        if len({*right.values()}) == 1:
            assert listed == next(iter(right.values()))
            return
        found = {}
        for part in listed.split("; "):
            name, own = re.fullmatch(rf"(.+?) \({PAIRS}\)", part).groups()
            assert not found.keys() & {*pairs_in(own)}
            found.update(dict.fromkeys(pairs_in(own), name))
            if " others" in own:
                found.update({pair: name for pair, right_name in right.items() if right_name == name})
        assert found == right

    def all_together(self, listed, p, test):
        assert (self.groups if listed == "All groups" else self.names(listed)) == self.together.groups
        assert test == TESTS[self.together.test]
        if self.result["spec"]["method"] != "rank":
            self.p_value(p, self.together.p)
        self.said["together"].append(p)

    def named_in_methods(self, groups, test):
        """The first sentences of Methods name the test of all groups beside those of single differences."""
        assert self.given and (self.groups if groups == "All groups" else self.names(groups)) == self.together.groups and test == TESTS[self.together.test]
        self.said["named in Methods"].append(groups)

    def lowest(self, own):
        """The smallest P value of ranks with so many values, all of them different."""
        return 2 / 2 ** len(own.first) if own.within else 2 / math.comb(len(own.first) + len(own.second), len(own.first))

    def at_best(self, sentence, listed):
        n, lowest = re.fullmatch(r"With (.+) experiments a test of ranks never gives a P value below (.+)", sentence).groups()
        for pair in pairs_in(listed) or self.given:
            own = self.given[pair]
            assert n == (str(len(own.first)) if own.within else f"{len(own.first)} and {len(own.second)}") and float(lowest) >= .05
            assert float(lowest) == pytest.approx(self.lowest(own), rel=.005)
        self.said["ranks at best"].append(sentence)

    def other_way(self, a, b, scale, runs_):
        own = self.given[a, b]
        assert (a, b) in self.turned and bool(scale) != bool(runs_)
        first, second = (np.mean([unit.value for unit in side]) for side in (own.first, own.second))
        if scale:  # the plain means of the values compared stand the other way round already
            assert not own.through and own.estimate * (first - second) < 0
        else:
            assert {unit.unit for unit in self.right.full[a]} != {unit.unit for unit in self.right.full[b]} and (own.through or own.estimate * (first - second) >= 0 or first == pytest.approx(second))
        self.said["by the scale" if scale else "by experiments"].append((a, b))
        self.said["other way"].append((a, b))

    def pale_values(self, reason, listed):
        for part in listed.split("; "):
            names, group = re.fullmatch(rf"((?:R\d|{ONE} \d)(?:(?:, | and )(?:R\d|{ONE} \d))*) \(({ONE})\)", part).groups()
            for name in re.findall(rf"R\d|{ONE} \d", names):
                assert (group, name) in self.pale
                partners = {other for pair, own in self.all.items() if group in pair and own.why is None for other in (*pair, own.through or group)} | {*(self.together.core if group in self.together.core else ())}
                assert partners - {group}
                if reason.startswith("no group"):
                    assert not any(name in self.held[other] for other in partners - {group}), (group, name)
                elif reason.startswith("they are"):
                    third = re.fullmatch(rf"they are compared through ({ONE}), which has no value in the same experiment", reason)[1]
                    assert name not in self.held[third] and any(group in pair and own.through == third for pair, own in self.all.items())
                else:
                    assert self.together.test in ("friedman", "block-anova") and reason.startswith("a ") == (self.together.groups is None) and any(name not in self.held[other] for other in self.together.core)
                self.said["pale"].append((group, name))

    def hollow(self, listed, moved):
        """The values that the sentences about a part of the settings are about, and what changes without them: in an experiment those of
        both groups, of independent experiments those taken in another way than most (of two as usual, than the first)."""
        values = {(group, name) for own, others, runs_ in self.said["settings_differ_in_units"] for group in (*own, *others) for name in runs_}
        for own, others, _ in self.said["settings_differ_in_part"]:
            for a, b in itertools.product(own, others):
                units = [*(pair := self.all.get((a, b)) or self.rules.pair(a, b)).first, *pair.second]
                gains = {unit: Counter(image.gain for image in self.images[unit.group, unit.unit] if image.gain is not None) for unit in units}
                # An image without a record is taken for one like the others of its experiment.
                kinds = {unit: {gain: Fraction(count, sum(found.values())) for gain, count in found.items()} for unit, found in gains.items() if found}
                whole = {gain: sum(found.get(gain, 0) for found in kinds.values()) for gain in dict.fromkeys(gain for found in kinds.values() for gain in found)}
                usual = [gain for gain, part in whole.items() if part == max(whole.values())]
                apart = [{(unit.group, unit.unit) for unit, found in kinds.items() if 1 - found.get(most, 0) > least}
                         for most in usual for least in ([Fraction(1, 4)] if any(1 - found.get(most, 0) > Fraction(1, 4) for found in kinds.values()) else [0])]
                drawn = {(row["condition"], row["experimental_unit"]) for row in self.result["unit_summary"] if row["other_settings"]}
                values |= next(own for own in apart if own <= drawn)
        assert values == {(row["condition"], row["experimental_unit"]) for row in self.result["unit_summary"] if row["other_settings"]}
        names = sorted({name for _, name in values})
        assert listed == text._listed(names) and self.result["acquisition"]["units_with_other_settings"] == names
        kept = [image for image in self.raw_images if (image.group, image.experiment or f"{image.group} {image.culture}") not in values]
        without = [row for row in self.again(kept)["changes"] if row["change"]] if kept else []
        assert [row for row in self.result["without_other_settings"]["changes"] if row["change"]] == without
        told_of, more = re.findall(rf"([+−]?[\d.,]+)(%| times as high| a\.u\.?|) \(({ONE}) versus ({ONE})\)", moved or ""), re.search(r" and (\d+) others$", moved or "")
        assert len(told_of) + int(more[1] if more else 0) == len(without)
        for (written, _, a, b), row in zip(told_of, without, strict=False):
            assert (a, b) == (row["group_a"], row["group_b"])
            self.number(written, row["change"]["value"])
        self.said["hollow"].append(names)

    # Why something has no P value.

    def lacking(self, listed, least):
        assert {group: int(count) for group, count in re.findall(rf"({ONE}) has (\d) experiments?", listed)} == {
            group: self.count[group] for group in self.groups if self.count[group] < self.least} and int(least) == self.least
        self.said["lacking"].append(listed)

    def without(self, listed, right, kind):
        assert {*pairs_in(listed)} == {*right} or " others" in listed and {*pairs_in(listed)} <= {*right}
        self.said[kind].append(listed)

    def few_both(self, listed):
        few = [group for group in self.groups if self.count[group] < self.least]
        self.without(listed, [pair for pair, own in self.all.items() if own.why is None and own.size < self.least and not {*pair} & {*few}], "too few hold both")

    def no_spread(self, listed):
        self.without(listed, [pair for pair, own in self.all.items() if own.why is None and own.size >= self.least and own.p is None], "no spread")

    def nothing_chosen(self):
        assert not self.wanted
        self.said["none chosen"].append(())

    def way(self, way):
        ways = {own.within for own in self.given.values()} or {self.together.test in ("block-anova", "friedman")}
        assert way == {(True,): "within the experiments", (False,): "as independent"}.get(tuple(ways), "within the experiments, or as independent where too few hold both")
        assert len(ways) == 1 or all(len(self.held[a] & self.held[b]) < 3 for (a, b), own in self.given.items() if not own.within)


# Every clause that can be said, and the claim that it makes.
CLAUSES = [(re.compile(pattern), claim) for pattern, claim in [
    (rf"(?:[Ii]n {RUNS} )?[Nn]ot all images of {NAMES} were taken with the same settings of the microscope as those of {NAMES}(, so that a difference may come from the settings)?", Raw.partly),
    (rf"[Tt]he type of the numbers is not the same in all images of {NAMES} and of {NAMES}, so that their values can lie on different scales", lambda raw, *own: raw.taken(STORAGE, *own)),
    (rf"The type of the numbers is not the same in all images of {NAMES}, so that no mean is drawn for (?:it|them)(; the groups are compared within the experiments)?", Raw.without_mean),
    (rf"[Oo]n average ([\d.]+)% of the images of ({ONE}) were taken with other settings of the microscope than those of ({ONE})", Raw.on_average),
    (rf"{NAMES} (?:was|were) imaged on other days than {NAMES}", lambda raw, *own: raw.taken("days_differ", *own)),
    (rf"[Tt]he image files of {NAMES} record no settings of the microscope, those of {NAMES} do", lambda raw, *own: raw.taken("not_recorded", *own)),
    (rf"({ONE}) versus ({ONE}): {SIZE}(?: \(95% CI ([^ ]+) to ([^ ]+)\))?(.*)", Raw.difference),
    (r"Tests?: (.+?)(; P values adjusted for the number of comparisons \(Holm\), confidence intervals not adjusted)?$", Raw.tests),
    (rf"(All groups|{NAMES[1:-1]}) together: (P [=<] [\d.e-]+) \((.+)\)", Raw.all_together),
    (rf"In the figure the means of ({ONE}) and ({ONE}) stand the other way round, because (?:the difference is calculated from (the logarithms of the values), and the lines are plain means|the two also have (values in different experiments))", Raw.other_way),
    (r"Drawn pale and not compared, because (no group that they are compared with has a value in the same experiment|they are compared through \S+ which has no value in the same experiment|(?:the|a) test of all groups uses only the experiments that hold all of them): (.+)", Raw.pale_values),
    (rf"((?:{ONE} has \d experiments?(?:, | and )?)+), and a P value needs (\d)", Raw.lacking),
    (rf"too few experiments hold both groups \({PAIRS}\)", Raw.few_both),
    (rf"the values, or the changes, are the same in every experiment \({PAIRS}\)", Raw.no_spread),
    (r"no group holds more than one experiment", lambda raw: max(raw.count.values()) < 2 or pytest.fail("one experiment")),
    (r"there is one group", lambda raw: len(raw.count) == 1 or pytest.fail("one group")),
    (r"no groups were chosen to be compared", Raw.nothing_chosen),
    (rf"the values of {NAMES} are the same in every experiment", lambda raw, listed: all(len({unit.value for unit in raw.rules.of[group]}) == 1 for group in raw.names(listed)) or pytest.fail("the same")),
    (r"the images of some groups hold another type of numbers than those of others, so that their values can lie on different scales|some groups were imaged with other settings of the microscope than others, so that a difference may come from the settings", lambda raw: any(
        raw.rules.pair(a, b).why for a, b in itertools.combinations(raw.groups, 2)) or pytest.fail("taken alike")),
    (r"fewer than (\d) experiments hold all groups", lambda raw, least: len(set.intersection(*raw.held.values())) < int(least) or pytest.fail("hold all")),
    (r"The groups were compared (.+?) \((.+)\)(; P values were adjusted for the number of comparisons \(Holm\), confidence intervals were not)?$",
     lambda raw, way, tests, holm: (raw.way(way), raw.tests(tests, holm))),
    (r"(.+) together were compared by the (.+)", Raw.named_in_methods),
    (r"(With (?:\d experiments|\d and \d experiments) a test of ranks never gives a P value below [\d.]+)(?: \((.+)\))?", Raw.at_best),
    (r"The values of (.+?) are drawn hollow(?:; without them the differences? would be (.+))?", Raw.hollow)]]


def check(raw, sentence):
    """Every clause of a sentence is one that this test knows, and its claim is true."""
    rest = re.sub(r"^(?:No (?:P value is given|hypothesis test was calculated)|Without a P value,) because ", "", sentence)
    if sentence.startswith("No "):
        assert not raw.given and raw.together.groups is None
    while rest:
        for pattern, claim in CLAUSES:
            if found := pattern.match(rest):
                break
        else:
            pytest.fail(f"a clause that no claim is known of: {rest}")
        claim(raw, *found.groups())
        rest = re.sub(r"^; (?:and )?", "", rest[found.end():])


def check_saved(raw, result):
    """The saved numbers, before any word is made of them."""
    rows, changes = ({(row["group_a"], row["group_b"]): row for row in result[key]} for key in ("comparisons", "changes"))
    assert rows.keys() == raw.given.keys() and changes.keys() == raw.all.keys()
    for pair, own in raw.all.items():
        change, (kind, right) = changes[pair]["change"], size(own)
        means = [None if raw.mixed(side) else pytest.approx(np.mean([unit.value for unit in side])) for side in (own.first, own.second)]
        assert [changes[pair]["mean_a"], changes[pair]["mean_b"]] == means and ("mean_missing_reason" in changes[pair]) == (None in means)
        assert (change is None) == (own.why is not None) and changes[pair]["through"] == ([own.through] if own.through else [])
        if change is not None:
            right = right if pair in raw.given else [right[0], None, None]
            assert change["kind"] == kind and [change["value"], change["low"], change["high"]] == [None if value is None else pytest.approx(value, rel=1e-7, abs=1e-7) for value in right]
        if pair in rows:
            assert (rows[pair]["p_value"], rows[pair]["p_holm"], rows[pair]["n_a"], rows[pair]["n_b"]) == (pytest.approx(own.p, rel=1e-6), pytest.approx(own.holm, rel=1e-6), len(own.first), len(own.second))
            assert result["spec"]["method"] == "rank" or change["low"] is None or (rows[pair]["p_value"] < .05) == (not change["low"] <= (kind == "times") <= change["high"])
    assert {row["condition"]: row["mean"] for row in result["means"]} == {group: None if group in raw.apart else pytest.approx(value) for group, value in raw.line.items()}
    assert {(row["condition"], row["experimental_unit"]) for row in result["unit_summary"] if not row["compared"]} == raw.pale
    assert [row["experimental_units"] for row in result["counts"]] == [len(raw.right.full[group]) for group in raw.groups]


def check_all(images, result, again):
    """The sentences of a comparison are true, and none is missing."""
    raw = Raw(images, result, again)
    check_saved(raw, result)
    legend, methods = told(result)
    for sentence in legend:
        check(raw, sentence)
    said = {code: {(a, b, inside) for own, others, inside in raw.said[code] for a in own for b in others} for code in (STORAGE, SETTINGS, "settings_differ_in_units", "settings_differ_in_part", "days_differ", "not_recorded")}
    assert {code: own for code, own in said.items() if own} == raw.to_say()
    assert len(raw.said["without a mean"]) == bool(raw.apart)
    shifts = {own[:2]: own[3] for own in raw.rules.shifts(raw.all or [(group, raw.groups[0]) for group in raw.groups[1:]])}
    assert {(group, other): value for group, other, value in raw.said["on average"]} == {pair: pytest.approx(value, abs=.51 if value > 9.9 else .051) for pair, value in shifts.items()}
    assert {*raw.said["difference"]} == ({*raw.given} or {pair for pair, own in raw.all.items() if own.why is None and raw.together.groups is None})
    assert {*raw.said["other way"]} == raw.turned and {*raw.said["pale"]} == raw.pale and bool(raw.said["together"]) == (raw.together.groups is not None)
    assert bool(raw.said["hollow"]) == any(row["other_settings"] for row in result["unit_summary"]) == bool(raw.said["settings_differ_in_units"] or raw.said["settings_differ_in_part"])
    # Every group with too few is named, and every wanted difference has its P value or its reason.
    few, codes = {group for group in raw.groups if raw.count[group] < raw.least}, {note["code"] for note in result["notes"]}
    assert not few or raw.said["lacking"] or codes & {"one_unit"} or result["p_value"]["reason"] in ("one_group", "none_chosen")
    for pair, own in raw.all.items():
        if pair not in raw.given and not {*pair} & few:
            assert own.why or raw.said["too few hold both" if own.size < raw.least else "no spread"], pair
    # Stars never stand on a bracket whose lines stand the other way round without the size of the difference.
    for bracket in text.test_annotations(result, raw.groups, "stars").brackets:
        assert (bracket.right, bracket.left) not in raw.turned or re.fullmatch(r"(?:Δ = )?[+−]?[\d.,]+(?:%| times|), (\*+|n\.s\.)", bracket.lines[-1]) or len(raw.given) == 1
    # Methods say the same; and the first sentence of the legend that the numbers do.
    assert {sentence for sentence in legend if not re.match(rf"{PAIR}|Tests?:|.+ together:|No P value is given|With \d", sentence)} <= {*methods}
    raw.said.pop("ranks at best", None)
    for sentence in re.split(r"\. (?=With \d|[^.;]+ together were compared by)", re.search(r"(?:The groups were compared|No hypothesis test was calculated).*", methods[2])[0]):
        check(raw, sentence)
    assert bool(raw.said["named in Methods"]) == (bool(raw.given) and raw.together.groups is not None)
    assert bool(raw.said["ranks at best"]) == any(own.test in ("wilcoxon", "mann-whitney-u") and raw.lowest(own) >= .05 for own in raw.given.values())
    for a, b, freedom in re.findall(rf"^({ONE}) versus ({ONE}): .+? \(([\d.e+]+) degrees of freedom\)", "\n".join(methods), re.MULTILINE):
        assert float(freedom) == pytest.approx(raw.given[a, b].freedom, rel=.006)
    if first := text.headline(result, "Brightness"):
        (pair, own), = raw.given.items()
        assert ("did not differ clearly" in first) == (own.p >= .05) and (" higher " in first or "times as large" in first or own.estimate < 0 or own.p >= .05 or "differed between" in first)
        raw.said["first sentence"].append(pair)
    # The lines of the screen name the same groups and experiments, in the order of the request.
    notes = {note["code"]: (note["conditions"], note["units"]) for note in result["notes"]}
    for code, own in raw.to_say().items():
        runs_named = sorted({run for item in result["acquisition"]["differences"] if item["code"] == code for run in item["units"]}) if code == "settings_differ_in_part" else sorted({run for *_, inside in own for run in inside})
        assert notes[code] == ([group for group in raw.groups if group in {a for a, *_ in own}], runs_named)
    assert few <= {group for code in ("units_needed", "groups_not_tested") for group in notes.get(code, ([], []))[0]} or "one_unit" in notes or result["p_value"]["reason"] == "one_group"
    return Counter(code for code, own in raw.said.items() if own)


def test_every_sentence_is_true_of_the_raw_images(monkeypatch):
    """The settings, the days, the bits, n, the means, the sizes, the P values, the pale values and every reason, for a thousand
    random experiments."""
    # statsmodels empties the memory at every correction, which takes longer than all the arithmetic.
    monkeypatch.setattr(gc, "collect", lambda *_: 0)
    seen = Counter()
    for number in range(EXPERIMENTS):
        rng = np.random.default_rng([SEED, number])
        images = random_images(rng)
        if not images:
            continue
        names = list(dict.fromkeys(image.group for image in images))
        asked = random_request(rng, names)
        result = compared(images, names, **asked)
        try:
            seen += check_all(images, result, lambda kept, names=names, asked=asked: compared(kept, names, **asked))
        except (AssertionError, pytest.fail.Exception, KeyError, AttributeError) as error:
            raise AssertionError("\n".join([f"experiment {number} of seed {SEED}: {error!r}", str(asked), *map(str, images), *told(result)[0]])) from error
    # Every kind of sentence was there to be judged.
    assert all(seen[code] > 2 for code in (STORAGE, SETTINGS, "settings_differ_in_units", "settings_differ_in_part", "days_differ", "not_recorded", "pale", "hollow", "other way", "through", "together", "on average",
                                           "lacking", "too few hold both", "difference", "first sentence", "none chosen", "by experiments", "by the scale")), seen
