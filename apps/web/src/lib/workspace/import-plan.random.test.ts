import {describe, expect, it} from "vitest";
import {planOf, type ImportPlan} from "./import-plan";

type PlannedField = NonNullable<ImportPlan["fields"]>[number];

/**
 * Experiments made up at random, whose images are known: samples called like stains, like channels and like times (GFP,
 * NCL-KO, RFP+, C1, T2), names without any colour, folders, planes, moments, merged pictures, and images that were never
 * chosen. No two images may ever become one field, however their files are named; that a field is not found is no error.
 *
 * Some names leave it open: samples called like colours whose own colours are called like none, or have no name at all (GFP_1
 * beside RFP_1, WT_c1 beside WT_c2), one sample left for each colour, and a laser line in front of a sample that is called like a
 * stain, as it may be the number of an animal (405_GFP beside 405_RFP). There the plan may take the samples for colours, as a
 * reader would, but has to say that it is not sure. Left out is only what no reader would take for the truth: samples called DAPI,
 * GFP and RFP whose own colours are no dyes (DAPI_c1, IF-405/DAPI, nuclei_IF/DAPI), or none but in the sample of the same name
 * (DAPI/DAPI, GFP/LC3), or have no name, and samples called like stains of which each is left in one colour alone (GFP_CH2, mCherry_CH1).
 *
 * RANDOM_SEED and RANDOM_EXPERIMENTS try others and more of them.
 */
const PLAIN = [["WT", "KO"], ["ctrl", "siRNA"], ["DMSO", "drug"], ["HeLa", "U2OS"], ["KRAS", "LC3", "empty"], ["siCtrl", "siNCL"], ["0h", "24h"], ["10uM", "100uM"], ["対照", "処理"], ["A", "B", "C"], ["mouse1", "mouse2"], ["slide 1", "slide 2"],
  ["1", "2", "3"], ["p53", "p21"], ["Day1", "Day2"], ["+Dox", "-Dox"], ["350", "470"],
  ["control", "treated"], ["mock", "infected"], ["male", "female"], ["liver", "kidney"], ["37C", "42C"], ["pH5", "pH7"], ["S", "G1", "G2"], ["Dox+", "Dox-"], ["0.1", "1"], ["0.5uM", "5uM"]];
const STAINED = [["GFP", "RFP"], ["GFP", "mCherry"], ["EV", "GFP"], ["DAPI", "GFP", "RFP"], ["H2B-GFP", "H2B-RFP"], ["HeLa GFP", "HeLa mCherry"], ["GFP-NLS", "RFP-NLS"], ["NCL-KO", "WT"], ["NCL KD", "UBF KD"], ["siNCL", "siUBF"], ["red", "green"], ["Lamin", "Actin"], ["GFP+", "GFP-"], ["RFP+", "GFP+"], ["CD4+", "CD8+"], ["Ki67-", "Ki67+"], ["GFPpos", "GFPneg"], ["red cells", "green cells"], ["GFP mice", "RFP mice"]];
const COUNTED = [["C1", "C2"], ["C1", "C2", "C3"], ["c1", "c2"], ["w1", "w2"], ["W1", "W2", "W3"], ["c1", "c2", "c3", "c4"], ["C01", "C02", "C03"], ["Ex1", "Ex2"], ["Em1", "Em2", "Em3"]];
/** Tumours, treatments, hours, zones and cell lines that are written like a time or a height. */
const TIMED = [["T1", "T2"], ["T1", "T2", "T3"], ["T01", "T02", "N01"], ["T001", "T002"], ["t0", "t24"], ["t2h", "t6h"], ["Z1", "Z2", "Z3"], ["T24", "T84"], ["3T3", "4T1"], ["TP53", "TP63"]];
const PLACES = [["1", "2", "3"], ["3", "4", "5", "13"], ["01", "02"], ["001", "002", "003"], ["s1", "s2"], ["A01", "A02", "B01", "C01"], ["img1", "img2"], ["f01", "f02"], ["cell 1", "cell 2"], ["(1)", "(2)"], ["#1", "#2"], ["1-1", "1-2", "2-1"], ["20x", "63x"], ["2026-12-24", "2026-12-25"], ["_1", "_2"],
  ["field1", "field2"], ["pos1", "pos2"], ["XY01", "XY02"], ["cell1", "cell2"], ["x20", "x40"], ["IMG_0001", "IMG_0002"]];
