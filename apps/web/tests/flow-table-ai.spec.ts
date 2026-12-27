import {expect,test,type BrowserContext,type Locator,type Page} from "@playwright/test";
import {service} from "./flow-service";

/** Reading a pasted table with AI (docs/drafts/researcher-flow/table-reading.md §2, §5). Transport and screen only: the answers are written
 * here, no model is asked. What an answer may do is tested beside table-answer.ts, and what is kept in tests/test_table_readings.py.
 * The images are those of zenodo.org/records/7950222; the columns beside their numbers are made up for the screen. */
const IMAGES=["20230407_1","20230407_2","20230407_7","20230407_13","20230413_1","20230413_2","20230413_11","20230413_22","20230413_32","20230413_33","20230413_34","20230413_35"],NAMES=IMAGES.map(image=>`ECad/${image}.nd2`);
/** The rules take the group for the rig that it is; the sample is what is compared, and the mouse what counts. */
const HEAD=["Image_ID","Group","Sample","Mouse"],ROWS=IMAGES.map((image,at)=>[image,`rig ${at%3+1}`,at<6?"WT":"hir2",`${Math.floor(at/2)%3+1}`]),TABLE=[HEAD,...ROWS].map(row=>row.join("\t")).join("\n");
const ANSWER={image_by:["c0"],condition:["c2"],second:[],unit:{state:"given",counts:"animal",by:"c3",renewed_in:["c2"]},others:["c1"],nothing:[]};
const BY_RULES="群：Group（rig 1、rig 2、rig 3）",BY_AI="群：Sample（WT、hir2）、n：マウス（各群 3 匹）";

type Reply=(route:number)=>Promise<{status?:number;body:unknown}>;
interface Account {allowed:boolean;asked:boolean;state:string;problem:null|{code:string;resets_at:string};enabled:boolean}
/** The part of the API that keeps tables and asks the model. `reply`: what the model's answer is, and when it comes. */
async function reader(context:BrowserContext,page:Page,start:Partial<Account>={},reply:Reply=async()=>({body:{state:"answer",answer:ANSWER,correction:null,reused:false}})){
  const account:Account={allowed:false,asked:false,state:"available",problem:null,enabled:true,...start},asked:Array<{key:string;context:Record<string,unknown>|null}>=[],kept:Array<{key:string;by:string;division:{uses:string[]}}>=[],said:Array<Record<string,unknown>>=[],store={corrected:null as unknown};
  await context.route(/\/v1\/(ai\/table-reading|workspaces\/w\/table(-reading)?)$/,async route=>{
    const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
    const headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,OPTIONS"};
    const json=(body:unknown,status=200)=>route.fulfill({status,headers,contentType:"application/json",body:JSON.stringify(body)}).catch(()=>{});
    if(method==="OPTIONS")return route.fulfill({status:204,headers});
    const body=method==="GET"?null:request.postDataJSON();
    if(path.endsWith("/ai/table-reading")){
      if(method==="PUT"){said.push(body);account.allowed=body.allowed;account.asked=true;}
      return json({...account,scope:"1",prompt_version:"2026-12-27.1"});}
    if(path.endsWith("/table")){if(method==="PUT"){kept.push(body);return route.fulfill({status:204,headers});}return json(kept.at(-1)??null);}
    asked.push(body);
    if(store.corrected)return json({state:"correction",answer:null,correction:store.corrected,reused:true});
    if(!body.context)return json({state:"none",answer:null,correction:null,reused:true});
    const own=await reply(asked.length);
    return json(own.body,own.status);
  });
  return {account,asked,kept,said,store,sent:()=>asked.filter(({context})=>context)};
}
/** Every p value that the figure has shown since, in its order. */
async function watch(page:Page){
  await page.evaluate(()=>{
    const seen:string[]=[],look=()=>{const text=document.querySelector("section[aria-label='図']")?.textContent??"",own=[...text.matchAll(/p\s*[=<]\s*[\d.]*\d/g)].map(found=>found[0]).join(" ");if(own!==seen.at(-1))seen.push(own);};
    look();seen.length=0;(window as unknown as {seen:string[]}).seen=seen;
    new MutationObserver(look).observe(document.body,{subtree:true,childList:true,characterData:true});
  });
  return async()=>(await page.evaluate(()=>(window as unknown as {seen:string[]}).seen)).filter(Boolean);
}
const figure=(page:Page)=>page.getByRole("region",{name:"図",exact:true}),note=(page:Page)=>page.locator("[data-table-note]"),WAITS="p 値：表を読み終えてから";
const heads=(page:Page)=>page.locator("[aria-label^='群：']").evaluateAll(all=>[...new Set(all.map(own=>/^群：(.*?)。/.exec(own.getAttribute("aria-label")!)?.[1]))].sort());
async function open(page:Page){
  await page.goto("/workspace?view=flow&id=w");await expect(page.getByText("12 枚すべて測定済み")).toBeVisible();
  // The hand is away from the line, as after a press of the keys in another window.
  await page.mouse.move(2,2);
}
async function paste(page:Page,text=TABLE){
  await page.context().grantPermissions(["clipboard-read","clipboard-write"]);
  await page.evaluate(own=>navigator.clipboard.writeText(own),text);await page.keyboard.press("ControlOrMeta+V");
}
const box=async(own:Locator)=>{const {x,y,width,height}=(await own.boundingBox())!;return [x,y,width,height].map(Math.round);};
/** An answer that comes when the test says so. */
const gate=()=>{let go=()=>{};const opened=new Promise<void>(resolve=>{go=resolve;});return {go,opened};};

