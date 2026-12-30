/**
 * What one folder or file name says about an experiment, stretch by stretch: a run (`Rep1`), an animal (`mouse12`), a
 * date, an amount with its unit (`10 µM`, `24h`), the count of an image, a word. A stretch that can mean several things
 * (`P3`, `#1`, a number alone) is kept as what it is: what the names of the others say decides about it, or nobody does
 * (experiment-reading.ts).
 *
 * Some characters are written as escapes: the bundled font covers the words of the screen, and these are only compared.
 */
import {ACQUISITION, CHANNEL_MARKER, OTHER_MARKER, controlGroup, isAntibody, isNuclei, isProcessing, wordKind} from "./channel-words";
import {tokens, type Token} from "./name-parts";

/** `image` counts what lies below a run or an animal (a field, a section, a well); `mark` is a letter with a number, or a
 * number after `#`; `side` is right or left, front or back; `lens` is the magnification; `none` says how a picture was
 * made or saved (`name`: "copy" and "enlarged" where it shows another one again). */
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

/** Whether numbers count something: 1, 2, 3, with few left out, or a longer row that begins later (GL10, GL11, GL12). */
export function counting(numbers: readonly number[]): boolean {
  const own = [...new Set(numbers)].sort((a, b) => a - b), last = own.at(-1)!;
  return own[0] <= 1 && last <= own.length + 1 || own.length > 2 && last - own[0] < 1.5 * own.length;
}
/** The text with full-width letters and digits written the usual way, character by character. */
const plain = (text: string) => [...Array(text.length).keys()].map(at => {const own = text[at].normalize("NFKC");return own.length === 1 ? own : text[at];}).join("");
const fold = (text: string) => text.normalize("NFKC").toLowerCase();

/* Words that count something: Rep 1, mouse12, slide 3. */
const RUN = /^(?:(?:bio(?:l|logical)?)?rep(?:s|eats?|licates?|lica|l)?|br|exp(?:t|eriments?)?|runs?|trials?|\u5b9f\u9a13|\u53cd\u5fa9)$/;
/** A repeat of the measurement alone is no run (techrep2, technical replicate 2). */
const TECHNICAL = /^tech(?:nical)?(?:rep(?:s|eats?|licates?|l)?)?$/;
const ANIMAL = /^(?:mouse|mice|maus|m[a\u00e4]use|souris|rats?|ratten?|tiere?|animals?|anm|rabbits?|hamsters?|pigs?|dogs?|monkeys?|macaques?|sheep|fish(?:es)?|zebrafish|larva[e]?|embryos?|fl(?:y|ies)|worms?|pups?|donors?|patients?|subjects?|participants?|individuals?|cases?|persons?|\u30de\u30a6\u30b9|\u30e9\u30c3\u30c8|\u500b\u4f53|\u60a3\u8005|\u30c9\u30ca\u30fc|\u75c7\u4f8b|\u80da|\u52d5\u7269)$/;
/** What a microscope or a researcher counts below a run or an animal. Folders with such a name and a number are fields,
 * wherever they stand (Keyence XY01, Leica Position001 and Series003, Zeiss Scene-01, Nikon Point0001, Evident Image_0001). */
const IMAGE = /^(?:im|images?|img|pic(?:ture)?s?|photos?|snap(?:shot)?s?|capture|acquisition|series|scene|seq|tracks?|fo?vs?|fld|fields?|views?|pos(?:ition)?s?|points?|sites?|spots?|rois?|regions?|areas?|sections?|slices?|slides?|coverslips?|cs|wells?|dish(?:es)?|chambers?|lanes?|tiles?|z?stacks?|z|t|tp|f|xy|frames?|cells?|nucle(?:us|i)|file|copy|part|\u8996\u91ce|\u4f4d\u7f6e|\u753b\u50cf|\u5199\u771f|\u5207\u7247|\u7d30\u80de|\u30b9\u30e9\u30a4\u30c9|\u30a6\u30a7\u30eb)$/;
/** What these count may be a run, a part of one, or a group: with a number they are a mark that is not used by itself. */
export const SEVERAL = /^(?:sets?|datasets?|batch(?:es)?|rounds?|sessions?|blocks?|cohorts?|litters?|cultures?|prep(?:s|arations?)?|plates?|samples?)$/;
/** Of these the ones that say no more than a number: folders that differ only by it are runs (Dataset II, Batch 3). */
export const REPEATED = /^(?:set|dataset|batch|round|session|block|cohort|prep)$/;
/** A picture of a paper (Fig. 4d): its number tells pictures apart, and nobody knows what else. */
const FIGURE = /^(?:(?:ext|supp?l?|ed)?figs?|figures?|panels?|tables?|\u56f3)$/;
/** A number behind one of these is the name of a group (group 2, clone5). */
const GROUP = /^(?:groups?|grp|cond(?:itions?)?|treatments?|genotypes?|strains?|clones?|\u7fa4|\u6761\u4ef6)$/;
const NUMBER = /^(?:no|nr|num|number)$/;
/** Behind a number: the 1st time, the 3rd animal, the 2nd sheet. */
const AFTER: Array<[Says, RegExp]> = [["run", /^\u56de(?:\u76ee)?(?:\u306e?\u5b9f\u9a13)?/], ["animal", /^(?:\u5339|\u982d|\u7fbd|\u500b\u4f53)(?:\u76ee)?/], ["image", /^(?:\u679a|\u756a|\u8996\u91ce|\u5207\u7247|\u753b\u50cf)(?:\u76ee)?/]];
const KANJI = "\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341";
/** A counting word written on to another one: `WTrep`, `siCtrlRep`, `untreatedMouse`. */
const ENDING = /^(.+?)((?<=\p{Ll})(?:Rep|Exp|Mouse|Rat|Animal|Donor|Patient|Fish|Embryo|Img|Image|Cell|Slide|Field|Fov)|(?<=\p{Lu})(?:rep|exp|mouse|rat|animal|donor|patient|fish|embryo|img|image|cell|slide|field|fov)|\u30de\u30a6\u30b9|\u30e9\u30c3\u30c8|\u500b\u4f53|\u60a3\u8005|\u30c9\u30ca\u30fc|\u5b9f\u9a13|\u8996\u91ce|\u753b\u50cf|\u5207\u7247)$/u;
/** In-situ hybridisation is no fish. */
const HYBRIDISED = /^(?:r|d|c)na$|^(?:sm|q|i|m|hcr|immuno|multiplex|multi)$/;
/** The numbers of the dyes: `Mouse488` is an antibody. */
const DYES = new Set([350, 405, 430, 488, 514, 532, 546, 555, 561, 568, 594, 610, 633, 635, 647, 660, 680, 700, 750, 790]);
/** Names of letters and numbers in one piece that look like something else: common cell lines, and the genes of Arabidopsis
 * (AT2G32415). */
const LINE = /^(?:a(?:172|375|431|498|549|673|2058|2780)|bhk21|bv2|c2c12|c3h10t1|cos[17]|d2f2(?:e2)?|du145|h(?:226|292|358|441|446|460|520|522|1299|1650|1703|1792|1975|2030|2122|2228)|h9c2|hap1|hct(?:8|15|116)|hek293t?|hep(?:3b|g2)|hl60|ht(?:22|29|1080)|huh7|imr90|j774|k562|l929|mc3t3|mcf(?:7|10a)|mda231|min6|mrc5|n2a|nih3t3|pc(?:3|9|12)|pnt[12]a|raw264|rpe1|skov3|sw(?:480|620)|t47d|thp1|u(?:2os|87|118|251|373|937)|v79|wi38|at[1-5cm]g\d{5})$/;

/** Roman numerals behind a counting word (Dataset II, DishIV); elsewhere they are part of a name (collagen IV). */
const ROMAN = /^(?:I{1,3}|IV|VI{0,3}|IX|XI{0,3}|XIV|XVI{0,3}|XIX|XX)$/, NUMERAL = /^(.*\p{Ll})(I{1,3}|IV|VI{0,3}|IX|XI{0,3}|XIV|XVI{0,3}|XIX|XX)$/u;
const roman = (text: string) => [...text].map(letter => ({I: 1, V: 5, X: 10})[letter] ?? NaN).reduce((sum, own, at, all) => sum + (own < (all[at + 1] ?? 0) ? -own : own), 0);

