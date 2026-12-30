"""Positive nuclei 1.0.0 (positive_nuclei.py) on measured nuclei of public images (fixtures/public/positive-nuclei): what was seen
in single nuclei, known shares put together from real nuclei, and the formulas calculated again."""
import json
import math
from pathlib import Path

import numpy as np
import pytest
from cytellect_analysis.positive_nuclei import BINS, decide_positive, is_positive, populations
from cytellect_analysis.positive_nuclei_contracts import PositiveDecision
from skimage.filters import threshold_otsu

PUBLIC = json.loads((Path(__file__).resolve().parents[1] / "fixtures/public/positive-nuclei/nuclei.json").read_text(encoding="utf-8"))["markers"]
PLATES = ("plate 849", "plate 863", "plate 887")


def runs(marker, *names):
    held = PUBLIC[marker]["runs"]
    return {name: {group: np.array(values, float) for group, values in held[name].items()} for name in names or held}


def nuclei(marker, name):
    return np.concatenate(list(runs(marker, name)[name].values()))


def decided(values, **more):
    return decide_positive(values, **{"above_background": True, **more})


def limits(found):
    return {own.unit: own.limit for own in found.units}


def shares(found):
    return {own.unit: None if own.positive is None else own.positive / own.nuclei for own in found.units}


def sources(found):
    """Where the limit of every experiment is from, and whether its nuclei divide."""
    return {own.unit: (own.found_from, own.divided) for own in found.units}


def only(marker, positive):
    """Nuclei that are clearly the one or the other, by what was seen in the same runs."""
    values = np.concatenate([nuclei(marker, name) for name in PLATES])
    return {("EdU", True): values[values > 3500], ("EdU", False): values[values < 200], ("pRb", True): values[values > 2500], ("pRb", False): values[values < 460]}[marker, positive]


def mixed(marker, share, count, seed=0):
    rng = np.random.default_rng(seed)
    many = round(share * count)
    return np.concatenate([rng.choice(only(marker, True), many), rng.choice(only(marker, False), count - many)])


@pytest.mark.parametrize(("marker", "wrong"), [("EdU", .05), ("EBOV NP", .03), ("gamma-H2AX", .01)])
def test_the_limit_calls_nuclei_as_they_were_seen(marker, wrong):
    found = decided(runs(marker))
    looked = [(value, seen, weight, unit) for unit, own in PUBLIC[marker]["seen"].items() for value, seen, weight in own if seen in "PpN"]
    missed = sum(weight for value, seen, weight, unit in looked if is_positive(value, unit, found) != (seen != "N"))
    assert missed / sum(weight for *_, weight, _ in looked) < wrong
    clear = [is_positive(value, unit, found) for value, seen, _, unit in looked if seen == "P"]
    assert sum(clear) / len(clear) >= .9


def test_what_it_does_not_reach_stays_known():
    """The failures of docs/methods.md. Weak nuclei between two populations count as negative (pRb of plate 368), the overlap of
    a tail with the negative nuclei too (c-Fos). Where the nuclei make one population, few positive ones (c-Fos) and nearly nothing
    else (Pax6) look the same: no share is given."""
    weak = [value for value, seen, _ in PUBLIC["pRb"]["seen"]["plate 368"] if seen == "p"]
    assert np.mean(np.array(weak) > limits(decided(runs("pRb", "plate 368")))["plate 368"]) < .2
    found = decided(runs("c-Fos"))
    seen = [(is_positive(value, unit, found), kind) for unit, own in PUBLIC["c-Fos"]["seen"].items() for value, kind, _ in own]
    assert .2 < np.mean([not positive for positive, kind in seen if kind == "P"]) < .5 and not any(positive for positive, kind in seen if kind == "N")
    for marker in ("c-Fos", "Pax6"):
        found = decided(runs(marker))
        assert set(sources(found).values()) == {("undivided", False)} and not found.measured and set(shares(found).values()) == {None}
    # The one number reaches every limit: here three quarters of the nuclei and more, as they were seen.
    assert min(shares(decided(runs("Pax6"), shift=-2.5)).values()) > .75


