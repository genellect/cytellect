import {lightReads} from "./light-reads";
import {expect,type BrowserContext,type Page} from "@playwright/test";
import type {Live} from "../src/lib/flow/figure";
import {liveOf,positiveOf,type Cells} from "../src/lib/flow/live-fixture";
import type {Experiment} from "../src/lib/flow/experiment";
import {aiReadFixture} from "./ai-read-fixture";

/** Transport and screen only: the answers are records made up here and the pictures are plain areas. The calculation is
 * tested in tests/test_live_comparison.py, and the way from real images in docs/flow-yardsticks.md. */
export const NAMES=["Rep1","Rep2"].flatMap(run=>["DMSO","ActD_50nM","ActD_5nM"].flatMap(group=>["01","02"].map(image=>`${run}/${group}/${image}.ome.tif`)));
/** One grey area of 32 × 32 pixels. */
const PLAIN="iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAAAAABWESUoAAAAFklEQVR42mMoJwAYRhWMKhhVMFIVAAD9m9wQktROEwAAAABJRU5ErkJggg==";
interface Entry {id:string;field_id:string;revision_id:string;target_revisions:{nuclei:string};exclusion_reason:string|null;intake:Record<string,unknown>}

/** ``chosen``: the workspace starts empty, and the images come with an import. ``failing``: the nuclei of this image are not
 * found at the first try. ``names``: the images of a workspace that is there already. ``three``: as the calculation does it, the two
 * runs of these images give a p value only when it is asked for. ``nuclei``: so many in every image. ``day``: when a file was taken, as it records it. */
