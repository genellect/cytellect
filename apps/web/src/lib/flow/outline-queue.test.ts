import {describe, expect, it} from "vitest";
import type {SavedResult} from "../workspace/api-adapter";
import type {EditOutcome, EditPlan} from "../workspace/use-workspace-runtime";
import type {OutlineStep} from "./outline-steps";
import {corrected} from "./outline-steps";
import {createOutlineQueue, outlinesOf, type Unsaved} from "./outline-queue";
import {draftsOf} from "./outline-drafts";

const box = (x: number) => [[x, 0], [x + 4, 0], [x + 4, 4], [x, 4]] as [number, number][];
const made = (revision: string, ids: readonly number[]) => ({revision, field: "f", rows: ids.map(region_id => ({region_id})), masks: {regions: ids.map(id => ({id, points: box(id * 10)})), metadata: {mask_revision_id: revision}}}) as unknown as SavedResult;
const settled = () => new Promise(resolve => setTimeout(resolve, 0));
/** A service that answers when the test says so, and keeps the revisions that it made. */
function service(ids: readonly number[] = [1, 2, 3, 4, 5], from = 0) {
  const all = new Map([["r0", made("r0", ids)]]), asked: EditPlan[] = [], answers: Array<(value?: EditOutcome) => void> = [];
  let now = "r0", count = from, bad: (step: EditPlan["steps"][number]) => boolean = () => false;
  const kept: Unsaved[][] = [];
  const queue = createOutlineQueue({wait: async () => {}, keep: left => {kept.push(left);}, save: async (_field, plan, sent) => {
    await Promise.resolve();
    const own = plan(all.get(now)!);
    if (!own) return {moved: true};
    if (!own.steps.length && own.from === now) return {saved: all.get(now)!};
    asked.push(own);
    const name = own.steps.length ? `r${++count}` : own.from;
    if (own.steps.length) sent(name);
    const answer = await new Promise<EditOutcome | undefined>(resolve => {answers.push(resolve);});
    if (answer) return answer;
    if (own.steps.some(bad)) return {refused: "編集を保存できませんでした。ほかの領域と重なっています。重ならないように描いてください。"};
    if (own.steps.length) all.set(name, made(name, [...new Set(corrected(outlinesOf(all.get(own.from)!), own.steps as OutlineStep[]).map(({id}) => id))]));
    now = name;return {saved: all.get(name)!};
  }});
  const step = (operation: OutlineStep["operation"], own: number[] = [], polygon = box(90)): OutlineStep => ({key: `${operation} ${own.join()} ${polygon[0][0]}`, operation, ids: own, polygon: operation === "delete" || operation === "merge" ? [] : polygon});
  return {queue, asked, kept, all, step, now: () => all.get(now)!, elsewhere: (revision: string, left: number[]) => {all.set(revision, made(revision, left));now = revision;}, refuse: (own: typeof bad) => {bad = own;},
    correct: (own: OutlineStep) => queue.correct("f", all.get(now)!, own), undo: (key: string) => queue.undo("f", key, now), shown: () => [...new Set(queue.shown("f", all.get(now)!).map(({id}) => id))],
    answer: async (value?: EditOutcome) => {await settled();answers.shift()!(value);await settled();},
    finish: async () => {for (let turn = 0; turn < 40 && queue.getSnapshot().unsaved; turn++) {await settled();answers.shift()?.();}await settled();}};
}

