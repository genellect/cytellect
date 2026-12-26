// @vitest-environment jsdom
import {describe, expect, it} from "vitest";
import {cellsOf} from "./cells";

const rows = (text: string, html = "") => cellsOf(text, html)?.rows ?? null;

describe("the cells that are copied", () => {
  it("are divided by tabs, also where a cell holds a comma, a line break or a quote", () => {
    // Excel puts a cell with a line break or a quote in quotes, and writes a quote twice.
    expect(rows("Image\tTreatment\r\n1\t\"10 nM\r\nPaclitaxel, 24 h\"\r\n2\t\"5\"\" dish\"\r\n")).toEqual([["Image", "Treatment"], ["1", "10 nM Paclitaxel, 24 h"], ["2", "5\" dish"]]);
    // A quote that is no pair is a part of the text.
    expect(rows("Image\tDish\n1\t\"5 inch\n2\t5\" glass")).toEqual([["Image", "Dish"], ["1", "\"5 inch"], ["2", "5\" glass"]]);
  });
  it("are divided by the sign that nearly every line of a CSV file has equally often", () => {
    expect(rows("﻿Image;Group;Ratio\na1;WT;0,5\na2;KO;0,7\n")).toEqual([["Image", "Group", "Ratio"], ["a1", "WT", "0,5"], ["a2", "KO", "0,7"]]);
    expect(rows("Image,Group\na1,\"WT, untreated\"\na2,KO")).toEqual([["Image", "Group"], ["a1", "WT, untreated"], ["a2", "KO"]]);
  });
  it("are rows of one length, without the empty ones around the table", () => {
    expect(rows("a\tb\t\n1\t2\t\n\n3\t\t\n\t\t\n")).toEqual([["a", "b"], ["1", "2"], ["", ""], ["3", ""]]);
    expect(rows("a\tb\n　1　\t2 ​")).toEqual([["a", "b"], ["1", "2"]]);
  });
  it("are none when there are fewer than two columns", () => {
    for (const text of ["", "one cell", "a\nb\nc", "A sentence, with one comma.\nAnother line without one", "\t\n\t"]) expect(cellsOf(text)).toBeNull();
  });
  it("know which cells were merged where the program copies the table as a page as well", () => {
    const text = "Group\tImage\nWT\t1\n\t2\nKO\t3\n\t4", page = `<html><body><table><tr><td>Group</td><td>Image</td></tr><tr><td rowspan=2>WT</td><td>1</td></tr><tr><td>2</td></tr><tr><td rowspan="2">KO</td><td>3</td></tr><tr><td>4</td></tr></table></body></html>`;
    expect(cellsOf(text, page)).toEqual({rows: [["Group", "Image"], ["WT", "1"], ["", "2"], ["KO", "3"], ["", "4"]], merged: [{row: 1, column: 0, rows: 2, columns: 1}, {row: 3, column: 0, rows: 2, columns: 1}]});
    // Nothing is known of them without the page, or when the page is another table.
    expect(cellsOf(text)!.merged).toBeNull();
    expect(cellsOf(text, "<table><tr><td>Mouse</td><td>1</td></tr></table>")!.merged).toBeNull();
    // The page alone will do, with a cell of several lines and one that is two columns wide.
    expect(cellsOf("", "<table><tr><td colspan=2>Plate<br>1</td></tr><tr><td>A1</td><td>WT</td></tr></table>")).toEqual({rows: [["Plate 1", ""], ["A1", "WT"]], merged: [{row: 0, column: 0, rows: 1, columns: 2}]});
  });
});