export async function service(context:BrowserContext,page:Page,chosen=false,failing="",names:readonly string[]=NAMES,three=false,{day=()=>null,nuclei=2}:{day?:(path:string)=>string|null;nuclei?:number}={}){
  const ids=chosen?[]:names.map((_,index)=>`f${index+1}`),readings=new Map<string,{path:string;more?:string[];planes:number;plane:number|null;replaces:string[];of:number}>(),writes:Array<{method:string;path:string;body:Record<string,unknown>}>=[],unexpected:string[]=[];
  // The files of the import do not say which colour shows the nuclei: the researcher is asked, and nothing is detected.
  const channels=chosen?[{channel_id:"c1",label:"C1",stain:null},{channel_id:"c2",label:"C2",stain:null}]:[{channel_id:"c1",label:"DAPI",stain:"DAPI"},{channel_id:"c2",label:"Cy3",stain:null}];
  const kept:unknown[]=[],titles:string[]=[];
  let released=false,started=!chosen,earlier="Rep of last week";const removed=new Set<string>();
  const imports:Array<{files:Array<{path:string;bytes:number}>;got:Set<number>;state:string;left:string[];client:string;gone?:boolean}>=[];
  let selection:{version:number;entries:Entry[]}={version:1,entries:ids.map((id,index)=>({id,field_id:id,...id===failing?{revision_id:null as unknown as string,target_revisions:{} as {nuclei:string}}:{revision_id:`r-${id}`,target_revisions:{nuclei:`r-${id}`}},exclusion_reason:null,intake:{names:[names[index]],state:"registered"}}))};
  let spec:{version:number;spec:{experiment?:Experiment}|null}={version:0,spec:null};
  // Another stain shows the nuclei: they are found in it image by image, when the test says so.
  let assigned:{version:number;assignments:Array<{channel_id:string;stain:string|null;role:string}>}|null=null;const nuclearNow=()=>assigned?.assignments.find(({role})=>role==="nuclear")?.channel_id??"c1";
  const recipe={id:"region-2d",version:"1.7.0",source:"stardist_nuclear",region_set_id:"nuclei",label:"核",defining_channel_id:"c1",nuclear_role_source:"recorded_stain"},revisions=ids.filter(id=>id!==failing).map(id=>`r-${id}`);
  let run:null|{id:string;state:string;spec_version:number;spec_current:boolean;created:number;steps:Array<Record<string,unknown>>}=null;
  // Corrections of outlines have the number that the screen gives them, and are used as soon as they are measured, unless something later is asked for.
  const corrections=new Map<string,string>(),wishes=new Map<string,{field:string;over:string[]}>(),fieldOf=(id:string)=>corrections.get(id)??id.split("-")[1];
  const place=(field:string,id:string,over:string[])=>{const now=selection.entries.find(({field_id})=>field_id===field)!.revision_id;if(now!==id&&over.includes(now))selection={version:selection.version+1,entries:selection.entries.map(entry=>entry.field_id===field?{...entry,revision_id:id,target_revisions:{nuclei:id}}:entry)};};
  const measured=()=>{if(held)return;for(const [id,{field,over}] of wishes){wishes.delete(id);if(!failed.has(id))place(field,id,over);}};
  const revision=(id:string)=>({id,state:"succeeded",created:1,config:{recipe:id.startsWith("n-")?{...recipe,defining_channel_id:"c2"}:recipe,field_ids:[fieldOf(id)],measurement:{version:"1.1.0",mode:"raw_intensity"},backgrounds:{}}});
  // What is left of the nuclei after a deletion; of outlines that were corrected otherwise, the second.
  const left=new Map<string,number[]>(),regions=(id:string)=>left.get(id)??(id.split("-").length>2&&!corrections.has(id)?[2]:Array.from({length:nuclei},(_,at)=>at+1));
  // Corrections of outlines: while they are held none is measured, and what the test refuses fails as the service fails it.
  let held=false,refused:(operation:string)=>boolean=()=>false;const failed=new Set<string>(),box=(at:number)=>at===1?[[3,3],[12,3],[12,12],[3,12]]:at===2?[[18,18],[28,18],[28,28],[18,28]]:[[14+(at-3)%3*6,2+Math.floor((at-3)/3)*6],[18+(at-3)%3*6,2+Math.floor((at-3)/3)*6],[18+(at-3)%3*6,6+Math.floor((at-3)/3)*6],[14+(at-3)%3*6,6+Math.floor((at-3)/3)*6]];
  const comparisons=(body:{experiment:Experiment;images:Array<{field_id:string}>;measures:Array<{p_from:2|3;selection:{positivity?:{channel_id:string;shift:number}}}>})=>{
    const cells:Cells={},{groups,units=[],fields={}}=body.experiment;
    for(const group of groups)for(const {field_id} of body.images){const place=fields[field_id],unit=units.find(({id})=>id===place?.unit_id);
      if(place?.group_id===group.id&&unit)((cells[group.label]??={})[unit.label]??={})[field_id]=[100*(groups.indexOf(group)+1),110*(groups.indexOf(group)+1)];}
    // Images without a run are not compared; where none has one, all are one run.
    const runless=body.images.map(({field_id})=>field_id).filter(id=>fields[id]?.group_id&&!fields[id].unit_id),single=!Object.values(fields).some(({unit_id})=>unit_id);
    if(single)for(const group of groups)for(const id of runless)if(fields[id].group_id===group.id)((cells[group.label]??={})["1"]??={})[id]=[100,110];
    const said=(single?[{code:"one_unit"}]:runless.length?[{code:"images_without_unit",fields:runless.length}]:[]) as Live["notes"];
    const control=groups.find(({id})=>id===body.experiment.control_group_id)?.label??null,chosen=body.experiment.contrasts?.map(pair=>pair.map(({group_id})=>groups.find(({id})=>id===group_id)!.label))??null,placed=Object.values(fields).some(({group_id})=>group_id);
    // While no image has a group, all are one, with the runs that are known.
    if(!placed)for(const {field_id} of body.images)((cells["All images"]??={})[units.find(({id})=>id===fields[field_id]?.unit_id)?.label??"1"]??={})[field_id]=[100,110];
    return {experiment_sha256:"5".repeat(64),units:units.map(({id,label})=>({unit_id:id,unit:label})),without_result:[],measured_otherwise:[],
      groups:placed?groups.filter(({label})=>cells[label]).map(({id,label})=>({condition:label,group_id:id,level_id:null})):[{condition:"All images",group_id:null,level_id:null}],comparisons:body.measures.map(({p_from,selection:{positivity}})=>{const without=three&&p_from===3,live=liveOf(cells,{matched:true,control:chosen?null:control,chosen,tested:!without,more:without?{p_value:{shown:false,reason:"units_needed",from_two:true},notes:[{code:"units_needed",needed:1,conditions:Object.keys(cells)}] as Live["notes"]}:{notes:said}});return positivity?positiveOf(live,positivity.channel_id,positivity.shift):live;})};};
  await lightReads(page);context.on("page",next=>{void lightReads(next);});
  await context.route("**/v1/**",async route=>{
    if(await aiReadFixture(route))return;
    const req=route.request(),url=new URL(req.url()),path=url.pathname,method=req.method();
    measured();
    const headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,PATCH,DELETE,OPTIONS"};
    const json=(body:unknown,status=200)=>route.fulfill({status,headers,contentType:"application/json",body:JSON.stringify(body)});
    if(method==="OPTIONS")return route.fulfill({status:204,headers});
    if(path.endsWith("/engine/warm"))return route.fulfill({status:204,headers});
    const body=method==="POST"||method==="PUT"||method==="PATCH"?req.postDataJSON()||{}:{};
    // An image that is still to come is refused, as the API does it.
    const unknown=(own?:Experiment)=>Object.keys(own?.fields??{}).some(id=>!ids.includes(id));
    if(path.endsWith("/live-comparison")){if(unknown(body.experiment))unexpected.push("an image that nobody knows");return json(comparisons(body));}
    if(method!=="GET")writes.push({method,path,body});
    if(path==="/v1/session")return json({authenticated:true,retention_hours:24,demo:false});
    if(path==="/v1/workspaces"){if(method==="POST"){started=true;titles.push(body.title);}const record={id:"w",title:titles.at(-1)??"Transport records",created:1,expires:9999999999,deleted:false};return json(method==="POST"?record:[...started&&!removed.has("w")?[record]:[],...removed.has("before")?[]:[{...record,id:"before",title:earlier,created:0}]]);}
    if(/^\/v1\/workspaces\/(w|before)$/.test(path)&&method==="DELETE"){removed.add(path.split("/").at(-1)!);return json({access_revoked:true,files:"cleanup_pending"});}
    if(/^\/v1\/workspaces\/(w|before)$/.test(path)&&method==="PATCH"){if(path.endsWith("/w"))titles.push(body.title);else earlier=body.title;return json({id:path.split("/").at(-1),title:body.title,created:1,expires:9999999999,deleted:false});}
    const view=(at:number)=>{const arriving=imports[at],own=ids.filter(id=>readings.get(id)?.of===at);return {id:`i${at+1}`,client_import_id:arriving.client,version:1,created:at+1,state:arriving.state,job_id:"import-job",piece_bytes:67108864,progress:{files:arriving.files.length,bytes:0,read:own.length,fields:own.length,now:null},
      fields:own.map(id=>({field_id:id,name:null,path:readings.get(id)!.path,form:"CZI, 2 colours, Z",replaces:readings.get(id)!.replaces})),problem:null,
      aside:arriving.state==="done"?[{id:"a1",path:"Rep1/label.jpg",picture:null,why:"overview",reason:"スライド全体やラベルの写真",count:1,of:null,used:false}]:[],
      without_picture:arriving.state==="done"?[{why:"companions_missing",reason:"「Image1.oif」の画像は、一緒に保存された「Image1.oif.files」に入っている",next:"「Image1.oif.files」を選んで足す。",files:["Rep1/Image1.oif"],numbers:[arriving.files.length],needs:["Image1.oif.files"],kept:false},{why:"not_an_image",reason:"画像ではないファイル",next:null,files:["notes.txt"],numbers:[],needs:[],kept:false}]:[]};};
    if(path.endsWith("/imports")){if(method==="GET")return json(imports.flatMap(({gone},at)=>gone?[]:[view(at)]));imports.push({files:body.files,got:new Set(),state:"receiving",left:[],client:body.client_import_id});return json(view(imports.length-1),202);}
    const number=Number(/\/imports\/i(\d+)/.exec(path)?.[1]??1)-1,arriving=imports[number];
    if(/\/imports\/i\d+$/.test(path)&&method==="DELETE"){arriving.gone=true;return json({deleted:true});}
    if(/\/imports\/i\d+\/files$/.test(path)&&method==="GET")return json(arriving.files.map((file,number)=>({...file,number,received:arriving.got.has(number)?file.bytes:0})));
    const sent=/\/imports\/i\d+\/files\/(\d+)$/.exec(path);
    if(sent){arriving.got.add(Number(sent[1]));return json({number:Number(sent[1]),received:arriving.files[Number(sent[1])].bytes,bytes:arriving.files[Number(sent[1])].bytes});}
    if(/\/imports\/i\d+\/start$/.test(path)){expect(arriving.got.size).toBe(arriving.files.length);arriving.state="queued";arriving.left=arriving.files.map(({path:own})=>own).filter(own=>own.endsWith(".czi")).sort();return json(view(number),202);}
    if(/\/imports\/i\d+$/.test(path)){
      if(arriving.state==="receiving")return json(view(number));
      if(arriving.state==="queued")arriving.state="reading";
      // The first images come at once, the others when the test lets them.
      for(const own of arriving.left.splice(0,ids.length&&!released?0:5)){const id=`f${ids.length+1}`;readings.set(id,{path:own,planes:14,plane:null,replaces:[],of:number});ids.push(id);}
      if(!arriving.left.length)arriving.state="done";
      const from=Number(url.searchParams.get("fields_from")??0),own=view(number);return json({...own,fields:own.fields.slice(from)});}
    // Files that become one image take the places of the images that they were.
    if(/\/imports\/i\d+\/arrangement$/.test(path)){
      const fields=(body.plan as {fields:Array<{files:Array<{path:string}>}>}).fields,paths=(id:string)=>[readings.get(id)!.path,...readings.get(id)!.more??[]],apart=ids.flatMap(id=>paths(id).length>1&&!fields.some(({files})=>files.length===paths(id).length&&files.every(file=>paths(id).includes(file.path)))?[id]:[]);
      for(const id of apart){const at=ids.indexOf(id);ids.splice(at,1,...paths(id).map((own,index)=>{const next=`${id}s${index}`;readings.set(next,{path:own,planes:14,plane:null,replaces:[id],of:number});return next;}));}
      for(const {files} of fields){const old=ids.filter(id=>paths(id).length===1&&files.some(file=>file.path===paths(id)[0]));if(old.length<2)continue;
        const next=`${old[0]}j`;readings.set(next,{path:files[0].path,more:files.slice(1).map(file=>file.path),planes:14,plane:null,replaces:old,of:number});ids.splice(ids.indexOf(old[0]),1,next);for(const id of old.slice(1))ids.splice(ids.indexOf(id),1);}
      return json(view(number),202);}
    if(path.endsWith("/workspaces/w/reading")){
      const plane=(body.reading as {heights:{first:number}|null}|null)?.heights?.first??null;
      for(const [index,id] of [...ids].entries()){const next=`${id}b`;readings.set(next,{...readings.get(id)!,plane,replaces:[...readings.get(id)!.replaces,id]});ids[index]=next;}
      return json([view(number)]);}
    if(path==="/v1/workspaces/w")return json({id:"w",title:titles.at(-1)??"Transport records",active_revision:selection.entries[0]?.revision_id??null});
    // The last images take a while to load after the reading has ended.
    if(path.endsWith("/region-fields")&&imports.at(-1)?.state==="done")await new Promise(resolve=>setTimeout(resolve,900));
    if(path.endsWith("/region-fields"))return json(ids.map((id,index)=>{const read=readings.get(id),heights=read&&{count:read.planes,mode:read.plane===null?"projection":"plane",first:read.plane??0,last:read.plane??read.planes-1};
      return {id,workspace_id:"w",display_name:(read?.path??names[index]).split("/").at(-1)!.replace(/\..*/,""),metadata:{},reading_lines:read?[read.plane===null?`Z ${read.planes} 枚：明るさは合計、輪郭は最大値`:`Z ${read.planes} 枚のうち、${read.plane+1} 枚目`]:[],axis_note:read?read.plane===null?`Z ${read.planes} 枚の合計`:`Z の ${read.plane+1} 枚目`:null,
        image_info:{shape:[32,32],channels,acquisition:{acquired_on:day(read?.path??names[index])},reading:read?{version:"field-reading/1.0.0",import_id:`i${read.of+1}`,sources:[read.path,...read.more??[]].map(own=>({path:own,sha256:"0".repeat(64),bytes:5})),format:"CZI",reader:"czifile",number:0,of:1,form:"CZI, 2 colours, Z",colours:[],axis:"recorded",heights}:null}};}));
    if(path.endsWith("/colours"))return json(channels.map(({channel_id,label,stain})=>({channel_id,label,stain,nuclear:(!chosen||!!assigned)&&channel_id===nuclearNow(),ids:Object.fromEntries(ids.map(id=>[id,channel_id]))})));
    if(path.endsWith("/channel-assignments")&&method==="PUT")assigned={version:body.version+1,assignments:body.assignments};
    if(path.endsWith("/channel-assignments")&&assigned)return json({...assigned,global_field_ids:ids,groups:[]});
    if(path.endsWith("/channel-assignments"))return json(chosen?{version:0,assignments:[],global_field_ids:[],groups:[]}:{version:1,assignments:[{channel_id:"c1",stain:"DAPI",role:"nuclear"},{channel_id:"c2",stain:null,role:"measure"}],global_field_ids:names.flatMap((_,index)=>[`f${index+1}`,`f${index+1}b`]),groups:[]});
    if(path.endsWith("/analysis-spec")){if(method==="PUT"){if(body.version!==spec.version)return json({detail:"analysis_spec_changed"},409);if(unknown(body.spec.experiment))return json({detail:"analysis_spec_unknown_field"},422);spec={version:spec.version+1,spec:body.spec};}return json(spec);}
    if(path.endsWith("/selection")){if(method==="POST"){if(body.version!==selection.version)return json({detail:"workspace_selection_changed"},409);
      selection={version:selection.version+1,entries:body.entries.map((entry:Entry)=>({...entry,target_revisions:entry.revision_id?{nuclei:entry.revision_id}:{},intake:selection.entries.find(({id})=>id===entry.id)?.intake??null}))};}return json(selection);}
    if(path.endsWith("/revisions"))return json(revisions.map(revision));
    if(path.endsWith("/runs")&&method==="POST"){
      if(nuclearNow()==="c2"){run={id:"run3",state:"running",spec_version:spec.version,spec_current:true,created:3,steps:body.field_ids.map((id:string)=>({field_id:id,target:"nuclei",purpose:"preview",background_pending:false,state:"queued",revision_id:null,job_id:"j",recipe:{...recipe,defining_channel_id:"c2"},error:null}))};return json(run,202);}
      const again=!!run,id=body.field_ids[0];if(again)revisions.push(`r-${id}`);
      run={id:`run${again?2:1}`,state:again?"succeeded":"failed",spec_version:spec.version,spec_current:true,created:again?2:1,steps:[{field_id:id,target:"nuclei",purpose:"preview",background_pending:false,state:again?"succeeded":"failed",revision_id:again?`r-${id}`:null,job_id:"j",recipe,error:again?null:"worker_timeout"}]};
      return json(run,202);}
    if(path.endsWith("/accept")){run!.state="adopted";selection={version:selection.version+1,entries:selection.entries.map(entry=>{const own=run!.steps.find(step=>step.field_id===entry.field_id)?.revision_id as string|undefined;return own?{...entry,revision_id:own,target_revisions:{nuclei:own}}:entry;})};return json(run);}
    if(path.endsWith("/runs"))return json(run?[run]:[]);
    if(/\/runs\/run\d$/.test(path))return json(run);
    if(path.endsWith("/jobs"))return json([...["set","statistics"].map(id=>({id,kind:"statistics",state:"succeeded",error:null,revision_id:"all"})),...revisions.map(id=>({id:`job-${id}`,kind:"analysis",state:held&&corrections.has(id)&&!Object.values(selection.entries).some(({revision_id})=>revision_id===id)?"running":"succeeded",revision_id:id}))]);
    if(path.endsWith("/current")||path.endsWith("/review"))return json({});
    // The figure that is kept: one set of results, the comparison of it, and its files.
    if(path.endsWith("/region-cohorts"))return json({job_id:"set",revision_id:"all"},202);
    if(path.endsWith("/revisions/all/common-statistics")){kept.push(body.selection);return json({job_id:"statistics"},202);}
    if(path.endsWith("/jobs/statistics/common-statistics"))return json({figure:{source_files:["figure.svg","figure.pdf","figure.png"]}});
    if(path.endsWith("/files/figure.svg"))return route.fulfill({headers,contentType:"image/svg+xml",body:"<svg xmlns='http://www.w3.org/2000/svg'/>"});
    if(path.endsWith("/field-links"))return json({version:0,entries:[]});
    if(path.endsWith("/acquisition"))return json({settings:{state:"absent",field_count:ids.length,recorded_field_ids:[],differences:[]},channels:{},pixel_sizes:{state:"absent",field_count:ids.length,known_field_ids:[]},dates:{}});
    if(path.endsWith("/region-edits")){
      const from=path.split("/").at(-2)!,id=body.revision_id as string,field=body.field_id as string,steps=[body,...body.then??[]] as Array<{operation:string;ids:number[]}>;
      if(corrections.has(id))return json({job_id:`job-${id}`,revision_id:id},202);
      for(const own of body.adopt_over)wishes.delete(own);
      revisions.push(id);corrections.set(id,field);wishes.set(id,{field,over:body.adopt_over});
      if(steps.some(({operation})=>refused(operation)))failed.add(id);
      left.set(id,steps.reduce((all,{operation,ids:own})=>{const rest=all.filter(at=>operation==="add"||operation==="replace"||operation==="split"||!own.includes(at));
        return operation==="add"||operation==="split"?[...rest,Math.max(0,...rest)+1]:operation==="merge"?[...rest,Math.min(...own)].sort((one,other)=>one-other):rest;},regions(from)));
      return json({job_id:`job-${id}`,revision_id:id},202);}
    if(path.endsWith("/adopt")){for(const own of body.over)wishes.delete(own);place(body.field_id,path.split("/").at(-2)!,body.over);return json(selection);}
    if(path.endsWith("/region-result")){const id=path.split("/").at(-2)!,field=fieldOf(id),own=revision(id).config;
      return json({config:{...own,confirmed_channel_ids:[]},masks:{regions:regions(id).map(at=>({id:at,points:box(at)})),metadata:{mask_revision_id:`mask-${id}`}},
        report:{revision_id:id,protocol_version:"3.0.0",measurement:own.measurement,field_failures:failed.has(id)?[{field_id:field,reason:"overlap_requires_explicit_merge"}]:[],exclusions:[],field_tables:{[field]:{rows:regions(id).flatMap(at=>["c1","c2"].map(channel_id=>({region_id:at,channel_id,area_px:80,area_um2:null,mean:30,median:29,integrated:2400})))}}}});}
    if(path.endsWith("/preview"))return route.fulfill({headers,contentType:"image/png",body:Buffer.from(PLAIN,"base64")});
    const known=revisions.find(id=>path.endsWith(`/revisions/${id}`));if(known)return json(revision(known));
    if(path.endsWith("/assistant-messages"))return json({messages:[]});
    unexpected.push(`${method} ${path}`);return json({detail:"unexpected_transport_route"},404);
  });
  return {kept,titles,
    /** What another window does meanwhile: another experiment, or other outlines of an image. */
    elsewhere:{save:(change:(experiment:Experiment)=>Experiment)=>{spec={version:spec.version+1,spec:{...spec.spec,experiment:change(spec.spec!.experiment!)}};},
      correct:(id:string)=>{const next=`r-${id}-there`;revisions.push(next);selection={version:selection.version+1,entries:selection.entries.map(entry=>entry.field_id===id?{...entry,revision_id:next,target_revisions:{nuclei:next}}:entry)};}},
    /** An import of an earlier visit, of which one file arrived. */
    interrupted:(files:readonly string[])=>{started=true;imports.push({files:files.map(own=>({path:own,bytes:5})),got:new Set([0]),state:"receiving",left:[],client:"earlier"});},
    /** So many more images have their nuclei in the other stain. */
    find:(count:number)=>{for(const step of run!.steps.filter(({state})=>state==="queued").slice(0,count)){step.state="succeeded";step.revision_id=`n-${step.field_id}`;revisions.push(`n-${step.field_id}`);}if(run!.steps.every(({state})=>state==="succeeded"))run!.state="succeeded";},
    /** The corrections of outlines that were asked for, request by request. */
    edits:{asked:()=>writes.filter(({path})=>path.endsWith("/region-edits")).map(({body})=>[body,...(body.then as unknown[])??[]].map(own=>(own as {operation:string}).operation)),hold:(on:boolean)=>{held=on;measured();},refuse:(own:(operation:string)=>boolean)=>{refused=own;},left:(id:string)=>regions(selection.entries.find(entry=>entry.field_id===id)!.revision_id)},
    release:()=>{released=true;},writes,unexpected,experiment:()=>spec.spec?.experiment,nuclei:(id:string)=>selection.entries.find(entry=>entry.field_id===id)!.target_revisions.nuclei};
}
