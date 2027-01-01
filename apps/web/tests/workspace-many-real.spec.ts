import {expect, test, type Page} from "@playwright/test";
import {execFileSync} from "node:child_process";

/** More images than a workspace could once hold (requirement I07), with the real service: all of them come, and they are there when the
 * workspace is opened again. Each image is a plain area with a number of its own; no nuclei are looked for. */
const python = process.env.CYTELLECT_TEST_PYTHON, api = process.env.CYTELLECT_TEST_API_ORIGIN, origin = process.env.CYTELLECT_WEB_URL, data = process.env.CYTELLECT_TEST_DATA_DIR;
const cards = (page: Page) => page.getByRole("complementary", {name: "視野一覧"}).locator("[class*=fieldCard]");
const images = (count: number) => (JSON.parse(execFileSync(python!, ["-B", "-c", ["import base64,io,json,sys,numpy as np,tifffile", "def one(n):", " out=io.BytesIO();tifffile.imwrite(out,np.full((64,64),n+1,np.uint16));return base64.b64encode(out.getvalue()).decode()",
  "print(json.dumps([one(n) for n in range(int(sys.argv[1]))]))"].join("\n"), String(count)], {encoding: "utf8", env: process.env, maxBuffer: 1024 ** 3})) as string[]).map((content, at) => ({name: `place ${String(at + 1).padStart(3, "0")}.tif`, mimeType: "image/tiff", buffer: Buffer.from(content, "base64")}));

for (const count of [101, 300]) test(`${count} images come and are there when the workspace is opened again`, async ({page}) => {
  test.skip(!python || !api || !origin || !data, "Requires an isolated API");
  test.setTimeout(1_200_000);
  const errors: string[] = [], refused: string[] = [], seconds: Record<string, number> = {};
  page.on("pageerror", error => errors.push(error.message));page.on("response", response => {if (response.status() >= 400) refused.push(`${response.status()} ${new URL(response.url()).pathname}`);});
  const token = execFileSync(python!, ["-B", "-c", "import os;from pathlib import Path;from cytellect_api.db import Store;print(Store(Path(os.environ['CYTELLECT_TEST_DATA_DIR']),workspace_retention_mode='ttl').invite(3600))"], {encoding: "utf8", env: process.env}).trim();
  expect((await page.request.post(`${api}/v1/invitations/redeem`, {headers: {Origin: origin!, "X-Cytellect-Request": "1"}, data: {token}})).ok()).toBeTruthy();
  await page.goto("/workspace");await page.getByRole("button", {name: /新しいワークスペース/}).first().click();await expect(page.getByTestId("file-input")).toBeEnabled();
  let began = Date.now();const lap = (name: string) => {seconds[name] = Math.round((Date.now() - began) / 100) / 10;began = Date.now();};
  await page.getByTestId("file-input").setInputFiles(images(count));
  await expect(cards(page).first()).toBeVisible({timeout: 300_000});lap("the first image");
  await expect(page.locator("footer").getByRole("status").filter({hasText: /画像|ファイル/})).toHaveText(`画像を ${count} 枚追加`, {timeout: 900_000});lap("all images");
  await expect(cards(page)).toHaveCount(count);
  await page.getByRole("region", {name: "核の画像"}).getByRole("button", {name: "核の画像はない", exact: true}).click();
  await expect(page.getByRole("region", {name: "核の画像"})).toHaveCount(0, {timeout: 60_000});
  began = Date.now();await page.reload();await expect(cards(page)).toHaveCount(count, {timeout: 120_000});lap("opened again");
  // The last one can be opened, and looks like the first.
  await cards(page).last().click();await expect(page.getByRole("group", {name: new RegExp(`^place ${count}`)})).toBeVisible({timeout: 60_000});lap("the last image");
  await expect(page.getByRole("main").getByRole("alert").filter({hasText: /\S/})).toHaveCount(0);
  console.log(count, JSON.stringify(seconds));expect(refused).toEqual([]);expect(errors).toEqual([]);
});
