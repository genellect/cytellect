import {mkdirSync,writeFileSync} from "node:fs";
import {join} from "node:path";
import {expect,test,type BrowserContext,type Page} from "@playwright/test";
import {appAlerts} from "./app-alerts";
import {chosenFile,importWorkspace,type Found} from "./import-service";
import type {ExperimentDesign} from "../src/lib/workspace/experiment-design";
import {lightReads} from "./light-reads";

/** Transport and screen only: what a researcher meets when files are added. The bytes are texts, and what the service finds in
 * them is what each test says; that real files are read is tested in tests/test_import_worker.py and workspace-intake-real. */
const damaged:Found={without:{why:"damaged",reason:"画像を取り出せないファイル（壊れているか、画像が入っていない）",next:"顕微鏡のパソコンから、もう一度コピーして選ぶ。",needs:[]}};
const cards=(page:Page)=>page.getByRole("complementary",{name:"視野一覧"}).locator("[class*=fieldCard]");
const line=(page:Page)=>page.locator("footer").getByRole("status");
/** An image whose file names its stain: nobody is asked which one shows the nuclei. */
const stained:Found={channels:[{channel_id:"c1",label:"DAPI",stain:"DAPI",identity_source:"ome_metadata"}]};
/** One of which nobody can tell that. */
const unnamed:Found={channels:["c1","c2"].map(id=>({channel_id:id,label:id,stain:null}))};
const files=(page:Page)=>page.getByRole("complementary",{name:"取込",exact:true});
async function open(page:Page,address:string){const loaded=page.waitForResponse(response=>new URL(response.url()).pathname===(address.includes("id=")?"/v1/workspaces/w/analysis-spec":"/v1/workspaces")&&response.request().method()==="GET");await page.goto(address);await loaded;await expect(page.getByTestId("file-input")).toBeEnabled();}

test("every chosen file is sent as it is, the images come one by one, and what gave none is said beside them",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:path=>path==="broken.czi"?damaged:path==="label.jpg"?{aside:{picture:null,why:"overview",reason:"スライド全体やラベルの写真",count:1,of:null}}:stained});
  state.service.until=1;
  await open(page,"/workspace?id=w");
  await page.getByTestId("file-input").setInputFiles(["day1.czi","A01.nd2","broken.czi","label.jpg","notes.txt"].map(name=>chosenFile(name)));
  // The first image is there to look at while the others are read, and it stays on the screen.
  await expect(cards(page)).toHaveCount(1);await expect(line(page)).toHaveText("画像を読み取り中：1 / 5");
  await expect(page.getByRole("group",{name:/^day1/})).toBeVisible();
  expect(state.service.sent().sort()).toEqual(["A01.nd2","broken.czi","day1.czi","label.jpg","notes.txt"]);
  state.service.until=Infinity;
  await expect(cards(page)).toHaveCount(3);await expect(line(page)).toHaveText("画像を 3 枚追加");
  await expect(cards(page).first()).toHaveAttribute("title","A01");await expect(page.getByRole("group",{name:/^day1/})).toBeVisible();
  // What gave no image is counted, and said in the column beside the image: nothing is taken from the image but its room.
  await expect(files(page)).toHaveCount(0);await expect(appAlerts(page).filter({hasText:/\S/})).toHaveCount(0);
  await page.getByRole("button",{name:"取込 2件",exact:true}).click();
  await expect(files(page).getByRole("listitem").filter({hasText:"broken.czi"})).toContainText("もう一度コピーして選ぶ");
  await expect(files(page).getByRole("listitem").filter({hasText:"label.jpg"})).toContainText("スライド全体やラベルの写真");
  const image=(await page.getByRole("group",{name:/^day1/}).boundingBox())!,column=(await files(page).boundingBox())!;
  expect(image.width).toBeGreaterThan(300);expect(image.x+image.width).toBeLessThanOrEqual(column.x+1);
  // A picture that was set aside is used when the researcher wants it.
  await files(page).getByRole("button",{name:"この画像も使う",exact:true}).click();
  await expect(cards(page)).toHaveCount(4);await expect(files(page).getByRole("button",{name:"使わない",exact:true})).toBeVisible();
  await files(page).getByRole("button",{name:"パネルを閉じる",exact:true}).click();await expect(files(page)).toHaveCount(0);
  // The nuclei of all of them are looked for in one run, once they are there. Those of the picture that was taken in later are
  // looked for alone, nothing is done twice, and one press uses the outlines of all.
  await expect(page.getByRole("button",{name:"この輪郭を使う · 4 視野",exact:true})).toBeEnabled();
  expect(state.detected.map(ids=>[...ids].sort())).toEqual([["field-1","field-2","field-3"],["field-4"]]);
  expect(state.warmed).toBe(1);expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("the image on the screen stays when others come, also when the list of the images is ahead of what is told of their import",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>stained}),{service}=state;
  const shown=(name:string)=>page.getByRole("group",{name:new RegExp(`^${name} `)}).first();
  service.until=1;
  // The first image is told of, and by the time the list is asked for it has the next one too.
  service.instead=async(route,method,path)=>{
    if(method!=="GET"||!/\/imports\/[^/]+$/.test(path)||service.until>1)return false;
    if(!service.fields.length)service.work();
    if(!service.fields.length)return false;
    const told=service.imports()[0];service.until=2;service.work();
    await route.fulfill({contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:JSON.stringify(told)});return true;
  };
  await open(page,"/workspace?id=w");
  await page.getByTestId("file-input").setInputFiles(["A01.czi","A02.czi","A00.czi"].map(name=>chosenFile(name)));
  await expect(cards(page)).toHaveCount(2);await expect(shown("A01")).toBeVisible();
  // The page is read again: nobody has chosen an image, and one comes that stands before it in the list.
  await page.reload();await expect(cards(page)).toHaveCount(2);await expect(shown("A01")).toBeVisible();
  service.until=Infinity;
  await expect(cards(page)).toHaveCount(3);await expect(line(page)).toHaveText(/画像を \d 枚追加/);await expect(shown("A01")).toBeVisible();
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

/** Opens the first image from the experiment, which is made for one group where there is none yet. */
async function openFromExperiment(page:Page){
  await page.getByRole("navigation").getByText("実験",{exact:true}).click();
  await page.getByRole("button",{name:/1 群の記述/}).click();
  await page.locator("[class*=fieldButton],[class*=unassignedTable] th button").filter({hasText:"0"}).first().click();
}
for(const [how,keep] of [
  ["is opened by the researcher",page=>cards(page).filter({hasText:"0"}).first().click()],
  ["stands there when more files are added",page=>page.getByTestId("file-input").setInputFiles([chosenFile("B.czi")])],
  ["is opened from the experiment",openFromExperiment],
] as Array<[string,(page:Page)=>Promise<void>]>)test(`an image whose nuclei nobody knows, and that ${how}, stays when one comes whose nuclei are known`,async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:path=>path==="A.czi"?stained:unnamed}),{service}=state;
  service.until=1;
  await open(page,"/workspace?id=w");
  await page.getByTestId("file-input").setInputFiles(["0.czi","A.czi"].map(name=>chosenFile(name)));
  // The first image is shown, with the choice above it.
  const shown=page.getByRole("region",{name:"核の色",exact:true});
  await expect(cards(page)).toHaveCount(1);await expect(shown).toBeVisible();await expect(page.getByRole("group",{name:/^0 /}).first()).toBeVisible();
  await keep(page);
  service.until=Infinity;
  await expect(cards(page).filter({hasText:"A"}).first()).toContainText("（候補）");
  await page.waitForTimeout(500);await expect(shown).toBeVisible();await expect(page.getByRole("group",{name:/^0 /}).first()).toBeVisible();
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("an image whose nuclei nobody knows is shown in its run, and the other run can be chosen",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:path=>path==="A.czi"?stained:unnamed});
  await open(page,"/workspace?id=w");
  await page.getByTestId("file-input").setInputFiles(["0.czi","A.czi"].map(name=>chosenFile(name)));
  await expect(cards(page)).toHaveCount(2);await expect(cards(page).filter({hasText:"A"}).first()).toContainText("（候補）");
  const [first,second]=state.service.fields.map(({id})=>id);
  const place=(run_id:string)=>({group_id:"g1",run_id,sample:null,acquired_on:null}),run=(id:string,label:string)=>({id,label,performed_on:null,acquired_on:null});
  const experiment={version:"1.0.0",layout:"pair",control_group_id:"g1",groups:[{id:"g1",label:"対照"},{id:"g2",label:"処理"}],runs:[run("r1","1 回目"),run("r2","2 回目")],independence_confirmed:false,
    fields:{[first]:place("r1"),[second]:place("r2")}} satisfies ExperimentDesign,spec={channel_assignment_version:state.roles.version,target:"nuclei",settings:{},processing:null,measurement:null,experiment};
  state.specification={version:state.specification.version+1,spec};
  await page.reload();
  const runs=page.getByRole("combobox",{name:"実験回",exact:true}),question=page.getByRole("region",{name:"核の色",exact:true});
  // The first image stays, with the choice above it; so it is when its run is chosen again.
  await expect(runs).toHaveValue("r1");await expect(question).toBeVisible();
  await runs.selectOption("r2");await expect(question).toHaveCount(0);
  await runs.selectOption("r1");await page.waitForTimeout(500);await expect(question).toBeVisible();
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("an image whose nuclei nobody knows holds no other back: it is shown, with the choice above it, and the others are looked at meanwhile",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:path=>path==="A.czi"?stained:{channels:["c1","c2"].map(id=>({channel_id:id,label:id,stain:null}))}});
  let free!:()=>void;const held=new Promise<void>(done=>{free=done;});
  await page.route("**/v1/workspaces/w/runs",async route=>{if(route.request().method()==="POST")await held;await route.fallback();});
  await open(page,"/workspace?id=w");
  await page.getByTestId("file-input").setInputFiles(["0.czi","A.czi","B.czi"].map(name=>chosenFile(name)));
  await expect(cards(page)).toHaveCount(3);
  const question=page.getByRole("region",{name:"核の色",exact:true});
  // The first image is on screen, and the choice stands above it, not in its place.
  await expect(page.getByRole("group",{name:/^0 /}).first()).toBeVisible();await expect(question).toBeVisible();
  expect((await question.boundingBox())!.height).toBeLessThan((await page.getByRole("group",{name:/^0 /}).first().boundingBox())!.height);
  await cards(page).filter({hasText:"A"}).first().click();
  await expect(page.getByRole("group",{name:/^A /}).first()).toBeVisible();await expect(question).toHaveCount(0);
  await expect(page.locator("header").getByRole("status").first()).toContainText("核");
  await cards(page).filter({hasText:"B"}).first().click();
  await expect(question.getByRole("button",{name:"c2",exact:true})).toBeEnabled();
  await expect(page.getByRole("group",{name:/^B /}).first()).toBeVisible();
  await expect(question.getByText("ほか 1 枚も同じ")).toBeVisible();await expect(page.getByRole("combobox",{name:/^核の色/})).toHaveCount(0);
  await question.getByRole("button",{name:"核の画像はない",exact:true}).focus();await page.keyboard.press("Enter");free();
  await expect(question).toHaveCount(0);
  // The keyboard goes on at the image: at the first control of its bar that can be used while the detection starts.
  await expect(page.getByRole("toolbar",{name:"画像の表示"}).locator(":focus")).toHaveCount(1);
  // The detection that the answer broke off begins again for the others.
  await expect(cards(page).filter({hasText:"A"}).first()).toContainText("（候補）");
  await expect(page.getByRole("alert").filter({hasText:/核/})).toHaveCount(0);expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("an image is shown at once, also where its nuclei are not known",async({page,context})=>{
  await importWorkspace(page,context,{existing:true,find:()=>({channels:["c1","c2"].map(id=>({channel_id:id,label:id,stain:null}))})});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles(["A.czi","B.czi"].map(name=>chosenFile(name)));
  await expect(cards(page)).toHaveCount(2);await expect(page.getByRole("region",{name:"核の色",exact:true})).toBeVisible();
  await expect(page.getByRole("group",{name:/^A /}).first()).toBeVisible();
});

test("測定 that waits for the colour of the nuclei goes on once it is picked",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>({channels:["c1","c2"].map(id=>({channel_id:id,label:id,stain:null}))})}),runs:Array<{purpose:string;target:string;field_ids:string[]}>=[];
  page.on("request",request=>{if(request.method()==="POST"&&request.url().endsWith("/v1/workspaces/w/runs"))runs.push(request.postDataJSON());});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles(["A.czi","B.czi"].map(name=>chosenFile(name)));
  const question=page.getByRole("region",{name:"核の色",exact:true});await expect(question).toBeVisible();
  await page.getByRole("button",{name:"測定",exact:true}).click();await expect(question).toBeVisible();expect(runs).toEqual([]);
  await question.getByRole("button",{name:"c2",exact:true}).click();
  await expect.poll(()=>runs.filter(({purpose})=>purpose==="measurement").map(({field_ids})=>[...field_ids].sort())).toEqual([["field-1"]]);
  // The other image has the same colour, and its nuclei are found as after any addition.
  await expect.poll(()=>runs.some(({purpose,field_ids})=>purpose==="preview"&&field_ids.includes("field-2"))).toBe(true);
  await expect(question).toHaveCount(0);expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("the colour of an image that is measured stays, also when its result cannot be read",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:path=>({channels:["c1","c2"].map(id=>({channel_id:id,label:id,stain:null})),...(path==="a.czi"?{likely:"c1"}:{nuclei:"c2"})})});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles([chosenFile("a.czi")]);
  const nuclear=(id:string)=>(state.roles.groups.find(group=>group.field_ids.includes(id))?.assignments as Array<{channel_id:string;role:string}>|undefined)?.find(value=>value.role==="nuclear")?.channel_id;
  await expect.poll(()=>nuclear("field-1")).toBe("c1");await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(1);
  state.entries=[{id:"field-1",field_id:"field-1",revision_id:"r-field-1",exclusion_reason:null}];state.version++;
  const recipe={id:"region-2d",version:"1.7.0",source:"stardist_nuclear",region_set_id:"nuclei",label:"核",defining_channel_id:"c1",nuclear_role_source:"automatic_role"};
  await page.route("**/adopted-results",route=>route.fulfill({contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:JSON.stringify([{field_id:"field-1",revision_id:"r-field-1",recipe,measurement:null,protocol_version:"3.0.0",exclusions:[],backgrounds:{},confirmed_channel_ids:[],mask_revision_id:"m",regions:0,channels:[],saturated:[],channel_provenance:[],stains:{},failure:"result_unavailable"}])}));
  await page.reload();await expect(cards(page)).toHaveCount(1);
  await page.getByTestId("file-input").setInputFiles(["b.czi","c.czi","d.czi","e.czi"].map(name=>chosenFile(name)));
  await expect.poll(()=>["field-2","field-3","field-4","field-5"].map(nuclear)).toEqual(["c2","c2","c2","c2"]);await page.waitForTimeout(500);
  expect(nuclear("field-1")).toBe("c1");
});

