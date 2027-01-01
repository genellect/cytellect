// @vitest-environment jsdom
/** The Web service's texts: whatever code or state a screen meets, it never speaks of the PC edition. The codes are read
 * from the tables and from the contract, so a code added there is covered without a change here. */
import {readFileSync} from "node:fs";
import path from "node:path";
import {act, createElement, type FunctionComponent} from "react";
import {createRoot} from "react-dom/client";
import {renderToStaticMarkup} from "react-dom/server";
import {afterEach, beforeAll, describe, expect, it, vi} from "vitest";
import type {AccountState} from "./cloud-account";
import type {components} from "./generated";
import type {WorkspaceRun} from "./workspace/api-adapter";
import {REFUSALS} from "./workspace/intake-reasons";

(globalThis as {IS_REACT_ACT_ENVIRONMENT?: boolean}).IS_REACT_ACT_ENVIRONMENT = true;

/** An edition's modules, as its build reads them. */
async function load(mode: "cloud" | "local" | "web") {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE", mode);
  return {api: await import("./api"), own: await import("./cloud-messages"), ai: await import("@/components/workspace/AiSettings"),
    progress: await import("./workspace/run-progress"), edits: await import("./workspace/region-edit-refusal"),
    reasons: await import("./workspace/assistant-reasons"), intake: await import("./workspace/intake-reasons"),
    adapter: await import("./workspace/api-adapter"), panels: await import("@/components/workspace/review/showcase-ui"), discussion: await import("@/components/workspace/review/DiscussionPanel")};
}
type Edition = Awaited<ReturnType<typeof load>>;
let cloud: Edition, local: Edition, web: Edition;
beforeAll(async () => {cloud = await load("cloud"); (await import("./web-session")).openFor("p.l"); local = await load("local"); web = await load("web"); vi.unstubAllEnvs();});
afterEach(() => vi.unstubAllGlobals());

/** The PC edition's words, and what only the person who installs or runs Cytellect can do. Nobody bills a researcher of the Web service. */
const PC_EDITION = /課金|この ?PC|管理者|オーナー|Docker|Windows|招待|インストーラー|デスクトップ|端末|ローカル|API|Setup|セットアップ|導入|フォント環境|接続先|接続キー|接続状態|通信状態|右上の/;

