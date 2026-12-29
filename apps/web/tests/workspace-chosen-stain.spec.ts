import {expect,test,type BrowserContext,type Page} from "@playwright/test";
import {aiReadFixture} from "./ai-read-fixture";
import {noImports} from "./import-service";
import {lightReads} from "./light-reads";
import {nucleusTableFixture} from "./nucleus-table-fixture";

/** Images of two days, whose channels show other things under the same IDs, or one stain under other IDs: `ids` as the service answers. */
type Colour={channel_id:string;label:string;stain:string|null;nuclear:boolean;ids:Record<string,string>};
type Day=Record<string,{nuclear:string;channels:Record<string,string|null>}>;
const SETS:Array<{name:string;days:Day;colours:Colour[]}>=[
  {name:"two antibodies, each on days of its own",days:{f1:{nuclear:"c1",channels:{c1:"DAPI",c2:"NPM1抗体"}},f2:{nuclear:"c1",channels:{c1:"DAPI",c3:"抗FBL抗体"}}},colours:[
    {channel_id:"c1",label:"DAPI",stain:"DAPI",nuclear:true,ids:{f1:"c1",f2:"c1"}},{channel_id:"c2",label:"NPM1抗体",stain:"NPM1抗体",nuclear:false,ids:{f1:"c2"}},{channel_id:"c3",label:"抗FBL抗体",stain:"抗FBL抗体",nuclear:false,ids:{f2:"c3"}}]},
  {name:"numbers on one day and names on another",days:{f1:{nuclear:"ch1",channels:{ch1:"CH1",ch2:"CH2"}},f2:{nuclear:"dapi",channels:{edu:"EdU",dapi:"DAPI"}}},colours:[
    {channel_id:"dapi",label:"DAPI",stain:"DAPI",nuclear:true,ids:{f1:"ch1",f2:"dapi"}},{channel_id:"ch2",label:"CH2",stain:"CH2",nuclear:false,ids:{f1:"ch2"}},{channel_id:"edu",label:"EdU",stain:"EdU",nuclear:false,ids:{f2:"edu"}}]},
  {name:"two colours that were swapped on one day",days:{f1:{nuclear:"ch2",channels:{ch1:"CH1",ch2:"CH2"}},f2:{nuclear:"ch1",channels:{ch1:"CH1",ch2:"CH2"}}},colours:[
    {channel_id:"ch1",label:"CH1",stain:"CH1",nuclear:true,ids:{f1:"ch2",f2:"ch1"}},{channel_id:"ch2",label:"CH2",stain:"CH2",nuclear:false,ids:{f2:"ch2"}}]},
];

