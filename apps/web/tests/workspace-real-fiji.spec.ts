import {expect, test} from "@playwright/test";
import {execFileSync} from "node:child_process";
import {createHash} from "node:crypto";
import {mkdir, readFile, writeFile} from "node:fs/promises";
import path from "node:path";
import {openEmptyWorkspace} from "./workspace-session";

/** Opt-in registered-public-image acceptance; no detection or measurement mocks. */
test("registered BBBC007 bytes pass real Fiji, raw measurement, correction and vector exports", async ({page}) => {
  const inputs = process.env.CYTELLECT_REAL_INPUTS;
  const output = process.env.CYTELLECT_REAL_OUTPUT;
  const python = process.env.CYTELLECT_TEST_PYTHON;
  const data = process.env.CYTELLECT_TEST_DATA_DIR;
  const api = process.env.CYTELLECT_TEST_API_ORIGIN;
  if (process.env.CYTELLECT_REQUIRE_REAL_FIJI === "1") {
    for (const value of [inputs, output, python, data, api, process.env.CYTELLECT_WEB_URL]) expect(value).toBeTruthy();
  }
  test.skip(!inputs || !output || !python || !data || !api, "Requires explicitly configured isolated Fiji runtime and registered public inputs");
  await mkdir(output!, {recursive: true});
  const manifest = JSON.parse(await readFile(path.join(inputs!, "manifest.json"), "utf8"));
  const original = ["a9-actin.tif", "a9-dna.tif"];
  const bytes = await Promise.all(original.map(name => readFile(path.join(inputs!, name))));
  bytes.forEach((value, index) => expect(createHash("sha256").update(value).digest("hex")).toBe(manifest.files[original[index]]));
  const entry = await openEmptyWorkspace(page, "Registered BBBC007");
  const opened = new URL(entry, "http://localhost").searchParams.get("id"), firstRead = opened ? `/v1/workspaces/${opened}` : "/v1/workspaces";
  // Keep the first actual initial workspace read pending, without replacing its
  // response. File intake must stay disabled until hydration and loading finish.
  let releaseInitialization!: () => void;
  const heldInitialization = new Promise<void>(resolve => {releaseInitialization = resolve;});
  let initializationPending = false;
  await page.route(url => url.pathname === firstRead, async route => {
    if (route.request().method() !== "GET" || initializationPending) {
      await route.continue();
      return;
    }
    initializationPending = true;
    await heldInitialization;
    await route.continue();
  });
  try {
    // Waiting for load here could depend on the deliberately held request.
    await page.goto(entry, {waitUntil: "domcontentloaded"});
    await expect.poll(() => initializationPending).toBe(true);
    await expect(page.getByTestId("file-input")).toBeDisabled();
    await expect(page.getByTestId("folder-input")).toBeDisabled();
  } finally {
    releaseInitialization();
  }
  await expect(page.getByTestId("file-input")).toBeEnabled();
  await page.getByTestId("file-input").setInputFiles(bytes.map((buffer, index) => ({name: `a9_c${index + 1}.tif`, mimeType: "image/tiff", buffer})));
  // Two files of one colour each are one image, as their names say.
  await expect(page.getByRole("status").filter({hasText: "画像を 1 枚追加"})).toBeVisible({timeout: 120000});
  // One screen: the experiment view holds one run and one group (#284 W5, W6).
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"実験",exact:true}).click();
  await page.getByRole("button",{name:/^1 画面/}).click();
  // Its only run and group take the images added in this session, without a step of their own (#337).
  await expect(page.getByRole("region",{name:"群・実験回が未割り当ての視野"})).toHaveCount(0);
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"画像",exact:true}).click();
  const workspace = new URL(page.url()).searchParams.get("id")!;
  const [field] = await (await page.request.get(`${api}/v1/workspaces/${workspace}/region-fields`)).json();
  expect(field.image_info.channels.map((value: {channel_id: string}) => value.channel_id)).toEqual(["c1", "c2"]);
  expect(field.image_info.channels.map((value: {stain: string | null}) => value.stain)).toEqual([null, null]);
  await page.getByRole("button", {name: "設定パネル", exact: true}).click();
  const method = page.getByRole("complementary", {name: "画像解析", exact: true});
  // The pixels say which image shows the nuclei, and the first detection begins: its conditions can be changed when it has ended.
  await expect(method.getByRole("combobox", {name:"背景補正",exact: true})).toBeEnabled({timeout: 240000});
  await method.getByRole("combobox", {name:"背景補正",exact: true}).selectOption("raw");
  await method.getByRole("combobox", {name:/^核の色/}).selectOption("c2");
  // Choosing the defining channel starts a real candidate run. Measurement adopts
  // that completed run instead of replacing the candidate with another detector.
  await expect(page.getByRole("button", {name: "この輪郭を使う", exact: true})).toBeEnabled({timeout: 240000});
  // 測定 may wait for the detection after registration (U03) to end before it adopts.
  const accepted = page.waitForResponse(response => /\/runs\/[^/]+\/accept$/.test(new URL(response.url()).pathname) && response.request().method() === "POST", {timeout: 240000});
  await page.getByRole("button", {name: "測定", exact: true}).click();
  const acceptedResponse = await accepted; expect(acceptedResponse.ok()).toBeTruthy(); const adopted = await acceptedResponse.json();
  const initial = {revision_id: adopted.steps.find((step: {field_id:string;target:string})=>step.field_id===field.id&&step.target==="nuclei").revision_id};
  await expect(page.getByRole("button", {name: "測定", exact: true})).toBeEnabled({timeout: 240000});
  const measurementResponse = await page.request.get(`${api}/v1/revisions/${initial.revision_id}/region-measurements`);
  expect(measurementResponse.ok()).toBeTruthy(); const report = await measurementResponse.json();
  expect(report.protocol_version).toBe("3.0.0");
  expect(report.field_failures).toEqual([]); expect(report.field_tables[field.id].rows.length).toBeGreaterThan(0);
  expect(report.recipe).toMatchObject({version: "1.9.0", detection_scale: "nuclear-size/1.3.0", defining_channel_id: "c2", nuclear_role_source: "user_selected_role"});
  const reference = JSON.parse(execFileSync(python!, ["-B", "-c", [
    "import json,sys,numpy as np,tifffile",
    "from pathlib import Path",
    "from cytellect_api.db import Store,revisions",
    "store=Store(Path(sys.argv[1]),workspace_retention_mode=('manual' if (Path(sys.argv[1])/'.manual-workspace-retention').exists() else 'ttl'));rev=store.one(revisions,id=sys.argv[2]);root=store.safe_path(rev['result_dir'])",
    "report=json.loads((root/'measurements.json').read_text());fid=sys.argv[3];mask=np.load(root/fid/'labels.npy',allow_pickle=False)",
    "images={'c1':tifffile.imread(Path(sys.argv[4])/'a9-actin.tif'),'c2':tifffile.imread(Path(sys.argv[4])/'a9-dna.tif')}",
    "errors=[]",
    "for row in report['field_tables'][fid]['rows']:",
    " pixels=images[row['channel_id']][mask==row['region_id']].astype(np.float64)",
    " assert row['area_px']==pixels.size",
    " assert row['mean_corrected'] is None and row['integrated_corrected'] is None",
    " errors.extend([abs(row['mean']-float(np.mean(pixels))),abs(row['median']-float(np.median(pixels))),abs(row['integrated']-float(np.sum(pixels)))])",
    "assert max(errors)==0",
    "print(json.dumps({'rows':len(report['field_tables'][fid]['rows']),'max_absolute_error':max(errors),'label_count':int(len(np.unique(mask))-1)}))",
  ].join("\n"), data!, initial.revision_id, field.id, inputs!], {encoding: "utf8", env: process.env, stdio: ["ignore", "pipe", "pipe"]}));
  async function calculate(revision:string){
    // genellect/cytellect#257 decision 11: 統計 asks for no confirmation. The adopted field is described as soon as its
    // condition is chosen (D-5); the request answers the chosen measure and stain only.
    const response=page.waitForResponse(value=>{if(new URL(value.url()).pathname!==`/v1/revisions/${revision}/descriptive`||value.request().method()!=="POST")return false;
      const selection=(value.request().postDataJSON() as {selection?:{metric?:string;channel_id?:string|null}}).selection;return selection?.metric==="mean"&&selection.channel_id==="c1";},{timeout:240000});
    await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button", {name: "統計", exact: true}).click();
    await expect(page.getByRole("checkbox",{name:/確認済み/})).toHaveCount(0);
    await page.getByRole("complementary",{name:"解析対象"}).getByRole("combobox",{name:"指標",exact:true}).selectOption("mean");
    await page.getByRole("complementary",{name:"解析対象"}).getByRole("combobox",{name:"染色",exact:true}).selectOption("c1");
    const queued=await response;expect(queued.status()).toBe(202);const job=await queued.json();
    await expect(page.getByRole("button",{name:"計算",exact:true})).toBeEnabled({timeout:120000});
    await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button",{name:"グラフ",exact:true}).click();
    await expect(page.getByRole("button",{name:"グラフを選択。軸で表示設定を編集、点から元データを表示"})).toBeVisible({timeout:120000});
    return job.job_id as string;
  }
  await calculate(initial.revision_id);
  await page.screenshot({path: path.join(output!, "bbbc007-before.png"), fullPage: true});
  const initialLabels = reference.label_count;
  const firstRegion = report.field_tables[field.id].rows[0].region_id;
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button", {name: "画像", exact: true}).click();
  await page.locator(`[data-region="${firstRegion}"]`).first().click();
  // One request saves the correction, measures it and adopts it (K13-3): nothing waits for a job.
  const sent: string[] = [];
  const noted = (request: {method(): string; url(): string}) => {if (request.method() === "POST") sent.push(new URL(request.url()).pathname);};
  const outlines = () => page.locator("[data-region]").evaluateAll(paths => [...new Set(paths.map(one => Number(one.getAttribute("data-region"))))].sort((a, b) => a - b));
  const inUse = async () => {const now = await (await page.request.get(`${api}/v1/workspaces/${workspace}/selection`)).json();
    return now.entries.find((entry: {field_id: string}) => entry.field_id === field.id).target_revisions.nuclei as string;};
  const before = await outlines(); expect(before).toHaveLength(initialLabels); expect(await inUse()).toBe(initial.revision_id);
  page.on("request", noted);
  const edited = page.waitForResponse(response => new URL(response.url()).pathname === `/v1/revisions/${initial.revision_id}/region-corrections` && response.request().method() === "POST");
  await page.getByRole("button", {name: "選択領域を削除", exact: true}).click();
  const editedResponse = await edited; expect(editedResponse.status()).toBe(200);
  const answer = await editedResponse.json(), [corrected] = answer.results;
  expect(answer.results).toHaveLength(1); expect(corrected).toMatchObject({target: "nuclei", masks: {changed: [], removed_ids: [firstRegion]}});
  expect(corrected.revision_id).not.toBe(initial.revision_id);
  const left = before.filter(id => id !== firstRegion);
  await expect.poll(outlines).toEqual(left);
  await expect(page.getByRole("button", {name: "測定", exact: true})).toBeEnabled({timeout:120000});
  expect(sent).toEqual([`/v1/revisions/${initial.revision_id}/region-corrections`]); page.off("request", noted);
  // The corrected revision is the one in use; it lacks the region, and the other numbers are those measured before.
  expect(await inUse()).toBe(corrected.revision_id);
  const savedResponse = await page.request.get(`${api}/v1/revisions/${corrected.revision_id}/region-measurements`);
  expect(savedResponse.ok()).toBeTruthy(); const saved = await savedResponse.json();
  expect(saved.field_failures).toEqual([]);
  expect(saved.field_tables[field.id].rows).toEqual(report.field_tables[field.id].rows.filter((row: {region_id: number}) => row.region_id !== firstRegion)
    .map((row: object) => ({...row, analysis_revision_id: corrected.revision_id, mask_revision_id: corrected.revision_id})));
  // The figure from the uncorrected revision is not reused; it is rebuilt from the corrected one.
  const figureId=await calculate(corrected.revision_id);
  const allJobs = await (await page.request.get(`${api}/v1/workspaces/${field.workspace_id}/jobs`)).json();
  const figureJob = allJobs.find((job: {id:string;revision_id: string; kind: string; state: string}) => job.id===figureId&&job.revision_id === corrected.revision_id && job.kind === "statistics" && job.state === "succeeded");
  expect(figureJob).toBeTruthy();
  const sizes: Record<string, number> = {};
  for (const name of ["figure-001.svg", "figure-001.pdf", "plot-data.csv", "methods.md"]) {
    const response = await page.request.get(`${api}/v1/jobs/${figureJob.id}/files/${name}`); expect(response.ok()).toBeTruthy();
    const body = await response.body(); sizes[name] = body.length; expect(body.length).toBeGreaterThan(50);
    if (name.endsWith(".svg")) {expect(body.toString()).toContain("<svg"); expect(body.toString()).toContain("<text");}
    if (name.endsWith(".pdf")) expect(body.subarray(0, 5).toString()).toBe("%PDF-");
    if (name.endsWith(".csv")) expect(body.toString().trim().split(/\r?\n/).length - 1).toBe(initialLabels - 1);
    if (name === "methods.md") expect(body.toString()).toContain("mean");
    await writeFile(path.join(output!, name), body);
  }
  await page.screenshot({path: path.join(output!, "bbbc007-after.png"), fullPage: true});
  // Undo takes the detected outlines back into use, and redo the corrected ones, without measuring either again.
  await page.getByRole("navigation",{name:"作業の切替"}).getByRole("button", {name: "画像", exact: true}).click();
  await page.getByRole("button", {name: "元に戻す", exact: true}).click();
  await expect.poll(outlines).toEqual(before); await expect.poll(inUse).toBe(initial.revision_id);
  await page.getByRole("button", {name: "やり直す", exact: true}).click();
  await expect.poll(outlines).toEqual(left); await expect.poll(inUse).toBe(corrected.revision_id);
  await writeFile(path.join(output!, "receipt.json"), JSON.stringify({dataset: "BBBC007", input_sha256: original.map(name => manifest.files[name]), workspace: field.workspace_id, initial_revision: initial.revision_id, corrected_revision: corrected.revision_id, reference, exported_bytes: sizes, scope: "actual Fiji and same-mask raw arithmetic/export acceptance; not detector accuracy or biological validation"}, null, 2));
});
