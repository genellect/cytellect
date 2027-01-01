import {isPartial} from "../workspace/result-regions";
import type {SavedResult} from "../workspace/api-adapter";
import type {EditOutcome, EditPlan} from "../workspace/use-workspace-runtime";
import {corrected, withoutStep, type Contour, type Outlines, type OutlineStep} from "./outline-steps";

/** Outlines that the service holds: what it saved after these corrections. Until it is known that they were saved, `asked` is what was asked for:
 * these steps on top of `from`. Asked for again under the same number it is the same one. `out`: the request is on its way. */
interface Saved {revision: string; keys: string[]; outlines: Outlines | null; asked?: {from: string; steps: OutlineStep[]; out?: boolean}}
interface Line {
  /** All corrections that are seen, in their order; saved or not. */
  steps: OutlineStep[];
  /** The regions that there were before the first of them. */
  ids: readonly number[];
  /** The outlines before the first of them, then those that were saved since. */
  saved: Saved[];
  /** What the image has now, as far as this screen knows. */
  at: string;
  /** What was asked for last, while it is not known what became of it: the service uses it as soon as it is measured. */
  wish?: string;
}
/** What is left to be done, for the page when it is loaded again. */
export interface Unsaved {field: string; at: string; ids: readonly number[]; steps: OutlineStep[]; wish?: string; saved: Array<Omit<Saved, "outlines">>}

export interface Correcting {
  /** Corrections that are seen and not saved yet: the figure does not know them. */
  unsaved: number;
  /** The service does not answer: they are kept, and saved when it does. */
  offline: boolean;
  /** What could not be saved, said once. */
  notes: readonly string[];
}
export interface QueueNeeds {
  /** Saves corrections of an image, after everything else that is under way. `sent`: they are on their way in this moment. */
  save: (field: string, plan: (now: SavedResult) => EditPlan | null, sent: () => void) => Promise<EditOutcome | {gone: true}>;
  keep: (left: Unsaved[]) => void;
  wait?: (ms: number) => Promise<void>;
  /** The number of the next revision. */
  name?: () => string;
}
/** So many characters go out while the page is closed: browsers let 64 KB of all requests together outlive it. */
const LAST = 60_000;
/** So many earlier revisions are named to the service at most. */
const KNOWN = 200;
/** As many go into one request at most. */
const TOGETHER = 100;
/** So often a request is sent again that the service could not do, before its corrections are taken back. */
const TRIES = 3;
/** So many saved outlines of an image are held, beside the first ones: a step back needs no more of them. */
const HELD = 8;
const DONE = {delete: "消した核", add: "描いた輪郭", replace: "描き直した輪郭", split: "分けた核", merge: "つないだ核"} as const;

export const outlinesOf = ({masks, rows}: SavedResult): Outlines => ({contours: masks.regions, ids: [...new Set([...masks.regions.map(({id}) => id), ...rows.map(({region_id}) => Number(region_id))])]});
/** Of an image that is not in view only the number of its regions is known: what was held of it stays. */
const outlinesIn = (result: SavedResult, held: Outlines | null) => isPartial(result) ? held : outlinesOf(result);
const leads = (keys: readonly string[], steps: readonly OutlineStep[]) => keys.length <= steps.length && keys.every((key, at) => steps[at].key === key);
/** One short reason, where there is one that helps. */
const reasonOf = (text: string) => {const [first] = text.replace(/^編集を保存できませんでした。/, "").split("。");return !first || first.startsWith("もう一度保存") ? "" : `${first}。`;};

/**
 * The corrections of outlines. What the researcher does is seen at once and saved behind it: the first one right away, and what comes
 * meanwhile together, in one request. A step back takes one of them away, saved or not: what is saved is always a revision that is known
 * and the corrections that come after it.
 */
