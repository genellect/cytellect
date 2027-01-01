/**
 * A table as it lies on the clipboard: cells of Excel, Google Sheets, Numbers or LibreOffice, or the text of a CSV file.
 * What the cells mean is read in table.ts.
 */
export interface Cells {
  /** Every row has as many cells; what stands around a text is gone, a line break in it is a blank. */
  rows: string[][];
  /** The cells that were merged, where the clipboard says it: the text stands in the first of them. Null: nobody knows whether
   * an empty cell belongs to the one above it. */
  merged: Merge[] | null;
}
export interface Merge {row: number; column: number; rows: number; columns: number}

/** As many cells as a sheet of 5,000 images with 100 columns has; more are not looked at. */
const ROWS = 20_000, COLUMNS = 400;
const clean = (text: string) => text.replace(/[\u0000-\u001f\u00a0\u2028\u2029\u3000\s]+/g, " ").replace(/[\u200b\ufeff]/g, "").trim();

/** Cuts a text at a sign and at the ends of lines. A cell in quotes may hold both (`"10 nM\n24 h"`), and quotes written twice. */
function cut(text: string, sign: string): string[][] {
  const rows: string[][] = [[]];
  for (let at = 0; at <= text.length;) {
    let cell = "", quoted = -1;
    if (text[at] === "\"") {
      // A quote that is never closed before the end of its cell is a part of the text (5" dish).
      for (let end = at + 1; quoted < 0 && (end = text.indexOf("\"", end)) >= 0;) {
        if (text[end + 1] === "\"") end += 2;
        else if (end + 1 >= text.length || text[end + 1] === sign || text[end + 1] === "\n" || text[end + 1] === "\r") quoted = end;
        else break;
      }
    }
    if (quoted >= 0) {cell = text.slice(at + 1, quoted).replaceAll("\"\"", "\"");at = quoted + 1;}
    else {let end = at;while (end < text.length && text[end] !== sign && text[end] !== "\n" && text[end] !== "\r") end++;cell = text.slice(at, end);at = end;}
    rows.at(-1)!.push(clean(cell));
    if (at >= text.length) break;
    if (text[at] === sign) {at++;continue;}
    at += text[at] === "\r" && text[at + 1] === "\n" ? 2 : 1;
    if (rows.length > ROWS) break;
    rows.push([]);
  }
  return rows;
}

/** What divides the cells: a tab, as every program for tables copies them; else the comma or semicolon of a CSV file, where
 * nearly every line has the same number of them. */
function dividedBy(text: string): string | null {
  if (text.includes("\t")) return "\t";
  const found = [";", ",", "|"].flatMap(sign => {
    const counts = cut(text, sign).filter(row => row.some(Boolean)).map(row => row.length), most = counts.toSorted((a, b) => counts.filter(own => own === b).length - counts.filter(own => own === a).length)[0] ?? 0;
    return most > 1 && counts.length > 1 && counts.filter(own => own === most).length >= 0.8 * counts.length ? [{sign, most}] : [];
  });
  return found.sort((a, b) => b.most - a.most)[0]?.sign ?? null;
}

/** Rows of one length, without the empty ones around the table. */
function even(rows: string[][]): string[][] {
  const width = Math.min(COLUMNS, Math.max(0, ...rows.map(row => row.findLastIndex(Boolean) + 1)));
  let end = rows.length;
  while (end && !rows[end - 1].some(Boolean)) end--;
  return rows.slice(0, end).map(row => Array.from({length: width}, (_, at) => row[at] ?? ""));
}

/** The cells of a table that was copied as a page. They say which cells are merged, and an Excel cell with several lines
 * is one there. The page is only read: nothing in it is run or loaded. */
function pageOf(html: string): {rows: string[][]; merged: Merge[]} | null {
  if (!/<table[\s>]/i.test(html) || typeof DOMParser === "undefined") return null;
  const table = new DOMParser().parseFromString(html, "text/html").querySelector("table");
  if (!table) return null;
  const rows: string[][] = [], merged: Merge[] = [], taken = new Set<string>();
  for (const [row, line] of [...table.rows].slice(0, ROWS).entries()) {
    const cells: string[] = [];
    let column = 0;
    for (const cell of line.cells) {
      while (taken.has(`${row} ${column}`)) cells[column++] = "";
      // As wide as it is said to be, but never wider than a table can be.
      const down = Math.min(cell.rowSpan || 1, ROWS), across = Math.min(cell.colSpan || 1, COLUMNS);
      for (const line of cell.querySelectorAll("br")) line.replaceWith(" ");
      cells[column] = clean(cell.textContent ?? "");
      if (down > 1 || across > 1) {
        merged.push({row, column, rows: down, columns: across});
        for (let r = 0; r < down; r++) for (let c = 0; c < across; c++) if (r || c) taken.add(`${row + r} ${column + c}`);
      }
      for (let c = 1; c < across; c++) cells[column + c] = "";
      column += across;
    }
    rows.push(Array.from(cells, own => own ?? ""));
  }
  return {rows, merged};
}

/** The table on the clipboard; null when there is none of two columns or more. `html`: the same as a page, where there is one. */
export function cellsOf(text: string, html = ""): Cells | null {
  const sign = dividedBy(text), plain = sign === null ? null : even(cut(text.replace(/^\ufeff/, ""), sign)), page = pageOf(html);
  // A page without any text beside it, or one whose table is another one than the text.
  const rows = plain?.[0]?.length ? plain : page ? even(page.rows) : null;
  if (!rows || rows.length < 1 || rows[0].length < 2) return null;
  // Both begin at the same cell. Where their first texts differ, they are not the same table.
  const same = !!page && page.rows.slice(0, 40).every((row, at) => row.every((own, column) => !own || column >= rows[0].length || own.replace(/\s/g, "") === (rows[at]?.[column] ?? "").replace(/\s/g, "")));
  return {rows, merged: same ? page.merged.filter(({row, column}) => row < rows.length && column < rows[0].length) : null};
}
