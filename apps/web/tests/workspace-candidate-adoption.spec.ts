import {lightReads} from "./light-reads";
import {aiReadFixture} from "./ai-read-fixture";
import {noImports} from "./import-service";
import {nucleusTableFixture} from "./nucleus-table-fixture";
import {expect,test,type BrowserContext,type Page} from "@playwright/test";
import type {Recipe,WorkspaceRun,WorkspaceSelection} from "../src/lib/workspace/api-adapter";

/** #326 D4: 統計 names the candidates of a run apart from the fields never measured, and only the researcher adopts them.
 * Transport/UI contract only: fixed response records, not microscopy acceptance. */
const design={version:"1.0.0",layout:"pair",groups:[{id:"a",label:"Control"},{id:"b",label:"Treatment"}],control_group_id:"a",
  runs:[{id:"r1",label:"Run1",performed_on:null,acquired_on:null}],independence_confirmed:false,acquisition_confirmed:true,
  fields:{f1:{group_id:"a",run_id:"r1",sample:null,acquired_on:null},f2:{group_id:"b",run_id:"r1",sample:null,acquired_on:null},
    f3:{group_id:"a",run_id:"r1",sample:null,acquired_on:null},f4:{group_id:"b",run_id:"r1",sample:null,acquired_on:null}}};

/** Four fields, none adopted. The saved run of 「適用して実行」 holds candidates on f1 and f2 (and failed f3 when `failed`);
 * f4 was never run. A measurement run started from 統計 answers the fields it is asked for. */
