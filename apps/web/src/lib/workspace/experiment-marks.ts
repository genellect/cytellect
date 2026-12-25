/**
 * What one folder or file name says about an experiment, stretch by stretch: a run (`Rep1`), an animal (`mouse12`), a
 * date, an amount with its unit (`10 µM`, `24h`), the count of an image, a word. A stretch that can mean several things
 * (`P3`, `#1`, a number alone) is kept as what it is: what the names of the others say decides about it, or nobody does
 * (experiment-reading.ts).
 *
 * Some characters are written as escapes: the bundled font covers the words of the screen, and these are only compared.
 */
import {controlGroup} from "./automatic-setup";
import {CHANNEL_MARKER, OTHER_MARKER, isProcessing} from "./channel-words";
import {tokens, type Token} from "./name-parts";

/** `image` counts what lies below a run or an animal (a field, a section, a well); `mark` is a letter with a number, or a
 * number after `#`; `side` is right or left, front or back; `lens` is the magnification; `none` says how a picture was
 * made or saved. */
export type Says = "run" | "animal" | "date" | "image" | "amount" | "side" | "number" | "mark" | "word" | "lens" | "none";
export interface Mark {
  says: Says; text: string; start: number; end: number;
  /** Marks with the same key say the same, however they are written. */
  key: string;
  /** The word that counts (`rep`, `mouse`), the kind of an amount, the letter of a mark. */
  name: string;
  /** The count, or the amount in one unit for all of its kind; NaN for words. */
  value: number;
  /** Written on to what stands before it (`KO1`, `10uM1`). */
  glued: boolean;
}

/** The text with full-width letters and digits written the usual way, character by character. */
const plain = (text: string) => [...Array(text.length).keys()].map(at => {const own = text[at].normalize("NFKC");return own.length === 1 ? own : text[at];}).join("");
const fold = (text: string) => text.normalize("NFKC").toLowerCase();

