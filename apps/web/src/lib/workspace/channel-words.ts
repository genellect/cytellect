/**
 * What a word of a file or folder name can say about a colour. A word is evidence for the part of a name that changes between
 * the colours of a field (name-parts.ts); it decides nothing alone.
 *
 * What was stained is stated by one table alone (`stainOf`, grouping.ts), and with it which channel shows nuclei. The other
 * words name a filter, a fluorescent protein, a colour or a kind of light: they are names of channels, not statements about the
 * specimen, and carry no stain.
 *
 * Some characters are written as escapes: the bundled font covers the words of the screen, and these are only compared.
 */
import {stainOf as stainInTable} from "./grouping";

/** The stain that a word names, also with the number of its dye (Hoechst33342) and in a frequent misspelling. */
export const stainOf = (word: string) => stainInTable(word.replace(/^hoescht/i, "Hoechst"));

/**
 * How far a word goes as evidence:
 *  - `dye`: a dye, or a filter named after one. It is never a condition, so a word that stands in its place in an
 *    otherwise identical name is another colour (A01_DAPI, A01_EdU).
 *  - `protein`: a fluorescent protein. It can also be a cell line or a construct (GFP_1, KRAS_1), so it says nothing
 *    about an unknown word in its place.
 *  - `light`: an image in transmitted light; `structure`: a part of the cell or its marker; `colour`: a plain colour.
 *    They are ordinary words as well (S phase, red cells), so they count only among known words.
 *  - `composite`: a picture of several colours together. It shows that the part names colours, and is not one.
 */
export type WordKind = "dye" | "protein" | "light" | "structure" | "colour" | "composite";

/** Laser lines and the numbers that dyes and filters are named after. */
const WAVELENGTHS = "350|355|365|385|395|405|430|440|445|458|470|473|475|488|491|514|515|532|543|546|555|561|568|590|594|610|630|633|635|637|638|640|642|647|660|680|685|700|730|735|750|785|790";
/** The numbers of the Alexa Fluor dyes, also written AF488 or A488. */
const ALEXA = "350|405|430|488|514|532|546|555|568|594|610|633|635|647|660|680|700|750|790";

const WORDS: Array<[WordKind, RegExp]> = [
  ["dye", new RegExp(`^(?:(?:dapi|hoechst|hoescht|ヘキスト|draq|draq5|draq7)(?:33342|33258|34580|${WAVELENGTHS})?|h(?:33342|33258|34580))$`)],
  ["dye", new RegExp(`^(?:(?:alexa|alexafluor|af|a)(?:${ALEXA})|(?:atto|cf|dylight|jf|janeliafluor|star|abberiorstar)\\d{3}p?|cy[23579]|cy[357]5)$`)],
  ["dye", /^(?:alexa|alexafluor|fitc|tritc|texasred|txred|rhodamine|rhodaminered|fluorescein|bodipy|nilered|propidiumiodide|topro[13]?|toto[13]?|yoyo[13]?|nuc(?:blue|green|red)|sir(?:dna|actin|tubulin)|spy\d{3}(?:dna|actin|tubulin|fastact)?|sytox(?:green|orange|red|blue|deepred)?|syto(?:\d{1,2}|green|red)?|phalloidin|wga|mitotracker(?:red|green|deepred|orange)?|lysotracker(?:red|green|deepred)?|ertracker|cellmask|cellrox|mitosox|calcein|tmrm|tmre|fluo4|fura2|tamra|fam|quasar\d{3})$/],
  ["protein", new RegExp(`^(?:e|m|sf|pa|em|i|mi|emi|n|c|tag|turbo|super|mtag)?(?:gfp|rfp|yfp|cfp|bfp)(?:${WAVELENGTHS}|670|682|702|713|720)?$`)],
  ["protein", /^(?:m?cherry|(?:td|mb|mem)?tomato|dsred2?|m?venus|m?citrine|m?cerulean3?|m?turquoise2?|m?neongreen|m?clover3?|m?scarleti?|mruby[23]?|mkate2?|mplum|mapple|morange2?|mko2?|mstrawberry|zsgreen1?|ypet|dendra2?|meos[234]?|halotag|snaptag|gcamp\d?[fms]?|mng|mch|mche|tdt|mtq2)$/],
  ["light", /^(?:bf|bright|brightfield|brightfld|dic|nomarski|phase|phasecontr(?:ast)?|transmitted|transmittedlight|transmission|trans|tl|td|tpmt|darkfield|fluo|fluorescence|epifluorescence|明視野|位相差|微分\u5e72\u6e09|透過|透過光)$/],
  ["structure", /^(?:ncl|nucleolin|fibrillarin|ubf|nuclei|nucleus|nuclear|nuc|dna|rna|agp|er|chromatin|actin|factin|map2|tubulin|microtubules?|lamin|membrane|cytoplasm|cytosol|mito|mitochondria|golgi|lysosomes?|nucleoli|nucleolus|edu|brdu|核|核\u819c|細胞\u819c|細胞質|核小体|アクチン|チューブリン|\u30dfトコンドリア|ゴルジ|ゴルジ体|小胞体)$/],
  ["colour", /^(?:red|green|blue|yellow|cyan|magenta|orange|violet|farred|deepred|nir|uv|\u8d64|緑|青|黄|\u6a59|\u7d2b|\u8d64色|緑色|青色|黄色)$/],
  ["composite", /^(?:merged?|overlays?|composite|rgb|合成|重ね合わせ|マージ)$/],
];
/** Kinds of light that are called so by no sample: what else stands in their place is another image, too. */
const PLAIN_LIGHT = /^(?:bf|brightfield|brightfld|dic|nomarski|phasecontr(?:ast)?|transmittedlight|tpmt|darkfield|明視野|位相差|微分\u5e72\u6e09|透過光)$/;
export const isPlainLight = (text: string) => PLAIN_LIGHT.test(plain(text));
/** Words for the nuclei, as a picture of them is called, and for what an antibody shows. Beside each other they are two colours of one
 * field: nobody treats cells with nuclei. */
