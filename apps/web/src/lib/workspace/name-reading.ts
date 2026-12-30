/**
 * Which part of the names is the colour, and so which files are the colours of one field.
 *
 * The names of one selection are compared (name-parts.ts). Files whose names are the same but for one part are the
 * colours of one field when that part looks like a colour: a dye or a filter, a word that stands in a dye's place, a
 * number counted by a channel marker. A number alone, a condition or a position never joins files, and where the names do
 * not decide it every file stays apart: two samples taken for two colours of one field are seen by nobody.
 *
 * A name says its colour once. A sample may be called like a stain (GFP cells, an NCL knock-out), so where two parts of a
 * name could be the colour, whatever they are written with, the file stays apart, unless one of them is plainly the
 * channel (`ch00`). A part could be the colour by its look alone: images that are missing never make it surer. A letter
 * and a number (C1, w1) may be a control or a well as well as a channel: they join files only where every field of the set
 * has the same partners.
 */
import {isAntibody, isNuclei, ACQUISITION, CARRIER, CHANNEL_MARKER, COUNTED, OTHER_MARKER, UNIT, isControl, isPlainLight, isProcessing, isWavelength, stainIn, stainOf, wordKind} from "./channel-words";
import {GAP, layoutOfAll, layouts, partTokens, parts, signed, span, splitPath, tokens, type Cut, type Layout, type Part, type Range, type Token} from "./name-parts";

/** The colour of one file and the field it belongs to. */
export interface Placement {
  /** The same for all files of one field, and for no others. */
  key: string;
  /** What is left of the name once the colour, the height and the time are taken out; of the last folder, where nothing is. */
  name: string;
  /** The folders and the name without the same, from the outermost: what a sample can be called by (experiment-reading.ts). */
  rest?: readonly string[];
  /** The part of the name that says the colour, as it is written; null where the name says none. */
  colour: string | null;
  /** The same for one colour, however it is written (Hoechst 33342, hoechst33342). */
  token: string;
  /** The stain, only where that part names one. */
  stain: string | null;
  /** False where the name may be that of another place as well: a letter and a number (WT_c1), a protein, a structure or a plain
   * colour with no dye among the others of its place (GFP_1, RFP_1), a word that nobody knows (KRAS beside DAPI), a channel that
   * may be one of a slide (Channel 1/3), a number that goes with the colour (1_DAPI, 2_GFP), and an identifier that no other
   * file has. */
  sure: boolean;
  /** A picture that lays the colours of the field over each other. */
  overlay?: true;
  /** A picture whose name calls it merged: it shows more than the colour that the name may say. */
  merged?: true;
}
type Colour = Pick<Placement, "colour" | "token" | "stain" | "sure" | "rest">;

const INDEX = /^(?:c|ch|chan|channel|chs|w|wv|wave|wavelength|lambda|\u03bb)[ _-]?\d+$/i;
/** The colour that a text of a name says. */
export function colourOf(text: string, sure = true): Colour {
  const plain = text.normalize("NFKC").trim().toLowerCase(), compact = plain.replace(/[\s_.-]+/g, "");
  const known = INDEX.test(plain) || /^[a-z0-9]+$/.test(compact) && (stainOf(compact) || wordKind(plain));
  return {colour: text.trim().slice(0, 120).replace(/[\ud800-\udbff]$/, ""), token: known ? compact : plain, stain: stainIn(text)?.stain ?? null, sure};
}
const UNNAMED: Colour = {colour: null, token: "", stain: null, sure: true};

/** How surely a number counts channels.
 *  - 4: plainly the channel, also beside another part that could be the colour: `ch00`, `w1` before an identifier or behind
 *    a well and a site, the count of a row as only software writes it (`T0001_Z0001_C01`, `c1xy01t01`).
 *  - 3: a lone letter that only software writes so: on to the count of a plane or a time (`z1c1`), behind one with zeros
 *    (`t0001_c0001`), or with the name of its wave written on to it (`w1LaminB`).
 *  - 2: a lone letter as software writes it, and people as well: `C1-exp1`, `s1_w1`.
 *  - 1: any other lone letter (`A01_c1`). Of these three the other names of the set have to make it plain.
 *  - 0: it counts something else. */
type Sure = 0 | 1 | 2 | 3 | 4;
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
function channelIndex(name: readonly Token[], at: number): Sure {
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
    if (after === at + 1 && (name[after]?.text.length ?? 0) > 1) return 3;
    // Behind anything but a well or a site it is a week (mouseA_w1).
    return endsName(name, at) ? site ? 2 : Number(counts(before, /^[a-p]$/i)) as Sure : 0;
  }
  // r02c03 is a well (row and column); of two such marks with something between them, the last counts channels.
  if (before === at - 2 && counts(before, /^r$/i)) return 0;
  for (let next = after + 2; next < name.length; next++) if (counts(next, /^c$/i)) return 0;
  const axes = name.flatMap((_, index) => index !== at && counts(index, ACQUISITION) ? [index] : []);
  // C01, set apart, with the counts of its fields, planes or times behind it, is a well (C01_f02_z0, T001_C01_Z002).
  if (word.text === "C" && /^(?:0[1-9]|1\d|2[0-4])$/.test(number.text) && axes.some(index => index > at + 2) && !axes.includes(at + 2) && name[at - 2]?.kind !== "number") return 0;
  const apart = (index: number) => name[index]?.kind === "between" ? 3 : 2;
  // Written on to another count (c1xy01t01), or in a row of them behind one with zeros (Z00_C1_T0), which S6 and p62 have not.
  const last = at - apart(at - 2), chained = axes.includes(at - 2) || axes.includes(at + 2) || axes.includes(last) && /^0\d/.test(name[last].text) && (axes.includes(at + apart(at + 1)) || axes.includes(last - apart(last - 2)));
  // Set apart from the others, it is plainly the channel only at their end, and in a name that says no dye (T0001_Z0001_C01).
  const plainly = axes.includes(at - 2) || axes.includes(at + 2) || !name.some(({says}) => says === "dye" || says === "light") && name.slice(at + 1).every(({kind, text}) => kind !== "known" && (kind !== "word" || ACQUISITION.test(text) || MADE.test(text)));
  if (axes.length > 1 && (/^0/.test(number.text) || chained && axes.some(index => /^0\d/.test(name[index].text)))) return plainly ? 4 : 3;
  // ZEN writes the place of a tile behind the channel (b0c1x0-1024y0-1024).
  const written = (index: number) => counts(index, WRITTEN_ON) || counts(index, /^x$/i) && name.some((_, other) => counts(other, /^y$/i));
  if ((before === at - 2 && written(before) || after === at + 1 && written(after + 1)) && name.slice(at + 1).every(({kind, text}) => kind === "number" || kind === "between" || kind === "id" || kind === "word" && (ACQUISITION.test(text) || MADE.test(text)))) return 3;
  // Fiji names the channels it splits C1-, C2-… in front of the name of the image, which starts with a word (also 2DG). It writes no
  // zeros and no two digits, and an image that is named after one stain is no image of several: C01-DAPI and C1-DAPI are a well and its stain.
  const [title, more] = [name[at + 2], name[at + 3]];
  if (/^[1-9]$/.test(number.text) && !((title?.says === "dye" || title?.says === "protein" && endsName(name, at + 2)) && name.filter(({says}) => says === "dye" || says === "protein").length === 1) && (word.text === "C" || at === 1) && name[at + 1]?.text === "-" && (title?.kind === "word" || title?.kind === "known" || title?.kind === "number" && more?.kind === "word" && !UNIT.test(more.text))) return 2;
  return !endsName(name, at) ? 0 : !counts(before, ACQUISITION) ? 1 : /^0/.test(number.text) && /^0\d/.test(name[before].text) && counts(before, /^(?:t|z|xy)$/i) ? 3 : 2;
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
interface Value {text: string; look: Look;
  /** How surely an `index` counts channels; for a `line` 2 when it is said in full (405nm). */
  sure: Sure;
  /** Written in several pieces that stand apart like the parts around it (KO_GFP beside DAPI): perhaps not one name. */
  loose: boolean;
  /** One known name that stands by itself, no piece of a longer one (GFP, not H2B-GFP or GFP-NLS). */
  alone: boolean;
  /** A lone letter with a number that does not count channels in this name (C1 in C1-2). */
  letter: boolean;
  /** WT, KO or a sign stands behind it: what was changed in the sample (NCL_KO_1), or which cells are meant (GFP_neg_1), unless
   * other names have a dye there. */
  changed: boolean}
const NONE: Value = {text: "", look: "none", sure: 0, loose: false, alone: false, letter: false, changed: false};

const GAPS = ["_", " ", ".", "-"], gapOf = (text: string) => GAPS.find(gap => text.includes(gap)) ?? text;
/** The separator that sets the parts of a name apart: the one it has most often. */
function usualGap(name: readonly Token[]): string | undefined {
  const gaps = name.filter(({kind}) => kind === "between").map(({text}) => gapOf(text)), often = (gap: string) => gaps.filter(own => own === gap).length;
  return [...new Set(gaps)].sort((a, b) => often(b) - often(a) || GAPS.indexOf(a) - GAPS.indexOf(b))[0];
}
/** The words that say what a sign does: which cells have the protein. */
const SIGN = /^(?:pos|neg|positive|negative|\u967d\u6027|\u9670\u6027)$/i;
/** Whether a sign is written on to a word, or on to the number behind it (RFP+, CD4-, GFP(+), +GFP, GFPpos, Ki67neg): it names the cells that have the
 * protein or have it not, a group of cells and never the colour of an image. A plus between two words joins them
 * (DAPI+GFP), and `pos1` is a position. Two hyphens are a separator only in a name that has them again (WT--GFP--1). */
