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
  // (Several analyses can be open in one page, each with what it knew when it was opened.)
  const kept = Object.entries({...savedPlaces(), ...places}).slice(-MOST);
  try {if (kept.length) sessionStorage.setItem(KEY, JSON.stringify(Object.fromEntries(kept)));} catch {/* The images are placed by hand. */}
}
/** The images that came for a cell and are not in the experiment yet. `shown`: the images of the workspace; `stood`: those that this page
 * has seen in the experiment: they were put there already, whoever has noted it. */
export function toPlace(places: Places, views: readonly ImportView[], design: ExperimentDesign | null, shown: ReadonlySet<string>, stood: ReadonlySet<string> = new Set()): ToPlace[] {
  return views.flatMap(({client_import_id: id, fields}) => {
    const place = places[id];
    if (!place || !design?.groups.some(group => group.id === place.target.group_id) || !design.runs?.some(run => run.id === place.target.run_id)) return [];
    // An image that was read again is where the one before it was.
    const next = fields.filter(({field_id, replaces}) => shown.has(field_id) && !design.fields?.[field_id] && ![field_id, ...replaces ?? []].some(own => place.placed.includes(own) || stood.has(own)));
    return next.length ? [{id, target: place.target, fields: next.map(({field_id}) => field_id)}] : [];
  });
}
/** Notes the images that stand in the experiment as put there. The page that put them there may have been closed before it heard that they were
 * saved; taken out later, they would come back. */
export function noted(places: Places, views: readonly ImportView[], stood: ReadonlySet<string>): Places {
  const more = views.flatMap(({client_import_id: id, fields}) => {
    const ids = places[id] ? fields.map(({field_id}) => field_id).filter(own => stood.has(own) && !places[id].placed.includes(own)) : [];
    return ids.length ? [{id, target: places[id].target, fields: ids}] : [];
  });
  return more.length ? withPlaced(places, more) : places;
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
export const withPlaced = (places: Places, done: readonly ToPlace[]): Places => ({...places, ...Object.fromEntries(done.flatMap(({id, fields}) =>
  places[id] ? [[id, {...places[id], placed: [...places[id].placed, ...fields]}]] : []))});
