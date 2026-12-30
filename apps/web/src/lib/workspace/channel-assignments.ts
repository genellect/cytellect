import type {ChannelAssignment, ChannelAssignments, Decided} from "./api-adapter";

/** A new field never inherits a different acquisition configuration's mapping. */
export function effectiveChannelAssignments(saved:ChannelAssignments,fieldId:string):ChannelAssignment[]{
  const group=saved.groups?.find(value=>value.field_ids.includes(fieldId));
  if(group)return group.assignments;
  if(saved.global_field_ids&&!saved.global_field_ids.includes(fieldId))return [];
  return saved.assignments;
}
/** How the roles of a field were found, when no person chose them. */
export const decidedBy=(saved:ChannelAssignments,fieldId:string):Decided|undefined=>saved.groups?.find(value=>value.field_ids.includes(fieldId))?.decided??undefined;
/** Who stands behind the roles of a field, for everything that reads them (stands_behind of the service): a person who chose them, the names in
 * its own file, or nobody: then they are a guess. Roles taken from an image before it have behind them what that one has. Null: it has none. */
export type Stands="person"|"name"|"guess";
export const standsBehind=({channels,decided,nuclearChannelId}:{channels:ReadonlyArray<{role:string|null}>;decided?:Decided;nuclearChannelId?:string}):Stands|null=>
  !channels.some(({role})=>role)&&!nuclearChannelId?null:decided==="image"?"guess":decided==="name"||decided==="as_name"?"name":"person";
