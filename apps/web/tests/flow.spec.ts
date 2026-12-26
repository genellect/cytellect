import {mkdirSync,writeFileSync} from "node:fs";
import path from "node:path";
import {expect,test,type Page} from "@playwright/test";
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
  await expect(figure(page).getByRole("heading",{level:2})).toHaveText("Cy3 の明るさ");
  await expect(figure(page).getByText("n = 2")).toBeVisible();
  expect(saved.experiment()).toMatchObject({version:"2.0.0",unit:"run",control_group_id:saved.experiment()!.groups[0].id});
  // The figure is saved as it is shown, by one calculation however often.
  for(let time=0;time<2;time++){
    const file=page.waitForEvent("download");await page.getByRole("button",{name:"図を保存"}).click();await page.getByRole("menuitemradio",{name:/^SVG/}).click();await file;await expect(page.getByText("保存した")).toBeVisible();}
  expect(saved.kept).toEqual([expect.objectContaining({channel_id:"c2"})]);
  // The name of a stain, of a group, and their order.
  await page.getByRole("button",{name:"Cy3 の名前を変える"}).click();await page.getByRole("textbox",{name:"染色の名前"}).fill("NPM1");await page.keyboard.press("Enter");
  await expect(figure(page).getByRole("heading",{level:2})).toHaveText("NPM1 の明るさ");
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
  await page.getByRole("button",{name:/^DMSO、Rep2、01/}).click();await page.getByRole("region",{name:"開いた画像"}).getByRole("button",{name:"群を変える"}).click();await page.getByRole("menuitemradio",{name:"ActD_5nM"}).click();
  await expect.poll(()=>cells(page,1)).toEqual([1,2,3]);
  // Several images at once: the first, and with the shift key the last of them.
  const images=page.locator("[data-image]");
  await images.first().hover();await images.first().getByRole("checkbox").check();await images.nth(3).hover();await images.nth(3).getByRole("checkbox").click({modifiers:["Shift"]});
  await expect(page.getByText("4 枚を選択")).toBeVisible();await page.getByRole("button",{name:"実験回を変える"}).click();await page.getByRole("menuitemradio",{name:"Rep2"}).click();
  await expect.poll(()=>cells(page,0)).toEqual([0,0,2]);await page.getByRole("button",{name:"選択をやめる"}).click();
  for(let step=0;step<5;step++)await page.getByRole("button",{name:"1 つ戻す"}).click();
  await expect.poll(()=>heads(page)).toEqual(["DMSO","ActD_5nM","ActD_50nM"]);
  await expect(figure(page).getByRole("heading",{level:2})).toHaveText("Cy3 の明るさ");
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
  await page.getByRole("button",{name:/^DMSO、Rep1、01/}).click();
  const opened=page.getByRole("region",{name:"開いた画像"});
  await expect(opened.getByText("1 / 12")).toBeVisible();
  await opened.getByRole("button",{name:"次の画像"}).click();await expect(opened.getByText("2 / 12")).toBeVisible();await opened.getByRole("button",{name:"前の画像"}).click();
  await opened.getByRole("button",{name:"領域 1",exact:true}).click();await opened.getByRole("button",{name:"選択領域を削除",exact:true}).click();
  await expect(opened.getByRole("button",{name:"領域 1",exact:true})).toHaveCount(0);
  // The next step is taken before the service has answered the one before.
  await opened.getByRole("button",{name:"外す"}).click();
  await expect.poll(()=>cells(page,0)).toEqual([1,2,2]);
  await expect.poll(()=>saved.nuclei("f1")).toBe("r-f1-edited");
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect.poll(()=>cells(page,0)).toEqual([2,2,2]);
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect.poll(()=>saved.nuclei("f1")).toBe("r-f1");
  await page.getByRole("button",{name:/^DMSO、Rep1、01/}).click();await expect(opened.getByRole("button",{name:"領域 1",exact:true})).toBeVisible();
  await opened.getByRole("button",{name:"閉じる"}).click();await expect(opened).toHaveCount(0);
  expect(saved.unexpected).toEqual([]);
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
  await page.getByText("外した画像 1 枚").click();await page.getByRole("button",{name:"戻す",exact:true}).click();await expect.poll(()=>cells(page,0)).toEqual([2,2,2]);
  expect(saved.unexpected).toEqual([]);
});

test("a p value of two runs is given when it is asked for, and stays",async({page,context})=>{
  const saved=await service(context,page,false,"",NAMES,true);await page.goto("/workspace?view=flow&id=w");
  const own=figure(page),rows=own.locator("table th");
  await expect(own.getByText("あと 1 回で p 値が出る")).toBeVisible();await expect(rows).toHaveCount(0);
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
  await expect(figure(page).getByRole("heading",{level:2})).toHaveText("Cy3 の明るさ");await expect(page.getByRole("alert").filter({hasText:/\S/})).toHaveCount(0);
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
  await page.getByRole("region",{name:"図"}).getByRole("button",{name:"Cy3 陽性の割合"}).click();
  await expect(figure(page).getByRole("heading",{level:2})).toHaveText("Cy3 陽性の割合");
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
  await expect(figure(page).getByRole("heading",{level:2})).toHaveText("Cy3 陽性の割合");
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
  await page.getByRole("button",{name:"前の解析"}).click();await expect(page.getByRole("menuitemradio")).toHaveText([/^Rep of last week（/]);await page.keyboard.press("Escape");
  // Nothing was refused, and what gave no picture says what helps.
  const report=page.getByRole("region",{name:"画像の読み取り"});
  await report.getByText("画像が出なかったファイル 1 個").click();
  await expect(report.getByText("「Image1.oif.files」を選んで足す。")).toBeVisible();await expect(report.getByText("notes.txt")).toHaveCount(0);
  await report.getByText("使わなかった画像 1 枚").click();await expect(report.getByRole("button",{name:"この画像も使う"})).toBeVisible();
  expect(new URL(page.url()).searchParams.get("id")).toBe("w");
  // How an image was read stands beside it, and is changed there for all images of its form; their places stay.
  await page.getByRole("button",{name:/^DMSO、Rep1、01/}).click();const opened=page.getByRole("region",{name:"開いた画像"});
  await expect(opened.getByText("Z 14 枚：明るさは合計、輪郭は最大値")).toBeVisible();
  await opened.getByRole("button",{name:"群を変える"}).click();await page.getByRole("menuitemradio",{name:"ActD_5nM"}).click();await expect.poll(()=>cells(page,0)).toEqual([1,3,2]);
  await opened.getByRole("button",{name:"読み方を変える"}).click();await page.getByRole("menuitemradio",{name:"真ん中の 7 枚目だけを使う"}).click();
  await expect(opened.getByText("Z 14 枚のうち、7 枚目")).toBeVisible();await expect.poll(()=>cells(page,0)).toEqual([1,3,2]);
  expect(saved.unexpected).toEqual([]);
});