test("nothing of it stands on the screen while it is off",async({page,context})=>{
  const saved=await service(context,page,false,"",NAMES),ai=await reader(context,page,{enabled:false});
  await open(page);await paste(page);
  await expect(page.getByText(/^表から分けた/)).toBeVisible();await expect(figure(page).getByText(/p [=<]/).first()).toBeVisible();
  await expect(page.getByText(/AI/)).toHaveCount(0);await expect(page.getByText(WAITS)).toHaveCount(0);await expect(figure(page).getByText(BY_RULES)).toHaveCount(0);
  expect([ai.asked,ai.kept,ai.said,saved.unexpected]).toEqual([[],[],[],[]]);
});

test("the first table waits for one press, and what the reading makes of it is offered, not done",async({page,context})=>{
  const saved=await service(context,page,false,"",NAMES),ai=await reader(context,page);
  await open(page);const shown=await watch(page);await paste(page);
  await expect(note(page).getByText("AI で列の意味を読めます。")).toBeVisible();
  // The figure does not wait for the press.
  await expect(figure(page).getByText(/p [=<]/).first()).toBeVisible();await expect(figure(page).getByText(BY_RULES)).toBeVisible();
  const before=await shown();expect(before).toHaveLength(1);
  expect(ai.sent()).toEqual([]);
  await note(page).getByRole("button",{name:"送るもの"}).click();
  const sent=page.getByRole("region",{name:"送るもの"});await expect(sent).toContainText("前に貼った表の見出し");await expect(sent).toContainText("パソコンの中の場所は送りません");
  await note(page).getByRole("button",{name:"AI で読む"}).click();
  await expect(note(page).getByText(`AI の読み方では、${BY_AI}`)).toBeVisible();
  expect(ai.sent()).toHaveLength(1);expect(ai.said.at(-1)).toEqual({allowed:true,scope:"1"});
  expect(await shown()).toEqual(before);expect(await heads(page)).toEqual(["rig 1","rig 2","rig 3"]);
  await note(page).getByRole("button",{name:"この分け方にする"}).click();
  await expect.poll(()=>heads(page)).toEqual(["WT","hir2"]);await expect(note(page).getByText(`AI が表を読んで分けた。${BY_AI}`)).toBeVisible();await expect(figure(page).getByText(BY_AI)).toBeVisible();
  await expect.poll(()=>ai.kept.at(-1)?.by).toBe("ai");
  await expect.poll(()=>saved.experiment()?.unit).toBe("animal");expect(saved.experiment()!.units).toHaveLength(6);
  // Mouse 1 of the one group is another one than mouse 1 of the other: no line joins them, no colour is shared, and the words count each group.
  const plot=figure(page).locator("svg").first();await expect(plot.locator("path[fill=none]")).toHaveCount(0);await expect(figure(page).getByText("大きい点：マウス 1 匹の平均（n = 3）")).toBeVisible();
  await expect.poll(()=>plot.locator("circle").evaluateAll(all=>new Set(all.map(own=>own.getAttribute("fill")??"")).size)).toBe(2);
  // Back to the rules, which the researcher preferred then; and back to what was before the table.
  await page.keyboard.press("ControlOrMeta+Z");await expect.poll(()=>heads(page)).toEqual(["rig 1","rig 2","rig 3"]);await expect.poll(()=>ai.kept.at(-1)?.by).toBe("researcher");
  await page.keyboard.press("ControlOrMeta+Z");await expect(page.getByText(/^表から分けた/)).toHaveCount(0);
  // The next table is read without a press.
  await page.mouse.move(2,2);await page.waitForTimeout(1100);await paste(page);
  await expect.poll(()=>heads(page)).toEqual(["WT","hir2"]);await expect(page.getByRole("button",{name:"AI で読む"})).toHaveCount(0);
  expect(ai.sent()).toHaveLength(2);expect(saved.unexpected).toEqual([]);
});

