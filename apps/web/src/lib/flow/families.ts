/** Groups side by side that are amounts of one thing: ``from`` to ``to`` are their places. */
export interface Family {name: string; from: number; to: number}

/** A name that ends in an amount: what it is an amount of, and the amount with its unit (「Paclitaxel」 and 「0.012 nM」). */
const AMOUNT = /^(.*\p{L}\S*?)[\s_-]+(\d\S*(?:\s\S{1,6})?)$/u;

/**
 * The doses of one drug are written as in a paper, 「0.012nM, 0.037nM …」 above 「Paclitaxel」, instead of repeating the name of the
 * drug below every one. ``short`` is what is left for each group; a name that shares nothing with its neighbour stays whole.
 */
export function familiesOf(names: readonly string[]): {short: string[]; families: Family[]} {
  const parts = names.map(name => AMOUNT.exec(name)), families: Family[] = [];
  parts.forEach((own, index) => {
    const last = families.at(-1);
    if (!own) return;
    if (last && last.to === index - 1 && last.name === own[1]) last.to = index;
    else families.push({name: own[1], from: index, to: index});
  });
  const shared = families.filter(({from, to}) => to > from);
  return {short: names.map((name, index) => shared.some(({from, to}) => index >= from && index <= to) ? parts[index]![2] : name), families: shared};
}