/* Words that count something: Rep 1, mouse12, slide 3. */
const RUN = /^(?:(?:bio(?:l|logical)?)?rep(?:s|eats?|licates?|lica|l)?|exp(?:t|eriments?)?|runs?|trials?|\u5b9f\u9a13|\u53cd\u5fa9)$/;
/** A repeat of the measurement alone is no run (techrep2, technical replicate 2). */
const TECHNICAL = /^tech(?:nical)?(?:rep(?:s|eats?|licates?|l)?)?$/;
const ANIMAL = /^(?:mouse|mice|rats?|animals?|rabbits?|hamsters?|pigs?|dogs?|monkeys?|macaques?|sheep|fish(?:es)?|zebrafish|larva[e]?|embryos?|fl(?:y|ies)|worms?|pups?|donors?|patients?|subjects?|participants?|individuals?|cases?|persons?|\u30de\u30a6\u30b9|\u30e9\u30c3\u30c8|\u500b\u4f53|\u60a3\u8005|\u30c9\u30ca\u30fc|\u75c7\u4f8b|\u80da|\u52d5\u7269)$/;
const IMAGE = /^(?:im|images?|img|pic(?:ture)?s?|photos?|snap(?:shot)?s?|capture|acquisition|series|scene|fo?vs?|fld|fields?|views?|pos(?:ition)?s?|sites?|spots?|rois?|regions?|areas?|sections?|slices?|slides?|coverslips?|cs|wells?|dish(?:es)?|chambers?|lanes?|tiles?|z?stacks?|z|t|tp|f|xy|frames?|cells?|nucle(?:us|i)|file|copy|part|\u8996\u91ce|\u753b\u50cf|\u5199\u771f|\u5207\u7247|\u7d30\u80de|\u30b9\u30e9\u30a4\u30c9|\u30a6\u30a7\u30eb)$/;
/** A picture of a paper (Fig. 4d): its number tells pictures apart, and nobody knows what else. */
const FIGURE = /^(?:(?:ext|supp?l?|ed)?figs?|figures?|panels?|tables?|\u56f3)$/;
/** A number behind one of these is the name of a group (group 2, clone5). */
const GROUP = /^(?:groups?|grp|cond(?:itions?)?|treatments?|genotypes?|strains?|clones?|\u7fa4|\u6761\u4ef6)$/;
const NUMBER = /^(?:no|nr|num|number)$/;
/** Behind a number: the 1st time, the 3rd animal, the 2nd sheet. */
const AFTER: Array<[Says, RegExp]> = [["run", /^\u56de(?:\u76ee)?(?:\u306e?\u5b9f\u9a13)?/], ["animal", /^(?:\u5339|\u982d|\u7fbd|\u500b\u4f53)(?:\u76ee)?/], ["image", /^(?:\u679a|\u756a|\u8996\u91ce|\u5207\u7247|\u753b\u50cf)(?:\u76ee)?/]];
/** A counting word written on to another one: `WTrep`, `siCtrlRep`, `untreatedMouse`. */
const ENDING = /^(.+?)((?<=\p{Ll})(?:Rep|Exp|Mouse|Rat|Animal|Donor|Patient|Fish|Embryo|Img|Image|Cell|Slide|Field|Fov)|(?<=\p{Lu})(?:rep|exp|mouse|rat|animal|donor|patient|fish|embryo|img|image|cell|slide|field|fov)|\u30de\u30a6\u30b9|\u30e9\u30c3\u30c8|\u500b\u4f53|\u60a3\u8005|\u30c9\u30ca\u30fc|\u5b9f\u9a13|\u8996\u91ce|\u753b\u50cf|\u5207\u7247)$/u;
/** In-situ hybridisation is no fish. */
const HYBRIDISED = /^(?:r|d|c)na$|^(?:sm|q|i|m|hcr|immuno|multiplex|multi)$/;
/** The numbers of the dyes: `Mouse488` is an antibody. */
const DYES = new Set([350, 405, 430, 488, 514, 532, 546, 555, 561, 568, 594, 610, 633, 635, 647, 660, 680, 700, 750, 790]);
/** Cell lines that are called by a letter and a number. */
const LINE = /^(?:a(?:172|375|431|498|549|673|2058|2780)|h(?:226|292|358|441|446|460|520|522|1299|1650|1703|1792|1975|2030|2122|2228)|j774|k562|l929|u(?:87|118|251|373|937)|v79)$/;

/** What a counting word counts. */
const counts = (word: string): Says | null => {const text = fold(word);return TECHNICAL.test(text) ? "image" : RUN.test(text) ? "run" : ANIMAL.test(text) ? "animal" : IMAGE.test(text) ? "image" : null;};
/** Words that count the same thing: rep and replicate, exp and experiment, mouse and mice. */
const family = (word: string) => {const text = fold(word);return /^(?:bio.*)?rep|\u53cd\u5fa9/.test(text) ? "rep" : RUN.test(text) ? "exp" : text.replace(/ies$/, "y").replace(/(?<=.{3})s$/, "").replace("mice", "mouse");};

/** Units of time, in hours. */
const TIMES: Record<string, number> = {s: 1 / 3600, sec: 1 / 3600, secs: 1 / 3600, min: 1 / 60, mins: 1 / 60, minute: 1 / 60, minutes: 1 / 60, h: 1, hr: 1, hrs: 1, hour: 1, hours: 1, hpi: 1, hpf: 1, hpt: 1,
  d: 24, day: 24, days: 24, dpi: 24, dpf: 24, dpp: 24, dpt: 24, div: 24, w: 168, wk: 168, wks: 168, week: 168, weeks: 168, wpi: 168, mo: 730, month: 730, months: 730, y: 8760, yr: 8760, yrs: 8760, year: 8760, years: 8760,
  "\u79d2": 1 / 3600, "\u5206": 1 / 60, "\u6642\u9593": 1, "\u65e5": 24, "\u65e5\u76ee": 24, "\u65e5\u5f8c": 24, "\u9031": 168, "\u9031\u9593": 168, "\u9031\u9f62": 168};