test("the colour that is shown is the saved one until another one is saved: 測定 uses it",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:path=>({channels:["c1","c2"].map(id=>({channel_id:id,label:id,stain:null})),...(path==="a.czi"?{likely:"c1"}:{nuclei:"c2"})})});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles([chosenFile("a.czi")]);
  const shown=page.getByRole("combobox",{name:/^核の色/}).locator("option:checked"),nuclear=()=>(state.roles.groups.find(group=>group.field_ids.includes("field-1"))?.assignments as Array<{channel_id:string;role:string}>|undefined)?.find(value=>value.role==="nuclear")?.channel_id;
  await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(1);await expect(shown).toHaveText("c1（推測）");expect(nuclear()).toBe("c1");
  // The others say another colour, and that is not saved yet.
  let free!:()=>void;const held=new Promise<void>(done=>{free=done;});
  await page.route("**/channel-assignments",async route=>{if(route.request().method()==="PUT")await held;await route.fallback();});
  const asked=page.waitForRequest(request=>request.method()==="PUT"&&request.url().endsWith("/channel-assignments"));
  await page.getByTestId("file-input").setInputFiles(["b.czi","c.czi","d.czi","e.czi"].map(name=>chosenFile(name)));
  await asked;await page.waitForTimeout(300);await expect(shown).toHaveText("c1（推測）");
  free();await expect(shown).toHaveText("c2（推測）");expect(nuclear()).toBe("c2");
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

/** Images of two colours without a name; the pixels say of each which colour is most like nuclei. */
const unnamedColours=(likely?:string):Found=>({channels:["c1","c2"].map(id=>({channel_id:id,label:id,stain:null})),...(likely?{likely}:{})});
const colourOf=(page:Page)=>page.getByRole("combobox",{name:/^核の色/});
type Imported=Awaited<ReturnType<typeof importWorkspace>>;
/** The colour in which the nuclei of an image are in use. */
const inUse=(state:Imported,id:string)=>state.entries.find(entry=>entry.field_id===id)?.revision_id?.split("_")[1]?.replace("~corrected","");
const measureAll=async(page:Page)=>{await page.getByRole("combobox",{name:"測定する視野",exact:true}).selectOption({label:"全視野"});await page.getByRole("button",{name:"測定",exact:true}).click();};

test("a guess says that it is one until a person picks a colour, also the same one",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:path=>path==="named.czi"?{channels:["DAPI","GFP","NPM1"].map((stain,at)=>({channel_id:`n${at}`,label:stain,stain}))}:unnamedColours("c2")});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles([chosenFile("x.czi"),chosenFile("named.czi")]);
  await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);const colour=colourOf(page),chosen=()=>colour.locator("option:checked");
  // On a phone 色分け stands beside 領域, so that 核の色 with what it says has one row, and the height is left to the image.
  const wide=page.viewportSize()!;await page.setViewportSize({width:390,height:844});await expect(chosen()).toHaveText(/（推測）$/);
  const [own,paint]=await Promise.all([page.getByRole("combobox",{name:"領域",exact:true}),page.getByRole("combobox",{name:"色分け",exact:true})].map(box=>box.boundingBox()));
  expect(paint!.y).toBe(own!.y);expect(paint!.x+paint!.width).toBeLessThanOrEqual(390);expect(Math.min(own!.height,paint!.height)).toBeGreaterThanOrEqual(44);
  await page.setViewportSize(wide);
  await cards(page).filter({hasText:"x"}).first().click();await expect(chosen()).toHaveText("c2（推測）");
  await cards(page).filter({hasText:"named"}).click();await expect(chosen()).toHaveText("DAPI");
  await cards(page).filter({hasText:"x"}).first().click();const runs=state.runs.length;
  await colour.selectOption({label:"c2"});await expect(chosen()).toHaveText("c2");await expect(colour.locator("option",{hasText:"推測"})).toHaveCount(0);
  expect(state.roles.groups.find(group=>group.field_ids.includes("field-1"))?.decided).toBeUndefined();
  // Nothing is looked for again: the colour is the same.
  await page.waitForTimeout(500);expect(state.runs).toHaveLength(runs);await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("測定 that is pressed while the image is prepared is not followed by another detection",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>unnamedColours("c2")});
  let free!:()=>void;const held=new Promise<void>(done=>{free=done;});
  await page.route("**/channel-assignments",async route=>{if(route.request().method()==="PUT")await held;await route.fallback();});
  await open(page,"/workspace?id=w");const saving=page.waitForRequest(request=>request.method()==="PUT"&&request.url().endsWith("/channel-assignments"));
  await page.getByTestId("file-input").setInputFiles([chosenFile("a.czi")]);await saving;
  await page.getByRole("button",{name:"測定",exact:true}).click();free();
  await expect.poll(()=>inUse(state,"field-1")).toBe("c2");await page.waitForTimeout(800);
  expect(state.runs.at(-1)!.purpose).toBe("measurement");await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(0);await expect(cards(page).first()).not.toContainText("未測定");
  await page.reload();await expect(cards(page)).toHaveCount(1);await page.waitForTimeout(500);await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(0);
});

test("another colour is said to hold for the images like it: all are looked at again, and what is in use stays until 測定",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>unnamedColours("c1")}),ids=["field-1","field-2","field-3"],used=()=>ids.map(id=>inUse(state,id)),candidates=()=>cards(page).filter({hasText:"（候補）"});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles(["a.czi","b.czi"].map(name=>chosenFile(name)));
  await expect(candidates()).toHaveCount(2);await measureAll(page);
  await expect.poll(used).toEqual(["c1","c1",undefined]);
  await page.getByTestId("file-input").setInputFiles([chosenFile("c.czi")]);await expect(candidates()).toHaveCount(1);
  await expect(page.getByRole("combobox",{name:"核の色 ほか 2 枚も変わる",exact:true})).toBeVisible();await expect(page.getByText("ほか 2 枚も変わる",{exact:true})).toBeVisible();
  await colourOf(page).selectOption({label:"c2"});
  await expect(candidates()).toHaveCount(3);await expect(cards(page).filter({hasText:"未測定"})).toHaveCount(0);expect(used()).toEqual(["c1","c1",undefined]);
  // The old colour brings back what is in use, also after the page was opened again.
  await page.reload();await expect(candidates()).toHaveCount(3);expect(used()).toEqual(["c1","c1",undefined]);
  await colourOf(page).selectOption({label:"c1"});await expect(candidates()).toHaveCount(1);await expect(cards(page).filter({hasText:"未測定"})).toHaveCount(0);expect(used()).toEqual(["c1","c1",undefined]);
  await colourOf(page).selectOption({label:"c2"});await expect(candidates()).toHaveCount(3);await measureAll(page);
  await expect.poll(used).toEqual(["c2","c2","c2"]);await expect(candidates()).toHaveCount(0);
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("the outlines that come back with their colour say that they hold corrections by hand, and regions that are left out",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>unnamedColours("c1")}),candidates=()=>cards(page).filter({hasText:"（候補）"});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles(["a.czi","b.czi"].map(name=>chosenFile(name)));await expect(candidates()).toHaveCount(2);await measureAll(page);
  await expect.poll(()=>inUse(state,"field-1")).toBe("c1");await colourOf(page).selectOption({label:"c2"});await expect(candidates()).toHaveCount(2);await measureAll(page);await expect.poll(()=>inUse(state,"field-1")).toBe("c2");
  // The service finds what was last in use with the first colour.
  state.corrections["field-1_c1"]=2;Object.assign(state.leftOut,{"field-1_c1":1,"field-2_c1":3});await colourOf(page).selectOption({label:"c1"});await expect(candidates()).toHaveCount(2);
  const said=async()=>{await expect(cards(page).nth(0)).toHaveText(/核 0（候補）修正 2・除外 1$/);await expect(cards(page).nth(1)).toHaveText(/核 0（候補）除外 3$/);await expect(page.getByText("核 · 検出候補 · 手作業の修正 2 · 除外 1",{exact:true})).toBeVisible();};
  await said();expect(inUse(state,"field-1")).toBe("c2");await page.reload();await said();
  await cards(page).nth(1).click();await expect(page.getByText("核 · 検出候補 · 除外 3",{exact:true})).toBeVisible();
  await page.getByRole("button",{name:"この輪郭を使う · 2 視野",exact:true}).click();await expect.poll(()=>inUse(state,"field-1")).toBe("c1");await expect(cards(page).filter({hasText:/修正|除外/})).toHaveCount(0);
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("while another colour is tried the image says which outlines are in use, and is never called unmeasured",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>unnamedColours("c1")}),candidates=()=>cards(page).filter({hasText:"（候補）"});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles(["a.czi","b.czi"].map(name=>chosenFile(name)));await expect(candidates()).toHaveCount(2);await measureAll(page);
  await expect.poll(()=>inUse(state,"field-1")).toBe("c1");await expect(page.getByText(/^使用中/)).toHaveCount(0);state.corrections["field-1_c1"]=2;
  // The detection cannot start: what is in use is all there is to say.
  let refused=true;await page.route("**/v1/workspaces/w/runs",async route=>route.request().method()==="POST"&&refused?route.fulfill({status:503,contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:'{"detail":"analysis_unavailable"}'}):route.fallback());
  await colourOf(page).selectOption({label:"c2"});await expect(cards(page).nth(0)).toHaveText(/核 0（使用中）$/);await expect(cards(page).nth(1)).toHaveText(/核 0（使用中）$/);
  const line=page.getByText("使用中：c1 の核 0・修正 2",{exact:true});await expect(line).toBeVisible();await expect(page.getByText(/未測定/).filter({visible:true})).toHaveCount(0);
  refused=false;await page.reload();await colourOf(page).selectOption({label:"c1"});await expect(cards(page).filter({hasText:/使用中|候補/})).toHaveCount(0);
  await colourOf(page).selectOption({label:"c2"});await expect(candidates()).toHaveCount(2);await expect(line).toBeVisible();
  await page.setViewportSize({width:390,height:844});await expect(line).toBeInViewport({ratio:1});expect((await line.boundingBox())!.height).toBeLessThan(26);await page.setViewportSize({width:1280,height:720});
  // Used, the new ones are what is in use.
  await page.getByRole("button",{name:"この輪郭を使う · 2 視野",exact:true}).click();await expect.poll(()=>inUse(state,"field-1")).toBe("c2");await expect(page.getByText(/^使用中/)).toHaveCount(0);
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("the candidates are read out once when they arrive, and the keyboard goes on after 測定 and after 「この輪郭を使う」",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>unnamedColours("c1")}),candidates=()=>cards(page).filter({hasText:"（候補）"}),said=page.locator("header [role=status]").first();
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles(["a.czi","b.czi","c.czi"].map(name=>chosenFile(name)));await expect(candidates()).toHaveCount(3);await expect(said).toHaveText("検出候補：3 視野");
  // Opened again, the analysis has them already: nothing has come.
  await page.reload();await expect(candidates()).toHaveCount(3);await expect(page.getByRole("button",{name:"測定",exact:true})).toBeEnabled();await page.waitForTimeout(800);await expect(said).toHaveText("",{timeout:1});
  // So it is where a run goes on, with which the page opens before they are read, and which ends without anything found.
  let goes="running";const extra=()=>({...state.runs.at(-1)!,id:"run-90",created:99,updated:99,spec_current:true,state:goes,steps:[{...state.runs.at(-1)!.steps[0],state:goes,revision_id:null,recipe:null}]});
  await page.route(/\/v1\/workspaces\/w\/runs(\/run-90(\?.*)?)?$/,async route=>{if(!goes||route.request().method()!=="GET")return route.fallback();
    const all=[extra(),...state.runs.map(run=>({...run,spec_current:true}))];await route.fulfill({contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:JSON.stringify(new URL(route.request().url()).pathname.endsWith("/runs")?all:extra())});});
  await page.reload();await expect(said).toContainText("保存した処理を再開中");goes="cancelled";await expect(candidates()).toHaveCount(2);await expect(page.getByRole("button",{name:"測定",exact:true})).toBeEnabled();await page.waitForTimeout(800);await expect(said).toHaveText("",{timeout:1});
  goes="";await page.reload();await expect(candidates()).toHaveCount(3);
  const measure=page.getByRole("button",{name:"測定",exact:true});await cards(page).nth(1).click();await measure.focus();await page.keyboard.press("Enter");await expect.poll(()=>inUse(state,"field-2")).toBe("c1");await expect(measure).toBeFocused();
  await cards(page).nth(0).click();await page.getByRole("button",{name:"この輪郭を使う · 2 視野",exact:true}).focus();await page.keyboard.press("Enter");await expect.poll(()=>inUse(state,"field-1")).toBe("c1");await expect(cards(page).nth(0)).toBeFocused();
  await colourOf(page).selectOption({label:"c2"});await expect(candidates()).toHaveCount(3);await measureAll(page);await expect.poll(()=>inUse(state,"field-1")).toBe("c2");await expect(said).toHaveText("");
  state.corrections["field-1_c1"]=2;await colourOf(page).selectOption({label:"c1"});await expect(candidates()).toHaveCount(3);await expect(said).toHaveText("検出候補：3 視野・手作業の修正 2");
  // 統計 says how many corrections wait as well.
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"統計",exact:true}).click();await expect(page.getByRole("group",{name:"検出した輪郭",exact:true}).getByText("検出した輪郭：3 視野 · 手作業の修正 2",{exact:true})).toBeVisible();
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

