/**
 * The import of the API as the screens meet it (services/api/src/cytellect_api/imports.py and its worker), kept in memory: the same
 * requests under the same rules. What it answers is held to the answers of the real one, which tests/test_import_answers.py writes
 * down (import-answers.json, import-service.test.ts). What is found in a file is said by the test; the reading goes one step at
 * each call of `work`.
 */
import type {ImportPlan, ImportView} from "./imports";

type Why = ImportView["without_picture"][number]["why"];
type Aside = Omit<ImportView["aside"][number], "id" | "path" | "used">;
/** What a file, or the files that the plan calls one image, holds: an image, which may be set aside (`aside`), or nothing (`without`). */
export interface Found<T> {image?: T; form?: string; name?: string; without?: Omit<ImportView["without_picture"][number], "files" | "kept">; aside?: Aside}
export interface StoredFile {path: string; bytes: number; modified: number | null; content: Uint8Array}
export interface StoredField<T> {id: string; import: string; key: string; way: string; files: number[]; form: string; name: string; image?: T}
interface Row {set: string; why: Why; path: string; row: Omit<ImportView["without_picture"][number], "files">}
interface Picture extends Aside {set: string; id: string; path: string}
interface Job {id: string; import: string; state: "queued" | "running" | "succeeded" | "failed" | "cancelled"; error: string; lease: boolean}
interface Stored {
  id: string; client: string; asked: string; created: number; files: StoredFile[]; plan: ImportPlan; receiving: boolean; revised: number; use: string[];
  progress: {files: number; bytes: number; read: number; now: string | null}; found: {sets: Map<string, string>; aside: Picture[]; without: Row[]};
}
/** One picture that may come of an import: the files that the plan puts together, or one file. `of`: how many, with those that have not arrived. */
interface Unit {key: string; files: number[]; of: number; name?: string | null}
interface Pass<T> {job: Job; import: string; revised: number; before: Stored["found"]; units: Unit[]; sets: Map<string, string>; aside: Picture[]; without: Row[]; held: StoredField<T>[]; there: Set<string>}

/** What the researcher can do something about comes first. */
const ORDER: readonly Why[] = ["companions_missing", "part_of_another", "not_received", "cut_off", "empty", "damaged", "failed", "memory", "time", "disk_full", "password", "archive", "reader_missing", "format_not_read_yet", "not_an_image"];
/** Reasons that may have gone when an import is started again. */
const MAY_CHANGE: readonly Why[] = ["companions_missing", "part_of_another", "failed", "memory", "time", "disk_full", "reader_missing"];
export const NOT_RECEIVED = {why: "not_received" as const, reason: "送り終わっていないファイル", next: "同じファイルを選ぶと、続きから送る。", needs: [], kept: false};
const PROBLEMS: Record<string, [string, string]> = {disk_full: ["ディスクの空きが足りない", "空きを作って、もう一度読む。読めた画像は、そのまま使える。"], import_failed: ["読み取りが途中で止まった", "もう一度読む。読めた画像は、そのまま使える。"]};
const STATES = {queued: "queued", running: "reading", succeeded: "done", failed: "failed", cancelled: "cancelled"} as const;
/** What the service refuses, as it says it. */
export class Refused extends Error {constructor(readonly code: string, readonly status: number) {super(code);}}
export const baseName = (path: string) => path.split("/").at(-1)!.replace(/(\.ome)?\.[^.]+$/, "");
const joined = (one: Uint8Array, other: Uint8Array) => {const all = new Uint8Array(one.length + other.length);all.set(one);all.set(other, one.length);return all;};