@pytest.mark.parametrize("marker", ["EdU", "pRb"])
def test_the_limit_stays_where_it_is_whatever_part_is_positive(marker):
    """Known shares of real nuclei. Otsu's threshold moves with them, into the positive nuclei."""
    found = {share: populations(mixed(marker, share, 2000)) for share in (.02, .05, .2, .5, .8, .95)}
    for share, own in found.items():
        assert own.limit is not None and np.mean(mixed(marker, share, 2000) > own.limit) == pytest.approx(share, abs=.01)
    places = [math.log(own.limit) for own in found.values()]
    assert max(places) - min(places) < math.log(2.5)
    otsu = [np.mean(mixed(marker, share, 2000) > threshold_otsu(mixed(marker, share, 2000))) for share in (.8, .95)]
    assert otsu[0] < .72 and otsu[1] < .6


def test_one_population_is_not_divided_and_ends_where_its_dark_side_says():
    rng = np.random.default_rng(1)
    for marker in ("p21", "c-Fos"):
        for name in PUBLIC[marker]["runs"]:
            values = nuclei(marker, name)
            own = populations(values)
            assert own.limit is None
            # The spread below the middle, calculated again; what lies above plays no part in it.
            below = values[values <= own.middle]
            turn = max(own.middle, 1.4826 * np.median(own.middle - below))
            spread = 1.4826 * np.median(np.arcsinh(own.middle / turn) - np.arcsinh(below / turn))
            assert own.end == pytest.approx(turn * np.sinh(np.arcsinh(own.middle / turn) + 2.326 * spread))
            divided = [populations(rng.choice(values, size, replace=False)).limit is not None for size in (15, 30, 100) for _ in range(400)]
            assert np.mean(divided) <= .01


def test_the_place_between_two_populations_calculated_again():
    """The definition with the normal curve added up nucleus by nucleus: no histogram and no filter."""
    for marker, name in (("EdU", "plate 863"), ("pRb", "plate 849")):
        values = np.sort(nuclei(marker, name))
        low, high = np.quantile(values, [.01, .99])
        scale = max(abs(low), .01 * (high - low))
        places = np.arcsinh(values / scale)
        width = 1.06 * .5 * len(values) ** -.2
        grid = np.arange(places[0] - 5 * width, places[-1] + 5 * width, width / 24)
        density = np.exp(-.5 * ((grid[:, None] - places) / width) ** 2).sum(axis=1)
        own = populations(values)
        at = math.asinh(own.limit / scale)
        left, right = grid < at, grid >= at
        smaller = min(density[left].max(), density[right].max())
        between = (grid > grid[left][density[left].argmax()]) & (grid < grid[right][density[right].argmax()])
        lowest = density[between].min()
        few = grid[between][density[between] <= lowest + .1 * (smaller - lowest)]
        # All of it is one stretch here, and its middle is the limit, but for the bins that the module counts the nuclei in.
        assert np.diff(few).max() < width / 23 and (few[0] + few[-1]) / 2 == pytest.approx(at, abs=.6 * width)
        assert lowest < .5 * smaller


def test_every_run_has_the_same_limit_for_all_of_its_groups_and_its_own():
    found = decided(runs("EdU", *PLATES))
    assert sources(found) == dict.fromkeys(PLATES, ("own", True)) and not found.one_limit
    for name, own in runs("EdU", *PLATES).items():
        alone = populations(np.concatenate(list(own.values())))
        assert limits(found)[name] == pytest.approx(alone.limit, rel=1e-3)
        assert np.mean(own["CDK4/6 Inhibitor Control"] > limits(found)[name]) < .1 < .7 < np.mean(own["Blank Control"] > limits(found)[name])


def test_a_run_of_another_exposure_or_scale_finds_the_same_nuclei():
    values = runs("pRb", *PLATES)
    longer = {**values, "plate 863": {group: own * 2.5 for group, own in values["plate 863"].items()}}
    one, other = decided(values), decided(longer, comparable=False)
    assert [own.positive for own in one.units] == [own.positive for own in other.units]
    assert limits(other)["plate 863"] == pytest.approx(2.5 * limits(one)["plate 863"], rel=2e-3)