const NUCLEI = /^(?:nuc|nuclei|nucleus|nuclear|nuclearstain|(?:細胞)?核(?:染|染色)?(?:像|画像)?)$/;
/** Also with what it is against (NPM1抗体, 抗NPM1抗体), but not a sample without one (無抗体). */
const ANTIBODY = /^(?:(?:1st|2nd|primary|secondary)?(?:ab|abs|antibody|antibodies)|(?!無)[\p{L}\p{N}]{0,20}抗体(?:染色)?(?:像|画像)?|免疫染色)$/u;
export const isNuclei = (text: string) => NUCLEI.test(plain(text));
export const isAntibody = (text: string) => ANTIBODY.test(plain(text));
const WAVELENGTH = new RegExp(`^(?:${WAVELENGTHS})$`);
const plain = (text: string) => text.normalize("NFKC").toLowerCase().replace(/[\s_.-]+/g, "");

/** The stain that a text of a name states: a known one, also with the number of its dye behind a separator
 * (Hoechst 33342, DAPI-405, NCL-488), with the dye of its antibody (NCL-Alexa488) or as the antibody (anti-NCL). Two
 * stains, a stain beside a word that is none of these, or one with a sign (GFP+, GFP--405), state nothing. */
export function stainIn(text: string): ReturnType<typeof stainOf> {
  if (/[+\u00b1\u207a\u2212]|--/.test(text)) return null;
  const whole = stainOf(text.normalize("NFKC").replace(/[\s_-]+/g, ""));
  if (whole) return whole;
  const words = text.normalize("NFKC").split(/[^\p{L}\p{N}]+/u).filter(Boolean), known = words.flatMap(word => stainOf(word) ?? []);
  if (known.length !== 1) return null;
  // An antibody carries a dye, a fluorescent protein none: GFP beside FITC are two colours.
  const antibody = words.some(word => stainOf(word) && wordKind(word) === "structure"), said = (word: string) => /^(?:anti|\u03b1)$/i.test(word) || isWavelength(word) || antibody && wordKind(word) === "dye";
  return words.every(word => stainOf(word) || said(word)) ? known[0] : null;
}

