import {mkdirSync,writeFileSync} from "node:fs";
import path from "node:path";
import {expect,test,type Page} from "@playwright/test";
import {rename} from "../src/lib/flow/experiment";
import {NAMES,service} from "./flow-service";

const heads=(page:Page)=>page.locator("thead th[scope=col]").locator("button[aria-label^='群：']").allInnerTexts();
const cells=(page:Page,row:number)=>page.locator("tbody tr").nth(row).locator("td").evaluateAll(all=>all.map(one=>one.querySelectorAll("button[aria-pressed]").length));
const figure=(page:Page)=>page.getByRole("region",{name:"図"});

test("the images stand by group and run, and the figure follows what is corrected",async({page,context})=>{
  const saved=await service(context,page);
  await page.goto("/workspace?view=flow&id=w");
  // By dose, not by the alphabet.
  await expect.poll(()=>heads(page)).toEqual(["DMSO","ActD_5nM","ActD_50nM"]);
  await expect.poll(()=>cells(page,0)).toEqual([2,2,2]);
  await expect(figure(page).getByRole("heading",{level:2})).toHaveText("核の中の Cy3 の明るさ");
  await expect(figure(page).getByText("n = 2").first()).toBeVisible();
  expect(saved.experiment()).toMatchObject({version:"2.0.0",unit:"run",control_group_id:saved.experiment()!.groups[0].id});
  // The figure is saved as it is shown, by one calculation however often.
  for(let time=0;time<2;time++){
    const file=page.waitForEvent("download");await page.getByRole("button",{name:"図を保存"}).click();await page.getByRole("menuitemradio",{name:/^SVG/}).click();await file;await expect(page.getByText("保存した")).toBeVisible();}
  expect(saved.kept).toEqual([expect.objectContaining({channel_id:"c2"})]);
  // The name of a stain, of a group, and their order.
  await page.getByRole("button",{name:"Cy3 の名前を変える"}).click();await page.getByRole("textbox",{name:"染色の名前"}).fill("NPM1");await page.keyboard.press("Enter");
  await expect(figure(page).getByRole("heading",{level:2})).toHaveText("核の中の NPM1 の明るさ");
  await expect.poll(()=>saved.experiment()?.stains).toEqual({c2:"NPM1"});
  await page.getByRole("button",{name:/^群：ActD_50nM/}).click();await page.getByRole("textbox",{name:"群の名前"}).fill("ActD 50 nM");await page.keyboard.press("Enter");
  await expect.poll(()=>heads(page)).toEqual(["DMSO","ActD_5nM","ActD 50 nM"]);
  await page.getByRole("button",{name:"ActD 50 nM の並びと対照"}).focus();await page.keyboard.press("Enter");await page.getByRole("menuitemradio",{name:"左へ動かす"}).click();
  await expect.poll(()=>heads(page)).toEqual(["DMSO","ActD 50 nM","ActD_5nM"]);
  // An image of another group, by dragging and by the menu, and back.
  await page.locator("tbody tr").first().locator("td").nth(0).locator("button[aria-pressed]").first().dragTo(page.locator("tbody tr").first().locator("td").nth(1));
  await expect.poll(()=>cells(page,0)).toEqual([1,3,2]);
  await expect.poll(()=>saved.experiment()?.fields?.f1.group_id).toBe(saved.experiment()!.groups[1].id);
  await page.keyboard.press("Control+z");await expect.poll(()=>cells(page,0)).toEqual([2,2,2]);
  await page.getByRole("button",{name:/^DMSO、Rep2、Rep2\/DMSO\/01/}).click();await page.getByRole("region",{name:"開いた画像"}).getByRole("button",{name:"群を変える"}).click();await page.getByRole("menuitemradio",{name:"ActD_5nM"}).click();
  await expect.poll(()=>cells(page,1)).toEqual([1,2,3]);
  // Several images at once: the first, and with the shift key the last of them.
  const images=page.locator("[data-image]");
  await images.first().hover();await images.first().getByRole("checkbox").check();await images.nth(3).hover();await images.nth(3).getByRole("checkbox").click({modifiers:["Shift"]});
  await expect(page.getByText("4 枚を選択")).toBeVisible();await page.getByRole("button",{name:"実験回を変える"}).click();await page.getByRole("menuitemradio",{name:"Rep2"}).click();
  await expect.poll(()=>cells(page,0)).toEqual([0,0,2]);
  // The ticks end when they were used: the next ones are chosen anew.
  await expect(page.getByText(/枚を選択$/)).toHaveCount(0);
  for(let step=0;step<5;step++)await page.getByRole("button",{name:"1 つ戻す"}).click();
  await expect.poll(()=>heads(page)).toEqual(["DMSO","ActD_5nM","ActD_50nM"]);
  await expect(figure(page).getByRole("heading",{level:2})).toHaveText("核の中の Cy3 の明るさ");
  await expect(page.getByRole("button",{name:"1 つ戻す"})).toBeDisabled();
  expect(saved.unexpected).toEqual([]);
});

test("with the keyboard alone, images are found, chosen and opened",async({page,context})=>{
  await service(context,page);await page.goto("/workspace?view=flow&id=w");
  // However many images there are, the Tab key stops once at them.
  const stop=page.locator("[data-picture][tabindex='0']"),now=page.locator("[data-picture]:focus");
  await expect.poll(()=>cells(page,0)).toEqual([2,2,2]);await expect(stop).toHaveCount(1);await stop.focus();
  await expect(now).toHaveAccessibleName(/^DMSO、Rep1、/);await expect(now).toHaveAccessibleDescription(/矢印キー/);
  // To the last picture of this row, and no further.
  for(let step=0;step<8;step++)await page.keyboard.press("ArrowRight");
  await expect(now).toHaveAccessibleName(/^ActD_50nM、Rep1、/);await expect(stop).toHaveCount(1);
  await page.keyboard.press("Space");await expect(page.getByText("1 枚を選択")).toBeVisible();await expect(now).toHaveAccessibleName(/、選択中$/);
  // With the shift key, all between the two that were chosen.
  for(let step=0;step<8;step++)await page.keyboard.press("ArrowDown");
  await expect(now).toHaveAccessibleName(/^ActD_50nM、Rep2、/);await page.keyboard.press("Shift+Space");await expect(page.getByText(/^\d+ 枚を選択/)).not.toHaveText(/^1 枚/);
  await page.keyboard.press("Enter");await expect(page.getByRole("region",{name:"開いた画像"})).toBeVisible();
});

test("a deleted nucleus is gone at once and comes back in the order of the steps",async({page,context})=>{
  const saved=await service(context,page);
  await page.goto("/workspace?view=flow&id=w");
  await page.getByRole("button",{name:/^DMSO、Rep1、Rep1\/DMSO\/01/}).click();
  const opened=page.getByRole("region",{name:"開いた画像"});
  await expect(opened.getByText("1 / 12")).toBeVisible();
  await opened.getByRole("button",{name:"次の画像"}).click();await expect(opened.getByText("2 / 12")).toBeVisible();await opened.getByRole("button",{name:"前の画像"}).click();
  await opened.getByRole("button",{name:"領域 1",exact:true}).click();await opened.getByRole("button",{name:"選択領域を削除",exact:true}).click();
  await expect(opened.getByRole("button",{name:"領域 1",exact:true})).toHaveCount(0);
  // The next step is taken before the service has answered the one before.
  await opened.getByRole("button",{name:"外す"}).click();
  await expect.poll(()=>cells(page,0)).toEqual([1,2,2]);
  await expect.poll(()=>saved.edits.left("f1")).toEqual([2]);
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect.poll(()=>cells(page,0)).toEqual([2,2,2]);
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect.poll(()=>saved.nuclei("f1")).toBe("r-f1");
  await page.getByRole("button",{name:/^DMSO、Rep1、Rep1\/DMSO\/01/}).click();await expect(opened.getByRole("button",{name:"領域 1",exact:true})).toBeVisible();
  await opened.getByRole("button",{name:"閉じる"}).click();await expect(opened).toHaveCount(0);
  expect(saved.unexpected).toEqual([]);
});

