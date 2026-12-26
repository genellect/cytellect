/** Whether a name on the screen means what the researcher means. 「wild type · 24 h」 is the group `WT 24h`; 「24h」 alone is no group
 * where two were taken at 24 hours; the name of another group is wrong. Names are compared by their words, whatever stands
 * between them, and the ways to write a word that everybody knows count as one. What only one experiment writes in another way
 * (`Dex` for `siCON_Dex`) is in the list, as `called`. A way of writing that nobody has listed is not recognised: then the name
 * is reported with the right one beside it, so that a reader sees which of the two is at fault. */

/** Ways to write one word, for groups and for colours. The first stands for all of them. */
const SAME = {
  group: [["wt", "wildtype", "野生型"], ["ko", "knockout", "ノックアウト"], ["het", "heterozygous"], ["tg", "transgenic"], ["control", "ctrl", "ctl", "cont", "対照", "コントロール"],
    ["untreated", "未処理", "無処置", "無処理"], ["vehicle", "veh", "溶媒"], ["left", "l", "左"], ["right", "r", "右"]],
  colour: [["red", "r", "赤"], ["green", "g", "緑"], ["blue", "b", "青"]],
};
const CANONICAL = Object.fromEntries(Object.entries(SAME).map(([kind, words]) => [kind, new Map(words.flatMap(([first, ...others]) => others.map(other => [other, first])))]));

const NUMBER = String.raw`(?<![a-z0-9.])(\d+(?:\.\d+)?)\s*`, END = "(?![a-z])";
/** Amounts, days and runs, each as one word: 0.1 µM is 100 nM, 1 h is 60 min, `Rep1` is 「1 回目」. */
const AMOUNTS = [
  [new RegExp(`${NUMBER}([munp]?)m${END}`, "y"), ([, own, prefix]) => ["nm", own * {m: 1e6, u: 1e3, n: 1, p: 1e-3, "": 1e9}[prefix]]],
  [new RegExp(`${NUMBER}(?:hours?|hrs?|h)${END}|${NUMBER}時間`, "y"), ([, own, other]) => ["min", 60 * (own ?? other)]],
  [new RegExp(`${NUMBER}(?:minutes?|mins?)${END}|${NUMBER}分`, "y"), ([, own, other]) => ["min", own ?? other]],
  [new RegExp(`${NUMBER}(gy|%|mg/kg|ug/ml|ng/ml)${END}`, "y"), ([, own, unit]) => [unit, own]],
  [new RegExp(`(?<![a-z])(?:days?|d)\\s*(\\d+)|${NUMBER}(?:days?|d)${END}|${NUMBER}日目?`, "y"), ([, ...own]) => ["day", own.find(Boolean)]],
  [new RegExp(`(?<![a-z])(?:replicate|rep|run|experiment|exp|実験回|実験|回)\\s*(\\d+)|${NUMBER}回目?`, "y"), ([, ...own]) => ["run", own.find(Boolean)]],
];
const PLAIN = [[/-\s?\/\s?-/y, () => "ko"], [/\+\s?\/\s?\+/y, () => "wt"], [/\+\s?\/\s?-/y, () => "het"], [/\d+(?:\.\d+)?/y, ([own]) => String(Number(own))], [/\p{Script=Latin}[\p{Script=Latin}\d]*|\p{Script=Greek}+/uy, ([own]) => own],
  [/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}ー]+/uy, ([own]) => own.replace(/(?<=.)群$/, "")]];
const LETTERS = {α: "a", β: "b", γ: "g", κ: "k", μ: "u"};

/** The words of a name, each written in one way. */
export function words(text, kind = "group") {
  const own = text.normalize("NFKC").toLowerCase().replace(/[αβγκμ]/g, letter => LETTERS[letter]).replace(/[−–‐]/g, "-").replaceAll("_", " "), found = [];
  for (let at = 0; at < own.length;) {
    const read = rules => {for (const [rule, write] of rules) {rule.lastIndex = at;const hit = rule.exec(own);if (hit) return [hit[0].length, write(hit)];} return null;};
    const amount = read(AMOUNTS), hit = amount ?? read(PLAIN);
    if (hit) found.push(amount ? `${hit[1][0]}:${Number(Number(hit[1][1]).toPrecision(6))}` : hit[1]);
    at += hit?.[0] ?? 1;
  }
  for (let at = 0; at < found.length; at++) for (const count of [2, 1]) {
    const first = CANONICAL[kind].get(found.slice(at, at + count).join(""));
    if (first) {found.splice(at, count, first);break;}
  }
  return found;
}

