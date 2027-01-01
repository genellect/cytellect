import {lightReads} from "./light-reads";
import {aiReadFixture} from "./ai-read-fixture";
import {appAlerts} from "./app-alerts";
import {chosenFile,importService,dropFolder,slowLocks} from "./import-service";
import {nucleusTableFixture} from "./nucleus-table-fixture";
import {expect,test,type BrowserContext,type Locator,type Page} from "@playwright/test";

/** The production workspace (/workspace) on fixed API records: two fields stained with DAPI (nuclear) and
 * NPM1, with adopted nuclei and nucleoli; optionally a two-group design (`pair`), two saved comparisons
 * (`saved`), and images that are added, named f3, f4 …; `read`: what of the reading of the images changes their brightness.
 * Transport and display only; the fixed records and display pixels are not microscopy acceptance. */
async function imageWorkspace(context:BrowserContext,page:Page,options:{pair?:boolean;/** A second run of the two groups, and corrections as one request each. */again?:boolean;saved?:boolean;aiState?:"unconfigured";previous?:boolean;serviceCheck?:"compatible"|"incompatible";read?:string;/** So many nuclei and nucleoli in each image, in rows of twenty. */many?:number;/** Every region has pixels at the limit of the brightness. */limit?:boolean}={}){
  const unexpected:string[]=[],discussions:Record<string,unknown>[]=[];
  const checks:Record<string,unknown>[]=[];
  const fieldIds=options.again?["f1","f2","f3","f4"]:["f1","f2"];
  const channels=[{channel_id:"c1",label:"DAPI",stain:"DAPI"},{channel_id:"c2",label:"NPM1",stain:"NPM1"}];
  const reading={version:"field-reading/1.0.0",import_id:"earlier",sources:[{path:"stack.czi",sha256:"0".repeat(64),bytes:1}],format:"CZI",reader:"czifile",number:0,of:1,form:"14 planes",colours:[],axis:"recorded",heights:{count:14,mode:"projection",first:0,last:13}};
  const fields=fieldIds.map((id,index)=>({id,workspace_id:"w",metadata:{display_name:`視野 ${index+1}`},image_info:{shape:[32,32],channels,...(options.read?{reading}:{})},...(options.read?{reading_lines:[`${options.read}：明るさは合計、輪郭は最大値`],axis_note:options.read}:{})}));
  const service=importService(name=>name.startsWith("broken")?{without:{why:"damaged",reason:"画像を取り出せないファイル（壊れているか、画像が入っていない）",next:null,needs:[]}}:{channels},count=>`f${count+2}`);
  let roles={version:1,given:[...fieldIds]};
  const nuclear={id:"region-2d",version:"1.7.0",source:"stardist_nuclear",region_set_id:"nuclei",label:"核",defining_channel_id:"c1",nuclear_role_source:"recorded_stain"};
  // The NCL-threshold nucleoli of NPM1 (c2): the settings the screen restores from them rebuild the same recipe, so they are current.
  const nucleolar={id:"region-2d",version:"1.4.0",source:"fiji_nuclear_compartment",region_set_id:"nucleoli",label:"核小体",compartment:"nucleoli",defining_channel_id:"c2",
    detector:{engine:"fiji-nucleolar-compartments",protocol_version:"1.1.0",threshold_method:"otsu",threshold:null,smoothing_sigma_px:0,minimum_area_px:1,maximum_area_px:null,split_touching:false}};
  const revision=(id:string,fid:string,recipe:Record<string,unknown>)=>({id,state:"succeeded",created:1,config:{recipe,field_ids:[fid],measurement:{version:"1.1.0",mode:"raw_intensity"},backgrounds:{}}});
  const revisions=[...fieldIds.map((fid,index)=>revision(`r${index+1}`,fid,nuclear)),...fieldIds.map((fid,index)=>revision(`n${index+1}`,fid,{...nucleolar,nuclear_revision_id:`r${index+1}`,nuclear_channel_id:"c1"}))];
  // The field a fixed revision measures: r1 and n1 are of f1.
  const owner=(rid:string)=>/^[rn]\d$/.test(rid)?`f${rid.at(-1)}`:"f1";
  // The detection of added images (U03), answered as the API does: a run whose steps have finished.
  let run:Record<string,unknown>|null=null;
  let selection={version:1,entries:fieldIds.map((id,index)=>({id,field_id:id,revision_id:`n${index+1}`,target_revisions:{nuclei:`r${index+1}`,nucleoli:`n${index+1}`},exclusion_reason:null}))};
  // Each field and channel has its own mean, so a table shows which stain and field its rows measure.
  const mean=(fid:string,channel:string)=>(fid==="f1"?100:200)+(channel==="c1"?11:22);
  const outlines:Record<string,number[][][]>={nuclei:[[[2,2],[14,2],[14,14],[2,14]],[[17,17],[30,17],[30,30],[17,30]]],nucleoli:[[[6,6],[10,6],[10,10],[6,10]],[[21,21],[26,21],[26,26],[21,26]]]};
  if(options.many)outlines.nuclei=outlines.nucleoli=Array.from({length:options.many},(_,index)=>{const x=1+index%20*1.5,y=1+Math.floor(index/20)*1.5;return [[x,y],[x+1,y],[x+1,y+1],[x,y+1]];});
  const numbers=outlines.nuclei.map((_,index)=>index+1);
  // Two groups of one run, one field each: the view opens side by side.
  const experiment={version:"1.0.0",layout:"pair",groups:[{id:"control",label:"対照"},{id:"treatment",label:"処理"}],control_group_id:"control",
    runs:[1,2].slice(0,options.again?2:1).map(run=>({id:`run${run}`,label:`Run${run}`,performed_on:null,acquired_on:"2026-01-01"})),independence_confirmed:true,fields:Object.fromEntries(fieldIds.map((id,index)=>[id,{group_id:index%2?"treatment":"control",run_id:`run${index<2?1:2}`,sample:null,acquired_on:null}]))};
  const spec=options.pair?{channel_assignment_version:1,target:"nuclei",settings:{nucleolarDefinition:{source:"ncl",marker:"c2",algorithm:"legacy"}},processing:null,measurement:null,experiment}:null;
  // Two saved comparisons of the nuclei, the newer of the mean NPM1 intensity; the numbers only feed the text.
  const interval=(estimate:number)=>({estimate,ci_low:estimate-5,ci_high:estimate+5,confidence_level:.95,basis:"basis",unavailable_reason:null});
  const comparison=(job:string,metric:string,channel:string|null,created:number)=>({job,created,result:{revision_id:"cohort",source_kind:"region-2d",analysis_kind:"region-comparison",
    spec:{plot:{},conditions:["対照","処理"],selection:{source:"region",metric,channel_id:channel,region_set_id:"nuclei"}},source_fields:fieldIds.map(field_id=>({field_id,region_set:{region_set_id:"nuclei"}})),
    comparisons:[{method:"Welch t-test",p_value:.2}],counts:[],warnings:[],plot_data:[],figure:{source_files:["figure.svg"]},
    estimates:{protocol:"comparison-estimates/1.0.0",direction:"treatment_minus_control",control:"対照",treatment:"処理",design:"independent",test:"welch-t",metric,scale:"difference",n_control:3,n_treatment:3,n_pairs:null,
      difference:interval(10),ratio:interval(1.1),groups:[{condition:"対照",n:3,mean:100,sd:5,ci_low:90,ci_high:110,unavailable_reason:null},{condition:"処理",n:3,mean:110,sd:5,ci_low:100,ci_high:120,unavailable_reason:null}],runs:[]}}});
  const saved=options.saved?[comparison("saved-area","area_px",null,2),comparison("saved-mean","mean","c2",3)]:[];
  await lightReads(page);
  await context.route("**/v1/**",async route=>{
    const req=route.request(),url=new URL(req.url()),path=url.pathname,method=req.method();
    const headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,DELETE,OPTIONS"};
    const json=(body:unknown,status=200)=>route.fulfill({status,headers,contentType:"application/json",body:JSON.stringify(body)});
    if(method==="OPTIONS")return route.fulfill({status:204,headers});
    // The engine warm-up hint (#317 SP-10) sent after images are added and on AI send: 204 without a body, as the API answers.
    if(method==="POST"&&/^\/v1\/workspaces\/[^/]+\/engine\/warm$/.test(path))return route.fulfill({status:204,headers});
    if(path==="/v1/ai/check"&&method==="POST"){checks.push(req.postDataJSON());return json({state:options.serviceCheck??"compatible"});}
    if(path==="/v1/ai/status"&&options.aiState)return json({state:options.aiState,source:"none"});
    if(path.endsWith("/discussion-history")&&options.previous)return json({current:null,previous:{job_id:"previous-mean",created:1,
      discussion:{protocol:"result-discussion/1.1.0",origin:"model",context_sha256:"a".repeat(64),prompt_version:"2026-11-16.1",model:"stand-in-model",
        draft:{protocol:"result-discussion/1.1.0",implications:["前回の結果に対する解釈。"],alternatives:[],next_steps:[]}}}});
    if(await aiReadFixture(route)||await service.answer(route))return;
    if(method==="POST"&&path==="/v1/workspaces/w/selection"){selection={...req.postDataJSON(),version:selection.version+1};return json(selection);}
    if(path==="/v1/session")return json({authenticated:true,retention_hours:24,demo:false});
    if(path==="/v1/workspaces")return json([{id:"w",title:"Image records",created:1,expires:9999999999,deleted:false}]);
    if(path==="/v1/workspaces/w")return json({id:"w",title:"Image records",active_revision:"n2"});
    if(path.endsWith("/region-fields"))return json([...fields,...service.fields]);
    if(path.endsWith("/colours"))return json([]);
    if(path.endsWith("/channel-assignments")){if(method==="PUT")roles={version:roles.version+1,given:[...new Set([...roles.given,...req.postDataJSON().field_ids])]};
      return json({version:roles.version,assignments:[{channel_id:"c1",stain:"DAPI",role:"nuclear"},{channel_id:"c2",stain:"NPM1",role:"measure"}],global_field_ids:roles.given,groups:[]});}
    if(path.endsWith("/field-links"))return json({version:0,entries:[]});
    if(path.endsWith("/acquisition"))return json({settings:{state:"absent",field_count:1,recorded_field_ids:[],differences:[]},channels:{},pixel_sizes:{state:"absent",field_count:1,known_field_ids:[]},dates:{}});
    if(path.endsWith("/analysis-spec"))return json({version:spec?1:0,spec});
    if(path.endsWith("/selection"))return json({...selection,entries:[...selection.entries,...service.fields.filter(({id})=>!selection.entries.some(entry=>entry.field_id===id)).map(({id})=>({id,field_id:id,revision_id:null,exclusion_reason:null}))]});
    if(path.endsWith("/revisions"))return json(revisions);
    if(path.endsWith("/runs")&&method==="POST"){const body=req.postDataJSON() as {spec_version:number;target:string;field_ids:string[]};
      for(const id of body.field_ids)revisions.push(revision(`r${id.slice(1)}`,id,nuclear));
      run={id:"detection",workspace_id:"w",spec_version:body.spec_version,target:body.target,state:"succeeded",created:2,updated:2,
        steps:body.field_ids.map(id=>({field_id:id,target:"nuclei",state:"succeeded",revision_id:`r${id.slice(1)}`,job_id:`detection-${id}`,recipe:nuclear,error:null}))};
      return json(run,202);}
    if(path.endsWith("/runs"))return json(run?[run]:[]);
    if(path.endsWith("/runs/detection"))return json(run);
    if(path.endsWith("/jobs"))return json(saved.map(value=>({id:value.job,kind:"statistics",state:"succeeded",created:value.created,revision_id:"cohort"})));
    const result=saved.find(value=>path===`/v1/jobs/${value.job}/result`);if(result)return json(result.result);
    // No discussion has been made for a saved comparison (the API answers null; AC-06).
    if(method==="GET"&&saved.some(value=>path===`/v1/jobs/${value.job}/discussion`))return json(null);
    // A discussion request is recorded and answered with a stand-in draft; no model is called.
    if(method==="POST"&&saved.some(value=>path===`/v1/jobs/${value.job}/discussion`)){discussions.push(req.postDataJSON());
      return json({job_id:path.split("/")[3],created:1,discussion:{protocol:"result-discussion/1.1.0",origin:"model",context_sha256:"a".repeat(64),prompt_version:"2026-11-16.1",model:"stand-in-model",
        draft:{protocol:"result-discussion/1.1.0",implications:["検定は行っていないため、有意差の有無はこの結果からは言えない。"],alternatives:[],next_steps:[]}}});}
    const figure=saved.find(value=>path===`/v1/jobs/${value.job}/files/figure.svg`);
    if(figure)return route.fulfill({headers,contentType:"image/svg+xml",body:`<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200"><text x="20" y="40">Saved figure ${figure.job}</text></svg>`});
    // One field of a revision in one request (#317 A4): what the three reads it replaces answer.
    const measured=(path:string)=>{const rid=path.split("/")[3],fid=owner(rid);return {revision_id:rid,protocol_version:"3.0.0",measurement:{version:"1.1.0",mode:"raw_intensity"},field_failures:[],exclusions:[],field_tables:{[fid]:{rows:numbers.flatMap(region_id=>["c1","c2"].map(channel_id=>({region_id,channel_id,area_px:region_id*10,area_um2:null,mean:mean(fid,channel_id),median:mean(fid,channel_id),integrated:mean(fid,channel_id)*10,...(options.limit?{storage_limit_fraction:.1}:{})})))}}};},outlined=(path:string)=>{const rid=path.split("/")[3];return {regions:outlines[rid.startsWith("n")?"nucleoli":"nuclei"].map((points,index)=>({id:index+1,points})),metadata:{mask_revision_id:`mask-${rid}`}};};
    if(path.endsWith("/region-result")){const base=path.replace(/\/region-result$/,""),rid=base.split("/")[3],config:{recipe?:unknown;measurement?:unknown;backgrounds?:unknown;confirmed_channel_ids?:unknown}|undefined=revisions.find(value=>value.id===rid)?.config;
      return json({report:measured(`${base}/region-measurements`),masks:outlined(`${base}/region-masks`),config:{recipe:config?.recipe??null,measurement:config?.measurement??null,backgrounds:config?.backgrounds??{},confirmed_channel_ids:config?.confirmed_channel_ids??[]}});}
    if(path.endsWith("/region-measurements"))return json(measured(path));
    if(path.endsWith("/compartment-ledger")){const rid=path.split("/")[3];return json({policy:"unresolved-as-missing/1.0.0",fields:{[owner(rid)]:{nuclei:2,resolved:2,missing:{},excluded:0}}});}
    // The nucleus table (the default table of the nuclei): one row per nucleus, every stain, no nucleoli.
    if(path.endsWith("/nucleus-table")){const fid=url.searchParams.get("field_id")??"f1";return json(nucleusTableFixture({fieldId:fid,revision:path.split("/")[3],channels,nuclei:numbers,mean:channel=>mean(fid,channel)}));}
    if(path.endsWith("/region-masks"))return json(outlined(path));
    // With what it was drawn from, the two groups are drawn again on one shared range.
    const plane=(fid:string)=>({channel_id:url.searchParams.get("channel_id"),dtype:"uint8",value_basis:"native-grayscale",constant_plane:false,source_min:0,source_max:200,percentile_low_value:0,percentile_high_value:Number(fid.slice(1))*40,normalization_span:Number(fid.slice(1))*40,display_black_value:0,display_white_value:Number(fid.slice(1))*40});
    if(path.endsWith("/preview")&&options.again){const fid=path.split("/")[3];Object.assign(headers,{"Access-Control-Expose-Headers":"X-Cytellect-Preview-Display","X-Cytellect-Preview-Display":JSON.stringify({version:"1.0.0",field_id:fid,requested_channel:url.searchParams.get("channel_id"),composite:false,gain:1,scope:"whole-plane",mode:"per-plane-percentile",low_percentile:1,high_percentile:99,planes:[plane(fid)]})});}
    if(path.endsWith("/preview"))return route.fulfill({headers,contentType:"image/svg+xml",body:`<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="${url.searchParams.get("channel_id")==="c1"?"#555":"#999"}"/></svg>`});
    const record=revisions.find(value=>path.endsWith(`/revisions/${value.id}`));if(record)return json(record);
    // A comparison saved without a workspace selection (#284 W1: the n breakdown reads it when present).
    if(path.endsWith("/workspace-selection"))return json({detail:"workspace_selection_not_found"},404);
    // The conversation of the workspace (#284 W2), read when it opens.
    if(path.endsWith("/assistant-messages"))return json({messages:[]});
    unexpected.push(`${method} ${path}${url.search}`);return json({detail:"unexpected_transport_route"},404);
  });
  return {unexpected,service,discussions,checks};
}