test("each step back takes back the last thing that was done, and the open image shows it",async({page,context})=>{
  const saved=await service(context,page);await page.goto("/workspace?view=flow&id=w");
  await page.getByRole("button",{name:/^DMSO、Rep1、Rep1\/DMSO\/01/}).click();
  const opened=page.getByRole("region",{name:"開いた画像"}),nucleus=(at:number)=>opened.getByRole("button",{name:`領域 ${at}`,exact:true}),remove=opened.getByRole("button",{name:"選択領域を削除",exact:true}),back=page.getByRole("button",{name:"1 つ戻す"}),title=figure(page).getByRole("heading",{level:2});
  await expect(opened.getByText(/核 2 個/)).toBeVisible();
  const settled=()=>expect(opened.locator("[data-review-frame]")).toHaveAttribute("aria-busy","false");
  await nucleus(1).click();await remove.click();await expect(opened.getByText(/核 1 個/)).toBeVisible();await expect.poll(()=>saved.edits.left("f1")).toEqual([2]);await settled();
  await nucleus(2).click();await remove.click();await expect(opened.getByText(/核 0 個/)).toBeVisible();await expect.poll(()=>saved.edits.left("f1")).toEqual([]);
  // What the figure shows is chosen as well as an outline is corrected: it is the last thing now.
  await page.getByRole("button",{name:"核の中の Cy3 の明るさ"}).click();await page.getByRole("menuitemradio",{name:"核の数（1 枚あたり）"}).click();await expect(title).toHaveText("核の数（1 枚あたり）");
  await back.click();await expect(title).toHaveText("核の中の Cy3 の明るさ");expect(saved.edits.left("f1")).toEqual([]);
  await back.click();await expect(nucleus(2)).toBeVisible();await expect(nucleus(1)).toHaveCount(0);await expect(opened.getByText(/核 1 個/)).toBeVisible();
  await back.click();await expect(nucleus(1)).toBeVisible();await expect(opened.getByText(/核 2 個/)).toBeVisible();await expect.poll(()=>saved.nuclei("f1")).toBe("r-f1");
  await expect(back).toBeDisabled();
  expect(saved.unexpected).toEqual([]);
});

test("every question names the images that were left out, also that there is none, and the legend for the paper stands below the figure once",async({page,context})=>{
  const saved=await service(context,page),asked:string[][]=[];
  page.on("request",request=>{if(request.url().endsWith("/live-comparison")&&request.method()==="POST")asked.push(request.postDataJSON().left_out);});
  await page.goto("/workspace?view=flow&id=w");await expect(figure(page).getByText("大きい点")).toBeVisible();
  expect(asked.length).toBeGreaterThan(0);expect(asked.every(own=>Array.isArray(own)&&!own.length)).toBe(true);
  const legend=figure(page).locator("details",{has:page.getByText("図の説明（論文用、英語）")}),text=legend.locator("p[lang=en]");
  await expect(text).toBeHidden();await legend.locator("summary").click();await expect(text).toHaveText("Test: made up.");
  const {opened}=await opening(page);await opened.getByRole("button",{name:"外す"}).click();await expect.poll(()=>asked.at(-1)).toEqual(["f1"]);
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect.poll(()=>asked.at(-1)).toEqual([]);expect(saved.unexpected).toEqual([]);
});
const opening=async(page:Page)=>{
  await page.getByRole("button",{name:/^DMSO、Rep1、Rep1\/DMSO\/01/}).click();
  const opened=page.getByRole("region",{name:"開いた画像"}),nucleus=(at:number)=>opened.getByRole("button",{name:`領域 ${at}`,exact:true});
  await expect(opened.locator("[data-review-frame]")).toHaveAttribute("aria-busy","false");
  return {opened,nucleus,back:page.getByRole("button",{name:"1 つ戻す"}),remove:async(at:number)=>{await nucleus(at).click();await opened.getByRole("button",{name:"選択領域を削除",exact:true}).click();await expect(nucleus(at)).toHaveCount(0);}};
};
/** A drawing with its corners at these parts of the picture. */
const draw=async(page:Page,corners:readonly (readonly [number,number])[])=>{
  const box=(await page.getByRole("region",{name:"開いた画像"}).locator("[data-review-frame] img, [data-review-frame] svg image").first().boundingBox())!;
  for(const [x,y] of corners)await page.mouse.click(box.x+box.width*x,box.y+box.height*y);
  await page.keyboard.press("Enter");
};
for(const [width,height] of [[1440,1000],[390,844]] as const)test.describe(`corrections of outlines at ${width} px`,()=>{
  test.use({viewport:{width,height}});
  test("go on while the one before is saved, are taken back one at a time, and the figure follows",async({page,context})=>{
    const saved=await service(context,page,false,"",NAMES,false,{nuclei:6});await page.goto("/workspace?view=flow&id=w");
    const {opened,nucleus,back,remove}=await opening(page),count=(own:number)=>expect(opened.getByText(new RegExp(`核 ${own} 個`))).toBeVisible(),behind=figure(page).getByText("更新中");
    await expect(figure(page).getByText("n = 2").first()).toBeVisible();await expect(behind).toHaveCount(0);
    saved.edits.hold(true);
    await remove(1);await count(5);await remove(3);await remove(4);await count(3);await expect(behind).toBeVisible();
    // Drawn, cut and joined while the first one is still measured.
    await opened.getByRole("button",{name:"領域を描画"}).click();await draw(page,[[.1,.1],[.3,.1],[.3,.3],[.1,.3]]);await expect(nucleus(7)).toBeVisible();await count(4);
    await nucleus(2).click();await opened.getByRole("button",{name:"領域を分割"}).click();await draw(page,[[.5,.5],[.72,.5],[.72,.72],[.5,.72]]);await expect(nucleus(8)).toBeVisible();await count(5);
    await nucleus(5).click();await opened.getByRole("button",{name:"領域を結合"}).click();await nucleus(6).click();await page.keyboard.press("Enter");await expect(nucleus(6)).toHaveCount(0);await count(4);
    expect(saved.edits.asked()).toEqual([["delete"]]);expect(saved.nuclei("f1")).toBe("r-f1");
    // Steps back while all of it waits: the joined ones are two again, what was cut off is gone, then the drawn one.
    await back.click();await count(5);await expect(nucleus(6)).toBeVisible();await back.click();await expect(nucleus(8)).toHaveCount(0);await back.click();await expect(nucleus(7)).toHaveCount(0);await count(3);
    await back.click();await expect(nucleus(4)).toBeVisible();await count(4);
    saved.edits.hold(false);
    await expect.poll(()=>saved.edits.left("f1")).toEqual([2,4,5,6]);await expect(behind).toHaveCount(0);await count(4);
    expect(saved.edits.asked()).toEqual([["delete"],["delete"]]);
    // The two that are saved are taken back like the others.
    await back.click();await expect(nucleus(3)).toBeVisible();await back.click();await expect(nucleus(1)).toBeVisible();await count(6);await expect.poll(()=>saved.nuclei("f1")).toBe("r-f1");await expect(back).toBeDisabled();
    expect(saved.unexpected).toEqual([]);
  });

  test("one that cannot be saved comes back with a sentence, and the others stay",async({page,context})=>{
    const saved=await service(context,page,false,"",NAMES,false,{nuclei:6});saved.edits.refuse(operation=>operation==="add");await page.goto("/workspace?view=flow&id=w");
    const {opened,nucleus,remove}=await opening(page);
    saved.edits.hold(true);await remove(1);await remove(3);
    await opened.getByRole("button",{name:"領域を描画"}).click();await draw(page,[[.1,.1],[.3,.1],[.3,.3],[.1,.3]]);await expect(nucleus(7)).toBeVisible();await remove(4);
    saved.edits.hold(false);
    const said=page.getByRole("alert").filter({hasText:"描いた輪郭を保存できなかったので、元に戻した。ほかの領域と重なっています。"});
    await expect(said).toBeVisible();await expect(nucleus(7)).toHaveCount(0);await expect.poll(()=>saved.edits.left("f1")).toEqual([2,5,6]);
    await expect(opened.getByText(/核 3 個/)).toBeVisible();await said.getByRole("button",{name:"閉じる"}).click();await expect(said).toHaveCount(0);
    expect(saved.unexpected).toEqual([]);
  });

  test("none is lost when another image is opened or the page is loaded again",async({page,context})=>{
    const saved=await service(context,page,false,"",NAMES,false,{nuclei:6});await page.goto("/workspace?view=flow&id=w");
    const {opened,remove}=await opening(page);
    saved.edits.hold(true);await remove(1);await remove(3);
    await opened.getByRole("button",{name:"次の画像"}).click();await expect(opened.getByText("2 / 12")).toBeVisible();await expect(opened.getByText(/核 6 個/)).toBeVisible();await remove(5);
    await opened.getByRole("button",{name:"前の画像"}).click();await expect(opened.getByText(/核 4 個/)).toBeVisible();
    // Loaded again before anything was saved: what was seen as done is there, and is saved now.
    await page.reload();const next=await opening(page);await expect(next.opened.getByText(/核 4 個/)).toBeVisible();
    saved.edits.hold(false);
    await expect.poll(()=>[saved.edits.left("f1"),saved.edits.left("f2")]).toEqual([[2,4,5,6],[1,2,3,4,6]]);
    await expect.poll(()=>page.evaluate(()=>Object.keys(sessionStorage).filter(key=>key.startsWith("cytellect-outlines")))).toEqual([]);
    expect(saved.unexpected).toEqual([]);
  });
});

