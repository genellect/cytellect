import {createHash} from "node:crypto";
import {afterEach, expect, it, vi} from "vitest";
import {BLOCK, blocksOf} from "./file-content";

const sha256 = (content: Uint8Array) => createHash("sha256").update(content).digest();
/** A file, and what is read of it. */
function given(content: Uint8Array<ArrayBuffer>) {
  const reads: number[] = [];
  return {reads, size: content.length, read: async (from: number, to: number) => {reads.push(from / BLOCK);return content.slice(from, to).buffer;}};
}
/** No block is like another one. */
const bytes = (length: number) => {const content = new Uint8Array(length);for (let at = 0; at < length; at++) content[at] = at % 251;return content;};
afterEach(() => {vi.unstubAllGlobals();});

it("is the SHA-256 of a file; of one of more than 16 MiB, that of the SHA-256s of its blocks", async () => {
  for (const size of [0, 1, BLOCK]) {
    const content = new Uint8Array(size).fill(7), file = given(content);
    expect(await blocksOf().content(size, file.read)).toBe(sha256(content).toString("hex"));expect(file.reads).toEqual([0]);
  }
  const content = bytes(2 * BLOCK + 3), file = given(content);
  expect(await blocksOf().content(file.size, file.read)).toBe(sha256(Buffer.concat([0, 1, 2].map(at => sha256(content.slice(at * BLOCK, (at + 1) * BLOCK))))).toString("hex"));
  const other = content.slice();other[BLOCK + 1] ^= 1;
  expect(await blocksOf().content(file.size, given(other).read)).not.toBe(await blocksOf().content(file.size, file.read));
});
it("does not read again what was read to be sent", async () => {
  const content = bytes(2 * BLOCK + 3), file = given(content), hashes = blocksOf();
  await hashes.take(content.slice(BLOCK, 2 * BLOCK).buffer, BLOCK, file.size);await hashes.take(content.slice(2 * BLOCK).buffer, 2 * BLOCK, file.size);
  // (Half a block says nothing of the whole one.)
  await hashes.take(content.slice(0, 100).buffer, 0, file.size);
  expect(await hashes.content(file.size, file.read)).toBe(await blocksOf().content(file.size, given(content).read));expect(file.reads).toEqual([0]);
});
it("is not known where the browser cannot hash", async () => {
  vi.stubGlobal("crypto", {});
  expect(await blocksOf().content(1, given(new Uint8Array(1)).read)).toBeNull();
});
