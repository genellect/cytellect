import { describe, expect, it, vi } from "vitest";
import { CLAUDE as CLAUDE_MODEL } from "./anthropic";
import { handle, type Env } from "./index";
import { DISCUSSION_LEGACY_PROMPT_VERSION, DISCUSSION_LEGACY_SYSTEM_PROMPT, DISCUSSION_PREVIOUS_PROMPT_VERSION,
  DISCUSSION_PREVIOUS_SYSTEM_PROMPT, DISCUSSION_PROMPT_VERSION, DISCUSSION_PROMPT_VERSIONS, DISCUSSION_SYSTEM_PROMPT, discussionFormIssue,
  discussionPayload, discussionTokenCeiling, DISCUSSION_FORCED_FORMAT, DISCUSSION_HEADING_ORDER, draftDiscussion, hasDiscussionShape,
  orderedDiscussionSchema, DISCUSSION_SHORT_FORM, DISCUSSION_SHORT_PROMPT_VERSION, DISCUSSION_SHORT_SYSTEM_PROMPT } from "./discussion";
import { MemoryStore } from "./store";
import contract from "./contract.json";
import { draftProposal, PROMPT_VERSION } from "./openai";
import { redeemSupport } from "./test-support";

// A stand-in model: no request leaves the test.
const ENV: Env = {
  DB: undefined as never, OPENAI_API_KEY: "sk-test", OPENAI_MODEL: "gpt-6.1-sol", ADMIN_TOKEN: "admin-token-0123456789abcdef",
  MONTHLY_BUDGET_USD: "1", DEVICE_MONTHLY_REQUESTS: "3", PRICE_INPUT_USD_PER_MTOK: "2", PRICE_OUTPUT_USD_PER_MTOK: "10",
  PRICE_CACHED_INPUT_USD_PER_MTOK: "0.10", PRICE_CACHE_WRITE_USD_PER_MTOK: "2.50",
};
const CONTEXT = {
  protocol: "result-discussion/1.0.0", language: "ja",
  experiment: { purpose: "処理で核小体が変わるかを見る", cells: "U2OS", stains: ["NPM1"] },
  result: {
    metric: "nucleolar_area_px", region: "nucleoplasm", stain: null, unit: "px²", scale: "ratio", control: "Untreated",
    treatment: "Oxaliplatin 10 µM", design: "paired", test: "none", exploratory_threshold: false, n_control: 3,
    n_treatment: 3, n_runs: 3, p_value: null, effect: null,
    groups: [{ condition: "Untreated", mean: 623.8 }, { condition: "Oxaliplatin 10 µM", mean: 450.8 }],
    difference: null, ratio: null,
    runs: [{ run: "run 1", control: 566.5, treatment: 469.8, difference: -96.7, ratio: 0.83 }],
    warnings: ["descriptive_comparison_no_test_or_interval"], heading: null,
  },
};
const CLAUDE: Partial<Env> = { ANTHROPIC_API_KEY: "test-only" };
const DRAFT = { implications: ["核小体が小さくなる可能性がある。"], alternatives: [], next_steps: ["視野を増やして確かめる。"] };
// The short form of prompt 2026-12-18.1 (plan B9): 1–3, 1–2 and 1–3 points of one sentence each.
const SHORT = { implications: ["処理で核小体が縮小し、rRNA 合成の低下と整合する。"], alternatives: ["視野の細胞密度の違いでも説明できる。"],
  next_steps: ["5-EU の取り込みで rRNA 合成を確かめる。"] };
const CONTEXT_1_2 = { ...CONTEXT, protocol: "result-discussion/1.2.0", result: { ...CONTEXT.result, metric_label: "核小体の総面積" } };
// SHA-256 of the long form's prompt (2026-11-16.1) as installed clients were answered with it; it must not change.
const PREVIOUS_PROMPT_SHA256 = "80ca0580456377dc74ae00e0f1682352eae79bfa568d6165aa0bd9a047204661";

function modelReply(text: string) {
  return new Response(JSON.stringify({ status: "completed", output: [{ type: "message", content: [{ type: "output_text", text }] }],
    usage: { input_tokens: 1000, output_tokens: 200 } }), { status: 200 });
}

function post(path: string, body: unknown, token?: string) {
  return new Request(`https://proposal.example${path}`, {
    method: "POST", body: JSON.stringify(body),
    headers: { "idempotency-key": crypto.randomUUID(), ...(token ? { authorization: `Bearer ${token}` } : {}) },
  });
}

async function device(store: MemoryStore) {
  const invited = await handle(post("/v1/admin/invitations", {}, ENV.ADMIN_TOKEN), ENV, store);
  const { invitation } = await invited.json() as { invitation: string };
  const limiter = await redeemSupport();
  const redeemed = await handle(post("/v1/devices", { invitation }), { ...ENV, ...limiter.env }, store, limiter.options);
  return (await redeemed.json() as { device_token: string }).device_token;
}

