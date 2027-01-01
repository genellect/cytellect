import {createHash} from "node:crypto";
import {readFileSync, statSync} from "node:fs";
import {fileURLToPath} from "node:url";
import {afterEach, describe, expect, it, vi} from "vitest";
import {newTitle} from "./analyses";
import {DAMAGED, NOT_FETCHED, sampleFiles, sampleOf, SAMPLES, unzipped} from "./sample-images";
import {suggestAssignments} from "./workspace/assignment-suggestions";
import {intakePath} from "./workspace/dropped-files";

const folder = fileURLToPath(new URL("../../public/samples/try/", import.meta.url));
const stored = (id: string) => Uint8Array.from(readFileSync(`${folder}${id}.zip`));
const answers = (body: BodyInit | null, status = 200) => vi.stubGlobal("fetch", vi.fn(async () => new Response(body, {status})));
afterEach(() => vi.unstubAllGlobals());

describe("見本の画像", () => {
  it.each(SAMPLES.map(set => [set.id, set] as const))("%s comes as a chosen folder, with its groups in the names", async (id, set) => {
    answers(stored(id));
    const files = await sampleFiles(set);
    expect(files).toHaveLength(6);
    expect(newTitle(files)).toBe(set.folder);
    expect(sampleOf(files.map(intakePath))).toBe(set);
    expect(files.every(file => /^[^/]+_(?:Rep)?[123]\.ome\.tif$/.test(file.name) && intakePath(file).startsWith(`${set.folder}/`) && intakePath(file).endsWith(`/${file.name}`))).toBe(true);
    // A TIFF as it was made: nothing is cut off.
    for (const file of files) expect([...new Uint8Array(await file.slice(0, 4).arrayBuffer())]).toEqual([0x49, 0x49, 42, 0]);
  });

  it("calls something a run only where the source calls it a replicate or a plate: three wells of one plate are one", async () => {
    const runs: Record<string, string[]> = {};
    for (const set of SAMPLES) {
      answers(stored(set.id));
      const given = suggestAssignments(null, (await sampleFiles(set)).map(file => ({id: file.name, label: file.name, paths: [intakePath(file)]})));
      expect(given).toHaveLength(6); expect(new Set(given.map(({groupLabel}) => groupLabel)).size).toBe(2);
      runs[set.id] = [...new Set(given.map(({runLabel}) => runLabel))].sort();
    }
    expect(runs).toEqual({nucleoli: ["Rep1", "Rep2", "Rep3"], fkhr: ["Plate1"], edu: ["Rep1", "Rep2", "Rep3"]});
  });

  it("says the same as the record of how they were made, and fits the place that serves it", () => {
    const {sets} = JSON.parse(readFileSync(`${folder}sets.json`, "utf8")) as {sets: Array<Record<"id" | "folder" | "page" | "licence" | "zip", string>>};
    expect(sets.map(({id, folder, page, licence}) => ({id, folder, page, licence}))).toEqual(SAMPLES.map(({id, folder, page, licence}) => ({id, folder, page, licence})));
    for (const set of SAMPLES) {
      expect(createHash("sha256").update(stored(set.id)).digest("hex")).toBe(set.sha256);
      // Cloudflare serves no file of more than 25 MiB: https://developers.cloudflare.com/workers/platform/limits/#static-assets
      expect(statSync(`${folder}${set.id}.zip`).size).toBeLessThan(25 * 1024 * 1024);
    }
  });

  it("says what to do when a ZIP is missing, does not come or is damaged", async () => {
    answers(null, 404);
    await expect(sampleFiles(SAMPLES[0])).rejects.toThrow(NOT_FETCHED);
    vi.stubGlobal("fetch", vi.fn(async () => {throw new TypeError("offline");}));
    await expect(sampleFiles(SAMPLES[0])).rejects.toThrow(NOT_FETCHED);
    const whole = stored(SAMPLES[0].id);
    answers(whole.slice(0, whole.length >> 1));
    await expect(sampleFiles(SAMPLES[0])).rejects.toThrow(DAMAGED);
    const changed = whole.slice(); changed[whole.length >> 1] ^= 1;
    answers(changed);
    await expect(sampleFiles(SAMPLES[0])).rejects.toThrow(DAMAGED);
    expect(() => unzipped(new ArrayBuffer(4))).toThrow(DAMAGED);
  });

  it("knows no set of a researcher's own images", () => {
    expect(sampleOf(["見本：核小体/A_Rep1.tif", "EdU/A01.tif"])).toBeUndefined();
  });
});