test("whoever does not press is not asked again, and finds it in the settings",async({page,context})=>{
  await service(context,page,false,"",NAMES);const ai=await reader(context,page);
  // With the table everything about it is taken back, and comes again with the next paste of the same page.
  await open(page);await paste(page);await expect(note(page).getByRole("button",{name:"AI で読む"})).toBeVisible();await page.keyboard.press("ControlOrMeta+Z");await expect(note(page)).toHaveCount(0);await expect.poll(()=>ai.said).toEqual([{allowed:false,scope:"1"}]);
  await page.reload();await expect(page.getByText("12 枚すべて測定済み")).toBeVisible();await paste(page);
  await expect(note(page).getByText(BY_RULES)).toBeVisible();await expect(page.getByRole("button",{name:"AI で読む"})).toHaveCount(0);
  await page.getByRole("button",{name:"AI の設定"}).click();
  const settings=page.getByRole("region",{name:"AI の設定"}),choice=settings.getByRole("checkbox",{name:"貼った表の列の意味を AI で読む"});
  await expect(settings).toContainText("いまは切っています。");await choice.click();await expect(settings).toContainText("貼った表を読みます。");await expect(choice).toBeChecked();
  expect(ai.said.at(-1)).toEqual({allowed:true,scope:"1"});expect(ai.sent()).toEqual([]);
  await choice.click();await expect(choice).not.toBeChecked();expect(ai.said.at(-1)).toEqual({allowed:false,scope:"1"});
  await page.keyboard.press("Escape");await expect(settings).toHaveCount(0);await expect(page.getByRole("button",{name:"AI の設定"})).toBeFocused();
});

test("an answer in time divides the images before a p value was seen",async({page,context})=>{
  const late=gate();await service(context,page,false,"",NAMES);const ai=await reader(context,page,{allowed:true,asked:true},async()=>{await late.opened;return {body:{state:"answer",answer:ANSWER,correction:null,reused:false}};});
  await open(page);const shown=await watch(page);await paste(page);
  // Groups and points are there at once; the p value says what it waits for.
  await expect.poll(()=>heads(page)).toEqual(["rig 1","rig 2","rig 3"]);await expect(figure(page).getByText(WAITS)).toBeVisible();await expect(note(page).getByText("AI が列の意味を読んでいる")).toBeVisible();
  await page.waitForTimeout(1500);expect(await shown()).toEqual([]);
  // In the figure everything stands where it will stand with the p value, which comes when the time is over.
  const small=figure(page).getByRole("button",{name:/^核の数/}),place=await box(small);await expect(figure(page).getByRole("button",{name:"図を保存"})).toBeDisabled();
  late.go();
  await expect.poll(()=>heads(page)).toEqual(["WT","hir2"]);await expect(figure(page).getByText(/p [=<]/).first()).toBeVisible();await expect(figure(page).getByText(WAITS)).toHaveCount(0);
  await page.waitForTimeout(500);expect(new Set(await shown()).size).toBe(1);
  await expect(note(page).getByText(`AI が表を読んで分けた。${BY_AI}`)).toBeVisible();expect(ai.sent()).toHaveLength(1);
  await expect(figure(page).getByRole("button",{name:"図を保存"})).toBeEnabled();expect((await box(small))[0]).toBe(place[0]);
  await expect.poll(()=>ai.kept.at(-1)).toMatchObject({by:"ai",division:{uses:["image","none","group","animal"],open:true}});
});

