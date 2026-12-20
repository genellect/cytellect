import { describe, expect, it, vi } from "vitest";
import { checkRequest, handle, readConfig, worstCaseUsd, type Env } from "./index";
import { hasDraftShape, observedCost, PROMPT_VERSION, NUCLEAR_FILTER_PREVIOUS_PROMPT_VERSION } from "./openai";
import { MemoryStore } from "./store";
import { redeemSupport } from "./test-support";

const DRAFT = {
  recipe: "nuclear-intensity",
  channels: [{ token: "dapi", stain: "DAPI", role: "nuclear", reason: "核染色" }],
  metrics: [{ metric: "area", channel: null, region: "nucleus" }],
  statistics: { kind: "descriptive", test: null, omnibus: null, association: null, x: null, y: null },
  additional_analyses: [],
  figures: [{ kind: "field-distribution", metric: "area", channel: null, region: "nucleus", analysis_index: 0 }],
  missing_information: [],
  reference_ids: ["senft-2023"],
  rationale: "核面積の分布を視野ごとに示す。",
};
const CONTEXT = { protocol: "1.1.0", goal: "核面積", channels: [{ token: "dapi", stain: "DAPI", role: "nuclear" }], field_count: 2 };

const ENV: Env = {
  DB: undefined as never, OPENAI_API_KEY: "sk-test", OPENAI_MODEL: "gpt-6.1-sol", ADMIN_TOKEN: "admin-token-0123456789abcdef",
  MONTHLY_BUDGET_USD: "1", PRICE_INPUT_USD_PER_MTOK: "2", PRICE_OUTPUT_USD_PER_MTOK: "10", PRICE_CACHED_INPUT_USD_PER_MTOK: "0.10", PRICE_CACHE_WRITE_USD_PER_MTOK: "2.50",
};

function modelReply(text: string, usage = { input_tokens: 1000, output_tokens: 200 }) {
  return new Response(JSON.stringify({ status: "completed", output: [{ type: "message", content: [{ type: "output_text", text }] }], usage }), { status: 200 });
}

function post(path: string, body: unknown, token?: string) {
  return new Request(`https://proposal.example${path}`, {
    method: "POST", body: JSON.stringify(body), headers: { "idempotency-key": crypto.randomUUID(), ...(token ? { authorization: `Bearer ${token}` } : {}) },
  });
}

async function device(store: MemoryStore, env = ENV) {
  const invited = await handle(post("/v1/admin/invitations", {}, env.ADMIN_TOKEN), env, store);
  const { invitation } = await invited.json() as { invitation: string };
  const limiter = await redeemSupport();
  const redeemed = await handle(post("/v1/devices", { invitation }), { ...env, ...limiter.env }, store, limiter.options);
  expect(redeemed.status).toBe(201);
  // One-use invitation.
  expect((await handle(post("/v1/devices", { invitation }), { ...env, ...limiter.env }, store, limiter.options)).status).toBe(403);
  return (await redeemed.json() as { device_token: string }).device_token;
}

