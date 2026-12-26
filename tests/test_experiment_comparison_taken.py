"""Region comparison 3.0.0 where images were not all taken alike: what is compared with what, and what the figure says of it.

First the shapes that once gave a wrong answer or an untrue sentence, by hand; then every sentence of the legend and Methods
against the raw images of random experiments. The numbers are written by hand or drawn at random; no image is imitated."""
import gc
import itertools
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction

import numpy as np
import pytest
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
VALUES = [*range(60, 660, 5), *range(700, 2300, 50)]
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
def test_two_batches_never_meet_through_the_control(respect):
    """The control in six experiments, A in the first three and B in the others, which were taken in another way. A and B share
    no experiment, and the control was taken like both of them: each is compared with it in its own experiments, and the two
    neither with each other nor in a test of all groups. Files with other bits have no common mean of the control at all."""
    days = [100, 112, 95, 400, 455, 390]
    values = {"DMSO": days, "A": [day * 1.2 + index for index, day in enumerate(days[:3])], "B": [None] * 3 + [day * 1.2 - 2 * index for index, day in enumerate(days[3:])]}
    units = [Unit(group, f"{group}{index}", float(value), f"run {index}") for group, own in values.items() for index, value in enumerate(own) if value is not None]
    taken = Taken({(unit.group, unit.unit): [unit.unit] for unit in units}, {respect: [{unit.unit: int(unit.unit[-1]) < 3 for unit in units}]})
    found = compare_units(units, list(values), contrasts=[("A", "DMSO"), ("B", "DMSO"), ("B", "A")], taken=taken)
    assert (found["omnibus"], found["omnibus_state"]) == (None, respect) and {"group_a": "B", "group_b": "A", "reason": respect} in found["withheld"]
    assert ("B", ["A"]) in [(item["conditions"][0], item["others"][-1:]) for item in found["taken"] if item["code"] == respect and "A" in item["others"]]
    if respect == STORAGE:
        assert found["comparisons"] == [] and len(found["withheld"]) == 3
        return
    assert [(row["group_a"], row["test"], row["n_a"]) for row in found["comparisons"]] == [("A", "paired-t", 3), ("B", "paired-t", 3)]
    for row, own, control in zip(found["comparisons"], (values["A"], values["B"][3:]), (days[:3], days[3:]), strict=True):
        assert row["p_value"] == pytest.approx(stats.ttest_rel(own, control).pvalue)
        assert found["changes"][row["group_a"], "DMSO"].mean_b == pytest.approx(np.mean(control))


def test_the_images_of_other_days_never_turn_a_difference_round(tmp_path):
    """The control in ten experiments, A in the first five and a fifth higher in each; the later images of the control were taken
    with another setting. Side by side A would be about half as bright."""
    days = [200, 230, 185, 215, 240, 800, 900, 750, 850, 950]
    result = compared([*runs("DMSO", days[:5]), *runs("DMSO", days[5:], 6, gain=400), *runs("A", [day * 1.2 + 5 * index for index, day in enumerate(days[:5])])], control="DMSO")
    row, = result["comparisons"]
    assert (row["test"], row["n_a"], row["n_b"]) == ("paired-t", 5, 5) and 15 < row["percent_change"] < 30 and row["ci_low"] > 0
    assert [unit["compared"] for unit in result["unit_summary"]].count(False) == 5 and noted(result) == [("units_not_compared", ["DMSO"])]
    # With the same setting everywhere more than one value in five would be set aside: then all count, as independent ones.
    alike = compared([*runs("DMSO", days), *runs("A", [day * 1.2 for day in days[:5]])], control="DMSO")
    assert alike["comparisons"][0]["test"] == "welch-t" and alike["counts"][0]["experimental_units"] == 10


def test_every_difference_that_was_taken_differently_in_part_is_named():
    """A was mostly imaged with other settings than B; each of them is half like the control, and has a P value against it."""
    images = [Image(group, f"R{run}", value * (1 + .1 * run) + 5 * index, gain) for run in (1, 2, 3)
              for group, value, gains in (("DMSO", 200, (100, 400)), ("A", 300, (400, 400)), ("B", 150, (100, 100))) for index, gain in enumerate(gains)]
    result = compared(images, control="DMSO")
    assert [row["group_a"] for row in result["comparisons"]] == ["A", "B"] and result["omnibus"] is None
    for sentences in told(result):
        assert "B was mostly imaged with other settings of the microscope than A; no P value compares B with A" in sentences
        assert "In R1, R2 and R3 the images of A and B were not all taken with the same settings of the microscope as those of DMSO" in sentences


