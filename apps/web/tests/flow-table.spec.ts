import {mkdirSync,writeFileSync} from "node:fs";
import path from "node:path";
import {expect,test,type Page} from "@playwright/test";
import {NAMES as RUNS,service} from "./flow-service";

/** The names and the table of public studies as they are: zenodo.org/records/7950222 (numbers for names, the groups in a table) and
 * 11237850 (one plate of 96 wells). Transport and screen only (flow-service.ts); what a table is read as is tested beside table.ts. */
const LINES:ReadonlyArray<readonly [group:string,run:string,...images:string[]]>=[["CRISPR","IF6","20230407_1","20230407_2"],["CRISPR","IF7","20230413_11"],["DMD","IF6","20230407_13","20230413_32"],["DMD","IF7","20230413_22"],["Healthy","IF6","20230407_7"],["Healthy","IF7","20230413_1","20230413_2"]];
const IMAGES=LINES.flatMap(([,,...images])=>images),NAMES=IMAGES.map(image=>`ECad/${image}.nd2`);
const TABLE=[["hiPSC line","Experiment","Image_ID","Ecad_positive_cells","Total_cells"],...LINES.flatMap(([group,run,...images])=>images.map((image,at)=>[group,run,image,`${60+at}`,`${270-at}`])),["Healthy","IF9","20230502_1","16","312"]].map(row=>row.join("\t")).join("\n");
const WELLS=["B","C","D","E"].flatMap(row=>Array.from({length:10},(_,index)=>`230622/${row} - ${String(index+2).padStart(2,"0")}(fld 1).tif`));

const heads=(page:Page)=>page.locator("thead th[scope=col]").locator("button[aria-label^='群：']").allInnerTexts();
const cells=(page:Page)=>page.locator("tbody tr:has(th[scope=row])").evaluateAll(rows=>rows.map(row=>[...row.querySelectorAll("td")].map(cell=>cell.querySelectorAll("[data-image]").length)));
const loose=(page:Page)=>page.getByRole("region",{name:"群の分からない画像"});
/** Copied elsewhere and pasted with the keys, as from Excel. */
async function paste(page:Page,text:string){
  await page.context().grantPermissions(["clipboard-read","clipboard-write"]);
  await page.evaluate(own=>navigator.clipboard.writeText(own),text);await page.keyboard.press("ControlOrMeta+V");
}

test("a table that is pasted divides the images, says so in one line, and is taken back",async({page,context})=>{
  const saved=await service(context,page,false,"",NAMES);
  await page.goto("/workspace?view=flow&id=w");
  await expect(loose(page).locator("[data-image]")).toHaveCount(9);
  await paste(page,TABLE);
  await expect(page.getByText("表から分けた。群：hiPSC line（CRISPR、DMD、Healthy）、n：Experiment（2 回）")).toBeVisible();
  await expect.poll(()=>heads(page)).toEqual(["CRISPR","DMD","Healthy"]);await expect.poll(()=>cells(page)).toEqual([[2,2,1],[1,1,2]]);
  await expect(loose(page)).toHaveCount(0);
  // It is saved like any other change, with where every name was read.
  await expect.poll(()=>saved.experiment()?.groups.map(({label,read_from})=>[label,read_from])).toEqual(["CRISPR","DMD","Healthy"].map(text=>[text,{place:"table",text}]));
  expect(saved.experiment()).toMatchObject({unit:"run",units:[{label:"IF6"},{label:"IF7"}]});
  await page.keyboard.press("ControlOrMeta+Z");
  await expect(loose(page).locator("[data-image]")).toHaveCount(9);await expect(page.getByText("表から分けた")).toHaveCount(0);
  await expect.poll(()=>saved.experiment()?.groups).toEqual([]);
  expect(saved.unexpected).toEqual([]);
});

