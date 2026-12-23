/** The background each field's corrected values were measured from, by group. The values are the saved ones: nothing is
 * calculated here beyond the lowest and highest of them, so a difference in background between groups is in view beside a
 * comparison of corrected values (plan §13.12). */
interface Background {background_source?:string;background_median?:number|null}
export interface BackgroundSource {field_id:string;metadata?:{condition?:string|null};channel_provenance?:Array<{channel?:{channel_id:string};background?:Background|null}>}
interface MeasuredAxis {metric?:string;channel?:{channel_id:string}|null;source_fields?:BackgroundSource[]}
export interface BackgroundResult extends MeasuredAxis {x_source?:MeasuredAxis;y_source?:MeasuredAxis}
export interface GroupBackground {group:string|null;fields:number;low:number|null;high:number|null;missing:number;values:Array<{field:string;value:number|null}>}
export interface AutomaticBackgrounds {metric:string;raw:string;channel:string;groups:GroupBackground[]}

/** Null unless the shown values are corrected with the automatic, unconfirmed estimate (raw values and a background the
 * researcher outlined need no such line). */
export function automaticBackgrounds(result:BackgroundResult):AutomaticBackgrounds|null{
  const axis=[result,result.y_source,result.x_source].find(value=>value?.metric?.endsWith("_corrected")&&value.channel&&value.source_fields?.length);
  if(!axis)return null;
  const metric=axis.metric!,channel=axis.channel!.channel_id,groups=new Map<string|null,GroupBackground>();
  for(const source of axis.source_fields!){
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
