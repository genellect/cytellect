import {expect,test} from "@playwright/test";
import {chosenFile,importWorkspace} from "./import-service";

/** Transport/UI contract only: the bytes are not microscopy images (#284 W5, W6). A new workspace opens on adding images, and
 * the experiment view assigns them to a group only on the researcher's choice: a selected row and its target, or folder
 * suggestions applied with 「案を適用」. */
test("images come first, with every choice added to the ones before, and go to the group the researcher assigns",async({page,context})=>{
  const state=await importWorkspace(page,context);
  const loaded=page.waitForResponse(response=>new URL(response.url()).pathname==="/v1/workspaces"&&response.request().method()==="GET");
  await page.goto("/workspace");
  await loaded;
  await expect(page.getByRole("heading",{name:"画像を追加",exact:true,level:1})).toBeVisible();
  // A second choice adds to the first instead of replacing it (#284 input 3).
  const cards=page.getByRole("complementary",{name:"視野一覧"}).locator("[class*=fieldCard]");
  await page.getByTestId("file-input").setInputFiles([chosenFile("A01.czi")]);await expect(cards).toHaveCount(1);
  await page.getByTestId("file-input").setInputFiles([chosenFile("A02.czi")]);await expect(cards).toHaveCount(2);
  // No group is assumed: the experiment view lists the images without a suggestion, and the researcher assigns them.
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"実験",exact:true}).click();
  await page.getByRole("button",{name:/^2 画面/}).click();
  const table=page.getByRole("region",{name:"群・実験回が未割り当ての視野"});
  await expect(table.getByRole("row").filter({hasText:"A01"})).toContainText("案なし");
  await expect(table.getByRole("button",{name:"案を適用"})).toHaveCount(0);
  const run=new Date().toISOString().slice(0,10);
  for(const name of ["A01","A02"])await table.getByLabel(`${name} を選択`).check();
  await table.getByLabel("選択した視野の割付先").selectOption({label:`${run} · 処理`});
  await table.getByRole("button",{name:/^選択した視野を割付/}).click();
  await expect(table).toHaveCount(0);
  const saved=()=>state.specification.spec?.experiment;
  await expect.poll(()=>Object.keys(saved()?.fields??{}).sort()).toEqual(["field-1","field-2"]);
  const design=saved()!,treated=design.groups.find(group=>group.label==="処理")!;
  expect(design.layout).toBe("pair");
  expect(design.fields?.["field-1"]).toMatchObject({group_id:treated.id,run_id:design.runs![0].id});
  await expect(page.getByRole("cell").filter({hasText:"処理 · 2 視野"})).toBeVisible();
  // The image view opens with the settings panel closed, as the demo does.
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"画像",exact:true}).click();
  await page.getByRole("region",{name:"核の画像"}).getByRole("button",{name:"核の画像はない",exact:true}).click();
  await expect(page.getByRole("button",{name:"2 画面",exact:true})).toHaveAttribute("aria-pressed","true");
  await expect(page.getByRole("complementary",{name:"画像解析",exact:true})).toHaveCount(0);
  await page.getByRole("button",{name:"設定パネル",exact:true}).click();
  await expect(page.getByRole("complementary",{name:"画像解析",exact:true})).toBeVisible();
  expect(state.unexpected).toEqual([]);
  expect(state.pageErrors).toEqual([]);
});

/** The first detection also starts the detector: on a slow computer it takes a minute. */
test("the number of screens, the groups and the runs are chosen while the nuclei are still being detected",async({page,context})=>{
  const stained={channels:[{channel_id:"c1",label:"DAPI",stain:"DAPI"}]};
  const state=await importWorkspace(page,context,{existing:true,find:()=>stained});
  let end!:()=>void;const ended=new Promise<void>(done=>{end=done;});
  await page.route("**/v1/workspaces/w/runs/run-*",async route=>{await ended;await route.fallback();});
  await page.goto("/workspace?id=w");
  const cards=page.getByRole("complementary",{name:"視野一覧"}).locator("[class*=fieldCard]"),status=page.locator("header").getByRole("status").first();
  await page.getByTestId("file-input").setInputFiles([chosenFile("A01.czi"),chosenFile("A02.czi")]);await expect(cards).toHaveCount(2);
  await expect(status).toContainText("核を検出中");
  const saved=()=>state.specification.spec?.experiment;
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"実験",exact:true}).click();
  await page.getByRole("button",{name:/^1 画面/}).click();
  // Saved at once, and the images take the only run and group without a step of their own.
  await expect.poll(()=>saved()?.layout).toBe("single");
  await expect.poll(()=>Object.keys(saved()?.fields??{}).sort()).toEqual(["field-1","field-2"]);
  await expect(page.getByRole("region",{name:"群・実験回が未割り当ての視野"})).toHaveCount(0);
  const name=page.getByRole("region",{name:"実験デザイン"}).getByLabel("群の名前").first();
  await name.fill("DMSO");await name.blur();
  await expect.poll(()=>saved()?.groups[0].label).toBe("DMSO");
  // So is the place of an image that comes meanwhile; its stain is saved with the end of the detection.
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"画像",exact:true}).click();
  await page.getByTestId("file-input").setInputFiles([chosenFile("A03.czi")]);await expect(cards).toHaveCount(3);
  await expect.poll(()=>Object.keys(saved()?.fields??{}).sort()).toEqual(["field-1","field-2","field-3"]);
  await expect(status).toContainText("核を検出中");
  // What the detection finds is still that of these images: nothing is detected again, and it can be used.
  end();
  await expect(cards.filter({hasText:"（候補）"})).toHaveCount(3);
  await expect(page.getByRole("button",{name:/^この輪郭を使う/})).toBeEnabled();
  expect(state.detected).toEqual([["field-1","field-2"],["field-3"]]);
  expect(state.unexpected).toEqual([]);
  expect(state.pageErrors).toEqual([]);
});