async function candidateWorkspace(context:BrowserContext,page:Page,failed=false){
  const fieldIds=["f1","f2","f3","f4"];
  const fields=fieldIds.map((id,index)=>({id,workspace_id:"w",metadata:{display_name:`視野 ${index+1}`},image_info:{shape:[32,32],channels:[{channel_id:"c1",label:"DAPI",stain:"DAPI"}]}}));
  let selection:WorkspaceSelection={version:1,entries:fieldIds.map(id=>({id,field_id:id,revision_id:null,exclusion_reason:null}))};
  // The specification as the workspace saves it: showing a measure (requested_metric) leaves the run's candidates current.
  const settings={nuclearMaxSide:null,nuclearProbability:.5,nuclearNms:.3,nucleolarDefinition:{source:"dapi_poor",marker:"",pixelUm:null,relative:.7,algorithm:null},cellDefinition:{source:"manual",channel:""},nucleolarSigma:null,nucleolarRim:null,nucleolarMinimumArea:null,nucleolarMaximumArea:null,background:"raw"};
  let spec:{version:number;spec:Record<string,unknown>|null}={version:1,spec:{schema_version:"1.0.0",channel_assignment_version:1,target:"nuclei",settings,experiment:design,processing:null,measurement:{version:"1.1.0",mode:"raw_intensity"}}};
  const recipe:Recipe={id:"region-2d",version:"1.7.0",source:"stardist_nuclear",region_set_id:"nuclei",label:"核",defining_channel_id:"c1",nuclear_role_source:"recorded_stain"};
  const step=(field_id:string,revision:string,state:WorkspaceRun["steps"][number]["state"]="succeeded")=>({field_id,target:"nuclei" as const,state,revision_id:state==="failed"?null:revision,job_id:null,recipe:state==="failed"?null:recipe,error:state==="failed"?"field_image_unreadable":null});
  const runs:Record<string,WorkspaceRun>={preview:{id:"preview",workspace_id:"w",spec_version:1,target:"nuclei",state:failed?"failed":"succeeded",created:1,updated:1,
    steps:[step("f1","c-f1"),step("f2","c-f2"),...(failed?[step("f3","","failed")]:[])]}};
  const started:Array<Record<string,unknown>>=[],accepted:string[]=[],unexpected:string[]=[];
  const revisions=()=>Object.values(runs).flatMap(run=>run.steps.filter(value=>value.revision_id).map(value=>({id:value.revision_id!,state:"succeeded",created:run.created,config:{recipe,field_ids:[value.field_id],measurement:{version:"1.1.0",mode:"raw_intensity"},backgrounds:{}}})));
  await lightReads(page);
  await context.route("**/v1/**",async route=>{
    if(await aiReadFixture(route)||await noImports(route))return;
    const req=route.request(),path=new URL(req.url()).pathname,method=req.method();
    const headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,DELETE,OPTIONS"};
    const json=(body:unknown,status=200)=>route.fulfill({status,headers,contentType:"application/json",body:JSON.stringify(body)});
    if(method==="OPTIONS")return route.fulfill({status:204,headers});
    if(method==="POST"&&/^\/v1\/workspaces\/[^/]+\/engine\/warm$/.test(path))return route.fulfill({status:204,headers});
    if(path==="/v1/intake/inspect")return json({role:"image",code:null,found:null,shape:[32,32],channel_names:null,thumbnail_png:null});
    const body=method==="POST"||method==="PUT"?req.postDataJSON()||{}:{};
    if(path==="/v1/session")return json({authenticated:true,retention_hours:24,demo:false});
    if(path==="/v1/workspaces")return json([{id:"w",title:"Transport records",created:1,expires:9999999999,deleted:false}]);
    if(path==="/v1/workspaces/w")return json({id:"w",title:"Transport records",active_revision:null});
    if(path.endsWith("/region-fields"))return json(fields);
    if(path.endsWith("/colours"))return json([]);
    if(path.endsWith("/channel-assignments"))return json({version:1,assignments:[{channel_id:"c1",stain:"DAPI",role:"nuclear"}],global_field_ids:fieldIds,groups:[]});
    if(path.endsWith("/field-links"))return json({version:0,entries:[]});
    if(path.endsWith("/acquisition"))return json({settings:{state:"absent",field_count:1,recorded_field_ids:[],differences:[]},channels:{},pixel_sizes:{state:"absent",field_count:1,known_field_ids:[]},dates:{}});
    if(path.endsWith("/analysis-spec")){if(method==="PUT")spec={version:spec.version+1,spec:body.spec};return json(spec);}
    if(path.endsWith("/selection")){if(method==="POST"){if(body.version!==selection.version)return json({detail:"workspace_selection_changed"},409);selection={...body,version:selection.version+1};}return json(selection);}
    if(path.endsWith("/revisions"))return json(revisions());
    // The saved run is read back when the workspace opens; a run's specification stays current (only the measure shown is saved).
    if(path.endsWith("/workspaces/w/runs")){
      if(method==="POST"){started.push(body);const ids=body.field_ids as string[];
        const run:WorkspaceRun={id:"measure",workspace_id:"w",spec_version:body.spec_version,target:"nuclei",state:"succeeded",created:2,updated:2,steps:ids.map(id=>step(id,`m-${id}`))};
        runs.measure=run;return json(run,202);}
      return json(Object.values(runs).map(run=>({...run,spec_current:true})));
    }
    const accept=path.match(/\/runs\/([^/]+)\/accept$/);
    if(accept){const run=runs[accept[1]];
      // The API refuses what cannot be adopted: a run that did not succeed.
      if(run.state!=="succeeded")return json({detail:"analysis_run_not_complete"},409);
      accepted.push(run.id);runs[run.id]={...run,state:"adopted"};
      selection={version:selection.version+1,entries:selection.entries.map(entry=>{const value=run.steps.find(item=>item.field_id===entry.field_id);return value?{...entry,revision_id:value.revision_id,target_revisions:{nuclei:value.revision_id!}}:entry;})};
      return json(runs[run.id]);}
    const run=path.match(/\/workspaces\/w\/runs\/([^/]+)$/);if(run)return json(runs[run[1]]);
    if(path.endsWith("/jobs"))return json([]);
    if(path.endsWith("/current"))return json({});
    if(path.endsWith("/region-cohorts"))return json({job_id:"cohortjob",revision_id:"cohort"},202);
    if(path.endsWith("/review"))return json({});
    if(path.endsWith("/common-statistics")){if(method==="POST")return json({job_id:"stats"},202);return json({revision_id:"cohort",source_kind:"region-2d",analysis_kind:"region-comparison",region_comparison_version:"2.0.0",spec:{},comparisons:[],counts:[],warnings:[],source_fields:[],figure:{source_files:[]}});}
    if(path.endsWith("/region-result")){const rid=path.split("/")[3],fid=new URL(req.url()).searchParams.get("field_id")??rid.slice(2);
      return json({report:{revision_id:rid,protocol_version:"3.0.0",measurement:{version:"1.1.0",mode:"raw_intensity"},field_failures:[],exclusions:[],field_tables:{[fid]:{rows:[1,2].map(region_id=>({region_id,channel_id:"c1",area_px:region_id*10,area_um2:null,mean:30,median:29,integrated:300}))}}},
        masks:{regions:[1,2].map(id=>({id,points:id===1?[[3,3],[12,3],[12,12],[3,12]]:[[18,18],[28,18],[28,28],[18,28]]})),metadata:{mask_revision_id:`mask-${rid}`}},config:{recipe,measurement:{version:"1.1.0",mode:"raw_intensity"},backgrounds:{},confirmed_channel_ids:[]}});}
    if(path.endsWith("/nucleus-table")){const rid=path.split("/")[3];return json(nucleusTableFixture({fieldId:new URL(req.url()).searchParams.get("field_id")??"f1",revision:rid,channels:[{channel_id:"c1",label:"DAPI",stain:"DAPI"}],nuclei:[1,2]}));}
    if(path.endsWith("/preview"))return route.fulfill({headers,contentType:"image/svg+xml",body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="#869fff"/></svg>'});
    const record=revisions().find(value=>path.endsWith(`/revisions/${value.id}`));if(record)return json(record);
    if(path.endsWith("/workspace-selection"))return json({detail:"workspace_selection_not_found"},404);
    // The answer whose 「適用して実行」 made the candidates (#284 W7).
    if(path.endsWith("/assistant-messages"))return json({messages:[{id:"m1",field_id:null,created:1,text:"核の面積を比べて",state:"answered",reply:"核の面積を群で比べます。",applicable:true,reasons:[],stage:null,effect:"run"}]});
    unexpected.push(`${method} ${path}`);return json({detail:"unexpected_transport_route"},404);
  });
  return {runs,step,started,accepted,unexpected,selection:()=>selection};
}

async function openStatistics(page:Page){
  const navigation=page.getByRole("navigation",{name:"作業の切替"});
  await navigation.getByRole("button",{name:"統計",exact:true}).click();
  await page.getByRole("complementary",{name:"解析対象"}).getByRole("combobox",{name:"指標",exact:true}).selectOption("area_px");
  return page.getByRole("region",{name:"測定結果の統計解析"});
}

test("統計 names a run's candidates apart from unmeasured fields; adopting them is the researcher's action, and 「必要な測定値を計算」 measures only the others",async({page,context})=>{
  const fixture=await candidateWorkspace(context,page);await page.goto("/workspace?id=w");
  // The image says how many fields its adoption covers (all the run's fields, not only the one on screen).
  await expect(page.getByRole("button",{name:"この輪郭で 2 視野を比べる",exact:true})).toBeVisible();
  // The same action under the AI answer that made the candidates.
  await page.getByRole("button",{name:"AIの会話を開く",exact:true}).click();
  await expect(page.getByRole("list",{name:"AI との会話"}).getByRole("group",{name:"候補の採用"}).getByRole("button",{name:"この輪郭で 2 視野を比べる",exact:true})).toBeVisible();
  const panel=await openStatistics(page);
  const candidates=panel.getByRole("group",{name:"検出した輪郭"});
  await expect(candidates.getByText("検出した輪郭：2 視野",{exact:true})).toBeVisible();
  // One place to go on: the condition's card, where the result will stand (#337).
  await expect(candidates).toHaveCount(1);
  // Measuring the others first would change what the run was made from: the candidates are adopted first.
  await expect(panel.getByText("2 視野の測定が未完了です。",{exact:true})).toBeVisible();
  await expect(panel.getByRole("button",{name:"必要な測定値を計算",exact:true})).toHaveCount(0);
  expect(fixture.accepted).toEqual([]);
  await candidates.getByRole("button",{name:"この輪郭で 2 視野を比べる",exact:true}).click();
  await expect.poll(()=>fixture.accepted).toEqual(["preview"]);
  await expect(candidates).toHaveCount(0);
  await expect(panel.getByRole("button",{name:"画像：未測定 2 視野",exact:true})).toBeVisible();
  await expect(panel.getByText("2 視野の測定が未完了です。",{exact:true})).toBeVisible();
  await panel.getByRole("button",{name:"必要な測定値を計算",exact:true}).click();
  await expect.poll(()=>fixture.started.length).toBe(1);
  expect(fixture.started[0]).toMatchObject({field_ids:["f3","f4"],purpose:"measurement"});
  await expect.poll(()=>fixture.accepted).toEqual(["preview","measure"]);
  await expect(panel.getByText(/視野の測定が未完了です/)).toHaveCount(0);
  expect(fixture.selection().entries.map(entry=>entry.revision_id)).toEqual(["c-f1","c-f2","m-f3","m-f4"]);
  expect(fixture.unexpected).toEqual([]);
});

test("going on from 統計 compares the nuclear area, set before the outlines are adopted (#337)",async({page,context})=>{
  await candidateWorkspace(context,page);await page.goto("/workspace?id=w");
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"統計",exact:true}).click();
  const metric=page.getByRole("complementary",{name:"解析対象"}).getByRole("combobox",{name:"指標",exact:true}),shown=()=>metric.evaluate((select:HTMLSelectElement)=>select.selectedOptions[0]?.text);
  expect(await shown()).toBe("平均輝度");
  // 統計 calculates what it shows as soon as the outlines are adopted: the area has to be shown by then.
  const during:Array<string|undefined>=[];
  await page.route("**/runs/*/accept",async route=>{if(route.request().method()==="POST")during.push(await shown());await route.fallback();});
  await page.getByRole("group",{name:"検出した輪郭"}).getByRole("button",{name:"この輪郭で 2 視野を比べる",exact:true}).click();
  await expect.poll(()=>during).toEqual(["面積"]);
  await expect.poll(shown).toBe("面積");
});