def test_no_sentence_denies_a_p_value_that_is_there():
    """C is in files with other bits; the control and A are compared, and only of C it is said that nothing compares it."""
    result = compared([*runs("DMSO", [200, 220, 210]), *runs("A", [280, 300, 295]), *runs("C", [90, 101, 95], bits="uint8")], control="DMSO")
    assert [row["group_a"] for row in result["comparisons"]] == ["A"] and result["omnibus"] is None
    for sentences in told(result):
        assert "The images of C are not all stored with the same number of bits as those of DMSO and A; no P value compares C with DMSO or A" in sentences


def test_why_a_value_is_pale_is_true_for_a_test_of_all_groups_alone():
    """R5 holds A and B and counts for them; R6 holds A alone."""
    result = compared([*runs("A", [200, 215, 190, 230, 210, 250]), *runs("B", [240, 262, 231, 270, 255]), *runs("C", [300, 311, 280, 322])])
    assert (result["spec"]["omnibus"], result["omnibus"]["group_sizes"], result["comparisons"]) == ("block-anova", [5, 5, 4], [])
    legend, methods = told(result)
    assert "Drawn pale and not part of the test, because no group tested against it has a value in the same experiment: R6 (A)" in legend
    assert "The groups were compared within the experiments: experiments that lacked a group counted for the groups they held" in methods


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
    assert "Infected was mostly imaged with other settings of the microscope than Mock" in said
    assert ("fewer than 3 experiments" in said or "no group holds more than one experiment" in said) == (min(runs_of) < 3)


def test_the_group_whose_equal_values_leave_no_test_is_named():
    """With a spread for every group all of them can be tested together only when each has one."""
    images = [*runs("Mock", (380, 375, 370)), *runs("Mock", (385, 390, 395)), *runs("A", (120, 150, 190), first=4), *runs("B", (300, 220, 270), first=7)]
    result = compared(images, method="separate-variance")
    assert noted(result) == [("no_variation", ["Mock"])] and told(result)[0][0] == "No P value is given because the values of Mock are the same in every experiment"
    assert compared(images)["p_value"]["shown"]


def test_a_line_never_leaves_the_values_of_its_group():
    """Organoids on two days, each with a control in fewer runs that shows nothing, and taken with another setting: nothing is
    tested, and the line of the control lies on its values."""
    images = [*runs("Day1 Mock", [60, 60]), *runs("Day1 Infected", [300, 350, 500], gain=400), *runs("Day3 Mock", [60]), *runs("Day3 Infected", [700, 800, 1200], gain=400)]
    result = compared(images, contrasts=[["Day1 Infected", "Day1 Mock"], ["Day3 Infected", "Day3 Mock"]])
    of = {group: [row["value"] for row in result["unit_summary"] if row["condition"] == group] for group in result["spec"]["conditions"]}
    assert not result["p_value"]["shown"] and all(row["mean"] == pytest.approx(np.mean(of[row["condition"]])) for row in result["means"])
    assert noted(result) == [("groups_not_tested", ["Day1 Mock", "Day3 Mock"]), ("settings_differ", ["Day1 Infected", "Day3 Infected"])]
    # What is said of the difference is that of the runs that hold both, not of the lines.
    assert result["changes"][0]["mean_a"] == pytest.approx(np.mean(of["Day1 Infected"][:2])) and "difference within the experiments" in told(result)[0][0]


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
    result = compared([Image("DMSO", None, value, culture=str(index)) for index, value in enumerate((60, 65, 600))] +
                      [Image("drug", None, value, culture=str(index)) for index, value in enumerate((1900, 2000, 2100))], control="DMSO")
    assert result["comparisons"][0]["percent_change"] is None
    assert re.search(r"was about 1,7\d\d a\.u\. higher with drug than with DMSO", text.headline(result, "Brightness"))


# ---- Every sentence against the raw images ----

SEED, EXPERIMENTS = 20261225, 300
GROUPS = ["DMSO", "Ax", "Bx", "Cx", "Dx"]
ONE, RUN = r"(?:DMSO|[A-D]x)", r"R\d"
NAMES, RUNS, PAIRS = (rf"({one}(?:(?:, | and | or ){one})*{end})" for one, end in (
    (ONE, r"(?:(?: and| or the) \d other groups)?"), (RUN, ""), (rf"{ONE} versus {ONE}", "")))


