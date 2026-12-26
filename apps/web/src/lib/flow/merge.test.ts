import {describe, expect, it} from "vitest";
import {EMPTY, apart, move, moveTo, nameStain, rename, setControl, shift, shiftLimit, type Experiment, type Kind} from "./experiment";
import {labelsOf, merged, sameExperiment, undone} from "./merge";
import {allPairs, togglePair} from "./pairs";

/** Three groups in two runs, one image each. */
const START = ["DMSO", "1uM", "10uM"].flatMap(group => ["Rep1", "Rep2"].map(run => [`${group} ${run}`, group, run] as const)).reduce((own, [image, group, run]) => moveTo(moveTo(own, [image], "groups", group), [image], "units", run), EMPTY);
const label = (experiment: Experiment, kind: Kind, id: string | null | undefined) => labelsOf(experiment, kind).find(own => own.id === id)?.label ?? "?";
/** Where an image stands, in words. */
const at = (experiment: Experiment, image: string) => {const place = experiment.fields?.[image];return place && `${label(experiment, "groups", place.group_id)} ${label(experiment, "units", place.unit_id)}`;};
const both = (mine: (own: Experiment) => Experiment, theirs: (own: Experiment) => Experiment, base = START) => merged(base, mine(base), theirs(base));

describe("two changes of one experiment", () => {
  it("are both there where they are about different things", () => {
    const {experiment, over, lost} = both(own => rename(own, "units", "Rep1", "May"), own => nameStain(setControl(moveTo(rename(own, "groups", "10uM", "10 µM"), ["1uM Rep1"], "groups", "Washout"), "1uM"), "c2", "EdU"));
    expect(experiment.groups.map(own => own.label)).toEqual(["1uM", "DMSO", "10 µM", "Washout"]);
    expect([at(experiment, "1uM Rep1"), at(experiment, "10uM Rep1"), experiment.control_group_id, experiment.stains, over, lost]).toEqual(["Washout May", "10 µM May", "1uM", {c2: "EdU"}, false, false]);
  });
  it("count as the last one says where both are about the same, and it is said", () => {
    const names = both(own => rename(own, "groups", "10uM", "10 µM"), own => rename(own, "groups", "10uM", "10 uM"));
    expect([label(names.experiment, "groups", "10uM"), names.over]).toEqual(["10 µM", true]);
    const place = both(own => moveTo(own, ["DMSO Rep1"], "groups", "1uM"), own => moveTo(own, ["DMSO Rep1"], "groups", "10uM"));
    expect([at(place.experiment, "DMSO Rep1"), place.over]).toEqual(["1uM Rep1", true]);
    // The same change twice is one.
    const same = both(own => rename(own, "groups", "10uM", "High"), own => rename(own, "groups", "10uM", "High"));
    expect([label(same.experiment, "groups", "10uM"), same.over]).toEqual(["High", false]);
  });
  it("say so when what one changed is gone for the other", () => {
    const gone = both(own => rename(own, "groups", "10uM", "High"), own => moveTo(own, ["10uM Rep1", "10uM Rep2"], "groups", "1uM"));
    expect([gone.experiment.groups.map(own => own.label), gone.lost]).toEqual([["DMSO", "1uM"], true]);
    const fields = Object.fromEntries(Object.entries(START.fields!).filter(([id]) => id !== "DMSO Rep1")), image = both(own => moveTo(own, ["DMSO Rep1"], "groups", "1uM"), own => ({...own, fields}));
    expect([at(image.experiment, "DMSO Rep1"), image.lost]).toEqual([undefined, true]);
  });
  it("make one group of two that were given one name, and two of two with one id", () => {
    const one = both(own => moveTo(own, ["DMSO Rep1"], "groups", "Washout"), own => rename(own, "groups", "10uM", "Washout")).experiment;
    expect([at(one, "DMSO Rep1"), at(one, "10uM Rep2"), one.groups.length]).toEqual(["Washout Rep1", "Washout Rep2", 3]);
    // Neither name has a letter that an id can have.
    const two = both(own => moveTo(own, ["DMSO Rep1"], "groups", "洗浄"), own => moveTo(own, ["10uM Rep1"], "groups", "回復")).experiment;
    expect([at(two, "DMSO Rep1"), at(two, "10uM Rep1")]).toEqual(["洗浄 Rep1", "回復 Rep1"]);
  });
  it("keep the order that one of them chose", () => {
    const own = both(all => moveTo(all, ["DMSO Rep1"], "groups", "3uM"), all => shift(all, "10uM", -1)).experiment;
    expect(own.groups.map(({label}) => label)).toEqual(["DMSO", "10uM", "1uM", "3uM"]);
  });
});

