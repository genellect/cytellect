import {describe, expect, it} from "vitest";
import {layouts, parts, span, tokens} from "./name-parts";

const cut = (name: string) => tokens(name).filter(token => token.kind !== "between").map(token => token.text);
/** The parts in which the names differ: for each layout, what every name has there, in the order of the names. */
const laid = (names: string[]) => layouts(names.map(tokens));
const differ = (names: string[]) => laid(names).map(layout => {
  const order = [...layout.names.keys()].sort((a, b) => layout.names[a] - layout.names[b]);
  return parts(names, layout).map(part => order.map(index => {
    const row = layout.rows[index], at = span(row, part), marker = part.marker === null ? null : row[part.marker];
    return at ? names[layout.names[index]].slice(marker ? marker.start : at.start, at.end) : "";
  }));
});

describe("the parts of file names", () => {
  it("cuts a name where letters, digits and separators meet, and keeps the name of a dye whole", () => {
    expect(cut("r02c02f01p01-ch1sk1fk1fl1")).toEqual(["r", "02", "c", "02", "f", "01", "p", "01", "ch", "1", "sk", "1", "fk", "1", "fl", "1"]);
    expect(cut("Cc1DAPI")).toEqual(["Cc", "1", "DAPI"]);
    expect(cut("controlDAPI_Alexa Fluor 488_Hoechst33342_Cy3")).toEqual(["control", "DAPI", "Alexa Fluor 488", "Hoechst33342", "Cy3"]);
    expect(cut("channelhoechst_gfp_seq0001c1xy01")).toEqual(["channel", "hoechst", "gfp", "seq", "0001", "c", "1", "xy", "01"]);
    // A name in Japanese is cut as well when its marks are stored apart, as macOS does and as they are in half width.
    for (const donor of ["\u30c9\u30ca\u30fc".normalize("NFD"), "\uff84\uff9e\uff85\uff70"]) expect(cut(`${donor}1\u56de\u76eeDAPI`)).toEqual(["\u30c8\u3099\u30ca\u30fc", "1", "\u56de\u76ee", "DAPI"]);
    // An identifier is one piece, also when it is written on to the number before it.
    expect(tokens("A01_s1_w164FBEEF7-F77C-4892-86F5-72D0160D4FB2").map(token => token.kind).filter(kind => kind !== "between")).toEqual(["word", "number", "word", "number", "word", "number", "id"]);
    // Every piece knows where it stands in the name.
    const name = "視野 1_DAPI-20x";
    for (const {start, end, text} of tokens(name)) expect(name.slice(start, end)).toBe(text);
  });
  it("finds the parts that change, with what is counted", () => {
    expect(differ(["A01_s1_w1", "A01_s2_w1", "A01_s1_w2"])).toEqual([[["s1", "s2", "s1"], ["w1", "w1", "w2"]]]);
    // A word that only some names have goes with the word that settles whether it is there.
    expect(differ(["f1_dapi", "f1_pm-647", "f1_vsvg-cfp"])).toEqual([[["dapi", "pm-647", "vsvg-cfp"]]]);
    // A time stays with its unit: 0h_green is no colour called h_green.
    expect(differ(["0h_green_1", "3h_green_1", "SBS_red_1"]).flat()).toContainEqual(["0h", "3h", "SBS"]);
  });
  it("cuts long numbers where they change, with the zeros each count begins with", () => {
    expect(differ(["002002-1-001001001", "002002-1-001001002", "002002-1-001002001"])).toEqual([[["001", "001", "002"], ["001", "002", "001"]]]);
    // A time of the day is one number.
    expect(differ(["A_101500", "A_101503", "A_101610"])).toEqual([[["101500", "101503", "101610"]]]);
  });
  it("lays only names over each other that are written alike", () => {
    expect(laid(["A01_DAPI", "A02_GFP", "Overview of the plate"]).map(layout => layout.names)).toEqual([[0, 1], [2]]);
    expect(laid([])).toEqual([]);
  });
});
