import {expect, test, type Page} from "@playwright/test";
import {execFileSync} from "node:child_process";
import {mkdir, mkdtemp, rm, writeFile} from "node:fs/promises";
import {tmpdir} from "node:os";
import path from "node:path";
import {a9, composite} from "./composite";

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
/** Bytes that a line of Python writes; `sys.argv[1]` is the public DNA image of a9. */
const written = (...lines:string[]) => execFileSync(python!, ["-B", "-c", ["import io,sys,numpy as np,tifffile", "image=tifffile.imread(sys.argv[1]);out=io.BytesIO()", ...lines, "sys.stdout.buffer.write(out.getvalue())"].join("\n"), path.join(inputs!, "a9-dna.tif")],
  {env:process.env, stdio:["ignore", "pipe", "pipe"], maxBuffer:1024 ** 3});
async function files() {
  const field = (await a9(python!, inputs!)).file.buffer, other = composite(python!, ["f9620-actin.tif", "f9620-dna.tif"].map(name => path.join(inputs!, name)));
  return {a9: tiff("BBBC007-a9.tif", field), f9620: tiff("BBBC007-f9620.tif", other), copy: tiff("BBBC007-a9 のコピー.tif", field), cut: tiff("BBBC007-e3.tif", other.subarray(0, 32)), whole: tiff("BBBC007-e3.tif", written("tifffile.imwrite(out,image[:200])")),
    // Nine plain squares with the numbers 1 to 9.
    regions: tiff("a9 の輪郭.tif", written("numbers=np.zeros(image.shape[:2],np.int32)", "for n in range(9): numbers[20+40*(n//3):40+40*(n//3),20+40*(n%3):40+40*(n%3)]=n+1", "tifffile.imwrite(out,numbers)")),
    // Three planes along Z, each the public image.
    stack: tiff("a9 の Z.tif", written("tifffile.imwrite(out,np.stack([image]*3),imagej=True,metadata={'axes':'ZYX'})")),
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
    await expect(list(page)).not.toContainText("読み方.txt");
    // A whole file of the same name takes its place in the list, and the image comes.
    await page.getByTestId("file-input").setInputFiles(input.whole);
    await expect(cards(page)).toHaveCount(3, {timeout:120000});
    await expect(page.getByRole("button", {name:"取込 2件", exact:true})).toBeVisible();await expect(row(page, "BBBC007-e3.tif")).toHaveCount(0);
    // The values are those of the files, and the same is there when the page is read again.
    const fields = await read<Array<{display_name:string;image_info:{shape:number[];channels:Array<{channel_id:string}>}}>>(page, "region-fields");
    expect(fields.map(field => [field.display_name, field.image_info.channels.length]).sort()).toEqual([["BBBC007-a9", 2], ["BBBC007-e3", 1], ["BBBC007-f9620", 2]]);
    await page.reload();await expect(cards(page)).toHaveCount(3, {timeout:60000});
    await page.getByRole("button", {name:"取込 2件", exact:true}).click();await expect(row(page, "BBBC007-a9 のコピー.tif")).toBeVisible();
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