/** The names of a selection say the same words again and again. */
const KINDS = new Map<string, WordKind | null>(), MOST = 20_000;
/** Pieces that no such name has: a count (f02 in C-f02-1), or one number behind another. Only Cy5-5 has two. */
const COUNTS = /[\s_.-]\p{L}\d|\d[\s_.-]+\d/u;
/** What a word says (case, spaces and hyphens ignored); null for every other word. */
export function wordKind(text: string): WordKind | null {
  const known = KINDS.get(text);
  if (known !== undefined) return known;
  const word = plain(text), kind = COUNTS.test(text) && !/^cy/i.test(text) ? null : WORDS.find(([, pattern]) => pattern.test(word))?.[0] ?? null;
  if (KINDS.size > MOST) KINDS.clear();
  KINDS.set(text, kind);
  return kind;
}
/** A number that names a laser line or a dye (488, 647). */
export const isWavelength = (digits: string) => WAVELENGTH.test(digits.normalize("NFKC"));

/** A marker before the number (or letter) that counts channels. `c` and `w` stand for other things as well (control 1,
 * well 1): they are read by what is beside them and by the other names (`channelIndex` in name-reading.ts). */
export const CHANNEL_MARKER = /^(?:c|ch|chan|channel|chs|w|wv|wave|wavelength|lambda|\u03bb)$/i;
/** A marker of another axis of an acquisition: time, plane, position, tile, angle, well. */
export const OTHER_MARKER = /^(?:t|tp|tl|time|timepoint|frame|fr|z|zs|zstep|slice|sl|sec|plane|focal|s|site|series|scene|f|fl|fk|sk|fld|field|fov|p|pt|pos|position|point|xy|x|y|m|tile|mosaic|l|a|ang|angle|action|ill|illumination|view|r|row|col|column|well|d|day|h|hr|min|rep|replicate|run|u|v)$/i;

/** The markers among these that software writes beside the count of a channel; days, repeats and wells people write. */
export const ACQUISITION = /^(?:t|tp|tl|time|timepoint|frame|fr|z|zs|zstep|slice|sl|sec|plane|focal|s|site|series|scene|f|fl|fk|sk|fld|field|fov|p|pt|pos|position|point|xy|x|y|m|tile|mosaic|a|ang|angle|action|ill|illumination|view)$/i;

/** Things that are counted (mouse2, slide3, 視野1), and the units of an amount (20x, 24h, 10uM): both tell fields apart. */
export const COUNTED = /^(?:mouse|mice|rat|animal|embryo|larva|worm|fly|fish|pup|litter|patient|donor|case|subject|specimen|sample|tissue|organoid|spheroid|cells?|clone|colony|line|dish|slide|coverslip|cs|plate|chamber|lane|section|slice|region|area|image|img|im|pic|picture|photo|snap|scan|movie|video|file|exp|experiment|trial|batch|set|group|cond|condition|panel|fig|figure|part|no|nr|num|number|id|week|month|passage|細胞|視野|画像|写\u771f|試料|標本|切片|個体|実験|群|回目|番)$/i;
export const UNIT = /^(?:x|[nuµ\u03bcm]m|cm|mm|h|hrs?|hours?|mins?|s|secs?|ms|msec|d|days?|wks?|weeks?|mo|months?|y|yrs?|hp[fi]|dp[fi]|div|px|bit|fps|gy|hz|khz|v|mv|mw|[npuµ\u03bcm]?g|[uµ\u03bcm]l|[npuµ\u03bc]?M|kb|kda|pct|deg|倍|時間|分|秒|日)$/i;

/** Words of processing, of the place in the specimen and of stains that a section has for itself: a file so called beside a
 * colour is not another colour of the field. */
