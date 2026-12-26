import {expect, test, type Page} from "@playwright/test";
import {execFileSync} from "node:child_process";
import {createHash} from "node:crypto";
import {mkdir, mkdtemp, readFile, rm, writeFile} from "node:fs/promises";
import {tmpdir} from "node:os";
import path from "node:path";

/**
 * What a researcher meets with real files and the real service: every chosen file is sent as it is, the images inside appear, and
 * what gave none is explained beside them. The files hold the registered public BBBC007 fields a9 and f9620 (DNA and actin) with
 * their values unchanged; the image of numbered regions is an array of a9's size, of which only the numbers count. What the
 * service finds in the files of each maker is tested in tests/test_import_worker.py. No file names its stains, so nuclei are looked for
 * only where a test picks the image that shows them (the last one).
 */
const inputs = process.env.CYTELLECT_REAL_INPUTS, python = process.env.CYTELLECT_TEST_PYTHON, data = process.env.CYTELLECT_TEST_DATA_DIR;
const api = process.env.CYTELLECT_TEST_API_ORIGIN, origin = process.env.CYTELLECT_WEB_URL;
type Payload = {name:string;mimeType:string;buffer:Buffer};
interface Design {groups:Array<{id:string;label:string}>;control_group_id:string;runs:Array<{id:string;label:string}>;fields:Record<string, {group_id:string;run_id:string}>;independence_confirmed:boolean;run_preparation?:unknown}

const tiff = (name:string, buffer:Buffer):Payload => ({name, mimeType:"image/tiff", buffer});
/** Bytes that lines of Python write to `out`; `images` are registered public images. */
const written = (images:readonly string[], ...lines:string[]) => execFileSync(python!, ["-B", "-c", ["import io,sys,numpy as np,tifffile", "images=[tifffile.imread(name) for name in sys.argv[1:]];out=io.BytesIO()", ...lines, "sys.stdout.buffer.write(out.getvalue())"].join("\n"), ...images.map(name => path.join(inputs!, name))],
  {env:process.env, stdio:["ignore", "pipe", "pipe"], maxBuffer:1024 ** 3});
async function files() {
  const manifest = JSON.parse(await readFile(path.join(inputs!, "manifest.json"), "utf8")) as {files:Record<string, string>};
  const read = async (name:string) => {const bytes = await readFile(path.join(inputs!, name));expect(createHash("sha256").update(bytes).digest("hex")).toBe(manifest.files[name]);return bytes;};
  const [a9dna, a9actin, f9620dna, f9620actin] = await Promise.all(["a9-dna.tif", "a9-actin.tif", "f9620-dna.tif", "f9620-actin.tif"].map(read));
  // One file with both colours, as Fiji saves a composite.
  const both = (field:string) => written([`${field}-actin.tif`, `${field}-dna.tif`], "tifffile.imwrite(out,np.stack(images),imagej=True,metadata={'axes':'CYX'})"), field = both("a9"), other = both("f9620");
  return {a9: tiff("BBBC007-a9.tif", field), f9620: tiff("BBBC007-f9620.tif", other), copy: tiff("BBBC007-a9 のコピー.tif", field), cut: tiff("BBBC007-e3.tif", other.subarray(0, 32)), whole: tiff("BBBC007-e3.tif", written(["a9-dna.tif"], "tifffile.imwrite(out,images[0][:200])")),
    // One file for each colour, with the channel as the name says it. (C01 and C02 could as well be two wells: docs/web.md.)
    colours: [tiff("BBBC007-a9_ch01.tif", a9dna), tiff("BBBC007-a9_ch02.tif", a9actin), tiff("BBBC007-f9620_ch01.tif", f9620dna), tiff("BBBC007-f9620_ch02.tif", f9620actin)],
    // Nine plain squares with the numbers 1 to 9.
    regions: tiff("a9 の輪郭.tif", written(["a9-dna.tif"], "numbers=np.zeros(images[0].shape[:2],np.int32)", "for n in range(9): numbers[20+40*(n//3):40+40*(n//3),20+40*(n%3):40+40*(n%3)]=n+1", "tifffile.imwrite(out,numbers)")),
    // Three planes along Z, each the public image.
    stack: tiff("a9 の Z.tif", written(["a9-dna.tif"], "tifffile.imwrite(out,np.stack(images*3),imagej=True,metadata={'axes':'ZYX'})")),
    text: {name:"読み方.txt", mimeType:"text/plain", buffer:Buffer.from("BBBC007")}};
}

