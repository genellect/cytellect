"use client";
import {useMemo, useState, type PointerEvent} from "react";
import {bracketsOf, layoutOf, pointAt, type AxisGroup, type Live, type Marks, type UnitMark} from "@/lib/flow/figure";
import {useWidth} from "@/lib/flow/use-width";
import {amount} from "@/lib/flow/words";
import {isFractionMetric} from "@/lib/result-summary";
import styles from "./comparison-figure.module.css";

interface Props {
  live: Live; groups: readonly AxisGroup[];
  /** What the figure shows, for those who hear the screen. */
  label: string; height?: number;
  /** The image open beside the figure: its points have an edge and lie above the others, which are paler. Only here, never in a
   * figure that is saved. */
  selected?: string | null;
  imageName?: (field: string) => string; onImage?: (field: string, region: number | null) => void;
  /** While the pairs to compare are chosen: every group is a button, and `first` is the one pressed before. */
  picking?: {first: string | null; onPick: (condition: string) => void} | null;
}

/** The points of every cell, the runs or animals that n counts, and their mean (docs/drafts/researcher-flow/plan.md §3). */
export function ComparisonFigure({live, groups, label, height: room = 420, selected = null, imageName = field => field, onImage, picking = null}: Props) {
  const [element, width] = useWidth(560), [near, setNear] = useState<{point: number | null; unit: number | null} | null>(null);
  const percent = isFractionMetric(live.spec.selection.metric);
  const choosing = !!picking, {height, figure} = useMemo(() => {
    const height = room + bracketsOf(live, groups, choosing).taller;
    return {height, figure: layoutOf(live, {width, height, groups, picking: choosing, opened: selected})};
  }, [live, room, width, groups, choosing, selected]);
  const {own} = figure;
  const find = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect(), x = event.clientX - box.left, y = event.clientY - box.top;
    const unit = figure.units.find(mark => (mark.x - x) ** 2 + (mark.y - y) ** 2 <= 81)?.unit ?? null;
    const point = unit === null ? pointAt(figure, x, y) : null;
    return unit === null && point === null ? null : {point, unit};
  };
  const tip = near && (near.unit !== null ? {mark: figure.units.find(mark => mark.unit === near.unit)!, text: unitText(live, near.unit, percent)}
    : near.point !== null && near.point < live.points.value.length ? {mark: {x: figure.xs[near.point], y: figure.ys[near.point]},
      text: `${amount(live.points.value[near.point], percent)}　${imageName(live.images[live.points.image[near.point]])}`} : null);
  // n stands at one height, below the longest name.
  const {plot, marks} = figure, deepest = Math.max(1, ...figure.columns.map(({lines}) => lines.length));
  return <div className={styles.figure} ref={element}>
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label} className={near?.point != null && onImage ? styles.pointed : undefined}
      onPointerMove={event => setNear(find(event))} onPointerLeave={() => setNear(null)}
      onClick={event => {const found = find(event as unknown as PointerEvent<SVGSVGElement>);if (found?.point != null) onImage?.(live.images[live.points.image[found.point]], live.points.region[found.point]);}}>
      <g data-axis><path className={styles.axis} d={figure.ticks.map(({y}) => `M${plot.left - 5} ${y}H${plot.left}`).join("") + (figure.ticks.length ? `M${plot.left} ${figure.ticks[0].y}V${figure.ticks[figure.ticks.length - 1].y}` : "")}/>
      {figure.zero !== null && <line className={styles.zero} x1={plot.left} x2={plot.right} y1={figure.zero} y2={figure.zero}/>}
      {figure.ticks.map(({y, text}) => <text key={text} className={styles.tick} x={plot.left - 8} y={y + 4} textAnchor="end">{text}</text>)}
      {live.axis.multiplier && figure.ticks.length > 0 && <text className={styles.tick} x={plot.left - 8} y={figure.ticks[figure.ticks.length - 1].y - 12} textAnchor="end">{live.axis.multiplier}</text>}</g>
      {figure.dots.map(({colour, path}, index) => <path key={index} d={path} stroke={colour} strokeWidth={figure.dot} strokeLinecap="round" opacity={own ? .28 : .55}/>)}
      {/* The edge lies below all of its points: where these touch it goes around them together, and their colour stays. */}
      {own && <g data-own><path d={own.path} className={styles.own} strokeWidth={figure.dot + 1.9}/><path d={own.path} stroke={own.colour} strokeWidth={figure.dot + .3} strokeLinecap="round"/></g>}
      {figure.joins.map(({colour, path}, index) => <path key={index} d={path} stroke={colour} strokeWidth={marks.join} fill="none" opacity={.9}/>)}
      {figure.intervals.map(({x, from, to}, index) => <path key={index} className={styles.interval} strokeWidth={marks.interval} d={`M${x - marks.cap} ${from}h${2 * marks.cap}M${x} ${from}V${to}M${x - marks.cap} ${to}h${2 * marks.cap}`}/>)}
      {figure.means.map(({x, half, y}, index) => <line key={index} className={styles.mean} strokeWidth={marks.mean} x1={x - half} x2={x + half} y1={y} y2={y}/>)}
      {figure.units.map(mark => <Unit key={mark.unit} {...mark} marks={marks}/>)}
      {figure.brackets.map(({from, to, y, lines, x}, index) => <g key={index}><path className={styles.bracket} d={`M${from} ${y + 5}V${y}H${to}V${y + 5}`}/>
        {lines.map((line, at) => <text key={at} className={styles.p} x={x} y={y - 5 - (lines.length - 1 - at) * 16} textAnchor="middle">{line}</text>)}</g>)}
      {figure.columns.map(({condition, x, lines, n, slanted}) => <g key={condition}>{slanted
        ? <text className={styles.group} transform={`translate(${x + 4} ${plot.bottom + 33}) rotate(-50)`} textAnchor="end">{lines[0]}</text>
        : <text className={styles.group} x={x} y={plot.bottom + 20} textAnchor="middle">{lines.map((line, index) => <tspan key={index} x={x} dy={index ? 17 : 0}>{line}</tspan>)}</text>}
        {n && <text className={styles.n} x={x} y={plot.bottom + (slanted ? 17 : 20 + 17 * deepest)} textAnchor="middle">{n}</text>}</g>)}
      {figure.levels.map(({label: text, from, to, y}, index) => <g key={index}><line className={styles.level} x1={from} x2={to} y1={y - 16} y2={y - 16}/>
        <text className={styles.group} x={(from + to) / 2} y={y} textAnchor="middle">{text}</text></g>)}
    </svg>
    {picking && figure.columns.map(({condition, x}, index) => {
      const next = figure.columns[index + 1]?.x ?? plot.right * 2 - x, before = figure.columns[index - 1]?.x ?? plot.left * 2 - x, wide = Math.min(next - x, x - before) - 6;
      return <button type="button" key={condition} className={styles.pick} style={{left: x - wide / 2, width: wide, top: plot.top - 4}} aria-pressed={picking.first === condition} aria-label={condition} onClick={() => picking.onPick(condition)}/>;
    })}
    {tip && !picking && <span className={styles.tip} style={{left: Math.min(Math.max(tip.mark.x, 90), width - 90), top: tip.mark.y}}>{tip.text}</span>}
  </div>;
}

