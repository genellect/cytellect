/** The list of chosen files before they are added (#284 W5). It lives outside the runtime's one-at-a-time lock, so
 * files can be chosen and judged while images register or an analysis runs. Each file is judged by the API's own
 * readers (W4, nothing stored) or, in the Web service, in the browser (tiff-header.ts, nothing sent); the list shows
 * role and state per file, and its breakdown adds up to what was received. Names of files not yet added are kept for
 * this tab (sessionStorage) and shown again after a reload as 「再選択」: the browser cannot keep the files themselves. */
import type {IntakeTarget} from "./api-adapter";
import {intakePath, keepIntakePath} from "./dropped-files";
import {channelName, groupFiles, isSupportedImage, type AddedFile} from "./grouping";
import {tiffHasOmeMetadata, tiffInputMode} from "./tiff-intake";
import type {FileFacts, Placement} from "./name-reading";
import {fieldsOf, type FieldPlace, type Named, type Shown} from "./shown-fields";

/** The registration route of a file, and what the API's judgement returns (W4, `POST /v1/intake/inspect`). */
export type IntakeKind = "native" | "display-rgb" | "ome";
export interface Inspection {role: "image" | "label" | "unreadable"; code?: string | null; shape?: number[] | null; channel_names?: Array<string | null> | null; thumbnail_png?: string | null}
export type ItemState = "読み込み中" | "追加待ち" | "マスクの候補" | "対象外" | "読み取れない" | "同一内容" | "再選択";
export interface IntakeItem {
  id: string; name: string; file: File | null; size: number; state: ItemState;
  /** Registration's reason code when the file is unreadable or a label image. */
  code: string | null;
  shape: number[] | null; thumbnail: string | null; channelNames: string[]; sha256: string | null;
  /** The name of the file or field with the same bytes (同一内容). */
  sameAs: string | null;
  /** 「別の撮影として追加」 recorded for a copy. */
  separate: boolean;
  /** The selection the file came with (1, 2, …), for 「直前の選択を取り消し」. */
  selection: number;
  /** The selection it is read with: its names are compared with each other only. A file chosen again for a row takes the
   * round of the row, also after a reload; else it never changes. */
  round: number;
  /** The run and group of the cell it was added from, or null. */
  target: IntakeTarget | null;
  /** An OME-TIFF with its own metadata: registered as a field of its own, its channels from its header. */
  ome: boolean;
  /** How many colours the file holds (null: its header does not tell), left out until it was read. Only files that hold
   * one colour each are put together by their names. */
  colours?: number | null;
  /** A 「再選択」 row: the file's last-modified time kept with its name and size, to recognise the file chosen again. */
  modified?: number | null;
}
/** What the researcher showed about the fields of the list. Every reading of the list follows it: its rows, its counts and
 * the registration. */
export interface ShownFields {
  decisions: readonly Shown[];
  /** The files that left the list since it was empty (added, or taken out): their names still say how the others of their
   * selection are named. */
  gone: readonly Named[];
  /** 「1 つの視野にまとめる」: these files are the colours of one field, and the others that differ in the same way are too. */
  join: (ids: readonly string[]) => void;
  /** 「分ける」: these files do not belong together, nor do those of the fields made in the same way. */
  split: (ids: readonly string[]) => void;
  /** 「元に戻す」: takes back the last of these. */
  undo: () => void;
}
/** The chosen files as the list publishes them. A copy of the array (a filter, a spread) is only files. */
export type ChosenFiles = readonly IntakeItem[] & {readonly shown?: ShownFields};
export interface IntakeListState {items: IntakeItem[] & {readonly shown?: ShownFields}; selections: number}
export interface ListedField {
  key: string; name: string; channels: string[]; items: IntakeItem[]; loading: boolean; thumbnail: string | null;
  /** The channels as they are shown, and the pictures of several of them together, which are no channels. */
  colours: string[]; composites: IntakeItem[];
  /** One image whose name says no colour. */
  unnamed: boolean;
  /** A field that has the name of one from an earlier selection: it is added as its own field, never merged into the
   * earlier one unless the researcher joins them. */
  repeated: boolean;
  /** Copies the researcher keeps as a separate acquisition (「別の撮影として追加」). */
  separate: boolean;
  /** The run and group the field is added to (the cell it was chosen in), or null. */
  target: IntakeTarget | null;
  /** Two files of different content for the same channel of this field: the researcher keeps one before it is added. */
  conflicts: Array<{channel: string; name: string; items: IntakeItem[]}>;
}
/** The images one call of registration receives together, with the run and group they are added to, and the field and the
 * colour of each (by its id). `pictures`: merged pictures of these fields, which are not registered. */