/** The assistant's answer: the nuclei are in `channel`, or in one of several, and the size of the nucleoli is asked for. */
async function answers(page:Page,channel:string,among=[channel]){
  const detector={engine:"fiji-stardist-2d",model:"Versatile (fluorescent nuclei)",probability:.5,nms:.3,percentile_low:1,percentile_high:99.8},messages:Array<Record<string,unknown>>=[];
  await page.route(/\/(proposal-drafts|assistant-messages(\/\w+)?)$/,async route=>{const request=route.request(),path=new URL(request.url()).pathname,headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,PATCH,OPTIONS"};
    const json=(body:unknown)=>route.fulfill({headers,contentType:"application/json",body:JSON.stringify(body)});
    if(request.method()==="OPTIONS")return route.fulfill({status:204,headers});
    if(path.endsWith("/assistant-messages"))return json({messages});
    if(!path.endsWith("/proposal-drafts"))return json(Object.assign(messages[0],{effect:request.postDataJSON().effect}));
    const body=request.postDataJSON();messages.push({id:"m1",field_id:body.field_id??null,created:1,text:body.goal,state:"answered",reply:"核小体を測ります。",applicable:true,reasons:[],stage:null,effect:"none"});
    const draft={recipe:"nuclear-intensity",channels:["c1","c2","c3"].map(token=>({token,stain:null,role:token===channel?"nuclear":"measure",reason:""})),metrics:[{metric:"area",channel:null,region:"nucleoli"}],statistics:{kind:"descriptive",test:null,omnibus:null,association:null,x:null,y:null},additional_analyses:[],figures:[],missing_information:[],reference_ids:[],rationale:"",
      processing:{version:"1.0.0",nuclei:{channel,detection_max_side_px:null,detector},nucleoli:null,signal:null,cells:null},background:{mode:"raw"},gfp_selection:null};
    return json({proposal:{protocol:"1.1.0",origin:"llm-draft",requires_adoption:true,draft,needs_confirmation:among,model:"fixture",prompt_version:"fixture",context_sha256:"0".repeat(64)},channels:["c1","c2","c3"].map(id=>({token:id,channel_id:id,stain:null})),fields:[],message:messages[0]});});
}
async function askFor(page:Page,action:string){
  await page.getByRole("textbox",{name:"AIへの指示"}).fill("核小体の大きさを測って");await page.getByRole("button",{name:"AIへ送信"}).click();
  const confirm=page.getByRole("button",{name:"確認して送信"}),button=page.getByRole("list",{name:"AI との会話"}).getByRole("button",{name:action,exact:true});
  await expect(confirm.or(button).first()).toBeVisible();if(await confirm.isVisible())await confirm.click();await button.click();
}
for(const [action,looked] of [["設定を適用",true],["適用して試行",false]] as const)test(`an answer of another colour that is about nucleoli, 「${action}」: ${looked?"the nuclei of all images are looked for again":"what the trial finds is not replaced"}`,async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>unnamedColours("c1")}),started:Array<{target:string;purpose:string;field_ids:string[]}>=[];await answers(page,"c2");
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles(["a.czi","b.czi"].map(name=>chosenFile(name)));
  await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);await measureAll(page);await expect.poll(()=>inUse(state,"field-2")).toBe("c1");
  page.on("request",request=>{if(request.method()==="POST"&&request.url().endsWith("/runs"))started.push(request.postDataJSON());});
  await askFor(page,action);
  const runs=()=>started.map(({target,purpose,field_ids})=>[target,purpose,field_ids.length]);
  if(looked){await expect.poll(runs).toEqual([["nuclei","preview",2]]);
    // Taken back, the colour of before shows what is in use again, and nothing else is run.
    await page.getByRole("button",{name:"AIによる設定変更を戻す",exact:true}).click();await expect(colourOf(page).locator("option:checked")).toHaveText("c1（推測）");await page.waitForTimeout(1500);expect(runs()).toHaveLength(1);}
  else{await expect.poll(runs).toEqual([["nucleoli","preview",1]]);await page.waitForTimeout(1500);expect(runs()).toHaveLength(1);}
  expect(["field-1","field-2"].map(id=>inUse(state,id))).toEqual(["c1","c1"]);expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

for(const way of ["confirmed among several","taken back"] as const)test(`a colour of an answer that is ${way} while nucleoli are worked on: the nuclei of all images are looked for again`,async({page,context})=>{
  const several=way==="confirmed among several",state=await importWorkspace(page,context,{existing:true,find:()=>({channels:["c1","c2","c3"].map(id=>({channel_id:id,label:id,stain:null})),likely:"c1"})}),started:Array<{target:string;field_ids:string[]}>=[];
  await answers(page,"c2",several?["c2","c3"]:undefined);
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles(["a.czi","b.czi"].map(name=>chosenFile(name)));await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);
  if(several){await measureAll(page);await expect.poll(()=>inUse(state,"field-2")).toBe("c1");}
  // The region that is saved is the nucleoli, as after a measurement of them. The cards then speak of the nucleoli.
  state.specification={version:state.specification.version+1,spec:{...state.specification.spec,target:"nucleoli"} as NonNullable<typeof state.specification.spec>};await page.reload();await expect(colourOf(page).locator("option:checked")).toHaveText("c1（推測）");
  page.on("request",request=>{if(request.method()==="POST"&&request.url().endsWith("/runs"))started.push(request.postDataJSON());});
  const runs=()=>started.map(({target,field_ids})=>[target,field_ids.length]);
  await askFor(page,several?"核染色に c2 を指定":"設定を適用");await expect.poll(runs).toEqual([["nuclei",2]]);await expect(colourOf(page).locator("option:checked")).toHaveText("c2");
  if(!several){await page.getByRole("button",{name:"AIによる設定変更を戻す",exact:true}).click();await expect(colourOf(page).locator("option:checked")).toHaveText("c1（推測）");
    await expect.poll(runs).toEqual([["nuclei",2],["nuclei",2]]);expect(state.runs.at(-1)!.steps[0].recipe.defining_channel_id).toBe("c1");}
  // What was found stays when the same answer is applied, or another message is sent, which save the region that is worked on.
  if(several){await page.getByRole("list",{name:"AI との会話"}).getByRole("button",{name:"設定を適用",exact:true}).click();await expect(page.getByRole("button",{name:"AIによる設定変更を戻す",exact:true})).toBeVisible();await expect(colourOf(page).locator("option:checked")).toHaveText("c2");}
  else{await page.getByRole("textbox",{name:"AIへの指示"}).fill("もう一度");await page.getByRole("button",{name:"AIへ送信"}).click();await expect(page.getByRole("list",{name:"AI との会話"}).getByText("もう一度",{exact:true})).toBeVisible();}
  await page.waitForTimeout(1500);await page.getByRole("combobox",{name:"領域",exact:true}).selectOption({label:"核"});await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("測定 of the image that is chosen uses that one: the others of the same detection stay candidates, also when the page is opened again",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>stained}),ids=["field-1","field-2","field-3"],used=()=>ids.filter(id=>inUse(state,id)),candidates=()=>cards(page).filter({hasText:"（候補）"});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles(["a.czi","b.czi","c.czi"].map(name=>chosenFile(name)));await expect(candidates()).toHaveCount(3);expect(state.runs.map(run=>run.steps.length)).toEqual([3]);
  await cards(page).nth(1).click();await expect(page.getByRole("combobox",{name:"測定する視野",exact:true}).locator("option:checked")).toHaveText("選択視野");await page.getByRole("button",{name:"測定",exact:true}).click();
  await expect.poll(used).toEqual(["field-2"]);await expect(candidates()).toHaveCount(2);await expect(cards(page).nth(1)).toHaveText(/核 0$/);
  await page.reload();await expect(candidates()).toHaveCount(2);await expect(cards(page).filter({hasText:"未測定"})).toHaveCount(0);
  // Also when a later image was found and used meanwhile.
  await page.getByTestId("file-input").setInputFiles([chosenFile("d.czi")]);await expect(candidates()).toHaveCount(3);await cards(page).nth(3).click();await page.getByRole("button",{name:"測定",exact:true}).click();
  await expect.poll(()=>inUse(state,"field-4")).toBe("c1");await page.reload();await expect(candidates()).toHaveCount(2);await expect(cards(page).filter({hasText:"未測定"})).toHaveCount(0);
  // Nothing was looked for again, and one press uses the others.
  await cards(page).nth(0).click();await page.getByRole("button",{name:"この輪郭を使う · 2 視野",exact:true}).click();await expect.poll(used).toEqual(ids);await expect(candidates()).toHaveCount(0);
  expect(state.runs).toHaveLength(2);expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("an image that is left out is not used with the others, and has its candidate when it is taken back",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>stained}),ids=["field-1","field-2","field-3"],used=()=>ids.filter(id=>inUse(state,id)),candidates=()=>cards(page).filter({hasText:"（候補）"});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles(["a.czi","b.czi","c.czi"].map(name=>chosenFile(name)));await expect(candidates()).toHaveCount(3);
  await cards(page).nth(2).click();await page.getByRole("button",{name:"この視野を除外",exact:true}).click();await expect(page.getByRole("button",{name:"この視野を戻す",exact:true})).toBeVisible();
  await cards(page).nth(0).click();await page.getByRole("button",{name:"この輪郭を使う · 2 視野",exact:true}).click();await expect.poll(used).toEqual(["field-1","field-2"]);
  await cards(page).nth(2).click();await page.getByRole("button",{name:"この視野を戻す",exact:true}).click();await expect(candidates()).toHaveCount(1);await expect(cards(page).nth(2)).toContainText("（候補）");
  expect(used()).toEqual(["field-1","field-2"]);expect(state.runs).toHaveLength(1);expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("統計 after 測定 of one image says what is in use beside what waits, which is used or left out with one press",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>stained}),out=()=>state.entries.filter(entry=>entry.exclusion_reason).map(entry=>[entry.field_id,entry.exclusion_reason]);
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles(["a.czi","b.czi","c.czi"].map(name=>chosenFile(name)));await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(3);
  const statistics=page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"統計",exact:true}),waiting=page.getByRole("group",{name:"検出した輪郭",exact:true});
  // Nothing is in use yet: to leave out all of them is no way on.
  await statistics.click();await expect(waiting).toContainText("検出した輪郭：3 視野");await expect(waiting).not.toContainText("使用中");await expect(waiting.getByRole("button")).toHaveCount(1);
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"画像",exact:true}).click();await cards(page).nth(1).click();await page.getByRole("button",{name:"測定",exact:true}).click();await expect.poll(()=>inUse(state,"field-2")).toBe("c1");
  await statistics.click();await expect(waiting.getByText("検出した輪郭：2 視野",{exact:true})).toBeVisible();await expect(waiting.getByText("使用中：1 視野",{exact:true})).toBeVisible();await expect(waiting.getByRole("button",{name:"この輪郭を使う · 2 視野",exact:true})).toBeVisible();
  await expect(waiting.getByRole("listitem")).toHaveText(["a","c"]);
  await waiting.getByRole("button",{name:"この 2 視野を除外",exact:true}).click();await expect(waiting).toHaveCount(0);
  await expect.poll(out).toEqual([["field-1","利用者が解析対象から除外"],["field-3","利用者が解析対象から除外"]]);
  // The keyboard goes on where it is taken back, and what was found is there again.
  const left=page.getByText("除外 2",{exact:true});await expect(left).toBeFocused();await left.click();await page.getByRole("button",{name:"この 2 視野を戻す",exact:true}).click();await expect(waiting).toContainText("検出した輪郭：2 視野");
  expect(inUse(state,"field-1")).toBeUndefined();expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("using the outlines leaves the colours that are shown",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>({channels:["c1","c2","c3"].map(id=>({channel_id:id,label:id,stain:null})),likely:"c1"})});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles([chosenFile("a.czi")]);await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(1);
  const merged=page.getByRole("group",{name:"染色",exact:true});await expect(merged).toContainText("3/3");
  await page.getByRole("button",{name:/輪郭を使う/}).first().click();await expect.poll(()=>inUse(state,"field-1")).toBe("c1");await page.waitForTimeout(300);
  await expect(merged).toContainText("3/3");
});

test("測定 of all images measures what is decided, and the others with their answers, one kind after the other",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:path=>path==="a.czi"?unnamedColours("c1"):path==="b.czi"?unnamedColours():{channels:["c1","c2","c3"].map(id=>({channel_id:id,label:id,stain:null}))}});
  await page.route("**/v1/workspaces/w/region-fields",async route=>route.fallback());
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles(["b.czi","c.czi"].map(name=>chosenFile(name)));
  await expect(cards(page).filter({hasText:"核の色を選択"})).toHaveCount(2);const question=page.getByRole("region",{name:"核の色",exact:true});
  await cards(page).filter({hasText:"b"}).first().click();await measureAll(page);
  // The question has the keyboard: 測定 waits for it.
  await expect(question.getByRole("button",{name:"c1",exact:true})).toBeFocused();
  await question.getByRole("button",{name:"c1",exact:true}).click();await expect.poll(()=>inUse(state,"field-1")).toBe("c1");
  await expect(page.getByRole("alert").filter({hasText:/核/})).toHaveCount(0);await expect(cards(page).filter({hasText:"失敗"})).toHaveCount(0);
  await cards(page).filter({hasText:"c"}).last().click();await question.getByRole("button",{name:"c3",exact:true}).click();
  await expect.poll(()=>inUse(state,"field-2")).toBe("c3");expect(state.runs.filter(({purpose})=>purpose==="measurement").map(({steps})=>steps.map(({field_id})=>field_id))).toEqual([["field-1"],["field-2"]]);
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("the keyboard stays at 核の色, and a second colour waits for its turn",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>({channels:["c1","c2","c3"].map(id=>({channel_id:id,label:id,stain:null})),likely:"c1"})});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles([chosenFile("a.czi")]);await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(1);
  let free!:()=>void;const held=new Promise<void>(done=>{free=done;}),saved:string[]=[];
  await page.route("**/channel-assignments",async route=>{if(route.request().method()==="PUT"){saved.push((route.request().postDataJSON().assignments as Array<{channel_id:string;role:string}>).find(({role})=>role==="nuclear")!.channel_id);await held;}await route.fallback();});
  const colour=colourOf(page);await colour.focus();await colour.selectOption("c2");await expect.poll(()=>saved).toEqual(["c2"]);
  await expect(colour).toBeFocused();await expect(colour).toBeEnabled();await expect(colour).toHaveValue("c2");
  await colour.selectOption("c3");await expect(colour).toHaveValue("c3");free();
  await expect.poll(()=>saved).toEqual(["c2","c3"]);await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(1);await expect(colour).toBeFocused();await expect(colour).toHaveValue("c3");
  await expect(cards(page).filter({hasText:"検出待ち"})).toHaveCount(0);expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("one colour is asked about never, and a guess is changed in one step beside the image",async({page,context})=>{
  const unnamed=(...ids:string[])=>ids.map(id=>({channel_id:id,label:id,stain:null}));
  const state=await importWorkspace(page,context,{existing:true,find:path=>path==="one.czi"?{channels:unnamed("c1")}:{channels:unnamed("c1","c2"),likely:"c2"}});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles([chosenFile("one.czi"),chosenFile("two.czi")]);
  await expect(cards(page)).toHaveCount(2);await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);
  const colour=page.getByRole("combobox",{name:/^核の色/}),nuclear=(id:string)=>(state.roles.groups.find(group=>group.field_ids.includes(id))?.assignments as Array<{channel_id:string;role:string}>|undefined)?.find(value=>value.role==="nuclear")?.channel_id;
  await expect(page.getByRole("group",{name:/^one/}).first()).toBeVisible();await expect(colour).toHaveCount(0);
  await cards(page).filter({hasText:"two"}).click();await expect(colour.locator("option:checked")).toHaveText("c2（推測）");
  expect([nuclear("field-1"),nuclear("field-2")]).toEqual(["c1","c2"]);
  await colour.selectOption({label:"c1"});await expect.poll(()=>nuclear("field-2")).toBe("c1");expect(nuclear("field-1")).toBe("c1");
  await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);await expect(page.getByRole("region",{name:"核の色",exact:true})).toHaveCount(0);
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

