import {describe, expect, it} from "vitest";
import {EMPTY, moveTo, rename, setControl, tidy, type Experiment} from "./experiment";
import type {Live} from "./figure";
import {allPairs, pairsOf, togglePair, withoutPairs, type Compared} from "./pairs";

const images = ["a", "b", "c", "d"], names = ["DMSO", "low", "high", "rescue"];
const four = names.reduce((experiment, name, index) => moveTo(experiment, [images[index]], "groups", name), EMPTY), controlled = setControl(four, "DMSO");
const group = (id: string, level: string | null = null): Compared => ({group_id: id, level_id: level}), GROUPS = names.map(name => group(name));
/** The differences as "from → to". */
const read = ({contrasts}: Experiment) => contrasts?.map(([a, b]) => [b, a].map(({group_id, level_id}) => [level_id, group_id].filter(Boolean).join(" ")).join(" → "));

describe("the pairs that are compared", () => {
  it("begins with those that the figure shows, and takes one more or one less", () => {
    const shown = {changes: names.slice(1).map(name => ({group_a: `the ${name}`, group_b: "the DMSO"}))} as Live, now = pairsOf(controlled, shown, GROUPS.map(own => ({...own, condition: `the ${own.group_id}`})));
    const more = togglePair(controlled, now, group("rescue"), group("high"), GROUPS);
    expect(read(more)).toEqual(["DMSO → low", "DMSO → high", "DMSO → rescue", "high → rescue"]);
    // What was chosen counts, whatever the figure still shows.
    const less = togglePair(more, pairsOf(more, shown, []), group("DMSO"), group("low"), GROUPS);
    expect(read(less)).toEqual(["DMSO → high", "DMSO → rescue", "high → rescue"]);
    expect(withoutPairs(less).contrasts).toBeNull();
    expect(togglePair(less, less.contrasts!, group("low"), group("low"), GROUPS)).toBe(less);
  });
  it("sees a difference from the control, else from the group further left, and can take all", () => {
    const last = setControl(four, "rescue"), order = [group("DMSO"), group("low"), group("high"), group("rescue")];
    expect(read(togglePair(last, [], group("DMSO"), group("rescue"), order))).toEqual(["rescue → DMSO"]);
    expect(read(allPairs(four, GROUPS))).toEqual(["DMSO → low", "DMSO → high", "DMSO → rescue", "low → high", "low → rescue", "high → rescue"]);
    expect(read(togglePair(four, [[group("low"), group("DMSO")]], group("low"), group("DMSO"), GROUPS))).toEqual([]);
  });
  it("keeps what was chosen while names and images change, as far as both groups are there", () => {
    const chosen = {...controlled, contrasts: [[group("low"), group("DMSO")], [group("rescue"), group("high")]]};
    expect(read(rename(chosen, "groups", "high", "10 uM"))).toEqual(["DMSO → low", "high → rescue"]);
    // One group goes into another one: its pairs go with it, each once.
    expect(read(rename({...chosen, contrasts: [...chosen.contrasts, [group("rescue"), group("low")]]}, "groups", "high", "low"))).toEqual(["DMSO → low", "low → rescue"]);
    expect(read(moveTo(chosen, ["b"], "groups", "high"))).toEqual(["high → rescue"]);
    expect(moveTo(moveTo(chosen, ["b"], "groups", "high"), ["d"], "groups", "high").contrasts).toBeNull();
    // With a further difference there are other groups in the figure.
    const lines = ["HeLa", "A549"].map(label => ({id: label, label})), halves = tidy({...chosen, second: {label: null, levels: lines}, fields: Object.fromEntries(images.map((image, index) => [image, {...chosen.fields![image], level_id: lines[index < 2 ? 0 : 1].id}]))});
    expect(halves.contrasts).toBeNull();
    expect(read(togglePair(halves, [], group("low", "HeLa"), group("DMSO", "HeLa"), [group("DMSO", "HeLa"), group("low", "HeLa")]))).toEqual(["HeLa DMSO → HeLa low"]);
  });
});