export interface ServiceOptions<T> {
  find: (files: StoredFile[]) => Found<T>;
  /** The ids of the images, counted from 1. */
  named?: (count: number) => string;
  pieceBytes?: number;
  /** Images of the same content are set aside, as the service does it. Off where the files of a test all say the same. */
  copies?: boolean;
  /** What the pixels say of files whose names can be read in two ways (`sure: false`): whether they are colours of one place. */
  onePlace?: (files: StoredFile[]) => boolean;
}
export function createImportService<T>({find, named = count => `field-${count}`, pieceBytes = 64 * 1024 ** 2, copies = false, onePlace = () => true}: ServiceOptions<T>) {
  let imports: Stored[] = [], fields: StoredField<T>[] = [], serial = 0, count = 0, jobCount = 0, pass: Pass<T> | null = null;
  const jobs: Job[] = [], readings = new Map<string, unknown>(), successor = new Map<string, {by: string | null; import: string}>();
  const stored = (id: string) => {const own = imports.find(one => one.id === id);if (!own) throw new Refused("import_not_found", 404);return own;};
  const whole = (file: StoredFile) => file.content.length === file.bytes;

  function askForReading(own: Stored) {
    own.revised++;
    if (!jobs.some(job => job.import === own.id && (job.state === "queued" || job.state === "running"))) jobs.push({id: `job-${++jobCount}`, import: own.id, state: "queued", error: "", lease: false});
  }
  function view(own: Stored, from = 0): ImportView {
    const job = jobs.findLast(one => one.import === own.id), live = fields.filter(field => field.import === own.id), replaces = new Map<string, string[]>();
    for (const [old, one] of successor) {
      let next = one.by;
      while (next !== null && successor.has(next)) next = successor.get(next)!.by;
      if (one.import === own.id && next !== null) replaces.set(next, [...replaces.get(next) ?? [], old]);
    }
    const rows = new Map<string, ImportView["without_picture"][number]>();
    for (const {why, path, row} of own.found.without) {
      const key = JSON.stringify([why, row.reason, row.needs ?? [], row.kept]), same = rows.get(key);
      if (same) same.files.push(path);else rows.set(key, {...row, why, needs: row.needs ?? [], files: [path]});
    }
    return {
      id: own.id, client_import_id: own.client, created: own.created, job_id: job?.id ?? null, piece_bytes: pieceBytes,
      state: own.receiving || !job ? "receiving" : STATES[job.state], progress: {...own.progress, fields: live.length},
      fields: live.slice(from).map(field => ({field_id: field.id, name: field.name, path: own.files[field.files[0]].path, form: field.form, replaces: replaces.get(field.id) ?? []})),
      aside: own.found.aside.map(({id, path, picture, why, reason, count, of}) => ({id, path, picture, why, reason, count, of, used: own.use.includes(id)})),
      without_picture: [...rows.values()].sort((a, b) => ORDER.indexOf(a.why) - ORDER.indexOf(b.why)),
      problem: job?.state === "failed" ? {code: job.error, reason: PROBLEMS[job.error][0], next: PROBLEMS[job.error][1]} : null,
    };
  }
  const listed = (own: Stored, number: number) => {const {path, bytes, modified, content} = own.files[number];return {number, path, bytes, modified, received: content.length};};

  type Announced = {path: string; bytes: number; modified?: number | null};
  /** Answers a request to a workspace: `path` begins behind it ("/imports/i1/start"), or is that of a job. */
  function answer(method: string, path: string, body?: unknown): unknown {
    const job = /\/jobs\/([^/]+)\/cancel$/.exec(path)?.[1];
    if (job) {
      const own = jobs.find(one => one.id === job);
      if (!own) throw new Refused("job_not_found", 404);
      const cancelled = own.state === "queued" || own.state === "running";
      if (cancelled) own.state = "cancelled";
      return {cancelled};
    }
    if (path.endsWith("/reading") && method === "PUT") {
      const {field_id, scope, reading} = body as {field_id: string; scope: string; reading: unknown}, field = fields.find(one => one.id === field_id);
      if (!field) throw new Refused("field_not_found", 404);
      if (scope !== "form") throw new Error("This imitation reads all images of a form in one way.");
      if (reading === null) readings.delete(field.form);else readings.set(field.form, reading);
      const concerned = imports.filter(own => fields.some(one => one.import === own.id && one.form === field.form)).sort((a, b) => a.id < b.id ? -1 : 1);
      concerned.forEach(askForReading);
      return concerned.map(own => view(own));
    }
    const [, id, rest = "", query = ""] = /\/imports(?:\/([^/?]+))?([^?]*)(?:\?(.*))?$/.exec(path) ?? [];
    if (!id) {
      if (method === "GET") return imports.map(own => view(own));
      const {client_import_id: client, files, plan} = body as {client_import_id: string; files: Announced[]; plan: ImportPlan | null};
      const asked = JSON.stringify([files, plan]), known = imports.find(own => own.client === client);
      if (known) {if (known.asked !== asked) throw new Refused("import_id_conflict", 409);return view(known);}
      const bytes = files.reduce((sum, file) => sum + file.bytes, 0);
      const own: Stored = {id: `i${++serial}`, client, asked, created: serial, files: files.map(file => ({...file, modified: file.modified ?? null, content: new Uint8Array()})), plan: plan ?? {fields: []}, receiving: true, revised: 0,
        use: [], progress: {files: files.length, bytes, read: 0, now: null}, found: {sets: new Map(), aside: [], without: []}};
      imports.push(own);
      return view(own);
    }
    const own = stored(id), piece = /^\/files\/(\d+)$/.exec(rest);
    if (piece) {
      const file = own.files[Number(piece[1])], offset = Number(new URLSearchParams(query).get("offset") ?? 0), content = new Uint8Array(body as ArrayBuffer);
      if (!file) throw new Refused("import_file_not_found", 404);
      if (offset > file.content.length) throw new Refused("import_piece_missing", 409);
      if (content.length > pieceBytes) throw new Refused("import_piece_too_large", 413);
      if (offset + content.length > file.bytes) throw new Refused("import_file_longer_than_announced", 409);
      file.content = joined(joined(file.content.slice(0, offset), content), file.content.slice(offset + content.length));
      return {number: Number(piece[1]), received: file.content.length, bytes: file.bytes};
    }
    if (rest === "/files" && method === "GET") return own.files.map((_, number) => listed(own, number));
    if (rest === "/files") {
      const before = own.files.length, numbers = (body as {files: Announced[]}).files.map(file => {
        const known = own.files.findIndex(one => one.modified !== null && one.path === file.path && one.bytes === file.bytes && one.modified === file.modified);
        return known >= 0 ? known : own.files.push({...file, modified: file.modified ?? null, content: new Uint8Array()}) - 1;});
      if (own.files.length > before) {own.receiving = true;own.progress = {...own.progress, files: own.files.length, bytes: own.files.reduce((sum, {bytes}) => sum + bytes, 0)};}
      return numbers.map(number => listed(own, number));
    }
    if (rest === "/start") {own.receiving = false;askForReading(own);return view(own);}
    if (rest === "/arrangement") {
      const {plan, use} = body as {plan?: ImportPlan | null; use?: string[] | null};
      if (use?.some(name => !own.found.aside.some(picture => picture.id === name))) throw new Refused("import_aside_not_found", 404);
      if (plan) own.plan = plan;
      if (use) own.use = [...new Set(use)].sort();
      if (plan || use) askForReading(own);
      return view(own);
    }
    if (method === "DELETE") {
      if (fields.some(field => field.import === id)) throw new Refused("import_has_fields", 409);
      if (jobs.some(one => one.import === id && one.lease)) throw new Refused("import_is_being_read", 409);
      imports = imports.filter(one => one !== own);
      for (const one of jobs) if (one.import === id && one.state === "queued") one.state = "cancelled";
      return {deleted: true};
    }
    return view(own, Number(new URLSearchParams(query).get("fields_from") ?? 0));
  }

  const wayOf = (own: Stored, unit: Unit, form: string) => JSON.stringify([unit.files.map(number => own.files[number].path), readings.get(form) ?? null]);
  function begin(job: Job, own: Stored) {
    const taken = new Set<number>(), units: Unit[] = [], numberOf = (path: string) => own.files.findIndex((file, number) => file.path === path && !taken.has(number));
    const planned = (own.plan.fields ?? []).map(field => ({...field, files: field.files.flatMap(({path, colour}) => {const number = numberOf(path);if (number < 0) return [];taken.add(number);return [{number, colour}];})}));
    // Whoever wrote the names meant the same everywhere: it is decided once for all that differ by the same words.
    const words = ({files}: typeof planned[number]) => JSON.stringify([...new Set(files.map(({colour}) => colour?.toLowerCase()))].sort()), open = planned.filter(({sure, files}) => sure === false && new Set(files.map(({colour}) => colour)).size > 1);
    /** A set is named by its files, whether the plan speaks of them or not. */
    const keyOf = (files: number[]) => files.map(number => `${own.files[number].path}#${number}`).join("\n");
    const apart = new Set(open.map(words).filter(same => !open.filter(field => words(field) === same).every(({files}) => onePlace(files.map(({number}) => own.files[number]).filter(whole)))));
    for (const field of planned) {
      const several = open.includes(field) && apart.has(words(field));
      for (const files of several ? Map.groupBy(field.files, ({colour}) => colour).values() : [field.files]) {
        const arrived = files.map(({number}) => number).filter(number => whole(own.files[number]));
        if (arrived.length) units.push({key: keyOf(arrived), files: arrived, of: files.length, name: several ? null : field.name});
      }
    }
    own.files.forEach((file, number) => {if (!taken.has(number) && whole(file)) units.push({key: keyOf([number]), files: [number], of: 1});});
    const without = own.files.filter(file => !whole(file)).map((file): Row => ({set: "", why: "not_received", path: file.path, row: NOT_RECEIVED}));
    own.progress = {...own.progress, read: 0, now: null};
    pass = {job, import: own.id, revised: own.revised, before: own.found, units, sets: new Map(), aside: [], without, held: [], there: new Set()};
  }
  /** What an earlier reading found of the same files, read in the same way, needs no other. */
  function settled(own: Stored, unit: Unit): boolean {
    const {before} = pass!, field = fields.find(one => one.import === own.id && one.key === unit.key), asides = before.aside.filter(picture => picture.set === unit.key);
    if (asides.some(picture => own.use.includes(picture.id) !== !!field)) return false;
    if (field) return field.way === wayOf(own, unit, field.form);
    return before.sets.get(unit.key) === JSON.stringify(unit.files) && !before.without.some(row => row.set === unit.key && MAY_CHANGE.includes(row.why));
  }
  function read(own: Stored, unit: Unit) {
    const now = pass!, files = unit.files.map(number => own.files[number]), path = files[0].path;
    own.progress = {...own.progress, now: path.split("/").at(-1)!};
    if (settled(own, unit)) {
      now.aside.push(...now.before.aside.filter(({set}) => set === unit.key));now.without.push(...now.before.without.filter(({set}) => set === unit.key));
      if (fields.some(field => field.import === own.id && field.key === unit.key)) now.there.add(unit.key);
    } else {
      const found = find(files), same = !found.without && !found.aside && copies ? fields.find(field => (field.import !== own.id || field.key !== unit.key) && sources(field).join("\n") === files.map(text).join("\n")) : undefined;
      const why: Aside | undefined = same ? {picture: null, why: "copy", reason: `「${same.name}」と同じ中身`, count: 1, of: same.name} : found.aside, aside = why && {...why, set: unit.key, id: `${own.id}:${unit.key}`, path};
      if (aside) now.aside.push(aside);
      // An image that is there stays when its files cannot be read this time.
      const kept = !!found.without && fields.some(one => one.import === own.id && one.key === unit.key);
      if (kept) now.there.add(unit.key);
      if (found.without) for (const file of files) now.without.push({set: unit.key, why: found.without.why, path: file.path, row: {...found.without, kept}});
      if (!found.without && (!aside || own.use.includes(aside.id))) {
        const form = `${found.form ?? "form"}${unit.of > 1 ? ` of ${unit.of} colours` : ""}`;
        const field: StoredField<T> = {id: named(++count), import: own.id, key: unit.key, way: wayOf(own, unit, form), files: unit.files, form, name: found.name || unit.name || baseName(path), image: found.image};
        now.there.add(unit.key);
        // One that takes the place of another waits until all of them are read.
        const others = fields.filter(one => one.import === own.id);
        if (others.some(one => one.key === unit.key || one.files.some(number => unit.files.includes(number)))) now.held.push(field);else fields = [...fields, field];
      }
    }
    now.sets.set(unit.key, JSON.stringify(unit.files));
    own.progress = {...own.progress, read: own.progress.read + files.length};
    own.found = {sets: new Map(now.sets), aside: [...now.aside], without: [...now.without]};
  }
  const text = (file: StoredFile) => String.fromCharCode(...file.content), sources = (field: StoredField<T>) => field.files.map(number => text(stored(field.import).files[number]));
  function finish(own: Stored) {
    const now = pass!, mine = fields.filter(field => field.import === own.id), held = (key: string) => now.held.find(field => field.key === key);
    const kept = mine.filter(field => now.there.has(field.key) && !held(field.key)), gone = mine.filter(field => !kept.includes(field)), next = [...kept, ...now.held];
    // The place of an image goes to the one that is made of its files, or shows the same.
    const same = (one: StoredField<T>, other: StoredField<T>) => sources(one).join("\n") === sources(other).join("\n");
    const after = (field: StoredField<T>) => held(field.key) ?? next.find(one => one.files.some(number => field.files.includes(number))) ?? next.find(one => copies && same(one, field));
    for (const field of gone) successor.set(field.id, {by: after(field)?.id ?? null, import: own.id});
    const placed = new Set<string>();
    // Each stands where the one before it stood.
    fields = [...fields.flatMap(field => {if (!gone.includes(field)) return [field];const one = after(field);if (!one || kept.includes(one) || placed.has(one.id)) return [];placed.add(one.id);return [one];}), ...now.held.filter(field => !placed.has(field.id) && !fields.includes(field))];
    fields = fields.filter((field, at) => fields.indexOf(field) === at);
    own.progress = {...own.progress, now: null};
    own.found = {sets: now.sets, aside: now.aside, without: now.without};
    if (own.revised !== now.revised) {begin(now.job, own);return;}
    now.job.state = "succeeded";now.job.lease = false;pass = null;
  }
  /** One step of the worker: it takes up a job, reads one more image, or ends the reading. False when nothing is left to do. */
  function work(): boolean {
    if (pass) {
      const own = imports.find(one => one.id === pass!.import);
      if (pass.job.state !== "running" || !own) {pass.job.lease = false;pass = null;return true;}
      const unit = pass.units.shift();
      if (unit) read(own, unit);else finish(own);
      return true;
    }
    const job = jobs.find(one => one.state === "queued"), own = job && imports.find(one => one.id === job.import);
    if (!job || !own) return false;
    job.state = "running";job.lease = true;begin(job, own);
    return true;
  }
  return {
    answer, work,
    /** Ends the reading that runs, as when the disk is full. */
    fail(code: "disk_full" | "import_failed") {if (pass) {pass.job.state = "failed";pass.job.error = code;pass.job.lease = false;pass = null;}},
    imports: () => imports, view: (id: string) => view(stored(id)), fields: () => fields, readings: () => readings,
    /** Whether an import was read to its end once. */
    finished: (id: string) => jobs.some(job => job.import === id && job.state === "succeeded"),
    /** What the worker does at its next step: it takes up a job, reads an image, or ends the reading. */
    next: () => pass ? pass.units.length ? "read" as const : "end" as const : jobs.some(({state}) => state === "queued") ? "begin" as const : null,
    /** Whether a reading runs or waits for its turn. */
    busy: () => pass !== null || jobs.some(({state}) => state === "queued"),
  };
}
export type ImportService<T> = ReturnType<typeof createImportService<T>>;