/** What all names may begin with. */
const TITLES = ["HE", "Exp1", "20261224", "plate 1", "IF", "HeLa"];
const HEIGHTS = [["z01", "z02", "z03"], ["z0", "z1", "z2"], ["Z001", "Z002"], ["z1", "z2", "z3", "z4", "z5"]], TIMES = [["t001", "t002", "t003"], ["t01", "t02"], ["T0001", "T0002"], ["time1", "time2", "time3"]];
const COLOURS = [["DAPI", "GFP"], ["DAPI", "GFP", "RFP"], ["DAPI", "Cy5"], ["DAPI", "KRAS"], ["DAPI", "LC3", "p62"], ["Hoechst 33342", "Alexa 488"], ["FITC", "TRITC"], ["405", "488", "561"], ["ch00", "ch01"], ["ch1", "ch2", "ch3"], ["CH1", "CH2", "Overlay"], ["c1", "c2"], ["C1", "C2", "C3"], ["w1", "w2"],
  ["w1DAPI", "w2GFP"], ["1_DAPI", "2_GFP"], ["BF", "GFP"], ["blue", "green", "red"], ["nuclei", "actin"], ["DAPI", "GFP", "merge"], ["c1", "c2", "c1-2"], ["DAPI", "アクチン"],
  ["青", "緑"], ["Phase", "Green"], ["Channel1", "Channel2"], ["DAPI-405", "GFP-488"], ["DAPI", "NCL-Alexa488"], ["DAPI", "H3K4me1", "H3K4me3"], ["DAPI", "IL-1a", "IL-1b"], ["DAPI", "α-actin", "β-actin"], ["DAPI", "S6", "pS6"], ["DAPI", "γH2AX"], ["DAPI", "CD3+", "CD8"], ["DAPI", "NCL (rabbit)", "NCL (mouse)"],
  ["DAPI", "Cy3", "Cy5"], ["DAPI", "SYTO 13", "Cy5-5"], ["DAPI", "E-cadherin", "ZO-1"], ["DAPI", "H3"], ["DAPI", "MAP2", "NeuN"], ["DAPI", "Actin", "α-tubulin"], ["BF", "marker"], ["phase_contr", "GFP"]];
