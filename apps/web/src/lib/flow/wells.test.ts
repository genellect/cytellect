import {describe, expect, it} from "vitest";
import {columnIn, plateOf, rowIn, wellIn, wellKey, wellName, wellsIn, wellsOfNames, type Well} from "./wells";

const names = (own: readonly string[]) => own.map(name => ({id: name, names: name.split("/")})), read = (own: readonly string[]) => {
  const plated = wellsOfNames(names(own));
  return plated && {wells: own.map(name => {const well = plated.wells.get(name);return well ? wellName(well) : null;}), plates: [...new Set(plated.plates.values())], sure: plated.sure};
};
const wellsNamed = (wells: Well[] | null) => wells?.map(wellName) ?? null;

describe("a cell that is a well", () => {
  it("is one in every spelling", () => {
    for (const text of ["B2", "b02", "B - 02", "B_2", "Well B2", "r02c02", "R2C2", "row 2 col 2", "Ｂ２"]) expect([text, wellIn(text)]).toEqual([text, {row: 1, column: 1}]);
    expect([wellIn("P24"), wellIn("AF48")]).toEqual([{row: 15, column: 23}, {row: 31, column: 47}]);
    for (const text of ["B", "2", "B49", "Q1", "B2x", "WT2", "IF6", "B2.5", "r0c1", "0.5"]) expect([text, wellIn(text)]).toEqual([text, null]);
  });
  it("may name several, or a part of the plate from corner to corner", () => {
    expect(wellsNamed(wellsIn("A1, A2; B1"))).toEqual(["A1", "A2", "B1"]);
    expect(wellsNamed(wellsIn("B2-C3"))).toEqual(["B2", "B3", "C2", "C3"]);
    expect(wellsNamed(wellsIn("A01:A03"))).toEqual(["A1", "A2", "A3"]);
    expect([wellsIn("C3-B2"), wellsIn("A1, DMSO"), wellsIn("")]).toEqual([null, null, null]);
  });
  it("has its row and its column in headers of their own", () => {
    expect(["B", "Row B", "b:", "2", "AB", "Q"].map(rowIn)).toEqual([1, 1, 1, null, 27, null]);
    expect(["2", "02", "Col 2", "2.0", "0", "49", "B"].map(columnIn)).toEqual([1, 1, 1, 1, null, null, null]);
  });
});

describe("the wells in the names of images", () => {
  it("are the letter and number that stands at one place in all names and differs the most", () => {
    // E14 is a cell line, H2A a histone; the well is what changes.
    expect(read(["E14_H2A_B02.tif", "E14_H2A_B03.tif", "E14_H2A_C02.tif", "E14_H2A_C03.tif"])).toEqual({wells: ["B2", "B3", "C2", "C3"], plates: ["E14_H2A"], sure: true});
    expect(read(["exp/B - 02(fld 1).tif", "exp/C - 11(fld 1).tif"])).toEqual({wells: ["B2", "C11"], plates: ["exp"], sure: true});
    expect(read(["r02c03f01.tif", "r05c10f01.tif"])).toEqual({wells: ["B3", "E10"], plates: [""], sure: true});
    // The microscope counts its pictures behind the well; the folder may be the well.
    expect(read(["A01f00d0.C01", "A02f00d0.C01"])!.wells).toEqual(["A1", "A2"]);
    expect(read(["A1/Image_0001.tif", "B2/Image_0001.tif"])).toEqual({wells: ["A1", "B2"], plates: [""], sure: false});
  });
  it("lie on several plates where the names say something else before them", () => {
    expect(read(["Plate1/A01.tif", "Plate1/A02.tif", "Plate2/A01.tif", "Plate2/A02.tif"])!.plates).toEqual(["Plate1", "Plate2"]);
  });
  it("are none where a letter with a number is something else, or is missing in many names", () => {
    expect(read(["20230407_1.nd2", "20230407_2.nd2"])).toBeNull();
    expect(read(["WT_mouse1.tif", "KO_mouse2.tif", "KO_mouse3.tif"])).toBeNull();
    expect(read(["A1.tif", "overview.tif", "map.tif"])).toBeNull();
  });
});

describe("the picture of the plate", () => {
  const picture = (own: readonly string[]) => plateOf(wellsOfNames(names(own)), own), plate = (rows: string, columns: readonly number[], text = (row: string, column: number) => `${row}${String(column).padStart(2, "0")}.tif`) => [...rows].flatMap(row => columns.map(column => text(row, column)));
  it("is the smallest plate that holds all wells", () => {
    expect(picture(plate("BC", [2, 11]))).toMatchObject({rows: 8, columns: 12, plates: ["プレート"]});
    expect(picture(plate("AB", [1, 2]))).toMatchObject({rows: 2, columns: 3});
    expect(picture(plate("AP", [1, 24]))).toMatchObject({rows: 16, columns: 24});
  });
  it("keeps the images of several plates apart, by the part of their names that differs", () => {
    const own = ["screen/day1 P1/x", "screen/day1 P2/x"].flatMap(folder => plate("AB", [1, 2]).map(name => `${folder}/${name}`)), drawn = picture(own)!;
    expect(drawn.plates).toEqual(["day1 P1", "day1 P2"]);
    expect(drawn.images.get(wellKey({row: 0, column: 0}))).toEqual([{id: "screen/day1 P1/x/A01.tif", plate: "day1 P1"}, {id: "screen/day1 P2/x/A01.tif", plate: "day1 P2"}]);
  });
  it("is not drawn for letters with numbers that are no plate", () => {
    // Animals 1 to 6 of cage A, and a few places far apart.
    expect(picture([1, 2, 3, 4, 5, 6].map(number => `A${number}.tif`))).toBeNull();
    expect(picture(["A1.tif", "C7.tif", "F2.tif", "H11.tif", "B9.tif"])).toBeNull();
    // Written as only wells are, one row will do.
    expect(picture(plate("A", [1, 2, 3, 4]))).toMatchObject({rows: 3, columns: 4});
  });
});