test("an answer that comes too late changes nothing by itself",async({page,context})=>{
  const late=gate();await service(context,page,false,"",NAMES);await reader(context,page,{allowed:true,asked:true},async()=>{await late.opened;return {body:{state:"answer",answer:ANSWER,correction:null,reused:false}};});
  await open(page);const shown=await watch(page);await paste(page);
  await expect(figure(page).getByText(WAITS)).toBeVisible();const small=figure(page).getByRole("button",{name:/^核の数/});await page.waitForTimeout(500);const place=await box(small);
  await expect(figure(page).getByText(/p [=<]/).first()).toBeVisible({timeout:20_000});
  // Nothing in the figure moved when the p value came.
  expect(await box(small)).toEqual(place);
  const before=await shown();expect(before).toHaveLength(1);
  late.go();await expect(note(page).getByText(`AI の読み方では、${BY_AI}`)).toBeVisible();
  await page.waitForTimeout(500);expect(await shown()).toEqual(before);expect(await heads(page)).toEqual(["rig 1","rig 2","rig 3"]);
  await note(page).getByRole("button",{name:"この分け方にする"}).click();await expect.poll(()=>heads(page)).toEqual(["WT","hir2"]);
});

for(const width of [1440,390])test(`nothing in the figure moves when the p values come, also beside a table of all groups (${width})`,async({page,context})=>{
  const late=gate();await service(context,page,false,"",NAMES);await reader(context,page,{allowed:true,asked:true},async()=>{await late.opened;return {status:503,body:{detail:"proposal_model_unavailable"}};});
  await page.setViewportSize({width,height:900});await open(page);const shown=await watch(page);
  // With a control every other group has a line of its own.
  await paste(page,TABLE.replaceAll("rig 1","control"));await expect(figure(page).getByText(WAITS)).toBeVisible();await expect(figure(page).getByRole("table")).toBeVisible();await page.waitForTimeout(500);
  const buttons=figure(page).getByRole("button"),count=await buttons.count(),places=async()=>Promise.all(Array.from({length:count},(_,at)=>box(buttons.nth(at)))),before=await places();
  expect(await shown()).toEqual([]);late.go();
  await expect(figure(page).getByText(/p [=<]/).first()).toBeVisible({timeout:20_000});await page.waitForTimeout(300);expect(await places()).toEqual(before);
});

test("the same mice in several groups are joined, counted once, and have a colour of their own; others of one number have not",async({page,context})=>{
  const saved=await service(context,page,false,"",NAMES);await reader(context,page,{enabled:false});await open(page);
  // Mouse 1 to 3 of the wild types and of the knockouts are six, each looked at in two regions.
  await paste(page,[["Image_ID","Genotype","Region","Mouse"],...IMAGES.map((image,at)=>[image,at<6?"WT":"KO",at%2?"DG":"CA1",`${Math.floor(at/2)%3+1}`])].map(row=>row.join("\t")).join("\n"));
  await page.getByRole("button",{name:"列の使い方"}).click();for(const [column,use] of [["Genotype","second"],["Region","group"]])await page.getByRole("combobox",{name:`${column} の使い方`}).selectOption(use);
  await expect(page.getByText("n：マウス（各群 3 匹、計 6 匹）")).toBeVisible();expect(saved.experiment()?.units).toHaveLength(6);
  const plot=figure(page).locator("svg").first(),joins=plot.locator("path[fill=none]");await expect(joins).toHaveCount(6);
  expect(await joins.evaluateAll(all=>new Set(all.map(own=>own.getAttribute("stroke"))).size)).toBe(6);
  // The same colours stand beside the rows of the images.
  const marks=await page.locator("tbody th i").evaluateAll(all=>all.map(own=>getComputedStyle(own).backgroundColor)),lines=await joins.evaluateAll(all=>all.map(own=>getComputedStyle(own).stroke));expect(new Set(marks)).toEqual(new Set(lines));
});

