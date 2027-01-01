import {lightReads} from "./light-reads";
import {aiReadFixture} from "./ai-read-fixture";
import {noImports} from "./import-service";
import {nucleusTableFixture} from "./nucleus-table-fixture";
import {expect,test,type BrowserContext,type Page} from "@playwright/test";
import type {WorkspaceSelection} from "../src/lib/workspace/api-adapter";

/** Transport/UI contract only: fixed response records and display pixels are not microscopy acceptance. */
async function savedWorkspace(context:BrowserContext,page:Page,failed:boolean|"unmeasured"=false,experiment:Record<string,unknown>|null=null){
  const writes:Array<{path:string;body:Record<string,unknown>}> = [];
  const fieldIds=failed?["f1","f2","failed1","failed2"]:["f1"];
  const fields=fieldIds.map((id,index)=>({id,workspace_id:"w",metadata:{display_name:`視野 ${index+1}`},image_info:{shape:[32,32],channels:[{channel_id:"c1",label:"DAPI",stain:"DAPI"}]}}));
  let selection:WorkspaceSelection={version:1,entries:fieldIds.map((id,index)=>({id,field_id:id,...(index>1&&failed==="unmeasured"?{revision_id:null}:{revision_id:index<2?`r${index+1}`:`bad${index}`,target_revisions:{nuclei:index<2?`r${index+1}`:`bad${index}`}}),exclusion_reason:null}))};
  let spec:{version:number;spec:Record<string,unknown>|null}=experiment?{version:1,spec:{schema_version:"1.0.0",channel_assignment_version:1,target:"nuclei",settings:{},experiment}}:{version:0,spec:null};
  let edited=false,statistics:Record<string,unknown>|null=null,cohort:Record<string,unknown>|null=null;
  const unexpected:string[]=[];
  const recipe={id:"region-2d",version:"1.7.0",source:"stardist_nuclear",region_set_id:"nuclei",label:"核",defining_channel_id:"c1",nuclear_role_source:"recorded_stain"};
  const revision=(id:string,fid:string,state="succeeded")=>({id,state,created:1,config:{recipe,field_ids:[fid],measurement:{version:"1.1.0",mode:"raw_intensity"},backgrounds:{}}});
  const revisions=()=>[...fieldIds.map((id,index)=>revision(index<2?`r${index+1}`:`bad${index}`,id,index<2?"succeeded":"failed")),...(edited?[revision("edited","f1")]:[])];
  await lightReads(page);
  await context.route("**/v1/**",async route=>{
    if(await aiReadFixture(route)||await noImports(route))return;

    const req=route.request(),path=new URL(req.url()).pathname,method=req.method();
    const headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,DELETE,OPTIONS"};
    const json=(body:unknown,status=200)=>route.fulfill({status,headers,contentType:"application/json",body:JSON.stringify(body)});
    if(method==="OPTIONS")return route.fulfill({status:204,headers});
    // The engine warm-up hint (#317 SP-10) sent after images are added and on AI send: 204 without a body, as the API answers.
    if(method==="POST"&&/^\/v1\/workspaces\/[^/]+\/engine\/warm$/.test(path))return route.fulfill({status:204,headers});
    const body=method==="POST"||method==="PUT"?req.postDataJSON()||{}:{};
    if(method!=="GET")writes.push({path,body});
    if(path==="/v1/session")return json({authenticated:true,retention_hours:24,demo:false});
    if(path==="/v1/workspaces")return json([{id:"w",title:"Transport records",created:1,expires:9999999999,deleted:false}]);
    if(path==="/v1/workspaces/w")return json({id:"w",title:"Transport records",active_revision:selection.entries[0].revision_id});
    if(path.endsWith("/region-fields"))return json(fields);
    if(path.endsWith("/colours"))return json([]);
    if(path.endsWith("/channel-assignments"))return json({version:1,assignments:[{channel_id:"c1",stain:"DAPI",role:"nuclear"}],global_field_ids:fieldIds,groups:[]});
    if(path.endsWith("/field-links"))return json({version:0,entries:[]});
    if(path.endsWith("/acquisition"))return json({settings:{state:"absent",field_count:1,recorded_field_ids:[],differences:[]},channels:{},pixel_sizes:{state:"absent",field_count:1,known_field_ids:[]},dates:{}});
    if(path.endsWith("/analysis-spec")){if(method==="PUT"){expect(body.version).toBe(spec.version);spec={version:spec.version+1,spec:body.spec};}return json(spec);}
    if(path.endsWith("/selection")){if(method==="POST"){if(body.version!==selection.version)return json({detail:"workspace_selection_changed"},409);selection={...body,version:selection.version+1,entries:body.entries.map((entry:WorkspaceSelection["entries"][number])=>({...entry,target_revisions:entry.revision_id?{nuclei:entry.revision_id}:entry.target_revisions}))};}return json(selection);}
    if(path.endsWith("/revisions"))return json(revisions());
    if(path.endsWith("/runs"))return json([]);
    if(path.endsWith("/jobs"))return json([...(edited?[{id:"editjob",kind:"analysis",state:"succeeded",revision_id:"edited"}]:[]),...(cohort?[{id:"cohortjob",kind:"analysis",state:"succeeded",revision_id:"cohort"}]:[]),...(statistics?[{id:"stats",kind:"statistics",state:"succeeded",revision_id:"cohort"}]:[])]);
    if(path.endsWith("/current"))return json({});
    if(path.endsWith("/region-edits")){expect(body.operation).toBe("delete");expect(body.expected_mask_revision_id).toBe("mask-r1");expect(body.ids).toEqual([1]);edited=true;return json({job_id:"editjob",revision_id:"edited"},202);}
    if(path.endsWith("/region-cohorts")){cohort=body;return json({job_id:"cohortjob",revision_id:"cohort"},202);}
    if(path.endsWith("/review"))return json({});
    if(path.endsWith("/common-statistics")||path==="/v1/jobs/stats/result"){if(method==="POST"){statistics=body;return json({job_id:"stats"},202);}return json({revision_id:"cohort",source_kind:"region-2d",analysis_kind:"region-comparison",region_comparison_version:"2.0.0",spec:statistics,comparisons:[],counts:[],warnings:[],source_fields:[],figure:{source_files:[]}});}
    // One field of a revision in one request (#317 A4): what the three reads it replaces answer.
    const measured=(path:string)=>{const rid=path.split("/")[3],fid=rid==="r2"?"f2":"f1",ids=rid==="edited"?[2]:[1,2];return {revision_id:rid,protocol_version:"3.0.0",measurement:{version:"1.1.0",mode:"raw_intensity"},field_failures:[],exclusions:[],field_tables:{[fid]:{rows:ids.map(region_id=>({region_id,channel_id:"c1",area_px:region_id*10,area_um2:null,mean:30,median:29,integrated:300}))}}};},outlined=(path:string)=>{const rid=path.split("/")[3];return {regions:(rid==="edited"?[2]:[1,2]).map(id=>({id,points:id===1?[[3,3],[12,3],[12,12],[3,12]]:[[18,18],[28,18],[28,28],[18,28]]})),metadata:{mask_revision_id:`mask-${rid}`}};};
    if(path.endsWith("/region-result")){const base=path.replace(/\/region-result$/,""),rid=base.split("/")[3],config:{recipe?:unknown;measurement?:unknown;backgrounds?:unknown;confirmed_channel_ids?:unknown}|undefined=revisions().find(value=>value.id===rid)?.config;
      return json({report:measured(`${base}/region-measurements`),masks:outlined(`${base}/region-masks`),config:{recipe:config?.recipe??null,measurement:config?.measurement??null,backgrounds:config?.backgrounds??{},confirmed_channel_ids:config?.confirmed_channel_ids??[]}});}
    if(path.endsWith("/region-measurements"))return json(measured(path));
    // Adopted nuclei open on their nucleus table (MV-07).
    if(path.endsWith("/nucleus-table")){const rid=path.split("/")[3];return json(nucleusTableFixture({fieldId:new URL(req.url()).searchParams.get("field_id")??"f1",revision:rid,channels:[{channel_id:"c1",label:"DAPI",stain:"DAPI"}],nuclei:rid==="edited"?[2]:[1,2]}));}
    if(path.endsWith("/region-masks"))return json(outlined(path));
    if(path.endsWith("/preview"))return route.fulfill({headers,contentType:"image/svg+xml",body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="#869fff"/></svg>'});
    const record=revisions().find(value=>path.endsWith(`/revisions/${value.id}`));if(record)return json(record);
    // A comparison saved without a workspace selection (#284 W1: the n breakdown reads it when present).
    if(path.endsWith("/workspace-selection"))return json({detail:"workspace_selection_not_found"},404);
    // The conversation of the workspace (#284 W2), read when it opens.
    if(path.endsWith("/assistant-messages"))return json({messages:[]});
    unexpected.push(`${method} ${path}`);return json({detail:"unexpected_transport_route"},404);
  });
  return {writes,unexpected,selection:()=>selection,cohort:()=>cohort,statistics:()=>statistics};
}

test("saved structure edits preserve revision history and guard stale tabs",async({page,context})=>{
  const fixture=await savedWorkspace(context,page);
  await page.goto("/workspace?id=w");
  await page.getByRole("button",{name:"領域 1",exact:true}).click();
  await page.getByRole("button",{name:"選択領域を削除",exact:true}).click();
  await expect.poll(()=>fixture.selection().entries[0].target_revisions?.nuclei).toBe("edited");
  await expect(page.getByRole("button",{name:"領域 1",exact:true})).toHaveCount(0);
  await expect(page.getByRole("button",{name:"領域 2",exact:true})).toBeVisible();
  await page.getByRole("button",{name:"元に戻す",exact:true}).click();
  await expect.poll(()=>fixture.selection().entries[0].target_revisions?.nuclei).toBe("r1");
  await expect(page.getByRole("button",{name:"領域 1",exact:true})).toBeVisible();
  await page.getByRole("button",{name:"やり直す",exact:true}).click();
  await expect.poll(()=>fixture.selection().entries[0].target_revisions?.nuclei).toBe("edited");
  const other=await context.newPage();await lightReads(other);await other.goto("/workspace?id=w");
  await expect(other.getByRole("button",{name:"領域 1",exact:true})).toHaveCount(0);
  await expect(other.getByRole("button",{name:"領域 2",exact:true})).toBeVisible();
  await page.getByRole("button",{name:"元に戻す",exact:true}).click();
  await expect.poll(()=>fixture.selection().entries[0].target_revisions?.nuclei).toBe("r1");
  await other.getByRole("button",{name:"領域 2",exact:true}).click();
  await other.getByRole("button",{name:"選択領域を削除",exact:true}).click();
  await expect(other.locator("main").getByRole("alert").filter({hasText:"採用した輪郭か除外が、画面に出ているものから変わっています。再読み込みしてください。"})).toBeVisible();
  expect(fixture.selection().entries[0].target_revisions?.nuclei).toBe("r1");
  expect(fixture.writes.filter(value=>value.path.endsWith("/region-edits"))).toHaveLength(1);
  expect(fixture.writes.some(value=>/proposal|region-analyses|\/runs/.test(value.path))).toBe(false);
  expect(fixture.unexpected).toEqual([]);await other.close();
});

// Two declared groups of one run, with the acquisition statement made in 実験 (genellect/cytellect#257 decision 11):
// 統計 asks for no confirmation of its own. Transport records only, not a biological design.
const declaredPair={version:"1.0.0",layout:"pair",groups:[{id:"a",label:"Control"},{id:"b",label:"Treatment"}],control_group_id:"a",
  runs:[{id:"r1",label:"Run1",performed_on:null,acquired_on:null}],independence_confirmed:false,acquisition_confirmed:true,
  fields:{f1:{group_id:"a",run_id:"r1",sample:null,acquired_on:null},f2:{group_id:"b",run_id:"r1",sample:null,acquired_on:null}}};

test("failed saved entries remain visible until explicitly excluded from comparison",async({page,context})=>{
  const fixture=await savedWorkspace(context,page,true,declaredPair);await page.goto("/workspace?id=w");
  const navigation=page.getByRole("navigation",{name:"作業の切替"});
  await navigation.getByRole("button",{name:"統計",exact:true}).click();
  const panel=page.getByRole("region",{name:"測定結果の統計解析"});
  await page.getByRole("complementary",{name:"解析対象"}).getByRole("combobox",{name:"指標",exact:true}).selectOption("area_px");
  await expect(panel.getByRole("combobox",{name:"解析",exact:true})).toHaveValue("comparison");
  // The two failed fields have no adopted measurement: the result's place names that one item, nothing is calculated.
  await expect(panel.getByText("2 視野の測定が未完了です。",{exact:true})).toBeVisible();
  const remaining=panel.getByRole("button",{name:"画像：未測定 2 視野",exact:true});
  await expect(remaining).toBeVisible();
  await expect(panel.getByRole("button",{name:"計算",exact:true})).toHaveCount(0);
  await expect(panel.getByRole("checkbox",{name:/確認済み/})).toHaveCount(0);
  expect(fixture.cohort()).toBeNull();
  await remaining.click();
  await expect(navigation.getByRole("button",{name:"画像",exact:true})).toHaveAttribute("aria-current","page");
  for(const number of [3,4]){
    const listed=page.getByRole("complementary",{name:"視野一覧"}).getByRole("button").filter({hasText:`視野 ${number}`});
    await listed.click();await expect(listed).toHaveAttribute("aria-pressed","true");
    // The second click of a double click does not take the image back.
    await page.getByRole("button",{name:"この視野を除外",exact:true}).dblclick({delay:150});
    await expect.poll(()=>fixture.selection().entries[number-1].exclusion_reason).toBe("利用者が解析対象から除外");
    // The keyboard stays on the button, which now takes it back; the line says what became of the image and nothing of outlines.
    await expect(page.getByRole("button",{name:"この視野を戻す",exact:true})).toBeFocused();
    await expect(page.locator("[class*=measureEnd]")).toHaveText("除外");
  }
  expect(fixture.cohort()).toBeNull();
  await page.reload();await expect(navigation).toBeVisible();await navigation.getByRole("button",{name:"統計",exact:true}).click();
  await page.getByRole("complementary",{name:"解析対象"}).getByRole("combobox",{name:"指標",exact:true}).selectOption("area_px");
  await expect(panel.getByText("2 視野の測定が未完了です。",{exact:true})).toHaveCount(0);
  await expect(panel.getByRole("button",{name:/^画像：/})).toHaveCount(0);
  // Nothing is left in 画像 or 実験: choosing the condition describes it at once (D-5), from the adopted fields only.
  await expect.poll(()=>fixture.cohort()).not.toBeNull();
  expect(fixture.cohort()).toMatchObject({sources:[{field_id:"f1",revision_id:"r1"},{field_id:"f2",revision_id:"r2"}],workspace_selection:{entries:fixture.selection().entries}});
  await expect.poll(()=>fixture.statistics()?.test).toBe("none");
  expect(fixture.statistics()).toMatchObject({version:"2.1.0",design:{runs:"not_stated"},acquisition_review:{basis:"file-records"}});
  expect(fixture.unexpected).toEqual([]);
});

test("without a design, the typed groups and runs are compared at once, and one run in each group is said to give no p value (#337)",async({page,context})=>{
  const fixture=await savedWorkspace(context,page,"unmeasured");await page.goto("/workspace?id=w");
  const navigation=page.getByRole("navigation",{name:"作業の切替"});
  await navigation.getByRole("button",{name:"統計",exact:true}).click();
  const panel=page.getByRole("region",{name:"測定結果の統計解析"});
  await panel.getByRole("combobox",{name:"解析",exact:true}).selectOption("comparison");
  await page.getByRole("complementary",{name:"解析対象"}).getByRole("combobox",{name:"指標",exact:true}).selectOption("area_px");
  await expect(panel.getByText("2 視野の測定が未完了です。",{exact:true})).toBeVisible();
  await expect(panel.getByRole("button",{name:"画像：未測定 2 視野",exact:true})).toBeVisible();
  await expect(panel.getByRole("button",{name:"計算",exact:true})).toHaveCount(0);
  // Images that cannot be measured do not hold up the others: they are named here, and one press leaves them out, or takes them back.
  const left=panel.getByRole("group",{name:"測定のない視野",exact:true}),away=panel.getByRole("group",{name:"除外した視野：測定がないため、利用者が除外",exact:true}),opens=panel.getByText("除外 2",{exact:true});
  const reasons=()=>fixture.selection().entries.map(entry=>entry.exclusion_reason),why="測定がないため、利用者が除外";
  await expect(left.getByRole("listitem")).toHaveText([/視野 3/,/視野 4/]);
  await left.getByRole("button",{name:"この 2 視野を除外",exact:true}).click();
  await expect.poll(reasons).toEqual([null,null,why,why]);
  await expect(opens).toBeFocused();await page.keyboard.press("Enter");
  // Where there is no room for two columns the result comes first, on the screen and for the keyboard, and the settings follow in full.
  for(const size of [{width:390,height:844},{width:720,height:450}]){
    await page.setViewportSize(size);const card=panel.getByRole("region",{name:/^(選択中の条件|結果のまとめ)$/}).or(panel.locator("figure,img")).first();
    await expect(card).toBeInViewport();
    expect(await panel.evaluate(root=>{const [result,settings]=["output","settings"].map(name=>root.querySelector<HTMLElement>(`[class*=${name}]`)!);
      return [!!(result.compareDocumentPosition(settings)&Node.DOCUMENT_POSITION_FOLLOWING),settings.clientHeight>=settings.scrollHeight];})).toEqual([true,true]);
    if(!await away.isVisible())await opens.click();
    await away.getByRole("button").scrollIntoViewIfNeeded();await expect(away.getByRole("button")).toBeInViewport({ratio:1});
    await away.getByRole("button").click();await expect.poll(reasons).toEqual([null,null,null,null]);await expect(left.getByRole("button")).toBeFocused();
    // Names are not cut in the middle of a line.
    expect(await left.getByRole("list").evaluate(list=>{const line=parseFloat(getComputedStyle(list).lineHeight);return parseFloat(getComputedStyle(list).maxHeight)%line;})).toBe(0);
    await left.getByRole("button").click();await expect.poll(reasons).toEqual([null,null,why,why]);await expect(opens).toBeFocused();
    // The settings are far below the result: the button at the top goes there.
    await panel.evaluate(root=>root.scrollTo(0,0));await page.getByRole("button",{name:"設定パネル",exact:true}).click();
    await expect(panel.getByRole("group",{name:"統計の設定",exact:true})).toBeFocused();
    expect(await panel.evaluate(root=>{const own=root.querySelector("[data-result-settings]")!;return Math.round(own.getBoundingClientRect().top-root.getBoundingClientRect().top);})).toBeLessThan(40);
    // They reach the top also where they are shorter than the window, and stay there while a result that arrives grows above them.
    await page.setViewportSize({...size,height:1000});await panel.evaluate(root=>root.scrollTo(0,0));await page.getByRole("button",{name:"設定パネル",exact:true}).click();
    const top=()=>panel.evaluate(root=>Math.round(root.querySelector("[data-result-settings]")!.getBoundingClientRect().top-root.getBoundingClientRect().top));
    await expect.poll(top).toBe(0);
    await panel.evaluate(root=>{root.querySelector<HTMLElement>("[class*=output]")!.style.minHeight="640px";return new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));});
    expect(await top()).toBe(0);
    await panel.evaluate(root=>{root.querySelector<HTMLElement>("[class*=output]")!.style.minHeight="";root.scrollTo(0,0);});await page.setViewportSize(size);
  }
  await page.setViewportSize({width:1440,height:1000});await expect(panel.locator("[class*=settings]").getByText("除外 2",{exact:true})).toBeVisible();await opens.click();
  await expect(away.getByRole("listitem")).toHaveText([/視野 3/,/視野 4/]);
  await away.getByRole("button",{name:"この 2 視野を戻す",exact:true}).click();
  await expect.poll(reasons).toEqual([null,null,null,null]);
  await expect(left.getByRole("button",{name:"この 2 視野を除外",exact:true})).toBeFocused();
  await left.getByRole("button",{name:"この 2 視野を除外",exact:true}).click();
  await expect.poll(reasons).toEqual([null,null,why,why]);
  await navigation.getByRole("button",{name:"画像",exact:true}).click();
  // The measure chosen in 統計 is the one the image shows (#317 B6): once it is saved, a region's name carries its value
  // (「領域 1 · 核の面積（px²）：144」). It is saved at once when nothing else runs, otherwise with the next save, so either
  // name means the field's regions are drawn again after the reload.
  await page.reload();await expect(page.getByRole("button",{name:/^領域 1(?: · .+)?$/})).toBeVisible();await navigation.getByRole("button",{name:"統計",exact:true}).click();
  await expect(panel.getByText("2 視野の測定が未完了です。",{exact:true})).toHaveCount(0);
  await panel.getByRole("combobox",{name:"解析",exact:true}).selectOption("comparison");
  await page.getByRole("complementary",{name:"解析対象"}).getByRole("combobox",{name:"指標",exact:true}).selectOption("area_px");
  for(let i=0;i<2;i++)for(const key of ["condition","experimental_unit"])await panel.locator(`input[aria-label$=" ${key}"]`).nth(i).fill(`${key}-${i}`);
  // The regions and fields are those adopted in 画像 (decision 11); nothing is ticked and nothing earlier is pointed to.
  await expect(panel.getByRole("checkbox",{name:/確認/})).toHaveCount(0);
  await expect(panel.getByRole("button",{name:/^(画像|実験)：/})).toHaveCount(0);
  await panel.getByLabel("condition-0 / condition-1",{exact:true}).check();
  // The groups are described at once; a p value needs the one choice only the researcher can make (E-05).
  await expect.poll(()=>fixture.statistics()?.test).toBe("none");
  expect(fixture.statistics()).toMatchObject({version:"2.1.0",design:{kind:"independent",runs:"not_stated",unit_definition:"実験回"},acquisition_review:{basis:"file-records"}});
  expect(JSON.stringify(fixture.statistics())).not.toContain("confirmed");
  // One run in each group gives no p value whatever is answered: the reason stands in place of the choice.
  await expect(panel.getByText("実験回が 1 回のため、p 値なし",{exact:true})).toBeVisible();
  await expect(panel.getByRole("group",{name:/ の細胞$/})).toHaveCount(0);
  expect(fixture.cohort()).toMatchObject({sources:[{field_id:"f1",revision_id:"r1"},{field_id:"f2",revision_id:"r2"}],workspace_selection:{entries:JSON.parse(JSON.stringify(fixture.selection().entries))}});
  // Taken back beside a result, the button that leaves them out is in a list that is folded: the keyboard goes on at its line.
  await page.setViewportSize({width:720,height:844});await panel.getByText("除外 2",{exact:true}).click();
  await panel.getByRole("button",{name:"この 2 視野を戻す",exact:true}).click();
  await expect.poll(reasons).toEqual([null,null,null,null]);
  await expect(panel.getByText("測定のない視野 2",{exact:true})).toBeFocused();
  // The distribution was begun by itself as soon as nothing was waited for; this fixture has none.
  expect(fixture.unexpected.filter(value=>!value.endsWith("/descriptive"))).toEqual([]);
});

