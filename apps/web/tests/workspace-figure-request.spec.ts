import {lightReads} from "./light-reads";
import {aiReadFixture} from "./ai-read-fixture";
import {noImports} from "./import-service";
import {nucleusTableFixture} from "./nucleus-table-fixture";
import {readFileSync} from "node:fs";
import path from "node:path";
import {expect,test,type BrowserContext,type Page} from "@playwright/test";

/** #347: a figure asked of the AI is the figure that is drawn, without measuring again, and what the researcher chose by
 * hand stays until they ask for it. Transport and UI contract only: fixed response records, not microscopy acceptance. */
const estimates=(JSON.parse(readFileSync(path.join(__dirname,"../../../fixtures/result-summary-cases.json"),"utf8")) as {cases:Array<{estimates:unknown}>}).cases[0].estimates;
const fieldIds=["f1","f2"];
const design={version:"1.0.0",layout:"pair",groups:[{id:"a",label:"Control"},{id:"b",label:"Treatment"}],control_group_id:"a",
  runs:[{id:"r1",label:"Run1",performed_on:null,acquired_on:null}],independence_confirmed:false,
  fields:{f1:{group_id:"a",run_id:"r1",sample:null,acquired_on:null},f2:{group_id:"b",run_id:"r1",sample:null,acquired_on:null}}};
const settings={nuclearMaxSide:null,nuclearProbability:.5,nuclearNms:.3,nucleolarDefinition:{source:"dapi_poor",marker:"",pixelUm:null,relative:.7,algorithm:null},cellDefinition:{source:"manual",channel:""},nucleolarSigma:null,nucleolarRim:null,nucleolarMinimumArea:null,nucleolarMaximumArea:null,background:"raw"};
const detector={engine:"fiji-stardist-2d",model:"Versatile (fluorescent nuclei)",probability:.5,nms:.3,percentile_low:1,percentile_high:99.8};
const recipe={id:"region-2d",version:"1.7.0",source:"stardist_nuclear",region_set_id:"nuclei",label:"核",detection_scale:"nuclear-size/1.1.0",defining_channel_id:"c1",nuclear_role_source:"user_selected_role",detector};
const area={metric:"area",channel:null,region:"nucleus"};
/** The answer as the service gives it: a run request of the comparison on screen, with the images beside it. */
const draft={recipe:"nuclear-intensity",channels:[{token:"c1",stain:"DAPI",role:"nuclear",reason:""}],metrics:[area],
  statistics:{kind:"comparison",test:"paired-t",omnibus:null,association:null,x:null,y:null},additional_analyses:[],figures:[{kind:"paired",...area,analysis_index:0}],
  missing_information:[],reference_ids:[],rationale:"",processing:{version:"1.0.0",nuclei:{channel:"c1",detection_max_side_px:null,detector},nucleoli:null,signal:null,cells:null},
  background:{mode:"raw"},gfp_selection:null,figure_presentation:{composition:"images-quantification",legend_terms:null},intent:"run",answer:"代表画像を並べた図にします。",scope:"all",choices:[],assignments:[]};
type Plot={kind:string;presentation?:{composition?:string}};

