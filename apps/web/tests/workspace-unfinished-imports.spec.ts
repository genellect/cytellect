import {aiReadFixture} from "./ai-read-fixture";
import {mkdir,writeFile} from "node:fs/promises";
import path from "node:path";
import {expect,test,type BrowserContext,type Page,type Request} from "@playwright/test";
import type {ImportedField,WorkspaceSelection} from "../src/lib/workspace/api-adapter";
import type {ExperimentDesign} from "../src/lib/workspace/experiment-design";

/** Transport/UI contract only: the bytes are not microscopy images (#284 W1). The API stand-in mirrors its rules: the
 * version check, a field's row never disappears, a row without a field may be removed, and an upload sent again under
 * the same row key resolves that row. Bytes "BAD" are refused as unreadable; a name with "labels" as a 32-bit mask. */
/** The file part of a multipart upload, its name and bytes. The whole body is not searched: its boundary is random
 * and can itself contain "BAD" or "labels", which refused a readable image now and then. */
function uploaded(request:Request){
  const body=request.postDataBuffer()!.toString(),file=/filename="([^"]*)"\r\n(?:[^\r\n]+\r\n)*\r\n([\s\S]*?)\r\n--/.exec(body);
  return {body,name:file?.[1]??"",content:file?.[2]??""};
}
async function serve(page:Page,context:BrowserContext,options:{existing?:boolean}={}){
  const workspace={id:"w",title:"画像解析",active_revision:null,created:1,expires:9999999999,deleted:false};
  const state={fields:[] as ImportedField[],selection:{version:0,entries:[]} as WorkspaceSelection,
    specification:{version:0,spec:null} as {version:number;spec:{experiment?:ExperimentDesign}|null},created:!!options.existing,unexpected:[] as string[],pageErrors:[] as string[],warms:[] as string[]};
  page.on("pageerror",error=>state.pageErrors.push(error.message));
  await context.route("**/v1/**",async route=>{
    if(await aiReadFixture(route))return;
    const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
    const headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,DELETE,OPTIONS"};
    const json=(body:unknown,status=200)=>route.fulfill({status,headers,contentType:"application/json",body:JSON.stringify(body)});
    if(method==="OPTIONS")return route.fulfill({status:204,headers});
    // The engine warm-up hint (#317 SP-10) sent after images are added: 204 without a body, as the API answers.
    if(method==="POST"&&/^\/v1\/workspaces\/[^/]+\/engine\/warm$/.test(path)){state.warms.push(path);return route.fulfill({status:204,headers});}
    if(path==="/v1/session")return json({authenticated:true,retention_hours:24,demo:false});
    if(path==="/v1/workspaces"){if(method==="POST"){state.created=true;return json(workspace,201);}return json(state.created?[workspace]:[]);}
    if(path==="/v1/workspaces/w")return json(workspace);
    if(path.endsWith("/selection")){
      if(method==="POST"){
        const body=request.postDataJSON() as WorkspaceSelection;
        if(body.version!==state.selection.version)return json({detail:"workspace_selection_changed"},409);
        if(state.selection.entries.some(entry=>entry.field_id&&!body.entries.some(value=>value.id===entry.id)))return json({detail:"workspace_entries_cannot_disappear"},409);
        state.selection={...body,version:state.selection.version+1};
      }
      return json(state.selection);
    }
    if(path.endsWith("/region-fields")){
      if(method==="POST"){
        const upload=uploaded(request);
        if(upload.name.includes("labels"))return json({detail:"region_image_bit_depth_unsupported"},422);
        if(upload.content==="BAD")return json({detail:"unsupported_or_invalid_region_image"},422);
        const key=/"client_upload_id":"([^"]+)"/.exec(upload.body)?.[1];
        const field:ImportedField={id:`field-${state.fields.length+1}`,workspace_id:"w",metadata:{},image_info:{shape:[32,32],input_mode:"native",channels:[{channel_id:"c1",label:"c1",stain:null}]}};
        state.fields=[...state.fields,field];
        // The API joins a field to the row whose key it was sent under (selection_at).
        state.selection={...state.selection,entries:state.selection.entries.map(entry=>entry.id===key&&!entry.field_id?{...entry,field_id:field.id}:entry)};
        return json(field,201);
      }
      return json(state.fields);
    }
    if(path.endsWith("/analysis-spec")){
      if(method==="PUT"){const body=request.postDataJSON();if(body.version!==state.specification.version)return json({detail:"analysis_spec_changed"},409);state.specification={version:state.specification.version+1,spec:body.spec};}
      return json(state.specification);
    }
    // The judgement before adding (W4): the same refusals as registration, read from the file's bytes and name.
    if(path==="/v1/intake/inspect"){const upload=uploaded(request);
      if(upload.name.includes("labels"))return json({kind:"native",role:"label",code:"region_image_bit_depth_unsupported",sha256:"1".repeat(64),bytes:4,shape:[32,32],dtype:"int32",channel_names:null,thumbnail_png:null});
      if(upload.content==="BAD")return json({kind:"native",role:"unreadable",code:"unsupported_or_invalid_region_image",sha256:"2".repeat(64),bytes:3,shape:null,dtype:null,channel_names:null,thumbnail_png:null});
      return json({kind:"native",role:"image",code:null,sha256:"3".repeat(64),bytes:4,shape:[32,32],dtype:"uint16",channel_names:null,thumbnail_png:null});}
    if(path.endsWith("/assistant-messages"))return json({messages:[]});
    if(path.endsWith("/channel-assignments"))return json({version:0,assignments:[],global_field_ids:[],groups:[]});
    if(path.endsWith("/field-links"))return json({version:0,entries:[]});
    if(path.endsWith("/acquisition"))return json({settings:{state:"absent",field_count:1,recorded_field_ids:[],differences:[]},channels:{},pixel_sizes:{state:"absent",field_count:1,known_field_ids:[]},dates:{}});
    if(path.endsWith("/revisions")||path.endsWith("/jobs")||path.endsWith("/runs"))return json([]);
    if(path.endsWith("/preview"))return route.fulfill({headers,contentType:"image/svg+xml",body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="#182237"/></svg>'});
    state.unexpected.push(`${method} ${path}`);
    return json({detail:"unexpected_route"},404);
  });
  return state;
}
const tiff=(name:string,content:string)=>({name,mimeType:"image/tiff",buffer:Buffer.from(content)});

