/**
 * What a file holds, whatever it is called: by it a file that is chosen again is known to have arrived already. It is the SHA-256 of the file.
 * Of one of more than 16 MiB, which no browser hashes without holding all of it, it is that of the SHA-256s of its blocks
 * (services/api/src/cytellect_api/views.py, `Content`).
 */
export const BLOCK = 16 * 1024 ** 2;
/** Null where the browser cannot hash, as on a page without HTTPS: a file is known by its path, size and time of change alone then. */
const subtle = () => globalThis.crypto?.subtle as SubtleCrypto | undefined;
const sha256 = async (content: BufferSource) => new Uint8Array(await subtle()!.digest("SHA-256", content));

/** Reads a part of a file. */
export type Read = (from: number, to: number) => Promise<ArrayBuffer>;
/** The hashes of the blocks of one file, as it is read for whatever reason. */
export function blocksOf() {
  const known = new Map<number, Uint8Array>();
  return {
    /** These bytes of the file were read, from `at` on. */
    async take(content: ArrayBuffer, at: number, size: number): Promise<void> {
      if (!subtle() || at % BLOCK) return;
      for (let from = 0; from < content.byteLength || !size; from += BLOCK) {
        const block = content.slice(from, from + BLOCK);
        if (block.byteLength === BLOCK || at + from + block.byteLength === size) known.set((at + from) / BLOCK, await sha256(block));
        if (!size) return;
      }
    },
    /** What the file holds. The blocks that nobody has read yet are read now. */
    async content(size: number, read: Read): Promise<string | null> {
      if (!subtle()) return null;
      const count = Math.max(1, Math.ceil(size / BLOCK));
      for (let number = 0; number < count; number++) if (!known.has(number)) await this.take(await read(number * BLOCK, (number + 1) * BLOCK), number * BLOCK, size);
      const all = Array.from({length: count}, (_, number) => known.get(number)!);
      const whole = count === 1 ? all[0] : await sha256(new Uint8Array(all.flatMap(hash => [...hash])));
      return [...whole].map(byte => byte.toString(16).padStart(2, "0")).join("");
    },
  };
}
