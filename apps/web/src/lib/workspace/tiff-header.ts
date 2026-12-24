/**
 * What registration would make of one chosen TIFF, worked out in the browser: nothing is sent before 「追加」. Only the
 * Web service uses it; the PC edition asks `POST /v1/intake/inspect`.
 *
 * The API decides when an image is registered. This judgement is a guide, but a file it refuses cannot be added, so it
 * has to be the API's own: it follows `inspect_region_file` (services/api/src/cytellect_api/intake.py), `read_tiff`
 * (packages/analysis/src/cytellect_analysis/images.py) and what they use of the tifffile library, in the same order and
 * with the library's own surprises. tests/test_browser_intake.py compares the two answers file by file.
 *
 * Two things are left to registration. What is broken behind a sound header, such as compressed pixels or a maker's own
 * records, shows there, not here. And a file whose answer needs more than this reader knows (a maker's own format, an
 * odd value type) is not judged: it is passed on as an image without a size, which waits in the list for 「追加」.
 */
import type {Inspection, IntakeKind} from "./intake-list";

// The reason codes of registration (services/api/src/cytellect_api/region_inputs.py).
const IMAGE = "unsupported_or_invalid_region_image", OME = "unsupported_or_invalid_region_ome",
  BIT_DEPTH = "region_image_bit_depth_unsupported", NOT_2D = "region_image_not_2d", NOT_GRAY = "region_image_not_grayscale",
  CHANNELS = "region_image_multichannel_requires_ome", PIXELS = "region_image_pixel_limit";
const MAX_SIDE = 4096, THUMBNAIL_SIDE = 256;
// What the header of one file may make this reader do: directories to read, bytes of one text and of all values together.
// A file beyond these limits is not judged here.
const MAX_PAGES = 10_000, MAX_TEXT = 2 * 1024 * 1024, MAX_VALUES = 16 * 1024 * 1024;
/** An image can have this many smaller copies of itself at most, each half as wide or less; more are images of their own. */
const MAX_LEVELS = 40;

/** Registration refuses the file, with this reason code. */
class Refused extends Error {}
/** A page that names no bits or no format for its samples. Where the library goes through the pages, it takes one for their end. */
class NoSamples extends Refused {}
/** This reader cannot tell what registration would say of the file, because of what is named. */
class NotJudged extends Error {}
const refuse = (code = IMAGE): never => {throw new Refused(code);};

