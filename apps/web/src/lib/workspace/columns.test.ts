import {describe, expect, it} from "vitest";
import {outlinesFrom, rowsOf, withOutlines, withRows} from "./columns";

const rows = [
  {region_id: 1, channel_id: "c1", mean: 557.6428571428571, mean_corrected: null, touches_border: false, missing_pixels: 3},
  {region_id: 1, channel_id: "c2", mean: null, mean_corrected: null, touches_border: false}];
const columns = {count: 2, same: {region_id: 1, mean_corrected: null, touches_border: false},
  each: {channel_id: ["c1", "c2"], mean: [557.6428571428571, null], missing_pixels: [3, null]}, optional: ["missing_pixels"]};
const regions = [{id: 4, points: [[7171.5, 147], [7170, 146.5], [7171.5, 147]]}, {id: 4, points: [[0, 0.5], [2, 0]]}];
const steps = {ids: [4, 4], steps: [[14343, 294, -3, -1, 3, 1], [0, 1, 4, -1]]};

describe("results in columns", () => {
  it("gives the rows with all digits, a value that is null, and none where a row has none", () => {
    expect(rowsOf(columns)).toStrictEqual(rows);expect(rowsOf({count: 0, same: {}, each: {}, optional: []})).toEqual([]);
  });
  it("gives the corners of every outline where they were", () => expect(outlinesFrom(steps)).toEqual(regions));
  it("reads both forms: a service of an earlier version and a recording answer with rows and points", () => {
    const report = (table: object) => ({revision_id: "r", field_tables: {f: {protocol_version: "3.0.0", ...table}}});
    expect(withRows(report({columns}))).toStrictEqual(report({rows}));expect(withRows(report({rows}))).toStrictEqual(report({rows}));
    const masks = {regions, metadata: {mask_revision_id: "m"}};
    expect(withOutlines({...masks, regions: steps as never})).toEqual(masks);expect(withOutlines(masks)).toBe(masks);expect(withOutlines(null)).toBeNull();
  });
});
