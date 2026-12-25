// @vitest-environment jsdom
import {beforeEach, describe, expect, it} from "vitest";
import {addRun, assignFields, emptyDesign, unassignField} from "./experiment-design";
import {savedPlaces, savePlaces, toPlace, withPlaced, type Places} from "./import-places";
import type {ImportView} from "./imports";

const view = (id: string, fields: Array<[string, string[]?]>) => ({id, fields: fields.map(([field_id, replaces = []]) => ({field_id, name: field_id, path: `${field_id}.czi`, form: "f", replaces}))}) as unknown as ImportView;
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