/** What a researcher does, by chance; always the same for one seed. */
function steps(seed: number, start: Experiment, count: number): Experiment {
  let state = seed;
  const chance = (below: number) => {state = Math.imul(state ^ state >>> 15, 0x2c1b3c6d) + 0x9e3779b9 | 0;return (state >>> 3) % below;};
  const images = Object.keys(START.fields!), some = () => images.filter(() => chance(3) === 0).concat(images[chance(images.length)]), of = (own: Experiment, kind: Kind) => {const all = labelsOf(own, kind);return all.length ? all[chance(all.length)].id : "";};
  const group = ["DMSO", "Rescue", "回復", "3uM", "10uM"], run = ["Rep1", "Rep3", "5月", "0512"];
  let own = start;
  for (let step = 0; step < count; step++) {
    const groups = own.groups.map(({id}) => ({group_id: id, level_id: null, condition: id})), next = [
      () => moveTo(own, some(), "groups", group[chance(group.length)]), () => moveTo(own, some(), "units", run[chance(run.length)]), () => rename(own, "groups", of(own, "groups"), group[chance(group.length)]), () => rename(own, "units", of(own, "units"), run[chance(run.length)]),
      () => move(own, some(), {unit_id: null}), () => move(own, some(), {group_id: null}), () => apart(own, some()), () => setControl(own, chance(3) ? of(own, "groups") || null : null), () => shift(own, of(own, "groups"), chance(2) ? 1 : -1), () => nameStain(own, "c2", ["EdU", "", "Ki67"][chance(3)]), () => shiftLimit(own, "c2", chance(3) - 1),
      () => groups.length > 1 ? togglePair(own, [], groups[0], groups[1], groups) : own, () => groups.length > 1 ? allPairs(own, groups) : own][chance(13)];
    own = next();
  }
  return own;
}
const valid = (own: Experiment) => {
  for (const kind of ["groups", "levels", "units"] as const) {const labels = labelsOf(own, kind);expect(new Set(labels.map(({id}) => id)).size).toBe(labels.length);if (kind !== "units") expect(new Set(labels.map(({label}) => label)).size).toBe(labels.length);}
  for (const {group_id, unit_id} of Object.values(own.fields ?? {})) {expect(group_id === null || own.groups.some(({id}) => id === group_id)).toBe(true);expect(unit_id === null || own.units!.some(({id}) => id === unit_id)).toBe(true);}
  expect(own.control_group_id === null || own.groups.some(({id}) => id === own.control_group_id)).toBe(true);
};

/** The same with ids that only say which name in the list is meant: they mean nothing beyond that. */
function plain(own: Experiment): Experiment {
  const [groups, units] = (["groups", "units"] as const).map(kind => new Map(labelsOf(own, kind).map(({id}, index) => [id, `${index}`]))), group = <T extends {group_id?: string | null}>(place: T) => ({...place, group_id: place.group_id ? groups.get(place.group_id)! : null});
  return {...own, groups: own.groups.map(all => ({...all, id: groups.get(all.id)!})), units: own.units?.map(all => ({...all, id: units.get(all.id)!})), control_group_id: own.control_group_id ? groups.get(own.control_group_id)! : null, contrasts: own.contrasts?.map(pair => pair.map(group)),
    fields: Object.fromEntries(Object.entries(own.fields ?? {}).map(([image, place]) => [image, {...group(place), unit_id: place.unit_id ? units.get(place.unit_id)! : null}]))};
}
const same = (one: Experiment, other: Experiment) => sameExperiment(plain(one), plain(other));

it("gives back what one side did where the other did nothing, whatever was done, and can always be saved", () => {
  for (let seed = 1; seed <= 600; seed++) {
    const base = steps(seed, START, seed % 5), mine = steps(seed * 7, base, 1 + seed % 6), theirs = steps(seed * 13, base, 1 + seed % 4);
    const alone = merged(base, mine, base), other = merged(base, base, theirs), twice = merged(base, mine, mine), together = merged(base, mine, theirs).experiment;
    expect([seed, same(alone.experiment, mine), same(other.experiment, theirs), same(twice.experiment, mine), alone.over || alone.lost || other.over || other.lost || twice.over]).toEqual([seed, true, true, true, false]);
    valid(together);
  }
});

it("takes a step back also after others, and leaves what came since", () => {
  const first = rename(START, "groups", "10uM", "High"), second = moveTo(first, ["new"], "units", "Rep3"), back = undone(second, START, first);
  expect([back.groups.map(({label}) => label), back.units!.map(({label}) => label)]).toEqual([["DMSO", "1uM", "10uM"], ["Rep1", "Rep2", "Rep3"]]);
  expect(undone(first, START, first)).toBe(START);
});
