import {lightReads} from "./light-reads";
import {deflateSync,crc32} from "node:zlib";
import {expect,test,type BrowserContext,type Page} from "@playwright/test";
import {aiReadFixture} from "./ai-read-fixture";
import {noImports} from "./import-service";
import {nucleusTableFixture} from "./nucleus-table-fixture";

/** 「PNG をコピー」 copies the PNG the saved result lists for the figure on screen. Transport and UI contract only: fixed
 * response records and blank images told apart by their width, not microscopy acceptance. */
function blankPng(width:number){
  const chunk=(type:string,data:Buffer)=>{const body=Buffer.concat([Buffer.from(type),data]),size=Buffer.alloc(4),sum=Buffer.alloc(4);size.writeUInt32BE(data.length);sum.writeUInt32BE(crc32(body));return Buffer.concat([size,body,sum]);};
  const header=Buffer.alloc(13);header.writeUInt32BE(width,0);header.writeUInt32BE(1,4);header.set([8,0,0,0,0],8);
  return Buffer.concat([Buffer.from("89504e470d0a1a0a","hex"),chunk("IHDR",header),chunk("IDAT",deflateSync(Buffer.alloc(width+1))),chunk("IEND",Buffer.alloc(0))]);
}
const pageFiles=(count:number)=>Array.from({length:count},(_,index)=>["svg","pdf","png"].map(suffix=>`figure-00${index+1}.${suffix}`)).flat();
const recipe={id:"region-2d",version:"1.7.0",source:"stardist_nuclear",region_set_id:"nuclei",label:"核",defining_channel_id:"c1",nuclear_role_source:"user_selected_role"};
const revision={id:"m1",state:"succeeded",created:1,config:{recipe,field_ids:["f1"],measurement:{version:"1.1.0",mode:"raw_intensity"},backgrounds:{}}};