def test_a_run_that_does_not_divide_has_its_limit_at_the_place_of_the_others():
    values = runs("EdU", *PLATES)
    all_negative = {**values, "plate 887": {"CDK4/6 Inhibitor Control": only("EdU", False)[:60]}}
    found = decided(all_negative)
    assert shares(found)["plate 887"] == 0 and sources(found) == {"plate 849": ("own", True), "plate 863": ("own", True), "plate 887": ("all_units", False)}
    assert all(limits(found)[name] == limits(decided(values))[name] for name in ("plate 849", "plate 863"))
    # Nuclei that are all bright could be the only ones that there are, below a few outlines on empty places elsewhere.
    all_positive = decided({**values, "plate 887": {"Blank Control": only("EdU", True)[:200]}})
    assert not all_positive.measured and sources(all_positive)["plate 887"] == ("undivided", False)
    # Where a brightness means another thing in every run, the others say nothing of it.
    brighter = {**values, "plate 887": {"CDK4/6 Inhibitor Control": only("EdU", False)[:60] * 300}}
    assert not decided(brighter, comparable=False).measured


def test_thirty_nuclei_a_run_show_two_populations_together():
    rng = np.random.default_rng(17)
    few = {name: {"a": rng.choice(only("pRb", True), 1), "b": rng.choice(only("pRb", False), 29)} for name in PLATES}
    assert all(populations(np.concatenate(list(own.values()))).limit is None for own in few.values())
    found = decided(few)
    assert set(shares(found).values()) == {1 / 30} and set(sources(found).values()) == {("all_units", False)}
    # Two days that differ tenfold are no two populations: each keeps the end of its own negative nuclei.
    days = {"1": {"a": nuclei("c-Fos", "run 1")}, "2": {"a": nuclei("c-Fos", "run 2") * 10}}
    assert populations(np.concatenate([own["a"] for own in days.values()])).limit is not None
    assert {own.found_from for own in decided(days).units} == {"undivided"} and not decided(days).measured


def overlapping(seed, count=300, apart=3.0, few=.5, many=.7):
    """Random numbers for the arithmetic, no picture of cells: four experiments with two groups, their nuclei in two overlapping
    populations (standard deviations of .3 and .4 of the logarithm), each experiment stained a little differently."""
    rng = np.random.default_rng(seed)
    values, truth = {}, {}
    for run in "1234":
        stain = 100 * np.exp(rng.normal(0, .2))
        values[run], truth[run] = {}, {}
        for group, share in (("a", few), ("b", many)):
            positive = rng.random(count) < share
            values[run][group] = stain * np.where(positive, apart * np.exp(rng.normal(0, .4, count)), np.exp(rng.normal(0, .3, count)))
            truth[run][group] = positive.mean()
    return values, truth


def test_overlapping_populations_have_one_place_for_the_limit_in_every_experiment():
    """Found one by one, some experiments divided and others did not, and the limits of one figure lay up to fivefold apart: a true 50
    and 70 % were called 12 and 18 %."""
    known = 0
    for seed in range(8):
        values, truth = overlapping(seed)
        found = decided(values)
        assert max(limits(found).values()) < 2.5 * min(limits(found).values())
        if not found.measured:
            continue
        known += 1
        for run, own in values.items():
            for group, nuclei_of_group in own.items():
                assert np.mean(nuclei_of_group > limits(found)[run]) == pytest.approx(truth[run][group], abs=.15)
    assert known >= 6


def beside_mixed(seed, apart, last):
    """Three experiments with a half and 70 % positive nuclei, and one ("z") whose groups have the shares ``last``; days differ by 20 %."""
    rng = np.random.default_rng(seed)

    def draw(share, stain):
        positive = rng.random(150) < share
        return stain * 100 * np.where(positive, apart * np.exp(rng.normal(0, .35, 150)), np.exp(rng.normal(0, .3, 150)))
    values = {}
    for run in "123z":
        stain = np.exp(rng.normal(0, .2))
        values[run] = {group: draw(share, stain) for group, share in zip("ab", last if run == "z" else (.5, .7), strict=True)}
    return values


