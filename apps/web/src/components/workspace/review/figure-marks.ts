/**
 * The marks of single nuclei in a figure of very many, drawn as pictures inside it: for the screen alone. As elements of
 * their own, the hundred thousand nuclei of a thousand fields are more than a browser holds. Everything else of the
 * figure stays as it is, the runs' marks included, and the saved files keep every mark as a vector.
 */

/** Figures up to this many marks are shown as they are saved. */
export const MARKS_AS_ELEMENTS = 10_000;
/** A row of marks shorter than this stays elements: a picture would be no smaller. */
const ROW = 8;
/** Pixels of a picture for one unit of the figure (a point, drawn at 2 to 3 pixels), and its longest side. */
const DETAIL = 8, LONGEST = 4096;

/** One mark as Matplotlib and the analysis package write it. A mark that takes the keyboard's focus (a run's) has more
 * attributes and does not match. */
const MARK = /<g clip-path="url\(#([^")]+)\)">\s*<use xlink:href="#([^"]+)" x="(-?[\d.]+)" y="(-?[\d.]+)" style="([^"]*)"(?: data-cytellect-source="([^"]*)")? \/>\s*<\/g>/g;
const SHAPE = /<path id="([^"]+)" d="([^"]+)"(?: style="([^"]*)")? ?\/>/g;

export interface Mark {x: number; y: number; shape: string; style: string; source?: string}
export interface Shape {d: string; style: string}
/** Draws the marks of one row and gives the picture's address, for the area from `left`, `top`. */
export type Draw = (marks: readonly Mark[], shapes: ReadonlyMap<string, Shape>, area: {left: number; top: number; width: number; height: number}, detail: number) => string;
export interface DrawnFigure {svg: string; /** The marks that are pictures now, in the order they are drawn. */ marks: Mark[]}

const decoded = (value: string) => value.replaceAll("&quot;", '"').replaceAll("&lt;", "<").replaceAll("&gt;", ">").replaceAll("&amp;", "&");
/** The declarations of a style attribute. */
export function declarations(style: string): Record<string, string> {
  return Object.fromEntries(style.split(";").flatMap(part => {const at = part.indexOf(":");return at < 0 ? [] : [[part.slice(0, at).trim(), part.slice(at + 1).trim()]];}));
}
/** How far a shape reaches from its centre: the largest number in its path, and half its line. */
function reach(shape: Shape | undefined): number {
  if (!shape) return 0;
  const numbers = shape.d.match(/-?\d+(?:\.\d+)?(?:e-?\d+)?/g)?.map(value => Math.abs(Number(value))) ?? [];
  return Math.max(0, ...numbers) + Number(declarations(shape.style)["stroke-width"] ?? 1) / 2;
}

/** The figure with its rows of marks as pictures; null when it has few enough to show as they are. */
export function drawMarks(svg: string, draw: Draw = drawOnCanvas): DrawnFigure | null {
  if (svg.split("<use ", MARKS_AS_ELEMENTS + 2).length <= MARKS_AS_ELEMENTS + 1) return null;
  const shapes = new Map<string, Shape>([...svg.matchAll(SHAPE)].map(([, id, d, style]) => [id, {d, style: style ?? ""}]));
  const rows: Array<{start: number; end: number; clip: string; marks: Mark[]}> = [];
  for (const match of svg.matchAll(MARK)) {
    const [text, clip, shape, x, y, style, source] = match, last = rows.at(-1);
    const mark = {x: Number(x), y: Number(y), shape, style, source: source && decoded(source)};
    if (last && last.clip === clip && !svg.slice(last.end, match.index).trim()) {last.marks.push(mark);last.end = match.index + text.length;}
    else rows.push({start: match.index, end: match.index + text.length, clip, marks: [mark]});
  }
  const parts: string[] = [], marks: Mark[] = [];let from = 0;
  for (const row of rows) {
    if (row.marks.length < ROW) continue;
    const margin = Math.max(...[...new Set(row.marks.map(mark => mark.shape))].map(id => reach(shapes.get(id)))) + 0.5;
    let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
    for (const {x, y} of row.marks) {left = Math.min(left, x);top = Math.min(top, y);right = Math.max(right, x);bottom = Math.max(bottom, y);}
    const area = {left: left - margin, top: top - margin, width: right - left + 2 * margin, height: bottom - top + 2 * margin};
    const href = draw(row.marks, shapes, area, Math.min(DETAIL, LONGEST / Math.max(area.width, area.height)));
    parts.push(svg.slice(from, row.start), `<g clip-path="url(#${row.clip})"><image x="${area.left}" y="${area.top}" width="${area.width}" height="${area.height}" preserveAspectRatio="none" xlink:href="${href}"/></g>`);
    from = row.end;for (const mark of row.marks) marks.push(mark);
  }
  return {svg: parts.join("") + svg.slice(from), marks};
}

/** The saved identity of the mark at a place of the figure: the one drawn last there. */
export function markAt(figure: DrawnFigure, x: number, y: number, radius = 1.5): string | undefined {
  let found: Mark | undefined, nearest = radius ** 2;
  for (const mark of figure.marks) {const distance = (mark.x - x) ** 2 + (mark.y - y) ** 2;if (distance <= nearest) {nearest = distance;found = mark;}}
  return found?.source;
}

function drawOnCanvas(...[marks, shapes, area, detail]: Parameters<Draw>): string {
  const canvas = document.createElement("canvas"), context = canvas.getContext("2d");
  canvas.width = Math.max(1, Math.ceil(area.width * detail));canvas.height = Math.max(1, Math.ceil(area.height * detail));
  if (!context) return canvas.toDataURL("image/png");
  const paths = new Map<string, Path2D>(), styles = new Map<string, Record<string, string>>();
  const across = canvas.width / area.width, down = canvas.height / area.height;
  for (const {x, y, shape, style} of marks) {
    const known = shapes.get(shape);if (!known) continue;
    let path = paths.get(shape);if (!path) paths.set(shape, path = new Path2D(known.d));
    // What the shape says itself wins over what the mark hands down to it, as in the figure.
    const key = `${style};${known.style}`;let look = styles.get(key);if (!look) styles.set(key, look = declarations(key));
    context.setTransform(across, 0, 0, down, (x - area.left) * across, (y - area.top) * down);
    const opacity = Number(look.opacity ?? 1);
    if (look.fill !== "none") {context.globalAlpha = opacity * Number(look["fill-opacity"] ?? 1);context.fillStyle = look.fill ?? "#000";context.fill(path);}
    if (look.stroke && look.stroke !== "none") {context.globalAlpha = opacity * Number(look["stroke-opacity"] ?? 1);context.strokeStyle = look.stroke;context.lineWidth = Number(look["stroke-width"] ?? 1);context.stroke(path);}
  }
  return canvas.toDataURL("image/png");
}