describe("proposal service", () => {
  it.each([PROMPT_VERSION,NUCLEAR_FILTER_PREVIOUS_PROMPT_VERSION])("negotiates the requested refinement generation: %s",async promptVersion=>{
    const store=new MemoryStore(),token=await device(store);
    const fetcher=vi.fn(async()=>modelReply(JSON.stringify(DRAFT)));
    const response=await handle(post("/v1/proposals",{context:CONTEXT,prompt_version:promptVersion},token),ENV,store,{fetcher});
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({draft:DRAFT,model:ENV.OPENAI_MODEL,prompt_version:promptVersion});
    const payload=JSON.parse((fetcher.mock.calls[0] as unknown as [string,RequestInit])[1].body as string);
    expect(payload.input[0].content[0].text).toContain(promptVersion===PROMPT_VERSION?"cellpose-sam-ncl-parent/4.3.0":"cellpose-sam-ncl-parent/4.2.1");
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
  it.each(["invalid_json_schema", "insufficient_quota", "private-unknown-code"])("returns only sanitized authenticated provider diagnostics: %s", async providerCode => {
    const store = new MemoryStore(), token = await device(store);
    const fetcher = vi.fn(async () => Response.json({ error: { code: providerCode, message: "private-key private-research-context", param: "private-field" } },
      { status: 400, headers: { "x-request-id": "private-request-id" } }));
    const denied = await handle(post("/v1/proposals", { context: CONTEXT }), ENV, store, { fetcher });
    expect(await denied.json()).toEqual({ code: "unauthorized" });
    expect(fetcher).not.toHaveBeenCalled();
    const response = await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher });
    expect(response.status).toBe(503);
    const body = await response.json();
    expect(body).toEqual({ code: "model_unavailable", provider_http_status: 400,
      ...(providerCode === "private-unknown-code" ? {} : { provider_error_code: providerCode }), billed: false });
    expect(JSON.stringify(body)).not.toContain("private");
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
  it("returns a draft with store:false, the strict schema and no stored content", async () => {
    const store = new MemoryStore();
    const token = await device(store);
    const fetcher = vi.fn(async () => modelReply(JSON.stringify(DRAFT)));
    const log = vi.spyOn(console, "log");
    const response = await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher });
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ draft: DRAFT, model: "gpt-6.1-sol", prompt_version: "2026-10-06.1" });
    const sent = JSON.parse((fetcher.mock.calls[0] as unknown as [string, RequestInit])[1].body as string);
    expect(sent.store).toBe(false);
    expect(sent.reasoning).toEqual({ effort: "medium" });
    expect(sent.service_tier).toBe("default");
    expect(sent.text.format).toMatchObject({ type: "json_schema", strict: true, name: "cytellect_proposal" });
    expect(sent.input[1].content[0].text).toContain("核面積");
    expect([...store.spent.values()]).toEqual([(1000 * 2.5 + 200 * 10) / 1e6]);
    expect(store.reservations.size).toBe(0);
    expect(log).not.toHaveBeenCalled();
    expect(JSON.stringify([...store.invitations, ...store.devices, ...store.hourly, ...store.settlements])).not.toContain("核面積");
  });

  it("is disabled without a complete operator configuration and rejects unknown devices", async () => {
    expect(readConfig({ ...ENV, MONTHLY_BUDGET_USD: "" })).toBeNull();
    expect(readConfig({ ...ENV, OPENAI_API_KEY: undefined })).toBeNull();
    const store = new MemoryStore();
    const token = await device(store);
    const fetcher = vi.fn();
    expect((await handle(post("/v1/proposals", { context: CONTEXT }, token), { ...ENV, PRICE_OUTPUT_USD_PER_MTOK: "0" }, store, { fetcher })).status).toBe(503);
    expect((await handle(post("/v1/proposals", { context: CONTEXT }, "x".repeat(43)), ENV, store, { fetcher })).status).toBe(401);
    expect((await handle(post("/v1/admin/invitations", {}, "wrong-admin-token-000000"), ENV, store)).status).toBe(401);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("enforces the device's allowance and the monthly budget, not a monthly request count, before calling the model", async () => {
    const store = new MemoryStore();
    const token = await device(store);
    const fetcher = vi.fn(async () => modelReply(JSON.stringify(DRAFT)));
    // The previous monthly count (DEVICE_MONTHLY_REQUESTS) is neither required nor applied.
    const counted = { ...ENV, DEVICE_MONTHLY_REQUESTS: "3" };
    for (let index = 0; index < 5; index += 1) {
      expect((await handle(post("/v1/proposals", { context: CONTEXT }, token), counted, store, { fetcher })).status).toBe(200);
    }
    const now = Date.UTC(2026, 9, 15, 12);
    const tight = { ...ENV, MONTHLY_BUDGET_USD: "0.0001" };
    const second = await device(store, tight);
    const budget = await handle(post("/v1/proposals", { context: CONTEXT }, second), tight, store, { fetcher, now: () => now });
    expect([budget.status, await budget.json()]).toEqual([429, { code: "monthly_budget_exhausted", resets_at: "2026-11-01T00:00:00.000Z" }]);
    expect(budget.headers.get("cache-control")).toBe("no-store");
    expect(fetcher).toHaveBeenCalledTimes(5);
    expect(store.settlements.size).toBe(5);
  });

  it("concurrent reservations cannot together exceed the budget, and unsettled ones keep counting", async () => {
    const store = new MemoryStore();
    expect(await store.reserve("a", "2026-10", 0.6, 1, 0)).toBe(true);
    expect(await store.reserve("b", "2026-10", 0.6, 1, 1)).toBe(false);
    // A crashed request never settles; its possible cost still holds budget hours later.
    expect(await store.reserve("c", "2026-10", 0.6, 1, 86_400_000)).toBe(false);
    expect(await store.unsettled("2026-10")).toBeCloseTo(0.6);
  });

  it("repairs unusable output at most once and settles the reservation on failure", async () => {
    const store = new MemoryStore();
    const token = await device(store);
    const fetcher = vi.fn(async () => modelReply("{\"recipe\": \"none\"}"));
    const response = await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher });
    expect([response.status, (await response.json() as { code: string }).code]).toEqual([502, "model_output_invalid"]);
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(store.reservations.size).toBe(0);
    expect([...store.spent.values()][0]).toBeGreaterThan(0);
    const refusal = vi.fn(async () => new Response(JSON.stringify({ status: "completed", output: [{ type: "message", content: [{ type: "refusal", refusal: "no" }] }] })));
    const refused = await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher: refusal });
    expect([refused.status, refusal.mock.calls.length]).toEqual([502, 1]);
  });

  it("rejects oversize goals, extra fields and non-PNG previews before any call", async () => {
    const store = new MemoryStore();
    const token = await device(store);
    const fetcher = vi.fn();
    const cases = [
      { context: { ...CONTEXT, goal: "x".repeat(2001) } },
      { context: CONTEXT, path: "C:/private/a.tif" },
      { context: CONTEXT, previews: [{ channel: "dapi", png_base64: "/9j/4AAQSkZJRg==" }] },
      { context: CONTEXT, previews: Array.from({ length: 7 }, () => ({ channel: "dapi", png_base64: "iVBORw0KGgo=" })) },
    ];
    for (const body of cases) expect((await handle(post("/v1/proposals", body, token), ENV, store, { fetcher })).status).toBe(400);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("checks the draft's top-level keys against the shared contract", () => {
    expect(hasDraftShape(DRAFT)).toBe(true);
    expect(hasDraftShape({ ...DRAFT, code: "run()" })).toBe(false);
    expect(hasDraftShape([])).toBe(false);
    expect(hasDraftShape({ ...DRAFT, metrics: [{ metric: "invented", channel: null, region: null }] })).toBe(false);
  });

  it("refuses unknown models, underpriced or unreviewed reasoning settings and unbounded output", () => {
    expect(readConfig(ENV)?.maxOutputTokens).toBe(8000);
    for (const changed of [
      { OPENAI_MODEL: "another-model" }, { PRICE_INPUT_USD_PER_MTOK: "1" }, { PRICE_CACHE_WRITE_USD_PER_MTOK: "2" },
      { REASONING_EFFORT: "low" }, { REASONING_EFFORT: "high" }, { MAX_OUTPUT_TOKENS: "0" }, { MAX_OUTPUT_TOKENS: "16001" },
    ]) expect(readConfig({ ...ENV, ...changed })).toBeNull();
    // The per-device limits never disable the service: a malformed value refuses requests instead.
    expect(readConfig({ ...ENV, DEVICE_MONTHLY_REQUESTS: "0.1" })).not.toBeNull();
    expect(readConfig(ENV)).toMatchObject({ deviceUsd: 5, hourlyRequests: 60 });
    expect(readConfig({ ...ENV, DEVICE_PROPOSAL_USD_MONTH: "", DEVICE_HOURLY_REQUESTS: " " })).toMatchObject({ deviceUsd: 5, hourlyRequests: 60 });
    expect(readConfig({ ...ENV, DEVICE_PROPOSAL_USD_MONTH: "2.5", DEVICE_HOURLY_REQUESTS: "10" })).toMatchObject({ deviceUsd: 2.5, hourlyRequests: 10 });
    for (const [usd, hourly] of [["five", "1.5"], ["-1", "-3"], ["NaN", "ten"]]) {
      expect(readConfig({ ...ENV, DEVICE_PROPOSAL_USD_MONTH: usd, DEVICE_HOURLY_REQUESTS: hourly })).toMatchObject({ deviceUsd: 0, hourlyRequests: 0 });
    }
    expect(readConfig({ ...ENV, REASONING_EFFORT: "low", LOW_EFFORT_EVALUATED: "true" })?.reasoningEffort).toBe("low");
  });

  it("rejects unregistered context fields, malformed scalar values and duplicate channels", () => {
    for (const extra of [
      { secret: "unregistered" }, { goal: { text: "nested" } }, { field_count: 1.5 }, { condition_count: 101 },
      { units_known: "true" }, { channels: [...CONTEXT.channels, ...CONTEXT.channels] },
      { channels: [{ ...CONTEXT.channels[0], filename: "private.tif" }] },
    ]) expect(checkRequest({ context: { ...CONTEXT, ...extra } })).toBeNull();
  });

  it("claims duplicate actions before quota or any additional model call", async () => {
    const store = new MemoryStore();
    const token = await device(store);
    const fetcher = vi.fn(async () => modelReply(JSON.stringify(DRAFT)));
    const request = post("/v1/proposals", { context: CONTEXT }, token);
    const duplicate = request.clone();
    // UUID case cannot turn a transport resend into a different paid action.
    duplicate.headers.set("idempotency-key", duplicate.headers.get("idempotency-key")!.toUpperCase());
    expect((await handle(request, ENV, store, { fetcher })).status).toBe(200);
    const response = await handle(duplicate, ENV, store, { fetcher });
    expect([response.status, await response.json()]).toEqual([409, { code: "duplicate_request" }]);
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(store.settlements.size).toBe(1);
  });

  it("accounts for both responses when a structural repair succeeds", async () => {
    const store = new MemoryStore();
    const token = await device(store);
    const fetcher = vi.fn()
      .mockResolvedValueOnce(modelReply("not-json"))
      .mockResolvedValueOnce(modelReply(JSON.stringify(DRAFT)));
    const response = await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher });
    expect(response.status).toBe(200);
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect([...store.spent.values()][0]).toBe(2 * (1000 * 2.5 + 200 * 10) / 1e6);
    expect(JSON.parse(fetcher.mock.calls[1][1].body).input[1].content.at(-1).text).toContain("rejected");
  });

  it("reports the calls, the correction and the failure in content-free headers, bodies unchanged", async () => {
    const marker = "MARKER-c41d";
    const marked = { ...DRAFT, rationale: `${marker} 核面積を示す。` };
    const diagnostics = (response: Response) => {
      expect(JSON.stringify([...response.headers])).not.toContain(marker);
      expect(response.headers.get("cache-control")).toBe("no-store");
      return Object.fromEntries([...response.headers].filter(([name]) => name.startsWith("cytellect-")));
    };
    const run = async (...replies: Response[]) => {
      const store = new MemoryStore(), token = await device(store);
      const fetcher = vi.fn();
      for (const reply of replies) fetcher.mockResolvedValueOnce(reply);
      return handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher });
    };
    const once = await run(modelReply(JSON.stringify(marked)));
    expect(diagnostics(once)).toEqual({ "cytellect-model-calls": "1" });
    expect(await once.json()).toEqual({ draft: marked, model: "gpt-6.1-sol", prompt_version: "2026-10-06.1" });
    for (const [first, reason] of [[`${marker} not json`, "not_json"], [JSON.stringify({ recipe: marker }), "schema"]]) {
      const corrected = await run(modelReply(first), modelReply(JSON.stringify(marked)));
      expect(diagnostics(corrected)).toEqual({ "cytellect-model-calls": "2", "cytellect-correction": reason, "cytellect-correction-result": "applied" });
      // Proposals have no form check: a corrected answer is applied, with no -After header.
      expect(await corrected.json()).toEqual({ draft: marked, model: "gpt-6.1-sol", prompt_version: "2026-10-06.1" });
    }
    for (const [second, reason] of [[`${marker} not json`, "not_json"], [JSON.stringify({ recipe: marker }), "schema"]]) {
      const failed = await run(modelReply(JSON.stringify({ recipe: marker })), modelReply(second));
      expect(diagnostics(failed)).toEqual({ "cytellect-model-calls": "2", "cytellect-failure": reason });
      expect([failed.status, await failed.json()]).toEqual([502, { code: "model_output_invalid" }]);
    }
    const unreadable = await run(new Response(`{"status":"completed","output":[{"text":"${marker}`, { status: 200 }));
    expect(diagnostics(unreadable)).toEqual({ "cytellect-model-calls": "1", "cytellect-failure": "unreadable_body" });
    expect([unreadable.status, await unreadable.json()]).toEqual([502, { code: "model_output_invalid" }]);
    // Two text parts are not one answer: no_text, as for an answer without text.
    const split = () => new Response(JSON.stringify({ status: "completed", usage: { input_tokens: 1000, output_tokens: 200 },
      output: [{ type: "message", content: [{ type: "output_text", text: marker }, { type: "output_text", text: marker }] }] }), { status: 200 });
    const textless = await run(split(), split());
    expect(diagnostics(textless)).toEqual({ "cytellect-model-calls": "2", "cytellect-failure": "no_text" });
    // Other failures keep their bodies and carry no diagnostic header.
    const unavailable = await run(new Response(marker, { status: 500 }));
    expect(diagnostics(unavailable)).toEqual({});
    expect(await unavailable.json()).toEqual({ code: "model_unavailable", provider_http_status: 500 });
  });

  it("rejects missing action IDs before quota or a paid request", async () => {
    const store = new MemoryStore();
    const token = await device(store);
    const fetcher = vi.fn();
    const request = post("/v1/proposals", { context: CONTEXT }, token);
    request.headers.delete("idempotency-key");
    const response = await handle(request, ENV, store, { fetcher });
    expect([response.status, await response.json()]).toEqual([400, { code: "request_id_required" }]);
    expect(store.hourly.size + store.claimedRequests.size).toBe(0);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("bounds streams without trusting Content-Length and does not call the model", async () => {
    const store = new MemoryStore();
    const token = await device(store);
    const fetcher = vi.fn();
    const request = post("/v1/proposals", { context: CONTEXT, extra: "あ".repeat(2_100_000) }, token);
    request.headers.set("content-length", "1");
    expect((await handle(request, ENV, store, { fetcher })).status).toBe(400);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("incomplete model output is classified without paying for an identical retry", async () => {
    const store = new MemoryStore();
    const token = await device(store);
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ status: "incomplete", incomplete_details: { reason: "max_output_tokens" }, output: [] })));
    const response = await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher });
    expect(await response.json()).toEqual({ code: "model_output_incomplete" });
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect([...store.spent.values()][0]).toBe(worstCaseUsd(Object.assign(readConfig(ENV)!, {promptVersion: "2026-10-06.1"}), CONTEXT, []));
  });

  it("retains full reservation when a successful answer omits usage", async () => {
    const store = new MemoryStore();
    const token = await device(store);
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ status: "completed", output: [{ type: "message", content: [{ type: "output_text", text: JSON.stringify(DRAFT) }] }] })));
    expect((await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher })).status).toBe(200);
    expect([...store.spent.values()][0]).toBe(worstCaseUsd(Object.assign(readConfig(ENV)!, {promptVersion: "2026-10-06.1"}), CONTEXT, []));
  });

  it.each([
    { input_tokens: 0, output_tokens: 0 },
  ])("does not release a reservation based on contradictory usage %j", async (usage) => {
    const store = new MemoryStore();
    const token = await device(store);
    const fetcher = vi.fn(async () => modelReply(JSON.stringify(DRAFT), usage));
    expect((await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher })).status).toBe(200);
    expect([...store.spent.values()][0]).toBe(worstCaseUsd(Object.assign(readConfig(ENV)!, {promptVersion: "2026-10-06.1"}), CONTEXT, []));
    expect(store.usage.size).toBe(0);
  });

  it.each([{ input_tokens: 1000, output_tokens: 100_000 }, { input_tokens: 1_000_000, output_tokens: 200 }])(
    "returns the billed valid draft and blocks subsequent requests after larger usage %j", async (usage) => {
      const store = new MemoryStore(), token = await device(store);
      const fetcher = vi.fn(async () => modelReply(JSON.stringify(DRAFT), usage));
      const response = await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher });
      expect(response.status).toBe(200);
      expect(await response.json()).toEqual({ draft: DRAFT, model: ENV.OPENAI_MODEL, prompt_version: "2026-10-06.1" });
      expect(response.headers.get("cytellect-model-calls")).toBe("1");
      expect(fetcher).toHaveBeenCalledTimes(1);
      expect([...store.spent.values()][0]).toBe(Math.max(worstCaseUsd(Object.assign(readConfig(ENV)!, {promptVersion: "2026-10-06.1"}), CONTEXT, []),
        observedCost({ inputTokens: usage.input_tokens, outputTokens: usage.output_tokens, cachedInputTokens: 0, calls: 1 }, 2.5, 0.1, 10)));
      expect([...store.usage.values()][0].inputTokens).toBe(usage.input_tokens);
      const next = await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher });
      expect(next.status).toBe(503);
      expect(await next.json()).toEqual({ code: "budget_reconciliation_required", billed: false });
      expect(fetcher).toHaveBeenCalledTimes(1);
    });

  it.each(["not JSON", JSON.stringify({ recipe: "none" })])("never repairs invalid over-ceiling output %s", async (text) => {
    const store = new MemoryStore(), token = await device(store);
    const fetcher = vi.fn(async () => modelReply(text, { input_tokens: 1000, output_tokens: 8001 }));
    const response = await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher });
    expect(await response.json()).toEqual({ code: "model_usage_exceeded" });
    expect(await store.budgetBlocked()).toBe(true);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("rechecks a concurrent hold before repairing a previously reserved request", async () => {
    const store = new MemoryStore(), token = await device(store);
    await store.reserve("other", "2026-10", 0.1, 5, 0);
    const fetcher = vi.fn(async () => {
      await store.settle("other", "2026-10", 0.2);
      return modelReply("invalid JSON");
    });
    const response = await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher });
    expect(response.status).toBe(503);
    expect(await response.json()).toEqual({ code: "budget_reconciliation_required" });
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(store.reservations.size).toBe(0);
    // The repair call was never sent: the completed first call's cost stands (plan §9), not the worst case.
    expect([...store.spent.values()].reduce((a, b) => a + b, 0)).toBeCloseTo(0.2 + (1000 * 2.5 + 200 * 10) / 1e6, 10);
  });

  it("checks a hold raised between reservation and first outbound call", async () => {
    const store = new MemoryStore(), token = await device(store);
    const reserve = store.reserve.bind(store);
    vi.spyOn(store, "reserve").mockImplementation(async (...args) => {
      const held = await reserve(...args);
      store.blocked = true;
      return held;
    });
    const fetcher = vi.fn();
    const response = await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher });
    expect(response.status).toBe(503);
    expect(fetcher).not.toHaveBeenCalled();
    // No call was made: settled at 0 and the hold released.
    expect([store.reservations.size, [...store.spent.values()]]).toEqual([0, [0]]);
  });

  it("does not accept a text result accompanied by a refusal", async () => {
    const store = new MemoryStore();
    const token = await device(store);
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ status: "completed", output: [
      { type: "message", content: [{ type: "output_text", text: JSON.stringify(DRAFT) }, { type: "refusal", refusal: "no" }] },
    ] })));
    const response = await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher });
    expect(await response.json()).toEqual({ code: "model_refused" });
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("stops after an interrupted response body and retains the reservation", async () => {
    const store = new MemoryStore();
    const token = await device(store);
    const fetcher = vi.fn(async () => new Response(new ReadableStream({ start(controller) {
      controller.error(new DOMException("interrupted", "AbortError"));
    } })));
    const response = await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher });
    expect(await response.json()).toEqual({ code: "model_unavailable" });
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect([...store.spent.values()][0]).toBe(worstCaseUsd(Object.assign(readConfig(ENV)!, {promptVersion: "2026-10-06.1"}), CONTEXT, []));
  });

  it("reserves schema and UTF-8 input and applies conservative cache-aware accounting", async () => {
    const store = new MemoryStore();
    const token = await device(store);
    const usage = { input_tokens: 1000, output_tokens: 200, input_tokens_details: { cached_tokens: 700 } };
    const fetcher = vi.fn(async () => modelReply(JSON.stringify(DRAFT), usage));
    await handle(post("/v1/proposals", { context: CONTEXT }, token), ENV, store, { fetcher });
    expect([...store.spent.values()][0]).toBe((300 * 2.5 + 700 * 0.1 + 200 * 10) / 1e6);
    const config = readConfig(ENV)!;
    expect(worstCaseUsd(config, { ...CONTEXT, goal: "あ".repeat(1000) }, []))
      .toBeGreaterThan(worstCaseUsd(config, { ...CONTEXT, goal: "a".repeat(1000) }, []));
    const sent = (fetcher.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect(sent.redirect).toBe("manual");
    expect(sent.signal).toBeInstanceOf(AbortSignal);
  });
});