/** What a counting word counts. */
const counts = (word: string): Says | null => {const text = fold(word);return TECHNICAL.test(text) ? "image" : RUN.test(text) ? "run" : ANIMAL.test(text) ? "animal" : IMAGE.test(text) ? "image" : null;};
/** Whether a word means an animal or a person. FISH is a method. */
export const isLiving = (word: string) => word !== "FISH" && counts(word) === "animal";
/** Words that count the same thing: rep and replicate, exp and experiment, mouse and mice. */
const family = (word: string) => {
  const text = fold(word);
  if (/^(?:bio.*)?rep|^br$|\u53cd\u5fa9/.test(text)) return "rep";
  if (RUN.test(text)) return "exp";
  return /^(?:pos|series|cs|nucleus)$/.test(text) ? text : text.replace(/^prep.*/, "prep").replace(/ies$/, "y").replace(/(?<=[cs]h)es$/, "").replace(/(?<=..)s$/, "").replace("mice", "mouse").replace("larvae", "larva").replace("nuclei", "nucleus");
};

/** Units of time, in hours. */
const TIMES: Record<string, number> = {s: 1 / 3600, sec: 1 / 3600, secs: 1 / 3600, min: 1 / 60, mins: 1 / 60, minute: 1 / 60, minutes: 1 / 60, h: 1, hr: 1, hrs: 1, hour: 1, hours: 1, hpi: 1, hpf: 1, hpt: 1,
  d: 24, day: 24, days: 24, dpi: 24, dpf: 24, dpp: 24, dpt: 24, div: 24, w: 168, wk: 168, wks: 168, week: 168, weeks: 168, wpi: 168, mo: 730, month: 730, months: 730, y: 8760, yr: 8760, yrs: 8760, year: 8760, years: 8760,
  "\u79d2": 1 / 3600, "\u5206": 1 / 60, "\u6642\u9593": 1, "\u65e5": 24, "\u65e5\u76ee": 24, "\u65e5\u5f8c": 24, "\u9031": 168, "\u9031\u9593": 168, "\u9031\u9f62": 168};
/** Words of time in front of their number (Day5), and other words that a condition's number follows. */
const TIME_BEFORE = /^(?:days?|div|weeks?|wk|months?|hours?)$/, LEVEL = /^(?:stage|passage|moi|ph|dose)$/;
const PREFIX: Record<string, number> = {f: 1e-15, p: 1e-12, n: 1e-9, u: 1e-6, "\u03bc": 1e-6, m: 1e-3, c: 1e-2, k: 1e3, "": 1};
const UNIT = /^([fpnu\u03bcmck]?)(m|mol|g|l|gy|pa|j|w|v|hz|iu)((?:per|-|_| )?(?:ml|l|kg|cm2?|min))?$/;
interface Unit {kind: string; size: number; length: number}
/** The kind and size of a unit. A single letter is one only where it is commonly used so (24h, 20x, 37C, 1M). `sure`: behind a number with a point. */
function unitOf(word: string, sure = false): Unit | null {
  const text = fold(word), {length} = word;
  if (initial(word) && !(sure ? /^[hdswxXMCHDWVJgTmlU]$/ : /^[hdswxXMCHDW]$/).test(word)) return null;
  const spelled = /^(femto|pico|nano|micro|milli)(m|molar|mol|g|grams?|l|lit(?:er|re)s?)$/.exec(text);
  if (spelled) return {kind: spelled[2] === "molar" ? "m" : spelled[2].replace(/^(g|l).*/, "$1"), size: PREFIX[spelled[1] === "micro" ? "u" : spelled[1][0]], length};
  if (word === "U") return {kind: "unit", size: 1, length};
  if (Object.hasOwn(TIMES, text)) return {kind: "time", size: TIMES[text], length};
  if (/^[m\u00b5\u03bc]T$/.test(word) || sure && word === "T") return {kind: "t", size: word === "T" ? 1 : word[0] === "m" ? 1e-3 : 1e-6, length};
  if (text === "x" || text === "\u500d") return {kind: "x", size: 1, length};
  if (/^(?:o?c|deg(?:rees?)?c?|\u5ea6)$/.test(text)) return {kind: "\u00b0c", size: 1, length};
  const [, prefix, base, per = ""] = UNIT.exec(text) ?? [];
  if (base) return {kind: base + per.replace(/^(?:per|[-_ ])/, ""), size: PREFIX[prefix], length};
  return /^(?:mmhg|moi|rpm|rcf|px|bp|kb|kda|nt|fps|pp[mb]|[cp]fu|dyne?|units?|\u679a)$/.test(text) ? {kind: text.replace(/^units$/, "unit"), size: 1, length} : null;
}
/** The unit that a word begins with, also where the next word is written on to it (15minAL140, 0mMIPTG, 20xWater). */
function unitIn(word: string, sure = false): Unit | null {
  for (let length = word.length; length > 0; length--) {
    const own = word.slice(0, length), unit = (length === word.length || /^\p{Lu}/u.test(word.slice(length)) && /\p{Ll}|^[munp]M$/u.test(own)) && unitOf(own, sure);
    if (unit) return unit;
  }
  return null;
}

/** The months in English, German and French, whole or short. */
const MONTHS = "jan(?:uary|uar|vier)?|feb(?:ruary|ruar)?|f\u00e9v(?:rier)?|mar(?:ch|s)?|m\u00e4rz?|apr(?:il)?|avr(?:il)?|ma[iy]|jun[ei]?|juin|jul[iy]?|juillet|aug(?:ust)?|ao\u00fbt|sept?(?:emb(?:er|re))?|o[ck]t(?:ob(?:er|re))?|nov(?:emb(?:er|re))?|de[cz](?:emb(?:er|re))?|d\u00e9c(?:embre)?";
const YEAR = "20[0-3]\\d|19[89]\\d", MONTH = "0[1-9]|1[0-2]", DAY = "0[1-9]|[12]\\d|3[01]", SHORT = "1\\d|2\\d";
/** The time of the day behind a date, in one piece or with a sign between its parts (_173712, 11.06.59, T16-08-41). */
const CLOCK = "(?<clock>[-_ T]{1,3}(?:[01]\\d|2[0-3])(?:[0-5]\\d(?:[0-5]\\d)?|[-_.:;h][0-5]\\d[-_.:;m][0-5]\\d(?:[.,]\\d{1,6})?s?)(?!\\d))?";
/** Dates of a year, a month and a day. Four digits (0304) and a month without its year (Sep4 is a gene) are none. */
const DATES: Array<{pattern: RegExp; fits?: (a: number, b: number, c: number) => boolean}> = [
  {pattern: `(?<!\\d)(${YEAR})([-_. ]?)(${MONTH})\\2(${DAY})(?:(?:[01]\\d|2[0-3])[0-5]\\d(?:[0-5]\\d)?(?!\\d))?(?!\\d)`},
  {pattern: `(?<!\\d)(${YEAR})([-_.])(\\d{1,2})\\2(\\d{1,2})(?!\\d)`, fits: (_: number, b: number, c: number) => month(b) && day(c) || day(b) && month(c)},
  {pattern: `(?<!\\d)(\\d{1,2})([-_.])(\\d{1,2})\\2(${YEAR})(?!\\d)`, fits: (a: number, b: number) => month(a) && day(b) || day(a) && month(b)},
  {pattern: `(?<!\\d)(\\d\\d)()(\\d\\d)(${YEAR})(?!\\d)`, fits: (a: number, b: number) => month(a) && day(b) || day(a) && month(b)},
  {pattern: "(?<!\\d)(\\d\\d?)([-.])(\\d\\d?)\\2(\\d\\d?)(?!\\d)", fits: dated},
  {pattern: "(?<!\\d)(\\d\\d)()(\\d\\d)(\\d\\d)(?!\\d)", fits: dated},
  {pattern: `(?<!\\d)\\d{1,2}[-_. ]?(?:${MONTHS})[-_. ]?(?:${YEAR}|${SHORT})(?!\\d)`},
  {pattern: `(?<![a-z])(?:${MONTHS})[-_. ]?\\d{1,2}[-_., ]{1,2}(?:${YEAR})(?!\\d)`},
  {pattern: "(?:\\d{2,4}\u5e74)?\\d{1,2}\u6708\\d{1,2}\u65e5(?!\u76ee|\u5f8c)"},
  {pattern: `(?<![a-z])(?:${MONTHS})[-_. ]?(?:${YEAR})(?!\\d)`},
].map(({pattern, fits}) => ({pattern: new RegExp(pattern + CLOCK, "dgiu"), fits}));
/** A month and a day without the year (May12, 19 Jun) is a date where the names have several of them. Not in months that are genes as well (Sep4, Oct4). */
const DAYS = /(?<![a-z\d])(?:(?:jan|feb|apr|may|june?|july?|aug|nov)[-_. ]?(?:0?[1-9]|[12]\d|3[01])|(?:0?[1-9]|[12]\d|3[01])[-_. ]?(?:jan|feb|apr|may|june?|july?|aug|nov))(?![a-z\d])/giu;
const month = (value: number) => value > 0 && value < 13, day = (value: number) => value > 0 && value < 32, recent = (value: number) => value >= 10 && value < 30;
/** Three short numbers are a date when one of them can be a year of this time, and the others a month and a day. */
function dated(a: number, b: number, c: number): boolean {return recent(a) && month(b) && day(c) || recent(c) && (month(a) && day(b) || day(a) && month(b));}
/** Where dates stand, where the day itself ends when the time of the day is behind it, and the date as it is compared. */
function datesOf(text: string, days: boolean): Array<{start: number; end: number; day: number; key: string}> {
  const found: Array<{start: number; end: number; day: number; key: string}> = [];
  for (const {pattern, fits} of DATES) for (const match of text.matchAll(pattern)) {
    const start = match.index, end = start + match[0].length, parts = match[4] ? [match[1], match[3], match[4]] : match[0].slice(0, match[0].length - (match.groups?.clock?.length ?? 0)).match(/\d+|\p{L}{3,}/gu) ?? [];
    if ((!fits || fits(Number(match[1]), Number(match[3]), Number(match[4]))) && !found.some(own => start < own.end && end > own.start)) found.push({start, end, day: match.indices?.[4]?.[1] ?? end - (match.groups?.clock?.length ?? 0), key: parts.map(part => part.toLowerCase().replace(/^0+(?=\d)/, "")).join("-")});
  }
  if (days) for (const match of text.matchAll(DAYS)) {
    const start = match.index, end = start + match[0].length;
    if (!found.some(own => start < own.end && end > own.start)) found.push({start, end, day: end, key: (match[0].toLowerCase().match(/\d+|[a-z]{3,}/g) ?? []).map(part => part.replace(/^0+/, "")).join("-")});
  }
  return found;
}