test("what the columns were taken for is seen, and changed in one step",async({page,context})=>{
  const saved=await service(context,page,false,"",NAMES);
  await page.goto("/workspace?view=flow&id=w");await expect(loose(page).locator("[data-image]")).toHaveCount(9);
  await paste(page,TABLE);await page.getByRole("button",{name:"列の使い方"}).click();await expect(page.getByText("画像のない行：1")).toBeVisible();
  const columns=page.getByRole("region",{name:"列の使い方"}),use=(header:string)=>columns.getByRole("combobox",{name:`${header} の使い方`});
  for(const [header,own] of [["hiPSC line","group"],["Experiment","run"],["Image_ID","image"],["Total_cells","none"]])await expect(use(header)).toHaveValue(own);
  // IF6 and IF7 do not begin anew in every group: they are the same two in all of them.
  await use("Experiment").selectOption("個体");
  await expect(page.getByText("n：Experiment（どの群も同じ 2 個体）")).toBeVisible();await expect.poll(()=>saved.experiment()?.unit).toBe("animal");
  await use("hiPSC line").selectOption("使わない");await expect(page.getByText("群：なし、n：Experiment（2 個体）")).toBeVisible();await expect.poll(()=>heads(page)).toEqual([]);
  // One step at a time, also with the column uses that are shown.
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect(use("hiPSC line")).toHaveValue("group");await expect.poll(()=>heads(page)).toEqual(["CRISPR","DMD","Healthy"]);
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect(use("Experiment")).toHaveValue("run");
  // The note is about this paste: it goes with the next change, and comes back with the step back.
  await page.getByRole("button",{name:/、20230407_1、/}).click();await page.getByRole("region",{name:"開いた画像"}).getByRole("button",{name:"群を変える"}).click();await page.getByRole("menuitemradio",{name:"Healthy"}).click();
  await expect(page.getByText(/^表から分けた/)).toHaveCount(0);
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect(page.getByText(/^表から分けた/)).toBeVisible();
  await page.getByRole("button",{name:"表の知らせを閉じる"}).click();await expect(page.getByText(/^表から分けた/)).toHaveCount(0);await expect.poll(()=>heads(page)).toEqual(["CRISPR","DMD","Healthy"]);
  expect(saved.unexpected).toEqual([]);
});

test("the button beside the images without a group says what to copy",async({page,context})=>{
  const saved=await service(context,page,false,"",NAMES);
  await page.goto("/workspace?view=flow&id=w");
  await loose(page).getByRole("button",{name:"Excel の表を貼って分ける"}).click();
  await expect(loose(page).getByText("Excel で、画像の名前か番号の列と、群の列をコピーする。")).toBeVisible();
  const field=loose(page).getByRole("textbox",{name:"表を貼る場所"});await expect(field).toBeFocused();
  await paste(page,"only one cell");await expect(loose(page).getByRole("alert")).toHaveText("2 列以上のセルが必要。");
  // Another table than that of these images changes nothing, and says so.
  await paste(page,"Mouse\tGroup\n901\tWT\n902\tKO");await expect(page.getByText("表の中に、画像の名前や番号が見つからない")).toBeVisible();
  expect(saved.experiment()?.groups??[]).toEqual([]);
  await loose(page).getByRole("button",{name:"Excel の表を貼って分ける"}).click();await paste(page,TABLE.split("\n").filter(line=>!line.includes("20230413_2\t")).join("\n"));
  await expect(page.getByText("表から分けた（9 枚のうち 8 枚）。群：hiPSC line（CRISPR、DMD、Healthy）、n：Experiment（2 回）")).toBeVisible();
  await page.getByRole("button",{name:"表にない画像 1 枚を選ぶ"}).click();await expect(page.getByText("1 枚を選択")).toBeVisible();
  expect(saved.unexpected).toEqual([]);
});

test("wells are swept on the picture of the plate, and what is chosen gets its group",async({page,context})=>{
  const saved=await service(context,page,false,"",WELLS);
  await page.goto("/workspace?view=flow&id=w");
  const plate=page.getByRole("grid",{name:"プレート"}),well=(name:string)=>plate.getByRole("gridcell",{name:new RegExp(`^${name}、`)}),name=async(group:string)=>{await page.getByRole("button",{name:"群を変える"}).click();await page.getByRole("textbox",{name:"新しい群"}).fill(group);await page.keyboard.press("Enter");};
  await expect(plate.getByRole("gridcell")).toHaveCount(96);await expect(well("A1")).toHaveAccessibleName("A1、画像なし");
  // From corner to corner; what was chosen before is not chosen any more.
  await well("B2").hover();await page.mouse.down();await well("C3").hover();await well("D4").hover();await page.mouse.up();
  await expect(page.getByText("9 枚を選択")).toBeVisible();await name("DMSO");
  await plate.getByRole("columnheader",{name:/^5 列/}).click();await expect(page.getByText("4 枚を選択")).toBeVisible();
  await plate.getByRole("columnheader",{name:/^6 列/}).click({modifiers:["ControlOrMeta"]});await expect(page.getByText("8 枚を選択")).toBeVisible();await name("Paclitaxel 1 nM");
  await expect(well("B2")).toHaveAccessibleName("B2、1 枚、DMSO");await expect(well("E5")).toHaveAccessibleName("E5、1 枚、Paclitaxel 1 nM");
  await expect.poll(()=>Object.values(saved.experiment()?.fields??{}).filter(({group_id})=>group_id).length).toBe(17);
  // A letter, with the keys alone: one stop for the whole plate.
  await expect(plate.locator("[tabindex='0']")).toHaveCount(1);await well("B7").click();await page.keyboard.press("ArrowDown");await page.keyboard.press("Shift+ArrowDown");await page.keyboard.press("Shift+ArrowRight");
  await expect(page.getByText("4 枚を選択")).toBeVisible();
  await page.keyboard.press("Home");await expect(plate.locator(":focus")).toHaveAccessibleName(/^D 行/);await page.keyboard.press("Space");await expect(page.getByText(/^1\d 枚を選択/)).toBeVisible();
  expect(saved.unexpected).toEqual([]);
});