/** Words of time in front of their number (Day5), and other words that a condition's number follows. */
const TIME_BEFORE = /^(?:days?|div|weeks?|wk|months?|hours?)$/, LEVEL = /^(?:stage|passage|moi|ph|dose)$/;
const PREFIX: Record<string, number> = {f: 1e-15, p: 1e-12, n: 1e-9, u: 1e-6, "\u03bc": 1e-6, m: 1e-3, c: 1e-2, k: 1e3, "": 1};
const UNIT = /^([fpnu\u03bcmck]?)(m|mol|g|l|gy|pa|j|w|v|hz|iu)((?:per|-|_| )?(?:ml|l|kg|cm2?|min))?$/;
interface Unit {kind: string; size: number; length: number}
/** The kind and size of a unit. A single letter is one only where it is commonly used so (24h, 20x, 37C, 1M). */
function unitOf(word: string): Unit | null {
  const text = fold(word), {length} = word;
  if (text.length === 1 && !/^[hdswxXMCHDW]$/.test(word)) return null;
  if (Object.hasOwn(TIMES, text)) return {kind: "time", size: TIMES[text], length};
  if (text === "x" || text === "\u500d") return {kind: "x", size: 1, length};
  if (/^(?:o?c|deg(?:rees?)?c?|\u5ea6)$/.test(text)) return {kind: "\u00b0c", size: 1, length};
  const [, prefix, base, per = ""] = UNIT.exec(text) ?? [];
  if (base) return {kind: base + per.replace(/^(?:per|[-_ ])/, ""), size: PREFIX[prefix], length};
  return /^(?:mmhg|moi|rpm|px|bp|kb|kda|nt|fps|units?|\u679a)$/.test(text) ? {kind: text, size: 1, length} : null;
}
/** The unit that a word begins with, also where the next word is written on to it (15minAL140, 0mMIPTG, 20xWater). */
function unitIn(word: string): Unit | null {
  for (let length = word.length; length > 0; length--) {
    const own = word.slice(0, length), unit = (length === word.length || /^\p{Lu}/u.test(word.slice(length)) && /\p{Ll}|^[munp]M$/u.test(own)) && unitOf(own);
    if (unit) return unit;
  }
  return null;
}

const MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec";
const YEAR = "20[0-3]\\d|19[89]\\d", MONTH = "0[1-9]|1[0-2]", DAY = "0[1-9]|[12]\\d|3[01]", SHORT = "1\\d|2\\d";
/** Dates of a year, a month and a day. Four digits (0304) and a month without its year (Sep4 is a gene) are none. */
const DATES: Array<{pattern: RegExp; fits?: (a: number, b: number, c: number) => boolean}> = [
  {pattern: `(?<!\\d)(${YEAR})([-_. ]?)(${MONTH})\\2(${DAY})(?:[-_ T]?(?:[01]\\d|2[0-3])[0-5]\\d(?:[0-5]\\d)?)?(?!\\d)`},
  {pattern: `(?<!\\d)(${YEAR})([-_.])(\\d{1,2})\\2(\\d{1,2})(?!\\d)`, fits: (_: number, b: number, c: number) => month(b) && day(c) || day(b) && month(c)},
  {pattern: `(?<!\\d)(\\d{1,2})([-_.])(\\d{1,2})\\2(?:${YEAR})(?!\\d)`, fits: (a: number, b: number) => month(a) && day(b) || day(a) && month(b)},
  {pattern: "(?<!\\d)(\\d\\d?)([-.])(\\d\\d?)\\2(\\d\\d?)(?!\\d)", fits: dated},
  {pattern: "(?<!\\d)(\\d\\d)()(\\d\\d)(\\d\\d)(?!\\d)", fits: dated},
  {pattern: `(?<!\\d)\\d{1,2}[-_. ]?(?:${MONTHS})[a-z]*[-_. ]?(?:${YEAR}|${SHORT})(?!\\d)`},
  {pattern: `(?<![a-z])(?:${MONTHS})[a-z]*[-_. ]?\\d{1,2}[-_., ]{1,2}(?:${YEAR})(?!\\d)`},
  {pattern: "(?:\\d{2,4}\u5e74)?\\d{1,2}\u6708\\d{1,2}\u65e5(?!\u76ee|\u5f8c)"},
].map(({pattern, fits}) => ({pattern: new RegExp(pattern, "giu"), fits}));
const month = (value: number) => value > 0 && value < 13, day = (value: number) => value > 0 && value < 32, recent = (value: number) => value >= 10 && value < 30;
/** Three short numbers are a date when one of them can be a year of this time, and the others a month and a day. */
function dated(a: number, b: number, c: number): boolean {return recent(a) && month(b) && day(c) || recent(c) && (month(a) && day(b) || day(a) && month(b));}
function datesOf(text: string): Array<[start: number, end: number]> {
  const found: Array<[number, number]> = [];
  for (const {pattern, fits} of DATES) for (const match of text.matchAll(pattern)) {
    const start = match.index, end = start + match[0].length;
    if ((!fits || fits(Number(match[1]), Number(match[3]), Number(match[4]))) && !found.some(([from, to]) => start < to && end > from)) found.push([start, end]);
  }
  return found;
}