test("the points of the open image have an edge, and the runs, the other images and the means stay readable",async({page,context})=>{
  const saved=await service(context,page);await page.goto("/workspace?view=flow&id=w");await expect(figure(page).getByText("n = 2").first()).toBeVisible();
  const drawing=figure(page).locator("svg[role=img]"),marks=()=>drawing.evaluate(svg=>{const all=[...svg.querySelectorAll("path,line,circle")],own=svg.querySelector("[data-own]"),dots=all.filter(one=>one.tagName==="path"&&one.hasAttribute("opacity")&&!one.hasAttribute("fill")) as SVGPathElement[];
    return {pale:[...new Set(dots.map(one=>one.getAttribute("opacity")))],colours:[...new Set(dots.map(one=>one.getAttribute("stroke")))],own:own&&[...own.children].map(one=>getComputedStyle(one).stroke),above:own?all.filter(one=>one.tagName!=="path"&&!one.closest("[data-axis]")).every(one=>!!(own.compareDocumentPosition(one)&Node.DOCUMENT_POSITION_FOLLOWING)):null};});
  const keep=async()=>{const file=page.waitForEvent("download");await page.getByRole("button",{name:"図を保存"}).click();await page.getByRole("menuitemradio",{name:/^SVG/}).click();await file;},asked=()=>saved.writes.filter(({path})=>path.endsWith("/common-statistics")).map(({body})=>body);
  await keep();const before=await marks();expect(before).toMatchObject({pale:["0.55"],own:null});await expect(figure(page).getByText("縁のある点")).toHaveCount(0);
  const {opened}=await opening(page),after=await marks();
  // Its run is the first one: that colour, inside a dark edge. The others keep theirs, and every mean lies above.
  expect(after).toEqual({pale:["0.28"],colours:before.colours,own:["rgb(28, 35, 48)","rgb(0, 114, 178)"],above:true});await expect(figure(page).getByText("縁のある点：開いた画像")).toBeVisible();
  // The figure that is kept is the one of before: that an image is open makes no other.
  await keep();expect(asked()).toHaveLength(1);
  await opened.getByRole("button",{name:"閉じる"}).click();expect(await marks()).toEqual(before);
});

test("what waits goes out when the page is closed, once, and nobody is asked",async({page,context})=>{
  const saved=await service(context,page,false,"",NAMES,false,{nuclei:6}),dialogs:string[]=[];page.on("dialog",dialog=>{dialogs.push(dialog.type());void dialog.accept();});await page.goto("/workspace?view=flow&id=w");
  const {opened,remove}=await opening(page);
  saved.edits.hold(true);await remove(1);await expect.poll(()=>saved.edits.asked()).toEqual([["delete"]]);await remove(3);await remove(4);
  await opened.getByRole("button",{name:"次の画像"}).click();await expect(opened.getByText("2 / 12")).toBeVisible();await expect(opened.getByText(/核 6 個/)).toBeVisible();await remove(5);
  // The page is gone, and with it everybody who could ask for more.
  await page.goto("/workspace?view=flow&id=new");await expect.poll(()=>saved.edits.asked().length).toBe(3);
  expect(dialogs).toEqual([]);expect(saved.edits.asked().slice(1).sort((one,other)=>other.length-one.length)).toEqual([["delete","delete","delete"],["delete"]]);
  // A request that arrives twice is one correction.
  for(const {path,body} of saved.writes.filter(({path})=>path.endsWith("/region-edits")).slice(1))await page.evaluate(([to,own])=>fetch(to,{method:"POST",headers:{"Content-Type":"application/json","X-Cytellect-Request":"1"},credentials:"include",body:own}).then(({status})=>status),[path,JSON.stringify(body)] as const);
  saved.edits.hold(false);expect([saved.edits.left("f1"),saved.edits.left("f2")]).toEqual([[2,5,6],[1,2,3,4,6]]);
  // Opened again, by somebody who comes back or in another window: everything is there, and nothing is asked for once more.
  const next=await context.newPage(),before=saved.edits.asked().length;await next.goto("/workspace?view=flow&id=w");await expect((await opening(next)).opened.getByText(/核 3 個/)).toBeVisible();
  expect(saved.edits.asked()).toHaveLength(before);expect(saved.unexpected).toEqual([]);
});

test("a page that was only hidden goes on, and nothing is done twice",async({page,context})=>{
  const saved=await service(context,page,false,"",NAMES,false,{nuclei:6});await page.goto("/workspace?view=flow&id=w");
  const {opened,nucleus,back,remove}=await opening(page),hide=()=>page.evaluate(()=>{Object.defineProperty(document,"visibilityState",{configurable:true,get:()=>"hidden"});document.dispatchEvent(new Event("visibilitychange"));Reflect.deleteProperty(document,"visibilityState");document.dispatchEvent(new Event("visibilitychange"));});
  saved.edits.hold(true);await remove(1);await expect.poll(()=>saved.edits.asked()).toEqual([["delete"]]);await remove(3);await hide();await expect.poll(()=>saved.edits.asked()).toEqual([["delete"],["delete","delete"]]);await hide();
  await remove(4);saved.edits.hold(false);
  await expect.poll(()=>saved.edits.left("f1")).toEqual([2,5,6]);await expect(figure(page).getByText("更新中")).toHaveCount(0);
  // The same number again is no other correction, and what this page did itself is no change of another window.
  expect(new Set(saved.writes.filter(({path})=>path.endsWith("/region-edits")).map(({body})=>body.revision_id)).size).toBe(3);await expect(page.getByText("別の画面で変わったので")).toHaveCount(0);
  // Steps back go one at a time as before.
  await back.click();await expect(nucleus(4)).toBeVisible();await back.click();await expect(nucleus(3)).toBeVisible();await back.click();await expect(opened.getByText(/核 6 個/)).toBeVisible();await expect.poll(()=>saved.nuclei("f1")).toBe("r-f1");
  expect(saved.unexpected).toEqual([]);
});

test("the browser asks before it closes the page only while a correction cannot be saved",async({page,context})=>{
  const saved=await service(context,page,false,"",NAMES,false,{nuclei:6}),dialogs:string[]=[];page.on("dialog",dialog=>{dialogs.push(dialog.type());void dialog.dismiss();});await page.goto("/workspace?view=flow&id=w");
  const {nucleus,remove}=await opening(page);
  await context.route("**/region-edits",route=>route.abort("internetdisconnected"));await context.setOffline(true);await remove(1);
  await page.close({runBeforeUnload:true});await expect.poll(()=>dialogs).toEqual(["beforeunload"]);await expect(nucleus(1)).toHaveCount(0);
  await context.unroute("**/region-edits");await context.setOffline(false);await expect.poll(()=>saved.edits.left("f1")).toEqual([2,3,4,5,6]);await expect(figure(page).getByText("更新中")).toHaveCount(0);
  await page.close({runBeforeUnload:true});await expect.poll(()=>page.isClosed()).toBe(true);expect(dialogs).toHaveLength(1);
});