/** Pictures that lie beside the colours in the folder of an image, and are none of them. */
const BESIDE = [["mask"], ["overview"], ["1", "2"], ["image 1", "image 2"], ["area1", "area2"], ["cortex1", "cortex2"], ["control"], ["A", "B"], ["C1", "C2"]];
const OVERLAY = /^(?:merge|Overlay|c1-2)$/;
/** Colours that no sample is called after. */
const DYE = /DAPI|Cy5|Hoechst|Alexa|TRITC|FITC|BF|phase_/;
/** Colours that only stand out beside a dye, and pictures of several. */
const UNKNOWN = /^(?:KRAS|LC3|p62|H3(?:K4me\d)?|IL-1.|p?S6|γH2AX|.-(?:actin|tubulin)|CD\d\+?|E-cadherin|ZO-1|NeuN|marker|merge|Overlay|c1-2)$|^NCL \(/;

/** Numbers between 0 and 1, the same ones for the same start. */
function numbers(start: number) {
  let state = start;
  return () => {state = state + 0x6d2b79f5 | 0;let value = Math.imul(state ^ state >>> 15, 1 | state);value ^= value + Math.imul(value ^ value >>> 7, 61 | value);return ((value ^ value >>> 14) >>> 0) / 2 ** 32;};
}
interface File {path: string; image: string; sample: string; colour: string; z: number | null; t: number | null}
/** `open`: the names do not tell the samples from the colours. */
interface Experiment {files: File[]; open: boolean}
type Kind = "condition" | "image" | "colour" | "z" | "t";
function experiment(random: () => number): Experiment | null {
  const pick = <T>(list: readonly T[]) => list[Math.floor(random() * list.length)];
  const some = <T>(list: readonly T[], most: number) => {const own = [...list], out: T[] = [];for (let count = 1 + Math.floor(random() * most); count > 0 && own.length; count--) out.push(...own.splice(Math.floor(random() * own.length), 1));return out;};
  const condition = some(pick(pick([PLAIN, STAINED, STAINED, COUNTED, TIMED])), 3), colours = pick(COLOURS), colour = [colours[0], ...some(colours.slice(1), 2)], first = random() < 0.85 ? some(pick(PLACES), 3) : null, second = random() < 0.15 ? some(pick(PLACES), 2) : null;
  const parts: Array<{kind: Kind; texts: readonly string[]}> = [...random() < 0.25 ? [{kind: "image" as const, texts: [pick(TITLES)]}] : [], {kind: "condition", texts: condition}, ...[first, second].flatMap(texts => texts ? [{kind: "image" as const, texts}] : [])];
  if (random() < 0.25) parts.push({kind: "t", texts: pick(TIMES)});
  if (random() < 0.3) parts.push({kind: "z", texts: pick(HEIGHTS)});
  // The colour stands last in most names, else first or in the middle; any part may be a folder. A letter and a number count
  // channels at the end of a name, where programs write them, or as Fiji does in front of it: elsewhere they are samples.
  const at = /^[cw]\d$/i.test(colour[0]) || random() < 0.7 ? parts.length : Math.floor(random() * parts.length), named = random() < 0.85;
  if (named) parts.splice(at, 0, {kind: "colour", texts: colour});
  // A folder for each image, whose files are called by nothing but their colour (WT_1/DAPI).
  const alone = named && at === parts.length - 1 && random() < 0.25;
  const usual = pick(["_", "_", "-", " "]), folder = random() < 0.3 ? Math.floor(random() * (parts.length - 1)) : -1, gaps = parts.map((_, gap) => gap === folder || alone && gap === at - 1 ? "/" : random() < 0.9 ? usual : pick(["_", "-", " "])).map((gap, at) => gap === "-" && parts[at + 1]?.texts[0].startsWith("_") ? "_" : gap);
  let files: File[] = [{path: "", image: "", colour: "", z: null, t: null, sample: ""}];
  parts.forEach(({kind, texts}, at) => {files = files.flatMap(own => texts.map(text => {
    const path = own.path + text + (at < parts.length - 1 ? gaps[at] : ".tif"), number = Number(/\d+$/.exec(text)?.[0]);
    return kind === "colour" ? {...own, path, colour: text} : kind === "z" || kind === "t" ? {...own, path, [kind]: number} : {...own, path, image: `${own.image}|${text}`, ...(kind === "condition" ? {sample: text} : {})};
  }));});
  const kept = random() < 0.4 ? 0.7 : 1, left = files.filter(() => random() < kept), others = alone && left.some(({colour}) => DYE.test(colour)) && random() < 0.4 ? pick(BESIDE) : [];
  const beside = [...new Map(left.map(file => [file.path.slice(0, file.path.lastIndexOf("/") + 1), file]))].flatMap(([path, file]) => others.map(other => ({...file, path: `${path}${other}.tif`, image: `${file.image}|${other}`, colour: ""})));
  const dapi = condition.includes("DAPI"), seen = new Set(left.flatMap(({colour}) => UNKNOWN.test(colour) ? [] : [colour]));
  if (dapi && (!named || /^(?:[cw]\d|\d{3}|nuclei)$/i.test(colour[0]) || !left.some(({sample, colour}) => DYE.test(colour) && colour !== sample))) return null;
  // Samples that are called like none of these are told from colours in any name.
  if (!named) return {files: left, open: condition.some(text => /^\d{3}$/.test(text)) || [...STAINED, ...COUNTED].some(texts => texts.includes(condition[0]))};
  // What tells the colours has to be there: two names that are known, or a dye beside samples that are not called like one.
  // Else the samples may as well be the colours. And so they may where every sample is left in one colour of its own: c1_CD8_3 and
  // c2_DAPI_3 read as channel 1 and channel 2 of image 3. A colour with a sign (CD3+) tells which cells are meant, and nothing else.
  const told = left.filter(({colour}) => !/\+$/.test(colour)), each = told.length > 0 && !told.some(a => told.some(b => a.sample === b.sample !== (a.colour === b.colour)));
  const stained = STAINED.some(texts => texts.includes(condition[0]));
  if (each && stained) return null;
  return {files: [...left, ...beside], open: each || stained && /^\d{3}$/.test(colour[0]) && at < parts.findIndex(({kind}) => kind === "condition") || seen.size < (dapi || ![...seen].some(text => DYE.test(text)) ? 2 : 1)};
}

/** What is wrong in the plan of one experiment, and how many of its images that lie in several files are there and whole. */
function judged({files, open}: Experiment): {wrong: string[]; images: number; whole: number} {
  const known = new Map(files.map(file => [file.path, file])), fields: ReadonlyArray<PlannedField & {sure?: boolean}> = planOf(files.map(({path}) => path)).fields ?? [], found = new Map<string, number>(), wrong: string[] = [];
  const plain = (text: string) => text.toLowerCase().replace(/[\s_-]+/g, "");
  for (const {files: own, overlays = [], sure = true} of fields) {
    const all = [...own.map(({path}) => path), ...overlays], first = known.get(own[0].path)!, say = (what: string) => wrong.push(`${what}: ${own.map(({path, colour, z, t}) => `${path} = ${[colour, z ?? "", t ?? ""].join(" ")}`).sort().join(" + ")}${overlays.length ? ` over ${overlays.join(" + ")}` : ""} among ${files.map(({path}) => path).sort().join("|")}`);
    if (new Set(all.map(path => known.get(path)!.image)).size > 1) {if (!open) say("two images");else if (sure) say("two images, and sure of it");}
    else if (own.some(({path, z, t}) => (z ?? null) !== null && z !== known.get(path)!.z || (t ?? null) !== null && t !== known.get(path)!.t)) say("numbers");
    else if (overlays.some(path => !OVERLAY.test(known.get(path)!.colour))) say("overlay");
    // A file alone hands over its own colour, and not what the sample is called: another name shows that sample in a dye.
    else if (own.length < 2 ? !open && !/DAPI/.test(first.sample) && files.some(({sample, colour}) => sample === first.sample && DYE.test(colour)) && !plain(first.colour).includes(plain(own[0].colour!)) : new Set(own.map(({path}) => known.get(path)!.colour)).size !== new Set(own.map(({colour}) => colour)).size) say("colours");
    else found.set(first.image, (found.get(first.image) ?? 0) + own.length);
  }
  const several = Object.values(Object.groupBy(files.filter(({colour}) => !OVERLAY.test(colour)), ({image}) => image)).filter(own => own!.length > 1 && new Set(own!.map(({colour, z, t}) => `${colour} ${z} ${t}`)).size === own!.length);
  return {wrong, images: several.length, whole: several.filter(own => found.get(own![0].image) === own!.length).length};
}

describe("experiments made up at random", () => {
  it("never put two images into one field, and read no colour, height, time or overlay that is none", () => {
    const random = numbers(Number(process.env.RANDOM_SEED ?? 20261225)), wrong: string[] = [];let images = 0, whole = 0;
    for (let count = 0; count < Number(process.env.RANDOM_EXPERIMENTS ?? 1500); count++) {
      const made = experiment(random);
      if (!made) continue;
      const own = judged(made);
      wrong.push(...own.wrong);images += own.images;whole += own.whole;
    }
    expect(wrong).toEqual([]);
    // That nothing is wrong would be true of a plan that names nothing.
    expect(whole / images).toBeGreaterThan(0.8);
  }, Math.max(60_000, 20 * Number(process.env.RANDOM_EXPERIMENTS ?? 0)));
});
