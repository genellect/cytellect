/**
 * What the columns of a pasted table are used for, as it is kept with the analysis and for tables that come again: in the tokens of what is
 * asked about the table (table-asked.ts), without a word of it.
 */
import {joint, numbered} from "../workspace/experiment-columns";
import type {components} from "../generated";
import {cellsOf, dividedAnew, type Divided} from "./by-table";
import type {Experiment} from "./experiment";
import {readBy} from "./table";
import {without} from "./table-answer";
import type {Asked} from "./table-asked";
import {sameSource, type Source} from "./table-mixed";

export type Division = components["schemas"]["TableDivision"];
/** As it is kept; null where it speaks of a place that has no token. */
export function divisionOf({uses, also, unit, apart, open}: Divided, asked: Pick<Asked, "all">): Division | null {
  const tokenOf = (from: Source) => [...asked.all].find(([, own]) => sameSource(own, from))?.[0], tokens = (all: readonly Source[]) => all.flatMap(from => tokenOf(from) ?? []), counted = unit && tokenOf(unit.from);
  const own: Division = {uses: [...uses], also: tokens(also), unit: unit && counted ? {by: counted, counts: unit.as} : null, apart: tokens(apart), open};
  return own.also.length < also.length || own.apart.length < apart.length || unit && !counted ? null : own;
}
/** The images divided by what was kept. Null where it does not fit this table: then the table is read as if nothing was kept. */
export function dividedLike(now: Experiment, made: Divided, asked: Pick<Asked, "all">, {uses, also, unit, apart, open}: Division, by: Divided["by"]): Experiment | null {
  const sources = (tokens: readonly string[]) => tokens.flatMap(token => asked.all.get(token) ?? []), places = sources(also), renewed = sources(apart), counted = unit && asked.all.get(unit.by);
  if (uses.length !== made.table.columns.length || places.length < also.length || renewed.length < apart.length || unit && !counted) return null;
  // Another column may have found the images.
  const key = uses.indexOf("image"), table = key < 0 || made.table.columns[key].key ? made.table : readBy(made.table, key);
  if (!table) return null;
  const base = open ? {...made, open, before: without(made, !uses.includes("group"))} : made;
  return dividedAnew(now, base, {table, uses, also: places, unit: unit && counted ? {from: counted, as: unit.counts} : open ? null : undefined, apart: renewed, by});
}

/** Whether two experiments put the same images together, in groups and in what n counts, whatever they are called. */
export function alike(a: Experiment, b: Experiment, images: readonly string[]): boolean {
  const same = (x: readonly number[], y: readonly number[]) => {const [one, other, both] = [x, y, joint(images.length, x, y)].map(own => new Set(own).size);return one === both && other === both && x.every((value, at) => !value === !y[at]);};
  const units = ({fields}: Experiment) => numbered(images.map(id => fields?.[id]?.unit_id ?? null));
  return same(cellsOf(a, images), cellsOf(b, images)) && same(units(a), units(b));
}