function hasSign(name: readonly Token[], from: number, to: number): boolean {
  const [before, after, more] = [name[from - 1], name[to + 1], name[to + 2]];
  if (after?.kind === "between" ? /^\(?[+\u2212\u00b1\u207a\u207b]/.test(after.text) && !(after.text === "+" && more && more.kind !== "number") || after.text === "--" && name.filter(({text}) => text === "--").length < 2 : !!after && SIGN.test(after.text) && !(/^pos$/i.test(after.text) && more?.kind === "number")) return true;
  return before?.kind === "between" && (before.text.endsWith("\u2212") || /(?:^|[_ .(])\+$/.test(before.text) && (from === 1 || before.text.length > 1));
}
/** The word behind a stain when it says that the stain is the sample's: stained with nothing else (DAPI only), or a sample
 * without the protein (NCL-KO_1, UBF KD). In `pos1` it is a position. Set apart like all parts of the name (NCL_KO_1, GFP_neg_1),
 * it says so of a protein alone. */
function saidOf(name: readonly Token[], at: number): string | null {
  const gap = name[at + 1]?.kind === "between" ? name[at + 1].text : "", behind = gap ? at + 2 : at + 1, next = name[behind];
  return next?.kind === "word" && !(OTHER_MARKER.test(next.text) && name[behind + 1]?.kind === "number") && (/^(?:only|alone)$/i.test(next.text) || (isControl(next.text) || SIGN.test(next.text)) && (name[at].says === "structure" || name[at].says === "protein" && SIGN.test(next.text) || gapOf(gap) !== usualGap(name))) ? next.text.toLowerCase() : null;
}
/** Whether the tokens from `from` to `to` stand by themselves. Written on to another word (siGFP, but not 63xGFP), bound to it in
 * another way than the parts of the name are set apart (H2B-GFP_1, NCL KD_1), or in front of what carries the colour (red
 * cells), they are a piece of a longer name. */
function standsAlone(name: readonly Token[], from: number, to: number): boolean {
  // What is counted (B01, s1, cell 1) is a place, a unit (63x) belongs to its number, and another colour (DAPI-blue) is one.
  const usual = usualGap(name), counts = (at: number) => name[at + 1]?.kind === "number" ? name[at].text.length < 2 || OTHER_MARKER.test(name[at].text) || COUNTED.test(name[at].text) : name[at + 2]?.kind === "number" && COUNTED.test(name[at].text);
  const isWord = (at: number) => name[at]?.kind === "word" && !counts(at) && !(UNIT.test(name[at].text) && name[at - 1]?.kind === "number");
  const bound = (step: 1 | -1, edge: number) => name[edge + step]?.kind === "between" ? /^[-_ +]$/.test(name[edge + step].text) && gapOf(name[edge + step].text) !== usual && isWord(edge + 2 * step) : isWord(edge + step);
  return !bound(-1, from) && !bound(1, to) && !CARRIER.test(name[name[to + 1]?.kind === "between" ? to + 2 : to + 1]?.text ?? "");
}
/** What a number with a unit says: a wavelength, an exposure, or an amount or a time that tells fields apart. A wavelength said
 * in full (405nm, ex405) is `sure`; a bare number may be that of an animal as well. */
const amount = (number: string, unit: string): Look => unit === "nm" && /^[3-8]\d\d$/.test(number) ? "line" : /^(?:ms|msec)$/i.test(unit) ? "setting" : "place";
/** Reads one stretch: its text, its tokens and the marker before its number, in the name they belong to. */
function valueOf(whole: string, text: string, own: readonly Token[], marker: Token | null, name: readonly Token[]): Value {
  const pieces = own.filter(token => token.kind !== "between" && token.kind !== "id");
  if (!pieces.length) return NONE;
  const at = (token: Token) => name.findIndex(other => other.end >= token.end), last = pieces.at(-1)!, first = marker ?? pieces[0], after = name[at(last) + 1];
  // With the marker that is written on to it, as the name has both.
  const written = marker ? whole.slice(marker.start, marker.end) + text : text;
  let changed = false;
  const value = (look: Look, loose = false): Value => ({text, look, sure: 0, loose, alone: pieces.some(({says}) => says) && standsAlone(name, at(pieces[0]), at(last)), letter: false, changed});
  if (last.kind === "number" && pieces.length + (marker ? 1 : 0) < 3) {
    // The word that counts may stand apart from its number (Channel 1).
    const end = at(last), apart = first === last && name[end - 1]?.kind === "between" && name[end - 2]?.kind === "word" && CHANNEL_MARKER.test(name[end - 2].text), sure = first === last && !apart ? 0 : channelIndex(name, end);
    if (sure) return {...value("index"), text: apart ? whole.slice(name[end - 2].start, last.end) : written, sure};
    if (first.kind === "word" && first !== last && (OTHER_MARKER.test(first.text) || COUNTED.test(first.text) || first.text.length === 1)) return {...value("place"), letter: namesSample(name, at(last))};
    // Filters are given by their excitation and emission (ex488em525). A small number counts experiments or embryos (Ex1, Em2).
    if (first !== last && /^(?:ex|exc|em|emi|bp|lp)$/i.test(first.text)) return {...value(isWavelength(last.text) ? "line" : Number(last.text) < 300 ? "place" : "setting"), sure: 2, text: written};
    if (after && after.kind !== "between" && after.kind !== "number") return {...value(amount(last.text, after.text)), sure: 2};
  }
  if (pieces.length === 2 && pieces[0].kind === "number" && UNIT.test(last.text)) return {...value(amount(pieces[0].text, last.text)), sure: 2};
  if (pieces.some(token => token.says === "composite")) return value("composite");
  const words = pieces.filter(token => token.kind === "word"), numbers = pieces.filter(token => token.kind === "number");
  const around = [name[at(pieces[0]) - 1], after].filter(token => token?.kind === "between").map(token => token.text);
  const loose = own.some((token, index) => token.kind === "between" && index > 0 && index < own.length - 1 && !(own[index - 1].says && own[index + 1].says) && (!around.length || around.includes(token.text)));
  // An amount in it (PI_100nM_A4GFP, GFP 24h) is what was done to the sample. A sign says which of its cells are meant.
  if (own.some((token, index) => token.kind === "number" && own[index - 1]?.kind !== "word" && own[index + 1]?.kind === "word" && UNIT.test(own[index + 1].text) && amount(token.text, own[index + 1].text) === "place")) return value("place");
  if (pieces.some(token => token.kind !== "number") && hasSign(name, at(pieces[0]), at(last))) {changed = true;return value("other");}
  const kind = (["dye", "protein", "light"] as const).find(says => pieces.some(token => token.says === says));
  const said = pieces.some(token => token.says && token.says !== "composite") ? saidOf(name, at(last)) : null;
  changed = !!said && (!kind && last.says === "structure" || kind === "protein" && SIGN.test(said)) && after?.kind === "between" && gapOf(after.text) === usualGap(name) && !/^(?:only|alone)$/.test(said);
  if (words.some(token => isControl(token.text)) || said && !changed) return value("control");
  // A stain with the count of its images (DAPI 2) tells fields apart, as long as the number is none of its name (SYTO 13,
  // BODIPY 493).
  if (kind && last.kind === "number" && pieces.at(-2)?.says && last.start > pieces.at(-2)!.end && Number(last.text) < 300 && !wordKind(text)) return value("place");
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

/** Whether some of the texts are plainly images of a colour: then the others in their place are images, too. */
const holdsImages = (values: readonly Value[]) => values.some(({look, text}) => look === "dye" || look === "light" && isPlainLight(text));
const lookOf = ({look, changed}: Value, images: boolean): Look => changed && !images ? "control" : look;

interface Source {path: string; folders: readonly string[]; stem: string; name: readonly Token[];
  /** Where the name counts heights and times. */
  counts: readonly Cut[]}
/** A part of the names of a family of files, with what each file has there. `level` 0 is the file name, 1 its folder. */
interface Stretch {level: number; values: Value[]; cuts: Array<Range | null>;
  /** The same with the marker of a number, whatever it counts (s1, rc2). */
  marked: Array<{text: string; range: Range | null}>}
/** The looks of all that stands in one part: asked for every file, and found once. */
const LOOKS = new WeakMap<Stretch, ReadonlySet<Look>>();
function looksOf(stretch: Stretch): ReadonlySet<Look> {
  let known = LOOKS.get(stretch);
  if (!known) {const images = holdsImages(stretch.values);known = new Set(stretch.values.map(value => lookOf(value, images)));LOOKS.set(stretch, known);}
  return known;
}
/** Files whose names are written alike, with the parts in which they differ, and the whole names of their folders. */
interface Family {files: number[]; stretches: Stretch[]; folders: Stretch[];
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
  const value = valueOf(text, text.slice(at.start, at.end), partTokens(row, part), marker, name), whole: Range = [marker ? marker.start : at.start, at.end];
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
    return [text, {value: own ? folderValue(valueOf(text, own, name.filter(token => token.start >= from), null, name)) : NONE, range: own ? range : null, text: own}];
  })), at = folders.map(folder => read.get(folder)!);
  return {level, values: at.map(({value}) => value), cuts: at.map(({range}) => range), marked: at.map(({text, range}) => ({text, range}))};
}
/** The parts in which the folders of some files differ. Folders written in different ways are compared as whole names. */
function folderStretches(folders: readonly string[], level: number): Stretch[] {
  const texts = [...new Set(folders)], row = new Map(texts.map((text, index) => [text, index]));
  if (texts.length < 2) return [];
  const layout = layoutOfAll(texts.map(tokens));
  if (!layout) return [folderNames(folders, level)];
  const order = new Map(layout.names.map((name, index) => [name, index]));
  const at = folders.map(folder => order.get(row.get(folder)!)!);
  return stretchesOf(texts, layout, texts.map(tokens), level).map(({values, cuts, marked}) => ({level, values: at.map(index => values[index]), cuts: at.map(index => cuts[index]), marked: at.map(index => marked[index])}));
}
function notChannels(layout: Layout): Array<ReadonlySet<number>> {
  const found = layout.rows.map(() => new Set<number>()), width = layout.rows[0]?.length ?? 0;
  for (let column = 0; column + 1 < width; column++) {
    const words = layout.rows.map(row => row[column]?.kind === "word" && row[column + 1]?.kind === "number" && row[column]!.end === row[column + 1]!.start ? row[column]!.text : "");
    // C01 to C12 are the wells of a row: nobody has ten channels.
    const numbers = words.map((word, row) => word === "C" ? layout.rows[row][column + 1]!.text : ""), row12 = numbers.some(text => /^0[1-9]$/.test(text)) && numbers.some(text => /^(?:1\d|2[0-4])$/.test(text));
    // Where a name is that of a dye right behind the count (C1-DAPI, C1-EdU), the count is that of a sample in all of them.
    const stained = layout.rows.some((row, at) => numbers[at] && row[column + 2]?.text === "-" && row[column + 3]?.says === "dye" && row.filter(token => token?.says === "dye" || token?.says === "protein").length === 1);
    // Beside the count of a time or a plane (t1, z1) a `c` stays a channel, unless the names are nothing but this.
    if (!row12 && !stained && !words.some(word => word && !CHANNEL_MARKER.test(word) && (!OTHER_MARKER.test(word) || /^[A-P]$/.test(word) || width === 2))) continue;
    words.forEach((word, row) => {if (/^c$/i.test(word)) found[row].add(layout.rows[row][column]!.start);});
  }
  return found;
}
/** The stretches of a name, where a height or a time is no more than a separator: a picture without one is not written in another
 * way for that (A01_BF beside A01_DAPI_z01). */
