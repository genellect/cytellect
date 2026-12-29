import {describe, expect, it} from "vitest";
import book from "./import-answers.json";
import {createImportService, Refused, type Found} from "./import-service.fixture";

type Step = "read" | {ask: string; json?: unknown; piece?: [string, number, number | null]; status: number; answer: unknown};
const sizes = book.bytes as Record<string, number>, content = (name: string) => Uint8Array.from({length: sizes[name]}, (_, at) => name.charCodeAt(at % name.length));
const KINDS: Record<string, string> = {id: "import", job_id: "job", field_id: "field", replaces: "field", form: "form"};
const NOTHING = {empty: {why: "empty", reason: "中身のないファイル（0 バイト）", next: "顕微鏡のパソコンから、もう一度コピーして選ぶ。"}, text: {why: "not_an_image", reason: "画像ではないファイル", next: null},
  cut: {why: "cut_off", reason: "途中で切れているファイル（100 バイトしかない）", next: "顕微鏡のパソコンから、もう一度コピーして選ぶ。"}} as const;

/** Ids as the file calls them, in the order in which they come (tests/test_import_answers.py). */
function names() {
  const known = new Map<string, string>(), of = (kind: string, value: string) => {if (!known.has(value)) known.set(value, `{${kind} ${[...known.values()].filter(name => name.startsWith(`{${kind} `)).length + 1}}`);return known.get(value)!;};
  const written = (answer: unknown, kind?: string): unknown => {
    if (Array.isArray(answer)) return answer.map(value => written(value, kind));
    if (answer && typeof answer === "object") return Object.fromEntries(Object.entries(answer).filter(([key]) => key !== "created" && key !== "piece_bytes")
      .map(([key, value]) => [key, key === "replaces" ? (written(value, "field") as string[]).sort() : key === "aside" ? (written(value) as Array<{path: string}>).sort((a, b) => a.path < b.path ? -1 : 1) : written(value, "picture" in answer && "why" in answer && key === "id" ? "aside" : KINDS[key])]));
    return kind && typeof answer === "string" ? of(kind, answer) : answer;
  };
  return {written, read: (asked: unknown) => {const ids = new Map([...known].map(([value, name]) => [name, value]));return JSON.parse(JSON.stringify(asked).replace(/\{[a-z]+ \d+\}/g, name => ids.get(name)!), (_, one) =>
    one && typeof one === "object" && "content" in one ? {path: one.path, bytes: sizes[one.content], modified: one.modified} : one) as unknown;}};
}

describe("the imitation of the import", () => {
  it.each(book.scenarios.map(({name, steps}) => [name, steps as Step[]] as const))("%s", (_name, steps) => {
    const nameOf = (own: Uint8Array) => Object.keys(sizes).find(name => content(name).join() === own.join()) ?? "";
    // "place 1 2" is what lies at place 1, in colour 2.
    const service = createImportService<string>({copies: true, onePlace: files => new Set(files.map(file => nameOf(file.content).split(" ")[1])).size === 1, find: files => {
      const name = files.length ? nameOf(files[0].content) : "";
const [kind] = name.split(" ");
      return (kind in NOTHING ? {without: {...NOTHING[kind as keyof typeof NOTHING], needs: []}} : {image: name, form: kind}) satisfies Found<string>;}}), said: Step[] = [], {written, read} = names();
    for (const step of steps) {
      if (step === "read") {while (service.work());said.push("read");continue;}
      const [method, path] = (read(step.ask) as string).split(" ");
      const body = step.piece ? content(step.piece[0]).slice(step.piece[1], step.piece[2] ?? undefined) : step.json === undefined ? undefined : read(step.json);
      let answer: unknown, status = method === "GET" || method === "DELETE" || step.piece || path.startsWith("/v1/jobs") ? 200 : 202;
      try {answer = service.answer(method, path, body);} catch (error) {if (!(error instanceof Refused)) throw error;answer = {detail: error.code};status = error.status;}
      said.push({...step, status, answer: written(answer)});
    }
    expect(said).toEqual(steps);
  });
});