for(const outcome of ["succeeds","fails"] as const)test(`a preview queued before 測定 ${outcome==="succeeds"?"does not run after the measurement":"still runs when the measurement fails"}`,async({page,context})=>{
  const fixture=await savedWorkspace(context,page);
  // The run endpoints, as the API answers them: a run of the one field that finishes at once.
  const purposes:string[]=[];let run:Record<string,unknown>|null=null;
  await context.route("**/v1/workspaces/w/runs**",async route=>{
    const req=route.request(),path=new URL(req.url()).pathname,method=req.method();
    const headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,DELETE,OPTIONS"};
    const json=(body:unknown,status=200)=>route.fulfill({status,headers,contentType:"application/json",body:JSON.stringify(body)});
    if(method==="OPTIONS")return route.fulfill({status:204,headers});
    if(path.endsWith("/runs")&&method==="POST"){const body=req.postDataJSON();purposes.push(body.purpose);
      // A measurement whose step fails, as the API records it (the run ends failed, with the step's error code).
      if(outcome==="fails"&&body.purpose==="measurement"){run={id:"run1",workspace_id:"w",spec_version:body.spec_version,target:"nuclei",state:"failed",created:2,updated:2,
        steps:[{field_id:"f1",target:"nuclei",state:"failed",revision_id:null,job_id:"job1",recipe:null,error:"analysis_run_settings_invalid"}]};return json(run,202);}
      run={id:"run1",workspace_id:"w",spec_version:body.spec_version,target:"nuclei",state:"succeeded",created:2,updated:2,
        steps:[{field_id:"f1",target:"nuclei",state:"succeeded",revision_id:"r1",job_id:"job1",recipe:{id:"region-2d",version:"1.7.0",source:"stardist_nuclear",region_set_id:"nuclei",label:"核",defining_channel_id:"c1",nuclear_role_source:"recorded_stain"},error:null}]};
      return json(run,202);}
    if(path.endsWith("/runs"))return json(run?[run]:[]);
    if(path.endsWith("/runs/run1/accept")){run={...run!,state:"adopted"};return json(run);}
    if(path.endsWith("/runs/run1"))return json(run);
    return route.fallback();
  });
  await page.goto("/workspace?id=w");
  const listed=page.getByRole("complementary",{name:"視野一覧"}).getByRole("button").filter({hasText:"視野 1"});
  await expect(listed).toContainText(/核\s+\d/);
  // Changing a detection setting queues a preview of the shown field; 測定 is pressed before it starts.
  await page.getByRole("button",{name:"設定パネル",exact:true}).click();
  await page.getByRole("combobox",{name:"背景補正",exact:true}).selectOption("automatic");
  await page.getByRole("button",{name:"測定",exact:true}).click();
  await expect.poll(()=>purposes).toContain("measurement");
  if(outcome==="fails"){
    // The changed setting is still previewed: the queued preview starts once the failed measurement is over.
    await expect.poll(()=>purposes).toEqual(["measurement","preview"]);
    expect(fixture.unexpected).toEqual([]);
    return;
  }
  await expect.poll(()=>(run as {state?:string}|null)?.state).toBe("adopted");
  // Longer than the preview's delay: the measurement replaced the queued preview, so none starts now.
  await page.waitForTimeout(1500);
  expect(purposes).toEqual(["measurement"]);
  await expect(listed).toContainText(/核\s+\d/);
  await expect(page.getByText("核 · 検出候補",{exact:true})).toHaveCount(0);
  expect(fixture.unexpected).toEqual([]);
});

