import {expect, test, type Page} from "@playwright/test";
import {execFileSync} from "node:child_process";
import {mkdir} from "node:fs/promises";
import path from "node:path";
import {openEmptyWorkspace} from "./workspace-session";

/**
 * A result belongs to the images it was calculated from. After images are added, left out, put in other groups, corrected or
 * measured again, an earlier p value never stands as that of the present images: also not when the analysis is opened again
 * or was changed in another tab, and what is saved from it holds its own images. Real API, worker and Fiji StarDist on
 * registered public images (BBBC013 A01, A06, A12, CC BY 3.0; a corner of a well is one image). It checks which images a
 * result says, never biology: two corners of one well are not two runs.
 */
const api = process.env.CYTELLECT_TEST_API_ORIGIN!, origin = process.env.CYTELLECT_WEB_URL!;
type Place = {group_id: string; run_id: string; sample: null; acquired_on: null};
const place = (group_id: string, run: number): Place => ({group_id, run_id: `r${run}`, sample: null, acquired_on: null});
const FIRST = ["A01left", "A01right", "A12left", "A12right"], ALL = ["A06left", "A06right", ...FIRST];

test("an earlier p value never stands as that of the present images", async ({page, context}) => {
  test.skip(process.env.CYTELLECT_COMPARISON_REAL !== "1", "Explicit isolated acceptance with a real API, worker and Fiji");
  test.setTimeout(1_800_000);
  const output = path.join(process.env.CYTELLECT_REAL_OUTPUT!, "comparison-changed"), inputs = path.join(output, "inputs"), python = process.env.CYTELLECT_TEST_PYTHON!;
  await mkdir(inputs, {recursive: true});
  execFileSync(python, ["-B", "-c", ["import sys,tifffile", "from pathlib import Path", "source,out=map(Path,sys.argv[1:])",
    "for well in ('A01','A06','A12'):", " for stain,name in (('dapi','DAPI'),('gfp','GFP')):", "  image=tifffile.imread(source/f'{well}-{stain}.tif')",
    "  for corner,part in (('left',image[:320,:320]),('right',image[320:,320:])): tifffile.imwrite(out/f'{well}{corner}_{name}.tif',part)"].join("\n"),
    path.resolve(__dirname, "../../../fixtures/public/bbbc013"), inputs], {env: process.env, stdio: "pipe"});

  const read = async (what: string) => (await page.request.get(`${api}/v1/${what}`)).json();
  const workspace = () => new URL(page.url()).searchParams.get("id")!;
  const cards = (of: Page) => of.getByRole("complementary", {name: "視野一覧"}).getByRole("button").filter({hasText: /A\d\d(left|right)/});
  const card = (of: Page, name: string) => cards(of).filter({hasText: name});
  const mode = (of: Page, name: string) => of.getByRole("navigation", {name: "作業の切替"}).getByRole("button", {name, exact: true}).click();
  const add = async (...names: string[]) => {
    const before = await cards(page).count();
    await page.getByTestId("file-input").setInputFiles(names.flatMap(name => ["DAPI", "GFP"].map(stain => path.join(inputs, `${name}_${stain}.tif`))));
    await page.getByRole("region", {name: "取り込みの一覧"}).getByRole("button", {name: "追加", exact: true}).click();
    await expect(cards(page)).toHaveCount(before + names.length, {timeout: 120_000});
  };
  const measured = (count: number) => expect(cards(page).filter({hasText: /核\s+\d/, hasNotText: "候補"})).toHaveCount(count, {timeout: 600_000});
  const pressMeasure = async () => {
    const button = page.getByRole("button", {name: "測定", exact: true});
    await expect(button).toBeEnabled({timeout: 600_000});await button.click();
  };
  const measure = async (count: number) => {
    await page.getByLabel("測定する視野", {exact: true}).selectOption("all");
    await pressMeasure();
    await measured(count);
  };
  const send = async (method: "put" | "post", what: string, data: unknown) => {
    const answer = await page.request[method](`${api}/v1/workspaces/${workspace()}/${what}`, {headers: {Origin: origin, "X-Cytellect-Request": "1"}, data});
    expect(answer.ok(), await answer.text()).toBeTruthy();
  };
  /** Images left out of the analysis, or taken back, as another tab saves them. */
  const leaveOut = async (names: string[], reason: string | null = "ピントが合っていない") => {
    const saved = await read(`workspaces/${workspace()}/selection`) as {version: number; entries: Array<{intake: {names: string[]}}>};
    await send("post", "selection", {...saved, entries: saved.entries.map(entry => names.some(name => entry.intake.names[0].startsWith(name)) ? {...entry, exclusion_reason: reason} : entry)});
  };
  /** The groups, saved as 実験 of another tab saves them. */
  const groups = async (placed: Record<string, Place>) => {
    const entries = (await read(`workspaces/${workspace()}/selection`)).entries as Array<{field_id: string; intake: {names: string[]}}>;
    const ids = Object.fromEntries(entries.map(entry => [entry.intake.names[0].replace(/_.*/, ""), entry.field_id])), saved = await read(`workspaces/${workspace()}/analysis-spec`);
    const experiment = {version: "1.0.0", layout: "pair", groups: [{id: "a", label: "Low"}, {id: "b", label: "High"}], control_group_id: "a", acquisition_confirmed: false,
      runs: [1, 2, 3].map(run => ({id: `r${run}`, label: `Run${run}`, performed_on: null, acquired_on: null})), run_preparation: "separate", independence_confirmed: true,
      fields: Object.fromEntries(Object.entries(placed).map(([name, value]) => [ids[name], value]))};
    await send("put", "analysis-spec", {version: saved.version, spec: {...saved.spec, experiment}});
  };
  const reopen = async (view = "統計") => {await page.reload();await mode(page, view);};

  /** What the view shows: the images its result says, its numbers, and whether it says that it is from before. */
  const look = () => page.evaluate(() => {
    const panel = [...document.querySelectorAll("section[aria-label='測定結果の統計解析'],section[aria-label='図の作成・保存']")].find(value => value.getClientRects().length);
    const sources = panel && [...panel.querySelectorAll("details")].find(value => value.querySelector("summary")?.textContent?.startsWith("元の視野"));
    return sources ? {images: [...sources.querySelectorAll("button")].map(value => value.textContent!).sort().join(), numbers: /平均：.*?p [=<] [\d.]+/s.exec(panel!.textContent!)?.[0] ?? "", earlier: /変更する前の(結果|図)です/.test(panel!.textContent!)} : null;
  });
  const newest = async () => ((await read(`workspaces/${workspace()}/jobs`)) as Array<{id: string; kind: string; state: string; created: number}>).filter(job => job.kind === "statistics" && job.state === "succeeded").sort((a, b) => b.created - a.created)[0]?.id ?? "";
  let numbers = "", calculated = "";
  /** The result of the present images takes its place ("present"), or the earlier one stays and says so ("earlier"). At no
   * moment does the earlier one stand without saying it ("wrong"). */
  const outcome = async (images: string[], settled: "present" | "earlier") => {
    const present = [...images].sort().join(), before = numbers, until = Date.now() + 300_000;
    let wrong = 0, seen: Awaited<ReturnType<typeof look>> = null;
    while (Date.now() < until) {
      seen = await look();
      // A small change can leave every number as it was when rounded: a new calculation then tells the two apart.
      const own = !!seen && seen.images === present && seen.numbers !== "" && (seen.numbers !== before || await newest() !== calculated);
      if (seen && !seen.earlier && !own) {if (!wrong) wrong = Date.now();else if (Date.now() - wrong > 15_000) return "wrong, and it stays";}
      if (seen && !seen.earlier && own) {numbers = seen.numbers;calculated = await newest();return wrong ? "wrong for a moment, then present" : "present";}
      if (seen?.earlier && settled === "earlier" && Date.now() > until - 292_000) return wrong ? "wrong for a moment, then earlier" : "earlier";
      await page.waitForTimeout(100);
    }
    return `nothing: ${JSON.stringify(seen)}`;
  };
  const outcomes: Record<string, string> = {}, wanted: Record<string, string> = {};
  const check = async (way: string, images: string[], settled: "present" | "earlier") => {
    outcomes[way] = await outcome(images, settled);wanted[way] = settled;
    await page.screenshot({path: path.join(output, `${Object.keys(outcomes).length}-${settled}.png`)});
    console.log(way, "→", outcomes[way]);
  };

  await page.goto(await openEmptyWorkspace(page, "Changed comparison"));
  await add(...FIRST);await expect(cards(page).filter({hasText: "（候補）"})).toHaveCount(4, {timeout: 600_000});await measure(4);
  const placed: Record<string, Place> = {A01left: place("a", 1), A01right: place("a", 2), A12left: place("b", 1), A12right: place("b", 2)};
  await groups(placed);await reopen();
  await page.getByRole("complementary", {name: "解析対象"}).getByRole("combobox", {name: "指標", exact: true}).selectOption("area_px");
  await check("the first comparison", FIRST, "present");

  await mode(page, "画像");await add("A06left", "A06right");await mode(page, "統計");
  await check("images added", FIRST, "earlier");
  await reopen();
  await check("images added, opened again", FIRST, "earlier");
  await reopen("グラフ");
  await check("images added, the figure", FIRST, "earlier");
  // What is saved from the earlier figure is the earlier analysis alone.
  const downloaded = page.waitForEvent("download", {timeout: 300_000});
  await page.getByRole("region", {name: "図の作成・保存"}).getByRole("button", {name: "保存", exact: true}).click();
  await (await downloaded).saveAs(path.join(output, "earlier.zip"));
  const packed = JSON.parse(execFileSync(python, ["-B", "-c", ["import sys,json,io,zipfile", "z=zipfile.ZipFile(sys.argv[1]);result=json.loads(z.read('figure-result.json'))",
    "a=zipfile.ZipFile(io.BytesIO(z.read('analysis.zip')))", "print(json.dumps({'figure':sorted(f['field_id'] for f in result['source_fields']),'names':a.namelist()}))"].join("\n"), path.join(output, "earlier.zip")], {encoding: "utf8"}));
  const entries = (await read(`workspaces/${workspace()}/selection`)).entries as Array<{field_id: string; intake: {names: string[]}}>;
  const idOf = (name: string) => entries.find(entry => entry.intake.names[0].startsWith(name))!.field_id;
  expect(packed.figure).toEqual(FIRST.map(idOf).sort());
  for (const added of ["A06left", "A06right"]) expect(packed.names.filter((name: string) => name.includes(idOf(added)))).toEqual([]);

  // Images added later get no stains by themselves yet: they are given those of the others, as 染色対応 saves them.
  const stains = await read(`workspaces/${workspace()}/channel-assignments`) as {version: number; groups: Array<{assignments: unknown[]}>};
  await send("put", "channel-assignments", {version: stains.version, assignments: stains.groups[0].assignments, field_ids: ["A06left", "A06right"].map(idOf)});
  await reopen("画像");await measure(6);
  Object.assign(placed, {A06left: place("a", 3), A06right: place("b", 3)});await groups(placed);await reopen();
  await check("images added, measured and placed", ALL, "present");

  await groups({A01left: placed.A01left, A01right: placed.A01right, A12left: placed.A12left, A12right: placed.A12right});await reopen();
  // The two images have no group: the comparison waits for one, or for them to be left out.
  await check("images taken out of their groups, opened again", ALL, "earlier");
  await groups(placed);await leaveOut(["A06left", "A06right"]);
  await reopen();
  await check("images left out, opened again", FIRST, "present");

  const other = await context.newPage();await other.setViewportSize({width: 1440, height: 1000});
  await other.goto(page.url());await expect(cards(other)).toHaveCount(6);
  await groups({...placed, A01left: place("b", 1), A12left: place("a", 1)});
  await page.bringToFront();await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  // Until this tab has read the workspace again it cannot know.
  await expect(page.getByText("保存結果を再読み込み中")).toBeVisible();
  await expect(page.getByText("保存結果を再読み込み中")).toHaveCount(0, {timeout: 120_000});
  await check("other groups, chosen in another tab", FIRST, "present");
  await reopen();
  numbers = "";await check("other groups, opened again", FIRST, "present");

  await mode(page, "画像");await card(page, "A12right").click();
  await page.getByRole("button", {name: /^領域 \d+/}).first().click();
  await page.getByRole("button", {name: "選択領域を削除", exact: true}).click();
  // Side by side, each image has its own buttons.
  await expect(page.locator('button[aria-label="元に戻す"]:enabled')).toHaveCount(1, {timeout: 120_000});
  await reopen();
  await check("an outline corrected, opened again", FIRST, "present");

  // Measured again with another threshold: every outline can be another one.
  const adopted = async () => ((await read(`workspaces/${workspace()}/selection`)).entries as Array<{field_id: string; revision_id: string; exclusion_reason: string | null}>).filter(entry => !entry.exclusion_reason).map(entry => entry.revision_id).sort().join();
  const earlier = await adopted();
  await mode(page, "画像");await page.getByRole("button", {name: "設定パネル", exact: true}).click();
  await page.getByText("検出条件", {exact: true}).click();
  await page.getByLabel("確率しきい値").fill("0.8");await page.getByLabel("確率しきい値").blur();
  await page.getByLabel("測定する視野", {exact: true}).selectOption("all");
  await pressMeasure();
  await expect.poll(async () => (await adopted()).split(",").filter(id => earlier.includes(id)).length, {timeout: 600_000}).toBe(0);
  // Until this screen has read the new outlines it holds the earlier ones.
  await expect(page.getByRole("button", {name: "測定", exact: true})).toBeEnabled({timeout: 120_000});
  await mode(page, "統計");
  await check("measured again", FIRST, "present");
  await reopen();
  numbers = "";await check("measured again, opened again", FIRST, "present");
  expect(outcomes).toEqual(wanted);
  await other.close();
});
