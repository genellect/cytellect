import {fetchPrivateResponse} from "../api";
import {PREVIEW_DISPLAY_HEADER, readPreviewDisplay} from "../preview-display";
import type {PlaneRange} from "../shared-display";

/**
 * The pictures of the images on the screen: small ones for the many side by side, larger ones for the one that is open
 * (docs/display.md). Each is loaded once and only when it comes into view, a few at a time, so that a plate of hundreds
 * of images opens as fast as a pair. For the screen only; every value comes from the API.
 */
export type PictureSize = "small" | "reduced" | "full";
const LONGEST: Record<PictureSize, number> = {small: 256, reduced: 1024, full: Infinity};

/** How many pixels of the image one pixel of the picture stands for, along each side. */
export const pictureStep = (width: number, height: number, size: PictureSize) => Math.max(1, Math.ceil(Math.max(width, height) / LONGEST[size]));

/** A picture from the server. ``range``: the values of the file at its black and at its white, and ``type`` that of the numbers;
 * null for a photo in its own colours. */
export interface Loaded {blob: Blob; range: PlaneRange | null; type: string}
type Fetch = (path: string, signal: AbortSignal, field: string, channel: string) => Promise<Loaded>;
interface Entry {loaded: Promise<Loaded>; start: () => void; stop: AbortController; wanted: number; done: boolean}

async function fetched(path: string, signal: AbortSignal, field: string, channel: string): Promise<Loaded> {
  const response = await fetchPrivateResponse(path, signal), blob = await response.blob();
  const receipt = readPreviewDisplay(response.headers.get(PREVIEW_DISPLAY_HEADER), {fieldId: field, channel, gain: 1, composite: false}), plane = receipt.status === "verified" ? receipt.value.planes[0] : null;
  return {blob, range: plane && {black: plane.display_black_value, white: plane.display_white_value}, type: plane?.dtype ?? ""};
}

/** ``atOnce``: how many are loaded at the same time; a browser opens six connections, and what the researcher does needs one. ``kept``: how many stay in memory after they were shown. */
export function createPictures({fetchPicture = fetched, atOnce = 4, kept = 1500}: {fetchPicture?: Fetch; atOnce?: number; kept?: number} = {}) {
  const entries = new Map<string, Entry>(), waiting: string[] = [];
  let running = 0;
  function next() {
    while (running < atOnce && waiting.length) {
      // What came into view last is what is being looked at.
      const entry = entries.get(waiting.pop()!);
      if (entry) {running++;entry.start();}
    }
  }
  function add(key: string, path: string, field: string, channel: string): Entry {
    const stop = new AbortController();
    let start = () => {};
    const entry: Entry = {stop, wanted: 0, done: false, start: () => start(), loaded: new Promise<Loaded>((resolve, reject) => {
      start = () => void fetchPicture(path, stop.signal, field, channel).then(loaded => {entry.done = true;resolve(loaded);}, error => {if (entries.get(key) === entry) entries.delete(key);reject(error);}).finally(() => {running--;next();});
      stop.signal.addEventListener("abort", () => reject(stop.signal.reason), {once: true});
    })};
    entry.loaded.catch(() => {});
    entries.set(key, entry);
    waiting.push(key);
    // The oldest pictures that nobody shows go first.
    if (entries.size > kept) for (const [old, own] of entries) {if (own.done && !own.wanted) {entries.delete(old);if (entries.size <= kept) break;}}
    return entry;
  }
  return {
    /** The picture and what gives it back: one that nobody waits for any more is not loaded. */
    get(field: string, channel: string, size: PictureSize): {loaded: Promise<Loaded>; release: () => void} {
      const key = `${field} ${channel} ${size}`, known = entries.get(key);
      const entry = known ?? add(key, `/v1/region-fields/${encodeURIComponent(field)}/preview?channel_id=${encodeURIComponent(channel)}&gain=1${size === "full" ? "" : `&size=${size}`}`, field, channel);
      entry.wanted++;
      if (known) {entries.delete(key);entries.set(key, known);} else next();
      let given = false;
      return {loaded: entry.loaded, release: () => {
        if (given) return;
        given = true;
        if (--entry.wanted || entry.done || entries.get(key) !== entry) return;
        entries.delete(key);
        const place = waiting.indexOf(key);
        if (place >= 0) waiting.splice(place, 1);
        entry.stop.abort(new DOMException("not shown any more", "AbortError"));
      }};
    },
  };
}
export type Pictures = ReturnType<typeof createPictures>;
/** One for the whole screen. */
export const pictures = createPictures();