test("a failed AI instruction can be resent explicitly, with one confirmation and no automatic retry",async({context,page})=>{
  await context.addInitScript(()=>localStorage.setItem("cytellect.ai.proposal-scope-seen.v3","1"));
  const requests:Array<{goal:string;retry_failed?:boolean;message_id?:string}>=[];
  const headers=()=>({"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true",
    "Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PATCH,OPTIONS"});
  // The API records each message; a failed one keeps its reason (#284 W2).
  const failed={id:"m1",field_id:null,created:1,text:"same instruction",state:"failed",reply:null,applicable:null,reasons:["proposal_service_unavailable"],stage:"service",effect:"none"};
  await page.route("**/v1/workspaces/w/assistant-messages",async route=>{
    if(route.request().method()==="OPTIONS")return route.fulfill({status:204,headers:headers()});
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify({messages:requests.length?[failed]:[]})});
  });
  await page.route("**/v1/workspaces/w/proposal-drafts",async route=>{
    if(route.request().method()==="OPTIONS")return route.fulfill({status:204,headers:headers()});
    const body=route.request().postDataJSON();requests.push(body);
    await route.fulfill({status:503,headers:headers(),contentType:"application/json",body:JSON.stringify({detail:"proposal_service_unavailable"})});
  });
  await imageWorkspace(context,page);
  await page.goto("/workspace?id=w");
  const input=page.getByRole("textbox",{name:"AIへの指示"});
  await input.fill("same instruction");
  const send=page.getByRole("button",{name:"AIへ送信",exact:true});
  await send.click();
  await expect.poll(()=>requests.length).toBe(1);
  // The sent text leaves the input; the message keeps it with its state and reason.
  await expect(input).toHaveValue("");await expect(send).toBeDisabled();
  const conversation=page.getByRole("list",{name:"AI との会話"});
  await expect(conversation.getByText("状態：失敗",{exact:true})).toBeVisible();
  await expect(conversation.getByText("AI のサービスへの接続なし",{exact:false})).toBeVisible();
  // The reason is under the message itself; no banner repeats it above the workspace.
  await expect(appAlerts(page)).toHaveCount(0);
  const resend=conversation.getByRole("button",{name:"再送",exact:true});
  await resend.click();
  const confirm=page.getByRole("group",{name:"AIへの再送の確認"});
  await expect(confirm).toBeVisible();
  await expect(page.getByText("前回の依頼：未完了。再送は課金の対象になり得ます。",{exact:true})).toHaveCount(1);
  await confirm.getByRole("button",{name:"キャンセル"}).click();
  expect(requests).toHaveLength(1);
  await resend.click();await expect(confirm).toBeVisible();
  await confirm.getByRole("button",{name:"再送",exact:true}).click();
  await expect(confirm).toHaveCount(0);
  await expect.poll(()=>requests.length).toBe(2);
  expect(requests.map(value=>value.goal)).toEqual(["same instruction","same instruction"]);
  expect(requests.map(value=>[value.retry_failed,value.message_id])).toEqual([[undefined,undefined],[true,"m1"]]);
});

test("the table beside one image names what it lists, its stain and the field of its rows, also when a comparison shows another plane",async({page,context})=>{
  const fixture=await imageWorkspace(context,page);
  await page.goto("/workspace?id=w");
  const bar=page.locator("[class*=channelBar]");
  await bar.getByRole("button",{name:"DAPI · c1",exact:true}).click();
  // The table sits beside the image: the settings panel starts closed and leaves it room.
  await expect(page.getByRole("complementary",{name:"画像解析",exact:true})).toHaveCount(0);
  const side=page.locator("[class*=sideMeasurements]");
  const heading=side.getByRole("heading",{level:3});
  // The nuclei open on their nucleus table (every stain per nucleus); one stain's rows are a click away (MV-07).
  await expect(heading).toHaveText("核ごと · すべての染色");
  await expect(side.getByRole("table",{name:"核ごとの表"}).locator("tbody tr")).toHaveCount(2);
  await side.getByRole("button",{name:"このチャンネル",exact:true}).click();
  await expect(heading).toHaveText("核ごと · DAPI（原値）");
  await expect(side.locator("tbody tr").first()).toContainText("111");
  // A comparison that shows only NPM1 of the same field: the rows stay DAPI's, and so does the caption.
  await bar.getByRole("button",{name:"画像を比較",exact:true}).click();
  for(const plane of ["視野 1 · DAPI","視野 2 · DAPI","視野 2 · NPM1"]){const box=page.getByRole("checkbox",{name:plane,exact:true});if(await box.isChecked())await box.uncheck();}
  await page.getByRole("checkbox",{name:"視野 1 · NPM1",exact:true}).check();
  await expect(page.locator("svg[aria-label='視野 1 NPM1']")).toBeVisible();
  await expect(heading).toHaveText("核ごと · DAPI（原値）");
  await expect(side.locator("tbody tr").first()).toContainText("111");
  await expect(side.locator("tbody")).not.toContainText("122");
  // Another field's plane: the caption also names the field the rows come from.
  await page.getByRole("checkbox",{name:"視野 1 · NPM1",exact:true}).uncheck();
  await page.getByRole("checkbox",{name:"視野 2 · NPM1",exact:true}).check();
  await expect(page.locator("svg[aria-label='視野 2 NPM1']")).toBeVisible();
  await expect(heading).toHaveText("視野 1 · 核ごと · DAPI（原値）");
  await expect(side.locator("tbody tr").first()).toContainText("111");
  // Choosing an outline in the shown plane selects that field and stain; rows and caption follow it.
  await page.locator("svg[aria-label='視野 2 NPM1'] path[data-region='1']").click();
  await expect(heading).toHaveText("核ごと · NPM1（原値）");
  await expect(side.locator("tbody tr").first()).toContainText("222");
  expect(fixture.unexpected).toEqual([]);
});

test("the table of a field whose values are being read, or could not be, does not say that there are none",async({page,context})=>{
  const fixture=await imageWorkspace(context,page);
  await page.goto("/workspace?id=w");
  const side=page.locator("[class*=sideMeasurements]"),open=(name:string)=>page.getByRole("complementary",{name:"視野一覧",exact:true}).getByRole("button",{name}).click();
  await side.getByRole("button",{name:"このチャンネル",exact:true}).click();
  await expect(side.locator("tbody tr").first()).toContainText("111");
  let fail:()=>void=()=>undefined,lost=true;const held=new Promise<void>(resolve=>{fail=resolve;});
  await page.route("**/v1/revisions/r2/region-result?*",async route=>{if(!lost)return route.fallback();await held;return route.abort();});
  await open("視野 2");
  await expect(side.getByText("読み込み中…",{exact:true})).toBeVisible();
  fail();
  await expect(side.getByText("測定値を読み込めません。",{exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"この視野を除外",exact:true})).toBeVisible();
  // The field is read again when it is opened again, and nothing is left of the failure.
  lost=false;await open("視野 1");await open("視野 2");
  await expect(side.locator("tbody tr").first()).toContainText("211");
  await expect(side.getByText("測定値を読み込めません。",{exact:true})).toHaveCount(0);
  expect(fixture.unexpected).toEqual([]);
});

