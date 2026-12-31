import type {NucleusTableData} from "@/lib/workspace/api-adapter";
import type {RequestedMetric} from "@/lib/workspace/requested-metric";

/** A field's channel as the workspace shows it: the stain name when known, else the channel ID. */
export interface NucleusTableChannel {id:string;label?:string;stain?:string|null}
interface Column {key:string;label:string;title?:string;requested?:boolean}
interface Cell {text:string;title?:string}
type Row = NucleusTableData["rows"][number];
type Values = Row["channels"][number];

const reasons:Record<string,string>={
  no_candidate:"核小体の候補なし",indeterminate:"核小体を判定不能",review_required:"候補の確認待ち",
  processing_failed:"処理に失敗",no_adopted_nucleolus:"採用した核小体なし",nucleus_excluded:"除外した核",
  unclassified:"核小体は未分類",legacy_candidate:"旧版の候補（未確認）",none_after_edit:"修正後に核小体なし",not_measured_recipe:"この条件では核小体は測定対象外",
  nucleolar_state_unknown:"検出の記録なし",nucleolar_field_excluded:"核小体の解析で視野を除外",nucleolar_revision_not_adopted:"核小体は未採用",
  nucleolar_revision_not_selected:"核小体は未解析",nucleolar_revision_unavailable:"この視野の核小体を読み込めない",degenerate_objects:"1 画素の核小体のみで形状を測定できない",nucleoli_below_minimum_area:"核小体がすべて 64 px 未満で、円形度を測れない",
  calibration_unknown:"画素の大きさの記録なし",calibration_mismatch:"核と核小体で画素寸法が異なる",not_requested:"輝度は未測定",
  background_not_established:"背景が未確定",acquisition_limit_unknown:"検出器の飽和値が未確認",
  automatic_background_insufficient_tiles:"背景の候補が不足",automatic_background_insufficient_coverage:"背景の候補が画像の一部に偏る",
};
export const reasonText=(reason:string|null|undefined)=>reason?reasons[reason]??reason:"";
const missing=(reason?:string|null):Cell=>({text:"—",title:reasonText(reason)||"値なし"});
/** One format for each number of decimals: making it is what takes the time in a table of hundreds of nuclei. */
const formats=new Map<number,Intl.NumberFormat>();
function decimals(value:number,digits:number){
  let format=formats.get(digits);if(!format)formats.set(digits,format=new Intl.NumberFormat("ja-JP",{maximumFractionDigits:digits,minimumFractionDigits:digits}));
  return format.format(value);
}
const number=(value:number|null|undefined,digits:number,reason?:string|null):Cell=>
  value===null||value===undefined?missing(reason):{text:decimals(value,digits)};
const percent=(value:number|null|undefined,reason?:string|null):Cell=>
  value===null||value===undefined?missing(reason):{text:`${decimals(value*100,1)}%`};

/** Everything the served table depends on: the field, both revisions, the field's exclusion on the
 * workspace's selection screen and whether the revisions are adopted. Excluding or restoring a field, or adopting
 * candidates, changes no revision but changes the table (unadopted nucleoli are named as candidates in it), so a table loaded
 * under another key is never shown and the screen states what the saved CSV states. */
export const nucleusTableKey=(field:string,nuclearRevision?:string,nucleolarRevision?:string,exclusion?:string|null,adoption?:string)=>
  JSON.stringify([field,nuclearRevision??"",nucleolarRevision??"",exclusion||null,adoption??""]);

/** A saved channel-gate decision shown in the table (MV-07): each nucleus's state, its judged value and the
 * threshold of its acquisition date, as the API saved them. */
export interface NucleusTableGate {stain:string;nuclei:Record<number,{status:string;value:number|null;threshold:number|null;reason?:string}>}
const gateLabels:Record<string,string>={positive:"陽性",negative:"陰性",unclassified:"未判定",excluded:"除外",control:"対照"};

/** The column of the nucleus table that shows a requested measure (#317 B6), or null when the table has none for it:
 * the nucleus area in the table's unit, a stain's mean (or the nuclear stain's integrated signal) in the nuclei, and
 * the nucleolar summaries of each nucleus. */
