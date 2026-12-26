import {readFileSync} from "node:fs";
import {describe, expect, it} from "vitest";
import {planOf} from "../workspace/import-plan";
import {divided, dividedBy, saidOf} from "./by-table";
import {EMPTY} from "./experiment";
import {divide, readTable, type Table} from "./table";

const fixture = (name: string) => JSON.parse(readFileSync(new URL(`../../../../../fixtures/public/flow/${name}.json`, import.meta.url), "utf8"));
interface Study {id: string; names: string[]; rows: string[][]; read: Record<string, unknown>}
/** The images that the product makes of the files: colours that the names put together are one. */
const imagesOf = (paths: readonly string[]) => {const {fields = []} = planOf(paths), taken = new Set(fields.flatMap(({files}) => files.map(({path}) => path)));return [...fields.map(({files}) => files.map(({path}) => path)), ...paths.filter(path => !taken.has(path)).map(path => [path])].map(own => ({id: own[0], paths: own}));};
const read = (table: Table | null, count: number) => {
  if (!table) return null;
  const own = divide(table), after = divided(EMPTY, table), said = saidOf(after, dividedBy(after)!, [...table.found.keys()]);
  return {by: table.by, groups: own.groups, control: own.control === null ? null : own.groups[own.control], levels: own.levels, n: own.units ? `${own.units.kind} ${own.units.labels.size}` : null, mixed: said.mixed.map(({text}) => text), joined: said.joined.map(({text}) => text), several: said.several, without: count - own.places.size};
};

describe("tables that laboratories have published beside their images", () => {
  // What is expected here was compared with the right answer of each study before it was written down (docs/web.md, "Pasting a table").
  // A study that is read in another way now is not wrong for that: compare it with table-studies.json again.
  const {studies} = fixture("tables") as {studies: Study[]};
  it.each(studies.map(study => [study.id, study] as const))("%s", (_, {names, rows, read: before}) => {
    const images = imagesOf(names);
    expect(read(readTable({rows, merged: null}, images), images.length)).toEqual(before);
  });
  it("divide the experiments of the yardsticks whose groups stand in a table", () => {
    interface File {path: string; group?: string; unit?: string; beside?: string}
    const {experiments} = fixture("experiments") as {experiments: Array<{id: string; folder?: string; files: File[]; table?: {rows: string[][]}}>}, seen: Record<string, unknown> = {};
    for (const {id, folder, files, table} of experiments) {
      if (!table) continue;
      const own = files.filter(({beside}) => !beside), at = (path: string) => `${folder ? `${folder}/` : ""}${path}`, truth = new Map(own.map(file => [at(file.path), file])), images = imagesOf(own.map(({path}) => at(path))), made = divide(readTable({rows: table.rows, merged: null}, images)!);
      // Every group of the table holds one group of the experiment, and every one of these is whole; the same for what n counts.
      const pairs = (key: (id: string) => string | null, right: (file: File) => string | undefined) => {const all = [...made.places.keys()].map(image => [key(image), right(truth.get(image)!)] as const);return new Set(all.map(own => own.join("|"))).size === new Set(all.map(([own]) => own)).size && new Set(all.map(own => own.join("|"))).size === new Set(all.map(([, own]) => own)).size;};
      seen[id] = {images: `${made.places.size} of ${images.length}`, groups: made.groups.length ? pairs(image => {const {group, level} = made.places.get(image)!;return `${group} ${level}`;}, ({group}) => group) : null, n: made.units ? pairs(image => made.places.get(image)!.unit, ({unit}) => unit) : null, torn: made.torn.length};
    }
    // F07 has four animals on every slide: a table alone cannot divide them, and nothing is guessed. F18 is one plate, so n stays open.
    expect(seen).toEqual({F05: {images: "48 of 48", groups: true, n: true, torn: 0}, F06: {images: "36 of 36", groups: true, n: true, torn: 0}, F07: {images: "8 of 8", groups: null, n: null, torn: 8}, F13: {images: "27 of 27", groups: true, n: true, torn: 0}, F18: {images: "60 of 60", groups: true, n: null, torn: 0}});
  });
});