async function comparedWorkspace(context:BrowserContext,page:Page,extra:Record<string,unknown>={}){
  let spec:{version:number;spec:Record<string,unknown>}={version:1,spec:{schema_version:"1.0.0",channel_assignment_version:1,target:"nuclei",settings,experiment:design,processing:null,measurement:{version:"1.1.0",mode:"raw_intensity"}}};
  const drawn:Array<{kind:"statistics"|"figure-render";plot:Plot}>=[],runs:unknown[]=[],unexpected:string[]=[],messages:Array<Record<string,unknown>>=[];
  const revisions=fieldIds.map(id=>({id:`m-${id}`,state:"succeeded",created:1,config:{recipe,field_ids:[id],measurement:{version:"1.1.0",mode:"raw_intensity"},backgrounds:{}}}));
  let request:Record<string,unknown>={};
  const figure=(plot:Plot)=>({source_files:["figure.svg"],forms:[{id:"points",kind:"superplot",observations:"points"},{id:"bar",kind:"unit-mean-bar"}],compositions:["quantification","images-quantification"],presentation:plot.presentation,style:{width_mm:89}});
  await lightReads(page);
  await context.route("**/v1/**",async route=>{
    if(await aiReadFixture(route)||await noImports(route))return;
    const req=route.request(),url=new URL(req.url()),target=url.pathname,method=req.method();
    const headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,PATCH,DELETE,OPTIONS"};
    const json=(body:unknown,status=200)=>route.fulfill({status,headers,contentType:"application/json",body:JSON.stringify(body)});
    if(method==="OPTIONS"||target.endsWith("/engine/warm"))return route.fulfill({status:204,headers});
    const body=["POST","PUT","PATCH"].includes(method)?req.postDataJSON()||{}:{};
    if(target==="/v1/session")return json({authenticated:true,retention_hours:24,demo:false});
    if(target==="/v1/workspaces")return json([{id:"w",title:"Transport records",created:1,expires:9999999999,deleted:false}]);
    if(target==="/v1/workspaces/w")return json({id:"w",title:"Transport records",active_revision:null});
    if(target.endsWith("/region-fields"))return json(fieldIds.map((id,index)=>({id,workspace_id:"w",metadata:{display_name:`視野 ${index+1}`},image_info:{shape:[32,32],channels:[{channel_id:"c1",label:"DAPI",stain:"DAPI"}]}})));
    if(target.endsWith("/colours"))return json([]);
    if(target.endsWith("/channel-assignments"))return json({version:1,assignments:[{channel_id:"c1",stain:"DAPI",role:"nuclear"}],global_field_ids:fieldIds,groups:[]});
    if(target.endsWith("/field-links"))return json({version:0,entries:[]});
    if(target.endsWith("/acquisition"))return json({settings:{state:"absent",field_count:2,recorded_field_ids:[],differences:[]},channels:{},pixel_sizes:{state:"absent",field_count:2,known_field_ids:[]},dates:{}});
    // As the API saves it: a plot that was not sent stays out of the answer.
    if(target.endsWith("/analysis-spec")){if(method==="PUT")spec={version:spec.version+1,spec:body.spec};return json(spec);}
    if(target.endsWith("/selection"))return json({version:1,entries:fieldIds.map(id=>({id,field_id:id,revision_id:`m-${id}`,target_revisions:{nuclei:`m-${id}`},exclusion_reason:null}))});
    if(target.endsWith("/revisions"))return json(revisions);
    if(target.endsWith("/runs")){if(method==="POST"){runs.push(body);return json({detail:"no_run_expected"},409);}return json([]);}
    if(target.endsWith("/workspaces/w/jobs"))return json([{id:"cohortjob",kind:"analysis",state:"succeeded",revision_id:"cohort",created:1},...drawn.map((value,index)=>({id:`job${index}`,kind:value.kind,state:"succeeded",revision_id:"cohort",created:index+2}))]);
    if(target.endsWith("/current"))return json({});
    if(target.endsWith("/region-cohorts"))return json({job_id:"cohortjob",revision_id:"cohort"},202);
    if(target.endsWith("/review"))return json({});
    const saved=(index:number)=>({revision_id:"cohort",source_kind:"region-2d",analysis_kind:"region-comparison",region_comparison_version:"2.0.0",spec:request,estimates,comparisons:[],counts:[],warnings:[],source_fields:[],figure:figure(drawn[index].plot)});
    if(target.endsWith("/common-statistics")){if(method==="POST"){request=body;drawn.push({kind:"statistics",plot:body.plot});return json({job_id:`job${drawn.length-1}`},202);}return json(saved(0));}
    if(target.endsWith("/figure-render")){if(method==="POST"){drawn.push({kind:"figure-render",plot:body.plot});return json({job_id:`job${drawn.length-1}`},202);}
      return json({source_job_id:"job0",figure:figure(drawn[Number(target.match(/job(\d+)/)![1])].plot)});}
    const result=target.match(/\/jobs\/job(\d+)\/result$/);if(result){const index=Number(result[1]);return json({...saved(index),spec:{...request,plot:drawn[index].plot},...(index?{source_job_id:"job0"}:{})});}
    if(target.endsWith("/figure.svg"))return route.fulfill({headers,contentType:"image/svg+xml",body:'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 89 60"><rect width="89" height="60" fill="#eee"/></svg>'});
    if(target.endsWith("/region-result")){const rid=target.split("/")[3],fid=rid.slice(2);
      return json({report:{revision_id:rid,protocol_version:"3.0.0",measurement:{version:"1.1.0",mode:"raw_intensity"},field_failures:[],exclusions:[],field_tables:{[fid]:{rows:[1,2].map(region_id=>({region_id,channel_id:"c1",area_px:region_id*10,area_um2:null,mean:30,median:29,integrated:300}))}}},
        masks:{regions:[1,2].map(id=>({id,points:id===1?[[3,3],[12,3],[12,12],[3,12]]:[[18,18],[28,18],[28,28],[18,28]]})),metadata:{mask_revision_id:`mask-${rid}`}},config:{recipe,measurement:{version:"1.1.0",mode:"raw_intensity"},backgrounds:{},confirmed_channel_ids:[]}});}
    if(target.endsWith("/nucleus-table"))return json(nucleusTableFixture({fieldId:url.searchParams.get("field_id")??"f1",revision:target.split("/")[3],channels:[{channel_id:"c1",label:"DAPI",stain:"DAPI"}],nuclei:[1,2]}));
    if(target.endsWith("/preview"))return route.fulfill({headers,contentType:"image/svg+xml",body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="#869fff"/></svg>'});
    const record=revisions.find(value=>target.endsWith(`/revisions/${value.id}`));if(record)return json(record);
    if(target.endsWith("/workspace-selection"))return json({detail:"workspace_selection_not_found"},404);
    if(target.endsWith("/proposal-drafts")){const message={id:`m${messages.length+1}`,field_id:body.field_id??null,created:messages.length+1,text:body.goal,state:"answered",reply:draft.answer,applicable:true,reasons:[],stage:null,effect:"none"};messages.push(message);
      return json({proposal:{protocol:"1.1.0",origin:"llm-draft",requires_adoption:true,draft:{...draft,...extra},needs_confirmation:[],model:"fixture",prompt_version:"fixture",context_sha256:"0".repeat(64)},channels:[{token:"c1",channel_id:"c1",stain:"DAPI"}],fields:[],message});}
    const effect=target.match(/\/assistant-messages\/(\w+)$/);if(effect){const message=messages.find(value=>value.id===effect[1])!;Object.assign(message,{effect:body.effect});return json(message);}
    if(target.endsWith("/assistant-messages"))return json({messages});
    unexpected.push(`${method} ${target}`);return json({detail:"unexpected_transport_route"},404);
  });
  return {drawn,runs,unexpected,figure:()=>spec.spec.figure as {composition_by?:string;plot?:Plot}|undefined};
}
const compositions=(drawn:Array<{plot:Plot}>)=>drawn.map(value=>value.plot.presentation?.composition);
const open=(page:Page,view:string)=>page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:view,exact:true}).click();
async function compareArea(page:Page){
  await page.goto("/workspace?id=w");await open(page,"統計");
  await page.getByRole("complementary",{name:"解析対象"}).getByRole("combobox",{name:"指標",exact:true}).selectOption("area_px");
}
async function ask(page:Page,action:string){
  await page.getByRole("textbox",{name:"AIへの指示"}).fill("細胞の画像も並べて、論文の図にして");await page.getByRole("button",{name:"AIへ送信"}).click();
  const confirm=page.getByRole("button",{name:"確認して送信"}),button=page.getByRole("list",{name:"AI との会話"}).getByRole("button",{name:action,exact:true});
  await expect(confirm.or(button).first()).toBeVisible();if(await confirm.isVisible())await confirm.click();
  await expect(button).toBeVisible();return button;
}