test("a refused image never stops the others, keeps its name and reason after a reload, and is replaced without a reason",async({page,context})=>{
  const state=await serve(page,context,{existing:true});
  const loaded=page.waitForResponse(response=>new URL(response.url()).pathname.endsWith("/analysis-spec"));
  await page.goto("/workspace?id=w");
  await loaded;
  await page.getByTestId("file-input").setInputFiles([tiff("A01_c1.tif","ok-1"),tiff("A01-labels.tif","mask"),tiff("broken_c1.tif","BAD"),{name:"読み方.txt",mimeType:"text/plain",buffer:Buffer.from("notes")}]);
  // Before adding, each file has its role and the parts add up to what was received (#284 input 5).
  const list=page.getByRole("region",{name:"取り込みの一覧"});
  await expect(list.getByRole("status")).toHaveText("受け取り：4 · 画像：1（1 視野） · マスクの候補：1 · 読み取れない：1 · 対象外：1");
  await expect(list.getByRole("row").filter({hasText:"A01-labels.tif"})).toContainText("寸法の一致：A01");
  await expect(list.getByRole("row").filter({hasText:"broken_c1.tif"})).toContainText("不正または未対応の TIFF");
  await expect(list.getByRole("row").filter({hasText:"読み方.txt"})).toContainText("TIFF 以外");
  expect(state.selection.entries).toEqual([]);
  await list.getByRole("button",{name:"追加",exact:true}).click();
  // The line counts the whole 追加, once the unreadable file has its row.
  await expect(page.getByRole("status").filter({hasText:"登録：1 視野 · 読み取れない：1 件"})).toBeVisible();
  // One warm-up hint after the import (#317 SP-10).
  await expect.poll(()=>state.warms).toEqual(["/v1/workspaces/w/engine/warm"]);
  await expect(page.getByRole("alert").filter({hasText:/\S/})).toHaveCount(0);
  await expect(page.getByLabel(/除外の理由/)).toHaveCount(0);
  await expect(page.getByText(/import-[0-9a-f]/)).toHaveCount(0);
  // The unreadable file is recorded with its reason (stage: inspect); the mask candidate is not missing data.
  const rows=()=>state.selection.entries.filter(entry=>!entry.field_id);
  expect(rows().map(entry=>entry.intake)).toEqual([{names:["broken_c1.tif"],state:"rejected",stage:"inspect",code:"unsupported_or_invalid_region_image"}]);
  // Statistics are not blocked by the refused image.
  await page.getByRole("button",{name:"統計",exact:true}).click();
  await expect(page.getByText(/比較の前に/)).toHaveCount(0);
  // After a reload the row keeps its name and reason (#284 involvement 3).
  const reloaded=page.waitForResponse(response=>new URL(response.url()).pathname.endsWith("/analysis-spec"));
  await page.reload();
  await reloaded;
  await page.getByRole("button",{name:"取込 1件",exact:true}).click();
  await expect(page.getByText("名称不明",{exact:true})).toHaveCount(0);
  const broken=page.locator("li").filter({hasText:"broken_c1.tif"});
  await expect(broken).toContainText("不正または未対応の TIFF");
  // Replace: the same row is resolved; no new row.
  const entry=rows()[0].id;
  await broken.getByRole("button",{name:"差し替え",exact:true}).click();
  await page.getByTestId("replace-input").setInputFiles([tiff("broken_c1.tif","ok-2")]);
  await expect(page.locator("li").filter({hasText:"broken_c1.tif"})).toHaveCount(0);
  expect(state.selection.entries.filter(value=>value.id===entry)).toEqual([expect.objectContaining({field_id:"field-2",intake:{names:["broken_c1.tif"],state:"registered"}})]);
  expect(state.selection.entries.map(value=>value.field_id)).toEqual(["field-1","field-2"]);
  expect(state.unexpected).toEqual([]);
  expect(state.pageErrors).toEqual([]);
});