describe("result discussion route", () => {
  it("relays the saved result only, with store:false and the strict three-heading schema", async () => {
    const store = new MemoryStore(), token = await device(store);
    const fetcher = vi.fn(async () => modelReply(JSON.stringify(SHORT)));
    const response = await handle(post("/v1/discussions", { context: CONTEXT_1_2, prompt_version: DISCUSSION_PROMPT_VERSION }, token), ENV, store, { fetcher });
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ draft: SHORT, model: "gpt-6.1-sol", prompt_version: DISCUSSION_PROMPT_VERSION });
    expect(fetcher).toHaveBeenCalledTimes(1);
    const sent = JSON.parse((fetcher.mock.calls[0] as unknown as [string, RequestInit])[1].body as string);
    expect(sent.store).toBe(false);
    expect(sent.text.format).toMatchObject({ type: "json_schema", strict: true, name: "cytellect_result_discussion" });
    // The current prompt asks for a scientific discussion and lists no rules checked afterwards (plan §8).
    expect(sent.input[0].content[0].text).toBe(DISCUSSION_SYSTEM_PROMPT);
    expect(DISCUSSION_SYSTEM_PROMPT).toContain("heading and summary_points");
    expect(DISCUSSION_SYSTEM_PROMPT).not.toMatch(/checked after|Do not write citations|never say/);
    expect(JSON.parse(sent.input[1].content[0].text)).toEqual({ context: CONTEXT_1_2 });
  });

  it("asks for the public demo's five points and keeps what a point may name (plan §13.14, 2026-12-21)", () => {
    for (const asked of ["implications (1 to 2)", "alternatives (1)", "next_steps (1 to 2)", "one sentence of about 60 Japanese characters",
      "genes, proteins, pathways, drugs", "known in the field", "である調"]) expect(DISCUSSION_SYSTEM_PROMPT).toContain(asked);
    expect(DISCUSSION_SYSTEM_PROMPT).not.toContain("as much as the result deserves");
    // Prompt 2026-12-18.1 is unchanged for installed clients.
    for (const asked of ["implications (1 to 3)", "alternatives (1 to 2)", "next_steps (1 to 3)"]) expect(DISCUSSION_SHORT_SYSTEM_PROMPT).toContain(asked);
  });

  it("asks once for the short form and returns the corrected draft", async () => {
    const store = new MemoryStore(), token = await device(store);
    const long = { ...SHORT, implications: ["a。", "b。", "c。", "d。"], alternatives: [] };
    const fetcher = vi.fn().mockResolvedValueOnce(modelReply(JSON.stringify(long))).mockResolvedValueOnce(modelReply(JSON.stringify(SHORT)));
    const response = await handle(post("/v1/discussions", { context: CONTEXT_1_2, prompt_version: DISCUSSION_PROMPT_VERSION }, token), ENV, store, { fetcher });
    expect(await response.json()).toEqual({ draft: SHORT, model: "gpt-6.1-sol", prompt_version: DISCUSSION_PROMPT_VERSION });
    expect(fetcher).toHaveBeenCalledTimes(2);
    const repair = JSON.parse((fetcher.mock.calls[1] as unknown as [string, RequestInit])[1].body as string).input[1].content[1].text as string;
    expect(repair).toContain("implications 1 to 2, alternatives 1 and next_steps 1 to 2");
    expect(repair).toContain("(implications, alternatives did not)");
    // Both calls are settled in the ledger.
    expect([...store.usage.values()].reduce((sum, value) => sum + value.calls, 0)).toBe(2);
  });

  it("returns what it received when the correction is still off or unusable: the form is never a refusal (L08)", async () => {
    for (const second of [{ ...SHORT, next_steps: ["x".repeat(130)] }, { implications: "not a list" }, null]) {
      const store = new MemoryStore(), token = await device(store);
      const first = { ...SHORT, alternatives: ["一つ目。", "二つ目。", "三つ目。"] };
      const fetcher = vi.fn().mockResolvedValueOnce(modelReply(JSON.stringify(first)))
        .mockResolvedValueOnce(second === null ? new Response("{}", { status: 500 }) : modelReply(JSON.stringify(second)));
      const response = await handle(post("/v1/discussions", { context: CONTEXT_1_2, prompt_version: DISCUSSION_PROMPT_VERSION }, token), ENV, store, { fetcher });
      expect(response.status).toBe(200);
      // A schema-valid correction is the answer even when still long; an unusable one leaves the first draft.
      expect((await response.json()).draft).toEqual(second && Array.isArray(second.implications) ? second : first);
      expect(fetcher).toHaveBeenCalledTimes(2);
    }
  });

  it("names what a draft misses of the short form, counting characters as shown", () => {
    expect(discussionFormIssue(SHORT)).toBeNull();
    expect(discussionFormIssue({ ...SHORT, implications: ["あ".repeat(120)] })).toBeNull();
    expect(discussionFormIssue({ ...SHORT, implications: ["あ".repeat(121)] })).toContain("one sentence of about 60 characters");
    // Characters outside the basic plane count once, as the researcher sees them.
    expect(discussionFormIssue({ ...SHORT, implications: ["𠮷".repeat(120)] })).toBeNull();
    expect(discussionFormIssue({ ...SHORT, alternatives: [] })).toContain("(alternatives did not)");
    expect(discussionFormIssue({ ...SHORT, next_steps: ["1", "2", "3"] })).toContain("(next_steps did not)");
    // Prompt 2026-12-18.1 keeps its own form: three further checks are within it.
    expect(discussionFormIssue({ ...SHORT, next_steps: ["1", "2", "3"] }, DISCUSSION_SHORT_FORM)).toBeNull();
    // The longest message fits the repair message the token ceiling allows for.
    const worst = discussionFormIssue({ implications: [], alternatives: [], next_steps: ["x".repeat(500)] })!;
    expect(worst.length).toBeLessThanOrEqual(256);
    expect(discussionTokenCeiling({ apiKey: "k", model: "m", maxOutputTokens: 2000, promptVersion: DISCUSSION_PROMPT_VERSION }, CONTEXT_1_2))
      .toBeGreaterThanOrEqual(new TextEncoder().encode(JSON.stringify(discussionPayload({ apiKey: "k", model: "m", maxOutputTokens: 2000,
        promptVersion: DISCUSSION_PROMPT_VERSION }, CONTEXT_1_2, worst))).byteLength);
  });

  it("keeps installed clients of the long form on their prompt, without the form's correction", async () => {
    const store = new MemoryStore(), token = await device(store);
    const context = { ...CONTEXT, protocol: "result-discussion/1.1.0" };
    const long = { implications: ["一", "二", "三", "四"], alternatives: [], next_steps: ["x".repeat(300)] };
    const fetcher = vi.fn(async () => modelReply(JSON.stringify(long)));
    const response = await handle(post("/v1/discussions", { context, prompt_version: DISCUSSION_PREVIOUS_PROMPT_VERSION }, token), ENV, store, { fetcher });
    expect(await response.json()).toEqual({ draft: long, model: "gpt-6.1-sol", prompt_version: DISCUSSION_PREVIOUS_PROMPT_VERSION });
    expect(fetcher).toHaveBeenCalledTimes(1);
    const text = JSON.parse((fetcher.mock.calls[0] as unknown as [string, RequestInit])[1].body as string).input[0].content[0].text as string;
    expect(text).toBe(DISCUSSION_PREVIOUS_SYSTEM_PROMPT);
    const digest = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text))),
      (byte) => byte.toString(16).padStart(2, "0")).join("");
    expect(digest).toBe(PREVIOUS_PROMPT_SHA256);
  });

  it("refuses before any call: no token, a context with extra fields, an unknown prompt version", async () => {
    const store = new MemoryStore(), token = await device(store);
    const fetcher = vi.fn(async () => modelReply(JSON.stringify(DRAFT)));
    expect((await handle(post("/v1/discussions", { context: CONTEXT, prompt_version: DISCUSSION_PROMPT_VERSION }), ENV, store, { fetcher })).status).toBe(401);
    const withPath = { ...CONTEXT, result: { ...CONTEXT.result, file: "/private/field.tif" } };
    expect((await handle(post("/v1/discussions", { context: withPath, prompt_version: DISCUSSION_PROMPT_VERSION }, token), ENV, store, { fetcher })).status).toBe(400);
    expect((await handle(post("/v1/discussions", { context: CONTEXT, previews: [] , prompt_version: DISCUSSION_PROMPT_VERSION}, token), ENV, store, { fetcher })).status).toBe(400);
    expect((await handle(post("/v1/discussions", { context: CONTEXT, prompt_version: "2026-10-09.1" }, token), ENV, store, { fetcher })).status).toBe(400);
    expect((await handle(post("/v1/discussions", { context: CONTEXT }, token), ENV, store, { fetcher })).status).toBe(400);
    // Context 1.2.0 asks for the short form: only the prompt written for it is sent it.
    const earlier = await handle(post("/v1/discussions", { context: CONTEXT_1_2, prompt_version: DISCUSSION_PREVIOUS_PROMPT_VERSION }, token), ENV, store, { fetcher });
    expect([earlier.status, await earlier.json()]).toEqual([400, { code: "request_invalid" }]);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("is disabled without the configured limits, like proposals", async () => {
    const store = new MemoryStore(), token = await device(store);
    const fetcher = vi.fn();
    const response = await handle(post("/v1/discussions", { context: CONTEXT, prompt_version: DISCUSSION_PROMPT_VERSION }, token),
      { ...ENV, MONTHLY_BUDGET_USD: undefined }, store, { fetcher });
    expect(response.status).toBe(503);
    expect(await response.json()).toEqual({ code: "proposal_service_disabled" });
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("repairs once and then reports invalid output", async () => {
    const store = new MemoryStore(), token = await device(store);
    const fetcher = vi.fn(async () => modelReply(JSON.stringify({ implications: "not a list" })));
    const response = await handle(post("/v1/discussions", { context: CONTEXT, prompt_version: DISCUSSION_PROMPT_VERSION }, token), ENV, store, { fetcher });
    expect(response.status).toBe(502);
    expect(await response.json()).toEqual({ code: "model_output_invalid" });
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it("checks the shape only; numbers and claims are checked by the local API", () => {
    expect(hasDiscussionShape(DRAFT)).toBe(true);
    expect(hasDiscussionShape({ ...DRAFT, references: ["doi"] })).toBe(false);
    // The local API rejects a draft with no interpretation or an empty point; the relay repairs it instead of returning it.
    expect(hasDiscussionShape({ ...DRAFT, implications: [] })).toBe(false);
    expect(hasDiscussionShape({ ...DRAFT, next_steps: [" "] })).toBe(false);
    expect(hasDiscussionShape({ implications: ["a"], alternatives: [], next_steps: [] })).toBe(true);
    expect(discussionPayload({ apiKey: "k", model: "m", maxOutputTokens: 2000 }, CONTEXT).text.format.schema)
      .toMatchObject({ additionalProperties: false, required: ["implications", "alternatives", "next_steps"] });
  });

  it("keeps installed clients on the legacy prompt and the OpenAI model", async () => {
    const store = new MemoryStore(), token = await device(store);
    const fetcher = vi.fn(async () => modelReply(JSON.stringify(DRAFT)));
    const env = { ...ENV, ...CLAUDE };
    const response = await handle(post("/v1/discussions", { context: CONTEXT, prompt_version: DISCUSSION_LEGACY_PROMPT_VERSION }, token), env, store, { fetcher });
    expect(await response.json()).toEqual({ draft: DRAFT, model: "gpt-6.1-sol", prompt_version: DISCUSSION_LEGACY_PROMPT_VERSION });
    const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("https://api.openai.com/v1/responses");
    expect(JSON.parse(init.body as string).input[0].content[0].text).toBe(DISCUSSION_LEGACY_SYSTEM_PROMPT);
  });

  it("sends the redesigned context to Claude with the new prompt", async () => {
    const store = new MemoryStore(), token = await device(store);
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ type: "message", stop_reason: "end_turn",
      usage: { input_tokens: 1000, output_tokens: 200 }, content: [{ type: "text", text: JSON.stringify(SHORT) }] }), { status: 200 }));
    const context = { ...CONTEXT_1_2, result: { ...CONTEXT.result,
      metric: "positive_fraction", metric_label: "判定可能な核の陽性率", unit: "fraction of evaluable nuclei", scale: "fraction",
      metric_definition: "positive / all evaluable positive and negative nuclei before subset selection",
      channel_label: "GFP (488)", runs: [{ ...CONTEXT.result.runs[0], run: "Rep1 2021-12-01" }] } };
    const response = await handle(post("/v1/discussions", { context, prompt_version: DISCUSSION_PROMPT_VERSION }, token), { ...ENV, ...CLAUDE }, store, { fetcher });
    expect(await response.json()).toEqual({ draft: SHORT, model: CLAUDE_MODEL.model, prompt_version: DISCUSSION_PROMPT_VERSION });
    expect(fetcher).toHaveBeenCalledTimes(1);
    const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("https://api.anthropic.com/v1/messages");
    const sent = JSON.parse(init.body as string);
    // The format is forced with structured outputs (2026-12-19), not described in the prompt.
    expect(sent.system[0].text).toBe(DISCUSSION_SYSTEM_PROMPT);
    expect(JSON.parse(sent.messages[0].content[0].text)).toEqual({ context });
    expect(sent.output_config).toEqual({ effort: "medium", format: { type: "json_schema", schema: contract.discussion_draft_schema } });
  });

  it("keeps the long form's prompt on Claude for installed clients", async () => {
    const store = new MemoryStore(), token = await device(store);
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ type: "message", stop_reason: "end_turn",
      usage: { input_tokens: 1000, output_tokens: 200 }, content: [{ type: "text", text: JSON.stringify(DRAFT) }] }), { status: 200 }));
    const context = { ...CONTEXT, protocol: "result-discussion/1.1.0" };
    const response = await handle(post("/v1/discussions", { context, prompt_version: DISCUSSION_PREVIOUS_PROMPT_VERSION }, token), { ...ENV, ...CLAUDE }, store, { fetcher });
    expect(await response.json()).toEqual({ draft: DRAFT, model: CLAUDE_MODEL.model, prompt_version: DISCUSSION_PREVIOUS_PROMPT_VERSION });
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(JSON.parse((fetcher.mock.calls[0] as unknown as [string, RequestInit])[1].body as string).system[0].text.startsWith(DISCUSSION_PREVIOUS_SYSTEM_PROMPT)).toBe(true);
  });
});