for(const began of ["before the press","while the button is held down"])
  test(`images are left out and taken back once by one press, also where the page's own calculation began ${began}`,async({page,context})=>{
    const fixture=await savedWorkspace(context,page,"unmeasured");await page.goto("/workspace?id=w");
    await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"統計",exact:true}).click();
    const panel=page.getByRole("region",{name:"測定結果の統計解析"}),measure=page.getByRole("complementary",{name:"解析対象"}).getByRole("combobox",{name:"指標",exact:true});
    const reasons=()=>fixture.selection().entries.map(entry=>entry.exclusion_reason),why="測定がないため、利用者が除外",saves=()=>fixture.writes.filter(({path})=>path.endsWith("/selection")).length;
    await panel.getByRole("button",{name:"この 2 視野を除外",exact:true}).click();await expect.poll(reasons).toEqual([null,null,why,why]);
    await panel.getByRole("combobox",{name:"解析",exact:true}).selectOption("comparison");await measure.selectOption("area_px");
    for(let i=0;i<2;i++)for(const key of ["condition","experimental_unit"])await panel.locator(`input[aria-label$=" ${key}"]`).nth(i).fill(`${key}-${i}`);
    await panel.getByLabel("condition-0 / condition-1",{exact:true}).check();
    await expect.poll(()=>fixture.statistics()?.test).toBe("none");await expect(panel.getByText("解析中…").first()).toBeHidden();
    await panel.getByText("除外 2",{exact:true}).click();const back=panel.getByRole("button",{name:"この 2 視野を戻す",exact:true});await back.scrollIntoViewIfNeeded();
    // Another measure: the page calculates by itself, and its answer waits.
    let free=()=>{},asked=0;const held=new Promise<void>(done=>{free=done;});
    await page.route(/\/common-statistics(\?|$)/,async route=>{if(route.request().method()!=="POST")return route.fallback();
      const first=!asked++;await held;if(!first||began!=="before the press")return route.fallback();
      // As the service refuses it, for images that are others now.
      return route.fulfill({status:409,contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:'{"detail":"workspace_selection_changed"}'});});
    const before=saves(),press=async()=>{const box=(await back.boundingBox())!;await page.mouse.move(box.x+box.width/2,box.y+box.height/2);await page.mouse.down();};
    if(began==="while the button is held down")await press();
    await measure.selectOption("mean");await expect.poll(()=>asked).toBe(1);
    if(began==="before the press")await press();
    await page.mouse.up();await page.mouse.down({clickCount:2});await page.mouse.up({clickCount:2});
    await expect.poll(reasons).toEqual([null,null,null,null]);free();
    await expect(panel.getByRole("button",{name:"この 2 視野を除外",exact:true}).or(panel.getByText("測定のない視野 2",{exact:true})).first()).toBeVisible();
    await page.waitForTimeout(600);expect(saves()).toBe(before+1);expect(reasons()).toEqual([null,null,null,null]);
    // Left out again, what was calculated for is there as before: it is calculated without another press, and no error is left.
    if(!await panel.getByRole("button",{name:"この 2 視野を除外",exact:true}).isVisible())await panel.getByText("測定のない視野 2",{exact:true}).click();
    await panel.getByRole("button",{name:"この 2 視野を除外",exact:true}).click();await expect.poll(reasons).toEqual([null,null,why,why]);
    await expect.poll(()=>(fixture.statistics() as {selection?:{metric?:string}}|null)?.selection?.metric).toBe("mean");await expect(panel.getByText("解析中…").first()).toBeHidden();await expect(panel.getByRole("alert")).toHaveCount(0);
  });

