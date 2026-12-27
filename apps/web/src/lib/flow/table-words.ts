/**
 * What the header of a column says about its cells, and what a cell alone says. The words are those of the sample sheets that
 * researchers have published beside their images (docs/web.md, "Pasting a table"), and the Japanese ones for the same things.
 *
 * Some characters are written as escapes: the bundled font covers the words of the screen, and these are only compared.
 */
import {isColour, isControl} from "../workspace/experiment-marks";
import {wordKind} from "../workspace/channel-words";

/** `group`: what was done to the cells, or what they are. `time`, `dose`: the same as an amount. `run`, `animal`: what n counts.
 * `sample`: it may hold one of these, or a dish. `below`: a part of a run or an animal, or the image itself (a well, a section, a
 * number). `region`: a place in the body. `trait`: what an animal has besides (its sex, its age). `stain`: what a colour of the picture shows. `note`: how the picture was made or
 * what was written about it. `value`: what was measured. */
export type Meaning = "group" | "time" | "dose" | "run" | "animal" | "sample" | "below" | "region" | "trait" | "stain" | "note" | "value";

/** What stands in brackets: a unit, or something else. */
const UNIT = /[([\uff08\uff3b]\s*(?:in\s+)?([^()[\]\uff08\uff09\uff3b\uff3d]{1,12})\s*[)\]\uff09\uff3d]/;
const BRACKETS = /[([\uff08\uff3b][^()[\]\uff08\uff09\uff3b\uff3d]*[)\]\uff09\uff3d]/g;
/** A header in small letters, its words with one blank between them: `HADA_incubationTime (hours)` is `hada incubation time hours`,
 * `Channel1` is `channel 1`. */
const words = (header: string) => ` ${header.normalize("NFKC").replace(/(?<=\p{Ll})(?=\p{Lu})|(?<=\p{L}{3})(?=\d)/gu, " ").toLowerCase().replaceAll("#", " # ").replace(/[^\p{L}\p{N}#%\u00b0]+/gu, " ").trim()} `;

