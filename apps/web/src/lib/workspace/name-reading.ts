/**
 * Which part of the names is the colour, and so which files are the colours of one field.
 *
 * The names chosen together are compared (name-parts.ts). Files whose names are the same but for one part are the
 * colours of one field when that part looks like a colour: a dye or a filter, a word that stands in a dye's place, a
 * number counted by a channel marker. Parts that change together count as one. Nothing else joins files: a number
 * alone, a condition, a position, a plane or a time never does, and where the names do not decide it every file stays a
 * field of its own. What the researcher showed in the list (`Decision`) goes before all of this.
 *
 * Two conditions hold beside the names (`settle`):
 *  - Only files that hold one colour each are put together. A file with several (OME-TIFF, CZI, ND2, a coloured picture)
 *    is a field of its own, whatever its name says.
 *  - A letter and a number (C1, w1) may be a control or a well as well as a channel. They join files only when the others
 *    of the set make it plain: the same partners in every field, one colour in each file, the same width and height.
 */
import {ACQUISITION, CHANNEL_MARKER, COUNTED, OTHER_MARKER, UNIT, isControl, isProcessing, isWavelength, stainOf, wordKind, type ChannelRole} from "./channel-words";
import {layouts, partTokens, parts, span, tokens, type Layout, type Part, type Token} from "./name-parts";

/** The colour of one file and the field it belongs to. */
export interface Placement {
  /** The field: its folders, and the rest of the file name once the colour is taken out. */
  key: string;
  token: string;
  /** The text of the name that says the colour, when the token differs from it. */
  label?: string;
  stain: string | null; role: ChannelRole | null;
  evidence: "filename" | "folder" | "user";
  /** A picture of several colours of the field together: it belongs to the field and is not one of its channels. */
  composite?: true;
}
type Channel = Omit<Placement, "key">;
type Range = [start: number, end: number];

