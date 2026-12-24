/** The background each field's corrected values were measured from, by group. The values are the saved ones: nothing is
 * calculated here beyond the lowest and highest of them, so a difference in background between groups is in view beside a
 * comparison of corrected values (requirements I06). */
interface Background {background_source?:string;background_median?:number|null}
export interface BackgroundSource {field_id:string;metadata?:{condition?:string|null};channel_provenance?:Array<{channel?:{channel_id:string};background?:Background|null}>}
interface FieldRow {field_id?:unknown;status?:unknown;in_scope?:unknown;explicitly_excluded?:unknown;excluded?:unknown;missing_metric_selected?:unknown;missing_observations?:unknown}
interface MeasuredAxis {metric?:string;channel?:{channel_id:string}|null;source_fields?:BackgroundSource[];source_field_ledger?:FieldRow[]}
/** A distribution names its stain in its request only, and the fields without values in its field summary. */
export interface BackgroundResult extends MeasuredAxis {spec?:{selection?:{channel_id?:string|null}};field_summary?:FieldRow[];x_source?:MeasuredAxis;y_source?:MeasuredAxis}
export interface GroupBackground {group:string|null;fields:number;low:number|null;high:number|null;missing:number;values:Array<{field:string;value:number|null}>}
export interface AutomaticBackgrounds {metric:string;raw:string;channel:string;groups:GroupBackground[]}

/** A field whose values are not in the result: outside the compared groups, excluded whole, or a negative control. */
const unused=(row:FieldRow)=>row.in_scope===false||row.explicitly_excluded===true||typeof row.status==="string"&&row.status.endsWith("_negative_control");

/** A field that gave no value. When its selected regions had none because the background could not be estimated, it stays
 * in the list as missing; when every region was excluded, or none was found, its background is no part of the result. */
const empty=(row:FieldRow)=>typeof row.status==="string"&&row.status.startsWith("no_");
const missed=(row:FieldRow)=>Number(row.missing_metric_selected??row.missing_observations??0)>0;

/** Null unless the shown values are corrected with the automatic, unconfirmed estimate (raw values and a background the
 * researcher outlined need no such line). */
export function automaticBackgrounds(result:BackgroundResult):AutomaticBackgrounds|null{
  const axis=[result,result.y_source,result.x_source].find(value=>value?.metric?.endsWith("_corrected")&&value.source_fields?.length);
  const channel=axis?.channel?.channel_id??result.spec?.selection?.channel_id;
  if(!axis||!channel)return null;
  const rows=axis.source_field_ledger??result.source_field_ledger??result.field_summary??[];
  const skipped=new Set(rows.filter(unused).map(row=>row.field_id)),without=new Set(rows.filter(row=>empty(row)&&!missed(row)).map(row=>row.field_id));
  const metric=axis.metric!,groups=new Map<string|null,GroupBackground>();
  for(const source of axis.source_fields!){
    if(skipped.has(source.field_id)||without.has(source.field_id))continue;
    const background=source.channel_provenance?.find(item=>item.channel?.channel_id===channel)?.background;
    if(background?.background_source!=="automatic_candidate")continue;
    const name=source.metadata?.condition?.trim()||null,value=background.background_median??null;
    const group=groups.get(name)??{group:name,fields:0,low:null,high:null,missing:0,values:[]};
    groups.set(name,group);group.fields+=1;group.values.push({field:source.field_id,value});
    if(value===null)group.missing+=1;
    else{group.low=group.low===null?value:Math.min(group.low,value);group.high=group.high===null?value:Math.max(group.high,value);}
  }
  // The highest first: those are the fields to look at. A field without an estimate comes last.
  for(const group of groups.values())group.values.sort((a,b)=>(b.value??-Infinity)-(a.value??-Infinity));
  return groups.size?{metric,raw:metric.slice(0,-"_corrected".length),channel,groups:[...groups.values()]}:null;
}
