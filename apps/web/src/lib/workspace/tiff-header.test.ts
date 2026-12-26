import {deflateSync, inflateSync} from "node:zlib";
// @ts-expect-error The package brings no types.
import {JSDOM} from "jsdom";
import {afterEach, describe, expect, it, vi} from "vitest";
import {inspectInBrowser, rgbColours} from "./tiff-header";

/** The answers are compared with the API's in tests/test_browser_intake.py. Here: whatever stands in a header, the reader
 * ends, reads and unpacks no more than it needs, and leaves the page time. All files are synthetic. */
type Entry = [code: number, type: 2 | 3 | 4 | 9 | 16, ...values: number[]];
interface Page {entries: Entry[]; strip?: Uint8Array; next?: number}
const SIZE = {2: 1, 3: 2, 4: 4, 9: 4, 16: 8}, TOP = 2 ** 32 - 1;
const number = (value: number, bytes: number) => Array.from({length: bytes}, (_, index) => Math.floor(value / 256 ** index) & 255);

/** Pages one after another, each behind its strip. `next`: the page that follows it. */
function tiff(pages: Page[], big = false): Uint8Array<ArrayBuffer> {
  const word = big ? 8 : 4, parts = big ? [0x49, 0x49, 43, 0, 8, 0, 0, 0] : [0x49, 0x49, 42, 0];
  const links = [parts.length], places: number[] = [];
  parts.push(...number(0, word));
  for (const {entries, strip} of pages) {
    const at = parts.length, own: Entry[] = strip ? [[273, 4, at], [279, 4, strip.length]] : [];
    if (strip) parts.push(...strip);
    const all = [...entries, ...own].sort((a, b) => a[0] - b[0]);
    const fields = all.flatMap(([code, type, ...values]) => {
      const data = values.flatMap(value => number(value, SIZE[type])), inside = data.length <= word;
      const field = inside ? [...data, ...number(0, word - data.length)] : number(parts.length, word);
      if (!inside) parts.push(...data);
      return [...number(code, 2), ...number(type, 2), ...number(values.length, word), ...field];
    });
    places.push(parts.length);
    parts.push(...number(all.length, big ? 8 : 2), ...fields);
    links.push(parts.length);
    parts.push(...number(0, word));
  }
  const bytes = new Uint8Array(parts);
  bytes.set(number(places[0], word), links[0]);
  pages.forEach(({next}, index) => bytes.set(number(places[next ?? index + 1] ?? 0, word), links[index + 1]));
  return bytes;
}
function gray(width: number, height: number, strip = Uint8Array.from({length: width * height}, (_, index) => index), ...more: Entry[]): Page {
  return {entries: [[256, 4, width], [257, 4, height], [258, 3, 8], [277, 3, 1], [278, 4, height], ...more], strip};
}
/** The place of a tag's count and value in a file of one or more pages (classic TIFF). */
function* placesOf(bytes: Uint8Array<ArrayBuffer>, wanted: number): Generator<number> {
  const view = new DataView(bytes.buffer);
  for (let at = view.getUint32(4, true); at;) {
    const count = view.getUint16(at, true);
    for (let index = 0; index < count; index++) if (view.getUint16(at + 2 + index * 12, true) === wanted) yield at + 6 + index * 12;
    at = view.getUint32(at + 2 + count * 12, true);
  }
}
/** A file with more bytes behind it, which every tag `code` then names as its values. */
function named(bytes: Uint8Array<ArrayBuffer>, code: number, count: number, data: Uint8Array): Uint8Array<ArrayBuffer> {
  const all = new Uint8Array(bytes.length + data.length), view = new DataView(all.buffer);
  all.set(bytes);all.set(data, bytes.length);
  for (const at of placesOf(all, code)) {view.setUint32(at, count, true);view.setUint32(at + 4, bytes.length, true);}
  return all;
}

/** A file that counts what is read of it. */
class Counted extends Blob {
  asked = 0;
  reads = 0;
  slice(start = 0, end = this.size, type?: string) {
    this.reads++;this.asked += Math.max(0, Math.min(end, this.size) - start);
    return super.slice(start, end, type);
  }
}
const REFUSED = {role: "unreadable", code: "unsupported_or_invalid_region_image", shape: null, channel_names: null, thumbnail_png: null};
/** Left to registration. */
const LEFT = {role: "image", code: null, shape: null, channel_names: null, thumbnail_png: null};