/** A run or an animal: filled with a dark edge, or hollow where its groups were taken differently. */
function Unit({x, y, colour, hollow, pale, square, marks}: UnitMark & {marks: Marks}) {
  const look = {className: styles.unit, fill: hollow ? "#fff" : colour, stroke: hollow ? colour : "#1a1a1a", strokeWidth: hollow ? marks.hollow : marks.edge, opacity: pale ? .35 : undefined}, half = marks.unit / 2;
  return square ? <rect x={x - half} y={y - half} width={marks.unit} height={marks.unit} {...look}/> : <circle cx={x} cy={y} r={half} {...look}/>;
}

function unitText(live: Live, unit: number, percent: boolean) {
  const own = live.units[unit], cells = live.spec.selection.source === "field-summary" ? "" : `${own.observations.toLocaleString("en-US")} 個、`;
  return `${own.pair ?? own.unit}：${amount(own.value, percent)}（${cells}画像 ${own.images} 枚）`;
}

/** The runs and their means alone, for a measure that can be chosen. */
export function SmallFigure({live, groups}: Pick<Props, "live" | "groups">) {
  const [element, width] = useWidth(160), height = 84;
  const figure = useMemo(() => layoutOf(live, {width, height, groups, small: true}), [live, width, groups]);
  return <div className={styles.small} ref={element}><svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
    {figure.joins.map(({colour, path}, index) => <path key={index} d={path} stroke={colour} strokeWidth={1.25} fill="none"/>)}
    {figure.means.map(({x, half, y}, index) => <line key={index} className={styles.mean} strokeWidth={1.5} x1={x - half} x2={x + half} y1={y} y2={y}/>)}
    {figure.units.map(({x, y, unit, colour, pale}) => <circle key={unit} cx={x} cy={y} r={3.5} fill={colour} opacity={pale ? .35 : undefined}/>)}
  </svg></div>;
}

/** The colour of a run beside its images, the same as in the figure. */
export const RunMark = ({colour}: {colour: string}) => <i className={styles.mark} style={{background: colour}} aria-hidden="true"/>;
