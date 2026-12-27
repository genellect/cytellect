import {readFileSync} from "node:fs";
import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {afterEach, describe, expect, it, vi} from "vitest";
import {readingState} from "../components/flow/TableAi";
import type {ReadingStatus} from "./flow/use-table-reading";
import {PRIVACY_TABLE, TABLE_AI_PUBLISHED, TABLE_SCOPE, TABLE_SCOPE_VERSION} from "./table-ai";

const page = async (published: boolean) => {
  vi.resetModules();
  vi.doMock("./table-ai", async original => ({...await original<typeof import("./table-ai")>(), TABLE_AI_PUBLISHED: published}));
  const {default: Privacy} = await import("../app/privacy/page.site"), {AI_SCOPE} = await import("./workspace/ai-settings");
  return {policy: renderToStaticMarkup(createElement(Privacy)), scope: AI_SCOPE};
};
afterEach(() => {vi.doUnmock("./table-ai");vi.resetModules();});

describe("the pages that speak of what is sent", () => {
  it("say nothing of tables before the owner has read the sentences", async () => {
    expect(TABLE_AI_PUBLISHED).toBe(false);
    const {policy, scope} = await page(false);
    expect(policy).toContain("原画像、輪郭、測定表と、PC 内のファイルの保存場所");expect(policy).not.toContain("貼った表");expect(scope).not.toContain("表の読み取り");
  });
  it("say all of it afterwards, and no longer that a table stays on the computer", async () => {
    const {policy, scope} = await page(true);
    expect(policy).toContain(PRIVACY_TABLE.title);expect(policy).toContain(PRIVACY_TABLE.text);expect(policy).toContain("原画像、輪郭、Cytellect が測った値の表と、");expect(policy).not.toContain("輪郭、測定表と");
    expect(scope).toContain(TABLE_SCOPE);
  });
  it("have the version that the API asks for", () => {
    expect(readFileSync(new URL("../../../../packages/analysis/src/cytellect_analysis/table_reading_contracts.py", import.meta.url), "utf8")).toContain(`TABLE_READING_SCOPE = "${TABLE_SCOPE_VERSION}"`);
  });
});

describe("the state in the settings", () => {
  const status = (more: Partial<ReadingStatus>): ReadingStatus => ({enabled: true, state: "available", allowed: true, asked: true, scope: "1", prompt_version: "-", problem: null, ...more});
  it("names what stands in the way first", () => {
    const problem = {code: "proposal_allowance_exhausted", resets_at: "2027-01-01T03:00:00Z"};
    expect(readingState(status({}))).toBe("貼った表を読みます。");expect(readingState(status({allowed: false}))).toBe("いまは切っています。");
    expect(readingState(status({problem}))).toMatch(/^あなたの今月の枠のうち.*1 月 1 日に再開します。$/);expect(readingState(status({problem: {...problem, code: "proposal_service_budget_exhausted"}}))).toMatch(/^サービス全体の/);
    expect(readingState(status({state: "sign_in_required", problem}))).toBe("ログインすると使えます。");
    for (const state of ["unconfigured", "misconfigured"] as const) expect(readingState(status({state}))).toMatch(/^AI は未設定です。/);
  });
});