/** 染色対応, which lies in the menu of the image. */
async function openStains(page:Page){
  await page.locator("summary[aria-label='画像の設定']").click();await page.getByRole("button",{name:"染色対応",exact:true}).click({timeout:5000});
  await expect(page.getByLabel("c2の役割")).toBeVisible({timeout:5000});
}
const second={channels:[{channel_id:"c1",label:"c1",stain:null},{channel_id:"c2",label:"DAPI",stain:"DAPI",identity_source:"ome_metadata" as const}]};
for(const held of ["request","answer"])test(`a press while the stains of new images are being saved is not lost (the ${held} is held)`,async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>second});
  let first=true,free!:()=>void,sent!:()=>void;const until=new Promise<void>(done=>{free=done;}),saving=new Promise<void>(done=>{sent=done;});
  await page.route("**/channel-assignments",async route=>{
    if(route.request().method()!=="PUT"||state.roles.version||!first)return route.fallback();
    first=false;const fulfill=route.fulfill.bind(route);
    if(held==="answer")route.fulfill=async answer=>{sent();await until;return fulfill(answer);};else{sent();await until;}
    return route.fallback();});
  await open(page,"/workspace?id=w");
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"実験",exact:true}).click();
  await page.getByTestId("file-input").setInputFiles([chosenFile("A.czi")]);await saving;
  // The kind of the experiment, and the stains.
  await page.getByRole("button",{name:/1 群の記述/}).click({timeout:5000});
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"画像",exact:true}).click();
  await openStains(page);await expect(page.getByLabel("c2の役割")).toHaveValue("nuclear");
  await page.getByLabel("c1の染色名").fill("F-actin");await page.getByRole("button",{name:"保存",exact:true}).click({timeout:5000});
  expect(state.roles.version).toBe(held==="answer"?1:0);free();
  await expect(page.getByLabel("c2の役割")).toHaveCount(0);await expect.poll(()=>state.specification.spec?.experiment?.layout).toBe("single");
  expect(state.roles.groups.map(({assignments})=>assignments)).toEqual([[{channel_id:"c1",stain:"F-actin",role:"measure"},{channel_id:"c2",stain:"DAPI",role:"nuclear"}]]);
  await expect(page.getByRole("main").getByRole("alert").filter({hasText:/\S/})).toHaveCount(0);expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("the stains that are open show what is found meanwhile, and keep what the researcher has changed",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>second});
  // The first image is there, and its stains are saved once the second one is.
  state.service.until=1;
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles(["A.czi","B.czi"].map(name=>chosenFile(name)));
  await expect(cards(page)).toHaveCount(1);await openStains(page);await expect(page.getByLabel("c2の役割")).toHaveValue("nuclear");
  await page.getByLabel("c1の染色名").fill("F-actin");expect(state.roles.version).toBe(0);
  state.service.until=Infinity;await expect.poll(()=>state.roles.version).toBe(1);await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);
  await expect(page.getByLabel("c1の染色名")).toHaveValue("F-actin");await expect(page.getByLabel("c2の役割")).toHaveValue("nuclear");
  // Another choice of the researcher is one, too: no second colour shows the nuclei beside it.
  await page.getByLabel("c1の役割").selectOption("nuclear");await expect(page.getByLabel("c2の役割")).toHaveValue("measure");
  await page.getByLabel("c2の役割").selectOption("nuclear");await expect(page.getByLabel("c1の役割")).toHaveValue("measure");
  await page.getByRole("button",{name:"保存",exact:true}).click();await expect(page.getByLabel("c2の役割")).toHaveCount(0);
  expect(state.roles.groups.map(({assignments})=>assignments)).toEqual([[{channel_id:"c1",stain:"F-actin",role:"measure"},{channel_id:"c2",stain:"DAPI",role:"nuclear"}]]);
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("the keyboard stays in the workspace when the last file of the list is taken out",async({page,context})=>{
  await importWorkspace(page,context,{existing:true,find:path=>path==="broken.czi"?damaged:stained});
  await open(page,"/workspace?id=w");
  await page.getByTestId("file-input").setInputFiles(["A.czi","broken.czi"].map(name=>chosenFile(name)));
  await page.getByRole("button",{name:"取込 1件",exact:true}).click();
  const out=files(page).getByRole("button",{name:/取り込みから外す$/});await out.focus();await page.keyboard.press("Enter");
  await expect(files(page)).toHaveCount(0);await expect(page.getByRole("button",{name:"AIの会話を開く",exact:true})).toBeFocused();
});

test("files that gave no image are explained at once, and go on with what they lacked",async({page,context})=>{
  let folder=false;
  const state=await importWorkspace(page,context,{find:path=>path==="s_C001.tif"?(folder=true,{without:{why:"part_of_another",reason:"「s_C001.tif」は、ほかのファイルの一部",next:null,needs:[]}}):folder?{name:"Image1"}
    :{without:{why:"companions_missing",reason:"「Image1.oif」の画像は、一緒に保存された「Image1.oif.files」に入っている",next:"「Image1.oif.files」を選んで足す。",needs:["Image1.oif.files"]}}});
  await open(page,"/workspace");
  await expect(page.getByText("顕微鏡のファイルのまま、どの形式でも選べます。ここにドロップしても追加できます。",{exact:true})).toBeVisible();
  await page.getByTestId("file-input").setInputFiles([chosenFile("Image1.oif")]);
  // In the place where the images were looked for, without opening anything.
  const start=page.getByRole("region",{name:"画像を追加",exact:true}),said=start.getByRole("listitem").filter({hasText:"Image1.oif.files"});
  await expect(said).toContainText("「Image1.oif.files」を選んで足す。");await expect(page.getByRole("button",{name:/^取込/})).toHaveCount(0);
  await expect(start.getByRole("button",{name:"画像を選択",exact:true})).toBeEnabled();
  const chooser=page.waitForEvent("filechooser");await said.getByRole("button",{name:"ファイルを選ぶ",exact:true}).click();
  // Its files come first this time: the folder is there when the other one is read.
  folder=true;await (await chooser).setFiles([chosenFile("s_C001.tif")]);
  await expect(cards(page)).toHaveCount(1);await expect(cards(page).first()).toHaveAttribute("title","Image1");
  expect(state.service.imports()).toHaveLength(1);expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("a file that gave no image is taken out of the import in one press, and another copy takes the place of a broken one",async({page,context})=>{
  const note:Found={without:{why:"not_an_image",reason:"画像ではないファイル",next:null,needs:[]}};
  const state=await importWorkspace(page,context,{find:(path,content)=>path.endsWith(".txt")?note:content==="broken"?damaged:{}});
  await open(page,"/workspace");
  await page.getByTestId("file-input").setInputFiles([chosenFile("A01.czi"),chosenFile("patients.txt"),chosenFile("A02.czi","broken"),chosenFile("A03.czi","broken")]);
  await expect(cards(page)).toHaveCount(1);await page.getByRole("button",{name:"取込 2件",exact:true}).click();
  const row=(text:string)=>files(page).getByRole("listitem").filter({hasText:text});
  await files(page).getByText("画像ではないファイル 1 個",{exact:true}).click();
  // Nothing is asked before: the file of the researcher stays where it is.
  await row("patients.txt").getByRole("button",{name:"取り込みから外す",exact:true}).press("Enter");await expect(row("patients.txt")).toHaveCount(0);
  // The keyboard goes on in the list.
  await expect(files(page).getByRole("region",{name:"取り込んだファイル"})).toBeFocused();
  expect(state.service.sent()).not.toContain("patients.txt");await expect(row("A02.czi、A03.czi")).toHaveCount(1);
  const chooser=page.waitForEvent("filechooser");await row("A02.czi").getByRole("button",{name:"ファイルを選ぶ",exact:true}).click();await (await chooser).setFiles([chosenFile("A02.czi","image")]);
  await expect(cards(page)).toHaveCount(2);await expect(row("A03.czi")).toHaveCount(1);await expect(row("A02.czi")).toHaveCount(0);
  // For a broken file a file is chosen, and no folder.
  await expect(row("A03.czi").getByRole("button",{name:"フォルダーを選ぶ",exact:true})).toHaveCount(0);
  await row("A03.czi").getByRole("button",{name:"取り込みから外す",exact:true}).click();
  await expect(files(page)).toHaveCount(0);await expect(page.getByRole("button",{name:/^取込/})).toHaveCount(0);await expect(cards(page)).toHaveCount(2);
  expect(state.service.imports()).toMatchObject([{progress:{files:2}}]);expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("the list is put away in one step: a choice without any image is forgotten, one that gave some stays",async({page,context})=>{
  const note:Found={without:{why:"not_an_image",reason:"画像ではないファイル",next:null,needs:[]}};
  const state=await importWorkspace(page,context,{find:path=>path.endsWith(".txt")?note:path==="broken.czi"?damaged:{}});
  await open(page,"/workspace");
  // A document is surely no image: it stays on the computer. A text may belong to an image: the service says what it is.
  await page.getByTestId("file-input").setInputFiles(["a.txt","b.txt","memo.docx"].map(name=>chosenFile(name)));
  const start=page.getByRole("region",{name:"画像を追加",exact:true}),away=page.getByRole("button",{name:"この一覧を消す",exact:true});
  await expect(start.getByRole("listitem").filter({hasText:"a.txt、b.txt"})).toContainText("画像ではなかったもの");
  await expect(start.getByRole("listitem").filter({hasText:"memo.docx"})).toContainText("画像ではないので送っていない");expect(state.service.sent().sort()).toEqual(["a.txt","b.txt"]);
  await away.click();
  await expect(start.getByRole("list",{name:"選ぶ画像の見本"})).toBeVisible();expect(state.service.imports()).toEqual([]);
  // The broken file came with an image: its import stays, and the reason is read once.
  await page.getByTestId("file-input").setInputFiles(["A01.czi","broken.czi"].map(name=>chosenFile(name)));
  await expect(cards(page)).toHaveCount(1);await page.getByRole("button",{name:"取込 1件",exact:true}).click();
  await expect(files(page).getByRole("listitem").filter({hasText:"broken.czi"})).toBeVisible();await away.click();
  await expect(page.getByRole("button",{name:/^取込/})).toHaveCount(0);expect(state.service.imports()).toHaveLength(1);
  await page.reload();await expect(cards(page)).toHaveCount(1);await expect(page.getByRole("button",{name:/^取込/})).toHaveCount(0);
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("a file that cannot be stored is named and holds nothing up, and is sent once more alone",async({page,context})=>{
  const state=await importWorkspace(page,context,{find:()=>stained});let full=true;
  state.service.instead=async(route,method,path)=>{if(!full||method!=="PUT"||!path.endsWith("/files/1"))return false;
    await route.fulfill({status:413,headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},contentType:"application/json",body:'{"detail":"disk_full"}'});return true;};
  await open(page,"/workspace");
  const names=Array.from({length:12},(_,at)=>`${String.fromCharCode(97+at)}.tif`);
  await page.getByTestId("file-input").setInputFiles(names.map(name=>chosenFile(name)));
  // The others are images, and their nuclei are looked for.
  await expect(cards(page)).toHaveCount(11);await expect(line(page)).toHaveText("画像を 11 枚追加");await expect.poll(()=>state.detected.flat().length).toBe(11);
  await page.getByRole("button",{name:"取込 1件",exact:true}).click();const said=files(page).getByRole("listitem").filter({hasText:"b.tif"});
  await expect(said).toContainText("ディスクの空きが足りず、保存できなかったファイル");
  full=false;await said.getByRole("button",{name:"もう一度送る",exact:true}).click();
  await expect(cards(page)).toHaveCount(12);await expect(page.getByRole("button",{name:/^取込/})).toHaveCount(0);
  expect(state.service.imports()).toHaveLength(1);expect(state.pageErrors).toEqual([]);
});

test("a workspace whose images cannot be read says so and is read again, and does not look like an empty one",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>stained});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles([chosenFile("a.tif")]);await expect(cards(page)).toHaveCount(1);
  state.failing="internal_error";await page.reload();
  const said=page.getByRole("region",{name:"画像を読み込めませんでした",exact:true});
  await expect(said).toContainText("サービスの中でエラーが起きました。");await expect(page.getByRole("button",{name:"画像を選択",exact:true})).toHaveCount(0);
  await expect(appAlerts(page).filter({hasText:/\S/})).toHaveCount(1);
  // Asked for too early, it says the same.
  await said.getByRole("button",{name:"もう一度読み込む",exact:true}).click();await expect(said).toBeVisible();
  state.failing="";await said.getByRole("button",{name:"もう一度読み込む",exact:true}).click();
  await expect(cards(page)).toHaveCount(1);await expect(said).toHaveCount(0);expect(state.pageErrors).toEqual([]);
});

test("another window shows what is being sent, offers nothing that would end it, and shows the images when they are there",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>stained});let hold=true;
  state.service.instead=async(route,method,path)=>{if(method==="PUT"&&path.endsWith("/files/1"))while(hold)await new Promise(done=>setTimeout(done,50));return false;};
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles(["a.tif","b.tif"].map(name=>chosenFile(name)));
  await expect.poll(()=>state.service.sent()).toEqual(["a.tif"]);
  const other=await context.newPage();await lightReads(other);await open(other,"/workspace?id=w");
  await expect(other.getByText("ほかの画面で取り込み中：1 / 2",{exact:true})).toBeVisible();
  for(const name of ["やめる","続ける","取り込みを中止"])await expect(other.getByRole("button",{name,exact:true})).toHaveCount(0);
  hold=false;await expect(cards(page)).toHaveCount(2);await expect(cards(other)).toHaveCount(2);
  await expect(other.getByText("ほかの画面で取り込み中",{exact:false})).toHaveCount(0);
  // Their nuclei are looked for by the window that brought them.
  await expect.poll(()=>state.detected).toEqual([["field-1","field-2"]]);expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("images added to a cell of the experiment stand there as they come, also when the page is read again meanwhile, and stay out once taken out",async({page,context})=>{
  const state=await importWorkspace(page,context,{find:()=>stained});state.service.until=1;
  await open(page,"/workspace");
  const views=page.getByRole("navigation",{name:"作業の切替"});
  await views.getByRole("button",{name:"実験",exact:true}).click();await page.getByRole("button",{name:/^2 画面/}).click();
  const design=()=>state.specification.spec!.experiment!;
  await expect.poll(()=>state.specification.spec?.experiment?.groups.length).toBe(2);
  const treated=design().groups.find(group=>group.id!==design().control_group_id)!,cell=page.getByRole("cell").filter({hasText:treated.label}).first();
  const chooser=page.waitForEvent("filechooser");await cell.getByRole("button",{name:"画像を追加",exact:true}).click();
  await (await chooser).setFiles(["1.czi","2.czi","3.czi"].map(name=>chosenFile(name)));
  await expect(cell).toContainText("1 視野");await expect(line(page)).toHaveText("画像を読み取り中：1 / 3");
  // The researcher goes on with the names meanwhile, and what is typed is not taken back.
  const name=page.getByLabel("群の名前").last();await name.fill("ActD");await name.press("Tab");
  await expect.poll(()=>design().groups.map(({label})=>label)).toContain("ActD");
  await page.reload();await views.getByRole("button",{name:"実験",exact:true}).click();
  const again=page.getByRole("cell").filter({hasText:"ActD"}).first();await expect(again).toContainText("1 視野");
  // The first one is taken out while the others come: it stays out, at the first time.
  await again.getByRole("button",{name:"1 の割り当てを外す",exact:true}).click();await expect(again).not.toContainText("1 視野");
  state.service.until=Infinity;
  await expect(again).toContainText("2 視野");
  await expect.poll(()=>Object.keys(design().fields??{}).sort()).toEqual(["field-2","field-3"]);
  expect(new Set(Object.values(design().fields!).map(({group_id,run_id})=>`${group_id} ${run_id}`))).toEqual(new Set([`${treated.id} ${design().runs![0].id}`]));
  // The nuclei of the one that came before the page was read again are looked for as well.
  await expect.poll(()=>[...new Set(state.detected.flat())].sort()).toEqual(["field-1","field-2","field-3"]);
  await again.getByRole("button",{name:"2 の割り当てを外す",exact:true}).click();
  await expect.poll(()=>Object.keys(design().fields??{})).toEqual(["field-3"]);
  await page.reload();await views.getByRole("button",{name:"実験",exact:true}).click();
  await expect(again).toContainText("1 視野");await page.waitForTimeout(500);expect(Object.keys(design().fields??{})).toEqual(["field-3"]);
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("an image taken out of its group stays out when the page never heard that it was put there",async({page,context})=>{
  const state=await importWorkspace(page,context,{find:()=>stained});state.service.until=1;
  await open(page,"/workspace");
  const views=page.getByRole("navigation",{name:"作業の切替"}),design=()=>state.specification.spec!.experiment!;
  await views.getByRole("button",{name:"実験",exact:true}).click();await page.getByRole("button",{name:/^2 画面/}).click();
  await expect.poll(()=>state.specification.spec?.experiment?.groups.length).toBe(2);
  // While the others still come, a name is typed: its saving takes the place of the first image along. The service saves both, and its
  // answer is lost with the page.
  let lost=false;
  await page.route("**/analysis-spec",async route=>{
    if(route.request().method()==="PUT"&&!lost&&Object.keys(route.request().postDataJSON().spec?.experiment?.fields??{}).length)route.fulfill=async()=>{lost=true;};
    return route.fallback();});
  let label=design().groups.find(group=>group.id!==design().control_group_id)!.label;const cell=()=>page.getByRole("cell").filter({hasText:label}).first();
  const chooser=page.waitForEvent("filechooser");await cell().getByRole("button",{name:"画像を追加",exact:true}).click();
  await (await chooser).setFiles(["1.czi","2.czi"].map(name=>chosenFile(name)));
  await expect(cell()).toContainText("1 視野");label="ActD";const name=page.getByLabel("群の名前").last();await name.fill(label);await name.press("Tab");
  await expect.poll(()=>lost).toBe(true);expect(Object.keys(design().fields??{})).toEqual(["field-1"]);
  await page.reload();await views.getByRole("button",{name:"実験",exact:true}).click();
  await expect(cell()).toContainText("1 視野");await cell().getByRole("button",{name:"1 の割り当てを外す",exact:true}).click();
  await expect.poll(()=>Object.keys(design().fields??{})).toEqual([]);
  state.service.until=Infinity;
  await expect.poll(()=>Object.keys(design().fields??{})).toEqual(["field-2"]);await page.waitForTimeout(1000);expect(Object.keys(design().fields??{})).toEqual(["field-2"]);
  // Also after the page is read once more.
  await page.reload();await expect(cards(page)).toHaveCount(2);await page.waitForTimeout(1000);expect(Object.keys(design().fields??{})).toEqual(["field-2"]);
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("an image that is taken out of its group stays out, also right after its folders placed it there",async({page,context},testInfo)=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>stained}),root=testInfo.outputPath("images");
  for(const [index,folder] of ["Rep1/DMSO","Rep1/ActD"].flatMap(folder=>[folder,folder]).entries()){mkdirSync(join(root,folder),{recursive:true});writeFileSync(join(root,folder,`${index+1}.tif`),"image");}
  await open(page,"/workspace?id=w");
  await page.getByTestId("folder-input").setInputFiles(root);
  await expect(cards(page)).toHaveCount(4);
  const placed=()=>Object.keys(state.specification.spec?.experiment?.fields??{}).length;
  await expect.poll(placed).toBe(4);
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"実験",exact:true}).click();
  await page.getByRole("button",{name:/の割り当てを外す$/}).first().click();
  await expect.poll(placed).toBe(3);await page.waitForTimeout(1500);expect(placed()).toBe(3);
  await expect(page.getByRole("region",{name:"群・実験回が未割り当ての視野"})).toBeVisible();
  // Images that come later are still placed by their folders.
  const later=testInfo.outputPath("later","images");mkdirSync(join(later,"Rep1/ActD"),{recursive:true});writeFileSync(join(later,"Rep1/ActD/5.tif"),"image 5");
  await page.getByTestId("folder-input").setInputFiles(later);
  await expect(cards(page)).toHaveCount(5);await expect.poll(placed).toBe(4);
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("images that come later are read with the nuclear stain of the ones before, and nobody is asked twice",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>({channels:["c1","c2"].map(id=>({channel_id:id,label:id,stain:null}))})});
  await open(page,"/workspace?id=w");
  await page.getByTestId("file-input").setInputFiles([chosenFile("a.czi")]);
  await page.getByRole("region",{name:"核の色",exact:true}).getByRole("button",{name:"c1",exact:true}).click();
  await expect.poll(()=>state.roles.groups[0]?.field_ids).toEqual(["field-1"]);
  await page.getByTestId("file-input").setInputFiles([chosenFile("b.czi")]);
  await expect(cards(page)).toHaveCount(2);
  // The choice is the researcher's for the first one, and follows from it for the second one.
  await expect.poll(()=>state.roles.groups.map(({field_ids,decided,assignments})=>[field_ids,decided,(assignments as Array<{channel_id:string;role:string}>).find(({role})=>role==="nuclear")?.channel_id])).toEqual([[["field-1"],undefined,"c1"],[["field-2"],"as_person","c1"]]);
  await expect(page.getByRole("region",{name:"核の色",exact:true})).toHaveCount(0);expect(state.pageErrors).toEqual([]);
});