test("images added in a group's cell go to that group, though another image of the same choice is refused (#284 control C)",async({page,context})=>{
  const state=await serve(page,context);
  const loaded=page.waitForResponse(response=>new URL(response.url()).pathname==="/v1/workspaces"&&response.request().method()==="GET");
  await page.goto("/workspace");
  await loaded;
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"実験",exact:true}).click();
  await page.getByRole("button",{name:/^2 画面/}).click();
  const design=()=>state.specification.spec!.experiment!;
  await expect.poll(()=>state.specification.spec?.experiment?.groups.length).toBe(2);
  const control=design().groups.find(group=>group.id===design().control_group_id)!;
  const cell=page.getByRole("cell").filter({hasText:control.label}).first();
  const chooser=page.waitForEvent("filechooser");
  await cell.getByRole("button",{name:"画像を追加",exact:true}).click();
  await (await chooser).setFiles([tiff("BBBC007-a9-C01.tif","a9-1"),tiff("BBBC007-a9-C02.tif","a9-2"),tiff("BBBC007-f9620-C01.tif","f-1"),tiff("BBBC007-f9620-C02.tif","f-2"),tiff("test-truncated-DRAQ.tif","BAD")]);
  // The cell's run and group go with the files into the same list; 追加 registers them there.
  const list=page.getByRole("region",{name:"取り込みの一覧"});
  await expect(list.getByRole("row").filter({hasText:"BBBC007-a9"}).first()).toContainText(`追加先：${control.label}`);
  await list.getByRole("button",{name:"追加",exact:true}).click();
  await expect(page.getByRole("status").filter({hasText:"登録：2 視野 · 読み取れない：1 件"})).toBeVisible();
  await expect.poll(()=>Object.keys(design().fields??{}).sort()).toEqual(["field-1","field-2"]);
  expect(Object.values(design().fields!).every(value=>value.group_id===control.id&&value.run_id===design().runs![0].id)).toBe(true);
  // The refused image keeps its group, so the n breakdown counts it there.
  expect(state.selection.entries.find(entry=>!entry.field_id)?.intake).toMatchObject({names:["test-truncated-DRAQ.tif"],state:"rejected",stage:"inspect",target:{group_id:control.id}});
  await expect(cell).toContainText("2 視野");
  expect(state.unexpected).toEqual([]);
  expect(state.pageErrors).toEqual([]);
});

