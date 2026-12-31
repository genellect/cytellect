/**
 * The import of the API as the screens meet it (services/api/src/cytellect_api/imports.py and its worker), kept in memory: the same
 * requests under the same rules. What it answers is held to the answers of the real one, which tests/test_import_answers.py writes
 * down (import-answers.json, import-service.test.ts). What is found in a file is said by the test; the reading goes one step at
 * each call of `work`.
 */
import {createHash} from "node:crypto";
import type {ImportPlan, ImportView} from "./imports";

type Why = ImportView["without_picture"][number]["why"];
type Aside = Omit<ImportView["aside"][number], "id" | "path" | "used">;
/** What a file, or the files that the plan calls one image, holds: an image, which may be set aside (`aside`), or nothing (`without`). */
export interface Found<T> {image?: T; form?: string; name?: string; without?: Omit<ImportView["without_picture"][number], "files" | "numbers" | "kept">; aside?: Aside}
/** `out`: it was taken out of the import. */
export interface StoredFile {path: string; bytes: number; modified: number | null; content: Uint8Array; out?: true}
/** `of`: of how many files the plan makes it, with those that have not arrived. */
export interface StoredField<T> {id: string; import: string; key: string; way: string; files: number[]; of: number; form: string; name: string; image?: T}
interface Row {set: string; why: Why; path: string; number: number; row: Omit<ImportView["without_picture"][number], "files" | "numbers">}
/** `instead`: the image that shows the same. */
interface Picture extends Aside {set: string; id: string; path: string; instead?: string}
interface Job {id: string; import: string; state: "queued" | "running" | "succeeded" | "failed" | "cancelled"; error: string; lease: boolean; /** How many changes it is to read, as long as nothing else is. */ changes: number; begun?: true; /** It is not spoken of any more. */ over?: true}
/** Which of its files are one image, by their numbers: the plan is told by paths, and the first of several by the same is meant. */
interface Planned {name?: string | null; sure: boolean; files: Array<{number: number; colour?: string | null}>}
interface Stored {
  id: string; client: string; asked: string; created: number; files: StoredFile[]; plan: Planned[]; receiving: boolean; revised: number; use: string[];
  /** Rises when the plan or the choice of pictures is another; the images that the researcher has arranged anew; to be read again also
   * where it failed. */
  version: number; change: string[]; again: boolean;
  progress: {files: number; bytes: number; read: number; now: string | null}; found: {sets: Map<string, string>; aside: Picture[]; without: Row[]};
}
/** One picture that may come of an import: the files that the plan puts together, or one file. `of`: how many, with those that have not arrived. */
interface Unit {key: string; files: number[]; of: number; name?: string | null}
interface Pass<T> {job: Job; import: string; revised: number; again: boolean; before: Stored["found"]; units: Unit[]; sets: Map<string, string>; aside: Picture[]; without: Row[]; held: StoredField<T>[]; there: Set<string>}

/** What the researcher can do something about comes first. */
const ORDER: readonly Why[] = ["companions_missing", "part_of_another", "not_received", "cut_off", "empty", "damaged", "held", "failed", "memory", "time", "disk_full", "too_many_colours", "too_large", "password", "archive", "reader_missing", "format_not_read_yet", "not_an_image"];
/** Reasons that may have gone when an import is started again. */
const MAY_CHANGE: readonly Why[] = ["companions_missing", "part_of_another", "held", "failed", "memory", "time", "disk_full", "reader_missing"];
/** Reasons that lie in the bytes that arrived: the same file is sent once more when it is chosen again. */
const OF_THE_COPY: readonly Why[] = ["cut_off", "damaged", "held", "failed", "time"];
export const NOT_RECEIVED = {why: "not_received" as const, reason: "送り終わっていないファイル", next: "同じファイルを選ぶと、続きから送る。", needs: [], kept: false};
const PROBLEMS: Record<string, [string, string]> = {disk_full: ["ディスクの空きが足りない", "空きを作って、もう一度読む。読めた画像は、そのまま使える。"], import_failed: ["読み取りが途中で止まった", "もう一度読む。読めた画像は、そのまま使える。"]};
const STATES = {queued: "queued", running: "reading", succeeded: "done", failed: "failed", cancelled: "cancelled"} as const;
/** What the service refuses, as it says it. */
export class Refused extends Error {constructor(readonly code: string, readonly status: number) {super(code);}}
export const baseName = (path: string) => path.split("/").at(-1)!.replace(/(\.ome)?\.[^.]+$/, "");
const sumOf = (values: number[]) => values.reduce((sum, value) => sum + value, 0);
const joined = (one: Uint8Array, other: Uint8Array) => {const all = new Uint8Array(one.length + other.length);all.set(one);all.set(other, one.length);return all;};