const product = (values: readonly number[]) => values.reduce((all, value) => all * value, 1);
/** Python's `str.strip()`: other characters than JavaScript's `trim()`. */
const SPACE = /[\t-\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/;
function strip(text: string): string {
  let start = 0, end = text.length;
  while (start < end && SPACE.test(text[start])) start++;
  while (end > start && SPACE.test(text[end - 1])) end--;
  return text.slice(start, end);
}
/** Python's `int(text)`. */
const isWhole = (text: string) => /^[+-]?\d+(?:_\d+)*$/.test(strip(text));
const whole = (text: string): number => isWhole(text) ? Number(strip(text).replaceAll("_", "")) : refuse();

// ---- The file ------------------------------------------------------------------------------------------------------

/** Bytes per value of each TIFF type (its number is the place in the list). A tag of a type with none is skipped. */
const TYPE_BYTES = [0, 1, 1, 2, 4, 8, 1, 1, 2, 4, 8, 4, 8, 4, 0, 0, 8, 8, 8];
/** Texts, fractions and floating point numbers. */
const NOT_WHOLE = [2, 5, 10, 11, 12];
/** Tags of makers whose value field the library always takes for an address, also when the value would fit in it. */
const ADDRESSES = new Set([33471, 33560, 33628, 33629, 34362, 34412, 43314, 51123]);

interface Tag {type: number; count: number; at: number}
/** One directory of the file: one image, as the library reads its tags. A number it cannot use is NaN. */
interface Page {
  offset: number; nested: boolean; tags: Map<number, Tag>; texts: Tag[]; nestedAt: number[]; reduced: boolean;
  width: number; height: number; depth: number; samples: number; bits: number; type: string; compression: number;
  photometric: number; planar: number; predictor: number; fillOrder: number;
  /** Rows per strip (0 for tiles) and depth, length and width of a tile. */
  rows: number; tile: [number, number, number];
  shape: number[]; axes: string;
  /** Pages with the same key are stored in the same way; the library joins them into one image. */
  key: string;
  pieces?: {offsets: number[]; counts: number[]};
}

class Tiff {
  readonly file: Blob;
  little = true;
  big = false;
  /** Where the directories known so far begin. The chain is followed only as far as it is asked for. */
  private offsets: number[] = [];
  private ended = false;
  private leadsBack = false;
  private pages = new Map<number, Page>();
  private directories = 0;
  private valueBytes = 0;
  /** The pieces of the file read last, the newest first: a directory, its values and the next one are asked for in turns. */
  private held: Array<{from: number; bytes: ArrayBuffer}> = [];

  constructor(file: Blob) {this.file = file;}

  static async open(file: Blob): Promise<Tiff> {
    const tiff = new Tiff(file), head = await tiff.read(0, 16);
    if (head.byteLength < 8) refuse();
    const order = head.getUint16(0);
    if (order !== 0x4949 && order !== 0x4d4d && order !== 0x4550) refuse();
    tiff.little = order !== 0x4d4d;
    const version = head.getUint16(2, tiff.little);
    tiff.big = version === 43;
    if (tiff.big ? head.byteLength < 16 || head.getUint16(4, tiff.little) !== 8 || head.getUint16(6, tiff.little) !== 0
      : ![42, 0x4352, 0x4e31, 0x55, 0x4f52, 0x5352].includes(version) || version === 0x4e31 && !tiff.little) refuse();
    const first = tiff.word(head, tiff.big ? 8 : 4);
    if (first && first < file.size) tiff.offsets.push(first); else tiff.ended = true;
    if (!tiff.ended) await tiff.page(0);
    return tiff;
  }

  /** `length` bytes from `start`, fewer at the end of the file. A length comes from a checked number, never straight from
   * a header. What stands around them is read with them: small neighbours are asked for next. */
  async read(start: number, length: number, ahead = 65536): Promise<DataView> {
    const end = Math.min(start + length, this.file.size);
    await pause();
    if (start >= end) return new DataView(new ArrayBuffer(0));
    let piece = this.held.find(({from, bytes}) => start >= from && end <= from + bytes.byteLength);
    if (!piece) {
      const from = Math.max(0, start - 4096);
      piece = {from, bytes: await this.file.slice(from, Math.max(end, start + ahead)).arrayBuffer()};
      this.held = [piece, ...this.held.slice(0, 7)];
    }
    return new DataView(piece.bytes, start - piece.from, end - start);
  }

  /** An address: 4 bytes, or 8 in a BigTIFF. */
  word(view: DataView, at: number): number {return this.big ? Number(view.getBigUint64(at, this.little)) : view.getUint32(at, this.little);}

  /** The value of a tag, which ends inside the file. */
  private async value(tag: Tag, count: number): Promise<DataView> {
    const length = count * TYPE_BYTES[tag.type];
    this.valueBytes += length;
    if (this.valueBytes > MAX_VALUES) throw new NotJudged("many values");
    return this.read(tag.at, length);
  }

  /** The numbers of a tag, or the first `most` of them (below 0: all but the last ones, as a slice in Python). */
  async numbers(tag: Tag, most = Infinity): Promise<number[]> {
    if (Number.isNaN(most)) refuse();
    const count = Math.max(0, Math.min(tag.count, most < 0 ? tag.count + most : most)), size = TYPE_BYTES[tag.type], {little} = this;
    if (NOT_WHOLE.includes(tag.type)) throw new NotJudged("a tag's value");
    const view = await this.value(tag, count);
    return Array.from({length: count}, (_, index) => {
      const at = index * size;
      switch (tag.type) {
        case 3: return view.getUint16(at, little);
        case 4: case 13: return view.getUint32(at, little);
        case 6: return view.getInt8(at);
        case 8: return view.getInt16(at, little);
        case 9: return view.getInt32(at, little);
        case 16: case 18: return Number(view.getBigUint64(at, little));
        case 17: return Number(view.getBigInt64(at, little));
        default: return view.getUint8(at);
      }
    });
  }

  /** The number of a tag that holds one; NaN when it holds several or none. */
  private async number(tag: Tag): Promise<number> {
    if (tag.type === 1 || tag.type === 7) throw new NotJudged("a number stored as bytes");
    return tag.count === 1 ? (await this.numbers(tag))[0] : NaN;
  }

  /** The text of a tag, or "" when it is missing or not text. */
  async text(tag: Tag | undefined): Promise<string> {
    if (!tag || tag.type !== 2) return "";
    if (tag.count > MAX_TEXT) throw new NotJudged("a long text");
    const view = await this.value(tag, tag.count);
    let end = view.byteLength;
    while (end && !view.getUint8(end - 1)) end--;
    const bytes = new Uint8Array(view.buffer, view.byteOffset, end);
    try {return strip(new TextDecoder("utf-8", {fatal: true, ignoreBOM: true}).decode(bytes));} catch {
      // Python's cp1252 has no letter for these five bytes.
      return bytes.some(byte => [0x81, 0x8d, 0x8f, 0x90, 0x9d].includes(byte)) ? "" : strip(new TextDecoder("windows-1252").decode(bytes));
    }
  }

  /** The page at an index (-1: the last one), or null when the chain is shorter. A directory that cannot be read refuses
   * the file, but only when it is asked for. */
  async page(index: number): Promise<Page | null> {
    await this.follow(index);
    const at = index < 0 ? this.offsets.length - 1 : index;
    if (at < 0 || at >= this.offsets.length) return null;
    const known = this.pages.get(at) ?? await this.directory(this.offsets[at]);
    this.pages.set(at, known);
    return known;
  }

  /** The same where the library looks for pages of a kind: also null for a page it takes for the end. */
  async lookAt(index: number): Promise<Page | null> {
    try {return await this.page(index);} catch (error) {
      if (error instanceof NoSamples) return null;
      throw error;
    }
  }

  /** Whether there is a page at an index, without reading it. */
  async has(index: number): Promise<boolean> {await this.follow(index);return index < this.offsets.length;}

  async count(): Promise<number> {await this.follow(-1);return this.offsets.length;}

  /** The number of pages, all of which are read next. The library fails when it finds only now that the chain leads back. */
  async countToRead(): Promise<number> {
    const known = this.ended, count = await this.count();
    return this.leadsBack && !known ? refuse() : count;
  }

  /** Follows the chain until `index` is known (-1: to its end). Where it returns to an earlier page, the first 100 pages
   * decide as they do in the library, which then keeps the pages up to that one. A longer chain that returns is refused. */
  private async follow(index: number): Promise<void> {
    const head = this.big ? 8 : 2, step = this.big ? 20 : 12;
    while (!this.ended && (index < 0 || index >= this.offsets.length)) {
      const offset = this.offsets.at(-1)!, view = await this.read(offset, head);
      const count = view.byteLength < head ? NaN : this.big ? this.word(view, 0) : view.getUint16(0, this.little);
      if (!(count <= 4096)) {this.offsets.pop();this.ended = true;return;}
      // Where the file ends within the tags, its last bytes are taken for the link.
      const size = this.big ? 8 : 4, at = Math.min(offset + head + count * step, this.file.size - size);
      const next = at < offset + head ? 0 : this.word(await this.read(at, size), 0);
      if (!next || next >= this.file.size) {this.ended = true;return;}
      this.offsets.push(next);
      if (this.offsets.length === 100 && index < 0) {
        const back = this.offsets.indexOf(next);
        if (back < 99) {this.offsets.length = back + 1;this.ended = this.leadsBack = true;}
      } else if (this.offsets.length > 100 && this.offsets.indexOf(next) < this.offsets.length - 1) refuse();
      if (this.offsets.length > MAX_PAGES) throw new NotJudged("many pages");
    }
  }

  /** The usable tags of one directory. Of a tag that stands there twice the first one counts, for texts also the second.
   * `wanted`: only these are looked at, and the directory may end behind the last of them. */
  private async table(offset: number, wanted?: number[]): Promise<{tags: Map<number, Tag>; texts: Tag[]; repeated: boolean}> {
    const {big} = this, head = big ? 8 : 2, step = big ? 20 : 12, field = big ? 8 : 4;
    if (++this.directories > MAX_PAGES) throw new NotJudged("many pages");
    const start = await this.read(offset, head);
    if (start.byteLength < head) refuse();
    const count = big ? this.word(start, 0) : start.getUint16(0, this.little);
    if (count > 4096) refuse();
    const table = await this.read(offset + head, count * step), tags = new Map<number, Tag>(), texts: Tag[] = [];
    let repeated = false;
    for (let index = 0; index < count; index++) {
      const entry = index * step, code = entry + 2 > table.byteLength ? refuse() : table.getUint16(entry, this.little);
      if (wanted && !wanted.includes(code)) continue;
      if (entry + step > table.byteLength) refuse();
      const type = table.getUint16(entry + 2, this.little), items = this.word(table, entry + 4);
      if (!TYPE_BYTES[type]) continue;
      const length = items * TYPE_BYTES[type], inside = offset + head + entry + 4 + field;
      const at = length > field || ADDRESSES.has(code) ? this.word(table, entry + 4 + field) : inside;
      if (at !== inside && (at < 8 || at + length > this.file.size)) continue;
      if (code === 270) texts.push({type, count: items, at}); else repeated ||= tags.has(code);
      if (!tags.has(code)) tags.set(code, {type, count: items, at});
    }
    return {tags, texts, repeated};
  }

  /** Checks a page that follows an image's first one, and says where it stands. The library reads it with that page's
   * tags and takes only the strips from it; a page they do not fit refuses the file. */
  async frame(index: number, first: Page): Promise<number> {
    await this.follow(index);
    const wanted = [256, 273, 324, 330, ...(await this.inOnePiece(first) ? [] : [279, 325, 347])];
    const offset = this.offsets[index], {tags, repeated} = await this.table(offset, wanted);
    const width = tags.get(256), offsets = tags.get(324) ?? tags.get(273);
    if (repeated || tags.has(324) && tags.has(273)) throw new NotJudged("a repeated tag");
    if (offsets && NOT_WHOLE.includes(offsets.type)) throw new NotJudged("a tag's value");
    if (width && (!first.tags.has(256) || await this.number(width) !== first.width)) refuse();
    if ((offsets?.count ?? 0) !== (await this.pieces(first)).offsets.length) refuse();
    return offset;
  }

  /** Reads one directory and works out its image, as the library's `TiffPage` does. */
  async directory(offset: number, nested = false): Promise<Page> {
    const {tags, texts} = await this.table(offset);
    const one = async (code: number, missing: number) => tags.has(code) ? this.number(tags.get(code)!) : missing;
    const page: Page = {offset, nested, tags, texts, nestedAt: tags.has(330) ? await this.numbers(tags.get(330)!) : [], reduced: false,
      width: await one(256, 0), height: await one(257, 0), depth: await one(32997, 1), samples: await one(277, 1), bits: 1, type: "",
      compression: await one(259, 1), photometric: await one(262, 0), planar: await one(284, 1), predictor: await one(317, 1),
      fillOrder: await one(266, 1), rows: 0, tile: [await one(32998, 1), await one(323, 0), await one(322, 0)], shape: [], axes: "", key: ""};
    // The library keeps a directory without tags, and one with only a signature of its origin, as a page without an image.
    if (!tags.size || tags.size === 1 && tags.has(52545)) return page;
    const subfile = await one(254, 0) || 0, older = await one(255, 0);
    page.reduced = subfile ? subfile % 2 === 1 : older === 2;
    // Without a size the library looks for one in the strip, which may be a JPEG picture.
    const strips = tags.get([324, 273, 513].find(code => tags.has(code)) ?? -1);
    if (page.width === 0 && page.height === 0 && strips?.count) {
      const [at] = await this.numbers(strips, 1), start = at > 0 ? await this.read(at, 1) : null;
      if (start?.byteLength && start.getUint8(0) === 0xff) throw new NotJudged("a picture without a size");
    }
    // Old JPEG files leave out what the format fixes.
    if (page.compression === 6 && (page.width || page.height)) {
      if (!tags.has(262) || page.photometric === 2) page.photometric = 6;
      if (!tags.has(277) && [0, 1, 2, 6].includes(page.photometric)) page.samples = 3;
    }
    if (page.depth !== 1 && await this.text(tags.get(305)) === "ISS Vista") page.depth = 1;
    if (Number.isNaN(page.samples)) refuse();
    /** A value given once, or once per sample: the one they share, or null when they differ. */
    const shared = async (code: number, missing: number) => {
      const tag = tags.get(code);
      if (!tag || tag.count === 1) return one(code, missing);
      const values = await this.numbers(tag, page.samples);
      if (!values.length) throw new NoSamples(IMAGE);
      return values.every(value => value === values[0]) ? values[0] : null;
    };
    const bits = await shared(258, page.compression === 6 ? 8 : 1), format = await shared(339, 1) ?? refuse();
    page.bits = bits ?? NaN;
    page.type = bits === null ? await this.packedRgb(tags.get(258)!, format) : sampleType(format, bits);
    const rows = tags.get(278);
    if (tags.has(322)) page.rows = 0;
    else if (!tags.has(257)) page.rows = await one(278, 2 ** 32 - 1);
    else if (Number.isNaN(page.rows = Math.min(rows && rows.count <= 1 ? await one(278, 0) : page.height, page.height))) refuse();
    const {width, height, depth, samples, planar} = page, color = page.photometric === 2 || samples > 1;
    const plane = depth === 1 ? [height, width] : [depth, height, width], axes = depth === 1 ? "YX" : "ZYX";
    page.shape = !color ? plane : planar === 1 ? [...plane, samples] : [samples, ...plane];
    page.axes = !color ? axes : planar === 1 ? `${axes}S` : `S${axes}`;
    // Without the sizes of the strips it works out one size for all, which takes numbers.
    if (![325, 279, 514].some(code => tags.get(code)?.count) && Number.isNaN(product(page.shape) * page.bits)) refuse();
    const extra = tags.has(338) ? await this.numbers(tags.get(338)!) : [];
    page.key = JSON.stringify([color && planar !== 1 ? samples : 1, depth, height, width, color && planar === 1 ? samples : 1, page.rows,
      page.tile, format, page.bits, page.fillOrder, page.predictor, page.compression, extra, page.photometric]);
    return page;
  }

  /** Red, green and blue in 5, 6 and 5 bits are the only samples of unequal size the library unpacks. */
  private async packedRgb(tag: Tag, format: number): Promise<string> {
    return format === 1 && String(await this.numbers(tag, 3)) === "5,6,5" ? "uint8" : "";
  }

  /** Where the strips or tiles of a page lie. Numbers beyond those the image needs are left out. */
  async pieces(page: Page): Promise<{offsets: number[]; counts: number[]}> {
    if (page.pieces) return page.pieces;
    const {tags, height, rows} = page, first = (codes: number[]) => tags.get(codes.find(code => tags.has(code)) ?? -1);
    const most = height && rows ? Math.ceil(height / rows) * page.depth * (page.planar === 2 ? page.samples : 1) : Infinity;
    const offsets = first([324, 273, 513]), counts = first([325, 279, 514]), all = product(page.shape) * Math.floor(page.bits / 8);
    return page.pieces = {offsets: offsets ? await this.numbers(offsets, most) : [],
      counts: counts?.count ? await this.numbers(counts, most) : [all].slice(0, most)};
  }

  /** Whether every strip or tile is named and ends inside the file, as registration asks of OME planes and label images. */
  async complete(page: Page): Promise<boolean> {
    if (FAX.includes(page.compression)) throw new NotJudged("a compression for black and white"); // It may leave out the sizes.
    const {offsets, counts} = await this.pieces(page), end = this.file.size;
    return offsets.length > 0 && offsets.length === counts.length
      && offsets.every((offset, index) => offset > 0 && counts[index] > 0 && offset + counts[index] <= end);
  }

  /** Whether the pixels stand one after another from the first offset. The library then ignores the size of each strip. */
  async inOnePiece(page: Page): Promise<boolean> {
    const {tags, height, tile: [depth, length, width]} = page;
    if (page.compression !== 1 || ![8, 16, 32, 64].includes(page.bits)) return false;
    if (tags.has(322)) {
      if (page.width !== width) return false;
      if (!length) refuse();
      if (height % length || width % 16 || length % 16) return false;
      if (tags.has(32997) && tags.has(32998) && (height !== length || page.depth % depth)) return false;
    }
    const {offsets, counts} = await this.pieces(page);
    if (offsets.length < 2 || tags.has(33628)) return offsets.length > 0;
    return counts.reduce((all, count) => all + count, 0) === product(page.shape) * sampleBytes(page.type)
      && offsets.every((offset, index) => index === offsets.length - 1 || !!counts[index] && offset + counts[index] === offsets[index + 1]);
  }

  /** Whether the pixels can be used as they are in the file. */
  async asStored(page: Page): Promise<boolean> {
    return page.fillOrder === 1 && page.predictor === 1 && !await this.subsampled(page) && await this.inOnePiece(page);
  }

  /** Whether the colours are stored at a lower resolution than the brightness. */
  async subsampled(page: Page): Promise<boolean> {
    const tag = page.tags.get(530);
    return tag ? String(await this.numbers(tag, 3)) !== "1,1" : page.photometric === 6;
  }
}

/** The library's type for a sample: packed sizes such as 12 bits are unpacked into the next larger one. */
function sampleType(format: number, bits: number): string {
  if (format === 1 || format === 4) {
    if (bits === 1) return "bool";
    return bits > 1 && bits <= 32 || bits === 64 ? `uint${[8, 16, 32, 64].find(size => bits <= size)}` : "";
  }
  if (format === 2) return [8, 16, 32, 64].includes(bits) ? `int${bits}` : "";
  if (format === 5 && bits === 16) refuse(); // It has a name for these samples, but no type.
  return format === 3 && [16, 24, 32, 64].includes(bits) ? `float${bits === 24 ? 32 : bits}` : "";
}
const sampleBytes = (type: string) => type === "bool" ? 1 : Number(/\d+$/.exec(type) ?? 0) / 8;

// ---- The images of the file ----------------------------------------------------------------------------------------

/** Pages that are one image of one or more dimensions (`I`, `Q`: pages in a row whose meaning the file does not say). Of a
 * stack only the first page is kept: registration takes no stack but the channels of an OME file. */
interface Series {pages: Page[]; shape: number[]; axes: string; levels: Series[]}
const series = (pages: Page[], shape: number[], axes: string): Series =>
  Number.isNaN(product(pages[0].shape)) ? refuse() : {pages, shape, axes, levels: []};

/** The images of the file. The first format that knows the file decides, in the library's order. */
async function imagesOf(tiff: Tiff, ome: OmePlanes | null): Promise<Series[]> {
  const first = (await tiff.page(0))!, {tags} = first;
  const texts = [await tiff.text(first.texts[0]), await tiff.text(first.texts[1])];
  if (texts.some(isShaped)) {
    const found = await shapedImages(tiff);
    return found ? joinLevels(found, true) : groupedImages(tiff, first);
  }
  if (tags.has(34412) || tags.has(51123) && await isMicroManagerStack(tiff)) throw new NotJudged("a maker's format");
  if (ome?.ownPages) return [await omeImage(tiff, ome, first)];
  const imagej = texts.find(text => /^(?:ImageJ|SCIFIO)=/.test(text));
  if (imagej) {
    const found = await imagejImage(tiff, first, imagej);
    return found ? [squeezed(found)] : groupedImages(tiff, first);
  }
  if (ome) return groupedImages(tiff, first);
  if (await isMakersOwn(tiff, first, texts[0])) throw new NotJudged("a maker's format");
  // MetaMorph: planes are counted by its own tag, not by pages. A stack is left to registration.
  if (tags.has(33628)) {
    if ((tags.get(33629)?.count ?? 1) !== 1) throw new NotJudged("a MetaMorph stack");
    return [squeezed(series([first], [1, ...first.shape], `I${first.axes}`))];
  }
  if (tags.has(33560) || tags.has(33471)) return olympusImage(tiff, first);
  // MD Gel, whose tag can also stand in the second page.
  if ([first, await tiff.lookAt(1)].some(page => page?.tags.has(33445) && !page.tags.has(37701))) throw new NotJudged("a maker's format");
  return plainImages(tiff, first);
}

/** Dimensions of length 1 are dropped, except X and Y. */
function squeezed(image: Series): Series {
  const kept = [...image.axes].map((axis, index) => axis === "X" || axis === "Y" || image.shape[index] > 1);
  return {...image, shape: image.shape.filter((_, index) => kept[index]), axes: [...image.axes].filter((_, index) => kept[index]).join("")};
}

/** Files without a format of their own. A look at three pages decides whether all of them are taken for one stack. */
async function plainImages(tiff: Tiff, first: Page): Promise<Series[]> {
  if (first.nestedAt.length) return groupedImages(tiff, first);
  let known = 1;
  for (const index of [1, 7, -1]) {
    const page = await tiff.lookAt(index);
    if (!page && index === 1) break;
    if (page?.key !== first.key) return groupedImages(tiff, first);
    known = 2;
  }
  const count = await tiff.count();
  if (count === 1) return [squeezed(series([first], first.shape, first.axes))];
  for (let index = known; index < count; index++) await tiff.frame(index, first);
  return [squeezed(series([first], [count, ...first.shape], `I${first.axes}`))];
}

/** Equal pages are one image, others are images of their own. */
async function groupedImages(tiff: Tiff, first: Page): Promise<Series[]> {
  const groups = new Map<string, Page[]>(), seen = new Set<number>();
  const add = (page: Page) => {
    if (!page.shape.length || seen.has(page.offset)) return;
    seen.add(page.offset);
    const group = groups.get(page.key);
    if (group) group.push(page); else groups.set(page.key, [page]);
    if (groups.size > MAX_LEVELS) refuse();
  };
  for (let index = 0; ; index++) {
    const page = await tiff.lookAt(index);
    if (!page) break;
    add(page);
    for (const offset of page.nestedAt) {
      if (offset < 8) continue;
      try {add(await tiff.directory(offset, true));} catch (error) {if (!(error instanceof Refused)) throw error;}
    }
  }
  const images = [...groups.values()].map(pages => {
    const colors = pages[0].axes.includes("S");
    return series(pages, [pages.length, ...pages[0].shape, ...(colors ? [] : [1])], `I${pages[0].axes}${colors ? "" : "S"}`);
  });
  return (first.tags.has(285) && first.tags.has(37701) ? images : joinLevels(images, false)).map(squeezed);
}

/** Smaller copies of an image (each a half, a third or a quarter of the one before) are its levels, not images. */
function joinLevels(images: Series[], reducedOnly: boolean): Series[] {
  if (images.length > MAX_LEVELS) refuse();
  const left = [...images];
  for (let index = 0; index < left.length; index++) {
    const image = left[index];
    if (image.pages[0].nested) continue;
    let factor = 0;
    for (let other = index + 1; other < left.length;) {
      const candidate = left[other], last = image.levels.at(-1) ?? image, factors = factor ? [factor] : [2, 3, 4];
      const found = reducedOnly && !candidate.pages[0].reduced ? undefined : factors.find(value => oneLevelBelow(last, candidate, value));
      if (found) {factor = found;image.levels.push(candidate);left.splice(other, 1);} else other++;
    }
  }
  return left;
}
function oneLevelBelow(above: Series, below: Series, factor: number): boolean {
  if (above.axes !== below.axes || above.pages[0].type !== below.pages[0].type) return false;
  const at = (length: number, level: number) => [Math.floor(length / factor ** level), Math.ceil(length / factor ** level)];
  let level = -1;
  for (const [index, axis] of [...above.axes].entries()) {
    const from = above.shape[index], to = below.shape[index];
    if (!"XYZ".includes(axis)) {if (from !== to) return false;continue;}
    if (level < 0) level = [0, 1].find(value => factor ** value <= from && at(from, value).includes(to)) ?? -1;
    if (level < 0 || factor ** level > from || !at(from, level).includes(to)) return false;
  }
  return level === 1;
}

/** JSON as Python writes it: a value that is missing can stand there as NaN, which JSON does not know. */
const pythonJson = (text: string) => JSON.parse(text.replace(/([[:,]\s*)(?:NaN|-?Infinity)(?=\s*[\]},])/g, "$1null"));
const isShaped = (text: string) => !text.includes('"mibi.') && (text.startsWith("{") && text.includes('"shape":') || text.startsWith("shape="));
/** Files written by tifffile itself (also by scikit-image) name their dimensions in the description. Null: they do not add up. */
async function shapedImages(tiff: Tiff): Promise<Series[] | null> {
  const images: Series[] = [], total = await tiff.count();
  for (let index = 0; index < total;) {
    const first = (await tiff.page(index))!, text = [await tiff.text(first.texts[0]), await tiff.text(first.texts[1])].find(isShaped);
    if (text === undefined) return null;
    let described: {shape?: unknown; axes?: unknown; truncated?: unknown};
    try {described = text.startsWith("shape=") ? {shape: text.slice(7, -1).split(",").map(whole)} : pythonJson(text);} catch {return null;}
    const {shape, axes} = described;
    if (shape === undefined) refuse();
    if (!Array.isArray(shape) || !shape.every(Number.isSafeInteger) || axes !== undefined && typeof axes !== "string"
      || first.nestedAt.length) throw new NotJudged("a description");
    const size = product(shape), one = product(first.shape);
    if (size > 0 && !one || !first.shape.length) refuse();
    if (size > 0 && size % one) return null;
    let count = size > 0 ? size / one : 1, pages = 1;
    if (count > 1 && count <= total - index) {
      if (!first.type) refuse();
      if (described.truncated) count = 1;
      else if (first.offset + size * sampleBytes(first.type) >= await tiff.frame(index + 1, first) || !await tiff.asStored(first)) {
        for (let next = index + 2; next < index + count; next++) await tiff.frame(next, first);
        pages = count;
      }
    }
    images.push(await shapedImage(tiff, first, pages, axes?.length === shape.length ? axes : null, shape));
    index += count;
  }
  return images;
}
async function shapedImage(tiff: Tiff, page: Page, pages: number, axes: string | null, described: number[]): Promise<Series> {
  const fits = describes(page.shape, described);
  let shape = described, letters = axes ?? "";
  if (!fits || axes === null) {
    shape = pages > 1 ? [pages, ...page.shape] : page.shape;
    letters = pages > 1 ? `Q${page.axes}` : page.axes;
  }
  const target = fits ? described : shape, size = product(shape), all = product(target);
  if (all > size && all % size === 0 && await tiff.inOnePiece(page)) {letters = `Q${letters}`;shape = [all / size, ...shape];}
  const renamed = axesFor(letters, shape, target);
  return renamed === null ? series([page], shape, letters) : series([page], target, renamed);
}
/** Whether whole pages of one shape fill the described one. */
function describes(page: number[], described: number[]): boolean {
  const one = product(page), all = product(described);
  if (!one || !all) return !one && !all;
  if (all % one) return false;
  const lengths = [...described].reverse();
  let used = 0, wanted = 1, got = 1;
  for (const length of [...page].reverse()) {
    wanted *= length;
    for (const next of lengths.slice(used)) {
      used++;got *= next;
      if (length === next || wanted === got) break;
      if (next !== 1 && got !== wanted) return false;
    }
  }
  return true;
}
/** The letters of `shape` carried over to `target`, `Q` where they do not say. */
function axesFor(axes: string, shape: number[], target: number[]): string | null {
  if (axes.length !== shape.length || product(shape) !== product(target)) return null;
  const extra = Math.max(0, shape.length - target.length), found: string[] = [];
  let index = shape.length - 1, wanted = 1, got = 1;
  for (const length of [...target, ...Array<number>(extra).fill(1)].reverse()) {
    wanted *= length;
    while (index > 0 && shape[index] === 1 && length !== 1) index--;
    // Below the first dimension the library's index goes on from the last one.
    const at = index < 0 ? index + shape.length : index;
    if (length === shape[at] && wanted === got * shape[at]) {got *= shape[at];found.push(axes[at]);index--;} else found.push("Q");
  }
  return found.slice(extra).reverse().join("");
}