test("the nuclei of an open image are one stop, the arrow keys go through them, and Escape leaves",async({page,context})=>{
  await service(context,page);await page.goto("/workspace?view=flow&id=w");
  const picture=page.getByRole("button",{name:/^DMSO、Rep1、Rep1\/DMSO\/01/}),opened=page.getByRole("region",{name:"開いた画像"}),nucleus=(at:number)=>opened.getByRole("button",{name:`領域 ${at}`,exact:true});
  await picture.focus();await page.keyboard.press("Enter");await expect(opened.locator("[data-review-frame]")).toHaveAttribute("aria-busy","false");
  // From the picture to the first nucleus, on to the second with an arrow key, and past all of them with one press.
  for(let step=0;step<12&&!await nucleus(1).evaluate(one=>one===document.activeElement);step++)await page.keyboard.press("Tab");
  await expect(nucleus(1)).toBeFocused();await page.keyboard.press("ArrowRight");await expect(nucleus(2)).toBeFocused();await expect(nucleus(2)).toHaveAttribute("aria-pressed","true");
  // Nothing covers the nucleus that is looked at.
  await expect(opened.locator("[data-review-frame] svg text")).toHaveCount(0);
  await page.keyboard.press("Tab");await expect(opened.locator("[data-region]:focus")).toHaveCount(0);await page.keyboard.press("Shift+Tab");await expect(nucleus(2)).toBeFocused();
  // A drawing is given up first, then the image is left, and the focus is where it was opened.
  await opened.getByRole("button",{name:"領域を描画"}).click();await page.keyboard.press("Escape");await expect(opened.getByRole("button",{name:"領域を描画"})).toBeFocused();
  await page.keyboard.press("Escape");await expect(opened).toHaveCount(0);await expect(picture).toBeFocused();
});

test("an image whose nuclei are not found says so where it stands, and holds nothing up",async({page,context})=>{
  const saved=await service(context,page,false,"f2");
  await page.goto("/workspace?view=flow&id=w");
  // The figure of the others is there with its p values, and one line says what is missing.
  await expect(page.getByText("11 枚を測定済み、1 枚は輪郭を検出できなかった")).toBeVisible();await expect(page.getByRole("alert").filter({hasText:/\S/})).toHaveCount(0);
  const line=figure(page).getByRole("listitem").filter({hasText:"輪郭を検出できなかった画像 1 枚は、入っていない"});
  await expect(figure(page).getByText(/^群の間の差：p/)).toBeVisible();await line.getByRole("button",{name:"画像を見る"}).click();
  const open=page.getByRole("region",{name:"開いた画像"});await expect(open.getByRole("heading",{name:"02"})).toBeVisible();
  await open.getByRole("button",{name:"もう一度検出する"}).click();
  await expect(page.getByText("12 枚すべて測定済み")).toBeVisible();await expect(line).toHaveCount(0);
  // An image that is left out is listed, and comes back.
  await open.getByRole("button",{name:"外す"}).click();await expect.poll(()=>cells(page,0)).toEqual([1,2,2]);
  await page.locator("summary",{hasText:"外した画像 1 枚"}).click();await page.getByRole("button",{name:"戻す：Rep1/DMSO/02"}).click();await expect.poll(()=>cells(page,0)).toEqual([2,2,2]);
  expect(saved.unexpected).toEqual([]);
});

test("a p value of two runs is given when it is asked for, and stays",async({page,context})=>{
  const saved=await service(context,page,false,"",NAMES,true);await page.goto("/workspace?view=flow&id=w");
  const own=figure(page),rows=own.locator("table").getByText(/^p [=<]/);
  // The sizes of the differences are there before.
  await expect(own.getByText("あと 1 回で p 値が出る")).toBeVisible();await expect(own.locator("table th")).toHaveCount(2);await expect(rows).toHaveCount(0);
  await own.getByRole("button",{name:"いま出す"}).click();await expect(rows).toHaveCount(2);await expect(own.getByText("あと 1 回で p 値が出る")).toHaveCount(0);
  await expect.poll(()=>saved.experiment()?.p_from).toBe(2);
  await page.reload();await expect(rows).toHaveCount(2);
  expect(saved.unexpected).toEqual([]);
});

test("the pairs to compare are chosen in the figure, and taken back",async({page,context})=>{
  const saved=await service(context,page);await page.goto("/workspace?view=flow&id=w");
  const own=figure(page),rows=()=>own.locator("table th").allInnerTexts(),group=(name:string)=>own.getByRole("button",{name,exact:true});
  await expect(own.getByText("DMSO との比較")).toBeVisible();await expect.poll(rows).toEqual(["ActD_5nM","ActD_50nM"]);await expect(group("DMSO")).toHaveCount(0);
  await own.getByRole("button",{name:"比べる組を選ぶ"}).click();
  // With the keyboard: two groups one after the other are a pair, and once more they are none.
  await group("ActD_5nM").focus();await page.keyboard.press("Enter");await expect(group("ActD_5nM")).toHaveAttribute("aria-pressed","true");await expect(own.getByText("「ActD_5nM」と比べる群を押す")).toBeVisible();
  await group("ActD_50nM").click();await expect.poll(rows).toEqual(["DMSO → ActD_5nM","DMSO → ActD_50nM","ActD_5nM → ActD_50nM"]);
  await group("ActD_50nM").click();await group("DMSO").click();await expect.poll(rows).toEqual(["DMSO → ActD_5nM","ActD_5nM → ActD_50nM"]);
  const ids=saved.experiment()!.groups.map(({id})=>id),pair=(a:number,b:number)=>[{group_id:ids[a],level_id:null},{group_id:ids[b],level_id:null}];
  await expect.poll(()=>saved.experiment()?.contrasts).toEqual([pair(1,0),pair(2,1)]);
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect.poll(async()=>(await rows()).length).toBe(3);
  await own.getByRole("button",{name:"対照との比較に戻す"}).click();await expect.poll(rows).toEqual(["ActD_5nM","ActD_50nM"]);
  await own.getByRole("button",{name:"すべての組を比べる"}).click();await expect.poll(async()=>(await rows()).length).toBe(3);
  await own.getByRole("button",{name:"終わる"}).click();await expect(group("DMSO")).toHaveCount(0);
  // It is there when the analysis is opened again.
  await page.reload();await expect.poll(async()=>(await rows()).length).toBe(3);
  expect(saved.unexpected).toEqual([]);
});