async function signIn(page:Page) {
  // One-use token is captured only in memory, never logged or saved in evidence.
  const token = execFileSync(python!, ["-B", "-c", "import os;from pathlib import Path;from cytellect_api.db import Store;print(Store(Path(os.environ['CYTELLECT_TEST_DATA_DIR']),workspace_retention_mode=('manual' if (Path(os.environ['CYTELLECT_TEST_DATA_DIR'])/'.manual-workspace-retention').exists() else 'ttl')).invite(3600))"], {encoding:"utf8", env:process.env, stdio:["ignore", "pipe", "ignore"]}).trim();
  expect((await page.request.post(`${api}/v1/invitations/redeem`, {headers:{Origin:origin!, "X-Cytellect-Request":"1"}, data:{token}})).ok()).toBeTruthy();
  await page.goto("/workspace");
  await page.getByRole("button", {name:/新しいワークスペース/}).first().click();
  await expect(page.getByTestId("file-input")).toBeEnabled();
}
const workspaceId = (page:Page) => new URL(page.url()).searchParams.get("id")!;
const read = async <T>(page:Page, part:string) => await (await page.request.get(`${api}/v1/workspaces/${workspaceId(page)}/${part}`)).json() as T;
const design = async (page:Page) => (await read<{spec:{experiment?:Design}|null}>(page, "analysis-spec")).spec?.experiment;
/** How many images each group has, by its label. */
const placed = async (page:Page) => {const own = await design(page);return Object.fromEntries((own?.groups ?? []).map(({id, label}) => [label, Object.values(own!.fields).filter(field => field.group_id === id).length]));};
const cards = (page:Page) => page.getByRole("complementary", {name:"視野一覧"}).locator("[class*=fieldCard]");
/** How far the chosen files are. Without an AI the same place also says that there is none. */
const line = (page:Page) => page.locator("footer").getByRole("status").filter({hasText:/画像|ファイル/});
const list = (page:Page) => page.getByRole("complementary", {name:"取込", exact:true});
const row = (page:Page, text:string) => list(page).getByRole("listitem").filter({hasText:text});