test("several stains open as a colour merge in their stain colours, and choosing one stain shows it alone",async({page,context})=>{
  const fixture=await imageWorkspace(context,page);
  await page.goto("/workspace?id=w");
  const bar=page.locator("[class*=channelBar]");
  const merge=bar.getByRole("button",{name:"重ねて表示",exact:true});
  await expect(merge).toHaveAttribute("aria-pressed","true");
  // The nuclear stain of the adopted nuclei (DAPI) is blue and NPM1 has its own colour; the measured channel stays DAPI.
  const frame=page.locator("div[data-composite]");
  await expect(frame.locator("svg[aria-label='視野 1 DAPI']")).toBeVisible();
  expect(await frame.locator("filter").evaluateAll(filters=>filters.map(filter=>filter.id.split("-").at(-1)))).toEqual(["3f86ff","4fd36a"]);
  await expect(bar.locator("button[data-channel][aria-pressed=true]")).toHaveCount(0);
  await bar.getByRole("button",{name:"NPM1 · c2",exact:true}).click();
  await expect(merge).toHaveAttribute("aria-pressed","false");
  await expect(frame).toHaveCount(0);
  await expect(page.locator("svg[aria-label='視野 1 NPM1']")).toBeVisible();
  await merge.click();
  await expect(frame.locator("filter")).toHaveCount(2);
  expect(fixture.unexpected).toEqual([]);
});

test("nucleoli open on the marker with the nuclei outlined faintly, in one field and side by side",async({page,context})=>{
  const fixture=await imageWorkspace(context,page,{pair:true});
  await page.goto("/workspace?id=w");
  const bar=page.locator("[class*=channelBar]");
  await expect(bar.getByRole("button",{name:"2 画面",exact:true})).toHaveAttribute("aria-pressed","true");
  await bar.getByRole("combobox",{name:"領域",exact:true}).selectOption("nucleoli");
  // Each pane shows NPM1, the nucleolar marker, with its nucleoli and the nuclei they belong to.
  for(const name of ["対照（対照）","処理"]){
    const pane=page.getByRole("region",{name,exact:true});
    await expect(pane.locator("svg[role=group]")).toBeVisible();
    await expect(pane.locator("svg path[data-region]")).toHaveCount(2);
    await expect(pane.locator("svg polygon[class*=context]")).toHaveCount(2);
  }
  await expect(bar.getByRole("button",{name:"NPM1 · c2",exact:true})).toHaveAttribute("aria-pressed","true");
  // One field: the same marker and nuclei, over the colour merge.
  await bar.getByRole("button",{name:"2 画面",exact:true}).click();
  await expect(page.locator("div[data-composite] svg[aria-label='視野 1 NPM1']")).toBeVisible();
  await expect(page.locator("svg path[data-region]")).toHaveCount(2);
  await expect(page.locator("svg polygon[class*=context]")).toHaveCount(2);
  expect(fixture.unexpected).toEqual([]);
});

/** Where the image stands, and whether the chosen row is seen in its table. */
async function chosen(page:Page){
  return page.evaluate(()=>{const row=document.querySelector("tr[aria-selected=true]"),image=document.querySelector("svg[aria-roledescription='画像']")!.getBoundingClientRect();
    if(!row)return {top:image.top,row:null,seen:false};
    let box=row.parentElement!;while(!/auto|scroll/.test(getComputedStyle(box).overflowY))box=box.parentElement!;
    const place=row.getBoundingClientRect(),room=box.getBoundingClientRect(),head=row.closest("table")!.tHead!.querySelector("th")!.getBoundingClientRect();
    return {top:image.top,row:row.querySelector("button")!.textContent,seen:place.top>=Math.max(room.top,head.bottom)-1&&place.bottom<=Math.min(room.bottom,innerHeight)+1};});
}
for(const [width,height] of [[1440,900],[1100,700],[1920,1080],[1440,520]] as const)
  test(`a nucleus far down in the list is chosen and seen in the table without moving the image (${width} × ${height})`,async({page,context})=>{
    await page.setViewportSize({width,height});
    await imageWorkspace(context,page,{many:300});await page.goto("/workspace?id=w");
    const image=page.getByRole("group",{name:"視野 1 DAPI",exact:true}),table=page.getByRole("table");
    await expect(table.getByRole("button",{name:"300",exact:true})).toBeAttached();
    const {top}=await chosen(page);
    await image.getByRole("button",{name:/^領域 274( |$)/}).click();
    await expect.poll(()=>chosen(page)).toEqual({top,row:"274",seen:true});
    // By the keyboard, and back to the first.
    for(const number of ["260","3"]){await image.getByRole("button",{name:new RegExp(`^領域 ${number}( |$)`)}).focus();await page.keyboard.press("Enter");
      await expect.poll(()=>chosen(page)).toEqual({top,row:number,seen:true});}
    // The table is scrolled by hand beside the image, and a row chooses its nucleus there.
    const last=table.getByRole("button",{name:"300",exact:true});await table.hover();await page.mouse.wheel(0,20000);
    await expect(last).toBeInViewport();expect((await chosen(page)).top).toBe(top);
    await last.click();await expect(image.getByRole("button",{name:/^領域 300( |$)/})).toHaveAttribute("aria-pressed","true");
    expect(await chosen(page)).toEqual({top,row:"300",seen:true});
    // The fixed first cell has the colour of the chosen row.
    expect(await page.locator("tr[aria-selected=true]").evaluate(row=>getComputedStyle(row.querySelector("td")!).backgroundColor===getComputedStyle(row).backgroundColor)).toBe(true);
    // Going up by the keyboard, no focused number stops under the header.
    await table.getByRole("button",{name:"200",exact:true}).focus();
    for(let step=0;step<30;step++){await page.keyboard.press("Shift+Tab");
      expect(await page.evaluate(()=>{const one=document.activeElement!,box=one.getBoundingClientRect();return [one.textContent,one.contains(document.elementFromPoint(box.left+box.width/2,box.top+2))];})).toEqual([String(199-step),true]);}
    // So it is with the table of the channel, and of the nucleoli.
    await page.getByRole("button",{name:"このチャンネル"}).click();await image.getByRole("button",{name:/^領域 150( |$)/}).click();
    await expect.poll(()=>chosen(page)).toEqual({top,row:"150",seen:true});
  });

test("on a phone in two views a chosen nucleus is brought into its table without taking the image away",async({page,context})=>{
  await page.setViewportSize({width:390,height:844});
  await imageWorkspace(context,page,{many:300,pair:true});await page.goto("/workspace?id=w");
  const nucleus=page.getByRole("button",{name:/^領域 274( |$)/}).first();await nucleus.waitFor();
  const {top}=await chosen(page);await nucleus.click();
  // The image stays, and its table shows the row: whole, once one scrolls down to the table.
  await expect.poll(()=>chosen(page)).toMatchObject({top,row:"274"});
  await page.locator("tr[aria-selected=true]").first().evaluate(row=>{let box=row.parentElement!;while(!/auto|scroll/.test(getComputedStyle(box).overflowY))box=box.parentElement!;box.scrollIntoView({block:"end"});});
  expect(await chosen(page)).toMatchObject({row:"274",seen:true});
});

test("side by side, each pane offers the outline tools of one field",async({page,context})=>{
  const fixture=await imageWorkspace(context,page,{pair:true});
  await page.goto("/workspace?id=w");
  const control=page.getByRole("region",{name:"対照（対照）",exact:true});
  await expect(control.getByRole("toolbar",{name:/の領域編集$/})).toBeVisible();
  await control.getByRole("region",{name:/の測定値$/}).locator("tbody button").first().click();
  for(const name of ["領域を描画","輪郭を再描画","領域を分割","領域を結合","選択領域を削除"])await expect(control.getByRole("button",{name,exact:true})).toBeVisible();
  await expect(page.getByRole("region",{name:"処理",exact:true}).getByRole("button",{name:"領域を描画",exact:true})).toBeVisible();
  expect(fixture.unexpected).toEqual([]);
});

// Nothing lies over the images side by side, and a header's two lines keep its whole name (#347).
for(const [width,height] of [[1366,768],[1440,900],[1920,1080]] as const)test(`the controls stand beside the images at ${width} px`,async({page,context})=>{
  const fixture=await imageWorkspace(context,page,{pair:true});await page.setViewportSize({width,height});
  await page.goto("/workspace?id=w");
  for(const name of ["対照（対照）","処理"]){
    const pane=page.getByRole("region",{name,exact:true}),view=pane.getByLabel(/の画像操作$/),bars=pane.getByRole("toolbar");
    await expect(bars).toHaveCount(2);await expect(pane.getByRole("button",{name:"領域を描画",exact:true})).toBeVisible();
    const right=async(locator:Locator)=>{const box=(await locator.boundingBox())!;return box.x+box.width;};
    for(const bar of await bars.all()){expect((await bar.boundingBox())!.x).toBeGreaterThanOrEqual(await right(view));expect(await right(bar)).toBeLessThanOrEqual(await right(pane));}
    // Choosing a region adds the tools of its outline to the same column, inside the pane's image row.
    await pane.getByRole("region",{name:/の測定値$/}).locator("tbody button").first().click();
    await expect(pane.getByRole("button",{name:"選択領域を削除",exact:true})).toBeVisible();
    const tools=(await bars.last().boundingBox())!,image=(await view.boundingBox())!;expect(tools.y+tools.height).toBeLessThanOrEqual(image.y+image.height+1);
    const first=(await bars.first().boundingBox())!;expect(tools.x>=first.x+first.width||tools.y>=first.y+first.height).toBe(true);
  }
  // Off the image the controls are quiet; drawing brings the outline tools back onto it, on their dark ground.
  const pane=page.getByRole("region",{name:"処理",exact:true}),tools=pane.getByRole("toolbar",{name:/の領域編集$/}),view=pane.getByRole("toolbar",{name:/の表示操作$/});
  const ground=(bar:Locator)=>bar.evaluate(node=>getComputedStyle(node).backgroundColor);
  expect(await ground(tools)).toBe("rgba(0, 0, 0, 0)");expect(await ground(view)).toBe("rgba(0, 0, 0, 0)");
  await pane.getByRole("button",{name:"領域を描画",exact:true}).click();
  await expect(tools.getByRole("button",{name:"描画の取り消し",exact:true})).toBeVisible();expect(await ground(tools)).toBe("rgba(36, 39, 43, 0.937)");
  expect(fixture.unexpected).toEqual([]);
});

test("on a low window no control lies over the table, and a phone's strip keeps its thumbnails alone",async({page,context})=>{
  await imageWorkspace(context,page,{pair:true});await page.setViewportSize({width:1272,height:554});
  await page.goto("/workspace?id=w");
  const pane=page.getByRole("region",{name:"対照（対照）",exact:true}),table=pane.getByRole("region",{name:/の測定値$/});
  await table.locator("tbody button").first().click();await expect(pane.getByRole("button",{name:"選択領域を削除",exact:true})).toBeVisible();
  const area=(await table.boundingBox())!;
  for(const bar of await pane.getByRole("toolbar").all()){const box=(await bar.boundingBox())!;expect(box.y+box.height<=area.y+1||box.x+box.width<=area.x+1).toBe(true);}
  await page.setViewportSize({width:390,height:844});await expect(page.locator("[class*=fieldCard] img").first()).toBeVisible();await expect(page.locator("[class*=fieldName]").first()).toBeHidden();
});

