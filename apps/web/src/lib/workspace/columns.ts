/** Results in the form that is asked for with `IN_COLUMNS` (services/api/src/cytellect_api/columns.py): a tenth of the size, and read here into
 * what the plain form says, digit for digit. A service of an earlier version, and a recording, answer in the plain form: that passes as it is. */
import type {Point} from "../types";

export const IN_COLUMNS = {Accept: "application/vnd.cytellect.columns+json, application/json"};
type Cells = Record<string, unknown>;
interface Columns {count: number; same: Cells; each: Record<string, unknown[]>; optional: string[]}
interface Steps {ids: number[]; steps: number[][]}

/** `same` holds in all rows, `each` has a value for each; in an `optional` column null stands for a row that does not have the value. */
export function rowsOf<Row>({count, same, each, optional}: Columns): Row[] {
  const rows = Array.from({length: count}, (): Cells => ({...same}));
  for (const [name, values] of Object.entries(each)) {
    const absent = optional.includes(name);
    for (let index = 0; index < count; index++) if (!absent || values[index] !== null) rows[index][name] = values[index];
  }
  return rows as Row[];
}
/** Of each outline twice the place of its first corner, and from there on the steps from corner to corner. */
export function outlinesFrom({ids, steps}: Steps): Array<{id: number; points: Point[]}> {
  return ids.map((id, index) => {
    const line = steps[index], points: Point[] = [];
    for (let at = 0, x = 0, y = 0; at < line.length; at += 2) points.push([(x += line[at]) / 2, (y += line[at + 1]) / 2]);
    return {id, points};
  });
}
/** The report with the rows of its tables. */
export function withRows<Report extends {field_tables: Record<string, object>}>(report: Report): Report {
  return {...report, field_tables: Object.fromEntries(Object.entries(report.field_tables).map(([field, table]) => {
    if (!("columns" in table)) return [field, table];
    const {columns, ...rest} = table;
    return [field, {...rest, rows: rowsOf(columns as Columns)}];
  }))};
}
/** The nucleus table with its rows: of each nucleus its own values, those of every colour and those of its nucleoli. */
export function withNuclei<Table extends {rows: unknown}>(answer: Table | Omit<Table, "rows"> & {columns: Columns & {channels: Columns[]; nucleoli: Columns}}): Table {
  if (!("columns" in answer)) return answer as Table;
  const {columns, ...rest} = answer, channels = columns.channels.map(one => rowsOf<Cells>(one)), nucleoli = rowsOf<Cells>(columns.nucleoli);
  return {...rest, rows: rowsOf<Cells>(columns).map((row, index) => Object.assign(row, {channels: channels.map(one => one[index]), nucleoli: nucleoli[index]}))} as unknown as Table;
}
/** The outlines of an answer; null where there are none. */
export function withOutlines<Masks extends {regions: unknown}>(masks: Masks | null): Masks | null {
  const regions = masks?.regions as Steps | undefined;
  return masks && regions && "steps" in regions ? {...masks, regions: outlinesFrom(regions)} : masks;
}