const SIDE = /^(?:left|right|lt|rt|links|rechts|gauche|droite?|front|back|ipsi(?:lateral)?|contra(?:lateral)?|\u5de6\u5074?|\u53f3\u5074?|\u524d|\u5f8c)$/;
/** How a picture was made or saved, and that it was chosen; with a number the latter are names (BEST4 is a gene). */
const MADE = /^(?:processing|airyscan|deconvolution|z-?stack|compressed|scalebars?|annotated|snap|untitled|experiment|tiff?|czi|nd2|lif|lsm|jpe?g|\u30b3\u30d4\u30fc|additional|\u8ffd\u52a0(?:\u5206)?)$/;
const CHOSEN = /^(?:chosen|selected|representative|examples?|good|nice|best|ok|final)$/;
/** A part of a picture, enlarged, and a picture that shows another one again: of the same images neither is one more. */
const ENLARGED = /^(?:zoom(?:ed|s|in)?|insets?|crop(?:ped|s)?|enlarged?|enlargements?|magnif(?:ied|ication)|closeups?|\u62e1\u5927)$/;
const AGAIN = /^(?:representative|examples?|chosen|selected|final|annotated|scalebars?|compressed|airyscan|deconvolution|snap)$/, NOT_AGAIN = /^(?:data|images?|figures?|tiffs?|jpe?g|png|orig(?:inal)?|area|region|map)$/;
/** The picture that others were made from; other words of saving say nothing about it. */
export const ORIGINAL = /^(?:raw|unprocessed)$/;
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
/** A word as it is compared, however its case, a hyphen or an underscore are written. */
export const spelt = (text: string) => fold(text).replace(/[\s_.-]+/g, "");
/** A control that is misspelt is one all the same. Beside the right word it is a group of its own (experiment-reading.ts). */
const meant = (text: string) => {const word = spelt(text);return word.length > 5 ? LONG.find(own => nearly(word, own)) ?? null : null;};

/** A label cut into words, so that a control is found in MYO10WT as well, and where it is misspelt. */
export const wordsOf = (label: string) => tokens(label.replace(/wild[ _-]?type/gi, "wildtype").replace(/(?<=\p{Ll})(?=\p{Lu})/gu, " ")).filter(({kind}) => kind !== "between").map(({text}) => meant(text) ?? text).join(" ");
export const isControl = (text: string) => controlGroup([text]) !== null || controlGroup([wordsOf(text)]) !== null;

/** Whether a text says nothing but a colour (w1GFP, A488, BLUE, \u6838, 2nd Ab), as the plan knows them. */
export function isColour(text: string): boolean {
  if (isNuclei(text) || isAntibody(text)) return true;
  const own = tokens(text).filter(({kind}) => kind !== "between"), words = own.slice(own.length > 2 && CHANNEL_MARKER.test(own[0].text) && own[1].kind === "number" ? 2 : 0);
  return words.length > 0 && words.every(({says}) => says !== null && says !== "structure");
}

/** A letter alone is an initial, and nobody knows of what (D1, P3). A character that has no capital is a whole word (\u85ac1). */
const initial = (text: string) => /^[\p{Lu}\p{Ll}]$/u.test(text);
/** The pieces of a name as the plan cuts them, with the minus signs as they are typed: which of them says something is decided here. */
const cutOf = (name: string): Token[] => tokens(name).map(token => token.text.includes("\u2212") ? {...token, text: token.text.replaceAll("\u2212", "-")} : token);
/** Digits, a point and digits are one number, whatever stands behind them (1.5, 1\u00b75). Three of them are a day or the number of a version. */
const POINT = /^[.\u00b7\u2219\u30fb\uff65]$/;
const pointed = (cut: readonly Token[]): Token[] => {
  const point = (at: number) => cut[at]?.kind === "between" && POINT.test(cut[at].text) && digits(cut[at - 1]) && digits(cut[at + 1]), whole: Token[] = [];
  for (let at = 0; at < cut.length; at++) {
    if (!digits(cut[at]) || !point(at + 1) || point(at - 1) || point(at + 3) || /\D/.test(cut[at].text + cut[at + 2].text)) {whole.push(cut[at]);continue;}
    whole.push({...cut[at], text: `${cut[at].text}.${cut[at + 2].text}`, end: cut[at + 2].end});at += 2;
  }
  return whole;
};
const digits = (token: Token | undefined) => token?.kind === "number", wordy = (token: Token | undefined) => token?.kind === "word" || token?.kind === "known";
/** A plus sign says something (WT+dox, +/-, Dox+). So may a minus sign that stands on one side of a word (-Dox, Dox-_1,
 * -/-), beside names that have a plus there; between two words it is a hyphen. */