export interface Addition {items: IntakeItem[]; pictures: IntakeItem[]; separate: boolean; target: IntakeTarget | null; places: ReadonlyMap<string, Placement>}
export interface IntakeDependencies {
  inspect: (file: File, kind: IntakeKind) => Promise<Inspection>;
  /** How many colours an RGB image shows (1 for a channel saved in its display colour), or null when it cannot be told. */
  colours?: (file: File) => Promise<number | null>;
  /** How many files are read and judged at once; one when left out. */
  concurrent?: number;
  /** Hashes of the inputs of registered fields, with the field's name (copies are found against them too). */
  known: () => Map<string, string>;
  storage?: Pick<Storage, "getItem" | "setItem" | "removeItem"> | null;
  /** Development builds report counts only (Issue input 6, step 2); never names or paths. */
  diagnose?: (counts: Record<string, number>) => void;
}

const LIMIT = 256 * 1024 * 1024;
const storageKey = (workspace: string | null) => `cytellect.intake.v1.${workspace ?? "new"}`;
const shownKey = (workspace: string | null) => `cytellect.intake.fields.v1.${workspace ?? "new"}`;
const hex = (digest: ArrayBuffer) => Array.from(new Uint8Array(digest), value => value.toString(16).padStart(2, "0")).join("");