// The relay's diagnostic headers (docs/proposal-service.md): codes and counts only, never the model's text.
describe("result discussion diagnostic headers", () => {
  const MARKER = "MARKER-a7f3";
  const marked = { implications: [`${MARKER} 核小体が縮小する。`], alternatives: [`${MARKER} 細胞密度でも説明できる。`],
    next_steps: [`${MARKER} 5-EU で確かめる。`] };
  const thinkingOnly = () => new Response(JSON.stringify({ type: "message", stop_reason: "end_turn",
    usage: { input_tokens: 1000, output_tokens: 200 }, content: [{ type: "thinking", thinking: MARKER }] }), { status: 200 });
  const claudeReply = (text: string) => new Response(JSON.stringify({ type: "message", stop_reason: "end_turn",
    usage: { input_tokens: 1000, output_tokens: 200 }, content: [{ type: "text", text }] }), { status: 200 });

  async function discuss(replies: Response[], options: { promptVersion?: string; context?: unknown; env?: Env } = {}) {
    const store = new MemoryStore(), token = await device(store);
    const fetcher = vi.fn();
    for (const reply of replies) fetcher.mockResolvedValueOnce(reply);
    const response = await handle(post("/v1/discussions", { context: options.context ?? CONTEXT_1_2,
      prompt_version: options.promptVersion ?? DISCUSSION_PROMPT_VERSION }, token), options.env ?? ENV, store, { fetcher });
    const headers = Object.fromEntries([...response.headers].filter(([name]) => name.startsWith("cytellect-")));
    // No header carries the model's text, whatever the outcome.
    expect(JSON.stringify([...response.headers])).not.toContain(MARKER);
    expect(response.headers.get("cache-control")).toBe("no-store");
    return { status: response.status, body: await response.json(), headers, fetcher };
  }

  it("reports one call and no correction when the first answer has the form", async () => {
    const { status, body, headers } = await discuss([modelReply(JSON.stringify(marked))]);
    expect([status, body]).toEqual([200, { draft: marked, model: "gpt-6.1-sol", prompt_version: DISCUSSION_PROMPT_VERSION }]);
    expect(headers).toEqual({ "cytellect-model-calls": "1" });
  });

  it("names the form's correction with the first answer's counts, and the message sent to the model is unchanged", async () => {
    const first = { implications: [`${MARKER}一。`, "二。", "三。", "四。"], alternatives: ["一。", `${MARKER}${"あ".repeat(130)}`, "三。"],
      next_steps: ["一。", `${"𠮷".repeat(141)}`, "三。"] };
    const { body, headers, fetcher } = await discuss([modelReply(JSON.stringify(first)), modelReply(JSON.stringify(marked))]);
    expect(body).toEqual({ draft: marked, model: "gpt-6.1-sol", prompt_version: DISCUSSION_PROMPT_VERSION });
    expect(headers).toEqual({ "cytellect-model-calls": "2",
      "cytellect-correction": "form; implications=4; alternatives=3; next_steps=3; long=2; longest=141",
      "cytellect-correction-result": "applied" });
    const repair = JSON.parse((fetcher.mock.calls[1] as unknown as [string, RequestInit])[1].body as string).input[1].content[1].text;
    expect(repair).toBe(`The previous output was rejected: ${discussionFormIssue(first)}. Return a corrected object.`);
  });

  it("reports applied_still_off with the returned answer's counts when the correction still misses the form", async () => {
    const first = { ...marked, implications: ["一。", "二。", "三。", "四。"] };
    const second = { implications: ["一。", "二。", "三。", "四。", `${MARKER}五。`], alternatives: ["一。", "二。"],
      next_steps: ["一。", "𠮷".repeat(200), "三。"] };
    const { body, headers } = await discuss([modelReply(JSON.stringify(first)), modelReply(JSON.stringify(second))]);
    // The corrected answer is returned as before; only the headers say it is still off.
    expect(body).toEqual({ draft: second, model: "gpt-6.1-sol", prompt_version: DISCUSSION_PROMPT_VERSION });
    expect(headers).toEqual({ "cytellect-model-calls": "2",
      "cytellect-correction": "form; implications=4; alternatives=1; next_steps=1; long=0; longest=24",
      "cytellect-correction-result": "applied_still_off",
      "cytellect-correction-after": "implications=5; alternatives=2; next_steps=3; long=1; longest=200" });
    // An answer corrected for another reason is checked for the form too.
    const after = await discuss([modelReply(`${MARKER} not json`), modelReply(JSON.stringify(second))]);
    expect(after.body.draft).toEqual(second);
    expect(after.headers).toEqual({ "cytellect-model-calls": "2", "cytellect-correction": "not_json",
      "cytellect-correction-result": "applied_still_off",
      "cytellect-correction-after": "implications=5; alternatives=2; next_steps=3; long=1; longest=200" });
  });

  it("reports kept_first when the form's correction fails or is unusable", async () => {
    const first = { ...marked, alternatives: ["一。", "二。", "三。"] };
    for (const second of [new Response("{}", { status: 500 }), modelReply(`${MARKER} not json`),
      modelReply(JSON.stringify({ implications: MARKER })), thinkingOnly()]) {
      const { status, body, headers } = await discuss([modelReply(JSON.stringify(first)), second]);
      expect([status, body.draft]).toEqual([200, first]);
      expect(headers).toEqual({ "cytellect-model-calls": "2",
        "cytellect-correction": "form; implications=1; alternatives=3; next_steps=1; long=0; longest=23",
        "cytellect-correction-result": "kept_first" });
    }
  });

  it("names a first answer that is not JSON or misses the schema", async () => {
    for (const [first, reason] of [[`${MARKER} no object`, "not_json"], [JSON.stringify({ implications: MARKER }), "schema"],
      [JSON.stringify({ ...marked, implications: [] }), "schema"]]) {
      const { body, headers } = await discuss([modelReply(first), modelReply(JSON.stringify(marked))]);
      expect(body).toEqual({ draft: marked, model: "gpt-6.1-sol", prompt_version: DISCUSSION_PROMPT_VERSION });
      expect(headers).toEqual({ "cytellect-model-calls": "2", "cytellect-correction": reason, "cytellect-correction-result": "applied" });
    }
  });

  it("names the last unusable answer of a failure, with the calls made", async () => {
    for (const [replies, reason, calls] of [
      [[modelReply(`${MARKER} a`), modelReply(`${MARKER} b`)], "not_json", "2"],
      [[modelReply(`${MARKER} a`), modelReply(JSON.stringify({ implications: MARKER }))], "schema", "2"],
      [[new Response(`{"status":"completed","output":"${MARKER}`, { status: 200 })], "unreadable_body", "1"],
      [[modelReply(`${MARKER} a`), new Response(`${MARKER}`, { status: 200 })], "unreadable_body", "2"],
      [[new Response(JSON.stringify({ status: "completed", output: [], usage: { input_tokens: 1000, output_tokens: 200 } }), { status: 200 }),
        modelReply(`${MARKER} b`)], "not_json", "2"],
    ] as [Response[], string, string][]) {
      const { status, body, headers } = await discuss(replies);
      expect([status, body]).toEqual([502, { code: "model_output_invalid" }]);
      expect(headers).toEqual({ "cytellect-model-calls": calls, "cytellect-failure": reason });
    }
  });

  it("names an answer without a text block (Claude)", async () => {
    const env = { ...ENV, ...CLAUDE };
    const failed = await discuss([thinkingOnly(), thinkingOnly()], { env });
    expect([failed.status, failed.body, failed.headers]).toEqual([502, { code: "model_output_invalid" },
      { "cytellect-model-calls": "2", "cytellect-failure": "no_text", "cytellect-answer-format": "forced" }]);
    const corrected = await discuss([thinkingOnly(), claudeReply(JSON.stringify(marked))], { env });
    expect(corrected.body).toEqual({ draft: marked, model: CLAUDE_MODEL.model, prompt_version: DISCUSSION_PROMPT_VERSION });
    expect(corrected.headers).toEqual({ "cytellect-model-calls": "2", "cytellect-correction": "no_text", "cytellect-correction-result": "applied",
      "cytellect-answer-format": "forced" });
  });

  it("asks no form correction of the earlier prompt versions", async () => {
    const long = { implications: ["一", "二", "三", "四"], alternatives: [], next_steps: [`${MARKER}${"x".repeat(300)}`] };
    for (const promptVersion of [DISCUSSION_PREVIOUS_PROMPT_VERSION, DISCUSSION_LEGACY_PROMPT_VERSION]) {
      const { body, headers, fetcher } = await discuss([modelReply(JSON.stringify(long))],
        { promptVersion, context: { ...CONTEXT, protocol: "result-discussion/1.1.0" } });
      expect(body).toEqual({ draft: long, model: "gpt-6.1-sol", prompt_version: promptVersion });
      expect(headers).toEqual({ "cytellect-model-calls": "1" });
      expect(fetcher).toHaveBeenCalledTimes(1);
    }
  });
});

