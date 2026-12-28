"use client";
import {useId, useState} from "react";
import {COLOURS, runColour, type Live} from "@/lib/flow/figure";
import {useWidth} from "@/lib/flow/use-width";
import {amount} from "@/lib/flow/words";
import styles from "./positive-limit.module.css";

type Positive = NonNullable<Live["positive"]>;
interface Props {
  positive: Positive;
  /** The runs that have a colour, in its order: the same as in the figure and beside the images. */
  runs: readonly string[];
  /** Where the slider stands: 0 is where the calculation puts the limits, 1 twice as bright, -1 half. */
  shift: number;
  /** ``moving``: the slider is held, and what it does is shown and not kept yet. */
  onShift: (shift: number, moving: boolean) => void;
}

const LEFT = 104, RIGHT = 64, STEP = .05, FAR = 5;
const rowOf = (units: number) => units > 8 ? 20 : units > 4 ? 28 : 36;
/** What it takes of the panel's height, so that the figure above it can be seen with it. */
export const limitHeight = (positive: Positive) => positive.units.length * rowOf(positive.units.length) + 130;
/** How bright a nucleus has to be, against the limit that was found by itself. */
const written = (shift: number) => Math.abs(shift) < STEP / 2 ? "自動" : `自動の ${amount(2 ** shift)} 倍`;

/** Where negative nuclei end and positive ones begin, for every run over all its nuclei. One slider moves all limits. */
export function PositiveLimit({positive, runs, shift, onShift}: Props) {
  const name = useId(), [element, width] = useWidth(520), [held, setHeld] = useState<number | null>(null), at = held ?? shift, {axis, units} = positive;
  // Animals of two groups may have the same number: then the group stands before it. While no run is known, it stands alone.
  const same = new Set(units.map(({unit}) => unit)).size < units.length, called = ({unit, conditions}: Positive["units"][number]) => !runs.length ? conditions.join("、") : same ? `${conditions.join("、")} ${unit}` : unit;
  const bins = axis.edges.length - 1, row = rowOf(units.length), height = units.length * row + 22, x = (bin: number) => LEFT + bin / bins * (width - LEFT - RIGHT);
  const release = () => {if (held !== null) {setHeld(null);onShift(held, false);}};
  return <section className={styles.limit} aria-label="陽性の境目">
    <h3 id={name}>陽性の境目</h3>
    <div className={styles.rows} ref={element}><svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={units.map(own => `${called(own)}：核 ${own.nuclei} 個のうち ${own.positive} 個が陽性`).join("。")}>
      {units.map((run, index) => {
        const {unit, nuclei, positive: own, counts, limit_at: limit} = run, title = called(run);
        const base = (index + 1) * row, most = Math.max(...counts, 1), colour = runs.length ? runColour(runs, unit) : COLOURS[0], tall = (count: number) => Math.sqrt(count / most) * (row - 7);
        return <g key={title}>
          <text x={LEFT - 10} y={base - 4} textAnchor="end" className={styles.name}>{title.length > 13 ? `${title.slice(0, 12)}…` : title}</text>
          {counts.map((count, bin) => {
            if (!count) return null;
            // The bin that the limit cuts is drawn in two parts.
            const cut = Math.min(1, Math.max(0, limit - bin)), from = x(bin), wide = x(bin + 1) - from, top = base - tall(count);
            return <g key={bin}>{cut > 0 && <rect x={from} y={top} width={Math.max(cut * wide - (cut === 1 ? .6 : 0), .2)} height={base - top} className={styles.negative}/>}
              {cut < 1 && <rect x={from + cut * wide} y={top} width={Math.max((1 - cut) * wide - .6, .2)} height={base - top} fill={colour}/>}</g>;
          })}
          <line x1={LEFT} x2={width - RIGHT} y1={base} y2={base} className={styles.base}/>
          <line x1={x(limit)} x2={x(limit)} y1={base - row + 3} y2={base} className={styles.line}/>
          <text x={width - RIGHT + 10} y={base - 4} className={styles.share}>{nuclei ? amount(own / nuclei, true) : "—"}</text>
        </g>;
      })}
      {axis.ticks.map(({value, at: place}) => <text key={value} x={x(place)} y={height - 5} textAnchor="middle" className={styles.tick}>{value.toLocaleString("en-US")}</text>)}
    </svg></div>
    <div className={styles.slider}><span aria-hidden="true">暗い核も陽性</span>
      <input type="range" min={-FAR} max={FAR} step={STEP} value={Math.min(FAR, Math.max(-FAR, at))} aria-labelledby={name} aria-valuetext={written(at)}
        onChange={event => {const own = Number(event.target.value);setHeld(own);onShift(own, true);}} onPointerUp={release} onKeyUp={release} onBlur={release}/>
      <span aria-hidden="true">明るい核だけ陽性</span></div>
    <p className={styles.state}><output>{written(at)}</output>{shift !== 0 && held === null && <button type="button" onClick={() => onShift(0, false)}>自動に戻す</button>}</p>
  </section>;
}
