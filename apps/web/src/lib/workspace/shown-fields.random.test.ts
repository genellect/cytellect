import {describe, expect, it} from "vitest";
import {fieldsOf, type ChosenFile, type Named, type Shown} from "./shown-fields";

/**
 * Experiments made up at random, whose images are known: samples called like stains and like channels (GFP, NCL-KO, C1),
 * folders, images that were never chosen, that cannot be read or show several colours, and several selections of the same
 * names. No two images may ever become one field, however their files are named; that a field is not found is no error.
 *
 * The colours are ones that names can tell. Where only the samples are called like a colour (GFP_1 beside RFP_1, whose
 * colours are called 1 and 2) no name says that they are samples: such an experiment is left out.
 *
 * RANDOM_SEED and RANDOM_EXPERIMENTS try others and more of them.
 */
const PLAIN = [["WT", "KO"], ["ctrl", "siRNA"], ["DMSO", "drug"], ["HeLa", "U2OS"], ["KRAS", "LC3", "empty"], ["siCtrl", "siNCL"], ["0h", "24h"], ["10uM", "100uM"], ["対照", "処理"], ["A", "B", "C"], ["mouse1", "mouse2"], ["slide 1", "slide 2"],
  ["1", "2", "3"], ["p53", "p21"], ["T1", "T2"], ["Day1", "Day2"], ["+Dox", "-Dox"], ["350", "470"],
  ["control", "treated"], ["mock", "infected"], ["male", "female"], ["liver", "kidney"], ["37C", "42C"], ["pH5", "pH7"], ["S", "G1", "G2"], ["Dox+", "Dox-"], ["0.1", "1"], ["0.5uM", "5uM"]];
const STAINED = [["GFP", "RFP"], ["GFP", "mCherry"], ["EV", "GFP"], ["DAPI", "GFP", "RFP"], ["H2B-GFP", "H2B-RFP"], ["HeLa GFP", "HeLa mCherry"], ["GFP-NLS", "RFP-NLS"], ["NCL-KO", "WT"], ["NCL KD", "UBF KD"], ["siNCL", "siUBF"], ["red", "green"], ["Lamin", "Actin"], ["GFP+", "GFP-"]];
const COUNTED = [["C1", "C2"], ["C1", "C2", "C3"], ["c1", "c2"], ["w1", "w2"], ["W1", "W2", "W3"], ["c1", "c2", "c3", "c4"]];
const PLACES = [["1", "2", "3"], ["01", "02"], ["001", "002", "003"], ["s1", "s2"], ["A01", "A02", "B01", "C01"], ["img1", "img2"], ["f01", "f02"], ["cell 1", "cell 2"], ["(1)", "(2)"], ["#1", "#2"], ["1-1", "1-2", "2-1"], ["20x", "63x"], ["t0", "t1"], ["z0", "z1"], ["2026-12-24", "2026-12-25"], ["_1", "_2"],
  ["field1", "field2"], ["pos1", "pos2"], ["cell1", "cell2"], ["x20", "x40"], ["IMG_0001", "IMG_0002"]];
const COLOURS = [["DAPI", "GFP"], ["DAPI", "GFP", "RFP"], ["DAPI", "Cy5"], ["DAPI", "KRAS"], ["DAPI", "LC3", "p62"], ["Hoechst 33342", "Alexa 488"], ["FITC", "TRITC"], ["405", "488", "561"], ["ch00", "ch01"], ["ch1", "ch2", "ch3"], ["c1", "c2"], ["C1", "C2", "C3"], ["w1", "w2"],
  ["w1DAPI", "w2GFP"], ["1_DAPI", "2_GFP"], ["BF", "GFP"], ["blue", "green", "red"], ["nuclei", "actin"], ["DAPI", "GFP", "merge"], ["c1", "c2", "c1-2"], ["DAPI", "アクチン"],
  ["青", "緑"], ["Phase", "Green"], ["Channel1", "Channel2"], ["DAPI-405", "GFP-488"], ["DAPI", "NCL-Alexa488"], ["DAPI", "H3K4me1", "H3K4me3"], ["DAPI", "IL-1a", "IL-1b"], ["DAPI", "α-actin", "β-actin"], ["DAPI", "S6", "pS6"], ["DAPI", "γH2AX"], ["DAPI", "CD3+", "CD8"], ["DAPI", "NCL (rabbit)", "NCL (mouse)"]];
/** Colours that only stand out beside a dye, and pictures of several. */
const UNKNOWN = /^(?:KRAS|LC3|p62|H3K4me\d|IL-1.|p?S6|γH2AX|CD\d\+?|merge|c1-2)$/;