/** ImageJ and Fiji count channels, slices and frames in the description. Null: the counts do not fit the file. */
async function imagejImage(tiff: Tiff, first: Page, text: string): Promise<Series | null> {
  const values = new Map<string, string>();
  for (const line of text.split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/)) {
    const at = line.indexOf("=");
    if (at >= 0) values.set(strip(line.slice(0, at)), strip(line.slice(at + 1)));
  }
  const count = (name: string) => {
    const value = values.get(name);
    if (value === undefined) return 1;
    if (/^(?:true|false)$/i.test(value)) return value.toLowerCase() === "true" ? 1 : 0;
    // Python takes these for numbers too.
    if (/^[+-]?(?:inf|nan)|\d_\d|e\+?\d{3}/i.test(value)) throw new NotJudged("an odd count");
    return /^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(value) ? Number(value) : refuse();
  };
  const frames = count("frames"), slices = count("slices"), order = (values.get("order") ?? "czt").toLowerCase();
  let channels = count("channels"), images = count("images");
  if (Math.min(images, frames, slices, channels) < 1) return null;
  const planes = first.planar === 1 ? 1 : first.axes.includes("S") ? first.samples : 1, colors = first.axes.endsWith("S") ? first.samples : 1;
  if (channels === 1 || planes > 1 && planes === channels) images = frames * slices;
  else if (images === frames * slices && colors === channels) channels = 1;
  else images = frames * slices * channels;
  if (images === 1 && await tiff.has(1)) images = await tiff.count();
  const stored = await tiff.asStored(first), length = images * product(first.shape) * sampleBytes(first.type);
  const end = stored ? (await tiff.pieces(first)).offsets[0] + length : 0;
  if (end > tiff.file.size) return null;
  // Of a stack stored in one piece ImageJ writes only the first directory.
  if (!stored || images > 1 && await tiff.has(1) && end > await tiff.frame(1, first)) {
    for (let index = 1, pages = await tiff.countToRead(); index < pages; index++) await tiff.frame(index, first);
  }
  const sizes: Record<string, number> = {T: frames, Z: slices, C: channels};
  let axes = ({ctz: "ZTC", zct: "TCZ", ztc: "CTZ", tcz: "ZCT", tzc: "CZT"} as Record<string, string>)[order] ?? "TZC";
  let shape = [...axes].map(axis => sizes[axis]);
  const unnamed = Math.floor(images / product(shape));
  if (unnamed > 1) {shape = [unnamed, ...shape];axes = `I${axes}`;}
  // Bio-Formats writes the samples of a colour image as channels.
  if (planes > 1) {
    if (!axes.endsWith("C")) refuse();
    shape = [...shape.slice(0, -1), ...first.shape];axes += first.axes.slice(1);
  } else {shape = [...shape, ...first.shape];axes += first.axes;}
  return series([first], shape, axes);
}

