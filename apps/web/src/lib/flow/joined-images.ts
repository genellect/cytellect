import type {components} from "../generated";

/**
 * Colours that were saved as files of their own and whose names did not say so (``siCON 1 2A.tif``, ``siCON 1 L.tif``):
 * the researcher puts the images of one place together, and every other place whose files are named in the same way follows.
 */
export type ImportPlan = components["schemas"]["ImportPlan"];
type PlannedField = NonNullable<ImportPlan["fields"]>[number];

const WORD = /[\p{L}\p{N}]+/gu;
const words = (path: string) => [...path.replace(/\.[^./\\]+$/, "").matchAll(WORD)].map(match => match[0]);
/** The path with the words of a mark taken out, wherever they stand; null when not all of them are there. */
function without(path: string, mark: readonly string[]): string | null {
  const wanted = new Set(mark.map(word => word.toLowerCase())), found = new Set<string>();
  const rest = path.replace(/\.[^./\\]+$/, "").replace(WORD, word => {const own = word.toLowerCase();if (!wanted.has(own)) return own;found.add(own);return "\u0000";});
  return found.size === wanted.size ? rest : null;
}

/** What sets the chosen files apart: for each of them the words that the others do not have in their place. Null when they
 * are not named alike, or when two of them say the same. */
function marksOf(paths: readonly string[]): string[][] | null {
  const split = paths.map(words), length = split[0].length;
  if (split.some(own => own.length !== length)) return null;
  const places = split[0].flatMap((word, index) => split.every(own => own[index].toLowerCase() === word.toLowerCase()) ? [] : [index]);
  const marks = split.map(own => [...new Map(places.map(index => [own[index].toLowerCase(), own[index]])).values()]);
  return places.length && new Set(marks.map(mark => mark.join("\u0000").toLowerCase())).size === paths.length ? marks : null;
}

/** The images that one choice puts together: ``chosen`` are the files of images of one place, ``images`` the files of all
 * images of the same import. Every image of a single file that carries one of the marks belongs to its place. */
export function placesLike(chosen: readonly string[], images: ReadonlyArray<readonly string[]>): PlannedField[] {
  const marks = chosen.length > 1 ? marksOf(chosen) : null;
  if (!marks) return [];
  const places = new Map<string, Map<number, string>>();
  for (const paths of images) if (paths.length === 1) {
    // The longest mark first: 「2A」 is not also 「A」.
    const own = marks.map((mark, index) => ({index, rest: without(paths[0], mark)})).filter(({rest}) => rest !== null);
    if (own.length !== 1) continue;
    const place = places.get(own[0].rest!) ?? new Map<number, string>();
    // Two files that say the same colour of one place: which one is meant stays open.
    if (place.has(own[0].index)) place.set(own[0].index, "");else place.set(own[0].index, paths[0]);
    places.set(own[0].rest!, place);
  }
  return [...places.values()].filter(place => place.size > 1 && [...place.values()].every(Boolean)).map(place => ({name: null, overlays: [],
    files: [...place].sort(([a], [b]) => a - b).map(([index, path]) => ({path, colour: marks[index].join(" ").slice(0, 100)}))}));
}

/** The plan of an import with some places put together: fields of several files that are there stay as they are. */
export function planWith(plan: ImportPlan, images: ReadonlyArray<readonly string[]>, joined: readonly PlannedField[]): ImportPlan {
  const taken = new Set(joined.flatMap(({files}) => files.map(({path}) => path))), known = new Set((plan.fields ?? []).flatMap(({files}) => files.map(({path}) => path)));
  const others = images.filter(paths => paths.length > 1 && !paths.some(path => known.has(path) || taken.has(path)));
  return {fields: [...(plan.fields ?? []).filter(({files}) => !files.some(({path}) => taken.has(path))), ...others.map(paths => placesLike(paths, paths.map(path => [path]))[0]).filter(Boolean), ...joined]};
}
