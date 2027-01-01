import {describe, expect, it} from "vitest";
import {createPictures, lineOf, mixed, pictureStep, type Loaded} from "./pictures";

const loaded = (text: string): Loaded => ({blob: new Blob([text]), range: null, type: "uint8"});
const settle = () => new Promise(resolve => setTimeout(resolve));
/** A server whose answers are given one by one. */
function server() {
  const asked: Array<{path: string; signal: AbortSignal; answer: (text: string) => void; fail: () => void}> = [];
  return {asked, fetchPicture: (path: string, signal: AbortSignal) => new Promise<Loaded>((resolve, reject) => {
    asked.push({path, signal, answer: text => resolve(loaded(text)), fail: () => reject(new Error("lost"))});
  })};
}

describe("the pictures of many images", () => {
  it("says what a pixel of a smaller picture stands for", () => {
    expect([[2304, 2304, "small"], [1392, 1040, "small"], [256, 200, "small"], [1392, 1040, "reduced"], [4096, 4096, "full"]].map(([width, height, size]) => pictureStep(width as number, height as number, size as "small"))).toEqual([9, 6, 1, 2, 1]);
  });
  it("draws thinner lines around nuclei that are small on the picture", () => {
    const nucleus = (side: number) => ({points: [[0, 0], [side, 0], [side, side], [0, side]] as [number, number][]});
    expect([lineOf([nucleus(60)], .5), lineOf([nucleus(60)], .1), lineOf([nucleus(60)], .02), lineOf([], 1)].map(line => Math.round(line * 10) / 10)).toEqual([1.1, .5, .3, .3]);
    // One nucleus that is far larger than the others does not say how large they are.
    expect(lineOf([nucleus(1000), ...Array.from({length: 9}, () => nucleus(12))], .5)).toBe(.5);
  });
  it("loads a few at a time, first what came into view last, and each picture once", async () => {
    const {asked, fetchPicture} = server(), pictures = createPictures({fetchPicture, atOnce: 2});
    const shown = ["a", "b", "c", "d"].map(field => pictures.get(field, "c1", "small")), again = pictures.get("a", "c1", "small");
    expect(asked.map(({path}) => path)).toEqual(["/v1/region-fields/a/preview?channel_id=c1&gain=1&size=small", "/v1/region-fields/b/preview?channel_id=c1&gain=1&size=small"]);
    asked[0].answer("a");
    expect([await (await shown[0].loaded).blob.text(), await (await again.loaded).blob.text()]).toEqual(["a", "a"]);
    await settle();
    expect(asked[2].path).toContain("/d/");
    // The full size is the address that it always had.
    pictures.get("e", "a b", "full");
    asked[1].answer("b");await settle();
    expect(asked[3].path).toBe("/v1/region-fields/e/preview?channel_id=a%20b&gain=1");
  });
  it("does not load what nobody waits for any more", async () => {
    const {asked, fetchPicture} = server(), pictures = createPictures({fetchPicture, atOnce: 1});
    const [a, b, c] = ["a", "b", "c"].map(field => pictures.get(field, "c1", "small"));
    b.release();a.release();
    await expect(b.loaded).rejects.toThrow("not shown any more");
    expect(asked[0].signal.aborted).toBe(true);
    asked[0].fail();await settle();
    expect(asked.map(({path}) => path.split("/")[3])).toEqual(["a", "c"]);
    c.release();c.release();
    // Shown again it is loaded anew.
    pictures.get("a", "c1", "small");asked[1].fail();await settle();
    expect(asked[2].path).toContain("/a/");
  });
  it("loads a picture that was let go and is wanted again before the first try has ended", async () => {
    const asked: string[] = [], pictures = createPictures({atOnce: 1, fetchPicture: (path, signal) => {
      asked.push(path);
      return asked.length > 1 ? Promise.resolve(loaded("again")) : new Promise((_, reject) => signal.addEventListener("abort", () => reject(signal.reason)));
    }});
    pictures.get("a", "c1", "full").release();
    expect(await (await pictures.get("a", "c1", "full").loaded).blob.text()).toBe("again");
    expect(asked).toHaveLength(2);
  }, 2000);
  it("tries again after a failure and forgets the oldest that is not shown", async () => {
    const {asked, fetchPicture} = server(), pictures = createPictures({fetchPicture, atOnce: 9, kept: 2});
    const failed = pictures.get("a", "c1", "small");
    asked[0].fail();
    await expect(failed.loaded).rejects.toThrow("lost");
    for (const [index, field] of ["a", "b", "c"].entries()) {const own = pictures.get(field, "c1", "small");asked[index + 1].answer(field);await own.loaded;own.release();}
    pictures.get("c", "c1", "small");pictures.get("a", "c1", "small");
    expect(asked.map(({path}) => path.split("/")[3])).toEqual(["a", "a", "b", "c", "a"]);
  });
});

describe("the colours of an image", () => {
  const layer = (steps: number[], color: string, slope = 1, offset = 0) => ({steps: Uint8Array.from(steps), width: steps.length, height: 1, color, slope, offset});
  const colours = (...layers: ReturnType<typeof layer>[]) => {const bytes = [...mixed(layers)];return Array.from({length: bytes.length / 4}, (_, at) => bytes.slice(4 * at, 4 * at + 3));};
  it("add up as light does", () => {
    expect(colours(layer([0, 255, 128], "#ffffff"))).toEqual([[0, 0, 0], [255, 255, 255], [128, 128, 128]]);
    expect(colours(layer([255, 255, 0], "#0000ff"), layer([0, 255, 255], "#00ff00"))).toEqual([[0, 0, 255], [0, 255, 255], [0, 255, 0]]);
  });
  it("are put on the scale that all images share, and end at black and white", () => {
    expect(colours(layer([0, 51, 102, 255], "#ffffff", 2.5, -.25)).map(([red]) => red)).toEqual([0, 64, 191, 255]);
  });
});
