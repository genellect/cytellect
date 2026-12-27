import type {ChannelAssignment, ChannelAssignments} from "./api-adapter";

/** A new field never inherits a different acquisition configuration's mapping. */
export function effectiveChannelAssignments(saved:ChannelAssignments,fieldId:string):ChannelAssignment[]{
  const group=saved.groups?.find(value=>value.field_ids.includes(fieldId));
  if(group)return group.assignments;
  if(saved.global_field_ids&&!saved.global_field_ids.includes(fieldId))return [];
  return saved.assignments;
}
