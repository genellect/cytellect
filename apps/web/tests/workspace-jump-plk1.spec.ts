import {expect, test} from "@playwright/test";
import type {Locator} from "@playwright/test";
import {execFileSync} from "node:child_process";
import {existsSync} from "node:fs";
import {mkdir, readFile, writeFile} from "node:fs/promises";
import path from "node:path";

/** Goals C1: the two-group workflow through the real UI, API, worker and Fiji StarDist, on the
 * registered public JUMP Cell Painting images (cpg0016 source_13, CC0; fixtures/public/jump-plk1).
 * Requirements E-01–E-08 and N-02. It checks the workflow (entry, missing combinations, one ↔ two
 * screens, measurement, statistics), never detection accuracy or biological validity; only the
 * direction and the structure of the result are asserted. Images: scripts/public_jump_plk1.py. */
const RUNS = ["Run1", "Run2", "Run3"] as const;
const PLATES: Record<(typeof RUNS)[number], string> = {Run1: "CP-CC9-R1-01", Run2: "CP-CC9-R2-01", Run3: "CP-CC9-R3-01"};
// The batch dates of the public plates (20220914_Run1, 20221009_Run2, 20221017_Run3), entered as the researcher's record.
const PERFORMED: Record<(typeof RUNS)[number], string> = {Run1: "2022-09-14", Run2: "2022-10-09", Run3: "2022-10-17"};
const GROUPS = [{well: "A02", label: "Non-targeting"}, {well: "A23", label: "PLK1 KO"}] as const;
const SITES = [1, 2, 3, 4, 5];
// JUMP channel → file suffix (load_data URL_Orig* columns) → channel ID the grouping assigns.
const CHANNELS = [{id: "c01", suffix: "A01Z01C01", stain: "Hoechst", role: "nuclear"}, {id: "c03", suffix: "A02Z01C03", stain: "RNA", role: "measure"},
  {id: "c04", suffix: "A03Z01C04", stain: "ER", role: "measure"}, {id: "c05", suffix: "A04Z01C05", stain: "AGP", role: "measure"}] as const;

const imagesOf = (inputs: string, run: (typeof RUNS)[number], well: string) =>
  SITES.flatMap(site => CHANNELS.map(channel => path.join(inputs, `${PLATES[run]}_${well}_T0001F${String(site).padStart(3, "0")}L01${channel.suffix}.tif`)));

// The comparison's figure, and the fields behind it as a folded check inside the result (fields.svg, #291).
async function expectComparisonFigures(panel: Locator) {
  const loaded = (image: Locator) => expect.poll(() => image.evaluate(element => (element as HTMLImageElement).naturalWidth), {timeout: 60_000}).toBeGreaterThan(0);
  const figure = panel.getByRole("img", {name: "保存された解析結果のグラフ", exact: true});
  await expect(figure).toHaveCount(1, {timeout: 120_000});
  await expect(figure).toBeVisible();
  await loaded(figure);
  const check = panel.locator("details").filter({has: panel.page().getByText("視野ごとの分布", {exact: true})});
  if (!await check.evaluate(element => (element as HTMLDetailsElement).open)) await check.getByText("視野ごとの分布", {exact: true}).click();
  const fields = check.getByRole("img", {name: "視野ごとの測定値と中央値", exact: true});
  await expect(fields).toBeVisible();
  await loaded(fields);
}