// Structured outputs on the Claude route (2026-12-19, the owner's decision; anthropic.ts). Fake fetchers only.
describe("result discussion format on Claude", () => {
  const SYSTEM: Record<string, string> = { [DISCUSSION_PROMPT_VERSION]: DISCUSSION_SYSTEM_PROMPT, [DISCUSSION_SHORT_PROMPT_VERSION]: DISCUSSION_SHORT_SYSTEM_PROMPT,
    [DISCUSSION_PREVIOUS_PROMPT_VERSION]: DISCUSSION_PREVIOUS_SYSTEM_PROMPT, [DISCUSSION_LEGACY_PROMPT_VERSION]: DISCUSSION_LEGACY_SYSTEM_PROMPT };
  const claude = (fetcher: unknown, promptVersion: string) => ({ apiKey: "test-only", provider: "anthropic" as const,
    model: CLAUDE_MODEL.model, maxOutputTokens: 8000, promptVersion, fetcher: fetcher as typeof fetch });
  const claudeReply = (text: string) => new Response(JSON.stringify({ type: "message", stop_reason: "end_turn",
    usage: { input_tokens: 1000, output_tokens: 200 }, content: [{ type: "thinking", thinking: "" }, { type: "text", text }] }), { status: 200 });
  const sentBody = (fetcher: ReturnType<typeof vi.fn>, call: number) =>
    JSON.parse((fetcher.mock.calls[call] as unknown as [string, RequestInit])[1].body as string);

  it("forces the discussion schema beside the effort for every accepted prompt version", async () => {
    for (const promptVersion of DISCUSSION_PROMPT_VERSIONS) {
      const fetcher = vi.fn(async () => claudeReply(JSON.stringify(SHORT)));
      const result = await draftDiscussion({ ...claude(fetcher, promptVersion), reasoningEffort: "low" }, CONTEXT_1_2);
      expect(result).toMatchObject({ draft: SHORT, calls: 1 });
      const sent = sentBody(fetcher, 0);
      expect(sent.output_config).toEqual({ effort: "low", format: { type: "json_schema", schema: contract.discussion_draft_schema } });
      // Interpretations first, as the researcher reads them; contract.json keeps its sorted keys.
      expect(Object.keys(sent.output_config.format.schema.properties)).toEqual(["implications", "alternatives", "next_steps"]);
      expect(sent.output_config.format.schema.required).toEqual(["implications", "alternatives", "next_steps"]);
      // The researcher-facing prompt is unchanged; the prose description of the format is left out.
      expect(sent.system[0].text).toBe(SYSTEM[promptVersion]);
      expect(sent.system[0].text).not.toContain("Answer format");
    }
  });

  it("sends a schema within the feature's documented limits, unchanged from the contract", () => {
    // Supported: object, array, string; additionalProperties false on every object; no length or numeric constraints.
    const allowed = new Set(["type", "properties", "required", "additionalProperties", "items"]);
    const visit = (node: Record<string, unknown>) => {
      for (const key of Object.keys(node)) expect(allowed.has(key)).toBe(true);
      if (node.type === "object") expect(node.additionalProperties).toBe(false);
      for (const child of Object.values((node.properties ?? {}) as Record<string, Record<string, unknown>>)) visit(child);
      if (node.items) visit(node.items as Record<string, unknown>);
    };
    visit(contract.discussion_draft_schema as Record<string, unknown>);
  });

  it("orders the forced schema's headings as the researcher reads them and is otherwise the contract's schema", () => {
    const schema = DISCUSSION_FORCED_FORMAT.schema;
    // Fails when the contract gains or loses a heading and DISCUSSION_HEADING_ORDER is not updated.
    expect(Object.keys(schema.properties)).toEqual([...DISCUSSION_HEADING_ORDER]);
    expect(schema.required).toEqual([...DISCUSSION_HEADING_ORDER]);
    expect(new Set(Object.keys(contract.discussion_draft_schema.properties))).toEqual(new Set(DISCUSSION_HEADING_ORDER));
    expect(JSON.stringify(Object.keys(schema))).toBe(JSON.stringify(Object.keys(contract.discussion_draft_schema)));
    expect(schema).toEqual(contract.discussion_draft_schema);
    expect(Object.keys(contract.discussion_draft_schema.properties)).toEqual(["alternatives", "implications", "next_steps"]);
    // A heading the list does not name is kept after the named ones, never dropped.
    const grown = orderedDiscussionSchema({ properties: { a_new: {}, alternatives: {}, implications: {}, next_steps: {} },
      required: ["a_new", "alternatives", "implications", "next_steps"] });
    expect(Object.keys(grown.properties)).toEqual(["implications", "alternatives", "next_steps", "a_new"]);
    expect(grown.required).toEqual(["implications", "alternatives", "next_steps", "a_new"]);
  });

  it("parses a forced answer as before and forces the short form's correction too", async () => {
    const first = { ...SHORT, alternatives: ["一。", "二。", "三。"] };
    const fetcher = vi.fn().mockResolvedValueOnce(claudeReply(JSON.stringify(first))).mockResolvedValueOnce(claudeReply(JSON.stringify(SHORT)));
    const result = await draftDiscussion(claude(fetcher, DISCUSSION_PROMPT_VERSION), CONTEXT_1_2);
    expect(result).toMatchObject({ draft: SHORT, calls: 2, correctionResult: "applied",
      correction: "form; implications=1; alternatives=3; next_steps=1; long=0; longest=27" });
    for (const call of [0, 1]) {
      expect(sentBody(fetcher, call).output_config.format).toEqual({ type: "json_schema", schema: contract.discussion_draft_schema });
    }
    expect(sentBody(fetcher, 1).messages[0].content.at(-1).text).toBe(`The previous output was rejected: ${discussionFormIssue(first)}. Return a corrected object.`);
  });

  it("keeps the route's diagnostic headers for a forced answer", async () => {
    const store = new MemoryStore(), token = await device(store);
    const first = { ...SHORT, implications: ["一。", "二。", "三。", "四。"] };
    const fetcher = vi.fn().mockResolvedValueOnce(claudeReply(JSON.stringify(first))).mockResolvedValueOnce(claudeReply(JSON.stringify(SHORT)));
    const response = await handle(post("/v1/discussions", { context: CONTEXT_1_2, prompt_version: DISCUSSION_PROMPT_VERSION }, token),
      { ...ENV, ...CLAUDE }, store, { fetcher });
    expect(await response.json()).toEqual({ draft: SHORT, model: CLAUDE_MODEL.model, prompt_version: DISCUSSION_PROMPT_VERSION });
    expect(Object.fromEntries([...response.headers].filter(([name]) => name.startsWith("cytellect-")))).toEqual({
      "cytellect-model-calls": "2", "cytellect-correction": "form; implications=4; alternatives=1; next_steps=1; long=0; longest=25",
      "cytellect-correction-result": "applied", "cytellect-answer-format": "forced" });
    expect(sentBody(fetcher, 1).output_config.format.type).toBe("json_schema");
  });
});