for(const [name,reply] of [
  ["that never comes",async()=>new Promise<never>(()=>{})],
  ["that failed",async()=>({status:503,body:{detail:"proposal_model_unavailable"}})],
  ["of an older relay",async()=>({status:503,body:{detail:"table_reading_unsupported"}})],
  ["that names what is not there",async()=>({body:{state:"answer",answer:{...ANSWER,condition:["c9"]},correction:null,reused:false}})],
  ["that contradicts itself",async()=>({body:{state:"answer",answer:{...ANSWER,second:["c2"]},correction:null,reused:false}})],
] as Array<[string,Reply]>)test(`an answer ${name} leaves the images as the rules divide them, without a word`,async({page,context})=>{
  await service(context,page,false,"",NAMES);await reader(context,page,{allowed:true,asked:true},reply);
  await open(page);const shown=await watch(page);await paste(page);
  await expect(figure(page).getByText(/p [=<]/).first()).toBeVisible({timeout:20_000});await page.waitForTimeout(500);
  expect(new Set(await shown()).size).toBe(1);expect(await heads(page)).toEqual(["rig 1","rig 2","rig 3"]);
  await expect(page.getByText(/失敗|エラー|できません|できなかった/)).toHaveCount(0);await expect(page.getByRole("button",{name:"この分け方にする"})).toHaveCount(0);
});

test("a contradiction about n leaves n open, and no run of the names under the new groups",async({page,context})=>{
  const saved=await service(context,page,false,"",NAMES.map((name,at)=>`Rep${at%2+1}/${name}`));await reader(context,page,{allowed:true,asked:true},async()=>({body:{state:"answer",answer:{...ANSWER,unit:{...ANSWER.unit,by:"c0"}},correction:null,reused:false}}));
  await open(page);await paste(page);
  await expect(note(page).getByText("AI が表を読んで分けた。群：Sample（WT、hir2）、n：分からない")).toBeVisible();await expect.poll(()=>saved.experiment()?.groups.length).toBe(2);expect(saved.experiment()!.units).toEqual([]);
});

test("what the researcher changes while the table is read stays",async({page,context})=>{
  const late=gate();const saved=await service(context,page,false,"",NAMES);await reader(context,page,{allowed:true,asked:true},async()=>{await late.opened;return {body:{state:"answer",answer:ANSWER,correction:null,reused:false}};});
  await open(page);await paste(page);await expect(figure(page).getByText(WAITS)).toBeVisible();
  await note(page).getByRole("button",{name:"列の使い方"}).click();await page.getByRole("combobox",{name:"Mouse の使い方"}).selectOption("group");
  await expect.poll(()=>saved.experiment()?.groups.length).toBeGreaterThan(3);const mine=await heads(page);
  await page.mouse.move(2,2);await page.waitForTimeout(1200);late.go();
  await expect(note(page).getByText(`AI の読み方では、${BY_AI}`)).toBeVisible();await page.waitForTimeout(400);expect(await heads(page)).toEqual(mine);
  // Moved by hand, the images have no note any more, but the reading is still there; it can be closed.
  await page.locator("[data-image]").first().click();await page.getByRole("region",{name:"開いた画像"}).getByRole("button",{name:"群を変える"}).click();await page.getByRole("menuitemradio").nth(1).click();
  await expect(note(page).getByRole("button",{name:"列の使い方"})).toHaveCount(0);await expect(note(page).getByRole("button",{name:"この分け方にする"})).toBeVisible();
  await note(page).getByRole("button",{name:"表の知らせを閉じる"}).click();await expect(note(page)).toHaveCount(0);
  await expect(figure(page).getByText(WAITS)).toHaveCount(0);
});

test("the control that the researcher chooses meanwhile does not count as a change, and stays",async({page,context})=>{
  const late=gate();const saved=await service(context,page,false,"",NAMES);await reader(context,page,{allowed:true,asked:true},async()=>{await late.opened;return {body:{state:"answer",answer:{...ANSWER,condition:["c1"],unit:{state:"unknown",counts:null,by:null,renewed_in:[]}},correction:null,reused:false}};});
  await open(page);await paste(page);await expect(figure(page).getByText(WAITS)).toBeVisible();
  await page.getByRole("button",{name:"対照を選ぶ"}).click();await page.getByRole("menuitemradio",{name:"rig 2"}).click();
  await page.mouse.move(2,2);await page.waitForTimeout(1200);late.go();
  await expect(note(page).getByText(/^AI が表を読んで分けた。/)).toBeVisible();
  await expect.poll(()=>{const own=saved.experiment();return own?.groups.find(({id})=>id===own.control_group_id)?.label;}).toBe("rig 2");
});