test("what stopped a press stays on screen while the calculation that it stopped as well is made again",async({page,context})=>{
  const fixture=await savedWorkspace(context,page,"unmeasured"),entries=()=>fixture.selection().entries;
  for(const entry of entries().slice(2))entry.exclusion_reason="測定がないため、利用者が除外";
  let free=()=>{},asked=0,pressed=false;const held=new Promise<void>(done=>{free=done;}),refused=()=>({status:500,contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:'{"detail":"internal_error"}'});
  await page.route(/\/selection$/,route=>{if(route.request().method()!=="POST")return route.fallback();pressed=true;return route.fulfill(refused());});
  // The distribution that the page calculates by itself is stopped the first time.
  await page.route(/\/descriptive(\?|$)/,async route=>{if(route.request().method()!=="POST")return route.fallback();if(!asked++){await held;return route.fulfill(refused());}});
  await page.goto("/workspace?id=w");await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"統計",exact:true}).click();
  const panel=page.getByRole("region",{name:"測定結果の統計解析"});await expect.poll(()=>asked).toBe(1);
  await panel.getByText("除外 2",{exact:true}).click();await panel.getByRole("button",{name:"この 2 視野を戻す",exact:true}).click();
  const why=panel.getByRole("alert").filter({hasText:/./});await expect.poll(()=>pressed).toBe(true);await expect(why).toHaveCount(1);
  free();await expect.poll(()=>asked).toBe(2);await page.waitForTimeout(300);await expect(why).toHaveCount(1);
});