test("the statistics of an analysis that is left are calculated once it is shown again, and not behind another one",async({page,context})=>{
  const fixture=await candidateWorkspace(context,page),calculated:string[]=[];await page.goto("/workspace?id=w");
  page.on("request",request=>{if(request.method()==="POST"&&/\/(region-cohorts|common-statistics)$/.test(request.url()))calculated.push(request.url());});
  const panel=await openStatistics(page);await panel.getByRole("group",{name:"検出した輪郭"}).getByRole("button",{name:"この輪郭で 2 視野を比べる",exact:true}).click();await expect.poll(()=>fixture.accepted).toEqual(["preview"]);
  let go!:()=>void;const free=new Promise<void>(done=>{go=done;});await page.route("**/runs/measure/accept",async route=>{await free;await route.fallback();});
  await panel.getByRole("button",{name:"必要な測定値を計算",exact:true}).click();await expect.poll(()=>fixture.started.length).toBe(1);
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"画像",exact:true}).click();await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"統計",exact:true}).click();const before=calculated.length;
  await page.getByRole("button",{name:"新しいワークスペース",exact:true}).click();await expect(page.getByRole("button",{name:"画像を選択",exact:true})).toBeVisible();
  go();await expect.poll(()=>fixture.accepted).toEqual(["preview","measure"]);await page.waitForTimeout(1500);expect(calculated).toHaveLength(before);
  await page.goBack();await expect.poll(()=>calculated.length).toBeGreaterThan(before);expect(fixture.unexpected).toEqual([]);
});