test("a fault in the figure leaves the images where they are, and the next answer is shown",async({page,context})=>{
  const saved=await service(context,page);let broken=true;
  await page.route("**/live-comparison",async route=>{
    if(!broken)return route.fallback();
    await route.fulfill({status:200,headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true"},json:{experiment_sha256:"5".repeat(64),groups:[],comparisons:[{spec:null}],without_result:[],measured_otherwise:[]}});});
  await page.goto("/workspace?view=flow&id=w");
  await expect(page.getByRole("alert").filter({hasText:"図を表示できない。画像と結果は、保存されている。"})).toBeVisible();
  await expect.poll(()=>cells(page,0)).toEqual([2,2,2]);
  // Whatever is done next asks again, and what comes then is shown.
  broken=false;
  await page.getByRole("button",{name:/^群：ActD_50nM/}).click();await page.getByRole("textbox",{name:"群の名前"}).fill("ActD 50 nM");await page.keyboard.press("Enter");
  await expect(figure(page).getByRole("heading",{level:2})).toHaveText("核の中の Cy3 の明るさ");await expect(page.getByRole("alert").filter({hasText:/\S/})).toHaveCount(0);
  expect(saved.unexpected).toEqual([]);
});

test("what a mark most probably means is offered, and done when it is taken",async({page,context})=>{
  const saved=await service(context,page,true),folder=test.info().outputPath("Ki67");
  for(const day of ["0512","0519"])for(const group of ["DMSO","1uM","10uM"])for(const image of [1,2]){const file=path.join(folder,day,`${group}_${image}.czi`);mkdirSync(path.dirname(file),{recursive:true});writeFileSync(file,"12345");}
  await page.goto("/workspace?view=flow&id=new");await page.locator("input[type=file]").nth(1).setInputFiles(folder);saved.release();
  await expect.poll(()=>heads(page)).toEqual(["DMSO","1uM","10uM"]);
  // Days of four digits can be something else: nothing is assumed, one press does it, and one takes it back.
  const offer=page.getByRole("button",{name:"0512、0519 を、2 回の実験にする"});
  await expect(offer).toBeVisible();await expect(page.getByText("実験回が不明")).toBeVisible();
  await offer.click();await expect(offer).toHaveCount(0);await expect.poll(()=>cells(page,0)).toEqual([2,2,2]);await expect.poll(()=>saved.experiment()?.units?.map(({label})=>label)).toEqual(["0512","0519"]);
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect(offer).toBeVisible();
  expect(saved.unexpected).toEqual([]);
});

/** The files of a folder on this computer, two of each group. */
const written=(folder:string,groups:readonly string[]=["DMSO","10uM"])=>{const own=test.info().outputPath(folder);for(const group of groups)for(const image of [1,2]){const file=path.join(own,`${group}_${image}.czi`);mkdirSync(own,{recursive:true});writeFileSync(file,"12345");}return own;};
const rows=(page:Page)=>page.locator("tbody th button[aria-label^='実験回：']").allInnerTexts();

test("a run that is added a week later gives the first one its name as well",async({page,context})=>{
  const saved=await service(context,page,true);saved.release();
  await page.goto("/workspace?view=flow&id=new");await page.locator("input[type=file]").nth(1).setInputFiles(written("20240512"));
  await expect.poll(()=>heads(page)).toEqual(["DMSO","10uM"]);await expect(page.getByText("実験回が不明")).toBeVisible();await expect.poll(()=>Object.keys(saved.experiment()?.fields??{}).length).toBe(4);
  await page.locator("input[type=file]").nth(1).setInputFiles(written("20240519"));
  await expect.poll(()=>rows(page)).toEqual(["20240512","20240519"]);await expect.poll(()=>cells(page,0)).toEqual([2,2]);await expect.poll(()=>cells(page,1)).toEqual([2,2]);await expect(page.getByText("実験回が不明")).toHaveCount(0);
  await expect.poll(()=>saved.experiment()?.units?.map(({label})=>label)).toEqual(["20240512","20240519"]);
  expect(saved.unexpected).toEqual([]);
});

test("the button beside a line chooses the images that it speaks of, and the folders say what to do with them",async({page,context})=>{
  const names=["0512","0519","0602"].flatMap(day=>["DMSO","10uM"].flatMap(group=>[1,2].map(image=>`${day}/${group}_${image}.ome.tif`))),saved=await service(context,page,false,"",names);
  await page.goto("/workspace?view=flow&id=w");
  const line=(text:string)=>figure(page).getByRole("listitem").filter({hasText:text}),bar=page.getByText(/枚を選択$/),runs=page.getByRole("button",{name:"実験回を変える"}),choice=(name:string)=>page.getByRole("menuitemradio",{name,exact:true});
  // Nobody knows the runs: all images are meant, and what the folders say stands first.
  await line("1 回の実験とみて").getByRole("button",{name:"画像を選ぶ"}).click();await expect(bar).toHaveText("12 枚を選択");
  await runs.click();await expect(page.getByRole("menuitemradio")).toHaveText(["フォルダーごとに分ける：0512、0519、0602","1 枚が 1 匹・1 人"]);await choice("フォルダーごとに分ける：0512、0519、0602").click();
  await expect.poll(()=>rows(page)).toEqual(["0512","0519","0602"]);await expect(bar).toHaveCount(0);
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect(page.getByText("実験回が不明")).toBeVisible();
  // Two of the runs were given by hand: the line speaks of the four others, and so does the offer.
  for(const day of [0,1]){const own=page.locator("[data-image]");for(const at of [0,1,2,3]){const one=own.filter({has:page.locator(`[aria-label*='${at<2?"DMSO":"10uM"}_${at%2+1}']`)}).nth(day?1:0);await one.hover();await one.getByRole("checkbox").check();}
    await expect(bar).toHaveText("4 枚を選択");await runs.click();await page.getByRole("textbox",{name:"新しい実験回"}).fill(["0512","0519"][day]);await page.keyboard.press("Enter");}
  await expect(page.getByRole("button",{name:"0602 を、もう 1 回の実験にする"})).toBeVisible();
  await line("実験回の分からない画像 4 枚は、入っていない").getByRole("button",{name:"画像を選ぶ"}).click();await expect(bar).toHaveText("4 枚を選択");
  await runs.click();await expect(page.getByRole("menuitemradio")).toHaveText(["0602（フォルダー）","0512","0519","1 枚が 1 匹・1 人"]);await choice("0602（フォルダー）").click();
  await expect.poll(()=>rows(page)).toEqual(["0512","0519","0602"]);await expect.poll(()=>cells(page,2)).toEqual([2,2]);
  expect(saved.unexpected).toEqual([]);
});

test("colours that were saved apart are put together for all places at once",async({page,context})=>{
  const saved=await service(context,page,true),folder=test.info().outputPath("muscle");
  for(const group of ["siCON","siDex"])for(const animal of [1,2])for(const stain of ["2A","L","D"]){const file=path.join(folder,`Type ${stain}`,`${group} ${animal} ${stain}.czi`);mkdirSync(path.dirname(file),{recursive:true});writeFileSync(file,"12345");}
  await page.goto("/workspace?view=flow&id=new");await page.locator("input[type=file]").nth(1).setInputFiles(folder);saved.release();
  const images=page.locator("[data-image]"),pick=async(name:string)=>{const one=images.filter({has:page.getByRole("button",{name:new RegExp(`、${name}$`)})});await one.hover();await one.getByRole("checkbox").check();};
  await expect(images).toHaveCount(12);
  // The names do not say that these are stains: one place is shown to the screen, the others follow.
  for(const stain of ["2A","L","D"])await pick(`siCON 1 ${stain}`);
  await page.getByRole("button",{name:"1 つの視野にまとめる（4 か所）"}).click();
  await expect(images).toHaveCount(4);await expect.poll(()=>heads(page)).toEqual(["siCON","siDex"]);await expect.poll(()=>Object.keys(saved.experiment()?.fields??{}).length).toBe(4);
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect(images).toHaveCount(12);
  // Apart again they are not averaged together: the stains are a further difference, as the names tell.
  await expect.poll(()=>saved.experiment()?.second?.levels.map(({label})=>label).sort()).toEqual(["2A","D","L"]);
  expect(saved.unexpected).toEqual([]);
});

test("one slider moves the limit of the positive nuclei on all images, and it is kept when it is let go",async({context,page})=>{
  const saved=await service(context,page);await page.goto("/workspace?view=flow&id=w");
  await page.getByRole("region",{name:"図"}).getByRole("button",{name:"Cy3 陽性の核の割合"}).click();
  await expect(figure(page).getByRole("heading",{level:2})).toHaveText("Cy3 陽性の核の割合");
  await expect.poll(()=>saved.experiment()?.measure).toBe("positive c2");
  const slider=page.getByRole("slider",{name:"陽性の境目"}),said=page.getByRole("region",{name:"開いた画像"}).getByText(/核 2 個/);
  await expect(slider).toHaveAttribute("aria-valuetext","自動");
  await page.locator("[data-image] button").first().click();
  await expect(said).toContainText("陽性 1 個");
  await expect(page.locator("path[data-region][data-classification=positive]")).toHaveCount(1);
  // While it is held the outlines follow, and nothing is saved.
  await slider.focus();await page.keyboard.down("End");
  await expect(said).toContainText("陽性 0 個");
  expect(saved.experiment()?.shifts).toBeUndefined();
  await page.keyboard.up("End");
  await expect.poll(()=>saved.experiment()?.shifts).toEqual({c2:5});
  await expect(slider).toHaveAttribute("aria-valuetext","自動の 32 倍");
  await expect(said).toContainText("陽性 0 個");
  await page.getByRole("button",{name:"1 つ戻す"}).click();
  await expect.poll(()=>saved.experiment()?.shifts??{}).toEqual({});
  await expect(said).toContainText("陽性 1 個");
  await expect(slider).toHaveAttribute("aria-valuetext","自動");
  // Opened again it shows what was looked at.
  await page.reload();
  await expect(figure(page).getByRole("heading",{level:2})).toHaveText("Cy3 陽性の核の割合");
  expect(saved.unexpected).toEqual([]);
});

test("whatever files are chosen, their images come one by one and stand where their names say",async({page,context})=>{
  const saved=await service(context,page,true),folder=test.info().outputPath("exp");
  for(const name of [...NAMES.map(name=>name.replace(".ome.tif",".czi")),"Rep1/label.jpg","Rep1/Image1.oif","notes.txt"]){const file=path.join(folder,name);mkdirSync(path.dirname(file),{recursive:true});writeFileSync(file,"12345");}
  await page.goto("/workspace?view=flow&id=new");
  await expect(page.getByRole("heading",{name:"画像を入れると、図が出る"})).toBeVisible();
  await page.locator("input[type=file]").nth(1).setInputFiles(folder);
  // The first five images stand at their places while the others are still to come, and nothing is saved yet.
  await expect.poll(()=>heads(page)).toEqual(["DMSO","ActD_5nM","ActD_50nM"]);
  await expect.poll(()=>cells(page,0)).toEqual([1,2,2]);await expect(page.locator("tbody tr")).toHaveCount(1);expect(saved.experiment()).toBeUndefined();
  saved.release();
  await expect.poll(()=>cells(page,0)).toEqual([2,2,2]);await expect.poll(()=>Object.keys(saved.experiment()?.fields??{}).length).toBe(12);
  // What the names of only some of the images tell is never kept: it can be another experiment.
  expect(saved.writes.filter(({path:own})=>own.endsWith("/analysis-spec")).map(({body})=>Object.keys((body as {spec:{experiment?:{fields?:object}}}).spec.experiment?.fields??{}).length).filter(count=>count>0&&count<12)).toEqual([]);
  // The analysis is called like the folder, and the ones before it are there to go back to.
  await expect(page.getByRole("banner").getByText("exp",{exact:true})).toBeVisible();expect(saved.titles).toEqual(["exp"]);
  await page.getByRole("button",{name:"解析の一覧"}).click();await expect(page.getByRole("group",{name:"解析の一覧"}).getByRole("link")).toHaveText([/^exp/,/^Rep of last week/]);await page.keyboard.press("Escape");
  // Nothing was refused, and what gave no picture says what helps.
  const report=page.getByRole("region",{name:"取り込んだファイル"});
  await report.getByText("読めなかったファイル 1 個").click();
  await expect(report.getByText("「Image1.oif.files」を選んで足す。")).toBeVisible();await expect(report.getByText("notes.txt")).toHaveCount(0);
  await report.getByText("使わなかった画像 1 枚").click();await expect(report.getByRole("button",{name:"この画像も使う"})).toBeVisible();
  expect(new URL(page.url()).searchParams.get("id")).toBe("w");
  // How an image was read stands beside it, and is changed there for all images of its form; their places stay.
  await page.getByRole("button",{name:/^DMSO、Rep1、Rep1\/DMSO\/01/}).click();const opened=page.getByRole("region",{name:"開いた画像"});
  await expect(opened.getByText("Z 14 枚：明るさは合計、輪郭は最大値")).toBeVisible();
  await opened.getByRole("button",{name:"群を変える"}).click();await page.getByRole("menuitemradio",{name:"ActD_5nM"}).click();await expect.poll(()=>cells(page,0)).toEqual([1,3,2]);
  await opened.getByRole("button",{name:"読み方を変える"}).click();await page.getByRole("menuitemradio",{name:"真ん中の 7 枚目だけを使う"}).click();
  await expect(opened.getByText("Z 14 枚のうち、7 枚目")).toBeVisible();await expect.poll(()=>cells(page,0)).toEqual([1,3,2]);
  // Step by step back: the reading, then the group, although the image is another one for the service since.
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect(opened.getByText("Z 14 枚：明るさは合計、輪郭は最大値")).toBeVisible();await expect.poll(()=>cells(page,0)).toEqual([1,3,2]);
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect.poll(()=>cells(page,0)).toEqual([2,2,2]);
  expect(saved.unexpected).toEqual([]);
});

test("in the narrowest window, the middle of a picture opens it, and a list of choices holds nothing else",async({page,context})=>{
  await page.setViewportSize({width:320,height:640});await service(context,page);await page.goto("/workspace?view=flow&id=w");
  await page.getByRole("button",{name:/^DMSO、Rep1、Rep1\/DMSO\/01/}).click({timeout:5000});const opened=page.getByRole("region",{name:"開いた画像"});await expect(opened).toBeVisible();
  await opened.getByRole("button",{name:"群を変える"}).click();const menu=page.getByRole("menu",{name:"群を変える"});await expect(menu.getByRole("menuitemradio")).toHaveCount(3);await expect(menu.getByRole("textbox")).toHaveCount(0);
  // The line for a name of one's own follows the choices.
  for(let step=0;step<3;step++)await page.keyboard.press("ArrowDown");await expect(page.getByRole("textbox",{name:"新しい群"})).toBeFocused();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth)).toBe(0);
});

test("an import that stopped asks once for its files, and is over when other files are chosen",async({page,context})=>{
  const saved=await service(context,page,true);saved.interrupted(["old/DMSO_1.czi","old/DMSO_2.czi"]);await page.goto("/workspace?view=flow&id=w");
  const line=page.getByText("前の取り込みが、途中で止まっている");
  await expect(line).toBeVisible();await expect(page.getByRole("button",{name:"フォルダーを選ぶ"})).toHaveCount(1);await expect(page.getByRole("button",{name:"ファイルを選ぶ"})).toHaveCount(1);
  await page.locator("input[type=file]").nth(1).setInputFiles(written("other"));saved.release();
  await expect.poll(()=>heads(page)).toEqual(["DMSO","10uM"]);await expect(line).toHaveCount(0);await page.reload();await expect.poll(()=>heads(page)).toEqual(["DMSO","10uM"]);await expect(line).toHaveCount(0);
  expect(saved.unexpected).toEqual([]);
});

test("an import that stopped beside images can be ended",async({page,context})=>{
  const saved=await service(context,page);saved.interrupted(["old/DMSO_1.czi","old/DMSO_2.czi"]);await page.goto("/workspace?view=flow&id=w");
  await page.getByRole("button",{name:"やめる"}).click();await expect(page.getByText("前の取り込みが、途中で止まっている")).toHaveCount(0);await expect.poll(()=>cells(page,0)).toEqual([2,2,2]);
  expect(saved.writes.map(({method,path:at})=>`${method} ${at}`)).toContain("DELETE /v1/workspaces/w/imports/i1");expect(saved.unexpected).toEqual([]);
});

test("an analysis is called otherwise and deleted where all of them are listed",async({page,context})=>{
  const saved=await service(context,page);await page.goto("/workspace?view=flow&id=w");
  const list=page.getByRole("button",{name:"解析の一覧"}),all=page.getByRole("group",{name:"解析の一覧"}),title=page.getByRole("banner").getByRole("heading"),name=page.getByRole("textbox",{name:"解析の名前"});
  await expect(title).toHaveText("Transport records");await list.click();await expect(all.getByRole("link",{name:/^Transport records/})).toHaveAttribute("aria-current","page");
  // With the keyboard: the name of the open one stands above it at once, and a step back brings the old one again.
  await all.getByRole("button",{name:"Transport records の名前を変える"}).press("Enter");await name.fill("阻害剤、3 回");await page.keyboard.press("Enter");
  await expect(title).toHaveText("阻害剤、3 回");await expect(all.getByRole("button",{name:"阻害剤、3 回 の名前を変える"})).toBeFocused();expect(saved.titles).toEqual(["阻害剤、3 回"]);
  await page.keyboard.press("Escape");await expect(all).toHaveCount(0);await expect(list).toBeFocused();
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect(title).toHaveText("Transport records");
  // Original images go with an analysis: it says so where it is pressed, and the way back is the nearest one.
  await list.click();const removes=()=>saved.writes.filter(({method,path:at})=>method==="DELETE"&&/workspaces\/[^/]+$/.test(at)).map(({path:at})=>at.split("/").at(-1));
  await all.getByRole("button",{name:"Rep of last week を消す"}).click();await expect(all.getByText("「Rep of last week」を消す。画像と輪郭も消え、元に戻せない")).toBeVisible();await expect(all.getByRole("button",{name:"やめる"})).toBeFocused();await page.keyboard.press("Escape");
  await expect(all.getByRole("button",{name:"Rep of last week を消す"})).toBeFocused();expect(removes()).toEqual([]);
  await page.keyboard.press("Enter");await all.getByRole("button",{name:"消す",exact:true}).click();await expect(all.getByRole("link")).toHaveText([/^Transport records/]);await expect(all.getByRole("link")).toBeFocused();expect(removes()).toEqual(["before"]);
  // The one that is open: a new one begins.
  await all.getByRole("button",{name:"Transport records を消す"}).click();await all.getByRole("button",{name:"消す",exact:true}).click();
  await expect(page.getByRole("heading",{name:"画像を入れると、図が出る"})).toBeVisible();expect(removes()).toEqual(["before","w"]);await expect(page).toHaveURL(/id=new$/);await expect(list).toHaveCount(0);
  expect(saved.unexpected).toEqual([]);
});

test("where the nuclei are asked for, each picture is as bright as it is seen best",async({page,context})=>{
  const saved=await service(context,page,true);
  // The first image is ten times darker than the others: on the scale of all images nothing would be seen in it.
  await context.route("**/region-fields/*/preview**",async route=>{
    const url=new URL(route.request().url()),field=url.pathname.split("/").at(-2)!,channel=url.searchParams.get("channel_id")!,white=field==="f1"?1000:10000;
    if(route.request().method()!=="GET")return route.fallback();
    const plane={channel_id:channel,dtype:"uint16",value_basis:"native-grayscale",constant_plane:false,source_min:0,source_max:white,percentile_low_value:0,percentile_high_value:white,normalization_span:white,display_black_value:0,display_white_value:white};
    const body=Buffer.from("iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAAAAABWESUoAAAAFklEQVR42mMoJwAYRhWMKhhVMFIVAAD9m9wQktROEwAAAABJRU5ErkJggg==","base64");
    return route.fulfill({contentType:"image/png",body,headers:{"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Expose-Headers":"X-Cytellect-Preview-Display",
      "X-Cytellect-Preview-Display":JSON.stringify({version:"1.0.0",field_id:field,requested_channel:channel,composite:false,gain:1,scope:"whole-plane",mode:"per-plane-percentile",low_percentile:0,high_percentile:100,planes:[plane]})}});});
  await page.goto("/workspace?view=flow&id=new");await page.locator("input[type=file]").nth(1).setInputFiles(written("dark"));
  const asked=page.getByRole("button",{name:"C1",exact:true}).locator("canvas"),here=page.locator("[data-image=f1] canvas"),others=page.locator("[data-image=f2] canvas"),grey=(at:typeof asked)=>at.evaluate((own:HTMLCanvasElement)=>Math.max(...own.getContext("2d")!.getImageData(own.width>>1,own.height>>1,1,1).data.slice(0,3)));
  await expect(asked).toBeVisible();await expect.poll(()=>grey(others)).toBeGreaterThan(20);
  // Among the others it is as dark as it is; where it is asked for, it is bright.
  await expect.poll(async()=>await grey(here)*3<await grey(others)).toBe(true);await expect.poll(async()=>await grey(asked)>await grey(here)*3).toBe(true);
  expect(saved.unexpected).toEqual([]);
});

/** Every control that can be seen and is smaller than a finger. The nuclei of an image are as small as they are: the arrow keys and zooming reach them. */
const small=(page:Page)=>page.locator(":is(main, header) :is(button, a[href], input, select, summary)").evaluateAll(all=>all.flatMap(one=>{
  const target=one.closest("label")??one,{width,height}=target.getBoundingClientRect();
  return one.checkVisibility({opacityProperty:true,visibilityProperty:true})&&width>1&&getComputedStyle(target).pointerEvents!=="none"&&(Math.round(width)<44||Math.round(height)<44)?[`${one.getAttribute("aria-label")??one.textContent} ${Math.round(width)} × ${Math.round(height)}`]:[];}));

test.describe("on a phone",()=>{
  test.use({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  test("a tap opens an image where it is seen, and chooses once images are chosen",async({page,context})=>{
    const names=["0512","0519"].flatMap(day=>["DMSO","10uM"].flatMap(group=>[1,2].map(image=>`${day}/${group}_${image}.ome.tif`)));
    await service(context,page,false,"",names);await page.goto("/workspace?view=flow&id=w");
    const images=page.locator("[data-picture]"),opened=page.getByRole("region",{name:"開いた画像"}),bar=page.getByText(/枚を選択$/);
    await expect(figure(page).getByText("大きい点")).toBeVisible();expect(await small(page)).toEqual([]);
    // In the middle of the picture, where the tick was.
    await images.nth(1).tap();await expect(opened).toBeInViewport({ratio:.5});await expect(bar).toHaveCount(0);
    await expect(opened.getByRole("button",{name:"拡大"})).toBeVisible();expect(await small(page)).toEqual([]);
    await opened.getByRole("button",{name:"閉じる"}).tap();await expect(images.nth(1)).toBeInViewport();
    await page.getByRole("region",{name:"画像"}).getByRole("button",{name:"画像を選ぶ"}).tap();await images.nth(0).tap();await images.nth(2).tap();
    await expect(bar).toHaveText("2 枚を選択");await expect(opened).toHaveCount(0);expect(await small(page)).toEqual([]);
    await images.nth(0).tap();await expect(bar).toHaveText("1 枚を選択");
    await page.getByRole("button",{name:"選択をやめる"}).tap();await images.nth(0).tap();await expect(opened).toBeVisible();await opened.getByRole("button",{name:"閉じる"}).tap();
    // The figure stands below the images: what is chosen from there is brought into view.
    await figure(page).getByRole("button",{name:"画像を選ぶ"}).tap();await expect(bar).toHaveText("8 枚を選択");await expect(bar).toBeInViewport();
    // Nothing is wider than the narrowest phone.
    await page.setViewportSize({width:320,height:700});await expect.poll(()=>page.evaluate(()=>[...document.querySelectorAll("main *")].filter(one=>one.checkVisibility()&&one.getBoundingClientRect().right>321).map(one=>`${one.tagName} ${one.textContent}`.slice(0,60)))).toEqual([]);expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(320);
  });
});

test("the focus goes to the images that are chosen from a line, and back to them when they were used",async({page,context})=>{
  const names=["0512","0519"].flatMap(day=>["DMSO","10uM"].flatMap(group=>[1,2].map(image=>`${day}/${group}_${image}.ome.tif`)));
  await service(context,page,false,"",names);await page.goto("/workspace?view=flow&id=w");
  await figure(page).getByRole("button",{name:"画像を選ぶ"}).focus();await page.keyboard.press("Enter");
  await expect(page.getByRole("group",{name:"選んだ画像 8 枚"})).toBeFocused();
  await page.keyboard.press("Tab");await page.keyboard.press("Tab");await expect(page.getByRole("button",{name:"実験回を変える"})).toBeFocused();
  await page.keyboard.press("Enter");await page.keyboard.press("Enter");
  await expect(page.locator("[data-picture]:focus")).toHaveCount(1);
  // An image that is closed leaves the focus on its picture.
  await page.keyboard.press("Enter");await page.getByRole("region",{name:"開いた画像"}).getByRole("button",{name:"閉じる"}).focus();await page.keyboard.press("Enter");
  await expect(page.locator("[data-picture]:focus")).toHaveCount(1);
});

test("images of two days with the same names are told apart wherever they are named, and a day that was mixed up is seen",async({page,context})=>{
  // As a browser may hand them over: in no order.
  const names=["0519/DMSO_2","0512/10uM_1","0519/10uM_1","0512/DMSO_1","0519/DMSO_1","0512/DMSO_10","0512/DMSO_2","0519/10uM_2","0512/10uM_2"].map(name=>`${name}.ome.tif`);
  await service(context,page,false,"",names);await page.goto("/workspace?view=flow&id=w");
  const titles=()=>page.locator("[data-picture]").evaluateAll(all=>all.map(one=>(one as HTMLElement).title)),runs=()=>page.locator("tbody th").allInnerTexts();
  await expect.poll(titles).toEqual(["0512/DMSO_1","0512/DMSO_2","DMSO_10","0519/DMSO_1","0519/DMSO_2","0512/10uM_1","0512/10uM_2","0519/10uM_1","0519/10uM_2"]);
  await page.getByRole("button",{name:"0512、0519 を、2 回の実験にする"}).click();
  await expect.poll(runs).toEqual(["0512\nフォルダー名","0519\nフォルダー名"]);
  // Named the wrong way round, the folder says so.
  const name=async(from:string,to:string)=>{await page.getByRole("button",{name:`実験回：${from}。名前を変える`}).click();await page.getByRole("textbox",{name:"実験回の名前"}).fill(to);await page.keyboard.press("Enter");};
  await name("0512","x");await name("0519","0512");await name("x","0519");
  await expect.poll(async()=>(await runs()).sort()).toEqual(["0512\nフォルダー：0519","0519\nフォルダー：0512"]);
  await page.getByRole("button",{name:/、0519\/DMSO_1$|、0519\/DMSO_1、/}).click();
  const opened=page.getByRole("region",{name:"開いた画像"});await expect(opened.getByRole("heading",{name:"0519/DMSO_1"})).toBeVisible();
  await opened.getByRole("button",{name:"外す"}).click();await page.locator("summary",{hasText:"外した画像 1 枚"}).click();await expect(page.getByRole("region",{name:"画像",exact:true}).getByText("0519/DMSO_1",{exact:true})).toBeVisible();
});

test("a run that is left out is told beside the figure, one press from its images, and comes back in one step",async({page,context})=>{
  const names=["Rep1","Rep2","Rep3"].flatMap(run=>["DMSO","10uM"].flatMap(group=>[1,2].map(image=>`${run}/${group}_${image}.ome.tif`))),saved=await service(context,page,false,"",names);
  await page.goto("/workspace?view=flow&id=w");await expect(figure(page).getByText("n = 3").first()).toBeVisible();
  // Every n that the figure shows on the way.
  await page.evaluate(()=>{const seen:string[]=["n = 3"];Object.assign(window,{seen});new MutationObserver(()=>{const text=/平均（(n = [\d〜]+)/.exec(document.querySelector("section[aria-label=図]")?.textContent??"")?.[1]??"none";if(seen.at(-1)!==text)seen.push(text);}).observe(document.body,{childList:true,subtree:true,characterData:true});});
  const seen=()=>page.evaluate(()=>(window as unknown as {seen:string[]}).seen);
  const row=page.locator("tbody th").nth(1);await row.hover();await row.getByRole("checkbox").check();await page.getByRole("button",{name:"外す",exact:true}).click();
  await expect(figure(page).getByText("外した画像 4 枚（Rep2）")).toBeVisible();await expect(figure(page).getByText("n = 2").first()).toBeVisible();expect(await seen()).toEqual(["n = 3","n = 2"]);
  const chosen=()=>saved.writes.filter(({path})=>path.endsWith("/selection")).length;expect(chosen()).toBe(1);
  await figure(page).getByRole("button",{name:"画像を見る"}).click();await expect(page.locator("summary",{hasText:"外した画像"})).toBeFocused();
  await page.getByRole("button",{name:"4 枚とも戻す"}).click();await expect(figure(page).getByText("n = 3").first()).toBeVisible();await expect(figure(page).getByText("外した画像")).toHaveCount(0);
  expect(await seen()).toEqual(["n = 3","n = 2","n = 3"]);expect(chosen()).toBe(2);
  // Both steps can be taken back.
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect(figure(page).getByText("n = 2").first()).toBeVisible();await page.getByRole("button",{name:"1 つ戻す"}).click();await expect(figure(page).getByText("n = 3").first()).toBeVisible();
});

test("what another window has changed is read, said in a line, and never overwritten",async({page,context})=>{
  const saved=await service(context,page),moved=page.getByRole("status").filter({hasText:"別の画面で変わったので、読み直した"}),name=async(kind:string,from:string,to:string)=>{await page.getByRole("button",{name:`${kind}：${from}。名前を変える`}).click();await page.getByRole("textbox",{name:`${kind}の名前`}).fill(to);await page.keyboard.press("Enter");};
  const names=()=>[saved.experiment()?.groups.map(({label})=>label),saved.experiment()?.units?.map(({label})=>label)];
  await page.goto("/workspace?view=flow&id=w");await expect(figure(page).getByText("n = 2").first()).toBeVisible();await expect(moved).toHaveCount(0);
  const group=saved.experiment()!.groups.find(({label})=>label==="ActD_5nM")!.id;
  // A group is renamed there, then a run here: both stand.
  saved.elsewhere.save(own=>rename(own,"groups",group,"low"));
  await name("実験回","Rep2","20 May");await expect(moved).toBeVisible();
  await expect.poll(names).toEqual([["DMSO","low","ActD_50nM"],["20 May","Rep1"]]);await expect.poll(()=>heads(page)).toEqual(["DMSO","low","ActD_50nM"]);
  // The step back takes back what was done here, and nothing else.
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect.poll(names).toEqual([["DMSO","low","ActD_50nM"],["Rep1","Rep2"]]);
  // Whoever comes back to the window sees it without doing anything.
  await moved.getByRole("button",{name:"閉じる"}).click();await expect(moved).toHaveCount(0);
  saved.elsewhere.save(own=>rename(own,"groups",group,"5 nM"));await page.evaluate(()=>window.dispatchEvent(new Event("focus")));
  await expect(moved).toBeVisible();await expect.poll(()=>heads(page)).toEqual(["DMSO","5 nM","ActD_50nM"]);
  // Outlines that were corrected there are not replaced by those that were seen here.
  await page.getByRole("button",{name:/^DMSO、Rep1、Rep1\/DMSO\/01/}).click();const opened=page.getByRole("region",{name:"開いた画像"});await opened.getByRole("button",{name:"領域 1",exact:true}).click();
  saved.elsewhere.correct("f1");await opened.getByRole("button",{name:"選択領域を削除",exact:true}).click();
  await expect(page.getByText("この画像の輪郭は、別の画面で変わっていた")).not.toHaveCount(0);expect(saved.nuclei("f1")).toBe("r-f1-there");
  await expect(opened.getByRole("button",{name:"領域 2",exact:true})).toBeVisible();
  expect(saved.unexpected).toEqual([]);
});

test("after another stain is chosen for the nuclei, the figure stays with its own title until there is one of the new nuclei",async({page,context})=>{
  const saved=await service(context,page);await page.goto("/workspace?view=flow&id=w");
  const own=figure(page),title=own.getByRole("heading",{level:2}),state=page.getByRole("region",{name:"画像",exact:true}).getByRole("status").first(),point=/大きい点.*n = 2/;
  await expect(title).toHaveText("核の中の Cy3 の明るさ");await expect(own.getByText(point)).toBeVisible();
  // Every title with what stood below it: the points of one are never seen under the name of the other, and there is always a figure.
  await page.evaluate(()=>{const seen:string[]=[];Object.assign(window,{seen});new MutationObserver(()=>{const panel=document.querySelector("section[aria-label=図]"),text=`${panel?.querySelector("h2")?.textContent}${panel?.textContent?.includes("変える前のもの")?" before":""}${panel?.querySelector("svg[role]")?"":" nothing"}`;if(seen.at(-1)!==text)seen.push(text);}).observe(document.body,{childList:true,subtree:true,characterData:true});});
  await page.getByRole("button",{name:"核の色：DAPI"}).click();await page.getByRole("menuitemradio",{name:"Cy3"}).click();
  await expect(own.getByText("核の色を Cy3 に変えたので、測り直している。この図は、変える前のもの")).toBeVisible();await expect(own.getByText("測定中：残り 12 枚")).toBeVisible();
  await expect(title).toHaveText("核の中の Cy3 の明るさ");await expect(own.getByText(point)).toBeVisible();await expect(own.getByRole("button",{name:"図を保存"})).toHaveCount(0);
  // What is being done is said, before there is anything to count.
  await expect(state).toHaveText("1 枚目の核を探している");
  await expect.poll(()=>saved.writes.some(({path:at})=>at.endsWith("/runs"))).toBe(true);saved.find(3);
  await expect(title).toHaveText("核の中の DAPI の明るさ");await expect(own.getByText("変える前のもの")).toHaveCount(0);await expect(state).toHaveText("核を探している：3 / 12 枚");
  saved.find(9);await expect(state).toHaveText("12 枚すべて測定済み");await expect(own.getByText(point)).toBeVisible();
  expect(await page.evaluate(()=>(window as unknown as {seen:string[]}).seen)).toEqual(["核の中の Cy3 の明るさ","核の中の Cy3 の明るさ before","核の中の DAPI の明るさ"]);
  // One step back: the outlines that were there before are used again.
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect(title).toHaveText("核の中の Cy3 の明るさ");await expect.poll(()=>saved.nuclei("f1")).toBe("r-f1");
  expect(saved.unexpected).toEqual([]);
});