/** One stain of an image, as gray steps from the lowest (0) to the highest value (255) of its picture. */
export interface PictureLayer {steps: Uint8Array; width: number; height: number; color: string; slope: number; offset: number}
/** The gray steps of a picture, and how many pixels have each. */
export async function stepsOf(blob: Blob): Promise<{steps: Uint8Array; width: number; height: number; histogram: Uint32Array}> {
  const picture = await createImageBitmap(blob), {width, height} = picture, canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d", {willReadFrequently: true})!;
  context.drawImage(picture, 0, 0);
  picture.close();
  const {data} = context.getImageData(0, 0, width, height), steps = new Uint8Array(width * height), histogram = new Uint32Array(256);
  for (let index = 0; index < steps.length; index++) histogram[steps[index] = data[4 * index]]++;
  return {steps, width, height, histogram};
}

/** The colours of the stains over each other as light adds up, as bytes of red, green, blue and opacity. ``slope`` and ``offset``
 * put the steps of every stain on the scale on which it is shown (brightness.ts). */
export function mixed(layers: readonly PictureLayer[]): Uint8ClampedArray<ArrayBuffer> {
  const [{width, height}] = layers, pixels = new Uint8ClampedArray(width * height * 4);
  // What a stain leaves dark of red, green and blue, for each of its steps: the product of all of them is what stays dark.
  const dark = layers.map(({color, slope, offset}) => [1, 3, 5].map(at => {
    const part = parseInt(color.slice(at, at + 2), 16) / 255;
    return Float32Array.from({length: 256}, (_, step) => 1 - part * Math.min(1, Math.max(0, slope * step / 255 + offset)));
  }));
  for (let index = 0, at = 0; index < width * height; index++, at += 4) {
    for (let colour = 0; colour < 3; colour++) {
      let left = 1;
      for (let layer = 0; layer < layers.length; layer++) left *= dark[layer][colour][layers[layer].steps[index]];
      pixels[at + colour] = 255 * (1 - left);
    }
    pixels[at + 3] = 255;
  }
  return pixels;
}
/** The mixed stains as a picture that can be drawn at any size. */
export function mixture(layers: readonly PictureLayer[]): HTMLCanvasElement | null {
  if (!layers.length) return null;
  const canvas = document.createElement("canvas"), [{width, height}] = layers;
  canvas.width = width;
  canvas.height = height;
  canvas.getContext("2d")!.putImageData(new ImageData(mixed(layers), width, height), 0, 0);
  return canvas;
}
export interface ContourLike {id?: number; points: ReadonlyArray<readonly [number, number]>}
/** The outline of a positive nucleus; the others are drawn thin and pale beside it, and it alone is filled. */
export const POSITIVE = "#ffd84d";

/** How wide the outlines are drawn on a small picture, in pixels of the screen: a line of usual width around a nucleus of a few
 * pixels would hide it, and all lines together the image. ``scale``: pixels of the screen for one of the image. */
export function lineOf(contours: readonly ContourLike[], scale: number): number {
  const step = Math.max(1, Math.floor(contours.length / 40)), sizes: number[] = [];
  for (let index = 0; index < contours.length; index += step) {
    let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity;
    for (const [x, y] of contours[index].points) {left = Math.min(left, x);right = Math.max(right, x);top = Math.min(top, y);bottom = Math.max(bottom, y);}
    if (right >= left) sizes.push(Math.sqrt((right - left) * (bottom - top)) * scale);
  }
  const usual = sizes.sort((a, b) => a - b)[sizes.length >> 1] ?? 0;
  return Math.min(1.1, Math.max(.3, usual / 12));
}

/** Draws an image and the outlines on it. ``step`` is that of the picture; ``scale`` how many pixels of the canvas one pixel of
 * the image takes. */
export function drawImage(canvas: HTMLCanvasElement, {picture, step, scale, contours = [], positive = null, line = 1.25}: {picture: HTMLCanvasElement | null; step: number; scale: number; contours?: readonly ContourLike[]; positive?: ReadonlySet<number> | null; line?: number}): void {
  const context = canvas.getContext("2d"), {width, height} = canvas;
  if (!context) return;
  context.fillStyle = "#000";
  context.fillRect(0, 0, width, height);
  if (picture) context.drawImage(picture, 0, 0, picture.width * step * scale, picture.height * step * scale);
  context.lineJoin = "round";
  const outline = (own: readonly ContourLike[], colour: string, width: number, fill: string | null = null) => {
    if (!own.length) return;
    context.strokeStyle = colour;
    context.lineWidth = width;
    context.beginPath();
    for (const {points} of own) {
      points.forEach(([x, y], index) => index ? context.lineTo(x * scale, y * scale) : context.moveTo(x * scale, y * scale));
      context.closePath();
    }
    if (fill) {context.fillStyle = fill;context.fill("evenodd");}
    context.stroke();
  };
  if (!positive) outline(contours, "rgba(255,255,255,.92)", line);
  else {
    outline(contours.filter(({id}) => !positive.has(id!)), "rgba(255,255,255,.6)", line * .8);
    outline(contours.filter(({id}) => positive.has(id!)), POSITIVE, line * 1.35, `${POSITIVE}40`);
  }
}