/** The codes of contracts.md 8.3 with the sentence of each, without its notes about later units. */
const contract = (() => {
  const text = readFileSync(path.resolve(__dirname, "../../../../docs/drafts/cloud-migration/contracts.md"), "utf8");
  const rows = text.slice(text.indexOf("### 8.3 "), text.indexOf("## 9. ")).split(/\r?\n/).filter(line => line.startsWith("| `"));
  return rows.flatMap(row => {
    const [codes, , sentence] = row.slice(2, row.lastIndexOf(" |")).split(" | ");
    return [...codes.matchAll(/`([a-z_]+)`/g)].map(([, code]) => [code, sentence.replace(/（[^（）]*(?:W\d|`)[^（）]*）$/, "")] as const);
  });
})();
/** Every code there is: each edition's table, the Web service's own, the contract, and codes no table holds. */
const everyCode = () => [...new Set([local, web, cloud].flatMap(edition => Object.keys(edition.api.messages)).concat(Object.keys(cloud.own.CLOUD_MESSAGES), Object.keys(REFUSALS), contract.map(([code]) => code),
  [400, 401, 404, 429, 500, 503].map(status => `proposal_provider_http_${status}`), "proposal_provider_a_new_one", "proposal_rate_limited", "request_failed", "a_code_without_a_text"))];
const DETAILS = [{}, {resets_at: "2027-01-01T00:00:00.000Z"}, {resets_at: "not a date"}, {retry_after_seconds: 1260}];
/** Whatever an edition's screens make of a code. */
function texts({api, edits, reasons, intake}: Edition, code: string) {
  return [api.errorCodeMessage(code), ...DETAILS.flatMap(details => [api.errorMessage(new api.ApiError(code, 400, [], details)), api.aiLimitMessage(code, details) ?? ""]),
    new edits.FieldFailure(code).message, edits.editRefusal(code), reasons.reasonView(code).text, intake.refusalReason(code)];
}

describe("the Web service's texts for a failure", () => {
  it("say every code of the contract in the contract's words", () => {
    expect(contract.length).toBeGreaterThan(20);
    // The day comes with the refusal of a limit; without one it is the first of the next month. Until when a closed
    // laboratory can still read is not in its refusal, so that part is left out.
    for (const [code, sentence] of contract) expect(cloud.api.errorCodeMessage(code), code).toBe(sentence.replace("{日付} まで、", "").replace("{日付}", "来月 1 日"));
  });
  it("never speak of the PC edition or of an installation, for any code", () => {
    const codes = everyCode();
    expect(codes.length).toBeGreaterThan(300);
    for (const code of codes) for (const text of texts(cloud, code)) {expect(text, code).not.toMatch(PC_EDITION); expect(text, code).not.toMatch(/[{}]|undefined/);}
    // The words are looked for where they are: the other editions do say them.
    expect(codes.filter(code => texts(local, code).some(text => PC_EDITION.test(text))).length).toBeGreaterThan(30);
  });
  it("say one thing for a request without an answer and for any other failure without a code", () => {
    const unreachable = "サーバーに接続できません。通信の状態を確認してください。";
    for (const failure of [new cloud.api.ApiError(cloud.api.UNREACHABLE_CODE, 0), new TypeError("Failed to fetch"), "x", undefined]) expect(cloud.api.errorMessage(failure)).toBe(unreachable);
  });
  it("name the day a limit lifts, or the first of the next month", () => {
    const {ApiError, aiLimitMessage, errorMessage} = cloud.api, reset = {resets_at: "2027-01-01T00:00:00.000Z"};
    const used = "今月の AI（解析提案・考察）の枠を使い切りました。再開日：", service = "今月の AI（解析提案・考察）は、サービス全体の上限に達しました。再開日：";
    for (const [code, text] of [["proposal_allowance_exhausted", used], ["proposal_quota_exhausted", used], ["proposal_service_budget_exhausted", service]]) {
      expect(aiLimitMessage(code, reset, "Asia/Tokyo"), code).toBe(`${text}1月1日`);
      expect(errorMessage(new ApiError(code, 429, [], reset)), code).toMatch(new RegExp(`^${text}(1月1日|12月31日)$`)); // in this computer's time zone
      for (const details of [{}, {resets_at: "not a date"}]) expect(errorMessage(new ApiError(code, 429, [], details)), code).toBe(`${text}来月 1 日`);
    }
    expect(errorMessage(new ApiError("proposal_budget_reconciliation_required", 503))).toBe("AI（解析提案・考察）：点検中");
    expect(errorMessage(new ApiError("proposal_rate_limited", 429, [], {retry_after_seconds: 1260}))).toBe("AI への依頼が短い時間に続いています。21 分後にもう一度送ってください。");
  });
  it("lead to the contact form wherever they ask for it", () => {
    const form = 'href="https://yuto-matsui.com/contact/" target="_blank" rel="noopener noreferrer">お問い合わせ</a>', asking = new Set<string>();
    for (const edition of [cloud, local, web]) for (const code of everyCode()) {
      const text = edition.api.errorCodeMessage(code), shown = renderToStaticMarkup(createElement(edition.panels.ErrorText, {text})), asks = edition === cloud && text.includes("お問い合わせください");
      if (asks) asking.add(text);
      expect([code, shown.includes(form)]).toEqual([code, asks]);
    }
    expect(asking.size).toBeGreaterThanOrEqual(5);
  });
  it("say of a step that is gone what helps here", async () => {
    const gone = ({adapter, api}: Edition) => adapter.createApiAdapter({request: async <T,>(): Promise<T> => {throw new api.ApiError("job_not_found", 404);}, post: async <T,>() => ({job_id: "j"}) as T})
      .figure("w", {revision: "r"} as never, {width: 89, height: 60} as never);
    await expect(gone(cloud)).rejects.toThrow("処理が見つかりません。画面を再読み込みしてください。");
    for (const edition of [local, web]) await expect(gone(edition)).rejects.toThrow("処理が見つかりません。作業の保存期限を確認してください。");
  });
  it("stay the Web service's own: the other editions hold none and show none", () => {
    // This one is said in every edition; the sign-in reads it from here, without the analysis client (web-account.ts).
    const {busy_try_again: everywhere, ...others} = cloud.own.CLOUD_MESSAGES;
    expect(everywhere).toBe(local.api.messages.busy_try_again);
    const own = new Set(Object.values(others).flatMap(text => [text, text.replace("{日付}", "来月 1 日"), text.replace("{日付}", "1月1日")]));
    for (const edition of [local, web]) {
      expect([edition.own.CLOUD_MESSAGES, edition.own.WAITING_MESSAGES]).toEqual([{}, {}]);
      for (const code of everyCode()) for (const text of texts(edition, code)) expect(own.has(text), `${code}: ${text}`).toBe(false);
    }
  });
});

describe("the Web service's texts for the AI", () => {
  // Typed by what the API and the account can answer: a new state does not compile until it is added.
  const states: Record<components["schemas"]["AiStatus"]["state"], true> = {available: true, sign_in_required: true, unconfigured: true, misconfigured: true};
  const sources: Record<components["schemas"]["AiStatus"]["source"], true> = {operator: true, account: true, none: true};
  const checks: Record<components["schemas"]["AiCompatibility"]["state"], true> = {compatible: true, unconfigured: true, misconfigured: true, unavailable: true, unauthorized: true, incompatible: true};
  const accounts: Record<AccountState | "checking", true> = {signed_out: true, code_sent: true, pending_approval: true, allowed: true, revoked: true, expired: true, offline: true, checking: true};
  const keys = <Key extends string>(value: Record<Key, true>) => Object.keys(value) as Key[];

  it("are three, whatever the state, and none while the state is being read", () => {
    const seen = new Set<string>();
    for (const status of [null, ...keys(states).flatMap(state => keys(sources).map(source => ({state, source})))])
      for (const compatibility of [null, ...keys(checks).map(state => ({state}))]) for (const accountState of [undefined, ...keys(accounts)])
        for (const failed of [false, true]) for (const checkingService of [false, true]) {
          const text = cloud.ai.aiStatusText({checking: false, failed, status, accountState, compatibility, checkingService});
          seen.add(text);
          expect(text).toBe(failed || !status ? "AI（解析提案・考察）：確認できません" : status.state === "available" ? "解析提案・考察：利用可" : "AI（解析提案・考察）：停止中");
          expect(cloud.ai.aiStatusText({checking: true, failed, status, accountState, compatibility, checkingService})).toBe("");
        }
    expect(seen.size).toBe(3);
    for (const text of seen) expect(text).not.toMatch(PC_EDITION);
  });

  /** The settings and the line above the input, as an edition shows them for an answer of `/v1/ai/status`. */
  async function shown({ai}: Edition, answer: () => Response) {
    vi.stubGlobal("fetch", vi.fn(async () => answer()));
    const host = document.createElement("div"), root = createRoot(host);
    const Provider = ai.AiProvider as FunctionComponent<{demo: boolean}>, Line = ai.AiAvailabilityHint as FunctionComponent<{onSettings: () => void}>;
    await act(async () => {root.render(createElement(Provider, {demo: false}, createElement(ai.AiSettings), createElement("footer", null, createElement(Line, {onSettings: () => {}}))));});
    const seen = {text: host.textContent ?? "", line: host.querySelector("footer")!.textContent, buttons: [...host.querySelectorAll("button")].map(button => button.textContent)};
    act(() => root.unmount());
    return seen;
  }
  const status = (state: string, source: string) => () => new Response(JSON.stringify({state, source}), {status: 200});

  it("of a discussion that did not come do not speak of a bill", async () => {
    /** The panel after a request that the service refuses with `code`. */
    const refused = async (edition: Edition, status: number, code: string) => {
      vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({state: "available", source: "operator"}), {status: 200})));
      const host = document.createElement("div"), root = createRoot(host), Provider = edition.ai.AiProvider as FunctionComponent<{demo: boolean}>;
      const adapter = {discussionHistory: async () => ({current: null, previous: null}), draftDiscussion: async () => {throw new edition.api.ApiError(code, status);}} as unknown as Parameters<typeof edition.discussion.DiscussionPanel>[0]["adapter"];
      await act(async () => {root.render(createElement(Provider, {demo: false}, createElement(edition.discussion.DiscussionPanel, {adapter, job: "j", demo: false})));});
      await act(async () => {[...host.querySelectorAll("button")].find(button => button.textContent === "考察を生成")!.click();});
      const text = [...host.querySelectorAll('p[role="status"]')].at(-1)!.textContent;
      act(() => root.unmount());
      return text;
    };
    const cases: Array<[number, string, string, string]> = [
      [502, "request_failed", "AI の出力を読み取れませんでした。再生成すると、今月の枠を使う場合があります。再生成", "AI の出力を読み取れませんでした。再生成すると再度課金される場合があります。再生成"],
      [409, "proposal_explicit_retry_required", "前回の依頼が未完了です。再生成すると、今月の枠を使う場合があります。再生成", "前回の依頼が未完了です。再生成には課金される場合があります。再生成"],
    ];
    for (const [status, code, here, there] of cases) expect([code, await refused(cloud, status, code), await refused(local, status, code), await refused(web, status, code)]).toEqual([code, here, there, there]);
    expect(await refused(cloud, 503, "proposal_service_misconfigured")).toBe("AI のサービスに問題があります。続く場合は、お問い合わせください。 お問い合わせ");
  });
  it("offer no set-up and no check of the service", async () => {
    const available = await shown(cloud, status("available", "operator")), stopped = await shown(cloud, status("unconfigured", "none")), unread = await shown(cloud, () => new Response("{}", {status: 503}));
    expect(available).toMatchObject({line: "", buttons: []});
    expect(available.text).toContain("解析提案・考察：利用可");
    expect(stopped).toMatchObject({line: "AI（解析提案・考察）：停止中AI の設定", buttons: ["AI の設定"]});
    // Reading the state again is all there is to do about it.
    expect(unread).toMatchObject({line: "AI（解析提案・考察）：確認できません接続を確認", buttons: ["接続を確認", "接続を確認"]});
    for (const seen of [available, stopped, unread]) expect(seen.text).not.toMatch(PC_EDITION);
  });
  it("leave the other editions' set-up as it is", async () => {
    for (const edition of [local, web]) {
      const stopped = await shown(edition, status("unconfigured", "none"));
      expect(stopped.text).toContain("Docker はトークンファイル、開発環境は環境変数で設定します。");
      expect(stopped.buttons).toEqual(["利用状態を確認", "AI の設定"]);
      expect((await shown(edition, status("available", "operator"))).buttons).toEqual(["利用状態を確認", "サービスの対応を確認"]);
    }
  });
});

describe("why the Web service holds back a step of a run", () => {
  type Step = WorkspaceRun["steps"][number];
  const step = (field_id: string, target: Step["target"], state: Step["state"], extra: object = {}): Step => ({field_id, target, state, revision_id: null, job_id: null, recipe: null, error: null, ...extra});
  const names = (target: string) => ({nuclei: "核", nucleoli: "核小体"})[target] ?? target;
  /** The header line and each field's line, as an edition shows a run. */
  const lines = ({progress}: Edition, steps: Step[], state: WorkspaceRun["state"] = "running") => {
    const run = {state, steps}, stages = progress.fieldStages(run, names), fields = progress.fieldProgress(run);
    return {header: progress.progressLine(run, id => id, names, 20), fields: Object.fromEntries(Object.keys(fields).map(id => [id, progress.progressText(fields[id], stages[id])]))};
  };
  const detection = (extra: object = {}) => [step("a", "nuclei", "queued", extra), step("b", "nuclei", "queued", extra)];
  const measurement = (extra: object = {}) => [step("a", "nuclei", "succeeded"), step("a", "nucleoli", "queued", extra), step("b", "nuclei", "queued", extra), step("b", "nucleoli", "pending")];

  it("is said in the header and for the field", () => {
    const reasons = {budget: "待機中：今月の計算枠", paused: "待機中：点検", large: "待機中：ほかの大きい画像の解析", workers: "待機中：解析の計算機に接続できません", storage: "待機中：画像の保管先に接続できません"};
    // Where there is room, the line goes on: what helps, and until when.
    const full = {budget: "待機中：今月の計算枠（全利用者の合計）を使い切りました。枠が戻ると、自動で始まります（遅くとも 1月1日）。", paused: "待機中：点検中です。終わると、自動で始まります。",
      large: "待機中：ほかの大きい画像の解析が終わると、自動で始まります。", workers: "待機中：解析の計算機に接続できません。つながると、自動で始まります。", storage: "待機中：画像の保管先に接続できません。つながると、自動で始まります。"};
    const december = new Date(Date.UTC(2026, 11, 29));
    expect(Object.values(reasons).map(line => cloud.own.waitingInFull(`${line} · 核 · 0/2 視野`, "service", december))).toEqual(Object.values(full));
    // What the open page asks for step by step does not go on without it; a correction does, and its line has said that it is saved.
    expect(Object.values(reasons).map(line => cloud.own.waitingInFull(line, "screen", december))).toEqual(Object.values(full).map(text => text.replace("自動で始まります", "この画面で続けます")));
    expect(Object.values(reasons).map(line => cloud.own.waitingInFull(line, "correction", december))).toEqual(["今月の計算枠（全利用者の合計）を使い切ったため、枠が戻ると自動で測定します（遅くとも 1月1日）。",
      "点検中のため、終わると自動で測定します。", "ほかの大きい画像の解析が終わると、自動で測定します。", "解析の計算機に接続できないため、つながると自動で測定します。", "画像の保管先に接続できないため、つながると自動で測定します。"]);
    for (const edition of [local, web]) expect(edition.own.waitingInFull(full.budget, "service", december)).toBe(full.budget);
    for (const text of Object.values(full)) expect(text).not.toMatch(PC_EDITION);
    expect(cloud.own.WAITING_MESSAGES).toEqual(reasons);
    for (const [waiting, text] of Object.entries(reasons)) {
      expect(text).not.toMatch(PC_EDITION);
      expect(lines(cloud, detection({waiting}), "queued")).toEqual({header: `${text} · 核 · 0/2 視野`, fields: {a: text, b: text}});
      expect(lines(cloud, measurement({waiting}))).toEqual({header: `${text} · 核 1/2 · 核小体 0/2`, fields: {a: text, b: text}});
    }
  });
  it("follows the step that runs, whose field says what it does", () => {
    const steps = [step("a", "nuclei", "running", {started: 10}), step("b", "nuclei", "queued", {waiting: "budget"})];
    expect(lines(cloud, steps)).toEqual({header: "核を検出中 · 0/2 視野 · 10 秒 · 待機中：今月の計算枠", fields: {a: "核を検出中", b: "待機中：今月の計算枠"}});
    expect(lines(cloud, [...steps, step("a", "nucleoli", "pending"), step("b", "nucleoli", "pending")]).header).toBe("核 0/2 · 核小体 0/2 · a：核 · 10 秒 · 待機中：今月の計算枠");
  });
  it("reads as any other wait without a reason, with one that has no text, and once the run has ended", () => {
    for (const steps of [detection, measurement]) {
      const today = lines(web, steps());
      for (const extra of [{}, {waiting: null}, {waiting: ""}, {waiting: "a_new_reason"}, {waiting: 1}]) expect(lines(cloud, steps(extra)), JSON.stringify(extra)).toEqual(today);
      expect(lines(cloud, steps({waiting: "budget"}), "cancelled").header).toBe(lines(web, steps(), "cancelled").header);
      // The other editions' API names none; their screens would not read it either.
      for (const edition of [local, web]) expect(lines(edition, steps({waiting: "budget"}))).toEqual(today);
    }
  });
});