@pytest.mark.parametrize("last", [(.95, .97), (.03, .03)])
def test_an_experiment_of_nearly_one_kind_is_known_only_where_its_staining_does_not_matter(last):
    """Its nuclei look the same whether they are bright ones of a weak day or dark ones of a strong day: 97 % positive could be called 3 %."""
    unknown = 0
    for apart in (3.5, 4.5):
        for seed in range(10):
            found = decided(beside_mixed(seed, apart, last))
            # Now and then it divides by itself: then it is right.
            assert shares(found)["z"] == pytest.approx(np.mean(last), abs=.06) if found.measured else set(shares(found).values()) == {None}
            unknown += not found.measured and found.units[-1].unit == "z" and found.units[-1].found_from == "undivided"
    assert unknown >= 18
    for seed in range(10):  # wide apart no staining turns them over; but with hardly any negative nuclei there is no share
        assert shares(decided(beside_mixed(seed, 15, last)))["z"] == (pytest.approx(.03, abs=.06) if last[0] < .5 else None)


def test_a_run_of_dark_nuclei_does_not_divide_them():
    """The nuclei of plate 863 below its limit have a gap of their own, at 45 where the other plates have 1,076 and 873."""
    usual = decided(runs("EdU", *PLATES))
    values = runs("EdU", *PLATES)
    values["plate 863"] = {group: own[own <= limits(usual)["plate 863"]] for group, own in values["plate 863"].items()}
    dark = np.concatenate([*values["plate 863"].values()])
    assert populations(dark).limit < 100
    for names in (PLATES, ("plate 849", "plate 863")):
        found = decided({name: values[name] for name in names})
        assert not found.measured and sources(found)["plate 863"] == ("undivided", True)
        if len(names) == 3:  # the slider starts where the others have their limits
            assert limits(found)["plate 863"] == pytest.approx(np.median([limits(usual)[name] for name in ("plate 849", "plate 887")]), rel=1e-3)
            assert shares(decided({name: values[name] for name in names}, shift=0))["plate 863"] < .02
    # Of one experiment alone nothing says it, and where a brightness means another thing in every experiment.
    assert decided({"plate 863": values["plate 863"]}).measured and decided(values, comparable=False).measured
    # A control says how bright dark nuclei are: the weakly stained ones lie above it.
    controlled = decided({name: {**own, "no antibody": np.random.default_rng(9).choice(only("EdU", False), 60)} for name, own in values.items()}, control="no antibody")
    assert controlled.measured and shares(controlled)["plate 863"] < .2 and sources(controlled)["plate 863"][0] == "control"


def test_hardly_any_dark_nuclei_give_no_share_and_hardly_any_bright_ones_do():
    """Empty outlines below nuclei that are all negative look the same as a few negative nuclei: 97 % positive, or none."""
    rng = np.random.default_rng(4)
    dark, bright = only("pRb", False), only("pRb", True)
    empties = {run: {"a": np.append(rng.choice(dark, 200), rng.normal(0, 4, 6))} for run in "123"}
    assert not decided(empties).measured and decided(empties, shift=0).measured
    for positive, known in ((.95, False), (.8, True), (.03, True)):
        many = round(positive * 200)
        values = {run: {"a": np.append(rng.choice(bright, many), rng.choice(dark, 200 - many))} for run in "123"}
        found = decided(values)
        assert found.measured == known and (not known or all(share == pytest.approx(positive, abs=.03) for share in shares(found).values()))
        # With a control the same few are known to be negative.
        with_control = decided({run: {**own, "no antibody": rng.choice(dark, 60)} for run, own in values.items()}, control="no antibody")
        assert with_control.measured and all(share == pytest.approx(positive, abs=.06) for share in shares(with_control).values())


