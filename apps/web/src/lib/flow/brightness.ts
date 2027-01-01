import type {PlaneRange} from "../shared-display";

/**
 * One scale of brightness for all images of a stain (docs/display.md, shared display range 1.2.0): what is brighter on the
 * screen is brighter in the file, so that groups can be compared by eye. The server draws every picture from the lowest to the
 * highest value of its own image and says which these are; here they are put on the common scale. For the screen only.
 */
const DARK = .005, LIGHT = .998, IMAGES = .95;

/** The values between which an image is seen well: nearly its darkest and nearly its brightest ones, from the 256 steps of its
 * small picture. */
export function levelsOf(own: PlaneRange, histogram: ArrayLike<number>): PlaneRange {
  let total = 0;
  for (let step = 0; step < 256; step++) total += histogram[step];
  const at = (part: number) => {let seen = 0;for (let step = 0; step < 256; step++) {seen += histogram[step];if (seen >= part * total) return own.black + step / 255 * (own.white - own.black);}return own.white;};
  const black = at(DARK), white = at(LIGHT);
  return white > black ? {black, white} : own;
}

/** The scale for several images: black where the background of most of them is, white where the brightest are. A few images in a
 * hundred that are brighter than all others do not make these dark. */
export function commonRange(images: readonly PlaneRange[]): PlaneRange | null {
  if (!images.length) return null;
  const sorted = (key: "black" | "white") => images.map(own => own[key]).sort((a, b) => a - b), blacks = sorted("black"), whites = sorted("white");
  const black = blacks[(images.length - 1) >> 1], white = whites[Math.ceil(IMAGES * images.length) - 1];
  return white > black ? {black, white} : {black: blacks[0], white: Math.max(whites.at(-1)!, blacks[0] + 1e-9)};
}

/** How a picture that is drawn from ``own.black`` to ``own.white`` (0 to 1) is put on another scale. */
export const onScale = (own: PlaneRange, scale: PlaneRange) => {const span = scale.white - scale.black;return {slope: (own.white - own.black) / span, offset: (own.black - scale.black) / span};};

/** The images whose brightness is known, and what follows from them. ``wait``: the scale is made anew at most this often, in
 * milliseconds, while pictures come in. */
export function createBrightness(wait = 150) {
  const known = new Map<string, Map<string, PlaneRange>>(), ranges = new Map<string, PlaneRange>(), listeners = new Set<() => void>(), changed = new Set<string>();
  let timer: ReturnType<typeof setTimeout> | null = null, used: ReadonlySet<string> | null = null;
  const renew = () => {
    timer = null;
    let other = false;
    for (const scale of changed) {
      const all = [...known.get(scale)!], next = commonRange(all.filter(([image]) => used?.has(image)).map(([, own]) => own)) ?? commonRange(all.map(([, own]) => own))!, before = ranges.get(scale), span = before ? before.white - before.black : 0;
      // A change that nobody sees draws nothing anew.
      if (before && Math.abs(next.black - before.black) < span * .02 && Math.abs(next.white - before.white) < span * .02) continue;
      ranges.set(scale, next);
      other = true;
    }
    changed.clear();
    if (other) for (const listener of listeners) listener();
  };
  return {
    /** ``scale``: the stain and the type of the numbers, for a photo of 8 bits and an image of 16 have no scale in common. */
    note(scale: string, image: string, levels: PlaneRange) {
      const own = known.get(scale) ?? new Map<string, PlaneRange>(), before = own.get(image);
      if (before?.black === levels.black && before.white === levels.white) return;
      known.set(scale, own);own.set(image, levels);changed.add(scale);
      if (!ranges.has(scale)) renew();else timer ??= setTimeout(renew, wait);
    },
    /** The images in use: the others are shown on the same scale and do not count for it. */
    use(images: ReadonlySet<string>) {
      if (used && images.size === used.size && [...images].every(image => used!.has(image))) return;
      used = images;
      for (const scale of known.keys()) changed.add(scale);
      if (changed.size) timer ??= setTimeout(renew, wait);
    },
    /** The common scale; the same object until it changes. */
    range: (scale: string): PlaneRange | null => ranges.get(scale) ?? null,
    /** The scale on which one image is seen well. */
    levels: (scale: string, image: string): PlaneRange | null => known.get(scale)?.get(image) ?? null,
    subscribe(listener: () => void) {listeners.add(listener);return () => {listeners.delete(listener);};},
  };
}
/** One for the whole screen. */
export const brightness = createBrightness();
