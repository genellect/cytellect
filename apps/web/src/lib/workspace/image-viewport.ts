import type {Outline} from "./model";

type Contour = {outline: Outline; state: "included" | "excluded" | "deleted"};
export type RegionAnnotation = {id: number; x: number; y: number};

/** CSS-pixel fit with a small rounding allowance. Scientific coordinates are untouched. */
export function imageFit(width: number, height: number, viewportWidth: number, viewportHeight: number) {
  if (Math.min(width, height, viewportWidth, viewportHeight) <= 0) return 1;
  return Math.max(0.001, Math.min(Math.max(1, viewportWidth - 2) / width, Math.max(1, viewportHeight - 2) / height));
}

/** Label anchors use even-odd interior spans, so holes do not acquire cell numbers. */
export function regionAnnotations(contours: readonly Contour[]): RegionAnnotation[] {
  const groups = new Map<number, Outline[]>();
  for (const {outline, state} of contours) {
    if (state === "deleted" || outline.points.length < 3) continue;
    const id = Number(outline.id);
    if (!Number.isFinite(id)) continue;
    groups.set(id, [...(groups.get(id) ?? []), outline]);
  }
  return [...groups].flatMap(([id, rings]) => {
    const ys = rings.flatMap(ring => ring.points.map(point => point[1]));
    const lo = Math.min(...ys), hi = Math.max(...ys);
    let best: RegionAnnotation | undefined;
    let widest = 0;
    for (const fraction of [0.5, 0.35, 0.65, 0.2, 0.8]) {
      const y = lo + (hi - lo) * fraction;
      const crossings: number[] = [];
      for (const ring of rings) for (let index = 0; index < ring.points.length; index++) {
        const [x1, y1] = ring.points[index], [x2, y2] = ring.points[(index + 1) % ring.points.length];
        if ((y1 > y) !== (y2 > y)) crossings.push(x1 + (y - y1) * (x2 - x1) / (y2 - y1));
      }
      crossings.sort((a, b) => a - b);
      for (let index = 0; index + 1 < crossings.length; index += 2) {
        const width = crossings[index + 1] - crossings[index];
        if (width > widest) {widest = width; best = {id, x: (crossings[index] + crossings[index + 1]) / 2, y};}
      }
    }
    return best ? [best] : [];
  });
}

/** Prioritize the selected number and omit overlapping labels at the displayed scale. */
export function visibleRegionAnnotations(annotations: readonly RegionAnnotation[], zoom: number, selected?: number) {
  const ordered = [...annotations].sort((a, b) => Number(b.id === selected) - Number(a.id === selected));
  const visible: RegionAnnotation[] = [];
  for (const annotation of ordered) {
    if (visible.length >= 60) break;
    if (visible.some(other => Math.abs(annotation.x - other.x) * zoom < 14 + 4 * Math.max(String(annotation.id).length, String(other.id).length) && Math.abs(annotation.y - other.y) * zoom < 36)) continue;
    visible.push(annotation);
  }
  return visible;
}

/** The screen size of a value written on the image (#317 B6): 12 px text, about 0.6 em a character, with a margin. */
export const VALUE_FONT_PX = 12;
export function valueLabelSize(text: string) {
  return {width: Math.ceil(text.length * VALUE_FONT_PX * 0.6) + 6, height: VALUE_FONT_PX + 6};
}

/** How many values the image shows at most, so the text never hides the outlines it is read with: one per 4,000 screen
 * pixels of the image as displayed (about 54 on a 466 px image, 14 on a 240 px one), at least 8. The displayed image
 * grows as it is magnified, so every value appears once the nuclei are far enough apart. */
export function valueLabelCap(displayedWidth: number, displayedHeight: number) {
  return Math.max(8, Math.floor(Math.max(0, displayedWidth) * Math.max(0, displayedHeight) / 4000));
}

/**
 * The values written on the image (#317 B6, M24): each nucleus's value at its anchor, omitting a value whose text
 * would overlap one already placed at the displayed scale, up to `cap`. `keep` (the selected nucleus) is placed first
 * and is never omitted. Positions are source pixels; only the screen size of the text depends on the scale, so the
 * result changes when the magnification changes, never when the view is moved.
 */
export function visibleValueLabels<T extends RegionAnnotation & {text: string}>(labels: readonly T[], scale: number, cap: number, keep?: number): T[] {
  const ordered = keep === undefined ? [...labels] : [...labels].sort((a, b) => Number(b.id === keep) - Number(a.id === keep));
  const placed: Array<{label: T; width: number; height: number}> = [];
  for (const label of ordered) {
    const kept = label.id === keep;
    if (!kept && placed.length >= cap) break;
    const size = valueLabelSize(label.text);
    const overlaps = placed.some(other => Math.abs(label.x - other.label.x) * scale < (size.width + other.width) / 2 && Math.abs(label.y - other.label.y) * scale < (size.height + other.height) / 2);
    if (overlaps && !kept) continue;
    placed.push({label, ...size});
  }
  return placed.map(item => item.label);
}

export function scrollToRegion(anchor: RegionAnnotation, zoom: number, viewport: {width:number;height:number;left:number;top:number}, image: {width:number;height:number}) {
  const x = anchor.x * zoom + Math.max(0, (viewport.width - image.width * zoom) / 2);
  const y = anchor.y * zoom;
  const margin = Math.min(32, viewport.width / 4, viewport.height / 4);
  return {
    left: x < viewport.left + margin || x > viewport.left + viewport.width - margin ? Math.max(0, x - viewport.width / 2) : viewport.left,
    top: y < viewport.top + margin || y > viewport.top + viewport.height - margin ? Math.max(0, y - viewport.height / 2) : viewport.top,
  };
}
