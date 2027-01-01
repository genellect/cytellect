import {readExperiment, type ExperimentReading} from "../workspace/experiment-reading";

/**
 * The names of an image as they are read for its group and run: its files with their folders and, of a file that holds
 * several pictures, the name of the picture in it, like a file in a folder (``plate.lif/siCtrl/Series003``).
 */
export function namesOf(paths: readonly string[], picture: string | null | undefined): string[] {
  if (!picture) return [...paths];
  const own = picture.split(/[\\/]+/).map(part => part.trim()).filter(Boolean).join("/");
  return paths.map(path => {const [, stem, extension] = /^(.*?)(\.[^./\\]*)?$/.exec(path)!;return `${stem}/${own}${extension ?? ""}`;});
}

/** An image and its names. Images that are still on their way have names already. ``day``: when it was taken, as its file records it. */
export interface NamedImage {id: string; paths: readonly string[]; day?: string | null}
/** The folders above an image, the outermost first. */
export const foldersOf = ({paths}: Pick<NamedImage, "paths">): string[] => (paths[0] ?? "").split(/[\\/]+/).slice(0, -1).map(folder => folder.trim()).filter(Boolean);

/** How a folder or a run is called, whatever its number: `n3` like `n12`, `0602` like `0512` and not like `7`. Null without a number. */
export const formOf = (folder: string) => !/\d/.test(folder) ? null : /^\d+$/.test(folder) ? `#${folder.length}` : folder.normalize("NFKC").toLowerCase().replace(/\d+/g, "#");
/**
 * The same images as if the whole tree had been chosen each time. A week later the new folder is chosen alone (`0602`), and the ones before
 * with the folder around them (`inhibitor/0512`, `inhibitor/0519`): laid over each other as they are, their folders say something else. A
 * folder goes to the place of those that are called like it.
 */
export function inOneTree(images: readonly NamedImage[]): readonly NamedImage[] {
  const all = images.map(foldersOf), depths = new Set(all.map(({length}) => length));
  if (depths.size < 2) return images;
  const above = new Map<number, readonly string[]>(), whole = Math.max(...depths);
  for (const depth of depths) {
    const deeper = all.filter(({length}) => length === whole), first = deeper[0].slice(0, whole - depth), forms = new Set(all.filter(({length}) => length === depth).map(([root]) => root ? formOf(root) : null));
    if (!depth || depth === whole || forms.size > 1 || forms.has(null) || !deeper.every(own => first.every((folder, at) => own[at] === folder))) continue;
    if (deeper.every(own => forms.has(formOf(own[whole - depth]))) && !first.some(folder => forms.has(formOf(folder)))) above.set(depth, first);
  }
  return above.size ? images.map((image, at) => {const before = above.get(all[at].length);return before ? {...image, paths: image.paths.map(path => [...before, path].join("/"))} : image;}) : images;
}

/** What was read last: images come one by one, and their names were read before they came. Beside those of all images, the names of the ones
 * that were there before are read (later-images.ts). */
const read = new Map<string, ExperimentReading>(), KEPT = 4;
/** What the names tell. They are compared with each other, so all are read together. */
export function readNames(images: readonly NamedImage[]): ExperimentReading {
  const written = new Map(images.map(({id, paths}) => [id, JSON.stringify(paths)])), all = [...new Set(written.values())].sort(), names = all.join("\n");
  const reading = read.get(names) ?? readExperiment(all.map(own => ({id: own, paths: JSON.parse(own) as string[]})));
  read.delete(names);read.set(names, reading);
  if (read.size > KEPT) read.delete(read.keys().next().value!);
  const ofImages = <T,>(values: ReadonlyMap<string, T>) => new Map(images.flatMap(({id}) => {const value = values.get(written.get(id)!);return value === undefined ? [] : [[id, value] as const];}));
  return {...reading, fields: ofImages(reading.fields), unread: reading.unread.map(own => ({...own, of: ofImages(own.of)})), proposal: reading.proposal && {...reading.proposal, units: ofImages(reading.proposal.units)}};
}