test("the groups and runs come from the meaning of the names: a stain or a place is none, it is said where they were read, and what can mean several things is named",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>stained});
  await open(page,"/workspace?id=w");
  await page.getByTestId("file-input").setInputFiles(["N=1","N=2"].flatMap(run=>["対照","NCL"].flatMap(group=>["P1","P2"].map(mark=>chosenFile(`${run}_${group}_${mark}_XY01.tif`)))));
  await expect(cards(page)).toHaveCount(8);
  await expect(page.getByText("群と実験回：ファイル名（名前にあり、群に使っていない印：P1、P2）")).toBeVisible();
  await page.getByRole("button",{name:"群と実験回を変える",exact:true}).click();
  for(const name of ["対照","NCL","N=1","N=2"])await expect(page.locator(`input[value="${name}"]`).first()).toBeVisible();
  await expect(page.getByRole("region",{name:"群・実験回が未割り当ての視野"})).toHaveCount(0);
  // A mark that may be a difference picks its images in one press, and they are moved together, without a question.
  const move=page.getByRole("region",{name:"画像の移動"}),design=()=>state.specification.spec!.experiment!;
  await move.getByRole("button",{name:"P2",exact:true}).click();
  await expect(move.getByRole("checkbox",{checked:true})).toHaveCount(4);
  const where=move.getByRole("combobox",{name:"選択した視野の移動先"}),go=move.getByRole("button",{name:/^移す/});
  // Choosing with the keyboard moves nothing: the button does, and it keeps the focus.
  await where.focus();await page.keyboard.press("ArrowDown");await page.waitForTimeout(400);expect(state.specification.spec!.experiment!.runs!.map(({label})=>label)).toEqual(["N=1","N=2"]);
  // P2 of two runs is two runs before it is one.
  await expect(where.locator("optgroup").first().locator("option").first()).toHaveText("新しい実験回：N=1 P2、N=2 P2");
  await where.selectOption({label:"新しい実験回：P2"});await go.focus();await page.keyboard.press("Enter");
  await expect(move.getByRole("status")).toHaveText("4 視野を移しました：新しい実験回：P2");await expect(go).toBeFocused();
  await expect.poll(()=>design().runs!.map(({label})=>label)).toEqual(["N=1","N=2","P2"]);
  expect(Object.values(design().fields!).filter(({run_id})=>run_id===design().runs!.at(-1)!.id).map(({group_id})=>design().groups.find(({id})=>id===group_id)!.label).sort()).toEqual(["NCL","NCL","対照","対照"]);
  // The mark has a run now and is not named; that this run holds images of two is. Other images are found by a part of their names.
  await expect(move.getByRole("button",{name:"P2",exact:true})).toHaveCount(0);await expect(move.getByRole("button",{name:"N=2",exact:true})).toBeVisible();
  await move.getByRole("searchbox").fill("P2");await move.getByRole("button",{name:"すべて選択"}).click();await where.selectOption({label:"N=2 · NCL"});await go.click();
  const target=()=>`${design().runs!.find(({label})=>label==="N=2")!.id} ${design().groups.find(({label})=>label==="NCL")!.id}`;
  await expect.poll(()=>Object.values(design().fields!).filter(({run_id,group_id})=>`${run_id} ${group_id}`===target()).length).toBe(5);
  await expect(move.getByRole("checkbox",{checked:true})).toHaveCount(0);expect(Object.keys(design().fields!)).toHaveLength(8);
  // Taken out in one step they wait, and the names do not put them back.
  await move.getByRole("searchbox").fill("対照");await move.getByRole("button",{name:"すべて選択"}).click();
  await where.selectOption({label:"割り当てを外す"});await go.click();await expect(move.getByRole("status")).toHaveText(/視野の割り当てを外しました$/);
  await expect.poll(()=>Object.keys(design().fields!).length).toBe(4);await page.waitForTimeout(1000);expect(Object.keys(design().fields!)).toHaveLength(4);
  // A figure of images that may be two conditions says so as well, and leads to where they are moved.
  for(const view of ["統計","グラフ"]){
    await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:view,exact:true}).click();
    await expect(page.getByRole("paragraph").filter({hasText:/名前にあり、群に使っていない印：.*P1、P2/})).toBeVisible();
  }
  await page.getByRole("button",{name:"群と実験回を変える",exact:true}).click();await expect(move).toBeVisible();
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("images of another line wait beside a comparison that is there",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>stained});
  await open(page,"/workspace?id=w");const design=()=>state.specification.spec?.experiment;
  await page.getByTestId("file-input").setInputFiles(["N=1_DMSO_KO1_01","N=1_DMSO_KO1_02","N=1_ActD_KO1_01","N=1_ActD_KO1_02","N=2_DMSO_KO1_01","N=2_ActD_KO1_01"].map(name=>chosenFile(`${name}.tif`)));await expect(cards(page)).toHaveCount(6);
  await expect.poll(()=>Object.keys(design()?.fields??{}).length).toBe(6);const before=JSON.stringify(design());
  await page.getByTestId("file-input").setInputFiles(["N=1_DMSO_KO2_01","N=1_ActD_KO2_01"].map(name=>chosenFile(`${name}.tif`)));await expect(cards(page)).toHaveCount(8);await page.waitForTimeout(1000);
  expect(JSON.stringify(design())).toBe(before);await expect(page.getByText("群と実験回を作り直しました")).toHaveCount(0);
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("images that stand may come elsewhere when more are added: one line says so, without a question",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>stained});
  await open(page,"/workspace?id=w");const design=()=>state.specification.spec?.experiment,runs=()=>design()?.runs?.map(({label})=>label);
  const add=async(day:string,count:number)=>{const folder=test.info().outputPath(day,"slices");for(const group of ["WT","KO"])for(const image of [1,2]){mkdirSync(folder,{recursive:true});writeFileSync(join(folder,`${group}_${day}_${image}.tif`),`${day} ${group} ${image}`);}await page.getByTestId("folder-input").evaluate(input=>input.setAttribute("webkitdirectory",""));await page.getByTestId("folder-input").setInputFiles(folder);await expect(cards(page)).toHaveCount(count);};
  await add("240512",4);await expect.poll(runs).toEqual(["slices"]);
  const line=page.getByText("群と実験回を作り直しました");await expect(line).toHaveCount(0);
  await add("240519",8);await expect.poll(runs).toEqual(["240512","240519"]);await expect(line).toBeVisible();await expect(line).toHaveAttribute("role","status");
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("how an image was read stands below it, and is changed for all images of its form",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:path=>path.startsWith("stack")?{planes:14}:{}});
  await open(page,"/workspace?id=w");
  await page.getByTestId("file-input").setInputFiles(["stack1.czi","stack2.czi","flat.tif"].map(name=>chosenFile(name)));
  await expect(cards(page)).toHaveCount(3);
  await cards(page).filter({hasText:"stack2"}).click();
  const read=page.getByText("読み方：Z 14 枚：明るさは合計、輪郭は最大値");await expect(read).toBeVisible();
  const dialog=page.getByRole("dialog",{name:"画像の読み方"}),opener=page.getByRole("button",{name:"読み方を変える",exact:true});
  await opener.press("Enter");await expect(dialog).toBeVisible();await opener.press("Escape");await expect(dialog).toHaveCount(0);await opener.click();
  await expect(dialog.getByRole("button",{name:"Z の 14 枚を合わせる",exact:true})).toHaveAttribute("aria-pressed","true");
  await dialog.getByLabel(/^Z の 1 枚だけを使う/).fill("3");await dialog.getByRole("button",{name:"使う",exact:true}).click();
  // The image on screen is the same one, read in the other way.
  await expect(page.getByText("読み方：Z 14 枚のうち、3 枚目")).toBeVisible();await expect(page.getByRole("group",{name:/^stack2/})).toBeVisible();
  expect(state.service.changes).toEqual([{path:"/v1/workspaces/w/reading",body:{field_id:"field-2",scope:"form",reading:expect.objectContaining({heights:{mode:"plane",first:2,last:null}})}}]);
  await expect(cards(page)).toHaveCount(3);await expect(line(page)).toHaveText("画像を 3 枚追加");
  // Stopped before it was read, another change is taken back at the service as well.
  state.service.until=0;await page.getByRole("button",{name:"読み方を変える",exact:true}).click();
  await dialog.getByRole("button",{name:"Z の 14 枚を合わせる",exact:true}).click();await expect(line(page)).toContainText("画像を読み取り中");
  await page.getByRole("button",{name:"取り込みを中止",exact:true}).click();await expect.poll(()=>state.service.changes.length).toBe(3);state.service.until=Infinity;
  expect(state.service.changes[2].body).toMatchObject({field_id:expect.any(String),scope:"form",reading:{heights:{mode:"plane",first:2}}});
  await expect(line(page)).toHaveText("画像を 3 枚追加");await expect(page.getByText("読み方：Z 14 枚のうち、3 枚目")).toBeVisible();await expect(page.getByRole("button",{name:/^取込/})).toHaveCount(0);
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("a guess gives way when images that are surer come later, and one that a researcher has chosen stays",async({page,context})=>{
  const two=(more:object):Found=>({channels:["c1","c2"].map(id=>({channel_id:id,label:id,stain:null})),...more});
  const state=await importWorkspace(page,context,{existing:true,find:path=>two(path==="A.czi"?{likely:"c1"}:{nuclei:"c2"})});
  const nuclear=()=>Object.fromEntries(state.service.fields.map(({id,display_name})=>[display_name,(state.roles.groups.find(group=>group.field_ids.includes(id))?.assignments as Array<{channel_id:string;role:string}>|undefined)?.find(value=>value.role==="nuclear")?.channel_id]));
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles([chosenFile("A.czi")]);
  const colour=page.getByRole("combobox",{name:/^核の色/}),shown=colour.locator("option:checked");await expect(shown).toHaveText("c1（推測）");await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(1);
  await page.getByTestId("file-input").setInputFiles(["B.czi","C.czi"].map(name=>chosenFile(name)));
  await expect.poll(nuclear).toEqual({A:"c2",B:"c2",C:"c2"});await expect(shown).toHaveText("c2（推測）");await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(3);
  // The researcher's own choice stays, and holds for the images that come after it.
  await colour.selectOption("c1");await expect.poll(nuclear).toEqual({A:"c1",B:"c1",C:"c1"});
  expect(state.roles.groups.map(({decided})=>decided)).toEqual([undefined]);
  await page.getByTestId("file-input").setInputFiles([chosenFile("D.czi")]);await expect.poll(nuclear).toEqual({A:"c1",B:"c1",C:"c1",D:"c1"});
  expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

/** Holds the first detection until `end`; `cancelled`: how often the page has asked to end one. */
async function heldDetection(page:Page){
  let end!:()=>void;const ended=new Promise<void>(done=>{end=done;}),told={end:()=>end(),cancelled:0};
  await page.route("**/v1/workspaces/w/runs/run-*",async route=>{await ended;await route.fallback();});
  await page.route("**/v1/workspaces/w/runs/run-*/cancel",async route=>{if(route.request().method()==="POST"){told.cancelled++;end();}await route.fallback();});
  return told;
}
test("the reading is changed while the nuclei are being detected: that detection ends, and all images are detected as they are read then",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:path=>path.startsWith("stack")?{...stained,planes:14}:stained}),detection=await heldDetection(page);
  await open(page,"/workspace?id=w");
  await page.getByTestId("file-input").setInputFiles(["stack.czi","flat.tif"].map(name=>chosenFile(name)));
  await expect(cards(page)).toHaveCount(2);await expect.poll(()=>state.detected.length).toBe(1);
  await cards(page).filter({hasText:"stack"}).click();
  await page.getByRole("button",{name:"読み方を変える",exact:true}).click({timeout:5000});
  const dialog=page.getByRole("dialog",{name:"画像の読み方"});
  await dialog.getByLabel(/^Z の 1 枚だけを使う/).fill("3");await dialog.getByRole("button",{name:"使う",exact:true}).click({timeout:5000});
  await expect(page.getByText("読み方：Z 14 枚のうち、3 枚目")).toBeVisible();expect(detection.cancelled).toBeGreaterThan(0);
  await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);
  expect(state.service.changes).toHaveLength(1);expect(state.detected[0]).toHaveLength(2);
  // The image that was read anew has a new id, which is looked at.
  const ids=state.service.fields.map(({id})=>id);expect(state.detected.slice(1).flat()).toContain(ids.find(id=>!state.detected[0].includes(id)));
  await expect(page.getByRole("main").getByRole("alert").filter({hasText:/\S/})).toHaveCount(0);expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});
