"use client";
import {useEffect, useId, useMemo, useRef, useState, type DragEvent, type KeyboardEvent, type ReactNode} from "react";
import {gridOf, move, rename, setControl, shift, type Column, type Experiment, type Grid, type Label, type Move} from "@/lib/flow/experiment";
import {familiesOf} from "@/lib/flow/families";
import {nextPicture} from "@/lib/flow/next-picture";
import {useWidth} from "@/lib/flow/use-width";
import type {ReviewField} from "@/lib/workspace/review-preview";
import type {Point} from "@/lib/types";
import {RunMark} from "./ComparisonFigure";
import {EditableName, Menu} from "./Menu";
import {Thumbnail, type ShownStain, type ThumbnailProps} from "./Thumbnail";
import styles from "./images-panel.module.css";

export interface ImageView {outlines?: ReadonlyArray<{id: number; points: readonly Point[]}>; positive: ReadonlySet<number> | null; state: ThumbnailProps["state"]; count: number | null}
interface Props {
  experiment: Experiment; fields: readonly ReviewField[]; view: (field: string) => ImageView;
  stains: readonly ShownStain[];
  /** Where the name of a run comes from, by its id (called.ts). */
  sources: ReadonlyMap<string, string>;
  /** The colour of a run in the figure; null where the groups have the colours. */
  colourOf: (run: {id: string; label: string}) => string | null;
  /** The height that is there for them: the pictures are as large as lets all of them be seen. */
  height: number;
  opened: string | null; selected: ReadonlySet<string>;
  /** On a screen that is touched: a tap chooses an image instead of opening it. */
  choosing: boolean;
  onOpen: (field: string) => void;
  /** An image comes near the part of the page that is seen, or leaves it. */
  onNear: (field: string, near: boolean) => void;
  /** The images ticked for a change of their group or run. */
  onSelect: (selected: ReadonlySet<string>) => void;
  onChange: (next: Experiment) => void;
  /** What helps to find the groups of the images that have none (a table, a picture of their plate). */
  beside?: ReactNode;
}

/** Between two pictures, beside the names of the runs, beside a group, below a row, and above the pictures of an animal
 * (images-panel.module.css). */
const GAP = 6, NAMES = 112, BELOW = 10, TITLE = 30, HEADING = 64, LEAST = 48, MOST = 200;
/** The doses of a plate stand closer together than two or three groups. */
const MANY = 7, beside = (groups: number) => groups < MANY ? 16 : 8;

/** How many images stand together, one list for every column that has rows of its own: the runs share theirs. */
const rowsOf = (grid: Grid): number[][] => grid.rows ? [grid.rows.map(row => Math.max(...row.cells.map(cell => cell.length)))] : grid.stacks.map(stacks => stacks.map(({images}) => images.length));

/** The width of a picture and how many stand side by side: the largest at which all images are seen at once, between 48 and
 * 200 pixels. ``ratio``: height by width of the images. */
export function pictureSize(grid: Grid, width: number, height: number, ratio = 1): {size: number; across: number} {
  const column = (width - (grid.rows ? Math.min(NAMES, width / 5) : 0)) / Math.max(1, grid.columns.length) - beside(grid.columns.length), rows = rowsOf(grid), most = Math.max(1, ...rows.flat());
  let best = {size: 0, across: 1};
  for (let across = 1; across <= most; across++) {
    const wide = (column - GAP * (across - 1)) / across;
    if (wide < LEAST) break;
    // As high as lets the longest column of images end above the lower edge.
    const high = Math.min(...rows.map(own => {
      const lines = own.reduce((sum, count) => sum + Math.ceil(count / across), 0);
      return ((height - HEADING - own.length * (BELOW + (grid.rows ? 0 : TITLE))) / Math.max(1, lines) - GAP) / ratio;
    }));
    const size = Math.floor(Math.min(MOST, wide, high));
    if (size > best.size) best = {size, across};
  }
  return best.size >= LEAST ? best : {size: LEAST, across: Math.min(most, Math.max(1, Math.floor((column + GAP) / (LEAST + GAP))))};
}