const PROCESSING = /^(?:h&?e|masson|trichrome|giemsa|ihc|masks?|seg|segm|segmented|segmentation|labels?|labell?ed|outlines?|contours?|manual|gt|groundtruth|truth|annotat(?:ed|ions?)|objects?|binary|thresh(?:old(?:ed)?)?|prob(?:s|ability|abilities)?|pred(?:icted|ictions?)?|counts?|counted|flows|cp|overview|whole|area|region|zoom|zoomed|inset|crop|cropped|cut|copy|raw|processed|enhanced|adjusted|edit(?:ed)?|original|orig|max|mip|min|sum|avg|average|mean|median|std|proj|projection|stack|results?|thumb|thumbnail|bg|background|bgsub|subtracted|flat|flatfield|corrected|normali[sz]ed|filtered|registered|aligned|dark|illum|illumination|scale|scalebar|bar|rois?|decon|deconv|deconvolved|stitched|fused|tiled?|pano|panorama|map|diff|ratio|bw|gr[ae]y|lut|pseudo(?:colou?r)?|old|new|final|test|blank|empty|analy(?:sis|[sz]ed)|output|exports?|exported|data|images?|figures?|tiffs?|jpe?g|png|left|right|top|bottom|upper|lower|cent(?:er|re)|middle|front|back|side|north|south|east|west|右|左|上|下|前|後|左右|中央|内側|外側|マスク|輪郭|領域|正解|拡大|全体|コピー)$/;
export const isProcessing = (text: string) => PROCESSING.test(plain(text));

/** What may carry a colour itself (red cells, GFP mice, blue light on a plant). One of them that is counted (cell 1) is a place
 * in the image. */
export const CARRIER = /^(?:cells|mice|rats|animals|embryos|larvae|worms|flies|fish|pups|clones|colonies|organoids|spheroids|tumou?rs|tissues?|blood|beads|lines?|strains?|groups?|cages?|light|leds?|flowers?|petals?|leaf|leaves|seeds?|fruits?)$/i;

/** What was not done to a sample, or what it has not (untreated, nontargeting, noncancer): beside those to which it was, it is the control. */
const NOT_SO = ["treated", "infected", "stimulated", "transfected", "transduced", "injected", "injured", "irradiated", "induced", "exposed", "affected", "diseased", "diabetic", "cancer", "tumor", "tumour", "targeting"];
/** Words for a sample as it is without a disease or a lack. */
const STATES = ["healthy", "normal", "normoxia", "normoxic", "naive", "na\u00efve", "\u5065常", "正常"];
/** Words that mean a control group (also for the runs and groups that folder names give, automatic-setup.ts): only those that hardly ever
 * mean anything else. HC is the healthy control, the hippocampus and hydrocortisone. */
const CONTROL_WORDS: ReadonlySet<string> = new Set([...STATES, "control", "ctrl", "ctl", "cont", "wt", "wildtype", "dmso", "vehicle", "emptyvector", "solvent", "saline", "pbs", "mock", "sham", "scramble", "scrambled", "scr",
  ...["si", "sh", "sg"].flatMap(kind => ["control", "ctrl", "cntrl", "con", "nc", "nt", "neg", "scr"].map(own => kind + own)), ...NOT_SO.flatMap(word => [`un${word}`, `non${word}`]),
  "siluc", "shluc", "対照", "コントロール", "陰性対照", "陰性コントロール", "ネガティブコントロール", "ネガコン", "空ベクター", "通常食", "普通食", "標準食", "野生\u578b", "未処理", "無処理", "無\u523a\u6fc0", "未\u523a\u6fc0", "未感染", "非感染", "未投与", "非投与", "無\u6dfb加", "溶媒", "生理\u98df\u5869水", "\u507d手術"]);
/** The word without that for a group, a person, a tissue or a cell written on to it (対照群, 正常細胞). */
const bare = (word: string) => CONTROL_WORDS.has(word) ? word : word.replace(/(?:群|者|組\u7e54|細胞)$/, "");
export const isControlWord = (word: string) => CONTROL_WORDS.has(bare(word));
export const isState = (word: string) => STATES.includes(bare(word));
/** Words of a control of the staining or the experiment: beside a stain they say what was done, not another colour. */
const STAIN_CONTROLS = /^(?:unstained|nostain|secondary|2nd|noprimary|isotype|igg|negative|neg|positive|pos|only|alone|single|un?treated|treated|ko|kd|knock(?:out|down|in)|sirna|shrna|crispr|oe|overexpress(?:ion|ed|ing)|mutant|mut|tg|transgenic|het|hom|vehicle)$/;
export const isControl = (text: string) => isControlWord(text.normalize("NFKC").toLowerCase()) || STAIN_CONTROLS.test(plain(text));