// SHA-256 of the OpenAI Responses bodies before the Claude discussion route forced its format: they must not change.
describe("OpenAI request bodies", () => {
  it("are unchanged for discussions and proposals", async () => {
    const fetcher = vi.fn(async (_url: unknown, _init?: RequestInit) => new Response("{}", { status: 500 }));
    const settings = { apiKey: "sk-test", model: "gpt-6.1-sol", maxOutputTokens: 8000, fetcher: fetcher as unknown as typeof fetch };
    await draftProposal({ ...settings, promptVersion: PROMPT_VERSION }, { goal: "g" }, []).catch(() => undefined);
    // Prompt 2026-12-18.1's body is unchanged for installed clients (the newer prompt has its own text).
    await draftDiscussion({ ...settings, promptVersion: DISCUSSION_SHORT_PROMPT_VERSION }, { a: 1 }).catch(() => undefined);
    const digests = await Promise.all(fetcher.mock.calls.map(async ([url, init]) => {
      expect(url).toBe("https://api.openai.com/v1/responses");
      const body = init?.body as string;
      expect(JSON.parse(body)).not.toHaveProperty("output_config");
      const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(body));
      return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
    }));
    expect(digests).toEqual(["c2136bd4fd7aa36c76b79478d0b86360d275caee2a276afed25c9f839962ed04",
      "71cb3f75ccde9e67acfd13fac5913ed33069c9c52c132d693e6e89815e1058c4"]);
    expect(JSON.parse(fetcher.mock.calls[1][1]?.body as string)).toEqual(discussionPayload({ ...settings, promptVersion: DISCUSSION_SHORT_PROMPT_VERSION }, { a: 1 }));
  });
});

