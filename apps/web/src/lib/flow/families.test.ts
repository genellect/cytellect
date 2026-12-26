import {describe, expect, it} from "vitest";
import {familiesOf} from "./families";

const written = (names: string[]) => {const {short, families} = familiesOf(names);return [short, families.map(({name, from, to}) => `${name} ${from}-${to}`)];};

describe("the doses of one drug", () => {
  it("are written with the name of the drug once", () => {
    expect(written(["DMSO 0.10%", "Paclitaxel 0.012nM", "Paclitaxel 0.037nM", "Paclitaxel 1 nM"])).toEqual([["DMSO 0.10%", "0.012nM", "0.037nM", "1 nM"], ["Paclitaxel 1-3"]]);
    expect(written(["WT", "ActD_5nM", "ActD_50nM", "CX-5461 100 nM", "CX-5461 1 µM"])).toEqual([["WT", "5nM", "50nM", "100 nM", "1 µM"], ["ActD 1-2", "CX-5461 3-4"]]);
    expect(written(["ActD 5nM 6h", "ActD 5nM 24h", "5-FU 10 µM", "5-FU 30 µM"])).toEqual([["6h", "24h", "10 µM", "30 µM"], ["ActD 5nM 0-1", "5-FU 2-3"]]);
  });
  it("keep their whole names where nothing is shared", () => {
    for (const names of [["DMSO", "ActD 5nM", "CX 1uM"], ["1 nM", "10 nM"], ["WT", "KO"], ["Rescue 1 µM", "KO", "Rescue 3 µM"], ["ActD 5nM"], []]) expect(written(names)).toEqual([names, []]);
  });
});