const EXTENSION = /\.(?:ome\.tiff?|tiff?|bmp|png|jpe?g|czi|nd2|lif|lsm|oib|oif|oir|vsi|ims|stk)$/i;
export function splitPath(path: string): {folders: string[]; stem: string} {
  const pieces = path.replaceAll("\\", "/").split("/").filter(Boolean), name = pieces.pop() ?? "";
  return {folders: pieces, stem: name.replace(EXTENSION, "")};
}
/** A name as a key: its separators written one way, without the brackets that the colour taken out left empty. */
const tidy = (text: string) => text.split(/[-_ .]+/).filter(Boolean).join("-").replace(/-+([)\]}])/g, "$1").replace(/([([{])-+/g, "$1").replace(/\(\)|\[\]|\{\}/g, "").replace(/^-+|-+$/g, "");

function digest(text: string): string {
  let value = 0x811c9dc5;
  for (const char of text) value = Math.imul(value ^ char.codePointAt(0)!, 0x01000193) >>> 0;
  return value.toString(36);
}
const INDEX = /^(?:c|ch|chan|channel|chs|w|wv|wave|wavelength|lambda|\u03bb)[ _-]?\d+$/i;
/** The channel that a text of a name says. Its identifier takes letters, digits, `_` and `-`; a text that loses something
 * on the way keeps a mark of it, and the text itself is what is shown. */
export function channelOf(text: string, evidence: Placement["evidence"]): Channel {
  const plain = text.normalize("NFKC").trim().toLowerCase();
  if (INDEX.test(plain)) return {token: plain.replace(/[ _-]/, ""), stain: null, role: null, evidence};
  const kept = plain.replace(/[^a-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 48);
  const token = /[^\u0020-\u007e]/.test(plain) || !kept || plain.length > 48 ? [kept || "ch", digest(plain)].join("-") : kept;
  const known = stainOf(text) ?? stainOf(token);
  return known ? {token, stain: known.stain, role: known.role, evidence} : {token, ...(text === token ? {} : {label: text.trim().slice(0, 120)}), stain: null, role: null, evidence};
}
const UNNAMED: Channel = {token: "c1", stain: null, role: null, evidence: "user"};

/** Two ways of writing that say more than a comparison can, the only ones that are written out here. Yokogawa CellVoyager
 * ends in T(time)F(field)L(timeline)A(action)Z(plane)C(channel), and the action differs between the channels of one
 * field. Exports of an Opera Phenix (idr0112) are numbers only: row and column, field, then plane, time and channel of
 * three digits each. */
const CELLVOYAGER = /(T\d+F\d+L\d+)(A\d+)Z\d+C\d+$/i, OPERA = /^\d{6}-\d+-\d{6}(\d{3})$/;

/** How surely the number at `at` counts channels. 3: its own name makes it plain (`ch1`, `z1c1`, `A01_s1_w1`). Below that
 * the other names of the set have to: 2 in a form that software writes (`C1-` of Fiji, `t0001_c0001`), 1 where a letter
 * stands alone (`A01_c1`). 0: it counts something else. */
type Sure = 0 | 1 | 2 | 3;
export function channelIndex(name: readonly Token[], at: number): Sure {
  const number = name[at], glued = name[at - 1]?.kind !== "between", word = glued ? name[at - 1] : name[at - 2];
  if (number?.kind !== "number" || word?.kind !== "word") return 0;
  // MetaMorph writes the laser line on to the count (w1405, w2488).
  if (/^[1-9]\d{3}$/.test(number.text) && isWavelength(number.text.slice(1)) && /^w$/i.test(word.text)) return 3;
  if (number.text.length > 4 || Number(number.text) > 99 && !isWavelength(number.text)) return 0;
  const marker = word.text.toLowerCase(), counts = (index: number, what: RegExp) => name[index]?.kind === "number" && name[index - 1]?.kind === "word" && what.test(name[index - 1].text);
  // Cellomics and CellInsight names end in well, field and channel: A01f00d0.
  if (/^[do]$/.test(marker) && glued && at === name.length - 1 && counts(at - 2, /^f$/i) && counts(at - 4, /^[a-p]$/i)) return 3;
  if (!CHANNEL_MARKER.test(marker)) return 0;
  if (marker.length > 1) return 3;
  if (!glued) return 0;
  const before = name[at - 2]?.kind === "between" ? at - 3 : at - 2, after = name[at + 1]?.kind === "between" ? at + 2 : at + 1;
  const axis = (index: number) => counts(index, ACQUISITION);
  if (marker === "w") {
    // Before the count of a field or a time the letter is a well (W1F001T0001Z01C1).
    if (number.text.length > 2 || after === at + 1 && axis(after + 1)) return 0;
    // ImageXpress: an identifier follows, or the well stands in front already (A01_s1_w1).
    const site = counts(before, /^s$/i), well = site && counts(name[before - 2]?.kind === "between" ? before - 3 : before - 2, /^[a-p]$/i);
    if (name[after]?.kind === "id" || well) return 3;
    return site || after === at + 1 && (name[after]?.text.length ?? 0) > 1 ? 2 : 1;
  }
  // r02c03 is a well (row and column); of two such marks with something between them, the last counts channels.
  if (before === at - 2 && counts(before, /^r$/i)) return 0;
  for (let next = after + 2; next < name.length; next++) if (counts(next, /^c$/i)) return 0;
  // Written on to the count of a plane or a position (z1c1), or in a row of counts as only software writes them
  // (F0001_T0001_Z0001_C01).
  if (before === at - 2 && axis(before) || after === at + 1 && axis(after + 1)) return 3;
  const axes = name.flatMap((_, index) => index !== at && axis(index) ? [index] : []);
  if (axes.length > 1 && (/^0+$/.test(number.text) || [at, ...axes].some(index => /^0\d\d/.test(name[index].text)))) return 3;
  // Fiji names the channels it splits C1-, C2-…, also of a projection (MAX_C1-).
  if (name[at + 1]?.text === "-" && (at === 1 || at === 3 && name[1].kind === "between" && isProcessing(name[0].text))) return 2;
  return axis(before) || axis(after + 1) ? 2 : 1;
}

/** What a stretch of a name looks like. `line` is a laser line or the number of a dye, `setting` an exposure; `place` tells
 * fields apart (a well, a site, a plane, a time, an amount), and so may a `number` alone; `other` is a word of processing. */
type Look = "dye" | "protein" | "light" | "structure" | "colour" | "composite" | "line" | "index" | "word" | "control" | "setting" | "place" | "number" | "other" | "none";
const says = (...looks: Look[]): ReadonlySet<Look> => new Set(looks);
const NAMED = says("dye", "protein", "light", "line"), PLAIN = says("structure", "colour"), MARKS = says("dye", "protein", "light", "line", "structure", "colour", "index", "composite");
/** Which look names a colour best. */
const NAMING: Look[] = ["dye", "protein", "light", "word", "structure", "colour", "line", "composite", "index", "place", "setting", "number", "other", "control", "none"];
interface Value {text: string; look: Look;
  /** How surely an `index` counts channels. */
  sure: Sure;
  /** Written in several pieces that stand apart like the parts around it (KO_GFP beside DAPI): perhaps not one name. */
  loose: boolean}
const NONE: Value = {text: "", look: "none", sure: 0, loose: false};

/** Whether a word like 「only」 follows a stain: then the sample was stained with nothing else (DAPI only, GFP only). */
const stainedOnly = (name: readonly Token[], at: number) => {const next = name[at + 1]?.kind === "between" ? name[at + 2] : name[at + 1];return next?.kind === "word" && /^(?:only|alone)$/i.test(next.text);};
/** What a number with a unit says: a wavelength, an exposure, or an amount or a time that tells fields apart. */
const amount = (number: string, unit: string): Look => unit === "nm" && /^[3-8]\d\d$/.test(number) ? "line" : /^(?:ms|msec)$/i.test(unit) ? "setting" : "place";
/** Reads one stretch: its text, its tokens and the marker before its number, in the name they belong to. */
function valueOf(text: string, own: readonly Token[], marker: Token | null, name: readonly Token[]): Value {
  const pieces = own.filter(token => token.kind !== "between" && token.kind !== "id");
  if (!pieces.length) return NONE;
  const value = (look: Look, loose = false): Value => ({text, look, sure: 0, loose}), at = (token: Token) => name.findIndex(other => other.end >= token.end);
  const last = pieces.at(-1)!, first = marker ?? pieces[0], after = name[at(last) + 1];
  if (last.kind === "number" && pieces.length + (marker ? 1 : 0) < 3) {
    const sure = first === last ? 0 : channelIndex(name, at(last));
    if (sure) return {text: marker ? marker.text + text : text, look: "index", sure, loose: false};
    if (first.kind === "word" && first !== last && (OTHER_MARKER.test(first.text) || COUNTED.test(first.text) || first.text.length === 1)) return value("place");
    // Filters are given by their excitation and emission (ex488em525).
    if (first !== last && /^(?:ex|exc|em|emi|bp|lp)$/i.test(first.text)) return {...value(isWavelength(last.text) ? "line" : "setting"), text: marker ? marker.text + text : text};
    if (after && after.kind !== "between" && after.kind !== "number") return value(amount(last.text, after.text));
  }
  if (pieces.length === 2 && pieces[0].kind === "number" && UNIT.test(last.text)) return value(amount(pieces[0].text, last.text));
  if (pieces.some(token => token.says === "composite")) return value("composite");
  const words = pieces.filter(token => token.kind === "word"), numbers = pieces.filter(token => token.kind === "number");
  const around = [name[at(pieces[0]) - 1], after].filter(token => token?.kind === "between").map(token => token.text);
  const loose = own.some((token, index) => token.kind === "between" && index > 0 && index < own.length - 1 && !(own[index - 1].says && own[index + 1].says) && (!around.length || around.includes(token.text)));
  const kind = (["dye", "protein", "light"] as const).find(says => pieces.some(token => token.says === says));
  if (words.some(token => isControl(token.text)) || kind && stainedOnly(name, at(last))) return value("control");
  if (kind) return value(kind, loose && words.length > 0);
  if (numbers.length === 1 && isWavelength(numbers[0].text) && marker?.text.length !== 1) return value("line", loose);
  if (pieces.every(token => token.says)) return value(pieces.some(token => token.says === "structure") ? "structure" : "colour");
  if (numbers.length === pieces.length) return value("number");
  return words.length && words.every(token => isProcessing(token.text)) ? value("other") : value("word", loose);
}

interface Source {path: string; folders: string[]; stem: string; name: Token[]}
/** A part of the names of a family of files, with what each file has there. `level` 0 is the file name, 1 its folder. */
interface Stretch {level: number; values: Value[]; cuts: Array<Range | null>;
  /** The same with the marker of a number, whatever it counts (s1, rc2). */
  marked: Array<{text: string; range: Range | null}>}
/** Files whose names are written alike, with the parts in which they differ. */
interface Family {files: number[]; stretches: Stretch[];
  /** For each file, where a `c` in its name counts something else, as other names have another word with a number there:
   * the rows of wells (B02, C02), control and knock-in (c1, ki1). */
  notChannels: Array<ReadonlySet<number>>}

/** The parts in which texts laid over each other differ, with the look and the range of each. */
function stretchesOf(texts: readonly string[], layout: Layout, names: ReadonlyArray<readonly Token[]>, level: number): Stretch[] {
  return parts(texts, layout).map(part => {
    const read = layout.rows.map((row, index) => readPart(texts[layout.names[index]], row, part, names[layout.names[index]]));
    return {level, values: read.map(({value}) => value), cuts: read.map(({cut}) => cut), marked: read.map(({marked}) => marked)};
  });
}
function readPart(text: string, row: ReadonlyArray<Token | null>, part: Part, name: readonly Token[]): {value: Value; cut: Range | null; marked: Stretch["marked"][number]} {
  const at = span(row, part), marker = part.marker === null ? null : row[part.marker];
  if (!at) return {value: NONE, cut: null, marked: {text: "", range: null}};
  const value = valueOf(text.slice(at.start, at.end), partTokens(row, part), marker, name), whole: Range = [marker ? marker.start : at.start, at.end];
  return {value, cut: value.text.length > at.end - at.start ? whole : [at.start, at.end], marked: {text: text.slice(...whole), range: whole}};
}
/** The parts in which the folders of some files differ. Folders written in different ways are compared as whole names. */
function folderStretches(folders: readonly string[], level: number): Stretch[] {
  const texts = [...new Set(folders)], row = new Map(texts.map((text, index) => [text, index]));
  if (texts.length < 2) return [];
  const names = texts.map(tokens), [layout, ...others] = layouts(texts), order = new Map(layout.names.map((name, index) => [name, index]));
  const found: Stretch[] = others.length ? [{level, values: texts.map((text, index) => valueOf(text, names[index], null, names[index])), cuts: texts.map(text => [0, text.length]), marked: texts.map(text => ({text, range: [0, text.length]}))}] : stretchesOf(texts, layout, names, level);
  const at = folders.map(folder => others.length ? row.get(folder)! : order.get(row.get(folder)!)!);
  return found.map(({values, cuts, marked}) => ({level, values: at.map(index => values[index]), cuts: at.map(index => cuts[index]), marked: at.map(index => marked[index])}));
}
function notChannels(layout: Layout): Array<ReadonlySet<number>> {
  const found = layout.rows.map(() => new Set<number>()), width = layout.rows[0]?.length ?? 0;
  for (let column = 0; column + 1 < width; column++) {
    const words = layout.rows.map(row => row[column]?.kind === "word" && row[column + 1]?.kind === "number" ? row[column]!.text : "");
    // Beside the count of a time or a plane (t1, z1) a `c` stays a channel, unless the names are nothing but this.
    if (!words.some(word => word && !CHANNEL_MARKER.test(word) && (!OTHER_MARKER.test(word) || /^[A-P]$/.test(word) || width === 2))) continue;
    words.forEach((word, row) => {if (/^c$/i.test(word)) found[row].add(layout.rows[row][column]!.start);});
  }
  return found;
}
/** The files in families: as deep in folders, and written alike. */
function families(sources: readonly Source[], chosen: readonly number[]): Family[] {
  const depths = new Map<number, number[]>();
  for (const file of chosen) {const depth = sources[file].folders.length, members = depths.get(depth);if (members) members.push(file);else depths.set(depth, [file]);}
  return [...depths].flatMap(([depth, members]) => {
    const stems = members.map(file => sources[file].stem), names = members.map(file => sources[file].name);
    return layouts(stems).map(layout => {
      const files = layout.names.map(index => members[index]);
      const above = Array.from({length: depth}, (_, index) => folderStretches(files.map(file => sources[file].folders.at(-index - 1)!), index + 1)).flat();
      return {files, stretches: [...stretchesOf(stems, layout, names, 0), ...above], notChannels: notChannels(layout)};
    });
  });
}

interface Cut {level: number; range: Range | null}
/** The field of a file once some stretches are taken out of its path, with the other marks that go with them. */
function fieldKey(source: Source, cuts: readonly Cut[], extra: readonly Range[] = []): string {
  const without = (text: string, ranges: readonly Range[]) => {
    let kept = "", at = 0;
    for (const [start, end] of [...ranges].sort((a, b) => a[0] - b[0])) {kept += text.slice(at, Math.max(at, start));at = Math.max(at, end);}
    return kept + text.slice(at);
  };
  const at = (level: number) => cuts.flatMap(({level: own, range}) => own === level && range ? [range] : []);
  const folders = source.folders.map((folder, index) => {const own = at(source.folders.length - index);return own.length ? without(folder, own).replace(/^[-_ .]+|[-_ .]+$/g, "") : folder;});
  // A name that is nothing but an identifier and a colour is that of the field the identifier names.
  const stem = tidy(without(source.stem, [...at(0), ...extra])) || (source.name.find(token => token.kind === "id")?.text ?? "");
  return [...folders, stem].filter(Boolean).join("/");
}
/** What else is taken out of a file name with its colour: the colour written a second time (Cy3 - Cy3), the marker left
 * in front of it (wv UV - DAPI), its unit (405nm), identifiers of its own and the action of a CellVoyager name. */
function alongside({stem, name}: Source, cuts: readonly Cut[], colour: string, shared: ReadonlySet<string>): Range[] {
  const found: Range[] = name.filter(token => token.kind === "id" ? !shared.has(token.text.toLowerCase()) : token.says && token.text.toLowerCase() === colour.toLowerCase()).map(token => [token.start, token.end]);
  const voyager = CELLVOYAGER.exec(stem);
  if (voyager) found.push([voyager.index + voyager[1].length, voyager.index + voyager[1].length + voyager[2].length]);
  for (const {level, range} of cuts) if (!level && range) {
    const own = name.findIndex(token => token.start === range[0]), before = name[own - 1]?.kind === "between" ? name[own - 2] : name[own - 1];
    // The unit written on to a wavelength goes with it (405nm).
    const unit = name.find(token => token.start === range[1]);
    if (unit?.kind === "word" && /^nm$/i.test(unit.text)) found.push([unit.start, unit.end]);
    if (before?.kind === "word" && before.text.length > 1 && CHANNEL_MARKER.test(before.text)) found.push([before.start, before.end]);
  }
  return found;
}

/** Which texts of a stretch are colours, when it can be the colour at all. */
interface Reading {
  /** What the reading rests on; the smallest is tried first, and a folder only after the file names. */
  rank: "dye" | "counted" | "named" | "composite" | "plain" | "letter"; folder: boolean;
  colours: ReadonlyMap<string, Value>;
  /** Texts that are colours only beside another one: words nobody knows, and names written loosely. */
  asked: ReadonlySet<string>}
const RANKS: Array<Reading["rank"]> = ["dye", "counted", "named", "composite", "plain", "letter"];
const order = (reading: Reading) => RANKS.indexOf(reading.rank) + (reading.folder ? RANKS.length : 0);

function readingOf(stretch: Stretch): Reading | null {
  const values = [...new Map(stretch.values.filter(value => value.look !== "none").map(value => [value.text, value])).values()];
  // Beside other numbers a number like 350 or 470 is one of theirs, that of an image or an animal, and no laser line.
  const counts = values.some(value => value.look === "number"), counting = (value: Value) => counts && value.look === "line" && isWavelength(value.text);
  const having = (looks: ReadonlySet<Look>) => values.filter(value => looks.has(value.look) && !counting(value)), as = (look: Look) => values.filter(value => value.look === look);
  const named = having(NAMED), plain = having(PLAIN), composite = as("composite"), counted = as("index"), words = as("control").length ? [] : as("word");
  const reading = (rank: Reading["rank"], ...groups: Value[][]): Reading => {const own = groups.flat();
    return {rank, folder: stretch.level > 0, colours: new Map(own.map(value => [value.text, value])), asked: new Set(own.filter(value => value.look === "word" || value.look === "place" || value.loose).map(value => value.text))};};
  if (counted.length > 1 || counted.length && named.length + composite.length) return reading(counted.every(value => value.sure > 1) ? "counted" : "letter", counted, named, composite);
  if (as("dye").length) {
    // A dye is never a condition: a word that stands in its place is another colour. So is a name like p53, which looks
    // like a position, when no other position stands there.
    const places = as("place"), protein = places.length === 1 && !as("control").length && /^\p{L}[1-9]\d+$/u.test(places[0].text) ? [{...places[0], loose: true}] : [];
    if (named.length + plain.length + words.length + protein.length + composite.length > 1) return reading("dye", named, plain, composite, words, protein);
  }
  if (composite.length && named.length + plain.length + words.length > 1) return reading("composite", named, plain, words, composite);
  // A folder called after a protein may hold a cell line (Histone-eGFP): only bare names are taken for colours there.
  if (named.length > 1 && (!stretch.level || named.every(value => wordKind(value.text)))) return reading("named", named, composite, words.length ? [] : plain);
  if (values.map(value => value.text.toLowerCase()).sort().join("") === "bgr") return reading("plain", values.map(value => ({...value, look: "colour" as const})));
  return named.length + plain.length > 1 && values.length === named.length + plain.length + composite.length ? reading("plain", named, plain, composite) : null;
}

/** A name that counts several channels (c1+2, C1--C2) says none of them: the file holds them all. */
const BOTH = /(?<![\p{L}\d])\(?(?:c|ch|chan|channel|w)\d{1,2}\s*(?:[+&]\s*(?:c|ch|chan|channel|w)?|[-,]+\s*(?:c|ch|chan|channel|w))\d/iu;
/** The most colours a field may have by a letter and a count alone (c1, c2…): more of them count something else, unless
 * several fields have them all. Beside one stain such a count is that of cells or cover slips as well (WT_c1_DAPI);
 * beside several, which are those of the sample, it says which of them the file holds (WT_DAPI_GFP_c1). */
const FEW = 8;
const saysColour = (token: Token) => token.says === "dye" || token.says === "protein" || token.says === "light" || !!stainOf(token.text);
const fewIn = ({name}: Source) => {const stains = new Set(name.filter(saysColour).map(token => token.text.toLowerCase())).size;return !stains ? FEW : stains > 1 ? stains + 1 : 0;};
interface Taken {file: number; key: string; colour: Value; level: number}
/** `unsure`: the fields joined by a letter and a number that may count other things. `cut`: the stretches read as the colour. */
interface Take {placed: Taken[]; whole: number; unsure: ReadonlySet<string>; cut: readonly Stretch[]}

/** Whether numbers can be the order in which the colours of a field were taken: small, and one after the other. */
const ordered = (values: readonly Value[]) => {const own = [...new Set(values.map(value => Number(value.text)))].sort((a, b) => a - b);return own.at(-1)! <= 2 * FEW && own.every((number, index) => !index || number - own[index - 1] <= 2);};
/** The stretches that change together with the colour and only with it, so that they are part of it. */
function followers(sources: readonly Source[], family: Family, chosen: Stretch, reading: Reading, members: readonly number[]): Stretch[] {
  return family.stretches.filter(stretch => {
    if (stretch === chosen) return false;
    const found = new Map<string, {value: Value; files: number}>();
    for (const index of members) {
      const colour = chosen.values[index].text, value = stretch.values[index], known = found.get(colour);
      if (known && known.value.text !== value.text) return false;
      found.set(colour, {value, files: (known?.files ?? 0) + 1});
    }
    const each = [...found.values()], values = each.map(({value}) => value).filter(value => value.look !== "none"), distinct = new Set(each.map(({value}) => value.text)).size;
    if (distinct < 2) return false;
    const own = readingOf(stretch), all = (looks: ReadonlySet<Look>) => values.every(value => looks.has(value.look));
    if (own && values.every(value => own.colours.has(value.text)) || all(MARKS) || all(says("setting"))) return true;
    const repeated = each.filter(({files}) => files > 1).length > 1, each_ = distinct === reading.colours.size && values.length === distinct;
    /** Whether nothing but separators stands between the two in every name, the colour first or last. */
    const beside = (first: Stretch, second: Stretch) => stretch.level === chosen.level && members.every(index => {
      const [a, b] = [first.cuts[index], second.cuts[index]], {stem, folders} = sources[family.files[index]];
      return !a || !b || a[1] <= b[0] && /^[^\p{L}\p{Nd}]*$/u.test((stretch.level ? folders.at(-stretch.level)! : stem).slice(a[1], b[0]));
    });
    // The name of a counted channel stands right behind its number (w1LaminB) or is the name of the folder it fills.
    if (values.every(value => value.look === "word" || MARKS.has(value.look))) return reading.rank === "counted" && (stretch.level ? repeated : each_ && beside(chosen, stretch));
    // A number of its own for each colour, the same in several fields, is the order in which they were taken; folders of
    // colours may be numbered too (1_DAPI, 2_GFP). An order counts from its first: 0107 and 0121 are two animals.
    return all(says("number")) && ordered(values) && each_ && (stretch.level ? beside(stretch, chosen) : repeated);
  });
}
/** The text that names the colours best among the stretches that say it together (w1 and DAPI: DAPI), as long as it tells
 * all of them apart. Stretches of one name are also read as one (ERSyto, ERSytoBleed). */
function naming(sources: readonly Source[], family: Family, cut: readonly Stretch[], members: readonly number[]): {level: number; at: (index: number) => Value} {
  const best = (values: readonly Value[]) => values.reduce((a, b) => NAMING.indexOf(b.look) < NAMING.indexOf(a.look) ? b : a, NONE);
  const together = [...new Set(cut.map(stretch => stretch.level))].map(level => cut.filter(stretch => stretch.level === level)).filter(own => own.length > 1).map(own => ({level: own[0].level, at: (index: number) => {
    const {stem, folders} = sources[family.files[index]], ranges = own.flatMap(stretch => stretch.cuts[index] ? [stretch.cuts[index]!] : []), {level} = own[0];
    return ranges.length ? {...best(own.map(stretch => stretch.values[index])), text: (level ? folders.at(-level)! : stem).slice(Math.min(...ranges.map(([start]) => start)), Math.max(...ranges.map(([, end]) => end)))} : NONE;
  }}));
  const names = [...cut.map(stretch => ({level: stretch.level, at: (index: number) => stretch.values[index]})), ...together].map(source => {
    const said = [...new Map(members.map(index => [cut[0].values[index].text, source.at(index)])).values()];
    const apart = said.every(value => value.look !== "none") && new Set(said.map(value => value.text.toLowerCase())).size === said.length;
    return {source, worth: apart ? said.reduce((sum, value) => sum + NAMING.indexOf(value.look), 0) / said.length : Infinity};
  });
  return names.reduce((a, b) => b.worth < a.worth ? b : a).source;
}
/** Fields of one set: what is left of their names has its words and numbers in the same order. */
const setOf = (key: string) => tokens(key.slice(key.lastIndexOf("/") + 1)).filter(({kind}) => kind !== "between").map(({kind}) => kind === "number" ? "0" : "a").join("");
/** The sets in which a letter and a number (C1, w1) do not count channels for sure: not all of their fields have the same
 * partners. Three controls of 12, 9 and 15 images are no three channels. `here`: the file is among those to be placed; the
 * name of one that is not (it cannot be read, or was taken out) completes its field and asks nothing of the others. */
function uneven(files: ReadonlyArray<{key: string; colour: string; unsure: boolean; here: boolean}>): Set<string> {
  const fields = new Map<string, {colours: Set<string>; present: Set<string>; unsure: boolean}>(), whole = new Map<string, Set<string>>();
  for (const {key, colour, unsure, here} of files) {const field = fields.get(key) ?? {colours: new Set<string>(), present: new Set<string>(), unsure: false};field.colours.add(colour);if (here) field.present.add(colour);field.unsure ||= unsure;fields.set(key, field);}
  const counted = [...fields].flatMap(([key, {colours, present, unsure}]) => unsure && present.size ? [{set: setOf(key), colours, present}] : []);
  for (const {set, present} of counted) whole.set(set, new Set([...whole.get(set) ?? [], ...present]));
  return new Set(counted.flatMap(({set, colours}) => [...whole.get(set)!].every(colour => colours.has(colour)) ? [] : [set]));
}
/** Takes one stretch as the colour and returns the files it places; null when no two files become colours of one field.
 * `told`: a picture of several channels says already that the names count channels (c1-2 beside c1 and c2). `here`: the
 * first so many files are those to be placed. */
function take(sources: readonly Source[], family: Family, chosen: Stretch, reading: Reading, open: ReadonlySet<number>, shared: ReadonlySet<string>, told: boolean, here: number): Take | null {
  const members = [...family.files.keys()].filter(index => {
    const value = chosen.values[index], file = family.files[index];
    if (!open.has(file) || !reading.colours.has(value.text)) return false;
    if (value.look === "index" && !chosen.level && (family.notChannels[index].has(chosen.cuts[index]![0]) || BOTH.test(sources[file].stem))) return false;
    return reading.rank !== "letter" || fewIn(sources[file]) > 0;
  });
  if (members.length < 2) return null;
  const cut = [chosen, ...followers(sources, family, chosen, reading, members)], name = naming(sources, family, cut, members);
  let placed = members.map(index => {
    const file = family.files[index], own = chosen.values[index], colour = own.look === "composite" ? own : name.at(index), cuts = cut.map(stretch => ({level: stretch.level, range: stretch.cuts[index]}));
    return {file, own, colour, level: name.level, key: fieldKey(sources[file], cuts, alongside(sources[file], cuts, colour.text, shared))};
  });
  const fields = () => {const found = new Map<string, Set<string>>();for (const {key, own} of placed) found.set(key, (found.get(key) ?? new Set()).add(own.text));return [...found.values()];};
  // A word counts once it stands beside a known colour in a field, one written loosely once it does so in two.
  const beside = new Map<string, number>();
  for (const colours of fields()) for (const text of colours) {
    if (reading.asked.has(text) && [...colours].some(other => other !== text && (reading.rank === "composite" || !reading.asked.has(other)))) beside.set(text, (beside.get(text) ?? 0) + 1);
  }
  placed = placed.filter(({own}) => !reading.asked.has(own.text) || (beside.get(own.text) ?? 0) >= (own.loose ? 2 : 1));
  const letter = (value: Value) => !told && value.look === "index" && value.sure < 3;
  const apart = uneven(placed.map(({file, key, own}) => ({key, colour: own.text.toLowerCase(), unsure: letter(own), here: file < here})));
  if (apart.size) placed = placed.filter(({key, own}) => !letter(own) || !apart.has(setOf(key)));
  const found = fields(), colours = new Set(placed.map(({own}) => own.text)).size, several = found.filter(own => own.size > 1).length, whole = placed.length / (found.length * colours);
  const few = Math.min(...placed.map(({file}) => fewIn(sources[file]))), count = ({text}: Value) => {const digits = /\d+$/.exec(text)?.[0] ?? "";return isWavelength(digits) ? 0 : Number(digits);};
  const many = colours > few && (few < FEW || several < 2 || whole < 0.7) || several < 2 && placed.some(({own}) => own.look === "index" && count(own) > FEW);
  return !several || reading.rank === "letter" && many ? null : {placed, whole, unsure: new Set(placed.flatMap(({key, own}) => letter(own) ? [key] : [])), cut};
}

/** The mark that a name carries by itself: the one dye, protein or light it names, else its channel number. `varies` are
 * the tokens in which the names around it differ. */
function markOf({name, stem}: Source, varies: ReadonlySet<number>, notChannel: ReadonlySet<number>): {text: string; from: Token[]; sure: Sure} | null {
  if (BOTH.test(stem) || name.some((token, index) => saysColour(token) && stainedOnly(name, index))) return null;
  // Alone, a short word written on to a number (1bf) is not surely a kind of light.
  const named = name.filter((token, index) => saysColour(token) && !(token.says === "light" && token.text.length < 4 && name[index - 1]?.kind === "number")), texts = new Set(named.map(token => token.text.toLowerCase()));
  const counted = name.flatMap((number, index) => {const sure = channelIndex(name, index), marker = name[index - 1]?.kind === "between" ? name[index - 2] : name[index - 1];return sure && !notChannel.has(marker.start) ? [{number, marker, sure}] : [];});
  if (texts.size === 1) return {text: named[0].text, from: [...named, ...counted.flatMap(({number, marker}) => varies.has(number.start) ? [] : [marker, number])], sure: 0};
  const most = Math.max(...counted.map(({sure}) => sure)), surest = counted.filter(({sure}) => sure === most);
  // Several stains in a name are those of the sample; then the count says which of them the file holds.
  if (surest.length !== 1) return null;
  const [{number, marker, sure}] = surest;
  return {text: stem.slice(marker.start, number.end), from: [marker, number], sure};
}

const LISTED = /(?<![\p{L}\d])\(?(c|ch|chan|channel|w)(\d{1,2})((?:\s*[+&,-]+\s*(?:c|ch|chan|channel|w)?\d{1,2})+)\)?(?![\p{L}\d])/iu;
/** The channels that a name lists together (c1-4, c1+c5, DAPI-GFP), as the names of the pictures of each alone. */
function listed({stem, name}: Source): string[] | null {
  const counted = LISTED.exec(stem);
  if (counted) {
    const [whole, marker, first, rest] = counted, others = rest.match(/\d+/g)!, from = Number(first), to = Number(others[0]);
    const range = others.length === 1 && rest.trim().startsWith("-"), numbers = !range ? [first, ...others] : to > from && to - from < 16 ? Array.from({length: to - from + 1}, (_, index) => String(from + index).padStart(first.length, "0")) : [];
    if (numbers.length > 1) return numbers.map(number => stem.replace(whole, `${marker}${number}`));
  }
  const marks = name.flatMap((token, index) => token.says && token.says !== "composite" ? [index] : []);
  for (let at = 0; at + 1 < marks.length; at++) {
    let end = at;
    while (end + 1 < marks.length && marks[end + 1] === marks[end] + 2 && name[marks[end] + 1].kind === "between") end++;
    if (end > at) return marks.slice(at, end + 1).map(index => stem.slice(0, name[marks[at]].start) + name[index].text + stem.slice(name[marks[end]].end));
  }
  return null;
}
/** The pictures of several colours together among some files, each with a file that shows one of its colours alone. */
function pictures(sources: readonly Source[]): Map<number, number> {
  const plain = (source: Source, stem = source.stem) => [...source.folders, tidy(stem).toLowerCase()].join("/"), named = new Map(sources.map((source, file) => [plain(source), file]));
  return new Map(sources.flatMap((source, file): Array<[number, number]> => {
    const single = listed(source)?.map(stem => named.get(plain(source, stem)));
    return single?.every(own => own !== undefined && own !== file) ? [[file, single[0]!]] : [];
  }));
}

const sourcesOf = (paths: readonly string[]): Source[] => paths.map(path => {const {folders, stem} = splitPath(path);return {path, folders, stem, name: tokens(stem)};});

/** The identifiers that several names hold: each is that of a field, while one of its own says nothing. */
function identifiers(sources: readonly Source[]): Set<string> {
  const seen = new Set<string>(), shared = new Set<string>();
  for (const {name} of sources) for (const token of name) if (token.kind === "id") {const id = token.text.toLowerCase();(seen.has(id) ? shared : seen).add(id);}
  return shared;
}

/** What the header of a file says, by its path. A file that is not read yet is left out. */
export interface FileFacts {
  /** How many colours the file holds; null when its header does not tell. */
  colours?: number | null;
  /** Its width and height in pixels. */
  size?: readonly [width: number, height: number] | null;
}
/** Reads the names chosen together: the field and the colour of every file. `absent`: names of the same choice that are not
 * to be placed (a file that cannot be read, a copy); they are compared as well, so one broken file changes nothing. */
export function readNames(paths: readonly string[], decisions: readonly Decision[] = [], facts: ReadonlyMap<string, FileFacts> = new Map(), absent: readonly string[] = []): Map<string, Placement> {
  const own = new Set(paths), {places, unsure} = read([...paths, ...absent.filter(path => !own.has(path))], paths.length);
  const result = new Map(paths.map(path => [path, {...places.get(path)!}]));
  settle(result, unsure, facts);
  if (decisions.length) apply(paths, decisions, result, facts);
  return withNames(result);
}
const several = (facts: ReadonlyMap<string, FileFacts>, path: string) => (facts.get(path)?.colours ?? 1) > 1;
/** Takes apart what the files themselves speak against. Only files that hold one colour each are put together: a file with
 * several is a field of its own. And a set joined by a letter alone (C1, w1) stays joined only when each of its files
 * holds one colour and the files of a field have one width and height. */
function settle(result: Map<string, Placement>, unsure: ReadonlyArray<readonly string[]>, facts: ReadonlyMap<string, FileFacts>) {
  if (!facts.size) return;
  for (const all of unsure) {
    const set = all.filter(path => result.has(path)), sizes = new Map<string, Map<string, Set<string>>>();
    for (const path of set) {
      const {key, token} = result.get(path)!, size = facts.get(path)?.size, field = sizes.get(key) ?? new Map<string, Set<string>>();
      field.set(token, (field.get(token) ?? new Set()).add(size ? size.join("x") : ""));sizes.set(key, field);
    }
    // Of two files for one colour one may be a stranger: the colours of a field need a size that each of them has.
    const fits = [...sizes.values()].every(field => {
      const known = [...field.values()].filter(own => !own.has(""));
      return !known.length || [...known[0]].some(size => known.every(own => own.has(size)));
    });
    const plain = fits && set.every(path => {const colours = facts.get(path)?.colours;return colours === undefined || colours === 1;});
    if (!plain) for (const path of set) result.set(path, unread(path));
  }
  for (const [path, {composite}] of result) if (!composite && several(facts, path)) result.set(path, unread(path));
}
/** Keeps the last answers for the same names: a list is read again at every change of a row. */
function remembered<T>(answer: (names: readonly string[], here: number) => T): (names: readonly string[], here?: number) => T {
  const kept = new Map<string, T>();
  return (names, here = names.length) => {
    const key = [here, ...names].join("\u0000"), found = kept.has(key) ? kept.get(key)! : answer(names, here);
    kept.delete(key);kept.set(key, found);
    if (kept.size > 4) kept.delete(kept.keys().next().value!);
    return found;
  };
}
/** Names a field that keeps no text of its own (DAPI.tif, GFP.tif) after its colours. */
export function withNames(places: Map<string, Placement>): Map<string, Placement> {
  const nameless = [...places.values()].filter(({key}) => !key), key = nameless.map(({stain, label, token}) => stain ?? label ?? token).slice(0, 4).join("-");
  for (const place of nameless) place.key = key;
  return places;
}
/** A file as an image of its own, whatever its name says. */
export function unread(path: string): Placement {const {folders, stem} = splitPath(path);return {key: [...folders, stem].join("/"), ...UNNAMED};}
/** The reading of the names alone. `unsure`: the sets of files joined by a letter and a number that may count other things;
 * one file that speaks against it takes its whole set apart (`settle`). */
const read = remembered((paths, here): {places: ReadonlyMap<string, Placement>; unsure: string[][]} => {
  const sources = sourcesOf(paths), unsure: string[][] = [];
  const result = new Map<string, Placement>(), open = new Set(sources.keys()), place = (file: number, key: string, channel: Channel) => {result.set(sources[file].path, {key, ...channel});open.delete(file);};
  const shared = identifiers(sources), ids = sources.map(({name}) => name.filter(token => token.kind === "id").map(token => token.text.toLowerCase()));
  // A picture of several colours is known by the pictures of each of them (c1-4 beside c1, c2, c3 and c4). Alone, a range
  // at the end of a name is an image of its own, not the first of its channels.
  const composites = pictures(sources), told = [...composites.keys()].some(file => LISTED.test(sources[file].stem));
  for (const file of composites.keys()) open.delete(file);
  for (const file of [...open]) {
    const {stem, folders} = sources[file], range = /^(.*[_ .-](?:c|ch|channel)(\d+)-)(?:c|ch|channel)?(\d+)$/i.exec(stem), more = range ? Number(range[3]) - Number(range[2]) : 0;
    if (range && more > 0 && more < 16 && !sources.some((other, index) => index !== file && other.stem.startsWith(range[1]))) place(file, [...folders, stem].join("/"), channelOf("image", "user"));
  }
  const numbered = [...open].flatMap(file => {const {stem} = sources[file], match = OPERA.exec(stem);return match ? [{file, key: fieldKey(sources[file], [{level: 0, range: [stem.length - 3, stem.length]}]), channel: match[1]}] : [];});
  if (new Set(numbered.map(({channel}) => channel)).size > 1) for (const {file, key, channel} of numbered) place(file, key, channelOf(channel, "filename"));

  const varies = new Map<number, Set<number>>(), notChannel = new Map<number, ReadonlySet<number>>();
  for (const family of families(sources, [...open])) {
    const readings = family.stretches.flatMap(stretch => {const reading = readingOf(stretch);return reading ? [{stretch, reading}] : [];}).sort((a, b) => order(a.reading) - order(b.reading));
    for (let more = true; more;) {
      // The surest evidence goes first, and of equal evidence the reading that gives the most complete fields.
      const taken = readings.flatMap(({stretch, reading}) => {const own = take(sources, family, stretch, reading, open, shared, told, here);return own ? [{...own, stretch, order: order(reading)}] : [];});
      // Where two letters could each count the channels of a file (C1_w1, C1_w2, C2_w1, C2_w2) neither does so for sure.
      const lettered = taken.filter(({unsure: own}) => own.size).map(own => ({...own, files: new Set(own.placed.map(({file}) => file))}));
      const torn = new Set(lettered.flatMap(a => lettered.some(b => !a.cut.includes(b.stretch) && a.placed.some(({file}) => b.files.has(file))) ? [a.stretch] : []));
      const found = taken.filter(({stretch}) => !torn.has(stretch)).reduce<(typeof taken)[number] | null>((a, b) => !a || b.order < a.order || b.order === a.order && b.whole > a.whole ? b : a, null);
      for (const {file, key, colour, level} of found?.placed ?? []) place(file, key, {...channelOf(colour.text, level ? "folder" : "filename"), ...(colour.look === "composite" ? {composite: true as const} : {})});
      const sets = new Map<string, string[]>();
      for (const {file, key} of found?.placed ?? []) if (found!.unsure.has(key)) {const set = setOf(key), own = sets.get(set);if (own) own.push(sources[file].path);else sets.set(set, [sources[file].path]);}
      unsure.push(...sets.values());
      more = !!found;
    }
    family.files.forEach((file, index) => {
      notChannel.set(file, family.notChannels[index]);
      varies.set(file, new Set(family.stretches.flatMap(({level, cuts}) => {const cut = level ? null : cuts[index];return cut ? sources[file].name.filter(token => token.start >= cut[0] && token.end <= cut[1]).map(token => token.start) : [];})));
    });
  }

  // The others are read by the mark each carries by itself: where it stands in the name does not matter.
  const rest = (source: Source, mark: {text: string; from: Token[]}, ids = shared) => {const cuts = mark.from.map((token): Cut => ({level: 0, range: [token.start, token.end]}));return fieldKey(source, cuts, alongside(source, cuts, mark.text, ids));};
  const marked = [...open].flatMap(file => {const mark = markOf(sources[file], varies.get(file)!, notChannel.get(file)!);return mark ? [{file, mark, key: rest(sources[file], mark)}] : [];});
  const counts = new Map<string, Set<string>>(), used = new Set([...result.values()].map(({key}) => key));
  for (const {key, mark} of marked) counts.set(key, (counts.get(key) ?? new Set()).add(mark.text.toLowerCase()));
  // What a letter and a number did not join above they do not join here: they only name the channel of a field of one image.
  const lone = ({key, mark}: (typeof marked)[number]) => !!key && !used.has(key) && counts.get(key)!.size === 1 && mark.sure < 3;
  const refused = new Set(marked.flatMap(own => own.mark.sure && own.mark.sure < 3 && !lone(own) ? [setOf(own.key)] : []));
  for (const own of marked) if (!own.mark.sure || (own.mark.sure === 3 ? counts.get(own.key)!.size <= FEW : !refused.has(setOf(own.key)))) place(own.file, own.key, channelOf(own.mark.text, "filename"));
  const alone = new Set<number>(), inFolder = [...open].flatMap(file => {
    const {folders, stem} = sources[file], folder = folders.at(-1) ?? "", counted = INDEX.test(folder);
    return counted || NAMED.has(wordKind(folder) as Look) || stainOf(folder) ? [{file, folder, letter: counted && /^[a-z]\d/i.test(folder), key: [...folders.slice(0, -1), tidy(stem)].filter(Boolean).join("/")}] : [];
  }), folders = new Map<string, Set<string>>();
  for (const {key, folder} of inFolder) folders.set(key, (folders.get(key) ?? new Set()).add(folder));
  const apart = inFolder.some(({key, letter}) => letter && folders.get(key)!.size > 1);
  for (const {file, folder, key, letter} of inFolder) if (!letter || !apart) place(file, key, channelOf(folder, "folder"));
  for (const file of [...open]) {place(file, [...sources[file].folders, sources[file].stem].join("/"), UNNAMED);alone.add(file);}
  for (const [file, single] of composites) place(file, result.get(sources[single].path)!.key, {...channelOf(sources[file].stem, "filename"), composite: true});

  const fields = new Map<string, number[]>();
  sources.forEach(({path}, file) => {const {key} = result.get(path)!;fields.set(key, [...(fields.get(key) ?? []), file]);});
  for (const files of fields.values()) {
    const own = files.map(file => result.get(sources[file].path)!), colours = new Set(own.filter(value => !value.composite).map(value => value.token));
    if (!colours.size) for (const value of own) delete value.composite;
    for (const file of files) {
      const source = sources[file], value = result.get(source.path)!;
      // Files that only their identifiers tell apart are fields of their own, unless they hold the colours of one.
      if (files.length > 1 && colours.size === 1 && ids[file].length && !alone.has(file) && own.every(other => !other.composite)) {const mark = markOf(source, new Set(), new Set());if (mark) value.key = rest(source, mark, new Set(ids[file]));}
      // A file without a colour (A01.tif) is not a colour of the field that has its name (A01_DAPI, A01_GFP).
      if (alone.has(file) && files.some(other => !alone.has(other))) value.key = source.path.replaceAll("\\", "/");
    }
  }
  return {places: result, unsure};
});

/**
 * What the researcher showed with some files of the list: they are the colours of one field (`join`), or they are not
 * (`split`). The parts in which these names differ hold for the other files as well, also for those chosen later.
 */
export interface Decision {
  kind: "join" | "split";
  names: string[];
  /** Other files of the same field were left out: only the colours shown are colours. */
  strict?: true;
  /** The names give no rule for other files. */
  only?: true;
}
interface Rule {family: Family; members: number[]; cut: Stretch[]; /** The parts that do not change among the names shown. */ rest: Stretch[]; key: (index: number) => string}

/** The parts in which the names shown differ, among all names compared; null when these names cannot be compared. */
function ruleOf(sources: readonly Source[], all: readonly Family[], names: readonly string[], shared: ReadonlySet<string>): Rule | null {
  const wanted = new Set(names), family = all.find(({files}) => files.filter(file => wanted.has(sources[file].path)).length === wanted.size);
  if (!family) return null;
  const members = [...family.files.keys()].filter(index => wanted.has(sources[family.files[index]].path)), texts = (stretch: Stretch) => new Set(stretch.values.map(value => value.text.toLowerCase())).size;
  const cut = family.stretches.filter(stretch => members.some(index => stretch.values[index].text !== stretch.values[members[0]].text)).sort((a, b) => texts(a) - texts(b))
    .map(({marked, ...stretch}): Stretch => ({...stretch, marked, values: stretch.values.map((value, index) => ({...value, text: marked[index].text})), cuts: marked.map(({range}) => range)}));
  const key = (index: number) => {const source = sources[family.files[index]], cuts = cut.map(stretch => ({level: stretch.level, range: stretch.cuts[index]}));return fieldKey(source, cuts, alongside(source, cuts, "", shared));};
  const rest = family.stretches.filter(stretch => members.every(index => stretch.values[index].text === stretch.values[members[0]].text));
  return cut.length && members.every(index => key(index) === key(members[0])) ? {family, members, cut, rest, key} : null;
}
/** The files that a rule brings together, field by field. Where several parts change, the one with the fewest texts is the
 * colour; the others (a time, a running number) may only change along with it. */
function joined({family, members, cut, key}: Rule, strict: boolean, sources: readonly Source[], present: ReadonlySet<string>): Map<string, number[]> {
  const [colour] = cut, shown = new Set(members.map(index => colour.values[index].text)), found = new Map<string, number[]>();
  for (const index of family.files.keys()) {
    const {text} = colour.values[index];
    if (present.has(sources[family.files[index]].path) && (strict || !text ? shown.has(text) : true)) found.set(key(index), [...(found.get(key(index)) ?? []), index]);
  }
  if (cut.length > 1) for (const [own, files] of found) if (new Set(files.map(index => colour.values[index].text)).size < files.length) found.delete(own);
  return found;
}
const compare = remembered(names => {const sources = sourcesOf(names);return {sources, all: families(sources, [...sources.keys()]), shared: identifiers(sources)};});
/** Compares the names of the list together with those the researcher showed, which may have left it. */
const compared = (paths: readonly string[], decisions: readonly Pick<Decision, "names">[]) => compare([...new Set([...paths, ...decisions.flatMap(({names}) => names)])]);
/** The files a decision can join: a file with several colours only when it was shown itself. */
const reached = (paths: readonly string[], shown: readonly string[], facts: ReadonlyMap<string, FileFacts>) => {const own = new Set(shown);return new Set(paths.filter(path => own.has(path) || !several(facts, path)));};

/** The decision that these files are the colours of one field, with how far it goes for the others in the list. */
export function joinDecision(paths: readonly string[], names: readonly string[], facts: ReadonlyMap<string, FileFacts> = new Map()): Decision {
  const {sources, all, shared} = compared(paths, [{names: [...names]}]), rule = ruleOf(sources, all, names, shared), decision: Decision = {kind: "join", names: [...names]};
  if (!rule) return {...decision, only: true};
  const present = reached(paths, names, facts), own = rule.key(rule.members[0]), field = joined(rule, false, sources, present).get(own);
  if (field?.length === names.length) return decision;
  // Files of the same field were left out: the rule holds when the same colours come back in another field.
  const strict = rule.cut.length === 1 ? joined(rule, true, sources, present) : new Map<string, number[]>();
  return [...strict].some(([key, files]) => key !== own && files.length === names.length) ? {...decision, strict: true} : {...decision, only: true};
}

function apply(paths: readonly string[], decisions: readonly Decision[], result: Map<string, Placement>, facts: ReadonlyMap<string, FileFacts>) {
  const {sources, all, shared} = compared(paths, decisions);
  for (const decision of decisions) {
    const present = reached(paths, decision.names, facts), names = decision.names.filter(name => present.has(name)), rule = decision.only ? null : ruleOf(sources, all, decision.names, shared), fields = new Map<string, string[]>();
    for (const [path, {key}] of result) fields.set(key, [...(fields.get(key) ?? []), path]);
    if (decision.kind === "split") {
      const at = new Map(rule?.family.files.map((file, index) => [sources[file].path, index]));
      // A field is made in the same way when its files differ in these parts alone.
      const same = (files: string[]) => !!rule && files.every(path => at.has(path)) && rule.rest.every(stretch => files.every(path => stretch.values[at.get(path)!].text === stretch.values[at.get(files[0])!].text));
      for (const files of fields.values()) if (files.length > 1 && (files.every(path => names.includes(path)) || same(files))) for (const path of files) result.set(path, ownField(path));
      continue;
    }
    // Texts that name nothing (no text at all, folders 1 and 2, running numbers that no rule holds for) are channels c1,
    // c2… in the same order in every field, so that the fields can be analysed together.
    const place = (files: Colour[], key: string, texts: readonly string[]) => {
      // Files that are not among the colours may have the name of the field already: then it takes that of its first file.
      const own = new Set(files.map(({path}) => path)), taken = (fields.get(key) ?? []).some(path => !own.has(path)), {folders, stem} = splitPath(files[0].path);
      const single = files.some(({value}) => value.look !== "composite");
      for (const {path, value, level} of files) result.set(path, {key: taken ? [...folders, stem].join("/") : key,
        ...(value.text && !((level || !rule) && value.look === "number") ? channelOf(value.text, level ? "folder" : "filename") : {...UNNAMED, token: `c${texts.indexOf(value.text) + 1}`}),
        ...(value.look === "composite" && single ? {composite: true as const} : {})});
    };
    if (rule) {
      const name = naming(sources, rule.family, rule.cut, rule.members), texts = natural(rule.family.files.map((_, index) => name.at(index).text));
      for (const [key, files] of joined(rule, !!decision.strict, sources, present)) place(files.map(index => ({path: sources[rule.family.files[index]].path, value: name.at(index), level: name.level})), key, texts);
    } else if (names.length > 1) {const files = differing(names);place(files, result.get(names[0])!.key, natural(files.map(({value}) => value.text)));}
  }
}
interface Colour {path: string; value: Value; level: number}
const natural = (texts: readonly string[]) => [...new Set(texts)].sort((a, b) => a.localeCompare(b, "en", {numeric: true}));
/** A file as a field of its own, under its whole name. */
function ownField(path: string): Placement {
  const [source] = sourcesOf([path]), mark = markOf(source, new Set(), new Set(source.name.map(token => token.start)));
  return {key: [...source.folders, source.stem].join("/"), ...(mark ? channelOf(mark.text, "filename") : UNNAMED)};
}
/** Names that no rule compares, with what each has where they differ. */
function differing(names: readonly string[]): Colour[] {
  const stems = names.map(name => splitPath(name).stem), own = stems.map(tokens), length = Math.min(...own.map(name => name.length)), same = (at: (name: Token[]) => Token | undefined) => own.every(name => at(name)?.text === at(own[0])?.text);
  let start = 0, end = 0;
  while (start < length - 1 && same(name => name[start])) start++;
  while (end < length - 1 - start && same(name => name.at(-1 - end))) end++;
  // A number keeps the word that says what it counts (s1_c1, s2_c2).
  if (start && own.every(name => name[start].kind === "number") && own[0][start - 1].kind === "word") start--;
  return names.map((path, index) => {const left = own[index].slice(start, own[index].length - end).filter((token, at, all) => token.kind !== "between" || at > 0 && at < all.length - 1), text = left.length ? stems[index].slice(left[0].start, left.at(-1)!.end) : "";
    return {path, value: left.length ? valueOf(text, left, null, own[index]) : NONE, level: 0};});
}