test("the pixel size is entered while the nuclei are being detected, and is saved once they are",async({page,context})=>{
  const state=await importWorkspace(page,context,{existing:true,find:()=>stained}),detection=await heldDetection(page),saved:unknown[]=[];
  await page.route("**/v1/workspaces/w/calibration",async route=>{if(route.request().method()!=="PUT")return route.fallback();saved.push(route.request().postDataJSON());
    await route.fulfill({contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:"[]"});});
  await open(page,"/workspace?id=w");await page.getByTestId("file-input").setInputFiles([chosenFile("A.czi")]);
  await expect(cards(page)).toHaveCount(1);await expect.poll(()=>state.detected.length).toBe(1);
  await page.getByText(/^画素：/).getByRole("button",{name:/入力/}).click({timeout:5000});
  const form=page.getByRole("dialog").or(page.locator("form")).filter({has:page.getByRole("button",{name:"変える",exact:true})}).last();
  await form.getByRole("textbox").or(form.getByRole("spinbutton")).first().fill("0.5");await form.getByRole("button",{name:"変える",exact:true}).click({timeout:5000});
  await page.waitForTimeout(500);expect(saved).toEqual([]);
  detection.end();await expect.poll(()=>saved.length).toBe(1);expect(detection.cancelled).toBe(0);expect(state.detected).toHaveLength(1);
  await expect(page.getByRole("main").getByRole("alert").filter({hasText:/\S/})).toHaveCount(0);expect(state.unexpected).toEqual([]);expect(state.pageErrors).toEqual([]);
});

test("what an earlier version could not read is named, and its record is taken away in one step",async({page,context})=>{
  const row=(id:string,name:string)=>({id,field_id:null,revision_id:null,exclusion_reason:null,intake:{names:[name],state:"rejected" as const,stage:"register" as const,code:"unsupported_or_invalid_region_image"}});
  const state=await importWorkspace(page,context,{existing:true,rows:[row("e1","slide.czi"),row("e2","stack.nd2")]});
  await open(page,"/workspace?id=w");
  const start=page.getByRole("region",{name:"画像を追加",exact:true}),said=start.getByRole("listitem").filter({hasText:"slide.czi"});
  await expect(start.getByText("前の版で読めなかった画像 2 枚",{exact:true})).toBeVisible();await expect(said).toContainText("もう一度選ぶと、いまの版で読めることがある。");await expect(said).toContainText("stack.nd2");
  await said.getByRole("button",{name:"記録を消す",exact:true}).click();
  await expect(said).toHaveCount(0);expect(state.rows).toEqual([]);expect(state.pageErrors).toEqual([]);
});

/** Another analysis can be behind the one that is seen, until its work is done. */
const shownIntake=(page:Page)=>page.locator("main:visible").getByTestId("file-input");
/** Files that are chosen are for the analysis that is seen. `w` has images; `next` is the one that is made when a new one gets its first. */
async function beside(page:Page,context:BrowserContext,find:()=>Found=()=>stained){
  const state=await importWorkspace(page,context,{existing:true,find}),next=await importWorkspace(page,context,{id:"next",find});
  const asked:string[]=[];page.on("request",request=>{const id=/\/v1\/workspaces\/([^/]+)\/imports$/.exec(new URL(request.url()).pathname)?.[1];if(id&&request.method()==="POST")asked.push(id);});
  return {state,next,asked,button:page.getByRole("button",{name:"新しいワークスペース",exact:true}),start:page.getByRole("region",{name:"画像を追加",exact:true}),
    choose:(...names:string[])=>shownIntake(page).setInputFiles(names.map(name=>chosenFile(name))),
    none:()=>{for(const one of [state,next]){expect(one.unexpected).toEqual([]);expect(one.pageErrors).toEqual([]);}}};
}
const NEW='button[aria-label="新しいワークスペース"]';

test("新しいワークスペース is pressed as soon as it can be, before the saved analysis is read: that one does not come back, and the files are for the new one",async({page,context})=>{
  const {next,asked,start,choose,state,none}=await beside(page,context);
  await open(page,"/workspace?id=w");await choose("A.czi","B.czi");await expect(cards(page)).toHaveCount(2);await expect(cards(page).first()).toContainText("（候補）");
  // The page presses it itself: the button can be there for a moment only.
  await page.addInitScript(button=>{const look=new MutationObserver(()=>{const found=document.querySelector<HTMLButtonElement>(button);if(found&&!found.disabled){look.disconnect();found.click();(window as Window&{pressed?:boolean}).pressed=true;}});
    look.observe(document,{subtree:true,childList:true,attributes:true});},NEW);
  await page.goto("/workspace?id=w");await page.waitForFunction(()=>(window as Window&{pressed?:boolean}).pressed);
  await expect(start).toBeVisible();await expect(page).not.toHaveURL(/[?&]id=/);
  await page.waitForTimeout(800);await expect(start).toBeVisible();await expect(cards(page)).toHaveCount(0);
  await choose("new.czi");await expect(cards(page)).toHaveCount(1);await expect(cards(page).first()).toHaveAttribute("title","new");
  expect(asked).toEqual(["w","next"]);expect(next.service.sent()).toEqual(["new.czi"]);expect(state.service.sent()).toEqual(["A.czi","B.czi"]);
  await expect(page).toHaveURL(/[?&]id=next(?:&|$)/);none();
});

for(const resumed of [false,true])test(`新しいワークスペース is pressed while the nuclei of the saved analysis are detected${resumed?", which goes on since an earlier page":""}: the files are for the new one, and nothing of the detection comes there`,async({page,context})=>{
  const {state,next,asked,button,start,choose,none}=await beside(page,context);
  // The service has the run, which is under way until the test lets it end.
  let running=true,id="";
  await page.route("**/v1/workspaces/w/runs**",async route=>{
    const last=decodeURIComponent(new URL(route.request().url()).pathname.split("/").at(-1)!);
    if(last.startsWith("run-"))id=last;
    if(!running||!id||route.request().method()!=="GET")return route.fallback();
    const run={id,workspace_id:"w",spec_version:state.specification.version,spec_current:true,target:"nuclei",state:"running",created:1,updated:1,steps:state.detected[0].map(field_id=>({field_id,target:"nuclei",state:"running",revision_id:null,job_id:`job-${field_id}`,recipe:null,error:null}))};
    await route.fulfill({status:200,contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:JSON.stringify(last==="runs"?[run]:last==="waiting"?[]:run)});});
  await open(page,"/workspace?id=w");await choose("A.czi","B.czi");await expect(cards(page)).toHaveCount(2);
  const status=page.locator("header").getByRole("status").first();await expect(status).toContainText("核を検出中");await expect.poll(()=>id).not.toBe("");
  if(resumed){await page.reload();await expect(status).toContainText("保存した処理を再開中");}
  // The press counts, however short the button was there before; the keyboard stays at it.
  await expect(button).toBeEnabled();await button.click();await expect(start).toBeVisible();await expect(cards(page)).toHaveCount(0);await expect(status).toHaveText("");await expect(button).toBeFocused();
  await choose("new.czi");await expect(cards(page)).toHaveCount(1);await expect(cards(page).first()).toHaveAttribute("title","new");await expect(cards(page).first()).toContainText("（候補）");
  running=false;await page.waitForTimeout(1500);
  await expect(cards(page)).toHaveCount(1);await expect(appAlerts(page).filter({hasText:/\S/})).toHaveCount(0);
  expect(asked).toEqual(["w","next"]);expect(next.service.sent()).toEqual(["new.czi"]);expect(next.detected).toEqual([["field-101"]]);expect(state.detected).toHaveLength(1);
  // What was found meanwhile is there when the one before is opened again, and nothing is looked for twice.
  await page.goto("/workspace?id=w");await expect(cards(page)).toHaveCount(2);await expect(cards(page).first()).toContainText("（候補）");expect(state.detected).toHaveLength(1);none();
});

test("新しいワークスペース is pressed while the workspace of the first images is still being made: they stay with it, and the next ones are for the new one",async({page,context})=>{
  const {state,next,asked,button,start,choose,none}=await beside(page,context);let made=0;
  // (The first analysis is ``w``, which the service takes its time to make.)
  await page.route("**/v1/workspaces",async route=>{const method=route.request().method(),headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"};
    if(method==="GET")return route.fulfill({status:200,headers,contentType:"application/json",body:"[]"});
    if(method!=="POST"||made++)return route.fallback();
    await new Promise(done=>setTimeout(done,600));
    return route.fulfill({status:201,headers,contentType:"application/json",body:JSON.stringify({id:"w",title:route.request().postDataJSON().title,active_revision:null,created:1,expires:9999999999,deleted:false})});});
  await open(page,"/workspace");await expect(start).toBeVisible();await choose("old.czi");await expect.poll(()=>made).toBe(1);
  await button.click();await expect(start).toBeVisible();await expect(page.locator("header").getByRole("status").first()).toHaveText("");await expect(shownIntake(page)).toBeEnabled();
  await choose("new.czi");await expect(cards(page)).toHaveCount(1);await expect(cards(page).first()).toHaveAttribute("title","new");
  await expect.poll(()=>[...asked].sort()).toEqual(["next","w"]);await expect.poll(()=>state.service.sent()).toEqual(["old.czi"]);expect(next.service.sent()).toEqual(["new.czi"]);
  await expect(page).toHaveURL(/[?&]id=next(?:&|$)/);await expect.poll(()=>state.service.fields.length).toBe(1);await expect(cards(page)).toHaveCount(1);none();
});