export function requestedColumn(table:NucleusTableData,request:RequestedMetric|null|undefined):string|null{
  if(!request)return null;
  const calibrated=table.calibration!==null,nucleoli=table.nucleolar_source!==null,{metric,region_set_id:region,channel_id:channel}=request;
  const summaries:Record<string,string>={nucleolar_count:"count",nucleolar_area_fraction:"fraction",largest_nucleolus_fraction:"largest",nucleolar_eccentricity:"eccentricity",
    [calibrated?"nucleolar_area_um2":"nucleolar_area_px"]:"union",...(circularityIn(table)?{nucleolar_circularity:"circularity"}:{})};
  if(summaries[metric])return nucleoli&&region==="nucleoplasm"?summaries[metric]:null;
  if(region!=="nuclei")return null;
  if(metric===(calibrated?"area_um2":"area_px"))return "area";
  const role=table.rows[0]?.channels.find(item=>item.channel_id===channel)?.role;
  if(!channel||!role)return null;
  const kind=role==="nuclear_stain"?"integrated":"mean";
  return metric===kind?`${channel}:${kind}`:metric===`${kind}_corrected`?`${channel}:${kind}:corrected`:null;
}
/** A column's value of one row as a number (null where the cell shows a reason), for placing it on a scale. */
function columnValue(row:Row,key:string,calibrated:boolean):number|null{
  const m=row.nucleoli,measured=m.status==="measured";
  switch(key){
    case "area":return calibrated?row.nucleus_area_um2:row.nucleus_area_px;
    case "count":return measured?m.count:null;
    case "union":return measured?(calibrated?m.union_area_um2:m.union_area_px):null;
    case "fraction":return measured?m.area_fraction:null;
    case "largest":return measured?m.largest_object_fraction:null;
    case "eccentricity":return measured?m.eccentricity:null;
    case "circularity":return measured?m.circularity??null:null;
  }
  const [channel,kind,corrected]=key.split(":"),values=row.channels.find(item=>item.channel_id===channel);
  if(!values)return null;
  return kind==="integrated"?(corrected?values.integrated_corrected:values.integrated):(corrected?values.mean_corrected:values.mean);
}

/** Columns, rows and the nucleus ledger of a nucleus table, in the order the API returned them. A requested measure's
 * column (#317 B6) comes first after the nucleus, and each row carries its value and text. */
/** `candidates`: the requested measure of each nucleus from a candidate run's per-nucleus summary (#317 B6). The table
 * holds the values of candidate nucleoli too (1.1.0); where it has none, the requested column shows these, named as
 * candidates in the cell's title, instead of 「—」. */