/** Numbers between 0 and 1, the same ones for the same start. */
function numbers(start: number) {
  let state = start;
  return () => {state = state + 0x6d2b79f5 | 0;let value = Math.imul(state ^ state >>> 15, 1 | state);value ^= value + Math.imul(value ^ value >>> 7, 61 | value);return ((value ^ value >>> 14) >>> 0) / 2 ** 32;};
}
/** One of a list, and some of it in any order. */
const picking = (random: () => number) => ({
  pick: <T>(list: readonly T[]) => list[Math.floor(random() * list.length)],
  some: <T>(list: readonly T[], most: number) => {const own = [...list], out: T[] = [];for (let count = 1 + Math.floor(random() * most); count > 0 && own.length; count--) out.push(...own.splice(Math.floor(random() * own.length), 1));return out;}});
interface Experiment {files: Array<ChosenFile & {image: string}>; absent: Named[]}
function experiment(random: () => number): Experiment | null {
  const {pick, some} = picking(random);
  const condition = some(pick(pick([PLAIN, STAINED, STAINED, COUNTED])), 3), place = random() < 0.85 ? some(pick(PLACES), 3) : [""], second = random() < 0.2 ? some(pick(PLACES), 2) : [""], colours = pick(COLOURS), colour = [colours[0], ...some(colours.slice(1), 2)];
  // The colour stands last in most names, else first or in the middle; any part may be a folder. A letter and a number count
  // channels at the end of a name, where programs write them, or as Fiji does in front of it: elsewhere they are samples.
  const parts: Array<{kind: "image" | "colour"; texts: readonly string[]}> = [condition, place, second].filter(texts => texts[0]).map(texts => ({kind: "image", texts}));
  const letter = /^[cw]\d$/i.test(colour[0]), at = letter || random() < 0.7 ? parts.length : Math.floor(random() * parts.length);
  parts.splice(at, 0, {kind: "colour", texts: colour});
  const usual = pick(["_", "_", "-", " "]), folder = random() < 0.3 ? Math.floor(random() * (parts.length - 1)) : -1, gaps = parts.map((_, at) => at === folder ? "/" : random() < 0.9 ? usual : pick(["_", "-", " "]));
  const files: Experiment["files"] = [], absent: Named[] = [], kept = random() < 0.4 ? 0.7 : 1;
  for (let round = 1; round <= (random() < 0.3 ? 2 : 1); round++) {
    let names = [{name: "", image: "", sample: "", colour: ""}];
    parts.forEach(({kind, texts}, at) => {names = names.flatMap(own => texts.map(text => ({name: own.name + text + (at < parts.length - 1 ? gaps[at] : ".tif"), image: kind === "image" ? `${own.image}|${text}` : own.image, sample: texts === condition ? text : own.sample, colour: kind === "colour" ? text : own.colour})));});
    for (const {name, image, colour} of names) {
      if (random() > kept) {if (random() < 0.5) absent.push({round, name});continue;}
      files.push({id: `${round}:${name}`, round, name, image: `${round}${image}`, facts: {colours: colour === "c1-2" || colour === "merge" && random() < 0.7 ? 3 : random() < 0.02 ? 2 : 1, size: [512, 512]}});
    }
    // What tells the colours has to be there: two names that are known, or a dye beside samples that are not called like one.
    // Else the samples may as well be the colours. And so they may where every sample is left in one colour of its own.
    const left = [...files, ...absent].flatMap(own => own.round === round ? names.filter(({name}) => name === own.name) : []), seen = new Set(left.flatMap(({colour}) => UNKNOWN.test(colour) ? [] : [colour]));
    if (!left.some(a => left.some(b => a.sample === b.sample !== (a.colour === b.colour)))) return null;
    if (seen.size < (condition.includes("DAPI") || ![...seen].some(text => /DAPI|Cy5|Hoechst|Alexa|TRITC|FITC/.test(text)) ? 2 : 1)) return null;
  }
  return files.length > 1 ? {files, absent} : null;
}
/** Samples whose stains were chosen folder by folder, each folder a selection with the same names. */
function folders(random: () => number): Experiment {
  const {pick, some} = picking(random), samples = some(pick([...PLAIN, ...STAINED, ...COUNTED]), 3), places = some(pick(PLACES), 3), stains = 2 + Math.floor(random() * 2), named = random() < 0.5, files: Experiment["files"] = [], absent: Named[] = [];
  let round = 0;
  for (const sample of samples) for (let stain = 0; stain < stains; stain++) {
    round++;
    for (const place of places) {
      const name = `${named ? `${sample}_` : ""}${place}.tif`;
      if (random() < 0.15) {if (random() < 0.5) absent.push({round, name});}
      else files.push({id: `${round}:${name}`, round, name, image: `${sample}|${place}`, facts: {colours: 1, size: [512, 512]}});
    }
  }
  return {files, absent};
}
/** The fields that hold files of two images, with all names of their selections. */
function mixed({files, absent}: Experiment, shown: readonly Shown[] = []): string[] {
  const places = fieldsOf(files, absent, shown), found = new Map<string, Experiment["files"]>();
  for (const file of files) {const {field} = places.get(file.id)!;found.set(field, [...(found.get(field) ?? []), file]);}
  return [...found.values()].filter(own => new Set(own.map(({image}) => image)).size > 1).map(own => `${own.map(({id}) => `${id} = ${places.get(id)!.place.token}`).sort().join(" + ")} among ${[...files, ...absent].filter(({round}) => own.some(file => file.round === round)).map(({name}) => name).sort().join("|")}`);
}