/** Olympus (cellSens, analySIS). An image with sizes of its own, or of several pages, is left to registration. */
async function olympusImage(tiff: Tiff, first: Page): Promise<Series[]> {
  const sizes = /\[Dimension\]([^[]*)/.exec(await tiff.text(first.tags.get(33471)))?.[1] ?? "";
  if (await tiff.has(1) || [...sizes.matchAll(/=(.*)/g)].some(([, size]) => !(Number(size) <= 1))) throw new NotJudged("an Olympus stack");
  return [squeezed(series([first], first.shape, first.axes))];
}

/** Formats with rules of their own that this reader does not follow: stacks and slides of particular makers. */
async function isMakersOwn(tiff: Tiff, first: Page, text: string): Promise<boolean> {
  const {tags} = first, software = await tiff.text(tags.get(305)), tiled = first.tile[2] > 0;
  if (Number.isNaN(first.tile[2])) refuse();
  if (/^(?:SI\.|PerkinElmer-QPI|IndicaLabsImageWriter|Philips DP|ScanOutputManager)|Ventana/.test(software)) return true;
  if (/^(?:state\.|FLIMimage parameters)/.test(text) || text.slice(-256).includes("scanimage.SI")) return true;
  if (strip(text.slice(-10)).endsWith("</scn>")) return true;
  if (tiled && (/^(?:Aperio |Mikroscan Image Structure|Motic )/.test(text) || software.startsWith("MedScan"))) return true;
  if (tiled && (await tiff.text(tags.get(271))).startsWith("Huron ")) return true;
  if (tags.has(700) && ["Label Image", "Label_Image", "Probability_Image"].includes(text) || tags.has(65420) && tags.has(271)) return true;
  if ((await tiff.text(tags.get(65000))).startsWith("<Argos") || tiff.big && tags.get(65001)?.type === 7) return true;
  return [34362, 43314, 34735].some(code => tags.has(code)); // FluoView, NIH Image, GeoTIFF.
}
/** Micro-Manager's own index of the images, which its image stacks carry behind the TIFF header. */
async function isMicroManagerStack(tiff: Tiff): Promise<boolean> {
  const head = await tiff.read(8, 32);
  return head.byteLength === 32 && head.getUint32(0, tiff.little) === 54773648 && head.getUint32(24, tiff.little) === 2355492;
}

// ---- OME-TIFF ------------------------------------------------------------------------------------------------------

/** `ownPages`: false when the library takes the pages for another file's and groups them itself. `readable`: false when it
 * fails at something registration's own checks do not look at. */
interface OmePlanes {
  names: Array<string | null>; width: number; height: number; type: string; planes: number[]; ownPages: boolean; readable: boolean;
}
const isOme = (text: string) => strip(text.slice(-10)).endsWith("OME>");

/** The document, or null when it is broken. */
function parsed(xml: string): Document | null {
  const document = new DOMParser().parseFromString(xml, "text/xml");
  return document.getElementsByTagName("parsererror").length ? null : document;
}
/** Python's `.text`: what stands in front of the first element inside; null when there is nothing. */
function textOf(node: Element): string | null {
  const nodes = Array.from(node.childNodes), end = nodes.findIndex(child => child.nodeType === 1);
  const texts = nodes.slice(0, end < 0 ? nodes.length : end).filter(child => child.nodeType === 3 || child.nodeType === 4);
  return texts.map(child => child.nodeValue ?? "").join("") || null;
}
/** Names both parsers know, and refuse where they do not belong. */
const RESERVED = ["http://www.w3.org/XML/1998/namespace", "http://www.w3.org/2000/xmlns/"];
/** The same description for a stricter parser. Python's takes any name of a namespace; Chromium and Safari only take web
 * addresses, and would refuse a file that can be registered. */
const forBrowsers = (xml: string): string => xml
  .replace(/(\sxmlns(?::[^\s=]+)?\s*=\s*)(?:"([^"<&}]+)"|'([^'<&}]+)')/g, (written: string, start: string, double?: string, single?: string) => {
    const name = double ?? single ?? "";
    // A letter that no parser takes stays where it is.
    return RESERVED.includes(name) || /[\0-\x08\x0b\f\x0e-\x1f\ufffe\uffff]/.test(name) ? written : `${start}"urn:${encodeURIComponent(name)}"`;
  });

