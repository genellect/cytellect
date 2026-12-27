import {cellsOf, columnName, originOf, type Divided, type Said} from "./by-table";
import {columnKey, type Experiment} from "./experiment";
import {inOrder} from "./group-order";
import {howMany, unitWords, type UnitWords} from "./unit-words";

const FEW = 3;
/** The word for what n counts, by the column that says it. */
export function countedBy(experiment: Experiment, made: Divided | null): UnitWords {
  const at = made ? made.uses.indexOf("animal") : -1;
  return unitWords(experiment, made && at >= 0 ? columnName(made.table, at) : made?.unit && "column" in made.unit.from ? columnName(made.table, made.unit.from.column) : "");
}
/** 「群：Sample（WT、KO、hir2 ほか 1）、n：マウス（各群 3 匹）」: by which columns the images are divided, and what n counts. The one sentence
 * about it, above the images and beside the figure. */
export function columnsSaid(experiment: Experiment, made: Divided, images: readonly string[]): string {
  const {table, uses, called, unit} = made, {fields} = experiment, cells = cellsOf(experiment, images), units = images.map(id => fields?.[id]?.unit_id ?? null), counted = new Set(units.filter((own, image) => own && cells[image] > 0));
  const of = (use: string) => uses.flatMap((own, column) => own === use ? [columnName(table, column)] : []), held = new Set(images.map(id => fields?.[id]?.group_id));
  const listed = (names: readonly string[]) => names.length ? `（${inOrder(names).slice(0, FEW).map(at => names[at]).join("、")}${names.length > FEW ? ` ほか ${names.length - FEW}` : ""}）` : "";
  const names = experiment.groups.filter(({id}) => held.has(id)).map(({label}) => label), groups = of("group"), seconds = of("second");
  // Places of the names that divide beside a column are a further difference; alone they are the groups.
  const further = groups.length ? [...seconds, ...called.map(own => `名前の ${own}`)] : seconds;
  const words = countedBy(experiment, made), column = [...of("animal"), ...of("run")][0] ?? (unit && "column" in unit.from ? columnName(table, unit.from.column) : null), by = words.noun && experiment.unit === "animal" ? words.noun : column ?? originOf((experiment.units ?? []).filter(({id}) => counted.has(id))) ?? "名前";
  const placed = new Set(images.map(id => {const {group_id, level_id} = fields?.[id] ?? {};return columnKey(group_id, level_id);}).filter(Boolean)).size;
  return [`群：${groups.length ? `${groups.join("・")}${listed(names)}` : placed ? `名前${listed(names)}` : "なし"}`, further.length && `もう 1 つの違い：${further.join("・")}`, `n：${counted.size ? `${by}（${howMany(cells, units, experiment, words)}）` : "分からない"}`].filter(Boolean).join("、");
}

/** 「WT と hir2」; more values as they are listed. */
const both = (text: string) => {const parts = text.split("・");return parts.length === 2 ? parts.join(" と ") : text;};
/** The differences that were put together, as they are told in one line, and what the buttons beside them do: each says it by itself. */
export function lineWords({kind, text, count}: Said["lines"][number], {grouped}: Pick<Said, "grouped">, {each}: UnitWords): {told: string; take: string; count: string} {
  const own = both(text);
  return {told: kind === "count" ? `n の候補：${text}` : kind === "joined" ? `同じ番号は同じ${each}：${text}` : text,
    take: kind === "joined" ? `${own} で別の${each}にする` : `${own} ${grouped ? "でも分ける" : "で群に分ける"}`,
    count: kind === "count" ? `${text} を n として数える` : `${own} を別の${count?.as === "run" ? "実験回" : "個体"}として数える`};
}