// The button pressed disappears with the start of a drawing, and the focus with it: the keys did nothing until the image was clicked (#347).
test("side by side, a refused drawing comes back on its own image, also when another run was looked at meanwhile",async({page,context})=>{
  await imageWorkspace(context,page,{pair:true,again:true});let free=()=>{};const held=new Promise<void>(done=>{free=done;});
  await page.route("**/v1/session",route=>route.fulfill({contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:JSON.stringify({authenticated:true,retention_hours:24,corrections:true})}));
  await page.route("**/region-corrections",async route=>{await held;await route.fulfill({status:422,contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:'{"detail":"overlap_requires_explicit_merge"}'});});
  await page.goto("/workspace?id=w");const pane=page.getByRole("region",{name:"処理",exact:true}),view=pane.getByLabel(/の画像操作$/),drawn=pane.locator("svg polygon:not([data-context])"),why=page.getByRole("alert").filter({hasText:/./}),run=page.getByRole("combobox",{name:"実験回",exact:true});
  await pane.getByRole("button",{name:"領域を描画",exact:true}).click();const box=(await view.boundingBox())!;for(const [x,y] of [[.3,.3],[.6,.3],[.6,.6]])await page.mouse.click(box.x+box.width*x,box.y+box.height*y);
  const points=await drawn.last().getAttribute("points");await pane.getByRole("button",{name:"描画を保存",exact:true}).click();await run.selectOption({label:"Run2"});free();
  await expect(why).toContainText("視野 2：輪郭を保存できませんでした。");await why.getByRole("button",{name:"開く"}).click();
  await expect(run.locator("option:checked")).toHaveText("Run1");await expect(why).toHaveText("保存できませんでした。ほかの領域と重なっています。");await expect(drawn.last()).toHaveAttribute("points",points!);
  await expect(pane.getByRole("button",{name:"描画を保存",exact:true})).toBeEnabled();
  // A drawing on each side: the rest of the page waits until both are done.
  const other=page.getByRole("region",{name:/^対照/}),measure=page.getByRole("button",{name:"測定",exact:true});await other.getByRole("button",{name:"領域を描画",exact:true}).click();
  await pane.getByRole("button",{name:"描画の取り消し",exact:true}).click();await expect(pane.getByRole("button",{name:"領域を描画",exact:true})).toBeEnabled();await expect(run).toBeDisabled();await expect(measure).toBeDisabled();
  await other.getByRole("button",{name:"描画の取り消し",exact:true}).click();await expect(run).toBeEnabled();await expect(measure).toBeEnabled();
});

test("the share of regions at the limit of the brightness goes while they are saved, and does not lie on the reason of a refusal",async({page,context})=>{
  await imageWorkspace(context,page,{limit:true});let free=()=>{};const headers=()=>({"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"});
  await page.route("**/v1/session",route=>route.fulfill({contentType:"application/json",headers:headers(),body:JSON.stringify({authenticated:true,retention_hours:24,corrections:true})}));
  const share=page.locator("[data-at-limit]").filter({visible:true}),card=page.getByRole("complementary",{name:"視野一覧"}).locator("button[aria-pressed=true]").getByRole("img",{name:/飽和/}),why=page.getByRole("alert").filter({hasText:/重なっています/}),view=page.getByLabel(/の画像操作$/).filter({visible:true});
  for(const width of [1440,390]){
    const held=new Promise<void>(done=>{free=done;});await page.unroute("**/region-corrections");
    await page.route("**/region-corrections",async route=>{await held;await route.fulfill({status:422,contentType:"application/json",headers:headers(),body:'{"detail":"overlap_requires_explicit_merge"}'});});
    await page.setViewportSize({width,height:844});await page.goto("/workspace?id=w");await expect(share).toHaveCount(1);await expect(card).toHaveCount(1);
    await page.getByRole("button",{name:"領域を描画",exact:true}).click();const box=(await view.boundingBox())!;for(const [x,y] of [[.3,.3],[.6,.3],[.6,.5]])await page.mouse.click(box.x+box.width*x,box.y+box.height*y);
    await page.getByRole("button",{name:"描画を保存",exact:true}).click();await expect(page.locator("[data-sent]")).toHaveCount(1);
    await expect.soft(share).toHaveCount(0,{timeout:1000});await expect.soft(card).toHaveCount(0,{timeout:1000});
    free();await expect(why).toBeVisible();await expect(share).toHaveCount(1);await expect(card).toHaveCount(1);
    const [mark,reason]=[(await share.boundingBox())!,(await why.boundingBox())!];
    expect.soft(mark.y>=reason.y+reason.height||mark.y+mark.height<=reason.y||mark.x>=reason.x+reason.width,`${width}: ${JSON.stringify([mark,reason])}`).toBe(true);
  }
});

test("what is said above the table of nuclei while a correction is saved moves nothing below it, also where the line is opened",async({page,context})=>{
  await imageWorkspace(context,page,{pair:true,again:true});let free=()=>{};const held=new Promise<void>(done=>{free=done;}),headers=()=>({"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"});
  await page.route("**/v1/session",route=>route.fulfill({contentType:"application/json",headers:headers(),body:JSON.stringify({authenticated:true,retention_hours:24,corrections:true})}));
  await page.route("**/region-corrections",async route=>{await held;await route.fulfill({status:422,contentType:"application/json",headers:headers(),body:'{"detail":"overlap_requires_explicit_merge"}'});});
  await page.goto("/workspace?id=w");const pane=page.getByRole("region",{name:"処理",exact:true}),view=pane.getByLabel(/の画像操作$/),line=pane.locator("details[class*=ledger] summary");
  await line.click();
  const places=async()=>{const all:Record<string,number[]>={};
    // Each width as it is once the page has come to rest in it.
    for(let width=1440;width>=1060;width-=20){await page.setViewportSize({width,height:900});let last="";await expect.poll(async()=>{const now=JSON.stringify(all[width]=await pane.evaluate(own=>[...own.querySelectorAll("[class*=ledgerRow] button,table")].map(one=>one.getBoundingClientRect()).flatMap(({x,y})=>[Math.round(x),Math.round(y)]))),rests=now===last;last=now;return rests;},{intervals:[60]}).toBe(true);}
    await page.setViewportSize({width:1440,height:900});return all;};
  const before=await places();
  await pane.getByRole("button",{name:"領域を描画",exact:true}).click();const box=(await view.boundingBox())!;for(const [x,y] of [[.3,.3],[.6,.3],[.6,.6]])await page.mouse.click(box.x+box.width*x,box.y+box.height*y);
  await pane.getByRole("button",{name:"描画を保存",exact:true}).click();await expect(line.getByText("更新中").filter({visible:true})).toBeVisible();
  expect(await places()).toEqual(before);
  await line.click();await expect(line.getByText("更新中").filter({visible:true})).toBeInViewport();free();await expect(pane.getByRole("alert").filter({hasText:"重なっています"})).toBeVisible();await expect(line.getByText("更新中").filter({visible:true})).toHaveCount(0);
});

test("a drawing takes its keys from the start and gives the focus back at its end",async({page,context})=>{
  await imageWorkspace(context,page,{pair:true});
  const edits:Record<string,unknown>[]=[],headers=()=>({"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,OPTIONS"});
  const answer=(body:unknown)=>({status:200,headers:headers(),contentType:"application/json",body:JSON.stringify(body)});
  await page.route("**/v1/workspaces/w/current",route=>route.fulfill(answer({})));
  await page.route("**/region-edits",route=>{if(route.request().method()==="POST")edits.push(route.request().postDataJSON());return route.fulfill(answer({job_id:"edit",revision_id:"r2"}));});
  await page.route("**/v1/workspaces/w/jobs",route=>edits.length?route.fulfill(answer([{id:"edit",revision_id:"r2",kind:"analysis",state:"succeeded",created:9,error:null}])):route.fallback());
  await page.goto("/workspace?id=w");
  const pane=page.getByRole("region",{name:"処理",exact:true}),view=pane.getByLabel(/の画像操作$/),draw=pane.getByRole("button",{name:"領域を描画",exact:true}),cancel=pane.getByRole("button",{name:"描画の取り消し",exact:true});
  await pane.getByRole("region",{name:/の測定値$/}).locator("tbody button").first().click();
  // A new outline and one drawn again: Escape at once, by the pointer and by the keyboard.
  for(const name of ["領域を描画","輪郭を再描画"])for(const start of [(button:Locator)=>button.click(),(button:Locator)=>button.press("Enter")]){
    await start(pane.getByRole("button",{name,exact:true}));await expect(cancel).toBeVisible();await expect(view).toBeFocused();
    await page.keyboard.press("Escape");await expect(cancel).toHaveCount(0);await expect(draw).toBeFocused();
  }
  // Enter on one of the drawing's buttons presses that button; it does not save.
  await draw.click();await cancel.press("Enter");await expect(cancel).toHaveCount(0);await expect(draw).toBeFocused();expect(edits).toEqual([]);
  // Its button ends it as well, and the page does not move.
  await draw.click();const scrolled=()=>page.evaluate(()=>[scrollY,...[...document.querySelectorAll("*")].map(node=>node.scrollTop)].reduce((sum,value)=>sum+value,0));
  const before=await scrolled();await cancel.click();await expect(draw).toBeFocused();expect(await scrolled()).toBe(before);
  // An Enter held down past the end of a drawing starts no other one.
  await draw.click();await cancel.focus();await page.keyboard.down("Enter");await expect(draw).toBeFocused();await page.keyboard.down("Enter");await page.keyboard.up("Enter");await expect(cancel).toHaveCount(0);
  // Backspace takes back the last point, and Enter saves, also after the view was changed with its button.
  await draw.click();const box=(await view.boundingBox())!;
  for(const [x,y] of [[.3,.3],[.6,.3],[.6,.6],[.3,.6]])await page.mouse.click(box.x+box.width*x,box.y+box.height*y);
  await page.keyboard.press("Backspace");await pane.getByRole("button",{name:"拡大",exact:true}).click();await page.keyboard.press("Enter");
  await expect.poll(()=>edits.length).toBe(1);expect(edits[0]).toMatchObject({operation:"add"});expect(edits[0].polygon).toHaveLength(3);
  // The researcher is on another control when the save ends: the focus stays there.
  await expect(cancel).toHaveCount(0);await expect(pane.getByRole("button",{name:"拡大",exact:true})).toBeFocused();
  await page.mouse.click(box.x+3,box.y+3);await draw.click();for(const [x,y] of [[.3,.3],[.6,.3],[.6,.6]])await page.mouse.click(box.x+box.width*x,box.y+box.height*y);
  await page.keyboard.press("Enter");await expect.poll(()=>edits.length).toBe(2);await expect(cancel).toHaveCount(0);await expect(draw).toBeFocused();
});

test("a drop of image files adds them as the 画像 button does",async({page,context})=>{
  const fixture=await imageWorkspace(context,page);
  await page.goto("/workspace?id=w");
  const cards=page.locator("[class*=fieldCard]");
  await expect(cards).toHaveCount(2);
  // A drop is refused until the workspace is read, as the button is until then.
  await expect(page.getByRole("complementary",{name:"視野一覧"}).getByRole("button",{name:"画像",exact:true})).toBeEnabled();
  const transfer=await page.evaluateHandle(()=>{const value=new DataTransfer();value.items.add(new File([new Uint8Array([1,2,3])],"A03.czi"));return value;});
  const main=page.locator("main");
  await main.dispatchEvent("dragover",{dataTransfer:transfer});
  await main.dispatchEvent("drop",{dataTransfer:transfer});
  await expect.poll(()=>fixture.service.sent()).toEqual(["A03.czi"]);
  await expect(cards).toHaveCount(3);
  // The added image's nuclei are detected by themselves, as candidates: nothing after this can still raise an error.
  await expect(cards.filter({hasText:"核 2（候補）"})).toHaveCount(1);
  await expect(page.getByRole("dialog",{name:"自分の画像で使う"})).toHaveCount(0);
  await expect(appAlerts(page).filter({hasText:/./})).toHaveCount(0);
  expect(fixture.unexpected).toEqual([]);
});