test("a figure asked of the AI is drawn from the result on screen, over a hand choice, and can be undone",async({page,context})=>{
  const fixture=await comparedWorkspace(context,page);await compareArea(page);
  await expect.poll(()=>fixture.drawn.length).toBe(1);
  await open(page,"グラフ");
  const composition=page.getByRole("combobox",{name:"構成",exact:true});
  await expect(composition).toHaveValue("quantification");
  // Chosen by hand: images, then the quantification alone. The draft says who chose it.
  await composition.selectOption("images-quantification");await expect.poll(()=>compositions(fixture.drawn)).toEqual(["quantification","images-quantification"]);
  await composition.selectOption("quantification");await expect.poll(()=>fixture.figure()).toMatchObject({composition_by:"researcher",plot:{presentation:{composition:"quantification"}}});
  await open(page,"統計");
  await (await ask(page,"図に反映")).click();
  // グラフ opens with the images, and nothing is detected, measured or calculated again.
  await expect(composition).toHaveValue("images-quantification");
  await expect.poll(()=>fixture.figure()).toMatchObject({composition_by:"proposal"});
  await expect(page.getByRole("combobox",{name:"形",exact:true})).toHaveValue("points");
  expect(fixture.runs).toEqual([]);expect(fixture.drawn.filter(value=>value.kind==="statistics")).toHaveLength(1);
  await page.getByRole("button",{name:"AIの会話を開く",exact:true}).click();
  await page.getByRole("button",{name:"AIによる設定変更を戻す",exact:true}).click();
  // The settings share the AI's column at this width: one press shows them.
  await page.getByRole("group",{name:"右の列の切替"}).getByRole("button",{name:"設定",exact:true}).click();
  await expect(composition).toHaveValue("quantification");expect(fixture.figure()?.composition_by).toBe("researcher");
  // Opened again, the figure keeps the choice that was brought back.
  await compareArea(page);await open(page,"グラフ");await expect(composition).toHaveValue("quantification");
  expect(fixture.unexpected).toEqual([]);
});