/** Labels that mean a control group as a whole: these count only alone, as they are also initials and pieces of other things (NT, NC;
 * SPT5-CTR). A word that means a control (channel-words.ts) counts as one word of the label as well. */
const CONTROL_LABELS = new Set(["nt", "nc", "con", "ctr", "cntrl", "cntl", "no treatment", "negative control"]);
/** `non-treated`, `not treated`, `wild type` and `empty vector` as one word. */
const joined = (text: string) => text.replace(/(?<!\p{L})no[nt][\s_-]+(?=\p{L})/gu, "non").replace(/(?<!\p{L})wild[\s_-]+type(?!\p{L})/gu, "wildtype").replace(/(?<!\p{L})empty[\s_-]+vector(?!\p{L})/gu, "emptyvector");

/** Whether a wild type is that of the other groups. It is always that of something: `StatWT` and `NPM1 WT` are the control of other forms of the
 * same protein or line, for which at least half of the others have its name, and not of other proteins. `EWSR1_WT1` has a gene in it. */
export function wildOf(labels: readonly string[], at: number): boolean {
  const label = labels[at].normalize("NFKC"), others = labels.filter((_, index) => index !== at).map(own => own.normalize("NFKC").toLowerCase()), found = /([\p{L}\d]*?)(?:wt|wild[ _-]?type)(\d*)(?![\p{L}\d])/iu.exec(label);
  if (!found) return true;
  const [whole, onto, number] = found, rest = label.replace(whole, " ").toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(word => /\p{L}/u.test(word));
  // Alone it is the first wild type only beside a genotype (WT1, KO1).
  if (number && (rest.length || onto || !others.some(other => /(?<![\p{L}])(?:[dct]?ko|kd|hets?|homo?|mut(?:ants?)?|tg|null|\p{L}?\u6b20\u640d)(?!\p{L})/u.test(other)))) return false;
  const most = (has: (other: string) => boolean) => others.filter(has).length * 2 >= others.length;
  // Written on to a name, it is of this one alone: Stat2 is not Stat1.
  if (onto) return most(other => new RegExp(`(?<![\\p{L}\\d])${onto.toLowerCase()}(?!\\d)`, "u").test(other));
  // How a picture was made (raw) is no name of a protein or a line: half of the others are not enough then.
  const sharing = (words: readonly string[]) => others.filter(other => words.some(word => other.split(/[^\p{L}\p{N}]+/u).includes(word))).length, shared = sharing(rest);
  return !shared || shared * 2 > others.length || sharing(rest.filter(word => !isProcessing(word))) * 2 >= others.length;
}
/** The one group whose name means a control, or null when none or several do: then nothing is guessed. */
export function controlGroup(labels: readonly string[]): string | null {
  const folded = labels.map(label => {const text = joined(label.normalize("NFKC").trim().toLowerCase());return {label, text, words: text.split(/[^\p{L}\p{N}]+/u)};});
  // Beside primed stem cells or memory T cells, naive ones are another kind of cell and no control.
  const kinds = folded.some(({words}) => words.some(word => /^(?:primed|memory|effector)$/.test(word))), means = (word: string) => isControlWord(word) && !(kinds && /^na[i\u00ef]ve$/.test(word));
  const whole = folded.filter(({text}) => means(text) || CONTROL_LABELS.has(text));
  if (whole.length) return whole.length === 1 ? whole[0].label : null;
  const named = folded.filter(({words}) => words.some(means) && !words.includes("positive"));
  if (named.length !== 1) return null;
  // The state of a sample is compared with the same sample: a naive lymph node is the control of the immunized one, and not of a liver or
  // a lung. Where no other group has the sample (normal chow, high fat diet), the state is all there is to go by.
  const [{label, words}] = named, sample = words.filter(word => /\p{L}/u.test(word) && !means(word)), others = folded.filter(own => own.label !== label), alike = others.filter(own => own.words.some(word => sample.includes(word)));
  return words.every(word => !means(word) || isState(word)) && alike.length && alike.length * 2 < others.length || !wildOf(labels, labels.indexOf(label)) ? null : label;
}
