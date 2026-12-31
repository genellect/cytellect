import {emptyDesign} from "./experiment-design";
import {describe, expect, it, vi} from "vitest";
import {ApiError} from "../api";
import {createWorkspaceRuntime, defaultRuntimeSettings, runtimeRecipe, sameRuntimeRecipe} from "./use-workspace-runtime";
import type {AssistantMessage, createApiAdapter, ImportedField, Recipe, SavedResult, SelectionEntry, ValidatedProposal} from "./api-adapter";
import {ROLES_UNREAD, rolesRead, type ReviewData, type ReviewTarget} from "./review-preview";
import type {ChannelDefinition} from "./grouping";
const nuclear:ChannelDefinition={token:"c4",stain:"DAPI",role:"nuclear",evidence:"user"};
function result(id:string,field="f1"):SavedResult{return {revision:id,field,rows:[],masks:{regions:[{id:17,points:[[1,1],[3,1],[3,3]]}],metadata:{mask_revision_id:id}},exclusions:[]};}
function fixture(withResult=true,initialSpecification:import("./use-workspace-runtime").RuntimeSpecification={version:0,spec:null},begun=false){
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
    removeImports:vi.fn<(workspace:string,ids:readonly string[])=>Promise<void>>(async()=>undefined),excludeField:vi.fn<(workspace:string,id:string|readonly string[],reason:string|null)=>Promise<void>>(),create:vi.fn(async()=>({id:"w",title:"fixture"})),recordEffect:vi.fn<(workspace:string,id:string,effect:string)=>Promise<null>>(async()=>null),listMessages:vi.fn<(workspace:string)=>Promise<AssistantMessage[]>>(async()=>[]),selection:vi.fn(():{version:number;entries:SelectionEntry[]}|null=>({version:1,entries:[]})),
    warmEngine:vi.fn<(workspace:string)=>Promise<void>>(async()=>undefined),
  };
  let spec=initialSpecification;
  const writeSpecification=vi.fn(async(_id:string,value:import("./use-workspace-runtime").RuntimeSpecification)=>{spec={...value,version:spec.version+1};return spec;});
  const runtime=createWorkspaceRuntime({adapter:adapter as unknown as ReturnType<typeof createApiAdapter>,loadPreview,releasePreview:vi.fn(),readSpecification:async()=>spec,writeSpecification,begun});
  return {runtime,adapter,adopted,recipe,revisions,assignments,loadPreview,writeSpecification};
}
/** Sends a message and applies its answer as the researcher's 「適用して試行」 (#284 W2: an answer alone changes nothing). */
const message=(id="m1")=>({id,field_id:null,created:1,text:"",state:"answered" as const,reply:null,applicable:true,reasons:[],stage:null,effect:"none" as const});
async function ask(runtime:ReturnType<typeof createWorkspaceRuntime>,goal:string,field?:string,trial=true){const response=await runtime.requestProposal(goal,field);await runtime.applyAnswer(response.message.id,trial,field);return response;}
describe("functional workspace runtime",()=>{
  it("loses no image that is left out in the moment in which something else begins",async()=>{
    const {runtime,adapter,writeSpecification}=fixture(false);Object.assign(adapter,{selection:()=>({version:1,entries:[{id:"e1",field_id:"f1",revision_id:null,exclusion_reason:null}]})});adapter.excludeField.mockResolvedValue(undefined);
    await runtime.load("w");let write:()=>void=()=>undefined;const answer=writeSpecification.getMockImplementation()!;
    writeSpecification.mockImplementationOnce(async(...args:Parameters<typeof answer>)=>{await new Promise<void>(resolve=>{write=resolve;});return answer(...args);});
    const left=runtime.excludeField("f1","blurred"),saved=runtime.saveResultDraft({} as never);  // as the page saves what it calculates by itself
    await vi.waitFor(()=>expect(writeSpecification).toHaveBeenCalled());expect(adapter.excludeField).not.toHaveBeenCalled();
    write();await saved;await left;
    expect(adapter.excludeField).toHaveBeenCalledTimes(1);expect(runtime.getSnapshot()).toMatchObject({busy:false,error:""});
  });
  // A press that asked again without a pause stopped the whole tab here: this test then does not fail, it never ends.
  it("lets go on what it waits for when an image is left out while a detection still waits behind another save",async()=>{
    const {runtime,adapter,writeSpecification}=fixture(false),startWorkspaceRun=vi.fn(async()=>{throw new Error("not reached");});
    Object.assign(adapter,{startWorkspaceRun,selection:()=>({version:1,entries:[{id:"e1",field_id:"f1",revision_id:null,exclusion_reason:null}]})});adapter.excludeField.mockResolvedValue(undefined);
    await runtime.load("w");const writes:Array<()=>void>=[],answer=writeSpecification.getMockImplementation()!;
    const held=async(...args:Parameters<typeof answer>)=>{await new Promise<void>(resolve=>{writes.push(resolve);});return answer(...args);};
    writeSpecification.mockImplementationOnce(held).mockImplementationOnce(held);
    runtime.requestMetric({metric:"area_px"} as never);await vi.waitFor(()=>expect(writes).toHaveLength(1));
    const saved=runtime.saveResultDraft({} as never),detected=runtime.detectNuclei(["f1"]).catch(()=>undefined);
    writes[0]();await vi.waitFor(()=>expect(writes).toHaveLength(2));
    const left=runtime.excludeField("f1","blurred");await new Promise(resolve=>setTimeout(resolve,20));expect(adapter.excludeField).not.toHaveBeenCalled();
    writes[1]();await saved;await left;await detected;
    expect(adapter.excludeField).toHaveBeenCalledTimes(1);expect(runtime.getSnapshot()).toMatchObject({busy:false,data:{fields:[expect.objectContaining({exclusionReason:"blurred"})]}});
  });
  it("does not look for the nuclei of an image that was left out while its detection waited for its turn",async()=>{
    const {runtime,adapter,writeSpecification}=fixture(false),startWorkspaceRun=vi.fn(async()=>{throw new Error("nothing is to be detected");});
    Object.assign(adapter,{startWorkspaceRun,selection:()=>({version:1,entries:[{id:"e1",field_id:"f1",revision_id:null,exclusion_reason:null}]})});adapter.excludeField.mockResolvedValue(undefined);
    await runtime.load("w");let write:()=>void=()=>undefined;const answer=writeSpecification.getMockImplementation()!;
    writeSpecification.mockImplementationOnce(async(...args:Parameters<typeof answer>)=>{await new Promise<void>(resolve=>{write=resolve;});return answer(...args);});
    runtime.requestMetric({metric:"area_px"} as never);await vi.waitFor(()=>expect(runtime.saving).toBe(true));
    const left=runtime.excludeField("f1","blurred");await new Promise(resolve=>setTimeout(resolve,20));const detected=runtime.detectNuclei(["f1"]);
    write();await left;await detected;
    expect(startWorkspaceRun).not.toHaveBeenCalled();expect(runtime.getSnapshot()).toMatchObject({busy:false,error:""});
  });
  it.each([1,3])("leaves out %i images that a stopped detection had not begun, or was at",async count=>{
    const ids=Array.from({length:count},(_,index)=>`f${index+1}`),{runtime,adapter,recipe,loadPreview}=fixture(false),read=loadPreview.getMockImplementation()!;
    loadPreview.mockImplementation(async()=>{const value=await read();return {...value,fields:ids.map(id=>({...value.fields[0],id}))};});
    const run=(state:string)=>({id:"r",workspace_id:"w",spec_version:1,target:"nuclei",state,created:1,updated:1,steps:ids.map((id,index)=>({field_id:id,target:"nuclei",state:index?"queued":"running",revision_id:null,job_id:null,recipe,error:null}))});
    let end:()=>void=()=>undefined;const ended=new Promise<void>(resolve=>{end=resolve;});adapter.excludeField.mockResolvedValue(undefined);
    Object.assign(adapter,{startWorkspaceRun:vi.fn(async()=>run("running")),waitWorkspaceRun:vi.fn(async()=>{await ended;return run("cancelled");}),cancelWorkspaceRun:vi.fn(async()=>end()),currentRun:vi.fn(async()=>undefined),
      selection:()=>({version:1,entries:ids.map(id=>({id:`e-${id}`,field_id:id,revision_id:null,exclusion_reason:null}))})});
    await runtime.load("w");const detection=runtime.detectNuclei(ids).catch(()=>undefined);await vi.waitFor(()=>expect(runtime.getSnapshot().progress.f1).toBe("検出中"));
    expect(ids.filter(id=>runtime.withoutMeasurement(id))).toEqual([]);
    runtime.stop();await detection;expect(ids.filter(id=>runtime.withoutMeasurement(id))).toEqual(ids);
    await runtime.leaveOutUnmeasured(ids);expect(adapter.excludeField.mock.calls).toEqual([["w",ids.map(id=>`e-${id}`),"測定がないため、利用者が除外"]]);
  });
  it("leaves out only images of which no region was measured, by what is saved when it does so",async()=>{
    const {runtime,adapter}=fixture(),row=(id:string,more:Partial<SelectionEntry>={}):SelectionEntry=>({id:`e-${id}`,field_id:id,revision_id:null,exclusion_reason:null,...more});
    let entries=[row("a"),row("nuclei only",{target_revisions:{nuclei:"r1"}}),row("one",{revision_id:"r2"}),row("out",{exclusion_reason:"ピントが合わない"}),row("b")];
    Object.assign(adapter,{selection:()=>({version:1,entries})});await runtime.load("w");
    const all=entries.map(entry=>entry.field_id!);expect(all.filter(id=>runtime.withoutMeasurement(id))).toEqual(["a","b"]);expect(all.filter(id=>runtime.unused(id))).toEqual(["a","b"]);
    entries=[...entries.slice(0,4),row("b",{revision_id:"r3"})];  // measured on another screen meanwhile
    await runtime.leaveOutUnmeasured(["a","b","nuclei only"]);
    expect(adapter.excludeField.mock.calls).toEqual([["w",["e-a"],"測定がないため、利用者が除外"]]);
    // A press of which nothing is left says so.
    entries=[];await expect(runtime.leaveOutUnmeasured(["a"])).rejects.toThrow("除外できる視野がありません");expect(runtime.getSnapshot().error).toContain("除外できる視野がありません");expect(adapter.excludeField).toHaveBeenCalledTimes(1);
  });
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
  it("keeps successful candidates from a failed batch without adopting or changing the viewed target",async()=>{
    const {runtime,adapter,recipe,adopted}=fixture();
    const run:import("./api-adapter").WorkspaceRun={id:"partial",workspace_id:"w",spec_version:1,target:"nucleoli",state:"failed",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"job1",recipe,error:null},{field_id:"f1",target:"nucleoli",state:"failed",revision_id:null,job_id:"job2",recipe:null,error:"synthetic_failure"}]};
    const acceptWorkspaceRun=vi.fn();
    Object.assign(adapter,{startWorkspaceRun:vi.fn(async()=>run),waitWorkspaceRun:vi.fn(async()=>run),acceptWorkspaceRun,currentRun:vi.fn(async()=>undefined),readResult:vi.fn(async()=>result("candidate"))});
    await runtime.load("w");await expect(runtime.preview("f1","nucleoli")).rejects.toThrow("synthetic_failure");
    expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("candidate");expect(adopted.get("nuclei")?.revision).toBe("corrected");expect(acceptWorkspaceRun).not.toHaveBeenCalled();expect(runtime.getSnapshot().activeTarget).toBe("nuclei");expect(runtime.getSnapshot().data?.fields[0].error).toContain("synthetic_failure");
  });
  it("starts a new run, not the earlier one, once something else is adopted of its image; what is adopted elsewhere changes nothing (#326 D4 rerun)",async()=>{
    const {runtime,adapter,recipe}=fixture();
    const run:import("./api-adapter").WorkspaceRun={id:"preview",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"job1",recipe,error:null}]};
    const startWorkspaceRun=vi.fn(async(_w:string,_body:{request_id:string})=>run);
    Object.assign(adapter,{startWorkspaceRun,waitWorkspaceRun:vi.fn(async()=>run),acceptWorkspaceRun:vi.fn(),currentRun:vi.fn(async()=>undefined),readResult:vi.fn(async()=>result("candidate"))});
    await runtime.load("w");
    const row=(field:string,revision_id:string|null)=>({id:field,field_id:field,revision_id,exclusion_reason:null}),adoptedIs=(version:number,...entries:ReturnType<typeof row>[])=>adapter.selection.mockImplementation(()=>({version,entries}) as never);
    adoptedIs(1,row("f1",null));await runtime.preview("f1","nuclei");await runtime.preview("f1","nuclei");
    adoptedIs(2,row("f1",null),row("f2","of another image"));await runtime.preview("f1","nuclei");
    adoptedIs(3,row("f1","elsewhere"),row("f2","of another image"));await runtime.preview("f1","nuclei");
    const ids=startWorkspaceRun.mock.calls.map(call=>call[1].request_id);
    expect(ids[1]).toBe(ids[0]);expect(ids[2]).toBe(ids[0]);expect(ids[3]).not.toBe(ids[0]);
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
    // What is told of it from the first moment on: a screen that took it for an action that holds the others would lose a press.
    let told=true;const stop=runtime.subscribe(()=>{told=runtime.detecting;});
    const detection=runtime.detectNuclei(["f1"]);expect(told).toBe(true);stop();
    await vi.waitFor(()=>expect(runtime.detecting).toBe(true));
    let confirmed=false;const confirming=runtime.applySetup({stains:[],design:null}).then(()=>{confirmed=true;});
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
  describe("the experiment design while the nuclei are being detected",()=>{
    const design=(label:string)=>({version:"1.0.0",layout:"single",groups:[{id:"g",label}],control_group_id:null,runs:[],fields:{}} as unknown as import("./experiment-design").ExperimentDesign);
    async function detecting(begins:"succeeded"|"running"="succeeded"){
      const context=fixture(false),{adapter,recipe,runtime,writeSpecification}=context;
      const run:import("./api-adapter").WorkspaceRun={id:"registration",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"job1",recipe,error:null}]};
      let begin:()=>void=()=>undefined,finish:()=>void=()=>undefined;const begun=new Promise<void>(resolve=>{begin=resolve;}),finished=new Promise<void>(resolve=>{finish=resolve;});
      const startWorkspaceRun=vi.fn(async()=>{await begun;return {...run,state:begins,steps:run.steps.map(value=>({...value,state:begins}))};}),acceptWorkspaceRun=vi.fn();
      Object.assign(adapter,{startWorkspaceRun,waitWorkspaceRun:vi.fn(async()=>{await finished;return run;}),acceptWorkspaceRun,currentRun:vi.fn(async()=>undefined),readResult:vi.fn(async()=>result("candidate"))});
      await runtime.load("w");const detection=runtime.detectNuclei(["f1"]);await vi.waitFor(()=>expect(runtime.detecting).toBe(true));
      await vi.waitFor(()=>expect(startWorkspaceRun).toHaveBeenCalled());
      const written=()=>writeSpecification.mock.calls.map(call=>(call[1].spec as {experiment?:{groups:Array<{label:string}>}}|null)?.experiment?.groups[0].label).filter(Boolean);
      return {...context,detection,begin,finish,startWorkspaceRun,acceptWorkspaceRun,written};
    }
    it("is saved at once, and what the detection finds stays usable",async()=>{
      const {runtime,detection,begin,finish,written,acceptWorkspaceRun}=await detecting();begin();
      await runtime.saveExperiment(design("A"));
      expect(runtime.detecting).toBe(true);expect(written()).toEqual(["A"]);expect(runtime.experiment()?.groups[0].label).toBe("A");expect(runtime.getSnapshot().waiting).toBe("");
      await runtime.applySetup({stains:[],design:design("B")});expect(runtime.detecting).toBe(true);expect(written()).toEqual(["A","B"]);
      finish();await detection;
      expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("candidate");
      await runtime.acceptRun("nuclei");expect(acceptWorkspaceRun).toHaveBeenCalledTimes(1);
    });
    it("does not hold up leaving images out: every press is saved at once, one after the other",async()=>{
      const {runtime,adapter,detection,begin,finish}=await detecting();
      let saved=[{id:"e1",field_id:"f1",revision_id:null,exclusion_reason:null as string|null},{id:"e2",field_id:"f2",revision_id:null,exclusion_reason:null as string|null}],under=0,most=0;const answers:Array<()=>void>=[];
      Object.assign(adapter,{selection:()=>({version:1,entries:saved})});
      adapter.excludeField.mockImplementation(async(_workspace:string,ids:string|readonly string[],reason:string|null)=>{most=Math.max(most,++under);await new Promise<void>(resolve=>{answers.push(resolve);});under--;
        saved=saved.map(entry=>[ids].flat().includes(entry.id)?{...entry,exclusion_reason:reason}:entry);});
      const presses=[runtime.excludeField("f1","blurred"),runtime.leaveOutUnmeasured(["f2"]),runtime.excludeField("f1",null)];begin();
      for(let turn=1;turn<=3;turn++){await vi.waitFor(()=>expect(answers).toHaveLength(turn));answers[turn-1]();await presses[turn-1];}
      expect([most,runtime.detecting,runtime.getSnapshot().error,runtime.getSnapshot().waiting]).toEqual([1,true,"",""]);
      expect(saved.map(entry=>entry.exclusion_reason)).toEqual([null,"測定がないため、利用者が除外"]);
      expect(runtime.getSnapshot().data?.fields[0].exclusionReason).toBeUndefined();
      finish();await detection;expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("candidate");
      await runtime.acceptRun("nuclei");
    });
    it("does not forget an image that is left out while added images are read, and calls no image that is being looked at unmeasured",async()=>{
      const {runtime,adapter,loadPreview,detection,begin,finish}=await detecting("running");
      let left:string|null=null,answer:()=>void=()=>undefined;const read=loadPreview.getMockImplementation()!;
      loadPreview.mockImplementation(async()=>{const now=left,value=await read();return {...value,fields:value.fields.map(field=>({...field,...(now?{exclusionReason:now}:{})}))};});
      Object.assign(adapter,{selection:()=>({version:1,entries:[{id:"e1",field_id:"f1",revision_id:null,exclusion_reason:left}]})});
      adapter.excludeField.mockImplementation(async(_workspace:string,_ids:string|readonly string[],reason:string|null)=>{await new Promise<void>(resolve=>{answer=resolve;});left=reason;});
      expect(runtime.withoutMeasurement("f1")).toBe(false);begin();await vi.waitFor(()=>expect(runtime.getSnapshot().progress.f1).toBe("検出中"));
      expect(runtime.withoutMeasurement("f1")).toBe(false);await expect(runtime.leaveOutUnmeasured(["f1"])).rejects.toThrow("除外できる視野がありません");expect(adapter.excludeField).not.toHaveBeenCalled();
      const reads=loadPreview.mock.calls.length,press=runtime.excludeField("f1","blurred");await vi.waitFor(()=>expect(adapter.excludeField).toHaveBeenCalled());
      const taken=runtime.takeFields();await new Promise(resolve=>setTimeout(resolve,150));expect(loadPreview).toHaveBeenCalledTimes(reads);
      answer();await press;await taken;
      expect(loadPreview.mock.calls.length).toBeGreaterThan(reads);expect(runtime.getSnapshot().data?.fields[0].exclusionReason).toBe("blurred");
      finish();await detection;
    });
    it("実行を中止 ends an analysis that was chosen while a design is saved beside the detection",async()=>{
      const {runtime,adapter,detection,begin,finish,startWorkspaceRun,writeSpecification,written}=await detecting();begin();
      Object.assign(adapter,{cancelWorkspaceRun:vi.fn(async()=>undefined)});
      let save:()=>void=()=>undefined;const saving=new Promise<void>(resolve=>{save=resolve;}),write=writeSpecification.getMockImplementation()!;
      let writing=false;writeSpecification.mockImplementation(async(...value)=>{writing=true;await saving;return write(...value);});
      const saved=runtime.saveExperiment(design("A"));await vi.waitFor(()=>expect(writing).toBe(true));
      const run=runtime.run("nuclei").catch(error=>String(error));
      runtime.stop();save();finish();await Promise.all([saved,detection.catch(()=>undefined)]);
      expect(await run).toContain("処理を中止しました");expect(written()).toEqual(["A"]);
      expect(startWorkspaceRun).toHaveBeenCalledTimes(1);expect(runtime.getSnapshot().busy).toBe(false);
    });
    it("is saved once the run exists, which is bound to the settings that it starts from",async()=>{
      const {runtime,detection,begin,finish,written}=await detecting(),saved=runtime.saveExperiment(design("A"));
      await new Promise(resolve=>setTimeout(resolve,10));expect(written()).toEqual([]);
      begin();await saved;expect(written()).toEqual(["A"]);expect(runtime.detecting).toBe(true);
      finish();await detection;
    });
    it("is saved one change after the other, and before an action that comes when the detection ends",async()=>{
      const {runtime,writeSpecification,detection,begin,finish,written,startWorkspaceRun}=await detecting();begin();
      const write=writeSpecification.getMockImplementation()!;let running=0,most=0;
      writeSpecification.mockImplementation(async(...value)=>{most=Math.max(most,++running);await new Promise(resolve=>setTimeout(resolve,15));try{return await write(...value);}finally{running--;}});
      const saved=[runtime.saveExperiment(design("A")),runtime.saveExperiment(design("B"))];finish();await detection;
      const measured=runtime.run("nuclei").catch(()=>undefined);await Promise.all(saved);
      expect(written().slice(0,2)).toEqual(["A","B"]);expect(runtime.experiment()?.groups[0].label).toBe("B");await measured;
      expect(most).toBe(1);expect(startWorkspaceRun.mock.calls.length).toBeLessThanOrEqual(2);expect(runtime.getSnapshot().busy).toBe(false);
    });
    it("lets two actions that were chosen meanwhile run one after the other",async()=>{
      const {runtime,adapter,writeSpecification,detection,begin,finish}=await detecting();begin();
      const write=writeSpecification.getMockImplementation()!,saving=Promise.withResolvers<void>();
      writeSpecification.mockImplementationOnce(async(...value)=>{await saving.promise;return write(...value);});
      const saved=runtime.saveExperiment(design("A"));await vi.waitFor(()=>expect(writeSpecification).toHaveBeenCalledTimes(2));
      const setPixelSize=vi.fn(async(_workspace:string,_ids:readonly string[],x:number)=>{await new Promise(resolve=>setTimeout(resolve,x*5));});Object.assign(adapter,{setPixelSize});
      const both=[2,1].map(size=>runtime.setPixelSize(["f1"],size,size));
      saving.resolve();finish();await Promise.all([saved,detection.catch(()=>undefined),...both]);
      expect(setPixelSize.mock.calls.map(call=>call[2])).toEqual([2,1]);expect(runtime.getSnapshot().busy).toBe(false);
    });
    it("says why it could not be saved, and the detection goes on",async()=>{
      const {runtime,writeSpecification,detection,begin,finish}=await detecting();begin();
      writeSpecification.mockRejectedValueOnce(new Error("offline"));
      await expect(runtime.saveExperiment(design("A"))).rejects.toThrow("offline");
      expect(runtime.detecting).toBe(true);expect(runtime.arranging).toBe(false);expect(runtime.getSnapshot().error).not.toBe("");
      finish();await detection;expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("candidate");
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
  it("ends a run when it was stopped before the service had made it",async()=>{
    for(const start of ["detectNuclei","run"] as const){
      const {runtime,adapter,recipe}=fixture(false);
      const step={field_id:"f1",target:"nuclei" as const,revision_id:null,job_id:"job1",recipe,error:null};
      const run:import("./api-adapter").WorkspaceRun={id:"late",workspace_id:"w",spec_version:1,target:"nuclei",state:"running",created:1,updated:1,steps:[{...step,state:"running"}]};
      let made:()=>void=()=>undefined,cancel:()=>void=()=>undefined;const making=new Promise<void>(resolve=>{made=resolve;}),cancelled=new Promise<void>(resolve=>{cancel=resolve;});
      const cancelWorkspaceRun=vi.fn(async()=>{cancel();return run;}),startWorkspaceRun=vi.fn(async()=>{await making;return run;});
      Object.assign(adapter,{cancelWorkspaceRun,startWorkspaceRun,currentRun:vi.fn(async()=>undefined),
        waitWorkspaceRun:vi.fn(async()=>{await cancelled;return {...run,state:"cancelled",steps:[{...step,state:"cancelled"}]};})});
      await runtime.load("w");const going=(start==="run"?runtime.run("nuclei"):runtime.detectNuclei(["f1"])).catch(()=>undefined);
      await vi.waitFor(()=>expect(startWorkspaceRun).toHaveBeenCalled());
      runtime.stop();expect(cancelWorkspaceRun).not.toHaveBeenCalled();made();await going;
      expect(cancelWorkspaceRun).toHaveBeenCalledExactlyOnceWith("w","late");expect(runtime.getSnapshot().busy).toBe(false);
    }
  });
  it("no longer offers nuclei detected under other stains than the saved ones (#337)",async()=>{
    const {runtime,adapter,recipe,assignments}=fixture(false);
    const run:import("./api-adapter").WorkspaceRun={id:"registration",workspace_id:"w",spec_version:1,spec_current:false,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"job1",recipe,error:null}]};
    const saveChannelAssignments=vi.fn(async(_workspace:string,body:{assignments:never[]})=>{adapter.getChannelAssignments.mockResolvedValue({...assignments,version:2,assignments:body.assignments});});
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
  it("keeps the nuclei that wait to be adopted when cells are drawn, and not when other nuclei are adopted",async()=>{
    const {runtime,adopted,recipe,revisions}=fixture();await runtime.load("w");runtime.setSettings(value=>({...value,nuclearProbability:.7}));await runtime.saveSettings("nuclei");await runtime.reload();await runtime.preview("f1","nuclei");
    const found=runtime.candidateResult("f1","nuclei")?.revision;expect(found).toBeDefined();
    // Another window, or a correction that waited, adopts them.
    revisions.set("cells",{...recipe,source:"manual",region_set_id:"cell"});adopted.set("cell",result("cells"));await runtime.reload();expect(runtime.currentResult("f1","cell")??runtime.resultRecipe("f1","cell")).toBeDefined();
    expect(runtime.candidateResult("f1","nuclei")?.revision).toBe(found);
    revisions.set("newer",recipe);adopted.set("nuclei",result("newer"));await runtime.reload();
    expect(runtime.candidateResult("f1","nuclei")).toBeUndefined();
  });
  it("refuses stale drawing identity and persists edit undo/redo through revision adoption",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");
    await expect(runtime.editMask("f1","nuclei","stale","add",[[1,1],[2,1],[2,2]])).rejects.toThrow("解析版");expect(adapter.editMask).not.toHaveBeenCalled();
    await runtime.editMask("f1","nuclei","corrected","add",[[1,1],[2,1],[2,2]]);expect(runtime.canUndo("f1","nuclei")).toBe(true);
    await runtime.undo("f1","nuclei");expect(adapter.selectRevision).toHaveBeenLastCalledWith("w","corrected","f1");expect(runtime.canRedo("f1","nuclei")).toBe(true);
    await runtime.redo("f1","nuclei");expect(adapter.selectRevision).toHaveBeenLastCalledWith("w","edit1","f1");
  });
  it("asks the worker to start the engine when a message goes to the AI; its failure is never shown (#317 SP-10)",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");expect(adapter.warmEngine).not.toHaveBeenCalled();
    await runtime.requestProposal("measure the nuclei","f1");expect(adapter.warmEngine).toHaveBeenCalledTimes(1);expect(adapter.warmEngine).toHaveBeenLastCalledWith("w");
    // A hint only: its failure (refused, unreachable, or not even a promise) stops nothing.
    adapter.warmEngine.mockRejectedValueOnce(new ApiError("request_failed",404));
    await runtime.requestProposal("again","f1");
    adapter.warmEngine.mockImplementationOnce(()=>{throw new TypeError("not available");});
    await runtime.requestProposal("and again","f1");expect(adapter.warmEngine).toHaveBeenCalledTimes(3);
    await new Promise(resolve=>setTimeout(resolve,0));
    expect(runtime.getSnapshot().error).toBe("");expect(adapter.draft).toHaveBeenCalledTimes(3);expect(adapter.run).not.toHaveBeenCalled();
  });
  it("runs nothing on an empty message until its answer is applied",async()=>{
    const {runtime,adapter}=fixture();await runtime.load("w");
    // Sending changes nothing and runs nothing; the researcher's 「適用して試行」 applies and previews (#284 W2).
    const answered=await runtime.requestProposal("","f1");expect(adapter.draft.mock.calls[0]).toBeDefined();expect(adapter.run).not.toHaveBeenCalled();expect(runtime.getSnapshot().proposal).toBeNull();
    await runtime.applyAnswer(answered.message.id,true,"f1");expect(adapter.run).toHaveBeenCalledTimes(1);expect(adapter.run.mock.calls[0][1]).toBe("f1");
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
  it("takes several actions one after the other that were chosen while the measure is saved",async()=>{
    const {runtime,adapter,writeSpecification}=fixture();await runtime.load("w");
    let release:()=>void=()=>undefined;const write=writeSpecification.getMockImplementation()!,order:string[]=[];
    writeSpecification.mockImplementationOnce(async(...value)=>{await new Promise<void>(resolve=>{release=resolve;});return write(...value);});
    const measure=runtime.requestMetric({version:"1.0.0" as const,metric:"area_px",region_set_id:"nuclei" as const,channel_id:null});await vi.waitFor(()=>expect(writeSpecification).toHaveBeenCalledTimes(1));
    const edit=adapter.editMask.getMockImplementation()!;adapter.editMask.mockImplementation(async(...value)=>{await new Promise(resolve=>setTimeout(resolve,10));return edit(...value);});
    Object.assign(adapter,{setPixelSize:vi.fn(async()=>undefined)});
    const edited=runtime.editMask("f1","nuclei","corrected","add",[[1,1],[4,1],[4,4]]).then(()=>order.push("edited")),sized=runtime.setPixelSize(["f1"],1,1).then(()=>order.push("sized"));
    release();await Promise.all([measure,edited,sized]);
    expect(order).toEqual(["edited","sized"]);expect(runtime.getSnapshot()).toMatchObject({busy:false,error:""});
  });
  it("gives the images the roles that could not be read with them, and does not take them for none",async()=>{
    const {runtime,loadPreview}=fixture(),read=loadPreview.getMockImplementation()!;
    loadPreview.mockImplementation(async()=>{const data=await read();return {...data,rolesUnread:true,warnings:["other",ROLES_UNREAD],fields:data.fields.map(field=>({...field,channels:field.channels.map(channel=>({...channel,role:null}))}))};});
    await runtime.load("w");
    const {data}=runtime.getSnapshot();expect(data!.fields[0].channels[0].role).toBe("nuclear");expect(data!.rolesUnread).toBe(false);expect(data!.warnings).toEqual(["other"]);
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
    const opening=runtime.load("another");await runtime.requestMetric(area);await opening;
    await runtime.editMask("f1","nuclei","corrected","add",[[1,1],[4,1],[4,4]]);
    expect(adapter.editMask).toHaveBeenCalledTimes(1);expect(writeSpecification).toHaveBeenCalledTimes(writes);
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
  it("allows a text-only consultation in a new workspace without analysis",async()=>{
    const {runtime,adapter}=fixture(false,undefined,true);adapter.getChannelAssignments.mockResolvedValue({version:0,assignments:[]});await ask(runtime,"Plan an experiment");
    expect(adapter.create).toHaveBeenCalledTimes(1);expect(adapter.draft).toHaveBeenCalledTimes(1);expect(adapter.run).not.toHaveBeenCalled();expect(runtime.specification()).toMatchObject({version:2,spec:{processing:null,metrics:[],statistics:{method:{kind:"descriptive"}},channel_assignment_version:0}});expect(runtime.canUndoProposal()).toBe(true);
  });
  it("persists manual settings with channel identity and reloads the same specification",async()=>{
    const {runtime}=fixture();await runtime.load("w");runtime.setSettings(value=>({...value,nuclearProbability:.71}));
    await runtime.saveSettings("nuclei");expect(runtime.specification()).toMatchObject({version:1,spec:{target:"nuclei",channel_assignment_version:1,settings:{nuclearProbability:.71},measurement:{mode:"raw_intensity"}}});
    runtime.setSettings(value=>({...value,nuclearProbability:.2}));await runtime.reload();expect(runtime.getSnapshot().settings.nuclearProbability).toBe(.71);
  });
  it("takes settings that differ in the version of raw values alone for the same, and keeps the candidates",async()=>{
    const settings=defaultRuntimeSettings(),before={version:"1.1.0" as const,mode:"raw_intensity" as const};
    const {runtime,writeSpecification}=fixture(false,{version:7,spec:{channel_assignment_version:1,target:"nuclei",settings,processing:null,measurement:before}});
    await runtime.load("w");await runtime.saveSettings("nuclei");
    expect(writeSpecification).not.toHaveBeenCalled();  // Nothing was changed.
    await runtime.preview("f1","nuclei");expect(runtime.candidateResult("f1","nuclei")).toBeDefined();
    // Another background saved, and the first one again: written anew, in the version of today.
    runtime.setSettings(value=>({...value,background:"automatic"}));await runtime.saveSettings("nuclei");
    expect(runtime.candidateResult("f1","nuclei")).toBeUndefined();
    runtime.setSettings(value=>({...value,background:"raw"}));await runtime.saveSettings("nuclei");
    expect(runtime.specification().spec?.measurement).toEqual({version:"1.3.0",mode:"raw_intensity"});
    expect(runtime.candidateResult("f1","nuclei")).toBeDefined();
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
describe("the images that an import brings",()=>{
  /** A workspace whose images come one after the other: `come` registers some, as the service does, and tells the runtime. */
  function arriving({initial,roles=false,begun=false}:{initial?:import("./use-workspace-runtime").RuntimeSpecification;roles?:boolean;begun?:boolean}={}){
    const context=fixture(false,initial,begun),{adapter,loadPreview}=context,restore=adapter.restore.getMockImplementation()!;let ids:string[]=[],rows:SelectionEntry[]=[];
    const assignments=roles?[{channel_id:"c4",stain:"Hoechst",role:"nuclear"},{channel_id:"c5",stain:"NPM1",role:"measure"}]:[];
    const channels=()=>["Hoechst","NPM1"].map((stain,index)=>({id:`c${index+4}`,label:stain,stain,role:assignments[index]?.role??null}));
    adapter.restore.mockImplementation(async(...args:Parameters<typeof restore>)=>{const value=await restore(...args);
      return {...value,fields:ids.map(id=>({...value.fields[0],id})),selection:{version:1,entries:[...rows,...ids.map(id=>({id,field_id:id,revision_id:null,exclusion_reason:null}))]}} as never;});
    adapter.getChannelAssignments.mockResolvedValue({version:roles?1:0,assignments} as never);
    loadPreview.mockImplementation(async()=>({workspaceId:"w",title:"fixture",channels:channels(),fields:ids.map(id=>({id,label:id,width:10,height:10,channels:channels(),previews:{},results:{}}))}) as never);
    return {...context,register(...next:string[]){ids=[...ids,...next];},keep(next:SelectionEntry[]){rows=next;},
      come(...next:string[]){ids=[...ids,...next];return context.runtime.takeFields();},shown:()=>context.runtime.getSnapshot().data?.fields.map(field=>field.id)};
  }
  const design=(label:string)=>({version:"1.0.0",layout:"single",control_group_id:null,independence_confirmed:false,groups:[{id:"g",label}],runs:[],fields:{}}) as never;
  /** Something that goes on only when it is let. */
  const gate=()=>{let open:()=>void=()=>undefined;const wait=new Promise<void>(resolve=>{open=resolve;});return {open:()=>open(),wait};};
  it("show as they come, and nothing is analysed or sent to the AI by them",async()=>{
    const {runtime,adapter,come,shown}=arriving();await runtime.load("w");expect(shown()).toEqual([]);
    await come("a");expect(shown()).toEqual(["a"]);
    await Promise.all([come("b"),come("c")]);expect(shown()).toEqual(["a","b","c"]);
    expect(runtime.getSnapshot()).toMatchObject({arriving:false,busy:false,error:""});
    expect(adapter.run).not.toHaveBeenCalled();expect(adapter.draft).not.toHaveBeenCalled();
  });
  it("ask for the engine with the first of them, and again only after a minute (#317 SP-10)",async()=>{
    const {runtime,adapter,come}=arriving();await runtime.load("w");expect(adapter.warmEngine).not.toHaveBeenCalled();
    let now=1_000_000;const clock=vi.spyOn(Date,"now").mockImplementation(()=>now);
    try{
      await come("a");await come("b");expect(adapter.warmEngine).toHaveBeenCalledTimes(1);expect(adapter.warmEngine).toHaveBeenLastCalledWith("w");
      now+=70_000;adapter.warmEngine.mockRejectedValueOnce(new ApiError("request_failed",404));
      await come("c");expect(adapter.warmEngine).toHaveBeenCalledTimes(2);expect(runtime.getSnapshot().error).toBe("");
    }finally{clock.mockRestore();}
  });
  it("settle by their stains what a nucleolus is, unless settings were saved before (A02)",async()=>{
    const fresh=arriving({begun:true});await fresh.runtime.workspaceForImages();await fresh.come("a");
    expect(fresh.runtime.getSnapshot().settings.nucleolarDefinition).toMatchObject({source:"marker",marker:"c5"});
    const settings=defaultRuntimeSettings();settings.nucleolarDefinition.relative=.5;
    const saved=arriving({initial:{version:1,spec:{channel_assignment_version:0,target:"nuclei",settings,processing:null,measurement:null}}});
    await saved.runtime.load("w");await saved.come("a");
    expect(saved.runtime.getSnapshot().settings.nucleolarDefinition).toMatchObject({source:"dapi_poor",relative:.5});
  });
  it("go into one new workspace, made with the first of them, and into the open one once it is read",async()=>{
    const {runtime,adapter}=fixture(false,undefined,true);
    expect(await Promise.all([runtime.workspaceForImages(),runtime.workspaceForImages()])).toEqual(["w","w"]);expect(adapter.create).toHaveBeenCalledTimes(1);
    const opened=fixture(),loading=opened.runtime.load("w");
    expect(await opened.runtime.workspaceForImages()).toBe("w");await loading;expect(opened.adapter.create).not.toHaveBeenCalled();
  });
  it("wait for what is being saved, and what is saved next waits for them",async()=>{
    const {runtime,loadPreview,writeSpecification,come,shown}=arriving();await runtime.load("w");
    const writing=gate(),write=writeSpecification.getMockImplementation()!;
    writeSpecification.mockImplementationOnce(async(...value)=>{await writing.wait;return write(...value);});
    const first=runtime.saveExperiment(design("A"));await vi.waitFor(()=>expect(writeSpecification).toHaveBeenCalledTimes(1));
    const taken=come("a");await new Promise(resolve=>setTimeout(resolve,80));expect(shown()).toEqual([]);
    writing.open();await first;await taken;expect(shown()).toEqual(["a"]);
    // What is changed while an image is read is written over what was read with it.
    const reading=gate(),read=loadPreview.getMockImplementation()!,reads=loadPreview.mock.calls.length;
    loadPreview.mockImplementationOnce(async()=>{await reading.wait;return read();});
    const next=come("b");await vi.waitFor(()=>expect(loadPreview).toHaveBeenCalledTimes(reads+1));
    const second=runtime.saveExperiment(design("B"));await new Promise(resolve=>setTimeout(resolve,10));expect(writeSpecification).toHaveBeenCalledTimes(1);
    reading.open();await Promise.all([next,second]);
    expect(writeSpecification.mock.calls.map(([,value])=>value.version)).toEqual([0,1]);
    expect(runtime.experiment()?.groups[0].label).toBe("B");expect(shown()).toEqual(["a","b"]);
  });
  it("show beside a detection that runs, whose candidates stay",async()=>{
    const {runtime,adapter,recipe,register,come,shown}=arriving({roles:true}),ended=gate(),begun=gate();
    const run={id:"registration",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[{field_id:"a",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"job1",recipe,error:null}]};
    Object.assign(adapter,{startWorkspaceRun:vi.fn(async()=>{await begun.wait;return run;}),waitWorkspaceRun:vi.fn(async()=>{await ended.wait;return run;}),currentRun:vi.fn(async()=>undefined),readResult:vi.fn(async()=>result("candidate","a"))});
    register("a");await runtime.load("w");
    const detection=runtime.detectNuclei(["a"]);await vi.waitFor(()=>expect(runtime.detecting).toBe(true));
    // The detection saves its conditions as it starts: until its run exists nothing is read beside it.
    const taken=come("b");await new Promise(resolve=>setTimeout(resolve,80));expect(shown()).toEqual(["a"]);
    begun.open();await taken;expect(shown()).toEqual(["a","b"]);expect(runtime.detecting).toBe(true);
    ended.open();await detection;
    expect(runtime.candidateResult("a","nuclei")?.revision).toBe("candidate");expect(shown()).toEqual(["a","b"]);
  });
  it("are read again when the connection ends for a moment; what stays is said",async()=>{
    vi.useFakeTimers();
    try{
      const {runtime,loadPreview,come,shown}=arriving(),lost=new ApiError("api_unreachable",0);await runtime.load("w");
      loadPreview.mockRejectedValueOnce(lost).mockRejectedValueOnce(lost);
      const taken=come("a");await vi.advanceTimersByTimeAsync(3000);await taken;
      expect(shown()).toEqual(["a"]);expect(runtime.getSnapshot().error).toBe("");
      const read=loadPreview.getMockImplementation()!;loadPreview.mockRejectedValue(lost);
      const next=come("b");await vi.advanceTimersByTimeAsync(8000);await next;
      expect(shown()).toEqual(["a"]);expect(runtime.getSnapshot()).toMatchObject({arriving:false,error:"APIに接続できません。解析サーバーの起動と接続先を確認してください。"});
      loadPreview.mockImplementation(read);await runtime.reload();expect(shown()).toEqual(["a","b"]);
    }finally{vi.useRealTimers();}
  });
  it("leave the names of what an earlier version could not read, until they are taken away in one step",async()=>{
    const {runtime,adapter,keep,come,shown}=arriving();
    const row=(id:string,change:Partial<SelectionEntry>):SelectionEntry=>({id,field_id:null,revision_id:null,exclusion_reason:null,...change});
    keep([row("e1",{intake:{names:["a.czi"],state:"rejected",stage:"register",code:"unsupported_or_invalid_region_image"}}),row("e2",{}),row("left-out",{exclusion_reason:"Upload interrupted"})]);
    await runtime.load("w");expect(runtime.getSnapshot().unread).toEqual([{entry:"e1",names:["a.czi"]},{entry:"e2",names:[]}]);
    await come("a");expect(runtime.getSnapshot().unread).toHaveLength(2);
    adapter.removeImports.mockImplementationOnce(async()=>{keep([]);});
    await runtime.forgetUnread();
    expect(adapter.removeImports).toHaveBeenCalledWith("w",["e1","e2"]);expect(runtime.getSnapshot().unread).toEqual([]);expect(shown()).toEqual(["a"]);
  });
});
describe("connection loss and reconnection (#284 W9)",()=>{
  const unreachable=()=>new ApiError("api_unreachable",0);
  it("opens the workspace when the first load met no answer",async()=>{
    const {runtime,adapter}=fixture();
    adapter.restore.mockRejectedValueOnce(unreachable());
    await expect(runtime.load("w")).rejects.toMatchObject({code:"api_unreachable"});
    await runtime.reconnected();
    expect(runtime.getSnapshot().data?.workspaceId).toBe("w");
    expect(runtime.getSnapshot().error).toBe("");
  });
  it("reconnected: a new workspace started after a saved one is not replaced by the saved one (automated review)",async()=>{
    const {runtime,adapter}=fixture(false,undefined,true);
    // The first images met no answer: the message of that failure does not outlive the reconnection.
    adapter.create.mockRejectedValueOnce(unreachable());
    await runtime.workspaceForImages().catch(()=>undefined);
    expect(runtime.getSnapshot().error).not.toBe("");
    const reads=adapter.restore.mock.calls.length;
    await runtime.reconnected();
    expect(runtime.getSnapshot().data?.workspaceId).toBe("");
    expect(adapter.restore).toHaveBeenCalledTimes(reads);
    expect(runtime.getSnapshot().error).toBe("");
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
  it.each(["applyAnswer","runAnswer"] as const)("records the colour of an answer that names the guessed one as the choice of whoever applies it: %s",async way=>{
    const context=fixture();let decided:"image"|undefined="image";
    const channels=()=>[{id:"c4",label:"c4",stain:null,role:"nuclear" as const},{id:"c5",label:"c5",stain:null,role:"measure" as const}];
    context.loadPreview.mockImplementation(async()=>({workspaceId:"w",title:"fixture",channels:channels(),fields:[{id:"f1",label:"View",width:10,height:10,channels:channels(),...(decided?{decided}:{}),previews:{},results:{}}]}) as never);
    const saveChannelAssignments=vi.fn(async()=>{decided=undefined;});Object.assign(context.adapter,{saveChannelAssignments});
    await context.runtime.load("w");
    const base=(await (context.adapter.draft.getMockImplementation() as unknown as ()=>Promise<{proposal:ValidatedProposal}>)()).proposal;
    const proposal={...base,needs_confirmation:["c4"],draft:{...base.draft,intent:"run" as const,scope:"all" as const,channels:[{token:"c4",stain:null,role:"nuclear"},{token:"c5",stain:null,role:"measure"}]}} as ValidatedProposal;
    context.adapter.draft.mockResolvedValue({proposal,message:message("m-run"),fields:[]} as never);
    const {runtime,adapter}=context,id=(await runtime.requestProposal("核を数えて","f1")).message.id;
    // Nothing is asked: the page and the answer say the same.
    expect(runtime.confirmationOf(id,"f1")).toEqual([]);expect([runtime.canApply(id,"f1"),runtime.canRun(id,"f1")]).toEqual([true,true]);
    await (way==="applyAnswer"?runtime.applyAnswer(id,true,"f1"):runtime.runAnswer(id,"f1"));
    expect(saveChannelAssignments).toHaveBeenCalledTimes(1);expect(saveChannelAssignments.mock.calls[0]).toEqual(["w",expect.not.objectContaining({decided:expect.anything()})]);
    expect(saveChannelAssignments.mock.calls[0]).toEqual(["w",expect.objectContaining({assignments:[{channel_id:"c4",stain:null,role:"nuclear"},{channel_id:"c5",stain:null,role:"measure"}]})]);
    expect(adapter.run).toHaveBeenCalledTimes(1);expect(runtime.getSnapshot().error).toBe("");
    // Of a colour that a person chose already nothing is saved again.
    await runtime.requestProposal("もう一度","f1");await runtime.applyAnswer(id,false,"f1");expect(saveChannelAssignments).toHaveBeenCalledTimes(1);
  });
  describe("taking back an answer that was applied",()=>{
    type Group={id:string;field_ids:string[];channel_ids:string[];assignments:Array<{channel_id:string;stain:string|null;role:string}>;decided?:string};
    const entries=(nuclei:string)=>["c4","c5"].map(id=>({channel_id:id,stain:null,role:id===nuclei?"nuclear":"measure"}));
    /** What is adopted, by image: the colour that the recipe names, for nuclei or for cells that were found with them. */
    const adopted=new Map<string,{target:"nuclei"|"cell";channel:string;unread?:boolean;revision?:string}>();
    async function applied(first:Group[]=[{id:"image-1",field_ids:["f1","f2"],channel_ids:["c4","c5"],assignments:entries("c4"),decided:"image"}],said="c4",used:Record<string,{target:"nuclei"|"cell";channel:string;unread?:boolean;revision?:string}>={}){
      adopted.clear();for(const [id,own] of Object.entries(used))adopted.set(id,own);const context=fixture(false),{adapter,runtime}=context;let groups=first,version=1,ids=["f1","f2"];
      const input=(id:string)=>({id,workspace_id:"w",metadata:{},image_info:{shape:[10,10],channels:[{channel_id:"c4",label:"c4",stain:null},{channel_id:"c5",label:"c5",stain:null}]}});
      const restore=adapter.restore.getMockImplementation()!;adapter.restore.mockImplementation(async()=>({...await restore(),fields:ids.map(input),revisions:[...adopted].map(([id,{target,channel,revision}])=>({id:revision??`r-${id}`,state:"succeeded",created:1,config:{field_ids:[id],
        recipe:target==="nuclei"?{...runtimeRecipe("nuclei",{...nuclear,token:channel},defaultRuntimeSettings(),{},null)}:{id:"region-2d",version:"1.8.0",source:"cellpose_cell",region_set_id:"cell",label:"細胞",defining_channel_id:"c4",nuclear_channel_id:channel,nuclear_revision_id:"n"}}}))}) as never);
      adapter.getChannelAssignments.mockImplementation(async()=>({version,assignments:[],global_field_ids:[],groups}) as never);
      const save=vi.fn(async(_id:string,body:{field_ids:string[];assignments:Group["assignments"];decided?:string})=>{version++;
        groups=[...groups.map(group=>({...group,field_ids:group.field_ids.filter(id=>!body.field_ids.includes(id))})).filter(group=>group.field_ids.length),{id:`g${version}`,channel_ids:["c4","c5"],...body}];});
      Object.assign(adapter,{saveChannelAssignments:save});
      context.loadPreview.mockImplementation(async()=>({workspaceId:"w",title:"fixture",channels:[],fields:ids.map(id=>({id,label:id,width:10,height:10,previews:{},results:(own=>own&&!own.unread?{[own.target]:result(own.revision??`r-${id}`,id)}:{})(adopted.get(id)),...(adopted.has(id)?{adopted:true,restsOn:[adopted.get(id)!.channel]}:{}),...rolesRead(input(id) as never,{version,assignments:[],global_field_ids:[],groups} as never)}))}) as never);
      await runtime.load("w");
      const base=(await (adapter.draft.getMockImplementation() as unknown as ()=>Promise<{proposal:ValidatedProposal}>)()).proposal;
      const proposal={...base,needs_confirmation:[said],draft:{...base.draft,intent:"settings" as const,processing:{...base.draft.processing!,nuclei:{...base.draft.processing!.nuclei!,channel:said}},channels:["c4","c5"].map(token=>({token,stain:null,role:token===said?"nuclear":"measure"}))}} as ValidatedProposal;
      adapter.draft.mockResolvedValue({proposal,message:message("m-roles"),fields:[]} as never);
      await runtime.requestProposal("核を測って","f1");await runtime.applyAnswer("m-roles",false,"f1");
      return {...context,save,roles:()=>Object.fromEntries(groups.flatMap(({field_ids,assignments,decided})=>field_ids.map(id=>[id,[assignments.find(({role})=>role==="nuclear")?.channel_id,decided]]))),
        put:(ids:string[],nuclei:string,decided?:string)=>save("w",{field_ids:ids,assignments:entries(nuclei),...(decided?{decided}:{})}),come:(id:string)=>{ids=[...ids,id];}};
    }
    it("puts back the stains that it recorded, with what stood behind them, and can be applied again",async()=>{
      const {runtime,roles}=await applied();expect(roles()).toEqual({f1:["c4",undefined],f2:["c4",undefined]});
      await runtime.undoProposal();expect(roles()).toEqual({f1:["c4","image"],f2:["c4","image"]});expect(runtime.getSnapshot().settings.nuclearProbability).toBe(.5);
      await runtime.applyAnswer("m-roles",false,"f1");expect(roles()).toEqual({f1:["c4",undefined],f2:["c4",undefined]});
    });
    it("leaves what somebody chose since, and finds anew what later images had taken from it",async()=>{
      const {runtime,roles,put,come}=await applied();
      await put(["f2"],"c5");come("f3");await put(["f3"],"c4","as_person");await runtime.reconnected();
      await runtime.undoProposal();expect(roles()).toEqual({f1:["c4","image"],f2:["c5",undefined],f3:["c4","image"]});
    });
    it.each([["nuclei",{target:"nuclei",channel:"c5"}],["cells found with the nuclei",{target:"cell",channel:"c5"}],["nuclei that could not be read",{target:"nuclei",channel:"c5",unread:true}]] as const)(
      "keeps the colour that adopted results rest on, so that they stay: %s",async(_,own)=>{
      const {runtime,roles}=await applied(undefined,"c5");expect(roles()).toEqual({f1:["c5",undefined],f2:["c5",undefined]});
      adopted.set("f1",own);await runtime.reconnected();
      const shown=()=>Object.values(runtime.getSnapshot().data!.fields[0].results).map(value=>value?.revision),before=shown();if(!("unread" in own))expect(before).toEqual(["r-f1"]);
      await runtime.undoProposal();
      // Nobody adopted anything of the other image: it is as before.
      expect(roles()).toEqual({f1:["c5",undefined],f2:["c4","image"]});expect(shown()).toEqual(before);expect(runtime.getSnapshot().settings.nuclearProbability).toBe(.5);
    });
    it("puts back a guess of the same colour also where its results are adopted, for they stay",async()=>{
      const {runtime,roles}=await applied();adopted.set("f1",{target:"nuclei",channel:"c4"});await runtime.reconnected();
      await runtime.undoProposal();expect(roles()).toEqual({f1:["c4","image"],f2:["c4","image"]});expect(runtime.getSnapshot().data!.fields[0].results.nuclei?.revision).toBe("r-f1");
    });
    it("shows results again that were adopted before the answer in the colour of then",async()=>{
      const {runtime,roles}=await applied(undefined,"c5");adopted.set("f1",{target:"nuclei",channel:"c4"});await runtime.reconnected();
      expect(runtime.getSnapshot().data!.fields[0].results.nuclei).toBeUndefined();
      await runtime.undoProposal();expect(roles().f1).toEqual(["c4","image"]);expect(runtime.getSnapshot().data!.fields[0].results.nuclei?.revision).toBe("r-f1");
    });
    it("brings back what was in use, corrected by hand, when an answer of another colour is taken back",async()=>{
      const context=await applied(undefined,"c5",{f1:{target:"nuclei",channel:"c4",revision:"corrected-1"}}),{runtime,roles}=context,shown=()=>runtime.getSnapshot().data!.fields[0].results.nuclei?.revision;
      const run=vi.fn(),accept=vi.fn(),selectRevision=vi.fn();Object.assign(context.adapter,{run,acceptWorkspaceRun:accept,selectRevision});
      expect(roles().f1).toEqual(["c5",undefined]);expect(shown()).toBeUndefined();
      await runtime.undoProposal();expect(roles()).toEqual({f1:["c4","image"],f2:["c4","image"]});expect(shown()).toBe("corrected-1");
      for(const act of [run,accept,selectRevision])expect(act).not.toHaveBeenCalled();
    });
    it("leaves what is in use as it is saved when the colour is another one: only candidates are found, and the old colour shows it again",async()=>{
      const {runtime,adapter}=await applied([{id:"g0",field_ids:["f1","f2"],channel_ids:["c4","c5"],assignments:entries("c4")}]),shown=()=>runtime.getSnapshot().data!.fields[0].results.nuclei?.revision;
      adopted.set("f1",{target:"nuclei",channel:"c4",revision:"corrected-1"});await runtime.reconnected();expect(shown()).toBe("corrected-1");
      const run=vi.fn(async(_workspace:string,field:string,recipe:Recipe)=>result(`run-${recipe.defining_channel_id}`,field)),selectRevision=vi.fn();Object.assign(adapter,{run,preview:run,selectRevision});
      await runtime.saveAssignments(entries("c5") as never,"f1");expect(shown()).toBeUndefined();
      await runtime.detectNuclei(["f1","f2"]);
      expect(["f1","f2"].map(id=>runtime.candidateResult(id,"nuclei")?.revision)).toEqual(["run-c5","run-c5"]);expect(shown()).toBeUndefined();
      expect([...adopted.entries()]).toEqual([["f1",{target:"nuclei",channel:"c4",revision:"corrected-1"}]]);expect(selectRevision).not.toHaveBeenCalled();
      await runtime.saveAssignments(entries("c4") as never,"f1");expect(shown()).toBe("corrected-1");expect(runtime.candidateResult("f1","nuclei")).toBeUndefined();
    });
    it("finds the nuclei of images whose colour is another one also while another region is worked on, and of no other image",async()=>{
      const {runtime,adapter}=await applied([{id:"g0",field_ids:["f1","f2"],channel_ids:["c4","c5"],assignments:entries("c4")}]);await runtime.saveSettings("nucleoli");
      const run=vi.fn(async(_workspace:string,field:string,recipe:Recipe)=>result(`run-${recipe.defining_channel_id}`,field));Object.assign(adapter,{run,preview:run});
      expect(await runtime.detectNuclei(["f1","f2"])).toEqual([]);expect(run).not.toHaveBeenCalled();
      expect(await runtime.detectNuclei(["f1","f2"],new Set(["f1"]))).toEqual(["f1"]);expect(run.mock.calls.map(([,field,recipe])=>[field,recipe.source])).toEqual([["f1","stardist_nuclear"]]);
    });
    it("names nobody where nothing was saved before",async()=>{
      const {runtime,roles}=await applied([]);expect(roles()).toEqual({f1:["c4",undefined],f2:["c4",undefined]});
      await runtime.undoProposal();expect(roles()).toEqual({f1:["c4","image"],f2:["c4","image"]});
    });
    it("takes back what the answer wrote of the settings, and keeps the groups of images that were placed since",async()=>{
      const {runtime}=await applied();
      const experiment={version:"1.0.0",layout:"single",groups:[{id:"g",label:"A"}],control_group_id:null,runs:[{id:"r",label:"1",performed_on:null,acquired_on:null}],independence_confirmed:false,fields:{f1:{group_id:"g",run_id:"r",sample:null,acquired_on:null}}};
      expect(runtime.specification().spec?.statistics).toBeDefined();
      await runtime.saveExperiment(experiment as never);await runtime.undoProposal();
      expect(runtime.experiment()).toEqual(experiment);expect(runtime.specification().spec?.statistics).toBeUndefined();expect(runtime.specification().spec?.settings.nuclearProbability).toBe(.5);
    });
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
    const settled=[{channel_id:"c4",stain:"Hoechst",role:"nuclear" as const},{channel_id:"c5",stain:"NPM1",role:"measure" as const}];
    await runtime.applySetup({stains:[{fieldIds:["f1"],assignments:settled}],design:design as never});
    // The stain's role as 染色対応 records it (the other channel is measured), and the design with its runs and groups.
    expect(saved).toEqual([expect.objectContaining({assignments:settled,field_ids:["f1"]})]);
    expect(writeSpecification.mock.calls.at(-1)?.[1].spec).toMatchObject({experiment:design});
    expect(runtime.experiment()).toEqual(design);
    // It applies no AI settings and runs nothing; the run follows only from 「適用して実行」.
    expect(adapter.run).not.toHaveBeenCalled();expect(adapter.recordEffect).not.toHaveBeenCalled();
    expect(runtime.canRun(id,"f1")).toBe(true);
    await runtime.runAnswer(id,"f1");
    expect(adapter.run).toHaveBeenCalledTimes(1);expect(adapter.recordEffect).toHaveBeenCalledWith("w",id,"run");
    // An action pressed while such a save is under way waits for it, and is neither refused nor lost.
    const save=(context.adapter as unknown as {saveChannelAssignments:{mockImplementationOnce:(run:()=>Promise<void>)=>void}}).saveChannelAssignments;
    let end:()=>void=()=>undefined;const held=new Promise<void>(resolve=>{end=resolve;}),order:string[]=[];
    save.mockImplementationOnce(async()=>{await held;order.push("settled");});
    const settling=runtime.applySetup({stains:[{fieldIds:["f1"],assignments:settled}],design:null});
    expect(runtime.settingUp).toBe("stains");
    const own=Promise.all([runtime.saveAssignments(settled,["f1"]).then(()=>{order.push("own");}),runtime.saveSettings("nuclei").then(()=>{order.push("next");})]);
    await new Promise(resolve=>setTimeout(resolve,10));expect(order).toEqual([]);
    end();await settling;await own;expect(order).toEqual(["settled","own","next"]);expect(runtime.settingUp).toBeNull();expect(runtime.getSnapshot().error).toBe("");
    expect(saved).toHaveLength(2);saved.length=1;
    // An image that is not there any more is refused before anything is saved.
    await expect(runtime.applySetup({stains:[{fieldIds:["gone"],assignments:settled}],design:null})).rejects.toThrow();
    expect(saved).toHaveLength(1);
  });
  describe("actions that wait for the automatic saving of what new images settle",()=>{
    const stains=(stain:string)=>[{channel_id:"c4",stain,role:"nuclear" as const}],setup=(stain:string)=>({stains:[{fieldIds:["f1"],assignments:stains(stain)}],design:null});
    /** `A` is held until `open`; `FAIL` is refused by the service. */
    async function saving(){
      const context=fixture(false),puts:string[]=[];let open:()=>void=()=>undefined;const held=new Promise<void>(resolve=>{open=resolve;});
      Object.assign(context.adapter,{currentRun:vi.fn(async()=>undefined),saveChannelAssignments:vi.fn(async(workspace:string,{assignments:[{stain}]}:{assignments:Array<{stain:string}>})=>{puts.push(`${workspace} ${stain}`);if(stain==="A"||stain==="FAIL")await held;if(stain==="FAIL")throw new Error("保存できませんでした。");})});
      await context.runtime.load("w");return {...context,puts,open};
    }
    const within=(action:Promise<unknown>)=>Promise.race([action.then(()=>"done",(error:Error)=>error.message),new Promise(resolve=>setTimeout(()=>resolve("never"),300))]);
    it("begin also when the next such saving starts at any moment between",async()=>{
      // How many times the runtime tells of itself while it is free, and how many turns later the next saving starts.
      for(let turns=0;turns<6;turns++)for(let told=1;told<=4;told++){
        const {runtime,open}=await saving();let seen=0,next=false;
        const first=runtime.applySetup(setup("A"));
        runtime.subscribe(()=>{if(next||runtime.getSnapshot().busy||++seen!==told)return;
          void (async()=>{for(let turn=0;turn<turns;turn++)await undefined;if(next||runtime.getSnapshot().busy)return;next=true;await runtime.applySetup(setup("B")).catch(()=>undefined);})();});
        const actions=[runtime.saveAssignments(stains("OWN"),["f1"]),runtime.saveExperiment(emptyDesign("single")),runtime.saveSettings("nuclei")];
        open();await first;
        for(const action of actions)expect(await within(action),`${turns} ${told}`).not.toBe("never");
      }
    },30000);
    it("take their turn behind the detection as well: none is refused because another one waits",async()=>{
      for(const second of ["reading","stains"] as const){
        const {runtime,adapter,recipe,puts}=await saving();let end:()=>void=()=>undefined;const ended=new Promise<void>(resolve=>{end=resolve;});
        const run={id:"r",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"j",recipe,error:null}]};
        Object.assign(adapter,{startWorkspaceRun:vi.fn(async()=>run),waitWorkspaceRun:vi.fn(async()=>{await ended;return run;}),acceptWorkspaceRun:vi.fn(),cancelWorkspaceRun:vi.fn(async()=>{end();return run;}),readResult:vi.fn(async()=>result("candidate"))});
        void runtime.detectNuclei(["f1"]).catch(()=>undefined);await vi.waitFor(()=>expect(adapter).toHaveProperty("startWorkspaceRun.mock.calls.length",1));
        const order:string[]=[],measuring=runtime.saveSettings("nuclei").then(()=>{order.push("first");});
        const own=(second==="reading"?runtime.endDetection():runtime.saveAssignments(stains("OWN"),["f1"])).then(()=>{order.push(second);});
        await measuring;await own;expect(order).toEqual(["first",second]);expect(puts).toEqual(second==="stains"?["w OWN"]:[]);expect(runtime.getSnapshot().error).toBe("");
      }
    });
    it("are given up with the workspace while they wait for its detection",async()=>{
      for(const second of ["reading","stains"] as const){
        const {runtime,adapter,recipe,puts,loadPreview}=await saving();let end:()=>void=()=>undefined;const ended=new Promise<void>(resolve=>{end=resolve;});
        const run={id:"r",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:1,updated:1,steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"candidate",job_id:"j",recipe,error:null}]};
        Object.assign(adapter,{startWorkspaceRun:vi.fn(async()=>run),waitWorkspaceRun:vi.fn(async()=>{await ended;return run;}),cancelWorkspaceRun:vi.fn(async()=>run),readResult:vi.fn(async()=>result("candidate"))});
        void runtime.detectNuclei(["f1"]).catch(()=>undefined);await vi.waitFor(()=>expect(adapter).toHaveProperty("startWorkspaceRun.mock.calls.length",1));
        const own=(second==="reading"?runtime.endDetection():runtime.saveAssignments(stains("OWN"),["f1"])).then(()=>"done",(error:Error)=>error.message);
        const there=await loadPreview();loadPreview.mockResolvedValue({...there,workspaceId:"other"});
        const opening=runtime.load("other");await vi.waitFor(()=>expect(runtime.getSnapshot().data?.workspaceId).toBe("other"));
        end();await opening;expect(await own).toBe("ワークスペースが切り替わったため、操作を中止しました。");expect(puts).toEqual([]);
      }
    });
    it("do not end in another workspace: a reading that waits is given up with the workspace",async()=>{
      const {runtime,loadPreview,open}=await saving(),first=runtime.applySetup(setup("A")).catch(()=>undefined),reading=runtime.endDetection().then(()=>"done",(error:Error)=>error.message);
      const there=await loadPreview();loadPreview.mockResolvedValue({...there,workspaceId:"other"});
      const opening=runtime.load("other");await vi.waitFor(()=>expect(runtime.getSnapshot().data?.workspaceId).toBe("other"));
      open();await first;await opening;expect(await reading).toBe("ワークスペースが切り替わったため、操作を中止しました。");
    });
    it("do not start in another workspace that was opened meanwhile",async()=>{
      const {runtime,loadPreview,puts,open}=await saving(),first=runtime.applySetup(setup("A")).catch(()=>undefined);
      const own=runtime.saveAssignments(stains("OWN"),["f1"]).then(()=>"done",(error:Error)=>error.message);
      const there=await loadPreview();loadPreview.mockResolvedValue({...there,workspaceId:"other"});
      const opening=runtime.load("other");await vi.waitFor(()=>expect(runtime.getSnapshot().data?.workspaceId).toBe("other"));
      open();await first;await opening;
      expect(await own).toBe("ワークスペースが切り替わったため、操作を中止しました。");expect(puts).toEqual(["w A"]);
    });
    it("leave the error of a saving that failed on screen",async()=>{
      const {runtime,open}=await saving(),first=runtime.applySetup(setup("FAIL")).catch(()=>undefined),own=[runtime.saveSettings("nuclei"),runtime.saveSettings("nuclei")];
      open();await first;await Promise.all(own);expect(runtime.getSnapshot().error).toBe("保存できませんでした。");
      // Read, or followed by an action of its own, it is gone.
      await runtime.saveSettings("nuclei");expect(runtime.getSnapshot().error).toBe("");
    });
    it("are given up with 実行を中止 when they are an analysis, and are still saved when not",async()=>{
      const {runtime,adapter,puts,open}=await saving(),first=runtime.applySetup(setup("A"));
      const measuring=runtime.run("nuclei","f1").then(()=>"done",(error:Error)=>error.message),own=runtime.saveAssignments(stains("OWN"),["f1"]);
      runtime.stop();open();await first;await own;
      expect(await measuring).toBe("処理を中止しました。採用済みの領域は保持されています。");expect(adapter.run).not.toHaveBeenCalled();expect(puts).toEqual(["w A","w OWN"]);
    });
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
  it.each([["測定",(runtime:ReturnType<typeof fixture>["runtime"])=>runtime.run("nuclei","f2")],["「この輪郭を使う」 of one image",(runtime:ReturnType<typeof fixture>["runtime"])=>runtime.acceptCandidates("f2","nuclei")]] as const)(
    "%s uses the outlines of the image that was chosen alone: the others of its run stay candidates",async(_,press)=>{
    const {runtime,startWorkspaceRun,acceptWorkspaceRun}=three(recipe=>["f1","f2","f3"].map(id=>step(recipe,id)));
    await runtime.load("w");await runtime.preview("f1","nuclei");expect(startWorkspaceRun).toHaveBeenCalledTimes(1);
    acceptWorkspaceRun.mockImplementationOnce(async(_w:string,id:string)=>({id,workspace_id:"w",spec_version:1,target:"nuclei",state:"adopted" as const,created:1,updated:2,steps:[]}));
    await press(runtime);
    expect(acceptWorkspaceRun.mock.calls).toEqual([["w","preview",["f2"],undefined]]);expect(startWorkspaceRun).toHaveBeenCalledTimes(1);
    expect(["f1","f2","f3"].map(id=>!!runtime.candidateResult(id,"nuclei"))).toEqual([true,false,true]);
    expect(runtime.adoption("nuclei")).toEqual({fields:["f1","f3"],state:"ready",blocking:[]});
  });
  it("leaves an image out after the outlines of another one of its run are used, and keeps those of both for later",async()=>{
    const {runtime,adapter,acceptWorkspaceRun}=three(recipe=>["f1","f2","f3"].map(id=>step(recipe,id)));const rows=["f1","f2","f3"].map(id=>({id:`e-${id}`,field_id:id,revision_id:id==="f1"?"corrected":null,exclusion_reason:null as string|null}));
    Object.assign(adapter,{selection:()=>({version:1,entries:rows})});await runtime.load("w");await runtime.preview("f1","nuclei");adapter.excludeField.mockImplementation(async(_w:string,ids:string|readonly string[],reason:string|null)=>{for(const row of rows)if([ids].flat().includes(row.id))row.exclusion_reason=reason;});
    let accepted:()=>void=()=>undefined;const held=new Promise<void>(resolve=>{accepted=resolve;});
    acceptWorkspaceRun.mockImplementationOnce(async(_w:string,id:string)=>{await held;return {id,workspace_id:"w",spec_version:1,target:"nuclei",state:"adopted" as const,created:1,updated:2,steps:[]};});
    const used=runtime.run("nuclei","f2"),left=runtime.excludeField("f3","blurred");
    await new Promise(resolve=>setTimeout(resolve,150));expect(adapter.excludeField).not.toHaveBeenCalled();
    accepted();await Promise.all([used,left]);expect(adapter.excludeField).toHaveBeenCalledTimes(1);expect(acceptWorkspaceRun.mock.calls).toEqual([["w","preview",["f2"],undefined]]);
    expect(runtime.adoption("nuclei")?.fields).toEqual(["f1"]);expect(runtime.getSnapshot()).toMatchObject({busy:false,error:""});
    // Taken back, it has what was found of it.
    await runtime.excludeField("f3",null);expect(runtime.adoption("nuclei")).toEqual({fields:["f1","f3"],state:"ready",blocking:[]});
  });
  /** f1's nucleoli were tried on the nuclei that a run of three images had found. */
  async function tried(){
    const base=three(recipe=>["f1","f2","f3"].map(id=>step(recipe,id))),{runtime,adapter,recipe,acceptWorkspaceRun}=base;await runtime.load("w");await runtime.preview("f2","nuclei");
    const child={...recipe,version:"1.4.0",region_set_id:"nucleoli",label:"核小体",source:"fiji_nuclear_compartment",compartment:"nucleoli",nuclear_revision_id:"rev-f1",nuclear_channel_id:recipe.defining_channel_id} as unknown as Recipe;
    const trial:Run={id:"trial",workspace_id:"w",spec_version:1,target:"nucleoli",state:"succeeded",created:3,updated:3,steps:[step(recipe,"f1","reused"),step(child,"f1","succeeded",{target:"nucleoli",revision_id:"rev-f1-nucleoli"})]};
    base.startWorkspaceRun.mockImplementationOnce(async()=>trial);const mocked=adapter as unknown as {waitWorkspaceRun:ReturnType<typeof vi.fn<(w:string,id:string)=>Promise<Run>>>},wait=mocked.waitWorkspaceRun.getMockImplementation()!;
    mocked.waitWorkspaceRun.mockImplementation(async(w:string,id:string)=>id==="trial"?trial:await wait(w,id));await runtime.preview("f1","nucleoli");
    acceptWorkspaceRun.mockImplementation(async(_w:string,id:string)=>({id,workspace_id:"w",spec_version:1,target:"nuclei",state:"adopted" as const,created:1,updated:2,steps:[]}));return base;}
  it("uses the nuclei of three images without the nucleoli that were tried on one of them, which wait on",async()=>{
    const {runtime,acceptWorkspaceRun}=await tried();expect(runtime.adoption("nuclei")).toEqual({fields:["f1","f2","f3"],state:"ready",blocking:[]});
    await runtime.acceptRun("nuclei");
    // Each run is asked for what the screen shows of it, and nothing is said of newer outlines.
    expect(acceptWorkspaceRun.mock.calls.map(call=>[call[1],...(call as unknown[]).slice(2)]).sort()).toEqual([["preview",["f2","f3"],undefined],["trial",undefined,"nuclei"]]);
    // The screen stays with the region of the press, also where another one is saved.
    expect([runtime.specification().spec?.target,runtime.getSnapshot().activeTarget]).toEqual(["nucleoli","nuclei"]);
    expect(runtime.getSnapshot().error).toBe("");expect(["f1","f2","f3"].map(id=>runtime.candidateResult(id,"nuclei"))).toEqual([undefined,undefined,undefined]);
    expect(runtime.candidateResult("f1","nucleoli")?.revision).toBe("rev-f1-nucleoli");
    await runtime.acceptRun("nucleoli");expect(acceptWorkspaceRun.mock.calls.at(-1)?.slice(0,2)).toEqual(["w","trial"]);
  });
  it("shows what waits in any run when the workspace is opened, also where the newest is in use",async()=>{
    const {runtime,adapter,recipe}=three(recipe=>[step(recipe,"f1")]);
    const run=(id:string,state:Run["state"],created:number,...fields:string[]):Run=>({id,workspace_id:"w",spec_version:1,target:"nuclei",state,created,updated:created,steps:fields.map(field=>step(recipe,field,"succeeded",{revision_id:`${id}-${field}`}))});
    Object.assign(adapter,{currentRun:vi.fn(async()=>run("used","adopted",9,"f1")),waitingRuns:vi.fn(async()=>[run("newer","succeeded",8,"f3"),run("older","succeeded",7,"f2")])});
    await runtime.load("w");await vi.waitFor(()=>expect(["f1","f2","f3"].map(id=>runtime.candidateResult(id,"nuclei")?.revision)).toEqual([undefined,"older-f2","newer-f3"]));
    expect(runtime.adoption("nuclei")).toEqual({fields:["f2","f3"],state:"ready",blocking:[]});expect(runtime.getSnapshot().looked).toEqual(new Set(["f1","f2","f3"]));
  });
  type Read=(revision:string,...rest:unknown[])=>Promise<SavedResult>;
  it("opens at once where a run goes on, says so on its images, and reads what waits in older runs meanwhile",async()=>{
    const {runtime,adapter,recipe}=three(recipe=>[step(recipe,"f1")]);let read!:()=>void,end!:()=>void;const held=new Promise<void>(done=>{read=done;}),ended=new Promise<void>(done=>{end=done;});
    const run=(id:string,state:"running"|"succeeded",created:number,...fields:string[]):Run=>({id,workspace_id:"w",spec_version:1,target:"nuclei",state,created,updated:created,steps:fields.map(field=>step(recipe,field,state,{revision_id:state==="running"?null:`${id}-${field}`}))});
    const reads=(adapter as unknown as {readResult:ReturnType<typeof vi.fn>}).readResult,whole=reads.getMockImplementation() as unknown as Read;reads.mockImplementation((async(revision,...rest)=>{if(revision.startsWith("older"))await held;return whole(revision,...rest);}) as Read as never);
    Object.assign(adapter,{currentRun:vi.fn(async()=>run("new","running",9,"f1")),waitingRuns:vi.fn(async()=>[run("older","succeeded",7,"f1","f2")]),waitWorkspaceRun:vi.fn(async()=>{await ended;return run("new","succeeded",9,"f1");})});
    const opening=runtime.load("w");await vi.waitFor(()=>expect(runtime.getSnapshot()).toMatchObject({loading:false,busy:true}));
    expect(runtime.getSnapshot().looked).toEqual(new Set(["f1","f2"]));const busy=runtime.getSnapshot().progress.f1;expect(busy).not.toBe("候補を確認");expect(runtime.getSnapshot().progress.f2).toBe("候補を確認");
    read();await vi.waitFor(()=>expect(runtime.candidateResult("f2","nuclei")?.revision).toBe("older-f2"));expect(runtime.getSnapshot().progress.f1).toBe(busy);
    end();await opening;expect(["f1","f2"].map(id=>runtime.candidateResult(id,"nuclei")?.revision)).toEqual(["new-f1","older-f2"]);expect(runtime.getSnapshot()).toMatchObject({loading:false,busy:false});
  });
  it("follows a run without the images whose outlines were changed since it began: the service leaves them out of it",async()=>{
    const {runtime,adapter,recipe}=three(recipe=>[step(recipe,"f1")]);
    const run=(state:"running"|"succeeded",...fields:string[]):Run=>({id:"new",workspace_id:"w",spec_version:1,target:"nuclei",state,created:9,updated:9,steps:fields.map(field=>step(recipe,field,state,{revision_id:state==="running"?null:`new-${field}`}))});
    const said:string[]=[];runtime.subscribe(()=>{said.push(runtime.getSnapshot().progress.f1??"");});
    // f1 was corrected in another tab. f3 takes the place of an image while the run goes on, and belongs to it.
    Object.assign(adapter,{currentRun:vi.fn(async()=>run("succeeded","f2","f3")).mockImplementationOnce(async()=>run("running","f2")),waitingRuns:vi.fn(async()=>[]),waitWorkspaceRun:vi.fn(async(_w:string,_id:string,onState:(run:Run)=>void)=>{onState(run("running","f1","f2"));const end=run("succeeded","f1","f2","f3");onState(end);return end;})});
    await runtime.load("w");
    expect(["f1","f2","f3"].map(id=>runtime.candidateResult(id,"nuclei")?.revision)).toEqual([undefined,"new-f2","new-f3"]);expect(new Set(said)).toEqual(new Set([""]));
  });
  it.each([
    ["the images that it says",async(run:(...fields:string[])=>Run)=>run("f2","f3"),[undefined,"new-f2","new-f3"]],
    ["those of before where another run is the newest by now",async(run:(...fields:string[])=>Run)=>({...run("f3"),id:"other"}),["new-f1","new-f2",undefined]],
    ["those of before where it does not answer",async()=>{throw new Error("no answer");},["new-f1","new-f2",undefined]],
  ] as const)("asks the service once more at the end of a run that it followed, and uses %s",async(_case,answer,found)=>{
    const {runtime,adapter,recipe}=three(recipe=>[step(recipe,"f1")]);
    const run=(state:"running"|"succeeded",...fields:string[]):Run=>({id:"new",workspace_id:"w",spec_version:1,target:"nuclei",state,created:9,updated:9,steps:fields.map(field=>step(recipe,field,state,{revision_id:state==="running"?null:`new-${field}`}))});
    // f3 took another image's place before the first answer, and f1 was corrected in another tab after it was found.
    const currentRun=vi.fn(async():Promise<Run|null>=>answer((...fields)=>run("succeeded",...fields))).mockImplementationOnce(async()=>run("running","f1","f2"));
    Object.assign(adapter,{currentRun,waitingRuns:vi.fn(async()=>[]),waitWorkspaceRun:vi.fn(async(_w:string,_id:string,onState:(run:Run)=>void)=>{onState(run("running","f1","f2","f3"));const end=run("succeeded","f1","f2","f3");onState(end);
      await vi.waitFor(()=>expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("new-f1"));return end;})});
    await runtime.load("w");expect(currentRun).toHaveBeenCalledTimes(2);
    expect(["f1","f2","f3"].map(id=>runtime.candidateResult(id,"nuclei")?.revision)).toEqual(found);expect(Object.keys(runtime.getSnapshot().progress)).toEqual(["f1","f2","f3"].filter((_,at)=>found[at]));expect(runtime.getSnapshot().error).toBe("");
  });
  it("reads no further run, and follows none, for an opening that was left while it read what waits",async()=>{
    const {runtime,adapter,recipe}=three(recipe=>[step(recipe,"f1")]);let read!:()=>void;const held=new Promise<void>(done=>{read=done;}),asked:string[]=[];
    const run=(id:string,state:"running"|"succeeded",created:number,field:string):Run=>({id,workspace_id:"w",spec_version:1,target:"nuclei",state,created,updated:created,steps:[step(recipe,field,state,{revision_id:state==="running"?null:`${id}-${field}`})]});
    const reads=(adapter as unknown as {readResult:ReturnType<typeof vi.fn>}).readResult,whole=reads.getMockImplementation() as unknown as Read;reads.mockImplementation((async(revision,...rest)=>{asked.push(revision);await held;return whole(revision,...rest);}) as Read as never);
    const follow=vi.fn(async()=>new Promise<never>(()=>undefined));
    Object.assign(adapter,{currentRun:vi.fn(async()=>run("new","running",9,"f1")),waitingRuns:vi.fn(async()=>[run("newer","succeeded",8,"f3"),run("older","succeeded",7,"f2")]),waitWorkspaceRun:follow});
    const opening=runtime.load("w");await vi.waitFor(()=>expect(asked).toEqual(["older-f2"]));
    runtime.dispose();read();await opening;
    expect(asked).toEqual(["older-f2"]);expect(follow).not.toHaveBeenCalled();
  });
  const several=(recipe:Recipe)=>(id:string,state:Run["state"],created:number,...fields:string[]):Run=>({id,workspace_id:"w",spec_version:1,target:"nuclei",state,created,updated:created,steps:fields.map(field=>step(recipe,field,state as "running",{revision_id:state==="running"?null:`${id}-${field}`}))});
  const unreadable=(adapter:object,...lost:string[])=>{const reads=(adapter as {readResult:ReturnType<typeof vi.fn>}).readResult,whole=reads.getMockImplementation() as unknown as Read;reads.mockImplementation((async(revision,...rest)=>{if(lost.includes(revision))throw new Error(`${revision} は読めません`);return whole(revision,...rest);}) as Read as never);};
  it.each(["running","succeeded"] as const)("goes on with the newest run, which %s, and with the other older ones where one older run cannot be read, and says so at the end",async newest=>{
    const {runtime,adapter,recipe}=three(recipe=>[step(recipe,"f1")]),run=several(recipe);unreadable(adapter,"older-f2");
    const follow=vi.fn(async()=>run("new","succeeded",9,"f1"));
    Object.assign(adapter,{currentRun:vi.fn(async()=>run("new",newest,9,"f1")),waitingRuns:vi.fn(async()=>[run("newer","succeeded",8,"f3"),run("older","succeeded",7,"f2")]),waitWorkspaceRun:follow});
    await expect(runtime.load("w")).rejects.toThrow("older-f2 は読めません");
    expect(follow).toHaveBeenCalledTimes(newest==="running"?1:0);expect(["f1","f2","f3"].map(id=>runtime.candidateResult(id,"nuclei")?.revision)).toEqual(["new-f1",undefined,"newer-f3"]);
    expect(runtime.getSnapshot()).toMatchObject({busy:false,loading:false,error:"older-f2 は読めません"});expect(runtime.getSnapshot().progress.f1).toBe("候補を確認");
  });
  it("follows the newest run also where nobody can say which older ones wait",async()=>{
    const {runtime,adapter,recipe}=three(recipe=>[step(recipe,"f1")]),run=several(recipe),follow=vi.fn(async()=>run("new","succeeded",9,"f1"));
    Object.assign(adapter,{currentRun:vi.fn(async()=>run("new","running",9,"f1")),waitingRuns:vi.fn(async()=>{throw new Error("待つ実行を読めません");}),waitWorkspaceRun:follow});
    await expect(runtime.load("w")).rejects.toThrow("待つ実行を読めません");expect(follow).toHaveBeenCalledTimes(1);
    expect(runtime.candidateResult("f1","nuclei")?.revision).toBe("new-f1");expect(runtime.getSnapshot()).toMatchObject({busy:false,error:"待つ実行を読めません"});
  });
  it("stops the run that the last opening follows, also after the end of one that was left",async()=>{
    const {runtime,adapter,recipe}=three(recipe=>[step(recipe,"f1")]),run=several(recipe),ends:Array<()=>void>=[],says:Array<(run:Run)=>void>=[],cancel=vi.fn(async()=>undefined);
    let at=0;Object.assign(adapter,{currentRun:vi.fn(async()=>run(`run-${++at}`,"running",at,"f1")),waitingRuns:vi.fn(async()=>[]),cancelWorkspaceRun:cancel,
      waitWorkspaceRun:vi.fn((_w:string,id:string,onState:(run:Run)=>void)=>new Promise<Run>(done=>{says.push(onState);ends.push(()=>done(run(id,"cancelled",1,"f1")));}))});
    const first=runtime.load("w");await vi.waitFor(()=>expect(ends).toHaveLength(1));const second=runtime.load("w");await vi.waitFor(()=>expect(ends).toHaveLength(2));
    // What the run of before still says is no line of this opening.
    const line=runtime.getSnapshot().operation;says[0](run("run-1","running",1,"f1","f2","f3"));expect(runtime.getSnapshot().operation).toBe(line);expect(runtime.getSnapshot().progress.f2).toBeUndefined();
    ends[0]();await first;runtime.stop();expect(cancel.mock.calls).toEqual([["w","run-2"]]);
    ends[1]();await second;expect(runtime.getSnapshot()).toMatchObject({busy:false,loading:false});
  });
  it("forgets the run of the opening before as another analysis is opened, which has none",async()=>{
    const {runtime,adapter,recipe}=three(recipe=>[step(recipe,"f1")]),run=several(recipe),cancel=vi.fn(async()=>undefined);
    Object.assign(adapter,{currentRun:vi.fn(async()=>run("run-1","running",1,"f1")),waitingRuns:vi.fn(async()=>[]),cancelWorkspaceRun:cancel,waitWorkspaceRun:vi.fn(()=>new Promise(()=>undefined))});
    void runtime.load("w");await vi.waitFor(()=>expect(runtime.getSnapshot().loading).toBe(false));
    Object.assign(adapter,{currentRun:vi.fn(async()=>null)});await runtime.load("w");runtime.stop();expect(cancel).not.toHaveBeenCalled();
  });
  it("keeps what was found of a region while another one is worked on, as its own and no other region's",async()=>{
    const {runtime,adapter,startWorkspaceRun}=three(recipe=>["f1","f2","f3"].map(id=>step(recipe,id)));await runtime.load("w");await runtime.preview("f1","nuclei");
    await runtime.saveSettings("nucleoli");
    expect(["f1","f2","f3"].map(id=>runtime.candidateResult(id,"nuclei")?.revision)).toEqual(["rev-f1","rev-f2","rev-f3"]);expect(runtime.candidateResult("f2","nucleoli")).toBeUndefined();expect(runtime.adoption("nucleoli")).toBeNull();
    expect(runtime.adoption("nuclei")?.state).toBe("ready");
    // Cells that wait do not keep the nuclei of new images from being looked for, and stay.
    const cells={id:"region-2d",version:"1.8.0",source:"cellpose_cell",region_set_id:"cell",label:"細胞",defining_channel_id:"c4",nuclear_channel_id:"c4",nuclear_revision_id:"n"} as unknown as Recipe;
    startWorkspaceRun.mockImplementationOnce(async()=>({id:"cells",workspace_id:"w",spec_version:1,target:"cell",state:"succeeded",created:3,updated:3,steps:[{field_id:"f2",target:"cell",state:"succeeded",revision_id:"rev-cell",job_id:null,recipe:cells,error:null}]}) as never);
    const wait=(adapter as unknown as {waitWorkspaceRun:ReturnType<typeof vi.fn>}).waitWorkspaceRun;wait.mockImplementationOnce(async()=>({id:"cells",workspace_id:"w",spec_version:1,target:"cell",state:"succeeded",created:3,updated:3,steps:[{field_id:"f2",target:"cell",state:"succeeded",revision_id:"rev-cell",job_id:null,recipe:cells,error:null}]}));
    await runtime.preview("f2","cell");expect(runtime.candidateResult("f2","cell")?.revision).toBe("rev-cell");
    await runtime.saveSettings("nuclei");expect(runtime.candidateResult("f2","cell")?.revision).toBe("rev-cell");expect(runtime.detectsNuclei()).toBe(true);
  });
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
  it.each(["accept","measure"] as const)("keeps the candidates of cells when nuclei of the same images are adopted: %s",async way=>{
    const {runtime,adapter,startWorkspaceRun,acceptWorkspaceRun}=three(recipe=>[step(recipe,"f3")]),start=startWorkspaceRun.getMockImplementation()!;
    const cells={id:"cells",workspace_id:"w",spec_version:1,target:"cell",state:"succeeded",created:1,updated:1,
      steps:[step({id:"region-2d",version:"1.0.0",source:"manual",region_set_id:"cell",label:"細胞ROI",defining_channel_id:"c4"} as Recipe,"f3","succeeded",{target:"cell",revision_id:"rev-cells"})]} as Run;
    startWorkspaceRun.mockImplementation(async(w,body)=>(body as {target?:string}).target==="cell"?cells:await start(w,body));
    const wait=(adapter as unknown as {waitWorkspaceRun:(w:string,id:string)=>Promise<Run>}),waited=wait.waitWorkspaceRun;wait.waitWorkspaceRun=async(w,id)=>id==="cells"?cells:await waited(w,id);
    await runtime.load("w");await runtime.preview("f3","cell");
    expect(runtime.candidateResult("f3","cell")?.revision).toBe("rev-cells");
    if(way==="accept"){await runtime.preview("f3","nuclei");await runtime.acceptRun("nuclei");}else await runtime.run("nuclei",["f3"]);
    expect(acceptWorkspaceRun.mock.calls.map(call=>call[1])).toEqual([way==="accept"?"preview":"measure"]);
    expect(runtime.candidateResult("f3","nuclei")).toBeUndefined();
    // Which region is saved is no part of the conditions: they stay, also while cells are asked for again.
    expect(runtime.candidateResult("f3","cell")?.revision).toBe("rev-cells");
    startWorkspaceRun.mockImplementation(()=>new Promise(()=>{}));void runtime.preview("f3","cell").catch(()=>undefined);
    await vi.waitFor(()=>expect(runtime.candidateResult("f3","cell")?.revision).toBe("rev-cells"));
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

    // An exclusion or another adoption of its images after the run changes what it was made from: the server would refuse it.
    const changed=three(recipe=>[step(recipe,"f1"),step(recipe,"f2")]);
    await changed.runtime.load("w");await changed.runtime.preview("f1","nuclei");
    expect(changed.runtime.adoption("nuclei")?.state).toBe("ready");
    const row=(field:string,revision_id:string|null=null)=>({id:field,field_id:field,revision_id,exclusion_reason:null});
    changed.adapter.selection.mockImplementation(()=>({version:2,entries:[row("f3","adopted since")]}) as never);
    expect(changed.runtime.adoption("nuclei")?.state).toBe("ready");
    changed.adapter.selection.mockImplementation(()=>({version:3,entries:[row("f2","adopted since"),row("f3","adopted since")]}) as never);
    expect(changed.runtime.adoption("nuclei")).toEqual({fields:["f1","f2"],state:"changed",blocking:[]});
    await expect(changed.runtime.acceptRun("nuclei")).rejects.toThrow("採用できる候補がありません。");
  });
  it.each([["succeeded",[]],["failed",["f2"]]] as const)("keeps the outlines of the others usable when an image is left out, of a run that %s",async(state,failed)=>{
    const run=three(recipe=>["f1","f2","f3"].map(id=>step(recipe,id,failed.includes(id as never)?"failed":"succeeded")),state);
    await run.runtime.load("w");await run.runtime.preview("f1","nuclei").catch(()=>undefined);
    expect(run.runtime.adoption("nuclei")?.state).toBe(state==="failed"?"failed":"ready");
    const read=run.loadPreview.getMockImplementation()!;
    run.loadPreview.mockImplementation(async(...args:Parameters<typeof read>)=>{const value=await read(...args);return {...value,fields:value.fields.map(field=>field.id==="f2"?{...field,exclusionReason:"ピントが合わない"}:field)};});
    run.adapter.selection.mockImplementation(()=>({version:2,entries:[{id:"f2",field_id:"f2",revision_id:null,exclusion_reason:"ピントが合わない"}]}) as never);
    await run.runtime.excludeField("f2","ピントが合わない");
    expect(run.runtime.adoption("nuclei")).toEqual({fields:["f1","f3"],state:"ready",blocking:[]});
    // The images that are counted are named, and no other: nobody approved the outlines of the one that is out.
    run.acceptWorkspaceRun.mockImplementationOnce(async()=>({id:"part",workspace_id:"w",spec_version:1,target:"nuclei",state:"adopted" as const,created:1,updated:2,steps:[]}));
    await run.runtime.acceptRun("nuclei");
    expect(run.acceptWorkspaceRun.mock.calls).toEqual([["w","preview",["f1","f3"],undefined]]);
  });
});
describe("an analysis that is left for a new one",()=>{
  /** One whose nuclei are detected: `finish` ends that. */
  async function detecting({resumed=false}={}){
    const old=fixture(false),{adapter,recipe,runtime}=old;
    const steps=[{field_id:"f1",target:"nuclei" as const,state:"succeeded" as const,revision_id:"candidate",job_id:"job1",recipe,error:null}];
    const run:import("./api-adapter").WorkspaceRun={id:"registration",workspace_id:"w",spec_version:1,target:"nuclei",state:"succeeded",created:1,updated:1,steps};
    let finish:()=>void=()=>undefined,report:(run:import("./api-adapter").WorkspaceRun)=>void=()=>undefined;const finished=new Promise<void>(resolve=>{finish=resolve;});
    const waitWorkspaceRun=vi.fn(async(_w:string,_id:string,told:typeof report)=>{report=told;await finished;return run;}),cancelWorkspaceRun=vi.fn();
    Object.assign(adapter,{startWorkspaceRun:vi.fn(async()=>run),waitWorkspaceRun,acceptWorkspaceRun:vi.fn(),cancelWorkspaceRun,
      currentRun:vi.fn(async()=>resumed?{...run,state:"running" as const,steps:[{...steps[0],state:"running" as const}]}:undefined),readResult:vi.fn(async()=>result("candidate"))});
    void runtime.load("w");await vi.waitFor(()=>expect(resumed?runtime.getSnapshot().operation:runtime.getSnapshot().loading?"":"保存").toMatch(/保存/));
    const detection=resumed?Promise.resolve([]):runtime.detectNuclei(["f1"]);await vi.waitFor(()=>expect(waitWorkspaceRun).toHaveBeenCalledTimes(1));
    return {old,detection,finish,report:()=>report({...run,state:"running",steps:[{...steps[0],state:"running"}]})};
  }
  it.each([["behind the work",false],["that is followed since the opening",true]])("has nothing that needs this page while nuclei are detected %s",async(_,resumed)=>{
    const {old,detection,finish,report}=await detecting({resumed});
    expect(old.runtime.getSnapshot().busy).toBe(true);expect(old.runtime.unfinished()).toBe(false);report();finish();await detection;
  });
  it("the new one begins empty, and opens nothing",async()=>{
    const {runtime,adapter}=fixture(false,undefined,true);
    expect(runtime.getSnapshot()).toMatchObject({busy:false,loading:false,operation:"",error:"",messages:[],progress:{},data:{workspaceId:"",fields:[]}});
    await runtime.workspaceForImages();expect(adapter.create).toHaveBeenCalledTimes(1);expect(adapter.restore).not.toHaveBeenCalled();
  });
  it("has work under way until what needs this page has ended",async()=>{
    const {runtime,adapter,writeSpecification}=fixture(),gate=()=>{let open:()=>void=()=>undefined;const wait=new Promise<void>(resolve=>{open=resolve;});return {wait,open};};
    const opening=runtime.load("w");expect(runtime.getSnapshot().busy).toBe(true);expect(runtime.unfinished()).toBe(false);await opening;expect(runtime.unfinished()).toBe(false);
    const saving=gate(),write=writeSpecification.getMockImplementation()!;writeSpecification.mockImplementationOnce(async(...value)=>{await saving.wait;return write(...value);});
    const saved=runtime.saveSettings("nuclei");expect(runtime.unfinished()).toBe(true);saving.open();await saved;expect(runtime.unfinished()).toBe(false);
    const correcting=gate(),edit=adapter.editMask.getMockImplementation()!;adapter.editMask.mockImplementationOnce(async(...value)=>{await correcting.wait;return edit(...value);});
    const corrected=runtime.editMask("f1","nuclei","corrected","add",[[1,1],[4,1],[4,4]]);expect(runtime.unfinished()).toBe(true);correcting.open();await corrected;expect(runtime.unfinished()).toBe(false);
    const undone=runtime.undo("f1","nuclei");expect(runtime.unfinished()).toBe(true);await undone;expect(runtime.unfinished()).toBe(false);
    const answering=gate(),reply=adapter.draft.getMockImplementation()!;adapter.draft.mockImplementationOnce(async()=>{await answering.wait;return reply();});
    const answered=runtime.requestProposal("x","f1");expect(runtime.unfinished()).toBe(true);answering.open();await answered;expect(runtime.unfinished()).toBe(false);
  });
  it("has work under way until an action that waits for the detection is done",async()=>{
    const {old:{runtime},detection,finish}=await detecting();
    const saved=runtime.saveSettings("nuclei");await vi.waitFor(()=>expect(runtime.getSnapshot().waiting).not.toBe(""));expect(runtime.unfinished()).toBe(true);
    finish();await detection;await saved;expect(runtime.unfinished()).toBe(false);
  });
  it("has work under way until what was asked for while its groups and stains are saved: a measurement counts from the press, also while it waits for its turn",async()=>{
    const {runtime,adapter}=fixture(false);await runtime.load("w");
    let save:()=>void=()=>undefined,end:()=>void=()=>undefined;
    adapter.isSelectionCurrent.mockImplementationOnce(async()=>{await new Promise<void>(resolve=>{save=resolve;});return true;});
    const run=adapter.run.getMockImplementation()!;adapter.run.mockImplementation(async(...value)=>{await new Promise<void>(resolve=>{end=resolve;});return run(...value);});
    const told:boolean[]=[];
    const setting=runtime.applySetup({stains:[],design:null});await vi.waitFor(()=>expect(adapter.isSelectionCurrent).toHaveBeenCalled());expect(runtime.unfinished()).toBe(true);
    const measured=runtime.run("nuclei","f1");expect(runtime.unfinished()).toBe(true);
    const stop=runtime.subscribe(()=>{told.push(runtime.unfinished());});
    save();await setting;await vi.waitFor(()=>expect(adapter.run).toHaveBeenCalledTimes(1));expect(runtime.unfinished()).toBe(true);
    // All the while, without a moment in between.
    expect(new Set(told)).toEqual(new Set([true]));stop();end();await measured;expect(runtime.unfinished()).toBe(false);
    // Two steps that are one for the researcher are one here too.
    const seen:typeof told=[];const over=runtime.subscribe(()=>{seen.push(runtime.unfinished());});
    await runtime.together(async()=>{await runtime.saveSettings("nuclei");await runtime.saveSettings("nuclei");});over();
    expect(seen.pop()).toBe(false);expect(new Set(seen)).toEqual(new Set([true]));
  });
  it("is closed with the measure that was chosen during its detection, and with the one that is being saved",async()=>{
    const area={version:"1.0.0" as const,metric:"area_px",region_set_id:"nuclei" as const,channel_id:null},{old,detection,finish}=await detecting(),close=(runtime:typeof old.runtime)=>{runtime.leave();runtime.dispose();};
    await old.runtime.requestMetric(area);const before=old.writeSpecification.mock.calls.length;
    close(old.runtime);await vi.waitFor(()=>expect(old.writeSpecification.mock.calls.length).toBe(before+1));
    expect(old.writeSpecification.mock.calls.at(-1)![1].spec).toMatchObject({requested_metric:area});finish();await detection;
    const own=fixture();await own.runtime.load("w");
    const saved=own.runtime.requestMetric(area);close(own.runtime);await saved;expect(own.writeSpecification.mock.calls.at(-1)![1].spec).toMatchObject({requested_metric:area});
  });
});