/** What is asked of this address waits until `go`. */
async function heldAnswers(page:Page,address:string,method="GET"){
  let go!:()=>void;const free=new Promise<void>(done=>{go=done;}),told={go:()=>go(),asked:0};
  await page.route(address,async route=>{if(route.request().method()===method){told.asked++;await free;}await route.fallback();});
  return told;
}
for(const waits of [false,true])test(`新しいワークスペース is pressed ${waits?"while 測定 waits for its turn":"during 測定"}: at once, what is chosen next is for the new one, and the measurement is used behind it`,async({page,context})=>{
  const {state,next,button,start,choose,none}=await beside(page,context,()=>unnamedColours("c1"));
  const stains=waits?await heldStains(page):null;
  await open(page,"/workspace?id=w");await choose("A.czi","B.czi");await expect(cards(page)).toHaveCount(2);if(stains)await expect.poll(()=>stains.asked).toBe(1);else await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);
  const run=await heldAnswers(page,"**/v1/workspaces/w/runs/run-*");await measureAll(page);if(!waits)await expect.poll(()=>run.asked).toBe(1);
  await expect(button).toBeEnabled();await button.click();await expect(start).toBeVisible({timeout:2000});await choose("new.czi","new 2.czi");await expect(cards(page)).toHaveCount(2);
  expect(inUse(state,"field-1")).toBeUndefined();stains?.save();run.go();await expect.poll(()=>["field-1","field-2"].map(id=>inUse(state,id))).toEqual(["c1","c1"]);
  expect(state.service.sent()).toEqual(["A.czi","B.czi"]);expect(next.service.sent()).toEqual(["new.czi","new 2.czi"]);expect(inUse(next,"field-101")).toBeUndefined();
  await page.goBack();await expect(cards(page).filter({hasText:/未測定|（候補）/})).toHaveCount(0);await expect(cards(page).first()).toHaveAttribute("title","A");none();
});

test("新しいワークスペース is pressed while the assistant answers: at once, and its answer waits there to be applied",async({page,context})=>{
  const {state,button,start,choose,none}=await beside(page,context,()=>unnamedColours("c1"));await answers(page,"c2");
  await open(page,"/workspace?id=w");await choose("A.czi");await expect(cards(page).first()).toContainText("（候補）");
  const answer=await heldAnswers(page,"**/v1/workspaces/w/proposal-drafts","POST"),roles=state.roles.version,apply=page.getByRole("list",{name:"AI との会話"}).getByRole("button",{name:"設定を適用",exact:true});
  await page.getByRole("textbox",{name:"AIへの指示"}).fill("核小体の大きさを測って");await page.getByRole("button",{name:"AIへ送信"}).click();await page.getByRole("button",{name:"確認して送信"}).click();await expect.poll(()=>answer.asked).toBe(1);
  await button.click();await expect(start).toBeVisible({timeout:2000});await expect(page.getByRole("textbox",{name:"AIへの指示"})).toHaveValue("");
  answer.go();await page.waitForTimeout(1200);await expect(start).toBeVisible();
  // Nothing is applied or started without the person.
  expect(state.runs).toHaveLength(1);expect(state.roles.version).toBe(roles);
  await page.goBack();await expect(apply).toBeVisible();expect(state.runs).toHaveLength(1);expect(state.roles.version).toBe(roles);none();
});

test("新しいワークスペース is pressed while something is saved: at once, also when that never answers; its error stays there",async({page,context})=>{
  const {button,start,choose,none,state}=await beside(page,context),alert=appAlerts(page).filter({hasText:/\S/});
  let answer!:()=>void,asked=0;const free=new Promise<void>(done=>{answer=done;});
  await page.route("**/v1/workspaces/w/runs/*/accept",async route=>{if(route.request().method()!=="POST")return route.fallback();asked++;await free;
    await route.fulfill({status:500,contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:JSON.stringify({detail:"internal_error"})});});
  await open(page,"/workspace?id=w");await choose("A.czi","B.czi");await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);
  await page.getByRole("button",{name:"この輪郭を使う · 2 視野",exact:true}).click();await expect.poll(()=>asked).toBe(1);
  await button.click();await expect(start).toBeVisible({timeout:2000});await expect(shownIntake(page)).toBeEnabled();await choose("new.czi");await expect(cards(page)).toHaveCount(1);
  answer();await page.waitForTimeout(600);await expect(alert).toHaveCount(0);
  await page.goBack();await expect(alert).toHaveCount(1);await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);expect(state.service.sent()).toEqual(["A.czi","B.czi"]);none();
});

/** The run that was started last: its images, and the colour in which their nuclei are looked for. */
const lastRun=(state:Imported)=>{const run=state.runs.at(-1);return run&&[run.purpose,...run.steps.map(({field_id,recipe})=>`${field_id} ${recipe.defining_channel_id}`)];};
/** The next saving of stains waits until `save`. */
async function heldStains(page:Page){
  let save!:()=>void;const free=new Promise<void>(done=>{save=done;}),told={save:()=>save(),asked:0};
  await page.route("**/v1/workspaces/w/channel-assignments",async route=>{if(route.request().method()==="PUT"){told.asked++;await free;}await route.fallback();});
  return told;
}
test("新しいワークスペース is pressed while another 核の色 is saved: at once, and the images whose nuclei were in use are looked at again, once",async({page,context})=>{
  const {state,next,button,start,choose,none}=await beside(page,context,()=>unnamedColours("c1")),candidates=()=>cards(page).filter({hasText:"（候補）"});
  await open(page,"/workspace?id=w");await choose("a.czi","b.czi");await expect(candidates()).toHaveCount(2);await measureAll(page);await expect.poll(()=>inUse(state,"field-2")).toBe("c1");
  const stains=await heldStains(page),runs=state.runs.length;await colourOf(page).selectOption({label:"c2"});await expect.poll(()=>stains.asked).toBe(1);
  await button.click();await expect(start).toBeVisible({timeout:2000});stains.save();await expect.poll(()=>lastRun(state)).toEqual(["preview","field-1 c2","field-2 c2"]);
  await choose("new.czi");await expect(cards(page)).toHaveCount(1);await expect(cards(page).first()).toHaveAttribute("title","new");expect(next.service.sent()).toEqual(["new.czi"]);
  await page.goBack();await expect(candidates()).toHaveCount(2);await expect(colourOf(page).locator("option:checked")).toHaveText("c2");
  await page.waitForTimeout(800);expect(state.runs).toHaveLength(runs+1);expect(inUse(state,"field-1")).toBe("c1");none();
});

test("新しいワークスペース is pressed after another 核の色, while more images are being sent: at once, and the images with that colour are looked at again behind the new one",async({page,context})=>{
  const {state,button,start,choose,none}=await beside(page,context,()=>unnamedColours("c1"));
  await open(page,"/workspace?id=w");await choose("a.czi","b.czi");await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);await measureAll(page);await expect.poll(()=>inUse(state,"field-2")).toBe("c1");
  // Another region is worked on: an analysis that is opened again looks for no nuclei by itself then.
  state.specification={version:state.specification.version+1,spec:{...state.specification.spec,target:"nucleoli"} as NonNullable<typeof state.specification.spec>};await page.reload();await expect(cards(page)).toHaveCount(2);await expect(colourOf(page).locator("option:checked")).toHaveText("c1（推測）");
  let send!:()=>void;const free=new Promise<void>(done=>{send=done;});let asked=0;await page.route("**/v1/workspaces/w/imports/*/files/**",async route=>{asked++;await free;await route.fallback();});
  await choose("c.czi");await expect.poll(()=>asked).toBeGreaterThan(0);const runs=state.runs.length,roles=state.roles.version;
  await colourOf(page).selectOption({label:"c2"});await expect.poll(()=>state.roles.version).toBe(roles+1);await expect(colourOf(page).locator("option:checked")).toHaveText("c2");await page.waitForTimeout(300);expect(state.runs).toHaveLength(runs);
  await button.click();await expect(start).toBeVisible({timeout:2000});
  send();await expect.poll(()=>state.service.fields.length).toBe(3);await expect.poll(()=>lastRun(state)).toEqual(["preview","field-1 c2","field-2 c2"]);none();
});

test("新しいワークスペース is pressed while the colour is saved that 測定 waits for: that measurement is done behind the new one",async({page,context})=>{
  const {state,button,start,choose,none}=await beside(page,context,()=>unnamed);
  await open(page,"/workspace?id=w");await choose("a.czi","b.czi");const picker=page.getByRole("region",{name:"核の色",exact:true});await expect(picker).toBeVisible();await expect(cards(page)).toHaveCount(2);await measureAll(page);
  const stains=await heldStains(page);await picker.getByRole("button",{name:"c1",exact:true}).click();await expect.poll(()=>stains.asked).toBe(1);
  await button.click();await expect(start).toBeVisible({timeout:2000});stains.save();
  await expect.poll(()=>inUse(state,"field-2")).toBe("c1");expect(lastRun(state)).toEqual(["measurement","field-1 c1","field-2 c1"]);await expect(start).toBeVisible();
  await page.goBack();await expect(cards(page)).toHaveCount(2);await expect(cards(page).filter({hasText:/未測定|（候補）/})).toHaveCount(0);none();
});

test("新しいワークスペース is pressed while a 核の色 waits for a detection that goes on since an earlier page: at once, and the colour is saved behind it",async({page,context})=>{
  const {state,button,start,choose,none}=await beside(page,context,()=>unnamedColours("c1"));await open(page,"/workspace?id=w");
  await choose("a.czi","b.czi");await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);
  let running=true;await page.route("**/v1/workspaces/w/runs**",async route=>{if(!running||route.request().method()!=="GET")return route.fallback();
    const run={...state.runs[0],spec_current:true,state:"running",steps:state.runs[0].steps.map(step=>({...step,state:"running",revision_id:null,recipe:null}))};
    await route.fulfill({status:200,contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:JSON.stringify(new URL(route.request().url()).pathname.endsWith("/runs")?[run]:new URL(route.request().url()).pathname.endsWith("/waiting")?[]:run)});});
  await page.reload();await expect(page.locator("header").getByRole("status").first()).toContainText("保存した処理を再開中");
  const nuclear=()=>(state.roles.groups.find(group=>group.field_ids.includes("field-1"))?.assignments as Array<{channel_id:string;role:string}>).find(({role})=>role==="nuclear")?.channel_id;
  await colourOf(page).selectOption({label:"c2"});await page.waitForTimeout(300);expect(nuclear()).toBe("c1");
  await button.click();await expect(start).toBeVisible({timeout:2000});await expect(shownIntake(page)).toBeEnabled();
  running=false;await expect.poll(nuclear).toBe("c2");await expect.poll(()=>lastRun(state)).toEqual(["preview","field-1 c2","field-2 c2"]);none();
});

for(const wait of [0,100,250,600])test(`「戻る」 right after an analysis is left whose detection is starting (${wait} ms after its images came): one detection, and no message`,async({page,context})=>{
  const {state,button,start,choose,none}=await beside(page,context);
  // Every saving takes a quarter of a second.
  await page.route("**/v1/workspaces/w/**",async route=>{if(!["GET","OPTIONS"].includes(route.request().method())&&!/\/imports/.test(route.request().url()))await new Promise(done=>setTimeout(done,250));await route.fallback();});
  await open(page,"/workspace?id=w");await choose("A.czi","B.czi");await expect(cards(page)).toHaveCount(2);await page.waitForTimeout(wait);
  await button.click();await expect(start).toBeVisible();await page.goBack();
  await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);await page.waitForTimeout(1200);
  expect(state.runs).toHaveLength(1);await expect(appAlerts(page).filter({hasText:/\S/})).toHaveCount(0);none();
});

test("「戻る」 leaves an analysis that measures, or whose 測定 waits for the detection: it is measured all the same, and 「進む」 shows it",async({page,context})=>{
  const {state,next,button,start,choose,none}=await beside(page,context,()=>unnamedColours("c1"));
  await open(page,"/workspace?id=w");await choose("A.czi");await expect(cards(page).first()).toContainText("（候補）");
  for(const waits of [false,true]){
    if(!waits){await button.click();await expect(start).toBeVisible();}
    let end!:()=>void;const ended=new Promise<void>(done=>{end=done;}),hold=()=>page.route("**/v1/workspaces/next/runs/run-*",async route=>{await ended;await route.fallback();});
    if(waits)await hold();
    await choose(waits?"later.czi":"new.czi");await expect(cards(page)).toHaveCount(waits?2:1);
    if(waits)await expect(page.locator("header").getByRole("status").first()).toContainText("核を検出中");else{await expect(cards(page).first()).toContainText("（候補）");await hold();}
    await measureAll(page);const id=waits?"field-102":"field-101";
    await page.goBack();await expect(cards(page).first()).toHaveAttribute("title","A");expect(inUse(next,id)).toBeUndefined();
    end();await expect.poll(()=>inUse(next,id)).toBe("c1");await expect(cards(page)).toHaveCount(1);
    await page.goForward();await expect(cards(page)).toHaveCount(waits?2:1);await expect(cards(page).filter({hasText:/未測定|（候補）/})).toHaveCount(0);
  }
  expect(inUse(state,"field-1")).toBeUndefined();none();
});

test("「戻る」 leaves an analysis whose 測定 fails then: 「進む」 shows it with its error",async({page,context})=>{
  const {next,button,start,choose,none}=await beside(page,context),alert=appAlerts(page).filter({hasText:/\S/});
  await open(page,"/workspace?id=w");await choose("A.czi");await expect(cards(page).first()).toContainText("（候補）");
  await button.click();await expect(start).toBeVisible();await choose("new.czi");await expect(cards(page).first()).toContainText("（候補）");
  let answer!:()=>void,asked=0;const free=new Promise<void>(done=>{answer=done;});
  await page.route("**/v1/workspaces/next/runs/*/accept",async route=>{if(route.request().method()!=="POST")return route.fallback();asked++;await free;
    await route.fulfill({status:500,contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:JSON.stringify({detail:"internal_error"})});});
  await page.getByRole("button",{name:"測定",exact:true}).click();await expect.poll(()=>asked).toBe(1);await page.goBack();await expect(cards(page).first()).toHaveAttribute("title","A");
  answer();await page.waitForTimeout(600);await expect(alert).toHaveCount(0);expect(inUse(next,"field-101")).toBeUndefined();
  await page.goForward();await expect(alert).toHaveCount(1);none();
});

