/** Words that name a degree, from the least to the most. A word can belong to several scales. */
const SCALES: ReadonlyArray<ReadonlyArray<readonly string[]>> = [
  [["low", "lo", "weak", "低", "低濃度", "低用量", "弱"], ["mid", "middle", "medium", "moderate", "中", "中濃度", "中用量"], ["high", "hi", "strong", "高", "高濃度", "高用量", "強"]],
  [["mild", "軽度"], ["moderate", "中等度"], ["severe", "重度"]],
  [["early", "初期"], ["mid", "middle", "中期"], ["late", "後期"]],
  [["before", "pre", "前"], ["during"], ["after", "post", "後"]],
  [["young", "若齢"], ["adult", "成体"], ["old", "aged", "老齢"]],
  [["wt", "wildtype"], ["het", "hetero", "heterozygous"], ["ko", "homo", "homozygous", "null"]],
];
/** Units of one kind, each with its size. What is not listed counts as a kind of its own. */
const UNITS: ReadonlyArray<readonly [string, Readonly<Record<string, number>>]> = [
  ["concentration", {pm: 1e-12, nm: 1e-9, um: 1e-6, mm: 1e-3, m: 1}],
  ["mass", {"pg/ml": 1e-12, "ng/ml": 1e-9, "ug/ml": 1e-6, "mg/ml": 1e-3, "g/l": 1e-3, pg: 1e-12, ng: 1e-9, ug: 1e-6, mg: 1e-3, g: 1}],
  ["time", {ms: 1e-3, s: 1, sec: 1, 秒: 1, min: 60, 分: 60, h: 3600, hr: 3600, hrs: 3600, hour: 3600, hours: 3600, 時間: 3600, d: 86400, day: 86400, days: 86400, 日: 86400, 日目: 86400, 日齢: 86400,
    w: 604800, wk: 604800, week: 604800, weeks: 604800, 週: 604800, 週間: 604800, 週齢: 604800, mo: 2629800, month: 2629800, months: 2629800, か月: 2629800, ヶ月: 2629800, 月齢: 2629800, y: 31557600, yr: 31557600, year: 31557600, years: 31557600, 年: 31557600}],
];
type Part = {text: string} | {amount: number; kind: string};

/** The words and amounts of a name: 「ActD 10 nM」 is a word and a concentration. */
function partsOf(name: string): Part[] {
  const text = name.normalize("NFKC").replace(/μ/g, "u").replace(/µ/g, "u").toLowerCase();
  // A number with the unit behind it, a run of Latin letters, or a run of other letters; everything else divides them.
  return [...text.matchAll(/(\d+(?:\.\d+)?)(?:\s*([a-z]+\/m?l|[a-z%]+|[\u3040-\u30ff\u4e00-\u9fff]+))?(?![a-z0-9])|\d+(?:\.\d+)?|[a-z]+|[^\x00-\x7f\s]+/g)].map(([all, number, unit]) => {
    if (number === undefined) return /^\d/.test(all) ? {amount: Number(all), kind: ""} : {text: all};
    for (const [kind, sizes] of UNITS) if (unit && Object.hasOwn(sizes, unit)) return {amount: Number(number) * sizes[unit], kind};
    return {amount: Number(number), kind: unit ?? ""};
  });
}

/** Where every name stands by one of its parts, or null when they differ there and nothing says what comes first. */
function ranks(parts: readonly Part[]): number[] | null {
  if (parts.every(part => "amount" in part)) {
    // 「0」 needs no unit.
    const kinds = new Set(parts.filter(({amount, kind}) => amount !== 0 || kind).map(({kind}) => kind));
    return kinds.size > 1 ? null : parts.map(({amount}) => amount);
  }
  const words = parts.flatMap(part => "text" in part ? [part.text] : []);
  if (words.length < parts.length) return null;
  if (new Set(words).size === 1) return words.map(() => 0);
  const scale = SCALES.find(steps => words.every(word => steps.some(step => step.includes(word))));
  return scale ? words.map(word => scale.findIndex(step => step.includes(word))) : null;
}

/**
 * The places of the names in a figure: by dose, time or degree where the names tell it (「low, high」, 「100 nM, 1 µM」,
 * 「0 h, 6 h, 24 h」), and otherwise as they were. The doses of one drug stand together, where its first one stood.
 * ``first`` stays in front (the control).
 */
export function inOrder(names: readonly string[], first: number | null = null): number[] {
  const parts = names.map(partsOf), families = new Map<string, number[]>();
  for (const index of names.keys()) {
    if (index === first) continue;
    const key = parts[index].map(part => "amount" in part ? "#" : SCALES.some(steps => steps.some(step => step.includes(part.text))) ? "~" : part.text).join(" ");
    families.set(key, [...families.get(key) ?? [], index]);
  }
  const order = first === null ? [] : [first];
  for (const own of families.values()) {
    const places = own.length > 1 ? parts[own[0]].map((_, place) => ranks(own.map(index => parts[index][place]))) : [];
    if (places.length && places.every(place => place)) order.push(...own.map((_, at) => at).sort((a, b) => {for (const place of places) if (place![a] !== place![b]) return place![a] - place![b];return a - b;}).map(at => own[at]));
    else order.push(...own);
  }
  return order;
}