export function createOutlineQueue({wait = ms => new Promise(resolve => setTimeout(resolve, ms)), name = () => crypto.randomUUID(), ...given}: Partial<QueueNeeds> = {}) {
  let {save = () => Promise.resolve({lost: true}), keep = () => {}}: Partial<QueueNeeds> = given;
  const lines = new Map<string, Line>(), listeners = new Set<() => void>(), idle: Array<() => void> = [], drawn = new Map<string, {of: Line; steps: OutlineStep[]; revision: string; contours: readonly Contour[]}>();
  let state: Correcting = {unsaved: 0, offline: false, notes: []}, running = false, failures = 0, together = TOGETHER;
  const now = (line: Line) => line.saved.find(({revision}) => revision === line.at)!;
  const best = (line: Line, usable: (own: Saved) => boolean) => line.saved.filter(own => usable(own) && leads(own.keys, line.steps)).reduce<Saved | null>((most, own) => !most || own.keys.length > most.keys.length ? own : most, null);
  /** How many steps lie between what is seen and what the image has, or may have once the last request is measured. */
  const left = (line: Line) => {const {keys} = now(line);let same = 0;while (same < keys.length && line.steps[same]?.key === keys[same]) same++;return Math.max(keys.length, line.steps.length) - same || (line.wish ? 1 : 0);};
  const sure = ({asked}: Saved) => !asked;
  /** What was asked for last and is still wanted. */
  const wished = (line: Line) => {const own = line.saved.find(({revision}) => revision === line.wish);return own?.asked && leads(own.keys, line.steps) ? own : null;};
  const further = (from: Saved, steps: OutlineStep[]): Saved => ({revision: name(), keys: [...from.keys, ...steps.map(({key}) => key)], outlines: null, asked: {from: from.revision, steps}});
  /** What is asked for next: what was asked for already, else the corrections that come after a revision that is known, or that one again. */
  const nextOf = (line: Line): Saved => {
    // The first outlines are always among them: without any correction one is back there.
    const from = best(line, sure)!, steps = line.steps.slice(from.keys.length, from.keys.length + together);
    return wished(line) ?? (steps.length ? further(from, steps) : from);
  };
  const planOf = (line: Line, {revision, asked}: Saved): EditPlan => ({from: asked?.from ?? revision, steps: asked?.steps ?? [], revision, over: line.saved.slice(-KNOWN).map(own => own.revision)});
  /** It is on its way in this moment, and counts from now on in the place of what was asked for before. */
  const goes = (line: Line, own: Saved) => {if (!line.saved.includes(own)) line.saved.push(own);if (own.asked) own.asked.out = true;line.wish = own.asked && own.revision;};
  const settled = (line: Line, own: Saved) => {delete own.asked;if (line.wish === own.revision) line.wish = undefined;};
  const publish = (next: Partial<Correcting> = {}) => {
    state = {...state, ...next, unsaved: [...lines.values()].reduce((sum, line) => sum + left(line), 0)};
    keep([...lines].flatMap(([field, line]) => left(line) ? [{field, at: line.at, ids: line.ids, steps: line.steps, ...line.wish ? {wish: line.wish} : {}, saved: line.saved.map(({revision, keys, asked}) => ({revision, keys, ...asked ? {asked: {from: asked.from, steps: asked.steps}} : {}}))}] : []));
    if (!state.unsaved) for (const done of idle.splice(0)) done();
    for (const listener of listeners) listener();
  };
  const say = (text: string) => ({notes: [...state.notes.filter(own => own !== text), text]});

  /** One request: the corrections of one image, or the way back to earlier outlines of it. */
  async function one(field: string, line: Line, tries: number): Promise<number> {
    let own: Saved | null = null;
    const outcome = await save(field, result => {
      const known = line.saved.find(({revision}) => revision === result.revision);
      if (!known || sure(known) && result.revision !== line.at) return null;
      settled(line, known);line.at = result.revision;known.outlines ??= outlinesIn(result, null);
      if (!left(line)) return {...planOf(line, known), over: []};
      own = nextOf(line);return planOf(line, own);
    }, () => {goes(line, own!);publish();});
    if (lines.get(field) !== line) return 0;
    const sent = own as Saved | null, asked = sent?.asked?.steps ?? [];
    if (sent?.asked) sent.asked.out = false;
    if ("saved" in outcome) {
      const {revision} = outcome.saved, known = line.saved.find(own => own.revision === revision)!, wanted = !line.wish || line.wish === revision;
      settled(line, known);known.outlines = outlinesIn(outcome.saved, known.outlines);
      // Something that was asked for after it counts instead, or what another window has done: the next turn sees that.
      if (outcome.unused) {publish({offline: false});return wanted ? 1 : 0;}
      line.at = revision;together = Math.min(TOGETHER, together * 2);
      for (const own of line.saved.slice(1, -HELD)) if (own !== known) own.outlines = null;
      publish({offline: false});return 0;
    }
    if ("gone" in outcome) {lines.delete(field);publish({offline: false});return 0;}
    if ("lost" in outcome) {publish({offline: true});return 1;}
    if ("moved" in outcome) {
      const many = left(line);
      lines.delete(field);publish({offline: false, ...say(`この画像の輪郭は、別の画面で変わっていたので、読み直した。ここでした修正${many > 1 ? ` ${many} 件` : ""}は入っていない`)});return 0;
    }
    if (outcome.again && tries < TRIES) return 1;
    line.saved = line.saved.filter(own => own !== sent || sure(own));
    if (line.wish === sent?.revision) line.wish = undefined;
    // One of several cannot be saved: fewer at a time, until it stands alone.
    if (asked.length > 1) {together = Math.floor(asked.length / 2);publish({offline: false});return 0;}
    together = TOGETHER;
    const [refused] = asked, before = line.steps.length;
    line.steps = refused ? withoutStep(line.ids, line.steps, refused.key) : line.steps.filter(({key}) => now(line).keys.includes(key));
    const more = before - line.steps.length - 1;
    publish({offline: false, ...say(`${refused ? DONE[refused.operation] : "輪郭の修正"}を保存できなかったので、元に戻した。${reasonOf(outcome.refused)}${more > 0 ? `それを使った修正 ${more} 件も戻した。` : ""}`)});return 0;
  }
  async function run() {
    if (running) return;
    running = true;failures = 0;
    for (let next; (next = [...lines].find(([, line]) => left(line)));) {
      failures = await one(...next, failures).catch(() => 1) ? failures + 1 : 0;
      if (failures) await wait(Math.min(15_000, 500 * 2 ** failures));
    }
    running = false;
  }
  const changed = () => {publish();void run();};
  return {
    /** The analysis that is open: how its corrections are saved, and kept until they are. */
    connect(needs: Partial<Pick<QueueNeeds, "save" | "keep">>) {save = needs.save ?? save;keep = needs.keep ?? keep;},
    subscribe(listener: () => void) {listeners.add(listener);return () => {listeners.delete(listener);};},
    getSnapshot: () => state,
    /** The outlines of an image as they are seen: those of the service with what is not saved yet. */
    shown(field: string, result: SavedResult): readonly Contour[] {
      const line = lines.get(field), known = line?.saved.find(({revision}) => revision === result.revision);
      if (!line || !known || !left(line)) return result.masks.regions;
      const before = drawn.get(field);
      if (before?.of === line && before.steps === line.steps && before.revision === result.revision) return before.contours;
      known.outlines ??= outlinesIn(result, null);
      const from = best(line, ({outlines}) => !!outlines), contours = from ? corrected(from.outlines!, line.steps.slice(from.keys.length)) : result.masks.regions;
      if (from) drawn.set(field, {of: line, steps: line.steps, revision: result.revision, contours});
      return contours;
    },
    /** A correction of the outlines that are seen now. */
    correct(field: string, result: SavedResult, step: OutlineStep) {
      let line = lines.get(field);
      // What the image has came from elsewhere: it begins anew with that.
      if (!line || !left(line) && line.at !== result.revision) {
        const outlines = outlinesOf(result);
        line = {steps: [], ids: outlines.ids, saved: [{revision: result.revision, keys: [], outlines}], at: result.revision};
        lines.set(field, line);
      }
      line.steps = [...line.steps, step];changed();
    },
    /** Takes a correction back, whether it is saved or not. False when nothing is left of it. */
    undo(field: string, key: string, revision: string | undefined): boolean {
      const line = lines.get(field);
      if (!line?.steps.some(own => own.key === key) || !left(line) && line.at !== revision) return false;
      line.steps = withoutStep(line.ids, line.steps, key);changed();return true;
    },
    /** Goes on with what was not saved before the page was loaded again. */
    resume(all: readonly Unsaved[]) {
      for (const {field, at, ids, steps, wish, saved} of all) if (!lines.has(field) && saved.some(({revision}) => revision === at)) lines.set(field, {steps, at, ids, wish, saved: saved.map(own => ({...own, outlines: null}))});
      if (all.length) changed();
    },
    /** What the outlines of an image began with: the same as long as nothing but corrections made here has changed them. */
    base(field: string, result: SavedResult): string {
      const line = lines.get(field);
      return line?.saved.some(({revision}) => revision === result.revision) && (left(line) || line.at === result.revision) ? line.saved[0].revision : result.revision;
    },
    /** The page may be closed in this moment: what waits goes out at once, each image in one request that outlives the page. `send` starts it and says
     * later whether it arrived. Returns how many corrections stay behind: those for which there is no room, and all while none can be saved. */
    leave(send: (field: string, plan: EditPlan) => Promise<boolean>, online = true): number {
      const size = (own: unknown) => JSON.stringify(own).length, waiting = [...lines].filter(([, line]) => left(line));
      let room = LAST, behind = 0;
      for (const [, line] of waiting) for (const {asked} of line.saved) if (asked?.out) room -= size(asked.steps);
      for (const [field, line] of waiting) {
        const before = wished(line), whole = before?.keys.length === line.steps.length;
        if (whole && before!.asked!.out) continue;
        // What is on its way holds a part of them at most: one that begins at the same place and holds the others too takes its place.
        const from = best(line, sure)!, wanted = whole ? before!.asked!.steps : line.steps.slice(from.keys.length), steps: OutlineStep[] = [];
        room -= 200 + 40 * Math.min(KNOWN, line.saved.length);
        for (const step of wanted.slice(0, TOGETHER)) {if ((room -= size(step)) < 0) break;steps.push(step);}
        behind += wanted.length - steps.length;
        if (wanted.length && !steps.length) continue;
        const next = whole && steps.length === wanted.length ? before! : steps.length ? further(from, steps) : from, plan = planOf(line, next);
        goes(line, next);
        void send(field, plan).catch(() => false).then(arrived => {if (!arrived && next.asked) next.asked.out = false;});
      }
      publish();
      return online && !state.offline && !failures ? behind : state.unsaved;
    },
    /** Another analysis is open. */
    clear() {lines.clear();drawn.clear();publish({offline: false, notes: []});},
    /** When everything that is seen is saved. */
    idle: () => state.unsaved ? new Promise<void>(resolve => {idle.push(resolve);}) : Promise.resolve(),
    read() {publish({notes: []});},
  };
}
export type OutlineQueue = ReturnType<typeof createOutlineQueue>;