export function nucleusTableView(table:NucleusTableData,channels:NucleusTableChannel[],gate?:NucleusTableGate,request?:RequestedMetric|null,
  candidates?:ReadonlyMap<number,{value:number|null;text:string}>){
  const name=(id:string)=>{const channel=channels.find(value=>value.id===id);return channel?.stain||channel?.label||id;};
  const calibrated=table.calibration!==null;
  const order=table.rows[0]?.channels.map(item=>({id:item.channel_id,role:item.role}))??[];
  const corrected=new Set(order.filter(({id})=>table.rows.some(row=>row.channels.some(item=>item.channel_id===id&&(item.mean_corrected!==null||item.integrated_corrected!==null)))).map(({id})=>id));
  const nucleoli=table.nucleolar_source!==null;
  const columns:Column[]=[{key:"id",label:"核"}];
  if(gate)columns.push({key:"gate",label:"判定",title:`${gate.stain}による陽性・陰性の判定（保存済み）`},
    {key:"gate:value",label:`${gate.stain} 判定値`,title:"判定に使った核内の平均輝度"},{key:"gate:threshold",label:"しきい値",title:"その撮影日のしきい値"});
  columns.push({key:"area",label:calibrated?"核面積 / µm²":"核面積 / px²"});
  const cells:Array<{id:string;cell:(values:Values)=>Cell}>=[];
  for(const {id,role} of order){
    // The nuclear stain's integrated signal is a relative DNA signal; other stains are read as means.
    const [key,label,title]=role==="nuclear_stain"?["integrated","積算",`${name(id)}（核の染色）の積算輝度。染色・撮影条件が同じ視野の間で比べる相対的な DNA 信号`]:["mean","平均",`${name(id)}の核内の平均輝度`];
    columns.push({key:`${id}:${key}`,label:`${name(id)} ${label}`,title});
    cells.push({id,cell:values=>number(key==="integrated"?values.integrated:values.mean,key==="integrated"?0:1,values.intensity_missing_reason)});
    if(corrected.has(id)){
      columns.push({key:`${id}:${key}:corrected`,label:`${name(id)} ${label}（背景補正）`,title:`${title}から背景を引いた値`});
      cells.push({id,cell:values=>number(key==="integrated"?values.integrated_corrected:values.mean_corrected,key==="integrated"?0:1,values.correction_missing_reason??values.intensity_missing_reason)});
    }
  }
  if(nucleoli)columns.push({key:"count",label:"核小体数"},
    {key:"union",label:calibrated?"核小体の面積 / µm²":"核小体の面積 / px²",title:"その核の確定した核小体の合計面積"},
    {key:"fraction",label:"核小体の面積 / 核",title:"核小体の合計面積を核の面積で割った値"},
    {key:"largest",label:"最大の核小体 / 核小体全体",title:"最も大きい核小体の面積を、その核の核小体の合計面積で割った値"},
    {key:"eccentricity",label:"核小体の離心率",title:"核小体ごとの離心率を面積で重み付けした平均。0 が円、1 に近いほど細長い"});
  // Nucleolar circularity (2026-12-21) is in the tables computed since; a table saved before it has no such column.
  const roundness=nucleoli&&circularityIn(table);
  if(roundness)columns.push({key:"circularity",label:"核小体の円形度",title:"64 px 以上の核小体の円形度（面積と輪郭の長さで決める丸さ）を面積で重み付けした平均。1 が円、小さいほど細長いか輪郭が複雑"});
  columns.push({key:"state",label:"状態"});
  // Said once for the table, not on every row (#347): when every nucleus shows candidate nucleoli the ledger above the rows
  // says 「採用前の候補」, and each value's title too. A nucleus without values always keeps its reason.
  const allCandidates=nucleoliAreCandidates(table)&&table.rows.every(row=>!row.excluded&&row.nucleoli.status==="measured");
  const rows=table.rows.map(row=>{
    const byChannel=new Map(row.channels.map(item=>[item.channel_id,item]));
    const area=calibrated?number(row.nucleus_area_um2,1,row.area_missing_reason):number(row.nucleus_area_px,0);
    const signal=cells.map(({id,cell})=>cell(byChannel.get(id)!));
    const m=row.nucleoli,reason=m.status==="measured"?null:m.reason;
    // Values of nucleoli not adopted yet are shown and named as candidates; statistics never use them.
    const candidate=nucleoliAreCandidates(table)&&m.status==="measured";
    // Confirmed nucleoli without µm² (the two revisions record different pixel sizes) say so.
    const union=calibrated?number(m.union_area_um2,2,reason??m.union_area_um2_missing_reason):number(m.union_area_px,0,reason);
    const nucleolar=nucleoli?[m.count===null?missing(reason):{text:String(m.count)},union,percent(m.area_fraction,reason),percent(m.largest_object_fraction,reason),
      number(m.eccentricity,3,m.status==="measured"?m.eccentricity_missing_reason:reason),
      ...(roundness?[number(m.circularity??null,3,m.status==="measured"?m.circularity_missing_reason??null:reason)]:[])].map(cell=>candidate&&!cell.title?{...cell,title:CANDIDATE_VALUE}:cell):[];
    // The edge first: a cut nucleus is the note a reader looks for (#347).
    const notes=[!row.excluded&&row.touches_border?"画像の端に接する":"",row.excluded?`${row.exclusion_scope==="field"?"視野を除外":"除外"}${row.exclusion_reason?`：${row.exclusion_reason}`:""}`:m.status==="missing"?reasonText(m.reason):candidate&&!allCandidates?reasonText("nucleolar_revision_not_adopted"):"",
      m.excluded_objects?`除外した核小体 ${m.excluded_objects}`:""];
    const state=notes.filter(Boolean).join("・");
    const decision=gate?.nuclei[row.nucleus_id];
    const judged:Cell[]=!gate?[]:decision?[{text:gateLabels[decision.status]??decision.status,title:decision.reason||undefined},number(decision.value,1),number(decision.threshold,1)]
      :[missing("判定の記録にない核"),missing(),missing()];
    return {id:row.nucleus_id,excluded:row.excluded,status:decision?.status,cells:[...judged,area,...signal,...nucleolar,{text:state}],
      requested:undefined as {value:number|null;text:string}|undefined};
  });
  const key=requestedColumn(table,request),position=key?columns.findIndex(column=>column.key===key):-1;
  if(key&&position>0){
    columns.splice(1,0,{...columns.splice(position,1)[0],requested:true});
    table.rows.forEach((source,index)=>{const row=rows[index],removed=row.cells.splice(position-1,1)[0],candidate=candidates?.get(row.id);
      const cell=candidate&&candidate.value!==null&&columnValue(source,key,calibrated)===null?{text:candidate.text,title:CANDIDATE_VALUE}:removed;
      row.cells.unshift(cell);
      row.requested={value:candidate&&cell!==removed?candidate.value:columnValue(source,key,calibrated),text:cell.text};});
  }
  // A nucleolar measure was asked for (#347): its table reads the nucleoli through, then what the nucleus says (its state,
  // area and stains), so none of the nucleoli's values stand behind the stains'. No column is left out.
  if(key&&position>0&&NUCLEOLAR.includes(key)){
    const rank=(column:Column)=>column.requested?0:column.key.startsWith("gate")?1:NUCLEOLAR.includes(column.key)?2:column.key==="state"?3:column.key==="area"?4:5;
    const order=columns.slice(1).map((column,index)=>({index,rank:rank(column)})).sort((a,b)=>a.rank-b.rank||a.index-b.index).map(({index})=>index);
    const [id,...rest]=columns;columns.splice(0,columns.length,id,...order.map(index=>rest[index]));
    for(const row of rows)row.cells=order.map(index=>row.cells[index]);
  }
  return {columns,rows,ledger:ledger(table,nucleoli,order.map(({id})=>({id,name:name(id)}))),requested:key&&position>0?columns[1]:null,
    /** A nucleolar measure was asked for: every nucleolar value stands before the state. */nucleolarFirst:!!key&&position>0&&NUCLEOLAR.includes(key)};
}