/** One saved result, `files`; `redrawn` is what a figure-render of it lists. `widths` are the PNGs the API holds. */
async function savedFigure(context:BrowserContext,page:Page,kind:"descriptive"|"region-comparison",files:string[],widths:Record<string,number>,redrawn:string[]=files){
  const read:string[]=[],draws:unknown[]=[],unexpected:string[]=[];
  await lightReads(page);
  await context.route("**/v1/**",async route=>{
    if(await aiReadFixture(route)||await noImports(route))return;
    const request=route.request(),url=new URL(request.url()),target=url.pathname,method=request.method();
    const headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,PATCH,DELETE,OPTIONS"};
    const json=(body:unknown,status=200)=>route.fulfill({status,headers,contentType:"application/json",body:JSON.stringify(body)});
    if(method==="OPTIONS"||target.endsWith("/engine/warm"))return route.fulfill({status:204,headers});
    if(target==="/v1/session")return json({authenticated:true,retention_hours:24,demo:false});
    if(target==="/v1/workspaces")return json([{id:"w",title:"Transport records",created:1,expires:9999999999,deleted:false}]);
    if(target==="/v1/workspaces/w")return json({id:"w",title:"Transport records",active_revision:null});
    if(target.endsWith("/region-fields"))return json([{id:"f1",workspace_id:"w",metadata:{display_name:"視野 1"},image_info:{shape:[32,32],channels:[{channel_id:"c1",label:"DAPI",stain:"DAPI"}]}}]);
    if(target.endsWith("/colours"))return json([]);
    if(target.endsWith("/channel-assignments"))return json({version:1,assignments:[{channel_id:"c1",stain:"DAPI",role:"nuclear"}],global_field_ids:["f1"],groups:[]});
    if(target.endsWith("/field-links"))return json({version:0,entries:[]});
    if(target.endsWith("/acquisition"))return json({settings:{state:"absent",field_count:1,recorded_field_ids:[],differences:[]},channels:{},pixel_sizes:{state:"absent",field_count:1,known_field_ids:[]},dates:{}});
    if(target.endsWith("/analysis-spec"))return json({version:1,spec:method==="PUT"?request.postDataJSON().spec:null});
    if(target.endsWith("/workspaces/w/selection"))return json({version:1,entries:[{id:"f1",field_id:"f1",revision_id:"m1",target_revisions:{nuclei:"m1"},exclusion_reason:null}]});
    if(target.endsWith("/revisions"))return json([revision]);
    if(target.endsWith("/revisions/m1"))return json(revision);
    if(target.endsWith("/runs"))return json([]);
    if(target.endsWith("/workspaces/w/jobs"))return json([{id:"saved",kind:"statistics",state:"succeeded",revision_id:"m1",created:1},...draws.map(()=>({id:"drawn",kind:"figure-render",state:"succeeded",revision_id:"m1",created:2}))]);
    if(target.endsWith("/jobs/saved/result"))return json({source_kind:"region-2d",analysis_kind:kind,revision_id:"m1",spec:{plot:{}},source_fields:[{field_id:"f1",region_set:{region_set_id:"nuclei"}}],warnings:[],plot_data:[],field_summary:[],figure:{source_files:files}});
    if(target.endsWith("/jobs/saved/figure-render")){draws.push(request.postDataJSON());return json({job_id:"drawn"},202);}
    if(target.endsWith("/jobs/drawn/figure-render")||target.endsWith("/jobs/drawn/result"))return json({source_job_id:"saved",figure:{source_files:redrawn}});
    const file=target.match(/\/jobs\/(\w+)\/files\/([\w.-]+)$/);
    if(file?.[2].endsWith(".svg"))return route.fulfill({headers,contentType:"image/svg+xml",body:'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 89 60"><rect width="89" height="60" fill="#eee"/></svg>'});
    if(file?.[2].endsWith(".png")){read.push(`${file[1]}/${file[2]}`);const width=widths[file[2]];return width?route.fulfill({headers,contentType:"image/png",body:blankPng(width)}):json({detail:"artifact_unavailable"},404);}
    if(target.endsWith("/region-result"))return json({report:{revision_id:"m1",protocol_version:"3.0.0",measurement:{version:"1.1.0",mode:"raw_intensity"},field_failures:[],exclusions:[],field_tables:{f1:{rows:[{region_id:1,channel_id:"c1",area_px:10,area_um2:null,mean:30,median:29,integrated:300}]}}},
      masks:{regions:[{id:1,points:[[3,3],[12,3],[12,12],[3,12]]}],metadata:{mask_revision_id:"mask"}},config:{recipe,measurement:{version:"1.1.0",mode:"raw_intensity"},backgrounds:{},confirmed_channel_ids:[]}});
    if(target.endsWith("/nucleus-table"))return json(nucleusTableFixture({fieldId:"f1",revision:"m1",channels:[{channel_id:"c1",label:"DAPI",stain:"DAPI"}],nuclei:[1]}));
    if(target.endsWith("/preview"))return route.fulfill({headers,contentType:"image/svg+xml",body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="#869fff"/></svg>'});
    if(target.endsWith("/workspace-selection"))return json({detail:"workspace_selection_not_found"},404);
    if(target.endsWith("/assistant-messages"))return json({messages:[]});
    unexpected.push(`${method} ${target}`);return json({detail:"unexpected_transport_route"},404);
  });
  await context.grantPermissions(["clipboard-read","clipboard-write"]);
  await page.goto("/workspace?id=w");
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"グラフ",exact:true}).click();
  await expect(page.getByRole("button",{name:/^グラフを選択/})).toHaveCount(files.filter(name=>name.endsWith(".svg")&&name!=="fields.svg").length);
  return {read,draws,unexpected};
}
const copied=(page:Page)=>page.evaluate(async()=>{const [item]=await navigator.clipboard.read();return (await createImageBitmap(await item.getType("image/png"))).width;});
const panelButton=(page:Page)=>page.getByRole("button",{name:"PNG をコピー",exact:true});
const done=(page:Page)=>page.getByRole("status").filter({hasText:"PNG をコピーしました。"});