test("the AI composer opens the AI panel when focused, without the demo's examples",async({page,context})=>{
  const fixture=await imageWorkspace(context,page);
  await page.goto("/workspace?id=w");
  await expect(page.locator("[class*=fieldCard]")).toHaveCount(2);
  await expect(page.getByRole("complementary",{name:"画像解析"})).toHaveCount(0);
  await page.getByLabel("AIへの指示",{exact:true}).click();
  await expect(page.getByRole("complementary",{name:"AI"})).toBeVisible();
  await expect(page.getByLabel("AIへの指示",{exact:true})).toHaveAttribute("placeholder","AIに指示");
  await expect(page.getByRole("group",{name:"指示の例"})).toHaveCount(0);
  expect(fixture.unexpected).toEqual([]);
});

test("before the first proposal after the scope widened, the AI panel asks once what is sent; cancelling sends nothing",async({page,context})=>{
  const fixture=await imageWorkspace(context,page);
  const proposals:string[]=[];
  page.on("request",request=>{if(request.method()==="POST"&&new URL(request.url()).pathname.endsWith("/proposal-drafts"))proposals.push(request.postData()??"");});
  await page.goto("/workspace?id=w");
  await expect(page.locator("[class*=fieldCard]")).toHaveCount(2);
  await page.getByLabel("AIへの指示",{exact:true}).fill("核小体の面積を比べたい");
  await page.getByRole("button",{name:"AIへ送信"}).click();
  const scope=page.getByRole("group",{name:"AIに送る内容の確認"});
  await expect(scope).toContainText("代表的な視野の縮小画像");
  await expect(scope).toContainText("選んだフォルダーの名前と、その中のフォルダー名・ファイル名、実験回と群の名前");
  await scope.getByRole("button",{name:"キャンセル"}).click();
  await expect(scope).toHaveCount(0);
  expect(proposals).toEqual([]);
  // Sending without previews turns the setting off and records the confirmation, so the next request asks no more.
  await page.getByRole("button",{name:"AIへ送信"}).click();
  await page.getByRole("group",{name:"AIに送る内容の確認"}).getByRole("button",{name:"縮小画像なしで送信"}).click();
  expect(await page.evaluate(()=>[localStorage.getItem("cytellect.ai.include-previews"),localStorage.getItem("cytellect.ai.proposal-scope-seen.v3")])).toEqual(["0","1"]);
  expect(fixture.unexpected.filter(route=>!route.includes("proposal")&&!route.includes("analysis-spec"))).toEqual([]);
});

for(const rewritten of [false,true])test(`Enter while the workspace opens ${rewritten?"is taken back by writing on":"says that it waits, and sends once"} (#347)`,async({page,context})=>{
  await imageWorkspace(context,page);await page.addInitScript(()=>localStorage.setItem("cytellect.ai.proposal-scope-seen.v3","1"));
  const proposals:string[]=[];
  page.on("request",request=>{if(request.method()==="POST"&&new URL(request.url()).pathname.endsWith("/proposal-drafts"))proposals.push(request.postDataJSON().goal);});
  let open:()=>void=()=>undefined;const opened=new Promise<void>(resolve=>{open=resolve;});
  await page.route("**/v1/workspaces/w/revisions",async route=>{await opened;await route.fallback();});
  await page.goto("/workspace?id=w");
  const box=page.getByLabel("AIへの指示",{exact:true}),note=page.getByRole("status").filter({hasText:"読み込みが終わりしだい送ります"});
  await expect(page.locator("header").getByRole("status").first()).toContainText("読み込み中");
  await box.fill("核小体の面積を比べたい");await box.press("Enter");await box.press("Enter");await expect(note).toBeVisible();
  if(rewritten){await box.pressSequentially("。");await expect(note).toHaveCount(0);}
  expect(proposals).toEqual([]);open();
  await expect(page.locator("[class*=fieldCard]")).toHaveCount(2);
  if(rewritten)await expect(page.getByRole("button",{name:"AIへ送信"})).toBeEnabled();else await expect.poll(()=>proposals.length).toBe(1);
  await page.waitForTimeout(800);expect(proposals).toEqual(rewritten?[]:["核小体の面積を比べたい"]);await expect(note).toHaveCount(0);
});

for(const incomplete of [false,true])test(`Enter while images are being added waits for them and sends once${incomplete?", also when one of the files gave none":""} (#317)`,async({page,context})=>{
  const {service}=await imageWorkspace(context,page);await page.addInitScript(()=>localStorage.setItem("cytellect.ai.proposal-scope-seen.v3","1"));
  const proposals:string[]=[],cards=page.locator("[class*=fieldCard]");
  page.on("request",request=>{if(request.method()==="POST"&&new URL(request.url()).pathname.endsWith("/proposal-drafts"))proposals.push(request.postDataJSON().goal);});
  await page.goto("/workspace?id=w");await expect(cards).toHaveCount(2);
  service.until=0;await page.getByTestId("file-input").setInputFiles([chosenFile("B01.czi"),chosenFile(incomplete?"broken.czi":"B02.czi")]);
  await expect(page.getByText(/^(ファイルを取り込み中|画像を読み取り中)/)).toBeVisible();
  const box=page.getByLabel("AIへの指示",{exact:true}),waits=page.getByRole("status").filter({hasText:"画像の追加が終わりしだい送ります"});
  await box.fill("核小体の面積を比べたい");await box.press("Enter");await box.press("Enter");
  await expect(waits).toBeVisible();expect(proposals).toEqual([]);
  // The first image is there: the request is about all of them, and waits for the others.
  service.until=1;await expect(cards).toHaveCount(3);await page.waitForTimeout(800);expect(proposals).toEqual([]);await expect(waits).toBeVisible();
  service.until=Infinity;await expect.poll(()=>proposals.length).toBe(1);await expect(cards).toHaveCount(incomplete?3:4);
  await page.waitForTimeout(800);expect(proposals).toEqual(["核小体の面積を比べたい"]);await expect(waits).toHaveCount(0);
});

test("a request that is sent while a dropped folder is still being listed waits for its images",async({page,context})=>{
  await imageWorkspace(context,page);await page.addInitScript(()=>localStorage.setItem("cytellect.ai.proposal-scope-seen.v3","1"));
  const proposals:number[]=[],cards=page.locator("[class*=fieldCard]");
  page.on("request",async request=>{if(request.method()==="POST"&&new URL(request.url()).pathname.endsWith("/proposal-drafts"))proposals.push(await cards.count());});
  await page.goto("/workspace?id=w");await expect(cards).toHaveCount(2);await expect(page.getByRole("button",{name:"フォルダー",exact:true})).toBeEnabled();
  const folder=await dropFolder(page,["B01.czi"]),box=page.getByLabel("AIへの指示",{exact:true});await box.fill("核小体の面積を比べたい");await box.press("Enter");
  await page.waitForTimeout(800);expect(proposals).toEqual([]);
  await folder.list();await expect.poll(()=>proposals).toEqual([3]);
});

for(const slow of [false,true])test(`a request that waits for the images waits for those chosen after it too (#317)${slow?", also when the browser is slow to say who sends them":""}`,async({page,context})=>{
  const {service}=await imageWorkspace(context,page);if(slow)await slowLocks(page);await page.addInitScript(()=>localStorage.setItem("cytellect.ai.proposal-scope-seen.v3","1"));
  const proposals:string[]=[],cards=page.locator("[class*=fieldCard]");
  page.on("request",request=>{if(request.method()==="POST"&&new URL(request.url()).pathname.endsWith("/proposal-drafts"))proposals.push(request.postDataJSON().goal);});
  await page.goto("/workspace?id=w");await expect(cards).toHaveCount(2);
  service.until=0;await page.getByTestId("file-input").setInputFiles([chosenFile("B01.czi")]);
  await expect(page.getByText(/^(ファイルを取り込み中|画像を読み取り中)/)).toBeVisible();
  const box=page.getByLabel("AIへの指示",{exact:true});await box.fill("核小体の面積を比べたい");await box.press("Enter");
  await page.getByTestId("file-input").setInputFiles([chosenFile("C01.czi")]);await expect.poll(()=>service.imports().length).toBe(2);
  service.until=1;await expect(cards).toHaveCount(3);await page.waitForTimeout(800);expect(proposals).toEqual([]);
  service.until=Infinity;await expect.poll(()=>proposals.length).toBe(1);await expect(cards).toHaveCount(4);
  await page.waitForTimeout(800);expect(proposals).toEqual(["核小体の面積を比べたい"]);
});



test("a request that waits for images stays unsent when the researcher stops them (#317)",async({page,context})=>{
  const {service}=await imageWorkspace(context,page);await page.addInitScript(()=>localStorage.setItem("cytellect.ai.proposal-scope-seen.v3","1"));
  const proposals:string[]=[],cards=page.locator("[class*=fieldCard]");
  page.on("request",request=>{if(request.method()==="POST"&&new URL(request.url()).pathname.endsWith("/proposal-drafts"))proposals.push(request.postDataJSON().goal);});
  await page.goto("/workspace?id=w");await expect(cards).toHaveCount(2);
  service.until=1;await page.getByTestId("file-input").setInputFiles([chosenFile("B01.czi"),chosenFile("B02.czi")]);await expect(cards).toHaveCount(3);
  const box=page.getByLabel("AIへの指示",{exact:true});await box.fill("核小体の面積を比べたい");await box.press("Enter");
  await expect(page.getByText("画像の追加が終わりしだい送ります")).toBeVisible();
  await page.getByRole("button",{name:"取り込みを中止",exact:true}).click();
  await expect(page.getByText("画像の追加が終わりしだい送ります")).toHaveCount(0);await page.waitForTimeout(800);
  expect(proposals).toEqual([]);await expect(box).toHaveValue("核小体の面積を比べたい");await expect(cards).toHaveCount(3);
  // Sent again it goes, over the images that are there.
  await box.press("Enter");await expect.poll(()=>proposals).toEqual(["核小体の面積を比べたい"]);
});
test("while the added images are being detected, the confirmation before the first request can be cancelled or sent (#347)",async({page,context})=>{
  await imageWorkspace(context,page);
  const proposals:string[]=[];
  page.on("request",request=>{if(request.method()==="POST"&&new URL(request.url()).pathname.endsWith("/proposal-drafts"))proposals.push(request.postData()??"");});
  // The detection of the added image goes on until the test ends it.
  let finish:()=>void=()=>undefined;const finished=new Promise<void>(resolve=>{finish=resolve;});
  await page.route("**/v1/workspaces/w/runs",async route=>{if(route.request().method()==="POST")await finished;await route.fallback();});
  await page.goto("/workspace?id=w");
  await expect(page.locator("[class*=fieldCard]")).toHaveCount(2);
  await page.getByTestId("file-input").setInputFiles([chosenFile("B01.czi")]);
  const status=page.locator("header").getByRole("status").first();
  await expect(status).toContainText("核を検出中");
  const box=page.getByLabel("AIへの指示",{exact:true}),scope=page.getByRole("group",{name:"AIに送る内容の確認"});
  await box.fill("核小体の面積を比べたい");await box.press("Enter");
  await expect(scope.getByRole("button",{name:"確認して送信"})).toBeEnabled();
  await scope.getByRole("button",{name:"キャンセル"}).click();
  await expect(scope).toHaveCount(0);await expect(box).toHaveValue("核小体の面積を比べたい");
  await expect(status).toContainText("核を検出中");expect(proposals).toEqual([]);
  finish();await expect(status).toHaveText("");
});