const uncounted = ({name, counts}: Source): readonly Token[] => {
  const own = counts.flatMap(({level, range}) => !level && range ? [range] : []);
  return own.length ? name.map(token => own.some(([start, end]) => token.start >= start && token.end <= end) ? {...token, kind: "between" as const} : token) : name;
};
/** The files in families: as deep in folders, and written alike. */
function familiesOf(sources: readonly Source[]): Family[] {
  const depths = new Map<number, number[]>();
  sources.forEach(({folders}, file) => {const members = depths.get(folders.length);if (members) members.push(file);else depths.set(folders.length, [file]);});
  return [...depths].flatMap(([depth, members]) => {
    const stems = members.map(file => sources[file].stem), names = members.map(file => sources[file].name);
    return layouts(members.map(file => uncounted(sources[file]))).map(layout => {
      const files = layout.names.map(index => members[index]);
      const above = Array.from({length: depth}, (_, index) => files.map(file => sources[file].folders.at(-index - 1)!));
      return {files, stretches: [...stretchesOf(stems, layout, names, 0), ...above.flatMap((names, index) => folderStretches(names, index + 1))],
        folders: above.map((names, index) => folderNames(names, index + 1)), notChannels: notChannels(layout)};
    });
  });
}

/** The identifiers that several names hold: each is that of a field, while one of its own says nothing. Written on to the
 * number of a wave (w1 in MetaXpress), it is that of the file, also where a corrected copy lies in another folder. */
function identifiers(sources: readonly Source[]): Set<string> {
  const seen = new Set<string>(), shared = new Set<string>();
  for (const {name} of sources) name.forEach(({kind, text}, at) => {
    if (kind !== "id" || name[at - 1]?.kind === "number" && /^w$/i.test(name[at - 2]?.text ?? "")) return;
    const id = text.toLowerCase();(seen.has(id) ? shared : seen).add(id);
  });
  return shared;
}
/** Some names laid over each other. */
interface Comparison {sources: Source[]; families: Family[]; shared: ReadonlySet<string>}

const [HEAD, TAIL, TAILS, IN_FRONT, BEHIND] = [`^[${GAP}]+`, `[${GAP}]$`, `[${GAP}]+$`, `[${GAP}]+([)\\]}])`, `([([{])[${GAP}]+`].map((what, index) => new RegExp(what, index > 2 ? "g" : ""));
/** A text without some of its stretches, nor the separators and empty brackets that these leave behind. A sign is no
 * separator (Dox-_DAPI: Dox-). */
function cutOut(text: string, ranges: readonly Range[]): string {
  let kept = "", at = 0;
  const add = (piece: string) => {kept += !kept || TAIL.test(kept) ? piece.replace(HEAD, "") : piece;};
  for (const [start, end] of [...ranges].sort((a, b) => a[0] - b[0])) {add(text.slice(at, Math.max(at, start)));at = Math.max(at, end);}
  add(text.slice(at));
  return kept.replace(IN_FRONT, "$1").replace(BEHIND, "$1").replace(/\(\)|\[\]|\{\}/g, "").replace(TAILS, "");
}
/** What is left of a path once some stretches are taken out of it, with the heights and times, and with the marks that go
 * with them: the marker left in front of a colour (wv UV - DAPI), the unit of a wavelength or an exposure (405nm, 50ms) and
 * identifiers of its own. A stain that the name holds elsewhere stays: it is the sample's (NCL-KO_1_NCL). */
