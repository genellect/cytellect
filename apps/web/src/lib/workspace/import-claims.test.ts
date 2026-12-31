import {afterEach, describe, expect, it, vi} from "vitest";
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

afterEach(() => {vi.useRealTimers();});
describe("the windows of one browser", () => {
  it("tell each other which import they take care of", async () => {
    const locks = browser(), one = browserClaims(locks), other = browserClaims(locks);
    expect(await one.take("i1")).toBe(true);expect(await one.take("i1")).toBe(true);expect(await other.take("i1")).toBe(false);expect(await other.take("i2")).toBe(true);
    expect(await one.others()).toEqual(new Set(["i2"]));expect(await other.others()).toEqual(new Set(["i1"]));
    one.leave("i1");await settled();expect(await other.others()).toEqual(new Set());expect(await other.take("i1")).toBe(true);
  });
  it("ask the browser once, however late it answers: no window takes its own import for that of another one", async () => {
    const locks = browser(), open: Array<() => void> = [];
    // The browser takes its time over every request, and answers a second one with the lock that the first one holds.
    const slow = {query: locks.query.bind(locks), request: async (...given: Parameters<LockManager["request"]>) => {await new Promise<void>(done => {open.push(done);});return (locks.request as (...given: unknown[]) => Promise<unknown>)(...given);}} as unknown as LockManager;
    const one = browserClaims(slow), answer = async () => {for (const go of open.splice(0)) go();await settled();};
    const twice = [one.take("i1"), one.take("i1")], others = one.others();await settled();await answer();
    expect(await Promise.all(twice)).toEqual([true, true]);expect(await others).toEqual(new Set());
    // Left before the answer, it is not held: another window can take it. Taken again before it, it is.
    one.leave("i1");const left = one.take("i2");one.leave("i2");const again = one.take("i3");one.leave("i3");const kept = one.take("i3");
    await settled();await answer();await Promise.all([left, again, kept]);await settled();
    expect(((await locks.query()).held ?? []).map(({name}) => name)).toEqual(["cytellect.import.i3", "another program"]);
  });
  it("wait some seconds for a browser that never answers, and go on as where it has no locks", async () => {
    vi.useFakeTimers();
    const silent = browserClaims({request: () => new Promise(() => {/* never */}), query: () => new Promise(() => {/* never */})} as unknown as LockManager), told: unknown[] = [];
    void silent.take("i1").then(value => told.push(value));void silent.others().then(value => told.push(value));
    await vi.advanceTimersByTimeAsync(4000);expect(told).toEqual([]);await vi.advanceTimersByTimeAsync(7000);expect(told).toEqual([true, new Set()]);
    // It is asked once: the next step does not wait again.
    expect(await silent.take("i1")).toBe(true);
  });
  /** A browser that takes `delay` ms over every request. */
  const slowly = (locks: LockManager, delay: () => number) => ({query: locks.query.bind(locks), request: async (...given: unknown[]) => {
    await new Promise(done => setTimeout(done, delay()));return (locks.request as (...given: unknown[]) => Promise<unknown>)(...given);}}) as unknown as LockManager;
  it.each([[3, 830], [5, 828], [20, 479]])("leave an import to the window that has it, however long that takes and however often they ask (answers after %i ms)", async (delay, meets) => {
    vi.useFakeTimers();
    const locks = browser();expect(await browserClaims(locks).take("i1")).toBe(true);
    // As imports.ts asks: again and again, 0.4 to 1 s after each answer, for two minutes. One of them asks again just when 5 s are over.
    const windows = [meets, ...Array.from({length: 12}, (_, at) => 400 + at * 50)].map(wait => ({claims: browserClaims(slowly(locks, () => delay)), wait, taken: 0, asked: 0}));
    let over = false;
    for (const own of windows) void (async () => {while (!over) {own.asked++;if (await own.claims.take("i1")) own.taken++;await new Promise(done => setTimeout(done, own.wait));}})();
    await vi.advanceTimersByTimeAsync(120_000);over = true;
    expect(Math.min(...windows.map(({asked}) => asked))).toBeGreaterThan(100);expect(windows.filter(({taken}) => taken).map(({wait}) => wait)).toEqual([]);
    for (const {claims} of windows.slice(0, 3)) {const others = claims.others();await vi.advanceTimersByTimeAsync(30);expect(await others).toEqual(new Set(["i1"]));}
  });
  it("find the window that has an import when the browser says so after all", async () => {
    vi.useFakeTimers();
    const locks = browser();await browserClaims(locks).take("i1");
    const late = browserClaims(slowly(locks, () => 8000)), told: boolean[] = [];
    void late.take("i1").then(value => told.push(value));await vi.advanceTimersByTimeAsync(5000);expect(told).toEqual([true]);
    await vi.advanceTimersByTimeAsync(3000);expect(await late.others()).toEqual(new Set(["i1"]));
  });
  it("keep a lock that the browser gives after all, whatever it says to a later question of the same window", async () => {
    vi.useFakeTimers();
    const locks = browser(), delays = [8000, 4000], one = browserClaims(slowly(locks, () => delays.shift() ?? 1));
    void one.take("i1");await vi.advanceTimersByTimeAsync(5000);
    // Left and taken again: the first question is answered with the lock, and the second one, which is refused, finds that.
    one.leave("i1");const again = one.take("i1");await vi.advanceTimersByTimeAsync(4000);
    expect(await again).toBe(true);expect(await one.others()).toEqual(new Set());expect(await browserClaims(locks).take("i1")).toBe(false);
    one.leave("i1");await vi.advanceTimersByTimeAsync(1);expect(await browserClaims(locks).take("i1")).toBe(true);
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