// Nucleoli were adopted last: before a calculation of the nuclei the page saves, image by image, that it is the nuclei.
for(const ends of ["is answered","fails"])
  test(`images are taken back by one press while the calculation saves which regions it is of, also where that ${ends}`,async({page,context})=>{
    const fixture=await savedWorkspace(context,page,"unmeasured"),entries=()=>fixture.selection().entries;
    for(const entry of entries().slice(0,2)){entry.target_revisions={...entry.target_revisions,nucleoli:"nucleoli"};entry.revision_id="nucleoli";}
    for(const entry of entries().slice(2))entry.exclusion_reason="測定がないため、利用者が除外";
    let free=()=>{},saved=0;const held=new Promise<void>(done=>{free=done;}),headers=()=>({"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"});
    await page.route(/\/selection$/,async route=>{if(route.request().method()!=="POST"||saved++)return route.fallback();
      if(ends==="is answered")Object.assign(fixture.selection(),{...route.request().postDataJSON(),version:fixture.selection().version+1});
      await held;return route.fulfill({status:ends==="fails"?500:200,contentType:"application/json",headers:headers(),body:JSON.stringify(ends==="fails"?{detail:"internal_error"}:fixture.selection())});});
    await page.goto("/workspace?id=w");await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"統計",exact:true}).click();
    const panel=page.getByRole("region",{name:"測定結果の統計解析"});await expect.poll(()=>saved).toBe(1);
    await panel.getByText("除外 2",{exact:true}).click();await panel.getByRole("button",{name:"この 2 視野を戻す",exact:true}).click();
    await page.waitForTimeout(300);free();
    await expect.poll(()=>entries().map(entry=>entry.exclusion_reason??null)).toEqual([null,null,null,null]);
    await expect(page.getByText(/採用した輪郭か除外が、画面に出ているものから/)).toHaveCount(0);
    await expect(panel.getByRole("button",{name:"この 2 視野を除外",exact:true}).or(panel.getByText("測定のない視野 2",{exact:true})).first()).toBeVisible();
  });