/** The planes an OME description promises, checked as registration does before any pixel is read. */
async function omePlanes(tiff: Tiff, text: string, most: number): Promise<OmePlanes> {
  // Registration refuses entities. A document type can declare them, so it is not handed to the browser's parser.
  if (text.includes("<!DOCTYPE")) throw new NotJudged("a document type");
  // Whether Python's parser takes another version than 1.0 changes with its own version.
  if (/^<\?xml\s+version\s*=\s*(["'])(?!1\.0\1)/.test(text)) throw new NotJudged("a version of XML");
  const document = parsed(text) ?? parsed(forBrowsers(text)) ?? refuse(), root = document.documentElement;
  const children = (node: Element, name: string) => Array.from(node.children).filter(child => child.localName === name);
  const uuid = root.getAttribute("UUID"), own = strip(uuid ?? "");
  for (const reference of Array.from(document.getElementsByTagNameNS("*", "UUID"))) {
    const id = strip(textOf(reference) ?? "");
    if ((id || reference.getAttribute("FileName")) && (!own || id !== own)) refuse();
  }
  const images = children(root, "Image"), pixels = images.flatMap(image => children(image, "Pixels"));
  if (images.length !== 1 || pixels.length !== 1) refuse();
  const [pixel] = pixels, size = (axis: string) => whole(pixel.getAttribute(`Size${axis}`) ?? "");
  const [width, height, z, t, c] = [..."XYZTC"].map(size);
  const type = pixel.getAttribute("Type") ?? "", order = pixel.getAttribute("DimensionOrder") ?? "";
  if (z !== 1 || t !== 1) refuse(NOT_2D);
  if (c < 1 || c > most || width < 1 || width > MAX_SIDE || height < 1 || height > MAX_SIDE) refuse();
  if (type !== "uint8" && type !== "uint16") {
    const page = (await tiff.page(0))!;
    throw new BitDepth({pages: [page], shape: page.shape, axes: page.axes, levels: []}, true);
  }
  if (!order.startsWith("XY") || order.length !== 5 || new Set(order).size !== 5 || !/^[XYZTC]+$/.test(order)) refuse();
  const channels = children(pixel, "Channel"), records = children(pixel, "TiffData"), pages = await tiff.count();
  if (channels.length !== c || channels.some(channel => whole(channel.getAttribute("SamplesPerPixel") ?? "1") !== 1)) refuse(NOT_GRAY);
  if (!records.length || pages !== c) refuse();
  const planes = new Map<number, number>(), names = Array.from(root.children, child => child.localName);
  // With this element in front of the image, the file is a part of another one.
  let ownPages = !names.slice(0, names.indexOf("Image")).includes("BinaryOnly");
  for (const record of records) {
    const number = (name: string, missing: number) => record.hasAttribute(name) ? whole(record.getAttribute(name)!) : missing;
    const first = number("FirstC", 0), ifd = number("IFD", 0), count = number("PlaneCount", record.hasAttribute("IFD") ? 1 : pages);
    if (number("FirstZ", 0) || number("FirstT", 0) || first < 0 || ifd < 0 || count < 1 || first + count > c || ifd + count > pages) refuse();
    // An older name of PlaneCount, which only the library's own mapping reads.
    if (!record.hasAttribute("PlaneCount") && number("NumPlanes", count) !== count) throw new NotJudged("NumPlanes");
    for (let index = 0; index < count; index++) {
      if (planes.has(first + index) || [...planes.values()].includes(ifd + index)) refuse();
      planes.set(first + index, ifd + index);
    }
    // The library compares the text as written: with other spaces it takes the pages for another file's.
    const [reference] = children(record, "UUID");
    if (reference && textOf(reference) !== uuid) ownPages = false;
  }
  if (planes.size !== c) refuse();
  // Annotations of this kind split a dimension into two.
  const annotations = Array.from(document.getElementsByTagNameNS("*", "StructuredAnnotations")).flatMap(node => Array.from(node.children));
  if (annotations.some(node => node.getAttribute("Namespace")?.endsWith("modulo"))) throw new NotJudged("modulo dimensions");
  const [annotation] = children(images[0], "AnnotationRef"), readable = (!annotation || annotation.hasAttribute("ID"))
    && children(pixel, "Plane").every(plane => !plane.hasAttribute("DeltaT") || isWhole(plane.getAttribute("TheT") ?? "0"));
  for (const index of planes.values()) {
    const page = (await tiff.page(index))!;
    if (page.axes !== "YX" || page.height !== height || page.width !== width || page.type !== type || page.samples !== 1) refuse();
    if (!await tiff.complete(page)) refuse();
  }
  return {names: channels.map(channel => strip(channel.getAttribute("Name") ?? "") || null), width, height, type, ownPages, readable,
    planes: Array.from({length: c}, (_, index) => planes.get(index)!)};
}

/** The one image of an OME file whose planes were found: channels in the order of the description. */
async function omeImage(tiff: Tiff, ome: OmePlanes, first: Page): Promise<Series> {
  if (!ome.readable) refuse();
  const pages: Page[] = [];
  for (const index of ome.planes) {
    const page = (await tiff.page(index))!;
    if (index) await tiff.frame(index, first);
    if (page.key !== first.key) throw new NotJudged("planes stored in different ways");
    pages.push(page);
  }
  // Smaller copies are only read, to find them broken.
  for (const offset of first.nestedAt) if (offset >= 8) await tiff.directory(offset, true);
  return pages.length > 1 ? series(pages, [pages.length, ome.height, ome.width], "CYX") : series(pages, [ome.height, ome.width], "YX");
}

// ---- The judgement -------------------------------------------------------------------------------------------------

/** One plane of pixels for the thumbnail: `rgb` shows the brightest of three samples, as registration stores them. */
interface Plane {page: Page; layout: Page; rgb: boolean}

/** `read_tiff`: the image registration would store, or its reason for refusing it. `channels`: read as an OME file. */
async function readImage(tiff: Tiff, rgb: boolean, channels: boolean): Promise<{plane: Plane; shape: number[]; names: OmePlanes["names"]}> {
  const first = await tiff.page(0), text = first ? await tiff.text(first.texts[0]) : "", most = channels ? 4 : 3;
  if (!first || channels && !isOme(text)) refuse();
  const ome = isOme(text) ? await omePlanes(tiff, text, most) : null;
  const images = await imagesOf(tiff, ome), [image] = images;
  if (images.length !== 1) refuse();
  const {pages, shape, axes} = image, layout = ome ? first! : pages[0], size = (axis: string) => axes.includes(axis) ? shape[axes.indexOf(axis)] : 1;
  if (layout.type !== "uint8" && layout.type !== "uint16") throw new BitDepth(image, ome !== null);
  if (axes.length !== shape.length || new Set(axes).size !== axes.length || shape.some(length => !(length >= 1))) refuse();
  if (size("Z") !== 1 || size("T") !== 1) refuse(NOT_2D);
  if (!axes.includes("Y") || !axes.includes("X") || Math.max(size("Y"), size("X")) > MAX_SIDE) refuse();
  if (product(shape) > MAX_SIDE * MAX_SIDE * (rgb ? 4 : most)) refuse(PIXELS);
  const colors = rgb && (axes === "YXS" || axes === "SYX") && (size("S") === 3 || size("S") === 4) && layout.type === "uint8";
  if (!colors) {
    if (/[^TCZYX]/.test(axes)) refuse(NOT_GRAY);
    if (size("C") !== 1 && !channels) refuse(CHANNELS);
    if (axes.replace(/[TCZ]/g, "") !== "YX") refuse();
  }
  for (const page of pages) await checkPixels(tiff, page, layout, pages.length === 1);
  const names = ome?.names ?? [];
  // A channel name registration cannot store refuses the file (region_contracts.py).
  if (channels && names.some(name => name !== null && ([...name].length > 120 || /[\0-\x1f]/.test(name)))) refuse();
  return {plane: {page: pages[0], layout, rgb: colors}, shape: [size("Y"), size("X")], names};
}
/** Refused for its bit depth, with the image it holds: 32-bit integers are offered as a mask. */
class BitDepth extends Refused {
  readonly image: Series;
  readonly ome: boolean;
  constructor(image: Series, ome: boolean) {super(BIT_DEPTH);this.image = image;this.ome = ome;}
}

// Compressions the library opens; those of whole pictures (JPEG and later) ignore a predictor.
const PICTURE_CODECS = [6, 7, 22610, 33003, 33004, 33005, 33007, 34712, 34892, 34933, 34934, 50001, 50002, 52546];
const FAX = [2, 3, 4];
const CODECS = [1, 5, 8, 32773, 32946, 34887, 34925, 34926, 34927, 50000, 50013, ...PICTURE_CODECS], DEFLATE = [8, 32946, 50013];

/** Whether the pixels of a page are there and in a form the library opens. `layout`: the page whose tags it reads them with. */
async function checkPixels(tiff: Tiff, page: Page, layout: Page, alone: boolean): Promise<void> {
  const {offsets, counts} = await tiff.pieces(page), {width, height, samples, compression, predictor} = layout, end = tiff.file.size;
  const contiguous = await tiff.inOnePiece(layout), picture = PICTURE_CODECS.includes(compression), subsampled = await tiff.subsampled(layout);
  if (FAX.includes(compression)) throw new NotJudged("a compression for black and white");
  // A length of 0 or below is no image, also where it was dropped from the dimensions.
  if (layout.shape.some(length => length < 1)) refuse();
  if (!offsets.length || !CODECS.includes(compression) || subsampled && (!picture || layout.planar === 2)) refuse();
  // Differences between neighbours; the library cannot undo them in an uncompressed page that is alone.
  if (!picture && predictor !== 1 && (predictor !== 2 || contiguous && alone)) {
    if ([3, 34894, 34895].includes(predictor) && layout.type !== "uint8") throw new NotJudged("differences of fractions");
    refuse();
  }
  const bytes = sampleBytes(layout.type), rowBytes = (across: number) => Math.ceil(across * layout.bits / 8);
  if (contiguous) {
    // It does not go to an offset of 0 when the pixels need no change, and reads on from where it last was.
    if (!offsets[0] && await tiff.asStored(layout)) throw new NotJudged("an offset of 0");
    if (offsets[0] < 0 || offsets[0] + product(layout.shape) * bytes > end) refuse();
    return;
  }
  const formats = layout.tags.get(339);
  if (formats && new Set(await tiff.numbers(formats)).size > 1) refuse();
  if (Number.isNaN(layout.bits)) throw new NotJudged("samples of unequal size");
  const [tileDepth, tileHeight, tileWidth] = layout.tile, tiled = tileWidth > 0, rows = tiled ? tileHeight : layout.rows;
  if (!(rows >= 1) || Number.isNaN(tileDepth)) refuse();
  const colors = layout.planar === 1 ? Math.max(samples, 1) : 1, down = Math.ceil(height / rows), across = tiled ? Math.ceil(width / tileWidth) : 1;
  const total = down * across * (layout.planar === 2 && samples > 1 ? samples : 1);
  // The library fills the pieces that are not in the file, but for a single one it needs a size.
  if (total === 1 && !counts.length) refuse();
  for (let index = 0; index < Math.min(total, offsets.length, counts.length); index++) {
    const offset = offsets[index], count = counts[index];
    if (offset <= 0 || count <= 0) continue;
    if (count > 2 ** 32) throw new NotJudged("the size of a strip");
    const held = Math.min(count, end - offset), rowsHere = Math.min(rows, height - Math.floor(index / across) % down * rows);
    if (held <= 0) refuse();
    if (compression === 1) {
      const wanted = tiled ? rows * rowBytes(tileWidth * colors) : rowsHere * rowBytes(width * colors);
      // A tile at the edge may hold only what is inside the image.
      const inside = tiled ? [Math.min(tileWidth, width - index % across * tileWidth), tileWidth] : [];
      if (held < wanted && !inside.some(columns => held === rowsHere * rowBytes(columns * colors))) refuse();
    } else if (held < count) {
      // Compressed data that runs past the end of the file is accepted when what is there is complete.
      if (tiled || compression !== 5 && !DEFLATE.includes(compression)) throw new NotJudged("compressed data past the end");
      const size = rowsHere * rowBytes(width * colors), open = await unpack(tiff, offset, held, compression, size, true);
      if (open.length < size) refuse();
    }
  }
}

/** Registration's judgement of one file, in the form of `POST /v1/intake/inspect`. An image without a shape: not judged. */
export async function inspectInBrowser(file: Blob, kind: IntakeKind): Promise<Inspection> {
  const none = {shape: null, channel_names: null, thumbnail_png: null};
  try {
    const tiff = await Tiff.open(file);
    try {
      const {plane, shape, names} = await readImage(tiff, kind === "display-rgb", kind === "ome");
      return {role: "image", code: null, shape, channel_names: kind === "ome" ? names : null, thumbnail_png: await thumbnail(tiff, plane, false)};
    } catch (error) {
      if (kind === "ome" || !(error instanceof BitDepth)) throw error;
      const {image: {pages: [page], shape, axes}, ome} = error;
      if (page.type !== "uint32" && page.type !== "int32") throw error;
      if (ome) throw new NotJudged("an OME label image");
      const shown = page.type === "uint32" && axes === "YX" && page.samples === 1 && Math.max(...shape) <= MAX_SIDE;
      return {...none, role: "label", code: error.message, shape, thumbnail_png: shown ? await labelThumbnail(tiff, page) : null};
    }
  } catch (error) {
    if (error instanceof NotJudged) return {...none, role: "image", code: null};
    if (!(error instanceof Refused)) throw error;
    return {...none, role: "unreadable", code: kind === "ome" ? OME : error.message};
  }
}

// ---- The thumbnail -------------------------------------------------------------------------------------------------

/** A label image's marked pixels in white, when registration's reader of label images accepts the file. */
async function labelThumbnail(tiff: Tiff, page: Page): Promise<string | null> {
  try {
    if (await tiff.count() !== 1 || !await tiff.complete(page)) return null;
    await checkPixels(tiff, page, page, true);
  } catch {return null;}
  return thumbnail(tiff, {page, layout: page, rgb: false}, true);
}

/** Every n-th pixel, minimum to maximum, as registration's preview shows it. Display only: null when the pixels are in a form
 * this reader does not open (tiles, other compressions, packed bits) or are broken; the judgement stays. */
async function thumbnail(tiff: Tiff, {page, layout, rgb}: Plane, label: boolean): Promise<string | null> {
  const {width, height, samples, compression, predictor, bits} = layout;
  if (![1, 5, ...DEFLATE].includes(compression) || ![1, 2].includes(predictor) || ![8, 16, 32].includes(bits)) return null;
  if (layout.tile[2] > 0 || layout.fillOrder !== 1 || layout.tags.has(42113)) return null; // The last names a value for missing strips.
  try {
    const {offsets, counts} = await tiff.pieces(page), contiguous = await tiff.inOnePiece(layout), {little} = tiff;
    // A strip with an address but no bytes: what stands behind it is read in another way than here.
    if (!contiguous && offsets.some((offset, index) => offset > 0 && counts[index] <= 0)) return null;
    const step = Math.max(1, Math.ceil(Math.max(width, height) / THUMBNAIL_SIDE)), across = Math.ceil(width / step), down = Math.ceil(height / step);
    const values = new Float64Array(across * down), mask = bits === 32 ? 0xffffffff : 2 ** bits - 1, bytes = bits / 8;
    const together = layout.planar === 1 ? Math.max(samples, 1) : 1, line = width * together * bytes;
    const rows = layout.rows, strips = Math.ceil(height / rows);
    let open = new Uint8Array(0), opened = -1;
    /** One row of a plane of samples; null when it is not in the file (the library fills it with zeros). */
    const row = async (y: number, plane: number): Promise<DataView | null> => {
      if (contiguous) return tiff.read(offsets[0] + (plane * height + y) * line, line, 1 << 20);
      const index = plane * strips + Math.floor(y / rows), inside = y % rows * line;
      if (!(offsets[index] > 0 && counts[index] > 0)) return null;
      if (compression === 1) return tiff.read(offsets[index] + inside, line, 1 << 20);
      if (opened !== index) {
        const size = Math.min(rows, height - Math.floor(y / rows) * rows) * line;
        open = await unpack(tiff, offsets[index], Math.min(counts[index], tiff.file.size - offsets[index]), compression, size);
        if (open.length < size) refuse();
        opened = index;
      }
      return new DataView(open.buffer, open.byteOffset + inside, line);
    };
    for (const plane of rgb && layout.planar !== 1 ? [0, 1, 2] : [0]) {
      for (let y = 0; y < down; y++) {
        const view = await row(y * step, plane);
        if (!view) continue;
        if (view.byteLength < line) return null;
        const value = (at: number) => bits === 8 ? view.getUint8(at) : bits === 16 ? view.getUint16(at * 2, little) : view.getUint32(at * 4, little);
        for (const color of rgb && layout.planar === 1 ? [0, 1, 2] : [0]) {
          const show = (x: number, shown: number) => {const at = y * across + x;if (shown > values[at]) values[at] = shown;};
          if (predictor === 1) for (let x = 0; x < across; x++) show(x, value(x * step * together + color));
          else for (let x = 0, sum = 0; x < width; x++) {
            sum = (sum + value(x * together + color) & mask) >>> 0;
            if (x % step === 0) show(x / step, sum);
          }
        }
        await pause();
      }
    }
    let low = Infinity, high = -Infinity;
    for (const value of values) {if (value < low) low = value;if (value > high) high = value;}
    const shade = (value: number) => label ? value > 0 ? 255 : 0 : Math.trunc((value - low) / Math.max(high - low, 1) * 255);
    return await png(across, down, Uint8Array.from(values, shade));
  } catch {return null;}
}

let workUntil = 0;
/** Lets the page draw and answer after 8 ms of work, for all files being judged together. */
async function pause(): Promise<void> {
  if (performance.now() < workUntil) return;
  await new Promise<void>(resolve => {
    const {port1, port2} = new MessageChannel();
    port1.onmessage = () => {port1.close();resolve();};
    port2.postMessage(null);
  });
  workUntil = performance.now() + 8;
}

/** At most `size` bytes of a compressed strip, however much it would unpack to. `complete`: also reads it to its end, to
 * see whether something is missing there. */
async function unpack(tiff: Tiff, offset: number, count: number, compression: number, size: number, complete = false) {
  // Neither compression makes data more than half again as long, so what lies beyond is never needed.
  const packed = tiff.file.slice(offset, offset + Math.min(count, size * 2 + 65536));
  if (compression === 5) return unpackLzw(new Uint8Array(await packed.arrayBuffer()), size);
  const out = new Uint8Array(size), reader = packed.stream().pipeThrough(new DecompressionStream("deflate")).getReader();
  let written = 0;
  try {
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      out.set(value.subarray(0, size - written), written);
      written = Math.min(size, written + value.length);
      if (written === size && !complete) break;
      await pause();
    }
  } catch (error) {
    // All of the strip came, and then something else: a broken end, or other data behind a complete one.
    if (complete && written === size) throw new NotJudged("the end of compressed data");
    if (!complete) throw error;
  } finally {void reader.cancel().catch(() => undefined);}
  return out.subarray(0, written);
}

/** TIFF's LZW. Every code stands for bytes written before: the previous code's and one more. */
async function unpackLzw(packed: Uint8Array, size: number): Promise<Uint8Array<ArrayBuffer>> {
  const out = new Uint8Array(size), from = new Uint32Array(4096), lengths = new Uint16Array(4096);
  let at = 0, buffer = 0, bits = 0, width = 9, next = 258, previous = -1, written = 0, pauseAt = 1 << 18;
  if (packed.length && packed[0] !== 0x80) return refuse(); // It begins with the code that empties the table.
  while (written < size) {
    while (bits < width) {
      if (at === packed.length) return out.subarray(0, written);
      buffer = buffer << 8 | packed[at++];bits += 8;
    }
    bits -= width;
    const code = buffer >>> bits & (1 << width) - 1, start = written;
    if (code === 256) {width = 9;next = 258;previous = -1;continue;}
    if (code === 257) break;
    if (code < 256) out[written++] = code;
    else {
      if (previous < 0 || code > next) refuse();
      // The code being made now ends with the first byte of this very copy.
      const source = code === next ? previous : from[code], end = Math.min(size, written + (code === next ? start - previous + 1 : lengths[code]));
      for (let read = source; written < end; read++) out[written++] = out[read];
    }
    if (previous >= 0 && next < 4096) {
      from[next] = previous;lengths[next] = start - previous + 1;next++;
      if (next === (1 << width) - 1 && width < 12) width++;
    }
    previous = start;
    if (written > pauseAt) {pauseAt = written + (1 << 18);await pause();}
  }
  return out.subarray(0, written);
}

const CRC = Uint32Array.from({length: 256}, (_, index) => {
  let value = index;
  for (let bit = 0; bit < 8; bit++) value = value & 1 ? value >>> 1 ^ 0xedb88320 : value >>> 1;
  return value;
});
/** A gray PNG in base64. */
async function png(width: number, height: number, gray: Uint8Array): Promise<string> {
  const lines = new Uint8Array((width + 1) * height);
  for (let y = 0; y < height; y++) lines.set(gray.subarray(y * width, (y + 1) * width), y * (width + 1) + 1);
  const packed = new Uint8Array(await new Response(new Blob([lines]).stream().pipeThrough(new CompressionStream("deflate"))).arrayBuffer());
  const chunk = (name: string, data: Uint8Array) => {
    const part = new Uint8Array(data.length + 12), view = new DataView(part.buffer);
    view.setUint32(0, data.length);
    part.set([...name].map(letter => letter.charCodeAt(0)), 4);part.set(data, 8);
    let sum = 0xffffffff;
    for (const byte of part.subarray(4, data.length + 8)) sum = CRC[(sum ^ byte) & 255] ^ sum >>> 8;
    view.setUint32(data.length + 8, ~sum >>> 0);
    return part;
  };
  const size = new DataView(new ArrayBuffer(13));
  size.setUint32(0, width);size.setUint32(4, height);size.setUint8(8, 8);
  let text = "\x89PNG\r\n\x1a\n";
  for (const part of [chunk("IHDR", new Uint8Array(size.buffer)), chunk("IDAT", packed), chunk("IEND", new Uint8Array(0))]) {
    for (const byte of part) text += String.fromCharCode(byte);
  }
  return btoa(text);
}
