/**
 * What the 取込 list says of the imports of a workspace: which did not come to their end, which files gave no image and why, which
 * pictures lie aside, and which files are none. A line belongs to files of one import: what another import brought says nothing of them.
 */
import {sampleOf} from "@/lib/sample-images";
import {CLOUD_MODE, errorCodeMessage} from "../api";
import type {ImportItem, ImportView} from "./imports";

type Picture = ImportView["aside"][number];
export interface ReportLine {
  key: string; why: string; reason: string; next: string | null; files: string[];
  /** What helps: choosing files, or a folder that belongs to them, reading once more, or sending once more. */
  help: "file" | "folder" | "read" | "send" | null;
  /** The numbers of its files in the import, by which they can be taken out; none where that cannot be. */
  numbers: number[];
}
/** Files that were sent and are no images. */
export type NoImages = Pick<ReportLine, "key" | "files" | "numbers">;
export interface AsideLine {key: string; reason: string; pictures: Picture[]}
/** Images of one import that lack stains which others of it have: a file of theirs may not have been chosen. */
export interface LackLine {key: string; stains: string[]; images: string[]}
/** By image, the stains of its channels as far as they have a name. */
export type Stains = ReadonlyMap<string, readonly string[]>;
export interface ImportsReport {
  /** Imports that wait for the researcher, each with what is to be said. */
  halted: Array<{item: ImportItem; says: string}>;
  /** Imports whose reading broke off as a whole. */
  broken: ImportItem[];
  lines: ReportLine[]; aside: AsideLine[]; lacks: LackLine[];
  /** Files that are no images: those that stayed on the computer, and those that the service has looked at. */
  notSent: string[]; noImages: NoImages[];
  /** What is counted beside 「取込」: all but the files that are no images, and the images that lack a stain. */
  count: number;
  /** Something of it can be put away: an import that is still under way may have more to say. */
  settled: boolean;
}
/** By import, how much its lines said when the researcher put them away. One that says more is shown again. */
export type Told = Readonly<Record<string, number>>;

/** What helps against each reason. A folder is asked for where its files are missing, or where many files may be. */
const HELP: Record<string, ReportLine["help"]> = {companions_missing: "folder", part_of_another: "folder", not_received: "folder", cut_off: "file", damaged: "file", empty: "file", held: "read", failed: "read", memory: "read", time: "read", disk_full: "read"};
const TOGETHER = 6;
const words = (code: string) => {const said = errorCodeMessage(code);return said === code ? errorCodeMessage("import_failed") : said;};
/** Why this page could not send a file, and what helps. */
const UNSENT: Record<string, Pick<ReportLine, "reason" | "next" | "help">> = {
  unreadable: {reason: "ブラウザーが開けなかったファイル。移動したか、クラウドにだけある", next: "パソコンに保存してから、もう一度選ぶ。", help: "folder"},
  import_file_longer_than_announced: {reason: "選んだ後に変わったファイル", next: "もう一度選ぶ。", help: "file"},
  disk_full: {reason: "ディスクの空きが足りず、保存できなかったファイル", next: "空きを作って、もう一度送る。", help: "send"},
  workspace_limit: {reason: "1 つの解析に入る量を超えて、保存できなかったファイル", next: "使わない画像を外して、もう一度送る。", help: "send"},
};
const together = <T,>(values: readonly T[], of: (value: T) => string) => {const groups = new Map<string, T[]>();for (const value of values) groups.set(of(value), [...groups.get(of(value)) ?? [], value]);return [...groups];};

/** Everything that the import says of its files, and nothing of a file twice: what this page knows of one it could not send stands in
 * place of the service's word that it did not arrive. */
function linesOf({key, view, failed}: ImportItem): ReportLine[] {
  const unsent = together(failed, ({why}) => why).map(([why, files]): ReportLine => ({key, why, ...UNSENT[why] ?? {reason: "送れなかったファイル", next: "もう一度送る。", help: "send"}, files: files.map(({path}) => path), numbers: files.every(({number}) => number !== undefined) ? files.map(({number}) => number!) : []}));
  const own = new Map(failed.flatMap(({number, path}) => number === undefined ? [] : [[number, path]]));
  return [...unsent, ...(view?.without_picture ?? []).filter(({why}) => why !== "not_an_image").flatMap(({why, reason, next, files, numbers, kept}) => {
    // (The numbers are in their own order, and those of a ZIP stand once for all that lies in it. Two files may be called the same: each
    // takes away one mention.)
    const mine = why === "not_received" ? numbers.filter(number => own.has(number)) : [], left = [...files];
    for (const number of mine) left.splice(left.indexOf(own.get(number)!), 1);
    // (Of one whose image is there all the same, no file can be taken out.)
    return left.length ? [{key, why, reason, next, files: left, help: HELP[why] ?? null, numbers: kept ? [] : numbers.filter(number => !mine.includes(number))}] : [];
  })];
}
/** Pictures that lie aside for one reason. Many of one kind are one line, though each names another picture that is used instead, or
 * others that leave when it is used. */