/** The first that fits counts: a `mouse strain` is no mouse, and a `number of mice` no animal. */
const MEANINGS: ReadonlyArray<[Meaning, RegExp]> = [
  ["below", / tech(?:nical)?(?: rep(?:licate|eat|l)?s?)? /],
  ["value", / (?:groups?|samples?|cohorts?|litters?) sizes? /],
  // The stains are named by columns such as `channel_1_target`, `Primary antibody 2`, `405`, `Alexa 488`.
  ["stain", /(?: (?:stain(?:s|ing|ings|ed)?|antibod(?:y|ies)|abs?|channels?|ch(?= (?:\d|$))|filters?|fluorophores?|fluorochromes?|fluor|fluorescence|probes?|dyes?|markers?|reporters?|labell?ing|targets?(?= (?:\d|protein|name|$))|wavelengths?|(?:alexa|cy) ?\d+)|^ (?:405|488|546|555|561|568|594|640|647)(?= $)) /],
  ["note", / (?:comments?|notes?|remarks?|memos?|flags?|descriptions?|details?|legends?|captions?|microscop(?:e|es|y)|cameras?|lens(?:es)?|objectives?|magnifications?|zoom|gain|lasers?|leds?|binning|software|versions?|pixels?|px|resolutions?|scales?|bits?|formats?|(?:file|image|imaging|data|annotation|output|measurement|processing) (?:types?|kinds?|categor(?:y|ies)|modalit(?:y|ies)|methods?|systems?|platforms?)|dimensions?|bytes|md ?5|sha ?\d*|hash|checksum|figures?|figs?|panels?|publications?|published|manuscript|paper|train(?:ing)?|test ?set|split|analysis|annotations?|annotators?|operators?|observers?|scorers?|initials|authors?|experimenters?|emails?|pmid|dois?|urls?|link(?:s|ed)?|source|folders?|director(?:y|ies)|paths?|accessions?|acc|rrid|lot|cas|used|raw|processed|quality|qc|usable|exclu(?:de|ded|sion)|omero|exposure (?:time|ms)|ms) /],
  // What the cells are, also where the word for an animal stands beside it.
  ["group", / (?:genotypes?|strains?|lines?|cell types?|zygosity|(?:mouse|animal|disease|patient|fish) models?|(?:bio)?(?:sample|tissue|specimen) types?|conditions?|conditio|treatments?|groups?|well types?|species|organisms?|organim) /],
  ["dose", / (?:dos(?:es?|ages?)|conc(?:entrations?)?|moi|dilutions?|stiffness|temperatures?|temp|ph|titers?|gy|kpa|j cm ?2) /],
  ["value", / (?:counts?|counted|numbers? (?:of )?(?!$)\p{L}*|nr of|no of|# of|how many|total|sum|intensit(?:y|ies)|intden|densit(?:y|ies)|mean|average|avg|medians?|sd|sem|std|stdev|cv|ratios?|percent(?:age)?s?|fractions?|proportions?|scores?|values?|measure(?:d|ments?)|lengths?|widths?|heights?|volumes?|diameters?|perimeters?|distances?|thresholds?|sizes?|weights?|bw|mass|od ?\d*|p value|cells? (?:counts?|number)|positive|%(?= $)) /u],
  ["trait", / (?:sex|gender|ages?|birth|born|dob|weeks old|bmi|ethnicity|taxon|smok(?:er|ing)|litters?) /],
  ["time", / (?:times?|time ?points?|durations?|hours?|hrs?|days?|minutes?|weeks?|months?|dpi|dpf|dpp|dpt|hpi|hpf|div|day ?in ?vitro) /],
  // The word stands at the end or alone: a `culture medium` is none, and neither is an `experiment type`.
  ["run", /(?: (?:bio(?:l|logical)? ?)?(?:rep(?:l|licates?|eats?|s)?)| biol?rep| exp(?:t|eriments?|erimental (?:unit|run|day))?| runs?| trials?| batch(?:es)?| passages?|^ n| cultures?| prep(?:s|arations?)?|(?: \p{L}+)? dates?| date of (?:the )?(?:experiment|imaging|acquisition)| sessions?)(?: (?:ids?|no|nr|num|numbers?|names?|#|\d+|date))? $/u],
  ["animal", / (?:mouse|mice|rats?|animals?|donors?|patients?|subjects?|participants?|individuals?|cases?|persons?|people|volunteers?|fish(?:es)?|zebrafish|larva[e]?|embryos?|fl(?:y|ies)|worms?|pups?|rabbits?|pigs?|dogs?|monkeys?|macaques?|sheep|cows?|chicks?|plants?|specimens?|ear ?tags?|cage|males?) /],
  ["region", / (?:regions?|areas?|zones?|layers?|locations?|places?|sides?|hemispheres?|lobes?|parts?|compartments?|surfaces?|tissues?|tissu|organs?|(?:anatomical|brain) structures?|orientations?|(?:anatomical|sampling|tumou?r) sites?|rootzone|nerves?|muscles?) /],
  ["below", / (?:wells?|fields?|fovs?|views?|positions?|pos|sites?|sections?|slices?|slides?|cover ?slips?|cs|dish(?:es)?|plates?|images?|img|pictures?|photos?|files?|file ?names?|series|scenes?|tiles?|stacks?|z|rois?|nucle(?:us|i)|cells? (?:ids?|no|nr|number|#|index)|index|idx|order|blocks?|rows?|columns?|cols?|tma|cores?) /],
  ["group", / (?:groups?|grps?|conditions?|cond|treat(?:ments?|ed|ing)?|tx|trt|pre ?treatments?|drugs?|compounds?|chemicals?|reagents?|inhibitors?|agonists?|antagonists?|ligands?|cytokines?|stimul(?:us|i|ations?|ated)|additives?|perturbations?|perturbagens?|si ?rnas?|sh ?rnas?|[gs]g?rnas?|rnai|crispr|knock ?(?:downs?|outs?|ins?)|kds?|kos?|constructs?|plasmids?|vectors?|transgenes?|transfect(?:ions?|ed)|virus(?:es)?|aav|infect(?:ions?|ed)|mutations?|mutants?|variants?|alleles?|genes?|promoters?|diets?|media|medium|serum|substrates?|coatings?|matri(?:x|gel)|cells?|diseases?|diagnos(?:is|es)|status|phenotypes?|arms?|cohorts?|interventions?|exposures?|exposed|controls?|stages?|generations?|surger(?:y|ies)|injur(?:y|ies)|stress|modifications?|proteins?|pathogens?|bacteri(?:a|um)|microbes?|induc(?:tions?|ed|ers?)|functionali[sz](?:ations?|ed)|sensors?|outcomes?|respon(?:ders?|se group)) /],
  ["sample", / (?:samples?|biosamples?|ids?|identifiers?|names?|labels?|codes?|alias|numbers?|num|nr|no|#) /],
];
/** The same in Japanese. They stand together without blanks: the word that says the most is looked for first. */
const JAPANESE: ReadonlyArray<[Meaning, RegExp]> = [
  // Stain, antibody, channel, dye, colour; then notes, magnification, exposure, objective, figure, who did it.
  ["stain", /\u67d3\u8272|\u6297\u4f53|\u30c1\u30e3\u30f3\u30cd\u30eb|\u8272\u7d20|^\u8272$/],
  ["note", /\u5099\u8003|\u30e1\u30e2|\u30b3\u30e1\u30f3\u30c8|\u6ce8|\u500d\u7387|\u9732\u5149|\u5bfe\u7269|^\u56f3|\u62c5\u5f53|\u8a18\u9332/],
  // The groups: genotype, strain, cell line; then what was given and how much; the days and hours.
  ["group", /\u907a\u4f1d\u5b50\u578b|\u7cfb\u7d71|\u7d30\u80de\u682a|\u682a$/],
  ["trait", /\u6027\u5225|\u96cc\u96c4|\u9f62|\u751f\u5e74|\u8a95\u751f/],
  // Numbers of things, area, mean, share, rate, brightness, strength, size, standard deviation, weight.
  ["value", /(?:\u7d30\u80de|\u6838|\u500b|\u967d\u6027|\u70b9|\u679a|\u5339)\u6570|\u9762\u7a4d|\u5e73\u5747|\u5272\u5408|\u7387$|\u8f1d\u5ea6|\u660e\u308b\u3055|\u5f37\u5ea6|\u5927\u304d\u3055|\u6a19\u6e96|\u4f53\u91cd|\u5bc6\u5ea6|\u5408\u8a08/],
  ["dose", /\u6fc3\u5ea6|\u7528\u91cf|\u6295\u4e0e\u91cf|\u7dda\u91cf|\u6e29\u5ea6|\u786c\u3055/],
  // An experiment that has a number or a day of its own.
  ["run", /\u5b9f\u9a13|\u53cd\u5fa9|\u56de\u76ee|^\u56de|\u65e5\u4ed8|\u5b9f\u65bd\u65e5|\u64ae\u5f71\u65e5|\u30d0\u30c3\u30c1|\u7d99\u4ee3/],
  ["time", /\u6642\u9593|\u65e5\u6570|\u65e5\u76ee|\u6642\u70b9|\u671f\u9593|\u5f8c$/],
  ["animal", /\u30de\u30a6\u30b9|\u30e9\u30c3\u30c8|\u500b\u4f53|\u52d5\u7269|\u60a3\u8005|\u30c9\u30ca\u30fc|\u75c7\u4f8b|\u88ab\u9a13\u8005|\u5339|\u7f8a|\u80da|\u30b5\u30eb/],
  ["below", /\u30a6\u30a7\u30eb|\u8996\u91ce|\u5207\u7247|\u30b9\u30e9\u30a4\u30c9|\u30d7\u30ec\u30fc\u30c8|\u30c7\u30a3\u30c3\u30b7\u30e5|\u76bf|\u753b\u50cf|\u5199\u771f|\u30d5\u30a1\u30a4\u30eb|\u679a\u76ee|\u5834\u6240|\u4f4d\u7f6e|^\u756a\u53f7$|^\u884c$|^\u5217$/],
  ["region", /\u90e8\u4f4d|\u9818\u57df|\u5de6\u53f3|\u5074|\u7d44\u7e54|\u81d3\u5668|\u5c64/],
  ["sample", /\u8a66\u6599|\u30b5\u30f3\u30d7\u30eb|\u691c\u4f53|\u756a\u53f7|\u540d\u524d|\u8a18\u53f7/],
  ["group", /\u7fa4|\u30b0\u30eb\u30fc\u30d7|\u6761\u4ef6|\u51e6\u7f6e|\u51e6\u7406|\u85ac|\u5316\u5408\u7269|\u963b\u5bb3\u5264|\u523a\u6fc0|\u611f\u67d3|\u6295\u4e0e|\u57f9\u5730|\u990c|\u98df|\u75be\u60a3|\u8a3a\u65ad|\u907a\u4f1d\u5b50|\u7d30\u80de|\u5bfe\u7167|\u624b\u8853|\u75c5|\u83cc|\u8a98\u5c0e|\u4fee\u98fe|\u8ee2\u5e30|\u578b$/],
];
const DONE = /^ (?:genotypes?|strains?|treatments?|conditions?|groups?|drugs?|compounds?) /;
/** A word for a remark with what it tells behind it. */
const REMARK = /^ (?:comments?|notes?|remarks?|descriptions?|details?) (?:on |of |about |for )?(.+)$/;
/** What a header says about its column; null when it has none, or one that is not known here. */
export function meaningOf(header: string): Meaning | null {
  const text = words(header), japanese = header.normalize("NFKC").replace(/\s/g, "");
  if (/[\u3040-\u30ff\u4e00-\u9fff]/.test(japanese)) return JAPANESE.find(([, pattern]) => pattern.test(japanese.replace(BRACKETS, "")))?.[0] ?? JAPANESE.find(([, pattern]) => pattern.test(japanese))?.[0] ?? null;
  if (!text.trim()) return null;
  // What stands in brackets says less than the words before them: `Sample type (core/resection)` is no core of a tissue array.
  // What was done stands first and where it is shown behind it: `Genotype/label in Figure`. `Treatment notes` are notes, but
  // `Comments - Conc. [uM]` is a dose: what a remark is said to tell counts more than that it is one.
  const first = (own: string) => MEANINGS.find(([, pattern]) => pattern.test(own))?.[0] ?? null, tells = (own: Meaning | null) => own === "group" || own === "dose" || own === "time";
  const read = (own: string): Meaning | null => {
    const found = first(own), behind = found === "note" ? REMARK.exec(own)?.[1] : undefined, more = behind ? first(` ${behind.trim()} `) : null;
    return tells(more) ? more : found === "note" && DONE.test(own) && !/ (?:comments?|notes?|remarks?|descriptions?|details?|source) /.test(own) ? "group" : found;
  };
  // The unit in brackets: a capital M is an amount of a substance, and a small one a length.
  const unit = UNIT.exec(header.normalize("NFKC"))?.[1] ?? "", bare = read(words(header.replace(BRACKETS, " "))), whole = read(text), told = bare === "note" && tells(whole) ? whole : bare ?? whole;
  if (told === null || told === "sample") return /^(?:[fpn\u03bcmu]?M|(?:[pn\u03bcmu]?g|U|IU)\s?\/\s?(?:m?l|kg)|%.*|Gy|kPa)$/.test(unit) ? "dose" : /^(?:h|hrs?|hours?|min|minutes?|sec|d|days?)$/i.test(unit) ? "time" : isColour(header) ? "stain" : told;
  return told;
}
/** Runs that no one else than an independent experiment can be; a `replicate` may be a well beside it. */
export const isIndependent = (header: string) => / (?:bio(?:l|logical)?|biol?rep|independent|exp|expt|experiments?|experimental|date) /.test(words(header)) || /\u5b9f\u9a13|\u65e5\u4ed8|\u5b9f\u65bd\u65e5/.test(header);
/** Whether a header names the images themselves (`Image_ID`, `File name`): what their number counts is no animal. */
export const isImage = (header: string) => / (?:images?|img|pictures?|photos?|files?|file ?names?|nombre foto|foto|bild|datei) /.test(words(header)) || /\u753b\u50cf|\u5199\u771f|\u30d5\u30a1\u30a4\u30eb/.test(header);

/** Whether a header names samples, and not the codes or numbers of anything else (`Catalog number`). */
export const isSample = (header: string) => / (?:bio)?(?:samples?|specimens?) /.test(words(header)) || /\u8a66\u6599|\u691c\u4f53|\u30b5\u30f3\u30d7\u30eb/.test(header);
/** Where several animals live or were born together: it is told beside their number, and is no animal itself. */
export const isHome = (header: string) => / (?:cages?|litters?|tanks?) /.test(words(header)) || /\u30b1\u30fc\u30b8|\u540c\u8179/.test(header);
/** The day on which pictures were taken says nothing about the day of the experiment. */
export const isPictureDay = (header: string) => / (?:scan|scanned|scanning|imag(?:e|ed|ing)|acqui(?:red|sition)|recorded|recording|captured?|photo) (?:date|day) | (?:date|day) of (?:the )?(?:scan|imaging|acquisition|recording) /.test(words(header)) || /\u64ae\u5f71\u65e5/.test(header);
/** Whether a header asks how many there are (`embryos` 11, 16, 27; `channels` 4), where numbers stand below it. */
export const isHowMany = (header: string) => / (?:\p{L}*(?:[^\Wsui]|ie)s|mice|larvae|people|children) $/u.test(words(header.replace(BRACKETS, " ")));
/** Whether a header names people or what only finds them: names, birth, address, phone, mail, the number of a record, and who did it. A
 * donor's or an animal's number is none, and neither is `Name` alone: conditions and samples stand below it. */
export const isPerson = (header: string) => / (?:(?:full|first|last|family|given|middle|patients?) names?|surnames?|names? of (?:the )?(?:patient|person)s?|dob|birth ?(?:day|date)s?|dates? of birth|addresses|address|zip code|postal code|(?:tele|mobile |cell ?)?phones?|(?:tel|mobile|fax) (?:no|nr|number|#)|e ?mails?|mrn|ssn|nhs (?:no|nr|number)|(?:medical|hospital|clinical|health|patient) records?|(?:hospital|chart|record) (?:no|nr|ids?|numbers?|#)|operators?|experimenters?|investigators?|researchers?|photographers?|scorers?|observers?|annotators?|technicians?|submitters?|authors?|initials|(?:performed|imaged|acquired|done|prepared|stained|analy[sz]ed|counted|collected|taken|scored|measured|dissected) by|contact (?:persons?|names?)|persons? in charge) /.test(words(header))
  || /\u6c0f\u540d|\u60a3\u8005\u306e?\u540d|\u59d3\u540d?$|\u82d7\u5b57|\u751f\u5e74\u6708\u65e5|\u8a95\u751f\u65e5|\u4f4f\u6240|\u96fb\u8a71|\u643a\u5e2f|\u30e1\u30fc\u30eb|\u30ab\u30eb\u30c6|\u8a3a\u5bdf\u5238|\u62c5\u5f53|(?:\u64ae\u5f71|\u5b9f\u9a13|\u4f5c\u696d|\u6e2c\u5b9a|\u89b3\u5bdf|\u5b9f\u65bd|\u8a18\u9332|\u89e3\u6790)\u8005/.test(header.normalize("NFKC").replace(/\s/g, ""));
/** A number that somebody gave (a score, a grade), and none that was counted. */
export const isGrade = (header: string) => / (?:scores?|grades?|status|positive|negative) /.test(words(header)) && !/ (?:%|percent|cells?|nuclei|number|no|nr|count(?:ed|s)?|rate|fraction|ratio) /.test(words(header)) || /\u30b9\u30b3\u30a2|\u30b0\u30ec\u30fc\u30c9|\u967d\u6027$/.test(header);
/** An amount with its unit: 8 h, 10 uM, 5%. */
const AMOUNT = /[<>~\u2264\u2265]?\s*\d[\d.,]*\s*(?:%|\u00b0c|(?:h|hrs?|hours?|mins?|minutes?|secs?|days?|d|weeks?|wks?|months?|[fpn\u03bc\u00b5mu]?m|[npu\u03bc\u00b5mk]?g|[u\u03bc\u00b5m]?l|gy|kpa|cells?)(?![\p{L}\d]))(?:\s?\/\s?(?:kg|m?l))?/giu;
/** Whether cells are what single animals or people are called: a number, a code, a letter. `infected cells` are none, and neither is what
 * was done to them (`virus, 8 h`). */
export const isName = (cell: string) => {
  const own = cell.normalize("NFKC").trim(), without = own.replace(AMOUNT, " ");
  return /\d/.test(without) || /^\d+\p{L}$/u.test(own) || without === own && /(?:^|[\s_.-])\p{L}$/u.test(own);
};
/** What is called by its kind and a number: `Fish1`, `Mouse 2`, 「個体 3」. It is an animal or a person, also under `replicate` or `sample`. */
export const isLiving = (cell: string) => /^(?:mouse|mice|rat|animal|fish|zebrafish|larva|embryo|pup|worm|fly|chick|rabbit|pig|monkey|donor|patient|case|subject|participant|volunteer|\u30de\u30a6\u30b9|\u30e9\u30c3\u30c8|\u500b\u4f53|\u80da|\u60a3\u8005|\u30c9\u30ca\u30fc)[\s_.#-]*\d+$/i.test(cell.normalize("NFKC").trim());

/** A cell that says that there is nothing to say. A single sign is an answer: `-` beside `+`, `-/-` beside `+/+`. So are `None` and
 * 「なし」: nothing was given. */
export const isEmpty = (cell: string) => /^(?:|[/\\.*?]+|[-\u2010-\u2015\u2212]{3,}|n\.?\s?\/?\s?a\.?|nan|null|nil|unknown|not (?:applicable|available|known)|#(?:n\/a|ref!|value!|div\/0!|name\?)|\u4e0d\u660e|\u8a72\u5f53\u306a\u3057)$/i.test(cell.trim());
/** The sign for nothing: an answer among treatments, and no animal and no amount. */
export const isMinus = (cell: string) => /^[-\u2010-\u2015\u2212\uff0d]{1,2}$/.test(cell.trim());
/** A cell that says nothing without its header: a number, yes or no, a sign. */
export const needsHeader = (cell: string) => /^(?:[+\u00b1<>\u2264\u2265~]?\s*[-\u2212]?\d[\d.,]*(?:e[-+]?\d+)?|[-+\u2010-\u2015\u2212\uff0b\uff0d]+|yes|no|y|n|true|false|on|off|x|\u25cb|\u25ef|\u00d7|\u2715|\u6709|\u7121|\u3042\u308a|\u306a\u3057)$/i.test(cell.trim());
/** The unit at the end of a header: `Time (min)`, `Time_h`, `Concentration, %`, `Dose in Gy`. */
function unitOf(header: string): string | null {
  const own = UNIT.exec(header)?.[1].trim() ?? /[\s_,/]+(?:in\s+)?([fpn\u03bc\u00b5mu]M|h|hrs?|hours?|min|mins|minutes|days|weeks|%|Gy|kPa|mg\/kg|[npu\u03bc\u00b5m]g\/ml)\s*$/.exec(header)?.[1];
  // `(matched)` and `(genotype)` are none: a unit is short, and has no blank in it but for `mg / kg`.
  return own && /^(?:[%\u00b0]\S*|\p{L}{1,3}|hours?|days?|mins?|minutes?|weeks?|[\p{L}\u00b5]{1,4}\s?\/\s?[\p{L}\d\u00b2]{1,4})$/iu.test(own) ? own : null;
}
/** What of a header stands before a number: `mouse ID` 101 is `mouse 101`, `Time (min)` 4 is `4 min`. */
export function withHeader(cell: string, header: string): string {
  const number = /^[\d.,]+$/.test(cell) ? cell.replace(/^(\d+)\.0+$/, "$1") : cell, unit = /^[\d.,]+$/.test(cell) ? unitOf(header) : null;
  if (unit) return unit === "%" ? `${number}%` : `${number} ${unit}`;
  const name = header.normalize("NFKC").replace(UNIT, " ").replace(/[\s_]+/g, " ").replace(/(?:\s*(?:\b(?:ids?|nr|no|number|num)\b\.?|#|\u756a\u53f7|\u540d))+\s*$/i, "").trim();
  return name ? `${name} ${number}` : number;
}
/** A cell that counts something, whatever word stands beside its number: `3`, `IF6`, `batch 2`, `B`. `double KO experiment` is a kind. */
export const isCount = (cell: string) => /^(?:\p{L}{0,6}[\s_.#-]*\d+(?:[\s_./-]\d+)*\p{L}?|\p{L}|[IVX]{1,4})$/u.test(cell.normalize("NFKC").replace(/\(.*\)\s*$/, "").replace(/(?:bio(?:logical)?|rep(?:licate|eat)?s?|exp(?:eriment)?s?|batch|run|trial|passage|number|no|nr|\u5b9f\u9a13|\u56de\u76ee|\u56de|\u76ee|\u7b2c)/giu, "").replace(/^[\s_.:#'-]+|[\s_.:#'-]+$/g, ""));

/** Words of the wild type and what it is compared with. */
export const BORN = /^(?:wt|wildtype|wild type|ko|knockout|het|hets|hom|homo|mut|mutant|tg|transgenic|null|\+\/\+|-\/-|\+\/-|\u91ce\u751f\u578b)\b/i;
/** A time or an amount of what was given; a wavelength, a distance, an exposure and a magnification are none. */
const GIVEN = /^[<>~\u2264\u2265]?\s*\d+(?:[.,]\d+)?\s*(?:h|hrs?|hours?|min|mins|minutes?|d|days?|dpi|dpf|hpi|hpf|wks?|weeks?|months?|[fpnu\u03bc\u00b5m]M|[npu\u03bc\u00b5m]g(?:\s*\/\s*(?:m?l|kg))?|%|gy|\u6642\u9593|\u65e5|\u5206)$/;
/** Whether values are surely those of a condition: one of them is a control or a wild type, or all are times or doses. */
export function areConditions(values: readonly string[]): boolean {
  const own = values.map(value => value.normalize("NFKC").trim());
  return own.length > 1 && (own.some(value => BORN.test(value) || isControl(value)) || own.filter(value => GIVEN.test(value)).length >= 0.6 * own.length);
}
/** How a picture was made or saved: the kind of the file, the method, the microscope. */
const TECHNIQUE = /(?<![a-z])(?:tiff?s?|czi|lif|nd2|oib|jpe?g|png|svs|ndpi|raw|z[ -]?stacks?|stacks?|(?:max(?:imum)? )?(?:intensity )?projections?|deconvol\w*|merged?|masks?|segment\w*|screen ?shots?|images?|imaging|movies?|videos?|time[ -]?(?:lapse|series)|live|frap|if|ihc|ish|h&e|confocal|wide ?field|bright ?field|fluorescence|electron|tem|sem|microscop\w*|channels?|thumbnails?|previews?|rendered)(?![a-z])/i;
export const areTechniques = (values: readonly string[]): boolean => values.length > 0 && values.filter(value => TECHNIQUE.test(value.normalize("NFKC").replaceAll("_", " "))).length > 0.6 * values.length;
/** Whether values only say what a picture shows or where it was printed: dyes, colours, figures. */
export const areMarks = (values: readonly string[]): boolean => values.length > 0 && values.filter(value => ["dye", "light", "colour"].includes(wordKind(value) ?? "") || isColour(value) || /^(?:suppl?\w*[ .]*)?(?:fig(?:ure)?s?|panel)[ .]?s?\d*/i.test(value.trim())).length >= 0.5 * values.length;