export function createIntakeList(dependencies: IntakeDependencies) {
  let state: IntakeListState = {items: [], selections: 0}, workspace: string | null = null;
  const listeners = new Set<() => void>(), queue: IntakeItem[] = [];
  // One judgement at a time by the API: its upload guard gives judgements two slots of their own (apart from
  // registration), per API process.
  const concurrent = dependencies.concurrent ?? 1;
  let running = 0, reading = 0, lastRead: Promise<void> = Promise.resolve();
  /** Hashes of the files whose judgement has not ended: a copy read beside its original is found before that. */
  const hashes = new Map<string, string>(), hashOf = (item: IntakeItem) => item.sha256 ?? hashes.get(item.id) ?? null;
  // What the researcher showed belongs to the files of the list: it goes with the last file of its selections.
  let decisions: Shown[] = [], gone: Named[] = [];
  const show = (kind: Shown["kind"], ids: readonly string[]) => {
    const places = placesOf(state.items), files = ids.flatMap(id => {const item = state.items.find(value => value.id === id);return item && places.has(id) && !places.get(id)!.place.composite ? [{round: item.round, name: item.name}] : [];});
    if (files.length > 1) {decisions = [...decisions, {kind, files}];publish(state.items);}
  };
  const actions = {join: (ids: readonly string[]) => show("join", ids), split: (ids: readonly string[]) => show("split", ids), undo: () => {decisions = decisions.slice(0, -1);publish(state.items);}};
  const publish = (items: IntakeItem[], selections = state.selections) => {
    const open = new Set(items.map(item => item.round));
    decisions = decisions.filter(({files}) => files.some(({round}) => open.has(round)));gone = gone.filter(({round}) => open.has(round));
    // `shown` goes with the list itself, so every reading of it agrees; it is none of its files.
    state = {items: Object.defineProperty([...items], "shown", {value: {decisions, gone, ...actions} satisfies ShownFields}), selections};
    try {if (decisions.length || gone.length) dependencies.storage?.setItem(shownKey(workspace), JSON.stringify({decisions, gone})); else dependencies.storage?.removeItem(shownKey(workspace));} catch {/* storage is a convenience only */}
    try {
      // The name, the cell it was chosen in, and the file's size and time (never its content or its place on the PC):
      // chosen again after a reload, the same file goes where it was going.
      const names = items.filter(item => item.state === "追加待ち" || item.state === "読み込み中" || item.state === "再選択").map(item => {
        const modified = item.file ? item.file.lastModified : item.modified ?? null;
        return {name: item.name, round: item.round, ...(item.target ? {target: item.target} : {}), ...(modified === null ? {} : {size: item.size, modified})};
      });
      if (names.length) dependencies.storage?.setItem(storageKey(workspace), JSON.stringify(names)); else dependencies.storage?.removeItem(storageKey(workspace));
    } catch {/* storage is a convenience only */}
    for (const listener of listeners) listener();
  };
  const leave = (ids: Iterable<string>) => {const own = new Set(ids);gone = [...gone, ...state.items.flatMap(({id, name, round}) => own.has(id) && isSupportedImage(name) ? [{round, name}] : [])];};
  const update = (id: string, patch: Partial<IntakeItem>) => publish(state.items.map(item => item.id === id ? {...item, ...patch} : item));
  /** How many colours a file holds; null when it does not tell. */
  const coloursIn = async (file: File, kind: IntakeKind, named?: readonly (string | null)[] | null) =>
    kind === "ome" ? named?.length ?? null : kind === "native" ? 1 : await dependencies.colours?.(file).catch(() => null) ?? null;
  /** `earlier` ends once the hash of the file before this one is known, `read` says that this one's is. */
  async function judge(item: IntakeItem, earlier: Promise<void>, read: () => void) {
    const file = item.file!;let ome = false, digest: string | undefined;
    try {
      const kind: IntakeKind = await tiffHasOmeMetadata(file) ? "ome" : await tiffInputMode(file);
      ome = kind === "ome";
      digest = hex(await crypto.subtle.digest("SHA-256", await file.arrayBuffer()));
      // Of two copies the earlier in the list is the original, whichever was read first.
      await earlier;
      const same = dependencies.known().get(digest) ?? state.items.find(other => other.id !== item.id && hashOf(other) === digest && other.state !== "同一内容" && other.selection <= item.selection)?.name;
      if (same && !item.separate) {update(item.id, {sha256: digest, state: "同一内容", sameAs: same, ome: kind === "ome"}); return;}
      hashes.set(item.id, digest);read();
      const found = await dependencies.inspect(file, kind);
      update(item.id, {sha256: digest, ome: kind === "ome", code: found.code ?? null, shape: found.shape ?? null, channelNames: (found.channel_names ?? []).map((name, index) => name?.trim() || `c${index + 1}`),
        thumbnail: found.thumbnail_png ? `data:image/png;base64,${found.thumbnail_png}` : null,
        state: found.role === "image" ? "追加待ち" : found.role === "label" ? "マスクの候補" : "読み取れない", colours: await coloursIn(file, kind, found.channel_names)});
    } catch (error) {
      // A refusal of this file names its reason; an unanswered judgement leaves the file to registration's own check.
      const code = typeof error === "object" && error && "code" in error && typeof (error as {code: unknown}).code === "string" ? (error as {code: string}).code : null;
      const status = typeof error === "object" && error && "status" in error ? (error as {status: number}).status : 0;
      // The hash stays: copies of this file, found while it was judged or chosen later, are still its copies.
      // How many colours it holds and its size are not known then, so its name joins it only where that says it plainly.
      update(item.id, {...([403, 413, 415, 422].includes(status) && code ? {state: "読み取れない", code} : {state: "追加待ち"}), ome, colours: null, ...(digest ? {sha256: digest} : {})});
    } finally {hashes.delete(item.id);read();}
  }
  function pump() {
    // Each file is read whole for its hash: together no more than one file of the largest size.
    while (queue.length && (!running || running < concurrent && reading + queue[0].size <= LIMIT)) {
      const item = queue.shift()!, earlier = lastRead;let read = () => {};
      lastRead = new Promise(resolve => {read = resolve;});
      running++;reading += item.size;
      void judge(item, earlier, read).finally(() => {running--;reading -= item.size;pump();});
    }
  }
  /** A copy whose original left the list (and is not a registered field) is a copy of nothing: it is judged again. */
  function rejudgeOrphans() {
    const known = dependencies.known();
    for (const item of state.items) {
      if (item.state !== "同一内容" || !item.file || !item.sha256) continue;
      if (known.has(item.sha256) || state.items.some(other => other.id !== item.id && other.state !== "同一内容" && hashOf(other) === item.sha256)) continue;
      const next = {...item, state: "読み込み中" as const, sameAs: null};
      update(item.id, next);queue.push(next);
    }
    pump();
  }
  return {
    subscribe(listener: () => void) {listeners.add(listener);return () => {listeners.delete(listener);};},
    getSnapshot: () => state,
    /** Opens the list of a workspace: names chosen there and not added before a reload come back as 「再選択」. */
    open(id: string | null, keep = false) {
      workspace = id;let stored: unknown = [];
      try {stored = JSON.parse(dependencies.storage?.getItem(storageKey(id)) ?? "[]");} catch {stored = [];}
      const names = (Array.isArray(stored) ? stored : []).flatMap(value => typeof value === "string" ? [{name: value, round: null, target: null, size: null, modified: null}] : keptName(value)), before = keptFields(() => dependencies.storage?.getItem(shownKey(id)));
      // Names kept without their selection: those of one cell were one, as no selection goes to two.
      const cells = [...new Set(names.map(value => place(value.target)))], roundOf = (value: (typeof names)[number]) => value.round ?? cells.indexOf(place(value.target)) + 1;
      // No later selection takes the number of an earlier one, also when that has left the list.
      const last = Math.max(0, ...names.map(roundOf), ...[...before.gone, ...before.decisions.flatMap(({files}) => files)].map(({round}) => round));
      // `keep`: the first opening of a page. Files chosen while its workspace was still loading stay, as selections after
      // those kept from before the reload, whose names come back beside them.
      const moved = <T extends {round: number}>(value: T): T => ({...value, round: value.round + last}), chosen = new Set(keep ? state.items.flatMap(item => item.file ? [item.name] : []) : []);
      // One that was kept before, and is the same file, goes on in the selection it had.
      const again = (item: IntakeItem) => names.find(value => value.name === item.name && (value.modified === null || value.size === item.size && value.modified === item.file!.lastModified));
      const kept = keep ? state.items.filter(item => item.file).map(item => {const own = again(item);return {...moved(item), ...(own ? {round: roundOf(own)} : {}), selection: item.selection + last};}) : [];
      decisions = [...before.decisions, ...(keep ? decisions.map(value => ({...value, files: value.files.map(moved)})) : [])];gone = [...before.gone, ...(keep ? gone.map(moved) : [])];
      const restored = names.filter(value => !chosen.has(value.name)).map((value, index) => ({...blank(`restored-${index}`, value.name, 0), round: roundOf(value), state: "再選択" as const, target: value.target, size: value.size ?? 0, modified: value.modified}));
      publish([...restored, ...kept], (keep ? state.selections : 0) + last);
    },
    /** Moves the names kept for a new workspace to the workspace it became. */
    rename(id: string) {const items = state.items;workspace = id;try {dependencies.storage?.removeItem(storageKey(null));dependencies.storage?.removeItem(shownKey(null));} catch {/* convenience */}publish(items);},
    /** Adds one selection (a file choice, a folder or a drop). An empty choice is reported, never silent. */
    add(list: File[], target: IntakeTarget | null = null): {received: number; images: number} {
      const selection = state.selections + 1;
      // A file chosen again for a name kept over a reload (a 「再選択」 row) takes that row's place, its cell and its
      // path: however it is chosen again (the row's own button, 画像を追加, a cell), it goes where it was going and is
      // added under the name it was first chosen with. A file chosen in a cell only takes a row of that cell.
      // The row is recognised by the file's size and time as well as its name: condition folders hold the same file
      // names, and a name alone would send 処理's image to 対照's cell. Rows that the file cannot tell apart (the same
      // name, size and time, going to different cells) are left to their own 「選択」.
      const waiting = state.items.filter(item => item.state === "再選択"), taken = new Set<string>(), base = (value: string) => value.split("/").at(-1)!;
      const claim = (file: File, name: string) => {
        const same = (row: IntakeItem) => row.modified == null ? row.name === name : row.size === file.size && row.modified === file.lastModified;
        const open = waiting.filter(row => !taken.has(row.id) && (row.name === name || (!name.includes("/") && base(row.name) === name)) && same(row) && (!target || !row.target || place(row.target) === place(target)));
        if (!target && new Set(open.map(row => place(row.target))).size > 1) return undefined;
        const row = open.find(value => value.name === name && place(value.target) === place(target)) ?? open.find(value => value.name === name) ?? open[0];
        if (row) taken.add(row.id);
        return row;
      };
      const fresh = list.map(file => {
        const chosen = intakePath(file), row = claim(file, chosen), name = row?.name ?? chosen;
        if (name !== chosen) keepIntakePath(file, name);
        const item = {...blank(crypto.randomUUID(), name, selection), file, size: file.size, target: target ?? row?.target ?? null, round: row?.round ?? selection};
        if (!isSupportedImage(name)) return {...item, state: "対象外" as const};
        if (file.size > LIMIT) return {...item, state: "読み取れない" as const, code: "field_upload_limit"};
        return item;
      });
      dependencies.diagnose?.({received: list.length, relative_paths: list.filter(file => (file.webkitRelativePath || intakePath(file)).includes("/")).length,
        images: fresh.filter(item => item.state === "読み込み中").length, listed: state.items.length + fresh.length});
      publish([...state.items.filter(item => !taken.has(item.id)), ...fresh], list.length ? selection : state.selections);
      for (const item of fresh) if (item.state === "読み込み中") queue.push(item);
      pump();
      return {received: list.length, images: fresh.filter(item => item.state === "読み込み中").length};
    },
    remove(id: string) {leave([id]);publish(state.items.filter(item => item.id !== id));rejudgeOrphans();},
    /** Takes back the latest selection only (Issue input 3: 「その時点で選んだ操作だけを戻せる」). */
    undoLast() {const last = Math.max(0, ...state.items.map(item => item.selection));if (last) {publish(state.items.filter(item => item.selection !== last));rejudgeOrphans();}},
    /** Chooses a file again for one row (a file that could not be read, or a 「再選択」 row). */
    replace(id: string, file: File) {
      const old = state.items.find(item => item.id === id);if (!old) return;
      // A 「再選択」 row keeps the path it was first chosen with (a folder's) when the same file is chosen for it.
      const chosen = intakePath(file), kept = old.state === "再選択" && !chosen.includes("/") && old.name.split("/").at(-1) === chosen;
      if (kept) keepIntakePath(file, old.name);
      const name = kept ? old.name : chosen, item = {...blank(id, name, old.selection), file, size: file.size, target: old.target, round: old.round};
      const next = !isSupportedImage(name) ? {...item, state: "対象外" as const} : file.size > LIMIT ? {...item, state: "読み取れない" as const, code: "field_upload_limit"} : item;
      publish(state.items.map(value => value.id === id ? next : value));
      if (next.state === "読み込み中") {queue.push(next);pump();}
    },
    /** Records that a copy is a separate acquisition; it is then judged and added like any image. */
    keepSeparately(id: string) {const item = state.items.find(value => value.id === id);if (!item?.file) return;const next = {...item, separate: true, state: "読み込み中" as const, sameAs: null};update(id, next);queue.push(next);pump();},
    /** Removes the given rows (after they were added or recorded). */
    clear(ids?: Iterable<string>) {const own = ids ? new Set(ids) : null;if (own) leave(own);publish(own ? state.items.filter(item => !own.has(item.id)) : []);rejudgeOrphans();},
  };
}

