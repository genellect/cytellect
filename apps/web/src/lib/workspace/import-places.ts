/**
 * The cell of the experiment (a group and a run) that images were added to. They come one by one, also after the page was read
 * again, so this tab keeps the cell of their import. An image is put there once: one that the researcher takes out stays out.
 */
import type {IntakeTarget} from "./api-adapter";
import type {ExperimentDesign} from "./experiment-design";
import type {ImportView} from "./imports";

/** By import: its cell, and its images that were put there. */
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
  return views.flatMap(({id, fields}) => {
    const place = places[id];
    if (!place || !design?.groups.some(group => group.id === place.target.group_id) || !design.runs?.some(run => run.id === place.target.run_id)) return [];
    // An image that was read again is where the one before it was.
    const next = fields.filter(({field_id, replaces}) => shown.has(field_id) && !design.fields?.[field_id] && ![field_id, ...replaces ?? []].some(own => place.placed.includes(own)));
    return next.length ? [{id, target: place.target, fields: next.map(({field_id}) => field_id)}] : [];
  });
}
export const withPlaced = (places: Places, done: readonly ToPlace[]): Places => ({...places, ...Object.fromEntries(done.flatMap(({id, fields}) =>
  places[id] ? [[id, {...places[id], placed: [...places[id].placed, ...fields]}]] : []))});
