import {describe, expect, it, vi} from "vitest";
import {ApiError} from "../api";
import {createWorkspaceRuntime, defaultRuntimeSettings, IntakeInterrupted, runtimeRecipe, sameRuntimeRecipe} from "./use-workspace-runtime";
import type {AssistantMessage, createApiAdapter, ImportedField, IntakeRecord, Recipe, SavedResult, SelectionEntry, ValidatedProposal} from "./api-adapter";
import type {ReviewData, ReviewTarget} from "./review-preview";
import type {ChannelDefinition} from "./grouping";
const nuclear:ChannelDefinition={token:"c4",stain:"DAPI",role:"nuclear",evidence:"user"};
function result(id:string,field="f1"):SavedResult{return {revision:id,field,rows:[],masks:{regions:[{id:17,points:[[1,1],[3,1],[3,3]]}],metadata:{mask_revision_id:id}},exclusions:[]};}
function fixture(withResult=true,initialSpecification:import("./use-workspace-runtime").RuntimeSpecification={version:0,spec:null},options:{followBeside?:boolean;rereads?:boolean}={}){
  const settings=defaultRuntimeSettings(),recipe=runtimeRecipe("nuclei",nuclear,settings,{},null);
  const input:ImportedField={id:"f1",workspace_id:"w",metadata:{},image_info:{shape:[10,10],channels:[{channel_id:"c4",label:"DAPI",stain:"DAPI"}]}};
  const revisions=new Map<string,Recipe>(),adopted=new Map<ReviewTarget,SavedResult>();
  if(withResult){revisions.set("corrected",recipe);adopted.set("nuclei",result("corrected"));}
  const assignments={version:1,assignments:[{channel_id:"c4",stain:"DAPI",role:"nuclear" as const}]};
  const target=(recipe:Recipe):ReviewTarget=>recipe.source==="manual"?"cell":recipe.compartment||"nuclei";
  const loadPreview=vi.fn(async():Promise<ReviewData>=>({workspaceId:"w",title:"fixture",channels:[{id:"c4",label:"DAPI",stain:"DAPI",role:"nuclear"}],fields:[{id:"f1",label:"View",width:10,height:10,channels:[{id:"c4",label:"DAPI",stain:"DAPI",role:"nuclear"}],previews:{},results:Object.fromEntries(adopted),nuclearChannelId:adopted.has("nuclei")?"c4":undefined}]}));
  let serial=0;
  const adapter={
    restore:vi.fn(async()=>({record:{id:"w"},fields:[input],revisions:[...revisions].map(([id,recipe])=>({id,state:"succeeded",created:1,config:{recipe,field_ids:["f1"]}})),jobs:[],selection:{version:1,entries:[{id:"f1",field_id:"f1",revision_id:adopted.get("nuclei")?.revision||null}]}})),
    getChannelAssignments:vi.fn(async()=>assignments),isSelectionCurrent:vi.fn(async()=>true),
    run:vi.fn(async(_workspace:string,_field:string,recipe:Recipe,_progress?:unknown,_measurement?:unknown,options?:{adopt?:boolean})=>{const saved=result(`run${++serial}`);revisions.set(saved.revision,recipe);const key=target(recipe);if(options?.adopt!==false){adopted.set(key,saved);if(key==="nuclei"){adopted.delete("nucleoli");adopted.delete("nucleoplasm");}}return saved;}),
    editMask:vi.fn(async(_workspace:string,_source:SavedResult,recipe:Recipe)=>{const saved=result(`edit${++serial}`);revisions.set(saved.revision,recipe);adopted.set(target(recipe),saved);return saved;}),
    selectRevision:vi.fn(async(_workspace:string,id:string)=>{const saved=result(id);adopted.set(target(revisions.get(id)!),saved);return saved;}),
    draft:vi.fn(async()=>({proposal:{draft:{recipe:"nuclear-intensity",channels:[],metrics:[],statistics:{kind:"descriptive",test:null,omnibus:null,association:null},figures:[],missing_information:[],reference_ids:[],rationale:"fixture",processing:{version:"1.0.0",nuclei:{channel:"c4",detection_max_side_px:null,detector:{engine:"fiji-stardist-2d",model:"Versatile (fluorescent nuclei)",probability:.65,nms:.3,percentile_low:1,percentile_high:99.8}},nucleoli:null,signal:null}},needs_confirmation:[]} as ValidatedProposal,message:message()})),
    registerImports:vi.fn<(workspace:string,rows:ReadonlyArray<{id:string;intake?:IntakeRecord}>)=>Promise<void>>(async()=>undefined),saveImports:vi.fn<(workspace:string,unsent?:readonly string[])=>Promise<void>>(async()=>undefined),recordRefusals:vi.fn<(workspace:string,refused:IntakeRecord[])=>Promise<void>>(async()=>undefined),recordImport:vi.fn<(workspace:string,id:string,intake:Partial<IntakeRecord>)=>Promise<void>>(),removeImport:vi.fn<(workspace:string,id:string)=>Promise<void>>(),clearTargets:vi.fn<(workspace:string,ids:string[])=>Promise<void>>(),excludeField:vi.fn<(workspace:string,id:string,reason:string|null)=>Promise<void>>(),uploadOme:vi.fn(async()=>input),upload:vi.fn<(workspace:string,field:{key:string},channels?:unknown,files?:unknown,entry?:string)=>Promise<ImportedField>>(async()=>input),create:vi.fn(async()=>({id:"w",title:"fixture"})),recordEffect:vi.fn<(workspace:string,id:string,effect:string)=>Promise<null>>(async()=>null),listMessages:vi.fn<(workspace:string)=>Promise<AssistantMessage[]>>(async()=>[]),selection:vi.fn(():{version:number;entries:SelectionEntry[]}|null=>({version:1,entries:[]})),
    warmEngine:vi.fn<(workspace:string)=>Promise<void>>(async()=>undefined),
  };
  let spec=initialSpecification;
  const writeSpecification=vi.fn(async(_id:string,value:import("./use-workspace-runtime").RuntimeSpecification)=>{spec={...value,version:spec.version+1};return spec;});
  const runtime=createWorkspaceRuntime({...options,adapter:adapter as unknown as ReturnType<typeof createApiAdapter>,loadPreview,releasePreview:vi.fn(),readSpecification:async()=>spec,writeSpecification});
  return {runtime,adapter,adopted,recipe,revisions,assignments,loadPreview,writeSpecification,read:async()=>spec,elsewhere:(experiment:unknown)=>{spec={version:spec.version+1,spec:{...spec.spec!,experiment:experiment as never}};}};
}
/** The four BBBC007 files of #284 by name (a9 and f9620, C01 = DNA and C02 = actin). The bytes are synthetic: the
 * name decides the grouping, and each file has its own content (implementation plan §11). */