describe("corrections of outlines", () => {
  it("are seen at once, the first is saved right away and those that come meanwhile together", async () => {
    const own = service(), del = (id: number) => own.correct(own.step("delete", [id]));
    del(1);expect(own.shown()).toEqual([2, 3, 4, 5]);await settled();
    del(2);del(3);own.correct(own.step("add"));expect(own.shown()).toEqual([4, 5, 6]);expect(own.queue.getSnapshot().unsaved).toBe(4);
    await own.answer();
    // Those of the first request are saved, what is seen does not change.
    expect(own.now().revision).toBe("r1");expect(own.shown()).toEqual([4, 5, 6]);
    await own.answer();
    expect(own.asked.map(({from, steps}) => [from, steps.length])).toEqual([["r0", 1], ["r1", 3]]);
    expect(own.shown()).toEqual([4, 5, 6]);expect(own.now().masks.regions.map(({id}) => id)).toEqual([4, 5, 6]);expect(own.queue.getSnapshot()).toEqual({unsaved: 0, offline: false, notes: []});
    await own.queue.idle();
  });

  it("are taken back one at a time while they are saved, and out of the middle of what was saved together", async () => {
    const own = service(), steps = [1, 2, 3].map(id => own.step("delete", [id]));
    for (const step of steps) own.correct(step);
    await settled();expect(own.asked[0].steps).toHaveLength(3);
    expect(own.undo(steps[2].key)).toBe(true);expect(own.shown()).toEqual([3, 4, 5]);
    await own.answer();expect(own.shown()).toEqual([3, 4, 5]);
    await own.finish();
    expect(own.asked[1]).toMatchObject({from: "r0", steps: steps.slice(0, 2)});expect(own.now().masks.regions.map(({id}) => id)).toEqual([3, 4, 5]);
    expect(own.undo(steps[1].key)).toBe(true);await own.finish();expect(own.undo(steps[0].key)).toBe(true);expect(own.shown()).toEqual([1, 2, 3, 4, 5]);await own.finish();
    // Without any of them the first outlines are used again; nothing is measured for it.
    expect(own.asked.at(-1)).toEqual({from: "r0", steps: []});expect(own.now().revision).toBe("r0");
    expect(own.undo(steps[0].key)).toBe(false);
  });

  it("the one that cannot be saved comes back alone, with one sentence", async () => {
    const own = service([1, 2, 3, 4, 5, 6, 7]);own.refuse(({operation}) => operation === "add");
    own.correct(own.step("delete", [1]));await settled();
    for (const step of [own.step("delete", [2]), own.step("delete", [3]), own.step("add", [], box(40)), own.step("replace", [8]), own.step("delete", [5])]) own.correct(step);
    expect(own.shown()).toEqual([4, 6, 7, 8]);
    await own.finish();
    expect(own.shown()).toEqual([4, 6, 7]);expect(own.now().masks.regions.map(({id}) => id)).toEqual([4, 6, 7]);
    expect(own.queue.getSnapshot().notes).toEqual(["描いた輪郭を保存できなかったので、元に戻した。ほかの領域と重なっています。それを使った修正 1 件も戻した。"]);
    own.queue.read();expect(own.queue.getSnapshot().notes).toEqual([]);
  });

  it("are not put on outlines that were changed elsewhere, and none is lost without a word", async () => {
    const own = service();own.correct(own.step("delete", [1]));await own.finish();
    own.elsewhere("theirs", [2, 3]);
    // Nothing waits here: what is there now is seen, and the step of before has nothing to take back.
    expect(own.shown()).toEqual([2, 3]);expect(own.undo("delete 1 90")).toBe(false);
    own.correct(own.step("delete", [2]));await own.finish();expect(own.shown()).toEqual([3]);
    own.correct(own.step("delete", [3]));own.elsewhere("again", [2, 3, 9]);await settled();
    expect(own.shown()).toEqual([2, 3, 9]);expect(own.queue.getSnapshot()).toMatchObject({unsaved: 0, notes: [expect.stringContaining("別の画面で変わっていた")]});
  });

  it("wait for the connection, and know those again that were saved although no answer came", async () => {
    const own = service();own.correct(own.step("delete", [1]));await settled();
    own.elsewhere("r1", [2, 3, 4, 5]);await own.answer({lost: true});
    expect(own.shown()).toEqual([2, 3, 4, 5]);await own.finish();
    expect(own.queue.getSnapshot()).toEqual({unsaved: 0, offline: false, notes: []});expect(own.asked).toHaveLength(1);
    own.correct(own.step("delete", [2]));await own.answer({lost: true});expect(own.queue.getSnapshot()).toMatchObject({unsaved: 1, offline: true});expect(own.shown()).toEqual([3, 4, 5]);
    await own.finish();expect(own.queue.getSnapshot().offline).toBe(false);expect(own.now().masks.regions.map(({id}) => id)).toEqual([3, 4, 5]);
  });

  it("are saved when the page is loaded again before they were", async () => {
    const first = service(), steps = [1, 2, 3].map(id => first.step("delete", [id]));
    first.correct(steps[0]);await settled();first.correct(steps[1]);first.correct(steps[2]);await first.answer();
    const left = JSON.parse(JSON.stringify(first.kept.at(-1)!)) as Unsaved[], next = service([1, 2, 3, 4, 5], 10);
    next.elsewhere("r1", [2, 3, 4, 5]);next.queue.resume(left);
    expect(next.shown()).toEqual([4, 5]);await next.finish();
    expect(next.asked).toMatchObject([{from: "r1", steps: steps.slice(1)}]);expect(next.now().masks.regions.map(({id}) => id)).toEqual([4, 5]);expect(next.kept.at(-1)).toEqual([]);
  });
});

it("keeps what is unsaved in the tab until it is saved, and does without where nothing can be kept", () => {
  const all = new Map<string, string>(), storage = {getItem: (key: string) => all.get(key) ?? null, setItem: (key: string, value: string) => {all.set(key, value);}, removeItem: (key: string) => {all.delete(key);}} as unknown as Storage;
  const left = [{field: "f", at: "r0", ids: [1], steps: [], saved: []}];
  draftsOf("w", storage).keep(left);expect(draftsOf("w", storage).left()).toEqual(left);expect(draftsOf("other", storage).left()).toEqual([]);
  draftsOf("w", storage).keep([]);expect(all.size).toBe(0);
  const none = draftsOf("w", {getItem: () => {throw new Error();}, setItem: () => {throw new Error();}} as unknown as Storage);none.keep(left);expect(none.left()).toEqual([]);
});
