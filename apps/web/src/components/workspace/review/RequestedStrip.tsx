"use client";
import styles from "./pair-stage.module.css";

/** One nucleus's value of the requested measure, as its table shows it (#317 B6). */
export interface RequestedValue {value: number | null; text: string; excluded: boolean}
export type RequestedValues = Map<number, RequestedValue>;

/** The range both panes place their dots on: the smallest and the largest value shown, with their texts. Display only
 * (where a dot is drawn); no summary of the values is computed. */
export function stripDomain(panes: Array<RequestedValues | undefined>): {low: RequestedValue; high: RequestedValue} | null {
  const shown = panes.flatMap(values => [...(values?.values() ?? [])]).filter(item => item.value !== null && Number.isFinite(item.value));
  if (!shown.length) return null;
  const low = shown.reduce((a, b) => b.value! < a.value! ? b : a), high = shown.reduce((a, b) => b.value! > a.value! ? b : a);
  return {low, high};
}

const WIDTH = 300, BINS = 60, RADIUS = 2.2, STEP = 4.6, ROWS = 6, HEIGHT = ROWS * STEP + 4;
/** Each nucleus's dot: across by its value on the shared range, stacked upward with the dots of the same column, so
 * the two groups' nuclei are read side by side on one scale (the Issue's prototype). Nuclei without a value are left
 * out (the table says why); excluded nuclei are drawn hollow. */
export function stripDots(values: RequestedValues, domain: {low: RequestedValue; high: RequestedValue}): Array<{id: number; x: number; y: number; excluded: boolean; text: string}> {
  const low = domain.low.value!, span = domain.high.value! - low;
  const heights = new Array<number>(BINS).fill(0);
  return [...values].filter(([, item]) => item.value !== null && Number.isFinite(item.value)).sort(([a], [b]) => a - b).map(([id, item]) => {
    const column = span > 0 ? Math.min(BINS - 1, Math.floor(((item.value! - low) / span) * BINS)) : Math.floor(BINS / 2);
    const row = Math.min(ROWS - 1, heights[column]++);
    return {id, x: RADIUS + (column + .5) * (WIDTH - 2 * RADIUS) / BINS, y: HEIGHT - RADIUS - 1 - row * STEP, excluded: item.excluded, text: item.text};
  });
}

/** The pane's nuclei on the requested measure's range shared by both panes (#317 B6). A dot selects its nucleus. */
export function RequestedStrip({label, values, domain, selected, onSelect}: {label: string; values: RequestedValues; domain: {low: RequestedValue; high: RequestedValue};
  selected?: number; onSelect: (id: number) => void}) {
  const dots = stripDots(values, domain);
  return <div className={styles.strip} role="group" aria-label={`${label} · 核ごと`}>
    <span className={styles.stripLabel} title={label}>{label}</span>
    <span className={styles.stripEnd}>{domain.low.text}</span>
    <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={`${label}：核 ${dots.length} 個（${domain.low.text}–${domain.high.text}）`}>
      <line x1={0} x2={WIDTH} y1={HEIGHT - .5} y2={HEIGHT - .5} className={styles.stripAxis}/>
      {dots.map(dot => <circle key={dot.id} cx={dot.x} cy={dot.y} r={RADIUS}
        className={dot.id === selected ? styles.stripSelected : dot.excluded ? styles.stripExcluded : styles.stripDot} onClick={() => onSelect(dot.id)}>
        <title>{`核 ${dot.id}：${dot.text}${dot.excluded ? "（除外）" : ""}`}</title></circle>)}
    </svg>
    <span className={styles.stripEnd}>{domain.high.text}</span>
  </div>;
}