test("an image whose saved measurement could not be read is read again, and cannot be left out as one without any",async({page,context})=>{
  const fixture=await savedWorkspace(context,page,"unmeasured");let broken=true,asked=0;
  // What the service says of a result whose file it cannot read at this moment.
  await page.route("**/v1/revisions/r2/region-result*",route=>{if(!broken)return route.fallback();asked++;
    return route.fulfill({contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},
      body:JSON.stringify({report:{revision_id:"r2",protocol_version:"3.0.0",field_tables:{},exclusions:[],field_failures:[{field_id:"f2",reason:"saved_file_unreadable"}]},masks:null,config:{}})});});
  await page.goto("/workspace?id=w&step=statistics");
  const panel=page.getByRole("region",{name:"測定結果の統計解析"}),left=panel.getByRole("group",{name:"測定のない視野",exact:true});
  await expect(panel.getByText("1 視野の測定値を読み込めません。",{exact:true})).toBeVisible();
  await expect(left.getByRole("listitem")).toHaveText([/視野 3/,/視野 4/]);
  await expect.poll(()=>asked).toBeGreaterThan(1);  // once more by itself
  const again=panel.getByRole("button",{name:"もう一度読み込む",exact:true});await expect(again).toBeEnabled();
  broken=false;await again.click();
  await expect(panel.getByText("1 視野の測定値を読み込めません。",{exact:true})).toHaveCount(0);
  await expect(left.getByRole("listitem")).toHaveText([/視野 3/,/視野 4/]);
  expect(fixture.selection().entries.map(entry=>entry.exclusion_reason)).toEqual([null,null,null,null]);
});