def test_an_experiment_that_divides_keeps_its_own_limit_whatever_the_staining_of_the_others():
    """With days that differ by half, one with both kinds was given the staining of its bright nuclei: 60 % positive became 100 %."""
    rng, checked = np.random.default_rng(5), 0
    for _ in range(40):
        values = {}
        for run, share in (("1", .6), ("2", .6), ("3", .6), ("z", .97)):
            positive = rng.random(300) < share
            values[run] = {"a": 100 * np.exp(rng.normal(0, .5)) * np.where(positive, 5 * np.exp(rng.normal(0, .35, 300)), np.exp(rng.normal(0, .3, 300)))}
        found = decided(values)
        for own in found.units:
            if own.divided:
                checked += 1
                assert own.found_from == "own" and own.found == populations(values[own.unit]["a"]).limit
            if own.unit != "z" and found.measured:
                assert own.positive / own.nuclei == pytest.approx(.6, abs=.12)
    assert checked > 20


def test_agreeing_with_the_proposed_limit_is_setting_it():
    values = beside_mixed(0, 4.5, (.95, .97))
    proposed, agreed = decided(values), decided(values, shift=0)
    assert proposed.shift is None and not proposed.measured and agreed.shift == 0 and agreed.measured
    assert limits(agreed) == limits(proposed) and sources(agreed) == sources(proposed) and None not in shares(agreed).values()


def test_a_few_nuclei_far_apart_divide():
    """Five dark and nine 15-fold brighter ones: the smoothing hid the empty stretch between them. Fewer dark ones could be debris."""
    dark, bright = [72, 85, 88, 106, 128], [709, 1093, 1202, 1315, 1317, 1679, 2044, 2218, 2371]
    assert 128 < populations(dark + bright).limit < 709
    assert populations(dark[:3] + bright).limit is None


def test_leaving_an_image_out_hardly_moves_the_limits():
    for seed in range(4):
        values, _ = overlapping(seed)
        fewer = {**values, "1": {**values["1"], "a": values["1"]["a"][:270]}}
        one, other = decided(values), decided(fewer)
        assert one.measured == other.measured
        assert all(limits(other)[run] == pytest.approx(limits(one)[run], rel=.25) for run in values)


def test_one_population_gives_no_share_however_the_days_and_groups_lie():
    """Random numbers again: a broad tail, days that differ, and a treatment that makes every nucleus half as bright again."""
    rng = np.random.default_rng(5)
    kinds = {"tail": lambda run, group: rng.gamma(2, 50, 250), "days": lambda run, group: 3 ** (int(run) % 2) * 100 * np.exp(rng.normal(0, .4, 250)),
             "brighter": lambda run, group: (1.5 if group == "b" else 1) * 100 * np.exp(rng.normal(0, .4, 250))}
    for name, draw in kinds.items():
        for _ in range(3):
            found = decided({run: {group: draw(run, group) for group in "ab"} for run in "1234"})
            assert not found.measured and {own.positive for own in found.units} == {None}, name
            # Wherever the researcher then sets the limit, the share is that of the limit.
            moved = decided({run: {group: draw(run, group) for group in "ab"} for run in "1234"}, shift=-1.0)
            assert moved.measured and all(0 <= share <= 1 for share in shares(moved).values())


def test_animals_of_one_group_each_have_one_limit():
    found = decided(runs("EBOV NP"))
    assert len(set(limits(found).values())) == 1 and found.one_limit
    assert len(set(limits(decided(runs("EBOV NP"), above_background=False, shift=-1.0)).values())) == 1
    assert not found.measured
    # The cells without the virus say how bright negative nuclei are.
    known = decided(runs("EBOV NP"), control="Mock Day1")
    assert known.measured and set(sources(known).values()) == {("control", False)} and "Mock Day1 Rep1" not in shares(known)
    assert shares(known)["Infected Day1 Rep3"] > .25
    apart = {f"{name} {group}": {group: own} for name in PLATES for group, own in runs("EdU", name)[name].items() if group in ("Blank Control", "CDK4/6 Inhibitor Control")}
    found = decided(apart)
    assert set(sources(found).values()) == {("all_units", True)} and len(set(limits(found).values())) == 1
    # Taken with other settings, one limit for all would compare the settings.
    assert not decided(apart, comparable=False).one_limit and len(set(limits(decided(apart, comparable=False)).values())) > 1