const SIDE = /^(?:left|right|lt|rt|front|back|ipsi(?:lateral)?|contra(?:lateral)?|\u5de6\u5074?|\u53f3\u5074?|\u524d|\u5f8c)$/;
/** How a picture was made or saved, and that it was chosen; with a number the latter are names (BEST4 is a gene). */
const MADE = /^(?:processing|airyscan|deconvolution|z-?stack|compressed|scalebars?|annotated|snap|untitled|experiment|tiff?|czi|nd2|lif|lsm|jpe?g|\u30b3\u30d4\u30fc)$/;
const CHOSEN = /^(?:chosen|selected|representative|examples?|good|nice|best|ok|final)$/;
/** Words of processing that also name a condition (an empty vector, old animals, cells kept in the dark). */
const CONDITION = /^(?:blank|empty|dark|old|new|test|bottom|top|upper|lower|middle|cent(?:er|re)|side|whole|raw)$/;

/** Whether a word is another one with a letter left out, added or changed, or with two in the wrong order (contorl). */
function nearly(a: string, b: string): boolean {
  let from = 0, end = 0;
  while (a[from] && a[from] === b[from]) from++;
  while (end < Math.min(a.length, b.length) - from && a.at(-1 - end) === b.at(-1 - end)) end++;
  const [x, y] = [a.slice(from, a.length - end), b.slice(from, b.length - end)];
  return x.length < 2 && y.length < 2 || x.length === 2 && x === [...y].reverse().join("");
}
const LONG = ["control", "untreated", "vehicle"];
/** A word as it is compared: a control that is misspelt is one all the same. */
const spelt = (text: string) => {const word = fold(text).replace(/[\s_.-]+/g, "");return word.length > 5 ? LONG.find(own => nearly(word, own)) ?? word : word;};

/** A label cut into words, so that a control is found in MYO10WT as well, and where it is misspelt. */
export const wordsOf = (label: string) => tokens(label.replace(/wild[ _-]?type/gi, "wildtype").replace(/(?<=\p{Ll})(?=\p{Lu})/gu, " ")).filter(({kind}) => kind !== "between").map(({text}) => LONG.includes(spelt(text)) ? spelt(text) : text).join(" ");
export const isControl = (text: string) => controlGroup([text]) !== null || controlGroup([wordsOf(text)]) !== null;

const digits = (token: Token | undefined) => token?.kind === "number", wordy = (token: Token | undefined) => token?.kind === "word" || token?.kind === "known";
/** A plus sign says something (WT+dox, +/-, Dox+). So may a minus sign that stands on one side of a word (-Dox, Dox-_1,
 * -/-), beside names that have a plus there; between two words it is a hyphen. */