/** The images in the order in which they stand: run by run, or animal by animal, and those without a group at the end. */
export const standing = (grid: Grid): string[] => [...grid.rows ? grid.rows.flatMap(row => row.cells.flat()) : grid.stacks.flat().flatMap(({images}) => images), ...grid.loose];

const IMAGES = "application/x-cytellect-images";
/** A place that takes images which are dragged there. */
function useDrop(onDrop: (images: string[], to: Move) => void) {
  const [over, setOver] = useState<string | null>(null);
  return (key: string, to: Move) => ({"data-over": over === key || undefined,
    onDragOver: (event: DragEvent) => {if (!event.dataTransfer.types.includes(IMAGES)) return;event.preventDefault();event.dataTransfer.dropEffect = "move" as const;if (over !== key) setOver(key);},
    onDragLeave: (event: DragEvent) => {if (!event.currentTarget.contains(event.relatedTarget as Node)) setOver(null);},
    onDrop: (event: DragEvent) => {
      const images = event.dataTransfer.getData(IMAGES);
      if (!images) return;
      event.preventDefault();setOver(null);onDrop(JSON.parse(images) as string[], to);
    }});
}

/** All images by group and run (docs/drafts/researcher-flow/plan.md §3): what the names say, corrected where it stands. */
/** A box to tick, with room around it for a finger or an unsteady hand. */
const Tick = ({checked, label, title, onTick, ...rest}: {checked: boolean; label: string; title: string; onTick: (on: boolean, through: boolean) => void; tabIndex?: number}) => <label className={styles.tick} data-on={checked || undefined} title={title}>
  <input type="checkbox" checked={checked} aria-label={label} onChange={event => onTick(event.target.checked, (event.nativeEvent as MouseEvent).shiftKey)} {...rest}/></label>;

