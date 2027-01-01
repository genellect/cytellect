/**
 * A plate drawn as a table: the letters of its rows at the side, the numbers of its columns above, and the conditions in the cells;
 * also several such plates below or beside each other, one for the drug and one for the dose. It becomes a list with one line for
 * every well, and is read like any other table.
 */
import type {Merge} from "./cells";
import {columnIn, PLATES, rowIn, wellName, type PlatedImages, type Well} from "./wells";

type Grid = ReadonlyArray<readonly string[]>;
/** One plate in the cells: where its first well lies, how many wells it has, and which one the first is. */
interface Block {top: number; left: number; rows: number; columns: number; first: Well; title: string; turned: boolean}

/** The next numbers in a row, one more in every cell: 1 to 12, or 2 to 11 where the edge was left out. */
function counted(line: readonly string[], from: number): {length: number; first: number} | null {
  const first = columnIn(line[from] ?? "");
  let length = 1;
  if (first === null) return null;
  while (from + length < line.length && columnIn(line[from + length]) === first + length) length++;
  return length > 2 ? {length, first} : null;
}
function blocksIn(rows: Grid, turned: boolean): Block[] {
  const found: Block[] = [];
  rows.forEach((line, top) => {
    for (let left = 1; left < line.length; left++) {
      const across = counted(line, left);
      if (!across) continue;
      // The letters stand beside the first column, with an empty cell between them at most.
      const side = [left - 1, left - 2].find(at => at >= 0 && rowIn(rows[top + 1]?.[at] ?? "") !== null);
      if (side !== undefined) {
        const first = rowIn(rows[top + 1][side])!;
        let down = 1;
        while (rowIn(rows[top + 1 + down]?.[side] ?? "") === first + down) down++;
        if (down > 1) found.push({top: top + 1, left, rows: down, columns: across.length, first: {row: first, column: across.first}, title: titleOf(rows, top, side, left + across.length), turned});
      }
      left += across.length - 1;
    }
  });
  return found;
}
/** What stands above a plate, or in its corner: the name of what its cells say. */
function titleOf(rows: Grid, top: number, side: number, end: number): string {
  const corner = rows[top][side];
  if (corner && !/^(?:rows?|cols?|columns?|rows? ?[/\\] ?col(?:umn)?s?|wells?|[<>\\/ -]+)$/i.test(corner)) return corner;
  for (let above = top - 1; above >= Math.max(0, top - 3); above--) {
    // The last line of the plate above is no title.
    if (rowIn(rows[above][side] ?? "") !== null && rows[above].slice(side + 1, end).filter(Boolean).length > 1) return "";
    const [text] = rows[above].slice(side, end).filter(Boolean);
    if (text) return text;
  }
  return "";
}

const turnedBy = (rows: Grid): string[][] => rows[0].map((_, column) => rows.map(row => row[column]));

/**
 * The plates of a table as a list: the well, and a column for each plate. Null when there is no plate. `wells`: those in the names
 * of the images; only with them a plate without its letters and numbers is known as one.
 */
export function listOfPlates(rows: Grid, merged: readonly Merge[] | null, wells: PlatedImages | null): string[][] | null {
  if (rows.length < 2 || rows[0].length < 2) return null;
  const own = rows.map(row => [...row]);
  for (const {row, column, rows: down, columns: across} of merged ?? []) for (let r = 0; r < down; r++) for (let c = 0; c < across; c++) if (own[row + r]?.[column + c] === "") own[row + r][column + c] = rows[row][column];
  let blocks = blocksIn(rows, false), grid = own;
  if (!blocks.length) {grid = turnedBy(own);blocks = blocksIn(turnedBy(rows), true);}
  if (!blocks.length && wells) {
    const all = [...wells.wells.values()], [low, high] = [Math.min, Math.max].map(end => ({row: end(...all.map(({row}) => row)), column: end(...all.map(({column}) => column))})), size = [rows.length, rows[0].length];
    // A whole plate, or exactly the part of it that was photographed.
    const whole = PLATES.some(([r, c]) => r === size[0] && c === size[1] && high.row < r && high.column < c), part = high.row - low.row + 1 === size[0] && high.column - low.column + 1 === size[1] && all.length >= 0.8 * size[0] * size[1];
    if (whole || part && size[0] > 1 && size[1] > 2) {grid = own;blocks = [{top: 0, left: 0, rows: size[0], columns: size[1], first: whole ? {row: 0, column: 0} : low, title: "", turned: false}];}
  }
  if (!blocks.length) return null;
  const wellAt = ({first, turned}: Block, r: number, c: number): Well => turned ? {row: first.row + r, column: first.column + c} : {row: first.row + r, column: first.column + c};
  /** The titles say plates, one after the other: Plate 1, Plate 2. Then a well comes once for each of them. */
  const stem = (title: string) => title.normalize("NFKC").toLowerCase().replace(/\d+|\b[a-h]\b/g, "#").trim(), plates = blocks.length > 1 && blocks.every(({title}) => title && stem(title) === stem(blocks[0].title) && /#/.test(stem(title))) && new Set(blocks.map(({title}) => title)).size === blocks.length;
  const lines = new Map<string, string[]>(), columns = plates ? 1 : blocks.length;
  blocks.forEach((block, index) => {
    for (let r = 0; r < block.rows; r++) for (let c = 0; c < block.columns; c++) {
      const cell = grid[block.top + r][block.left + c], name = wellName(wellAt(block, r, c)), key = plates ? `${index} ${name}` : name, line = lines.get(key) ?? [...plates ? [block.title] : [], name, ...new Array<string>(columns).fill("")];
      line[(plates ? 2 : 1) + (plates ? 0 : index)] = cell;
      lines.set(key, line);
    }
  });
  return [[...plates ? ["Plate"] : [], "Well", ...plates ? ["Condition"] : blocks.map(({title}) => title || "Condition")], ...lines.values()];
}