/** Where a name is found in a text, as the places of its words: 「NF-kB」 is found in `NFkB_637nm`. Two numbers are never one. */
function placesOf(name, text) {
  const whole = name.join("");
  for (let from = 0; whole && from < text.length; from++) for (let to = from + 1, joined = ""; to <= text.length; to++) {
    if (joined && /\d$/.test(joined) && /^\d/.test(text[to - 1])) break;
    joined += text[to - 1];
    if (joined === whole) return Array.from({length: to - from}, (_, step) => from + step);
    if (!whole.startsWith(joined)) break;
  }
  return null;
}

/** Which of the `known` a text means. `known`: {key: [way, …]}, a way being the parts that must all be there, each with its ways
 * of writing, as text or as words. One whose words are only a part of another's is not meant: 「siA+siB」 does not mean 「siA」. */
export function meant(text, known, kind = "group") {
  const said = words(text, kind), found = new Map();
  for (const [key, ways] of known) for (const parts of ways) {
    const places = parts.map(writings => writings.map(writing => placesOf(Array.isArray(writing) ? writing : words(writing, kind), said)).filter(Boolean).sort((a, b) => b.length - a.length)[0]);
    if (places.every(Boolean) && new Set(places.flat()).size > (found.get(key)?.size ?? 0)) found.set(key, new Set(places.flat()));
  }
  return [...found].filter(([key, own]) => ![...found].some(([other, all]) => other !== key && all.size > own.size && [...own].every(place => all.has(place)))).map(([key]) => key);
}

/** The levels a group is made of (`WT 24h`: a genotype and a time), or its name. */
export function levelsOf({differences}, group) {
  const joined = (differences ?? []).reduce((all, levels) => all.flatMap(before => levels.map(level => [...before, level])), [[]]).find(levels => levels.join(" ") === group);
  return joined?.length ? joined : [group];
}
const called = (experiment, name) => [name, ...experiment.called?.[name] ?? []];
/** What is left of the words of a name without those that all of them have: `Low` of `Low Exposed`, `Medium Exposed`, … */
const ownWords = (own, all) => own.filter(word => all.length < 2 || !all.every(list => list.includes(word)));

export function groupNames(experiment) {
  const {groups, control} = experiment, all = groups.map(group => words(group));
  return new Map(groups.map(group => {
    const levels = levelsOf(experiment, group), ways = [levels.map(level => called(experiment, level))];
    if (levels.length === 1) {
      const own = ownWords(words(group), all);
      if (own.length) ways.push([[own]]);
      if (group === control) ways.push([["control"]]);
    }
    return [group, ways];
  }));
}

/** The runs or animals of one group by what tells them apart, where the files say it (`units_named`); else none. */
export function unitNames(experiment, group) {
  if (!experiment.units_named) return new Map();
  const units = [...new Set(experiment.files.flatMap(file => file.parts ?? [file]).filter(part => part.unit).map(part => `${part.group}\n${part.unit}`))].map(both => both.split("\n"));
  const all = units.map(([own, unit]) => ownWords(words(unit), [words(own), words(unit)]));
  return new Map(units.flatMap(([own, unit], index) => {
    const left = ownWords(all[index], all), name = left.length ? left : all[index];
    return own === group && name.length ? [[unit, [[[name]]]]] : [];
  }));
}

/** The colours by their names and by what their files call them (`DAPI`, `Alexa 488`). */
export function colourNames(experiment) {
  const labels = new Map(experiment.colours.map(({name}) => [name, new Set(called(experiment, name))]));
  for (const file of experiment.files) for (const {name, label} of coloursIn(file)) if (label) labels.get(name)?.add(label);
  return new Map([...labels].map(([name, writings]) => [name, [[[...writings]]]]));
}
/** The colours of a file in the order in which it holds them: of a picture, red, green and blue. */
export const coloursIn = file => file.colour ? [{name: file.colour, label: file.label ?? ""}] : file.colours ?? [];