export function ImagesPanel({experiment, fields, view, stains, sources, colourOf, height, opened, selected, choosing, onOpen, onNear, onSelect, onChange, beside: helps}: Props) {
  const byId = useMemo(() => new Map(fields.map(field => [field.id, field])), [fields]), grid = useMemo(() => gridOf(experiment, fields.map(({id}) => id)), [experiment, fields]);
  const [element, width] = useWidth();
  const {size, across} = pictureSize(grid, width, height, fields[0] ? fields[0].height / Math.max(fields[0].width, 1) : 1), cell = {width: across * (size + GAP) - GAP}, animal = experiment.unit === "animal", unitWord = animal ? "個体" : "実験回";
  useEffect(() => {if (opened) element.current?.querySelector("[data-opened]")?.scrollIntoView({block: "nearest", inline: "nearest"});}, [opened, element]);
  const drop = useDrop((images, to) => onChange(move(experiment, images, to)));
  const tick = (images: readonly string[], on: boolean) => {const next = new Set(selected);for (const id of images) if (on) next.add(id);else next.delete(id);onSelect(next);};
  /** The image that was ticked last. With the shift key, the next one takes all between them, as they stand. */
  const last = useRef<string | null>(null);
  const tickOne = (id: string, through: boolean) => {
    const order = through && last.current ? standing(grid) : [], from = order.indexOf(last.current ?? ""), to = order.indexOf(id);
    last.current = id;
    if (from < 0) tick([id], !selected.has(id));
    else tick(order.slice(Math.min(from, to), Math.max(from, to) + 1), true);
  };
  // The pictures are one stop on the way with the Tab key, however many there are; the arrow keys go from one to the next.
  const help = useId(), stop = (next: HTMLElement) => {for (const own of element.current?.querySelectorAll<HTMLElement>("[data-picture][tabindex='0']") ?? []) own.tabIndex = -1;next.tabIndex = 0;};
  useEffect(() => {
    const panel = element.current, first = panel?.querySelector("[data-picture][tabindex='0']") ? null : panel?.querySelector<HTMLElement>("[data-picture]");
    if (first) first.tabIndex = 0;
  });
  const keys = (event: KeyboardEvent<HTMLElement>, id: string) => {
    if (event.key === " ") {event.preventDefault();tickOne(id, event.shiftKey);return;}
    if (!event.key.startsWith("Arrow")) return;
    event.preventDefault();
    const all = [...element.current!.querySelectorAll<HTMLElement>("[data-picture]")].map(own => {const {left, top} = own.getBoundingClientRect();return {own, left, top};});
    nextPicture(all, all.find(({own}) => own === event.currentTarget)!, event.key)?.own.focus();
  };
  const picture = (id: string, name: string) => {
    const field = byId.get(id)!, own = view(id), ticked = selected.has(id);
    return <span key={id} className={styles.image} data-image={id} data-small={size < 64 || undefined} data-ticked={ticked || undefined} draggable onDragStart={event => {event.dataTransfer.effectAllowed = "move";event.dataTransfer.setData(IMAGES, JSON.stringify(ticked ? [...selected] : [id]));}}>
      <button type="button" className={styles.open} data-picture="" tabIndex={-1} aria-describedby={help} aria-pressed={choosing ? ticked : opened === id} data-opened={opened === id || undefined} aria-label={`${name}、${field.label}${own.count === null ? "" : `、核 ${own.count} 個`}${ticked ? "、選択中" : ""}`} title={field.label}
        onFocus={event => stop(event.currentTarget)} onKeyDown={event => keys(event, id)}
        onClick={event => choosing || event.shiftKey || event.metaKey || event.ctrlKey ? tickOne(id, event.shiftKey) : onOpen(id)}>
        <Thumbnail field={id} width={field.width} height={field.height} stains={stains} contours={own.outlines} positive={own.positive} size={size} state={own.state} onNear={onNear}/>
      </button>
      <Tick checked={ticked} label={`${field.label} を選ぶ`} title="Shift を押しながら選ぶと、間の画像も選ぶ" tabIndex={-1} onTick={(_, through) => tickOne(id, through)}/>
    </span>;
  };
  const all = (images: readonly string[], name: string) => <Tick label={`${name} の画像をすべて選ぶ`} title="この画像をすべて選ぶ" checked={images.length > 0 && images.every(id => selected.has(id))} onTick={on => tick(images, on)}/>;
  const unitName = (unit: Label | null) => unit ? <EditableName name={unit.label} label={unitWord} onRename={text => onChange(rename(experiment, "units", unit.id, text))}/> : <span className={styles.unknown}>{unitWord}が不明</span>;
  const order = [...new Set(grid.columns.map(({group}) => group.id))];
  // Where the columns are narrow, the doses of a drug share its name.
  const whole = grid.columns.map(({group}) => group.label), {short, families} = grid.columns.length >= MANY && !experiment.second ? familiesOf(whole) : {short: whole, families: []};
  const heading = ({group, control: own}: Column, images: readonly string[], shown: string) => <><span className={styles.heading}>
    {own && <span className={styles.control}>対照</span>}
    {all(images, group.label)}
    {order.length > 1 && <Menu more className={styles.more} label={`${group.label} の並びと対照`} choices={[
      {key: "control", label: own ? "対照をやめる" : "対照にする", onChoose: () => onChange(setControl(experiment, own ? null : group.id))},
      {key: "all", label: "この群の画像をすべて選ぶ", onChoose: () => tick(images, true)},
      ...order[0] !== group.id ? [{key: "left", label: "左へ動かす", onChoose: () => onChange(shift(experiment, group.id, -1))}] : [],
      ...order.at(-1) !== group.id ? [{key: "right", label: "右へ動かす", onChoose: () => onChange(shift(experiment, group.id, 1))}] : []]}/>}
    </span>
    <EditableName className={styles.group} name={group.label} shown={shown} label="群" onRename={text => onChange(rename(experiment, "groups", group.id, text))}/>
  </>;
  const held = (column: number) => grid.rows ? grid.rows.flatMap(row => row.cells[column]) : grid.stacks[column].flatMap(({images}) => images);
  const levels = experiment.second?.levels.filter(({id}) => grid.columns.some(({level}) => level?.id === id)) ?? [], unknown = `${unitWord}が不明`;
  const at = ({group, level}: Column): Move => ({group_id: group.id, level_id: level?.id ?? null});
  return <div className={styles.panel} ref={element} data-choosing={choosing || undefined}>
    <span id={help} hidden>矢印キーで画像を移る。Enter で開く。スペースで選ぶ。</span>
    {grid.columns.length > 0 && <table className={styles.grid} data-stacks={!grid.rows || undefined} data-many={grid.columns.length >= MANY || undefined}>
      <thead>
        {levels.length > 0 && <tr>{grid.rows && <td data-corner=""/>}{levels.map(level => <th key={level.id} scope="colgroup" colSpan={grid.columns.filter(column => column.level?.id === level.id).length}>
          <EditableName name={level.label} label={experiment.second?.label ?? "もう 1 つの違い"} onRename={text => onChange(rename(experiment, "levels", level.id, text))}/></th>)}</tr>}
        {families.length > 0 && <tr>{grid.rows && <td data-corner=""/>}{grid.columns.map((column, index) => {
          const family = families.find(({from, to}) => index >= from && index <= to);
          return !family ? <td key={column.key}/> : family.from === index && <th key={column.key} scope="colgroup" colSpan={family.to - family.from + 1}>{family.name}</th>;
        })}</tr>}
        <tr>{grid.rows && <td data-corner=""/>}{grid.columns.map((column, index) => <th key={column.key} scope="col" {...drop(column.key, at(column))}>{heading(column, held(index), short[index])}</th>)}</tr>
      </thead>
      <tbody>{grid.rows ? grid.rows.map(({unit, cells: row}) => <tr key={unit?.id ?? ""}>
        <th scope="row" {...drop(`row ${unit?.id ?? ""}`, {unit_id: unit?.id ?? null})}><span className={styles.unit}>{unit && colourOf(unit) && <RunMark colour={colourOf(unit)!}/>}{unitName(unit)}</span>{all(row.flat(), unit?.label ?? unknown)}{unit && sources.has(unit.id) && <span className={styles.source}>{sources.get(unit.id)}</span>}</th>
        {row.map((images, index) => <td key={grid.columns[index].key} {...drop(`${grid.columns[index].key} ${unit?.id ?? ""}`, {...at(grid.columns[index]), unit_id: unit?.id ?? null})}>
          <div className={styles.cell} style={cell}>{images.map(id => picture(id, `${grid.columns[index].group.label}、${unit?.label ?? unknown}`))}</div></td>)}
      </tr>) : <tr>{grid.stacks.map((stacks, index) => <td key={grid.columns[index].key} {...drop(`${grid.columns[index].key} all`, at(grid.columns[index]))}>{stacks.map(({unit, images}) => <div className={styles.stack} key={unit?.id ?? ""}>
        <span className={styles.unit}>{unitName(unit)}{all(images, unit?.label ?? unknown)}</span>
        <div className={styles.cell} style={cell}>{images.map(id => picture(id, `${grid.columns[index].group.label}、${unit?.label ?? unknown}`))}</div></div>)}</td>)}</tr>}</tbody>
    </table>}
    {grid.loose.length > 0 && <section className={styles.loose} aria-label="群の分からない画像" {...drop("loose", {group_id: null})}>
      {grid.columns.length > 0 && <h2>群の分からない画像 {grid.loose.length} 枚 {all(grid.loose, "群の分からない画像")}</h2>}
      {helps}
      <div className={styles.cell}>{grid.loose.map(id => picture(id, "群が不明"))}</div>
    </section>}
  </div>;
}