test("C1: two groups × three runs of public JUMP images reach a paired comparison with real Fiji", async ({page}) => {
  const inputs = process.env.CYTELLECT_JUMP_PLK1_INPUTS;
  test.skip(!inputs, "Set CYTELLECT_JUMP_PLK1_INPUTS to the images of scripts/public_jump_plk1.py");
  test.setTimeout(3_600_000);
  const python = process.env.CYTELLECT_TEST_PYTHON!, api = process.env.CYTELLECT_TEST_API_ORIGIN!, origin = process.env.CYTELLECT_WEB_URL!;
  const output = process.env.CYTELLECT_JUMP_PLK1_OUTPUT!;
  for (const value of [python, api, origin, output, process.env.CYTELLECT_TEST_DATA_DIR]) expect(value).toBeTruthy();
  const repository = path.resolve(__dirname, "../../..");
  expect(path.resolve(output).startsWith(repository + path.sep), "evidence stays outside the checkout").toBe(false);
  expect(path.resolve(inputs!).startsWith(repository + path.sep), "images stay outside the checkout").toBe(false);
  await mkdir(output, {recursive: true});

  // The images are the registered public files, byte for byte.
  const registered = JSON.parse(await readFile(path.join(repository, "fixtures/public/jump-plk1/files.json"), "utf8")) as {files: Array<{name: string; sha256: string; site: number}>};
  const used = registered.files.filter(file => SITES.includes(file.site));
  expect(used).toHaveLength(120);
  for (const file of used) expect(existsSync(path.join(inputs!, file.name)), file.name).toBe(true);
  // The list goes on standard input: as an argument it would exceed the Windows command-line limit.
  execFileSync(python, ["-B", "-I", "-c", "import sys,json,hashlib\nfrom pathlib import Path\nroot=Path(sys.argv[1])\nfor item in json.load(sys.stdin):\n assert hashlib.sha256((root/item['name']).read_bytes()).hexdigest()==item['sha256'],item['name']", inputs!], {input: JSON.stringify(used)});

  // The workspace this run starts in. The installed app's own session (the PC's owner) already holds
  // the earlier cases' workspaces, so this run opens a new, empty one instead of the newest.
  let entry = "/workspace";
  if (process.env.CYTELLECT_TEST_LOCAL === "1") {
    // The installed app opens the PC's own session, as its 「解析を開始」 does. An invitation would be
    // another owner, which the local cloud-account routes (/v1/account) refuse with 401.
    const headers = {Origin: origin, "X-Cytellect-Request": "1"};
    expect((await page.request.post(`${api}/v1/local/session`, {headers})).ok()).toBeTruthy();
    const created = await page.request.post(`${api}/v1/workspaces`, {headers, data: {title: "Goals C1 public JUMP"}});
    expect(created.ok()).toBeTruthy();
    entry = `/workspace?id=${encodeURIComponent(((await created.json()) as {id: string}).id)}`;
  } else {
    const token = execFileSync(python, ["-B", "-c", "import os;from pathlib import Path;from cytellect_api.db import Store;print(Store(Path(os.environ['CYTELLECT_TEST_DATA_DIR']),workspace_retention_mode=('manual' if (Path(os.environ['CYTELLECT_TEST_DATA_DIR'])/'.manual-workspace-retention').exists() else 'ttl')).invite(3600))"], {encoding: "utf8", env: process.env, stdio: ["ignore", "pipe", "ignore"]}).trim();
    expect((await page.request.post(`${api}/v1/invitations/redeem`, {headers: {Origin: origin, "X-Cytellect-Request": "1"}, data: {token}})).ok()).toBeTruthy();
  }

  const consoleErrors: string[] = [], pageErrors: string[] = [], dialogs: string[] = [];
  page.on("console", message => {if (message.type() === "error") consoleErrors.push(message.text());});
  page.on("pageerror", error => pageErrors.push(error.message));
  page.on("dialog", dialog => {dialogs.push(dialog.message()); void dialog.dismiss();});
  const writes: string[] = [];
  page.on("request", request => {if (request.method() !== "GET") writes.push(`${request.method()} ${new URL(request.url()).pathname}`);});
  // Product alerts are inside the workspace; the empty Next.js route announcer outside it is not one.
  const noAlerts = async () => expect(await page.getByRole("main").getByRole("alert").allTextContents()).toEqual([]);

  // The first screen adds images (#284 W5, decision 1); the experiment view offers one or two screens (E-01).
  await page.goto(entry);
  await expect(page.getByRole("heading", {name: "画像を追加", level: 1})).toBeVisible();
  await page.getByRole("navigation", {name: "作業の切替"}).getByRole("button", {name: "実験", exact: true}).click();
  const choice = page.getByRole("region", {name: "実験デザイン"});
  await expect(choice.getByRole("heading", {name: "実験デザイン", level: 1})).toBeVisible();
  await expect(choice.getByRole("button", {name: /^1 画面/})).toBeEnabled();
  await expect(choice.getByRole("button", {name: /^1 画面/})).toContainText("1 群の記述");
  await expect(choice.getByRole("button", {name: /^1 画面/})).toContainText("検定はしません。");
  await expect(choice.getByRole("button", {name: /^2 画面/})).toBeEnabled();
  await expect(choice.getByRole("button", {name: /^2 画面/})).toContainText("2 群の比較");
  await expect(choice.getByRole("button", {name: /^2 画面/})).toContainText("同じ実験回で対にして比較します。");
  await choice.getByLabel("最初の実験回の実施日").fill(PERFORMED.Run1);
  await choice.getByRole("button", {name: /^2 画面/}).click();

  const setup = page.getByRole("region", {name: "実験デザイン"});
  // The heading is the purpose with the group names, control first (#257 ED-01); the one next step sits beside it (#257 ED-02).
  await expect(setup.getByRole("heading", {name: "2 群の比較：対照 × 処理", level: 1})).toBeVisible();
  await expect(setup.getByRole("button", {name: "統計で比べる →", exact: true})).toBeEnabled();
  await expect(page).toHaveURL(/[?&]id=[^&]+/);
  const workspace = new URL(page.url()).searchParams.get("id")!;
  // Choosing the form saves the design only; nothing is detected or measured (requirements E-01).
  expect(writes.some(value => /\/runs|\/region-fields|\/proposal/.test(value))).toBe(false);
  const grid = setup.getByRole("table", {name: "群と実験回"});
  const issues = setup.getByRole("list", {name: "統計の前の確認事項"});
  const status = setup.getByRole("list", {name: "実験デザインの状態"});

  // E-02: name the two groups and choose the control. The control is a radio choice on one group.
  const headers = grid.getByRole("columnheader");
  for (const [index, group] of GROUPS.entries()) {
    const name = headers.nth(index + 1).getByLabel("群の名前");
    await name.fill(group.label);
    await name.blur();
    await expect(headers.nth(index + 1).getByLabel("群の名前")).toHaveValue(group.label);
  }
  await expect(setup.getByRole("heading", {name: `2 群の比較：${GROUPS[0].label} × ${GROUPS[1].label}`, level: 1})).toBeVisible();
  const controls = grid.getByRole("radio", {name: "対照"});
  await expect(controls).toHaveCount(2);
  await headers.nth(2).getByRole("radio", {name: "対照"}).check();
  await expect(headers.nth(2).getByRole("radio", {name: "対照"})).toBeChecked();
  await headers.nth(1).getByRole("radio", {name: "対照"}).check();
  await expect(headers.nth(1).getByRole("radio", {name: "対照"})).toBeChecked();
  await expect(issues).not.toContainText("どちらの群を対照にするか選んでください。");

  // E-03: the runs are shared by both screens; names and dates are the researcher's entries.
  const rows = grid.getByRole("row");
  const runName = (index: number) => rows.nth(index + 1).getByRole("rowheader").getByLabel("名前", {exact: true});
  await runName(0).fill("Run1");
  await runName(0).blur();
  for (const run of RUNS.slice(1)) {
    await setup.getByLabel("実験回を追加（実施日）").fill(PERFORMED[run]);
    await setup.getByRole("button", {name: "追加", exact: true}).click();
    const index = RUNS.indexOf(run);
    await expect(rows).toHaveCount(index + 2);
    await expect(runName(index)).toHaveValue(PERFORMED[run]);
    await runName(index).fill(run);
    await runName(index).blur();
  }
  for (const [index, run] of RUNS.entries()) {
    await expect(runName(index)).toHaveValue(run);
    await expect(rows.nth(index + 1).getByRole("rowheader").getByLabel("実施日")).toHaveValue(PERFORMED[run]);
  }
  for (const run of RUNS) await expect(issues).toContainText(`${run} に ${GROUPS.map(group => group.label).join("、")} の画像がありません。この実験回は対にできません。`);

  // E-03/E-04: each run × group's fields are added in its own cell. Group, run and stain come from
  // the cell and the researcher's entries, not from the plate, well or channel in the file names.
  const cell = (run: (typeof RUNS)[number], groupIndex: number) => rows.nth(RUNS.indexOf(run) + 1).getByRole("cell").nth(groupIndex);
  const add = async (run: (typeof RUNS)[number], groupIndex: number) => {
    const target = cell(run, groupIndex);
    await expect(target.getByRole("button", {name: "画像を追加", exact: true})).toBeEnabled({timeout: 120_000});
    const chooser = page.waitForEvent("filechooser");
    await target.getByRole("button", {name: "画像を追加", exact: true}).click();
    await (await chooser).setFiles(imagesOf(inputs!, run, GROUPS[groupIndex].well));
    // The cell's files are listed with their run and group; 追加 registers them (#284 W5).
    await page.getByRole("region",{name:"取り込みの一覧"}).getByRole("button",{name:"追加",exact:true}).click();
    await expect(target).toContainText(`${GROUPS[groupIndex].label} · ${SITES.length} 視野`, {timeout: 300_000});
    await expect(page.getByRole("status").filter({hasText: "画像を登録中"})).toHaveCount(0, {timeout: 120_000});
  };
  const combinations = RUNS.flatMap(run => GROUPS.map((_, groupIndex) => [run, groupIndex] as const));
  for (const [run, groupIndex] of combinations.slice(0, -1)) await add(run, groupIndex);
  // E-06: before statistics, the one missing combination is named; it disappears once added.
  await expect(issues.getByText("Run3 に PLK1 KO の画像がありません。この実験回は対にできません。", {exact: true})).toBeVisible();
  await expect(issues.getByText(/の画像がありません。/)).toHaveCount(1);
  await expect(cell("Run3", 1)).toContainText("PLK1 KO · 画像なし");
  await add("Run3", 1);
  await expect(issues.getByText(/の画像がありません。/)).toHaveCount(0);
  for (const [run, groupIndex] of combinations) await expect(cell(run, groupIndex)).toContainText(`${GROUPS[groupIndex].label} · ${SITES.length} 視野`);
  await expect(setup.getByRole("region", {name: "群・実験回が未割り当ての視野"})).toHaveCount(0);
  // E-05: independence is the researcher's statement, never inferred from dates or plates.
  await expect(setup.getByRole("checkbox", {name: /各実験回は独立に行った/})).not.toBeChecked();
  const chip = (label: string) => status.getByRole("listitem").filter({hasText: new RegExp(`^${label}：`)});
  await expect(chip("独立性")).toHaveText("独立性：未確認 → 検定なし");
  await expect(chip("独立性").getByRole("img", {name: "要確認"})).toBeVisible();
  // S10 (genellect/cytellect#257 decisions 11 and 13): the acquisition and pixel settings are the researcher's statement
  // in 実験 too; nothing states them before it is ticked.
  await expect(setup.getByRole("checkbox", {name: "群の間で撮影・画素条件を比べられる"})).not.toBeChecked();
  await expect(chip("撮影条件")).toHaveText("撮影条件：未確認");
  await expect(chip("撮影条件").getByRole("img", {name: "要確認"})).toBeVisible();
  const fieldCount = RUNS.length * GROUPS.length * SITES.length;
  for (const [label, value] of [["群", GROUPS.length], ["視野", `${fieldCount} / ${fieldCount}`]] as const) {
    await expect(chip(label)).toHaveText(`${label}：${value}`);
    await expect(chip(label).getByRole("img", {name: "完了"})).toBeVisible();
  }
  // n counts only runs whose groups both have measured fields: before measuring, none, and each run says so.
  await expect(chip("実験回")).toHaveText(`実験回：0 / ${RUNS.length}`);
  await expect(chip("実験回").getByRole("img", {name: "要確認"})).toBeVisible();
  for (const run of RUNS) await expect(chip(run)).toHaveText(`${run}：未測定`);
  await expect(setup.getByRole("columnheader", {name: "実験回（n = 0）", exact: true})).toBeVisible();
  await noAlerts();

  // N-02: every field has the four channels, grouped from the file names only (no stain from names).
  const registeredFields = await (await page.request.get(`${api}/v1/workspaces/${workspace}/region-fields`)).json() as Array<{id: string; image_info: {shape: number[]; channels: Array<{channel_id: string; stain: string | null}>}}>;
  expect(registeredFields).toHaveLength(RUNS.length * GROUPS.length * SITES.length);
  for (const field of registeredFields) {
    expect(field.image_info.channels.map(channel => channel.channel_id).sort()).toEqual(CHANNELS.map(channel => channel.id));
    expect(field.image_info.channels.every(channel => channel.stain === null)).toBe(true);
  }
  const saved = await (await page.request.get(`${api}/v1/workspaces/${workspace}/analysis-spec`)).json() as {spec: {experiment: {groups: Array<{id: string; label: string}>; control_group_id: string; runs: Array<{id: string; label: string}>; fields: Record<string, {group_id: string; run_id: string}>}}};
  const design = saved.spec.experiment;
  expect(design.groups.map(group => group.label)).toEqual(GROUPS.map(group => group.label));
  expect(design.groups.find(group => group.id === design.control_group_id)?.label).toBe("Non-targeting");
  expect(design.runs.map(run => run.label)).toEqual([...RUNS]);
  expect(Object.keys(design.fields).sort()).toEqual(registeredFields.map(field => field.id).sort());

  // Stains: DNA (Hoechst) detects nuclei; the other three are measured. One save covers the set.
  await page.getByRole("navigation", {name: "作業の切替"}).getByRole("button", {name: "画像", exact: true}).click();
  const sidebar = page.getByRole("complementary", {name: "視野一覧"});
  // Until the nuclear stain is set, the list says the nuclei are detected once it is (U03).
  await expect(sidebar.getByRole("button").filter({hasText: /未測定|確認のあと核を検出/})).toHaveCount(registeredFields.length);
  await sidebar.getByRole("button").filter({hasText: /未測定|確認のあと核を検出/}).first().click();
  // 染色対応 is in the image menu (⋯), out of the way of the image work (MV-08).
  await page.locator("summary[aria-label='画像の設定']").click();
  await page.getByRole("button", {name: "染色対応", exact: true}).click();
  for (const channel of CHANNELS) {
    await page.getByLabel(`${channel.id}の染色名`, {exact: true}).fill(channel.stain);
    await page.getByLabel(`${channel.id}の役割`, {exact: true}).selectOption(channel.role);
  }
  await page.getByRole("button", {name: "保存", exact: true}).click();
  // Saving reloads the previews of every field (30 × 4 channels); allow for that, not only the default wait.
  await expect(page.getByRole("button", {name: "Hoechst · c01", exact: true})).toBeVisible({timeout: 300_000});

  // Measure every field with Fiji StarDist.
  await expect(page.getByRole("button", {name: "測定", exact: true})).toBeEnabled({timeout: 900_000});
  await page.getByLabel("測定する視野", {exact: true}).selectOption("all");
  const started = Date.now();
  await page.getByRole("button", {name: "測定", exact: true}).click();
  // 「核 N（候補）」 is the detection after registration (U03); measuring adopts it.
  await expect(sidebar.getByRole("button").filter({hasText: /核\s+\d/, hasNotText: /候補/})).toHaveCount(registeredFields.length, {timeout: 3_000_000});
  const measuredSeconds = Math.round((Date.now() - started) / 1000);
  await expect(page.getByRole("button", {name: "測定", exact: true})).toBeEnabled({timeout: 300_000});
  await noAlerts();
  const runs = await (await page.request.get(`${api}/v1/workspaces/${workspace}/runs`)).json() as Array<{state: string; steps: Array<{recipe?: {source?: string}}>}>;
  expect(runs.some(run => run.state === "adopted" && run.steps.length === registeredFields.length && run.steps.every(step => step.recipe?.source === "stardist_nuclear"))).toBe(true);
  await page.screenshot({path: path.join(output, "pair-measured.png")});

  // E-07: switching between two screens and one keeps the images, results and the experiment.
  const pairButton = page.getByRole("button", {name: "2 画面", exact: true});
  await expect(pairButton).toHaveAttribute("aria-pressed", "true");
  const control = page.getByRole("region", {name: "Non-targeting（対照）"}), treatment = page.getByRole("region", {name: "PLK1 KO", exact: true});
  const paneCount = async () => ({control: await control.locator("header small").textContent(), treatment: await treatment.locator("header small").textContent()});
  await expect(control.locator("header small")).toHaveText(/^5 視野 · 核 \d+$/);
  await expect(treatment.locator("header small")).toHaveText(/^5 視野 · 核 \d+$/);
  const before = await paneCount();
  const sidebarBefore = await sidebar.getByRole("button").filter({hasText: /核\s+\d/}).allTextContents();
  await pairButton.click();
  await expect(pairButton).toHaveAttribute("aria-pressed", "false");
  await expect(control).toHaveCount(0);
  await expect(page.getByRole("group", {name: /Hoechst/}).first()).toBeVisible();
  expect(await sidebar.getByRole("button").filter({hasText: /核\s+\d/}).allTextContents()).toEqual(sidebarBefore);
  await page.screenshot({path: path.join(output, "single-measured.png")});
  await pairButton.click();
  await expect(pairButton).toHaveAttribute("aria-pressed", "true");
  await expect(control.locator("header small")).toHaveText(before.control!);
  await expect(treatment.locator("header small")).toHaveText(before.treatment!);
  for (const run of RUNS) {
    await page.getByRole("combobox", {name: "実験回", exact: true}).selectOption({label: run});
    await expect(control.locator("header small")).toHaveText(/^5 視野 · 核 \d+$/);
    await expect(treatment.locator("header small")).toHaveText(/^5 視野 · 核 \d+$/);
  }
  await page.getByRole("navigation", {name: "作業の切替"}).getByRole("button", {name: "実験", exact: true}).click();
  for (const [run, groupIndex] of combinations) await expect(cell(run, groupIndex)).toContainText(`${GROUPS[groupIndex].label} · ${SITES.length} 視野`);
  // Once every field is measured, all three runs count: the chip, the figure and the table give the same n.
  await expect(chip("実験回")).toHaveText(`実験回：${RUNS.length}`);
  await expect(chip("実験回").getByRole("img", {name: "完了"})).toBeVisible();
  for (const run of RUNS) await expect(chip(run)).toHaveCount(0);
  await expect(setup.getByText(`（n = ${RUNS.length}）`, {exact: true})).toBeVisible();
  await expect(setup.getByRole("columnheader", {name: `実験回（n = ${RUNS.length}）`, exact: true})).toBeVisible();
  for (const [index, run] of RUNS.entries()) await expect(runName(index)).toHaveValue(run);

  // Statistics: nuclei per field, compared between the groups.
  await page.getByRole("navigation", {name: "作業の切替"}).getByRole("button", {name: "統計", exact: true}).click();
  const options = page.getByRole("complementary", {name: "解析対象"});
  await options.getByRole("combobox", {name: "指標", exact: true}).selectOption("nucleus_count");
  const panel = page.getByRole("region", {name: "測定結果の統計解析"});
  await expect(panel.locator("header")).toContainText(`${registeredFields.length} 視野`);
  await panel.getByRole("combobox", {name: "解析", exact: true}).selectOption("comparison");
  // The declared pair compares treatment − control within each run.
  await expect(panel.getByRole("combobox", {name: "対応", exact: true})).toHaveValue("paired");
  await expect(panel.getByRole("checkbox", {name: "PLK1 KO − Non-targeting（処理 − 対照）"})).toBeChecked();
  // E-08: the per-field table shows the same record as the experiment, read-only here.
  const metadata = panel.locator("details").filter({has: page.getByText("実験情報", {exact: true})});
  // With a declared experiment the table starts folded; the researcher opens it to check the record.
  if (!await metadata.evaluate(element => (element as HTMLDetailsElement).open)) await metadata.getByText("実験情報", {exact: true}).click();
  await expect(metadata.getByText("群・試料・実験回・撮影日・対応ペアは、実験デザインから決まります。")).toBeVisible();
  const conditions = metadata.locator('input[aria-label$=" condition"]'), units = metadata.locator('input[aria-label$=" experimental_unit"]'), pairs = metadata.locator('input[aria-label$=" pair"]');
  await expect(conditions).toHaveCount(registeredFields.length);
  const entered: Record<string, number> = {};
  for (let index = 0; index < registeredFields.length; index++) {
    await expect(conditions.nth(index)).toHaveAttribute("readonly", "");
    const key = `${await units.nth(index).inputValue()}|${await conditions.nth(index).inputValue()}|${await pairs.nth(index).inputValue()}`;
    entered[key] = (entered[key] ?? 0) + 1;
  }
  expect(entered).toEqual(Object.fromEntries(combinations.map(([run, groupIndex]) => [`${run} · ${GROUPS[groupIndex].label}|${GROUPS[groupIndex].label}|${run}`, SITES.length])));

  // 統計 asks for no confirmation (decision 11). Without the acquisition statement nothing is compared: the result's
  // place names that one item and no statistics request is sent.
  const statisticsPosts: string[] = [];
  page.on("request", request => {if (request.method() === "POST" && new URL(request.url()).pathname.endsWith("/common-statistics")) statisticsPosts.push(request.url());});
  await expect(panel.getByRole("checkbox", {name: /確認済み/})).toHaveCount(0);
  const remaining = panel.getByRole("button", {name: "実験：撮影条件 未確認", exact: true});
  await expect(remaining).toBeVisible();
  await expect(panel.getByRole("button", {name: "計算", exact: true})).toHaveCount(0);
  // E-05: without the independence statement the comparison is descriptive: run values and differences, no test or interval.
  const method = panel.getByRole("combobox", {name: "方法", exact: true});
  await expect(method).toHaveValue("none");
  await expect(method).toBeDisabled();
  await expect(panel.getByRole("combobox", {name: "解析", exact: true}).locator("option[value=association]")).toHaveAttribute("disabled", "");
  expect(statisticsPosts).toEqual([]);
  // The line opens 実験. The tester's statement for this workflow check, not a fact the JUMP source records.
  await remaining.click();
  await setup.getByRole("checkbox", {name: "群の間で撮影・画素条件を比べられる"}).check();
  await expect(chip("撮影条件")).toHaveText("撮影条件：確認済み");
  await expect(chip("撮影条件").getByRole("img", {name: "完了"})).toBeVisible();
  // Back in 統計 the chosen comparison is described at once (D-5): no confirmation, no 計算.
  const described = page.waitForResponse(response => response.request().method() === "POST" && new URL(response.url()).pathname.endsWith("/common-statistics"), {timeout: 300_000});
  await setup.getByRole("button", {name: "統計で比べる →", exact: true}).click();
  const describedResponse = await described;
  expect((describedResponse.request().postDataJSON() as {test: string}).test).toBe("none");
  const describedJob = ((await describedResponse.json()) as {job_id: string}).job_id;
  const descriptive = panel.getByRole("region", {name: "結果のまとめ"});
  // The premise is stated once, in the basis line (RS-04, NT-01); the points carry the runs (RS-03).
  const descriptiveBasis = descriptive.locator("summary").filter({hasText: /^記述統計 · n = 3 回/});
  await expect(descriptiveBasis).toBeVisible({timeout: 300_000});
  await expect(descriptive.getByRole("listitem").filter({hasText: /^3 回の実験すべてで減少$/})).toBeVisible();
  await expect(descriptive).toContainText("n は記録した実験回の数です。核や視野の数は n ではありません。");
  await expect(descriptive).not.toContainText("95% 信頼区間");
  await expectComparisonFigures(panel);
  const descriptiveSentence = await descriptive.locator(":scope > h3, :scope > ul li").allTextContents();
  await page.screenshot({path: path.join(output, "comparison-descriptive.png"), fullPage: true});
  // C1 is accepted on the unconfirmed design: the saved result, figure and Methods are descriptive throughout.
  const describedResult = await (await page.request.get(`${api}/v1/jobs/${describedJob}/common-statistics`)).json() as {
    spec: {test: string; plot: {kind: string}}; comparisons: unknown[]; estimates: {test: string; difference: {estimate: number | null; unavailable_reason: string | null}; runs: Array<{pair: string; control: number; treatment: number; difference: number}>}};
  expect(describedResult.spec).toMatchObject({test: "none", plot: {kind: "superplot"}});
  expect(describedResult.comparisons).toEqual([]);
  expect(describedResult.estimates.difference).toMatchObject({estimate: null, unavailable_reason: "inference_not_requested"});
  expect(describedResult.estimates.runs.map(run => run.pair).sort()).toEqual([...RUNS]);
  expect(describedResult.estimates.runs.every(run => run.difference < 0)).toBe(true);
  const descriptiveFiles: Record<string, string> = {};
  for (const name of ["figure.svg", "fields.svg", "methods.md", "estimates.csv", "estimates-runs.csv", "figure-caption.md"]) {
    const file = await page.request.get(`${api}/v1/jobs/${describedJob}/files/${name}`);
    expect(file.ok(), name).toBe(true);
    descriptiveFiles[name] = await file.text();
    await writeFile(path.join(output, `descriptive-${name}`), descriptiveFiles[name]);
  }
  expect(descriptiveFiles["methods.md"]).toContain("no hypothesis test, p-value or confidence interval was calculated");
  expect(descriptiveFiles["methods.md"]).not.toContain("independent experimental unit");
  expect(descriptiveFiles["figure-caption.md"]).toContain("independence not confirmed");
  expect(descriptiveFiles["estimates.csv"]).toContain("inference_not_requested");
  await writeFile(path.join(output, "receipt-descriptive.json"), JSON.stringify({
    scope: "Goals C1 on the unconfirmed design (E-05): descriptive comparison, figure and Methods; workflow acceptance only, not detection accuracy or biological validation",
    workspace, job: describedJob, sentence: descriptiveSentence, estimates: describedResult.estimates}, null, 2));

  // A separate path: after the researcher confirms independence, the declared paired t test is offered.
  // This checks the inferential route only; the JUMP source does not state that the runs are independent.
  await descriptiveBasis.click();
  await expect(descriptive.getByText(/実験回の独立性が未確認のため、検定と信頼区間は算出していません。/)).toBeVisible();
  await descriptive.getByRole("button", {name: "実験デザインを編集", exact: true}).click();
  await setup.getByRole("checkbox", {name: /各実験回は独立に行った/}).check();
  await expect(setup.getByRole("checkbox", {name: /各実験回は独立に行った/})).toBeChecked();
  await expect(status.getByRole("listitem").filter({hasText: /^独立性：/})).toHaveText("独立性：確認済み");
  await expect(status.getByRole("listitem").filter({hasText: /^独立性：/}).getByRole("img", {name: "完了"})).toBeVisible();
  // With the independence declared, the declared paired design determines the test: back in 統計 the description no
  // longer answers the choice, and the paired t test is calculated at once, without 計算 (#317 A5, S09).
  const accepted = page.waitForResponse(response => response.request().method() === "POST" && new URL(response.url()).pathname.endsWith("/common-statistics"), {timeout: 300_000});
  await page.getByRole("navigation", {name: "作業の切替"}).getByRole("button", {name: "統計", exact: true}).click();
  await expect(method).toHaveValue("parametric");
  await expect(method).toBeEnabled();
  await expect(panel.getByRole("combobox", {name: "解析", exact: true})).toHaveValue("comparison");
  const acceptedResponse = await accepted;
  expect((acceptedResponse.request().postDataJSON() as {test: string}).test).toBe("paired-t");
  const jobId = ((await acceptedResponse.json()) as {job_id: string}).job_id;

  // The result sentence: PLK1 KO − control, a negative difference with its 95% CI, and the superplot.
  const summary = panel.getByRole("region", {name: "結果のまとめ"});
  await expect.poll(async () => {
    expect(await panel.getByRole("alert").allTextContents()).toEqual([]);
    return summary.count();
  }, {timeout: 300_000}).toBe(1);
  // The descriptive result above is replaced by the tested one.
  await expect(summary.getByText(/^対応のある t 検定 · n = 3 回 · p/)).toBeVisible({timeout: 300_000});
  // The heading, then the points with the difference and its interval (RS-02, RS-03).
  await expect(summary.getByRole("heading", {level: 3})).toHaveText(/^PLK1 KO で、視野あたりの核数が約 [\d.]+(?:% | 個／視野)減少$/);
  const headline = (await summary.getByRole("heading", {level: 3}).textContent())!;
  const interval = summary.getByRole("listitem").filter({hasText: /^差（実験回ごとの差の平均）：−[\d.]+ .*、95% 信頼区間 /});
  await expect(interval).toBeVisible();
  await expectComparisonFigures(panel);
  await page.screenshot({path: path.join(output, "comparison.png"), fullPage: true});

  const jobs = await (await page.request.get(`${api}/v1/workspaces/${workspace}/jobs`)).json() as Array<{id: string; state: string; revision_id: string}>;
  const job = jobs.find(value => value.id === jobId)!;
  expect(job.state).toBe("succeeded");
  const result = await (await page.request.get(`${api}/v1/jobs/${job.id}/common-statistics`)).json() as {
    spec: {plot: {kind: string}; test?: string}; estimates: {control: string; treatment: string; design: string; n_pairs: number; difference: {estimate: number; ci_low: number; ci_high: number}; ratio: unknown; runs: Array<{pair: string; control: number; treatment: number; difference: number}>};
    comparisons: Array<{method: string; p_value: number}>; counts: unknown; field_summary: Array<Record<string, unknown>>; warnings?: string[]};
  expect(result.spec.plot.kind).toBe("superplot");
  expect(result.estimates).toMatchObject({control: "Non-targeting", treatment: "PLK1 KO", design: "paired", n_pairs: 3});
  expect(result.estimates.runs.map(run => run.pair).sort()).toEqual([...RUNS]);
  const {estimate, ci_low: low, ci_high: high} = result.estimates.difference;
  expect(estimate).toBeLessThan(0);
  expect(low).toBeLessThanOrEqual(estimate);
  expect(high).toBeGreaterThanOrEqual(estimate);
  for (const name of ["figure.svg", "fields.svg"]) {
    const svg = await page.request.get(`${api}/v1/jobs/${job.id}/files/${name}`);
    expect(svg.ok(), name).toBe(true);
    await writeFile(path.join(output, name), await svg.body());
  }

  await noAlerts();
  expect(dialogs).toEqual([]);
  expect(pageErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
  await writeFile(path.join(output, "receipt-inferential-route.json"), JSON.stringify({
    scope: "Inferential route check only: the tester ticked independence to exercise the paired t test; the JUMP source does not state independent runs, so these test values are not a result of the dataset (see receipt-descriptive.json for C1)",
    workspace, job: job.id, revision: job.revision_id, fields: registeredFields.length, measured_seconds: measuredSeconds,
    headline, interval: await interval.textContent(), estimates: result.estimates, comparisons: result.comparisons, counts: result.counts,
    field_summary: result.field_summary, warnings: result.warnings ?? []}, null, 2));
});

