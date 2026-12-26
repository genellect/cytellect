import type {ImportView} from "../workspace/imports";
import {nameOf, type Grid, type Label} from "./experiment";
import {foldersOf, type NamedImage} from "./image-names";

/** What images are called where they are named, the order in which they stand, and where a run has its name from. Two images called
 * alike in the folders of two days are two images: nobody must have to guess which is which. */
export interface CalledImage extends NamedImage {label: string}

const natural = new Intl.Collator("ja", {numeric: true, sensitivity: "base"});
const distinct = <T,>(values: Iterable<T>) => new Set(values).size;
const fileOf = ({paths}: NamedImage) => (paths[0] ?? "").split(/[\\/]+/).at(-1) ?? "";

/** The name of every image; those that share theirs have the folder in front that tells them apart (`0512/DMSO_1`), the nearest one
 * that does it, or as many as it takes. */
export function calledApart(images: readonly CalledImage[]): Map<string, string> {
  const called = new Map(images.map(({id, label}) => [id, label])), alike = new Map<string, CalledImage[]>();
  for (const image of images) alike.set(image.label, [...alike.get(image.label) ?? [], image]);
  for (const own of alike.values()) {
    if (own.length < 2) continue;
    const folders = own.map(image => foldersOf(image).reverse()), levels = Array.from({length: Math.max(...folders.map(({length}) => length))}, (_, level) => level);
    const told = (some: readonly number[]) => folders.map(all => [...some].sort((a, b) => b - a).map(level => all[level] ?? "").filter(Boolean).join("/"));
    let chosen: number[] = [], number = 1;
    while (number < own.length) {
      const next = levels.filter(level => !chosen.includes(level)).map(level => ({level, count: distinct(told([...chosen, level]))})).sort((a, b) => b.count - a.count || a.level - b.level)[0];
      if (!next || next.count <= number) break;
      chosen = [...chosen, next.level];number = next.count;
    }
    // A folder that another one makes needless is left out.
    for (const level of [...chosen]) {const others = chosen.filter(one => one !== level);if (others.length && distinct(told(others)) === number) chosen = others;}
    const before = told(chosen), names = own.map(({label}, at) => [before[at], label].filter(Boolean).join("/")), left = new Set(names.filter((name, at) => names.indexOf(name) !== at));
    own.forEach((image, at) => called.set(image.id, left.has(names[at]) ? [before[at], fileOf(image)].filter(Boolean).join("/") : names[at]));
  }
  return called;
}

/** Folder by folder, and in a folder by name, as people count: 2 before 10. */
export function inFolders<T extends CalledImage>(images: readonly T[]): T[] {
  const keys = new Map(images.map(image => [image, [...foldersOf(image), image.label]]));
  return [...images].sort((one, other) => {
    const [a, b] = [keys.get(one)!, keys.get(other)!];
    for (let at = 0; at < Math.min(a.length, b.length); at++) {const order = natural.compare(a[at], b[at]);if (order) return order;}
    return a.length - b.length;
  });
}

const PLACES: Record<string, string> = {folder: "フォルダー名", name: "ファイル名", table: "表"};
/** Where the name of every run comes from, in a word, by the id of the run. A run that was named by hand says which folder its images lie
 * in, so that a mistake is seen: 「フォルダー：0519」. */
export function sourcesOf(rows: NonNullable<Grid["rows"]>, images: readonly NamedImage[]): Map<string, string> {
  const byId = new Map(images.map(image => [image.id, image])), own = rows.flatMap(({unit, cells}) => unit ? [{unit, images: cells.flat().flatMap(id => byId.get(id) ?? [])}] : []), found = new Map<string, string>();
  const folders = own.map(({images: held}) => held.map(image => foldersOf(image).reverse())), deepest = Math.max(0, ...folders.flat().map(({length}) => length));
  // The folders of one level, where every run lies in one and no two in the same.
  const levels = Array.from({length: deepest}, (_, level) => folders.map(held => {const names = new Set(held.map(all => all[level] ?? ""));return names.size === 1 ? [...names][0] : "";})).filter(names => names.every(Boolean) && distinct(names) === names.length);
  // A mark is a part of the folder that it was read from (`Rep1` of `siCtrl_Rep1`).
  const says = (folder: string, {label, read_from}: Label) => nameOf(folder) === label || read_from?.place === "folder" && nameOf(folder).includes(label);
  const named = (names: readonly string[]) => names.filter((name, at) => says(name, own[at].unit)).length, best = levels.sort((a, b) => named(b) - named(a))[0];
  own.forEach(({unit, images: held}, at) => {
    const folder = best?.[at] ?? "", place = unit.read_from?.place;
    const text = place === "name" || place === "table" ? PLACES[place] : folder && says(folder, unit) ? PLACES.folder : folder && own.length > 1 ? `フォルダー：${folder}` : place ? PLACES[place]
      : held.length && held.every(({day}) => day?.startsWith(unit.label)) ? "撮った日" : "";
    if (text) found.set(unit.id, text);
  });
  return found;
}

/** Why a picture was not taken that has the same content as another one, which only its name tells. With their folders it is plain: a file
 * that is here already was chosen once more, or two files of two folders are the same picture. */
export function whyCopied(picture: ImportView["aside"][number], images: readonly CalledImage[], called: ReadonlyMap<string, string>): string {
  if (picture.why !== "copy" || !picture.of) return picture.reason;
  const path = picture.path.split(/[\\/]+/), alike = images.filter(({label}) => label === picture.of), ends = ({paths}: NamedImage) => {const one = (paths[0] ?? "").split(/[\\/]+/), least = Math.min(one.length, path.length);return one.slice(-least).join("/") === path.slice(-least).join("/");};
  if (alike.some(ends)) return "もう入っている画像";
  return alike.length === 1 ? `「${called.get(alike[0].id)}」と同じ中身` : picture.reason;
}
