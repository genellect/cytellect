/**
 * The cell of the experiment (a group and a run) that images were added to. They come one by one, also after the page was read
 * again, so this tab keeps the cell of their import. An image is put there once: one that the researcher takes out stays out.
 */
import type {IntakeTarget} from "./api-adapter";
import type {ExperimentDesign} from "./experiment-design";
import type {ImportItem, ImportView} from "./imports";

/** For the `client_import_id` of each import: its cell, and its images that were put there. */
export type Places = Readonly<Record<string, {target: IntakeTarget; placed: readonly string[]}>>;
export interface ToPlace {id: string; target: IntakeTarget; fields: string[]}

const KEY = "cytellect.import-places", MOST = 50;
export function savedPlaces(): Places {
  try {return JSON.parse(sessionStorage.getItem(KEY) ?? "{}") as Places;} catch {return {};}
}
export function savePlaces(places: Places): void {
  const kept = Object.entries(places).slice(-MOST);
  try {if (kept.length) sessionStorage.setItem(KEY, JSON.stringify(Object.fromEntries(kept)));} catch {/* The images are placed by hand. */}
}
/** The images that came for a cell and are not in the experiment yet. `shown`: the images of the workspace. */
export function toPlace(places: Places, views: readonly ImportView[], design: ExperimentDesign | null, shown: ReadonlySet<string>): ToPlace[] {
  return views.flatMap(({client_import_id: id, fields}) => {
    const place = places[id];
    if (!place || !design?.groups.some(group => group.id === place.target.group_id) || !design.runs?.some(run => run.id === place.target.run_id)) return [];
    // An image that was read again is where the one before it was.
    const next = fields.filter(({field_id, replaces}) => shown.has(field_id) && !design.fields?.[field_id] && ![field_id, ...replaces ?? []].some(own => place.placed.includes(own)));
    return next.length ? [{id, target: place.target, fields: next.map(({field_id}) => field_id)}] : [];
  });
}
/** Images are added to a cell. Those that the import has already keep their places: it may be an earlier one that is completed. */
export const addedTo = (places: Places, id: string, target: IntakeTarget, there: readonly string[]): Places => ({...places, [id]: {target, placed: [...new Set([...places[id]?.placed ?? [], ...there])]}});
/** Images whose nuclei nobody shows: they were read while no page was open, or their candidates do not come back when the workspace is
 * opened. `looked`: those whose do, null while that is not known. `arrange`: the ones of an import of which nothing stands in the
 * experiment yet; what the researcher took out stays out. */
export function unattended(items: ReadonlyArray<Pick<ImportItem, "view" | "theirs">>, looked: ReadonlySet<string> | null, design: ExperimentDesign | null): {all: string[]; arrange: string[]} {
  const own = looked ? items.flatMap(({view, theirs}) => view && !theirs ? [view.fields.map(({field_id}) => field_id)] : []) : [], left = own.map(ids => ids.filter(id => !looked!.has(id)));
  return {all: left.flat(), arrange: left.filter((_, at) => !own[at].some(id => design?.fields?.[id])).flat()};
}
/** The new images that their names place. One that was read in another way is where the one before it was, also when the researcher had taken that
 * one out; but it goes on waiting where that one waited (`added`: those that no design has taken yet). */
export const byNames = (fresh: readonly string[], brought: ImportView["fields"], added: ReadonlySet<string>): string[] => fresh.filter(id => {
  const before = brought.find(one => one.field_id === id)?.replaces ?? [];
  return !before.length || before.some(own => added.has(own));
});
/** The image to show when `fresh` ones came: one that was there before, so that what is on the screen stays, else the first of those that came. The list of
 * the images can be newer than what is known of the import: another one of the same import, of which nothing was told yet, was not there before.
 * `known`: those that were told of. */
export function firstShown(shown: ReadonlyArray<{id: string; read?: {how: {import_id: string}}}>, fresh: readonly string[], known: ReadonlySet<string>): string {
  const own = new Set(fresh), theirs = new Set(shown.flatMap(({id, read}) => own.has(id) && read ? [read.how.import_id] : []));
  return (shown.find(({id, read}) => !own.has(id) && (known.has(id) || !read || !theirs.has(read.how.import_id))) ?? shown.find(({id}) => own.has(id)))?.id ?? fresh[0];
}
export const withPlaced = (places: Places, done: readonly ToPlace[]): Places => ({...places, ...Object.fromEntries(done.flatMap(({id, fields}) =>
  places[id] ? [[id, {...places[id], placed: [...places[id].placed, ...fields]}]] : []))});
