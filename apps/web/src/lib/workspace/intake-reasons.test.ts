import {readFileSync} from "node:fs";
import path from "node:path";
import {describe, expect, it} from "vitest";
import {errorCodeMessage} from "../api";
import {EARLIER_CODES, REFUSALS, refusalMessage, refusalReason, refusedGroups, SELECTABLE} from "./intake-reasons";

const root = path.resolve(__dirname, "../../../../..");
const source = (name: string) => readFileSync(path.join(root, name), "utf8");
const api = (name: string) => source(`services/api/src/cytellect_api/${name}.py`);
/** The part of a file from one text to the next one after it. */
const between = (text: string, from: string, to: string) => {
  const start = text.indexOf(from), end = text.indexOf(to, start + from.length);
  expect(start, from).toBeGreaterThan(-1);expect(end, to).toBeGreaterThan(start);
  return text.slice(start, end);
};
const all = (text: string, pattern: RegExp) => [...text.matchAll(pattern)].map(([, code]) => code);

/** Every code with which an image is refused: what the readers name, what the routes that take images answer (413, 422,
 * and the conflict of an image sent again), and what the page itself decides. */
function codes(): string[] {
  const inputs = api("region_inputs"), runtime = source("apps/web/src/lib/workspace/use-workspace-runtime.ts");
  const routes = [["regions", "upload_region_field"], ["region_ome", "upload_ome"], ["intake", "inspect_intake"]].map(([file, name]) => between(api(file), `async def ${name}(`, "finally:"));
  return [...new Set([
    ...all(between(inputs, "GENERIC_IMAGE_CODE =", "class RegionReadError"), /(?::|=) "([a-z_0-9]+)"/g),
    ...routes.flatMap(route => all(route, /HTTPException\(4(?:13|22), "([a-z_0-9]+)"\)/g)), "region_upload_id_conflict",
    ...all(api("capacity"), /_refused\("([a-z_]+)"\)/g),
    ...all(runtime, /code:"([a-z_0-9]+)"/g).filter(code => code !== "file_unreadable"), "file_unreadable",
    ...all(between(runtime, "const refusal=paths.some(", ":null;"), /"([a-z]+(?:_[a-z]+)+)"/g)])]
    // A full disk ends the addition: it is said once, and is no reason of an image.
    .filter(code => code !== "disk_full");
}

describe("why an image cannot be used, and what to do next", () => {
  it("has a reason and a next step for every code, and no code that nothing gives", () => {
    const given = codes();
    expect(given.length).toBeGreaterThan(20);
    expect(Object.keys(REFUSALS).sort()).toEqual([...given, ...EARLIER_CODES].sort());
    for (const [code, {reason, next, limit}] of Object.entries(REFUSALS)) {
      expect(reason, code).toMatch(/^[^。]{3,30}$/);
      expect(next, code).toMatch(/^[^。]{5,40}。$/);
      // The operator sets the limit of a workspace: the page does not know its value.
      if (/limit/.test(code)) expect(limit ?? "", code).toMatch(code === "workspace_limit" ? /^$/ : /^上限：/);
      // Tables and analyses, and the older form for one field, answer these two codes as well.
      const shared = ["workspace_limit", "invalid_region_field_specification"].includes(code);
      expect(errorCodeMessage(code) === refusalMessage(code), code).toBe(!shared);
      if (shared) expect(errorCodeMessage(code), code).not.toMatch(/画像/);
    }
  });
  it("names the limits that are in force", () => {
    const side = Number(/^MAX_SIDE = (\d+)$/m.exec(source("packages/analysis/src/cytellect_analysis/images.py"))![1]);
    expect(REFUSALS.region_image_side_limit.limit).toBe(`上限：${side.toLocaleString("ja-JP")} × ${side.toLocaleString("ja-JP")} 画素`);
    expect(api("intake")).toContain("FILE_LIMIT = 256 * 1024**2");
    expect(REFUSALS.field_upload_limit.limit).toBe("上限：1 視野 256 MiB");
  });
  it("says once that the disk is full, for an addition and for an analysis", () => {
    expect(REFUSALS.disk_full).toBeUndefined();
    expect(errorCodeMessage("disk_full")).toMatch(/^ディスクの空きが足りません。.{5,40}。$/);
  });
  it("tells the files of one reason together, each with its own numbers", () => {
    const stacks = Array.from({length: 12}, (_, index) => ({id: `z${index}`, name: `z${index}.tif`, code: "region_image_not_2d", found: {z: index + 2, t: 1}}));
    const groups = refusedGroups([...stacks, {id: "big", name: "big.tif", code: "region_image_side_limit", found: {width: 7200, height: 5400}},
      {id: "film", name: "film.tif", code: "region_image_not_2d", found: {z: 3, t: 20}}, {id: "ome", name: "a.ome.tif", code: "unsupported_or_invalid_region_ome", found: null},
      {id: "tif", name: "b.tif", code: "unsupported_or_invalid_region_image"}]);
    expect(groups.map(group => [group.reason, group.files.length, group.save])).toEqual([["Z スタック・タイムラプス", 13, true], ["大きさの上限を超える画像", 1, true], ["読めない TIFF", 2, true]]);
    expect(groups[0].files.map(file => file.value).slice(-2)).toEqual(["Z：13", "Z：3 · 時刻：20"]);
    expect(groups[1]).toMatchObject({limit: "上限：4,096 × 4,096 画素", files: [{value: "7,200 × 5,400 画素"}]});
  });
  it("says of a file that is not a TIFF what it is, by its name", () => {
    const files = ["実験/a.ND2", "b.czi", "section.svs", "c.jpeg", "読み方.txt", "名前だけ"].map(name => ({id: name, name}));
    expect(refusedGroups(files).map(group => [group.reason, group.files.map(({file}) => file.name), group.save])).toEqual([
      ["顕微鏡の会社の形式", ["実験/a.ND2", "b.czi", "section.svs"], true], ["PNG・JPEG などの画像", ["c.jpeg"], true], ["画像ではないファイル", ["読み方.txt", "名前だけ"], false]]);
    expect(refusedGroups([{id: "a", name: "a.mrxs"}])[0]).toMatchObject({reason: "撮影したソフトだけが開ける形式", next: "そのソフトで TIFF に保存してください。", save: true});
    // The picker shows them too: a file that cannot be chosen is not explained.
    expect(SELECTABLE.split(",")).toEqual(expect.arrayContaining([".tif", ".tiff", ".nd2", ".czi", ".lif", ".oir", ".png"]));
  });
  it("shows a code it does not know, and a row that was never answered", () => {
    expect(refusalReason("a_new_code")).toBe("登録不可 · a_new_code");
    expect(refusalMessage("a_new_code")).toBeUndefined();
    expect(refusalReason(null)).toBe("登録未完了");
    expect(refusedGroups([{id: "a", name: "a.tif", code: null}])[0].next).toBe("もう一度選んで、追加してください。");
  });
});
