import {lightReads} from "./light-reads";
import {aiReadFixture} from "./ai-read-fixture";
import {noImports} from "./import-service";
import {nucleusTableFixture} from "./nucleus-table-fixture";
import {expect,test} from "@playwright/test";

test("stain assignments persist, name thumbnails and determine the actual nuclear input",async({page})=>{
  // c2 carries a stain read only from its file name; the editor must say so until a person saves it.
  const channels=[{channel_id:"c1",label:"c1",stain:null},{channel_id:"c2",label:"c2",stain:"DAPI",identity_source:"filename"}];
  const field={id:"field",workspace_id:"assignments",metadata:{},image_info:{shape:[32,32],channels}};
  const recipe={id:"region-2d",version:"1.2.0",source:"stardist_nuclear",region_set_id:"nuclei",label:"核",defining_channel_id:"c1",nuclear_role_source:"user_selected_role"};
  let assignments:{version:number;assignments:Array<{channel_id:string;stain:string|null;role:string}>}={version:0,assignments:[]};
  let specification:{version:number;spec:unknown}={version:0,spec:null};
  let runChannel="";
  let preview:Record<string,unknown>|null=null;
  const unexpected:string[]=[];
  await page.route("**/v1/**",async route=>{
    if(await aiReadFixture(route)||await noImports(route))return;

    const path=new URL(route.request().url()).pathname,method=route.request().method();
    const headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request"};
    const json=(body:unknown,status=200)=>route.fulfill({status,headers,contentType:"application/json",body:JSON.stringify(body)});
    if(method==="OPTIONS")return route.fulfill({status:204,headers});
    // The engine warm-up hint (#317 SP-10) sent after images are added and on AI send: 204 without a body, as the API answers.
    if(method==="POST"&&/^\/v1\/workspaces\/[^/]+\/engine\/warm$/.test(path))return route.fulfill({status:204,headers});
    if(path==="/v1/session")return json({authenticated:true,retention_hours:24,demo:false});
    if(path==="/v1/workspaces/assignments")return json({id:"assignments",active_revision:"nuclei"});
    if(path.endsWith("/colours"))return json([]);
    if(path.endsWith("/channel-assignments")){if(method==="PUT"){const body=route.request().postDataJSON();expect(body.version).toBe(assignments.version);assignments={...body,version:assignments.version+1};}return json(assignments);}
    if(path.endsWith("/field-links"))return json({version:0,entries:[]});
    if(path.endsWith("/acquisition"))return json({settings:{state:"absent",field_count:1,recorded_field_ids:[],differences:[]},channels:{},pixel_sizes:{state:"absent",field_count:1,known_field_ids:[]},dates:{}});
    if(path.endsWith("/analysis-spec")){if(method==="PUT"){const body=route.request().postDataJSON();expect(body.version).toBe(specification.version);specification={version:specification.version+1,spec:body.spec};}return json(specification);}
    if(path.endsWith("/runs")){if(method==="GET")return json(preview?[preview]:[]);const body=route.request().postDataJSON();expect(body).toMatchObject({target:"nuclei",field_ids:["field"],purpose:"measurement",spec_version:specification.version});runChannel=assignments.assignments.find(value=>value.role==="nuclear")!.channel_id;preview={id:"failed-preview",workspace_id:"assignments",spec_version:specification.version,target:"nuclei",state:"failed",created:2,updated:2,steps:[{field_id:"field",target:"nuclei",state:"failed",revision_id:null,job_id:null,recipe:null,error:"worker_process_failed"}]};return json(preview);}
    if(path.endsWith("/runs/failed-preview"))return json(preview);
    if(path.endsWith("/selection"))return json({version:1,entries:[{id:"entry",field_id:"field",revision_id:"nuclei",target_revisions:{nuclei:"nuclei"},exclusion_reason:null}]});
    if(path.endsWith("/region-fields"))return json([field]);
    // The nucleus table is the default table of adopted nuclei (MV-07): one nucleus, every stain.
    if(path.endsWith("/nucleus-table"))return json(nucleusTableFixture({fieldId:"field",revision:"nuclei",channels,nuclei:[7],areaPx:64}));
    if(path.endsWith("/revisions"))return json([{id:"nuclei",state:"succeeded",created:1,config:{recipe,field_ids:["field"]}}]);
    if(path.endsWith("/jobs"))return json([]);
    // One field of a revision in one request (#317 A4): what the three reads it replaces answer.
    const measured=()=>({revision_id:"nuclei",field_failures:[],exclusions:[],field_tables:{field:{rows:channels.map(channel=>({region_id:7,channel_id:channel.channel_id,area_px:64,mean:20,median:20,integrated:1280}))}}}),outlined=()=>({regions:[{id:7,points:[[4,4],[12,4],[12,12],[4,12]]}],metadata:{mask_revision_id:"mask-nuclei"}});
    if(path.endsWith("/region-result")){const config:{recipe?:unknown;measurement?:unknown;backgrounds?:unknown;confirmed_channel_ids?:unknown}|undefined={recipe};
      return json({report:measured(),masks:outlined(),config:{recipe:config?.recipe??null,measurement:config?.measurement??null,backgrounds:config?.backgrounds??{},confirmed_channel_ids:config?.confirmed_channel_ids??[]}});}
    if(path.endsWith("/region-measurements"))return json(measured());
    if(path.endsWith("/region-masks"))return json(outlined());
    if(path.endsWith("/preview"))return route.fulfill({headers,contentType:"image/png",body:Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aU1sAAAAASUVORK5CYII=","base64")});
    // The conversation of the workspace (#284 W2), read when it opens.
    if(path.endsWith("/assistant-messages"))return json({messages:[]});
    unexpected.push(`${method} ${path}`);
    return json({detail:"unused_fixture_route"},404);
  });
  await lightReads(page);
  await page.goto("/workspace?id=assignments");
  await expect(page.getByRole("toolbar",{name:"画像の表示"}).getByRole("combobox",{name:"領域",exact:true})).toBeEnabled();
  // The field menu closes with Escape instead of staying over the image and table.
  await page.getByLabel("画像の設定").click();
  await expect(page.getByLabel("画像の用途")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByLabel("画像の用途")).toBeHidden();
  // 染色対応 is in the image menu (⋯), out of the way of the image work (MV-08).
  await page.locator("summary[aria-label='画像の設定']").click();
  await page.getByRole("button",{name:"染色対応",exact:true}).click();
  await expect(page.getByLabel("c2の染色名")).toHaveValue("DAPI");
  await expect(page.getByText("ファイル名から読み取った名前です。",{exact:false})).toHaveCount(1);
  await page.getByLabel("c1の染色名").fill("GFP");
  await page.getByLabel("c1の役割").selectOption("measure");
  await page.getByLabel("c2の染色名").fill("DAPI");
  await page.getByLabel("c2の役割").selectOption("nuclear");
  await page.getByRole("button",{name:"保存",exact:true}).click();
  await expect.poll(()=>assignments.version).toBe(1);
  expect(assignments.assignments).toEqual([{channel_id:"c1",stain:"GFP",role:"measure"},{channel_id:"c2",stain:"DAPI",role:"nuclear"}]);
  // The nuclei were in use: they are measured again with the other colour, by themselves.
  await expect.poll(()=>runChannel).toBe("c2");
  await expect(page.getByRole("button",{name:"DAPI · c2",exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"GFP · c1",exact:true})).toBeVisible();
  await expect(page.locator("svg [data-region]")).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("toolbar",{name:"画像の表示"}).getByRole("combobox",{name:"領域",exact:true})).toBeEnabled();
  // 染色対応 is in the image menu (⋯), out of the way of the image work (MV-08).
  await page.locator("summary[aria-label='画像の設定']").click();
  await page.getByRole("button",{name:"染色対応",exact:true}).click();
  await expect(page.getByLabel("c1の染色名")).toHaveValue("GFP");
  await expect(page.getByLabel("c2の染色名")).toHaveValue("DAPI");
  await expect(page.getByLabel("c2の役割")).toHaveValue("nuclear");
  await expect(page.getByText("ファイル名から読み取った名前です。",{exact:false})).toHaveCount(0);
  expect(unexpected).toEqual([]);
});