test("a run with a failed field offers no adoption: 統計 and the image say why and what to do, and 「必要な測定値を計算」 adopts no candidate",async({page,context})=>{
  const fixture=await candidateWorkspace(context,page,true);await page.goto("/workspace?id=w");
  const reason="1 視野の解析に失敗したため、輪郭を使えません。失敗した視野を除外するか、もう一度実行してください。";
  await expect(page.getByText(reason,{exact:true}).filter({visible:true})).toBeVisible();
  await expect(page.getByRole("button",{name:/^この輪郭/})).toHaveCount(0);
  await expect(page.getByRole("button",{name:"もう一度実行",exact:true})).toBeVisible();
  const panel=await openStatistics(page);
  const candidates=panel.getByRole("group",{name:"検出した輪郭"});
  await expect(candidates.getByText("検出した輪郭：2 視野",{exact:true})).toBeVisible();
  await expect(candidates.getByText(reason,{exact:true})).toBeVisible();
  await expect(candidates.getByRole("button",{name:"失敗した視野を表示",exact:true})).toBeVisible();
  await expect(panel.getByRole("button",{name:/^この輪郭/})).toHaveCount(0);
  // The failed field and the field never run have neither a result nor a candidate: only they are measured.
  await expect(panel.getByText("2 視野の測定が未完了です。",{exact:true})).toBeVisible();
  await panel.getByRole("button",{name:"必要な測定値を計算",exact:true}).click();
  await expect.poll(()=>fixture.started.length).toBe(1);
  expect(fixture.started[0]).toMatchObject({field_ids:["f3","f4"],purpose:"measurement"});
  await expect.poll(()=>fixture.accepted).toEqual(["measure"]);
  expect(fixture.selection().entries.map(entry=>entry.revision_id)).toEqual([null,null,"m-f3","m-f4"]);
  // 「失敗した視野を表示」 opens the failed field in 画像, where it is excluded or tried again.
  await candidates.getByRole("button",{name:"失敗した視野を表示",exact:true}).click();
  await expect(page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"画像",exact:true})).toHaveAttribute("aria-current","page");
  await expect(page.getByRole("complementary",{name:"視野一覧"}).getByRole("button",{name:/^視野 3 /})).toHaveAttribute("aria-pressed","true");
  expect(fixture.accepted).toEqual(["measure"]);
  expect(fixture.unexpected).toEqual([]);
});