it("accepts preimport planning without fabricated acquisition facts", () => {
  const context = {...CONTEXT, channels: [], field_count: 0};
  expect(checkRequest({context})).not.toBeNull();
  for (const change of [{goal: ""}, {channels: CONTEXT.channels}, {units_known: true}, {condition_count: 2}, {background_available: true}]) {
    expect(checkRequest({context: {...context, ...change}})).toBeNull();
  }
  expect(checkRequest({context: {...context, field_count: 1}})).toBeNull();
});


it("negotiates planning prompts before a paid call and preserves older clients", async () => {
  const store = new MemoryStore(), token = await device(store);
  const raw = {...DRAFT, recipe: "none", channels: [], metrics: [], figures: [], missing_information: ["撮影する核染色"], rationale: "核染色から領域を検出し、独立実験単位で集計します。"};
  const fetcher = vi.fn(async (_url: unknown, init?: RequestInit) => {
    expect(String(init?.body)).toContain("planning conversation before image import");
    return modelReply(JSON.stringify(raw));
  });
  const context = {...CONTEXT, channels: [], field_count: 0};
  expect((await handle(post("/v1/proposals", {context}, token), ENV, store, {fetcher})).status).toBe(400);
  expect(fetcher).not.toHaveBeenCalled();
  const response = await handle(post("/v1/proposals", {context, prompt_version: "2026-10-06.2"}, token), ENV, store, {fetcher});
  expect(response.status).toBe(200);
  expect((await response.json() as {prompt_version:string}).prompt_version).toBe("2026-10-06.2");
});