def test_a_control_without_the_first_antibody_is_the_least_limit_and_is_not_counted():
    p21 = runs("p21", "plate 863")["plate 863"]
    control = {"no antibody": only("pRb", False)}
    found = decided({"1": {**p21, **control}}, control="no antibody")
    assert found.units[0].nuclei == sum(map(len, p21.values())) == sum(found.units[0].counts)
    # Nuclei that all lie above the control are positive, though they make one population.
    bright = {"1": {"a": only("pRb", True), **control}}
    assert shares(decided(bright))["1"] != 1 and shares(decided(bright, control="no antibody"))["1"] == 1
    assert decided(bright, control="no antibody").units[0].found_from == "control"
    # A bright control lifts a limit that would lie among its nuclei.
    lifted = decided({"1": {**runs("EdU", "plate 863")["plate 863"], "no antibody": only("pRb", False) * 10}}, control="no antibody")
    assert lifted.units[0].found_from == "control" and lifted.units[0].limit > 2 * limits(decided(runs("EdU", "plate 863")))["plate 863"]


@pytest.mark.parametrize("marker", ["EdU", "pRb"])
@pytest.mark.parametrize("among", [0, .05, .2])
def test_some_positive_nuclei_in_a_control_do_not_lift_the_limit(marker, among):
    """95% of all its nuclei would reach into the positive ones: of nuclei that are all positive only a third was called so."""
    values = {"1": {"a": mixed(marker, 1.0, 300, 1), "b": mixed(marker, .3, 300, 2), "no antibody": mixed(marker, among, 300, 3)}}
    found = decided(values, control="no antibody")
    limit, = limits(found).values()
    assert found.measured and np.mean(values["1"]["a"] > limit) > .97 and np.mean(values["1"]["b"] > limit) == pytest.approx(.3, abs=.02)


def test_a_control_that_divides_in_its_own_noise_is_taken_as_a_whole():
    """More than half of the cells without virus lie above such a limit. Nothing that was seen as negative is called positive."""
    mock = runs("EBOV NP")["Mock Day1 Rep1"]["Mock Day1"]
    assert np.mean(mock > populations(mock).limit) > .5
    found = limits(decided(runs("EBOV NP"), control="Mock Day1"))
    looked = [(value > found[unit], seen) for unit, own in PUBLIC["EBOV NP"]["seen"].items() if unit in found for value, seen, _ in own]
    assert not any(positive for positive, seen in looked if seen == "N") and all(positive for positive, seen in looked if seen == "P")