describe("experiments made up at random", () => {
  it("never put two images into one field, by their names or after the researcher joined some rows", () => {
    const random = numbers(Number(process.env.RANDOM_SEED ?? 20261225)), wrong: string[] = [];let images = 0, found = 0, joined = 0;
    for (let count = 0; count < Number(process.env.RANDOM_EXPERIMENTS ?? 1000); count++) {
      const own = experiment(random);
      if (!own) continue;
      wrong.push(...mixed(own));
      const places = fieldsOf(own.files, own.absent), single = own.files.filter(({id}) => !places.get(id)!.place.composite);
      for (const files of Object.values(Object.groupBy(single, ({image}) => image))) if (files!.length > 1) {images++;found += Number(new Set(files!.map(({id}) => places.get(id)!.field)).size === 1);}
      // The researcher marks the rows of one image, as they see them.
      const image = own.files[Math.floor(random() * own.files.length)].image, rows = single.filter(file => file.image === image);
      if (new Set(rows.map(({id}) => places.get(id)!.field)).size < 2) continue;
      joined++;
      const decision: Shown = {kind: "join", files: rows.map(({round, name}) => ({round, name}))}, after = fieldsOf(own.files, own.absent, [decision]);
      wrong.push(...mixed(own, [decision]).map(row => `after joining ${rows.map(({id}) => id).join(", ")}: ${row}`));
      expect(new Set(rows.map(({id}) => after.get(id)!.field)).size).toBe(1);
      expect(new Set(rows.map(({id}) => after.get(id)!.place.token)).size).toBe(rows.length);
    }
    expect(wrong).toEqual([]);
    // That nothing is joined wrongly would be true of a reading that joins nothing.
    expect(found / images).toBeGreaterThan(0.4);
    expect(joined).toBeGreaterThan(100);
  }, Math.max(60_000, 20 * Number(process.env.RANDOM_EXPERIMENTS ?? 0)));
  it("join the stains chosen folder by folder for one sample only, and call every image after its folder", () => {
    const random = numbers(Number(process.env.RANDOM_SEED ?? 20261225)), wrong: string[] = [];
    for (let count = 0; count < Number(process.env.RANDOM_EXPERIMENTS ?? 1000) / 5; count++) {
      const own = folders(random), alone = fieldsOf(own.files, own.absent), images = Object.values(Object.groupBy(own.files, ({image}) => image)).filter(files => files!.length > 1);
      wrong.push(...mixed(own));
      if (!images.length) continue;
      const rows = images[Math.floor(random() * images.length)]!, decision: Shown = {kind: "join", files: rows.map(({round, name}) => ({round, name}))}, after = fieldsOf(own.files, own.absent, [decision]), joined = new Set(rows.map(({round}) => round));
      wrong.push(...mixed(own, [decision]).map(row => `after joining ${rows.map(({id}) => id).join(", ")}: ${row}`));
      // The selections that were marked are joined name by name, each with a channel of its own; the others stay as they were.
      const all = `after joining ${rows.map(({id}) => id).join(", ")} among ${own.files.map(({id}) => `${id} = ${after.get(id)!.place.token}`).join(", ")}`;
      for (const files of images) expect(new Set(files!.filter(({round}) => joined.has(round)).map(({id}) => after.get(id)!.field)).size, all).toBeLessThan(2);
      const channels = new Map(rows.map(({id, round}) => [round, after.get(id)!.place.token]));
      expect(new Set(channels.values()).size).toBe(rows.length);
      for (const {id, round} of own.files) expect(after.get(id)!.place.token).toBe(joined.has(round) ? channels.get(round) : alone.get(id)!.place.token);
    }
    expect(wrong).toEqual([]);
  });
});