/** A kept name as read from storage: a name, the run and group of the cell it was chosen in when it had one, and the file's size and time. */
function keptName(value: unknown): Array<{name: string; round: number | null; target: IntakeTarget | null; size: number | null; modified: number | null}> {
  if (typeof value !== "object" || !value || typeof (value as {name?: unknown}).name !== "string") return [];
  const target = (value as {target?: Partial<IntakeTarget> | null}).target;
  const valid = !!target && typeof target.run_id === "string" && typeof target.group_id === "string" && (target.sample === null || typeof target.sample === "string");
  const {size, modified, round} = value as {size?: unknown; modified?: unknown; round?: unknown};
  const known = typeof size === "number" && Number.isFinite(size) && size >= 0 && typeof modified === "number" && Number.isFinite(modified);
  return [{name: (value as {name: string}).name, round: isRound(round) ? round : null, target: valid ? {run_id: target!.run_id!, group_id: target!.group_id!, sample: target!.sample ?? null} : null,
    size: known ? size as number : null, modified: known ? modified as number : null}];
}

function blank(id: string, name: string, selection: number): IntakeItem {
  return {id, name, file: null, size: 0, state: "読み込み中", code: null, shape: null, thumbnail: null, channelNames: [], sha256: null, sameAs: null, separate: false, selection, round: selection, target: null, ome: false};
}

