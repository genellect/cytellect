import type {Point} from "../types";
import type {MaskOperation} from "../workspace/api-adapter";

/** One correction of the outlines of an image. `ids`: the regions that it is done to, as the corrections before it leave them. */
export interface OutlineStep {key: string; operation: MaskOperation | "delete"; ids: readonly number[]; polygon: readonly Point[]}
export interface Contour {id: number; points: Point[]}
/** Outlines as they were saved. `ids`: every region of them, also one that is too small to have an outline. */
export interface Outlines {contours: readonly Contour[]; ids: readonly number[]}

/** The number of the region that a correction makes, as the service numbers it (`apply_label_edit`, masks.py). */
const madeBy = ({operation, ids}: OutlineStep, there: ReadonlySet<number>) => operation === "merge" ? Math.min(...ids) : operation === "add" || operation === "split" ? Math.max(0, ...there) + 1 : null;
const after = (step: OutlineStep, there: ReadonlySet<number>): Set<number> => {
  const next = new Set(there), made = madeBy(step, there);
  if (step.operation === "delete" || step.operation === "merge") for (const id of step.ids) next.delete(id);
  if (made !== null) next.add(made);
  return next;
};
/** Whether the regions of a correction are there. */
const possible = (step: OutlineStep, there: ReadonlySet<number>) => step.ids.every(id => there.has(id));

/** The corrections without one of them. Those after it that were done to what it made go with it, and the regions that the others
 * made are called by their new numbers. */
export function withoutStep(ids: readonly number[], steps: readonly OutlineStep[], key: string): OutlineStep[] {
  const left: OutlineStep[] = [], names = new Map<number, number>();
  let before: ReadonlySet<number> = new Set(ids), now = before;
  for (const step of steps) {
    const made = madeBy(step, before);
    before = after(step, before);
    if (step.key === key) {if (made !== null) names.set(made, -1);continue;}
    const own = step.ids.some(id => (names.get(id) ?? id) !== id) ? {...step, ids: step.ids.map(id => names.get(id) ?? id)} : step;
    if (!possible(own, now)) {if (made !== null) names.set(made, -1);continue;}
    const instead = madeBy(own, now);
    if (made !== null) names.set(made, instead!);
    now = after(own, now);
    left.push(own);
  }
  return left;
}

const inside = (rings: readonly (readonly Point[])[], x: number, y: number) => {
  let odd = false;
  for (const ring of rings) for (let at = 0, last = ring.length - 1; at < ring.length; last = at++) {
    const [ax, ay] = ring[at], [bx, by] = ring[last];
    if (ay > y !== by > y && x < (bx - ax) * (y - ay) / (by - ay) + ax) odd = !odd;
  }
  return odd;
};
/** The borders of a set of pixels, along their edges. */
function bordersOf(pixels: ReadonlySet<string>): Point[][] {
  const edges = new Map<string, Point[]>(), rings: Point[][] = [];
  const edge = (from: Point, to: Point) => {const key = from.join();edges.set(key, [...edges.get(key) ?? [], to]);};
  for (const pixel of pixels) {
    const [x, y] = pixel.split(",").map(Number);
    if (!pixels.has(`${x},${y - 1}`)) edge([x, y], [x + 1, y]);
    if (!pixels.has(`${x + 1},${y}`)) edge([x + 1, y], [x + 1, y + 1]);
    if (!pixels.has(`${x},${y + 1}`)) edge([x + 1, y + 1], [x, y + 1]);
    if (!pixels.has(`${x - 1},${y}`)) edge([x, y + 1], [x, y]);
  }
  for (const start of edges.keys()) {
    const ring: Point[] = [];
    for (let at = start; edges.get(at)?.length;) {const to = edges.get(at)!.pop()!;ring.push(to);at = to.join();}
    if (ring.length) rings.push(ring);
  }
  return rings;
}
/** A region and what a drawing cuts off from it, pixel by pixel as the service does it. */
function cut(rings: readonly Point[][], polygon: readonly Point[]): [Point[][], Point[][]] {
  const all = rings.flat(), columns = all.map(([x]) => x), rows = all.map(([, y]) => y), rest = new Set<string>(), part = new Set<string>();
  for (let y = Math.floor(Math.min(...rows)); y < Math.max(...rows); y++) for (let x = Math.floor(Math.min(...columns)); x < Math.max(...columns); x++)
    if (inside(rings, x + .5, y + .5)) (inside([polygon], x + .5, y + .5) ? part : rest).add(`${x},${y}`);
  return [bordersOf(rest), bordersOf(part)];
}

/** The outlines after corrections that are not saved yet: what the researcher sees until those of the service are there. */
export function corrected({contours, ids}: Outlines, steps: readonly OutlineStep[]): Contour[] {
  let shown: readonly Contour[] = contours, there: ReadonlySet<number> = new Set(ids);
  for (const step of steps) {
    if (!possible(step, there)) continue;
    const made = madeBy(step, there), [own] = step.ids, others = () => shown.filter(({id}) => !step.ids.includes(id)), polygon = step.polygon.map(point => [...point] as Point);
    if (step.operation === "delete") shown = others();
    else if (step.operation === "add") shown = [...shown, {id: made!, points: polygon}];
    else if (step.operation === "replace") shown = [...others(), {id: own, points: polygon}];
    else if (step.operation === "merge") shown = shown.map(contour => step.ids.includes(contour.id) ? {...contour, id: made!} : contour);
    else {
      const [rest, part] = cut(shown.filter(({id}) => id === own).map(({points}) => points), polygon);
      if (rest.length && part.length) shown = [...others(), ...rest.map(points => ({id: own, points})), ...part.map(points => ({id: made!, points}))];
    }
    there = after(step, there);
  }
  return [...shown];
}
/** The regions that are there after the corrections. */
export const regionsAfter = (ids: readonly number[], steps: readonly OutlineStep[]) => steps.reduce<ReadonlySet<number>>((there, step) => possible(step, there) ? after(step, there) : there, new Set(ids));
