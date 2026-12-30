/**
 * Which of the chosen files are one field, read from their names alone.
 *
 * Every file is sent and opened, whatever this says (docs/drafts/open-any-image/plan.md). The plan names the fields whose
 * colours, heights or times lie in files of their own, and single files whose name says their colour. What it does not name is
 * a field by itself, and so is whatever the names leave open: a field in two parts is seen at once, two samples in one field
 * are seen by nobody. A field whose files may be samples as well as colours (WT_c1, WT_c2) says so: `sure: false`.
 */
import type {components} from "@/lib/generated";
import {wordKind} from "./channel-words";
import {countsOf} from "./name-axes";
import {forgetNames, splitPath} from "./name-parts";
import {colourOf, readNames} from "./name-reading";

export type ImportPlan = components["schemas"]["ImportPlan"];

/** Pictures of formats that hold one colour each when a field lies in several files. The files of a microscope (.czi, .nd2,
 * .lif, .oib) hold whole fields, also where they are called C1 and w1. */
const PICTURE = /\.(?:tiff?|btf|tf[28]|bmp|dib|png|jpe?g|jp2|gif|webp|stk|c01)$/i;
/** What lies beside the pictures: small previews, and the files that macOS adds to a copied folder. */
const NONE = /(?:^|[/\\])\._|thumb(?:nail)?s?(?![\p{Ll}])/iu;

/** One file as its name reads. */
interface Read {path: string; key: string; name: string; rest?: readonly string[]; colour: string | null; token: string; stain: string | null; sure: boolean; z: number | null; t: number | null; overlay?: true; merged?: boolean}

/** Names in which a program writes every count in a place of its own, where no letter or no known one says what it is. */
const WRITTEN: readonly RegExp[] = [
  // Opera Phenix and Operetta (Harmony): row, column, field, plane, channel, time.
  /^(?<name>r\d+c\d+f\d+)p(?<z>\d+)-(?<colour>ch\d+)sk(?<t>\d+)fk\d+fl\d+$/i,
  // The same microscopes exported by Columbus: row and column, field, then time, plane and channel of three digits each.
  /^(?<name>\d{6}-\d+)-(?<t>\d{3})(?<z>\d{3})(?<colour>\d{3})$/,
  // Yokogawa CellVoyager: time, field, timeline, action, plane, channel; the action changes with the channel.
  /^(?<name>.*?)[_ ]?T(?<t>\d{4})(?<field>F\d{3,}L\d{2,})A\d{2}Z(?<z>\d{2,})(?<colour>C\d{2})$/i,
  // Micro-Manager 1.4: time, channel, plane.
  /^img_(?<t>\d{9})_(?<colour>.+)_(?<z>\d{3})$/i,
];
function written(path: string): Read | null {
  const {folders, stem} = splitPath(path);
  for (const [index, form] of WRITTEN.entries()) {
    const own = form.exec(stem)?.groups;
    if (!own) continue;
    const name = [own.name, own.field].filter(Boolean).join("_");
    return {path, key: [index, ...folders, name].join("\u0000").toLowerCase(), name: name || (folders.at(-1) ?? ""), rest: [...folders, name].filter(Boolean), ...colourOf(own.colour), z: Number(own.z), t: Number(own.t)};
  }
  return null;
}

/** MetaXpress writes the number of the light and its name behind that of the image (exp 2_w1LED Cy5, exp 2_w2LED GFP): plainly the colour
 * where one image has several, each number has one name in all of them, and one of the names is that of a colour. */
const LIGHT = /^(?<name>.+)_w(?<count>\d)(?<colour>\p{L}[^_]*)$/u, LAMP = /^(?:led|tl)[ -]/i;
function lights(paths: readonly string[]): Map<string, Read> {
  const images = new Map<string, string[]>(), names = new Map<string, Set<string>>(), found = new Map<string, Read>();
  for (const path of paths) {
    const {folders, stem} = splitPath(path), own = LIGHT.exec(stem)?.groups;
    if (!own) continue;
    const key = [...folders, own.name].join("\u0000").toLowerCase();
    images.set(key, [...images.get(key) ?? [], own.count]);names.set(own.count, (names.get(own.count) ?? new Set()).add(own.colour.toLowerCase()));
    found.set(path, {path, key: `\u0001${key}`, name: own.name, rest: [...folders, own.name], ...colourOf(own.colour.replace(LAMP, "")), z: null, t: null});
  }
  const several = [...images.values()].filter(own => new Set(own).size > 1).length, plain = [...names.values()].every(own => own.size === 1) && [...names.values()].flatMap(own => [...own]).some(name => !!wordKind(name.replace(LAMP, "")));
  return plain && several * 2 > images.size && [...images.values()].every(own => new Set(own).size === own.length) ? found : new Map();
}

/** Reads the names of one format. */
function read(paths: readonly string[]): Read[] {
  const found = lights(paths), others: string[] = [];
  for (const path of paths) {if (found.has(path)) continue;const own = written(path);if (own) found.set(path, own);else others.push(path);}
  const counts = countsOf(others), cuts = new Map([...counts.values()].map(({rest, cuts}) => [rest, cuts])), places = readNames([...cuts.keys()], cuts);
  for (const path of others) {const {z, t, rest} = counts.get(path)!;found.set(path, {path, ...places.get(rest)!, z, t});}
  return paths.map(path => found.get(path)!);
}