const isRound = (value: unknown): value is number => typeof value === "number" && Number.isInteger(value) && value > 0;
/** What was shown about the fields, and the names that left the list, as this tab kept them. */
function keptFields(read: () => string | null | undefined): {decisions: Shown[]; gone: Named[]} {
  let stored: unknown;
  try {stored = JSON.parse(read() ?? "null");} catch {stored = null;}
  const {decisions, gone} = (typeof stored === "object" && stored ? stored : {}) as {decisions?: unknown; gone?: unknown}, list = (value: unknown) => Array.isArray(value) ? value as unknown[] : [];
  const named = (value: unknown): Named[] => {const {round, name} = (value ?? {}) as Partial<Named>;return isRound(round) && typeof name === "string" ? [{round, name}] : [];};
  return {gone: list(gone).flatMap(named), decisions: list(decisions).flatMap(value => {const {kind, files} = (value ?? {}) as Partial<Shown>, own = list(files).flatMap(named);return (kind === "join" || kind === "split") && own.length > 1 && own.length === list(files).length ? [{kind, files: own}] : [];})};
}

const place = (target: IntakeTarget | null) => target ? `${target.run_id}\u0000${target.group_id}\u0000${target.sample ?? ""}` : "";
/** A multi-channel OME-TIFF is registered as a field of its own (its channels come from its header). */
const container = (item: IntakeItem) => item.ome;
const imagesOf = (items: ChosenFiles) => items.filter(item => (item.state === "追加待ち" || item.state === "読み込み中") && item.file);

