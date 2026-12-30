// @vitest-environment jsdom
import {beforeEach, describe, expect, it} from "vitest";
import {addRun, assignFields, emptyDesign, unassignField} from "./experiment-design";
import {addedTo, byNames, firstShown, savedPlaces, savePlaces, toPlace, unattended, withPlaced, type Places} from "./import-places";
import type {ImportView} from "./imports";

const view = (id: string, fields: Array<[string, string[]?]>) => ({id: `at the service ${id}`, client_import_id: id, fields: fields.map(([field_id, replaces = []]) => ({field_id, name: field_id, path: `${field_id}.czi`, form: "f", replaces}))}) as unknown as ImportView;
const design = addRun(emptyDesign("pair"), {label: "Rep1", performed_on: null}), target = {group_id: design.groups[1].id, run_id: design.runs![0].id, sample: null};
const places: Places = {i1: {target, placed: []}}, all = new Set(["a", "b", "c"]);
beforeEach(() => sessionStorage.clear());

describe("images that were added to a cell of the experiment", () => {
  it("go there as they come, those of another import do not", () => {
    expect(toPlace(places, [view("i1", [["a"], ["b"], ["not-shown-yet"]]), view("i2", [["c"]])], design, all)).toEqual([{id: "i1", target, fields: ["a", "b"]}]);
    const placed = assignFields(design, ["a", "b"], target);
    expect(toPlace(places, [view("i1", [["a"], ["b"], ["c"]])], placed, all)).toEqual([{id: "i1", target, fields: ["c"]}]);
  });
  it("stay out when the researcher took them out, also once they are read in another way", () => {
    const done = withPlaced(places, [{id: "i1", target, fields: ["a"]}]), taken = unassignField(assignFields(design, ["a"], target), "a");
    expect(toPlace(done, [view("i1", [["a"], ["b"]])], taken, all)).toEqual([{id: "i1", target, fields: ["b"]}]);
    expect(toPlace(done, [view("i1", [["c", ["a"]]])], taken, all)).toEqual([]);
  });
  it("stay out also when they were taken out before they were saved: what the researcher saw there counts as placed", () => {
    // `a` stood in its cell on the screen, and the researcher took it out: the design is saved without it.
    const shown = toPlace(places, [view("i1", [["a"]])], design, all), done = withPlaced(places, shown);
    expect(shown).toEqual([{id: "i1", target, fields: ["a"]}]);expect(toPlace(done, [view("i1", [["a"], ["b"]])], design, all)).toEqual([{id: "i1", target, fields: ["b"]}]);
  });
  it("move no image that an earlier import had already, when files complete it", () => {
    expect(toPlace(addedTo({}, "i1", target, ["a"]), [view("i1", [["a"], ["b"]])], design, all)).toEqual([{id: "i1", target, fields: ["b"]}]);
  });
  it("go nowhere when the cell is gone", () => {
    expect(toPlace(places, [view("i1", [["a"]])], null, all)).toEqual([]);
    expect(toPlace(places, [view("i1", [["a"]])], emptyDesign("pair"), all)).toEqual([]);
  });
  it("keep their cell when the page is read again, in this tab alone; what cannot be read is none", () => {
    savePlaces({});expect(sessionStorage).toHaveLength(0);
    savePlaces(places);expect(savedPlaces()).toEqual(places);expect(localStorage).toHaveLength(0);
    sessionStorage.setItem("cytellect.import-places", "{");expect(savedPlaces()).toEqual({});
  });
});
describe("images that were read while no page was open", () => {
  const item = (id: string, fields: Array<[string, string[]?]>, theirs = false) => ({view: view(id, fields), theirs});
  it("are those that no analysis has taken up, once that is known; another window's are not", () => {
    const items = [item("i1", [["a"], ["b"]]), item("i2", [["c"]], true)];
    expect(unattended(items, null, null)).toEqual({all: [], arrange: []});
    expect(unattended(items, new Set(["a"]), null)).toEqual({all: ["b"], arrange: ["b"]});
  });
  it("are shown from the first one on, also when the list of images is ahead of what is told of their import", () => {
    const of = (id: string, own: string) => ({id, read: {how: {import_id: own}}}), told = new Set(["A01"]);
    expect(firstShown([of("A01", "i"), of("A12", "i")], ["A01"], told)).toBe("A01");
    expect(firstShown([of("A01", "i"), of("A12", "i")], ["A12", "A01"], new Set(["A01", "A12"]))).toBe("A01");
    // What was there before stays: of an earlier import, of this one, or added before there were imports.
    expect(firstShown([of("old", "h"), of("A01", "i")], ["A01"], told)).toBe("old");expect(firstShown([{id: "older"}, of("A01", "i")], ["A01"], told)).toBe("older");
    expect(firstShown([of("A12", "i"), of("A01", "i")], ["A01"], new Set(["A01", "A12"]))).toBe("A12");
  });
  it("wait on when they are read in another way, and stay out when the researcher took them out", () => {
    const {fields} = view("i1", [["a"], ["b2", ["b"]], ["c2", ["c"]]]);
    expect(byNames(["a", "b2", "c2"], fields, new Set(["b"]))).toEqual(["a", "b2"]);
  });
  it("are placed by their folders only when nothing of their import stands in the experiment", () => {
    const placed = assignFields(design, ["a"], target);
    expect(unattended([item("i1", [["a"], ["b"]]), item("i2", [["c"]])], new Set(), placed)).toEqual({all: ["a", "b", "c"], arrange: ["c"]});
  });
});
