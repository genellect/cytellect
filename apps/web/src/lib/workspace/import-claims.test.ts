import {describe, expect, it} from "vitest";
import {browserClaims} from "./import-claims";

/** The locks of a browser, as far as they are used: one holder for each name, until the promise of its callback ends. */
function browser() {
  const held = new Set<string>();
  return {
    request: async (name: string, options: {ifAvailable: boolean}, run: (lock: {name: string} | null) => Promise<void> | undefined) => {
      expect(options).toEqual({ifAvailable: true});
      if (held.has(name)) {await run(null);return;}
      held.add(name);try {await run({name});} finally {held.delete(name);}
    },
    query: async () => ({held: [...held, "another program"].map(name => ({name}))}),
  } as unknown as LockManager;
}
const settled = () => new Promise(resolve => setTimeout(resolve));

describe("the windows of one browser", () => {
  it("tell each other which import they take care of", async () => {
    const locks = browser(), one = browserClaims(locks), other = browserClaims(locks);
    expect(await one.take("i1")).toBe(true);expect(await one.take("i1")).toBe(true);expect(await other.take("i1")).toBe(false);expect(await other.take("i2")).toBe(true);
    expect(await one.others()).toEqual(new Set(["i2"]));expect(await other.others()).toEqual(new Set(["i1"]));
    one.leave("i1");await settled();expect(await other.others()).toEqual(new Set());expect(await other.take("i1")).toBe(true);
  });
  it("know after their page was loaded again what they had not brought to its end", async () => {
    let kept: string | null = null;const memory = {read: () => kept, write: (text: string) => {kept = text;}}, first = browserClaims(browser(), memory);
    await first.take("i1");await first.take("i2");first.leave("i2");expect(first.before("i1")).toBe(false);
    const next = browserClaims(browser(), memory);
    expect([next.before("i1"), next.before("i2"), next.before("i3")]).toEqual([true, false, false]);
    next.leave("i1");expect(next.before("i1")).toBe(false);expect(browserClaims(browser(), memory).before("i1")).toBe(false);
  });
  it("go on without a word where the browser has no locks, or cannot tell", async () => {
    const none = browserClaims(null);expect(await none.take("i1")).toBe(true);none.leave("i1");expect(await none.others()).toEqual(new Set());
    const broken = browserClaims({request: async () => {throw new Error("InvalidStateError");}, query: async () => {throw new Error("InvalidStateError");}} as unknown as LockManager);
    expect(await broken.take("i1")).toBe(true);expect(await broken.others()).toEqual(new Set());
  });
});