async function workspace(context:BrowserContext,page:Page,days:Day,colours:Colour[],experiment?:Record<string,unknown>){
  const ids=Object.keys(days),unexpected:string[]=[],asked:Array<string|null>=[];
  const channels=(id:string)=>Object.entries(days[id].channels).map(([channel_id,stain])=>({channel_id,label:stain??channel_id,stain,identity_source:"filename"}));
  const revisions=ids.map((id,at)=>({id:`r${id}`,state:"succeeded",created:at+1,config:{recipe:{id:"region-2d",version:"1.7.0",source:"stardist_nuclear",region_set_id:"nuclei",label:"核",defining_channel_id:days[id].nuclear,nuclear_role_source:"recorded_stain"},
    field_ids:[id],measurement:{version:"1.1.0",mode:"raw_intensity"},backgrounds:{}}}));
  let spec:{version:number;spec:Record<string,unknown>|null}=experiment?{version:1,spec:{channel_assignment_version:1,target:"nuclei",settings:{},processing:null,measurement:null,experiment}}:{version:0,spec:null};
  const measured=(id:string)=>({revision_id:`r${id}`,protocol_version:"3.0.0",measurement:{version:"1.1.0",mode:"raw_intensity"},field_failures:[],exclusions:[],
    field_tables:{[id]:{rows:[1,2].flatMap(region_id=>channels(id).map(({channel_id})=>({region_id,channel_id,area_px:90,area_um2:null,mean:30,median:29,integrated:300})))}}});
  const outlined={regions:[1,2].map(id=>({id,points:id===1?[[3,3],[14,3],[14,14]]:[[18,18],[28,18],[28,28]]})),metadata:{mask_revision_id:"m"}};
  await lightReads(page);
  await context.route("**/v1/**",async route=>{
    if(await aiReadFixture(route)||await noImports(route))return;
    const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
    const headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,DELETE,OPTIONS"};
    const json=(body:unknown,status=200)=>route.fulfill({status,headers,contentType:"application/json",body:JSON.stringify(body)});
    const id=ids.find(value=>path.includes(`/region-fields/${value}/`)||path.includes(`/revisions/r${value}`));
    if(method==="OPTIONS"||path.endsWith("/engine/warm"))return route.fulfill({status:204,headers});
    if(path==="/v1/session")return json({authenticated:true,retention_hours:24,demo:false});
    if(path==="/v1/workspaces")return json([{id:"w",title:"w",created:1,expires:9999999999,deleted:false}]);
    if(path==="/v1/workspaces/w")return json({id:"w",title:"w",active_revision:null});
    if(path.endsWith("/w/region-fields"))return json(ids.map((value,at)=>({id:value,workspace_id:"w",display_name:`day ${at+1}`,metadata:{},image_info:{shape:[32,32],channels:channels(value)}})));
    if(path.endsWith("/colours"))return json(colours);
    if(path.endsWith("/channel-assignments"))return json({version:1,assignments:[],global_field_ids:[],groups:ids.map(value=>({id:`g${value}`,field_ids:[value],channel_ids:Object.keys(days[value].channels),
      assignments:Object.entries(days[value].channels).map(([channel_id,stain])=>({channel_id,stain,role:channel_id===days[value].nuclear?"nuclear":"measure"}))}))});
    if(path.endsWith("/field-links"))return json({version:0,entries:[]});
    if(path.endsWith("/acquisition"))return json({settings:{state:"absent",field_count:2,recorded_field_ids:[],differences:[]},channels:{},pixel_sizes:{state:"absent",field_count:2,known_field_ids:[]},dates:{}});
    if(path.endsWith("/analysis-spec")){
      if(method==="PUT"){const sent=(request.postDataJSON() as {spec:{requested_metric?:{channel_id:string|null}}}).spec;asked.push(sent.requested_metric?.channel_id??null);spec={version:spec.version+1,spec:sent};}
      return json(spec);
    }
    if(path.endsWith("/selection"))return json({version:1,entries:ids.map(value=>({id:value,field_id:value,revision_id:`r${value}`,target_revisions:{nuclei:`r${value}`},exclusion_reason:null}))});
    if(path.endsWith("/w/revisions"))return json(revisions);
    if(path.endsWith("/runs")||path.endsWith("/w/jobs"))return json([]);
    if(path.endsWith("/runs/current"))return json({});
    if(path.endsWith("/assistant-messages"))return json({messages:[]});
    // What 統計 calculates by itself is not looked at here.
    if(path.endsWith("/region-cohorts"))return json({detail:"cohort_source_invalid"},409);
    if(id&&path.endsWith("/region-result"))return json({report:measured(id),masks:outlined,config:{...revisions[ids.indexOf(id)].config,confirmed_channel_ids:[]}});
    if(id&&path.endsWith("/region-measurements"))return json(measured(id));
    if(id&&path.endsWith("/nucleus-table"))return json(nucleusTableFixture({fieldId:id,revision:`r${id}`,channels:channels(id),nuclei:[1,2]}));
    if(id&&path.endsWith("/region-masks"))return json(outlined);
    if(id&&path.endsWith("/preview"))return route.fulfill({headers,contentType:"image/svg+xml",body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="#869fff"/></svg>'});
    if(id&&path.endsWith(`/revisions/r${id}`))return json(revisions[ids.indexOf(id)]);
    unexpected.push(`${method} ${path}`);return json({detail:"unexpected_transport_route"},404);
  });
  return {unexpected,asked};
}

for(const {name,days,colours} of SETS)test(`the stain chosen in 統計 stays, whichever image is open: ${name}`,async({page,context})=>{
  const state=await workspace(context,page,days,colours);await page.goto("/workspace?id=w");
  const go=(mode:string)=>page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:mode,exact:true}).click();
  const open=(at:number)=>page.getByRole("complementary",{name:"視野一覧"}).getByRole("button",{name:new RegExp(`視野 ${at}\\b`)}).first().click();
  const stain=page.getByRole("combobox",{name:"染色",exact:true}),shown=page.locator("[data-channel][aria-pressed=true]");
  // One stain at a time is shown from here on, and not both together.
  await open(1);await page.locator("[data-channel]").first().click();await go("統計");
  await page.getByRole("combobox",{name:"指標"}).selectOption({label:"平均輝度"});
  await expect(stain.locator("option")).toHaveText(colours.map(({label})=>label));
  for(const first of [1,2])for(const colour of colours){
    await go("画像");await open(first);await go("統計");
    await stain.selectOption({label:colour.label});await expect(stain).toHaveValue(colour.channel_id);
    for(const [at,id] of Object.keys(days).entries()){
      await go("画像");await open(at+1);
      // An image that has the stain shows it; one without it shows another one, and that is no choice.
      if(colour.ids[id])await expect(shown).toHaveAttribute("data-channel",colour.ids[id]);
      await go("統計");await expect(stain).toHaveValue(colour.channel_id);
    }
    await expect.poll(()=>state.asked.at(-1)).toBe(colour.channel_id);
  }
  // Opened again, it is what was chosen last.
  await page.reload();await go("統計");await expect(stain).toHaveValue(colours.at(-1)!.channel_id);
  // A stain that is chosen on an image is the same one in 統計.
  for(const [at,id] of Object.keys(days).entries())for(const colour of colours)if(colour.ids[id]){
    await go("画像");await open(at+1);await page.locator(`[data-channel="${colour.ids[id]}"]`).click();await go("統計");await expect(stain).toHaveValue(colour.channel_id);
  }
  expect(state.unexpected).toEqual([]);
});

