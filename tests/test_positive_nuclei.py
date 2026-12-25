"""Positive nuclei 1.0.0 (positive_nuclei.py) on measured nuclei of public images (fixtures/public/positive-nuclei): what was seen
in single nuclei, known shares put together from real nuclei, and the formulas calculated again."""
import json
import math
from pathlib import Path

import numpy as np
import pytest
from cytellect_analysis.positive_nuclei import (
    BINS,
    PositiveDecision,
    decide_positive,
    is_positive,
    populations,
)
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
    return {own.unit: own.positive / own.nuclei for own in found.units}


def said(found):
    return [(note.code, note.found_from, note.units) for note in found.notes]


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
    a tail with the negative nuclei too (c-Fos), and where nearly all are positive in every run none is (Pax6)."""
    weak = [value for value, seen, _ in PUBLIC["pRb"]["seen"]["plate 368"] if seen == "p"]
    assert np.mean(np.array(weak) > limits(decided(runs("pRb", "plate 368")))["plate 368"]) < .2
    found = decided(runs("c-Fos"))
    seen = [(is_positive(value, unit, found), kind) for unit, own in PUBLIC["c-Fos"]["seen"].items() for value, kind, _ in own]
    assert .2 < np.mean([not positive for positive, kind in seen if kind == "P"]) < .5 and not any(positive for positive, kind in seen if kind == "N")
    for marker in ("c-Fos", "Pax6"):
        found = decided(runs(marker))
        assert found.notes[0].code == "one_population" and found.notes[0].every and {own.found_from for own in found.units} == {"negatives"}
    assert max(shares(found).values()) == 0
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
            divided = [populations(rng.choice(values, size, replace=False)).limit is not None for size in (15, 30, 100) for _ in range(40)]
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
    assert said(found) == [("limit_found", "own", list(PLATES))] and found.notes[0].every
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


def test_a_run_that_does_not_divide_takes_the_limit_of_the_others():
    values = runs("EdU", *PLATES)
    all_positive = {**values, "plate 887": {"Blank Control": only("EdU", True)[:200]}}
    all_negative = {**values, "plate 887": {"CDK4/6 Inhibitor Control": only("EdU", False)[:60]}}
    between = np.median([limits(decided(values))[name] for name in ("plate 849", "plate 863")])
    for own, share in ((all_positive, 1), (all_negative, 0)):
        found = decided(own)
        assert limits(found)["plate 887"] == pytest.approx(between, rel=1e-3) and shares(found)["plate 887"] == share
        assert ("one_population", "other_units", ["plate 887"]) in said(found)
        assert (("all_positive", None, ["plate 887"]) in said(found)) == bool(share)
    # Where a brightness means another thing in every run, the limit lies as far above the negative nuclei as in the others.
    brighter = {**values, "plate 887": {"CDK4/6 Inhibitor Control": only("EdU", False)[:60] * 300}}
    assert shares(decided(brighter, comparable=False))["plate 887"] < .05 and shares(decided(brighter))["plate 887"] == 1


def test_thirty_nuclei_a_run_show_two_populations_together():
    rng = np.random.default_rng(3)
    few = {name: {"a": rng.choice(only("EdU", True), 28), "b": rng.choice(only("EdU", False), 2)} for name in PLATES}
    assert all(populations(np.concatenate(list(own.values()))).limit is None for own in few.values())
    found = decided(few)
    assert set(shares(found).values()) == {28 / 30} and ("limit_found", "all_units", list(PLATES)) in said(found)
    assert not any(note.code == "one_population" for note in found.notes)
    # Two days that differ tenfold are no two populations: each keeps the end of its own negative nuclei.
    days = {"1": {"a": nuclei("c-Fos", "run 1")}, "2": {"a": nuclei("c-Fos", "run 2") * 10}}
    assert populations(np.concatenate([own["a"] for own in days.values()])).limit is not None
    assert {own.found_from for own in decided(days).units} == {"negatives"} and max(shares(decided(days)).values()) < .2


def test_animals_of_one_group_each_have_one_limit():
    found = decided(runs("EBOV NP"))
    assert len(set(limits(found).values())) == 1 and ("one_limit_for_all", None, [own.unit for own in found.units]) in said(found)
    assert len(set(limits(decided(runs("EBOV NP"), above_background=False, shift=-1.0)).values())) == 1
    assert shares(found)["Mock Day1 Rep1"] < .06 and shares(found)["Infected Day1 Rep3"] > .25
    apart = {f"{name} {group}": {group: own} for name in PLATES for group, own in runs("EdU", name)[name].items() if group in ("Blank Control", "CDK4/6 Inhibitor Control")}
    found = decided(apart)
    assert {(own.found_from, own.divided) for own in found.units} == {("all_units", True)} and len(set(limits(found).values())) == 1
    # Taken with other settings, one limit for all would compare the settings.
    assert len(set(limits(decided(apart, comparable=False)).values())) > 1


def test_a_control_without_the_first_antibody_is_the_least_limit_and_is_not_counted():
    p21 = runs("p21", "plate 863")["plate 863"]
    control = {"no antibody": only("pRb", False)}
    found = decided({"1": {**p21, **control}}, control="no antibody")
    assert found.units[0].nuclei == sum(map(len, p21.values())) == sum(found.units[0].counts)
    # Nuclei that all lie above the control are positive, though they make one population.
    bright = {"1": {"a": only("pRb", True), **control}}
    assert shares(decided(bright))["1"] < .99 and shares(decided(bright, control="no antibody"))["1"] == 1
    assert decided(bright, control="no antibody").units[0].found_from == "control"
    # A bright control lifts a limit that would lie among its nuclei.
    lifted = decided({"1": {**runs("EdU", "plate 863")["plate 863"], "no antibody": only("pRb", False) * 10}}, control="no antibody")
    assert lifted.units[0].found_from == "control" and lifted.units[0].limit > 2 * limits(decided(runs("EdU", "plate 863")))["plate 863"]


def test_one_number_moves_every_limit_by_the_same_factor():
    values = {**runs("EdU", "plate 849", "plate 863"), "p21": runs("p21", "plate 863")["plate 863"]}
    still = decided(values, comparable=False)
    for shift in (-2.0, -.5, 1.0):
        moved = decided(values, comparable=False, shift=shift)
        for one, other in zip(still.units, moved.units, strict=True):
            assert other.limit == pytest.approx(one.zero + (one.found - one.zero) * 2 ** shift, rel=1e-3)
            assert other.limit / one.limit == pytest.approx(2 ** shift, rel=.02) and other.found == one.found
        assert moved.notes[-1].model_dump(exclude_defaults=True) == {"code": "limit_moved", "every": True, "times": 2 ** shift}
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
        assert shares(found) == {"1": 0} and not found.units[0].divided and sum(found.units[0].counts) == 30
    assert not decided({"1": {"a": [5.0, 6.0, 900.0]}}).units[0].divided  # too few to show two populations
    for wrong in ({}, {"1": {"a": []}}, {"1": {"a": [1.0, math.nan]}}, {"1": {"a": [1.0, math.inf]}}):
        with pytest.raises(ValueError, match="positive_nuclei_values_invalid"):
            decided(wrong)