function signOf(text: string, at: number, cut: readonly Token[]): {key: string; from: number; to: number} | null {
  const sex = text.search(/[\u2640\u2642]/);
  if (sex >= 0) return {key: text[sex], from: sex, to: sex + 1};
  const signs = text.replace(/[^+-]/g, ""), double = /^[_ ]?-[_:;/ ]?-/.test(text);
  const before = wordy(cut[at + 1]) && (at === 0 || /[_ (]-$/.test(text)) && !text.startsWith("-_"), behind = wordy(cut[at - 1]) && (at === cut.length - 1 || /^-[_ )]/.test(text));
  if (!signs || !signs.includes("+") && !double && !before && !behind) return null;
  // The hyphen that parts a sign from the next word is none (+/+-3).
  return {key: signs.length > 2 ? signs.replace(/^-(?=\+)|(?<=\+)-$/g, "") : signs, from: text.search(/[+-]/), to: text.search(/[+-][^+-]*$/) + 1};
}

/** The marks of a name, in order. `named`: words that count nothing here, because the other names use them otherwise (pos
 * beside neg). */
export function marksOf(text: string, named: ReadonlySet<string> = new Set()): Mark[] {
  const found: Mark[] = [], even = plain(text), dates = datesOf(even);
  const add = (says: Says, start: number, end: number, more: Partial<Mark> = {}) => {
    const own = text.slice(start, end);
    found.push({says, text: own, start, end, key: spelt(own), name: "", value: NaN, glued: found.at(-1)?.end === start, ...more});
  };
  const cut = tokens(even).filter(token => !dates.some(([start, end]) => token.start < end && token.end > start));
  const start = (index: number) => cut[index].start, end = (index: number) => cut[index].end, word = (index: number) => wordy(cut[index]) ? cut[index].text : "";
  const number = (index: number) => Number(cut[index].text.normalize("NFKC").replace(/\D/g, "") || NaN);
  /** The next piece that is no separator. */
  const next = (index: number) => cut[index + 1]?.kind === "between" ? index + 2 : index + 1;
  /** What stands between two pieces beside each other; null when it is more than a separator. */
  const gap = (a: number, b: number) => !cut[b] || b > a + 1 && !(b === a + 2 && cut[a + 1].kind === "between") ? null : even.slice(end(a), start(b));
  /** Whether a piece is written on to the one before it, and whether nothing is written on to it. */
  const onto = (index: number) => index > 0 && !!cut[index] && cut[index].kind !== "between" && start(index) === end(index - 1) && cut[index - 1].kind !== "between";
  const open = (index: number) => !cut[index + 1] || cut[index + 1].kind === "between" || start(index + 1) > end(index);

  /* Rules for a stretch that begins with a number. Each returns where the next one begins, or null. */
  type Rule = (index: number) => number | null;
  /** 0.5, 2,5 uM, and 0_5uM or 1p5h as some write it: the last piece of a number, and its value. */
  const decimal = (index: number): {last: number; value: number} => {
    const between = cut[index + 1]?.kind === "between" && digits(cut[index + 2]) ? cut[index + 1].text : "", zero = cut[index].text === "0", unit = !!word(index + 3) && onto(index + 3) && !!unitIn(word(index + 3));
    const point = /^[.,]$/.test(between) && (zero || unit) || /^[_-]$/.test(between) && zero && unit || /^p$/i.test(word(index + 1)) && digits(cut[index + 2]) && onto(index + 1) && onto(index + 2) && unit;
    return point ? {last: index + 2, value: Number(`${cut[index].text}.${cut[index + 2].text}`)} : {last: index, value: number(index)};
  };
  const amount = (index: number): number => {
    const {last, value} = decimal(index), after = next(last), space = gap(last, after), behind = word(after), sign = cut[last + 1]?.kind === "between" ? cut[last + 1].text : "";
    if (/^ ?%/.test(sign)) {add("amount", start(index), end(last) + sign.indexOf("%") + 1, {name: "%", value, key: `${value}%`});return last + 1;}
    if (/^ ?\u00b0/.test(sign) && behind.toLowerCase() === "c") {add("amount", start(index), end(after), {name: "\u00b0c", value, key: `${value}\u00b0c`});return after + 1;}
    /** What is written on to a unit or a counting word begins a stretch of its own. */
    const rest = (length: number) => {if (length === behind.length) return after + 1;cut.splice(after, 1, {...cut[after], text: behind.slice(length), start: start(after) + length});return after;};
    if (space === "" && behind) for (const [says, pattern] of AFTER) {
      const own = pattern.exec(behind);
      if (own) {add(says, start(index), start(after) + own[0].length, {name: says === "run" ? "exp" : "", value, key: `${value}`});return rest(own[0].length);}
    }
    const near = space === "" || space === " " || /^[_-]$/.test(space ?? "") && behind.length > 1;
    const unit = behind && near && (!space || open(after)) && !(/^[MCHDW]$/.test(behind) && value < 10) ? unitIn(behind) : null;
    if (unit?.kind === "x") {
      // 1024x1024 and 2x3 are the size of a picture. A tag that is there several times is a construct (3xFLAG); a lens has
      // its own numbers and may name its medium (20xWater).
      if (digits(cut[after + 1]) && onto(after + 1) && !(value > 9 && value < 101 && number(after + 1) < 5)) {add("none", start(index), end(after + 1));return after + 2;}
      if (unit.length < behind.length && value < 10) return name(index);
      add("lens", start(index), end(after), {name: "x", value, key: fold(even.slice(start(index), end(after)))});return after + 1;
    }
    if (unit) {
      const size = Number((value * unit.size).toPrecision(6));
      add("amount", start(index), start(after) + unit.length, {name: unit.kind, value: value * unit.size, key: `${size}${unit.kind}`});return rest(unit.length);
    }
    if (space === "" && behind) {
      if (/^(?:st|nd|rd|th)$/i.test(behind)) {
        const thing = next(after), says = word(thing) ? counts(word(thing)) : null;
        add(says ?? "number", start(index), end(says ? thing : after), {name: says ? family(word(thing)) : "", value, key: `${value}`});return (says ? thing : after) + 1;
      }
      if (behind.length === 1 && open(after)) {add("number", start(index), end(after), {value, key: fold(even.slice(start(index), end(after)))});return after + 1;}
      // A unit that only this laboratory uses (2hap); other names begin with a number (9FA, 3D).
      if (behind.length > 1 && behind === behind.toLowerCase() && open(after) && !cut[after].says) {add("amount", start(index), end(after), {name: fold(behind), value, key: `${value}${fold(behind)}`});return after + 1;}
      return name(index);
    }
    const hash = index > 0 && cut[index - 1].kind === "between" && /#$/.test(cut[index - 1].text);
    add(hash || /^#/.test(sign) ? "mark" : "number", start(index) - (hash ? 1 : 0), end(last), {name: hash || /^#/.test(sign) ? "#" : "", value, key: `${value}`});return last + 1;
  };

  /* Rules for a stretch that begins with a word. */
  /** Counts written in one piece, as software does (r02c02f01p01, s1z2). */
  const chain: Rule = index => {
    let at = index;
    while (wordy(cut[at]) && digits(cut[at + 1]) && onto(at + 1) && (at === index || onto(at)) && (OTHER_MARKER.test(word(at)) || CHANNEL_MARKER.test(word(at)))) at += 2;
    if (at - index < 3 || cut[at] && onto(at)) return null;
    for (let from = index; from < at; from += 2) add("image", start(from), end(from + 1), {name: fold(word(from)), value: number(from + 1)});
    return at;
  };
  /** A letter of the plate and a number of two digits: A01, H012. */
  const well: Rule = index => {
    if (!/^[A-P]$/.test(word(index)) || !digits(cut[index + 1]) || !onto(index + 1) || !/^0\d\d?$/.test(cut[index + 1].text) || !open(index + 1)) return null;
    add("image", start(index), end(index + 1), {name: "well", value: number(index + 1)});return index + 2;
  };
  /** A counting word and its number: Rep1, mouse 12, WTrep3, slide_2, Rep A, MonkeyC. */
  const counted: Rule = index => {
    const whole = word(index), letter = open(index) ? /^(.*\p{Ll})([A-Z])$/u.exec(whole) : null;
    if (letter && ANIMAL.test(fold(letter[1]))) {add("animal", start(index), end(index), {name: family(letter[1]), value: letter[2].charCodeAt(0) - 64, key: fold(letter[2])});return index + 1;}
    const at = next(index), space = gap(index, at), ending = onto(index + 1) || digits(cut[at]) ? ENDING.exec(whole) : null, split = start(index) + (ending ? ending[1].length : 0), own = ending ? ending[2] : whole;
    if (space === null || !/^[ _\-.#=:(]{0,2}$/.test(space) || named.has(fold(own))) return null;
    const before = ending ? ending[1] : index > 1 ? word(index - 2) : "", says = TECHNICAL.test(fold(before)) && counts(own) === "run" ? "image" : counts(own), fish = /^fish$/i.test(own) && (own === "FISH" || HYBRIDISED.test(fold(before)));
    if (!says || fish || says === "animal" && (/^anti$/i.test(before) || digits(cut[at]) && DYES.has(number(at)))) return null;
    const unit = digits(cut[at]) && onto(at + 1) ? word(at + 1) : "";
    // The number of `mouse 12w` and `exp 200ms` belongs to its unit, and `T_1` is the first of the treated: a single letter
    // counts only what is written on to it (z3, t=5). Times are read as such (t0, T24).
    const mine = digits(cut[at]) && (!unit || unit.length === 1 && !/^[hdwx]$/i.test(unit)) && (own.length > 1 || /^=?$/.test(space)) && !(/^tp?$/i.test(whole) && space === "" && /^(?:0|[1-9]\d?)$/.test(cut[at].text));
    // Rep A, Mouse X, and fish numbered like wells (Fish-A1).
    const lettered = space && (says === "run" && /^[A-H]$/.test(word(at)) || says === "animal" && /^[A-Z]$/.test(word(at))) && (open(at) || digits(cut[at + 1]) && open(at + 1));
    if (!mine && !lettered) return null;
    if (ending) add("word", start(index), split);
    if (lettered) {
      const last = open(at) ? at : at + 1, key = fold(even.slice(start(at), end(last)));
      add(says, split, end(last), {name: family(own), value: key.charCodeAt(0) - 96, key});return last + 1;
    }
    const point = says === "run" && !unit && cut[at + 1]?.text === "." && digits(cut[at + 2]) ? 2 : 0;
    const last = unit && says === "image" ? at + 1 : at + point;
    add(says, split, end(last), {name: family(own), value: number(at), key: fold(even.slice(start(at), end(last))).replace(/^0+(?=\d)/, "")});
    if (!unit || last > at) return last + 1;
    // mouse 3L is the left of mouse 3, Rep1a a part of Rep1.
    add(/^[lr]$/i.test(unit) ? "side" : "image", start(at + 1), end(at + 1), {name: "part", value: fold(unit).charCodeAt(0) - 96});return at + 2;
  };
  /** Words whose number belongs to them: No. 3, Fig 4d, group 2, day 5, passage 7. */
  const numberedWord: Rule = index => {
    const at = next(index), space = gap(index, at), text = fold(word(index)), close = space !== null && /^[ _\-.#=:(]{0,2}$/.test(space), count = close && digits(cut[at]);
    if (count && open(at) && NUMBER.test(text)) {add("mark", start(index), end(at), {name: "#", value: number(at), key: `${number(at)}`});return at + 1;}
    if (count && FIGURE.test(text)) {
      const last = onto(at + 1) && word(at + 1).length === 1 ? at + 1 : at;
      add("mark", start(index), end(last), {name: "figure", value: number(at), key: fold(even.slice(start(at), end(last)))});return last + 1;
    }
    if (close && open(at) && GROUP.test(text) && (count || /^[A-Z]$/.test(word(at)))) {add("word", start(index), end(at), {key: `${text}${fold(cut[at].text)}`});return at + 1;}
    if (!count || !open(at) || !TIME_BEFORE.test(text) && !LEVEL.test(text)) return null;
    const point = LEVEL.test(text) && cut[at + 1]?.text === "." && digits(cut[at + 2]) && open(at + 2) && cut[at + 2].text.length === 1 ? 2 : 0;
    const value = Number(even.slice(start(at), end(at + point))) * (TIMES[text] ?? 1), kind = Object.hasOwn(TIMES, text) ? "time" : text;
    add("amount", start(index), end(at + point), {name: kind, value, key: `${Number(value.toPrecision(6))}${kind}`});return at + point + 1;
  };
  /** One letter, alone or with a number: A, P3, n=2, H1299, E12.5, and tp3. */
  const letter: Rule = index => {
    const text = fold(word(index)), at = next(index), space = gap(index, at), count = digits(cut[at]) && /^=?$/.test(space ?? "-");
    if (/^tp$/.test(text) && count && open(at)) {add("mark", start(index), end(at), {name: "t", value: number(at), key: `t${number(at)}`});return at + 1;}
    if (text.length !== 1) return null;
    if (count && open(at) && LINE.test(text + cut[at].text)) {add("word", start(index), end(at));return at + 1;}
    // A letter alone counts like a number (A, B, C), until the others show that it does not.
    if (!count && !onto(index) && open(index) && /^[a-z]$/.test(text)) {add("number", start(index), end(index), {name: "letter", value: text.charCodeAt(0) - 96, key: text});return index + 1;}
    // Embryonic days with their half; a whole number may count other things (E14).
    if (word(index) === "E" && count && cut[at + 1]?.text === "." && cut[at + 2]?.text === "5") {const value = Number(`${number(at)}.5`);add("amount", start(index), end(at + 2), {name: "e", value, key: `e${value}`});return at + 3;}
    if (count && open(at)) {add("mark", start(index), end(at), {name: text, value: number(at), key: `${text}${number(at)}`});return at + 1;}
    return null;
  };
  /** How a picture was made, with its number (crop01, MAX2). */
  const made: Rule = index => {
    const own = word(index), text = fold(own), count = digits(cut[index + 1]) && onto(index + 1) && open(index + 1);
    if (SIDE.test(text)) {add("side", start(index), end(index));return index + 1;}
    if (cut[index].says || CONDITION.test(text) || onto(index + 1) && !(count && own.length > 2) || !isProcessing(own) && !MADE.test(text) && (count || !CHOSEN.test(text) && !(own.length > 3 && counts(own) === "image"))) return null;
    add("none", start(index), end(count ? index + 1 : index));return index + (count ? 2 : 1);
  };
  /** Letters and digits written in one piece are one word up to its last letter (MYO10WT, H3K9me3, Cdk6A). */
  const name = (index: number): number => {
    let last = index;
    for (let at = index + 1; at < cut.length && onto(at); at++) if (wordy(cut[at]) && !(at - 1 > index && digits(cut[at - 1]) && word(at).length > 1 && unitOf(word(at)))) last = at;
    add("word", start(index), end(last));return last + 1;
  };

  const rules = [chain, well, counted, numberedWord, letter, made];
  for (let index = 0; index < cut.length;) {
    const {kind} = cut[index];
    if (kind === "between") {
      const sign = signOf(cut[index].text, index, cut);
      if (sign) add("word", start(index) + sign.from, start(index) + sign.to, {key: sign.key, name: /[+-]/.exec(sign.key)?.[0] ?? ""});
    }
    index = kind === "between" || kind === "id" ? index + 1 : kind === "number" ? amount(index) : rules.reduce<number | null>((next, rule) => next ?? rule(index), null) ?? name(index);
  }
  for (const [start, end] of dates) add("date", start, end, {key: (even.slice(start, end).match(/\d+|[a-z]{3,}/giu) ?? []).map(part => part.toLowerCase().replace(/^0+(?=\d)/, "")).join("-"), glued: false});
  return found.sort((a, b) => a.start - b.start);
}