export interface ServiceOptions<T> {
  find: (files: StoredFile[]) => Found<T>;
  /** The ids of the images, counted from 1. */
  named?: (count: number) => string;
  /** What the ids of the imports begin with: those of two workspaces are never the same. */
  imported?: string;
  pieceBytes?: number;
  /** Images of the same content are set aside, as the service does it. Off where the files of a test all say the same. */
  copies?: boolean;
  /** What the pixels say of files whose names can be read in two ways (`sure: false`): whether they are colours of one place. */
  onePlace?: (files: StoredFile[]) => boolean;
}
export function createImportService<T>({find, named = count => `field-${count}`, imported = "i", pieceBytes = 64 * 1024 ** 2, copies = false, onePlace = () => true}: ServiceOptions<T>) {
  let imports: Stored[] = [], fields: StoredField<T>[] = [], serial = 0, count = 0, jobCount = 0, pass: Pass<T> | null = null;
  const jobs: Job[] = [], readings = new Map<string, unknown>(), successor = new Map<string, string | null>();
  /** Why the Web service holds the readings back that wait. */
  let holding: ImportView["waiting"] = null;
  /** An image that comes back is the one that it was. */
  const once = new Map<string, string>();
  const stored = (id: string) => {const own = imports.find(one => one.id === id);if (!own) throw new Refused("import_not_found", 404);return own;};
  const whole = (file: StoredFile) => file.content.length === file.bytes, inside = (own: Stored) => own.files.filter(({out}) => !out);
  const counted = (own: Stored) => {own.progress = {...own.progress, files: inside(own).length, bytes: inside(own).reduce((sum, {bytes}) => sum + bytes, 0), read: Math.min(own.progress.read, inside(own).length)};};

  function askForReading(own: Stored, change = false) {
    own.revised++;
    const waiting = jobs.find(job => job.import === own.id && (job.state === "queued" || job.state === "running"));
    if (waiting) waiting.changes = change && waiting.changes ? waiting.changes + 1 : 0;
    else jobs.push({id: `job-${++jobCount}`, import: own.id, state: "queued", error: "", lease: false, changes: change ? 1 : 0});
  }
  /** Whether the import is as it was read before the changes whose reading was `stopped` before it began. */
  function neverRead(own: Stored, stopped: readonly string[] = []): boolean {
    const last = jobs.findLast(job => job.import === own.id);
    if (!last || !stopped.includes(last.id) || last.state !== "cancelled" || !last.over && (!last.changes || last.begun)) return false;
    if (!last.over && !--last.changes) last.over = true;
    return true;
  }
  function view(own: Stored, from = 0): ImportView {
    const job = jobs.findLast(one => one.import === own.id && !one.over), live = fields.filter(field => field.import === own.id), replaces = new Map<string, string[]>();
    for (const [old, by] of successor) {
      let next = by;
      while (next !== null && successor.has(next)) next = successor.get(next)!;
      if (next !== null) replaces.set(next, [...replaces.get(next) ?? [], old]);
    }
    const rows = new Map<string, ImportView["without_picture"][number]>();
    for (const {why, path, number, row} of own.found.without) {
      const key = JSON.stringify([why, row.reason, row.needs ?? [], row.kept]), same = rows.get(key);
      if (same) {same.files.push(path);same.numbers = [...new Set([...same.numbers, number])].sort((a, b) => a - b);} else rows.set(key, {...row, why, needs: row.needs ?? [], files: [path], numbers: [number]});
    }
    return {
      id: own.id, client_import_id: own.client, version: own.version, created: own.created, job_id: job?.id ?? null, piece_bytes: pieceBytes,
      state: own.receiving || !job ? "receiving" : STATES[job.state], progress: {...own.progress, fields: live.length},
      fields: live.slice(from).map(field => ({field_id: field.id, name: field.name, path: own.files[field.files[0]].path, form: field.form, replaces: replaces.get(field.id) ?? []})),
      aside: own.found.aside.map(({id, path, picture, why, reason, count, of}) => ({id, path, picture, why, reason, count, of, used: own.use.includes(id)})),
      without_picture: [...rows.values()].sort((a, b) => ORDER.indexOf(a.why) - ORDER.indexOf(b.why)),
      problem: job?.state === "failed" ? {code: job.error, reason: PROBLEMS[job.error][0], next: PROBLEMS[job.error][1]} : null,
      waiting: job?.state === "queued" ? holding : null,
    };
  }
  function numbered(own: Stored, plan: ImportPlan | null): Planned[] {
    const taken = new Set<number>(), numberOf = (path: string) => own.files.findIndex((file, number) => !file.out && file.path === path && !taken.has(number));
    return (plan?.fields ?? []).map(({name, sure = true, files}) => ({name, sure, files: files.flatMap(({path, colour}) => {const number = numberOf(path);if (number < 0) return [];taken.add(number);return [{number, colour}];})})).filter(({files}) => files.length);
  }
  const listed = (own: Stored, number: number) => {const {path, bytes, modified} = own.files[number];return {number, path, bytes, modified, received: received(own.files[number])};};
  /** The storage of the Web service (services/api/src/cytellect_api/cloud/arrivals.py): the parts of the files that have come there, by where
   * they begin, and the addresses that were given. Of a file in one piece the service knows nothing until it is told. */
  const parts = new Map<StoredFile, Map<number, Uint8Array>>(), addresses = new Map<string, {file: StoredFile; offset: number}>();
  /** Files whose parts the storage does not put together now. */
  const refusing = new Set<string>();
  /** Files that it does not take at all. */
  const refused = new Set<string>();
  /** What the browser said that the files hold which it sent to the storage. */
  const told = new Map<StoredFile, string>();
  /** Undefined where nobody has said it: the service does not read what lies in the storage. */
  const contentOf = (file: StoredFile) => parts.has(file) ? told.get(file) : createHash("sha256").update(file.content).digest("hex");
  const come = (file: StoredFile) => sumOf([...parts.get(file)?.values() ?? []].map(({length}) => length)), received = (file: StoredFile) => file.content.length || (file.bytes > pieceBytes ? Math.min(come(file), file.bytes - 1) : 0);
  const ofStorage = (own: Stored, numbers: number[]) => numbers.map(number => {const file = own.files[number];if (!file || file.out) throw new Refused("import_file_not_found", 404);return {number, file};});
  function toStorage(url: string, content: Uint8Array): number | null {
    const at = addresses.get(url), there = at && (parts.get(at.file) ?? new Map<number, Uint8Array>());
    // The answer to an address that is too old is one that the browser cannot read.
    if (!at || !there || refused.has(at.file.path)) return null;
    if (at.file.bytes <= pieceBytes && there.size) return 412;
    parts.set(at.file, there.set(at.offset, content));
    return 200;
  }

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
      const {field_id, scope, reading, stopped} = body as {field_id: string; scope: string; reading: unknown; stopped?: string[]}, field = fields.find(one => one.id === field_id);
      if (!field) throw new Refused("field_not_found", 404);
      if (scope !== "form") throw new Error("This imitation reads all images of a form in one way.");
      if (reading === null) readings.delete(field.form);else readings.set(field.form, reading);
      const concerned = imports.filter(own => fields.some(one => one.import === own.id && one.form === field.form)).sort((a, b) => a.id < b.id ? -1 : 1);
      for (const own of concerned) if (!neverRead(own, stopped)) askForReading(own, true);
      return concerned.map(own => view(own));
    }
    const [, id, rest = "", query = ""] = /\/imports(?:\/([^/?]+))?([^?]*)(?:\?(.*))?$/.exec(path) ?? [];
    if (!id) {
      if (method === "GET") return imports.map(own => view(own));
      const {client_import_id: client, files, plan} = body as {client_import_id: string; files: Announced[]; plan: ImportPlan | null};
      const asked = JSON.stringify([files, plan]), known = imports.find(own => own.client === client);
      if (known) {if (known.asked !== asked) throw new Refused("import_id_conflict", 409);return view(known);}
      const bytes = files.reduce((sum, file) => sum + file.bytes, 0);
      const own: Stored = {id: `${imported}${++serial}`, client, asked, created: serial, files: files.map(file => ({...file, modified: file.modified ?? null, content: new Uint8Array()})), plan: [], receiving: true, revised: 0,
        version: 0, change: [], again: false, use: [], progress: {files: files.length, bytes, read: 0, now: null}, found: {sets: new Map(), aside: [], without: []}};
      own.plan = numbered(own, plan);imports.push(own);
      return view(own);
    }
    const own = stored(id), piece = /^\/files\/(\d+)$/.exec(rest);
    if (piece && method === "DELETE") {
      const number = Number(piece[1]), file = own.files[number], others = <R extends {number: number}>(rows: R[]) => rows.filter(row => row.number !== number);
      if (!file || file.out) throw new Refused("import_file_not_found", 404);
      if (fields.some(field => field.import === id && field.files.includes(number))) throw new Refused("import_file_has_fields", 409);
      file.out = true;file.content = new Uint8Array();counted(own);
      const sets = new Set([...own.found.sets].flatMap(([set, files]) => (JSON.parse(files) as number[]).includes(number) ? [set] : [])), left = (all: Picture[]) => all.filter(({set}) => !sets.has(set));
      own.found = {...own.found, aside: left(own.found.aside), without: others(own.found.without)};
      if (pass?.import === id) {pass.units = pass.units.flatMap(unit => {const files = unit.files.filter(one => one !== number);return files.length ? [{...unit, files}] : [];});pass.aside = left(pass.aside);pass.without = others(pass.without);pass.held = pass.held.filter(field => !field.files.includes(number));}
      return view(own);
    }
    if (piece) {
      const file = own.files[Number(piece[1])]?.out ? undefined : own.files[Number(piece[1])], offset = Number(new URLSearchParams(query).get("offset") ?? 0), content = new Uint8Array(body as ArrayBuffer);
      if (!file) throw new Refused("import_file_not_found", 404);
      if (offset > file.content.length) throw new Refused("import_piece_missing", 409);
      if (content.length > pieceBytes) throw new Refused("import_piece_too_large", 413);
      if (offset + content.length > file.bytes) throw new Refused("import_file_longer_than_announced", 409);
      file.content = joined(joined(file.content.slice(0, offset), content), file.content.slice(offset + content.length));
      return {number: Number(piece[1]), received: file.content.length, bytes: file.bytes};
    }
    if (rest === "/addresses") return ofStorage(own, (body as {numbers: number[]}).numbers).map(({number, file}) => {
      const there = file.content.length === file.bytes && file.bytes || come(file), missing = there === file.bytes && (parts.has(file) || file.bytes) ? [] : Array.from({length: Math.max(1, Math.ceil(file.bytes / pieceBytes))}, (_, at) => at * pieceBytes).filter(offset => !parts.get(file)?.has(offset)).slice(0, 3);
      return {number, received: there, url_expires: 0, parts: missing.map(offset => {
        const url = `https://objects.example.com/${id}/files/${number}?offset=${offset}&address=${addresses.size}`;addresses.set(url, {file, offset});
        return {offset, bytes: Math.min(pieceBytes, file.bytes - offset), url, headers: {}};})};
    });
    if (rest === "/arrived") return ofStorage(own, (body as {numbers: number[]}).numbers).map(({number, file}, at) => {
      const said = (body as {contents?: Array<string | null>}).contents?.[at];if (said) told.set(file, said);
      if (come(file) === file.bytes && !(refusing.has(file.path) && file.bytes > pieceBytes)) file.content = [...parts.get(file) ?? []].sort(([one], [other]) => one - other).reduce((all, [, part]) => joined(all, part), new Uint8Array());
      return {number, received: received(file), bytes: file.bytes};
    });
    if (rest === "/files/known") return (body as {files: Array<{bytes: number; content: string; number: number | null}>}).files.map(({bytes, content, number}) => {
      const whole = own.files.map(file => !file.out && file.bytes === bytes && file.content.length === bytes ? contentOf(file) : null), known = whole.indexOf(content);
      return number !== null && (whole[number] === undefined || whole[number] === content) ? number : known >= 0 ? known : null;
    });
    if (rest === "/files" && method === "GET") return own.files.flatMap(({out}, number) => out ? [] : [listed(own, number)]);
    if (rest === "/files") {
      const numbers = (body as {files: Announced[]}).files.map(file => {
        const chosen = {...file, modified: file.modified ?? null, content: new Uint8Array()}, known = own.files.findIndex(one => !one.out && one.modified !== null && one.path === file.path && one.bytes === file.bytes && one.modified === file.modified);
        // One whose bytes gave no image is sent once more.
        if (own.found.without.some(({why, number}) => number === known && OF_THE_COPY.includes(why))) {
          own.files[known] = chosen;own.receiving = true;
          own.found = {...own.found, sets: new Map([...own.found.sets].filter(([, files]) => !(JSON.parse(files) as number[]).includes(known)))};
        }
        if (known >= 0) return known;
        own.receiving = true;return own.files.push(chosen) - 1;});
      counted(own);
      return numbers.map(number => listed(own, number));
    }
    if (rest === "/start") {own.receiving = false;own.again = true;askForReading(own);return view(own);}
    if (rest === "/arrangement") {
      const {version, plan, use, change, stopped} = body as {stopped?: string[]; version: number; plan?: ImportPlan | null; use?: string[] | null; change?: string[] | null};
      if (version !== own.version) throw new Refused("import_arrangement_changed", 409);
      if (use?.some(name => !own.found.aside.some(picture => picture.id === name))) throw new Refused("import_aside_not_found", 404);
      // Only what is another than before is a change.
      const wanted = {plan: plan ? numbered(own, plan) : own.plan, use: use ? [...new Set(use)].sort() : own.use, change: [...own.change, ...change ?? []]};
      if (JSON.stringify(wanted) !== JSON.stringify({plan: own.plan, use: own.use, change: own.change})) {Object.assign(own, wanted);own.version++;if (!neverRead(own, stopped)) askForReading(own, !plan);}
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
    const units: Unit[] = [], planned = own.plan.map(field => ({...field, files: field.files.filter(({number}) => !own.files[number].out)})), taken = new Set(planned.flatMap(({files}) => files.map(({number}) => number)));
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
    own.files.forEach((file, number) => {if (!file.out && !taken.has(number) && whole(file)) units.push({key: keyOf([number]), files: [number], of: 1});});
    const without = own.files.flatMap((file, number): Row[] => file.out || whole(file) ? [] : [{set: "", why: "not_received", path: file.path, number, row: NOT_RECEIVED}]);
    own.progress = {...own.progress, read: 0, now: null};
    pass = {job, import: own.id, revised: own.revised, again: own.again, before: own.found, units: staying(own, units), sets: new Map(), aside: [], without, held: [], there: new Set()};
    own.again = false;
  }
  /** Images that are there stay as they are, whatever the plan says of their files, unless the researcher has them arranged anew. New files
   * may complete one: the larger image takes its place. */
  function staying(own: Stored, units: Unit[]): Unit[] {
    const there = fields.filter(field => field.import === own.id && !own.change.includes(field.id)), has = (files: number[], some: number[]) => some.every(number => files.includes(number));
    let left = units;
    for (const field of there) {
      const larger = left.find(({files}) => files.length > field.files.length && has(files, field.files) && !there.some(other => other !== field && other.files.some(number => files.includes(number))));
      if (larger) continue;
      left = [...left.flatMap(unit => {const files = unit.files.filter(number => !field.files.includes(number));return files.length === unit.files.length ? [unit] : files.length ? [{key: files.map(number => `${own.files[number].path}#${number}`).join("\n"), files, of: files.length, name: files.length > 1 ? unit.name : null}] : [];}),
        {key: field.key, files: field.files, of: field.of, name: field.name}];
    }
    return left.sort((one, other) => one.files[0] - other.files[0]);
  }
  /** What an earlier reading found of the same files, read in the same way, needs no other. */
  function settled(own: Stored, unit: Unit): boolean {
    const {before} = pass!, field = fields.find(one => one.import === own.id && one.key === unit.key), asides = before.aside.filter(picture => picture.set === unit.key);
    if (asides.some(picture => own.use.includes(picture.id) !== !!field)) return false;
    if (field) return field.way === wayOf(own, unit, field.form);
    return before.sets.get(unit.key) === JSON.stringify(unit.files) && !(pass!.again && before.without.some(row => row.set === unit.key && MAY_CHANGE.includes(row.why)));
  }
  function read(own: Stored, unit: Unit) {
    const now = pass!, files = unit.files.map(number => own.files[number]), path = files[0].path;
    own.progress = {...own.progress, now: path.split("/").at(-1)!};
    if (settled(own, unit)) {
      now.aside.push(...now.before.aside.filter(({set}) => set === unit.key));now.without.push(...now.before.without.filter(({set}) => set === unit.key));
      if (fields.some(field => field.import === own.id && field.key === unit.key)) now.there.add(unit.key);
    } else {
      const found = find(files), contents = files.map(text), same = !found.without && !found.aside && copies ? fields.find(field => (field.import !== own.id || field.key !== unit.key) && (sources(field).join("\n") === contents.join("\n") || field.import !== own.id && contents.every(one => sources(field).includes(one)))) : undefined;
      const why: Aside | undefined = same ? copyOf(same) : found.aside, aside = why && {...why, set: unit.key, id: `${own.id}:${unit.key}`, path, instead: same?.id};
      if (aside) now.aside.push(aside);
      // An image that is there stays when its files cannot be read this time.
      const kept = !!found.without && fields.some(one => one.import === own.id && one.key === unit.key);
      if (kept) now.there.add(unit.key);
      if (found.without) for (const number of unit.files) now.without.push({set: unit.key, why: found.without.why, path: own.files[number].path, number, row: {...found.without, kept}});
      if (!found.without && (!aside || own.use.includes(aside.id))) {
        const form = `${found.form ?? "form"}${unit.of > 1 ? ` of ${unit.of} colours` : ""}`;
        const way = wayOf(own, unit, form), same = JSON.stringify([own.id, unit.key, way]), before = once.get(same), id = before && !fields.some(one => one.id === before) ? before : named(++count);
        const field: StoredField<T> = {id, import: own.id, key: unit.key, way, files: unit.files, of: unit.of, form, name: found.name || unit.name || baseName(path), image: found.image};
        once.set(same, id);now.there.add(unit.key);
        // One that takes the place of another waits until all of them are read.
        const others = fields.filter(one => one.import === own.id);
        if (others.some(one => one.key === unit.key || one.files.some(number => unit.files.includes(number))) || fields.some(one => holds(field, one))) now.held.push(field);else fields = [...fields, field];
      }
    }
    now.sets.set(unit.key, JSON.stringify(unit.files));
    own.progress = {...own.progress, read: own.progress.read + files.length};
    own.found = {sets: new Map(now.sets), aside: [...now.aside], without: [...now.without]};
  }
  const text = (file: StoredFile) => String.fromCharCode(...file.content), sources = (field: StoredField<T>) => field.files.map(number => text(stored(field.import).files[number]));
  const copyOf = ({name}: StoredField<T>): Aside => ({picture: null, why: "copy", reason: `「${name}」と同じ中身`, count: 1, of: name});
  /** Whether an image shows all of one that another import made, and more: then it takes its place, unless the researcher uses that one
   * all the same. */
  const holds = (field: StoredField<T>, one: StoredField<T>) => copies && one.import !== field.import && !stored(one.import).use.includes(`${one.import}:${one.key}`) && one.files.length < field.files.length && sources(one).every(content => sources(field).includes(content));
  function finish(own: Stored) {
    const now = pass!, mine = fields.filter(field => field.import === own.id), held = (key: string) => now.held.find(field => field.key === key);
    const kept = mine.filter(field => now.there.has(field.key) && !held(field.key)), gone = mine.filter(field => !kept.includes(field)), next = [...kept, ...now.held];
    // The place of an image goes to the one that is made of its files.
    const after = (field: StoredField<T>) => held(field.key) ?? next.find(one => one.files.some(number => field.files.includes(number)));
    // One that is set aside again leaves its place to the image that shows the same.
    const instead = ({key}: StoredField<T>) => {const picture = now.aside.find(({set}) => set === key);return [...next, ...fields].find(({id}) => id === picture?.instead);};
    for (const field of gone) successor.set(field.id, (after(field) ?? instead(field))?.id ?? null);
    for (const {id} of next) successor.delete(id);
    const placed = new Set<string>();
    fields = fields.flatMap(one => {
      const field = now.held.find(field => holds(field, one));
      if (!field) return [one];
      // The import that it came with says that its file is a copy now.
      const {id, files, found} = stored(one.import);
      found.aside.push({...copyOf(field), set: one.key, id: `${id}:${one.key}`, path: files[one.files[0]].path});successor.set(one.id, field.id);
      if (placed.has(field.id) || mine.some(before => after(before) === field)) return [];
      placed.add(field.id);return [field];
    });
    // Each stands where the one before it stood.
    fields = [...fields.flatMap(field => {if (!gone.includes(field)) return [field];const one = after(field);if (!one || kept.includes(one) || placed.has(one.id)) return [];placed.add(one.id);return [one];}), ...now.held.filter(field => !placed.has(field.id) && !fields.includes(field))];
    fields = fields.filter((field, at) => fields.indexOf(field) === at);
    own.progress = {...own.progress, now: null};
    own.found = {sets: now.sets, aside: now.aside, without: now.without};
    own.change = [];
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
    // (One that runs goes on.)
    if (holding) return false;
    const job = jobs.find(one => one.state === "queued"), own = job && imports.find(one => one.id === job.import);
    if (!job || !own) return false;
    job.state = "running";job.lease = true;job.begun = true;begin(job, own);
    return true;
  }
  return {
    answer, work,
    hold(why: ImportView["waiting"]) {holding = why;}, toStorage,
    /** The addresses that were given are good no more. */
    expire: () => addresses.clear(),
    refusing, refused,
    /** The storage loses a part that had come. */
    lose: (id: string, number: number, offset: number) => parts.get(stored(id).files[number])?.delete(offset),
    /** The storage throws away what nobody has finished. */
    forget: () => parts.clear(),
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