test("statistics open on the latest saved comparison, the saved comparisons switch, and ?step= opens a tab",async({page,context})=>{
  const fixture=await imageWorkspace(context,page,{saved:true});
  await page.goto("/workspace?id=w&step=statistics");
  const navigation=page.getByRole("navigation",{name:"作業の切替"});
  await expect(navigation.getByRole("button",{name:"統計",exact:true})).toHaveAttribute("aria-current","page");
  const results=page.getByRole("region",{name:"測定結果の統計解析"});
  const summary=results.getByRole("region",{name:"結果のまとめ"});
  await expect(summary).toContainText("核の平均輝度（NPM1）");
  await expect(results.getByRole("status").filter({hasText:/前の結果|記録した結果/})).toHaveCount(0);
  const switcher=results.getByRole("group",{name:"保存した比較"});
  await expect(switcher.getByRole("button")).toHaveCount(2);
  await switcher.getByRole("button",{name:/面積/}).click();
  await expect(summary).toContainText("核の面積");
  await expect(page.getByRole("complementary",{name:"解析対象"}).getByRole("combobox",{name:"指標",exact:true})).toHaveValue("area_px");
  await expect(results.getByRole("status").filter({hasText:/前の結果|記録した結果/})).toHaveCount(0);
  // A figure link opens the figure tab on the latest saved figure.
  await page.goto("/workspace?id=w&step=figure");
  await expect(navigation.getByRole("button",{name:"グラフ",exact:true})).toHaveAttribute("aria-current","page");
  await expect(page.getByRole("combobox",{name:"保存した図"})).toHaveValue("saved-mean");
  await expect(page.getByText("Saved figure saved-mean",{exact:true})).toBeVisible();
  expect(fixture.unexpected).toEqual([]);
});

test("the names of tables and results of brightness say how the images were read, those of an area do not",async({page,context})=>{
  const fixture=await imageWorkspace(context,page,{saved:true,read:"Z 14 枚の合計"});
  await page.goto("/workspace?id=w");
  await expect(page.getByRole("heading",{name:"核ごと · すべての染色（Z 14 枚の合計）",exact:true})).toBeVisible();
  await expect(page.getByText("読み方：Z 14 枚の合計：明るさは合計、輪郭は最大値")).toBeVisible();
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"統計",exact:true}).click();
  const results=page.getByRole("region",{name:"測定結果の統計解析"}),summary=results.getByRole("region",{name:"結果のまとめ"});
  await expect(summary).toContainText("核の平均輝度（NPM1、Z 14 枚の合計）");
  await results.getByRole("group",{name:"保存した比較"}).getByRole("button",{name:/面積/}).click();
  await expect(summary).toContainText("核の面積");await expect(summary).not.toContainText("Z 14 枚");
  expect(fixture.unexpected).toEqual([]);
});

// The AI covers neither the figure nor the settings of 統計 and グラフ (#347): a column of its own, shared with 設定 until both fit.
for(const [width,height] of [[1366,768],[1440,900],[1920,1080]] as const)test(`the AI stands beside the results at ${width} px`,async({page,context})=>{
  await imageWorkspace(context,page,{saved:true});await page.setViewportSize({width,height});
  await page.goto("/workspace?id=w&step=statistics");
  const box=async(locator:Locator)=>{const value=(await locator.boundingBox())!;return {left:value.x,right:value.x+value.width};};
  const ai=page.getByRole("complementary",{name:"AI",exact:true}),switches=page.getByRole("group",{name:"右の列の切替"});
  for(const [view,name] of [["統計","測定結果の統計解析"],["グラフ","図の作成・保存"]] as const){
    await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:view,exact:true}).click();
    const results=page.getByRole("region",{name}),settings=results.getByRole("heading",{level:2});
    const figure=view==="統計"?results.getByRole("img",{name:"保存された解析結果のグラフ"}):results.getByText(/^Saved figure/);
    await expect(settings).toBeVisible();await expect(figure).toBeVisible();
    await page.getByRole("button",{name:"AIの会話を開く"}).click();await expect(ai).toBeVisible();
    const panel=await box(ai);
    expect(panel.right).toBeLessThanOrEqual(width);expect((await box(results)).right).toBeLessThanOrEqual(panel.left);expect((await box(figure)).right).toBeLessThanOrEqual(panel.left);
    if(width>=1700){await expect(settings).toBeVisible();await expect(switches).toHaveCount(0);await page.getByRole("button",{name:"パネルを閉じる"}).click();continue;}
    await expect(settings).toBeHidden();
    await switches.getByRole("button",{name:"設定",exact:true}).click();await expect(ai).toHaveCount(0);await expect(settings).toBeVisible();
    await switches.getByRole("button",{name:"AI",exact:true}).click();await expect(ai).toBeVisible();await switches.getByRole("button",{name:"設定",exact:true}).click();
  }
  // The table of a CSV has the same columns.
  await page.getByRole("button",{name:"CSV の数値表を解析"}).click();
  const csv=page.getByRole("region",{name:"数値表の統計解析"}),heading=csv.getByRole("heading",{level:2});await expect(heading).toBeVisible();
  await page.getByRole("button",{name:"AIの会話を開く"}).click();await expect(ai).toBeVisible();
  expect((await box(csv)).right).toBeLessThanOrEqual((await box(ai)).left);
  if(width>=1700)await expect(heading).toBeVisible();
  else{await expect(heading).toBeHidden();await switches.getByRole("button",{name:"設定",exact:true}).click();await expect(heading).toBeVisible();}
});

test("a discussion is sent the summary the screen shows and starts from the first request that was run (#347)",async({page,context})=>{
  const fixture=await imageWorkspace(context,page,{saved:true});
  // The conversation as the API keeps it, so another PC starts from the same purpose. A later request for a figure is none.
  const message=(id:string,created:number,text:string,effect:string)=>({id,field_id:null,created,text,state:"answered",reply:"",applicable:true,reasons:[],stage:null,effect});
  await page.route("**/v1/workspaces/w/assistant-messages",route=>route.fulfill({contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},
    body:JSON.stringify({messages:[message("m0",1,"何ができる？","none"),message("m1",2,"NPM1 の核小体への局在が処理で変わるかを確かめる","run"),message("m2",3,"細胞の画像も並べて、論文の図にして","settings"),message("m3",4,"核小体の数も測って","run")]})}));
  await page.goto("/workspace?id=w&step=statistics");
  const results=page.getByRole("region",{name:"測定結果の統計解析"});
  const heading=await results.getByRole("region",{name:"結果のまとめ"}).getByRole("heading",{level:3}).innerText();
  const panel=results.getByRole("region",{name:"考察"});
  await expect(panel.getByRole("textbox",{name:"実験の目的（任意）"})).toHaveValue("NPM1 の核小体への局在が処理で変わるかを確かめる");
  await panel.getByRole("button",{name:"考察を生成"}).click();
  // The draft is shown as written, with no note added to it (plan §8).
  await expect(panel).toContainText("検定は行っていないため、有意差の有無はこの結果からは言えない。");
  expect(fixture.discussions).toHaveLength(1);
  const [sent]=fixture.discussions as [{summary:{heading:string;points:string[]};experiment:{purpose:string}}];
  expect(sent.summary.heading).toBe(heading);
  expect(sent.summary.points.length).toBeGreaterThan(0);
  expect(sent.experiment.purpose).toBe("NPM1 の核小体への局在が処理で変わるかを確かめる");
  // What the researcher writes over it stays on this PC, also when they clear it.
  await results.getByRole("group",{name:"保存した比較"}).getByRole("button",{name:/面積/}).click();
  const purpose=panel.getByRole("textbox",{name:"実験の目的（任意）"});
  await purpose.fill("転写の阻害で核小体が縮むか");await page.reload();await expect(purpose).toHaveValue("転写の阻害で核小体が縮むか");
  expect(fixture.unexpected).toEqual([]);
});

test("unconfigured AI explains setup beside disabled actions without sending a request",async({page,context})=>{
  const fixture=await imageWorkspace(context,page,{saved:true,aiState:"unconfigured"});
  await page.goto("/workspace?id=w&step=statistics");
  const panel=page.getByRole("region",{name:"考察",exact:true});
  await expect(panel).toContainText("AI は未設定");
  await expect(panel.getByRole("button",{name:"考察を生成"})).toBeDisabled();
  await expect(page.getByRole("textbox",{name:"AIへの指示"})).toBeDisabled();
  await page.getByRole("button",{name:"AI の設定",exact:true}).click();
  const settings=page.getByRole("complementary",{name:"AI",exact:true}).locator("details").filter({has:page.locator("summary").filter({hasText:/^AI の設定$/})});
  await settings.getByText("AI の設定",{exact:true}).click();
  await expect(settings).toContainText("Docker・開発環境");
  await expect(settings).toContainText("送信内容：保存済みの結果");
  await expect(settings.getByRole("checkbox")).toBeChecked();
  await settings.getByRole("checkbox").uncheck();
  expect(await page.evaluate(()=>localStorage.getItem("cytellect.ai.include-previews"))).toBe("0");
  expect(fixture.discussions).toHaveLength(0);
  expect(fixture.unexpected).toEqual([]);
});

test("a recalculated comparison keeps the previous discussion separate and generates once on request",async({page,context})=>{
  const fixture=await imageWorkspace(context,page,{saved:true,previous:true});
  await page.goto("/workspace?id=w&step=statistics");
  const previous=page.getByRole("region",{name:"前の結果の考察",exact:true});
  const current=page.getByRole("region",{name:"考察",exact:true});
  await expect(previous).toContainText("前回の結果に対する解釈。");
  await expect(current.getByRole("button",{name:"考察を生成"})).toBeEnabled();
  expect(fixture.discussions).toHaveLength(0);
  await current.getByRole("button",{name:"考察を生成"}).click();
  await expect(current).toContainText("検定は行っていないため");
  expect(fixture.discussions).toHaveLength(1);
  expect(fixture.unexpected).toEqual([]);
});

test("service compatibility is checked only on request and an incompatible service disables sending",async({page,context})=>{
  const fixture=await imageWorkspace(context,page,{saved:true,serviceCheck:"incompatible"});
  await page.goto("/workspace?id=w&step=statistics");
  const instruction=page.getByRole("textbox",{name:"AIへの指示"});
  await expect(instruction).toBeEnabled();
  await instruction.click();
  const settings=page.getByRole("complementary",{name:"AI",exact:true}).locator("details").filter({has:page.locator("summary").filter({hasText:/^AI の設定$/})});
  await settings.getByText("AI の設定",{exact:true}).click();
  expect(fixture.checks).toEqual([]);
  await settings.getByRole("button",{name:"サービスの対応を確認"}).click();
  await expect(settings).toContainText("このアプリに対応していません");
  await expect(instruction).toBeDisabled();
  await expect(page.getByRole("region",{name:"考察",exact:true}).getByRole("button",{name:"考察を生成"})).toBeDisabled();
  expect(fixture.checks).toEqual([{}]);
  expect(fixture.discussions).toEqual([]);
  expect(fixture.unexpected).toEqual([]);
});

