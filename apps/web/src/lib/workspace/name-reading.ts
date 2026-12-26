/**
 * Which part of the names is the colour, and so which files are the colours of one field.
 *
 * The names of one selection are compared (name-parts.ts). Files whose names are the same but for one part are the
 * colours of one field when that part looks like a colour: a dye or a filter, a word that stands in a dye's place, a
 * number counted by a channel marker. Nothing else joins files: a number alone, a condition, a position, a plane or a time
 * never does, and where the names do not decide it every file stays a field of its own. What the researcher showed in the
 * list goes before all of this (shown-fields.ts).
 *
 * A name says its colour once. A sample may be called like a stain (GFP cells, an NCL knock-out), so where two parts of a
 * name could be the colour, whatever they are written with, the file stays apart, unless one of them is plainly the
 * channel (`ch00`). A part could be the colour by its look alone: images that are missing never make it surer.
 *
 * Two conditions hold beside the names (`settle`):
 *  - Only files that hold one colour each are put together. A file with several (OME-TIFF, CZI, ND2, a coloured picture)
 *    is a field of its own, whatever its name says; as a merged picture it is shown beside the field it belongs to.
 *  - A letter and a number (C1, w1) may be a control or a well as well as a channel. They join files only when the others
 *    of the set make it plain: the same partners in every field, one colour in each file, the same width and height.
 */
import {ACQUISITION, CHANNEL_MARKER, COUNTED, OTHER_MARKER, UNIT, isControl, isProcessing, isWavelength, stainIn, stainOf, wordKind, type ChannelRole} from "./channel-words";
import {layouts, partTokens, parts, span, tokens, type Layout, type Part, type Token} from "./name-parts";

export {tokens as tokensOf} from "./name-parts";

/** The colour of one file and the field it belongs to. */
export interface Placement {
  /** The field: its folders, and the rest of the file name once the colour is taken out. */
  key: string;
  token: string;
  /** The text of the name that says the colour, when the token differs from it. */
  label?: string;
  stain: string | null; role: ChannelRole | null;
  evidence: "filename" | "folder" | "user";
  /** A picture of several colours of the field together: it is shown with the field and is not one of its channels. */
  composite?: true;
}
export type Channel = Omit<Placement, "key">;
export type Range = [start: number, end: number];