function leftOf({folders, stem, name, counts}: Source, cuts: readonly Cut[], shared: ReadonlySet<string>): Pick<Placement, "key" | "name" | "rest"> {
  const at = (level: number) => [...cuts, ...counts].flatMap(({level: own, range}) => own === level && range ? [range] : []);
  const extra: Range[] = name.filter(token => token.kind === "id" && !shared.has(token.text.toLowerCase())).map(token => [token.start, token.end]);
  for (const {level, range} of cuts) {
    if (level || !range) continue;
    const own = name.findIndex(token => token.start === range[0]), before = name[own - 1]?.kind === "between" ? name[own - 2] : name[own - 1], unit = name.find(token => token.start === range[1]);
    if (unit?.kind === "word" && /^(?:nm|ms|msec)$/i.test(unit.text)) extra.push([unit.start, unit.end]);
    if (before?.kind === "word" && before.text.length > 1 && CHANNEL_MARKER.test(before.text)) extra.push([before.start, before.end]);
  }
  const hyphens = (text: string) => text.replaceAll("\u2212", "-"), above = folders.map((folder, index) => {const own = at(folders.length - index);return own.length ? hyphens(cutOut(signed(folder), own)) : folder;}).filter(Boolean);
  // A name that is nothing but an identifier and a colour is that of the field the identifier names.
  const left = cutOut(signed(stem), [...at(0), ...extra]) || (name.find(token => token.kind === "id")?.text ?? "");
  return {key: [...above, left.normalize("NFKC").split(/[-_ .]+/).filter(Boolean).join("-")].filter(Boolean).join("/").normalize("NFKC"), name: hyphens(left) || (above.at(-1) ?? ""), rest: [...above, hyphens(left)].filter(Boolean)};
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
/** `counts`: only the counts of a part, or only what else stands there. */
function readingOf(stretch: Stretch, counts?: boolean): Reading | null {
  const held = counts === undefined ? stretch.values : stretch.values.filter(value => (value.look === "index" || value.letter) === counts);
  const values = [...new Map(held.filter(value => value.look !== "none").map(value => [`${value.look} ${value.text}`, value])).values()], images = holdsImages(values), as = (look: Look) => values.filter(value => lookOf(value, images) === look);
  const reading = (level: Reading["level"], count: boolean, ...groups: Value[][]): Reading => {const own = groups.flat();
    return {level, count, form: count && own.every(value => value.sure > 1), colours: new Map(own.map(value => [value.text, value])), asked: new Set(own.filter(({look, loose}) => look === "word" || look === "place" || !count && look === "index" || loose).map(value => value.text))};};
  // Beside other numbers a number like 350 or 470 is one of theirs, that of an image or an animal, and no laser line; and
  // round ones alone (300nm, 350nm, 400nm) are the sizes of something.
  const round = as("line").every(value => Number(/\d+/.exec(value.text.normalize("NFKC"))) % 50 === 0), lines = as("line").filter(value => !(as("number").length && isWavelength(value.text)) && !round), counted = as("index"), sure = Math.min(...counted.map(value => value.sure));
  const [plain, words] = as("control").length ? [[], []] : [[...as("structure"), ...as("colour")], as("word")], named = [...as("dye"), ...as("protein"), ...as("light"), ...lines];
  // C1 beside C1-2: the letter stands for the sample, of which these are the images. One odd name among many does not say so.
  const letters = held.filter(value => value.letter).length;
  if (counted.length > 1 && (sure > 3 || letters * 20 <= held.length - letters)) return reading(sure > 3 ? 4 : 1, true, counted);
  if (images) {
    // A word or a count that stands in the place of a dye or a kind of light is another colour. So is a name like p53 or H3,
    // which looks like a position or a time, when no other position stands there.
    const places = as("place"), protein = places.length === 1 && !as("control").length && /^(?:\p{L}{1,2}[1-9]\d+|\p{Lu}[1-9])$/u.test(places[0].text) ? [{...places[0], loose: true}] : [];
    if (named.length + plain.length + words.length + protein.length + counted.length > 1) return reading(2, false, named, plain, words, protein, counted);
  }
  const nuclei = values.filter(({text}) => isNuclei(text) || /^dna$/i.test(text)), antibodies = values.filter(({text}) => isAntibody(text));
  if (nuclei.length && antibodies.length && nuclei.length + antibodies.length === values.length) return {...reading(2, false, nuclei, antibodies), asked: new Set()};
  // So are the symbols of proteins (核 beside 53BP1, GFAP), which are asked for like those beside a dye. A word (Axon, Ground_Truth) may be a
  // drawing.
  const unknown = values.filter(value => !nuclei.includes(value));
  if (nuclei.length && unknown.length && unknown.every(value => value.look === "word" && /^[^\s_]*(?:\d|\p{Lu}[^\s_]*\p{Lu})[^\s_]*$/u.test(value.text) || antibodies.includes(value))) return reading(2, false, nuclei.map(value => ({...value, look: "structure" as const})), unknown);
  // A part in which one of the names says WT, DMSO or KO is the sample.
  if (as("control").length) return null;
  // A picture called merged says that the part names colours.
  if (as("composite").length && named.length + plain.length + words.length > 1) return reading(1, false, named, plain, words);
  // Without a dye a construct may stand there (H2B-GFP, LaminA-RFP): only names that stand by themselves are colours.
  const alone = named.filter(value => value.look !== "protein" || value.alone && !!wordKind(value.text)), level = alone.some(value => value.look === "light" || value.look === "line" && value.sure > 1) ? 2 : 1;
  if (alone.length > 1) return reading(level, false, alone, words.length ? [] : plain);
  if (values.map(value => value.text.toLowerCase()).sort().join("") === "bgr") return reading(1, false, values.map(value => ({...value, look: "colour" as const})));
  // Red, green and blue together are what a picture was split into, also one that is called merged.
  const split = plain.map(value => value.text.toLowerCase()).sort().join(" ") === "blue green red";
  return alone.length + plain.length > 1 && values.length === alone.length + plain.length + as("composite").length && plain.every(value => value.alone) ? reading(split ? 2 : 1, false, alone, plain) : null;
}

/** How a part may be read. Counts and dyes that stand in it are colours of one field, unless they never share one: then the
 * names are written in two ways (3TG1_C1 in one folder, SOD1-DAPI in another). */
function readingsOf(sources: readonly Source[], {files}: Family, main: Stretch): Reading[] {
  const is = (value: Value) => value.look === "index" || value.letter, own = (read: Array<Reading | null>) => read.filter(reading => reading !== null);
  if (!looksOf(main).has("index") || !holdsImages(main.values)) return own([readingOf(main)]);
  const rest = (index: number) => {const {folders, stem} = sources[files[index]], [start, end] = main.level ? [0, 0] : main.cuts[index]!;return [...folders.slice(0, main.level ? -main.level : undefined), stem.slice(0, start), stem.slice(end)].join("\u0000");};
  const counted = new Set(main.values.flatMap((value, index) => is(value) ? [rest(index)] : []));
  return main.values.some((value, index) => value.look !== "none" && !is(value) && counted.has(rest(index))) ? own([readingOf(main)]) : own([readingOf(main, true), readingOf(main, false)]);
}
/** Whether a value is one of the colours of a reading. The same text may count channels in one name and samples in another. */
const isColour = (reading: Reading, value: Value) => reading.colours.has(value.text) && (!reading.count || value.look === "index");
const saysColour = (token: Token) => token.says === "dye" || token.says === "protein" || token.says === "light" || !!stainOf(token.text);
/** A name that counts several channels (c1+2, C1--C2): the file holds them all. A well before a channel (C01-ch00, C01-c1) is
 * written in another way than it. */
const BOTH = /(?<![\p{L}\d])\(?(c|ch|chan|channel|w|C|CH|Ch|Chan|Channel|W)\d{1,2}\s*(?:[+&]\s*\1?|[-,]+\s*\1)\d/u;
/** A colour that one name states with a word or a count that stands by itself. */
interface Mark {text: string; count: boolean; level: number; tokens: Token[]}
/** What a name could say of its colour. A count beside a name is one mark with it (w1_DAPI), and so are a name written twice side
 * by side (Cy3 - Cy3) and an antibody with its dye (NCL-Alexa488). `pieces`: stains that are a piece of a longer name (H2B-GFP). */
interface Said {marks: Mark[]; pieces: Token[]}
function marksOf({name, stem}: Source, both: boolean): Said {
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
    if (!saysColour(token) || saidOf(name, index) || hasSign(name, index, index) || token.says === "light" && (/^(?:epi)?fluo/i.test(token.text) || token.text.length < 4 && name[index - 1]?.kind === "number")) return;
    const level = token.says === "dye" || token.says === "light" ? 2 : 1, near = beside(index) ? last()! : null;
    if (near && !near.count && stainIn(stem.slice(near.tokens[0].start, token.end))) Object.assign(near, {text: stem.slice(near.tokens[0].start, token.end), level: Math.max(level, near.level), tokens: [...near.tokens, token]});
    else if (level < 2 && !standsAlone(name, index, index)) pieces.push(token);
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

/** Whether the title of a folder names one dye: it is what the images in it show, and proteins or letters are their samples
 * (DAPI_HeLa/GFP_1). */
function titleSays(folder: string): boolean {
  const [only, more] = tokens(folder).filter(saysColour);
  return !!only && !more && (only.says === "dye" || only.says === "light" && isPlainLight(only.text));
}
/** The same with the words that say a colour only beside others (red, nuclei). */
const nameOf = (folder: string) => folderSays(folder) || (["structure", "colour"].includes(wordKind(folder) ?? "") ? 1 : 0);

/** The colour that a folder is called after; null for the folder of a run, a condition or a sample. */
const folderColour = (folder: string): Colour | null => folderSays(folder) ? colourOf(unnumbered(folder), folderSays(folder) > 1) : null;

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
 * chance. A protein written twice may be the sample and the colour (GFP_GFP). `a` lies as high as `b` or in a folder above. */
function sayTheSame(sources: readonly Source[], family: Family, samples: Samples, a: Pick<ColourPart, "main" | "reading">, b: Pick<ColourPart, "main" | "reading">): boolean {
  if (a.main.level && a.reading.level < 2 && isAmong(a.reading, samples.merged)) return false;
  const found = new Map<string, {text: string; files: number}>(), back = new Map<string, string>(), {level} = a.main;
  const lines = [a, b].some(({main}) => main.values.every(({look}) => look === "line" || look === "none"));
  let gaps: string[] | null = level === b.main.level ? [] : null, same = true, marked = true, bound = lines && !level;
  const mixed = new Map<string, string>();
  for (const [index, file] of family.files.entries()) {
    const x = a.main.values[index].text, y = b.main.values[index].text, isA = isColour(a.reading, a.main.values[index]), isB = isColour(b.reading, b.main.values[index]);
    if (!isA && !isB) continue;
    if (level !== b.main.level && !(isA && isB)) {
      // A folder that is no colour itself may hold several channels (corrupted-files), but not images of several names: then
      // these are the samples (S6/GFP_1 and S6/RFP_1 beside DAPI/GFP_1).
      if (!a.reading.count && !b.reading.count && isB && (mixed.get(x) ?? y) !== y) return false;
      mixed.set(x, y);continue;
    }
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
function colourParts(sources: readonly Source[], family: Family, samples: Samples): ColourPart[] {
  const groups: Array<Array<Pick<ColourPart, "main" | "reading">>> = [];
  for (const main of [...family.stretches.filter(({level}) => !level), ...family.folders]) for (const reading of readingsOf(sources, family, main)) {
    let own: Pick<ColourPart, "main" | "reading"> = {main, reading};
    const near = groups.filter(group => group.some(other => {
      const folders = main.level && !other.main.level && other.reading.count ? ofOneChannel(own, other) : own, same = !!folders && sayTheSame(sources, family, samples, folders, other);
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
 * all of them apart. Stretches of one name are also read as one (ERSyto, ERSytoBleed). A picture in transmitted light is called
 * so and not after the filter that was in the way (TL-Brightfield - dsRed). */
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
  const {level, at} = names.reduce((a, b) => b.worth < a.worth ? b : a).source, lit = (index: number) => cut.map(stretch => stretch.values[index]).find(({look}) => look === "light") ?? at(index);
  const told = new Map(members.map(index => [cut[0].values[index].text, lit(index).text.toLowerCase()]));
  return {level, at: new Set(told.values()).size === told.size ? lit : at};
}

/** The most colours a field may have by a letter and a count alone (c1, c2…): more of them count something else, unless
 * several fields have them all. Beside the stains of the sample (WT_DAPI_GFP_c1) there is one for each of them, and one more. */
const FEW = 8;
const fewIn = ({name}: Source) => {const stains = new Set(name.filter(saysColour).map(token => token.text.toLowerCase())).size;return stains > 1 ? stains + 1 : FEW;};
/** Fields of one set: what is left of their names has its words and numbers in the same order. */
const setOf = (key: string) => tokens(key.slice(key.lastIndexOf("/") + 1)).filter(({kind}) => kind !== "between").map(({kind}) => kind === "number" ? "0" : "a").join("");
/** The sets in which a letter and a number (C1, w1) do not count channels for sure: not all of their fields have the same
 * partners. Three controls of 12, 9 and 15 images are no three channels. */
function uneven(files: ReadonlyArray<{key: string; colour: string}>): Set<string> {
  const fields = new Map<string, Set<string>>(), whole = new Map<string, Set<string>>();
  for (const {key, colour} of files) {
    fields.set(key, (fields.get(key) ?? new Set()).add(colour));
    const set = setOf(key);whole.set(set, (whole.get(set) ?? new Set()).add(colour));
  }
  return new Set([...fields].flatMap(([key, colours]) => colours.size < whole.get(setOf(key))!.size ? [setOf(key)] : []));
}
interface Taken {file: number; left: Pick<Placement, "key" | "name">; colour: Value; level: number; sure: boolean}
/** The fields that one part makes of some files of a family; null when no two files become colours of one field. */
function take({sources, shared}: Comparison, family: Family, part: ColourPart, members: readonly number[]): Taken[] | null {
  if (members.length < 2) return null;
  const {main, reading} = part, behind = followers(sources, family, part, members), numbered = behind.some(stretch => stretch.marked.some(({text}) => /^[cw]?\d+$/i.test(text))), cut = [...part.stretches, ...behind], name = naming(sources, family, cut, members), unsure = reading.count && reading.level < 2;
  let placed = members.map(index => {
    const file = family.files[index];
    const own = main.values[index], sure = (reading.count ? own.sure > 2 && !(own.sure > 3 && mayBePlace(sources[file], main, index)) : reading.level > 1 && !reading.asked.has(own.text) && !numbered) && !hasOwnId(sources[file], shared);
    return {file, own, colour: name.at(index), level: name.level, sure, bound: boundAt(sources[file], main.level, main.cuts[index]!), left: leftOf(sources[file], cut.map(stretch => ({level: stretch.level, range: stretch.cuts[index]})), shared)};
  });
  const fields = () => {const found = new Map<string, Set<string>>();for (const {left: {key}, own} of placed) found.set(key, (found.get(key) ?? new Set()).add(own.text));return [...found.values()];};
  // A word that nobody knows is a colour when it is one in the whole selection, not in one pair: it stands beside a known colour in
  // every field that has it (one in twenty may lack it), and it is set apart in the name as the known ones are. One written loosely
  // has to do so in two fields.
  const beside = new Map<string, {all: number; with: number}>(), told = main.values.some(value => value.look === "composite"), bound = new Set(placed.flatMap(own => reading.asked.has(own.own.text) ? [] : [own.bound]));
  for (const colours of fields()) for (const text of colours) if (reading.asked.has(text)) {
    const own = beside.get(text) ?? {all: 0, with: 0};
    beside.set(text, {all: own.all + 1, with: own.with + Number([...colours].some(other => other !== text && (told || !reading.asked.has(other))))});
  }
  placed = placed.filter(({own, bound: how}) => {
    const {all, with: known} = beside.get(own.text) ?? {all: 0, with: 0};
    return !reading.asked.has(own.text) || known >= (own.loose ? 2 : 1) && (all - known) * 20 <= all && (!bound.size || bound.has(how));
  });
  // No field shows one dye or laser line twice: where it would (WT DAPI, KO DAPI) the part tells samples apart as well.
  const dyes = (text: string) => tokens(text).filter(token => saysColour(token) || token.kind === "number" && isWavelength(token.text)).map(token => fold(token.text));
  if (!reading.count && fields().some(texts => {const all = [...texts].flatMap(dyes);return new Set(all).size < all.length;})) return null;
  if (unsure) {const apart = uneven(placed.map(({left: {key}, own}) => ({key, colour: own.text.toLowerCase()})));placed = placed.filter(({left: {key}}) => !apart.has(setOf(key)));}
  const found = fields(), colours = new Set(placed.map(({own}) => own.text)).size, several = found.filter(own => own.size > 1).length;
  if (!several) return null;
  const few = Math.min(...placed.map(({file}) => fewIn(sources[file]))), count = ({text}: Value) => {const digits = /\d+$/.exec(text.normalize("NFKC"))?.[0] ?? "";return isWavelength(digits) ? 0 : Number(digits);};
  if (unsure && !reading.form && colours > few && (few < FEW || several < 2)) return null;
  // Channels are counted from the first (c0 or c1), and Fiji leaves none out.
  const numbers = unsure ? [...new Set(placed.map(({own}) => count(own)))].sort((a, b) => a - b) : [];
  if (numbers[0] > 1 || placed.some(({own}) => /^C\d/.test(own.text)) && reading.form && numbers.some((number, index) => number !== numbers[0] + index)) return null;
  // Six or more of them, or numbers of two digits, are the wells of a row (C01 to C12), clones or slices, unless the wells may be
  // channels as well. Programs count their channels from 0 too, which nobody does with samples (idr0097: c0 to c5).
  const letters = members.map(index => main.values[index]), all = new Set(letters.map(count)), long = letters.filter(({text}) => /^\D+\d\d$/.test(text.normalize("NFKC")));
  const open = () => !main.level && long.every(({text}) => /^\p{Lu}/u.test(text)) && Math.max(...all) === all.size && openWells(sources, new Map(members.map(index => [family.files[index], main.cuts[index]!])));
  if (unsure && !all.has(0) && letters.some(({sure}) => sure < 3) && (all.size > 5 || long.length && !open())) return null;
  return placed;
}
/** Whether C01, C02, … may be channels as well as wells (BBBC007-a9-C01): nothing else in the selection is called like a well (B02, or
 * C02 in another place) or stands in a row (r02-c01), and no name says a colour. `cuts`: where they stand, for every file. */
function openWells(sources: readonly Source[], cuts: ReadonlyMap<number, Range>): boolean {
  return sources.every(({name, folders}, file) => [name, ...folders.map(tokens)].every((own, level) => own.every((token, at) => {
    const number = own[at + 1];
    if (saysColour(token)) return false;
    if (token.kind !== "word" || number?.kind !== "number" || number.start !== token.end || own[at - 1] && own[at - 1].kind !== "between") return true;
    return !(/^r(?:ow)?$/i.test(token.text) || /^[a-p]$/i.test(token.text) && !/^[fp]$/.test(token.text) && /^(?:0[1-9]|1\d|2[0-4])$/.test(number.text)) || !level && cuts.get(file)?.[0] === token.start;
  })));
}
/** Whether a count called `ch` may be that of a chamber or an animal (Channel 1/3, ch1_2): people write it so. Programs write it at
 * the end of a name, beside another count (pos1_ch1), or with zeros (ch00). */
function mayBePlace({name}: Source, {level, values, cuts}: Stretch, index: number): boolean {
  if (!/^\p{L}{2,}[ _-]?[1-9]\d*$/u.test(values[index].text.normalize("NFKC"))) return false;
  if (level) return true;
  const counts = (at: number) => name[at]?.kind === "number" && name[at - 1]?.kind === "word" && ACQUISITION.test(name[at - 1].text), [from, to] = cuts[index]!;
  const first = name.findIndex(({start}) => start === from), last = name.findIndex(({end}) => end === to), gap = (at: number) => Number(name[at]?.kind === "between");
  return !endsName(name, last) && !counts(first - 1 - gap(first - 1)) && !counts(last + 2 + gap(last + 1));
}
/** Whether a name has an identifier that no other file has, and that is not the one of a wave (w1 in MetaXpress). */
const hasOwnId = ({name}: Source, shared: ReadonlySet<string>) => name.some(({kind, text}, at) => kind === "id" && !shared.has(text.toLowerCase()) && !(name[at - 1]?.kind === "number" && /^w$/i.test(name[at - 2]?.text ?? "")));
/** Whether a stretch of a name is written on to a letter or a digit, in front and behind. */
function boundAt({stem, folders}: Source, level: number, [start, end]: Range): string {
  const text = level ? folders.at(-level)! : stem, joined = (char = "") => /[\p{L}\p{Nd}]/u.test(char);
  return `${joined(text[start - 1])} ${joined(text[end])}`;
}

/** A letter and a number that stand by themselves in a name (C1, w2), not among the counts that software writes (r02c03,
 * W1F001) nor in the place of a well (C03, or C2 beside B2). */
function letters(name: readonly Token[], wells: ReadonlySet<number>): Token[] {
  const written = (index: number) => name[index]?.kind === "number" && name[index - 1]?.kind === "word" && (ACQUISITION.test(name[index - 1].text) || /^r$/i.test(name[index - 1].text));
  return name.filter((token, at) => /^[cw]$/i.test(token.text) && token.kind === "word" && /^[1-9]\d?$/.test(name[at + 1]?.kind === "number" ? name[at + 1].text : "") && !wells.has(token.start) && !(name[at - 1]?.kind === "number" && written(at - 1)) && !written(at + 3));
}
/** A letter in the place of another word (C01 beside A01) counts no channels. */
const isChannel = ({count, tokens: [{start}]}: Mark, family: Family, index: number) => !count || !family.notChannels[index].has(start);
/** How much a part that changes as well could be the colour of a file, as the levels of a `Reading`. A part in which one of the
 * names says WT or KO is the sample; one in which others have a dye may be the colour whatever it says (S6 beside DAPI). */
function couldBe(stretch: Stretch, index: number): number {
  const {look, sure} = stretch.values[index], looks = looksOf(stretch);
  if (look === "index") return sure > 3 ? 4 : 2;
  if (look === "none" || looks.has("control")) return 0;
  return looks.has("dye") || looks.has("light") ? 2 : COLOUR.has(look) ? 1 : 0;
}
/** What is a sample in some name of the selection, and therefore in all of them: a protein or a number like a laser line
 * beside a dye or in a folder of one (GFP_DAPI, DAPI/GFP: then GFP_H3K4me1 is no image of GFP either), and a folder with a file that says another colour by
 * itself (GFP/DAPI) or with several channels (GFP/CH1 and GFP/CH2). `merged`: folders with a merged picture, which hold
 * several colours: only one that is called after a dye may be a colour all the same (GFP/1_merge, DAPI/1_merge). */
interface Samples {words: ReadonlySet<string>; folders: ReadonlySet<string>; merged: ReadonlySet<string>}
const isAmong = ({colours}: Reading, samples: ReadonlySet<string>) => [...colours.keys()].some(text => samples.has(fold(text)));
function samplesOf(sources: readonly Source[], said: readonly Said[]): Samples {
  const words = new Set<string>(), folders = new Set<string>(), merged = new Set<string>(), channels = new Map<string, string>();
  const sureOf = (folder: string) => nameOf(folder) || Number(isWavelength(folder));
  sources.forEach((source, file) => {
    const {marks, pieces} = said[file], named = marks.filter(({count}) => !count), folder = unnumbered(source.folders.at(-1) ?? ""), above = sureOf(folder);
    if (above && named.some(({text, level}) => level >= above && fold(text) !== fold(folder))) folders.add(fold(folder));
    // The folder of a sample may hold one for each of its images, with files called by their colour alone (GFP/1/DAPI).
    const whole = folderSays(source.stem);
    if (whole && whole < 4) for (const own of source.folders.slice(0, -1).map(unnumbered)) if (sureOf(own) && whole >= sureOf(own) && fold(unnumbered(source.stem)) !== fold(own)) folders.add(fold(own));
    if (above && source.name.some(({says}) => says === "composite")) merged.add(fold(folder));
    for (const {text, count, level} of marks) if (above && count && level > 3) {const path = source.folders.join("/");if ((channels.get(path) ?? fold(text)) !== fold(text)) folders.add(fold(folder));channels.set(path, fold(text));}
    if (marks.some(({level}) => level > 1) || titleSays(source.folders.at(-1) ?? "")) for (const text of [...named.filter(({level}) => level < 2), ...pieces, ...source.name.filter((_, at) => isLine(source.name, at))].map(({text}) => fold(text))) words.add(text);
  });
  return {words, folders, merged};
}
/** A bare number like that of a laser line, which belongs to no word. */
const isLine = (name: readonly Token[], at: number) => name[at].kind === "number" && isWavelength(name[at].text) && name[at - 1]?.kind !== "word";
/** What a file shows in whose name one part could be the colour: that part, the only other colour of the name that is surer (a
 * mark, or the folder), or null where the name does not decide. */
function decided(source: Source, family: Family, index: number, part: ColourPart, said: Said, samples: Samples): "part" | "folder" | Mark | null {
  const {main, reading: {level, count, form}, stretches} = part, letter = count && level < 2, {name} = source, folder = source.folders.at(-1) ?? "", words = family.stretches.filter(stretch => !stretch.level);
  const holds = (stretch: Stretch, token: Token) => {const {range} = stretch.marked[index];return !!range && token.start < range[1] && token.end > range[0];}, own = (token: Token) => stretches.some(stretch => !stretch.level && holds(stretch, token));
  if (level < 4) {
    if (level < 2 && family.folders.some(folder => !stretches.includes(folder) && couldBe(folder, index) === 2 && folder.values[index].look !== "index")) return null;
    if (level < 2 && !main.level && titleSays(folder)) return null;
    // A dye with a sign says what the sample is, or is the colour after all (GFP_1_DAPI-_2): then no other part is.
    if (name.some((token, at) => token.says === "dye" && !own(token) && hasSign(name, at, at))) return null;
    // The picture called merged is none of the colours that the others have there; and a protein or a letter in the name of a
    // merged picture is not surely the one it holds.
    if ([...family.stretches, ...family.folders].some(stretch => stretch.values[index].look === "composite" && [...looksOf(stretch)].some(look => COLOUR.has(look) || look === "index")) || level < 2 && !form && (wordKind(folder) === "composite" || name.some(({says}) => says === "composite"))) return null;
  }
  // Another part that changes as well and could be the colour as much. What is written on to a count is its name (w1Nuclei).
  // So may be a part of the name of a folder (DAPI IF/GFP_1, IL-1 IF/GFP_1).
  if (family.stretches.some(stretch => stretch.level && !stretches.some(own => own.level === stretch.level) && couldBe(stretch, index) >= level)) return null;
  const place = ({values, cuts}: Stretch) => values[index].look === "index" && !!cuts[index] && family.notChannels[index].has(cuts[index]![0]);
  if (words.some(stretch => !stretches.includes(stretch) && !place(stretch) && couldBe(stretch, index) >= level && !(count && !main.level && stretch.cuts[index]?.[0] === main.cuts[index]![1]))) return null;
  if (level > 3) return "part";
  // A letter and a number (C1, w2) alone, beside another one, or beside proteins, may be the sample as well as the channel.
  if (letter && !main.level && isBare(name, own) || level < 2 && letters(name, family.notChannels[index]).some(token => !own(token) && (letter || words.some(stretch => holds(stretch, token))))) return null;
  // Another colour of the name may be that of the image, and the part that changes its sample (GFP cells and RFP cells in DAPI).
  // The name of the image that Fiji writes behind a letter (C1-H2B-GFP_01) may hold any words. A laser line behind a dye is
  // that of the dye (DAPI 405).
  const marks = said.marks.filter(mark => isChannel(mark, family, index)), {pieces} = said, start = main.level ? 0 : main.cuts[index]![0], plain = name.filter(({says}) => says === "structure" || !letter && says === "colour");
  const weak = [...letter ? [...pieces, ...plain].filter(token => !form || token.start < start) : plain, ...name.filter((_, at) => isLine(name, at) && !(name[at - 1]?.kind === "between" && name[at - 2] && saysColour(name[at - 2])))];
  const one = (level: number) => (token: Token): Mark => ({text: token.text, count: false, level, tokens: [token]}), sample = (token: Token) => own(token) || words.some(stretch => looksOf(stretch).has("control") && holds(stretch, token));
  // A name that stays while the count beside it changes (C1-Cy5, C2-Cy5) is none of that count.
  const beyond = marks.flatMap(mark => {
    const left = mark.tokens.filter(token => !sample(token) && saysColour(token));
    return left.length === mark.tokens.length || !mark.tokens.some(sample) ? [mark] : left.length ? [{...mark, count: false, level: mark.level > 3 ? 2 : mark.level, tokens: left}] : [];
  });
  const rivals = new Map<string, {level: number; says: Mark | "folder"}>([...beyond, ...weak.filter(token => !sample(token) && !marks.some(({tokens}) => tokens.includes(token))).map(one(1))].map(mark => [fold(mark.text), {level: mark.level, says: mark}]));
  const above = letter ? folderSays(folder) : nameOf(folder);
  if (above && !stretches.some(stretch => stretch.level)) rivals.set(fold(folder), {level: above, says: "folder"});
  // Beside a letter that counts, two of them are the stains of the sample (WT_DAPI_GFP_c1).
  if (letter) return rivals.size === 1 ? null : "part";
  // Several (DAPI-GFP-RFP_A01_GFP) are the stains of the sample, and one of them alone says nothing of the image.
  const equal = [...rivals.values()].filter(rival => rival.level >= level);
  if (equal.length) return equal.length === 1 && equal[0].level > level ? equal[0].says : null;
  const elsewhere = stretches.every(stretch => stretch.level) ? samples.folders : level < 2 ? samples.words : null;
  return elsewhere && isAmong(part.reading, elsewhere) || main.level && level < 2 && isAmong(part.reading, samples.merged) ? null : "part";
}

/** The place of a tile may be written behind it (c0-3x0-1388y0-1040, ZEN). */
const LISTED = /(?<![\p{L}\d])\(?(c|ch|chan|channel|w)(\d{1,2})((?:\s*[+&,-]+\s*(?:c|ch|chan|channel|w)?\d{1,2})+)\)?(?=x\d+-\d+y\d|[^\p{L}\d]|$)/iu;
/** The channels that a name lists together (c1-4, c1+c5, DAPI-GFP), as the names of the pictures of each alone. `range`:
 * the name of the picture of any other channel, where the list gives the first and the last. */
function listed({stem, name}: Source): {names: string[]; range?: (number: string) => string} {
  const counted = LISTED.exec(stem);
  if (counted) {
    const [whole, marker, first, rest] = counted, others = rest.match(/\d+/g)!, from = Number(first), to = Number(others[0]);
    const range = others.length === 1 && rest.trim().startsWith("-"), numbers = !range ? [first, ...others] : to > from && to - from < 16 ? Array.from({length: to - from + 1}, (_, index) => String(from + index).padStart(first.length, "0")) : [];
    const picture = (number: string) => stem.slice(0, counted.index) + marker + number + stem.slice(counted.index + whole.length);
    return numbers.length > 1 ? {names: numbers.map(picture), ...(range ? {range: picture} : {})} : {names: []};
  }
  const marks = name.flatMap((token, index) => token.says && token.says !== "composite" ? [index] : []);
  for (let at = 0; at + 1 < marks.length; at++) {
    let end = at;
    while (end + 1 < marks.length && marks[end + 1] === marks[end] + 2 && name[marks[end] + 1].kind === "between") end++;
    if (end > at) return {names: marks.slice(at, end + 1).map(index => stem.slice(0, name[marks[at]].start) + name[index].text + stem.slice(name[marks[end]].end))};
  }
  return {names: []};
}
/** The pictures that are named after others which are there (c1-3 beside c1, c2 and c3; DAPI-GFP beside DAPI and GFP), with
 * the files of these. `c1-2` may be the second image of cell 1 as well: a list from the first to the last is one only
 * when all that are there lie in it, and one of two only when the names of another field say the same. */
function overlaysOf(sources: readonly Source[]): Map<number, number[]> {
  const files = new Map(sources.map(({folders, stem}, file) => [[...folders, stem].join("/").toLowerCase(), file])), found = new Map<number, number[]>(), pairs = new Map<number, number[]>();
  sources.forEach((source, file) => {
    const {names, range} = listed(source), at = (stem: string) => files.get([...source.folders, stem].join("/").toLowerCase()), own = names.map(at).filter(other => other !== undefined);
    // Of a list from the first to the last (c0-3) one may not have been chosen.
    if (own.length < Math.max(2, range ? names.length - 1 : names.length)) return;
    if (range) {
      const numbers = Array.from({length: 20}, (_, index) => [String(index), String(index).padStart(2, "0")]).flat();
      if (numbers.filter(number => at(range(number)) !== undefined).length > own.length || numbers.some(first => numbers.some(last => {const other = at(range(`${first}-${last}`));return other !== undefined && other !== file;}))) return;
    }
    (range && names.length < 3 ? pairs : found).set(file, own);
  });
  if (pairs.size > 1) for (const [file, own] of pairs) found.set(file, own);
  return found;
}

/** Reads the names of one selection: the field and the colour of every file. `counts`: where a name counts heights and
 * times (name-axes.ts), which are no part of what the names of a field have in common. */
export function readNames(paths: readonly string[], counts: ReadonlyMap<string, readonly Cut[]> = new Map()): Map<string, Placement> {
  const all = paths.map((path): Source => {const {folders, stem} = splitPath(path);return {path, folders, stem, name: tokens(stem), counts: counts.get(path) ?? []};}), lists = overlaysOf(all), shared = identifiers(all), result = new Map<string, Placement>();
  /** A file that is a field of its own, as far as its name says. */
  const whole = (source: Source) => ({...leftOf(source, [], shared), key: `\u0000${source.path}`});
  read(all.filter((_, file) => !lists.has(file)), shared, (source, left, colour) => result.set(source.path, {...left ?? whole(source), ...colour, ...source.name.some(({says}) => says === "composite") ? {merged: true} : {}}));
  for (const {file, left, colour} of bareWords(all, shared, result)) result.set(all[file].path, {...left, ...colourOf(colour.text, false)});
  // A picture of several colours goes with the field of the pictures it lists, or with the one that is left of its name
  // without the word that calls it merged, when several colours are there.
  const colours = new Map<string, {name: string; tokens: Set<string>}>();
  for (const {key, name, colour, token} of result.values()) if (colour !== null) colours.set(key, {name, tokens: (colours.get(key)?.tokens ?? new Set<string>()).add(token)});
  const over = (source: Source, key: string | undefined) => {const field = key === undefined ? undefined : colours.get(key);if (field && field.tokens.size > 1) result.set(source.path, {key: key!, name: field.name, ...colourOf(source.stem), stain: null, overlay: true});};
  all.forEach((source, file) => {
    const own = lists.get(file);
    if (own) {
      result.set(source.path, {...whole(source), ...UNNAMED});
      const keys = new Set(own.map(other => result.get(all[other].path)?.key));
      if (keys.size === 1) over(source, [...keys][0]);
    } else if (result.get(source.path)!.colour === null) for (const key of mergedOf(source, shared)) if (!result.get(source.path)!.overlay) over(source, key);
  });
  return result;
}
/** More files than this in one folder are not the colours of one image: the largest panels of antibodies have about as many. */
const PANEL = 60;
/** Files called by nothing but a word that nobody knows, in the folder of one that is called by a dye, a kind of light or the nuclei alone (WT_1/Iba1
 * beside WT_1/DAPI). Names that share nothing are no family, so these were compared with none. They are compared here by their whole names
 * over all folders, and such a word is a colour where `take` would say so of any other name. It is none when it says how a picture was made
 * or what is counted (cells), holds what another file beside it is called (XZ PAR3 beside PAR3, not p-ERK beside ERK), is called like a
 * folder above it, or is one of several that count from the first (cortex1, cortex2). */
function bareWords(sources: readonly Source[], shared: ReadonlySet<string>, placed: ReadonlyMap<string, Placement>): Taken[] {
  const at = ({folders}: Source) => folders.join("/"), whole = ({stem}: Source): Range => [0, stem.length];
  const isDye = (source: Source) => isNuclei(source.stem) && placed.get(source.path)?.colour === null || (isNuclei(source.stem) || folderSays(source.stem) === 2 && (wordKind(source.stem) !== "light" || isPlainLight(source.stem))) && placed.get(source.path)?.key === leftOf(source, [{level: 0, range: whole(source)}], shared).key;
  const known = new Set(sources.flatMap((source, file) => isDye(source) ? [file] : [])), dyes = new Set([...known].map(file => at(sources[file])));
  if (!dyes.size) return [];
  const open = sources.flatMap((source, file) => !known.has(file) && placed.get(source.path)?.colour === null ? [file] : []), beside = new Map<string, Set<string>>(), numbers = new Map<string, Set<number>>();
  for (const source of sources) beside.set(at(source), (beside.get(at(source)) ?? new Set()).add(fold(source.stem)));
  const counted = ({stem}: Source) => /^(.*\D)(\d+)$/.exec(stem.normalize("NFKC").toLowerCase()) ?? [];
  for (const file of open) {const [, word, number] = counted(sources[file]);if (word) numbers.set(word, (numbers.get(word) ?? new Set()).add(Number(number)));}
  const inTurn = (source: Source) => {const own = [...numbers.get(counted(source)[1]) ?? []].sort((a, b) => a - b);return own.length > 1 && own[0] < 2 && own.every((number, index) => number === own[0] + index);};
  // Cells, mice and slides, also one of them by a letter (cellA); two letters are short for a stain as well (NR), and FISH is one.
  const isThing = (word: string) => !/^fish$/i.test(word) && [word, word.slice(0, -1)].some(own => !/^[a-z]{0,2}$/i.test(own) && COUNTED.test(own));
  const isNone = (source: Source) => {
    const {stem, folders} = source, near = beside.get(at(source))!, words = stem.split(/[\s_.-]+/).filter(Boolean), several = words.length > 1 && !/^p(?:hospho)?[\s_-]/i.test(stem);
    return stem.trim().length < 2 || near.size > PANEL && dyes.has(at(source)) || inTurn(source) || folders.some(folder => fold(folder) === fold(stem)) || words.length < 2 && stem.length > 2 && OTHER_MARKER.test(words[0])
      || words.some(word => isProcessing(word) || isThing(word) || several && near.has(fold(word)));
  };
  const values = new Map([...known, ...open].flatMap((file): Array<[number, Value]> => {
    const source = sources[file], {stem, name} = source, value = valueOf(stem, stem, name, null, name);
    // Beside a dye, a name like WT tells that the others are those of samples as well, and one that counts places (s2) that p53 may do so.
    return known.has(file) || (value.look === "word" ? !isNone(source) : dyes.has(at(source)) && (value.look === "control" || value.look === "place")) ? [[file, value]] : [];
  }));
  const files = [...values.keys()], cuts = files.map(file => whole(sources[file])), main: Stretch = {level: 0, values: [...values.values()], cuts, marked: files.map((file, index) => ({text: sources[file].stem, range: cuts[index]}))};
  // Folders that are called like colours beside each other may be the colour as well (GFP/LC3, RFP/LC3).
  const above = folderNames(files.map(file => sources[file].folders.at(-1) ?? ""), 1), reading = readingOf(main);
  // Beside a dye they say what the cells express (GFP/DAPI, GFP/LC3, mCherry/DAPI, mCherry/LC3).
  const rival = looksOf(main).has("dye") && above.values.every(({look}) => look === "protein") ? null : readingOf(above);
  if (!reading) return [];
  const members = [...files.keys()].filter(index => isColour(reading, main.values[index]) && !(rival && isColour(rival, above.values[index]))), family: Family = {files, stretches: [main], folders: [], notChannels: []};
  return (take({sources: [...sources], families: [family], shared}, family, {main, reading, stretches: [main]}, members) ?? []).filter(({colour, file}) => reading.asked.has(colour.text) || isAntibody(colour.text) || isNuclei(colour.text) && placed.get(sources[file].path)?.colour === null);
}
/** The fields that a picture may go with which is called merged: what is left of its name without the word that says so, or all of
 * it when the others were split from it (Merged_RGB, Merged_RGB_Red). None for any other name. */
function mergedOf(source: Source, shared: ReadonlySet<string>): string[] {
  const words = source.name.filter(token => token.says === "composite");
  if (words.length) return [words.map(({start, end}): Cut => ({level: 0, range: [start, end]})), []].map(cuts => leftOf(source, cuts, shared).key);
  return wordKind(source.folders.at(-1) ?? "") === "composite" ? [leftOf(source, [{level: 1, range: [0, source.folders.at(-1)!.length]}], shared).key] : [];
}

/** Compares the names, without the pictures that list others. `place` without a field: the file is one of its own. */
function read(sources: readonly Source[], shared: ReadonlySet<string>, place: (source: Source, left: Pick<Placement, "key" | "name"> | null, colour: Colour) => void) {
  const families = familiesOf(sources), comparison: Comparison = {sources: [...sources], families, shared}, open = new Set(sources.keys());
  const put = (file: number, left: Pick<Placement, "key" | "name"> | null, colour: Colour) => {place(sources[file], left, colour);open.delete(file);if (left) note(left.key, null, colour.token);};
  /** What each field holds: by the way of writing, the colours that names written so say. */
  const used = new Map<string, Map<Family | null, Set<string>>>();
  function note(key: string, family: Family | null, text: string) {const own = used.get(key) ?? new Map<Family | null, Set<string>>();own.set(family, (own.get(family) ?? new Set()).add(text));used.set(key, own);}
  // A name that counts several channels says none of them, and so does one that lists pictures of which some are there.
  const there = new Set(sources.map(({folders, stem}) => [...folders, stem].join("/").toLowerCase())), both = sources.map(source => BOTH.test(source.stem) || LISTED.test(source.stem) && listed(source).names.some(stem => there.has([...source.folders, stem].join("/").toLowerCase())));
  const said = sources.map((source, file) => marksOf(source, both[file])), samples = samplesOf(sources, said);
  /** The family of each file, the files whose names could say several colours, and the fields that have several. */
  const varied = new Map<number, {family: Family; index: number}>(), torn = new Set<number>(), series = new Map<string, number>();
  const without = (file: number, mark: Mark) => leftOf(sources[file], mark.tokens.map(({start, end}): Cut => ({level: 0, range: [start, end]})), shared);
  const inFolder = (file: number) => {const {folders} = sources[file];put(file, leftOf(sources[file], [{level: 1, range: [0, folders.at(-1)!.length]}], shared), folderColour(folders.at(-1)!)!);};
  for (const family of families) {
    const own = colourParts(sources, family, samples), chosen = new Map<ColourPart, number[]>();
    family.files.forEach((file, index) => {
      varied.set(file, {family, index});
      const holds = ({main, reading}: ColourPart) => {const value = main.values[index];
        return isColour(reading, value) && !(value.look === "index" && !main.level && (family.notChannels[index].has(main.cuts[index]![0]) || both[file]));};
      const possible = own.filter(holds), plainly = possible.filter(({reading}) => reading.level > 3);
      // Beside a part that holds a dye, one of nothing but proteins says what the cells express (GFP_1_DAPI, GFP_1_GFP, mCherry_1_DAPI).
      const dyed = possible.filter(({main, reading}) => !reading.count && reading.level === 2 && looksOf(main).has("dye")), express = possible.every(own => dyed.includes(own) || !own.reading.count && own.main.values.every(({look}) => look === "protein"));
      const part = possible.length === 1 ? possible[0] : plainly.length === 1 ? plainly[0] : express && dyed.length === 1 ? dyed[0] : null;
      if (!part) {if (possible.length) torn.add(file);return;}
      const says = decided(sources[file], family, index, part, said[file], samples);
      if (says === "folder") inFolder(file);else if (says && says !== "part") put(file, without(file, says), colourOf(says.text, says.level > 1));else if (!says) torn.add(file);
      if (says !== "part") return;
      const members = chosen.get(part);if (members) members.push(index);else chosen.set(part, [index]);
    });
    for (const [part, members] of chosen) {
      const fields = new Map<string, Taken[]>();
      for (const own of take(comparison, family, part, members) ?? []) {const field = fields.get(own.left.key);if (field) field.push(own);else fields.set(own.left.key, [own]);}
      for (const [key, own] of fields) {
        // The same rest of the name with colours of its own, written in another way, is another series of images.
        const again = own.length > 1 ? series.get(key) ?? 0 : 0;
        for (const {file, left, colour, sure} of own) put(file, again ? {...left, key: `${key}\u0000${again}`} : left, colourOf(colour.text, sure));
      }
      for (const [key, own] of fields) if (own.length > 1) series.set(key, (series.get(key) ?? 0) + 1);
      // A letter that did not make its set plain names no channel either.
      if (part.reading.count && part.reading.level < 2) for (const index of members) if (open.has(family.files[index])) torn.add(family.files[index]);
    }
  }
  for (const file of torn) if (open.has(file)) put(file, null, UNNAMED);

  // The others say their colour by themselves: with the one word or count that stands alone in the name, else with a stain
  // that is a piece of a longer name (H2B-GFP), else with the folder they lie in.
  const alone: Array<{file: number; left: Pick<Placement, "key" | "name" | "rest">; mark: Mark}> = [];
  // What the sample is called in one name (GFP_1_DAPI) is no colour of a file alone either (GFP_1_KRAS), nor in a folder of DAPI.
  const isSample = (text: string, source: Source) => samples.words.has(fold(text)) || titleSays(source.folders.at(-1) ?? "");
  /** A protein in the place where another name says nothing but control or WT is what was changed in the sample (control_1, NCL_1). GFP is so
   * only where nothing but controls and stains stands there: beside other words (EGFP, Olig2, Merge) it is the colour. */
  const besideControl = ({text: own, level, tokens: words}: Mark, {stretches}: Family, index: number) => level < 2 && stretches.some(stretch => {const cut = stretch.level ? null : stretch.cuts[index];return !!cut && cut[0] === words[0].start && cut[1] === words.at(-1)!.end && stretch.values.some(({look, text}) => look === "control" && isControl(text)) && (wordKind(own) !== "protein" || stretch.values.every(({look, text}) => look === "control" && isControl(text) || !!stainOf(text) || wordKind(text) === "protein" || wordKind(text) === "dye"));});
  for (const file of [...open]) {
    const source = sources[file], {family: changing, index} = varied.get(file)!, {pieces} = said[file], marks = said[file].marks.filter(mark => isChannel(mark, changing, index)), plainly = marks.filter(({level}) => level > 3), folder = source.folders.at(-1) ?? "";
    // The number of a channel may stand beside the name of its dye (DAPI_c1), as long as all names have the same.
    const own = marks.length === 2 && marks.some(({count}) => count) ? marks.find(({count, level}) => !count && level > 1) : undefined;
    // Of a dye and a protein with another part between them the dye is the colour (GFP_1_DAPI); side by side they are a list.
    const dyes = marks.filter(({count, level}) => !count && level === 2), apart = marks.length === 2 && !marks.some(({count}) => count) && dyes.length === 1 && source.name.some(({kind, start}) => kind !== "between" && start > marks[0].tokens.at(-1)!.start && start < marks[1].tokens[0].start);
    const mark = marks.length === 1 ? marks[0] : plainly.length === 1 ? plainly[0] : own ?? (apart ? dyes[0] : undefined);
    const whichever = marks.length === 2 && mark === own && changing.stretches.some(stretch => !stretch.level && looksOf(stretch).has("index"));
    // Two proteins are two colours, also where one of them is a piece of a longer name (mRFP-KDEL_CBLN3-GFP): neither is surely that of the file.
    const another = mark && !mark.count && mark.level < 2 && wordKind(mark.text) === "protein" && pieces.some(({says, text}) => says === "protein" && text.toLowerCase() !== mark.text.toLowerCase());
    if (another) put(file, null, UNNAMED);
    else if (mark && !mark.count && mark.level < 2 && (isSample(mark.text, source) || besideControl(mark, changing, index))) put(file, null, UNNAMED);
    else if (mark && !whichever) {const whole = mark === own ? {...own, tokens: marks.flatMap(({tokens: words}) => words)} : mark;alone.push({file, mark: whole, left: without(file, whole)});}
    else if (marks.length) put(file, null, UNNAMED);
    else if (new Set(pieces.map(token => token.text.toLowerCase())).size === 1) put(file, null, isSample(pieces[0].text, source) ? UNNAMED : colourOf(pieces[0].text));
    // Beside other folders it was compared with them: then it says a colour only where all of them do.
    else if (folderSays(folder) && ![samples.folders, samples.merged].some(own => own.has(fold(unnumbered(folder)))) && (folderSays(folder) > 3 || new Set(changing.folders[0].marked.map(({text}) => text)).size < 2)) inFolder(file);
    else put(file, null, UNNAMED);
  }
  // Names written in different ways (GFP_A01, A01_DAPI) are colours of one field when nothing else is left of them. Those
  // written alike were compared, and stay as apart as that left them: only a dye still names its image. A lone letter and a
  // number joins nothing here.
  for (const {file, left, mark} of alone) note(left.key, varied.get(file)!.family, fold(mark.text));
  for (const {file, left, mark} of alone) {
    const others = used.get(left.key)!, apart = others.get(varied.get(file)!.family)!.size > 1 || mark.count && mark.level < 4 && (others.size > 1 || isBare(sources[file].name, token => mark.tokens.includes(token)));
    place(sources[file], apart ? null : left, apart && (mark.count || mark.level !== 2) ? UNNAMED : {...colourOf(mark.text, mark.level > 1 && !hasOwnId(sources[file], shared)), rest: left.rest});
  }
}