def random_images(rng):
    """Images of up to five groups in up to six experiments, with gaps and cultures of their own; or half of the groups in the
    first and half in the later experiments (two cell lines with runs of their own), the first group in all of them as well (a
    control for two batches) or not. What the files record is the same for all, or differs between groups, experiments, values
    or images."""
    names, count, halves = GROUPS[:int(rng.choice([1, 2, 2, 3, 3, 4, 5]))], int(rng.integers(1, 7)), str(rng.choice(["none"] * 5 + ["batches", "batches", "lines"]))
    keep, lone, free = float(rng.choice([1, 1, .85, .7])), float(rng.choice([0, 0, 0, .15, .4, 1])) * (halves == "none"), set(VALUES)
    levels, effects = 260 + rng.normal(size=count) * float(rng.choice([0, 20, 90])), {name: float(rng.choice([0, 0, 40, 120])) for name in names}
    levels[count // 2:] += 150 * (halves == "batches")  # the later batch is brighter

    def recorded(*choices):
        by, found = int(rng.choice([0, 0, 1, 2, 3, 4])), {}
        return lambda *place: found.setdefault([(), place[:1], place[1:2], place[:2], place][by], choices[int(rng.integers(len(choices)))])

    gain, day = recorded(100, 100, 100, 400, 400, None), recorded("2026-03-02", "2026-03-03", "2026-03-04")
    bits, images = recorded("uint16", "uint16", "uint8") if rng.random() < .1 else lambda *_: "uint16", []
    for name, run in itertools.product(names, range(1, count + 1)):
        if rng.random() < keep and (halves == "none" or halves == "batches" and name == names[0] or (run > count / 2) == (names.index(name) % 4 > 1)):
            own = rng.random() < lone
            for place in ((name, run, number) for number in range(int(rng.choice([1, 1, 2])))):
                wanted = levels[run - 1] + effects[name] + rng.normal() * 15
                free.remove(value := min(free, key=lambda value: (abs(value - wanted), value)))
                images.append(Image(name, None if own else f"R{run}", value, gain(*place), bits(*place), day(*place), str(run) if own else None))
    return images


def random_request(rng, names):
    roll, pairs = rng.random(), [list(pair) for pair in itertools.permutations(names, 2) if pair[0] > pair[1]]
    return {**({"control": names[0]} if roll < .6 else {"contrasts": [pair for pair in pairs if rng.random() < .5]} if roll < .85 else {}),
            "method": str(rng.choice(["automatic", "automatic", "separate-variance", "rank"])), "p_from": int(rng.choice([3, 3, 2]))}


class Raw:
    """What docs/methods.md says of these images, worked out from them alone, and the claims of the sentences held against it."""

    def __init__(self, images, result, again):
        """``again``: the result for other images of the same request."""
        self.images, self.again = images, again
        self.result, self.least, self.groups = result, result["spec"]["p_from"], result["spec"]["conditions"]
        self.of = {group: defaultdict(list) for group in self.groups}
        for image in images:
            self.of[image.group][image.experiment or f"{image.group} {image.culture}"].append(image)
        self.held = {group: {name for name, own in units.items() if own[0].experiment} for group, units in self.of.items()}
        self.value = {(group, name): np.mean([image.value for image in own]) for group, units in self.of.items() for name, own in units.items()}
        self.full = {(row["condition"], row["experimental_unit"]) for row in result["unit_summary"] if row["compared"]}
        self.line = {group: np.mean([value for key, value in self.value.items() if key[0] == group and key in self.full]) for group in self.groups if self.of[group]}
        self.rows = {(row["group_a"], row["group_b"]): row for row in result["comparisons"]}
        self.changes = {(row["group_a"], row["group_b"]): row for row in result["changes"]}
        self.together = result["omnibus"]["conditions"] if result["omnibus"] else []
        self.against = {group: {other for pair in [*self.rows, self.together] if group in pair for other in pair if other != group} for group in self.groups}
        self.said = defaultdict(list)

    def names(self, listed, own=()):
        """The groups of a list; a long one is shortened to its first and the number of the others."""
        return [group for group in self.groups if group not in own] if "other groups" in listed else re.findall(ONE, listed)

    def shared(self, *groups):
        return set.intersection(*(self.held[group] for group in groups))

    # How two groups are compared where their images differ, and what part of them was taken alike.

    def differ(self, a, b, what):
        return len({getattr(image, what) for group in (a, b) for own in self.of[group].values() for image in own} - {None}) > 1

    def alike(self, a, b, what="gain"):
        """By experiment where the two are compared within these, else under the name ""."""
        def shares(units, what):
            known = [own for unit in units if (own := [getattr(image, what) for image in unit if getattr(image, what) is not None])]
            return {kind: sum(Fraction(own.count(kind), len(own)) for own in known) / len(known) for kind in {kind for own in known for kind in own}}

        def part(what, name=""):
            first, second = (shares([units[name]] if name else units.values(), what) for units in (self.of[a], self.of[b]))
            return sum(min(share, second.get(kind, 0)) for kind, share in first.items()) if first and second else 1

        both, few = sorted(self.shared(a, b)), min(len(self.of[a]), len(self.of[b]))
        within = len(both) > 2 or both and (few < 2 or self.differ(a, b, "bits")) or len(both) == 2 and (few < 3 or part("gain") < Fraction(1, 2))
        return {name: part(what, name) for name in both} if within else {"": part(what)}

    def expected(self, a, b):
        """What has to be said of the settings of two groups: None, "mostly", or "partly" with the experiments."""
        parts = self.alike(a, b)
        if max(parts.values()) < Fraction(1, 2):
            return "mostly"
        apart = {name for name, part in parts.items() if part < 1} if "" not in parts else {""} if self.differ(a, b, "gain") else set()
        return ("partly", frozenset(apart - {""})) if apart else None

    # What the sentences claim.

    def say(self, code, who, whom, inside=None):
        own = self.names(who)
        others, runs_ = self.names(whom, own), set(re.findall(RUN, inside or ""))
        self.said[code].append((own, others, runs_))
        return [(a, b) for a in own for b in others], runs_

    def mostly(self, who, whom, *uncompared):
        for pair in self.say("settings_differ", who, whom)[0]:
            assert self.expected(*pair) == "mostly"
            self.uncompared(pair, *uncompared)

    def partly(self, inside, who, whom):
        pairs, runs_ = self.say("settings_differ_in_units" if inside else "settings_differ_in_part", who, whom, inside)
        assert all(self.expected(*pair) == ("partly", runs_) for pair in pairs)

    def bits(self, who, whom, *uncompared):
        for pair in self.say("storage_differs", who, whom)[0]:
            assert self.differ(*pair, "bits")
            self.uncompared(pair, *uncompared)

    def uncompared(self, pair, who=None, whom=None):
        if who is not None:
            assert pair[0] in self.names(who) and pair[1] in self.names(whom, self.names(who))
        assert pair not in self.rows and pair[::-1] not in self.rows and not {*pair} <= {*self.together}

    def days(self, who, whom):
        for a, b in self.say("days_differ", who, whom)[0]:
            days = [[{image.day for image in units[name]} for units in (self.of[a], self.of[b])] for name in self.shared(a, b)]
            assert not any(first & second for first, second in days or [[{image.day for own in self.of[group].values() for image in own} for group in (a, b)]])

    def unrecorded(self, who, whom):
        pairs, _ = self.say("not_recorded", who, whom)
        known = {group for group in self.groups if any(image.gain for own in self.of[group].values() for image in own)}
        assert all(a not in known and b in known for a, b in pairs)

    def difference(self, a, b, kind, rest):
        row = self.rows.get((a, b)) or self.changes[a, b]
        within, value, both = row.get("test") in text.WITHIN, row["mean_a"] - row["mean_b"], self.shared(a, b)
        drawn = self.line[a] - self.line[b]
        own = [[self.value[group, name] for name in (sorted(both) if within else self.of[group])] for group in (a, b)]
        if (a, b) in self.rows and [len(values) for values in own] == [row["n_a"], row["n_b"]] and (row["test"] != "block-anova-t" or row["n_a"] == len(both) == row["n_b"]):
            assert value == pytest.approx(np.mean(own[0]) - np.mean(own[1])) and row["mean_b"] == pytest.approx(np.mean(own[1]))
            if row["test"] in ("paired-t", "welch-t"):
                test = stats.ttest_rel(*own) if within else stats.ttest_ind(*own, equal_var=False)
                assert row["p_value"] == pytest.approx(test.pvalue, rel=1e-6, abs=1e-12)
        size, percent, told = re.match(r"([+−]?[\d.,]+)(%?)(.*)", rest).groups()
        told_value, right = float(size.replace("−", "-").replace(",", "")), 100 * value / row["mean_b"] if percent else value
        assert abs(told_value - right) <= max(.06 if abs(right) < 9.9 else .6, 0 if percent else .01 * abs(right))
        assert (kind == "within the experiments ") == (kind != "of " and drawn != pytest.approx(value))
        if percent:
            assert (f"the mean of {b} in the experiments compared" in told) == (self.line[b] != pytest.approx(row["mean_b"]))
            assert "the mean of" not in told or f"the mean of {b}" in told
        if (a, b) in self.rows:
            under = tuple(sum(key[0] == group for key in self.full) for group in (a, b))
            hold, two = re.search(r"; n = (\d+) experiments that hold both$", told), re.search(r"; n = (\d+) and (\d+)$", told)
            assert (int(hold[1]) == len(both) == row["n_a"] == row["n_b"]) if hold else ((row["n_a"], row["n_b"]) == (tuple(map(int, two.groups())) if two else under))

    def not_the_lines(self, listed, both):
        named = {tuple(pair.split(" versus ")) for pair in re.findall(rf"{ONE} versus {ONE}", listed or "")} or {*self.rows}
        assert named == {pair for pair, row in self.rows.items() if self.line[pair[0]] - self.line[pair[1]] != pytest.approx(row["mean_a"] - row["mean_b"])}
        assert not both or all(self.rows[pair]["n_a"] == self.rows[pair]["n_b"] == len(self.shared(*pair)) for pair in named)
        self.said["not the lines"].append(named)

    def other_way(self, both, a, higher, b, lower, reason):
        assert {higher, lower} == {"higher", "lower"} and (self.line[a] < self.line[b]) == (higher == "higher") == (self.rows[a, b]["mean_a"] > self.rows[a, b]["mean_b"])
        assert not both or self.rows[a, b]["n_a"] == self.rows[a, b]["n_b"] == len(self.shared(a, b))
        for own, lacking in re.findall(rf"({ONE}) also has experiments without ({ONE})", reason):
            assert any(name not in self.held[lacking] for group, name in self.full if group == own)
        self.said["other way"].append((a, b))

    def pale(self, part, every, listed):
        for name, group in (found := re.findall(r"((?:R|[A-Z]\w+ )\d) \((\w+)\)", listed)):
            assert (group, name) in self.value and (group, name) not in self.full and (part == "test") == bool(self.against[group])
            # Without a wanted difference, or where it rests on this value, it is the comparison of all groups together, which can lack a P value.
            partners = self.against[group] or {other for pair in self.changes if group in pair for other in pair if other != group} or {*self.groups} - {group}
            if self.result["method_settings"]["omnibus_untested"] == "units_needed":
                partners = partners | {other for other in self.groups if len(self.of[other]) > 1 and other != group}
            beside = {other for other in (self.against[group] or {*self.groups} - {group}) if name in self.held[other]}
            assert not beside if every == "no" else beside and any(name not in self.held[other] for other in partners)
        self.said["pale"] += [(group, name) for name, group in found]

    def hollow(self, listed, moved):
        """The values that the sentences about a part of the settings are about, and what changes without them: in an experiment
        those of both groups, of independent experiments those taken in another way than most (of two as usual, than the first)."""
        values = {(group, name) for own, others, runs_ in self.said["settings_differ_in_units"] for group in (*own, *others) for name in runs_}
        for own, others, _ in self.said["settings_differ_in_part"]:
            kinds = {(group, name): known for group in (*own, *others) for name, images in self.of[group].items() if (known := [image.gain for image in images if image.gain])}
            most = max((100, 400), key=lambda kind, kinds=kinds: sum(Fraction(known.count(kind), len(known)) for known in kinds.values()))
            values |= {key for key, known in kinds.items() if {*known} != {most}}
        assert values == {(row["condition"], row["experimental_unit"]) for row in self.result["unit_summary"] if row["other_settings"]}
        names = sorted({name for _, name in values})
        assert listed == text._listed(names) and self.result["acquisition"]["units_with_other_settings"] == names
        kept = [image for image in self.images if (image.group, image.experiment or f"{image.group} {image.culture}") not in values]
        without = self.again(kept)["changes"] if kept else []
        told, more = re.findall(rf"([+−]?\d[\d.,]*)(%?)[^,(]*\(({ONE}) versus ({ONE})\)", moved or ""), re.search(r" and (\d+) others$", moved or "")
        assert self.result["without_other_settings"]["changes"] == without and len(told) + int(more[1] if more else 0) == len(without)
        for (size, percent, a, b), row in zip(told, without, strict=False):
            right = row["percent_change"] if percent else row["mean_a"] - row["mean_b"]
            assert (a, b) == (row["group_a"], row["group_b"]) and abs(float(size.replace("−", "-").replace(",", "")) - right) <= max(.6, .01 * abs(right))
        self.said["hollow"].append(names)

    def few(self, listed, least):
        assert {*self.names(listed)} == {group for group in self.groups if len(self.of[group]) < int(least)} and int(least) == self.least

    def few_both(self, least, a, b):
        assert len(self.shared(a, b)) < int(least) == self.least

    def flat(self, *pairs):
        """Whether the values, or the changes, are the same in every experiment for one of these pairs."""
        def same(values):
            return len({round(value, 9) for value in values}) == 1
        return any(same([self.value[a, name] - self.value[b, name] for name in self.shared(a, b)]) or all(same([self.value[group, name] for name in self.of[group]]) for group in (a, b))
                   for a, b in pairs)

    def all_the_same(self, listed):
        if listed is None:
            assert self.flat(*(self.changes or itertools.combinations(self.groups, 2)))
        else:  # a test with a spread for every group
            assert self.names(listed) == [group for group in self.groups if len({round(self.value[group, name], 9) for name in self.of[group]}) == 1 and len(self.of[group]) > 1]

    def one_by_one(self, listed, why):
        for pair in (tuple(pair.split(" versus ")) for pair in re.findall(rf"{ONE} versus {ONE}", listed)):
            assert pair not in self.rows and (len(self.shared(*pair)) < self.least if why.startswith("too few") else self.flat(pair))

    def not_tested(self, listed):
        assert {group: int(count) for group, count in re.findall(rf"({ONE}) \((\d) experiments?\)", listed)} == {
            group: len(units) for group, units in self.of.items() if len(units) < self.least}

    def all_together(self, listed, _, hold):
        assert self.names(listed) == self.together or listed == "All groups" and self.groups == self.together
        assert hold is None or int(hold) == len(self.shared(*self.together))

    def residual(self, *listed):
        spread = self.names(listed[-1])
        assert all(len(self.of[group]) > 1 for group in spread) and any(row["method_settings"].get("residual_groups") == spread for row in [*self.rows.values(), self.result["omnibus"]] if row)

    def way(self, how):
        """The sentence of Methods about how the groups were compared."""
        tests = {pair: row["test"] in text.WITHIN for pair, row in self.rows.items()} or {tuple(self.together): self.result["spec"]["omnibus"] in text.WITHIN}
        whole = {pair: {*([self.rows[pair]["n_a"], self.rows[pair]["n_b"]] if pair in self.rows else self.result["omnibus"]["group_sizes"])} == {len(self.shared(*pair))} for pair in tests}
        if how.startswith("as independent"):
            assert not any(tests.values()) and ("held several" in how) == any(self.shared(a, b) for a, b in itertools.combinations(self.groups, 2))
            return
        used = [{group for group in self.groups if (group, name) in self.full and self.against[group]} for name in {name for group, name in self.full if name in self.held[group]}]
        held = [{group for group in self.groups if name in self.held[group]} for name in set().union(*self.held.values())]
        spreads = [row["method_settings"].get("residual_groups", []) for row in [*self.rows.values(), self.result["omnibus"]] if row]
        for part in how.removeprefix("within the experiments: ").split("; "):
            claim, listed = re.fullmatch(rf"(.+?)(?: \({PAIRS}\))?", part).groups()
            own = {tuple(pair.split(" versus ")) for pair in re.findall(rf"{ONE} versus {ONE}", listed or "")} or {*tests}
            assert {"every experiment compared held all of them": lambda: all(whole.values()) and all(len(groups) < 2 or groups == set().union(*used) for groups in used),
                    "each difference over the experiments that held both of its groups": lambda: all(whole[pair] and tests[pair] for pair in own),
                    "over the experiments that held all of them": lambda: all(whole.values()),
                    "experiments that lacked a group counted for the groups they held": lambda: any(1 < len(groups & {*spread}) < len(spread) for groups in held for spread in spreads),
                    "as independent": lambda: not any(tests[pair] for pair in own)}[claim](), part


# Every clause that can be said, and the claim that it makes.
CLAUSES = [(re.compile(pattern), claim) for pattern, claim in [
    (rf"{NAMES} (?:was|were) mostly imaged with other settings of the microscope than {NAMES}(?:; no P value compares {NAMES} with {NAMES})?", Raw.mostly),
    (rf"(?:[Ii]n {RUNS} t|[Tt])he images of {NAMES} were not all taken with the same settings of the microscope as those of {NAMES}", Raw.partly),
    (rf"[Tt]he images of {NAMES} are not all stored with the same number of bits as those of {NAMES}(?:; no P value compares {NAMES} with {NAMES})?", Raw.bits),
    (rf"{NAMES} (?:was|were) imaged on other days than {NAMES}", Raw.days),
    (rf"[Tt]he image files of {NAMES} record no settings of the microscope, those of {NAMES} do", Raw.unrecorded),
    (rf"({ONE}) versus ({ONE}): difference (of the means |within the experiments |of )(.+)", Raw.difference),
    (rf"The differences?(?: of {PAIRS})? (?:is that|are those) within the experiments( that hold both groups)?, not (?:that|those) between the means shown", Raw.not_the_lines),
    (rf"Within the experiments( that hold both)?, ({ONE}) is (higher|lower) than ({ONE}), although its mean in the figure is (higher|lower): (.+)", Raw.other_way),
    (r"Drawn pale and not part of the (test|mean), because (no|not every) group (?:tested against|compared with) (?:it|them) has a value in the same experiment: (.+)", Raw.pale),
    (r"The values of (.+?) are drawn hollow(?:; without them the differences? would be (.+))?", Raw.hollow),
    (rf"{NAMES} holds? fewer than (\d) experiments", Raw.few),
    (rf"fewer than (\d) experiments hold both ({ONE}) and ({ONE})", Raw.few_both),
    (r"no group holds more than one experiment", lambda raw: max(len(units) for units in raw.of.values()) < 2 or pytest.fail("one experiment")),
    (r"there is one group", lambda raw: sum(map(bool, raw.of.values())) == 1 or pytest.fail("one group")),
    (r"no groups were chosen to be compared", lambda raw: not raw.changes or pytest.fail("chosen")),
    (r"fewer than (\d) experiments hold all groups", lambda raw, least: len(raw.shared(*raw.groups)) < int(least) or pytest.fail("hold all")),
    (r"some groups were mostly taken differently in the experiments that hold all of them", lambda raw: raw.result["omnibus"] is None or pytest.fail("all groups")),
    (rf"No P value for {PAIRS}, because (too few experiments hold both|the values, or the changes, are the same in every experiment)", Raw.one_by_one),
    (rf"the values(?:, or the changes,| of {NAMES}) are the same in every experiment", Raw.all_the_same),
    (r"Not tested, because of too few experiments: (.+)", Raw.not_tested),
    (rf"(All groups|{NAMES}) together: P [=<] [\d.]+(?: \([^)]*?(?:n = (\d+) experiments? that holds? all of them|n = [\d, and]+)?\))?", Raw.all_together),
    (rf"The residual (?:of (?:{PAIRS}|.*all groups together) )?is that of {NAMES}", Raw.residual),
    (r"Tests?: .+, on the values of the experiments(; P values adjusted for the number of comparisons \(Holm\))?", lambda raw, holm: (len(raw.rows) > 1) == bool(holm) or pytest.fail("Holm")),
    (r"The groups were compared (.+)", Raw.way)]]


def check(raw, sentence):
    """Every clause of a sentence is one that this test knows, and its claim is true."""
    rest = re.sub(r"^No (?:P value is given|hypothesis test was calculated) because ", "", sentence)
    if rest != sentence:
        assert not raw.rows and not raw.together
    while rest:
        for pattern, claim in CLAUSES:
            if found := pattern.match(rest):
                break
        else:
            pytest.fail(f"a clause that no claim is known of: {rest}")
        claim(raw, *found.groups())
        rest = re.sub(r"^; (?:and )?", "", rest[found.end():])


def check_all(images, result, again):
    """The sentences of a comparison are true, and none is missing."""
    raw = Raw(images, result, again)
    legend, methods = told(result)
    for sentence in legend:
        check(raw, sentence)
    pairs = {code: {frozenset((a, b)) for own, others, _ in said for a in own for b in others} for code, said in raw.said.items() if code.endswith(("differ", "differs", "units", "part"))}
    for pair in raw.changes:
        expected, told_of = raw.expected(*pair), {code for code, said in pairs.items() if frozenset(pair) in said}
        assert ("storage_differs" in told_of) == raw.differ(*pair, "bits") and ("settings_differ" in told_of) == (expected == "mostly")
        assert bool(told_of & {"settings_differ_in_units", "settings_differ_in_part"}) == (expected is not None and expected != "mostly")
        # Two groups that only a third one joins have no experiment in which their days could be the same.
        days = [{image.day for own in raw.of[group].values() for image in own} for group in pair]
        assert days[0] & days[1] or "days_differ" in told_of or not raw.shared(*pair) and raw.rows.get(pair, {"test": "block-anova-t"})["test"] in text.WITHIN
    assert bool(raw.said["hollow"]) == any(row["other_settings"] for row in result["unit_summary"]) == bool(raw.said["settings_differ_in_units"] or raw.said["settings_differ_in_part"])
    lines = {pair: raw.line[pair[0]] - raw.line[pair[1]] for pair in raw.rows}
    turned = {pair for pair, row in raw.rows.items() if lines[pair] != pytest.approx(row["mean_a"] - row["mean_b"]) and lines[pair] * (row["mean_a"] - row["mean_b"]) < 0}
    assert {*raw.said["other way"]} == turned and bool(raw.said["not the lines"]) == any(lines[pair] != pytest.approx(row["mean_a"] - row["mean_b"]) for pair, row in raw.rows.items())
    assert {*raw.said["pale"]} == {key for key in raw.value if key not in raw.full} or any(" others" in sentence for sentence in legend)
    assert {row["condition"]: row["mean"] for row in result["means"]} == pytest.approx(raw.line)
    # Stars never stand on a bracket whose lines stand the other way round without the direction of the difference.
    for bracket in text.test_annotations(result, raw.groups, "stars").brackets:
        assert (bracket.right, bracket.left) not in turned or re.fullmatch(r"[+−][^,]+, (\*+|n\.s\.)", *bracket.lines)
    # Methods say the same, and how the groups were compared; the lines of the screen name the same groups, n first.
    assert {sentence for sentence in legend if not re.match(rf"{ONE} versus|Tests?:|.+ together:|No P value is given", sentence)} <= {*methods}
    for line in methods:
        if line.startswith(("The groups were compared", "No hypothesis test was calculated")):
            check(raw, line)
    notes = [(note["code"], note["conditions"], note["units"]) for note in result["notes"]]
    assert notes == [note for note in notes if note[0] not in raw.said] + [
        (code, [group for group in raw.groups if any(group in own for own, _, _ in said)],
         sorted({name for *_, inside in said for name in inside}) if code != "settings_differ_in_part" else next(note[2] for note in notes if note[0] == code))
        for code, said in ((code, raw.said[code]) for code in dict.fromkeys(note[0] for note in notes) if code in raw.said)]
    few, named = {group for group, units in raw.of.items() if len(units) < raw.least}, {group for code, own, _ in notes if code in ("units_needed", "groups_not_tested") for group in own}
    assert few <= named or "one_unit" in {code for code, *_ in notes} or result["p_value"]["reason"] == "one_group"
    return Counter(code for code, said in raw.said.items() if said)


def test_every_sentence_is_true_of_the_raw_images(monkeypatch):
    """The settings, the days, the bits, n, the means, the pale values and every reason, for a few hundred random experiments."""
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
        except (AssertionError, pytest.fail.Exception) as error:
            raise AssertionError("\n".join([f"experiment {number} of seed {SEED}: {error}", str(asked), *map(str, images), *told(result)[0]])) from error
    # Every kind of sentence was there to be judged.
    assert all(seen[code] > 2 for code in ("settings_differ", "settings_differ_in_units", "settings_differ_in_part", "storage_differs", "days_differ", "not_recorded", "pale",
                                           "hollow", "not the lines", "other way")), seen