/** The nucleolar summaries of a nucleus, as the table's columns. */
const NUCLEOLAR=["count","union","fraction","largest","eccentricity","circularity"];

/** A column's name in at most two parts that each stay whole, so a header takes two lines where the columns do not fit (#347):
 * before its unit or denominator, its bracket, or the statistic. */
export function headerParts(label:string):string[]{
  const at=label.indexOf(" / ")>0?label.indexOf(" / ")+1:label.indexOf("（")>0?label.indexOf("（"):label.lastIndexOf(" ")>0?label.lastIndexOf(" ")+1:label.length>5&&label.indexOf("の")>0?label.indexOf("の")+1:0;
  return at?[label.slice(0,at),label.slice(at)]:[label];
}

/** Every nucleus is accounted for: resolved, missing by reason, excluded; saturated pixels by stain. */
function ledger(table:NucleusTableData,nucleoli:boolean,channels:Array<{id:string;name:string}>){
  const rows=table.rows,excluded=rows.filter(row=>row.excluded).length;
  const parts=[`核 ${rows.length} 個${table.nuclear_adopted?"":"（採用前の候補）"}`];
  if(excluded)parts.push(`除外 ${excluded}`);
  if(nucleoli){
    const kept=rows.filter(row=>!row.excluded),candidates=nucleoliAreCandidates(table),valued=kept.filter(row=>row.nucleoli.status==="measured").length;
    const measured=candidates?0:valued;
    const counts=new Map<string,number>();
    // Nucleoli not adopted yet are candidates, not missing observations: counted apart, so a table of candidates does
    // not read 「確定 0 · 欠測 n」 while their values are shown (#326 U18).
    // A table of 1.0.0 (the public demo's recording) has no values for them, only the reason.
    const pending=(candidates?valued:0)+kept.filter(row=>row.nucleoli.status==="missing"&&row.nucleoli.reason==="nucleolar_revision_not_adopted").length;
    for(const row of kept)if(row.nucleoli.status==="missing"&&row.nucleoli.reason!=="nucleolar_revision_not_adopted")counts.set(reasonText(row.nucleoli.reason),(counts.get(reasonText(row.nucleoli.reason))??0)+1);
    if(!candidates&&(measured||!pending))parts.push(`核小体を確定 ${measured}`);
    if(pending||candidates)parts.push(`核小体は採用前の候補 ${pending}`);
    if(counts.size)parts.push(`欠測 ${[...counts.values()].reduce((a,b)=>a+b,0)}（${[...counts].map(([text,n])=>`${text} ${n}`).join("、")}）`);
    const sizes=sizeBreakdown(table);
    if(sizes)parts.push(sizes);
  }else{
    // Analysed nucleoli that could not be read for this field are named; they are not "not analysed yet".
    const unavailable=rows.some(row=>row.nucleoli.reason==="nucleolar_revision_unavailable");
    parts.push(unavailable?reasonText("nucleolar_revision_unavailable"):"核小体：未解析");
  }
  for(const {id,name} of channels){
    // Pixels at the detector's saturation value or, when that value is unknown, at the file's maximum.
    const items=rows.flatMap(row=>row.channels.filter(value=>value.channel_id===id));
    const saturated=items.filter(item=>(item.acquisition_saturation_fraction??0)>0||(item.storage_limit_fraction??0)>0).length;
    const unknown=items.filter(item=>item.acquisition_saturation_fraction==null&&item.storage_limit_fraction==null).length;
    if(saturated)parts.push(`${name}の飽和した画素を含む核 ${saturated}${unknown?`（と不明 ${unknown}）`:""}`);
  }
  // Corrected values from an unconfirmed automatic background are named as such (the CSV keeps the source).
  const automatic=(table.backgrounds??[]).filter(value=>value.source==="automatic_candidate").map(value=>channels.find(item=>item.id===value.channel_id)?.name??value.channel_id);
  if(automatic.length)parts.push(`${automatic.join("、")}の補正値は自動推定の背景（未確認）`);
  return parts.join(" · ");
}

/** The confirmed nucleoli by size, as the API counted them (owner decisions 20, 22, 2026-11-21): small ones stay
 * in every value, so their number is shown. Tables saved before the breakdown existed show nothing here. */
export function sizeBreakdown(table:NucleusTableData){
  const sizes=table.nucleolar_sizes;
  if(!sizes)return "";
  const limit=sizes.small_limit.toLocaleString("ja-JP");
  return sizes.unit==="um2"?`核小体の大きさ：${limit} µm² 未満 ${sizes.small}、${limit} µm² 以上 ${sizes.other}`
    :`核小体の大きさ：${limit} px² 以下 ${sizes.small}、それより大きい ${sizes.other}`;
}

/** The nucleoli of the table are a run's candidates, not the field's adopted ones. */
const nucleoliAreCandidates=(table:NucleusTableData)=>table.nucleolar_source?.adopted===false;
const CANDIDATE_VALUE="採用前の候補の値（核小体を採用すると確定）";

/** Whether the table carries nucleolar circularity (computed since 2026-12-21; absent in tables saved before it). */
function circularityIn(table:NucleusTableData):boolean{return table.rows.some(row=>row.nucleoli.circularity!==undefined);}