test("files chosen and not yet added are named again after a reload as 「再選択」 rows, in a saved and in a new workspace (#284 priority 7)",async({page,context})=>{
  const state=await serve(page,context,{existing:true});
  const loaded=()=>page.waitForResponse(response=>new URL(response.url()).pathname.endsWith("/analysis-spec"));
  let ready=loaded();
  await page.goto("/workspace?id=w");
  await ready;
  // The saved workspace has finished loading before anything is chosen: the names are kept under its own ID.
  await page.waitForLoadState("networkidle");
  await expect(page.getByTestId("file-input")).toBeEnabled();
  await page.getByTestId("file-input").setInputFiles([tiff("A01_c1.tif","ok-1"),tiff("A02_c1.tif","ok-2")]);
  const list=page.getByRole("region",{name:"取り込みの一覧"});
  await expect(list.getByRole("status").first()).toHaveText("受け取り：2 · 画像：2（2 視野）");
  // The browser cannot keep the files over a reload; it keeps their names, and the list opens on them by itself.
  expect(await page.evaluate(()=>Object.keys(sessionStorage).filter(key=>key.startsWith("cytellect.intake.")))).toEqual(["cytellect.intake.v1.w"]);
  ready=loaded();
  await page.reload();
  await ready;
  await page.waitForLoadState("networkidle");
  await expect(list.getByRole("status").first()).toHaveText("受け取り：0 · 画像：0（0 視野） · 再選択：2");
  const row=list.getByRole("row").filter({hasText:"A01_c1.tif"});
  await expect(row).toContainText("再選択");
  expect(state.selection.entries).toEqual([]);
  // Choosing the file again for its row makes it an image to add.
  await row.getByRole("button",{name:"選択",exact:true}).click();
  await page.getByTestId("intake-replace-input").setInputFiles(tiff("A01_c1.tif","ok-1"));
  await expect(list.getByRole("status").first()).toHaveText("受け取り：1 · 画像：1（1 視野） · 再選択：1");
  expect(state.unexpected).toEqual([]);
  expect(state.pageErrors).toEqual([]);
});