test("an answer's kind of request only chooses the actions: a question shows choices, a run request its targets, and neither changes or runs anything (#284 W7)",async({context,page})=>{
  await context.addInitScript(()=>localStorage.setItem("cytellect.ai.proposal-scope-seen.v3","1"));
  const requests:Array<{goal:string}>=[],changes:string[]=[];
  const headers=()=>({"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true",
    "Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PATCH,OPTIONS"});
  const base={channels:[],metrics:[],statistics:{kind:"descriptive",test:null,omnibus:null,association:null},figures:[],missing_information:[],reference_ids:[]};
  const answers=[
    {draft:{...base,recipe:"none",rationale:"チャンネルは DAPI と NPM1 の 2 つである。",intent:"answer",answer:"チャンネルは DAPI と NPM1 の 2 つである。",
      choices:[{question:"核染色のチャンネル",options:["核染色は DAPI","核染色は NPM1"]}]},reply:"チャンネルは DAPI と NPM1 の 2 つである。",applicable:null},
    {draft:{...base,recipe:"nuclear-intensity",rationale:"DAPI で核を検出し、全視野の核を数える。",intent:"run",scope:"all",answer:"DAPI で核を検出し、全視野の核を数える。",
      processing:{version:"1.0.0",nuclei:{channel:"ch1",detection_max_side_px:null,detector:{engine:"fiji-stardist-2d",model:"Versatile (fluorescent nuclei)",probability:.5,nms:.3,percentile_low:1,percentile_high:99.8}},nucleoli:null,signal:null}},
      reply:"DAPI で核を検出し、全視野の核を数える。",applicable:true}];
  const messages:Array<Record<string,unknown>>=[];
  await page.route("**/v1/workspaces/w/assistant-messages",async route=>{
    if(route.request().method()==="OPTIONS")return route.fulfill({status:204,headers:headers()});
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify({messages})});
  });
  await page.route("**/v1/workspaces/w/proposal-drafts",async route=>{
    if(route.request().method()==="OPTIONS")return route.fulfill({status:204,headers:headers()});
    const body=route.request().postDataJSON();requests.push(body);
    const answer=answers[Math.min(requests.length-1,answers.length-1)];
    const message={id:`m${requests.length}`,field_id:"f1",created:requests.length,text:body.goal,state:"answered",reply:answer.reply,applicable:answer.applicable,reasons:[],stage:null,effect:"none"};
    messages.push(message);
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify({
      proposal:{draft:answer.draft,needs_confirmation:[]},channels:[{token:"ch1",channel_id:"c1",label:"DAPI"},{token:"ch2",channel_id:"c2",label:"NPM1"}],message,
      fields:[{token:"f1",field_id:"f1"},{token:"f2",field_id:"f2"}]})});
  });
  const fixture=await imageWorkspace(context,page);
  // Anything that would change the workspace or start an analysis is counted.
  page.on("request",request=>{const path=new URL(request.url()).pathname;
    if(["POST","PUT","PATCH","DELETE"].includes(request.method())&&/\/(runs|jobs|selection|channel-assignments|assistant-messages\/[^/]+)$/.test(path))changes.push(`${request.method()} ${path}`);});
  await page.goto("/workspace?id=w");
  const input=page.getByRole("textbox",{name:"AIへの指示"}),send=page.getByRole("button",{name:"AIへ送信",exact:true});
  await input.fill("この画像のチャンネルは？ まだ測らないで");await send.click();
  const conversation=page.getByRole("list",{name:"AI との会話"});
  const first=conversation.getByRole("listitem").filter({hasText:"この画像のチャンネルは？"});
  await expect(first.getByText("チャンネルは DAPI と NPM1 の 2 つである。",{exact:true})).toBeVisible();
  // A question: its answer and the item to confirm; nothing to apply, run or send again.
  const choices=first.getByRole("group",{name:"核染色のチャンネル"});
  await expect(choices.getByRole("button")).toHaveText(["核染色は DAPI","核染色は NPM1"]);
  for(const name of ["設定を適用","適用して試行","適用して実行","再送"])await expect(first.getByRole("button",{name,exact:true})).toHaveCount(0);
  // Choosing an option sends it as the next message (Issue priority 8).
  await choices.getByRole("button",{name:"核染色は DAPI",exact:true}).click();
  await expect.poll(()=>requests.map(value=>value.goal)).toEqual(["この画像のチャンネルは？ まだ測らないで","核染色は DAPI"]);
  // A run request: its target fields and 「適用して実行」; the answer alone starts nothing.
  const second=conversation.getByRole("listitem").filter({hasText:"DAPI で核を検出し"});
  await expect(second.getByText("対象：全視野 · 2 視野",{exact:true})).toBeVisible();
  await expect(second.getByRole("button",{name:"適用して実行",exact:true})).toBeEnabled();
  await expect(second.getByRole("button",{name:"設定を適用",exact:true})).toHaveCount(0);
  expect(changes).toEqual([]);
  expect(fixture.unexpected).toEqual([]);
});

test("a run request applied before any statistics were saved keeps the page and starts its run (#338)",async({context,page})=>{
  await context.addInitScript(()=>localStorage.setItem("cytellect.ai.proposal-scope-seen.v3","1"));
  const pageErrors:string[]=[],runs:Array<{target:string}>=[];page.on("pageerror",error=>pageErrors.push(error.message));
  const headers=()=>({"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true",
    "Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,PATCH,OPTIONS"});
  // The saved design holds groups and runs but no statistics, as right after the first images are added.
  const fixture=await imageWorkspace(context,page,{pair:true});
  let stored:{version:number;spec:unknown}|null=null;
  await page.route("**/v1/workspaces/w/analysis-spec",async route=>{
    // The API answers with its defaults for what the statistics leave out.
    if(route.request().method()==="PUT"){const spec=route.request().postDataJSON().spec;
      stored={version:(stored?.version??1)+1,spec:{...spec,statistics:{design:"independent",unit_definition:"",pairing_basis:"",comparisons:[],field_metadata:{},...spec.statistics}}};}
    if(!stored||route.request().method()==="OPTIONS")return route.fallback();
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify(stored)});
  });
  const reply="NPM1 の領域を核小体として、全視野の面積割合を比べる。";
  const draft={channels:[],metrics:[{metric:"nucleolar_area_fraction",channel:null,region:"nucleoplasm"}],statistics:{kind:"comparison",test:"paired-t",omnibus:null,association:null},figures:[],missing_information:[],reference_ids:[],
    recipe:"nuclear-intensity",rationale:reply,intent:"run",scope:"all",answer:reply,
    processing:{version:"1.0.0",nuclei:{channel:"ch1",detection_max_side_px:null,detector:{engine:"fiji-stardist-2d",model:"Versatile (fluorescent nuclei)",probability:.5,nms:.3,percentile_low:1,percentile_high:99.8}},nucleoli:{channel:"ch2",detector:{engine:"cytellect-nucleolar-v2",protocol_version:"2.1.0",source:"marker",smoothing_sigma_px:.7,rim_exclusion_px:4,relative_threshold:.7,marker_fraction:.4,background_radius_px:20,minimum_area_px:7,maximum_area_px:null,minimum_solidity:.5}},signal:null}};
  const message={id:"m1",field_id:"f1",created:1,text:"核小体の面積割合を比べて",state:"answered",reply,applicable:true,reasons:[],stage:null,effect:"none"};
  await page.route("**/v1/workspaces/w/assistant-messages**",async route=>{
    if(route.request().method()==="OPTIONS")return route.fulfill({status:204,headers:headers()});
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify(route.request().method()==="GET"?{messages:[]}:{...message,effect:"run"})});
  });
  await page.route("**/v1/workspaces/w/proposal-drafts",async route=>{
    if(route.request().method()==="OPTIONS")return route.fulfill({status:204,headers:headers()});
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify({proposal:{draft,needs_confirmation:[]},
      channels:[{token:"ch1",channel_id:"c1",label:"DAPI"},{token:"ch2",channel_id:"c2",label:"NPM1"}],message,fields:[{token:"f1",field_id:"f1"},{token:"f2",field_id:"f2"}]})});
  });
  await page.route("**/v1/workspaces/w/runs",async route=>{
    if(route.request().method()!=="POST")return route.fallback();
    runs.push(route.request().postDataJSON());await route.fulfill({status:409,headers:headers(),contentType:"application/json",body:JSON.stringify({detail:"analysis_spec_changed"})});
  });
  await page.goto("/workspace?id=w");
  await page.getByRole("textbox",{name:"AIへの指示"}).fill("核小体の面積割合を比べて");await page.getByRole("button",{name:"AIへ送信",exact:true}).click();
  await page.getByRole("list",{name:"AI との会話"}).getByRole("button",{name:"適用して実行",exact:true}).click();
  await expect.poll(()=>runs.length).toBe(1);
  await expect(page.getByRole("navigation",{name:"作業の切替"})).toBeVisible();
  // The comparison still pairs the runs of the design: the answer named the method alone.
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"統計",exact:true}).click();
  await expect(page.getByRole("region",{name:"測定結果の統計解析"}).getByRole("combobox",{name:"対応",exact:true})).toHaveValue("paired");
  expect(pageErrors).toEqual([]);
  expect(fixture.unexpected).toEqual([]);
});

test("a resend from a browser that has not confirmed the scope asks what is sent before it sends (requirement L03)",async({context,page})=>{
  const requests:Array<{goal:string;message_id?:string}>=[];
  const headers=()=>({"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true",
    "Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PATCH,OPTIONS"});
  // The conversation is kept by the API; the confirmation is kept by this browser. Another browser opens the
  // conversation without having confirmed.
  const restored={id:"m1",field_id:"f1",created:1,text:"核を数えて",state:"answered",reply:"DAPI で核を検出する。",applicable:true,reasons:[],stage:null,effect:"none"};
  await page.route("**/v1/workspaces/w/assistant-messages",async route=>{
    if(route.request().method()==="OPTIONS")return route.fulfill({status:204,headers:headers()});
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify({messages:[restored]})});
  });
  await page.route("**/v1/workspaces/w/proposal-drafts",async route=>{
    if(route.request().method()==="OPTIONS")return route.fulfill({status:204,headers:headers()});
    requests.push(route.request().postDataJSON());
    await route.fulfill({status:503,headers:headers(),contentType:"application/json",body:JSON.stringify({detail:"proposal_service_unavailable"})});
  });
  await imageWorkspace(context,page);
  await page.goto("/workspace?id=w");
  await page.getByRole("textbox",{name:"AIへの指示"}).click();
  const conversation=page.getByRole("list",{name:"AI との会話"});
  await conversation.getByRole("button",{name:"再送",exact:true}).click();
  // Fetching a recorded answer again may call the model: confirmed first, like an unfinished request.
  const again=page.getByRole("group",{name:"AIへの再送の確認"});
  await expect(again).toContainText("記録済みの回答の取り直し。再送は課金の対象になり得ます。");
  await again.getByRole("button",{name:"再送",exact:true}).click();
  const scope=page.getByRole("group",{name:"AIに送る内容の確認"});
  await expect(scope).toContainText("選んだフォルダーの名前と、その中のフォルダー名・ファイル名");
  expect(requests).toEqual([]);
  await scope.getByRole("button",{name:"確認して送信",exact:true}).click();
  await expect.poll(()=>requests.length).toBe(1);
  // The same message is sent again, not a new one.
  expect(requests[0]).toMatchObject({goal:"核を数えて",message_id:"m1"});
});

