import {describe, expect, it} from "vitest";
import {EMPTY, moveTo, putBefore, rename, setControl, shift, type Experiment} from "./experiment";

/** Images named by hand, one after the other, as the researcher selects and names them. */
const named = (groups: readonly string[], start: Experiment = EMPTY) => groups.reduce((own, group, index) => moveTo(own, [`${Object.keys(start.fields ?? {}).length + index}`], "groups", group), start);
const shown = (experiment: Experiment) => experiment.groups.map(({id, label}) => `${label}${id === experiment.control_group_id ? " *" : ""}`);

describe("groups that are named by hand", () => {
  it("stand by their dose behind the control, whatever was named first", () => {
    expect(shown(named(["3nM", "0.012nM", "0.037nM", "1nM", "9nM", "81nM", "DMSO", "0.11nM", "0.33nM", "27nM"])))
      .toEqual(["DMSO *", "0.012nM", "0.037nM", "0.11nM", "0.33nM", "1nM", "3nM", "9nM", "27nM", "81nM"]);
    expect(shown(named(["V10", "D10", "D100", "V1", "DMSO", "V100", "D1"]))).toEqual(["DMSO *", "V1", "V10", "V100", "D1", "D10", "D100"]);
    expect(shown(named(["24 h", "0 h", "6 h"]))).toEqual(["0 h", "6 h", "24 h"]);
  });

  it("stay where they were named when nothing says what comes first", () => {
    expect(shown(named(["shRNA-2", "Rescue", "Empty"]))).toEqual(["shRNA-2", "Rescue", "Empty"]);
  });

  it("stay in the order that the researcher gave them, and a new one comes last", () => {
    const own = named(["DMSO", "1 nM", "10 nM"]), turned = putBefore(own, own.groups[2].id, own.groups[0].id);
    expect(shown(turned)).toEqual(["10 nM", "DMSO *", "1 nM"]);
    expect(shown(moveTo(turned, ["9"], "groups", "3 nM"))).toEqual(["10 nM", "DMSO *", "1 nM", "3 nM"]);
    // Put back as they stand by themselves, they are sorted again.
    expect(shown(moveTo(shift(shift(turned, turned.groups[0].id, 1), turned.groups[0].id, 1), ["9"], "groups", "3 nM"))).toEqual(["DMSO *", "1 nM", "3 nM", "10 nM"]);
  });

  it("have the control that their names say, until the researcher says otherwise", () => {
    const own = named(["Drug", "Vehicle"]);
    expect(shown(own)).toEqual(["Vehicle *", "Drug"]);
    const without = setControl(own, null);
    expect(shown(rename(without, "groups", own.groups[1].id, "Drug 1 µM"))).toEqual(["Vehicle", "Drug 1 µM"]);
    // Two names that may mean it tell nothing.
    expect(shown(named(["DMSO", "Untreated"], EMPTY))).toEqual(["DMSO *", "Untreated"]);
    const chosen = setControl(named(["WT", "KO", "Rescue"]), "KO");
    expect(shown(chosen)).toEqual(["KO *", "WT", "Rescue"]);
    expect(shown(moveTo(chosen, ["7"], "groups", "Control"))).toEqual(["KO *", "WT", "Rescue", "Control"]);
  });

  it("stand anew when a name is corrected", () => {
    const own = named(["1 nM", "10 nM", "5"]);
    expect(shown(rename(own, "groups", own.groups.find(({label}) => label === "5")!.id, "5 nM"))).toEqual(["1 nM", "5 nM", "10 nM"]);
    const later = named(["Cisplatin", "Contol"]);
    expect(shown(rename(later, "groups", later.groups.find(({label}) => label !== "Cisplatin")!.id, "Control"))).toEqual(["Control *", "Cisplatin"]);
  });
});

it("puts runs as they count", () => {
  const own = ["Rep10", "Rep2", "Rep1"].reduce((all, run, index) => moveTo(all, [`${index}`], "units", run), EMPTY as Experiment);
  expect(own.units?.map(({label}) => label)).toEqual(["Rep1", "Rep2", "Rep10"]);
});
