"use client";
import {useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent} from "react";
import {rowName, type PlatePicture} from "@/lib/flow/wells";
import {Menu} from "./Menu";
import styles from "./plate.module.css";

interface Props {
  plate: PlatePicture;
  /** The name of the group of an image; empty where it has none. */
  groupOf: (image: string) => string;
  selected: ReadonlySet<string>; onSelect: (selected: ReadonlySet<string>) => void;
}
/** A place on the picture: a well, or with -1 the letter of a row, the number of a column, or the corner for the whole plate. */
interface Place {row: number; column: number}
const same = (a: Place | null, b: Place) => a?.row === b.row && a.column === b.column;
/** The width of a well: a plate of 384 is as wide as one of 96. */
const sizeOf = (columns: number) => columns > 24 ? 12 : columns > 12 ? 17 : columns > 8 ? 25 : 34;
/** What the picture takes of the height of the panel: its title, the numbers, the rows, and the space below it (plate.module.css). */
export const heightOf = ({rows, columns}: PlatePicture) => 46 + (rows + 1) * sizeOf(columns) + 26;

/** The plate that the images were taken from. It is a way to choose images: wells are swept, or a letter or a number is pressed, and
 * what can be done with chosen images is done with these. */
export function Plate({plate: {rows, columns, plates, images}, groupOf, selected, onSelect}: Props) {
  /** `sweep`: the wells under the hand, from the first to the one where it is now. `add`: beside those that are chosen already. */
  const [only, setOnly] = useState<string | null>(null), [sweep, setSweep] = useState<{from: Place; to: Place; add: boolean} | null>(null), [stop, setAt] = useState<Place>({row: 0, column: 0}), help = useId();
  /** Where the keys are; a smaller plate, once images are gone, still has one place that the tab key reaches. */
  const at = useMemo(() => ({row: Math.min(stop.row, rows - 1), column: Math.min(stop.column, columns - 1)}), [stop, rows, columns]);
  const grid = useRef<HTMLDivElement>(null), one = only !== null && plates.includes(only) ? only : null;
  const inWell = (row: number, column: number) => (images.get(`${row} ${column}`) ?? []).filter(({plate}) => one === null || plate === one).map(({id}) => id);
  /** The images from one place to another: letters and numbers stand for all wells of their row or column. */
  const between = (a: Place, b: Place) => {
    const span = (x: number, y: number, end: number) => x < 0 || y < 0 ? [0, end - 1] : [Math.min(x, y), Math.max(x, y)], [top, bottom] = span(a.row, b.row, rows), [left, right] = span(a.column, b.column, columns), found: string[] = [];
    for (let row = top; row <= bottom; row++) for (let column = left; column <= right; column++) found.push(...inWell(row, column));
    return found;
  };
  const take = (own: readonly string[], add: boolean) => {
    if (!add) {onSelect(new Set(own));return;}
    // What is chosen already is given back, as with a single image.
    const next = new Set(selected), all = own.length > 0 && own.every(id => next.has(id));
    for (const id of own) if (all) next.delete(id);else next.add(id);
    onSelect(next);
  };
  const placeOf = (event: PointerEvent) => {const cell = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLElement>("[data-row]");return cell && grid.current?.contains(cell) ? {row: Number(cell.dataset.row), column: Number(cell.dataset.column)} : null;};
  const down = (event: PointerEvent<HTMLDivElement>) => {
    const place = event.button === 0 ? placeOf(event) : null;
    if (!place) return;
    event.currentTarget.setPointerCapture(event.pointerId);setSweep({from: place, to: place, add: event.ctrlKey || event.metaKey || event.shiftKey});setAt(place);
  };
  const move = (event: PointerEvent) => {const place = sweep && placeOf(event);if (place && !same(sweep.to, place)) setSweep({...sweep, to: place});};
  const up = (event: PointerEvent) => {if (sweep) take(between(sweep.from, placeOf(event) ?? sweep.to), sweep.add);setSweep(null);};
  const [anchor, setAnchor] = useState<Place | null>(null), focus = useRef(false);
  useEffect(() => {if (focus.current) {focus.current = false;grid.current?.querySelector<HTMLElement>(`[data-row="${at.row}"][data-column="${at.column}"]`)?.focus();}}, [at]);
  const keys = (event: KeyboardEvent) => {
    const step = ({ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1]} as Record<string, [number, number]>)[event.key];
    // To the letter of the row and to its last well; with Ctrl to the corner and to the last well of the plate.
    const whole = event.ctrlKey || event.metaKey, end = event.key === "Home" ? {row: whole ? -1 : at.row, column: -1} : event.key === "End" ? {row: whole ? rows - 1 : at.row, column: columns - 1} : null;
    if (step || end) {
      event.preventDefault();
      const next = end ?? {row: Math.min(rows - 1, Math.max(-1, at.row + step[0])), column: Math.min(columns - 1, Math.max(-1, at.column + step[1]))};
      focus.current = !same(at, next);setAt(next);
      // With the shift key, all wells from the first to this one.
      if (event.shiftKey) {const start = anchor ?? at;setAnchor(start);take(between(start, next), false);} else setAnchor(null);
    } else if (event.key === " " || event.key === "Enter") {event.preventDefault();take(between(at, at), true);}
  };
  const sweeping = sweep ? new Set(between(sweep.from, sweep.to)) : null, size = sizeOf(columns);
  const cell = (row: number, column: number) => {
    const own = row < 0 || column < 0 ? between({row, column}, {row, column}) : inWell(row, column), chosen = own.length > 0 && own.every(id => sweeping ? sweeping.has(id) || sweep!.add && selected.has(id) : selected.has(id)), groups = [...new Set(own.map(groupOf))];
    const name = row < 0 ? column < 0 ? "プレート全体" : `${column + 1} 列` : column < 0 ? `${rowName(row)} 行` : `${rowName(row)}${column + 1}`, said = groups.filter(Boolean).join("、");
    const props = {role: row < 0 ? "columnheader" : column < 0 ? "rowheader" : "gridcell", "data-row": row, "data-column": column, tabIndex: same(at, {row, column}) ? 0 : -1, "aria-selected": chosen, onFocus: () => {if (!same(at, {row, column})) setAt({row, column});}};
    if (row < 0 || column < 0) return <span key={column} {...props} className={styles.edge} aria-label={`${name}、${own.length} 枚`} data-empty={!own.length || undefined}>{row < 0 ? column < 0 ? "" : columns > 24 && column % 2 ? "" : column + 1 : rowName(row)}</span>;
    return <span key={column} {...props} className={styles.well} aria-label={own.length ? `${name}、${own.length} 枚${said ? `、${said}` : ""}` : `${name}、画像なし`} title={own.length ? `${name}${said ? `：${said}` : ""}` : undefined} data-state={!own.length ? "empty" : groups.includes("") ? "open" : "done"}/>;
  };
  return <div className={styles.plate}>
    <div className={styles.title}><h3>ウェルで選ぶ</h3>{plates.length > 1 && <Menu label={one ?? `プレート ${plates.length} 枚を重ねる`} choices={[{key: "", label: `${plates.length} 枚を重ねる`, chosen: one === null, onChoose: () => setOnly(null)}, ...plates.map(name => ({key: name, label: name, chosen: one === name, onChoose: () => setOnly(name)}))]}/>}</div>
    <span id={help} hidden>矢印キーでウェルを移る。スペースで選ぶ。Shift と矢印キーで、続けて選ぶ。</span>
    <div ref={grid} role="grid" aria-label="プレート" aria-multiselectable="true" aria-describedby={help} className={styles.grid} style={{["--well" as string]: `${size}px`, ["--columns" as string]: columns}}
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => setSweep(null)} onKeyDown={keys}>
      {Array.from({length: rows + 1}, (_, row) => <div role="row" key={row} className={styles.row}>{Array.from({length: columns + 1}, (_, column) => cell(row - 1, column - 1))}</div>)}
    </div>
  </div>;
}