for(const width of [1440,390])test(`the researcher shows one field's files once: all others follow, also after a reload and on registration (cloud unit F8, ${width})`,async({page,context})=>{
  await page.setViewportSize({width,height:width<600?844:1000});
  const state=await serve(page,context,{existing:true});
  const loaded=()=>page.waitForResponse(response=>new URL(response.url()).pathname.endsWith("/analysis-spec"));
  /** Each field that registration sends: its name and its channels. */
  const sent:string[]=[];
  page.on("request",request=>{if(request.method()!=="POST"||!request.url().endsWith("/region-fields"))return;const body=request.postDataBuffer()!.toString();
    sent.push(`${/"display_name":"([^"]*)"/.exec(body)?.[1]}: ${[...body.matchAll(/"channel_id":"([^"]*)"/g)].map(match=>match[1]).join(" ")}`);});
  let ready=loaded();
  await page.goto("/workspace?id=w");
  await ready;
  await page.waitForLoadState("networkidle");
  // Names of a public screen (idr0069): rc1 to rc3 are the colours, which nothing in the names says. Real files, whose
  // time stays the same: by it a file chosen again after a reload is recognised.
  const folder=test.info().outputPath("images");
  await mkdir(folder,{recursive:true});
  const images=(...fields:number[])=>fields.flatMap(field=>[1,2,3].map(colour=>path.join(folder,`r01c01f0${field}p01rc${colour}-ch1sk1fk1fl1.tiff`)));
  for(const [index,file] of images(1,2,3).entries())await writeFile(file,`image-${index}`);
  await page.getByTestId("file-input").setInputFiles(images(1,2));
  const list=page.getByRole("region",{name:"取り込みの一覧"}),line=list.getByRole("status").first(),join=list.getByRole("button",{name:"1 つの視野にまとめる",exact:true}),undo=list.getByRole("button",{name:"元に戻す",exact:true});
  await expect(line).toHaveText("受け取り：6 · 画像：6（6 視野）");
  await expect(undo).toHaveCount(0);
  const mark=(colour:number,field=1)=>list.getByRole("checkbox",{name:`r01c01f0${field}p01rc${colour}-sk1fk1fl1`});
  // With the keyboard: the action stands behind the row marked last, and the focus goes on in the field that was made.
  await mark(1).focus();await page.keyboard.press("Space");
  await expect(join).toHaveCount(0);
  await mark(2).focus();await page.keyboard.press("Space");
  await mark(3).focus();await page.keyboard.press("Space");
  await page.keyboard.press("Tab");
  await expect(join).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(line).toHaveText("受け取り：6 · 画像：6（2 視野）");
  const row=(field:number)=>list.getByRole("row").filter({hasText:`r01c01f0${field}p01-ch1sk1fk1fl1`});
  await expect(row(1)).toContainText("rc1 · rc2 · rc3");
  await expect(row(1).getByText("r01c01f01p01-ch1sk1fk1fl1",{exact:true})).toBeFocused();
  // Complete fields have nothing to join.
  await expect(list.getByRole("checkbox")).toHaveCount(0);
  // Chosen again after a reload, with one more field: what was shown still holds, and says nothing about the new files.
  ready=loaded();
  await page.reload();
  await ready;
  await page.waitForLoadState("networkidle");
  await expect(line).toHaveText("受け取り：0 · 画像：0（0 視野） · 再選択：6");
  await page.getByTestId("file-input").setInputFiles(images(1,2,3));
  await expect(line).toHaveText("受け取り：9 · 画像：9（5 視野）");
  for(const colour of [1,2,3])await mark(colour,3).check();
  await join.click();
  await expect(line).toHaveText("受け取り：9 · 画像：9（3 視野）");
  // The other direction, with the mouse, and back: the fields made in the same way come apart with it.
  await list.getByRole("button",{name:"r01c01f02p01-ch1sk1fk1fl1 を分ける",exact:true}).click();
  await expect(line).toHaveText("受け取り：9 · 画像：9（7 視野）");
  await undo.click();
  await expect(line).toHaveText("受け取り：9 · 画像：9（3 視野）");
  await undo.click();
  await expect(line).toHaveText("受け取り：9 · 画像：9（5 視野）");
  await undo.click();
  await expect(line).toHaveText("受け取り：9 · 画像：9（9 視野）");
  await expect(undo).toHaveCount(0);
  for(const field of [1,3]){for(const colour of [1,2,3])await mark(colour,field).check();await join.click();}
  await expect(line).toHaveText("受け取り：9 · 画像：9（3 視野）");
  expect(await list.evaluate(node=>node.scrollWidth-node.clientWidth)).toBeLessThanOrEqual(0);
  await list.getByRole("button",{name:"追加",exact:true}).click();
  await expect(page.getByRole("status").filter({hasText:"登録：3 視野"})).toBeVisible();
  expect(sent.sort()).toEqual([1,2,3].map(field=>`r01c01f0${field}p01-ch1sk1fk1fl1: rc1 rc2 rc3`));
  // Nothing of it is kept once the files were added.
  expect(await page.evaluate(()=>Object.keys(sessionStorage).filter(key=>key.startsWith("cytellect.intake.")))).toEqual([]);
  expect(state.unexpected).toEqual([]);
  expect(state.pageErrors).toEqual([]);
});
