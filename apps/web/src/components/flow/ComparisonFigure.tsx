"use client";
import {useMemo, useState, type PointerEvent} from "react";
import {bracketsOf, colourOf, layoutOf, pointAt, type AxisGroup, type Live} from "@/lib/flow/figure";
import {useWidth} from "@/lib/flow/use-width";
import {amount} from "@/lib/flow/words";
import {isFractionMetric} from "@/lib/result-summary";
import styles from "./comparison-figure.module.css";

interface Props {
  live: Live; groups: readonly AxisGroup[]; runs: readonly string[];
  /** What the figure shows, for those who hear the screen. */
  label: string; height?: number;
  /** The image open beside the figure: its points stand beside their group and have an edge, all others are paler. Only here, never in a
   * figure that is saved. */
  selected?: string | null;
  imageName?: (field: string) => string; onImage?: (field: string, region: number | null) => void;
  /** While the pairs to compare are chosen: every group is a button, and `first` is the one pressed before. */
  picking?: {first: string | null; onPick: (condition: string) => void} | null;
}

/** The points of every cell, the runs or animals that n counts, and their mean (docs/drafts/researcher-flow/plan.md §3). */
export function ComparisonFigure({live, groups, runs, label, height: room = 420, selected = null, imageName = field => field, onImage, picking = null}: Props) {
  const [element, width] = useWidth(560), [near, setNear] = useState<{point: number | null; unit: number | null} | null>(null);
  const percent = isFractionMetric(live.spec.selection.metric);
  const choosing = !!picking, {height, figure} = useMemo(() => {
    const height = room + bracketsOf(live, groups, choosing).taller;
    return {height, figure: layoutOf(live, {width, height, groups, runs, percent, picking: choosing, opened: selected})};
  }, [live, room, width, groups, runs, percent, choosing, selected]);
  const {own} = figure;
  const find = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect(), x = event.clientX - box.left, y = event.clientY - box.top;
    const unit = figure.units.find(mark => (mark.x - x) ** 2 + (mark.y - y) ** 2 <= 64)?.unit ?? null;
    const point = unit === null ? pointAt(figure, x, y) : null;
    return unit === null && point === null ? null : {point, unit};
  };
  const tip = near && (near.unit !== null ? {mark: figure.units.find(mark => mark.unit === near.unit)!, text: unitText(live, near.unit, percent)}
    : near.point !== null && near.point < live.points.value.length ? {mark: {x: figure.xs[near.point], y: figure.ys[near.point]},
      text: `${amount(live.points.value[near.point], percent)}　${imageName(live.images[live.points.image[near.point]])}`} : null);
  const {plot} = figure;
  return <div className={styles.figure} ref={element}>
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label} className={near?.point != null && onImage ? styles.pointed : undefined}
      onPointerMove={event => setNear(find(event))} onPointerLeave={() => setNear(null)}
      onClick={event => {const found = find(event as unknown as PointerEvent<SVGSVGElement>);if (found?.point != null) onImage?.(live.images[live.points.image[found.point]], live.points.region[found.point]);}}>
      {figure.ticks.map(({y, text}) => <g key={text}><line className={styles.grid} x1={plot.left} x2={plot.right} y1={y} y2={y}/>
        <text className={styles.tick} x={plot.left - 8} y={y + 4} textAnchor="end">{text}</text></g>)}
      {figure.dots.map(({colour, path}, index) => <path key={index} d={path} stroke={colour} strokeWidth={figure.dot} strokeLinecap="round" opacity={own ? .28 : .42}/>)}
      {/* The edge lies below all of its points: where these touch it goes around them together, and their colour stays. */}
      {own && <g data-own><path d={own.path} className={styles.own} strokeWidth={figure.dot + 1.9}/><path d={own.path} stroke={own.colour} strokeWidth={figure.dot + .3} strokeLinecap="round"/></g>}
      {figure.joins.map(({colour, path}, index) => <path key={index} d={path} stroke={colour} strokeWidth={1.75} fill="none" opacity={.85}/>)}
      {figure.means.map(({x, half, y}, index) => <line key={index} className={styles.mean} x1={x - half} x2={x + half} y1={y} y2={y}/>)}
      {figure.units.map(({x, y, unit, colour, hollow, pale}) => <circle key={unit} cx={x} cy={y} r={6.5} className={styles.unit} fill={hollow ? "#fff" : colour} stroke={hollow ? colour : "#fff"} strokeWidth={hollow ? 2.5 : 1.5} opacity={pale ? .35 : undefined}/>)}
      {figure.brackets.map(({from, to, y, text}, index) => <g key={index}><path className={styles.bracket} d={`M${from} ${y + 5}V${y}H${to}V${y + 5}`}/>
        <text className={styles.p} x={(from + to) / 2} y={y - 5} textAnchor="middle">{text}</text></g>)}
      {figure.above.map(({x, y, text}, index) => <text key={index} className={styles.p} x={x} y={y} textAnchor="middle">{text}</text>)}
      {figure.columns.map(({condition, x, lines, slanted}) => slanted
        ? <text key={condition} className={styles.group} transform={`translate(${x + 4} ${plot.bottom + 16}) rotate(-50)`} textAnchor="end">{lines[0]}</text>
        : <text key={condition} className={styles.group} x={x} y={plot.bottom + 20} textAnchor="middle">{lines.map((line, index) => <tspan key={index} x={x} dy={index ? 17 : 0}>{line}</tspan>)}</text>)}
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

function unitText(live: Live, unit: number, percent: boolean) {
  const own = live.units[unit], cells = live.spec.selection.source === "field-summary" ? "" : `${own.observations.toLocaleString("en-US")} 個、`;
  return `${own.pair ?? own.unit}：${amount(own.value, percent)}（${cells}画像 ${own.images} 枚）`;
}

/** The runs and their means alone, for a measure that can be chosen. */
export function SmallFigure({live, groups, runs}: Pick<Props, "live" | "groups" | "runs">) {
  const [element, width] = useWidth(160), height = 84;
  const figure = useMemo(() => layoutOf(live, {width, height, groups, runs, percent: false, small: true}), [live, width, groups, runs]);
  return <div className={styles.small} ref={element}><svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
    {figure.joins.map(({colour, path}, index) => <path key={index} d={path} stroke={colour} strokeWidth={1.25} fill="none"/>)}
    {figure.means.map(({x, half, y}, index) => <line key={index} className={styles.mean} x1={x - half} x2={x + half} y1={y} y2={y}/>)}
    {figure.units.map(({x, y, unit, colour, pale}) => <circle key={unit} cx={x} cy={y} r={3.5} fill={colour} opacity={pale ? .35 : undefined}/>)}
  </svg></div>;
}

/** The colour of a run beside its images, the same as in the figure. */
export const RunMark = ({index}: {index: number}) => <i className={styles.mark} style={{background: colourOf(index)}} aria-hidden="true"/>;