test("values of candidate nucleoli are named as candidates on the image, for a measure only the nucleus table holds (#345)",async({page,context})=>{
  const fixture=await candidateWorkspace(context,page);
  const headers=()=>({"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,DELETE,OPTIONS"});
  const nuclear={id:"region-2d",version:"1.7.0",source:"stardist_nuclear",region_set_id:"nuclei",label:"核",defining_channel_id:"c1",nuclear_role_source:"recorded_stain"};
  const nucleolar=(field:string)=>({id:"region-2d",version:"1.4.0",source:"fiji_nuclear_compartment",region_set_id:"nucleoli",label:"核小体",compartment:"nucleoli",defining_channel_id:"c1",nuclear_revision_id:`c-${field}`,nuclear_channel_id:"c1",
    detector:{engine:"cytellect-nucleolar-v2",protocol_version:"2.0.0",source:"dapi_poor",smoothing_sigma_px:2,rim_exclusion_px:4,relative_threshold:.7,marker_fraction:.4,background_radius_px:10,minimum_area_px:4,maximum_area_px:null,minimum_solidity:.6}});
  const step=(field_id:string,target:string,revision_id:string,recipe:unknown)=>({field_id,target,state:"succeeded",revision_id,job_id:null,recipe,error:null});
  // The run of an answer that asked for the eccentricity of the nucleoli: its nuclei and nucleoli are candidates.
  await page.route("**/v1/workspaces/w/runs",async route=>{if(route.request().method()!=="GET")return route.fallback();
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify([{id:"preview",workspace_id:"w",spec_version:1,spec_current:true,target:"nucleoli",state:"succeeded",created:1,updated:1,
      steps:["f1","f2"].flatMap(id=>[step(id,"nuclei",`c-${id}`,nuclear),step(id,"nucleoli",`n-${id}`,nucleolar(id))])}])});});
  await page.route("**/v1/workspaces/w/analysis-spec",async route=>{if(route.request().method()!=="GET")return route.fallback();
    const response={version:1,spec:{schema_version:"1.0.0",channel_assignment_version:1,target:"nucleoli",experiment:design,processing:null,measurement:{version:"1.1.0",mode:"raw_intensity"},
      settings:{nuclearMaxSide:null,nuclearProbability:.5,nuclearNms:.3,nucleolarDefinition:{source:"dapi_poor",marker:"",pixelUm:null,relative:.7,algorithm:null},cellDefinition:{source:"manual",channel:""},nucleolarSigma:null,nucleolarRim:null,nucleolarMinimumArea:null,nucleolarMaximumArea:null,background:"raw"},
      requested_metric:{version:"1.0.0",metric:"nucleolar_eccentricity",region_set_id:"nucleoplasm",channel_id:null}}};
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify(response)});});
  const adopted=false;
  await page.route("**/nucleus-table?**",async route=>{const url=new URL(route.request().url()),table=nucleusTableFixture({fieldId:url.searchParams.get("field_id")??"f1",revision:url.pathname.split("/")[3],channels:[{channel_id:"c1",label:"DAPI",stain:"DAPI"}],nuclei:[1,2]});
    const child=url.searchParams.get("nucleolar_revision_id");
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify(child?{...table,nuclear_adopted:adopted,calibration:{pixel_size_x_um:.1625,pixel_size_y_um:.1625},nucleolar_source:{revision_id:child,mask_revision_id:child,mask_sha256:"b".repeat(64),adopted,field_excluded:false},
      rows:table.rows.map(row=>({...row,touches_border:row.nucleus_id===1,nucleus_area_um2:168.9,area_missing_reason:null,nucleoli:{circularity:.732,circularity_missing_reason:null,status:"measured",reason:null,count:12,union_area_px:9,union_area_um2:37.21,union_area_um2_missing_reason:null,area_fraction:.1,largest_object_area_px:9,largest_object_fraction:1,eccentricity:.512,eccentricity_missing_reason:null,excluded_objects:0}}))}:table)});});
  await page.goto("/workspace?id=w");
  const pane=page.getByRole("region",{name:"Control（対照）",exact:true});
  await expect(pane.getByRole("cell",{name:"0.512",exact:true}).first()).toBeVisible();
  await expect(pane.getByText(/離心率（候補）/).first()).toBeVisible();
  // That they are candidates is said by the pane and the field list, so the table need not repeat it on every row (#347).
  await expect(pane.getByText(/検出候補/).first()).toBeVisible();await expect(page.getByRole("complementary",{name:"視野一覧",exact:true}).getByText(/（候補）/).first()).toBeVisible();
  // The note of a cut nucleus is read whole beside the six nucleolar values, and the two fixed columns stay side by side.
  for(const [width,height] of [[1366,768],[1440,900]]){
    await page.setViewportSize({width,height});const note=pane.getByRole("cell",{name:"画像の端に接する",exact:true});await expect(note).toBeVisible();
    const seen=await note.evaluate(cell=>{const range=document.createRange();range.selectNodeContents(cell);const text=range.getBoundingClientRect().right;
      let area=cell.parentElement;while(area&&!/auto|scroll/.test(getComputedStyle(area).overflowX))area=area.parentElement;const edge=area!.getBoundingClientRect().right;
      area!.scrollLeft=200;const [id,asked]=[...cell.parentElement!.children].slice(0,2).map(item=>item.getBoundingClientRect()),left=area!.getBoundingClientRect().left;area!.scrollLeft=0;
      return {room:edge-text,id:id.left-left,gap:asked.left-id.right};});
    expect(seen.room).toBeGreaterThanOrEqual(0);expect(Math.abs(seen.id)).toBeLessThanOrEqual(1.5);expect(Math.abs(seen.gap)).toBeLessThanOrEqual(1.5);
  }
  expect(fixture.unexpected).toEqual([]);
});