const EXTENSION = /\.(?:ome\.tiff?|tiff?|bmp|png|jpe?g|czi|nd2|lif|lsm|oib|oif|oir|vsi|ims|stk)$/i;
export function splitPath(path: string): {folders: string[]; stem: string} {
  const pieces = path.replaceAll("\\", "/").split("/").filter(Boolean), name = pieces.pop() ?? "";
  return {folders: pieces, stem: name.replace(EXTENSION, "")};
}
/** A name with its folders, without the ending of the file. */
export const wholeName = (path: string) => {const {folders, stem} = splitPath(path);return [...folders, stem].join("/");};
/** A name with the signs of its numbers (`_-1`) set apart from the hyphens between its words. */
const signed = (stem: string) => stem.replace(/(^|[_ .])-(?=\p{Nd})/gu, "$1\u2212");
/** A name as a key: its separators written one way, without the brackets that the colour taken out left empty. */
const tidy = (text: string) => text.split(/[-_ .]+/).filter(Boolean).join("-").replace(/-+([)\]}])/g, "$1").replace(/([([{])-+/g, "$1").replace(/\(\)|\[\]|\{\}/g, "").replace(/^-+|-+$/g, "");

function digest(text: string): string {
  let value = 0x811c9dc5;
  for (const char of text) value = Math.imul(value ^ char.codePointAt(0)!, 0x01000193) >>> 0;
  return value.toString(36);
}
const INDEX = /^(?:c|ch|chan|channel|chs|w|wv|wave|wavelength|lambda|\u03bb)[ _-]?\d+$/i;
/** The channel that a text of a name says. Its identifier takes letters, digits, `_` and `-`; a text that loses something
 * on the way keeps a mark of it, and the text itself is what is shown. A dye is one channel however its name is spaced
 * (Hoechst 33342, Hoechst33342). */
export function channelOf(text: string, evidence: Placement["evidence"]): Channel {
  const plain = text.normalize("NFKC").trim().toLowerCase();
  if (INDEX.test(plain)) {
    const token = plain.replace(/[ _-]/, "").replace(/^\u03bb/, "lambda");
    return {token, ...(token === plain.replace(/[ _-]/, "") ? {} : {label: text.trim()}), stain: null, role: null, evidence};
  }
  const compact = plain.replace(/[\s_.-]+/g, ""), whole = /^[a-z0-9]+$/.test(compact) && (stainOf(compact) || wordKind(plain)) ? compact : plain, kept = whole.replace(/[^a-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 48);
  const token = /[^\u0020-\u007e]/.test(plain) || !kept || plain.length > 48 ? [kept || "ch", digest(plain)].join("-") : kept, known = stainIn(text);
  return known ? {token, stain: known.stain, role: known.role, evidence} : {token, ...(text === token ? {} : {label: text.trim().slice(0, 120)}), stain: null, role: null, evidence};
}
/** Whether a channel is only counted (ch1, c2): then its name says no more than its place among the others. */
export const isCounted = ({token}: Pick<Channel, "token">) => INDEX.test(token);
export const UNNAMED: Channel = {token: "c1", stain: null, role: null, evidence: "user"};

/** Two ways of writing that say more than a comparison can, the only ones that are written out here. Yokogawa CellVoyager
 * ends in T(time)F(field)L(timeline)A(action)Z(plane)C(channel), and the action differs between the channels of one
 * field. Exports of an Opera Phenix (idr0112) are numbers only: row and column, field, then plane, time and channel of
 * three digits each. */
const CELLVOYAGER = /(T\d+F\d+L\d+)(A\d+)Z\d+C\d+$/i, OPERA = /^\d{6}-\d+-\d{6}(\d{3})$/;

/** How surely a number counts channels.
 *  - 4: plainly the channel, also beside another part that could be the colour: `ch00`, `w1` before an identifier or behind
 *    a well and a site, a row of counts as only software writes it (`T0001_Z0001_C01`, `c1xy01t01`).
 *  - 2: a lone letter in a form that software writes: on to the count of a plane or a time (`z1c1`), or `C1-exp1`.
 *  - 1: any other lone letter (`A01_c1`). Of both the other names of the set have to make it plain.
 *  - 0: it counts something else. */
export type Sure = 0 | 1 | 2 | 4;
/** The counts that software writes on to that of a channel without a gap. */
const WRITTEN_ON = /^(?:t|z|zs|s|f|xy)$/i;
/** What may stand behind the count of a channel at the end of a name: how the image was made, never which image it is. */
const MADE = /^(?:org|raw|mip|max|min|sum|avg|average|mean|median|std|proj|projection|stack|edf|decon|deconv|deconvolved|bgsub|corrected|flat|flatfield|registered|aligned|stitched|fused)$/i;
function endsName(name: readonly Token[], at: number): boolean {
  for (let index = at + 1; index < name.length; index++) {
    const {kind, text} = name[index], next = name[index + 1];
    if (kind === "between" || kind === "word" && MADE.test(text)) continue;
    if (kind === "number" && next?.kind === "word" && /^x$/i.test(next.text)) index++;
    else return false;
  }
  return true;
}
/** Reads the number at `at` as a count of channels. A lone letter counts them only where such a count stands: at the end of
 * the name, or as Fiji writes it in front of the name of the image (`C1-exp1`). `C1_01` and `C1-2` are images of control 1. */
export function channelIndex(name: readonly Token[], at: number): Sure {
  const number = name[at], glued = name[at - 1]?.kind !== "between", word = glued ? name[at - 1] : name[at - 2];
  if (number?.kind !== "number" || word?.kind !== "word") return 0;
  // MetaMorph writes the laser line on to the count (w1405, w2488).
  if (/^[1-9]\d{3}$/.test(number.text) && isWavelength(number.text.slice(1)) && /^w$/i.test(word.text)) return 4;
  if (number.text.length > 4 || Number(number.text) > 99 && !isWavelength(number.text)) return 0;
  const marker = word.text.toLowerCase(), counts = (index: number, what: RegExp) => name[index]?.kind === "number" && name[index - 1]?.kind === "word" && what.test(name[index - 1].text);
  // Cellomics and CellInsight names end in well, field and channel: A01f00d0.
  if (/^[do]$/.test(marker) && glued && at === name.length - 1 && counts(at - 2, /^f$/i) && counts(at - 4, /^[a-p]$/i)) return 4;
  if (!CHANNEL_MARKER.test(marker)) return 0;
  if (marker.length > 1) return 4;
  if (!glued) return 0;
  const before = name[at - 2]?.kind === "between" ? at - 3 : at - 2, after = name[at + 1]?.kind === "between" ? at + 2 : at + 1;
  if (marker === "w") {
    // Before the count of a field or a time the letter is a well (W1F001T0001Z01C1).
    if (number.text.length > 2 || after === at + 1 && counts(after + 1, ACQUISITION)) return 0;
    // ImageXpress: an identifier follows, or the well and the site stand in front already (A01_s1_w1).
    const site = counts(before, /^s$/i), well = site && counts(name[before - 2]?.kind === "between" ? before - 3 : before - 2, /^[a-p]$/i);
    if (name[after]?.kind === "id" || well) return 4;
    // The name of the wavelength may be written on to its number (w1LaminB, w1DAPI).
    if (after === at + 1 && (name[after]?.text.length ?? 0) > 1) return 2;
    return endsName(name, at) ? site ? 2 : 1 : 0;
  }
  // r02c03 is a well (row and column); of two such marks with something between them, the last counts channels.
  if (before === at - 2 && counts(before, /^r$/i)) return 0;
  for (let next = after + 2; next < name.length; next++) if (counts(next, /^c$/i)) return 0;
  const axes = name.flatMap((_, index) => index !== at && counts(index, ACQUISITION) ? [index] : []), chained = axes.includes(at - 2) || axes.includes(at + 2);
  if (axes.length > 1 && (/^0+$/.test(number.text) || [at, ...axes].some(index => (chained ? /^0\d/ : /^0\d\d/).test(name[index].text)))) return 4;
  // ZEN writes the place of a tile behind the channel (b0c1x0-1024y0-1024).
  const written = (index: number) => counts(index, WRITTEN_ON) || counts(index, /^x$/i) && name.some((_, other) => counts(other, /^y$/i));
  if ((before === at - 2 && written(before) || after === at + 1 && written(after + 1)) && name.slice(at + 1).every(({kind, text}) => kind === "number" || kind === "between" || kind === "id" || kind === "word" && (ACQUISITION.test(text) || MADE.test(text)))) return 2;
  // Fiji names the channels it splits C1-, C2-… in front of the name of the image, which starts with a word (also 2DG).
  const [title, more] = [name[at + 2], name[at + 3]];
  if ((word.text === "C" || at === 1) && name[at + 1]?.text === "-" && (title?.kind === "word" || title?.kind === "known" || title?.kind === "number" && more?.kind === "word" && !UNIT.test(more.text))) return 2;
  return endsName(name, at) ? counts(before, ACQUISITION) ? 2 : 1 : 0;
}

/** Whether a name is nothing but a letter and a number (C1, w2_max): the image of a well or a control, not of a channel. */
const isBare = (name: readonly Token[], own: (token: Token) => boolean): boolean => name.every(token => own(token) || token.kind === "between" || MADE.test(token.text));
/** Whether a lone letter names a sample here, of which the number behind it counts the images (C1 in C1-2, c1 in c1_01). */
const namesSample = (name: readonly Token[], at: number): boolean => /^[cw]$/i.test(name[at - 1]?.text ?? "") && !channelIndex(name, at) && name[at + 1]?.kind === "between" && name[at + 2]?.kind === "number" && name[at + 3]?.kind !== "word" && name[at + 3]?.kind !== "known";

/** What a stretch of a name looks like. `line` is a laser line or the number of a dye, `setting` an exposure; `place` tells
 * fields apart (a well, a site, a plane, a time, an amount), and so may a `number` alone; `other` is a word of processing. */
type Look = "dye" | "protein" | "light" | "structure" | "colour" | "composite" | "line" | "index" | "word" | "control" | "setting" | "place" | "number" | "other" | "none";
const says = (...looks: Look[]): ReadonlySet<Look> => new Set(looks);
const COLOUR = says("dye", "protein", "light", "structure", "colour", "line");
/** Which look names a colour best. */
const NAMING: Look[] = ["dye", "protein", "light", "word", "structure", "colour", "line", "composite", "index", "place", "setting", "number", "other", "control", "none"];
export interface Value {text: string; look: Look;
  /** How surely an `index` counts channels; for a `line` 2 when it is said in full (405nm). */
  sure: Sure;
  /** Written in several pieces that stand apart like the parts around it (KO_GFP beside DAPI): perhaps not one name. */
  loose: boolean;
  /** One known name that stands by itself, no piece of a longer one (GFP, not H2B-GFP or GFP-NLS). */
  alone: boolean;
  /** A lone letter with a number that does not count channels in this name (C1 in C1-2). */
  letter: boolean}
export const NONE: Value = {text: "", look: "none", sure: 0, loose: false, alone: false, letter: false};

const GAPS = ["_", " ", ".", "-"], gapOf = (text: string) => GAPS.find(gap => text.includes(gap)) ?? text;
/** The separator that sets the parts of a name apart: the one it has most often. */
function usualGap(name: readonly Token[]): string | undefined {
  const gaps = name.filter(({kind}) => kind === "between").map(({text}) => gapOf(text)), often = (gap: string) => gaps.filter(own => own === gap).length;
  return [...new Set(gaps)].sort((a, b) => often(b) - often(a) || GAPS.indexOf(a) - GAPS.indexOf(b))[0];
}
/** The word behind a stain when it says that the stain is the sample's: stained with nothing else (DAPI only), or a sample
 * without the protein (NCL-KO_1, UBF KD). In `pos1` it is a position. */
function saidOf(name: readonly Token[], at: number): string | null {
  const gap = name[at + 1]?.kind === "between" ? name[at + 1].text : "", behind = gap ? at + 2 : at + 1, next = name[behind];
  return next?.kind === "word" && !(OTHER_MARKER.test(next.text) && name[behind + 1]?.kind === "number") && (/^(?:only|alone)$/i.test(next.text) || isControl(next.text) && (name[at].says === "structure" || gapOf(gap) !== usualGap(name))) ? next.text.toLowerCase() : null;
}
/** Whether the tokens from `from` to `to` stand by themselves. Written on to another word (siGFP, but not 63xGFP), or bound to
 * it in another way than the parts of the name are set apart (H2B-GFP_1, NCL KD_1), they are a piece of a longer name. */
function standsAlone(name: readonly Token[], from: number, to: number): boolean {
  // What is counted (B01, s1, cell 1) is a place, a unit (63x) belongs to its number, and another colour (DAPI-blue) is one.
  const usual = usualGap(name), counts = (at: number) => name[at + 1]?.kind === "number" ? name[at].text.length < 2 || OTHER_MARKER.test(name[at].text) || COUNTED.test(name[at].text) : name[at + 2]?.kind === "number" && COUNTED.test(name[at].text);
  const isWord = (at: number) => name[at]?.kind === "word" && !counts(at) && !(UNIT.test(name[at].text) && name[at - 1]?.kind === "number");
  const bound = (step: 1 | -1, edge: number) => name[edge + step]?.kind === "between" ? /^[-_ +]$/.test(name[edge + step].text) && gapOf(name[edge + step].text) !== usual && isWord(edge + 2 * step) : isWord(edge + step);
  return !bound(-1, from) && !bound(1, to);
}
/** What a number with a unit says: a wavelength, an exposure, or an amount or a time that tells fields apart. A wavelength said
 * in full (405nm, ex405) is `sure`; a bare number may be that of an animal as well. */
const amount = (number: string, unit: string): Look => unit === "nm" && /^[3-8]\d\d$/.test(number) ? "line" : /^(?:ms|msec)$/i.test(unit) ? "setting" : "place";
/** Reads one stretch: its text, its tokens and the marker before its number, in the name they belong to. */
export function valueOf(text: string, own: readonly Token[], marker: Token | null, name: readonly Token[]): Value {
  const pieces = own.filter(token => token.kind !== "between" && token.kind !== "id");
  if (!pieces.length) return NONE;
  const at = (token: Token) => name.findIndex(other => other.end >= token.end), last = pieces.at(-1)!, first = marker ?? pieces[0], after = name[at(last) + 1];
  const value = (look: Look, loose = false): Value => ({text, look, sure: 0, loose, alone: standsAlone(name, at(pieces[0]), at(last)), letter: false});
  if (last.kind === "number" && pieces.length + (marker ? 1 : 0) < 3) {
    // The word that counts may stand apart from its number (Channel 1).
    const end = at(last), apart = first === last && name[end - 1]?.kind === "between" && name[end - 2]?.kind === "word" && CHANNEL_MARKER.test(name[end - 2].text), sure = first === last && !apart ? 0 : channelIndex(name, end);
    if (sure) return {...value("index"), text: apart ? name.slice(end - 2, end + 1).map(token => token.text).join("") : marker ? marker.text + text : text, sure};
    if (first.kind === "word" && first !== last && (OTHER_MARKER.test(first.text) || COUNTED.test(first.text) || first.text.length === 1)) return {...value("place"), letter: namesSample(name, at(last))};
    // Filters are given by their excitation and emission (ex488em525).
    if (first !== last && /^(?:ex|exc|em|emi|bp|lp)$/i.test(first.text)) return {...value(isWavelength(last.text) ? "line" : "setting"), sure: 2, text: marker ? marker.text + text : text};
    if (after && after.kind !== "between" && after.kind !== "number") return {...value(amount(last.text, after.text)), sure: 2};
  }
  if (pieces.length === 2 && pieces[0].kind === "number" && UNIT.test(last.text)) return {...value(amount(pieces[0].text, last.text)), sure: 2};
  if (pieces.some(token => token.says === "composite")) return value("composite");
  const words = pieces.filter(token => token.kind === "word"), numbers = pieces.filter(token => token.kind === "number");
  const around = [name[at(pieces[0]) - 1], after].filter(token => token?.kind === "between").map(token => token.text);
  const loose = own.some((token, index) => token.kind === "between" && index > 0 && index < own.length - 1 && !(own[index - 1].says && own[index + 1].says) && (!around.length || around.includes(token.text)));
  const kind = (["dye", "protein", "light"] as const).find(says => pieces.some(token => token.says === says));
  if (words.some(token => isControl(token.text)) || pieces.some(token => token.says && token.says !== "composite") && saidOf(name, at(last))) return value("control");
  if (kind) return value(kind, loose && words.length > 0);
  if (numbers.length === 1 && isWavelength(numbers[0].text) && marker?.text.length !== 1) return value("line", loose);
  if (pieces.every(token => token.says)) return value(pieces.some(token => token.says === "structure") ? "structure" : "colour");
  if (numbers.length === pieces.length) return value("number");
  return words.length && words.every(token => isProcessing(token.text)) ? value("other") : value("word", loose);
}
/** Whether a folder called after a stain says more than the stain: the images are counted (DAPI 2), or the cells were sorted
 * by it (GFP+, GFP-). */
const namesSamples = (folder: string) => /[+\u2212-]$/.test(folder.trim()) || !wordKind(folder) && !!stainIn(folder) && !isWavelength(/\d*$/.exec(folder)![0]) && /\d$/.test(folder);
/** A folder is a colour only when its whole name is one: `HeLa GFP` and `slide 1 GFP` are samples. A lone letter and a
 * number (C1, w2) names a sample as well. */
function folderValue(value: Value): Value {
  if (namesSamples(value.text)) return {...value, look: "word", loose: false, alone: false};
  if (value.look === "index") return value.sure > 3 ? value : {...value, look: "place", sure: 0};
  const whole = value.look === "line" ? /^(?:(?:ex|exc|em|laser|line)[-_ ]?)?\d+[-_ ]?(?:nm)?$/i.test(value.text) : wordKind(value.text) || stainIn(value.text);
  return !whole && (COLOUR.has(value.look) || value.look === "composite") ? {...value, look: "word", loose: false, alone: false} : value;
}

export interface Source {path: string; folders: string[]; stem: string; name: Token[]}
/** A part of the names of a family of files, with what each file has there. `level` 0 is the file name, 1 its folder. */
export interface Stretch {level: number; values: Value[]; cuts: Array<Range | null>;
  /** The same with the marker of a number, whatever it counts (s1, rc2). */
  marked: Array<{text: string; range: Range | null}>}
/** Files whose names are written alike, with the parts in which they differ, and the whole names of their folders. */
export interface Family {files: number[]; stretches: Stretch[]; folders: Stretch[];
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
/** The numbers that the name of a folder may begin with (1_DAPI, 20585-Hoechst), also those of a channel written on to its
 * name (w1DAPI, ch2GFP). */
const NUMBERED = /^(?:(?:\d+[-_. ]+)+|(?:c|ch|w)\d+(?=\p{L}))/iu;
const unnumbered = (folder: string) => {const number = NUMBERED.exec(folder)?.[0] ?? "";return isWavelength(number.replace(/\D+$/, "")) ? folder : folder.slice(number.length);};
/** The names of the folders of some files, one stretch for each level, without the numbers they begin with: what a folder says
 * of a colour it says with its whole name. */
function folderNames(folders: readonly string[], level: number): Stretch {
  const read = new Map([...new Set(folders)].map(text => {
    const from = text.length - unnumbered(text).length, name = tokens(text), own = text.slice(from), range: Range = [from, text.length];
    return [text, {value: own ? folderValue(valueOf(own, name.filter(token => token.start >= from), null, name)) : NONE, range: own ? range : null, text: own}];
  })), at = folders.map(folder => read.get(folder)!);
  return {level, values: at.map(({value}) => value), cuts: at.map(({range}) => range), marked: at.map(({text, range}) => ({text, range}))};
}
/** The parts in which the folders of some files differ. Folders written in different ways are compared as whole names. */
function folderStretches(folders: readonly string[], level: number): Stretch[] {
  const texts = [...new Set(folders)], row = new Map(texts.map((text, index) => [text, index]));
  if (texts.length < 2) return [];
  const [layout, ...others] = layouts(texts), order = new Map(layout.names.map((name, index) => [name, index]));
  if (others.length) return [folderNames(folders, level)];
  const at = folders.map(folder => order.get(row.get(folder)!)!);
  return stretchesOf(texts, layout, texts.map(tokens), level).map(({values, cuts, marked}) => ({level, values: at.map(index => values[index]), cuts: at.map(index => cuts[index]), marked: at.map(index => marked[index])}));
}
function notChannels(layout: Layout): Array<ReadonlySet<number>> {
  const found = layout.rows.map(() => new Set<number>()), width = layout.rows[0]?.length ?? 0;
  for (let column = 0; column + 1 < width; column++) {
    const words = layout.rows.map(row => row[column]?.kind === "word" && row[column + 1]?.kind === "number" && row[column]!.end === row[column + 1]!.start ? row[column]!.text : "");
    // Beside the count of a time or a plane (t1, z1) a `c` stays a channel, unless the names are nothing but this.
    if (!words.some(word => word && !CHANNEL_MARKER.test(word) && (!OTHER_MARKER.test(word) || /^[A-P]$/.test(word) || width === 2))) continue;
    words.forEach((word, row) => {if (/^c$/i.test(word)) found[row].add(layout.rows[row][column]!.start);});
  }
  return found;
}
/** The files in families: as deep in folders, and written alike. */
function familiesOf(sources: readonly Source[]): Family[] {
  const depths = new Map<number, number[]>();
  sources.forEach(({folders}, file) => {const members = depths.get(folders.length);if (members) members.push(file);else depths.set(folders.length, [file]);});
  return [...depths].flatMap(([depth, members]) => {
    const stems = members.map(file => sources[file].stem), names = members.map(file => sources[file].name);
    return layouts(stems).map(layout => {
      const files = layout.names.map(index => members[index]);
      const above = Array.from({length: depth}, (_, index) => files.map(file => sources[file].folders.at(-index - 1)!));
      return {files, stretches: [...stretchesOf(stems, layout, names, 0), ...above.flatMap((names, index) => folderStretches(names, index + 1))],
        folders: above.map((names, index) => folderNames(names, index + 1)), notChannels: notChannels(layout)};
    });
  });
}

/** The identifiers that several names hold: each is that of a field, while one of its own says nothing. */
function identifiers(sources: readonly Source[]): Set<string> {
  const seen = new Set<string>(), shared = new Set<string>();
  for (const {name} of sources) for (const token of name) if (token.kind === "id") {const id = token.text.toLowerCase();(seen.has(id) ? shared : seen).add(id);}
  return shared;
}
/** Keeps the last answers for the same names: a list is read again at every change of a row, selection by selection. */
export function remembered<T>(answer: (names: readonly string[], here: number) => T): (names: readonly string[], here?: number) => T {
  const kept = new Map<string, T>();
  return (names, here = names.length) => {
    const key = [here, ...names].join("\u0000"), found = kept.has(key) ? kept.get(key)! : answer(names, here);
    kept.delete(key);kept.set(key, found);
    if (kept.size > 32) kept.delete(kept.keys().next().value!);
    return found;
  };
}
/** Some names laid over each other. */
export interface Comparison {sources: Source[]; families: Family[]; shared: ReadonlySet<string>}
export const compare = remembered((names): Comparison => {
  const sources = names.map((path): Source => {const {folders, stem} = splitPath(path);return {path, folders, stem, name: tokens(stem)};});
  return {sources, families: familiesOf(sources), shared: identifiers(sources)};
});

export interface Cut {level: number; range: Range | null}
/** The field of a file once some stretches are taken out of its path, with the marks that go with them: the marker left in
 * front of a colour (wv UV - DAPI), the unit of a wavelength or an exposure (405nm, 50ms), identifiers of its own and the
 * action of a CellVoyager name. A stain that the name holds elsewhere stays: it is the sample's (NCL-KO_1_NCL). */
export function fieldKey({folders, stem, name}: Source, cuts: readonly Cut[], shared: ReadonlySet<string>): string {
  const without = (text: string, ranges: readonly Range[]) => {
    let kept = "", at = 0;
    for (const [start, end] of [...ranges].sort((a, b) => a[0] - b[0])) {kept += text.slice(at, Math.max(at, start));at = Math.max(at, end);}
    return kept + text.slice(at);
  };
  const at = (level: number) => cuts.flatMap(({level: own, range}) => own === level && range ? [range] : []);
  const extra: Range[] = name.filter(token => token.kind === "id" && !shared.has(token.text.toLowerCase())).map(token => [token.start, token.end]), voyager = CELLVOYAGER.exec(stem);
  if (voyager) extra.push([voyager.index + voyager[1].length, voyager.index + voyager[1].length + voyager[2].length]);
  for (const range of at(0)) {
    const own = name.findIndex(token => token.start === range[0]), before = name[own - 1]?.kind === "between" ? name[own - 2] : name[own - 1], unit = name.find(token => token.start === range[1]);
    if (unit?.kind === "word" && /^(?:nm|ms|msec)$/i.test(unit.text)) extra.push([unit.start, unit.end]);
    if (before?.kind === "word" && before.text.length > 1 && CHANNEL_MARKER.test(before.text)) extra.push([before.start, before.end]);
  }
  const above = folders.map((folder, index) => {const own = at(folders.length - index);return own.length ? without(folder, own).replace(/^[-_ .]+|[-_ .]+$/g, "") : folder;});
  // A name that is nothing but an identifier and a colour is that of the field the identifier names.
  return [...above, tidy(without(signed(stem), [...at(0), ...extra])) || (name.find(token => token.kind === "id")?.text ?? "")].filter(Boolean).join("/");
}

/** Which texts of a stretch are colours, when it can be the colour at all. */
interface Reading {
  /** Whether it counts channels, or names them. */
  count: boolean;
  /** How surely it is the channel and not the sample. 4: plainly the channel; 2: it holds a dye, a laser line said in full or a
   * kind of light; 1: proteins, structures, plain colours, a lone letter and a number: a sample may be called like any of
   * these. */
  level: 1 | 2 | 4;
  /** A lone letter in a form that software writes (C1-exp1, t0001_c0001, w1LaminB). */
  form: boolean;
  colours: ReadonlyMap<string, Value>;
  /** Texts that are colours only beside another one: words nobody knows, and names written loosely. */
  asked: ReadonlySet<string>}
function readingOf(stretch: Stretch): Reading | null {
  const values = [...new Map(stretch.values.filter(value => value.look !== "none").map(value => [`${value.look} ${value.text}`, value])).values()], as = (look: Look) => values.filter(value => value.look === look);
  const reading = (level: Reading["level"], count: boolean, ...groups: Value[][]): Reading => {const own = groups.flat();
    return {level, count, form: count && own.every(value => value.sure > 1), colours: new Map(own.map(value => [value.text, value])), asked: new Set(own.filter(({look, loose}) => look === "word" || look === "place" || !count && look === "index" || loose).map(value => value.text))};};
  // Beside other numbers a number like 350 or 470 is one of theirs, that of an image or an animal, and no laser line.
  const lines = as("line").filter(value => !(as("number").length && isWavelength(value.text))), counted = as("index"), sure = Math.min(...counted.map(value => value.sure));
  const named = [...as("dye"), ...as("protein"), ...as("light"), ...lines], plain = [...as("structure"), ...as("colour")], words = as("control").length ? [] : as("word");
  // C1 beside C1-2: the letter stands for the sample, of which these are the images.
  if (counted.length > 1 && (sure > 3 || !values.some(value => value.letter))) return reading(sure > 3 ? 4 : 1, true, counted);
  if (counted.length && sure > 3 && named.length) return reading(2, false, counted, named);
  if (as("dye").length) {
    // A word or a count that stands in the place of a dye is another colour. So is a name like p53, which looks like a
    // position, when no other position stands there.
    const places = as("place"), protein = places.length === 1 && !as("control").length && /^\p{L}[1-9]\d+$/u.test(places[0].text) ? [{...places[0], loose: true}] : [];
    if (named.length + plain.length + words.length + protein.length + counted.length > 1) return reading(2, false, named, plain, words, protein, counted);
  }
  // A part in which one of the names says WT, DMSO or KO is the sample.
  if (as("control").length) return null;
  // A picture called merged says that the part names colours.
  if (as("composite").length && named.length + plain.length + words.length > 1) return reading(1, false, named, plain, words);
  // Without a dye a construct may stand there (H2B-GFP, LaminA-RFP): only names that stand by themselves are colours.
  const alone = named.filter(value => value.look !== "protein" || value.alone && !!wordKind(value.text)), level = alone.some(value => value.look === "light" || value.look === "line" && value.sure > 1) ? 2 : 1;
  if (alone.length > 1) return reading(level, false, alone, words.length ? [] : plain);
  if (values.map(value => value.text.toLowerCase()).sort().join("") === "bgr") return reading(1, false, values.map(value => ({...value, look: "colour" as const})));
  return alone.length + plain.length > 1 && values.length === alone.length + plain.length + as("composite").length && plain.every(value => value.alone) ? reading(1, false, alone, plain) : null;
}

/** Whether a value is one of the colours of a reading. The same text may count channels in one name and samples in another. */
const isColour = (reading: Reading, value: Value) => reading.colours.has(value.text) && (!reading.count || value.look === "index");
const saysColour = (token: Token) => token.says === "dye" || token.says === "protein" || token.says === "light" || !!stainOf(token.text);
/** A name that counts several channels (c1+2, C1--C2): the file holds them all. A well before a channel (C01-ch00, C01-c1) is
 * written in another way than it. */
const BOTH = /(?<![\p{L}\d])\(?(c|ch|chan|channel|w|C|CH|Ch|Chan|Channel|W)\d{1,2}\s*(?:[+&]\s*\1?|[-,]+\s*\1)\d/u;
/** A colour that one name states with a word or a count that stands by itself. */
interface Mark {text: string; count: boolean; level: number; tokens: Token[]}
/** What a name could say of its colour. A count beside a name is one mark with it (w1_DAPI), and so is a name written twice
 * side by side (Cy3 - Cy3). `pieces`: stains that are a piece of a longer name (H2B-GFP). */
function marksOf({name, stem}: Source, both: boolean): {marks: Mark[]; pieces: Token[]} {
  // A picture called merged shows several colours: a protein or a letter in its name is not surely the one it holds.
  const merged = name.some(({says}) => says === "composite");
  const marks: Mark[] = [], pieces: Token[] = [], last = () => marks.at(-1), beside = (index: number) => {const own = last()?.tokens.at(-1);return !!own && (name[index - 1] === own || name[index - 1]?.kind === "between" && name[index - 2] === own);};
  if (both || name.some((token, index) => saysColour(token) && /^(?:only|alone)$/.test(saidOf(name, index) ?? ""))) return {marks, pieces};
  name.forEach((token, index) => {
    const sure = channelIndex(name, index);
    if (sure) {
      const marker = name[index - 1].kind === "between" ? index - 2 : index - 1, near = beside(marker) ? last()! : null;
      if (near && !near.count) near.tokens.push(name[marker], token);
      else marks.push({text: stem.slice(name[marker].start, token.end), count: true, level: sure > 3 ? 4 : 1, tokens: [name[marker], token]});
      return;
    }
    // Alone, a short word written on to a number (1bf) is not surely a kind of light; any image is one of fluorescence.
    if (!saysColour(token) || saidOf(name, index) || token.says === "light" && (/^(?:epi)?fluo/i.test(token.text) || token.text.length < 4 && name[index - 1]?.kind === "number")) return;
    const level = token.says === "dye" || token.says === "light" ? 2 : 1, near = beside(index) ? last()! : null;
    if (level < 2 && !standsAlone(name, index, index)) pieces.push(token);
    else if (near && (near.count || near.text.toLowerCase() === token.text.toLowerCase())) Object.assign(near, {text: token.text, count: false, level: Math.max(level, near.level > 3 ? 4 : 0), tokens: [...near.tokens, token]});
    else marks.push({text: token.text, count: false, level, tokens: [token]});
  });
  return merged && !marks.some(({level}) => level > 1) ? {marks: [], pieces: []} : {marks, pieces};
}

/** How surely a folder is a colour by its whole name, as the levels of a `Reading`; 0 when it is none. */
function folderSays(path: string): number {
  const folder = unnumbered(path);
  if (namesSamples(folder)) return 0;
  const kind = wordKind(folder), stain = stainIn(folder);
  return kind === "dye" || kind === "light" || stain?.role === "nuclear" ? 2 : kind === "protein" || stain ? 1 : INDEX.test(folder) && !/^[cw][ _-]?\d/i.test(folder) ? 4 : 0;
}

/** The same with the words that say a colour only beside others (red, nuclei). */
const nameOf = (folder: string) => folderSays(folder) || (["structure", "colour"].includes(wordKind(folder) ?? "") ? 1 : 0);

/** The channel that a folder is called after; null for the folder of a run, a condition or a sample. */
export const folderChannel = (folder: string): Channel | null => folderSays(folder) ? channelOf(unnumbered(folder), "folder") : null;

/** A part of the names that could be the colour: one stretch, with the others that say the same colour. */
interface ColourPart {main: Stretch; reading: Reading; stretches: Stretch[]}
/** Folders beside a count of channels, without those that hold several channels (corrupted-files beside a folder for each
 * stain); null when one that is called like a stain does: then the folders are the samples. */
function ofOneChannel(folders: Pick<ColourPart, "main" | "reading">, counted: Pick<ColourPart, "main" | "reading">): Pick<ColourPart, "main" | "reading"> | null {
  const held = new Map<string, Set<string>>();
  folders.main.values.forEach((value, index) => {const count = counted.main.values[index];if (isColour(folders.reading, value) && isColour(counted.reading, count)) held.set(value.text, (held.get(value.text) ?? new Set()).add(count.text));});
  const mixed = [...held].flatMap(([text, counts]) => counts.size > 1 ? [text] : []), {main, reading} = folders;
  if (mixed.some(text => !reading.asked.has(text))) return null;
  if (!mixed.length) return folders;
  return {main: {...main, values: main.values.map(value => mixed.includes(value.text) ? {...value, look: "place"} : value), cuts: main.cuts.map((cut, index) => mixed.includes(main.values[index].text) ? null : cut)},
    reading: {...reading, colours: new Map([...reading.colours].filter(([text]) => !mixed.includes(text)))}};
}
const fold = (text: string) => text.normalize("NFKC").toLowerCase().replace(/[\s_-]+/g, "");
/** What stands between two stretches of one name; null when it is more than separators. */
function gap(source: Source, level: number, a: Range | null, b: Range | null): string | null {
  if (!a || !b) return null;
  const [first, second] = a[0] < b[0] ? [a, b] : [b, a], text = (level ? source.folders.at(-level)! : source.stem).slice(first[1], second[0]);
  return second[0] >= first[1] && /^[^\p{L}\p{Nd}]*$/u.test(text) ? text : null;
}
/** Whether two parts that could be the colour say the same one. They change together in every file that has either, and
 *  - they stand side by side as one name: a count and its name (w1DAPI, ch00_GFP), a filter and its dye (wv UV - DAPI), a
 *    dye and its laser line (A01_DAPI-405), a dye written twice (Cy3 - Cy3); or
 *  - the folder repeats what the file name says (DAPI/A01_DAPI, 20585-Hoechst/A01_s1_w1).
 * What the names do not make plain has to come back in several files: two images left of many may change together by
 * chance. A protein written twice may be the sample and the colour (GFP_GFP). */
function sayTheSame(sources: readonly Source[], family: Family, a: Pick<ColourPart, "main" | "reading">, b: Pick<ColourPart, "main" | "reading">): boolean {
  const found = new Map<string, {text: string; files: number}>(), back = new Map<string, string>(), {level} = a.main;
  const lines = [a, b].some(({main}) => main.values.every(({look}) => look === "line" || look === "none"));
  let gaps: string[] | null = level === b.main.level ? [] : null, same = true, marked = true, bound = lines && !level;
  for (const [index, file] of family.files.entries()) {
    const x = a.main.values[index].text, y = b.main.values[index].text, isA = isColour(a.reading, a.main.values[index]), isB = isColour(b.reading, b.main.values[index]);
    if (!isA && !isB || !gaps && level !== b.main.level && !(isA && isB)) continue;
    const known = found.get(x);
    if (!isA || !isB || known && known.text !== y || (back.get(y) ?? x) !== x) return false;
    found.set(x, {text: y, files: (known?.files ?? 0) + 1});back.set(y, x);same &&= fold(x) === fold(y);
    if (!gaps) continue;
    const {name, stem} = sources[file], [one, two] = [a.main.cuts[index]!, b.main.cuts[index]!], first = Math.min(one[0], two[0]), at = name.findIndex(token => token.start === first);
    const written = !level && one[1] <= two[0] === a.reading.count && a.reading.count !== b.reading.count ? stem.slice(Math.min(one[1], two[1]), Math.max(one[0], two[0])) : "_", text = /^\p{L}+[-]?$/u.test(written) ? "" : gap(sources[file], level, one, two);
    gaps = text === null ? null : [...gaps, text];bound &&= !!text && gapOf(text) !== usualGap(name);
    const before = name[at - 1]?.kind === "between" ? name[at - 2] : name[at - 1];
    marked &&= !level && before?.kind === "word" && before.text.length > 1 && CHANNEL_MARKER.test(before.text);
  }
  // Where neither is surely a colour (green_nuclei, red_actin) four images may be what is left of a larger set.
  const often = [...found.values()].filter(({files}) => files > 1).length > 1 && (Math.max(a.reading.level, b.reading.level) > 1 || [...found.values()].reduce((sum, {files}) => sum + files, 0) > 5);
  if (found.size < 2) return false;
  if (level !== b.main.level) return same || often;
  if (!gaps) return false;
  // Beside ch00 a dye is its name. A protein may be the sample (GFP_ch00, RFP_ch01).
  const [count, name] = a.reading.count ? [a.reading, b.reading] : [b.reading, a.reading];
  if (a.reading.count !== b.reading.count) return gaps.every(text => !text) || count.level > 3 && name.level > 1 || often;
  return marked || !(same && a.reading.level < 2) && (often || bound);
}
function colourParts(sources: readonly Source[], family: Family): ColourPart[] {
  const groups: Array<Array<Pick<ColourPart, "main" | "reading">>> = [];
  for (const main of [...family.stretches.filter(({level}) => !level), ...family.folders]) {
    const reading = readingOf(main);
    if (!reading) continue;
    let own: Pick<ColourPart, "main" | "reading"> = {main, reading};
    const near = groups.filter(group => group.some(other => {
      const folders = main.level && !other.main.level && other.reading.count ? ofOneChannel(own, other) : own, same = !!folders && sayTheSame(sources, family, folders, other);
      if (same) own = folders;
      return same;
    }));
    for (const group of near) groups.splice(groups.indexOf(group), 1);
    groups.push([...near.flat(), own]);
  }
  // Of one part the count says surest which colours are the same, else the stretch with the fewest unknown words.
  return groups.map(group => {const [{main, reading}] = [...group].sort((a, b) => Number(b.reading.count) - Number(a.reading.count) || a.reading.asked.size - b.reading.asked.size);
    return {main, reading: {...reading, level: Math.max(...group.map(own => own.reading.level)) as Reading["level"]}, stretches: [main, ...group.filter(own => own.main !== main).map(own => own.main)]};});
}
/** What else changes with the colour and is taken out with it: an exposure; the name written behind the count of a channel
 * (w1LaminB); and a bare number in front of the colour that rises from the first, one for each (1_DAPI, 2_GFP), when it leaves
 * several fields that all have every colour, in six files or more: four may be what is left of a larger set. A number behind
 * a word belongs to that word (slide 1 GFP, WT_1_DAPI). */
function followers(sources: readonly Source[], family: Family, {main, reading, stretches}: ColourPart, members: readonly number[]): Stretch[] {
  return family.stretches.filter(stretch => {
    if (stretches.includes(stretch)) return false;
    const found = new Map<string, {text: string; look: Look; files: number}>();
    for (const index of members) {
      const colour = main.values[index].text, {text, look} = stretch.values[index], known = found.get(colour);
      if (known && known.text !== text) return false;
      found.set(colour, {text, look, files: (known?.files ?? 0) + 1});
    }
    const each = [...found.values()], held = each.filter(({look}) => look !== "none");
    if (new Set(each.map(({text}) => text)).size < 2) return false;
    if (held.every(({look}) => look === "setting")) return true;
    const often = each.filter(({files}) => files > 1).length > 1, counts = each.map(({text}) => Number(/^\D?(\d{1,3})$/.exec(text)?.[1] ?? NaN)).sort((a, b) => a - b);
    if (reading.count) return stretch.level === main.level && each.every(({look}) => look === "word" || look === "structure" || look === "colour") && members.every(index => {
      const [a, b] = [main.cuts[index]!, stretch.cuts[index]!], text = gap(sources[family.files[index]], main.level, a, b);
      return b[0] >= a[1] && (text === "" || text !== null && reading.level > 3 && often);
    });
    if (stretch.level !== main.level || held.length < each.length || !main.level && (!often || members.length < 6) || counts[0] > 1 || counts.some((count, index) => !(count === counts[0] + index))) return false;
    if (new Set(each.map(({files}) => files)).size > 1) return false;
    return members.every(index => {
      const source = sources[family.files[index]], range = stretch.marked[index].range!, text = main.level ? source.folders.at(-main.level)! : source.stem;
      return /^[cw]?\d+$/i.test(stretch.marked[index].text) && /(?:^|\d)[-_. ]*$/.test(text.slice(0, range[0])) && /^[-_. ][-_. \d]*$/.test(text.slice(range[1], main.cuts[index]![0]));
    });
  });
}
/** The text that names the colours best among the stretches that say it together (w1 and DAPI: DAPI), as long as it tells
 * all of them apart. Stretches of one name are also read as one (ERSyto, ERSytoBleed). */
export function naming(sources: readonly Source[], family: Family, cut: readonly Stretch[], members: readonly number[]): {level: number; at: (index: number) => Value} {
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

/** The most colours a field may have by a letter and a count alone (c1, c2…): more of them count something else, unless
 * several fields have them all. Beside the stains of the sample (WT_DAPI_GFP_c1) there is one for each of them, and one more. */
const FEW = 8;
const fewIn = ({name}: Source) => {const stains = new Set(name.filter(saysColour).map(token => token.text.toLowerCase())).size;return stains > 1 ? stains + 1 : FEW;};
/** Fields of one set: what is left of their names has its words and numbers in the same order. */
const setOf = (key: string) => tokens(key.slice(key.lastIndexOf("/") + 1)).filter(({kind}) => kind !== "between").map(({kind}) => kind === "number" ? "0" : "a").join("");
/** The sets in which a letter and a number (C1, w1) do not count channels for sure: not all of their fields have the same
 * partners. Three controls of 12, 9 and 15 images are no three channels. `here`: the file is among those to be placed; the
 * name of one that is not (it cannot be read, or was taken out) completes its field and asks nothing of the others. */
function uneven(files: ReadonlyArray<{key: string; colour: string; here: boolean}>): Set<string> {
  const fields = new Map<string, {colours: Set<string>; present: Set<string>}>(), whole = new Map<string, Set<string>>();
  for (const {key, colour, here} of files) {const field = fields.get(key) ?? {colours: new Set<string>(), present: new Set<string>()};field.colours.add(colour);if (here) field.present.add(colour);fields.set(key, field);}
  const counted = [...fields].flatMap(([key, {colours, present}]) => present.size ? [{set: setOf(key), colours, present}] : []);
  for (const {set, present} of counted) whole.set(set, new Set([...whole.get(set) ?? [], ...present]));
  return new Set(counted.flatMap(({set, colours}) => [...whole.get(set)!].every(colour => colours.has(colour)) ? [] : [set]));
}
interface Taken {file: number; key: string; colour: Value; level: number}
/** The fields that one part makes of some files of a family; null when no two files become colours of one field. `here`: the
 * first so many files are those to be placed. */
function take({sources, shared}: Comparison, family: Family, part: ColourPart, members: readonly number[], here: number): {placed: Taken[]; unsure: boolean} | null {
  if (members.length < 2) return null;
  const {main, reading} = part, cut = [...part.stretches, ...followers(sources, family, part, members)], name = naming(sources, family, cut, members), unsure = reading.count && reading.level < 2;
  let placed = members.map(index => {
    const file = family.files[index];
    return {file, own: main.values[index], colour: name.at(index), level: name.level, key: fieldKey(sources[file], cut.map(stretch => ({level: stretch.level, range: stretch.cuts[index]})), shared)};
  });
  const fields = () => {const found = new Map<string, Set<string>>();for (const {key, own} of placed) found.set(key, (found.get(key) ?? new Set()).add(own.text));return [...found.values()];};
  // A word counts once it stands beside a known colour in a field, one written loosely once it does so in two.
  const beside = new Map<string, number>(), told = main.values.some(value => value.look === "composite");
  for (const colours of fields()) for (const text of colours) {
    if (reading.asked.has(text) && [...colours].some(other => other !== text && (told || !reading.asked.has(other)))) beside.set(text, (beside.get(text) ?? 0) + 1);
  }
  placed = placed.filter(({own}) => !reading.asked.has(own.text) || (beside.get(own.text) ?? 0) >= (own.loose ? 2 : 1));
  // No field shows one dye or laser line twice: where it would (WT DAPI, KO DAPI) the part tells samples apart as well.
  const dyes = (text: string) => tokens(text).filter(token => saysColour(token) || token.kind === "number" && isWavelength(token.text)).map(token => fold(token.text));
  if (!reading.count && fields().some(texts => {const all = [...texts].flatMap(dyes);return new Set(all).size < all.length;})) return null;
  if (unsure) {const apart = uneven(placed.map(({file, key, own}) => ({key, colour: own.text.toLowerCase(), here: file < here})));placed = placed.filter(({key}) => !apart.has(setOf(key)));}
  const found = fields(), colours = new Set(placed.map(({own}) => own.text)).size, several = found.filter(own => own.size > 1).length, whole = placed.length / (found.length * colours);
  if (!several) return null;
  const few = Math.min(...placed.map(({file}) => fewIn(sources[file]))), count = ({text}: Value) => {const digits = /\d+$/.exec(text)?.[0] ?? "";return isWavelength(digits) ? 0 : Number(digits);};
  if (unsure && !reading.form && colours > few && (few < FEW || several < 2 || whole < 0.7)) return null;
  // Channels are counted from the first (c0 or c1), and Fiji leaves none out.
  const numbers = unsure ? [...new Set(placed.map(({own}) => count(own)))].sort((a, b) => a - b) : [];
  if (numbers[0] > 1 || placed.some(({own}) => /^C\d/.test(own.text)) && reading.form && numbers.some((number, index) => number !== numbers[0] + index)) return null;
  return {placed, unsure};
}

/** A letter and a number that stand by themselves in a name (C1, w2), not among the counts that software writes (r02c03,
 * W1F001) nor in the place of a well (C03, or C2 beside B2). */
function letters(name: readonly Token[], wells: ReadonlySet<number>): Token[] {
  const written = (index: number) => name[index]?.kind === "number" && name[index - 1]?.kind === "word" && (ACQUISITION.test(name[index - 1].text) || /^r$/i.test(name[index - 1].text));
  return name.filter((token, at) => /^[cw]$/i.test(token.text) && token.kind === "word" && /^[1-9]\d?$/.test(name[at + 1]?.kind === "number" ? name[at + 1].text : "") && !wells.has(token.start) && !(name[at - 1]?.kind === "number" && written(at - 1)) && !written(at + 3));
}
/** How much a part that changes as well could be the colour of a file, as the levels of a `Reading`. A part in which one of the
 * names says WT or KO is the sample; one in which others have a dye may be the colour whatever it says (S6 beside DAPI). */
function couldBe({values}: Stretch, index: number): number {
  const {look} = values[index];
  if (look === "index") return values[index].sure > 3 ? 4 : 2;
  if (look === "none" || values.some(value => value.look === "control")) return 0;
  return values.some(value => value.look === "dye" || value.look === "light") ? 2 : COLOUR.has(look) ? 1 : 0;
}
/** What is a sample in some name of the selection, and therefore in all of them: a protein or a number like a laser line
 * beside a dye (GFP_DAPI: then GFP_H3K4me1 is no image of GFP either), and a folder with a file that says another colour by
 * itself (GFP/DAPI). */
interface Samples {words: ReadonlySet<string>; folders: ReadonlySet<string>}
function samplesOf(sources: readonly Source[], both: readonly boolean[]): Samples {
  const words = new Set<string>(), folders = new Set<string>();
  sources.forEach((source, file) => {
    const {marks} = marksOf(source, both[file]), named = marks.filter(({count}) => !count), folder = unnumbered(source.folders.at(-1) ?? ""), above = nameOf(folder) || Number(isWavelength(folder));
    if (above && named.some(({text, level}) => level >= above && fold(text) !== fold(folder))) folders.add(fold(folder));
    if (marks.some(({level}) => level > 1)) for (const text of [...named.filter(({level}) => level < 2), ...source.name.filter((_, at) => isLine(source.name, at))].map(({text}) => fold(text))) words.add(text);
  });
  return {words, folders};
}
/** A bare number like that of a laser line, which belongs to no word. */
const isLine = (name: readonly Token[], at: number) => name[at].kind === "number" && isWavelength(name[at].text) && name[at - 1]?.kind !== "word";
/** What a file shows in whose name one part could be the colour: that part, the only other colour of the name that is surer (a
 * mark, or the folder), or null where the name does not decide. */
function decided(source: Source, family: Family, index: number, part: ColourPart, both: boolean, samples: Samples): "part" | "folder" | Mark | null {
  const {main, reading: {level, count, form, colours}, stretches} = part, letter = count && level < 2, {name} = source, folder = source.folders.at(-1) ?? "", words = family.stretches.filter(stretch => !stretch.level);
  const holds = (stretch: Stretch, token: Token) => {const {range} = stretch.marked[index];return !!range && token.start < range[1] && token.end > range[0];}, own = (token: Token) => stretches.some(stretch => !stretch.level && holds(stretch, token));
  if (level < 4) {
    if (level < 2 && family.folders.some(folder => !stretches.includes(folder) && couldBe(folder, index) === 2 && folder.values[index].look !== "index")) return null;
    // The picture called merged is none of the colours that the others have there; and a protein or a letter in the name of a
    // merged picture is not surely the one it holds.
    if ([...words, ...family.folders].some(({values}) => values[index].look === "composite" && values.some(({look}) => COLOUR.has(look))) || level < 2 && !form && (wordKind(folder) === "composite" || name.some(({says}) => says === "composite"))) return null;
  }
  // Another part that changes as well and could be the colour as much. What is written on to a count is its name (w1Nuclei).
  if (words.some(stretch => !stretches.includes(stretch) && couldBe(stretch, index) >= level && !(count && !main.level && stretch.cuts[index]?.[0] === main.cuts[index]![1]))) return null;
  if (level > 3) return "part";
  // A letter and a number (C1, w2) alone, beside another one, or beside proteins, may be the sample as well as the channel.
  if (letter && !main.level && isBare(name, own) || level < 2 && letters(name, family.notChannels[index]).some(token => !own(token) && (letter || words.some(stretch => holds(stretch, token))))) return null;
  // Another colour of the name may be that of the image, and the part that changes its sample (GFP cells and RFP cells in DAPI).
  // The name of the image that Fiji writes behind a letter (C1-H2B-GFP_01) may hold any words. A laser line behind a dye is
  // that of the dye (DAPI 405).
  const {marks, pieces} = marksOf(source, both), start = main.level ? 0 : main.cuts[index]![0], plain = name.filter(({says}) => says === "structure" || !letter && says === "colour");
  const weak = [...letter ? [...pieces, ...plain].filter(token => !form || token.start < start) : plain, ...name.filter((_, at) => isLine(name, at) && !(name[at - 1]?.kind === "between" && name[at - 2] && saysColour(name[at - 2])))];
  const one = (level: number) => (token: Token): Mark => ({text: token.text, count: false, level, tokens: [token]}), sample = (token: Token) => own(token) || words.some(stretch => holds(stretch, token) && stretch.values.some(({look}) => look === "control"));
  // A name that stays while the count beside it changes (C1-Cy5, C2-Cy5) is none of that count.
  const beyond = marks.flatMap(mark => mark.tokens.some(sample) ? mark.tokens.filter(token => saysColour(token) && !sample(token)).map(one(mark.level > 3 ? 2 : mark.level)) : [mark]);
  const rivals = new Map<string, {level: number; says: Mark | "folder"}>([...beyond, ...weak.filter(token => !sample(token)).map(one(1))].map(mark => [fold(mark.text), {level: mark.level, says: mark}]));
  const above = letter ? folderSays(folder) : nameOf(folder);
  if (above && !stretches.some(stretch => stretch.level)) rivals.set(fold(folder), {level: above, says: "folder"});
  // Beside a letter that counts, two of them are the stains of the sample (WT_DAPI_GFP_c1).
  if (letter) return rivals.size === 1 ? null : "part";
  // Several (DAPI-GFP-RFP_A01_GFP) are the stains of the sample, and one of them alone says nothing of the image.
  const equal = [...rivals.values()].filter(rival => rival.level >= level);
  if (equal.length) return equal.length === 1 && equal[0].level > level ? equal[0].says : null;
  const elsewhere = stretches.every(stretch => stretch.level) ? samples.folders : level < 2 ? samples.words : null;
  return elsewhere && [...colours.keys()].some(text => elsewhere.has(fold(text))) ? null : "part";
}

/** The reading of the names alone. `unsure`: the sets of files joined by a letter and a number that may count other things;
 * one file that speaks against it takes its whole set apart (`settle`). */
const read = remembered((paths, here): {places: ReadonlyMap<string, Placement>; unsure: string[][]} => {
  const comparison = compare(paths, paths.length), {sources, families, shared} = comparison, unsure: string[][] = [];
  const result = new Map<string, Placement>(), open = new Set(sources.keys()), place = (file: number, key: string, channel: Channel) => {result.set(sources[file].path, {key, ...channel});open.delete(file);};
  const whole = (file: number) => wholeName(sources[file].path);
  const numbered = sources.flatMap(({stem}, file) => {const match = OPERA.exec(stem);return match ? [{file, key: fieldKey(sources[file], [{level: 0, range: [stem.length - 3, stem.length]}], shared), channel: match[1]}] : [];});
  if (new Set(numbered.map(({channel}) => channel)).size > 1) for (const {file, key, channel} of numbered) place(file, key, channelOf(channel, "filename"));

  // A name that counts several channels says none of them, and so does one that lists pictures which are there by
  // themselves (ch00-01 beside ch00 and ch01).
  const there = new Set(sources.map((_, file) => whole(file).toLowerCase())), both = sources.map(source => BOTH.test(source.stem) || LISTED.test(source.stem) && listed(source).some(stem => there.has([...source.folders, stem].join("/").toLowerCase())));
  const samples = samplesOf(sources, both);
  /** The family of each file, the files whose names could say several colours, and the fields that have several. */
  const varied = new Map<number, {family: Family; index: number}>(), torn = new Set<number>(), series = new Set<string>();
  const marked = (file: number, mark: Mark, channel = channelOf(mark.text, "filename")) => place(file, fieldKey(sources[file], mark.tokens.map((token): Cut => ({level: 0, range: [token.start, token.end]})), shared), channel);
  const inFolder = (file: number) => {const {folders, stem} = sources[file];place(file, [...folders.slice(0, -1), tidy(signed(stem))].filter(Boolean).join("/"), folderChannel(folders.at(-1)!)!);};
  for (const family of families) {
    const own = colourParts(sources, family), chosen = new Map<ColourPart, number[]>();
    family.files.forEach((file, index) => {
      varied.set(file, {family, index});
      if (!open.has(file)) return;
      const holds = ({main, reading}: ColourPart) => {const value = main.values[index];
        return isColour(reading, value) && !(value.look === "index" && !main.level && (family.notChannels[index].has(main.cuts[index]![0]) || both[file]));};
      const possible = own.filter(holds), plainly = possible.filter(({reading}) => reading.level > 3), part = possible.length === 1 ? possible[0] : plainly.length === 1 ? plainly[0] : null;
      if (!part) {if (possible.length) torn.add(file);return;}
      const says = decided(sources[file], family, index, part, both[file], samples);
      if (says === "folder") inFolder(file);else if (says && says !== "part") marked(file, says);else if (!says) torn.add(file);
      if (says !== "part") return;
      const members = chosen.get(part);if (members) members.push(index);else chosen.set(part, [index]);
    });
    for (const [part, members] of chosen) {
      const taken = take(comparison, family, part, members, here), sets = new Map<string, string[]>(), fields = new Map<string, Taken[]>();
      for (const own of taken?.placed ?? []) {const field = fields.get(own.key);if (field) field.push(own);else fields.set(own.key, [own]);}
      for (const [key, own] of fields) {
        // The same rest of the name with colours of its own, written in another way, is another series of images.
        const name = own.length > 1 && series.has(key) ? whole(own[0].file) : key;
        for (const {file, colour, level} of own) place(file, name, channelOf(colour.text, level ? "folder" : "filename"));
        if (taken!.unsure) {const set = setOf(key), paths = own.map(({file}) => sources[file].path), files = sets.get(set);if (files) files.push(...paths);else sets.set(set, paths);}
      }
      for (const [key, own] of fields) if (own.length > 1) series.add(key);
      unsure.push(...sets.values());
      // A letter that did not make its set plain names no channel either.
      if (part.reading.count && part.reading.level < 2) for (const index of members) if (open.has(family.files[index])) torn.add(family.files[index]);
    }
  }
  for (const file of torn) if (open.has(file)) place(file, whole(file), UNNAMED);

  // The others say their colour by themselves: with the one word or count that stands alone in the name, else with a stain
  // that is a piece of a longer name (H2B-GFP), else with the folder they lie in.
  const alone: Array<{file: number; key: string; mark: Mark}> = [];
  for (const file of [...open]) {
    // A letter in the place of another word (C01 beside A01) counts no channels.
    const source = sources[file], {family: changing, index} = varied.get(file)!, said = marksOf(source, both[file]), {pieces} = said, marks = said.marks.filter(({count, tokens: [{start}]}) => !count || !changing.notChannels[index].has(start)), plainly = marks.filter(({level}) => level > 3), folder = source.folders.at(-1) ?? "";
    // The number of a channel may stand beside the name of its dye (DAPI_c1), as long as all names have the same.
    const own = marks.length === 2 && marks.some(({count}) => count) ? marks.find(({count, level}) => !count && level > 1) : undefined, mark = marks.length === 1 ? marks[0] : plainly.length === 1 ? plainly[0] : own;
    const whichever = marks.length === 2 && mark === own && changing.stretches.some(({level, values}) => !level && values.some(value => value.look === "index"));
    if (mark && !whichever) alone.push({file, mark: mark === own ? {...own, tokens: marks.flatMap(({tokens: words}) => words)} : mark, key: ""});
    else if (marks.length) place(file, whole(file), UNNAMED);
    else if (new Set(pieces.map(token => token.text.toLowerCase())).size === 1) place(file, whole(file), channelOf(pieces[0].text, "filename"));
    // Beside other folders it was compared with them: then it says a colour only where all of them do.
    else if (folderSays(folder) && (folderSays(folder) > 3 || new Set(changing.folders[0].marked.map(({text}) => text)).size < 2)) inFolder(file);
  }
  // Names written in different ways (GFP_A01, A01_DAPI) are colours of one field when nothing else is left of them. Those
  // written alike were compared, and stay as apart as that left them: only a dye still names its image. A lone letter and a
  // number joins nothing here.
  const used = new Map<string, Map<Family | null, Set<string>>>(), use = (key: string, family: Family | null, text: string) => {const own = used.get(key) ?? new Map<Family | null, Set<string>>();own.set(family, (own.get(family) ?? new Set()).add(text));used.set(key, own);};
  for (const {key, token} of result.values()) use(key, null, token);
  for (const own of alone) {own.key = fieldKey(sources[own.file], own.mark.tokens.map((token): Cut => ({level: 0, range: [token.start, token.end]})), shared);use(own.key, varied.get(own.file)!.family, fold(own.mark.text));}
  for (const {file, key, mark} of alone) if (used.get(key)!.get(varied.get(file)!.family)!.size > 1 || mark.count && mark.level < 4 && (used.get(key)!.size > 1 || isBare(sources[file].name, token => mark.tokens.includes(token)))) place(file, whole(file), !mark.count && mark.level === 2 ? channelOf(mark.text, "filename") : UNNAMED);else marked(file, mark);
  for (const file of [...open]) place(file, whole(file), LISTED.test(sources[file].stem) ? channelOf("image", "user") : UNNAMED);
  return {places: result, unsure};
});

const LISTED = /(?<![\p{L}\d])\(?(c|ch|chan|channel|w)(\d{1,2})((?:\s*[+&,-]+\s*(?:c|ch|chan|channel|w)?\d{1,2})+)\)?(?![\p{L}\d])/iu;
/** The channels that a name lists together (c1-4, c1+c5, DAPI-GFP), as the names of the pictures of each alone. */
function listed({stem, name}: Source): string[] {
  const counted = LISTED.exec(stem);
  if (counted) {
    const [whole, marker, first, rest] = counted, others = rest.match(/\d+/g)!, from = Number(first), to = Number(others[0]);
    const range = others.length === 1 && rest.trim().startsWith("-"), numbers = !range ? [first, ...others] : to > from && to - from < 16 ? Array.from({length: to - from + 1}, (_, index) => String(from + index).padStart(first.length, "0")) : [];
    return numbers.length > 1 ? numbers.map(number => stem.slice(0, counted.index) + marker + number + stem.slice(counted.index + whole.length)) : [];
  }
  const marks = name.flatMap((token, index) => token.says && token.says !== "composite" ? [index] : []);
  for (let at = 0; at + 1 < marks.length; at++) {
    let end = at;
    while (end + 1 < marks.length && marks[end + 1] === marks[end] + 2 && name[marks[end] + 1].kind === "between") end++;
    if (end > at) return marks.slice(at, end + 1).map(index => stem.slice(0, name[marks[at]].start) + name[index].text + stem.slice(name[marks[end]].end));
  }
  return [];
}
/** What the header of a file says, by its path. A file that is not read yet is left out. */
export interface FileFacts {
  /** How many colours the file holds; null when its header does not tell. */
  colours?: number | null;
  /** Its width and height in pixels. */
  size?: readonly [width: number, height: number] | null;
}
const several = (facts: ReadonlyMap<string, FileFacts>, path: string) => (facts.get(path)?.colours ?? 1) > 1;
/** Takes apart the sets joined by a letter alone (C1, w1) that the files themselves speak against: each has to hold one
 * colour, and the files of a field one width and height. */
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
    const plain = fits && all.every(path => {const colours = facts.get(path)?.colours;return colours === undefined || colours === 1;});
    if (!plain) for (const path of set) result.set(path, unread(path));
  }
}
/** The field that a picture of several colours belongs to: that of the pictures it lists (c1-4 beside c1 to c4), or the one
 * that is left of its name without the word that calls it merged. Null when none of them is there. */
function fieldOf(source: Source, places: ReadonlyMap<string, Placement>, shared: ReadonlySet<string>): string | null {
  const plain = (folders: readonly string[], stem: string) => [...folders, tidy(stem).toLowerCase()].join("/"), keys = new Map([...places].map(([path, {key}]) => {const {folders, stem} = splitPath(path);return [plain(folders, stem), key];}));
  const single = listed(source).map(stem => keys.get(plain(source.folders, stem)));
  if (single.length) return new Set(single).size === 1 ? single[0] ?? null : null;
  const words = source.name.filter(token => token.says === "composite"), folder = source.folders.at(-1) ?? "", fields = new Set([...places.values()].map(({key}) => key));
  const key = words.length === 1 ? fieldKey(source, [{level: 0, range: [words[0].start, words[0].end]}], shared) : !words.length && wordKind(folder) === "composite" ? [...source.folders.slice(0, -1), tidy(signed(source.stem))].join("/") : null;
  return key !== null && fields.has(key) ? key : null;
}
/** Reads the names of one selection: the field and the colour of every file. `absent`: names of the same selection that are
 * not to be placed (a file that cannot be read, a copy, one that was taken out); they are compared as well, so one broken
 * file changes nothing. */
export function readNames(paths: readonly string[], facts: ReadonlyMap<string, FileFacts> = new Map(), absent: readonly string[] = []): Map<string, Placement> {
  const own = new Set(paths), single = paths.filter(path => !several(facts, path)), pictures = paths.filter(path => several(facts, path)), others = absent.filter(path => !own.has(path));
  // A picture named after others that are there (c1-4, DAPI-GFP) says nothing about them; any other name does.
  const there = new Set([...paths, ...others].map(path => wholeName(path).toLowerCase())), compared = pictures.filter(path => {const source = compare([path]).sources[0];return !listed(source).some(stem => there.has([...source.folders, stem].join("/").toLowerCase()));}), {places, unsure} = read([...single, ...compared, ...others], single.length), {shared} = compare(paths);
  const result = new Map(single.map(path => {const place = places.get(path)!;return [path, place.token === "image" && facts.get(path)?.colours === 1 ? unread(path) : {...place}];}));
  settle(result, unsure, facts);
  // Only files that hold one colour each are put together. One with several is shown beside its field, or it is one itself.
  const beside = new Map(pictures.map(path => [path, fieldOf(compare([path]).sources[0], result, shared)]));
  for (const path of pictures) {const key = beside.get(path);result.set(path, key ? {key, ...channelOf(splitPath(path).stem, "filename"), composite: true} : unread(path));}
  // A field that keeps no text of its own (DAPI.tif, GFP.tif) is called after its colours.
  const nameless = [...result.values()].filter(({key}) => !key), taken = new Set([...result.values()].map(({key}) => key)), called = nameless.filter(({composite}) => !composite).map(({stain, label, token}) => stain ?? label ?? token).slice(0, 4).join("-");
  let name = called;
  for (let again = 2; taken.has(name); again++) name = `${called}-${again}`;
  for (const place of nameless) place.key = name;
  // An image that says no colour is not one of the field that has its name (A01 beside A01_DAPI, A01_GFP).
  const named = new Set([...result.values()].filter(({evidence, composite}) => evidence !== "user" && !composite).map(({key}) => key)), counts = new Map<string, number>();
  for (const {key} of result.values()) counts.set(key, (counts.get(key) ?? 0) + 1);
  for (const [path, place] of result) if (place.evidence === "user" && (named.has(place.key) || several(facts, path) && counts.get(place.key)! > 1)) place.key = path.replaceAll("\\", "/");
  return new Map(paths.map(path => [path, result.get(path)!]));
}
/** A file as an image of its own, whatever its name says. */
export const unread = (path: string): Placement => ({key: wholeName(path), ...UNNAMED});