test("a table that comes while the images are read divides them when all are here",async({page,context})=>{
  const saved=await service(context,page,true),folder=test.info().outputPath("exp"),names=RUNS.map(name=>name.replace(".ome.tif",".czi"));
  for(const name of names){const file=path.join(folder,name);mkdirSync(path.dirname(file),{recursive:true});writeFileSync(file,"12345");}
  await page.goto("/workspace?view=flow&id=new");await page.locator("input[type=file]").nth(1).setInputFiles(folder);
  await expect.poll(()=>heads(page)).toEqual(["DMSO","ActD_5nM","ActD_50nM"]);
  // What only some of the images are called is no reason to say that the others are missing.
  await paste(page,[["Image","Genotype"],...names.map((name,at)=>[name,at%2?"KO":"WT"])].map(row=>row.join("\t")).join("\n"));
  await expect(page.getByText("表：画像の読み取りを待っている")).toBeVisible();await expect.poll(()=>heads(page)).toEqual(["DMSO","ActD_5nM","ActD_50nM"]);
  saved.release();
  // The names know a drug with its control and doses, and the table a genotype: no mean unites the three.
  await expect(page.getByText(/^表から分けた。群：Genotype（WT、KO）、もう 1 つの違い：/)).toBeVisible();await expect.poll(()=>heads(page)).toEqual(["WT","KO","WT","KO","WT","KO"]);
  await expect.poll(()=>saved.experiment()?.groups.map(({label})=>label)).toEqual(["WT","KO"]);
  expect(saved.unexpected).toEqual([]);
});

test("which of two numbers is meant is asked with an image that shows the difference",async({page,context})=>{
  const saved=await service(context,page,false,"",[1,2,3,4].flatMap(a=>[1,2,3,4].map(b=>`scan/${a}_${b}.nd2`))),table="No.\tGroup\n1\tWT\n2\tKO\n3\tWT\n4\tKO";
  await page.goto("/workspace?view=flow&id=w");await expect(loose(page).locator("[data-image]")).toHaveCount(16);
  // Text that is pasted into a field is the text of that field.
  await loose(page).locator("[data-image]").first().getByRole("checkbox").check();await page.getByRole("button",{name:"群を変える"}).click();await page.getByRole("textbox",{name:"新しい群"}).focus();
  await paste(page,table);await expect(page.getByText("表の番号：名前のどの数字か")).toHaveCount(0);await page.keyboard.press("Escape");await page.getByRole("button",{name:"選択をやめる"}).click();
  await paste(page,table);
  await expect(page.getByText("表の番号：名前のどの数字か")).toBeVisible();await expect(loose(page).locator("[data-image]")).toHaveCount(16);
  const choices=page.getByRole("button",{name:/^「1_2」は/});await expect(choices).toHaveText(["「1_2」は 1","「1_2」は 2"]);
  await choices.nth(1).click();await expect.poll(()=>heads(page)).toEqual(["WT","KO"]);
  await expect(page.getByRole("button",{name:/^KO、.*1_2、/})).toBeVisible();
  // The other number is one step away afterwards as well.
  await page.getByRole("button",{name:"列の使い方"}).click();await page.getByRole("button",{name:"名前の別の番号で探す"}).click();await expect(page.getByRole("button",{name:/^WT、.*1_2、/})).toBeVisible();
  expect(saved.unexpected).toEqual([]);
});