test("the first look at グラフ after 「図に反映」 draws the images",async({page,context})=>{
  const fixture=await comparedWorkspace(context,page);await compareArea(page);
  await expect.poll(()=>fixture.drawn.length).toBe(1);
  const apply=await ask(page,"図に反映");
  // With the AI panel open the text column narrows to one: the figure being talked about stays in view, first.
  await page.setViewportSize({width:1366,height:768});
  await expect(page.getByRole("img",{name:"保存された解析結果のグラフ"})).toBeInViewport({ratio:.9});
  await apply.click();
  await expect.poll(()=>compositions(fixture.drawn)).toEqual(["quantification","images-quantification"]);
  expect(fixture.drawn[1]).toMatchObject({kind:"figure-render",plot:{kind:"superplot"}});
  expect(fixture.runs).toEqual([]);expect(fixture.unexpected).toEqual([]);
});

test("an answer that also asks for another measure is run, not taken as a figure",async({page,context})=>{
  const fixture=await comparedWorkspace(context,page,{metrics:[area,{metric:"mean_raw",channel:"c1",region:"nucleus"}]});await compareArea(page);
  await expect.poll(()=>fixture.drawn.length).toBe(1);
  await ask(page,"適用して実行");
  await expect(page.getByRole("button",{name:"図に反映",exact:true})).toHaveCount(0);
});

test("Enter sends the instruction, and Shift+Enter starts a new line in it",async({page,context})=>{
  const fixture=await comparedWorkspace(context,page);await compareArea(page);
  await expect.poll(()=>fixture.drawn.length).toBe(1);
  const box=page.getByRole("textbox",{name:"AIへの指示"}),sent=page.getByRole("list",{name:"AI との会話"}).getByRole("button",{name:"図に反映",exact:true});
  // An empty instruction is not sent and gets no line.
  await box.press("Enter");await expect(box).toHaveValue("");
  await box.fill("細胞の画像も並べて");await box.press("Shift+Enter");await box.pressSequentially("論文の図にして");
  await expect(box).toHaveValue("細胞の画像も並べて\n論文の図にして");await expect(sent).toHaveCount(0);
  const requested=page.waitForRequest(request=>request.method()==="POST"&&request.url().endsWith("/proposal-drafts"));
  await box.press("Enter");
  const confirm=page.getByRole("button",{name:"確認して送信"});await expect(confirm.or(sent).first()).toBeVisible();if(await confirm.isVisible())await confirm.click();
  expect((await requested).postDataJSON().goal).toBe("細胞の画像も並べて\n論文の図にして");
  await expect(sent).toBeVisible();await expect(box).toHaveValue("");expect(fixture.unexpected).toEqual([]);
});

test("why a figure could not be drawn is said above the figure",async({page,context})=>{
  const fixture=await comparedWorkspace(context,page);await compareArea(page);
  await expect.poll(()=>fixture.drawn.length).toBe(1);
  await open(page,"グラフ");
  await page.route("**/figure-render",route=>route.request().method()==="POST"?route.fulfill({status:500,contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:"{}"}):route.fallback());
  const size=page.getByRole("combobox",{name:"大きさ",exact:true});await size.selectOption({index:1});
  const alert=page.getByRole("region",{name:"図の作成・保存"}).getByRole("alert");await expect(alert).toBeVisible();
  // In the figure's own column, not among the settings beside it, and in view.
  const said=(await alert.boundingBox())!,control=(await size.boundingBox())!;
  expect(said.x+said.width<=control.x||said.x>=control.x+control.width).toBe(true);await expect(alert).toBeInViewport();
  // Scrolled down a tall figure, it is still in view: a save that fails there is not silent.
  await page.setViewportSize({width:1100,height:320});
  const moved=await alert.evaluate(node=>{let box=node.parentElement;while(box&&!/auto|scroll/.test(getComputedStyle(box).overflowY))box=box.parentElement;box!.scrollTop=box!.scrollHeight;return box!.scrollTop;});
  expect(moved).toBeGreaterThan(40);await expect(alert).toBeInViewport();
});

test("going from the settings to the AI saves what was set, and a failure is said beside the results",async({page,context})=>{
  const fixture=await comparedWorkspace(context,page);await compareArea(page);
  await expect.poll(()=>fixture.drawn.length).toBe(1);
  await open(page,"グラフ");
  const size=page.getByRole("combobox",{name:"大きさ",exact:true}),column=page.getByRole("group",{name:"右の列の切替"});
  await expect(size).toBeVisible();
  // The redraw that the change starts fails.
  await page.route("**/figure-render",route=>route.request().method()==="POST"?route.fulfill({status:500,contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:"{}"}):route.fallback());
  const before=JSON.stringify(fixture.figure());
  await size.selectOption({index:1});await column.getByRole("button",{name:"AI",exact:true}).click();
  await expect.poll(()=>JSON.stringify(fixture.figure())).not.toBe(before);
  await expect(size).toBeHidden();
  await expect(page.getByRole("region",{name:"図の作成・保存"}).getByRole("alert")).toBeVisible();
});