test("side by side, an image without the chosen stain says which one it shows, and changes no choice",async({page,context})=>{
  // One run whose second group was stained with another antibody.
  const {days,colours}=SETS[0],place=(group_id:string)=>({group_id,run_id:"run1",sample:null,acquired_on:null});
  const state=await workspace(context,page,days,colours,{version:"1.0.0",layout:"pair",groups:[{id:"a",label:"DMSO"},{id:"b",label:"ActD"}],control_group_id:"a",
    runs:[{id:"run1",label:"Run1",performed_on:null,acquired_on:null}],independence_confirmed:false,fields:{f1:place("a"),f2:place("b")}});
  await page.goto("/workspace?id=w");
  const pane=(name:string)=>page.getByRole("region",{name,exact:true}),dmso=pane("DMSO（対照）"),actd=pane("ActD");
  await expect(actd).toBeVisible();
  await page.locator("[data-channel=c1]").click();
  await expect(page.getByText(/なし：/)).toHaveCount(0);
  await page.locator("[data-channel=c2]").click();
  await expect(actd.getByText("NPM1抗体なし：DAPIを表示")).toBeVisible();await expect(dmso.getByText(/なし：/)).toHaveCount(0);
  // A nucleus of that image is chosen: the other image still shows the chosen stain.
  await actd.locator("svg path[data-region='1']").click();
  await expect(actd.getByText("NPM1抗体なし：DAPIを表示")).toBeVisible();await expect(dmso.getByText(/なし：/)).toHaveCount(0);
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"統計",exact:true}).click();
  await expect(page.getByRole("combobox",{name:"染色",exact:true})).toHaveValue("c2");
  expect(state.unexpected).toEqual([]);
});
