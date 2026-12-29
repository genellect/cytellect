import {readFileSync} from "node:fs";
import path from "node:path";
import {describe, expect, it} from "vitest";
import {errorCodeMessage} from "../api";
import {EARLIER_CODES, REFUSALS, refusalMessage, refusalReason} from "./intake-reasons";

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

/** Every code with which an image is refused: what the readers name, and what the routes that take one TIFF answer (413, 422,
 * and the conflict of an image sent again). */
function codes(): string[] {
  const routes = [...["upload_region_field", "upload_ome"].map(name => between(api("regions"), `def ${name}(`, "return receive_field(")),
    between(api("intake"), "async def inspect_intake(", "finally:"), api("registration")];
  return [...new Set([
    ...all(between(api("region_inputs"), "GENERIC_IMAGE_CODE =", "class RegionReadError"), /(?::|=) "([a-z_0-9]+)"/g),
    ...routes.flatMap(route => all(route, /HTTPException\(4(?:13|22), "([a-z_0-9]+)"\)/g)), ...all(api("capacity"), /_refused\("([a-z_0-9]+)"\)/g), "region_upload_id_conflict"])]
    // A full disk ends the addition: it is said once, and is no reason of an image.
    .filter(code => code !== "disk_full");
}

describe("why an image did not become a field, and what to do next", () => {
  it("has a reason and a next step for every code, and no code that neither the API gives nor an earlier version saved", () => {
    const given = codes();
    expect(given.length).toBeGreaterThan(18);
    expect(Object.keys(REFUSALS).sort()).toEqual([...given, ...EARLIER_CODES].sort());
    for (const [code, {reason, next, limit}] of Object.entries(REFUSALS)) {
      expect(reason, code).toMatch(/^[^。]{3,30}$/);
      if (EARLIER_CODES.includes(code)) expect(next, code).toBeUndefined();
      else expect(next, code).toMatch(/^[^。]{5,40}。$/);
      // The service sets the limits of a workspace: the page does not know their values.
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
  it("shows a code it does not know, and a row that was never answered", () => {
    expect(refusalReason("a_new_code")).toBe("登録不可 · a_new_code");
    expect(refusalMessage("a_new_code")).toBeUndefined();
    expect(refusalReason(null)).toBe("登録未完了");
  });
});