test("a workspace opened while its run is under way takes images at once and offers to stop the run; the run's candidates follow",async({page,context})=>{
  const {runs,step}=await candidateWorkspace(context,page),done=runs.preview;
  runs.preview={...done,state:"running",steps:[step("f1","c-f1","running"),step("f2","c-f2","running")]};
  await page.goto("/workspace?id=w");
  const stop=page.getByRole("button",{name:"実行を中止"}),fields=page.getByRole("complementary",{name:"視野一覧",exact:true});
  await expect(page.locator("header").getByRole("status").first()).toContainText("保存した処理を再開中");
  await expect(stop).toBeVisible();
  await expect(fields.getByRole("button",{name:"画像",exact:true})).toBeEnabled();await expect(fields.getByRole("button",{name:"フォルダー",exact:true})).toBeEnabled();
  // What is chosen is sent beside the run.
  const sent=page.waitForRequest(request=>request.method()==="POST"&&/\/imports$/.test(request.url()));
  await page.getByTestId("file-input").setInputFiles({name:"another.tif",mimeType:"image/tiff",buffer:Buffer.from("II*\0")});
  expect((await sent).postDataJSON().files).toEqual([expect.objectContaining({path:"another.tif"})]);
  await expect(stop).toBeVisible();
  runs.preview=done;
  await expect(stop).toHaveCount(0);
  await expect(page.getByRole("button",{name:"この輪郭で 2 視野を比べる",exact:true})).toBeVisible();
});