test("an image that only helps to look at another one is not among those that were left out",async({page,context})=>{
  const fixture=await savedWorkspace(context,page,"unmeasured"),[,,third,fourth]=fixture.selection().entries;
  third.exclusion_reason="ピントが合わない";fourth.exclusion_reason="補助参照画像として対応付け";
  await page.route("**/field-links",route=>route.fulfill({contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},
    body:JSON.stringify({version:1,entries:[{field_id:"failed2",kind:"reference",reference_for_field_id:"f1",reason:"補助参照画像"}]})}));
  await page.goto("/workspace?id=w&step=statistics");
  const panel=page.getByRole("region",{name:"測定結果の統計解析"});
  await panel.getByText("除外 1",{exact:true}).click();
  await expect(panel.getByRole("group",{name:/^除外した視野：/})).toHaveCount(1);
  await panel.getByRole("button",{name:"この 1 視野を戻す",exact:true}).click();
  await expect.poll(()=>fixture.selection().entries.map(entry=>entry.exclusion_reason)).toEqual([null,null,null,"補助参照画像として対応付け"]);
});

test("on a small screen the bar of the image has the colour mode beside the region, also for the keyboard, and leaving out beside the values",async({page,context})=>{
  const fixture=await savedWorkspace(context,page);await page.setViewportSize({width:390,height:844});await page.goto("/workspace?id=w");
  const bar=page.getByRole("toolbar",{name:"画像の表示"});await expect(bar.getByRole("combobox",{name:"色分け",exact:true})).toBeVisible();
  const order=()=>bar.locator("select").evaluateAll(all=>all.map(own=>own.closest("label")?.firstChild?.textContent));
  expect((await order()).slice(0,2)).toEqual(["領域","色分け"]);
  await expect.poll(()=>page.locator("[class*=measureToggle]").evaluate(line=>{const middle=(text:string)=>{const box=[...line.querySelectorAll("button")].find(own=>own.textContent!.startsWith(text))!.getBoundingClientRect();return box.y+box.height/2;};
    return Math.abs(middle("測定値")-middle("この視野を除外"))<6;})).toBe(true);
  // 「実行を中止」 comes and goes beside the other buttons of the header: they stay where they are, so that a press meets what it was meant for.
  const places=()=>page.locator("header").first().evaluate(own=>["測定","設定"].map(text=>Math.round([...own.querySelectorAll("button")].find(value=>value.textContent===text)!.getBoundingClientRect().x)));
  const free=await places();let release:()=>void=()=>undefined;const held=new Promise<void>(resolve=>{release=resolve;});
  await page.route("**/v1/workspaces/w/selection",async route=>{if(route.request().method()==="POST")await held;await route.fallback();});
  await page.getByRole("button",{name:"この視野を除外",exact:true}).click();await expect(page.getByRole("button",{name:"実行を中止",exact:true})).toBeVisible();
  expect(await places()).toEqual(free);release();await expect(page.getByRole("button",{name:"この視野を戻す",exact:true})).toBeVisible();
  await page.setViewportSize({width:1440,height:1000});
  // Where there is room it stands after the stains.
  await expect.poll(()=>bar.evaluate(own=>!!(own.querySelector("[aria-label=染色]")!.compareDocumentPosition(own.querySelector("[data-paint]")!)&Node.DOCUMENT_POSITION_FOLLOWING))).toBe(true);
  expect(fixture.unexpected).toEqual([]);
});