for(const [name,touch] of [["a pointer",async(page:Page)=>{await note(page).getByRole("button",{name:"列の使い方"}).hover();}],["the keyboard",async(page:Page)=>{await note(page).getByRole("button",{name:"列の使い方"}).focus();}]] as const)test(`no button moves while ${name} is on the line`,async({page,context})=>{
  const late=gate();await service(context,page,false,"",NAMES);await reader(context,page,{allowed:true,asked:true},async()=>{await late.opened;return {body:{state:"answer",answer:ANSWER,correction:null,reused:false}};});
  await open(page);await paste(page);await expect(note(page).getByText("AI が列の意味を読んでいる")).toBeVisible();
  for(const width of [1440,390]){
    await page.setViewportSize({width,height:900});await touch(page);await page.waitForTimeout(300);
    const places=async()=>Promise.all([note(page).getByRole("button",{name:"列の使い方"}),note(page).getByRole("button",{name:"表の知らせを閉じる"}),page.locator("[data-image]").first(),note(page)].map(box)),before=await places();
    if(width===1440){await page.waitForTimeout(1200);late.go();await expect(note(page).getByText(`AI の読み方では、${BY_AI}`)).toBeVisible();await page.waitForTimeout(300);expect(await places()).toEqual(before);}
    else {
      // The same with a small screen: what the answer brings stands behind what was there.
      const [columns]=before,take=await box(note(page).getByRole("button",{name:"この分け方にする"}));expect(take[0]).toBeGreaterThan(columns[0]);expect(take[1]).toBe(columns[1]);
    }
  }
  expect(await heads(page)).toEqual(["rig 1","rig 2","rig 3"]);
});

test("the table and its columns are there again when the analysis is opened the next day",async({page,context})=>{
  await service(context,page,false,"",NAMES);const ai=await reader(context,page,{allowed:true,asked:true});
  await open(page);await paste(page);await expect(note(page).getByText(`AI が表を読んで分けた。${BY_AI}`)).toBeVisible();await expect.poll(()=>ai.kept.at(-1)?.by).toBe("ai");
  const before=ai.kept.length;await page.reload();
  await expect(note(page).getByText(`AI が表を読んで分けた。${BY_AI}`)).toBeVisible();await expect.poll(()=>heads(page)).toEqual(["WT","hir2"]);
  await note(page).getByRole("button",{name:"列の使い方"}).click();await expect(page.getByRole("combobox",{name:"Sample の使い方"})).toHaveValue("group");
  expect([ai.sent().length,ai.kept.length]).toEqual([1,before]);
});

test("a table that was corrected before is divided as it was corrected, without a model and without a press",async({page,context})=>{
  await service(context,page,false,"",NAMES);const ai=await reader(context,page);ai.store.corrected={uses:["image","none","group","animal"],also:[],unit:null,apart:[],open:false};
  await open(page);const shown=await watch(page);await paste(page);
  await expect(note(page).getByText("前に直した使い方で分けた。群：Sample（WT、hir2）")).toBeVisible();await expect.poll(()=>heads(page)).toEqual(["WT","hir2"]);
  await expect(figure(page).getByText(/p [=<]/).first()).toBeVisible();expect(new Set(await shown()).size).toBe(1);expect(ai.sent()).toEqual([]);
});

test("the settings say why nothing is read",async({page,context})=>{
  await service(context,page,false,"",NAMES);const ai=await reader(context,page,{allowed:true,asked:true,problem:{code:"proposal_allowance_exhausted",resets_at:"2027-01-01T03:00:00Z"}}),settings=page.getByRole("region",{name:"AI の設定"});
  for(const [change,said] of [[{}, "あなたの今月の枠のうち、表の読み取りに使う分を使い切りました。1 月 1 日に再開します。"],[{problem:{code:"proposal_service_budget_exhausted",resets_at:"2027-01-01T03:00:00Z"}},"サービス全体の今月の枠のうち"],[{state:"sign_in_required",allowed:false},"ログインすると使えます。"],[{state:"unconfigured",allowed:false},"AI は未設定です。"]] as const){
    Object.assign(ai.account,change);await open(page);await page.getByRole("button",{name:"AI の設定"}).click();await expect(settings).toContainText(said);
  }
  await expect(settings.getByRole("checkbox")).toBeDisabled();
  // Where it cannot be used, nothing is offered beside the table.
  await page.keyboard.press("Escape");await paste(page);await expect(note(page).getByText(BY_RULES)).toBeVisible();await expect(page.getByRole("button",{name:"AI で読む"})).toHaveCount(0);
});