test("a step back shows the table before, with its own columns",async({page,context})=>{
  const saved=await service(context,page,false,"",NAMES);
  await page.goto("/workspace?view=flow&id=w");await expect(loose(page).locator("[data-image]")).toHaveCount(9);
  // Two columns of the first table find the images: the short names, and the files.
  await paste(page,[["Image","File","Genotype"],...IMAGES.map((image,at)=>[image,`${image}.nd2`,at%2?"KO":"WT"])].map(row=>row.join("\t")).join("\n"));await expect.poll(()=>heads(page)).toEqual(["WT","KO"]);
  await paste(page,TABLE);await expect.poll(()=>heads(page)).toEqual(["CRISPR","DMD","Healthy"]);
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect.poll(()=>heads(page)).toEqual(["WT","KO"]);
  await page.getByRole("button",{name:"列の使い方"}).click();const other=page.getByRole("combobox",{name:/^(?:Image|File) の使い方$/}),used=await other.evaluateAll(all=>all.map(one=>(one as HTMLSelectElement).value));
  await other.nth(used.indexOf("none")).selectOption("画像");
  await expect(other.nth(used.indexOf("none"))).toHaveValue("image");await expect(page.getByRole("combobox",{name:/の使い方$/})).toHaveCount(3);await expect.poll(()=>heads(page)).toEqual(["WT","KO"]);
  // A column whose cells stand in no name stays what it was, and says why.
  const genotype=page.getByRole("combobox",{name:"Genotype の使い方"});await genotype.selectOption("画像");await expect(page.getByText("画像が見つからない",{exact:true})).toBeVisible();await expect(genotype).toHaveValue("group");
  expect(saved.unexpected).toEqual([]);
});

test("a plate of 384 wells is swept and walked like a small one",async({page,context})=>{
  const wells=Array.from({length:16},(_,row)=>String.fromCharCode(65+row)).flatMap(row=>Array.from({length:24},(_,at)=>`screen/${row}${String(at+1).padStart(2,"0")}.tif`)),saved=await service(context,page,false,"",wells);
  await page.goto("/workspace?view=flow&id=w");const plate=page.getByRole("grid",{name:"プレート"}),well=(name:string)=>plate.getByRole("gridcell",{name:new RegExp(`^${name}、`)});
  await expect(plate.getByRole("gridcell")).toHaveCount(384);
  // The whole plate stands on the screen beside the button for the table, and nothing is cut off.
  const box=(await plate.boundingBox())!,panel=(await page.locator("main > section, main section").first().boundingBox())!;expect(box.x+box.width).toBeLessThanOrEqual(panel.x+panel.width);
  await well("C3").hover();await page.mouse.down();await well("F9").hover();await well("N22").hover();await page.mouse.up();
  await expect(page.getByText("240 枚を選択")).toBeVisible();
  // The control stands in the first two columns, the empty wells in the last ones.
  await plate.getByRole("columnheader",{name:/^1 列/}).click();await plate.getByRole("columnheader",{name:/^2 列/}).click({modifiers:["Shift"]});await expect(page.getByText("32 枚を選択")).toBeVisible();
  await well("A1").click();await page.keyboard.press("End");await expect(plate.locator(":focus")).toHaveAccessibleName(/^A24、/);await page.keyboard.press("ControlOrMeta+End");await expect(plate.locator(":focus")).toHaveAccessibleName(/^P24、/);
  await page.keyboard.press("Space");await expect(page.getByText("2 枚を選択")).toBeVisible();
  expect(saved.unexpected).toEqual([]);
});