function asideOf({key, view}: ImportItem): AsideLine[] {
  return together(view?.aside ?? [], ({why}) => why).flatMap(([, pictures]) => {
    const groups = together(pictures, ({reason}) => reason);
    if (groups.length <= TOGETHER) return groups.map(([reason, own]) => ({key, reason, pictures: own}));
    const {why, reason, of} = pictures[0];
    return [{key, reason: why === "instead" ? "先に入れた画像と同じところの画像。こちらを使うと、先の画像は外れる" : of ? reason.replace(`「${of}」`, "ほかの画像") : reason, pictures}];
  });
}
/** Images with the same stains are one kind; one that has all of them and more, and at least as many images, says what is missing. */
function lacksOf({key, view, stage}: ImportItem, stains: Stains): LackLine[] {
  const kinds = new Map<string, {own: string[]; images: string[]}>();
  for (const {field_id, name, path} of stage === "done" ? view?.fields ?? [] : []) {
    const own = [...new Set(stains.get(field_id))].sort(), kind = own.join("\u0000"), known = kinds.get(kind);
    if (known) known.images.push(name ?? path);else if (own.length) kinds.set(kind, {own, images: [name ?? path]});
  }
  const all = [...kinds.values()].sort((one, other) => other.images.length - one.images.length);
  return all.flatMap(({own, images}) => {
    const fuller = all.find(other => other.images.length >= images.length && other.own.length > own.length && own.every(stain => other.own.includes(stain)));
    return fuller ? [{key, stains: fuller.own.filter(stain => !own.includes(stain)), images}] : [];
  });
}
const total = <T,>(all: readonly T[], of: (value: T) => {length: number}) => all.reduce((sum, value) => sum + of(value).length, 0);
/** How much an import says of its files and images. */
const saidOf = (item: ImportItem, stains: Stains) => (item.view ? item.view.aside.length + total(item.view.without_picture, ({files}) => files) : item.failed.length) + item.left.length + total(lacksOf(item, stains), ({images}) => images);

function says({error, view, missing}: ImportItem): string {
  // The end of the session is said once, by the notice over the screen of the Web service.
  if (error && !(CLOUD_MODE && error === "session_required")) return words(error);
  if (view?.state === "cancelled") return `読み取りを中止した。まだ読んでいないファイルが ${Math.max(0, view.progress.files - view.progress.read)} 個ある。`;
  return missing.length || error ? "取り込みが、途中で止まっている。" : "取り込みを中止した。";
}
/** All of it has come, and the service reads on: only this page does not hear of it until the person has signed in, and then follows it by itself. */
const readOn = ({stage, error, view, holds, missing}: ImportItem) => CLOUD_MODE && stage === "stopped" && error === "session_required" && !holds && !missing.length && (view?.state === "queued" || view?.state === "reading");
export function importsReport(items: readonly ImportItem[], told: Told = {}, stains: Stains = new Map()): ImportsReport {
  const shown = items.filter(item => (told[item.key] ?? -1) < saidOf(item, stains));
  const halted = items.filter(item => item.stage === "waiting" || item.stage === "stopped" && !readOn(item) || item.stage === "stopping" && !!item.error).map(item => ({item, says: item.stage === "stopping" ? "中止を、まだ伝えられていない。つながると中止する。"
    : item.stage === "waiting" ? `前の取り込みが、途中で止まっている。${sampleOf(item.missing) ? "見本の画像をもう一度取ると" : "同じファイルをもう一度選ぶと"}、続きから始まる。` : says(item)}));
  const broken = items.filter(({stage, view}) => stage === "done" && view?.problem);
  // What did not arrive of an import that is halted is said with it.
  const lines = shown.flatMap(item => linesOf(item).filter(({why}) => why !== "not_received" || item.stage === "done")), aside = shown.flatMap(asideOf);
  return {halted, broken, lines, aside, lacks: shown.flatMap(item => lacksOf(item, stains)), notSent: shown.flatMap(({left}) => left), noImages: shown.flatMap(({key, view}) => {const own = (view?.without_picture ?? []).filter(({why}) => why === "not_an_image");return own.length ? [{key, files: own.flatMap(({files}) => files), numbers: own.flatMap(({numbers}) => numbers)}] : [];}),
    count: halted.length + broken.length + total(lines, ({files}) => files) + total(aside, ({pictures}) => pictures), settled: shown.some(item => item.stage === "done" && saidOf(item, stains) > 0)};
}
/** The list is put away: what the imports with images have said, and the keys of those without any, which are forgotten with their files. */
export function putAway(items: readonly ImportItem[], told: Told, stains: Stains = new Map()): {told: Told; forget: string[]} {
  const settled = items.filter(item => item.stage === "done" && saidOf(item, stains) > 0);
  return {told: {...told, ...Object.fromEntries(settled.filter(({view}) => view?.fields.length).map(item => [item.key, saidOf(item, stains)]))}, forget: settled.filter(({view}) => !view?.fields.length).map(({key}) => key)};
}

const KEY = "cytellect.imports-told", MOST = 200;
/** (Only the ids of imports and numbers: no name of a file is kept in the browser.) */
export function savedTold(): Told {try {return JSON.parse(localStorage.getItem(KEY) ?? "{}") as Told;} catch {return {};}}
export function saveTold(told: Told): void {
  const kept = Object.entries(told).slice(-MOST);
  try {if (kept.length) localStorage.setItem(KEY, JSON.stringify(Object.fromEntries(kept)));} catch {/* The list is shown once more. */}
}