function signOf(text: string, at: number, cut: readonly Token[]): {key: string; from: number; to: number} | null {
  const sex = text.search(/[\u2640\u2642]/);
  if (sex >= 0) return {key: text[sex], from: sex, to: sex + 1};
  const signs = text.replace(/[^+-]/g, ""), double = /^[_ ]?-[_:;/ ]?-/.test(text);
  const before = wordy(cut[at + 1]) && (at === 0 ? /^-$|[_ (]-$/ : /[_ (]-$/).test(text), behind = wordy(cut[at - 1]) && (at === cut.length - 1 || /^-[_ )]|^[([]-[)\]]/.test(text));
  if (!signs || !signs.includes("+") && !double && !before && !behind) return null;
  // The hyphen that parts a sign from the next word is none (+/+-3).
  const key = signs.length > 2 ? signs.replace(/^-(?=\+)|(?<=\+)-$/g, "") : signs, [, whole = ""] = /^([([][+-]+[)\]])/.exec(text) ?? [];
  // Brackets around a sign are written with it: Dox(+), Dox(-).
  return whole ? {key, from: 0, to: whole.length} : {key, from: text.search(/[+-]/), to: text.search(/[+-][^+-]*$/) + 1};
}

/** Words that say something else than what they count: they take the place of no group. */
const COUNTING = [SEVERAL, GROUP, NUMBER, FIGURE, TIME_BEFORE, LEVEL, SIDE];
/** Words that say what they are: a number in front of one is no amount of it. */
const said = (word: string) => initial(word) || !!wordKind(word) || counts(word) !== null || isControl(word) || isProcessing(word) || isColour(word) || OTHER_MARKER.test(word) || CHANNEL_MARKER.test(word) || unitIn(word) !== null || [...COUNTING, MADE, CHOSEN, ENLARGED, HELD].some(pattern => pattern.test(fold(word)));
const HELD = /^(?:ko|kd|oe|het|hets|hom|homo|mut|mutant|tg|null|of|and|the|in|on|at|for|from|by|to|with|or)$/;
/** The numbers that are amounts of something unknown, as far as the names of a selection show it. Two different numbers beside one word that nobody
 * knows (5 foo, 10 foo) are two amounts of it, and so are those at one place of which some have a point (WT_0.5, WT_5). Numbers that count
 * (1, 2, 3; 1.1, 1.2, 2.1) are none, nor those that only the images of a name have, one each (WT_3_x, WT_7_x), nor those that take turns with
 * the word (5 of WT, 5 of KO), nor those that differ within every name before them and are the same in no two of these: they number the samples
 * (WT_3 neuron, WT_7 neuron, KO_5 neuron, KO_9 neuron). */
function amountsOf(levels: ReadonlyArray<readonly string[]>, found: Set<string>): void {
  const words = new Map<string, {numbers: Map<string, number>; spaced: boolean; before: Map<string, Set<string>>}>(), places = new Map<string, Set<string>>(), after = new Map<string, Set<string>>(), parts = new Set<number>(), broken = (number: string) => number.includes(".");
  const outer = (levels[0] ?? []).map(() => "");
  levels.forEach((names, level) => {
    const times = new Map<string, {count: number; above: Set<string>}>();
    names.forEach((name, field) => {const own = times.get(name) ?? {count: 0, above: new Set<string>()};times.set(name, own);own.count++;own.above.add(outer[field]);});
    for (const [name, {count, above}] of times) {
      const cut = pointed(cutOf(name));
      cut.forEach((token, at) => {
        if (!digits(token) || /^0\d/.test(token.text) || /\.\D|[^\d.]/.test(token.text)) return;
        const next = cut[at + 1]?.kind === "between" ? at + 2 : at + 1, sign = next === at + 2 ? cut[at + 1].text : "", word = wordy(cut[next]) && /^[ _-]?$/.test(sign) ? fold(cut[next].text) : "";
        const before = cut[at - 1]?.kind === "between" ? at - 2 : at - 1, place = before < 0 ? cut.length > 1 ? "^" : "^$" : digits(cut[before]) ? "#" : wordy(cut[before]) ? fold(cut[before].text) : "";
        const part = /^[1-9]\d*\.([1-9]\d*)$/.exec(token.text);
        if (word && !said(cut[next].text) && !(at > 0 && (cut[at - 1].kind !== "between" || cut[at - 1].text.endsWith("#")))) {
          const own = words.get(word) ?? {numbers: new Map<string, number>(), spaced: false, before: new Map<string, Set<string>>()}, rest = `${level} ${fold(name.slice(0, token.start))}\u0000${fold(name.slice(cut[next].end)).replace(/\d+/g, "0")}`;
          own.numbers.set(token.text, (own.numbers.get(token.text) ?? 0) + (level < levels.length - 1 ? count : 1));own.spaced ||= sign !== "_";words.set(word, own);
          for (const folder of above) {const key = `${folder}/${fold(name.slice(0, token.start)).replace(/\d+/g, "0")}`;own.before.set(key, (own.before.get(key) ?? new Set()).add(token.text));}
          for (const turn of [`${rest}\u0000${token.text}`, ...broken(token.text) ? [] : [rest]]) places.set(turn, (places.get(turn) ?? new Set()).add(word));
        } else if (!word || !unitIn(cut[next].text, true) || digits(cut[next + 1])) {
          if (part) parts.add(Number(part[1]));
          if (/^[#^]/.test(place) || place && !said(cut[before].text) || place && isControl(cut[before].text) || HELD.test(place)) after.set(place, (after.get(place) ?? new Set()).add(token.text));
        }
      });
    }
    names.forEach((name, field) => {outer[field] += `/${fold(name).replace(/\d+/g, "0")}`;});
  });
  const nested = parts.size > 1 && counting([...parts]), turning = new Set([...places.values()].flatMap(own => own.size > 1 ? [...own] : []));
  if (nested) found.add("nested");
  for (const [word, {numbers, spaced, before}] of words) {
    const samples = before.size > 1 && [...before.values()].every(({size}) => size > 1) && [...before.values()].reduce((sum, {size}) => sum + size, 0) === numbers.size, own = [...numbers.keys()], often = [...numbers.values()].filter(count => count > 1).length * 2 >= own.length;
    if (own.length < 2 || turning.has(word) || !own.every(number => broken(number) || Number(number) < 100 || Number(number) % 25 === 0)) continue;
    if (own.some(broken) || !samples && !counting(own.map(Number)) && (spaced || often)) found.add(`amount ${word}`);
  }
  for (const [place, numbers] of after) if (numbers.size > 1 && [...numbers].some(number => broken(number) && (!nested || number.startsWith("0"))) && [...numbers].every(number => Number(number) < 1900)) found.add(`after ${place}`);
}
/** What the names of a selection show about each other, for `marksOf`. `levels`: the names of the folders and of the files, level
 * by level. */
export function shownBy(levels: ReadonlyArray<readonly string[]>): ReadonlySet<string> {
  const found = new Set<string>(), all = levels.map(own => [...new Set(own)].map(plain)), names = all.flat().map(name => name.toLowerCase());
  if (names.some(name => /(?<![a-z])neg(?![a-z])/.test(name))) found.add("pos");
  if (names.some(name => /(?<![a-z0-9])t0\d/.test(name))) found.add("t");
  if (new Set(names.flatMap(name => name.match(DAYS) ?? [])).size > 1) found.add("days");
  // One capital alone behind different numbers is their unit (0.1 M, 1 M; 1 J, 5 J), and not males and females (1M, 2M, 3F).
  const units = new Map<string, Set<string>>();
  for (const name of all.flat()) for (const [, number, letter] of name.matchAll(/(\d+(?:[.,]\d+)?)[ _-]?(\p{Lu})(?![\p{L}\d])/gu)) units.set(letter, (units.get(letter) ?? new Set()).add(number));
  for (const [letter, numbers] of units) if (units.size === 1 && /^[MJVTU]$/.test(letter) && numbers.size > 1 && ([...numbers].some(number => /\D/.test(number)) || !counting([...numbers].map(Number)))) found.add(`unit ${letter}`);
  amountsOf(levels.map(own => own.map(plain)), found);
  // The letters of the panels of a figure (Figure3C, Figure3H) say nothing about the letters behind other numbers.
  const behind = new Map<string, Set<string>>();
  for (const name of names) for (const [, number, letter] of name.replace(/(?<![a-z])(?:fig(?:ure)?s?|panels?|tables?)[ _.-]*(?:s|ev|ed)?\d+[ _.-]?[a-z]?(?![a-z])/g, " ").matchAll(/(\d+) ?([a-z])(?![a-z0-9])/g)) behind.set(number, (behind.get(number) ?? new Set()).add(letter));
  // Letters behind the same number (1a, 1b, 1d) are no units, although `d` and `h` may be. Where they are only L and R, they are sides.
  for (const letter of ["d", "h", "g", "l", "m", "s", "w"]) if ([...behind.values()].some(own => own.has(letter) && [...own].some(other => /[a-cefi-kn-r]/.test(other)))) found.add(`1${letter}`);
  if ([...new Set([...behind.values()].flatMap(own => [...own]))].sort().join("") === "lr") found.add("0l").add("0r");
  // Words take turns when they stand at the same place of names that are otherwise the same, beside the same numbers.
  for (const own of all) {
    const cuts = own.map(cutOf), living = cuts.some(cut => cut.some(token => wordy(token) && isLiving(token.text)));
    /** For every place and word: the numbers that stand in front of the word, or behind it. */
    const places = {before: new Map<string, Map<string, Set<string>>>(), behind: new Map<string, Map<string, Set<string>>>()};
    for (const cut of cuts) {
      const texts = cut.map(token => digits(token) ? "0" : token.text === "FISH" ? token.text : fold(token.text)), onto = (at: number) => at > 0 && !!cut[at] && cut[at].kind !== "between" && cut[at - 1].kind !== "between" && cut[at].start === cut[at - 1].end;
      const add = (side: "before" | "behind", at: number, number: string) => {
        const own = side === "before" ? texts : texts.map((text, index) => index > at && index < at + 3 && cut[index].text === number ? "0" : text), place = `${own.slice(0, at).join("")}\0${own.slice(at + 1).join("")}`, here = places[side].get(place) ?? new Map<string, Set<string>>();
        places[side].set(place, here);here.set(texts[at], (here.get(texts[at]) ?? new Set()).add(number));
      };
      cut.forEach((token, at) => {
        if (!wordy(token) || initial(token.text)) return;
        if (onto(at) && digits(cut[at - 1]) && !(onto(at - 1) && counts(cut[at - 2].text) === null) && !unitIn(token.text) && !AFTER.some(([, pattern]) => pattern.test(token.text))) add("before", at, cut[at - 1].text);
        const next = cut[at + 1]?.kind === "between" && /^[ _.#-]{1,2}$/.test(cut[at + 1].text) ? at + 2 : at + 1;
        if (living && (digits(cut[next]) || wordy(cut[next]) && /^[A-Z]$/.test(cut[next].text))) add("behind", at, cut[next].text);
      });
    }
    const turns = (here: ReadonlyMap<string, ReadonlySet<string>>, word: string) => [...here].flatMap(([other, numbers]) => other !== word && [...numbers].filter(number => here.get(word)!.has(number)).length > 1 ? [other] : []);
    // A word that is written on to a number, and takes turns with others behind it, is no part of its name (1WT, 1KO, 2WT, 2KO):
    // where the numbers count (1, 2, 3; 1, 5 and 10 are doses), and the words do not begin with the same unit (2hwt, 2hko).
    for (const here of places.before.values()) {
      const words = [...here.keys()], numbers = [...new Set(words.flatMap(word => [...here.get(word)!].map(Number)))].sort((a, b) => a - b), [first] = words;
      const unit = [...first].some((_, at) => words.every(word => word.startsWith(first.slice(0, at + 1))) && unitOf(first.slice(0, at + 1)));
      if (!unit && numbers[0] < 2 && numbers.every((number, at) => number === numbers[0] + at)) for (const word of words) if (turns(here, word).length) found.add(`0${word}`);
    }
    // A word for a person or an animal that takes turns with a word that counts nothing is the name of a group (patient1, normal1).
    for (const here of places.behind.values()) for (const word of here.keys()) if (isLiving(word)) {
      const others = turns(here, word).filter(other => counts(other) === null && !COUNTING.some(pattern => pattern.test(other)) && !isProcessing(other));
      if (others.length) for (const own of [word, ...others]) found.add(own === word ? word : `#${own}`).add(`#${word}`);
    }
  }
  return found;
}

/** The pieces of a name. The type of a file that is written on to a number is left out (photo2tif), and a Roman numeral
 * behind a counting word is a number (Dataset II, DishIV). */
function piecesOf(text: string, nested: boolean): Token[] {
  const all = (nested ? cutOf(text) : pointed(cutOf(text))).filter(({text, start}, at, all) => !(/^(?:tiff?|jpe?g|png|czi|lif)$/i.test(text) && digits(all[at - 1]) && all[at - 1].end === start));
  const counting = (word: string) => {const own = fold(word);return counts(own) !== null || SEVERAL.test(own) || GROUP.test(own);};
  return all.flatMap((token, at): Token[] => {
    if (token.kind !== "word") return [token];
    const behind = all[at + 1], onto = behind && behind.kind !== "between" && behind.start === token.end, [, own, numeral = ""] = NUMERAL.exec(token.text) ?? [], split = token.end - numeral.length;
    if (own && counting(own) && (!onto || numeral.length > 1)) return [{...token, text: own, end: split}, {...token, kind: "number", text: numeral, start: split}];
    const before = all[at - 1]?.kind === "between" && /^[ _-]$/.test(all[at - 1].text) ? all[at - 2] : null;
    return ROMAN.test(token.text) && !onto && before?.kind === "word" && counting(before.text) ? [{...token, kind: "number"}] : [token];
  });
}

/** The marks of a name, in order. `named`: what the other names show (`shownBy`): words that count nothing here, because the
 * others use them otherwise (pos beside neg, patient1 beside normal1); `t` where it counts frames (t01, t02) and is no time (t0,
 * T24); `1d` where letters count behind the numbers (1a, 1b, 1c, 1d); `0wt` where a word that is written on to a number is no part
 * of its name (1WT, 1KO); `#normal` where the number behind a word counts persons or animals. */
export function marksOf(text: string, named: ReadonlySet<string> = new Set()): Mark[] {
  const found: Mark[] = [], even = plain(text), dates = datesOf(even, named.has("days"));
  const add = (says: Says, start: number, end: number, more: Partial<Mark> = {}) => {
    const own = text.slice(start, end);
    found.push({says, text: own, start, end, key: spelt(own), name: "", value: NaN, glued: found.at(-1)?.end === start, ...more});
  };
  const cut = piecesOf(even, named.has("nested")).filter(token => !dates.some(({start, end}) => token.start < end && token.end > start));
  const start = (index: number) => cut[index].start, end = (index: number) => cut[index].end, word = (index: number) => wordy(cut[index]) ? cut[index].text : "";
  const number = (index: number) => ROMAN.test(cut[index].text) ? roman(cut[index].text) : Number(cut[index].text.normalize("NFKC").replace(/[^\d.]/g, "") || NaN);
  /** The next piece that is no separator. */
  const next = (index: number) => cut[index + 1]?.kind === "between" ? index + 2 : index + 1;
  /** Days, hours and minutes of a film in one piece (01d04h30m). */
  const film = (index: number): number | null => {
    const [, days, hours, minutes] = /^(\d\d)d(\d\d)h(\d\d)m(?![a-z0-9])/i.exec(even.slice(start(index))) ?? [];
    if (!days) return null;
    const value = Number(days) * 24 + Number(hours) + Number(minutes) / 60;
    add("amount", start(index), start(index) + 9, {name: "time", value, key: `${Number(value.toPrecision(6))}time`});return index + 6;
  };
  /** What stands between two pieces beside each other; null when it is more than a separator. */
  const gap = (a: number, b: number) => !cut[b] || b > a + 1 && !(b === a + 2 && cut[a + 1].kind === "between") ? null : even.slice(end(a), start(b));
  /** Whether a piece is written on to the one before it, and whether nothing is written on to it. */
  const onto = (index: number) => index > 0 && !!cut[index] && cut[index].kind !== "between" && start(index) === end(index - 1) && cut[index - 1].kind !== "between";
  const open = (index: number) => !cut[index + 1] || cut[index + 1].kind === "between" || start(index + 1) > end(index);
  /** The marker of a channel whose count is written on to another number (con1c1): the plan leaves it where the names do not decide it. */
  const channel = (index: number) => CHANNEL_MARKER.test(word(index)) && onto(index) && digits(cut[index - 1]) && digits(cut[index + 1]) && onto(index + 1) && open(index + 1);
  /** A count as it is compared: 07 is 7, and II is 2. */
  const counter = (at: number, last = at) => ROMAN.test(cut[at].text) ? `${number(at)}` : fold(even.slice(start(at), end(last))).replace(/^0+(?=\d)/, "");
  /** The last piece of several numbers (1-3, 1_to_6, 1&2), else 0. `joins`: the signs that may stand between them, beside `to` and `and`. */
  const ranged = (at: number, joins: RegExp | null = null): number => {
    const between = cut[at + 1]?.kind === "between" ? cut[at + 1].text : "", last = /^[ _-]$/.test(between) && /^(?:to|and)$/i.test(word(at + 2)) && !onto(at + 3) ? at + 4 : joins?.test(between) ? at + 2 : 0;
    return last && digits(cut[at]) && digits(cut[last]) && number(last) > number(at) ? last : 0;
  };

  /** Whether a word begins a stretch of its own although it is written on to a number: a side (1\u53f3, WT1R), or a word that the
   * other names have there as well. */
  const apart = (index: number) => {
    const own = fold(word(index));
    return !!own && onto(index) && digits(cut[index - 1]) && (open(index) || digits(cut[index + 1])) && (SIDE.test(own) || named.has(`0${own}`) && (initial(own) || !onto(index - 1) || counts(word(index - 2)) !== null));
  };

  /** A letter written on to a word whose letters count persons or animals (\u60a3\u8005A, \u5065\u5e38A). */
  const person = (index: number) => /^[A-Z]$/.test(word(index)) && onto(index) && open(index) && named.has(`#${fold(word(index - 1))}`);
  /* Rules for a stretch that begins with a number. Each returns where the next one begins, or null. */
  type Rule = (index: number) => number | null;
  /** 0.5, 2,5 uM, 1.5 % and 1,000 nM, and 0_5uM or 1p5h as some write it: the last piece of a number, and its value. `sure`: a point and the
   * unit behind it say that this is an amount. Without a unit the pieces may count one thing in another (mouse 1.2). */
  const decimal = (index: number): {last: number; value: number; sure?: boolean} => {
    const sign = cut[index + 3]?.kind === "between" ? cut[index + 3].text : "", behind = /^[ _-]$/.test(sign) ? index + 4 : index + 3;
    // 1e-5 M and 10^-6 M.
    const power = /^(?:(\d+(?:[.,\u00b7]\d+)?) ?(?:e|[x\u00d7*] ?10 ?(?:\^|e)?(?=-|\d))|(10)\^)(-?\d+)[ _-]?(?=\p{L}+(?![\p{L}\d]))/iu.exec(even.slice(start(index)));
    if (power) {
      const last = cut.findIndex(token => token.end === start(index) + power[0].replace(/[ _-]$/, "").length), factor = Number((power[1] ?? "1").replace(/[,\u00b7]/, "."));
      if (last > index && digits(cut[last]) && word(cut[last + 1]?.kind === "between" ? last + 2 : last + 1)) return {last, value: factor * 10 ** Number(power[3]), sure: true};
    }
    const whole = /^\d+\.\d+$/.test(cut[index].text), beside = cut[index + 1]?.kind === "between" && /^[ _-]$/.test(cut[index + 1].text) ? index + 2 : index + 1;
    if (whole && word(beside) && !channel(beside) && (beside === index + 1 || open(beside)) && unitIn(word(beside), true)) return {last: index, value: number(index), sure: true};
    if (/^[.,]$/.test(cut[index + 1]?.kind === "between" ? cut[index + 1].text : "") && digits(cut[index + 2]) && (/^[ _-]?[%\u00b0]/.test(sign) || !!word(behind) && !channel(behind) && (behind === index + 3 || open(behind)) && !!unitIn(word(behind), true))) {
      const thousand = cut[index + 1].text === "," && /^\d{3}$/.test(cut[index + 2].text) && !/^0/.test(cut[index].text);
      return {last: index + 2, value: Number(`${cut[index].text}${thousand ? "" : "."}${cut[index + 2].text}`), sure: true};
    }
    const between = cut[index + 1]?.kind === "between" && digits(cut[index + 2]) ? cut[index + 1].text : "", zero = cut[index].text === "0", unit = !!word(index + 3) && onto(index + 3) && !!unitIn(word(index + 3));
    const point = /^[.,]$/.test(between) && (zero || unit) || /^[_-]$/.test(between) && zero && unit || /^p$/i.test(word(index + 1)) && digits(cut[index + 2]) && onto(index + 1) && onto(index + 2) && unit;
    return point ? {last: index + 2, value: Number(`${cut[index].text}.${cut[index + 2].text}`)} : {last: index, value: number(index)};
  };
  const amount = (index: number): number => {
    const filmed = film(index);
    if (filmed) return filmed;
    const through = ranged(index), wide = index === 0 || cut[index - 1].kind === "between" && /^ $/.test(cut[index - 1].text) ? ranged(index, /^[-\u2013]$/) : 0, dose = wide ? word(next(wide)) : "";
    // From one amount to another (10-20 uM).
    if (dose && unitIn(dose, true) && unitIn(dose, true)!.kind !== "x" && open(next(wide)) && !named.has(`1${fold(dose)}`)) {add("amount", start(index), end(next(wide)), {name: unitIn(dose, true)!.kind, value: number(index) * unitIn(dose, true)!.size, key: spelt(even.slice(start(index), end(next(wide)))).replace(/^(\d+)/, "$1-")});return next(wide) + 1;}
    if (through && !unitIn(word(next(through)) || "-")) {add("number", start(index), end(through), {value: number(index), key: `${number(index)}-${number(through)}`});return through + 1;}
    const {last, value, sure} = decimal(index), after = next(last), space = gap(last, after), behind = channel(after) || apart(after) ? "" : word(after);
    // A stage with a Roman numeral behind its number (2-III).
    if (space === "-" && ROMAN.test(behind) && open(after)) {add("word", start(index), end(after));return after + 1;}
    const sign = cut[last + 1]?.kind === "between" ? cut[last + 1].text : "";
    // An area behind the unit (6 J/cm2, 0.6 jcm2).
    if (space === "" || space === " ") {
      const area = /cm$/i.test(behind) ? after : word(after + 2) === "cm" && cut[after + 1].kind === "between" && /^[/_ -]$/.test(cut[after + 1].text) ? after + 2 : 0, own = area > after ? `${behind} cm2` : `${behind}2`, unit = area && cut[area + 1]?.text === "2" && onto(area + 1) && open(area + 1) ? unitOf(own) : null;
      if (unit) {add("amount", start(index), end(area + 1), {name: unit.kind, value: value * unit.size, key: `${Number((value * unit.size).toPrecision(12))}${unit.kind}`});return area + 2;}
    }
    // Per cent of the weight or the volume (5 wt%).
    if (/^[ _-]?$/.test(space ?? "x") && /^(?:wt|vol|mol|[vw])$/i.test(behind) && cut[after + 1]?.kind === "between" && cut[after + 1].text.startsWith("%")) {add("amount", start(index), end(after) + 1, {name: `${fold(behind)}%`, value, key: `${value}${fold(behind)}%`});return after + 1;}
    if (/^[ _-]?%/.test(sign)) {add("amount", start(index), end(last) + sign.indexOf("%") + 1, {name: "%", value, key: `${value}%`});return last + 1;}
    if (/^[ _-]?\u00b0/.test(sign) && behind.toLowerCase() === "c") {add("amount", start(index), end(after), {name: "\u00b0c", value, key: `${value}\u00b0c`});return after + 1;}
    /** What is written on to a unit or a counting word begins a stretch of its own. */
    const rest = (length: number) => {if (length === behind.length) return after + 1;cut.splice(after, 1, {...cut[after], text: behind.slice(length), start: start(after) + length});return after;};
    if (space === "" && behind) for (const [says, pattern] of AFTER) {
      const own = pattern.exec(behind);
      if (own) {add(says, start(index), start(after) + own[0].length, {name: says === "run" ? "exp" : "", value, key: `${value}`});return rest(own[0].length);}
    }
    // The 2-cell stage of an embryo; `2_cell` and `cell 2` count cells.
    if (/^cells?$/i.test(behind) && (/^-?$/.test(space ?? "_") || space === " " && !digits(cut[next(after)])) && [1, 2, 4, 8, 16, 32].includes(value) && open(after)) {add("amount", start(index), end(after), {name: "cell", value, key: `${value}cell`});return after + 1;}
    const near = sure || space === "" || space === " " || /^[_-]$/.test(space ?? "") && (behind.length > 1 || (/^(?:[hd]|\p{Lo})$/u.test(behind) || named.has(`unit ${behind}`)) && open(after));
    // The number of DU145_bp belongs to the word that it is written on to.
    // The day of 1000_Day_1 is the first one, and the thousand are something else.
    const counted = !!space && value > 199 && TIME_BEFORE.test(fold(behind)) && !/s$/i.test(behind) && open(after) && digits(cut[next(after)]) && /^[_ -]$/.test(gap(after, next(after)) ?? "");
    const unit = behind && near && !counted && !(onto(index) && /^[_-]$/.test(space ?? "")) && !(behind.length === 1 && named.has(`1${fold(behind)}`)) && (!space || open(after)) && (sure || named.has(`unit ${behind}`) || !(/^[MCHDW]$/.test(behind) && value < 10)) ? unitIn(behind, sure || named.has(`unit ${behind}`)) : null;
    if (unit?.kind === "x") {
      // 1024x1024 and 2x3 are the size of a picture. A tag that is there several times is a construct (3xFLAG); a lens has
      // its own numbers and may name its medium (20xWater).
      if (digits(cut[after + 1]) && onto(after + 1) && !(value > 9 && value < 101 && number(after + 1) < 5)) {add("none", start(index), end(after + 1));return after + 2;}
      if (unit.length < behind.length && value < 10) return name(index);
      add("lens", start(index), end(after), {name: "x", value, key: fold(even.slice(start(index), end(after)))});return after + 1;
    }
    if (unit) {
      const size = Number((value * unit.size).toPrecision(12));
      add("amount", start(index), start(after) + unit.length, {name: unit.kind, value: value * unit.size, key: `${size}${unit.kind}`});return rest(unit.length);
    }
    if (space === "" && behind) {
      // A mixture or a dilution (7to3, 1vs1).
      if (/^(?:to|v|vs)$/i.test(behind) && digits(cut[after + 1]) && onto(after + 1)) {add("word", start(index), end(after + 1));return after + 2;}
      if (/^(?:st|nd|rd|th)$/i.test(behind)) {
        const thing = next(after), says = word(thing) ? counts(word(thing)) : null;
        add(says ?? "number", start(index), end(says ? thing : after), {name: says ? family(word(thing)) : "", value, key: `${value}`});return (says ? thing : after) + 1;
      }
      if (behind.length === 1 && open(after)) {add("number", start(index), end(after), {value, key: fold(even.slice(start(index), end(after)))});return after + 1;}
      // A unit that only this laboratory uses (2hap); other names begin with a number (9FA, 3D).
      if (behind.length > 1 && behind === behind.toLowerCase() && open(after) && !cut[after].says) {add("amount", start(index), end(after), {name: fold(behind), value, key: `${value}${fold(behind)}`});return after + 1;}
      return name(index);
    }
    // An amount of something that nobody knows (amountsOf).
    if (behind && /^[ _-]?$/.test(space ?? "x") && named.has(`amount ${fold(behind)}`)) {add("amount", start(index), end(after), {name: fold(behind), value, key: `${value}${fold(behind)}`});return after + 1;}
    const ahead = index === 0 ? -1 : cut[index - 1].kind === "between" ? index - 2 : index - 1, place = ahead < 0 ? cut.length > 1 ? "^" : "^$" : digits(cut[ahead]) ? "#" : fold(word(ahead));
    if (/^\d+\.\d+$/.test(cut[index].text) && last === index || place && named.has(`after ${place}`)) {add("amount", start(index), end(last), {name: "", value, key: `${value}`});return last + 1;}
    const hash = index > 0 && cut[index - 1].kind === "between" && /#$/.test(cut[index - 1].text), one = hash || /^#/.test(sign) || named.has(`#${fold(word(onto(index) ? index - 1 : index - 2))}`);
    add(one ? "mark" : "number", start(index) - (hash ? 1 : 0), end(last), {name: one ? "#" : "", value, key: `${value}`});return last + 1;
  };

  /* Rules for a stretch that begins with a word. */
  /** Names that are known as they are (A549, C2C12). */
  const whole: Rule = index => {
    let last = index;
    while (onto(last + 1)) last++;
    if (last === index || !LINE.test(fold(even.slice(start(index), end(last))))) return null;
    add("word", start(index), end(last));return last + 1;
  };
  /** Counts written in one piece, as software does (r02c02f01p01, s1z2, A24f00d0). What people write so are marks of their
   * own (R1p5, D2M1), or the name of cells (C2C12). */
  const chain: Rule = index => {
    let at = index;
    while (wordy(cut[at]) && digits(cut[at + 1]) && onto(at + 1) && (at === index || onto(at)) && (OTHER_MARKER.test(word(at)) || CHANNEL_MARKER.test(word(at)))) at += 2;
    if (at - index < 3 || cut[at] && onto(at)) return null;
    const letters = Array.from({length: (at - index) / 2}, (_, pair) => word(index + 2 * pair)), has = (own: string) => letters.some(letter => fold(letter) === own);
    const software = letters.every((own, pair) => ACQUISITION.test(own) || /^(?:c|ch|w)$/i.test(own) || /^r(?:ow)?$/i.test(own) && (has("c") || has("col")) || /^col$/i.test(own) && has("row") || /^d$/i.test(own) && pair > 0 && has("f")) && (letters.length > 2 || new Set(letters.map(fold)).size > 1);
    if (!software && letters.some(own => own.length > 1)) return null;
    const plate = /^[A-P]$/.test(letters[0]) && cut[index + 1].text.length === 2 && fold(letters[1]) === "f";
    for (let from = index; from < at; from += 2) add(software ? "image" : "mark", start(from), end(from + 1), {name: plate && from === index ? "well" : fold(word(from)), value: number(from + 1), ...software && !(plate && from === index) ? {} : {key: `${fold(word(from))}${number(from + 1)}`}});
    return at;
  };
  /** A letter of the plate and a number of two digits: A01, H012, `WellA01`, and `B - 02` as an InCell writes it, but not
   * the letter that belongs to a word before it (drug A - 01). */
  const well: Rule = index => {
    if (/^[A-P]$/.test(word(index)) && !/\s/.test(even[start(index) - 1] ?? "") && open(index) && !onto(index) && gap(index, index + 2) === " - " && /^\d\d$/.test(cut[index + 2].text) && open(index + 2)) {add("image", start(index), end(index + 2), {name: "well", value: number(index + 2)});return index + 3;}
    const called = /^well[A-P]$/i.test(word(index)) && digits(cut[index + 1]) && onto(index + 1) && /^\d\d?$/.test(cut[index + 1].text) && open(index + 1);
    if (called) {add("image", start(index), end(index + 1), {name: "well", value: number(index + 1)});return index + 2;}
    if (!/^[A-P]$/.test(word(index)) || !digits(cut[index + 1]) || !onto(index + 1) || !/^0\d\d?$/.test(cut[index + 1].text) || !open(index + 1)) return null;
    add("image", start(index), end(index + 1), {name: "well", value: number(index + 1)});return index + 2;
  };
  /** A counting word and its number: Rep1, mouse 12, WTrep3, slide_2, Rep A, MonkeyC. */
  const counted: Rule = index => {
    const whole = word(index), letter = open(index) ? /^(.*\p{Ll})([A-Z])$/u.exec(whole) : null;
    if (letter && ANIMAL.test(fold(letter[1]))) {add("animal", start(index), end(index), {name: family(letter[1]), value: letter[2].charCodeAt(0) - 64, key: fold(letter[2])});return index + 1;}
    const at = next(index), space = gap(index, at), ending = onto(index + 1) || digits(cut[at]) ? ENDING.exec(whole) : null, split = start(index) + (ending ? ending[1].length : 0), own = ending ? ending[2] : whole;
    if (space === null || !/^[ _\-.#=:(]{0,2}$/.test(space) || !initial(own) && named.has(fold(own))) return null;
    const before = ending ? ending[1] : index > 1 ? word(index - 2) : "", says = TECHNICAL.test(fold(before)) && counts(own) === "run" ? "image" : counts(own), fish = /^fish$/i.test(own) && (own === "FISH" || HYBRIDISED.test(fold(before)));
    if (!says || fish || says === "animal" && (/^anti$/i.test(before) || digits(cut[at]) && DYES.has(number(at)))) return null;
    // Of several (replicates1-3, mice 1 to 5) nobody knows which one an image shows.
    const through = says === "image" && !/^(?:\p{L}{2,}[^s]s)$/iu.test(own) || /^series$/i.test(own) ? 0 : ranged(at, /^(?:\p{L}{2,}[^s]s|mice|larvae)$/iu.test(own) ? /^ ?[-\u2013&+,] ?$/ : /^ ?[&+,] ?$/);
    if (through) {if (ending) add("word", start(index), split);add("mark", split, end(through), {name: "range", value: number(at), key: `${number(at)}-${number(through)}`});return through + 1;}
    // expt2024_018 is the 18th of its year.
    if (says === "run" && /^(?:19[89]|20[0-3])\d$/.test(cut[at].text) && open(at) && digits(cut[next(at)]) && open(next(at)) && /^[_-]$/.test(gap(at, next(at)) ?? "")) {add("run", split, end(next(at)), {name: family(own), value: number(next(at)), key: `${number(at)}-${number(next(at))}`});return next(at) + 1;}
    const unit = digits(cut[at]) && onto(at + 1) && !apart(at + 1) ? word(at + 1) : "";
    // F1 and F2 may be generations as well; f01 is a field.
    // An amino acid that was changed (T199A, F508L), not the part of a time or a field.
    if (/^[TF]$/.test(own) && space === "" && number(at) > 9 && /^[ACDEFGHIKLMNPQRSTVWY]$/.test(unit) && open(at + 1)) return null;
    if (own === "F" && /^[1-9]$/.test(cut[at]?.text ?? "")) return null;
    // The number of `mouse 12w` and `exp 200ms` belongs to its unit, and `T_1` is the first of the treated: a single letter
    // counts only what is written on to it (z3, t=5). Times are read as such (t0, T24).
    const mine = digits(cut[at]) && (!unit || initial(unit) && !/^[hdwx]$/i.test(unit)) && (own.length > 1 || /^=?$/.test(space)) && !(!named.has("t") && /^tp?$/i.test(whole) && space === "" && /^(?:0|[1-9]\d?)$/.test(cut[at].text));
    // Rep A, Mouse X, \u60a3\u8005A, and fish numbered like wells (Fish-A1).
    const lettered = (space || /\p{Lo}$/u.test(own) && open(at)) && (says === "run" && /^[A-H]$/.test(word(at)) || says === "animal" && /^[A-Z]$/.test(word(at))) && (open(at) || digits(cut[at + 1]) && open(at + 1));
    if (!mine && !lettered) return null;
    if (ending) add("word", start(index), split);
    if (lettered) {
      const last = open(at) ? at : at + 1, key = fold(even.slice(start(at), end(last)));
      add(says, split, end(last), {name: family(own), value: key.charCodeAt(0) - 96, key});return last + 1;
    }
    const point = says === "run" && !unit && cut[at + 1]?.text === "." && digits(cut[at + 2]) ? 2 : 0;
    const last = unit && says === "image" ? at + 1 : at + point;
    add(says, split, end(last), {name: family(own), value: number(at), key: counter(at, last)});
    if (!unit || last > at) return last + 1;
    // mouse 3L is the left of mouse 3, Rep1a a part of Rep1.
    add(/^[lr]$/i.test(unit) ? "side" : "image", start(at + 1), end(at + 1), {name: "part", value: fold(unit).charCodeAt(0) - 96});return at + 2;
  };
  /** Words whose number belongs to them: No. 3, Fig 4d, group 2, set 2, day 5, passage 7. */
  const numberedWord: Rule = index => {
    const at = next(index), space = gap(index, at), text = fold(word(index)), close = space !== null && /^[ _\-.#=:(]{0,2}$/.test(space), count = close && digits(cut[at]);
    if (count && open(at) && NUMBER.test(text)) {add("mark", start(index), end(at), {name: "#", value: number(at), key: `${number(at)}`});return at + 1;}
    if (count && FIGURE.test(text)) {
      const last = onto(at + 1) && word(at + 1).length === 1 ? at + 1 : at;
      add("mark", start(index), end(last), {name: "figure", value: number(at), key: fold(even.slice(start(at), end(last)))});return last + 1;
    }
    if (close && open(at) && GROUP.test(text) && (count || /^[A-Z]$/.test(word(at)))) {add("word", start(index), end(at), {key: `${text}${count ? counter(at) : fold(cut[at].text)}`});return at + 1;}
    if (count && SEVERAL.test(text) && (open(at) || word(at + 1).length === 1 && open(at + 1))) {const last = open(at) ? at : at + 1;add("mark", start(index), end(last), {name: family(text), value: number(at), key: counter(at, last)});return last + 1;}
    if (!count || !open(at) || !TIME_BEFORE.test(text) && !LEVEL.test(text)) return null;
    const point = LEVEL.test(text) && cut[at + 1]?.text === "." && digits(cut[at + 2]) && open(at + 2) && cut[at + 2].text.length === 1 ? 2 : 0;
    const value = Number(even.slice(start(at), end(at + point))) * (TIMES[text] ?? 1), kind = Object.hasOwn(TIMES, text) ? "time" : text;
    add("amount", start(index), end(at + point), {name: kind, value, key: `${Number(value.toPrecision(6))}${kind}`});return at + point + 1;
  };
  /** One letter, alone or with a number: A, P3, n=2, E12.5, and tp3. */
  const letter: Rule = index => {
    const text = fold(word(index)), at = next(index), space = gap(index, at), count = digits(cut[at]) && /^=?$/.test(space ?? "-");
    if (/^tp$/.test(text) && count && open(at)) {add("mark", start(index), end(at), {name: "t", value: number(at), key: `t${number(at)}`});return at + 1;}
    if (!initial(text)) return null;
    // A letter alone counts like a number (A, B, C), until the others show that it does not.
    if (!count && (!onto(index) || person(index)) && open(index) && /^[a-z]$/.test(text)) {add("number", start(index), end(index), {name: "letter", value: text.charCodeAt(0) - 96, key: text});return index + 1;}
    // Embryonic days with their half; a whole number may count other things (E14).
    if (word(index) === "E" && count && /^\d+[.\u00b7]5$/.test(cut[at].text)) {add("amount", start(index), end(at), {name: "e", value: number(at), key: `e${number(at)}`});return at + 1;}
    if (word(index) === "E" && count && cut[at + 1]?.text === "." && cut[at + 2]?.text === "5") {const value = Number(`${number(at)}.5`);add("amount", start(index), end(at + 2), {name: "e", value, key: `e${value}`});return at + 3;}
    if (count && open(at)) {add("mark", start(index), end(at), {name: text, value: number(at), key: `${text}${number(at)}`});return at + 1;}
    return null;
  };
  /** How a picture was made, with its number (crop01, MAX2). */
  const made: Rule = index => {
    const own = word(index), text = fold(own), count = digits(cut[index + 1]) && onto(index + 1) && open(index + 1);
    if (text === "nd" && count && cut[index + 1].text === "2") {add("none", start(index), end(index + 1));return index + 2;}
    if (SIDE.test(text)) {add("side", start(index), end(index));return index + 1;}
    const again = ENLARGED.test(text) ? "enlarged" : cut[index].says === "composite" || AGAIN.test(text) || isProcessing(own) && !NOT_AGAIN.test(text) ? "copy" : "";
    if (cut[index].says && cut[index].says !== "composite" || CONDITION.test(text) || onto(index + 1) && !(count && own.length > 2) || !again && !isProcessing(own) && !MADE.test(text) && (count || !CHOSEN.test(text) && !(own.length > 3 && counts(own) === "image"))) return null;
    add("none", start(index), end(count ? index + 1 : index), {name: again});return index + (count ? 2 : 1);
  };
  /** Letters and digits written in one piece are one word up to its last letter (MYO10WT, H3K9me3, Cdk6A). */
  const name = (index: number): number => {
    let last = index;
    for (let at = index + 1; at < cut.length && onto(at) && !channel(at) && !apart(at) && !person(at); at++) if (wordy(cut[at]) && !(at - 1 > index && digits(cut[at - 1]) && !initial(word(at)) && unitOf(word(at)))) last = at;
    add("word", start(index), end(last));return last + 1;
  };

  /** What may be the count of a channel is no number of the sample: the one before it still counts the images. */
  const undecided: Rule = index => {
    if (!channel(index)) return null;
    add("image", start(index), end(index + 1), {name: "channel", value: number(index + 1)});return index + 2;
  };

  /** The first, the second, written in words or with a sign for it: \u4e00\u56de\u76ee, \u4e8c\u5339\u76ee, \u7b2c1\u56de. */
  const ordinal: Rule = index => {
    const text = word(index), counted = text === "\u7b2c" && digits(cut[index + 1]) && onto(index + 1) && onto(index + 2), value = counted ? number(index + 1) : KANJI.indexOf(text.replace(/^\u7b2c/, "")[0] ?? "-") + 1;
    const behind = counted ? word(index + 2) : text.replace(/^\u7b2c/, "").slice(1), from = counted ? start(index + 2) : end(index) - behind.length;
    if (value) for (const [says, pattern] of AFTER) {
      const own = pattern.exec(behind);
      if (own && own[0].length === behind.length) {add(says, start(index), from + own[0].length, {name: says === "run" ? "exp" : "", value, key: `${value}`});return index + (counted ? 3 : 1);}
    }
    return null;
  };
  /** The side that a letter behind a number says (1R, WT1L). */
  const sided: Rule = index => {
    if (!initial(word(index)) || !apart(index)) return null;
    add("side", start(index), end(index));return index + 1;
  };

  const rules = [undecided, ordinal, sided, whole, chain, well, counted, numberedWord, letter, made];
  for (let index = 0; index < cut.length;) {
    const {kind} = cut[index];
    if (kind === "between") {
      const sign = signOf(cut[index].text, index, cut);
      if (sign) add("word", start(index) + sign.from, start(index) + sign.to, {key: sign.key, name: /[+-]/.exec(sign.key)?.[0] ?? ""});
    }
    index = kind === "between" || kind === "id" ? index + 1 : kind === "number" ? amount(index) : rules.reduce<number | null>((next, rule) => next ?? rule(index), null) ?? name(index);
  }
  // A month without a day may hold several runs (Nov 2023).
  for (const {start, end, day, key} of dates) {const month = /^\p{L}+-\d{4}$/u.test(key);add(month ? "mark" : "date", start, end, {text: text.slice(start, day), key, glued: false, name: month ? "month" : ""});}
  return found.sort((a, b) => a.start - b.start);
}