test("what was put together is told below each other, and one press divides by it or counts it",async({page,context})=>{
  // The names say a construct, a phase and a day, and the table a buffer and a vendor beside the group.
  const rows=["Aurora","Plk"].flatMap(gene=>["5A","dN"].flatMap(kind=>["prophase","anaphase"].flatMap(phase=>["d1","d2","d3"].map(day=>[gene,kind,phase,day])))),names=rows.map(row=>`fixed/${row.join("_")}.tif`);
  const saved=await service(context,page,false,"",names);await page.goto("/workspace?view=flow&id=w");await expect(page.locator("[data-image]").first()).toBeVisible();
  await paste(page,[["Image","Group","Buffer","Vendor"],...names.map((name,at)=>[name,at%2?"Drug":"DMSO",at%3?"low":"high",at%5?"Abc":"Def"])].map(row=>row.join("\t")).join("\n"));
  const told=page.getByRole("group",{name:"まとめた違い"}),right=page.getByRole("group",{name:"分け方を直す"}),lines=right.getByRole("listitem");
  await expect.poll(()=>heads(page)).toEqual(["DMSO","Drug"]);
  // In one line by their values, with nothing to press; the images begin below the note, also when the columns are opened.
  await expect(told.getByText(/^同じ群にある違い：.*・.*、/).first()).toBeVisible();await expect(told.getByRole("button")).toHaveCount(0);expect((await told.boundingBox())!.height).toBeLessThan(30);
  const below=async()=>{const note=(await page.locator("[data-table-note]").boundingBox())!,first=(await page.locator("[data-image]").first().boundingBox())!;return first.y>=note.y+note.height;};
  expect(await below()).toBe(true);
  await page.getByRole("button",{name:"列の使い方"}).click();await expect.poll(()=>lines.count()).toBeGreaterThan(3);expect(await below()).toBe(true);
  // Every button says by itself what it does.
  for(const text of ["5A と dN","d1・d2・d3"])await expect(right.getByRole("button",{name:`${text} でも分ける`,exact:true})).toBeVisible();
  await right.getByRole("button",{name:"5A と dN でも分ける"}).click();await expect.poll(()=>saved.experiment()?.second?.levels.map(({label})=>label).toSorted()).toEqual(["5A","dN"]);
  await expect(right.getByRole("button",{name:"5A と dN でも分ける"})).toHaveCount(0);await expect(right.getByRole("button",{name:"Group で分けない"})).toBeVisible();
  await right.getByRole("button",{name:"5A・dN で分けない"}).click();await expect.poll(()=>saved.experiment()?.second??null).toBeNull();
  await right.getByRole("button",{name:"d1・d2・d3 を別の実験回として数える"}).click();await expect(page.getByText(/^表から分けた。群：Group（DMSO、Drug）、n：.*（3 回）$/)).toBeVisible();await expect.poll(()=>saved.experiment()?.units?.map(({label})=>label)).toEqual(["d1","d2","d3"]);
  await page.getByRole("button",{name:"1 つ戻す"}).click();await expect(page.getByText("表から分けた。群：Group（DMSO、Drug）、n：分からない",{exact:true})).toBeVisible();
  expect(saved.unexpected).toEqual([]);
});

test("the line of the differences writes their values, and counts only what it has no room for",async({page,context})=>{
  const heads=["Buffer","Vendor","Shade","Operator hand","Genotype","Time (h)","Antibody","Coverslip coating","Plastic ware","Serum lot"],kinds=["low|high","Abc|Def","pale|dark","firm|soft","WT|KO","4|24","anti-Aa|anti-Bb","PLL|gelatin","Mowiol|glycerol","Kx|Ly"].map(own=>own.split("|"));
  // Every heading parts the images in a way of its own.
  const names=Array.from({length:64},(_,at)=>`scan/${String(at+1).padStart(3,"0")}.tif`),value=(at:number,column:number)=>kinds[column][Math.floor(Math.abs(Math.sin((at+1)*(column+2)*12.9898))*1000)%2];
  const saved=await service(context,page,false,"",names);await page.goto("/workspace?view=flow&id=w");await expect(page.locator("[data-image]").first()).toBeVisible();
  await paste(page,[["Image","Group",...heads],...names.map((name,at)=>[name,at%2?"Drug":"DMSO",...heads.map((_,column)=>value(at,column))])].map(row=>row.join("\t")).join("\n"));
  const told=page.getByRole("group",{name:"まとめた違い"}),line=told.locator("p").first(),right=page.getByRole("group",{name:"分け方を直す"}),lines=right.getByRole("listitem"),opens=page.getByRole("button",{name:"列の使い方"});
  // What divides by itself is taken back, so that all of them are told.
  await opens.click();await expect(right).toBeVisible();for(const name of ["Genotype","Time (h)"]){const back=right.getByRole("button",{name:`${name} で分けない`});if(await back.count())await back.click();}
  await expect(lines).toHaveCount(heads.length);await opens.click();await expect(right).toHaveCount(0);
  const seen:Record<number,{told:number;left:number}>={};
  for(const [width,height] of [[1440,900],[720,900],[390,844]]){
    await page.setViewportSize({width,height});
    // Written and counted together they are all, in one line, and nothing is cut off.
    const read=async()=>{const text=await line.locator("> span:first-child strong").innerText(),left=await line.locator("> span").allInnerTexts();return {told:text.split("、").length,left:Number(/^ほか (\d+) 件$/.exec(left[1]??"")?.[1]??0)};};
    await expect.poll(async()=>{const {told:some,left}=await read();return some+left;}).toBe(heads.length);
    expect((await line.boundingBox())!.height).toBeLessThan(30);expect(await line.locator("> span").first().evaluate(own=>own.scrollWidth<=own.clientWidth+1)).toBe(true);
    seen[width]=await read();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  }
  expect(seen[390].left).toBeGreaterThan(0);expect(seen[390].told).toBeLessThan(seen[1440].told);
  expect(saved.unexpected).toEqual([]);
});