test("the newest message of a long conversation and a confirmation are in view without scrolling (#284 W2)",async({context,page})=>{
  const headers=()=>({"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true",
    "Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PATCH,OPTIONS"});
  // An answer of many paragraphs, as the model writes them, then a later request whose answer was never received.
  const long=Array.from({length:40},(_,index)=>`段落 ${index+1}：記録されたチャンネルと染色の説明。`).join("\n");
  const restored=[{id:"m1",field_id:"f1",created:1,text:"この画像で何が測れる？",state:"answered",reply:long,applicable:null,reasons:[],stage:null,effect:"none"},
    {id:"m2",field_id:"f1",created:2,text:"核の面積を測りたい",state:"failed",reply:null,applicable:null,reasons:["proposal_service_unavailable"],stage:null,effect:"none"}];
  await page.route("**/v1/workspaces/w/assistant-messages",async route=>{
    if(route.request().method()==="OPTIONS")return route.fulfill({status:204,headers:headers()});
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify({messages:restored})});
  });
  await imageWorkspace(context,page);
  await page.goto("/workspace?id=w");
  await page.getByRole("textbox",{name:"AIへの指示"}).click();
  const conversation=page.getByRole("list",{name:"AI との会話"});
  const newest=conversation.getByRole("listitem").filter({hasText:"核の面積を測りたい"});
  // The panel opens on the newest message: its request, state and action, not the top of the earlier answer.
  await expect(newest.getByText("核の面積を測りたい",{exact:true})).toBeInViewport();
  await expect(newest.getByText("状態：失敗",{exact:true})).toBeInViewport();
  // An earlier answer reads as its conclusion; the rest of it is folded under 「詳細」 (#317 B4), not spread above.
  await expect(conversation.getByText("段落 2：記録されたチャンネルと染色の説明。",{exact:true})).toBeHidden();
  // The confirmation sits above the conversation and comes into view when it opens.
  await newest.getByRole("button",{name:"再送",exact:true}).click();
  await expect(page.getByRole("group",{name:/^AI(への再送|に送る内容)の確認$/})).toBeInViewport();
});

test("a resend confirmed above the conversation is answered in view; cancelling returns the focus (#284 W2)",async({context,page})=>{
  await context.addInitScript(()=>localStorage.setItem("cytellect.ai.proposal-scope-seen.v3","1"));
  const headers=()=>({"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true",
    "Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PATCH,OPTIONS"});
  const long=(word:string)=>Array.from({length:40},(_,index)=>`${word} ${index+1}：記録されたチャンネルと染色の説明。`).join("\n");
  // A long answer, a request that failed, another long answer and a last request that failed: the last and the
  // earlier failed message (in the middle of the conversation, out of view from its top) are both sent again.
  const messages:Array<Record<string,unknown>>=[
    {id:"m0",field_id:"f1",created:1,text:"チャンネルは何？",state:"answered",reply:long("段落"),applicable:null,reasons:[],stage:null,effect:"none"},
    {id:"m1",field_id:"f1",created:2,text:"この画像で何が測れる？",state:"failed",reply:null,applicable:null,reasons:["proposal_service_unavailable"],stage:null,effect:"none"},
    {id:"m2",field_id:"f1",created:3,text:"染色は何？",state:"answered",reply:long("記述"),applicable:null,reasons:[],stage:null,effect:"none"},
    {id:"m3",field_id:"f1",created:4,text:"核の面積を測りたい",state:"failed",reply:null,applicable:null,reasons:["proposal_service_unavailable"],stage:null,effect:"none"}];
  const draft={channels:[],metrics:[],statistics:{kind:"descriptive",test:null,omnibus:null,association:null},figures:[],missing_information:[],reference_ids:[],
    recipe:"none",rationale:"回答。",intent:"answer",answer:"回答。",choices:[]};
  const sent:string[]=[];
  await page.route("**/v1/workspaces/w/assistant-messages",async route=>{
    if(route.request().method()==="OPTIONS")return route.fulfill({status:204,headers:headers()});
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify({messages})});
  });
  await page.route("**/v1/workspaces/w/proposal-drafts",async route=>{
    if(route.request().method()==="OPTIONS")return route.fulfill({status:204,headers:headers()});
    const id=route.request().postDataJSON().message_id as string,index=messages.findIndex(item=>item.id===id);sent.push(id);
    const message={...messages[index],state:"answered",reply:long(`回答 ${id}`),reasons:[]};messages[index]=message;
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify({proposal:{draft,needs_confirmation:[]},
      channels:[{token:"ch1",channel_id:"c1",label:"DAPI"},{token:"ch2",channel_id:"c2",label:"NPM1"}],message,fields:[{token:"f1",field_id:"f1"},{token:"f2",field_id:"f2"}]})});
  });
  await imageWorkspace(context,page);
  await page.goto("/workspace?id=w");
  await page.getByRole("textbox",{name:"AIへの指示"}).click();
  const conversation=page.getByRole("list",{name:"AI との会話"}),items=conversation.getByRole("listitem");
  const again=page.getByRole("group",{name:"AIへの再送の確認"});
  const last=items.filter({hasText:"核の面積を測りたい"}),resend=last.getByRole("button",{name:"再送",exact:true});
  // Cancelling the confirmation gives the focus back to the 「再送」 that opened it.
  await expect(resend).toBeEnabled();
  await resend.focus();await page.keyboard.press("Enter");
  await expect(again).toBeFocused();
  await again.getByRole("button",{name:"キャンセル",exact:true}).click();
  await expect(resend).toBeFocused();
  // The last message, sent again: its answer arrives where it can be read, though the confirmation had moved the panel up.
  await resend.click();
  await expect(again).toBeInViewport();
  await again.getByRole("button",{name:"再送",exact:true}).click();
  await expect(last).toHaveAttribute("data-state","answered");
  await expect(last.getByText("核の面積を測りたい",{exact:true})).toBeInViewport();
  await expect(last.getByText("回答 m3 1：記録されたチャンネルと染色の説明。",{exact:true})).toBeInViewport();
  // An earlier message, sent again: the panel shows that message, not the newest one.
  const first=items.filter({hasText:"この画像で何が測れる？"});
  await first.getByRole("button",{name:"再送",exact:true}).click();
  await again.getByRole("button",{name:"再送",exact:true}).click();
  await expect(first).toHaveAttribute("data-state","answered");
  await expect(first.getByText("回答 m1 1：記録されたチャンネルと染色の説明。",{exact:true})).toBeInViewport();
  expect(sent).toEqual(["m3","m1"]);
});

/** The AI stopped by a limit or by the operator's check (docs/drafts/cost-controls/plan.md, section 6.4): the first
 * instruction is refused as the local API reports the relay's refusal, and the API records the message as failed with
 * that code; later instructions are answered. No model is called. */
async function refusedOnce(context:BrowserContext,page:Page,refusal:{status:number;detail:unknown;code:string}){
  await context.addInitScript(()=>localStorage.setItem("cytellect.ai.proposal-scope-seen.v3","1"));
  const headers=()=>({"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true",
    "Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PATCH,OPTIONS"});
  const requests:string[]=[],messages:Array<Record<string,unknown>>=[],errors:string[]=[];
  const draft={channels:[],metrics:[],statistics:{kind:"descriptive",test:null,omnibus:null,association:null},figures:[],missing_information:[],reference_ids:[],
    recipe:"none",rationale:"回答。",intent:"answer",answer:"回答。",choices:[]};
  await page.route("**/v1/workspaces/w/assistant-messages",async route=>{
    if(route.request().method()==="OPTIONS")return route.fulfill({status:204,headers:headers()});
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify({messages})});
  });
  await page.route("**/v1/workspaces/w/proposal-drafts",async route=>{
    if(route.request().method()==="OPTIONS")return route.fulfill({status:204,headers:headers()});
    const goal=route.request().postDataJSON().goal as string;requests.push(goal);
    const base={id:`m${requests.length}`,field_id:"f1",created:requests.length,text:goal,applicable:null,effect:"none"};
    if(requests.length===1){messages.push({...base,state:"failed",reply:null,reasons:[refusal.code],stage:"service"});
      return route.fulfill({status:refusal.status,headers:headers(),contentType:"application/json",body:JSON.stringify({detail:refusal.detail})});}
    const message={...base,state:"answered",reply:"回答。",reasons:[],stage:null};messages.push(message);
    await route.fulfill({headers:headers(),contentType:"application/json",body:JSON.stringify({proposal:{draft,needs_confirmation:[]},
      channels:[{token:"ch1",channel_id:"c1",label:"DAPI"},{token:"ch2",channel_id:"c2",label:"NPM1"}],message,fields:[{token:"f1",field_id:"f1"},{token:"f2",field_id:"f2"}]})});
  });
  const fixture=await imageWorkspace(context,page);
  page.on("pageerror",error=>errors.push(error.message));
  await page.goto("/workspace?id=w");
  const input=page.getByRole("textbox",{name:"AIへの指示"}),send=page.getByRole("button",{name:"AIへ送信",exact:true});
  await input.fill("核の面積を測りたい");await send.click();
  await expect.poll(()=>requests.length).toBe(1);
  return {fixture,errors,requests,input,send,conversation:page.getByRole("list",{name:"AI との会話"})};
}

test.describe("an AI stopped by a limit says why under the message and, above, when it resumes",()=>{
  // Dates are shown in the PC's time zone; fix it so the expected text is stable.
  test.use({timezoneId:"Asia/Tokyo"});
  const local="このPCでの解析は続けて使えます。";
  const cases=[
    {name:"allowance",title:"this device's allowance used up names the day it resumes",status:429,code:"proposal_allowance_exhausted",
      detail:{code:"proposal_allowance_exhausted",resets_at:"2027-01-01T00:00:00Z"},reason:"今月の AI の利用枠の使い切り",
      alert:`この端末の今月の AI（解析提案・考察）の利用枠を使い切りました。1月1日から再び使えます。${local}`},
    {name:"service-budget",title:"the service-wide budget names the day it resumes",status:429,code:"proposal_service_budget_exhausted",
      detail:{code:"proposal_service_budget_exhausted",resets_at:"2027-01-01T00:00:00Z"},reason:"サービス全体の今月の AI の上限",
      alert:`今月は、サービス全体で AI（解析提案・考察）の利用が上限に達しました。1月1日から再び使えます。${local}`},
    {name:"rate-limited",title:"too many requests in a short time names the minutes to wait",status:429,code:"proposal_rate_limited",
      detail:{code:"proposal_rate_limited",retry_after_seconds:125},reason:"短い時間の依頼の集中",
      alert:"AI への依頼が短い時間に続いています。3 分後にもう一度送ってください。"},
    {name:"older-relay",title:"an older relay's limit keeps today's message",status:429,code:"proposal_quota_exhausted",
      detail:"proposal_quota_exhausted",reason:"今月の利用の上限",
      alert:`今月の AI（解析提案・考察）の利用上限に達しました。上限は毎月リセットされます。${local}`},
    {name:"incident",title:"the operator's check says the AI is stopped",status:503,code:"proposal_budget_reconciliation_required",
      detail:"proposal_budget_reconciliation_required",reason:"AI の点検による停止",
      alert:`AI（解析提案・考察）は点検のため止まっています。${local}`},
  ];
  for(const item of cases)test(item.title,async({context,page})=>{
    const {fixture,errors,conversation,input,send}=await refusedOnce(context,page,item);
    // Under the message: its state and the short reason, with the code.
    const message=conversation.getByRole("listitem").filter({hasText:"核の面積を測りたい"});
    await expect(message.getByText("状態：失敗",{exact:true})).toBeVisible();
    await expect(message.getByRole("list",{name:"失敗の理由"}).getByRole("listitem")).toHaveText(`${item.reason} ${item.code}`);
    // Above the workspace: why the AI stopped and when it resumes; analysis on this PC goes on.
    const alert=appAlerts(page);
    await expect(alert).toHaveCount(1);
    await expect(alert).toContainText(item.alert);
    // A stopped AI is not something a reload fixes: the notice is closed instead.
    await expect(alert.getByRole("button",{name:"保存状態を再読み込み",exact:true})).toHaveCount(0);
    await expect(alert.getByRole("button",{name:"案内を閉じる",exact:true})).toBeVisible();
    // The next answered instruction removes the alert.
    await input.fill("核を数えて");await send.click();
    await expect(conversation.getByRole("listitem").filter({hasText:"核を数えて"})).toHaveAttribute("data-state","answered");
    await expect(alert).toHaveCount(0);
    expect(errors).toEqual([]);
    expect(fixture.unexpected).toEqual([]);
  });
});