test("a figure of distributions on one page is copied under its saved name",async({page,context})=>{
  const fixture=await savedFigure(context,page,"descriptive",pageFiles(1),{"figure-001.png":11});
  await panelButton(page).click();await expect(done(page)).toHaveCount(1);
  expect(await copied(page)).toBe(11);expect(fixture.read).toEqual(["saved/figure-001.png"]);
  expect(fixture.draws).toEqual([]);expect(fixture.unexpected).toEqual([]);
});

test("each page of a figure on several pages is copied by its own button",async({page,context})=>{
  const fixture=await savedFigure(context,page,"descriptive",pageFiles(3),{"figure-001.png":11,"figure-002.png":12});
  await expect(panelButton(page)).toHaveCount(0);
  for(const [number,width] of [[2,12],[1,11]]){
    await page.getByRole("button",{name:`PNG をコピー：${number} ページ`,exact:true}).click();
    // The answer stands beside the pressed button alone.
    await expect(page.getByText(`${number} / 3 ページPNG をコピーPNG をコピーしました。`)).toBeVisible();await expect(done(page)).toHaveCount(1);
    expect(await copied(page)).toBe(width);
  }
  // A page that cannot be read is told beside its button too, and the clipboard keeps what it held.
  await page.getByRole("button",{name:"PNG をコピー：3 ページ",exact:true}).click();
  await expect(page.getByRole("alert").filter({hasText:"artifact_unavailable"})).toBeInViewport();await expect(done(page)).toHaveCount(0);
  expect(await copied(page)).toBe(11);
  expect(fixture.read).toEqual(["saved/figure-002.png","saved/figure-001.png","saved/figure-003.png"]);expect(fixture.unexpected).toEqual([]);
});

test("another page is not copied while one is on its way",async({page,context})=>{
  const fixture=await savedFigure(context,page,"descriptive",pageFiles(2),{"figure-001.png":11,"figure-002.png":12});
  let release!:()=>void;const held=new Promise<void>(resolve=>{release=resolve;});
  await context.route("**/files/figure-002.png",async route=>{await held;await route.fallback();});
  const first=page.getByRole("button",{name:"PNG をコピー：1 ページ",exact:true});
  await page.getByRole("button",{name:"PNG をコピー：2 ページ",exact:true}).click();await expect(first).toBeDisabled();
  release();await expect(first).toBeEnabled();expect(await copied(page)).toBe(12);
  await first.click();await expect(page.getByText("1 / 2 ページPNG をコピーPNG をコピーしました。")).toBeVisible();
  expect(await copied(page)).toBe(11);expect(fixture.unexpected).toEqual([]);
});

test("a figure saved with figure.png is copied as before",async({page,context})=>{
  const fixture=await savedFigure(context,page,"region-comparison",["figure.svg","figure.pdf","figure.png","fields.svg","fields.png"],{"figure.png":21,"fields.png":22});
  await panelButton(page).click();await expect(done(page)).toHaveCount(1);
  expect(await copied(page)).toBe(21);expect(fixture.read).toEqual(["saved/figure.png"]);expect(fixture.draws).toEqual([]);expect(fixture.unexpected).toEqual([]);
});

test("a figure drawn for the screen as SVG alone gets its PNG drawn first",async({page,context})=>{
  const fixture=await savedFigure(context,page,"region-comparison",["figure.svg","fields.svg"],{"figure.png":31},["figure.svg","figure.pdf","figure.png","fields.svg"]);
  await panelButton(page).click();await expect(done(page)).toHaveCount(1);
  expect(await copied(page)).toBe(31);expect(fixture.read).toEqual(["drawn/figure.png"]);expect(fixture.draws).toHaveLength(1);expect(fixture.unexpected).toEqual([]);
});