/** The files of the list that will not be added, or not yet, but whose names tell how the others are named. */
const absentOf = (items: ChosenFiles): Named[] => [...items.filter(item => isSupportedImage(item.name) && !item.ome && !((item.state === "追加待ち" || item.state === "読み込み中") && item.file)).map(({round, name}) => ({round, name})), ...items.shown?.gone ?? []];
const factsOf = ({colours, shape}: IntakeItem): FileFacts => ({colours, size: shape && shape.length > 1 ? [shape.at(-1)!, shape.at(-2)!] : null});
/** The last readings: a list is read again for each of its rows, counts and changes of state, mostly with the same names. */
const readings = new Map<string, ReadonlyMap<string, FieldPlace>>();
/** The field and the colour of each image of the list (by its id), but for files that hold all their channels. */
function placesOf(items: ChosenFiles): ReadonlyMap<string, FieldPlace> {
  const files = imagesOf(items).filter(item => !container(item)).map(item => ({id: item.id, round: item.round, name: item.name, facts: factsOf(item)})), absent = absentOf(items), shown = items.shown?.decisions ?? [];
  const key = JSON.stringify([files, absent, shown]), found = readings.get(key) ?? fieldsOf(files, absent, shown);
  readings.delete(key);readings.set(key, found);
  if (readings.size > 6) readings.delete(readings.keys().next().value!);
  return found;
}

/**
 * The images of the list in the additions registration receives (W5 change 4; the list and registration use this one
 * split, so the list shows the fields that will be made).
 * - Every selection is an addition of its own: files chosen later are fields of their own, also under the same names (the
 *   folder of another condition), until the researcher joins them with earlier ones. Their field is added with the first.
 * - A field goes to one run and group: a stain chosen without a cell joins the cell of the field it is joined with, and
 *   stains chosen in two cells are two fields, one for each cell.
 * - Copies kept as a separate acquisition are added apart, the stains of one copied field together.
 */