@pytest.mark.parametrize("marker", ["p21", "c-Fos"])
@pytest.mark.parametrize("depth", [100, 300])
def test_the_slider_reaches_every_nucleus_also_beside_outlines_on_dark_places(marker, depth):
    """A few outlines on places darker than the background made a population of their own, and the limit above them lay below the
    background: moved up, it became more negative, and all nuclei stayed positive wherever the slider was."""
    rng, values = np.random.default_rng(1), {}
    for run, own in runs(marker).items():
        measured = np.concatenate(list(own.values()))
        values[run] = {"a": measured if values else np.r_[measured, rng.normal(-depth, depth / 6, max(3, measured.size // 50))]}
    low, start, high = (decided(values, shift=shift) for shift in (-10, 0, 10))
    assert all(own.limit > 0 for own in start.units) and set(shares(high).values()) == {0} and min(shares(low).values()) > .9
    assert max(shares(start).values()) < .5  # it starts at the upper end of the only population


def false_shares(control, nuclei, draws=60):
    """The share of a group without any positive nucleus, by controls that hold none either, drawn at random from real nuclei."""
    rng = np.random.default_rng(1230)
    return np.array([shares(decided({"1": {"a": rng.choice(nuclei, 150), "no antibody": control(rng)}}, control="no antibody"))["1"] for _ in range(draws)])


@pytest.mark.parametrize("size", [40, 60, 100])
def test_chance_does_not_put_positive_nuclei_into_a_control(size):
    """The cells without virus divide in their own noise, by chance with a little more than half of them below: more than 20% of
    other such cells were then called positive in one of ten draws, typically half of them."""
    mock = runs("EBOV NP")["Mock Day1 Rep1"]["Mock Day1"]
    found = false_shares(lambda rng: rng.choice(mock, size), mock)
    assert found.max() < .2 and found.mean() < .04


@pytest.mark.parametrize("brighter", [3, 4])
def test_a_brighter_image_of_a_control_holds_no_positive_nuclei(brighter):
    dark = nuclei("pRb", "plate 849")
    dark = dark[dark <= populations(dark).limit]
    found = false_shares(lambda rng: np.concatenate([rng.choice(dark, 40), rng.choice(dark, 20) * brighter]), dark)
    assert found.max() < .2 and found.mean() < .04


@pytest.mark.parametrize("above_background", [True, False])
@pytest.mark.parametrize("lower", ["the control", "a dark plane"])
def test_the_slider_reaches_every_nucleus_also_from_a_control_that_is_darker_than_the_background(above_background, lower):
    """The limit lay below the place that the slider counts from: moved up, it went down, and all nuclei stayed positive."""
    mock, every = runs("EBOV NP")["Mock Day1 Rep1"]["Mock Day1"], nuclei("Pax6", "Rep1")
    rng = np.random.default_rng(3)
    control = mock - mock.max() - 1 if lower == "the control" else np.concatenate([rng.normal(-20, 5, 57), [800, 900, 1000]]) if above_background else np.zeros(60)
    values = {"1": {"a": every, "no antibody": control}}
    low, start, high = (decided(values, shift=shift, control="no antibody", above_background=above_background) for shift in (-10, 0, 10))
    assert start.units[0].found_from == "control" and low.units[0].limit < start.units[0].limit < high.units[0].limit
    assert shares(low)["1"] == 1 and shares(high)["1"] == 0


def test_the_slider_reaches_the_bright_nuclei_from_a_control_that_ends_near_the_background():
    """Just above the background, 1,024 times a small distance was still less than the brightness of positive nuclei."""
    rng, bright = np.random.default_rng(8), only("EdU", True)
    for mean in (-5, 0, 20):
        for _ in range(10):
            values = {"1": {"a": rng.choice(bright, 150), "no antibody": rng.normal(mean, 3, 60)}}
            start, high = (decided(values, shift=shift, control="no antibody") for shift in (0, 10))
            assert shares(start)["1"] == 1 and shares(high)["1"] == 0


def test_a_place_of_the_slider_means_the_same_on_both_sides_of_the_background():
    """At half its way up it stood at 30,000 for a control that ended just below the background, and at 150 for one just above."""
    rng, bright = np.random.default_rng(8), only("EdU", True)
    group, noise = rng.choice(bright, 150), rng.normal(0, 3, 60)
    at = [limits(decided({"1": {"a": group, "no antibody": noise + mean}}, shift=5.0, control="no antibody"))["1"] for mean in (-30, -10, 0, 10)]
    assert max(at) < 1.5 * min(at)


def test_one_limit_of_all_animals_lies_above_the_background_too():
    """Outlines on dark places in one animal of ten: the limit of all lay between them and every nucleus."""
    rng, measured = np.random.default_rng(1), nuclei("p21", "plate 849")
    values = {f"animal {number}": {"ab"[number % 2]: rng.choice(measured, 100)} for number in range(10)}
    values["animal 0"]["a"] = np.concatenate([values["animal 0"]["a"], rng.normal(-300, 50, 40)])
    assert populations(np.concatenate([own for held in values.values() for own in held.values()])).limit < 0
    start, high = (decided(values, shift=shift) for shift in (0, 10))
    assert start.one_limit and min(limits(start).values()) > 0 and set(shares(high).values()) == {0}
    assert not decided(values).measured


def test_one_number_moves_every_limit_by_the_same_factor():
    values = {**runs("EdU", "plate 849", "plate 863"), "p21": runs("p21", "plate 863")["plate 863"]}
    still = decided(values, comparable=False)
    for shift in (-2.0, -.5, 1.0):
        moved = decided(values, comparable=False, shift=shift)
        for one, other in zip(still.units, moved.units, strict=True):
            assert other.limit == pytest.approx(one.zero + (one.found - one.zero) * 2 ** shift, rel=1e-3)
            assert other.limit / one.limit == pytest.approx(2 ** shift, rel=.02) and other.found == one.found
        assert moved.axis == still.axis and [own.counts for own in moved.units] == [own.counts for own in still.units]
    far = decided(values, comparable=False, shift=30.0)
    assert {own.limit_at for own in far.units} == {BINS} and {own.positive for own in far.units} == {0}
    # As recorded, the camera adds an offset: what is multiplied is the distance from the darkest nuclei.
    raw = {name: {group: own + 1000 for group, own in groups.items()} for name, groups in values.items()}
    for own in decided(raw, above_background=False, shift=1.0).units:
        assert own.zero == pytest.approx(np.quantile(np.concatenate(list(raw[own.unit].values())), .01)) and own.zero > 900
        assert own.limit == pytest.approx(own.zero + 2 * (own.found - own.zero), rel=1e-3)


def test_a_saved_decision_holds_the_histograms_and_calls_every_nucleus_the_same_way():
    values = runs("pRb", "plate 849", "plate 863", "plate 726")
    found = PositiveDecision.model_validate_json(decided(values, shift=.25).model_dump_json())
    edges = found.axis.edges
    assert found.version == "positive-nuclei/1.0.0" and len(edges) == BINS + 1 and edges == sorted(edges)
    for own in found.units:
        every = np.concatenate(list(values[own.unit].values()))
        assert sum(own.counts) == own.nuclei == every.size
        assert own.counts == [int(((every >= a) & ((every < b) if b != edges[-1] else (every <= b))).sum()) for a, b in zip(edges, edges[1:], strict=False)]
        assert own.positive == sum(is_positive(value, own.unit, found) for value in every)
        inside = int(own.limit_at)
        assert edges[inside] <= own.limit <= edges[inside + 1]
        assert float(f"{own.limit:.4g}") == own.limit
    for tick in found.axis.ticks:
        assert edges[int(tick.at)] <= tick.value <= edges[min(int(tick.at) + 1, BINS)]
    assert not is_positive(found.units[0].limit, found.units[0].unit, found)


def test_values_that_were_cut_off_and_a_hundred_thousand_nuclei():
    values = nuclei("EdU", "plate 849")
    whole = populations(values).limit
    for top in (.5, .7, .9):
        cut = np.minimum(values, np.quantile(values, top))
        assert np.mean(cut > populations(cut).limit) == pytest.approx(np.mean(values > whole), abs=.03)
    many = np.random.default_rng(2).choice(values, 100_000)
    assert np.mean(many > populations(many).limit) == pytest.approx(np.mean(values > whole), abs=.02)


def test_values_without_a_difference_and_invalid_ones():
    """合成の最小の数値。"""
    for value in (0.0, 7.0, -3.0):
        found = decided({"1": {"a": [value] * 30}})
        assert shares(found) == {"1": None} and not found.measured and not found.units[0].divided and sum(found.units[0].counts) == 30
    assert not decided({"1": {"a": [5.0, 6.0, 900.0]}}).units[0].divided  # too few to show two populations
    for wrong in ({}, {"1": {"a": []}}, {"1": {"a": [1.0, math.nan]}}, {"1": {"a": [1.0, math.inf]}}):
        with pytest.raises(ValueError, match="positive_nuclei_values_invalid"):
            decided(wrong)