const bbbc007=()=>["BBBC007-a9-C01.tif","BBBC007-a9-C02.tif","BBBC007-f9620-C01.tif","BBBC007-f9620-C02.tif"].map((name,index)=>new File([new Uint8Array([index+1])],name));
/** The rows the API keeps, as the adapter writes them: an addition writes a row, an accepted upload joins its field. */
function withLedger(adapter:ReturnType<typeof fixture>["adapter"]){
  let rows:SelectionEntry[]=[{id:"f1",field_id:"f1",revision_id:"corrected",exclusion_reason:null}];const fields=new Map<string,ImportedField>();
  adapter.selection.mockImplementation(()=>({version:1,entries:rows}));
  adapter.registerImports.mockImplementation(async(_workspace,sent)=>{for(const {id,intake} of sent){const row=rows.find(entry=>entry.id===id);if(!row)rows=[...rows,{id,field_id:null,revision_id:null,exclusion_reason:null,...(intake?{intake}:{})}];else if(intake&&!row.field_id)rows=rows.map(entry=>entry.id===id?{...entry,intake}:entry);}});
  adapter.saveImports.mockImplementation(async(_workspace,unsent=[])=>{rows=rows.filter(entry=>!!entry.field_id||!unsent.includes(entry.id));});
  adapter.recordRefusals.mockImplementation(async(_workspace,refused)=>{rows=[...rows,...refused.map((intake,index)=>({id:`refused-${rows.length+index}`,field_id:null,revision_id:null,exclusion_reason:null,intake}))];});
  adapter.recordImport.mockImplementation(async(_workspace,id,change)=>{rows=rows.map(entry=>{if(entry.id!==id||!entry.intake)return entry;const intake={...entry.intake,...change} as IntakeRecord;for(const key of ["stage","code","target"] as const)if(intake[key]===undefined)delete intake[key];return {...entry,intake};});});
  adapter.removeImport.mockImplementation(async(_workspace,id)=>{rows=rows.filter(entry=>entry.id!==id||!!entry.field_id);});
  adapter.clearTargets.mockImplementation(async(_workspace,ids)=>{rows=rows.map(entry=>{if(!ids.includes(entry.id)||!entry.intake?.target)return entry;const intake={...entry.intake};delete intake.target;return {...entry,intake};});});
  const restore=adapter.restore.getMockImplementation()!;
  adapter.restore.mockImplementation(async(...args:Parameters<typeof restore>)=>{const value=await restore(...args);return {...value,fields:[...value.fields,...fields.values()],selection:{version:1,entries:rows}} as unknown as typeof value;});
  adapter.upload.mockImplementation(async()=>{throw new Error("no upload behaviour");});
  return {
    entries:()=>rows,
    /** Accepts an upload: the field exists and its row is joined, with the stored input hashes. */
    accept(entry:string,id:string){
      const sent=adapter.upload.mock.calls.findLast(call=>call[4]===entry);
      const inputs:Record<string,{sha256:string;bytes:number}>={};
      const field:ImportedField={id,workspace_id:"w",metadata:{},image_info:{shape:[10,10],channels:[{channel_id:"c4",label:"DAPI",stain:"DAPI"}],inputs}};
      if(sent){const grouped=sent[1] as unknown as {files:Record<string,{path:string;sha256?:string}>};Object.values(grouped.files).forEach((file,index)=>{if(file.sha256)inputs[`ch${index}`]={sha256:file.sha256,bytes:1};});}
      fields.set(id,field);
      rows=rows.map(row=>{if(row.id!==entry)return row;const intake=row.intake?{...row.intake,state:"registered" as const}:undefined;if(intake){delete intake.stage;delete intake.code;}return {...row,field_id:id,...(intake?{intake}:{})};});
      return field;
    },
  };
}
/** Sends a message and applies its answer as the researcher's 「適用して試行」 (#284 W2: an answer alone changes nothing). */
const message=(id="m1")=>({id,field_id:null,created:1,text:"",state:"answered" as const,reply:null,applicable:true,reasons:[],stage:null,effect:"none" as const});
async function ask(runtime:ReturnType<typeof createWorkspaceRuntime>,goal:string,field?:string,trial=true){const response=await runtime.requestProposal(goal,field);await runtime.applyAnswer(response.message.id,trial,field);return response;}
describe("functional workspace runtime",()=>{
  it("resends a failed proposal only after an explicit retry, with the same instruction",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");
    adapter.draft.mockRejectedValueOnce(new ApiError("proposal_explicit_retry_required",409));
    await expect(runtime.requestProposal("same instruction","f1")).rejects.toMatchObject({code:"proposal_explicit_retry_required"});
    expect(adapter.draft).toHaveBeenCalledTimes(1);
    runtime.dismissError();
    expect(runtime.getSnapshot().error).toBe("");
    await runtime.requestProposal("same instruction","f1",true);
    expect(adapter.draft).toHaveBeenCalledTimes(2);
    expect(adapter.draft).toHaveBeenLastCalledWith("w","same instruction",true,expect.anything(),undefined);
  });
  it("shows the first field before loading the others, and loads a single field once",async()=>{
    const calls=(mock:ReturnType<typeof fixture>["loadPreview"])=>mock.mock.calls as unknown as Array<[string|undefined,string[]|undefined,{limit?:number;reuse?:ReviewData|null}|undefined]>;
    const stages=(mock:ReturnType<typeof fixture>["loadPreview"])=>calls(mock).map(([id,fields,options])=>[id,fields,options?.limit]);
    const single=fixture();await single.runtime.load("w");
    expect(stages(single.loadPreview)).toEqual([["w",undefined,1]]);
    const several=fixture(),restore=several.adapter.restore.getMockImplementation()!;
    several.adapter.restore.mockImplementation(async(...args:Parameters<typeof restore>)=>{const value=await restore(...args);return {...value,fields:[...value.fields,{...value.fields[0],id:"f2"}]};});
    await several.runtime.load("w");
    expect(stages(several.loadPreview)).toEqual([["w",undefined,1],["w",undefined,undefined]]);
    // The remaining fields reuse the previews already shown instead of fetching them again.
    expect(calls(several.loadPreview)[1][2]).toMatchObject({reuse:{workspaceId:"w"}});
  });
  it("opens a two-group design on both fields of its first run, loaded together before the others",async()=>{
    const design={version:"1.0.0",layout:"pair",control_group_id:"c",independence_confirmed:false,groups:[{id:"t",label:"KO"},{id:"c",label:"NT"}],
      runs:[{id:"r1",label:"Run1"}],fields:{f1:{group_id:"t",run_id:"r1"},f2:{group_id:"c",run_id:"r1"},f3:{group_id:"c",run_id:"r1"}}};
    const pair=fixture(true,{version:1,spec:{channel_assignment_version:1,target:"nuclei",settings:defaultRuntimeSettings(),processing:null,measurement:null,experiment:design as never}});
    const restore=pair.adapter.restore.getMockImplementation()!;
    pair.adapter.restore.mockImplementation(async(...args:Parameters<typeof restore>)=>{const value=await restore(...args);return {...value,fields:["f1","f2","f3"].map(id=>({...value.fields[0],id}))};});
    await pair.runtime.load("w");
    expect((pair.loadPreview.mock.calls as unknown as Array<[string,string[]|undefined]>).map(([id,fields])=>[id,fields])).toEqual([["w",["f2","f1"]],["w",undefined]]);
  });
  it("saves a target selection without sending back the read-only design hash of a stratified plan",async()=>{
    const read={version:3,experiment_sha256:"a".repeat(64),spec:{channel_assignment_version:1,target:"nuclei",settings:defaultRuntimeSettings(),processing:null,measurement:null}};
    const loaded=fixture(true,read as never);
    await loaded.runtime.load("w");
    await loaded.runtime.saveSelection({kind:"gfp"} as never);
    const written=loaded.writeSpecification.mock.calls.at(-1)![1] as unknown as Record<string,unknown>;
    expect(Object.keys(written).sort()).toEqual(["spec","version"]);
    expect((written.spec as {selection:unknown}).selection).toEqual({kind:"gfp"});
  });
  it("repairs historical result settings in one versioned write with current manual settings",async()=>{
    const settings=defaultRuntimeSettings();
    const invalid={method:{kind:"association",association:"spearman"},x_metric:"nucleolar_count",y_metric:"nuclear_area"};
    const {runtime,writeSpecification,adapter}=fixture(true,{version:7,spec:{channel_assignment_version:1,target:"nuclei",settings,processing:null,measurement:{version:"1.1.0",mode:"raw_intensity"},statistics:invalid,selection:{revision_id:"corrected"},figure:{width_mm:89},additional_analyses:[invalid]}});
    await runtime.load("w");expect(runtime.specification().spec?.statistics).toEqual(invalid);
    runtime.setSettings(value=>({...value,nuclearProbability:.71}));
    const repaired={method:{kind:"descriptive",test:null,omnibus:null,association:null},x_metric:null,y_metric:"nuclear_area"};
    await runtime.saveResultDraft({statistics:repaired,additional_analyses:[]});
    expect(writeSpecification).toHaveBeenCalledTimes(1);
    expect(writeSpecification).toHaveBeenCalledWith("w",{version:7,spec:expect.objectContaining({settings:expect.objectContaining({nuclearProbability:.71}),statistics:repaired,additional_analyses:[],selection:{revision_id:"corrected"},figure:{width_mm:89}})});
    expect(runtime.specification().version).toBe(8);expect(adapter.run).not.toHaveBeenCalled();expect(adapter.draft).not.toHaveBeenCalled();
  });
  it("routes one OME container once through the API and takes channel metadata from its response",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");
    const xml=new TextEncoder().encode('<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"><Image/></OME>');
    const bytes=new ArrayBuffer(26+xml.length),view=new DataView(bytes);view.setUint16(0,0x4949);view.setUint16(2,42,true);view.setUint32(4,8,true);view.setUint16(8,1,true);view.setUint16(10,270,true);view.setUint16(12,2,true);view.setUint32(14,xml.length,true);view.setUint32(18,26,true);new Uint8Array(bytes,26).set(xml);
    await runtime.importFiles([new File([bytes],"container.ome.tif")]);
    expect(adapter.uploadOme).toHaveBeenCalledTimes(1);expect(adapter.upload).not.toHaveBeenCalled();expect(adapter.draft).not.toHaveBeenCalled();expect(adapter.run).not.toHaveBeenCalled();
  });
  it("keeps successful candidates from a failed batch without adopting or changing the viewed target",async()=>{
    const {runtime,adapter,recipe,adopted}=fixture();
    const run:import("./api-adapter").WorkspaceRun={id:"partial",workspace_id:"w",spec_version:1,target:"nucleoli",state:"failed",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"job1",recipe,error:null},{field_id:"f1",target:"nucleoli",state:"failed",revision_id:null,job_id:"job2",recipe:null,error:"synthetic_failure"}]};
    const acceptWorkspaceRun=vi.fn();
    Object.assign(adapter,{startWorkspaceRun:vi.fn(async()=>run),waitWorkspaceRun:vi.fn(async()=>run),acceptWorkspaceRun,currentRun:vi.fn(async()=>undefined),readResult:vi.fn(async()=>result("candidate"))});
    await runtime.load("w");await expect(runtime.preview("f1","nucleoli")).rejects.toThrow("synthetic_failure");
    expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("candidate");expect(adopted.get("nuclei")?.revision).toBe("corrected");expect(acceptWorkspaceRun).not.toHaveBeenCalled();expect(runtime.getSnapshot().activeTarget).toBe("nuclei");expect(runtime.getSnapshot().data?.fields[0].error).toContain("synthetic_failure");
  });
  it("starts a new run, not the earlier one, when only the selection version changed (#326 D4 rerun)",async()=>{
    const {runtime,adapter,recipe}=fixture();
    const run:import("./api-adapter").WorkspaceRun={id:"preview",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"job1",recipe,error:null}]};
    const startWorkspaceRun=vi.fn(async(_w:string,_body:{request_id:string})=>run);
    Object.assign(adapter,{startWorkspaceRun,waitWorkspaceRun:vi.fn(async()=>run),acceptWorkspaceRun:vi.fn(),currentRun:vi.fn(async()=>undefined),readResult:vi.fn(async()=>result("candidate"))});
    await runtime.load("w");
    await runtime.preview("f1","nuclei");await runtime.preview("f1","nuclei");
    adapter.selection.mockImplementation(()=>({version:2,entries:[]}));
    await runtime.preview("f1","nuclei");
    const ids=startWorkspaceRun.mock.calls.map(call=>call[1].request_id);
    expect(ids[1]).toBe(ids[0]);expect(ids[2]).not.toBe(ids[0]);
  });
  it("detects the nuclei of registered fields as candidates, never adopting them, and skips fields that have nuclei (U03)",async()=>{
    const {runtime,adapter,recipe}=fixture(false);
    const run:import("./api-adapter").WorkspaceRun={id:"registration",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"job1",recipe,error:null}]};
    const startWorkspaceRun=vi.fn(async(_w:string,_body:{field_ids:string[];purpose:string})=>run),acceptWorkspaceRun=vi.fn();
    Object.assign(adapter,{startWorkspaceRun,waitWorkspaceRun:vi.fn(async()=>run),acceptWorkspaceRun,currentRun:vi.fn(async()=>undefined),readResult:vi.fn(async()=>result("candidate"))});
    await runtime.load("w");
    expect(await runtime.detectNuclei(["f1","unknown"])).toEqual(["f1"]);
    expect(startWorkspaceRun).toHaveBeenCalledWith("w",expect.objectContaining({target:"nuclei",field_ids:["f1"],purpose:"preview"}));
    expect(acceptWorkspaceRun).not.toHaveBeenCalled();
    expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("candidate");
    // A field with nuclear candidates (or adopted nuclei) is not detected again.
    expect(await runtime.detectNuclei(["f1"])).toEqual([]);expect(startWorkspaceRun).toHaveBeenCalledTimes(1);
  });
  it("lets an action started during the detection after registration wait for it instead of refusing it (#333 review)",async()=>{
    const {runtime,adapter,recipe}=fixture(false);
    const run:import("./api-adapter").WorkspaceRun={id:"registration",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"job1",recipe,error:null}]};
    let finish:()=>void=()=>undefined;const finished=new Promise<void>(resolve=>{finish=resolve;});
    Object.assign(adapter,{startWorkspaceRun:vi.fn(async()=>run),waitWorkspaceRun:vi.fn(async()=>{await finished;return run;}),acceptWorkspaceRun:vi.fn(),currentRun:vi.fn(async()=>undefined),readResult:vi.fn(async()=>result("candidate"))});
    await runtime.load("w");
    const detection=runtime.detectNuclei(["f1"]);
    await vi.waitFor(()=>expect(runtime.detecting).toBe(true));
    let confirmed=false;const confirming=runtime.applySetup({nuclear:[],design:null}).then(()=>{confirmed=true;});
    await new Promise(resolve=>setTimeout(resolve,10));expect(confirmed).toBe(false);
    finish();await detection;await confirming;
    expect(confirmed).toBe(true);expect(runtime.detecting).toBe(false);expect(runtime.getSnapshot().error).toBe("");
  });
  describe("a message sent while the nuclei are being detected (#347)",()=>{
    async function detecting(){
      const context=fixture(false),{adapter,recipe,runtime}=context;
      const run:import("./api-adapter").WorkspaceRun={id:"registration",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"job1",recipe,error:null}]};
      let finish:()=>void=()=>undefined,answer:()=>void=()=>undefined;const finished=new Promise<void>(resolve=>{finish=resolve;}),answered=new Promise<void>(resolve=>{answer=resolve;});
      Object.assign(adapter,{startWorkspaceRun:vi.fn(async()=>run),waitWorkspaceRun:vi.fn(async()=>{await finished;return run;}),acceptWorkspaceRun:vi.fn(),currentRun:vi.fn(async()=>undefined),readResult:vi.fn(async()=>result("candidate"))});
      const reply=adapter.draft.getMockImplementation()!;adapter.draft.mockImplementation(async()=>{await answered;return reply();});
      await runtime.load("w");const detection=runtime.detectNuclei(["f1"]);await vi.waitFor(()=>expect(runtime.detecting).toBe(true));
      return {...context,detection,finish,answer};
    }
    it("leaves at once, and is answered while the detection goes on and keeps its candidates",async()=>{
      const {runtime,adapter,detection,finish,answer}=await detecting();
      const sent=runtime.requestProposal("核を数えて","f1");
      await vi.waitFor(()=>expect(adapter.draft).toHaveBeenCalledTimes(1));
      // Another message waits for the answer, as before, and the actions that change what was asked about stay closed.
      expect(runtime.detecting).toBe(false);await expect(runtime.requestProposal("もう一度","f1")).rejects.toThrow("現在の処理が終わるまで");
      answer();await sent;
      expect(runtime.detecting).toBe(true);expect(runtime.getSnapshot().messages).toHaveLength(1);
      finish();await detection;
      expect(runtime.getSnapshot()).toMatchObject({busy:false,operation:"",waiting:""});expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("candidate");
    });
    it("stays busy until the answer when the detection ends first",async()=>{
      const {runtime,detection,finish,answer}=await detecting(),sent=runtime.requestProposal("核を数えて","f1");
      finish();await detection;
      expect(runtime.getSnapshot()).toMatchObject({busy:true,operation:"AIに送信中"});await expect(runtime.saveSettings("nuclei")).rejects.toThrow("現在の処理が終わるまで");
      answer();await sent;expect(runtime.getSnapshot()).toMatchObject({busy:false,operation:""});
    });
    it("runs an action chosen meanwhile after both, and says that it waits",async()=>{
      const {runtime,detection,finish,answer}=await detecting(),order:string[]=[];
      const saved=runtime.saveSettings("nuclei").then(()=>order.push("saved"));expect(runtime.getSnapshot().waiting).toBe("解析条件を保存中");
      const sent=runtime.requestProposal("核を数えて","f1").then(()=>order.push("answered"));
      finish();await detection;await new Promise(resolve=>setTimeout(resolve,10));expect(order).toEqual([]);
      answer();await Promise.all([saved,sent]);
      expect(order).toEqual(["answered","saved"]);expect(runtime.getSnapshot()).toMatchObject({busy:false,waiting:"",error:""});
    });
    it("実行を中止 also ends an analysis that waits, and keeps what waits to be saved",async()=>{
      const {runtime,adapter,detection,finish}=await detecting();
      const run=runtime.run("nuclei").catch(error=>String(error)),saved=runtime.saveSettings("nuclei");expect(runtime.getSnapshot().waiting).not.toBe("");
      runtime.stop();finish();await detection.catch(()=>undefined);
      expect(await run).toContain("処理を中止しました");await saved;
      expect((adapter as unknown as {startWorkspaceRun:unknown}).startWorkspaceRun).toHaveBeenCalledTimes(1);expect(runtime.getSnapshot().busy).toBe(false);
    });
    it("an analysis that was stopped stays stopped when another action is chosen after it",async()=>{
      const {runtime,adapter,detection,finish}=await detecting();
      const run=runtime.run("nuclei").catch(error=>String(error));runtime.stop();const saved=runtime.saveSettings("nuclei");
      finish();await detection.catch(()=>undefined);expect(await run).toContain("処理を中止しました");await saved;
      expect((adapter as unknown as {startWorkspaceRun:unknown}).startWorkspaceRun).toHaveBeenCalledTimes(1);
    });
    it("a measure chosen meanwhile does not take the place of the action that waits, and is saved",async()=>{
      const {runtime,adapter,writeSpecification,detection,finish}=await detecting();
      // The detection's own save is done: the choice is left to a save of its own.
      await vi.waitFor(()=>expect((adapter as unknown as {startWorkspaceRun:unknown}).startWorkspaceRun).toHaveBeenCalledTimes(1));
      const write=writeSpecification.getMockImplementation()!;writeSpecification.mockImplementation(async(...value)=>{await new Promise(resolve=>setTimeout(resolve,5));return write(...value);});
      void runtime.requestMetric({metric:"area_px",region_set_id:"nuclei",channel_id:null});
      const run=runtime.run("nuclei");finish();await detection;await run;
      expect((adapter as unknown as {acceptWorkspaceRun:unknown}).acceptWorkspaceRun).toHaveBeenCalledTimes(1);
      await vi.waitFor(()=>expect(writeSpecification.mock.calls.at(-1)?.[1].spec).toMatchObject({requested_metric:{metric:"area_px"}}));
    });
    it("a message sent while the detection is starting is sent once its run exists",async()=>{
      const {adapter,runtime}=fixture(false);let started:()=>void=()=>undefined;const start=new Promise<void>(resolve=>{started=resolve;});
      const run={id:"registration",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[]};
      Object.assign(adapter,{startWorkspaceRun:vi.fn(async()=>{await start;return run;}),waitWorkspaceRun:vi.fn(async()=>run),currentRun:vi.fn(async()=>undefined)});
      await runtime.load("w");const detection=runtime.detectNuclei(["f1"]),sent=runtime.requestProposal("核を数えて","f1");
      await new Promise(resolve=>setTimeout(resolve,10));expect(adapter.draft).not.toHaveBeenCalled();
      started();await Promise.all([detection,sent]);expect(adapter.draft).toHaveBeenCalledTimes(1);
    });
    it("a refused message leaves the detection running",async()=>{
      const {runtime,adapter,detection,finish}=await detecting();adapter.draft.mockRejectedValueOnce(new Error("offline"));
      await expect(runtime.requestProposal("核を数えて","f1")).rejects.toThrow();
      expect(runtime.detecting).toBe(true);finish();await detection;expect(runtime.getSnapshot().busy).toBe(false);
    });
  });
  it("defines nucleoli by the recorded NPM1 until the researcher or saved settings decide (A02)",async()=>{
    const channels=[{id:"c4",label:"Hoechst",stain:"Hoechst",role:"nuclear" as const},{id:"c5",label:"NPM1",stain:"NPM1",role:null as "measure"|null}];
    const open=async(initial?:import("./use-workspace-runtime").RuntimeSpecification)=>{const context=fixture(false,initial);
      context.loadPreview.mockImplementation(async()=>({workspaceId:"w",title:"fixture",channels,fields:[{id:"f1",label:"View",width:10,height:10,channels,previews:{},results:{}}]}) as never);
      await context.runtime.load("w");return context;};
    const definition=(value:Awaited<ReturnType<typeof open>>)=>value.runtime.getSnapshot().settings.nucleolarDefinition;
    const fresh=await open();
    expect(definition(fresh)).toMatchObject({source:"marker",marker:"c5"});
    await fresh.runtime.saveSettings("nuclei");
    expect(fresh.writeSpecification.mock.calls.at(-1)![1].spec!.settings.nucleolarDefinition).toMatchObject({source:"marker",marker:"c5"});
    // The researcher's choice stands, also when the stains are saved again.
    fresh.runtime.selectNucleolarSource("dapi_poor","");
    (fresh.adapter as unknown as {saveChannelAssignments:unknown}).saveChannelAssignments=vi.fn(async()=>undefined);
    await fresh.runtime.saveAssignments(channels.map(value=>({channel_id:value.id,stain:value.stain,role:value.role??"measure"})),"f1");
    expect(definition(fresh)).toMatchObject({source:"dapi_poor",marker:""});
    // A workspace saved before keeps the definition it was saved with.
    const saved=await open({version:1,spec:{channel_assignment_version:1,target:"nuclei",settings:defaultRuntimeSettings(),processing:null,measurement:null}});
    expect(definition(saved)).toMatchObject({source:"dapi_poor",marker:""});
  });
  it("leaves a workspace that works on another region as it is: no automatic nuclear detection (U03)",async()=>{
    const settings=defaultRuntimeSettings();
    const {runtime,adapter}=fixture(false,{version:1,spec:{channel_assignment_version:1,target:"nucleoli",settings,processing:null,measurement:null}});
    const startWorkspaceRun=vi.fn();Object.assign(adapter,{startWorkspaceRun,waitWorkspaceRun:vi.fn(),acceptWorkspaceRun:vi.fn(),currentRun:vi.fn(async()=>undefined)});
    await runtime.load("w");
    expect(await runtime.detectNuclei(["f1"])).toEqual([]);expect(startWorkspaceRun).not.toHaveBeenCalled();
  });
  it("uses one persistent server run and accepts previews without a browser dependency loop",async()=>{
    const {runtime,adapter,recipe,revisions,adopted}=fixture();
    const run:import("./api-adapter").WorkspaceRun={id:"durable",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"server1",job_id:"job",recipe,error:null}]};
    const startWorkspaceRun=vi.fn(async()=>run),acceptWorkspaceRun=vi.fn(async()=>{adopted.set("nuclei",result("server1"));revisions.set("server1",recipe);return {...run,state:"adopted" as const};});
    Object.assign(adapter,{startWorkspaceRun,waitWorkspaceRun:vi.fn(async()=>run),acceptWorkspaceRun,currentRun:vi.fn(async()=>undefined),readResult:vi.fn(async()=>result("server1"))});
    await runtime.load("w");await runtime.preview("f1","nuclei");
    expect(startWorkspaceRun).toHaveBeenCalledWith("w",expect.objectContaining({spec_version:1,target:"nuclei",field_ids:["f1"]}));
    expect(adapter.run).not.toHaveBeenCalled();expect(acceptWorkspaceRun).not.toHaveBeenCalled();expect(runtime.getSnapshot().data?.fields[0].results.nuclei?.revision).toBe("corrected");
    await runtime.run("nuclei","f1");expect(startWorkspaceRun).toHaveBeenCalledTimes(1);expect(acceptWorkspaceRun).toHaveBeenCalledWith("w","durable");expect(runtime.canUndo("f1","nuclei")).toBe(true);
  });
  it("undoes AI settings without changing corrected mask adoption",async()=>{
    const {runtime,adopted}=fixture();await runtime.load("w");await ask(runtime,"","f1");expect(runtime.getSnapshot().settings.nuclearProbability).toBe(.65);
    expect(runtime.canUndoProposal()).toBe(true);await runtime.undoProposal();expect(runtime.getSnapshot().settings.nuclearProbability).toBe(.5);
    expect(adopted.get("nuclei")?.revision).toBe("corrected");expect(runtime.candidateResult("f1","nuclei")).toBeUndefined();expect(runtime.specification().spec?.settings.nuclearProbability).toBe(.5);
  });
  it("preserves corrected nuclei for an unchanged full recipe and binds nucleoli to that revision",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");await runtime.run("nuclei","f1");expect(adapter.run).not.toHaveBeenCalled();
    await runtime.run("nucleoli","f1");expect(adapter.run).toHaveBeenCalledTimes(1);
    expect(adapter.run.mock.calls[0][2]).toMatchObject({source:"fiji_nuclear_compartment",nuclear_revision_id:"corrected",nuclear_channel_id:"c4",compartment:"nucleoli"});
  });
  it("reruns nuclei when probability changes even if image scale is unchanged",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");runtime.setSettings(value=>({...value,nuclearProbability:.7}));await runtime.run("nuclei","f1");
    expect(adapter.run).toHaveBeenCalledTimes(1);expect(adapter.run.mock.calls[0][2].detector).toMatchObject({probability:.7});
  });
  it("keeps corrected adoption during preview and accepts its exact candidate without rerunning",async()=>{
    const {runtime,adapter,adopted}=fixture();await runtime.load("w");runtime.setSettings(value=>({...value,nuclearProbability:.7}));
    await runtime.preview("f1","nuclei");
    expect(adopted.get("nuclei")?.revision).toBe("corrected");expect(runtime.getSnapshot().data?.fields[0].results.nuclei?.revision).toBe("corrected");
    expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("run1");expect(adapter.run.mock.calls[0][5]).toEqual({adopt:false});
    await runtime.run("nuclei","f1");expect(adapter.run).toHaveBeenCalledTimes(1);expect(adapter.selectRevision).toHaveBeenLastCalledWith("w","run1","f1");
    expect(runtime.getSnapshot().data?.fields[0].results.nuclei?.revision).toBe("run1");expect(runtime.candidateResult("f1","nuclei")).toBeUndefined();
  });
  it("previews dependent masks separately and adopts them in exact parent order",async()=>{
    const {runtime,adapter,adopted}=fixture();await runtime.load("w");runtime.setSettings(value=>({...value,nuclearProbability:.7}));
    await runtime.preview("f1","nucleoplasm");expect(adapter.run).toHaveBeenCalledTimes(3);expect(adopted.size).toBe(1);
    expect(runtime.candidates("f1","nucleoplasm")?.recipe).toMatchObject({nuclear_revision_id:"run1",nucleolar_revision_id:"run2"});
    await runtime.run("nucleoplasm","f1");expect(adapter.run).toHaveBeenCalledTimes(3);
    expect(adapter.selectRevision.mock.calls.map(call=>call[1])).toEqual(["run1","run2","run3"]);
  });
  it("never accepts a candidate after settings change",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");runtime.setSettings(value=>({...value,nuclearProbability:.7}));await runtime.preview("f1","nuclei");
    runtime.setSettings(value=>({...value,nuclearProbability:.8}));expect(runtime.candidateResult("f1","nuclei")).toBeUndefined();
    await expect(runtime.acceptCandidates("f1","nuclei")).rejects.toThrow("一致する候補");expect(adapter.selectRevision).not.toHaveBeenCalled();
  });
  it("keeps a candidate when a save only declares the primary measure or sets the statistics, and drops it when detection changes",async()=>{
    // #257 RP-04, #317 D4: the declaration and the statistics and figure conditions leave detection and measurement
    // unchanged (as the server's same_detection_spec); a detection setting does not.
    const {runtime,adapter}=fixture();await runtime.load("w");runtime.setSettings(value=>({...value,nuclearProbability:.7}));await runtime.preview("f1","nuclei");
    await runtime.savePrimaryOutcome({version:"1.0.0",metric:"area_px",region_set_id:"nuclei",channel_id:null});
    expect((runtime.specification().spec as {primary_outcome?:unknown}|null)?.primary_outcome).toMatchObject({metric:"area_px"});expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("run1");
    await runtime.savePrimaryOutcome(null);expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("run1");
    await runtime.saveResultDraft({figure:{metric:"area_px"},statistics:{metric:"area_px"}});expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("run1");
    runtime.setSettings(value=>({...value,nuclearProbability:.6}));expect(runtime.candidateResult("f1","nuclei")).toBeUndefined();
    await expect(runtime.acceptCandidates("f1","nuclei")).rejects.toThrow("一致する候補");expect(adapter.selectRevision).not.toHaveBeenCalled();
  });
  it("recovers an earlier version's run after a reload only when the server reports its specification current",async()=>{
    for(const [current,expected] of [[true,"server1"],[false,undefined]] as const){
      const {runtime,adapter,recipe}=fixture(true,{version:2,spec:null});
      const run:import("./api-adapter").WorkspaceRun={id:"earlier",workspace_id:"w",spec_version:1,spec_current:current,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"server1",job_id:"job",recipe,error:null}]};
      Object.assign(adapter,{currentRun:vi.fn(async()=>current?run:undefined),waitWorkspaceRun:vi.fn(async()=>run),readResult:vi.fn(async()=>result("server1"))});
      await runtime.load("w");expect(runtime.candidateResult("f1","nuclei")?.revision).toBe(expected);
    }
  });
  it("opens a workspace whose nuclei are still being detected at once where the screen asks for it, and goes on with the detection beside it",async()=>{
    for(const followBeside of [true,false]){
      const {runtime,adapter,recipe}=fixture(false,undefined,{followBeside});
      const step={field_id:"f1",target:"nuclei" as const,state:"succeeded" as const,revision_id:"server1",job_id:"job",recipe,error:null};
      const run:import("./api-adapter").WorkspaceRun={id:"going",workspace_id:"w",spec_version:0,target:"nuclei",state:"running",created:1,updated:1,steps:[{...step,state:"running",revision_id:null}]};
      let finish:()=>void=()=>undefined;const finished=new Promise<void>(resolve=>{finish=resolve;}),startWorkspaceRun=vi.fn();
      Object.assign(adapter,{startWorkspaceRun,currentRun:vi.fn(async()=>run),waitWorkspaceRun:vi.fn(async()=>{await finished;return {...run,state:"succeeded" as const,steps:[step]};}),readResult:vi.fn(async()=>result("server1"))});
      const loading=runtime.load("w");await vi.waitFor(()=>expect(adapter).toMatchObject({waitWorkspaceRun:expect.objectContaining({mock:expect.objectContaining({calls:[expect.anything()]})})}));
      await new Promise(resolve=>setTimeout(resolve,10));
      expect(runtime.getSnapshot()).toMatchObject({loading:false,busy:true});expect(runtime.detecting).toBe(followBeside);
      // What the researcher changes meanwhile is saved beside it.
      if(followBeside){await loading;await runtime.keepExperiment({version:"2.0.0"});expect(runtime.specification().version).toBe(1);}
      finish();await loading;await vi.waitFor(()=>expect(runtime.getSnapshot().busy).toBe(false));
      expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("server1");expect(startWorkspaceRun).not.toHaveBeenCalled();
    }
  });
  describe("a workspace that is changed in another window, where the screen reads it again",()=>{
    const START={version:9,spec:{channel_assignment_version:1,target:"nuclei",settings:defaultRuntimeSettings(),processing:null,measurement:null,experiment:{name:"base"} as never}} as const;
    const refusing=(context:ReturnType<typeof fixture>)=>{const write=context.writeSpecification.getMockImplementation()!;
      context.writeSpecification.mockImplementation(async(id,value)=>{const now=await context.read();if(value.version!==now.version)throw new ApiError("analysis_spec_changed",409);return write(id,value);});};
    it("puts the experiment together with what was saved there, and writes it on top",async()=>{
      const context=fixture(true,START,{rereads:true}),{runtime,elsewhere,read}=context;refusing(context);await runtime.load("w");
      elsewhere({name:"theirs"});
      const take=vi.fn((theirs:unknown)=>({name:`mine on ${(theirs as {name:string}).name}`})),kept=vi.fn();
      await runtime.keepExperiment({take,kept});
      expect(take.mock.calls.map(([theirs])=>theirs)).toEqual([{name:"base"},{name:"theirs"}]);expect((await read()).spec?.experiment).toEqual({name:"mine on theirs"});
      expect(kept).toHaveBeenCalledExactlyOnceWith({name:"mine on theirs"},11);expect(runtime.getSnapshot()).toMatchObject({error:"",elsewhere:1});
    });
    it("saves corrections on what the image has when their turn comes, and tells what became of them without an error of the workspace",async()=>{
      const {runtime,adapter,recipe,revisions,adopted}=fixture(true,START,{rereads:true});await runtime.load("w");
      const saved=result("edited"),step={operation:"delete" as const,ids:[1],polygon:[]},plan=vi.fn((now:SavedResult)=>({from:now.revision,steps:[step],revision:"edited",over:[now.revision]})),sent=vi.fn();
      const saveOutlines=vi.fn(async(...own:unknown[])=>{void own;revisions.set("edited",recipe);adopted.set("nuclei",saved);return {used:true,result:saved};}),sendOutlines=vi.fn(async(...own:unknown[])=>{void own;return {};});Object.assign(adapter,{saveOutlines,sendOutlines});
      expect(await runtime.saveOutlines("f1",plan,sent)).toEqual({saved});expect(plan.mock.calls[0][0].revision).toBe("corrected");expect(saveOutlines.mock.calls[0].slice(0,5)).toEqual(["w","f1",recipe,expect.objectContaining({revision:"edited",steps:[step]}),sent]);
      expect(runtime.currentResult("f1","nuclei")?.revision).toBe("edited");
      // Nothing is left to do, or the outlines are others than those that were corrected.
      expect(await runtime.saveOutlines("f1",now=>({from:now.revision,steps:[],revision:now.revision,over:[]}),sent)).toMatchObject({saved:{revision:"edited"}});expect(saveOutlines).toHaveBeenCalledOnce();
      // The page may be closed: the same request, although something else is under way; nobody waits for its answer.
      const waits=runtime.saveOutlines("f1",plan,sent);expect(await runtime.sendOutlines("f1",{...plan(saved),revision:"last"})).toBe(true);expect(sendOutlines).toHaveBeenCalledWith("f1",recipe,expect.objectContaining({revision:"last"}));await waits;
      sendOutlines.mockRejectedValueOnce(new ApiError("api_unreachable",0));expect(await runtime.sendOutlines("f1",plan(saved))).toBe(false);
      // Measured, and something later is used: the image keeps that.
      saveOutlines.mockResolvedValueOnce({used:false,result:result("late")});expect(await runtime.saveOutlines("f1",plan,sent)).toMatchObject({saved:{revision:"late"},unused:true});expect(runtime.currentResult("f1","nuclei")?.revision).toBe("edited");
      expect(await runtime.saveOutlines("f1",()=>null,sent)).toEqual({moved:true});expect(await runtime.saveOutlines("unknown",plan,sent)).toEqual({moved:true});
      for(const [error,outcome] of [[new Error("編集を保存できませんでした。"),{refused:"編集を保存できませんでした。",again:false}],[new ApiError("network_unavailable",0),{lost:true}],[new ApiError("internal_error",500),{again:true}]] as const){
        saveOutlines.mockRejectedValueOnce(error);expect(await runtime.saveOutlines("f1",plan,sent)).toMatchObject(outcome);}
      expect(runtime.getSnapshot()).toMatchObject({busy:false,error:""});
    });
    it("goes on with an action after reading what was changed, and does not touch outlines that are others now",async()=>{
      const {runtime,adapter,recipe,revisions,adopted}=fixture(true,START,{rereads:true});await runtime.load("w");
      const restore=adapter.restore.getMockImplementation()!;
      const change=(reason:string|null,revision:string)=>{revisions.set(revision,recipe);adopted.set("nuclei",result(revision));adapter.isSelectionCurrent.mockResolvedValueOnce(false);
        adapter.restore.mockImplementation(async()=>{adapter.selection.mockImplementation(()=>({version:2,entries:[{id:"f1",field_id:"f1",revision_id:revision,exclusion_reason:reason}]}));return restore();});};
      adapter.selection.mockImplementation(()=>({version:1,entries:[{id:"f1",field_id:"f1",revision_id:"corrected",exclusion_reason:null}]}));
      change(null,"theirs");
      await expect(runtime.editMask("f1","nuclei","corrected","add",[[1,1],[2,1],[2,2]])).rejects.toThrow("別の画面で変わっていた");expect(adapter.editMask).not.toHaveBeenCalled();
      expect(runtime.currentResult("f1","nuclei")?.revision).toBe("theirs");expect(runtime.getSnapshot().elsewhere).toBe(1);
      // An action about the image itself is done on what is there now.
      change(null,"later");await runtime.excludeField("f1","out");expect(adapter.excludeField).toHaveBeenCalled();
      // A step back does not take away what was corrected there.
      const selectRevisions=vi.fn(async()=>undefined);Object.assign(adapter,{selectRevisions});
      await expect(runtime.takeOutlines([{field:"f1",revision:"corrected",instead:"mine"}])).rejects.toThrow("戻していない");expect(selectRevisions).not.toHaveBeenCalled();
      await runtime.takeOutlines([{field:"f1",revision:"corrected",instead:"later"}]);expect(selectRevisions).toHaveBeenCalledTimes(1);
    });
    it("looks again when the researcher comes back, and says nothing of images that came with an import of this window",async()=>{
      const {runtime,adapter,elsewhere}=fixture(true,START,{rereads:true});await runtime.load("w");
      await runtime.lookAgain();expect(runtime.getSnapshot().elsewhere).toBe(0);
      adapter.isSelectionCurrent.mockResolvedValueOnce(false);await runtime.lookAgain();expect(runtime.getSnapshot().elsewhere).toBe(0);
      elsewhere({name:"theirs"});await runtime.lookAgain();expect(runtime.getSnapshot().elsewhere).toBe(1);expect(runtime.experiment()).toEqual({name:"theirs"});
    });
  });
  it("adopts what a run found also when images came or one failed meanwhile, image by image, where the screen follows changes",async()=>{
    for(const [state,selection] of [["succeeded",2],["failed",1]] as const){
      const {runtime,adapter,recipe,adopted}=fixture(false,undefined,{rereads:true});
      const run:import("./api-adapter").WorkspaceRun={id:"registration",workspace_id:"w",spec_version:1,target:"nuclei",state,created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"job1",recipe,error:null}]};
      const acceptWorkspaceRun=vi.fn(),selectRevisions=vi.fn(async()=>{adopted.set("nuclei",result("candidate"));});
      Object.assign(adapter,{selectRevisions,startWorkspaceRun:vi.fn(async()=>run),waitWorkspaceRun:vi.fn(async()=>run),acceptWorkspaceRun,listWorkspaceRuns:vi.fn(async()=>[]),readResult:vi.fn(async()=>result("candidate"))});
      await runtime.load("w");await runtime.detectNuclei(["f1"]).catch(()=>undefined);adapter.selection.mockImplementation(()=>({version:selection,entries:[]}));
      expect(runtime.adoption("nuclei")?.state).toBe(state==="failed"?"failed":"changed");
      await runtime.acceptRun("nuclei");
      expect(acceptWorkspaceRun).not.toHaveBeenCalled();expect(selectRevisions).toHaveBeenCalledExactlyOnceWith("w",[{field:"f1",revision:"candidate"}]);expect(runtime.adoption("nuclei")).toBeNull();
    }
  });
  it("leaves several fields out in one step, read once",async()=>{
    const {runtime,adapter,loadPreview}=fixture();const excludeFields=vi.fn(async()=>undefined);
    Object.assign(adapter,{excludeFields});adapter.selection.mockImplementation(()=>({version:1,entries:["f1","f2","f3"].map(id=>({id:`entry-${id}`,field_id:id,revision_id:null,exclusion_reason:null}))}));
    await runtime.load("w");loadPreview.mockClear();await runtime.excludeFields(["f1","f3"],"out");
    expect(excludeFields).toHaveBeenCalledTimes(1);expect(excludeFields).toHaveBeenCalledWith("w",new Set(["entry-f1","entry-f3"]),"out");expect(loadPreview).toHaveBeenCalledTimes(1);
    await expect(runtime.excludeFields(["f1","nobody"],"out")).rejects.toThrow();expect(excludeFields).toHaveBeenCalledTimes(1);
  });
  it("shows an adopted run's results without a gap, before the workspace is read again",async()=>{
    const {runtime,adapter,recipe,loadPreview}=fixture(false);
    const run:import("./api-adapter").WorkspaceRun={id:"registration",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"job1",recipe,error:null}]};
    Object.assign(adapter,{startWorkspaceRun:vi.fn(async()=>run),waitWorkspaceRun:vi.fn(async()=>run),acceptWorkspaceRun:vi.fn(async()=>run),listWorkspaceRuns:vi.fn(async()=>[]),readResult:vi.fn(async()=>result("candidate"))});
    await runtime.load("w");await runtime.detectNuclei(["f1"]);
    const during:Array<string|undefined>=[],read=loadPreview.getMockImplementation()!;
    loadPreview.mockImplementation(async()=>{during.push(runtime.currentResult("f1","nuclei")?.revision);return read();});
    await runtime.acceptRun("nuclei");
    expect(during).toEqual(["candidate"]);
  });
  it("ends the detection early when stains are saved while it runs, without an error (#337)",async()=>{
    const {runtime,adapter,recipe}=fixture(false);
    const step={field_id:"f1",target:"nuclei" as const,revision_id:null,job_id:"job1",recipe,error:null};
    const run:import("./api-adapter").WorkspaceRun={id:"registration",workspace_id:"w",spec_version:1,target:"nuclei",state:"running",created:1,updated:1,steps:[{...step,state:"running"}]};
    let cancel:()=>void=()=>undefined;const cancelled=new Promise<void>(resolve=>{cancel=resolve;});
    const cancelWorkspaceRun=vi.fn(async()=>{cancel();return run;}),saveChannelAssignments=vi.fn(async()=>undefined);
    Object.assign(adapter,{cancelWorkspaceRun,saveChannelAssignments,startWorkspaceRun:vi.fn(async()=>run),currentRun:vi.fn(async()=>undefined),
      waitWorkspaceRun:vi.fn(async()=>{await cancelled;return {...run,state:"cancelled",steps:[{...step,state:"cancelled"}]};})});
    await runtime.load("w");const detection=runtime.detectNuclei(["f1"]);
    await vi.waitFor(()=>expect(runtime.detecting).toBe(true));
    await runtime.saveAssignments([{channel_id:"c4",stain:"DNA",role:"nuclear"}],"f1");await detection;
    expect(cancelWorkspaceRun).toHaveBeenCalledWith("w","registration");expect(saveChannelAssignments).toHaveBeenCalledTimes(1);
    expect(runtime.getSnapshot().error).toBe("");
  });
  it("no longer offers nuclei detected under other stains than the saved ones (#337)",async()=>{
    const {runtime,adapter,recipe,assignments}=fixture(false);
    const run:import("./api-adapter").WorkspaceRun={id:"registration",workspace_id:"w",spec_version:1,spec_current:false,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"job1",recipe,error:null}]};
    const saveChannelAssignments=vi.fn(async()=>{adapter.getChannelAssignments.mockResolvedValue({...assignments,version:2});});
    // After the change the server no longer gives the run, made under other stains: its candidates are not offered again.
    Object.assign(adapter,{startWorkspaceRun:vi.fn(async()=>run),waitWorkspaceRun:vi.fn(async()=>run),currentRun:vi.fn(async()=>undefined),readResult:vi.fn(async()=>result("candidate")),saveChannelAssignments});
    await runtime.load("w");await runtime.detectNuclei(["f1"]);
    expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("candidate");
    await runtime.saveAssignments([{channel_id:"c4",stain:"DNA",role:"nuclear"}],"f1");
    expect(runtime.candidateResult("f1","nuclei")).toBeUndefined();
  });
  it("dismisses the last message without reloading the saved state",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");adapter.draft.mockRejectedValueOnce(new Error("showcase_proposal_not_recorded"));
    await expect(runtime.requestProposal("free text","f1")).rejects.toThrow();expect(runtime.getSnapshot().error).not.toBe("");
    const restores=adapter.restore.mock.calls.length;runtime.dismissError();
    expect(runtime.getSnapshot().error).toBe("");expect(adapter.restore.mock.calls.length).toBe(restores);
  });
  it("initializes a separate manual cell ROI set without nuclei or signal segmentation",async()=>{
    const {runtime,adapter}=fixture(false);await runtime.load("w");await runtime.run("cell","f1");
    expect(adapter.run).toHaveBeenCalledTimes(1);expect(adapter.run.mock.calls[0][2]).toMatchObject({source:"manual",version:"1.0.0",region_set_id:"cell"});
  });
  it("refuses stale drawing identity and persists edit undo/redo through revision adoption",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");
    await expect(runtime.editMask("f1","nuclei","stale","add",[[1,1],[2,1],[2,2]])).rejects.toThrow("解析版");expect(adapter.editMask).not.toHaveBeenCalled();
    await runtime.editMask("f1","nuclei","corrected","add",[[1,1],[2,1],[2,2]]);expect(runtime.canUndo("f1","nuclei")).toBe(true);
    await runtime.undo("f1","nuclei");expect(adapter.selectRevision).toHaveBeenLastCalledWith("w","corrected","f1");expect(runtime.canRedo("f1","nuclei")).toBe(true);
    await runtime.redo("f1","nuclei");expect(adapter.selectRevision).toHaveBeenLastCalledWith("w","edit1","f1");
  });
  it("asks the worker to start the engine after images are added and when a message goes to the AI (#317 SP-10)",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");expect(adapter.warmEngine).not.toHaveBeenCalled();
    await runtime.importFiles([new File([new Uint8Array(4)],"view_c4.tif")]);
    expect(adapter.warmEngine).toHaveBeenCalledTimes(1);expect(adapter.warmEngine).toHaveBeenLastCalledWith("w");
    await runtime.requestProposal("measure the nuclei","f1");expect(adapter.warmEngine).toHaveBeenCalledTimes(2);
    // A hint only: its failure (refused, unreachable, or not even a promise) is never shown and stops nothing.
    adapter.warmEngine.mockRejectedValueOnce(new ApiError("request_failed",404));
    await runtime.requestProposal("again","f1");expect(adapter.warmEngine).toHaveBeenCalledTimes(3);
    adapter.warmEngine.mockImplementationOnce(()=>{throw new TypeError("not available");});
    await runtime.importFiles([new File([new Uint8Array(5)],"other_c4.tif")]);
    expect(adapter.warmEngine).toHaveBeenCalledTimes(4);
    await new Promise(resolve=>setTimeout(resolve,0));
    expect(runtime.getSnapshot().error).toBe("");expect(adapter.draft).toHaveBeenCalledTimes(2);expect(adapter.run).not.toHaveBeenCalled();
  });
  it("does not ask for an engine when nothing was registered",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");
    adapter.upload.mockRejectedValueOnce(new ApiError("unsupported_image",422));
    await runtime.importFiles([new File([new Uint8Array(4)],"view_c4.tif")]).catch(()=>undefined);
    expect(adapter.warmEngine).not.toHaveBeenCalled();
  });
  it("asks for the engine once, when the first field of an addition is registered, before the next is sent (#317 SP-10)",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");const ledger=withLedger(adapter);
    const warmedBefore:number[]=[];
    adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{warmedBefore.push(adapter.warmEngine.mock.calls.length);return ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
    const outcome=await runtime.importFiles(bbbc007());
    expect(outcome.registered).toHaveLength(2);expect(warmedBefore).toEqual([0,1]);
    expect(adapter.warmEngine).toHaveBeenCalledTimes(1);expect(adapter.warmEngine).toHaveBeenLastCalledWith("w");
  });
  it("has asked for the engine when an addition that registered a field is stopped or interrupted",async()=>{
    const stoppedCase=fixture();await stoppedCase.runtime.load("w");const ledger=withLedger(stoppedCase.adapter);
    stoppedCase.adapter.upload.mockImplementationOnce(async(_workspace,field,_channels,_files,entry)=>{stoppedCase.runtime.stop();return ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
    const stopped=await stoppedCase.runtime.importFiles(bbbc007()).catch((error:unknown)=>error);
    expect(stopped).toBeInstanceOf(IntakeInterrupted);expect((stopped as IntakeInterrupted).outcome.registered).toHaveLength(1);
    expect(stoppedCase.adapter.warmEngine).toHaveBeenCalledTimes(1);
    const interrupted=fixture();await interrupted.runtime.load("w");const rows=withLedger(interrupted.adapter);
    let calls=0;interrupted.adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{if(++calls===2)throw new TypeError("Failed to fetch");return rows.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
    const failure=await interrupted.runtime.importFiles(bbbc007()).catch((error:unknown)=>error);
    expect(failure).toBeInstanceOf(IntakeInterrupted);expect((failure as IntakeInterrupted).outcome.registered).toHaveLength(1);
    expect(interrupted.adapter.warmEngine).toHaveBeenCalledTimes(1);
  });
  it("asks for the engine again when a stopped or interrupted addition took more than a minute",async()=>{
    let now=1_000_000;const clock=vi.spyOn(Date,"now").mockImplementation(()=>now);
    try{
      const stoppedCase=fixture();await stoppedCase.runtime.load("w");const ledger=withLedger(stoppedCase.adapter);
      let sent=0;stoppedCase.adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{if(++sent===2){now+=70_000;stoppedCase.runtime.stop();}return ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
      const three=["A01_c1.tif","A06_c1.tif","A12_c1.tif"].map((name,index)=>new File([new Uint8Array([50+index])],name));
      const stopped=await stoppedCase.runtime.importFiles(three).catch((error:unknown)=>error);
      expect(stopped).toBeInstanceOf(IntakeInterrupted);expect((stopped as IntakeInterrupted).outcome.stopped).toBe(true);
      expect((stopped as IntakeInterrupted).outcome.registered).toHaveLength(2);
      expect(stoppedCase.adapter.warmEngine).toHaveBeenCalledTimes(2);
      const interrupted=fixture();await interrupted.runtime.load("w");const rows=withLedger(interrupted.adapter);
      let calls=0;interrupted.adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{if(++calls===2){now+=70_000;throw new TypeError("Failed to fetch");}return rows.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
      const failure=await interrupted.runtime.importFiles(bbbc007()).catch((error:unknown)=>error);
      expect(failure).toBeInstanceOf(IntakeInterrupted);expect((failure as IntakeInterrupted).outcome.registered).toHaveLength(1);
      expect(interrupted.adapter.warmEngine).toHaveBeenCalledTimes(2);
    }finally{clock.mockRestore();}
  });
  it("asks for the engine again at the end of an addition that took more than a minute",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");const ledger=withLedger(adapter);
    let now=1_000_000;const clock=vi.spyOn(Date,"now").mockImplementation(()=>now);
    try{
      adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{now+=40_000;return ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
      await runtime.importFiles(bbbc007());
      expect(adapter.warmEngine).toHaveBeenCalledTimes(1);  // 40 s after the first field
      await runtime.importFiles([new File([new Uint8Array([31])],"long-a_c1.tif"),new File([new Uint8Array([32])],"long-b_c1.tif"),new File([new Uint8Array([33])],"long-c_c1.tif")]);
      expect(adapter.warmEngine).toHaveBeenCalledTimes(3);  // its first field, and again 80 s later at its end
    }finally{clock.mockRestore();}
  });
  it("never requests AI or starts analysis on import, but explicitly sent empty text applies and previews",async()=>{
    const {runtime,adapter,loadPreview}=fixture();await runtime.load("w");const read=loadPreview.mock.calls.length;await runtime.importFiles([new File([new Uint8Array(4)],"view_c4.tif")]);expect(adapter.draft).not.toHaveBeenCalled();expect(adapter.run).not.toHaveBeenCalled();
    // What was added is listed from the answer to its upload; the workspace is read again once, at the end.
    expect(loadPreview.mock.calls.length-read).toBe(2);
    // Sending changes nothing and runs nothing; the researcher's 「適用して試行」 applies and previews (#284 W2).
    const answered=await runtime.requestProposal("","f1");expect(adapter.draft.mock.calls[0]).toBeDefined();expect(adapter.run).not.toHaveBeenCalled();expect(runtime.getSnapshot().proposal).toBeNull();
    await runtime.applyAnswer(answered.message.id,true,"f1");expect(adapter.run).toHaveBeenCalledTimes(1);expect(adapter.run.mock.calls[0][1]).toBe("f1");
  });
  it("names a rejected file, keeps its row with the reason, never resends it and never asks for an exclusion",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");const ledger=withLedger(adapter);
    adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{if(field.key.endsWith("-labels"))throw new ApiError("region_image_bit_depth_unsupported",422);return ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
    const files=["a_c1.tif","a_c4.tif","b_c4.tif","a-labels.tif","b-labels.tif"].map((name,index)=>new File([new Uint8Array([index])],name));
    const outcome=await runtime.importFiles(files);
    expect(outcome.registered.map(item=>item.fieldId).sort()).toEqual(["f-a","f-b"]);
    expect(outcome.rejected.map(item=>[item.names,item.code]).sort()).toEqual([[["a-labels.tif"],"region_image_bit_depth_unsupported"],[["b-labels.tif"],"region_image_bit_depth_unsupported"]]);
    expect(runtime.getSnapshot().error).toBe("");
    const keys=()=>adapter.upload.mock.calls.map(call=>call[1].key.split("/").at(-1));
    expect(keys().sort()).toEqual(["a","a-labels","b","b-labels"]);
    // Issues name the researcher's own files, not the private batch folder.
    expect(runtime.getSnapshot().importIssues).toContainEqual({kind:"missing_channel",field:"b",token:"c1"});
    expect(JSON.stringify(runtime.getSnapshot().importIssues)).not.toContain("import-");
    const rows=runtime.getSnapshot().intakeRows;
    expect(rows.map(row=>row.names[0]).sort()).toEqual(["a-labels.tif","b-labels.tif"]);
    // A 32-bit label image is a mask candidate, not missing data.
    expect(rows.every(row=>row.state==="rejected"&&row.mask&&row.code==="region_image_bit_depth_unsupported")).toBe(true);
    await runtime.importFiles([new File([new Uint8Array([9])],"c_c4.tif")]);
    expect(keys().sort()).toEqual(["a","a-labels","b","b-labels","c"]);
    expect(runtime.getSnapshot().intakeRows).toHaveLength(2);
    expect(adapter.excludeField).not.toHaveBeenCalled();
    // A restart keeps the names and the reason (the row is the record, #284 involvement 3).
    const restarted=fixture();restarted.adapter.restore.mockImplementation(adapter.restore.getMockImplementation()!);await restarted.runtime.load("w");
    expect(restarted.runtime.getSnapshot().intakeRows.map(row=>[row.names[0],row.code]).sort()).toEqual([["a-labels.tif","region_image_bit_depth_unsupported"],["b-labels.tif","region_image_bit_depth_unsupported"]]);
  });
  it("makes no field of a copy and names what it copies; the researcher can record it as a separate acquisition (#284 control A, synthetic bytes)",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");const ledger=withLedger(adapter);
    adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`));
    const outcome=await runtime.importFiles([...bbbc007(),new File([new Uint8Array([1])],"BBBC007-a9-C01.tif")]);
    expect(outcome.registered.map(item=>item.names)).toEqual([["BBBC007-a9-C01.tif","BBBC007-a9-C02.tif"],["BBBC007-f9620-C01.tif","BBBC007-f9620-C02.tif"]]);
    expect(outcome.duplicates).toEqual([{id:expect.any(String),name:"BBBC007-a9-C01.tif",sameAs:"BBBC007-a9-C01.tif"}]);
    expect(adapter.upload).toHaveBeenCalledTimes(2);
    // A later selection of the same bytes is found against the registered field's inputs.
    const again=await runtime.importFiles([new File([new Uint8Array([2])],"BBBC007-a9-C02.tif")]);
    expect(again.duplicates).toHaveLength(1);expect(again.registered).toEqual([]);expect(adapter.upload).toHaveBeenCalledTimes(2);
    const separate=await runtime.addSeparately(outcome.duplicates[0].id);
    expect(separate.registered).toHaveLength(1);expect(adapter.upload).toHaveBeenCalledTimes(3);
    expect(adapter.registerImports.mock.calls.at(-1)?.[1].at(-1)?.intake).toMatchObject({separate:true,names:["BBBC007-a9-C01.tif"]});
  });
  it("registers the unrelated field of a name conflict and never finds the conflict again (#284 control B, synthetic bytes)",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");const ledger=withLedger(adapter);
    adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`));
    // The Issue's renamed copy has a9-C01's bytes: it is a copy, not a conflict (implementation plan §11.1).
    const copy=await runtime.importFiles([...bbbc007(),new File([new Uint8Array([1])],"BBBC007-a9_c01.tif")]);
    expect(copy.held).toEqual([]);expect(copy.duplicates.map(item=>item.name)).toEqual(["BBBC007-a9_c01.tif"]);expect(copy.registered).toHaveLength(2);
    // Different bytes under a9's C01 name: only a9 waits; f9620 is registered.
    const second=fixture();await second.runtime.load("w");const other=withLedger(second.adapter);
    second.adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>other.accept(entry!,`f-${field.key.split("/").at(-1)}`));
    const conflict=await second.runtime.importFiles([...bbbc007(),new File([new Uint8Array([7])],"BBBC007-a9_c01.tif")]);
    expect(conflict.held).toEqual([{names:["BBBC007-a9-C01.tif","BBBC007-a9_c01.tif","BBBC007-a9-C02.tif"],reason:"duplicate_channel"}]);
    expect(conflict.registered.map(item=>item.fieldId)).toEqual(["f-BBBC007-f9620"]);
    expect(second.runtime.getSnapshot().error).toBe("");
    // Choosing again with the right two files registers a9; the earlier conflict is not found again.
    const resolved=await second.runtime.importFiles(bbbc007().slice(0,2));
    expect(resolved.held).toEqual([]);expect(resolved.registered.map(item=>item.fieldId)).toEqual(["f-BBBC007-a9"]);
  });
  it("puts the registered fields of a group's cell where the researcher asked, though one image is refused (#284 control C, synthetic bytes)",async()=>{
    const design={version:"1.0.0",layout:"pair",control_group_id:"c",independence_confirmed:false,groups:[{id:"t",label:"処理"},{id:"c",label:"対照"}],runs:[{id:"r1",label:"実験回1"}],fields:{}};
    const {runtime,adapter,writeSpecification}=fixture(true,{version:1,spec:{channel_assignment_version:1,target:"nuclei",settings:defaultRuntimeSettings(),processing:null,measurement:null,experiment:design as never}});
    await runtime.load("w");const ledger=withLedger(adapter);
    adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{if(field.key.includes("truncated"))throw new ApiError("unsupported_or_invalid_region_image",422);return ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
    const outcome=await runtime.importFiles([...bbbc007(),new File([new Uint8Array([5])],"test-truncated-DRAQ.tif")],"automatic",{run_id:"r1",group_id:"c",sample:null});
    expect(outcome.registered).toHaveLength(2);expect(outcome.rejected).toHaveLength(1);
    const placed=writeSpecification.mock.calls.at(-1)![1].spec!.experiment!.fields as Record<string,{group_id:string;run_id:string}>;
    expect(Object.keys(placed).sort()).toEqual(["f-BBBC007-a9","f-BBBC007-f9620"]);
    expect(Object.values(placed).every(value=>value.group_id==="c"&&value.run_id==="r1")).toBe(true);
    // The refused image keeps its target, so the n breakdown counts it in the control group; placed rows forget theirs.
    const rows=ledger.entries();
    expect(rows.find(entry=>!entry.field_id)?.intake).toMatchObject({state:"rejected",code:"unsupported_or_invalid_region_image",target:{group_id:"c"}});
    expect(rows.filter(entry=>entry.field_id&&entry.intake).every(entry=>!entry.intake!.target)).toBe(true);
  });
  it("keeps what was registered when the service stops answering, and places it after a restart",async()=>{
    const design={version:"1.0.0",layout:"single",control_group_id:null,independence_confirmed:false,groups:[{id:"g",label:"条件"}],runs:[{id:"r1",label:"実験回1"}],fields:{}};
    const {runtime,adapter,writeSpecification}=fixture(true,{version:1,spec:{channel_assignment_version:1,target:"nuclei",settings:defaultRuntimeSettings(),processing:null,measurement:null,experiment:design as never}});
    await runtime.load("w");const ledger=withLedger(adapter);
    let calls=0;adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{if(++calls===2)throw new TypeError("Failed to fetch");return ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
    const failure=await runtime.importFiles(bbbc007(),"automatic",{run_id:"r1",group_id:"g",sample:null}).catch((error:unknown)=>error);
    expect(failure).toBeInstanceOf(IntakeInterrupted);
    expect((failure as IntakeInterrupted).outcome.registered.map(item=>item.fieldId)).toEqual(["f-BBBC007-a9"]);
    expect(runtime.getSnapshot().intakeRows).toEqual([expect.objectContaining({state:"pending",names:["BBBC007-f9620-C01.tif","BBBC007-f9620-C02.tif"]})]);
    expect(Object.keys(writeSpecification.mock.calls.at(-1)![1].spec!.experiment!.fields!)).toEqual(["f-BBBC007-a9"]);
    // The answer was lost but the field exists (the API joins it to the row); opening the workspace places it.
    ledger.accept(ledger.entries().find(entry=>!entry.field_id)!.id,"f-BBBC007-f9620");
    await runtime.reload();
    expect(Object.keys(writeSpecification.mock.calls.at(-1)![1].spec!.experiment!.fields!).sort()).toEqual(["f-BBBC007-a9","f-BBBC007-f9620"]);
    expect(runtime.getSnapshot().intakeRows).toEqual([]);
  });
  it("never sends an interrupted field with a later addition; adding it again resolves its own row (#284 independent review)",async()=>{
    const design={version:"1.0.0",layout:"pair",control_group_id:"c",independence_confirmed:false,groups:[{id:"t",label:"処理"},{id:"c",label:"対照"}],runs:[{id:"r1",label:"実験回1"}],fields:{}};
    const {runtime,adapter,writeSpecification}=fixture(true,{version:1,spec:{channel_assignment_version:1,target:"nuclei",settings:defaultRuntimeSettings(),processing:null,measurement:null,experiment:design as never}});
    await runtime.load("w");const ledger=withLedger(adapter);
    const a01=()=>[new File([new Uint8Array([40])],"A01_c1.tif")],a06=()=>[new File([new Uint8Array([41])],"A06_c1.tif")];
    // 対照: A01 is registered, a9's upload meets no answer (its row stays pending), f9620 was never reached (no row).
    let calls=0;adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{if(++calls===2)throw new TypeError("Failed to fetch");return ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
    await runtime.importFiles([...bbbc007(),...a01()],"automatic",{run_id:"r1",group_id:"c",sample:null}).catch(()=>undefined);
    const pending=ledger.entries().find(entry=>!entry.field_id)!;
    expect(pending.intake).toMatchObject({state:"pending",names:["BBBC007-a9-C01.tif","BBBC007-a9-C02.tif"],target:{group_id:"c"}});
    expect(ledger.entries().filter(entry=>entry.intake).map(entry=>entry.intake!.names[0]).sort()).toEqual(["A01_c1.tif","BBBC007-a9-C01.tif"]);
    // The next images go to 処理. Nothing of the interrupted addition goes with them: not a9, not the unreached f9620.
    const sent=adapter.upload.mock.calls.length;
    const next=await runtime.importFiles(a06(),"automatic",{run_id:"r1",group_id:"t",sample:null});
    expect(next.registered.map(item=>item.fieldId)).toEqual(["f-A06"]);
    expect(adapter.upload).toHaveBeenCalledTimes(sent+1);
    expect(ledger.entries().find(entry=>entry.id===pending.id)?.field_id).toBeNull();
    // Adding them again (the list still holds them, with their cell): neither is a copy of itself, a9 resolves its
    // own row and f9620 gets its first.
    const rows=ledger.entries().length;
    const again=await runtime.importFiles(bbbc007(),"automatic",{run_id:"r1",group_id:"c",sample:null});
    expect(again.duplicates).toEqual([]);
    expect(again.registered.map(item=>item.fieldId).sort()).toEqual(["f-BBBC007-a9","f-BBBC007-f9620"]);
    expect(adapter.upload.mock.calls.find(call=>(call[1] as {key:string}).key.endsWith("BBBC007-a9")&&call[4]===pending.id)).toBeTruthy();
    expect(ledger.entries()).toHaveLength(rows+1);
    const fields=writeSpecification.mock.calls.at(-1)![1].spec!.experiment!.fields as Record<string,{group_id:string}>;
    expect(Object.fromEntries(Object.entries(fields).map(([id,value])=>[id,value.group_id]))).toEqual({"f-BBBC007-a9":"c","f-BBBC007-f9620":"c","f-A01":"c","f-A06":"t"});
  });
  it("keeps nothing unsent when an addition ends before sending or is stopped (#284 independent re-review)",async()=>{
    const design={version:"1.0.0",layout:"pair",control_group_id:"c",independence_confirmed:false,groups:[{id:"t",label:"処理"},{id:"c",label:"対照"}],runs:[{id:"r1",label:"実験回1"}],fields:{}};
    const {runtime,adapter,writeSpecification}=fixture(true,{version:1,spec:{channel_assignment_version:1,target:"nuclei",settings:defaultRuntimeSettings(),processing:null,measurement:null,experiment:design as never}});
    await runtime.load("w");const ledger=withLedger(adapter);
    adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`));
    const control={run_id:"r1",group_id:"c",sample:null},treated={run_id:"r1",group_id:"t",sample:null};
    // The first request of the addition meets a changed workspace: nothing was sent.
    adapter.isSelectionCurrent.mockResolvedValueOnce(false);
    await expect(runtime.importFiles(bbbc007(),"automatic",control)).rejects.toThrow();
    expect(adapter.upload).not.toHaveBeenCalled();
    // Adding the same files again: they are not copies of themselves, and they go to the cell they were added in.
    const again=await runtime.importFiles(bbbc007(),"automatic",control);
    expect(again.duplicates).toEqual([]);expect(again.registered).toHaveLength(2);
    // 実行を中止 while the second of two fields waits: the first is registered, the second is not kept here…
    const a01=()=>[new File([new Uint8Array([40])],"A01_c1.tif")],a06=()=>[new File([new Uint8Array([41])],"A06_c1.tif")],a12=()=>[new File([new Uint8Array([42])],"A12_c1.tif")];
    adapter.upload.mockImplementationOnce(async(_workspace,field,_channels,_files,entry)=>{runtime.stop();return ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
    const stopped=await runtime.importFiles([...a01(),...a06()],"automatic",control).catch((error:unknown)=>error);
    expect(stopped).toBeInstanceOf(IntakeInterrupted);
    expect((stopped as IntakeInterrupted).outcome.registered).toHaveLength(1);
    // …so the next addition, to 処理, sends its own image only.
    const sent=adapter.upload.mock.calls.length;
    const next=await runtime.importFiles(a12(),"automatic",treated);
    expect(next.registered.map(item=>item.fieldId)).toEqual(["f-A12"]);
    expect(adapter.upload).toHaveBeenCalledTimes(sent+1);
    const fields=writeSpecification.mock.calls.at(-1)![1].spec!.experiment!.fields as Record<string,{group_id:string}>;
    expect(Object.values(fields).filter(value=>value.group_id==="t")).toHaveLength(1);
  });
  it("resolves a row by its names only when the upload was interrupted and the images go where it was going",async()=>{
    const design={version:"1.0.0",layout:"pair",control_group_id:"c",independence_confirmed:false,groups:[{id:"t",label:"処理"},{id:"c",label:"対照"}],runs:[{id:"r1",label:"実験回1"}],fields:{}};
    const {runtime,adapter,writeSpecification}=fixture(true,{version:1,spec:{channel_assignment_version:1,target:"nuclei",settings:defaultRuntimeSettings(),processing:null,measurement:null,experiment:design as never}});
    await runtime.load("w");const ledger=withLedger(adapter);
    const control={run_id:"r1",group_id:"c",sample:null},treated={run_id:"r1",group_id:"t",sample:null};
    const image=(byte:number)=>[new File([new Uint8Array([byte])],"Image001.tif")];
    // 対照: Image001.tif is refused (its row is a missing image of 対照).
    adapter.upload.mockImplementationOnce(async()=>{throw new ApiError("unsupported_or_invalid_region_image",422);});
    const refused=(await runtime.importFiles(image(1),"automatic",control)).rejected[0].entry!;
    let serial=0;adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>ledger.accept(entry!,`f-${++serial}-${field.key.split("/").at(-1)}`));
    // Another readable Image001.tif, added without a cell and then from 処理: neither takes the refused row or its group.
    const plain=await runtime.importFiles(image(2));
    const other=await runtime.importFiles(image(3),"automatic",treated);
    expect(ledger.entries().find(entry=>entry.id===refused)).toMatchObject({field_id:null,intake:{state:"rejected",target:{group_id:"c"}}});
    const placed=()=>writeSpecification.mock.calls.at(-1)![1].spec!.experiment!.fields as Record<string,{group_id:string}>;
    expect(placed()[plain.registered[0].fieldId]).toBeUndefined();
    expect(placed()[other.registered[0].fieldId].group_id).toBe("t");
    // An interrupted row of 対照 is not resolved by same-named images that go to 処理; it is by images added to 対照.
    adapter.upload.mockImplementationOnce(async()=>{throw new TypeError("Failed to fetch");});
    await runtime.importFiles([new File([new Uint8Array([9])],"field1-C01.tif")],"automatic",control).catch(()=>undefined);
    const pending=ledger.entries().find(entry=>!entry.field_id&&entry.intake?.state==="pending")!;
    await runtime.importFiles([new File([new Uint8Array([10])],"field1-C01.tif")],"automatic",treated);
    expect(ledger.entries().find(entry=>entry.id===pending.id)?.field_id).toBeNull();
    const resolved=await runtime.importFiles([new File([new Uint8Array([9])],"field1-C01.tif")],"automatic",control);
    expect(ledger.entries().find(entry=>entry.id===pending.id)?.field_id).toBe(resolved.registered[0].fieldId);
    expect(placed()[resolved.registered[0].fieldId].group_id).toBe("c");
  });
  it("images added again after a restart resolve the row their names left pending, so it is not counted as missing",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");const ledger=withLedger(adapter);
    adapter.upload.mockImplementationOnce(async()=>{throw new TypeError("Failed to fetch");});
    await runtime.importFiles(bbbc007().slice(0,2)).catch(()=>undefined);
    const pending=ledger.entries().find(entry=>!entry.field_id)!;
    // A restart: this session no longer holds the files; the researcher chooses the same images again.
    const restarted=createWorkspaceRuntime({adapter:adapter as never,loadPreview:vi.fn(async()=>({workspaceId:"w",title:"fixture",channels:[],fields:[]})) as never,releasePreview:vi.fn(),readSpecification:async()=>({version:0,spec:null}),writeSpecification:vi.fn(async(_id:string,value:import("./use-workspace-runtime").RuntimeSpecification)=>({...value,version:1}))});
    await restarted.load("w");
    adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`));
    const rows=ledger.entries().length;
    const outcome=await restarted.importFiles(bbbc007().slice(0,2));
    expect(outcome.registered).toHaveLength(1);
    expect(ledger.entries()).toHaveLength(rows);
    expect(ledger.entries().find(entry=>entry.id===pending.id)?.field_id).toBe("f-BBBC007-a9");
    expect(restarted.getSnapshot().intakeRows).toEqual([]);
  });
  it("records a folder-relative name too long for a row by its file name, without stopping the addition",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");const ledger=withLedger(adapter);
    adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`));
    const deep=new File([new Uint8Array([50])],"deep_c1.tif");Object.defineProperty(deep,"webkitRelativePath",{value:`${"階層/".repeat(90)}deep_c1.tif`});
    const outcome=await runtime.importFiles([deep,new File([new Uint8Array([51])],"near_c1.tif")]);
    expect(outcome.registered).toHaveLength(2);
    expect(ledger.entries().map(entry=>entry.intake?.names).filter(Boolean)).toEqual(expect.arrayContaining([["deep_c1.tif"],["near_c1.tif"]]));
  });
  it("replaces a refused row in place, removes a row on request, and reports an empty choice",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");const ledger=withLedger(adapter);
    let broken=true;adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{if(broken)throw new ApiError("unsupported_or_invalid_region_image",422);return ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
    const first=await runtime.importFiles(bbbc007().slice(0,2));const entry=first.rejected[0].entry!;
    broken=false;const replaced=await runtime.replaceImport(entry,bbbc007().slice(0,2).map((file,index)=>new File([new Uint8Array([30+index])],file.name)));
    expect(replaced.registered).toHaveLength(1);
    expect(adapter.upload.mock.calls.at(-1)?.[4]).toBe(entry);
    expect(ledger.entries().filter(value=>value.id===entry)).toEqual([expect.objectContaining({field_id:"f-BBBC007-a9",intake:{names:["BBBC007-a9-C01.tif","BBBC007-a9-C02.tif"],state:"registered"}})]);
    broken=true;const refused=await runtime.importFiles([new File([new Uint8Array([8])],"x_c1.tif")]);
    await runtime.cancelImport(refused.rejected[0].entry!);
    expect(runtime.getSnapshot().intakeRows).toEqual([]);
    expect((await runtime.importFiles([])).empty).toBe("nothing");
    const text=await runtime.importFiles([new File(["notes"],"readme.txt")]);
    expect(text).toMatchObject({empty:"no_images",skipped:[{name:"readme.txt"}]});
  });
  it("adds as many images as an experiment has, and writes their rows in groups (I07)",async()=>{
    const {runtime,adapter,loadPreview}=fixture();await runtime.load("w");const ledger=withLedger(adapter);
    const rowsWhenSent:number[]=[];adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{rowsWhenSent.push(ledger.entries().filter(row=>row.intake&&!row.field_id).length);return ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
    // 合成の 1 バイトのファイル: only their number matters here.
    const files=Array.from({length:250},(_,index)=>new File([new Uint8Array([index%256,index>>8])],`view${String(index).padStart(3,"0")}_c1.tif`)),read=loadPreview.mock.calls.length;
    const outcome=await runtime.importFiles(files);
    expect(outcome.registered).toHaveLength(250);expect(outcome.rejected).toEqual([]);
    expect(runtime.getSnapshot().intakeRows).toEqual([]);
    // Each image has its row before it is sent, 25 rows at a time, and the workspace is not read again after each of them.
    expect(adapter.registerImports.mock.calls.map(([,rows])=>rows.length)).toEqual(Array(10).fill(25));
    expect(rowsWhenSent.slice(0,26)).toEqual([...Array.from({length:25},(_,index)=>25-index),25]);
    expect(loadPreview.mock.calls.length-read).toBeLessThanOrEqual(2);
  });
  it("stops at a full disk, says it once, and keeps what was registered (I07)",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");const ledger=withLedger(adapter);
    let sent=0;adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{if(++sent===3)throw new ApiError("disk_full",413);return ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
    const files=Array.from({length:8},(_,index)=>new File([new Uint8Array([index])],`view${index}_c1.tif`));
    const stopped=await runtime.importFiles(files).catch(error=>error) as IntakeInterrupted;
    expect(stopped).toBeInstanceOf(IntakeInterrupted);expect(stopped.message).toMatch(/^ディスクの空きが足りません。/);
    expect(stopped.outcome.registered.map(item=>item.names[0])).toEqual(["view0_c1.tif","view1_c1.tif"]);expect(stopped.outcome.rejected).toEqual([]);
    expect(adapter.upload).toHaveBeenCalledTimes(3);
    // The image the disk refused keeps its row; those not sent have none, and all of them stay in the list of chosen files.
    expect(ledger.entries().filter(row=>row.intake&&!row.field_id).map(row=>row.intake)).toEqual([{names:["view2_c1.tif"],state:"pending"}]);
  });
  it("refuses a field above the size limit without sending it, and sends the other fields",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");const ledger=withLedger(adapter);
    adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`));
    const large=new File([new Uint8Array([4])],"large_c1.tif");Object.defineProperty(large,"size",{value:257*1024*1024});
    const outcome=await runtime.importFiles([large,new File([new Uint8Array([5])],"small_c1.tif")]);
    expect(outcome.rejected).toEqual([{entry:expect.any(String),names:["large_c1.tif"],code:"field_upload_limit"}]);
    expect(outcome.registered.map(item=>item.names)).toEqual([["small_c1.tif"]]);
    expect(adapter.upload).toHaveBeenCalledTimes(1);
  });
  it("names a file that can no longer be read and registers the others (code review of #303)",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");const ledger=withLedger(adapter);
    adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`));
    const gone=new File([new Uint8Array([60])],"gone_c1.tif");Object.defineProperty(gone,"arrayBuffer",{value:async()=>{throw new DOMException("gone","NotReadableError");}});
    const outcome=await runtime.importFiles([gone,new File([new Uint8Array([61])],"kept_c1.tif")]);
    expect(outcome.registered.map(item=>item.names)).toEqual([["kept_c1.tif"]]);
    expect(outcome.rejected).toEqual([{entry:null,names:["gone_c1.tif"],code:"file_unreadable"}]);
  });
  it("continues and applies no answer of the workspace that was open before (code review of #303)",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");
    const first=await runtime.requestProposal("DRAQ を核染色にする","f1");
    expect(runtime.canApply(first.message.id)).toBe(true);
    await runtime.load("w2");
    expect(runtime.canApply(first.message.id)).toBe(false);
    adapter.draft.mockImplementationOnce(async()=>({proposal:null,message:{...message("next"),applicable:false}}) as never);
    await runtime.requestProposal("正常な全視野の核を数えて","f1");
    expect((adapter.draft.mock.calls.at(-1) as unknown[]|undefined)?.[3]).toMatchObject({previous_goal:"",previous_proposal:null});
  });
  it("keeps the conversation per workspace, applies only on request, never applies a refused answer, and continues from the last applicable one (#284 W2)",async()=>{
    const {runtime,adapter,writeSpecification}=fixture();
    const saved=[{...message("old"),text:"前の質問",reply:"前の回答"}];
    adapter.listMessages.mockResolvedValueOnce(saved);
    await runtime.load("w");
    expect(runtime.getSnapshot().messages).toEqual(saved);
    // A saved answer is shown but cannot be applied without sending it again (no model call: answered from the record).
    expect(runtime.canApply("old")).toBe(false);
    const writes=writeSpecification.mock.calls.length,settings=runtime.getSnapshot().settings;
    const first=await runtime.requestProposal("DRAQ を核染色にする","f1");
    expect(adapter.run).not.toHaveBeenCalled();expect(runtime.getSnapshot().settings).toEqual(settings);expect(writeSpecification.mock.calls.length).toBeLessThanOrEqual(writes+1);
    expect(runtime.canApply(first.message.id)).toBe(true);
    // A refused answer is shown with its reasons; its settings are never applied.
    const refused={...message("refused"),applicable:false,reasons:["proposal_channels_mismatch"],reply:"ch1 は DRAQ"};
    adapter.draft.mockResolvedValueOnce({proposal:null,message:refused} as never);
    await runtime.requestProposal("チャンネル名を教えて。まだ測定しない","f1");
    expect(runtime.canApply("refused")).toBe(false);
    await expect(runtime.applyAnswer("refused",true,"f1")).rejects.toThrow("再送");
    expect(adapter.run).not.toHaveBeenCalled();
    // The next message continues from the last applicable answer and the message that produced it.
    adapter.draft.mockImplementationOnce(async()=>({proposal:null,message:{...message("next"),applicable:false}}) as never);
    await runtime.requestProposal("正常な全視野の核を数えて","f1");
    expect((adapter.draft.mock.calls.at(-1) as unknown[]|undefined)?.[3]).toMatchObject({previous_goal:"DRAQ を核染色にする",previous_proposal:expect.objectContaining({recipe:"nuclear-intensity"})});
    expect(runtime.getSnapshot().messages.map(value=>value.id)).toEqual(["old","m1","refused","next"]);
    // Applying is the researcher's action and is recorded on the message.
    await runtime.applyAnswer(first.message.id,false,"f1");
    expect(adapter.recordEffect).toHaveBeenCalledWith("w","m1","settings");expect(adapter.run).not.toHaveBeenCalled();
    expect(runtime.getSnapshot().messages.find(value=>value.id==="m1")?.effect).toBe("settings");
    // A failed request re-reads the record, so the failed message shows its reasons.
    const failed={...message("failed"),state:"failed" as const,applicable:null,reasons:["proposal_shape_invalid"]};
    adapter.draft.mockRejectedValueOnce(new ApiError("proposal_rejected",502,["proposal_shape_invalid"]));
    adapter.listMessages.mockResolvedValueOnce([...runtime.getSnapshot().messages,failed]);
    await expect(runtime.requestProposal("x","f1")).rejects.toMatchObject({reasons:["proposal_shape_invalid"]});
    expect(runtime.getSnapshot().messages.at(-1)).toEqual(failed);
    // Another workspace starts with no conversation and no previous answer.
    runtime.newWorkspace();
    expect(runtime.getSnapshot().messages).toEqual([]);expect(runtime.canApply("m1")).toBe(false);
  });
  it("leaves no 準備中 behind when the request does not start (#284 W8)",async()=>{
    const {runtime,adapter,writeSpecification}=fixture();
    const startWorkspaceRun=vi.fn();
    Object.assign(adapter,{startWorkspaceRun,waitWorkspaceRun:vi.fn(),acceptWorkspaceRun:vi.fn(),currentRun:vi.fn(async()=>undefined)});
    await runtime.load("w");
    // The settings changed, so the run saves them first; that save meets no connection.
    runtime.setSettings(previous=>({...previous,nuclearProbability:.4}));
    writeSpecification.mockRejectedValueOnce(new Error("offline"));
    await expect(runtime.run("nuclei")).rejects.toThrow("offline");
    expect(startWorkspaceRun).not.toHaveBeenCalled();
    expect(runtime.getSnapshot().progress).toEqual({});
  });
  it("measures in fields, adopts the fields that succeeded when another fails, and marks the failed one (#284 W8)",async()=>{
    const {runtime,adapter,recipe,loadPreview}=fixture();
    const preview=loadPreview.getMockImplementation()!;
    loadPreview.mockImplementation(async(...args:Parameters<typeof preview>)=>{const value=await preview(...args);return {...value,fields:[value.fields[0],{...value.fields[0],id:"f2",label:"View 2"}]};});
    const restore=adapter.restore.getMockImplementation()!;
    adapter.restore.mockImplementation(async(...args:Parameters<typeof restore>)=>{const value=await restore(...args);return {...value,fields:[...value.fields,{...value.fields[0],id:"f2"}],selection:{version:1,entries:[...value.selection.entries,{id:"f2",field_id:"f2",revision_id:null}]}} as unknown as typeof value;});
    type Run=import("./api-adapter").WorkspaceRun;type Step=Run["steps"][number];
    const step=(field_id:string,state:Step["state"],extra:Partial<Step>={}):Step=>({field_id,target:"nuclei",state,revision_id:state==="failed"?null:`rev-${field_id}`,job_id:null,recipe:state==="failed"?null:recipe,error:state==="failed"?"field_image_unreadable":null,...extra});
    const first:Run={id:"both",workspace_id:"w",spec_version:1,target:"nuclei",state:"failed",created:1,updated:1,steps:[step("f1","succeeded"),step("f2","failed")]};
    const again:Run={...first,id:"f1-only",state:"succeeded",steps:[step("f1","reused")]};
    const seen:Array<Record<string,string>>=[];
    const startWorkspaceRun=vi.fn(async(_w:string,body:{field_ids:string[]})=>body.field_ids.length===2?{...first,state:"running" as const,steps:[step("f1","queued"),step("f2","pending")]}:again);
    const waitWorkspaceRun=vi.fn(async(_w:string,id:string,onState?:(run:Run)=>void)=>{const run=id==="both"?first:again;if(id==="both"){onState?.({...run,state:"running",steps:[step("f1","succeeded"),step("f2","running",{started:1})]});seen.push({...runtime.getSnapshot().progress});}return run;});
    const acceptWorkspaceRun=vi.fn(async()=>({...again,state:"adopted" as const}));
    Object.assign(adapter,{startWorkspaceRun,waitWorkspaceRun,acceptWorkspaceRun,currentRun:vi.fn(async()=>undefined),readResult:vi.fn(async(revision:string,field:string)=>result(revision,field))});
    await runtime.load("w");
    await runtime.run("nuclei");
    // While running, each field has its own state and the header counts fields (not field × target steps).
    expect(seen[0]).toEqual({f1:"候補を確認",f2:"検出中"});
    expect(startWorkspaceRun.mock.calls.map(call=>call[1].field_ids)).toEqual([["f1","f2"],["f1"]]);
    expect(acceptWorkspaceRun).toHaveBeenCalledWith("w","f1-only");
    expect(runtime.getSnapshot().progress).toEqual({f2:"失敗"});
    expect(runtime.getSnapshot().error).toContain("View 2");
    // After a reload, the newest run of these settings is the adopted one: the older, failed run's candidates are not
    // read back over the adopted field (it would look like a candidate to adopt again).
    const readResult=vi.fn(async(revision:string,field:string)=>result(revision,field));
    Object.assign(adapter,{readResult,currentRun:vi.fn(async()=>({...again,state:"adopted" as const,created:2}))});
    await runtime.reload();
    expect(readResult).not.toHaveBeenCalled();
    expect(Object.values(runtime.getSnapshot().progress)).not.toContain("候補を確認");
  });
  it("shows each field's result as its step finishes, the field on screen first, and reads nothing twice (#317 A2, A4)",async()=>{
    const {runtime,adapter,recipe,loadPreview}=fixture(false);
    const preview=loadPreview.getMockImplementation()!;
    loadPreview.mockImplementation(async(...args:Parameters<typeof preview>)=>{const value=await preview(...args);return {...value,fields:[value.fields[0],{...value.fields[0],id:"f2",label:"View 2"}]};});
    const restore=adapter.restore.getMockImplementation()!;
    adapter.restore.mockImplementation(async(...args:Parameters<typeof restore>)=>{const value=await restore(...args);return {...value,fields:[...value.fields,{...value.fields[0],id:"f2"}],selection:{version:1,entries:[...value.selection.entries,{id:"f2",field_id:"f2",revision_id:null}]}} as unknown as typeof value;});
    type Run=import("./api-adapter").WorkspaceRun;type Step=Run["steps"][number];
    const step=(field_id:string,state:Step["state"],extra:Partial<Step>={}):Step=>({field_id,target:"nuclei",state,revision_id:`rev-${field_id}`,job_id:null,recipe,error:null,...extra});
    const done:Run={id:"run",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[step("f1","succeeded"),step("f2","succeeded")]};
    const during:Array<{operation:string;stages:Record<string,string>;f2:boolean}>=[];
    const readResult=vi.fn(async(revision:string,field:string)=>result(revision,field));
    const waitWorkspaceRun=vi.fn(async(_w:string,_id:string,onState?:(run:Run)=>void)=>{
      // f2's step has finished while f1's is still running: f2 is shown before the run ends.
      onState?.({...done,state:"running",steps:[step("f1","running",{started:Date.now()/1000}),step("f2","succeeded")]});
      await vi.waitFor(()=>expect(runtime.candidateResult("f2","nuclei")?.revision).toBe("rev-f2"));
      const snapshot=runtime.getSnapshot();during.push({operation:snapshot.operation,stages:snapshot.stages,f2:!!runtime.candidateResult("f2","nuclei")});
      onState?.({...done,state:"running"});
      return done;});
    const acceptWorkspaceRun=vi.fn(async()=>({...done,state:"adopted" as const}));
    Object.assign(adapter,{startWorkspaceRun:vi.fn(async()=>({...done,state:"queued" as const,steps:[step("f1","queued"),step("f2","queued")]})),waitWorkspaceRun,acceptWorkspaceRun,currentRun:vi.fn(async()=>undefined),readResult});
    await runtime.load("w");
    runtime.showFields(["f2"]);
    readResult.mockClear();loadPreview.mockClear();
    await runtime.run("nuclei");
    expect(during).toEqual([{operation:"核を検出中 · 1/2 視野",stages:{f1:"核を検出中"},f2:true}]);
    // Each finished step is read once: while the run goes on, and not again when it ends or after adoption.
    expect(readResult.mock.calls.map(call=>call[1])).toEqual(["f2","f1"]);
    expect(acceptWorkspaceRun).toHaveBeenCalledWith("w","run");
    // The worker runs the field on screen first.
    expect((adapter as unknown as {startWorkspaceRun:{mock:{calls:Array<[string,{field_ids:string[]}]>}}}).startWorkspaceRun.mock.calls[0][1].field_ids).toEqual(["f2","f1"]);
    expect(runtime.getSnapshot().stages).toEqual({});
    // The reload after adoption reads the adopted results from what was already read.
    const read=(loadPreview.mock.calls.at(-1) as unknown as [string,undefined,{read:(revision:string,field:string)=>Promise<SavedResult>}])[2].read;
    expect((await read("rev-f1","f1")).revision).toBe("rev-f1");
    expect(readResult).toHaveBeenCalledTimes(2);
  });
  it("saves the measure the image shows apart from the declaration, and keeps candidates adoptable (#317 B6)",async()=>{
    const {runtime,writeSpecification}=fixture();await runtime.load("w");runtime.setSettings(value=>({...value,nuclearProbability:.7}));
    await runtime.preview("f1","nuclei");
    const candidate=runtime.candidateResult("f1","nuclei");expect(candidate).toBeDefined();
    const request={version:"1.0.0" as const,metric:"nucleolar_area_fraction",region_set_id:"nucleoplasm" as const,channel_id:null};
    await runtime.requestMetric(request);
    expect(writeSpecification.mock.calls.at(-1)![1].spec).toMatchObject({requested_metric:request});
    expect(writeSpecification.mock.calls.at(-1)![1].spec).not.toHaveProperty("primary_outcome");
    expect(runtime.requestedMetric()).toEqual(request);
    expect(runtime.candidateResult("f1","nuclei")).toBe(candidate);
    // The same request writes nothing; the saved one is read back after a reload.
    const writes=writeSpecification.mock.calls.length;
    await runtime.requestMetric({...request});expect(writeSpecification).toHaveBeenCalledTimes(writes);
    await runtime.reload();expect(runtime.requestedMetric()).toEqual(request);
  });
  it("never refuses what the researcher does while the chosen measure is saved by itself",async()=>{
    const {runtime,adapter,writeSpecification}=fixture();await runtime.load("w");
    const area={version:"1.0.0" as const,metric:"area_px",region_set_id:"nuclei" as const,channel_id:null},mean={...area,metric:"mean",channel_id:"c4"};
    // Every save of the settings starts from the version the last one wrote, and takes a while.
    let version=0,writing=0,release:()=>void=()=>undefined;const write=writeSpecification.getMockImplementation()!;
    writeSpecification.mockImplementation(async(id,value)=>{
      expect(++writing).toBe(1);expect(value.version).toBe(version);
      await new Promise<void>(resolve=>{release=resolve;});writing--;const saved=await write(id,value);version=saved.version;return saved;
    });
    const measure=runtime.requestMetric(area);await vi.waitFor(()=>expect(writeSpecification).toHaveBeenCalledTimes(1));
    // No operation is shown and nothing on screen closes; the edit and a second choice wait for the write by themselves.
    expect(runtime.getSnapshot()).toMatchObject({busy:false,operation:"",error:""});
    const edited=runtime.editMask("f1","nuclei","corrected","add",[[1,1],[4,1],[4,4]]);void runtime.requestMetric(mean);
    await new Promise(resolve=>setTimeout(resolve,5));expect(adapter.editMask).not.toHaveBeenCalled();
    release();await vi.waitFor(()=>expect(writeSpecification).toHaveBeenCalledTimes(2));release();
    await measure;await edited;
    expect(adapter.editMask).toHaveBeenCalledTimes(1);expect(runtime.getSnapshot()).toMatchObject({busy:false,error:""});
    expect(runtime.specification().spec?.requested_metric).toEqual(mean);
  });
  it("goes on without a save of the measure that gets no answer, and repeats it afterwards",async()=>{
    const {runtime,adapter,writeSpecification}=fixture();await runtime.load("w");
    const area={version:"1.0.0" as const,metric:"area_px",region_set_id:"nuclei" as const,channel_id:null},write=writeSpecification.getMockImplementation()!;
    let release:()=>void=()=>undefined;
    writeSpecification.mockImplementationOnce(async(id,value)=>{await new Promise<void>(resolve=>{release=resolve;});return write(id,value);});
    vi.useFakeTimers();
    try{
      void runtime.requestMetric(area);await vi.waitFor(()=>expect(writeSpecification).toHaveBeenCalledTimes(1));
      expect(runtime.saving).toBe(true);
      const edited=runtime.editMask("f1","nuclei","corrected","add",[[1,1],[4,1],[4,4]]);
      await vi.advanceTimersByTimeAsync(1000);expect(adapter.editMask).not.toHaveBeenCalled();expect(runtime.getSnapshot()).toMatchObject({busy:false,operation:"表示する指標を保存中"});
      await vi.advanceTimersByTimeAsync(10_000);await edited;expect(adapter.editMask).toHaveBeenCalledTimes(1);
    }finally{vi.useRealTimers();}
    await vi.waitFor(()=>expect(runtime.specification()).toMatchObject({version:1,spec:{requested_metric:area}}));expect(writeSpecification).toHaveBeenCalledTimes(2);
    // An answer that comes after all changes nothing any more (more in measure-saving.test.ts).
    release();await new Promise(resolve=>setTimeout(resolve,5));
    expect(runtime.specification().version).toBe(1);expect(runtime.getSnapshot()).toMatchObject({busy:false,operation:"",error:""});
  });
  it("saves the measure after the next action when its own save failed",async()=>{
    const {runtime,writeSpecification}=fixture();await runtime.load("w");
    const area={version:"1.0.0" as const,metric:"area_px",region_set_id:"nuclei" as const,channel_id:null};
    writeSpecification.mockRejectedValueOnce(new Error("保存できませんでした。"));
    await runtime.requestMetric(area);expect(runtime.getSnapshot().error).toBe("保存できませんでした。");
    await runtime.editMask("f1","nuclei","corrected","add",[[1,1],[4,1],[4,4]]);
    await vi.waitFor(()=>expect(runtime.specification().spec?.requested_metric).toEqual(area));
  });
  it("writes a measure chosen on a screen that is being replaced into neither workspace",async()=>{
    const {runtime,writeSpecification}=fixture(),area={version:"1.0.0" as const,metric:"area_px",region_set_id:"nuclei" as const,channel_id:null};await runtime.load("w");
    const opening=runtime.load("other").catch(()=>undefined);await runtime.requestMetric(area);await opening;await new Promise(resolve=>setTimeout(resolve,5));
    expect(writeSpecification).not.toHaveBeenCalled();
  });
  it("saves a measure that was chosen while the workspace was opening",async()=>{
    const {runtime,writeSpecification}=fixture(),area={version:"1.0.0" as const,metric:"area_px",region_set_id:"nuclei" as const,channel_id:null};
    const opening=runtime.load("w");await runtime.requestMetric(area);expect(writeSpecification).not.toHaveBeenCalled();
    await opening;await vi.waitFor(()=>expect(runtime.specification().spec?.requested_metric).toEqual(area));
  });
  it("goes on when the measure chosen while the workspace was opening is the saved one",async()=>{
    const {runtime,adapter,writeSpecification}=fixture(),area={version:"1.0.0" as const,metric:"area_px",region_set_id:"nuclei" as const,channel_id:null};
    await runtime.load("w");await runtime.requestMetric(area);const writes=writeSpecification.mock.calls.length;
    runtime.newWorkspace();const opening=runtime.load("w");await runtime.requestMetric(area);await opening;
    await runtime.editMask("f1","nuclei","corrected","add",[[1,1],[4,1],[4,4]]);
    expect(adapter.editMask).toHaveBeenCalledTimes(1);expect(writeSpecification).toHaveBeenCalledTimes(writes);
  });
  it("a new workspace opened while the measure is saved keeps nothing of the one before",async()=>{
    const {runtime,writeSpecification}=fixture();await runtime.load("w");
    let release:()=>void=()=>undefined;const write=writeSpecification.getMockImplementation()!;
    writeSpecification.mockImplementation(async(id,value)=>{await new Promise<void>(resolve=>{release=resolve;});return write(id,value);});
    const saved=runtime.requestMetric({version:"1.0.0",metric:"area_px",region_set_id:"nuclei",channel_id:null});
    await vi.waitFor(()=>expect(writeSpecification).toHaveBeenCalledTimes(1));runtime.newWorkspace();release();await saved;
    expect(runtime.specification()).toEqual({version:0,spec:null});expect(runtime.requestedMetric()).toBeNull();expect(runtime.getSnapshot()).toMatchObject({busy:false,error:""});
  });
  it("shows the measure an applied proposal asks for (#317 B6)",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");
    const original=await adapter.draft();
    adapter.draft.mockResolvedValueOnce({...original,proposal:{...original.proposal,draft:{...original.proposal.draft,metrics:[{metric:"mean_raw",channel:"c4",region:"nucleus"}]}}} as never);
    await ask(runtime,"核の平均輝度","f1",false);
    expect(runtime.requestedMetric()).toEqual({version:"1.0.0",metric:"mean",region_set_id:"nuclei",channel_id:"c4"});
    expect(runtime.specification().spec?.requested_metric).toEqual(runtime.requestedMetric());
    await runtime.undoProposal();expect(runtime.requestedMetric()).toBeNull();
  });
  it("keeps following a run while the connection is lost for a moment, and reports a longer loss",async()=>{
    const {createApiAdapter}=await import("./api-adapter");
    const run={id:"r",state:"succeeded",steps:[]};let calls=0;
    const request=vi.fn(async()=>{if(++calls<=2)throw new TypeError("Failed to fetch");return run;});
    const adapter=createApiAdapter({request:request as never,wait:async()=>{}});
    const retries:number[]=[];
    expect(await adapter.waitWorkspaceRun("w","r",undefined,attempt=>retries.push(attempt))).toEqual(run);
    expect(retries).toEqual([1,2]);
    const lost=createApiAdapter({request:vi.fn(async()=>{throw new TypeError("Failed to fetch");}) as never,wait:async()=>{}});
    await expect(lost.waitWorkspaceRun("w","r")).rejects.toThrow("Failed to fetch");
    const refused=createApiAdapter({request:vi.fn(async()=>{throw new ApiError("workspace_not_found",404);}) as never,wait:async()=>{}});
    await expect(refused.waitWorkspaceRun("w","r",undefined,()=>{throw new Error("not retried");})).rejects.toMatchObject({code:"workspace_not_found"});
  });
  it("retains separate file identities when later images have the same filename",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");
    await runtime.importFiles([new File([new Uint8Array([1])],"view_c4.tif")]);
    await runtime.importFiles([new File([new Uint8Array([2])],"view_c4.tif")]);
    expect(adapter.upload).toHaveBeenCalledTimes(2);expect(adapter.draft).not.toHaveBeenCalled();expect(adapter.run).not.toHaveBeenCalled();
  });
  it("allows a text-only consultation in a new workspace without analysis",async()=>{
    const {runtime,adapter}=fixture();runtime.newWorkspace();adapter.getChannelAssignments.mockResolvedValue({version:0,assignments:[]});await ask(runtime,"Plan an experiment");
    expect(adapter.create).toHaveBeenCalledTimes(1);expect(adapter.draft).toHaveBeenCalledTimes(1);expect(adapter.run).not.toHaveBeenCalled();expect(runtime.specification()).toMatchObject({version:2,spec:{processing:null,metrics:[],statistics:{method:{kind:"descriptive"}},channel_assignment_version:0}});expect(runtime.canUndoProposal()).toBe(true);
  });
  it("persists manual settings with channel identity and reloads the same specification",async()=>{
    const {runtime}=fixture();await runtime.load("w");runtime.setSettings(value=>({...value,nuclearProbability:.71}));
    await runtime.saveSettings("nuclei");expect(runtime.specification()).toMatchObject({version:1,spec:{target:"nuclei",channel_assignment_version:1,settings:{nuclearProbability:.71},measurement:{mode:"raw_intensity"}}});
    runtime.setSettings(value=>({...value,nuclearProbability:.2}));await runtime.reload();expect(runtime.getSnapshot().settings.nuclearProbability).toBe(.71);
  });
  it("blocks stale cross-tab assignments before analysis submission",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");adapter.getChannelAssignments.mockResolvedValue({version:2,assignments:[]});
    await expect(runtime.run("nuclei","f1")).rejects.toThrow("染色設定");expect(adapter.run).not.toHaveBeenCalled();
  });  it("compares every detector field and ignores object property ordering",()=>{
    const recipe=runtimeRecipe("nuclei",nuclear,defaultRuntimeSettings(),{},null);
    expect(sameRuntimeRecipe(recipe,{...recipe,detector:{...recipe.detector!,nms:.1}} as Recipe)).toBe(false);
    expect(sameRuntimeRecipe(recipe,Object.fromEntries(Object.entries(recipe).reverse()) as unknown as Recipe)).toBe(true);
  });
  it("treats the API's null nucleolar parent of a nucleolar recipe as the omitted client field",()=>{
    const recipe={...runtimeRecipe("nuclei",nuclear,defaultRuntimeSettings(),{},null),region_set_id:"nucleoli"} as Recipe;
    expect(sameRuntimeRecipe({...recipe,nucleolar_revision_id:null} as unknown as Recipe,recipe)).toBe(true);
    expect(sameRuntimeRecipe({...recipe,nucleolar_revision_id:"r2"},recipe)).toBe(false);
  });
});
describe("connection loss and reconnection (#284 W9)",()=>{
  const singleDesign={version:"1.0.0",layout:"single",control_group_id:null,independence_confirmed:false,groups:[{id:"g",label:"条件"}],runs:[{id:"r1",label:"実験回1"}],fields:{}};
  const withDesign=()=>fixture(true,{version:1,spec:{channel_assignment_version:1,target:"nuclei",settings:defaultRuntimeSettings(),processing:null,measurement:null,experiment:singleDesign as never}});
  const target={run_id:"r1",group_id:"g",sample:null};
  const unreachable=()=>new ApiError("api_unreachable",0);
  const placed=(writeSpecification:ReturnType<typeof fixture>["writeSpecification"])=>Object.keys(writeSpecification.mock.calls.at(-1)?.[1].spec!.experiment!.fields??{}).sort();
  it("unsent: the row stays pending with its names, and reconnecting re-reads it without sending anything",async()=>{
    const {runtime,adapter,writeSpecification}=withDesign();await runtime.load("w");const ledger=withLedger(adapter);
    let calls=0;adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{if(++calls===2)throw unreachable();return ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
    const failure=await runtime.importFiles(bbbc007(),"automatic",target).catch((error:unknown)=>error);
    expect(failure).toBeInstanceOf(IntakeInterrupted);
    // The connection failure reads as one, not as the browser's "Failed to fetch".
    expect(runtime.getSnapshot().error).toBe("APIに接続できません。解析サーバーの起動と接続先を確認してください。");
    const sent=adapter.upload.mock.calls.length;
    await runtime.reconnected();
    expect(adapter.upload).toHaveBeenCalledTimes(sent);
    expect(runtime.getSnapshot().intakeRows).toEqual([expect.objectContaining({state:"pending",names:["BBBC007-f9620-C01.tif","BBBC007-f9620-C02.tif"]})]);
    expect(placed(writeSpecification)).toEqual(["f-BBBC007-a9"]);
    expect(runtime.getSnapshot().error).toBe("");
  });
  it("answer lost after sending: reconnecting shows the row as registered and places it, with no second upload",async()=>{
    const {runtime,adapter,writeSpecification}=withDesign();await runtime.load("w");const ledger=withLedger(adapter);
    let calls=0;adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{const saved=ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);if(++calls===2)throw unreachable();return saved;});
    await runtime.importFiles(bbbc007(),"automatic",target).catch(()=>undefined);
    await runtime.reconnected();
    expect(runtime.getSnapshot().intakeRows).toEqual([]);
    expect(placed(writeSpecification)).toEqual(["f-BBBC007-a9","f-BBBC007-f9620"]);
    expect(adapter.upload).toHaveBeenCalledTimes(2);
    expect(ledger.entries().filter(entry=>entry.field_id?.startsWith("f-BBBC007"))).toHaveLength(2);
  });
  it("reconnected: choosing the same images again for the pending row sends them under that row, so the record does not grow",async()=>{
    const {runtime,adapter,writeSpecification}=withDesign();await runtime.load("w");const ledger=withLedger(adapter);
    let down=true;adapter.upload.mockImplementation(async(_workspace,field,_channels,_files,entry)=>{if(down&&field.key.includes("f9620"))throw unreachable();return ledger.accept(entry!,`f-${field.key.split("/").at(-1)}`);});
    await runtime.importFiles(bbbc007(),"automatic",target).catch(()=>undefined);
    const pending=ledger.entries().find(entry=>!entry.field_id)!,rows=ledger.entries().length;
    down=false;await runtime.reconnected();
    // The same bytes as the files this session still holds for the row: not "same content" as themselves.
    const replaced=await runtime.replaceImport(pending.id,bbbc007().slice(2));
    expect(replaced.duplicates).toEqual([]);expect(replaced.registered).toHaveLength(1);
    expect(adapter.upload.mock.calls.filter(call=>call[4]===pending.id)).toHaveLength(2);
    expect(ledger.entries()).toHaveLength(rows);
    expect(ledger.entries().find(entry=>entry.id===pending.id)?.field_id).toBe("f-BBBC007-f9620");
    expect(placed(writeSpecification)).toEqual(["f-BBBC007-a9","f-BBBC007-f9620"]);
  });
  it.each([
    ["an ended session that a new session did not resolve (401)",new ApiError("session_required",401)],
    ["the wrong origin (403)",new ApiError("local_origin_required",403)],
  ])("%s interrupts the addition; the rows stay pending, never refused as images",async(_label,error)=>{
    const {runtime,adapter}=withDesign();await runtime.load("w");const ledger=withLedger(adapter);
    adapter.upload.mockImplementation(async()=>{throw error;});
    const failure=await runtime.importFiles(bbbc007().slice(0,2),"automatic",target).catch((value:unknown)=>value);
    expect(failure).toBeInstanceOf(IntakeInterrupted);
    expect((failure as IntakeInterrupted).outcome.rejected).toEqual([]);
    expect(ledger.entries().find(entry=>!entry.field_id)?.intake).toMatchObject({state:"pending",names:["BBBC007-a9-C01.tif","BBBC007-a9-C02.tif"]});
    expect(adapter.recordImport).not.toHaveBeenCalled();
    expect(adapter.upload).toHaveBeenCalledTimes(1); // the runtime never repeats it; the API client retries a 401 once
  });
  it("opens the workspace when the first load met no answer",async()=>{
    const {runtime,adapter}=fixture();
    adapter.restore.mockRejectedValueOnce(unreachable());
    await expect(runtime.load("w")).rejects.toMatchObject({code:"api_unreachable"});
    await runtime.reconnected();
    expect(runtime.getSnapshot().data?.workspaceId).toBe("w");
    expect(runtime.getSnapshot().error).toBe("");
  });
  it("reconnected: a new workspace started after a saved one is not replaced by the saved one (automated review)",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");
    runtime.newWorkspace();
    // The first addition met no answer: the message of that failure does not outlive the reconnection.
    adapter.create.mockRejectedValueOnce(unreachable());
    await runtime.importFiles(bbbc007().slice(0,2)).catch(()=>undefined);
    expect(runtime.getSnapshot().error).not.toBe("");
    const reads=adapter.restore.mock.calls.length;
    await runtime.reconnected();
    expect(runtime.getSnapshot().data?.workspaceId).toBe("");
    expect(adapter.restore).toHaveBeenCalledTimes(reads);
    expect(runtime.getSnapshot().error).toBe("");
  });
  it("recordRefused records a name too long for a row by its file name (code review of #303)",async()=>{
    const {runtime,adapter}=withDesign();await runtime.load("w");const ledger=withLedger(adapter);
    await runtime.recordRefused([{names:[`${"階層/".repeat(90)}deep_c1.tif`],code:"unsupported_or_invalid_region_image",target:null}]);
    expect(ledger.entries().filter(entry=>entry.intake).map(entry=>entry.intake!.names)).toEqual([["deep_c1.tif"]]);
  });
  it("recordRefused saves a row for every file, however many, in one write",async()=>{
    const {runtime,adapter}=withDesign();await runtime.load("w");const ledger=withLedger(adapter);
    const refused=(name:string)=>({names:[name],code:"unsupported_or_invalid_region_image",target:null});
    await runtime.recordRefused(Array.from({length:130},(_,index)=>refused(`${index}_c1.tif`)));
    expect(adapter.recordRefusals).toHaveBeenCalledTimes(1);
    const rows=ledger.entries().filter(entry=>entry.intake).map(entry=>entry.intake);
    expect(rows).toHaveLength(130);expect(rows[129]).toEqual({names:["129_c1.tif"],state:"rejected",stage:"inspect",code:"unsupported_or_invalid_region_image"});
    await runtime.recordRefused([]);expect(adapter.recordRefusals).toHaveBeenCalledTimes(1);
  });
});
describe("the kind of request (#284 W7)",()=>{
  type Draft=ValidatedProposal["draft"];
  async function answered(intent:Draft["intent"],extra:Partial<Draft>={},links:Array<{token:string;field_id:string}>=[]){
    const context=fixture();await context.runtime.load("w");
    const base=(await (context.adapter.draft.getMockImplementation() as unknown as ()=>Promise<{proposal:ValidatedProposal}>)()).proposal;
    const proposal={...base,draft:{...base.draft,intent,...extra}};
    context.adapter.draft.mockResolvedValueOnce({proposal,message:message(`m-${intent}`),fields:links} as never);
    const settings=context.runtime.getSnapshot().settings,writes=context.writeSpecification.mock.calls.length;
    const response=await context.runtime.requestProposal("依頼","f1");
    return {...context,response,settings,writes};
  }
  it.each(["answer","settings","run"] as const)("an answer of intent %s changes no setting and runs nothing until the researcher acts",async intent=>{
    const {runtime,adapter,response,settings,writes,writeSpecification}=await answered(intent,{scope:intent==="run"?"all":null});
    expect(adapter.run).not.toHaveBeenCalled();expect(adapter.recordEffect).not.toHaveBeenCalled();
    expect(runtime.getSnapshot().settings).toEqual(settings);expect(runtime.getSnapshot().proposal).toBeNull();
    // Sending saves the current specification at most once, as before (#284 W2); the answer adds nothing to it.
    expect(writeSpecification.mock.calls.length).toBeLessThanOrEqual(writes+1);
    const id=response.message.id;
    expect(runtime.answerOf(id)?.intent).toBe(intent);
    // The actions follow the intent: none for a question, 「設定を適用」 for settings, 「適用して実行」 for a run.
    expect([runtime.canApply(id),runtime.canTry(id),runtime.canRun(id,"f1")]).toEqual(
      intent==="answer"?[false,false,false]:intent==="settings"?[true,false,false]:[true,false,true]);
  });
  it("runs a run request only from 「適用して実行」, as candidates on its target fields",async()=>{
    const {runtime,adapter,response}=await answered("run",{scope:"selected"});
    expect(runtime.runTargets(response.message.id,"f1")).toEqual({scope:"selected",fields:[{id:"f1",label:"View"}],excluded:0});
    expect(runtime.runTargets(response.message.id,undefined)?.fields).toEqual([]);
    await runtime.runAnswer(response.message.id,"f1");
    expect(adapter.run).toHaveBeenCalledTimes(1);expect(adapter.run.mock.calls[0][1]).toBe("f1");
    // Candidates only: adopting them stays the researcher's.
    expect(adapter.run.mock.calls[0][5]).toEqual({adopt:false});
    expect(adapter.recordEffect).toHaveBeenCalledWith("w",response.message.id,"run");
  });
  it("records the one nuclear stain an answer names when the researcher applies it (#337), and refuses another channel",async()=>{
    // The Issue's input: DRAQ's stain is known from the file name, its role is not recorded yet.
    const context=fixture();let role:"nuclear"|null=null;
    // GFP has no role either; the answer proposes to leave it unused.
    const channels=()=>[{id:"c4",label:"DRAQ",stain:"DRAQ",role},{id:"c5",label:"GFP",stain:"GFP",role:role?"measure" as const:null}];
    context.loadPreview.mockImplementation(async()=>({workspaceId:"w",title:"fixture",channels:channels(),fields:[{id:"f1",label:"View",width:10,height:10,channels:channels(),previews:{},results:{}}]}) as never);
    const saved:unknown[]=[];
    (context.adapter as unknown as {saveChannelAssignments:unknown}).saveChannelAssignments=vi.fn(async(_workspace:string,body:unknown)=>{saved.push(body);role="nuclear";});
    await context.runtime.load("w");
    const base=(await (context.adapter.draft.getMockImplementation() as unknown as ()=>Promise<{proposal:ValidatedProposal}>)()).proposal;
    const proposal={...base,needs_confirmation:["c4"],draft:{...base.draft,intent:"run" as const,scope:"all" as const,channels:[{token:"c4",stain:"DRAQ",role:"nuclear"},{token:"c5",stain:"GFP",role:"unused"}]}} as ValidatedProposal;
    context.adapter.draft.mockResolvedValueOnce({proposal,message:message("m-run"),fields:[]} as never);
    const {runtime,adapter}=context,id=(await runtime.requestProposal("全視野で核を数えて","f1")).message.id;
    // The stain is shown with the answer; nothing is recorded, applied or run until the researcher acts on it.
    expect(runtime.confirmationOf(id,"f1")).toEqual([{channel:"c4",label:"DRAQ"}]);
    expect([runtime.canApply(id,"f1"),runtime.canRun(id,"f1")]).toEqual([true,true]);
    expect(saved).toEqual([]);expect(adapter.run).not.toHaveBeenCalled();
    await runtime.runAnswer(id,"f1");
    // Only the named channel's role is recorded: GFP is measured, not 未使用 as the answer proposed.
    expect(saved).toEqual([expect.objectContaining({assignments:[{channel_id:"c4",stain:"DRAQ",role:"nuclear"},{channel_id:"c5",stain:"GFP",role:"measure"}]})]);
    expect(runtime.confirmationOf(id,"f1")).toEqual([]);
    expect(adapter.run).toHaveBeenCalledTimes(1);expect(adapter.recordEffect).toHaveBeenCalledWith("w",id,"run");
    await expect(runtime.confirmNuclear(id,"c9","f1")).rejects.toThrow();
  });
  it("saves what the names settle, the stain and the design, and runs nothing by itself (#337)",async()=>{
    // Hoechst's stain is recorded (OME), its role is not; the answer proposes it as the nuclear stain.
    const context=fixture();let role:"nuclear"|null=null;
    const channels=()=>[{id:"c4",label:"Hoechst",stain:"Hoechst",role,stainSource:"ome_metadata" as const},{id:"c5",label:"NPM1",stain:"NPM1",role:role?"measure" as const:null}];
    context.loadPreview.mockImplementation(async()=>({workspaceId:"w",title:"fixture",channels:channels(),fields:[{id:"f1",label:"View",width:10,height:10,channels:channels(),previews:{},results:{}}]}) as never);
    const saved:unknown[]=[];
    (context.adapter as unknown as {saveChannelAssignments:unknown}).saveChannelAssignments=vi.fn(async(_workspace:string,body:unknown)=>{saved.push(body);role="nuclear";});
    await context.runtime.load("w");
    const base=(await (context.adapter.draft.getMockImplementation() as unknown as ()=>Promise<{proposal:ValidatedProposal}>)()).proposal;
    const proposal={...base,needs_confirmation:["c4"],draft:{...base.draft,intent:"run" as const,scope:"all" as const,channels:[{token:"c4",stain:"Hoechst",role:"nuclear"},{token:"c5",stain:"NPM1",role:"measure"}]}} as ValidatedProposal;
    context.adapter.draft.mockResolvedValueOnce({proposal,message:message("m-run"),fields:[]} as never);
    const {runtime,adapter,writeSpecification}=context,id=(await runtime.requestProposal("全視野で核を数えて","f1")).message.id;
    const design={version:"1.0.0",layout:"single",groups:[{id:"group-1",label:"ActD"}],control_group_id:null,runs:[{id:"Rep1",label:"Rep1",performed_on:null,acquired_on:null}],independence_confirmed:false,
      fields:{f1:{group_id:"group-1",run_id:"Rep1",sample:null,acquired_on:null}}} as const;
    await runtime.applySetup({nuclear:[{fieldId:"f1",channel:"c4"}],design:design as never});
    // The stain's role as 染色対応 records it (the other channel is measured), and the design with its runs and groups.
    expect(saved).toEqual([expect.objectContaining({assignments:[{channel_id:"c4",stain:"Hoechst",role:"nuclear"},{channel_id:"c5",stain:"NPM1",role:"measure"}]})]);
    expect(writeSpecification.mock.calls.at(-1)?.[1].spec).toMatchObject({experiment:design});
    expect(runtime.experiment()).toEqual(design);
    // It applies no AI settings and runs nothing; the run follows only from 「適用して実行」.
    expect(adapter.run).not.toHaveBeenCalled();expect(adapter.recordEffect).not.toHaveBeenCalled();
    expect(runtime.canRun(id,"f1")).toBe(true);
    await runtime.runAnswer(id,"f1");
    expect(adapter.run).toHaveBeenCalledTimes(1);expect(adapter.recordEffect).toHaveBeenCalledWith("w",id,"run");
    // A channel the field does not have is refused before anything is saved.
    await expect(runtime.applySetup({nuclear:[{fieldId:"f1",channel:"c9"}],design:null})).rejects.toThrow();
    expect(saved).toHaveLength(1);
  });
  it("shows the results as soon as the images are read, also while a run of before goes on",async()=>{
    const {runtime,adapter,recipe}=fixture();let end:()=>void=()=>undefined;const ended=new Promise<void>(resolve=>{end=resolve;});
    const run=(state:"running"|"cancelled")=>({id:"run",workspace_id:"w",spec_version:0,target:"nuclei",state,created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state,revision_id:null,job_id:null,recipe,error:null}]});
    Object.assign(adapter,{currentRun:vi.fn(async()=>run("running")),waitWorkspaceRun:vi.fn(async()=>{await ended;return run("cancelled");}),startWorkspaceRun:vi.fn()});
    const opening=runtime.load("w");await vi.waitFor(()=>expect((adapter as unknown as {waitWorkspaceRun:{mock:{calls:unknown[]}}}).waitWorkspaceRun.mock.calls).toHaveLength(1));
    expect(runtime.getSnapshot()).toMatchObject({loading:false,busy:true});expect(runtime.currentResult("f1","nuclei")?.revision).toBe("corrected");
    end();await opening;expect(runtime.getSnapshot()).toMatchObject({loading:false,busy:false});
  });
  it("leaves the opening to the last one that started: one left behind reports nothing, not even its end",async()=>{
    const {runtime,loadPreview}=fixture(),read=loadPreview.getMockImplementation()!,open:Array<()=>void>=[];
    loadPreview.mockImplementation(async()=>{await new Promise<void>(resolve=>{open.push(resolve);});return read();});
    const seen:Array<[boolean,string]>=[];
    const first=runtime.load("w");await vi.waitFor(()=>expect(open).toHaveLength(1));
    runtime.dispose();const second=runtime.load("w");await vi.waitFor(()=>expect(open).toHaveLength(2));
    const stop=runtime.subscribe(()=>{const {loading,error}=runtime.getSnapshot();seen.push([loading,error]);});
    open[0]();await first;
    expect(runtime.getSnapshot()).toMatchObject({loading:true,busy:true,error:""});expect(seen.every(([loading,error])=>loading&&!error)).toBe(true);
    open[1]();for(const next of open.slice(2))next();await second;stop();
    expect(runtime.getSnapshot()).toMatchObject({loading:false,busy:false,error:"",data:{workspaceId:"w"}});
  });
  it("says nothing of a run of before for an opening that was left while it asked for it",async()=>{
    const {runtime,adapter,recipe}=fixture(),asked:Array<(run:unknown)=>void>=[];
    Object.assign(adapter,{currentRun:vi.fn(()=>new Promise(resolve=>{asked.push(resolve);})),waitWorkspaceRun:vi.fn(async()=>new Promise(()=>undefined)),startWorkspaceRun:vi.fn()});
    const first=runtime.load("w");await vi.waitFor(()=>expect(asked).toHaveLength(1));
    const second=runtime.load("w");await vi.waitFor(()=>expect(asked).toHaveLength(2));
    asked[0]({id:"run",workspace_id:"w",spec_version:0,target:"nuclei",state:"running",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"running",revision_id:null,job_id:null,recipe,error:null}]});
    await first;expect(runtime.getSnapshot()).toMatchObject({loading:true,busy:true});
    asked[1](null);await second;expect(runtime.getSnapshot()).toMatchObject({loading:false,busy:false});
  });
  it("reads the workspace again when another tab changed it, and only then",async()=>{
    const {runtime,adapter,loadPreview,assignments}=fixture();
    expect(await runtime.lookAgain()).toBe(false);
    await runtime.load("w");const read=()=>loadPreview.mock.calls.length,before=read();
    expect(await runtime.lookAgain()).toBe(false);expect(read()).toBe(before);
    adapter.isSelectionCurrent.mockResolvedValueOnce(false);
    expect(await runtime.lookAgain()).toBe(true);expect(read()).toBe(before+1);
    adapter.getChannelAssignments.mockResolvedValueOnce({...assignments,version:2});
    expect(await runtime.lookAgain()).toBe(true);expect(read()).toBe(before+2);
    // Another operation started meanwhile is not interrupted; the next look finds the change.
    let answer:(value:boolean)=>void=()=>undefined;adapter.isSelectionCurrent.mockImplementationOnce(()=>new Promise(resolve=>{answer=resolve;}));
    const looking=runtime.lookAgain(),running=runtime.saveSettings();
    answer(false);expect(await looking).toBe(false);await running;
  });
  it("waits for the researcher's choice when an answer names several nuclear stains",async()=>{
    const context=fixture();let role:"nuclear"|null=null;
    const channels=()=>[{id:"c4",label:"DRAQ",stain:"DRAQ",role},{id:"c5",label:"DAPI",stain:"DAPI",role:role?"measure" as const:null}];
    context.loadPreview.mockImplementation(async()=>({workspaceId:"w",title:"fixture",channels:channels(),fields:[{id:"f1",label:"View",width:10,height:10,channels:channels(),previews:{},results:{}}]}) as never);
    (context.adapter as unknown as {saveChannelAssignments:unknown}).saveChannelAssignments=vi.fn(async()=>{role="nuclear";});
    await context.runtime.load("w");
    const base=(await (context.adapter.draft.getMockImplementation() as unknown as ()=>Promise<{proposal:ValidatedProposal}>)()).proposal;
    const proposal={...base,needs_confirmation:["c4","c5"],draft:{...base.draft,intent:"settings" as const,channels:[{token:"c4",stain:"DRAQ",role:"nuclear"},{token:"c5",stain:"DAPI",role:"nuclear"}]}} as ValidatedProposal;
    context.adapter.draft.mockResolvedValueOnce({proposal,message:message("m-two"),fields:[]} as never);
    const {runtime}=context,id=(await runtime.requestProposal("核を数えて","f1")).message.id;
    expect(runtime.confirmationOf(id,"f1")).toHaveLength(2);
    expect(runtime.canApply(id,"f1")).toBe(false);
    await runtime.confirmNuclear(id,"c4","f1");
    expect(context.adapter.recordEffect).not.toHaveBeenCalled();
  });
  it("changes the pixel size of measured fields and reads their values again (#337, M-02)",async()=>{
    const {runtime,adapter}=fixture();const setPixelSize=vi.fn(async()=>[]);Object.assign(adapter,{setPixelSize});
    await runtime.load("w");
    await runtime.setPixelSize(["f1"],0.2,0.2);
    expect(setPixelSize).toHaveBeenCalledWith("w",["f1"],0.2,0.2);expect(runtime.getSnapshot().error).toBe("");
  });
  it("judges an answer by the field it was made for, also while a field of other channels is selected",async()=>{
    // f1 holds DRAQ (no role yet); f2 is another acquisition with other channels.
    const context=fixture();let role:"nuclear"|null=null;
    const field=(id:string,channel:{id:string;label:string;stain:string;role:"nuclear"|null})=>({id,label:id,width:10,height:10,channels:[channel],previews:{},results:{}});
    context.loadPreview.mockImplementation(async()=>({workspaceId:"w",title:"fixture",channels:[],fields:[field("f1",{id:"c4",label:"DRAQ",stain:"DRAQ",role}),field("f2",{id:"c9",label:"DNA",stain:"DNA",role:null})]}) as never);
    const saved:Array<{assignments:unknown}>=[];
    (context.adapter as unknown as {saveChannelAssignments:unknown}).saveChannelAssignments=vi.fn(async(_workspace:string,body:{assignments:unknown})=>{saved.push(body);role="nuclear";});
    await context.runtime.load("w");
    const base=(await (context.adapter.draft.getMockImplementation() as unknown as ()=>Promise<{proposal:ValidatedProposal}>)()).proposal;
    const proposal={...base,needs_confirmation:["c4"],draft:{...base.draft,intent:"settings" as const,channels:[{token:"c4",stain:"DRAQ",role:"nuclear"}]}} as ValidatedProposal;
    context.adapter.draft.mockResolvedValueOnce({proposal,message:{...message("m-f1"),field_id:"f1"},fields:[]} as never);
    const {runtime,adapter}=context,id=(await runtime.requestProposal("DRAQ を核染色にする","f1")).message.id;
    // With f2 selected, the answer still names f1's nuclear stain, and applying it records f1's channels.
    expect(runtime.confirmationOf(id,"f2")).toEqual([{channel:"c4",label:"DRAQ"}]);
    expect(runtime.canApply(id,"f2")).toBe(true);
    await runtime.applyAnswer(id,false,"f2");
    expect(saved.map(value=>value.assignments)).toEqual([[{channel_id:"c4",stain:"DRAQ",role:"nuclear"}]]);
    expect(adapter.recordEffect).toHaveBeenCalledWith("w",id,"settings");
    // The next message about f2 does not continue a proposal whose channels f2 does not have.
    await runtime.requestProposal("この視野の核を数えて","f2");
    expect((adapter.draft.mock.calls.at(-1) as unknown[]|undefined)?.[3]).toMatchObject({previous_goal:"",previous_proposal:null,field_id:"f2"});
  });
  it("offers nothing to apply for a settings answer without an analysis, so the saved measurements are not cleared",async()=>{
    // 「核染色は DRAQ」 answered as a settings request that only names roles: recipe none, no processing.
    const {runtime,response}=await answered("settings",{recipe:"none",processing:undefined});
    expect(runtime.canApply(response.message.id,"f1")).toBe(false);
    expect(runtime.canTry(response.message.id,"f1")).toBe(false);
  });
  describe("an answer that changes the figure alone (#347)",()=>{
    const nuclearArea={version:"1.0.0" as const,metric:"area_px",region_set_id:"nuclei" as const,channel_id:null};
    const area={metric:"area",channel:null,region:"nucleus"},images={composition:"images-quantification",legend_terms:{cell_line:null,treatment:"ActD",stains:null}};
    const compared={method:{kind:"comparison",test:"paired-t",omnibus:null,association:null,x:null,y:null},metric:"area_px",channel_id:null,comparisons:[["B","A"]]};
    const plot=(composition="quantification")=>({kind:"superplot",width_inches:3.5,height_inches:2.4,presentation:{version:"1.0.0",composition}});
    /** The nuclei of f1 are adopted, their area is compared, and the researcher asks for the figure. */
    async function asked(change:Record<string,unknown>={},figure:Record<string,unknown>={}){
      const context=fixture();context.adopted.set("nuclei",{...context.adopted.get("nuclei")!,measurement:{version:"1.1.0",mode:"raw_intensity"}} as never);await context.runtime.load("w");
      await context.runtime.saveResultDraft({statistics:compared,figure:{metric:"area_px",channel_id:null,plot:plot(),...figure}});
      const base=(await (context.adapter.draft.getMockImplementation() as unknown as ()=>Promise<{proposal:ValidatedProposal}>)()).proposal;
      // The answer detects as the adopted nuclei were (probability 0.5), unless a case changes it.
      const processing=structuredClone(base.draft.processing!);processing.nuclei!.detector.probability=.5;
      const proposal={...base,draft:{...base.draft,processing,intent:"run",scope:"all",metrics:[area],figures:[{kind:"paired",...area,analysis_index:0}],
        statistics:{kind:"comparison",test:"paired-t",omnibus:null,association:null,x:null,y:null},figure_presentation:images,...change}} as unknown as ValidatedProposal;
      context.adapter.draft.mockResolvedValueOnce({proposal,message:message("m-figure"),fields:[]} as never);
      await context.runtime.requestProposal("細胞の画像も並べて、論文の図にして","f1");
      return {...context,id:"m-figure",saved:()=>context.writeSpecification.mock.calls.at(-1)![1].spec as unknown as {figure:Record<string,unknown>;figure_presentation:unknown;statistics:unknown;settings:unknown}};
    }
    it("goes to the figure without detecting again, also over a composition chosen by hand",async()=>{
      const {runtime,adapter,id,saved}=await asked({}, {composition_by:"researcher"}),before=runtime.getSnapshot().settings;
      expect(runtime.figureOnly(id,nuclearArea,"f1")).toBe(true);
      await runtime.applyFigure(id,nuclearArea,"f1");
      expect(adapter.run).not.toHaveBeenCalled();expect(adapter.recordEffect).toHaveBeenCalledWith("w",id,"settings");
      expect(saved().figure).toMatchObject({composition_by:"proposal",plot:plot()});expect(saved().figure_presentation).toEqual(images);
      expect(saved().statistics).toEqual(compared);expect(runtime.getSnapshot().settings).toEqual(before);
      // 「AIによる設定変更を戻す」 brings back the figure alone: what was saved since stays.
      await runtime.saveResultDraft({figure:{...saved().figure,plot:plot("images-quantification")}});
      const experiment={version:"1.0.0",layout:"single",groups:[{id:"g",label:"A"}],control_group_id:null,runs:[],independence_confirmed:false,fields:{}};
      await runtime.saveExperiment(experiment as never);await runtime.undoProposal();
      expect(saved().figure).toMatchObject({composition_by:"researcher",plot:plot()});expect(saved().figure_presentation).toBeNull();
      expect(runtime.experiment()).toEqual(experiment);expect(runtime.canUndoProposal()).toBe(false);
    });
    it.each([
      ["another measure",{metrics:[{metric:"mean_raw",channel:"c4",region:"nucleus"}],figures:[]}],
      ["a second measure",{metrics:[area,{metric:"mean_raw",channel:"c4",region:"nucleus"}]}],
      ["a figure of another measure",{figures:[{kind:"paired",metric:"mean_raw",channel:"c4",region:"nucleus",analysis_index:0}]}],
      ["another test",{statistics:{kind:"comparison",test:"wilcoxon",omnibus:null,association:null,x:null,y:null}}],
      ["a description",{statistics:{kind:"descriptive",test:null,omnibus:null,association:null,x:null,y:null}}],
      ["a further analysis",{additional_analyses:[{kind:"descriptive",test:null,omnibus:null,association:null,x:null,y:null}]}],
      ["groups to assign",{assignments:[{field:"f1",run:"R1",group:"A"}]}],
      ["the measure of another region",{metrics:[{...area,region:"nucleoli"}],figures:[]}],
      ["the measure in two regions",{metrics:[area,{...area,region:"nucleoli"}]}],
      ["one field",{scope:"selected"}],
      ["another background",{background:{mode:"automatic"}}],
      ["nothing about the figure",{figure_presentation:null}],
    ])("runs an answer that asks for %s",async(_name,change)=>{
      const {runtime,id}=await asked(change);
      expect(runtime.figureOnly(id,nuclearArea,"f1")).toBe(false);await expect(runtime.applyFigure(id,nuclearArea,"f1")).rejects.toThrow();
    });
    it("runs an answer whose detection differs, and one asked before anything was compared or adopted",async()=>{
      const context=await asked(),processing=structuredClone((await (context.adapter.draft.getMockImplementation() as unknown as ()=>Promise<{proposal:ValidatedProposal}>)()).proposal.draft.processing!);
      processing.nuclei!.detector.probability=.7;
      const other=await asked({processing});expect(other.runtime.figureOnly(other.id,nuclearArea,"f1")).toBe(false);
      await context.runtime.saveResultDraft({statistics:{...compared,comparisons:[]}});expect(context.runtime.figureOnly(context.id,nuclearArea,"f1")).toBe(false);
      await context.runtime.saveResultDraft({statistics:compared});expect(context.runtime.figureOnly(context.id,nuclearArea,"f1")).toBe(true);
      // Outlines detected since wait for the researcher: the figure is not of them.
      context.runtime.setSettings(value=>({...value,nuclearProbability:.71}));await context.runtime.preview("f1","nuclei");
      expect(context.runtime.candidateResult("f1","nuclei")).toBeDefined();expect(context.runtime.figureOnly(context.id,nuclearArea,"f1")).toBe(false);
    });
    it("runs an answer while another comparison is on screen, and one measured under another background",async()=>{
      const {runtime,id}=await asked();
      expect(runtime.figureOnly(id,null,"f1")).toBe(false);expect(runtime.figureOnly(id,{...nuclearArea,metric:"mean",channel_id:"c4"},"f1")).toBe(false);
      runtime.setSettings(value=>({...value,background:"automatic"}));expect(runtime.figureOnly(id,nuclearArea,"f1")).toBe(false);
    });
    it("a run answer sets the composition unless the researcher chose it",async()=>{
      for(const [by,expected] of [[undefined,"proposal"],["researcher","researcher"]] as const){
        const {runtime,id,saved}=await asked({additional_analyses:[{kind:"descriptive",test:null,omnibus:null,association:null,x:null,y:null}]},by?{composition_by:by}:{});
        await runtime.runAnswer(id,"f1");expect(saved().figure).toMatchObject({composition_by:expected,plot:plot()});
      }
    });
  });
  it("refuses to run a question's answer or a settings request",async()=>{
    for(const intent of ["answer","settings"] as const){
      const {runtime,adapter,response}=await answered(intent);
      await expect(runtime.runAnswer(response.message.id,"f1")).rejects.toThrow();
      expect(adapter.run).not.toHaveBeenCalled();expect(runtime.runTargets(response.message.id,"f1")).toBeNull();
    }
  });
  it("offers a question's choices and keeps no settings to continue from",async()=>{
    const choices=[{question:"核染色のチャンネル",options:["核染色は DRAQ","核染色は GFP"]}];
    const {runtime,adapter,response}=await answered("answer",{recipe:"none",choices});
    expect(runtime.answerOf(response.message.id)?.choices).toEqual(choices);
    await runtime.requestProposal("核染色は DRAQ","f1");
    expect((adapter.draft.mock.calls.at(-1) as unknown[]|undefined)?.[3]).toMatchObject({previous_goal:"",previous_proposal:null});
  });
  it("holds the answer's assignment suggestions by field, without saving them",async()=>{
    const assignments=[{field:"f1",run:"Rep1",group:"未処理"},{field:"f9",run:"Rep1",group:"ActD"},{field:"f1",run:"Rep · 1",group:"x"}];
    const {runtime,writeSpecification,writes}=await answered("answer",{recipe:"none",assignments},[{token:"f1",field_id:"f1"}]);
    // Only fields the response names (an unknown identifier is dropped) and labels the design can hold; nothing is
    // written to the design. The experiment table shows them only for its unassigned fields.
    expect(runtime.getSnapshot().assignmentSuggestions).toEqual([{fieldId:"f1",runLabel:"Rep1",groupLabel:"未処理",source:"ai"}]);
    expect(writeSpecification.mock.calls.length).toBeLessThanOrEqual(writes+1);
    expect(writeSpecification.mock.calls.every(call=>!JSON.stringify(call[1]).includes("Rep1"))).toBe(true);
    runtime.newWorkspace();expect(runtime.getSnapshot().assignmentSuggestions).toEqual([]);
  });
});
describe("adopting a run's candidates (#326 D4)",()=>{
  type Run=import("./api-adapter").WorkspaceRun;type Step=Run["steps"][number];
  /** Three fields: f1 adopted, f2 and f3 never measured. A preview run makes candidates; a measurement run adopts. */
  function three(steps:(recipe:Recipe)=>Step[],state:Run["state"]="succeeded"){
    const base=fixture(),{adapter,recipe}=base;
    const preview=base.loadPreview.getMockImplementation()!;
    base.loadPreview.mockImplementation(async(...args:Parameters<typeof preview>)=>{const value=await preview(...args);return {...value,fields:["f1","f2","f3"].map((id,index)=>({...value.fields[0],id,label:`View ${index+1}`,results:index?{}:value.fields[0].results}))};});
    const restore=adapter.restore.getMockImplementation()!;
    adapter.restore.mockImplementation(async(...args:Parameters<typeof restore>)=>{const value=await restore(...args);return {...value,fields:["f1","f2","f3"].map(id=>({...value.fields[0],id})),selection:{version:1,entries:["f1","f2","f3"].map(id=>({id,field_id:id,revision_id:id==="f1"?"corrected":null}))}} as unknown as typeof value;});
    const candidates:Run={id:"preview",workspace_id:"w",spec_version:1,target:"nuclei",state,created:1,updated:1,steps:steps(recipe)};
    const measured:Run={id:"measure",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:2,updated:2,steps:[{field_id:"f3",target:"nuclei",state:"succeeded",revision_id:"rev-measured",job_id:null,recipe,error:null}]};
    const startWorkspaceRun=vi.fn(async(_w:string,body:{purpose:string;field_ids:string[]})=>body.purpose==="preview"?candidates:measured);
    const acceptWorkspaceRun=vi.fn(async(_w:string,id:string)=>({...(id==="preview"?candidates:measured),state:"adopted" as const}));
    Object.assign(adapter,{startWorkspaceRun,waitWorkspaceRun:vi.fn(async(_w:string,id:string)=>id==="preview"?candidates:measured),acceptWorkspaceRun,currentRun:vi.fn(async()=>undefined),readResult:vi.fn(async(revision:string,field:string)=>result(revision,field))});
    return {...base,startWorkspaceRun,acceptWorkspaceRun};
  }
  const step=(recipe:Recipe,field_id:string,state:Step["state"]="succeeded",extra:Partial<Step>={}):Step=>({field_id,target:"nuclei",state,revision_id:state==="failed"?null:`rev-${field_id}`,job_id:null,recipe:state==="failed"?null:recipe,error:state==="failed"?"field_image_unreadable":null,...extra});
  it("offers the whole run once it is done and adopts it only from the researcher's action, leaving no candidate behind",async()=>{
    const {runtime,adapter,acceptWorkspaceRun}=three(recipe=>["f1","f2","f3"].map(id=>step(recipe,id)));
    await runtime.load("w");
    expect(runtime.adoption("nuclei")).toBeNull();
    // The candidates of every field come from one run, as 「適用して実行」 makes them; nothing is adopted yet.
    await runtime.preview("f1","nuclei");
    expect(acceptWorkspaceRun).not.toHaveBeenCalled();
    expect(runtime.adoption("nuclei")).toEqual({fields:["f1","f2","f3"],state:"ready",blocking:[]});
    const reads=adapter.restore.mock.calls.length;
    await runtime.acceptRun("nuclei");
    // The workspace is read again once after the adoption, not twice (#347).
    expect(adapter.restore.mock.calls.length-reads).toBe(1);
    expect(acceptWorkspaceRun).toHaveBeenCalledTimes(1);expect(acceptWorkspaceRun).toHaveBeenCalledWith("w","preview");
    // The fields not on screen do not keep their candidates (candidateStore) after the run was adopted.
    for(const id of ["f1","f2","f3"])expect(runtime.candidateResult(id,"nuclei")).toBeUndefined();
    expect(runtime.adoption("nuclei")).toBeNull();
  });
  it("keeps the nuclei a run reuses on screen until it reads them, without offering them for adoption (#338)",async()=>{
    const {runtime,adapter}=three(recipe=>[step(recipe,"f1"),step(recipe,"f2")]);
    await runtime.load("w");await runtime.preview("f2","nuclei");
    let release!:()=>void;const held=new Promise<void>(resolve=>{release=resolve;});
    const start=adapter as unknown as {startWorkspaceRun:(...args:unknown[])=>Promise<unknown>},begin=start.startWorkspaceRun;
    start.startWorkspaceRun=async(...args)=>{await held;return begin(...args);};
    // Another nucleolar setting leaves the recipe of the nuclei as it is: they are candidates of earlier settings now.
    runtime.setSettings(value=>({...value,nucleolarSigma:2}));
    expect(runtime.shownCandidate("f2","nuclei")).toBeUndefined();
    const running=runtime.preview("f2","nuclei").catch(()=>undefined);
    expect(runtime.candidateResult("f2","nuclei")).toBeUndefined();expect(runtime.adoption("nuclei")).toBeNull();
    expect(runtime.shownCandidate("f2","nuclei")?.revision).toBe("rev-f2");
    // The field never reads as not measured in between: its candidates, then 準備中, then the run's own state.
    expect(runtime.progressOf("f2","nuclei")).toBeDefined();
    release();await running;
    // Nuclei of another recipe are not kept: the run replaces them.
    start.startWorkspaceRun=()=>new Promise(()=>{});
    runtime.setSettings(value=>({...value,nuclearProbability:.8}));void runtime.preview("f2","nuclei").catch(()=>undefined);
    expect(runtime.shownCandidate("f2","nuclei")).toBeUndefined();
  });
  it.each([["another nucleolar setting",{nucleolarSigma:2},"rev-f2"],["another nuclear setting",{nuclearProbability:.8},undefined]] as const)(
    "keeps nuclei that an analysis sized in its earlier way on screen under %s as those of the present way (requirement A18)",async(_name,change,shown)=>{
    // The server detects the images of an analysis as those it holds; the client's own recipe names the present way.
    const {runtime,adapter}=three(recipe=>[step({...recipe,version:"1.7.0",detection_scale:"nuclear-size/1.1.0"},"f2")]);
    await runtime.load("w");await runtime.preview("f2","nuclei");
    (adapter as unknown as {startWorkspaceRun:()=>Promise<unknown>}).startWorkspaceRun=()=>new Promise(()=>{});
    runtime.setSettings(value=>({...value,...change}));void runtime.preview("f2","nuclei").catch(()=>undefined);
    expect(runtime.shownCandidate("f2","nuclei")?.revision).toBe(shown);
  });
  it("measures only the fields it is given and never adopts the candidates of the others",async()=>{
    const {runtime,startWorkspaceRun,acceptWorkspaceRun}=three(recipe=>[step(recipe,"f1"),step(recipe,"f2")]);
    await runtime.load("w");await runtime.preview("f2","nuclei");
    expect(runtime.adoption("nuclei")?.fields).toEqual(["f1","f2"]);
    await runtime.run("nuclei",["f3"]);
    expect(startWorkspaceRun).toHaveBeenLastCalledWith("w",expect.objectContaining({field_ids:["f3"],purpose:"measurement"}));
    expect(acceptWorkspaceRun.mock.calls.map(call=>call[1])).toEqual(["measure"]);
    expect(runtime.candidateResult("f2","nuclei")?.revision).toBe("rev-f2");
  });
  it("says why a run cannot be adopted instead of offering it: a failed field, a background region, a change since",async()=>{
    const failed=three(recipe=>[step(recipe,"f1"),step(recipe,"f2"),step(recipe,"f3","failed")],"failed");
    await failed.runtime.load("w");await failed.runtime.preview("f1","nuclei").catch(()=>undefined);
    expect(failed.runtime.adoption("nuclei")).toEqual({fields:["f1","f2"],state:"failed",blocking:["f3"]});
    await expect(failed.runtime.acceptRun("nuclei")).rejects.toThrow("採用できる候補がありません。");
    expect(failed.acceptWorkspaceRun).not.toHaveBeenCalled();
    // 「もう一度実行」 makes new candidates on the run's fields, the failed one included; it adopts nothing.
    await failed.runtime.rerun("nuclei").catch(()=>undefined);
    expect(failed.startWorkspaceRun).toHaveBeenLastCalledWith("w",expect.objectContaining({field_ids:expect.arrayContaining(["f1","f2","f3"]),purpose:"preview"}));
    expect(failed.acceptWorkspaceRun).not.toHaveBeenCalled();

    const background=three(recipe=>[step(recipe,"f1"),step(recipe,"f2",undefined,{background_pending:true})]);
    await background.runtime.load("w");await background.runtime.preview("f1","nuclei");
    expect(background.runtime.adoption("nuclei")).toEqual({fields:["f1","f2"],state:"background",blocking:["f2"]});

    // An exclusion or another adoption after the run changes the selection it was made from: the server would refuse it.
    const changed=three(recipe=>[step(recipe,"f1"),step(recipe,"f2")]);
    await changed.runtime.load("w");await changed.runtime.preview("f1","nuclei");
    expect(changed.runtime.adoption("nuclei")?.state).toBe("ready");
    changed.adapter.selection.mockImplementation(()=>({version:2,entries:[]}));
    expect(changed.runtime.adoption("nuclei")).toEqual({fields:["f1","f2"],state:"changed",blocking:[]});
    await expect(changed.runtime.acceptRun("nuclei")).rejects.toThrow("採用できる候補がありません。");
  });
});