// The provider rejects a forced format with HTTP 400: the same call is sent once more with the format described.
describe("result discussion fallback to the described format", () => {
  const claudeReply = (text: string) => new Response(JSON.stringify({ type: "message", stop_reason: "end_turn",
    usage: { input_tokens: 1000, output_tokens: 200 }, content: [{ type: "text", text }] }), { status: 200 });
  const providerError = (status: number, type: string) =>
    new Response(JSON.stringify({ type: "error", error: { type, message: "private detail" } }), { status });
  const bodyOf = (fetcher: ReturnType<typeof vi.fn>, call: number) =>
    JSON.parse((fetcher.mock.calls[call] as unknown as [string, RequestInit])[1].body as string);

  async function discuss(replies: Response[]) {
    const store = new MemoryStore(), token = await device(store);
    const fetcher = vi.fn();
    for (const reply of replies) fetcher.mockResolvedValueOnce(reply);
    const response = await handle(post("/v1/discussions", { context: CONTEXT_1_2, prompt_version: DISCUSSION_PROMPT_VERSION }, token),
      { ...ENV, ...CLAUDE }, store, { fetcher, pause: async () => {} });
    const headers = Object.fromEntries([...response.headers].filter(([name]) => name.startsWith("cytellect-")));
    expect(JSON.stringify([...response.headers])).not.toContain("private");
    return { status: response.status, body: await response.json(), headers, fetcher };
  }

  it("sends the same call described after a 400 and reports described_fallback", async () => {
    const { status, body, headers, fetcher } = await discuss([providerError(400, "invalid_request_error"), claudeReply(JSON.stringify(SHORT))]);
    expect([status, body]).toEqual([200, { draft: SHORT, model: CLAUDE_MODEL.model, prompt_version: DISCUSSION_PROMPT_VERSION }]);
    expect(headers).toEqual({ "cytellect-model-calls": "1", "cytellect-answer-format": "described_fallback" });
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(bodyOf(fetcher, 0).output_config.format.type).toBe("json_schema");
    const described = bodyOf(fetcher, 1);
    expect(described.system[0].text).toContain("Answer format: reply with exactly one JSON object");
    expect(described.output_config).toEqual({ effort: "medium" });
    expect(described.messages).toEqual(bodyOf(fetcher, 0).messages);
  });

  it("keeps the present failure when the described retry is rejected too, without a loop", async () => {
    const { status, body, headers, fetcher } = await discuss([providerError(400, "invalid_request_error"), providerError(400, "invalid_request_error"),
      claudeReply(JSON.stringify(SHORT))]);
    // The provider refused before generating, so the relay says no call was billed (cost controls).
    expect([status, body]).toEqual([503, { code: "model_unavailable", provider_http_status: 400, provider_error_code: "invalid_request_error", billed: false }]);
    expect(headers).toEqual({});
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it("resends the same forced call once after congestion or a momentary failure that billed nothing", async () => {
    for (const [status, type] of [[500, "api_error"], [529, "overloaded_error"], [429, "rate_limit_error"]] as [number, string][]) {
      const recovered = await discuss([providerError(status, type), claudeReply(JSON.stringify(SHORT))]);
      expect([recovered.status, recovered.body.draft]).toEqual([200, SHORT]);
      expect(recovered.headers).toEqual({ "cytellect-model-calls": "1", "cytellect-answer-format": "forced" });
      expect(bodyOf(recovered.fetcher, 1)).toEqual(bodyOf(recovered.fetcher, 0));
      const failed = await discuss([providerError(status, type), providerError(status, type), claudeReply(JSON.stringify(SHORT))]);
      expect([failed.status, failed.body]).toEqual([503, { code: "model_unavailable", provider_http_status: status, provider_error_code: type, billed: false }]);
      expect(failed.fetcher).toHaveBeenCalledTimes(2);
    }
  });

  it("does not resend a failure that may have been billed or that a resend cannot change", async () => {
    for (const failure of [new Response("<html>Bad Gateway</html>", { status: 502 }), new Response(null, { status: 529 }),
      providerError(401, "authentication_error"), providerError(404, "not_found_error")]) {
      const result = await discuss([failure, claudeReply(JSON.stringify(SHORT))]);
      expect(result.status).toBe(503);
      expect(result.fetcher).toHaveBeenCalledTimes(1);
    }
  });

  it("corrects an answer whose forced format did not hold, without reading its text", async () => {
    const cut = new Response(JSON.stringify({ type: "message", stop_reason: "schema_enforcement_failed",
      usage: { input_tokens: 1000, output_tokens: 200 }, content: [{ type: "text", text: JSON.stringify(SHORT) }] }), { status: 200 });
    const { status, body, headers } = await discuss([cut, claudeReply(JSON.stringify(SHORT))]);
    expect([status, body.draft]).toEqual([200, SHORT]);
    expect(headers).toMatchObject({ "cytellect-model-calls": "2", "cytellect-correction": "schema", "cytellect-correction-result": "applied" });
  });

  it("sends the correction described after a fallback, and reports it on a model_output_invalid failure", async () => {
    const first = { ...SHORT, implications: ["一。", "二。", "三。", "四。"] };
    const corrected = await discuss([providerError(400, "invalid_request_error"), claudeReply(JSON.stringify(first)),
      claudeReply(JSON.stringify(SHORT))]);
    expect(corrected.body.draft).toEqual(SHORT);
    expect(corrected.headers).toEqual({ "cytellect-model-calls": "2",
      "cytellect-correction": "form; implications=4; alternatives=1; next_steps=1; long=0; longest=25",
      "cytellect-correction-result": "applied", "cytellect-answer-format": "described_fallback" });
    expect(corrected.fetcher).toHaveBeenCalledTimes(3);
    const correction = bodyOf(corrected.fetcher, 2);
    expect(correction.output_config).toEqual({ effort: "medium" });
    expect(correction.system[0].text).toContain("Answer format");
    expect(correction.messages[0].content.at(-1).text).toContain("The previous output was rejected");

    const failed = await discuss([providerError(400, "invalid_request_error"), claudeReply("not json"), claudeReply("still not json")]);
    expect([failed.status, failed.body]).toEqual([502, { code: "model_output_invalid" }]);
    expect(failed.headers).toEqual({ "cytellect-model-calls": "2", "cytellect-failure": "not_json", "cytellect-answer-format": "described_fallback" });
  });

  it("reports forced on a forced success, and nothing on the proposal or OpenAI routes", async () => {
    const forced = await discuss([claudeReply(JSON.stringify(SHORT))]);
    expect(forced.headers).toEqual({ "cytellect-model-calls": "1", "cytellect-answer-format": "forced" });
    const openai = vi.fn(async () => modelReply(JSON.stringify(SHORT)));
    const result = await draftDiscussion({ apiKey: "sk-test", model: "gpt-6.1-sol", maxOutputTokens: 8000,
      promptVersion: DISCUSSION_PROMPT_VERSION, fetcher: openai as unknown as typeof fetch }, CONTEXT_1_2);
    expect(result).not.toHaveProperty("answerFormat");
  });
});