test.describe("real files against the real API", () => {
  test.skip(!inputs || !python || !data || !api || !origin, "Requires the registered public inputs and an isolated API");
  test.beforeEach(() => {test.setTimeout(480000);});

  test("a folder of everything gives its images; a copy, an image of numbered regions and a broken file are explained beside them, and a whole file later helps", async ({page}) => {
    const input = await files();await signIn(page);
    await page.getByTestId("file-input").setInputFiles([input.a9, input.f9620, input.copy, input.cut, input.regions, input.text]);
    await expect(line(page)).toHaveText("画像を 2 枚追加", {timeout:120000});
    await expect(cards(page)).toHaveCount(2);await expect(cards(page).filter({hasText:/a9|f9620/})).toHaveCount(2);
    // Nothing is asked and nothing is in the way: what gave no image waits behind 「取込」.
    await expect(list(page)).toHaveCount(0);await expect(page.getByRole("main").getByRole("alert").filter({hasText:/\S/})).toHaveCount(0);
    await page.getByRole("button", {name:"取込 3件", exact:true}).click();
    await expect(row(page, "BBBC007-e3.tif")).toContainText("途中で切れているファイル");await expect(row(page, "BBBC007-e3.tif")).toContainText("もう一度コピーして選ぶ");
    await expect(row(page, "BBBC007-a9 のコピー.tif")).toContainText("「BBBC007-a9」と同じ中身");await expect(row(page, "a9 の輪郭.tif")).toContainText("領域の番号が入った画像");
    // A text is no image: it is named for the one who looks for it, and not counted.
    await list(page).getByText("画像ではないファイル 1 個", {exact:true}).click();await expect(row(page, "読み方.txt")).toContainText("画像ではなかったもの");
    // A whole file of the same name comes with the next choice. What was broken of the first one stays named: it could be another day's.
    await page.getByTestId("file-input").setInputFiles(input.whole);
    await expect(cards(page)).toHaveCount(3, {timeout:120000});
    await expect(page.getByRole("button", {name:"取込 3件", exact:true})).toBeVisible();await expect(row(page, "BBBC007-e3.tif")).toHaveCount(1);
    // The values are those of the files, and the same is there when the page is read again.
    const fields = await read<Array<{display_name:string;image_info:{shape:number[];channels:Array<{channel_id:string}>}}>>(page, "region-fields");
    expect(fields.map(field => [field.display_name, field.image_info.channels.length]).sort()).toEqual([["BBBC007-a9", 2], ["BBBC007-e3", 1], ["BBBC007-f9620", 2]]);
    await page.reload();await expect(cards(page)).toHaveCount(3, {timeout:60000});
    await page.getByRole("button", {name:"取込 3件", exact:true}).click();await expect(row(page, "BBBC007-a9 のコピー.tif")).toBeVisible();
    // Read once, the list is put away, also for the next time.
    await list(page).getByRole("button", {name:"この一覧を消す", exact:true}).click();await expect(page.getByRole("button", {name:/^取込/})).toHaveCount(0);
    await page.reload();await expect(cards(page)).toHaveCount(3, {timeout:60000});await expect(page.getByRole("button", {name:/^取込/})).toHaveCount(0);
  });

  test("files of one colour each are one image where their names say so, whatever the order in which they are chosen", async ({page}) => {
    const input = await files();await signIn(page);
    await page.getByTestId("file-input").setInputFiles([input.colours[0], input.colours[1], input.colours[3], input.colours[2]]);
    await expect(line(page)).toHaveText("画像を 2 枚追加", {timeout:120000});await expect(cards(page)).toHaveCount(2);
    await expect(page.getByRole("button", {name:/^取込/})).toHaveCount(0);
    // Eight plain planes under the names of a Yokogawa CellVoyager: two places in four colours, as in the JUMP acceptance. Each has a
    // value of its own.
    const planes = [1, 2].flatMap(site => ["A01Z01C01", "A02Z01C03", "A03Z01C04", "A04Z01C05"].map((name, at) =>
      tiff(`CP-CC9-R1-01_A02_T0001F00${site}L01${name}.tif`, written([], `tifffile.imwrite(out,np.full((64,64),${100 * site + at},np.uint16))`))));
    await page.getByTestId("file-input").setInputFiles(planes.reverse());
    await expect(cards(page)).toHaveCount(4, {timeout:120000});
    const fields = await read<Array<{display_name:string;image_info:{channels:Array<{channel_id:string}>;reading:{sources:Array<{path:string}>}}}>>(page, "region-fields");
    const joined = Object.fromEntries(fields.map(field => [field.display_name, [field.image_info.channels.map(channel => channel.channel_id).sort().join(), field.image_info.reading.sources.length]]));
    expect(Object.values(joined)).toHaveLength(4);
    expect(joined).toMatchObject({"BBBC007-a9": ["ch01,ch02", 2], "BBBC007-f9620": ["ch01,ch02", 2]});
    expect(Object.values(joined).filter(([ids]) => ids === "c01,c03,c04,c05")).toHaveLength(2);
    // Every colour holds the values of its own file.
    const values = JSON.parse(execFileSync(python!, ["-B", "-c", ["import json,os,sys,numpy as np", "from pathlib import Path", "from cytellect_api.db import Store,fields", "root=Path(os.environ['CYTELLECT_TEST_DATA_DIR'])",
      "store=Store(root,workspace_retention_mode=('manual' if (root/'.manual-workspace-retention').exists() else 'ttl'));wid=sys.argv[1]",
      "print(json.dumps([{c:int(np.load(store.safe_path('workspaces',wid,'fields',f['id'],f'channel-{c}.npy')).max()) for c in f['image_info']['channel_arrays']} for f in store.rows(fields,workspace_id=wid) if len(f['image_info']['channels'])==4]))"].join("\n"),
      workspaceId(page)], {encoding:"utf8", env:process.env, stdio:["ignore", "pipe", "pipe"]})) as Array<Record<string, number>>;
    expect(values.sort((one, other) => one.c01 - other.c01)).toEqual([{c01:100, c03:101, c04:102, c05:103}, {c01:200, c03:201, c04:202, c05:203}]);
  });

  test("where the names can be read in two ways, the pixels say whether it is one place, and how the image was read says so when one looks", async ({page}) => {
    const input = await files(), panel = page.getByRole("dialog", {name:"画像の読み方"}), open = page.getByRole("button", {name:/^読み方を/}), none = page.getByRole("button", {name:"核の画像はない", exact:true});
    await signIn(page);
    // DNA and actin of a9: two stains of one place.
    await page.getByTestId("file-input").setInputFiles([tiff("WT_c1.tif", input.colours[0].buffer), tiff("WT_c2.tif", input.colours[1].buffer)]);
    await expect(line(page)).toHaveText("画像を 1 枚追加", {timeout:120000});await expect(cards(page)).toHaveCount(1);
    // No name says which colour shows the nuclei: that is asked first.
    await none.click();await expect(open).toBeVisible({timeout:60000});await expect(page.getByText("画素を比べて")).toHaveCount(0);await open.click();
    await expect(panel).toContainText("同じ場所の別の色と判断した");await panel.getByRole("button", {name:"閉じる", exact:true}).click();
    // Two corners of f9620: two places, whatever the names could mean.
    const corner = (name:string, part:string) => tiff(name, written(["f9620-dna.tif"], `tifffile.imwrite(out,images[0][${part}].copy())`));
    await page.getByTestId("file-input").setInputFiles([corner("GFP_1.tif", ":200,:200"), corner("RFP_1.tif", "200:,200:")]);
    await expect(cards(page)).toHaveCount(3, {timeout:120000});await cards(page).filter({hasText:"RFP_1"}).click();
    // GFP and RFP are images of two kinds now: it is asked for each, first for the one that is selected.
    for (const name of ["RFP_1", "GFP_1"]) {await expect(page.getByRole("region", {name:"核の画像"}).getByText(name, {exact:true})).toBeVisible({timeout:60000});await none.click();}
    await expect(open).toBeVisible({timeout:60000});await open.click();await expect(panel).toContainText("別の場所の画像と判断した");
  });

  test("images added in a group's cell stay in that group with a broken file beside them, also after the page is read again", async ({page}) => {
    const input = await files();await signIn(page);
    await page.getByRole("navigation", {name:"作業の切替"}).getByRole("button", {name:"実験", exact:true}).click();
    await page.getByRole("button", {name:/^2 画面/}).click();
    await expect.poll(async () => (await design(page))?.groups.length ?? 0, {timeout:60000}).toBe(2);
    const own = (await design(page))!, control = own.groups.find(({id}) => id === own.control_group_id)!, treated = own.groups.find(({id}) => id !== own.control_group_id)!;
    const cell = (label:string) => page.getByRole("cell").filter({hasText:label}).first();
    const addTo = async (label:string, payloads:Payload[]) => {
      const chooser = page.waitForEvent("filechooser");
      await cell(label).getByRole("button", {name:"画像を追加", exact:true}).click();
      await (await chooser).setFiles(payloads);
    };
    await addTo(control.label, [input.a9, input.f9620, input.cut]);
    await expect(cell(control.label)).toContainText("2 視野", {timeout:120000});await expect(line(page)).toHaveText("画像を 2 枚追加", {timeout:60000});
    await addTo(treated.label, [input.whole]);
    await expect(cell(treated.label)).toContainText("1 視野", {timeout:120000});
    await expect.poll(() => placed(page), {timeout:60000}).toEqual({[control.label]:2, [treated.label]:1});
    await page.reload();
    await page.getByRole("navigation", {name:"作業の切替"}).getByRole("button", {name:"実験", exact:true}).click();
    await expect(cell(control.label)).toContainText("2 視野", {timeout:60000});await expect(cell(treated.label)).toContainText("1 視野");
    expect(await placed(page)).toEqual({[control.label]:2, [treated.label]:1});
  });

  test("how a Z stack was read stands below it, and one plane is used instead when the researcher wants it", async ({page}) => {
    const input = await files();await signIn(page);
    await page.getByTestId("file-input").setInputFiles(input.stack);
    await expect(line(page)).toHaveText("画像を 1 枚追加", {timeout:120000});
    await page.getByRole("region", {name:"核の画像"}).getByRole("button", {name:"核の画像はない", exact:true}).click();
    await expect(page.getByText("読み方：Z 3 枚：明るさは合計、輪郭は最大値")).toBeVisible();
    await page.getByRole("button", {name:"読み方を変える", exact:true}).click();
    await page.getByRole("dialog", {name:"画像の読み方"}).getByRole("button", {name:"真ん中の 2 枚目だけを使う", exact:true}).click();
    await expect(page.getByText("読み方：Z 3 枚のうち、2 枚目")).toBeVisible({timeout:120000});await expect(cards(page)).toHaveCount(1);
    const [field, ...more] = await read<Array<{axis_note:string|null}>>(page, "region-fields");
    expect(more).toEqual([]);expect(field.axis_note).toBe("Z の 2 枚目");
  });

  test("W6: a folder of a run with two groups places its images, with the group named as a control, and the researcher changes the control beside the image (#337)", async ({page}) => {
    const input = await files();
    // The registered public images in a run/group folder layout (BBBC007 a9 as control, f9620 as treated): names only
    // decide. The folder names are ASCII: Playwright cannot hand Chromium a folder whose path holds other characters
    // (the files then cannot be read); Japanese folder names are covered by the unit tests of the suggestions.
    // A plain temporary folder: a folder upload with brackets in its path (the test title) does not complete.
    const outer = await mkdtemp(path.join(tmpdir(), "cytellect-w6-")), root = path.join(outer, "Rep1");
    for (const [group, payload] of [["control", input.a9], ["treated", input.f9620]] as const) {
      await mkdir(path.join(root, group), {recursive: true});await writeFile(path.join(root, group, payload.name), payload.buffer);
    }
    try {
      await signIn(page);
      await page.getByTestId("folder-input").setInputFiles(root);
      await expect(line(page)).toHaveText("画像を 2 枚追加", {timeout:120000});
      // A new analysis is called like the folder.
      expect((await (await page.request.get(`${api}/v1/workspaces/${workspaceId(page)}`)).json()).title).toBe("Rep1");
      await expect.poll(async () => Object.keys((await design(page))?.fields ?? {}).length, {timeout:60000}).toBe(2);
      await expect(page.getByRole("checkbox", {name:/確認/})).toHaveCount(0);
      const own = (await design(page))!;
      expect(own.runs.map(({label}) => label)).toEqual(["Rep1"]);expect(await placed(page)).toEqual({control:1, treated:1});
      const controlLabel = async () => {const saved = (await design(page))!;return saved.groups.find(({id}) => id === saved.control_group_id)?.label;};
      // The name 「control」 means one; how the cells were prepared is never read from the folders (E-05).
      expect(await controlLabel()).toBe("control");expect(own.independence_confirmed).toBe(false);expect(own.run_preparation).toBeUndefined();
      // No recorded name says which image shows nuclei; once picked, the panes name the control and change it.
      await page.getByRole("region", {name:"核の画像"}).getByRole("button").first().click();
      await page.getByRole("button", {name:"対照にする", exact:true}).click({timeout:120000});
      // It is saved once the nuclei have been looked for.
      await expect.poll(controlLabel, {timeout:300000}).toBe("treated");
    } finally {await rm(outer, {recursive:true, force:true});}
  });
});