export function additions(items: ChosenFiles): Addition[] {
  const images = imagesOf(items), read = placesOf(items), fields = new Map<string, IntakeItem[]>(), first = (item: IntakeItem) => read.get(item.id)?.round ?? item.round;
  for (const item of images) {
    const key = `${item.separate ? "separate" : ""}\u0000${container(item) ? `container:${item.id}` : read.get(item.id)!.field}`, own = fields.get(key);
    if (own) own.push(item);else fields.set(key, [item]);
  }
  const found = new Map<string, Addition & {round: number}>();
  for (const [key, members] of fields) {
    const targets = new Map(members.filter(item => item.target).map(item => [place(item.target), item.target!])), {separate} = members[0], round = Math.min(...members.map(first));
    for (const item of members) {
      const target = item.target ?? (targets.size === 1 ? [...targets.values()][0] : null), own = `${separate ? key : ""}\u0000${round}\u0000${place(target)}`;
      const addition = found.get(own) ?? {items: [], pictures: [], separate, target, round, places: new Map<string, Placement>()}, held = read.get(item.id)?.place;
      if (held) (addition.places as Map<string, Placement>).set(item.id, held);
      (held?.composite ? addition.pictures : addition.items).push(item);found.set(own, addition);
    }
  }
  return [...found.values()].sort((a, b) => Number(a.separate) - Number(b.separate) || a.round - b.round).map(({items, pictures, separate, target, places}) => ({items, pictures, separate, target, places}));
}
/** The merged pictures that leave the list with their fields: those of the fields whose files have all left it. */
export function picturesOf({items, pictures, places}: Addition, left: ReadonlySet<string>): string[] {
  const held = new Set(items.filter(item => !left.has(item.id)).map(item => places.get(item.id)?.key));
  return pictures.filter(item => !held.has(places.get(item.id)!.key)).map(item => item.id);
}

/** The last part of each path, with the folders above it where two of them would read the same (WT/01, KO/01). */
function shortPaths(paths: readonly string[]): Map<string, string> {
  const names = new Map<string, string>();
  for (let open = [...new Set(paths)], count = 1; open.length; count++) {
    const ends = new Map<string, string[]>();
    for (const path of open) {const end = path.split("/").slice(-count).join("/"), same = ends.get(end);if (same) same.push(path);else ends.set(end, [path]);}
    for (const [end, same] of ends) for (const path of same) if (same.length === 1 || end === path) names.set(path, end);
    open = open.filter(path => !names.has(path));
  }
  return names;
}
/** The images of the list as the fields they will make, cell by cell. The grouping is the one registration uses. Rows of one
 * name stand together: the images of two stains, chosen folder by folder, are found side by side. */
