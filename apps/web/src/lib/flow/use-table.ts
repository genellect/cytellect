"use client";
import {useEffect, useEffectEvent, useState} from "react";
import {divided, dividedAnew, dividedBy, knownBefore, type Divided} from "./by-table";
import {cellsOf, type Cells} from "./cells";
import type {Experiment} from "./experiment";
import {readNames} from "./image-names";
import {readBy, readOtherwise, readTable, type Table, type Use} from "./table";
import type {NamedImage} from "./table-key";

export interface PastedTable {
  /** What the table made of the images, until something else is changed or it is closed. */
  made: Divided | null; close: () => void;
  /** Takes what was copied; false when it is no table of two columns or more. */
  paste: (data: DataTransfer | null) => boolean;
  /** A table came while the images were still read: it divides them when all are here. */
  waiting: boolean;
  /** No cell of the table that was pasted last stands in the names of the images. */
  nothing: boolean;
  /** Two numbers of the names fit the table as well, and only the researcher knows which one it means: each with an image that
   * shows the difference. Nothing is divided before one is chosen. */
  choices: ReadonlyArray<{image: string; cell: string; take: () => void}>;
  /** Another use of the columns, from which everything is divided anew. */
  use: (uses: readonly Use[]) => void;
  /** Finds the images by another column, or by the other number in their names. */
  find: (by: {column: number} | {table: Table}) => void;
  /** The column that was to find them, and whose cells stand in no name. */
  missed: number | null;
}

/** The researcher's own table, pasted anywhere on the screen but into a field. `ready`: all images are here. */
export function useTable({experiment, images, ready, change, onTaken}: {experiment: Experiment; images: readonly NamedImage[]; ready: boolean; change: (next: Experiment) => void; /** The images were divided by a table that was copied just now. */ onTaken?: (next: Experiment, cells: Cells) => void}): PastedTable {
  const [held, setHeld] = useState<Cells | null>(null), [without, setWithout] = useState<Experiment | null>(null), [closed, setClosed] = useState<Experiment | null>(null), [missed, setMissed] = useState<{experiment: Experiment; column: number} | null>(null), [open, setOpen] = useState<{experiment: Experiment; tables: readonly Table[]; cells: Cells} | null>(null);
  const taken = (table: Table, cells: Cells) => {const next = divided(experiment, table, knownBefore(experiment, readNames(images)));change(next);onTaken?.(next, cells);};
  const divide = (cells: Cells) => {
    const table = readTable(cells, images);
    setWithout(table ? null : experiment);setOpen(table?.other ? {experiment, tables: [table, readOtherwise(table)], cells} : null);
    if (table && !table.other) taken(table, cells);
  };
  const paste = (data: DataTransfer | null) => {
    const cells = data ? cellsOf(data.getData("text/plain"), data.getData("text/html")) : null;
    if (cells) {if (ready) divide(cells);else setHeld(cells);}
    return cells !== null;
  };
  const late = useEffectEvent(() => {if (held) {setHeld(null);divide(held);}});
  useEffect(() => {if (held && ready) late();}, [held, ready]);
  const onPaste = useEffectEvent((event: ClipboardEvent) => {if (images.length && !(event.target as HTMLElement).closest?.("input, textarea, select, [contenteditable]") && paste(event.clipboardData)) event.preventDefault();});
  useEffect(() => {const own = (event: ClipboardEvent) => onPaste(event);window.addEventListener("paste", own);return () => window.removeEventListener("paste", own);}, []);
  const now = dividedBy(experiment), anew = (own: {table?: Table; uses?: readonly Use[]}) => {if (now) change(dividedAnew(experiment, now, own));};
  const cellOf = (table: Table, image: string) => {const [row] = table.found.get(image) ?? [];return row === undefined ? "" : table.columns.flatMap(({key}, column) => key ? [table.rows[row][column]] : []).join(" ");};
  const [first, second] = open && open.experiment === experiment ? open.tables : [], differs = first && second && images.find(({id}) => cellOf(first, id) && cellOf(second, id) && cellOf(first, id) !== cellOf(second, id))?.id;
  return {made: closed === experiment ? null : now, close: () => {setClosed(experiment);setWithout(null);setOpen(null);}, paste, choices: differs ? [first, second].map(table => ({image: differs, cell: cellOf(table, differs), take: () => {setOpen(null);taken(table, open!.cells);}})) : [], waiting: held !== null, nothing: without === experiment, use: uses => anew({uses}),
    missed: missed?.experiment === experiment ? missed.column : null,
    find: by => {const table = "table" in by ? by.table : now && readBy(now.table, by.column);if (table) anew({table});else if ("column" in by) setMissed({experiment, column: by.column});}};
}
