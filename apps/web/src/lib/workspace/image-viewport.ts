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

/** A rectangle on screen, in CSS pixels from the image view's top-left corner. */
export type ScreenRect = {left: number; top: number; right: number; bottom: number};
/** A region whose value is written on the image: its text and the bounding box of its outline (source pixels). */
export type ValueLabelItem = {id: number; text: string; excluded?: boolean; box: {left: number; top: number; right: number; bottom: number}};
/** A value placed on the image: the centre of its text in source pixels (drawn in the image's own coordinates). */
export type PlacedValueLabel = {id: number; text: string; excluded: boolean; x: number; y: number};

/** The bounding box of each region's outlines (source pixels), for writing its value beside it. */
export function regionBoxes(contours: ReadonlyArray<{id: number; points: ReadonlyArray<readonly [number, number] | number[]>}>) {
  const boxes = new Map<number, {left: number; top: number; right: number; bottom: number}>();
  for (const {id, points} of contours) for (const point of points) {
    const [x, y] = point as [number, number], box = boxes.get(id);
    if (!box) boxes.set(id, {left: x, top: y, right: x, bottom: y});
    else {box.left = Math.min(box.left, x); box.top = Math.min(box.top, y); box.right = Math.max(box.right, x); box.bottom = Math.max(box.bottom, y);}
  }
  return boxes;
}

/** How many values the view shows at most, so the text never hides the outlines it is read with: one per 2,500 screen
 * pixels of the image in view (about 30 on a 276 px image, 49 on a 350 px one), at least 8. The image in view grows as
 * it is magnified, so every value appears once the regions are far enough apart. */
export function valueLabelCap(shownWidth: number, shownHeight: number) {
  return Math.max(8, Math.floor(Math.max(0, shownWidth) * Math.max(0, shownHeight) / 2500));
}

const LABEL_GAP = 2, LABEL_MARGIN = 2;
/** A scattered but fixed rank of a region identity (Knuth's multiplicative hash). */
const spread = (id: number) => Math.imul(id >>> 0, 2654435761) >>> 0;
const overlaps = (a: ScreenRect, b: ScreenRect) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

/**
 * The values written on the image (#317 B6, M24), placed in the view as it is shown: each region's value just above its
 * outline, or just below when there is no room above, so the text never covers the region itself (a nucleus's
 * nucleoli stay visible). A value stays wholly inside the view (moved along the edge rather than cut), never lies under
 * the view's own controls (`avoid`: the toolbars and the legend), and is omitted when it would overlap one already
 * placed, or beyond `cap`; magnifying brings it back. `shown` counts the regions in view, so the omitted ones are
 * `shown - placed.length`.
 */
export function placeValueLabels(items: readonly ValueLabelItem[], camera: {scale: number; x: number; y: number}, view: {width: number; height: number}, avoid: readonly ScreenRect[], cap: number): {placed: PlacedValueLabel[]; shown: number} {
  const {scale, x: dx, y: dy} = camera;
  if (!(scale > 0) || view.width <= 0 || view.height <= 0) return {placed: [], shown: 0};
  const screen = items.map(item => ({item, rect: {left: item.box.left * scale + dx, top: item.box.top * scale + dy, right: item.box.right * scale + dx, bottom: item.box.bottom * scale + dy}}))
    .filter(({rect}) => rect.right > 0 && rect.left < view.width && rect.bottom > 0 && rect.top < view.height)
    .sort((a, b) => a.rect.top - b.rect.top || a.rect.left - b.rect.left || a.item.id - b.item.id);
  // With more regions in view than the cap allows, a fixed scattered order (by region identity) spreads the values over
  // the whole image rather than filling its top first; the same regions are written whenever the view is the same.
  if (screen.length > cap) screen.sort((a, b) => spread(a.item.id) - spread(b.item.id) || a.item.id - b.item.id);
  const taken: ScreenRect[] = [], placed: PlacedValueLabel[] = [];
  for (const {item, rect} of screen) {
    if (placed.length >= cap) break;
    const size = valueLabelSize(item.text);
    if (size.width + 2 * LABEL_MARGIN > view.width) continue;
    const cx = Math.min(Math.max((rect.left + rect.right) / 2, size.width / 2 + LABEL_MARGIN), view.width - size.width / 2 - LABEL_MARGIN);
    for (const cy of [rect.top - LABEL_GAP - size.height / 2, rect.bottom + LABEL_GAP + size.height / 2]) {
      const box = {left: cx - size.width / 2, right: cx + size.width / 2, top: cy - size.height / 2, bottom: cy + size.height / 2};
      if (box.top < LABEL_MARGIN || box.bottom > view.height - LABEL_MARGIN) continue;
      if (avoid.some(other => overlaps(box, other)) || taken.some(other => overlaps(box, other))) continue;
      taken.push(box);
      placed.push({id: item.id, text: item.text, excluded: !!item.excluded, x: (cx - dx) / scale, y: (cy - dy) / scale});
      break;
    }
  }
  return {placed: placed.sort((a, b) => a.id - b.id), shown: screen.length};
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