export function listedFields(items: ChosenFiles): ListedField[] {
  const earlier = new Set<string>(), fields = additions(items).flatMap((addition, index) => {
    const flags = {separate: addition.separate, target: addition.target}, byId = new Map(addition.items.map(item => [item.id, item]));
    const containers = addition.items.filter(container).map(item => ({key: `${index}:${item.id}`, name: item.name.replaceAll("\\", "/").replace(/\.ome\.tiff?$|\.tiff?$/i, ""),
      channels: item.channelNames, colours: item.channelNames, items: [item], composites: [], unnamed: false, loading: item.state === "読み込み中", thumbnail: item.thumbnail, conflicts: [], ...flags}));
    const grouping = groupFiles(addition.items.filter(item => !container(item)).map((item): AddedFile => ({path: item.id, size: item.size, place: addition.places.get(item.id)}))), named = new Map(grouping.channels.map(channel => [channel.token, channel.label ?? channelName(channel)]));
    const found = [...grouping.fields.map(field => {
      const conflicts = grouping.issues.flatMap(issue => issue.kind === "duplicate_channel" && issue.field === field.key ? [{channel: issue.token, name: named.get(issue.token)!, items: issue.paths.map(id => byId.get(id)!)}] : []);
      const channels = Object.keys(field.files), composites = addition.pictures.filter(item => addition.places.get(item.id)!.key === field.key), names = channels.map(token => named.get(token)!), members = [...new Set([...Object.values(field.files).map(file => byId.get(file.path)!), ...conflicts.flatMap(value => value.items), ...composites])];
      return {key: `${index}:${field.key}`, name: field.key, channels, colours: names.map((name, at) => {const before = names.slice(0, at).filter(other => other === name).length;return before ? `${name} ${before + 1}` : name;}),
        items: members, composites, unnamed: members.length === 1 && addition.places.get(members[0].id)!.evidence === "user",
        loading: members.some(item => item.state === "読み込み中"), thumbnail: members.find(item => item.thumbnail)?.thumbnail ?? null, conflicts, ...flags};
    }), ...containers].map(field => ({...field, repeated: earlier.has(field.name)}));
    for (const {name} of found) earlier.add(name);
    return found;
  });
  const names = shortPaths(fields.map(field => field.name)), rows = new Map<string, Map<string, ListedField[]>>();
  for (const field of fields) {
    const cell = `${field.separate}\u0000${place(field.target)}`, own = rows.get(cell) ?? new Map<string, ListedField[]>();
    own.set(field.name, [...own.get(field.name) ?? [], {...field, name: names.get(field.name) || field.name}]);rows.set(cell, own);
  }
  return [...rows.values()].flatMap(own => [...own.values()].flat());
}

/** The fields that can be colours of one field with another in the list: images of one colour each, and fields that have
 * no colour in common. A field belongs to one cell of the experiment, and a copy kept as another acquisition or a file
 * that holds all its channels stays by itself. */
export function joinable(fields: readonly ListedField[]): Set<string> {
  const kinds = new Map<string, {cell: string; channels: string[]; single: boolean; keys: string[]}>();
  for (const field of fields) {
    if (field.separate || field.items.some(container)) continue;
    const cell = place(field.target), channels = field.unnamed ? [] : [...field.channels].sort(), id = JSON.stringify([cell, channels]), kind = kinds.get(id);
    if (kind) kind.keys.push(field.key);else kinds.set(id, {cell, channels, single: field.items.length < 2, keys: [field.key]});
  }
  const all = [...kinds.values()], together = (a: (typeof all)[number], b: (typeof all)[number]) => (a.cell === b.cell || !a.cell || !b.cell) && (a === b ? a.single && a.keys.length > 1 : a.single && b.single || !a.channels.some(channel => b.channels.includes(channel)));
  return new Set(all.filter(kind => all.some(other => together(kind, other))).flatMap(kind => kind.keys));
}

/** One status line whose parts add up to what was received (Issue input 5). */
export function breakdown(items: readonly IntakeItem[]): string {
  const received = items.filter(item => item.state !== "再選択").length;
  if (!received && !items.length) return "";
  const count = (state: ItemState) => items.filter(item => item.state === state).length;
  const images = count("追加待ち") + count("読み込み中"), fields = listedFields(items).length;
  const parts = [`受け取り：${received}`, `画像：${images}（${fields} 視野）`];
  for (const state of ["マスクの候補", "同一内容", "読み取れない", "対象外", "再選択"] as const) if (count(state)) parts.push(`${state}：${count(state)}`);
  return parts.join(" · ");
}

/** The fields (registered or listed) whose size matches a mask candidate (W5 change 9); its use is not inferred. */
export function matchingFields(mask: IntakeItem, items: readonly IntakeItem[], registered: ReadonlyArray<{name: string; shape: readonly number[]}>): string[] {
  if (!mask.shape) return [];
  const same = (shape: readonly number[] | null) => !!shape && shape.length >= 2 && shape.at(-2) === mask.shape!.at(-2) && shape.at(-1) === mask.shape!.at(-1);
  const listed = listedFields(items).filter(field => field.items.some(item => same(item.shape))).map(field => field.name);
  return [...new Set([...listed, ...registered.filter(field => same(field.shape)).map(field => field.name)])];
}