test("「戻る」 leaves an outline that is being drawn: 「進む」 shows it again, with its points",async({page,context})=>{
  const {state,button,start,choose,none}=await beside(page,context);
  await open(page,"/workspace?id=w");await choose("A.czi");await expect(cards(page).first()).toContainText("（候補）");
  await button.click();await expect(start).toBeVisible();await choose("new.czi");await expect(cards(page).first()).toContainText("（候補）");await measureAll(page);await expect(cards(page).filter({hasText:/未測定|（候補）/})).toHaveCount(0);
  const view=page.locator("main:visible").getByLabel(/の画像操作$/).first(),cancel=page.getByRole("button",{name:"描画の取り消し",exact:true}),drawn=()=>page.locator("main:visible polygon[class*=draft]").getAttribute("points");
  await page.getByRole("button",{name:"領域を描画",exact:true}).first().click();await expect(cancel).toBeVisible();const box=(await view.boundingBox())!;
  for(const [x,y] of [[.3,.3],[.6,.3],[.6,.6]])await page.mouse.click(box.x+box.width*x,box.y+box.height*y);await expect.poll(async()=>(await drawn())?.split(" ").length).toBe(3);const points=await drawn();
  await page.goBack();await expect(cards(page).first()).toHaveAttribute("title","A");await expect(cancel).toHaveCount(0);
  // What is pressed here is not for the outline behind it.
  await page.keyboard.press("Escape");await page.keyboard.press("Backspace");
  await page.goForward();await expect(cancel).toBeVisible();expect(await drawn()).toBe(points);await cancel.click();await expect(cancel).toHaveCount(0);
  await page.goBack();await expect(cards(page).first()).toHaveAttribute("title","A");expect(state.runs).toHaveLength(1);none();
});

/** Files for this workspace wait on their way until `send`. */
async function heldFiles(page:Page,id:string){
  let send!:()=>void;const free=new Promise<void>(done=>{send=done;}),told={send:()=>send(),asked:0};
  await page.route(`**/v1/workspaces/${id}/imports/*/files/**`,async route=>{if(route.request().method()==="PUT"){told.asked++;await free;}await route.fallback();});
  return told;
}
test("「戻る」 while files are still being sent: the analysis is shown again, and all files of both arrive",async({page,context})=>{
  const {state,next,button,start,choose,none}=await beside(page,context),first=await heldFiles(page,"w"),second=await heldFiles(page,"next");let pages=0;
  await open(page,"/workspace?id=w");page.on("load",()=>pages++);await choose("A.czi","B.czi");await expect.poll(()=>first.asked).toBeGreaterThan(0);
  await button.click();await expect(start).toBeVisible();await choose("new.czi");await expect.poll(()=>second.asked).toBeGreaterThan(0);await expect(page).toHaveURL(/[?&]id=next(?:&|$)/);
  await page.goBack();await expect(page).toHaveURL(/[?&]id=w(?:&|$)/);await expect(page.getByText("ファイルを取り込み中").first()).toBeVisible();await expect(page.getByText("途中で止まっている")).toHaveCount(0);
  first.send();await expect(cards(page)).toHaveCount(2);await expect(cards(page).first()).toContainText("（候補）");
  // The other one goes on behind it, and nothing of it is shown here.
  second.send();await expect.poll(()=>next.service.fields.length).toBe(1);await page.waitForTimeout(500);await expect(cards(page)).toHaveCount(2);await choose("C.czi");await expect(cards(page)).toHaveCount(3);
  await page.goForward();await expect(cards(page)).toHaveCount(1);await expect(cards(page).first()).toHaveAttribute("title","new");
  expect(state.service.sent()).toEqual(["A.czi","B.czi","C.czi"]);expect(next.service.sent()).toEqual(["new.czi"]);expect(pages).toBe(0);
  // The page holds the one on the screen, the one before it, and those that work.
  for(let times=0;times<3;times++){await button.click();await expect(start).toBeVisible();await expect(page.locator("main")).toHaveCount(2);await page.goBack();await expect(cards(page)).toHaveCount(1);}none();
});

test("「戻る」 brings back the newest analysis, which was still being opened; 「進む」 leads to the empty one",async({page,context})=>{
  const {button,start,choose,none}=await beside(page,context);
  await open(page,"/workspace?id=w");await choose("A.czi");await expect(cards(page).first()).toContainText("（候補）");
  // It is still being opened.
  let end!:()=>void;const ended=new Promise<void>(done=>{end=done;});await page.route("**/v1/workspaces/w/runs",async route=>{await ended;await route.fallback();});
  await page.goto("about:blank");await page.goto("/workspace");await expect(cards(page)).toHaveCount(1);
  await button.click();await expect(start).toBeVisible();
  await page.goBack();await expect(cards(page)).toHaveCount(1);
  await page.goForward();await expect(page).not.toHaveURL(/[?&]id=/);await expect(start).toBeVisible();await expect(cards(page)).toHaveCount(0);await page.waitForTimeout(500);await expect(cards(page)).toHaveCount(0);
  await page.goBack();end();await expect(cards(page).first()).toContainText("（候補）");await expect(page).toHaveURL(/[?&]id=w(?:&|$)/);
  // So it is after the page was read anew.
  await page.reload();await expect(cards(page)).toHaveCount(1);await page.goForward();await expect(start).toBeVisible();await expect(page).not.toHaveURL(/[?&]id=/);await page.reload();await expect(start).toBeVisible();await expect(cards(page)).toHaveCount(0);await choose("new.czi");await expect(page).toHaveURL(/[?&]id=next(?:&|$)/);none();
});

test("「戻る」 shows the analysis that was left last as it was: its image, its zoom and its settings; the keyboard goes to the heading of the images",async({page,context})=>{
  const {button,start,choose,none}=await beside(page,context);await open(page,"/workspace?id=w");await choose("A.czi","B.czi","C.czi");await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(3);
  await cards(page).filter({hasText:"B"}).click();await page.getByRole("button",{name:"設定パネル"}).click();const zoom=()=>page.locator("main:visible [role=toolbar][aria-label$='の表示操作'] span").first().innerText();
  for(let times=0;times<3;times++)await page.getByRole("button",{name:"拡大",exact:true}).first().click();
  const state=async()=>[await zoom(),await cards(page).evaluateAll(all=>all.map(card=>card.getAttribute("aria-pressed"))),await page.locator("main:visible").getAttribute("data-panel")],before=await state();expect(before[1]).toEqual(["false","true","false"]);
  await button.click();await expect(start).toBeVisible();await expect(button).toBeFocused();await choose("new.czi");await expect(cards(page).first()).toContainText("（候補）");
  let read=0;page.on("request",request=>{if(request.url().endsWith("/v1/workspaces/w/region-fields"))read++;});
  await page.goBack();await expect(cards(page)).toHaveCount(3);expect(await state()).toEqual(before);await expect(page.locator(":focus")).toHaveText("視野 3");expect(read).toBe(0);
  await page.goForward();await expect(cards(page)).toHaveCount(1);await expect(page.locator(":focus")).toHaveText("視野 1");
  // On a phone, which has no such heading, it goes to the chosen tab.
  await page.setViewportSize({width:390,height:844});await page.goBack();await expect(cards(page)).toHaveCount(3);await expect(page.locator(":focus")).toHaveText(/^(視野 3|画像)$/);await expect(page.locator(":focus")).toBeVisible();none();
});

test("an analysis that is read while its nuclei are detected says no number and no 未測定 before it knows",async({page,context})=>{
  const {state,choose,none}=await beside(page,context);await open(page,"/workspace?id=w");await choose("A.czi","B.czi");await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);
  let running=true;await page.route("**/v1/workspaces/w/runs**",async route=>{if(!running||route.request().method()!=="GET")return route.fallback();await new Promise(done=>setTimeout(done,400));
    const run={...state.runs[0],spec_current:true,state:"running",steps:state.runs[0].steps.map(step=>({...step,state:"running",revision_id:null,recipe:null}))};
    await route.fulfill({status:200,contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:JSON.stringify(new URL(route.request().url()).pathname.endsWith("/runs")?[run]:new URL(route.request().url()).pathname.endsWith("/waiting")?[]:run)});});
  await page.addInitScript(()=>{const said=new Set<string>();(window as Window&{said?:Set<string>}).said=said;new MutationObserver(()=>{const list=document.querySelector("aside");for(const one of list?.innerText.split("\n")??[])said.add(one.trim());}).observe(document,{subtree:true,childList:true,characterData:true});});
  await page.reload();await expect(cards(page).first()).toContainText("核を検出中");const said=await page.evaluate(()=>[...(window as Window&{said?:Set<string>}).said!]);
  expect(said).toContain("視野");expect(said).toContain("視野 2");expect(said.filter(one=>/^視野 [01]$|未測定/.test(one))).toEqual([]);running=false;await expect(cards(page).filter({hasText:"（候補）"})).toHaveCount(2);none();
});

test("「戻る」 to the newest analysis, whose detection goes on since an earlier page: its address is known, and the new one does not take its place",async({page,context})=>{
  const {state,next,button,start,choose,none}=await beside(page,context);await open(page,"/workspace?id=w");
  await choose("A.czi");await expect(cards(page).first()).toContainText("（候補）");
  await page.route("**/v1/workspaces/w/runs**",async route=>{if(route.request().method()!=="GET")return route.fallback();
    const run={...state.runs[0],spec_current:true,state:"running",steps:state.runs[0].steps.map(step=>({...step,state:"running",revision_id:null,recipe:null}))};
    await route.fulfill({status:200,contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:JSON.stringify(new URL(route.request().url()).pathname.endsWith("/runs")?[run]:new URL(route.request().url()).pathname.endsWith("/waiting")?[]:run)});});
  // The list of the service has the new one too, once it is made.
  await page.route("**/v1/workspaces",async route=>{if(route.request().method()!=="GET")return route.fallback();
    await route.fulfill({status:200,contentType:"application/json",headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},body:JSON.stringify(["w",...next.titles.length?["next"]:[]].map((id,at)=>({id,title:id,active_revision:null,created:at+1,expires:9999999999,deleted:false})))});});
  await page.goto("about:blank");await page.goto("/workspace");await expect(page.locator("header").getByRole("status").first()).toContainText("保存した処理を再開中");
  await button.click();await expect(start).toBeVisible();await choose("new.czi");await expect(page).toHaveURL(/[?&]id=next(?:&|$)/);await expect(cards(page).first()).toContainText("（候補）");
  await page.goBack();await expect(page).toHaveURL(/[?&]id=w(?:&|$)/);await expect(cards(page).first()).toHaveAttribute("title","A");none();
});

test("an open menu stays open when an analysis behind it gets its first image, and closes by a press beside it",async({page,context})=>{
  const {state,button,start,choose,none}=await beside(page,context),files=await heldFiles(page,"w");
  await open(page,"/workspace?id=w");await choose("A.czi");await expect.poll(()=>files.asked).toBeGreaterThan(0);
  await button.click();await expect(start).toBeVisible();await choose("new.czi");await expect(cards(page).first()).toContainText("（候補）");
  const menu=page.locator("main:visible details[data-dismissible]").filter({has:page.locator("summary[aria-label='画像の設定']")});await menu.locator("summary").first().click();await expect(menu).toHaveAttribute("open","");
  files.send();await expect.poll(()=>state.runs.length).toBe(1);await page.waitForTimeout(500);await expect(menu).toHaveAttribute("open","");
  await page.locator("main:visible > header").click({position:{x:700,y:5}});await expect(menu).not.toHaveAttribute("open","");none();
});

test("the name of the product leads to the newest analysis; while something works it does not start the page anew, and that goes on",async({page,context})=>{
  const {next,button,start,choose,none}=await beside(page,context),files=await heldFiles(page,"next");let pages=0;
  await open(page,"/workspace?id=w");await choose("A.czi");await expect(cards(page).first()).toContainText("（候補）");
  await button.click();await expect(start).toBeVisible();await choose("new.czi");await expect.poll(()=>files.asked).toBeGreaterThan(0);await expect(page).toHaveURL(/[?&]id=next(?:&|$)/);
  page.on("load",()=>pages++);const brand=page.locator("header").getByRole("link",{name:"cytellect"});
  await brand.click();await expect(page).toHaveURL(/[?&]id=w(?:&|$)/);await expect(cards(page).first()).toHaveAttribute("title","A");
  files.send();await expect.poll(()=>next.runs.length).toBe(1);expect(pages).toBe(0);
  await page.goBack();await expect(cards(page).first()).toHaveAttribute("title","new");await expect(cards(page).first()).toContainText("（候補）");
  // Nothing works any more: it is a link like any other.
  await brand.click();await expect.poll(()=>pages).toBe(1);await expect(cards(page).first()).toHaveAttribute("title","A");none();
});

test("「戻る」 brings back the analysis that was left, and 「進む」 the new one, each with its own images",async({page,context})=>{
  const {next,button,start,choose,none,state}=await beside(page,context);
  await open(page,"/workspace?id=w");await choose("A.czi","B.czi");await expect(cards(page).first()).toContainText("（候補）");
  await button.click();await expect(start).toBeVisible();await expect(page).not.toHaveURL(/[?&]id=/);
  // At once, while it is empty; then after it has images.
  await page.goBack();await expect(page).toHaveURL(/[?&]id=w(?:&|$)/);await expect(cards(page)).toHaveCount(2);
  await button.click();await expect(start).toBeVisible();await choose("new.czi");await expect(cards(page).first()).toHaveAttribute("title","new");await expect(page).toHaveURL(/[?&]id=next(?:&|$)/);
  await page.goBack();await expect(page).toHaveURL(/[?&]id=w(?:&|$)/);await expect(cards(page)).toHaveCount(2);
  await page.goForward();await expect(page).toHaveURL(/[?&]id=next(?:&|$)/);await expect(cards(page)).toHaveCount(1);await expect(cards(page).first()).toHaveAttribute("title","new");
  // What is chosen now is for the one that is seen.
  await page.goBack();await expect(cards(page)).toHaveCount(2);await choose("C.czi");await expect(cards(page)).toHaveCount(3);
  expect(state.service.sent()).toEqual(["A.czi","B.czi","C.czi"]);expect(next.service.sent()).toEqual(["new.czi"]);none();
});