/** The groups are read from the same names right after the fields. */
let latest: {key: string; read: Read[][]} | null = null;
/** The pictures among some files, as their names read. */
function readings(paths: Iterable<string>): Read[][] {
  // Read in one order, so that the same files always make the same fields.
  const pictures = [...paths].filter(path => PICTURE.test(path) && !NONE.test(path)).sort(), key = pictures.join("\u0000");
  if (latest?.key !== key) latest = {key, read: formatsOf(pictures)};
  return latest.read;
}
function formatsOf(pictures: readonly string[]): Read[][] {
  // Pictures that were saved in two formats (A01_DAPI.tif, A01_DAPI.jpg) are read format by format.
  const formats = new Map<string, string[]>(), stems = new Set<string>();let twice = false;
  for (const path of pictures) {
    const {folders, stem, ending} = splitPath(path), whole = [...folders, stem].join("/"), own = formats.get(ending.toLowerCase());
    twice ||= stems.has(whole);stems.add(whole);
    if (own) own.push(path);else formats.set(ending.toLowerCase(), [path]);
  }
  return (twice ? [...formats.values()] : [pictures]).map(read);
}
/** What the plan leaves of the folders and the name of every picture, without its colour, its height and its time, which are neither
 * groups nor runs (experiment-reading.ts), and what these are. */
export interface Rest {names: readonly string[]; taken: string}
export const restOf = (paths: Iterable<string>) => new Map(readings(paths).flat().flatMap(({path, rest, colour, z, t}): Array<[string, Rest]> => rest ? [[path, {names: rest, taken: [colour, z === null ? null : `z${z}`, t === null ? null : `t${t}`].filter(Boolean).join(" ")}]] : []));

/** The fields of some files that lie in several of them. `paths`: the chosen files, each with the folders above it. */
export function planOf(paths: readonly string[]): ImportPlan {
  const at = new Map<string, number[]>();
  paths.forEach((path, index) => {const own = at.get(path);if (own) own.push(index);else at.set(path, [index]);});
  // The plan lists the files as they were chosen.
  const asChosen = (a: string, b: string) => at.get(a)![0] - at.get(b)![0], fields: NonNullable<ImportPlan["fields"]> = [];
  for (const own of readings(at.keys())) {
    const groups = new Map<string, Read[]>();
    for (const file of own) {const group = groups.get(file.key);if (group) group.push(file);else groups.set(file.key, [file]);}
    for (const all of groups.values()) for (const group of alike(all)) {
      // Two files that say the same colour, height and time are not of one field, and which one is stays open.
      const files = group.filter(({overlay}) => !overlay), twins = new Set(files.map(({token, z, t}) => [token, z, t].join("\u0000"))).size < files.length, times = files.length < 2 || twins ? 0 : rounds(group.map(({path}) => at.get(path)!));
      // A file alone keeps the colour and the stain that its name says; the server calls it by its name. Not a letter that counts
      // (C1), which tells little of one image, nor one colour of a picture that is called merged.
      if (!times) for (const {path, colour, stain, sure, merged} of files) if (colour !== null && !merged && !(sure ? /^c\d+$/i : /^[cw]\d+$/i).test(colour.normalize("NFKC"))) for (const {} of at.get(path)!) fields.push({files: [{path, colour, ...(stain === null ? {} : {stain})}]});
      const field = {
        // The end of a long name tells more; half a character at its cut is taken away.
        name: group[0].name.slice(-300).replace(/^[\udc00-\udfff]/, "") || null,
        files: files.sort((a, b) => asChosen(a.path, b.path)).map(({path, colour, stain, z, t}) => ({path, ...(colour === null ? {} : {colour}), ...(stain === null ? {} : {stain}), ...(z === null ? {} : {z}), ...(t === null ? {} : {t})})),
        ...(group.length > files.length ? {overlays: group.flatMap(({path, overlay}) => overlay ? [path] : []).sort(asChosen)} : {}),
        ...(new Set(files.map(({token}) => token)).size > 1 && files.some(({sure}) => !sure) ? {sure: false} : {}),
      };
      for (let time = 0; time < times; time++) fields.push(field);
    }
  }
  forgetNames();
  return {fields: fields.sort((a, b) => asChosen(a.files[0].path, b.files[0].path))};
}
/** The files of a place in groups that all count heights, or times, or none does: a projection lies beside its planes and is
 * none of them. The pictures that lay colours over each other go with the largest group. */
function alike(files: readonly Read[]): Read[][] {
  const groups = new Map<string, Read[]>();
  for (const file of files) if (!file.overlay) {const way = `${file.z === null} ${file.t === null}`, own = groups.get(way);if (own) own.push(file);else groups.set(way, [file]);}
  const [first = [], ...others] = [...groups.values()].sort((a, b) => b.length - a.length);
  return [[...first, ...files.filter(({overlay}) => overlay)], ...others];
}
/** How often a field is there when its paths come several times, as from two folders of one name: once for each of these,
 * as long as every path comes as often and the files of one folder come before those of the next. Else nothing says which
 * files belong together. */
function rounds(places: ReadonlyArray<readonly number[]>): number {
  const count = places[0].length;
  let last = -1;
  for (let round = 0; round < count; round++) {
    let first = Infinity, end = -1;
    for (const own of places) {if (own.length !== count) return 0;first = Math.min(first, own[round]);end = Math.max(end, own[round]);}
    if (first < last) return 0;
    last = end;
  }
  return count;
}