describe("the judgement of a chosen TIFF in the browser", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("shows a small picture from the darkest to the brightest pixel", async () => {
    const found = await inspectInBrowser(new Blob([tiff([gray(3, 2, Uint8Array.from([10, 20, 30, 40, 50, 60]))])]), "native");
    expect(found).toMatchObject({role: "image", code: null, shape: [2, 3], channel_names: null});
    const png = Buffer.from(found.thumbnail_png!, "base64"), data = png.indexOf("IDAT") + 4;
    expect([png.readUInt32BE(16), png.readUInt32BE(20), png[24], png[25]]).toEqual([3, 2, 8, 0]);
    const lines = inflateSync(png.subarray(data, data + png.readUInt32BE(data - 8)));
    expect([...lines]).toEqual([0, 0, 51, 102, 0, 153, 204, 255]);
  });

  it.each([false, true])("answers for a file cut at any place (BigTIFF %s)", async big => {
    const whole = tiff([gray(6, 5)], big);
    // Behind the tags stands only the link to a next page. Cut there, the end of the tags is taken for the link.
    for (let length = 0; length < whole.length - (big ? 8 : 4); length++) {
      const found = await inspectInBrowser(new Blob([whole.subarray(0, length)]), "native");
      expect(found, `${length} of ${whole.length} bytes`).toEqual(REFUSED);
    }
    expect(await inspectInBrowser(new Blob([whole]), "native")).toMatchObject({role: "image", shape: [5, 6]});
  });

  it("tells an RGB image that shows one channel in its display colour from one that shows several", async () => {
    // 40 × 25 pixels, each of the colour named for it.
    const image = (colourOf: (index: number) => readonly number[], ...more: Entry[]) => {
      const strip = Uint8Array.from(Array.from({length: 1000}, (_, index) => colourOf(index)).flat()), packed = more.some(([code, , value]) => code === 259 && value === 8) ? new Uint8Array(deflateSync(strip)) : strip;
      return new Blob([tiff([{entries: [[256, 4, 40], [257, 4, 25], [258, 3, 8, 8, 8], [262, 3, 2], [277, 3, 3], [278, 4, 25], [284, 3, 1], ...more], strip: packed}])]);
    };
    const level = (index: number) => index % 200;
    // Blue, magenta or grey, from dark to bright; also packed, and with a white scale bar and a red mark drawn on it.
    expect(await rgbColours(image(index => [0, 0, level(index)]))).toBe(1);
    expect(await rgbColours(image(index => [level(index), 0, level(index)], [259, 3, 8]))).toBe(1);
    expect(await rgbColours(image(index => [level(index), level(index), level(index)]))).toBe(1);
    expect(await rgbColours(image(index => index < 60 ? [255, 255, 255] : index < 70 ? [200, 0, 0] : [0, 0, level(index)]))).toBe(1);
    // Two channels laid over each other.
    expect(await rgbColours(image(index => index % 2 ? [level(index), 0, 0] : [0, 0, level(index)]))).toBe(3);
    // Pixels that this reader does not open, and a file that is broken: not known.
    expect(await rgbColours(image(index => [0, 0, level(index)], [259, 3, 7]))).toBeNull();
    expect(await rgbColours(new Blob([Uint8Array.of(1, 2, 3)]))).toBeNull();
    expect(await rgbColours(new Blob([tiff([gray(4, 4)])]))).toBeNull();
  });
  it("ends at pages that lead back to an earlier one, and leaves them to registration", async () => {
    const small = () => gray(4, 4), other = () => gray(6, 5);
    const judged = async (pages: Page[]) => {
      const file = new Counted([tiff(pages)]), found = await inspectInBrowser(file, "native");
      expect(file.reads).toBeLessThan(1000);
      return found;
    };
    expect(await judged([{...small(), next: 0}])).toEqual(LEFT);
    expect(await judged([small(), {...other(), next: 0}])).toEqual(LEFT);
    expect(await judged([small(), {...other(), next: 1}])).toEqual(LEFT);
    expect(await judged([...Array.from({length: 149}, small), {...small(), next: 0}])).toEqual(LEFT);
  });

  it("reads a long description in no more time than its length asks for", async () => {
    // A number that ends in a letter only after a million digits.
    const text = `ImageJ=1.54f\nimages=${"9".repeat(1 << 20)}x`, page = gray(4, 4, undefined, [270, 2, 0, 0, 0, 0, 0]);
    const bytes = named(tiff([page]), 270, text.length, new TextEncoder().encode(text)), start = performance.now();
    expect(await inspectInBrowser(new Blob([bytes]), "native")).toEqual(REFUSED);
    expect(performance.now() - start).toBeLessThan(2000);
  });

  it("reads no more than there is, whatever numbers the header holds", async () => {
    const base = gray(6, 5).entries, without = (...codes: number[]) => base.filter(([code]) => !codes.includes(code));
    const strip = new Uint8Array(9), size: Entry[] = [[256, 4, 4096], [257, 4, 4096]];
    const files: Record<string, Uint8Array<ArrayBuffer>> = {
      "a huge image": tiff([{entries: [[256, 4, TOP], [257, 4, TOP], [258, 3, 8], [278, 4, 1]], strip}]),
      "huge tiles": tiff([{entries: [...base, [322, 4, TOP], [323, 4, TOP]], strip}]),
      "tiles of one pixel": tiff([{entries: [...without(256, 257), ...size, [322, 4, 1], [323, 4, 1]], strip}]),
      "a huge strip": tiff([{entries: [...base, [273, 4, 8], [279, 4, TOP]]}]),
      "a huge strip of a BigTIFF": tiff([{entries: [...base, [259, 3, 5], [273, 16, 16], [279, 16, 2 ** 52]]}], true),
      "many samples": tiff([{entries: [...without(277), [277, 3, 65535]], strip}]),
      "a far strip": tiff([{entries: [...base, [259, 3, 8], [273, 16, 2 ** 52], [279, 16, 9]]}], true),
    };
    // More tags, or more values of each tag, than the file has room for.
    for (const count of [4096, 65535]) {
      const bytes = tiff([gray(6, 5)]), view = new DataView(bytes.buffer);
      view.setUint16(view.getUint32(4, true), count, true);
      files[`${count} tags`] = bytes;
    }
    const many = files["many values"] = tiff([gray(6, 5)]);
    for (const [code] of [...base, [273], [279]]) for (const at of placesOf(many, code)) new DataView(many.buffer).setUint32(at, TOP, true);
    const answers: Record<string, string> = {};
    for (const [name, bytes] of Object.entries(files)) {
      const file = new Counted([bytes]), found = await inspectInBrowser(file, "native");
      answers[name] = found.role === "image" ? found.shape ? "image" : "left to registration" : found.code!;
      expect(file.asked, name).toBeLessThan(bytes.length * 60);
    }
    expect(answers).toEqual({
      "a huge image": REFUSED.code, "huge tiles": "left to registration", "tiles of one pixel": "left to registration",
      "a huge strip": "image", "a huge strip of a BigTIFF": "left to registration", "many samples": "region_image_not_grayscale", "a far strip": REFUSED.code,
      "4096 tags": REFUSED.code, "65535 tags": REFUSED.code, "many values": "region_image_bit_depth_unsupported",
    });
  });

  it("leaves a file to registration when many pages name one long list", async () => {
    // 40 pages with a million smaller copies each; and a page whose copies do the same with a number of samples below 0.
    const pages = Array.from({length: 40}, () => gray(4, 4, undefined, [330, 4, 0]));
    const direct = named(tiff(pages), 330, 1 << 20, new Uint8Array(4 << 20));
    const copy = tiff([{entries: [[256, 4, 4], [257, 4, 4], [258, 3, 8, 8], [277, 9, -(2 ** 31)], [330, 4, 0]]}]);
    const inside = named(copy, 330, 1 << 20, new Uint8Array(4 << 20)), [at] = placesOf(inside, 330);
    // The first page is written behind it: its 40 copies are all that directory.
    const directory = new DataView(inside.buffer).getUint32(4, true), first = tiff([gray(4, 4, undefined, [330, 4, ...Array(40).fill(0)])]);
    expect(at).toBeGreaterThan(directory);
    const nested = new Uint8Array(inside.length + first.length), view = new DataView(nested.buffer);
    nested.set(inside);nested.set(first, inside.length);
    const start = new DataView(first.buffer).getUint32(4, true) + inside.length;
    view.setUint32(4, start, true);
    for (let index = 0, count = view.getUint16(start, true); index < count; index++) {
      const field = start + 2 + index * 12 + 8, code = view.getUint16(field - 8, true);
      if (code === 273) view.setUint32(field, view.getUint32(field, true) + inside.length, true);
      if (code !== 330) continue;
      const list = view.getUint32(field, true) + inside.length;
      view.setUint32(field, list, true);
      for (let entry = 0; entry < 40; entry++) view.setUint32(list + entry * 4, directory, true);
    }
    for (const bytes of [direct, nested]) {
      const file = new Counted([bytes]);
      expect(await inspectInBrowser(file, "native")).toEqual(LEFT);
      expect(file.asked).toBeLessThan(32 << 20);
    }
  });

  it("unpacks no more of a strip than the image needs, and hands it over in small pieces", async () => {
    // Node.js unpacks a piece bit by bit. Chromium unpacks all of it first, up to a thousand times its size.
    const packed = new Uint8Array(deflateSync(new Uint8Array(64 << 20))), Unpack = DecompressionStream;
    let unpacked = 0, largest = 0;
    vi.stubGlobal("DecompressionStream", class {
      constructor(format: CompressionFormat) {
        const real = new Unpack(format), counter = new TransformStream<Uint8Array, Uint8Array>({
          transform(chunk, next) {unpacked += chunk.length;next.enqueue(chunk);},
        });
        const pieces = new TransformStream<Uint8Array<ArrayBuffer>, Uint8Array<ArrayBuffer>>({
          transform(chunk, next) {largest = Math.max(largest, chunk.length);next.enqueue(chunk);},
        });
        real.readable.pipeTo(counter.writable).catch(() => undefined);
        pieces.readable.pipeTo(real.writable).catch(() => undefined);
        return {writable: pieces.writable, readable: counter.readable};
      }
    });
    const found = await inspectInBrowser(new Blob([tiff([gray(64, 64, packed, [259, 3, 8])])]), "native");
    expect(found).toMatchObject({role: "image", shape: [64, 64], thumbnail_png: expect.any(String)});
    expect(unpacked).toBeGreaterThan(0);
    expect(unpacked).toBeLessThan(8 << 20);
    expect(largest).toBeLessThanOrEqual(4096);
  });

  it("leaves the page time while it opens a large strip", {timeout: 60_000}, async () => {
    // LZW without any compression: 9 bits per byte, and the table emptied before it grows to 10.
    const width = 4096, height = 2048, strip = new Uint8Array(Math.ceil(width * height * 1.01 * 9 / 8));
    let bit = 0;
    const put = (code: number) => {
      const at = bit >> 3, value = code << 7 - (bit & 7);
      strip[at] |= value >> 8;strip[at + 1] |= value & 255;bit += 9;
    };
    for (let index = 0; index < width * height; index++) {if (index % 250 === 0) put(256);put(index % 251);}
    const page = gray(width, height, undefined, [259, 3, 5], [273, 4, 0], [279, 4, strip.length]);
    const bytes = named(tiff([{entries: page.entries}]), 273, 1, strip);
    let turns = 0;
    const timer = setInterval(() => {turns++;}, 1), found = await inspectInBrowser(new Blob([bytes]), "native");
    clearInterval(timer);
    expect(found).toMatchObject({role: "image", shape: [height, width], thumbnail_png: expect.any(String)});
    expect(turns).toBeGreaterThan(1);
  });

  it("refuses nothing because the browser's own parser is stricter than Python's", async () => {
    // Chromium and Safari refuse a namespace that is not an address. Python's parser takes it, and jsdom's too.
    const {DOMParser} = new JSDOM("").window;
    vi.stubGlobal("DOMParser", class {
      parseFromString(text: string, type: DOMParserSupportedType) {
        return new DOMParser().parseFromString(/xmlns="[^"]* /.test(text) ? "<parsererror/>" : text, type);
      }
    });
    const judged = (namespace: string, declaration = "", more = "") => {
      const text = `${declaration}<OME xmlns="${namespace}"><Image><Pixels DimensionOrder="XYCZT" Type="uint8" SizeX="3" SizeY="2" SizeC="1" SizeZ="1" SizeT="1">
        <Channel Name="DAPI"/><TiffData/></Pixels></Image>${more}</OME>`;
      return inspectInBrowser(new Blob([tiff([gray(3, 2, undefined, [270, 2, ...Buffer.from(text)])])]), "ome");
    };
    const schema = "http://www.openmicroscopy.org/Schemas/OME/2016-06", image = {role: "image", shape: [2, 3], channel_names: ["DAPI"]};
    expect(await judged(schema)).toMatchObject(image);
    expect(await judged(schema, "<?xml version='1.0' encoding='UTF-8'?>")).toMatchObject(image);
    expect(await judged("my schema")).toEqual(LEFT);
    expect(await judged(schema, "", "<a>")).toEqual(LEFT);
    // Whether Python's parser takes another version changes with its own version.
    expect(await judged(schema, '<?xml version="1.1"?>')).toEqual(LEFT);
  });
});
