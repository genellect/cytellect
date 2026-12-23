import { describe, expect, it, vi } from "vitest";
import { answerFormat, answerJson, CLAUDE as CURRENT, CLAUDE_WHEN_DECLINED, messagesText, normalizedUsage, toMessages, ANTHROPIC_URL } from "./anthropic";
import { ASSISTANT_INSTRUCTION, ASSISTANT_PROMPT_VERSION, CONCLUSION_PROMPT_VERSION, draftProposal, FIGURE_INSTRUCTION, FIGURE_PROMPT_VERSION, hasDraftShape, INTENT_PROMPT_VERSION, ModelError, PROMPT_VERSION, requestPayload, resendWait } from "./openai";
import { CLAUDE_PROMPT_VERSIONS, readConfig, selectProvider, type Env } from "./index";

const DRAFT = {
  recipe: "nuclear-intensity", channels: [{ token: "dapi", stain: "DAPI", role: "nuclear", reason: "Nuclear stain" }],
  metrics: [{ metric: "area", channel: null, region: "nucleus" }],
  statistics: { kind: "descriptive", test: null, omnibus: null, association: null, x: null, y: null }, additional_analyses: [],
  figures: [{ kind: "field-distribution", metric: "area", channel: null, region: "nucleus", analysis_index: 0 }],
  missing_information: [], reference_ids: ["senft-2023"], rationale: "Measure nuclear area.",
};
// Any model name: the adapter sends the one it is given (the digests below hold this one).
const SETTINGS = { apiKey: "test-only", provider: "anthropic" as const, model: "claude-opus-5-5", maxOutputTokens: 8000, promptVersion: "2026-10-06.1" };

function reply(body: Record<string, unknown>, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}
const message = (text: string, stop = "end_turn", usage: Record<string, number> = { input_tokens: 900, output_tokens: 300 }) =>
  reply({ type: "message", stop_reason: stop, usage, content: [{ type: "thinking", thinking: "" }, { type: "text", text }] });

describe("Anthropic request conversion", () => {
  it("keeps the system prompt, images and effort, and describes the answer's format instead of forcing it", () => {
    const payload = requestPayload({ ...SETTINGS, reasoningEffort: "low", promptVersion: PROMPT_VERSION }, { goal: "g" },
      [{ channel: "dapi", png_base64: "iVBORw0KGgoAAAA" }]);
    const body = toMessages(payload as never);
    expect(body.model).toBe("claude-opus-5-5");
    expect(body.max_tokens).toBe(8000);
    // One block, cached for 5 minutes; nothing of the request itself is in it.
    expect(body.system).toEqual([{ type: "text", cache_control: { type: "ephemeral" },
      text: payload.input[0].content[0].text + "\n\n" + answerFormat(payload.text.format.schema) }]);
    expect(body.system[0].text).toContain(JSON.stringify(payload.text.format.schema));
    expect(body.messages).toHaveLength(1);
    expect(body.messages[0].content[0]).toEqual({ type: "text", text: JSON.stringify({ context: { goal: "g" } }) });
    expect(body.messages[0].content[2]).toEqual({ type: "image", source: { type: "base64", media_type: "image/png", data: "iVBORw0KGgoAAAA" } });
    // No grammar-constrained output (2026-11-17): the proposal schema exceeds its limits and the format is described.
    expect(body.output_config).toEqual({ effort: "low" });
    expect(body).not.toHaveProperty("thinking");
    expect(body).not.toHaveProperty("temperature");
  });

  it("forces the format only when asked: the schema goes to output_config.format beside the effort, not into the prompt", () => {
    const payload = requestPayload({ ...SETTINGS, reasoningEffort: "low", promptVersion: PROMPT_VERSION }, { goal: "g" }, []);
    const body = toMessages(payload as never, { schema: { type: "object" } });
    expect(body.system[0].text).toBe(payload.input[0].content[0].text);
    expect(body.output_config).toEqual({ effort: "low", format: { type: "json_schema", schema: { type: "object" } } });
    expect(toMessages(payload as never)).toEqual(toMessages(payload as never, undefined));
    expect(toMessages(payload as never).output_config).toEqual({ effort: "low" });
  });

  it("rejects an image that is not an inline PNG or JPEG", () => {
    expect(() => toMessages({ model: "m", max_output_tokens: 1, text: { format: { schema: {} } },
      input: [{ role: "user", content: [{ type: "input_image", image_url: "https://example.invalid/x.png" }] }] })).toThrow();
  });
});

// SHA-256 of the Messages body draftProposal sent before result discussions forced their format (2026-12-19): the
// analysis proposal keeps the described format (2026-11-17), so what it asks must not change. Only the cache mark on the
// system prompt was added since; the digest is of the body with that prompt as the plain text it was.
const PROPOSAL_BODY_SHA256: Record<string, string> = {
  [CONCLUSION_PROMPT_VERSION]: "bc9c3d1472454ac59b8d286a3b5618bcfe09407b1a0db36e8faf39f0aa801763",
  [INTENT_PROMPT_VERSION]: "5e85e8445ad22eabf5d34dddcdb7a13c54c532a4f42845a552557eb101585014",
};

async function sha256(text: string) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

describe("Anthropic proposal request", () => {
  it("asks byte for byte what it asked before discussions forced their format", async () => {
    for (const [promptVersion, expected] of Object.entries(PROPOSAL_BODY_SHA256)) {
      const fetcher = vi.fn(async (_url: unknown, _init?: RequestInit) => new Response("{}", { status: 500 }));
      await draftProposal({ ...SETTINGS, promptVersion, fetcher: fetcher as unknown as typeof fetch }, { goal: "g" },
        [{ channel: "dapi", png_base64: "iVBORw0KGgoAAAA" }]).catch(() => undefined);
      const body = fetcher.mock.calls[0][1]?.body as string;
      expect(JSON.parse(body).output_config).toEqual({ effort: "medium" });
      expect(body).toContain("Answer format: reply with exactly one JSON object");
      const sent = JSON.parse(body);
      expect(await sha256(JSON.stringify({ ...sent, system: sent.system[0].text }))).toBe(expected);
    }
  });

  it("is not retried described after a 400 and reports no answer format", async () => {
    const fetcher = vi.fn(async () => reply({ type: "error", error: { type: "invalid_request_error", message: "x" } }, 400));
    const error = await draftProposal({ ...SETTINGS, fetcher: fetcher as unknown as typeof fetch }, {}, []).catch((value: unknown) => value) as ModelError;
    expect([error.code, error.providerHttpStatus]).toEqual(["model_unavailable", 400]);
    expect(fetcher).toHaveBeenCalledTimes(1);
    const result = await draftProposal({ ...SETTINGS, fetcher: vi.fn(async () => message(JSON.stringify(DRAFT))) as unknown as typeof fetch }, {}, []);
    expect(result).not.toHaveProperty("answerFormat");
  });
});

describe("Anthropic answers", () => {
  it("reads the JSON object around a fence or a sentence, and joins text blocks", () => {
    expect(answerJson('{"a":1}')).toBe('{"a":1}');
    expect(answerJson('```json\n{"a":1}\n```')).toBe('{"a":1}');
    expect(answerJson('Here is the result:\n{"a":{"b":2}}\nDone.')).toBe('{"a":{"b":2}}');
    expect(messagesText({ content: [{ type: "thinking" }, { type: "text", text: '{"a"' }, { type: "text", text: ":1}" }] })).toBe('{"a":1}');
    expect(() => messagesText({ content: [{ type: "thinking" }] })).toThrow();
  });
});

describe("Anthropic usage", () => {
  it("counts cache writes and reads as input and reports reads as cached", () => {
    expect(normalizedUsage({ input_tokens: 100, output_tokens: 50, cache_creation_input_tokens: 400, cache_read_input_tokens: 500 }))
      .toEqual({ input: 1000, output: 50, cached: 500, written: 400 });
    expect(normalizedUsage({ input_tokens: 100, output_tokens: 50 })).toEqual({ input: 100, output: 50, cached: 0, written: 0 });
  });
  it("treats missing or malformed counts as unknown", () => {
    expect(normalizedUsage(undefined)).toBeNull();
    expect(normalizedUsage({ input_tokens: 1.5, output_tokens: 2 })).toBeNull();
    expect(normalizedUsage({ input_tokens: 10, output_tokens: 0 })).toBeNull();
    // A request declined before any output has none, and its input can be billed.
    expect(normalizedUsage({ input_tokens: 10, output_tokens: 0 }, true)).toEqual({ input: 10, output: 0, cached: 0, written: 0 });
  });
});

describe("Anthropic structured call", () => {
  it("returns a valid draft from the text block and sends the documented headers", async () => {
    const fetcher = vi.fn(async (_url: unknown, _init?: RequestInit) => message(JSON.stringify(DRAFT),
      "end_turn", { input_tokens: 100, output_tokens: 300, cache_creation_input_tokens: 0, cache_read_input_tokens: 800 }));
    const result = await draftProposal({ ...SETTINGS, fetcher: fetcher as unknown as typeof fetch }, {}, []);
    expect(result).toMatchObject({ draft: DRAFT, inputTokens: 900, cachedInputTokens: 800, outputTokens: 300, usageComplete: true, calls: 1 });
    const [url, init] = fetcher.mock.calls[0];
    expect(url).toBe(ANTHROPIC_URL);
    expect(init?.redirect).toBe("manual");
    expect(init?.headers).toMatchObject({ "x-api-key": "test-only", "anthropic-version": "2026-10-21" });
  });

  it("maps refusal and max_tokens without a hidden retry", async () => {
    for (const [stop, code] of [["refusal", "model_refused"], ["max_tokens", "model_output_incomplete"], ["pause_turn", "model_unavailable"]]) {
      const fetcher = vi.fn(async () => message("", stop));
      const error = await draftProposal({ ...SETTINGS, fetcher: fetcher as unknown as typeof fetch }, {}, []).catch((value: unknown) => value);
      expect((error as ModelError).code).toBe(code);
      expect(fetcher).toHaveBeenCalledTimes(1);
    }
  });

  it("lets the other Claude answer once when the first declines, and names the one that answered", async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(message("", "refusal", { input_tokens: 900, output_tokens: 0 }))
      .mockResolvedValueOnce(message(JSON.stringify(DRAFT)));
    const result = await draftProposal({ ...SETTINGS, modelWhenDeclined: "claude-other", fetcher: fetcher as unknown as typeof fetch }, {}, []);
    expect(result).toMatchObject({ draft: DRAFT, model: "claude-other", calls: 2, inputTokens: 1800, outputTokens: 300, usageComplete: true });
    expect(result).not.toHaveProperty("correction");
    const [first, second] = fetcher.mock.calls.map((call) => JSON.parse(call[1].body));
    expect(second).toEqual({ ...first, model: "claude-other" });
  });

  it("lets a refusal stand where the provider keeps it on every model", async () => {
    for (const category of ["general_harms", "reasoning_extraction"]) {
      const fetcher = vi.fn(async () => reply({ type: "message", stop_reason: "refusal", stop_details: { type: "refusal", category },
        usage: { input_tokens: 900, output_tokens: 0 }, content: [] }));
      const error = await draftProposal({ ...SETTINGS, modelWhenDeclined: "claude-other", fetcher: fetcher as unknown as typeof fetch }, {}, []).catch((value: unknown) => value);
      expect((error as ModelError).code).toBe("model_refused");
      expect(fetcher).toHaveBeenCalledTimes(1);
    }
  });

  it("resends only what the provider refused for a moment without billing, soon and once", async () => {
    const failed = (status: number, errorBody = true, retryAfterSeconds?: number) =>
      Object.assign(new ModelError("model_unavailable", { status, code: "overloaded_error", errorBody }), { retryAfterSeconds });
    expect(resendWait(failed(529), 100)).toBe(1000);
    expect(resendWait(failed(429, true, 7), 100)).toBe(7000);
    // A long wait, a slow failure (the local API's 300 s), a gateway's page, a timeout and a rejected request are not resent.
    for (const [error, elapsed] of [[failed(429, true, 60), 100], [failed(529), 31_000], [failed(529, false), 100], [failed(504), 100],
      [failed(400), 100], [new ModelError("model_unavailable"), 100]] as const) expect(resendWait(error, elapsed)).toBeNull();
    const pause = vi.fn(async () => {});
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ type: "error", error: { type: "rate_limit_error" } }),
      { status: 429, headers: { "retry-after": "3" } })).mockResolvedValueOnce(message(JSON.stringify(DRAFT)));
    expect(await draftProposal({ ...SETTINGS, pause, fetcher: fetcher as unknown as typeof fetch }, {}, [])).toMatchObject({ calls: 1, draft: DRAFT });
    expect(pause).toHaveBeenCalledWith(3000);
  });

  it("repairs unparsable output once", async () => {
    const fetcher = vi.fn()
      .mockResolvedValueOnce(message("not json"))
      .mockResolvedValueOnce(message(JSON.stringify(DRAFT)));
    const result = await draftProposal({ ...SETTINGS, fetcher: fetcher as unknown as typeof fetch }, {}, []);
    expect(result.calls).toBe(2);
    const second = JSON.parse(fetcher.mock.calls[1][1].body);
    expect(second.messages[0].content.at(-1).text).toContain("The previous output was rejected");
  });

  it("keeps only the allowlisted Anthropic error type", async () => {
    const fetcher = vi.fn(async () => reply({ type: "error", error: { type: "rate_limit_error", message: "private detail" } }, 429));
    const error = await draftProposal({ ...SETTINGS, fetcher: fetcher as unknown as typeof fetch }, {}, []).catch((value: unknown) => value) as ModelError;
    expect(error.code).toBe("model_unavailable");
    expect(error.providerHttpStatus).toBe(429);
    expect(error.providerErrorCode).toBe("rate_limit_error");
    expect(JSON.stringify(error)).not.toContain("private");
  });
});

const BASE: Env = {
  DB: undefined as never, MONTHLY_BUDGET_USD: "5", DEVICE_MONTHLY_REQUESTS: "50", REASONING_EFFORT: "medium",
  OPENAI_API_KEY: "sk-test", OPENAI_MODEL: "gpt-6.1-sol", PRICE_INPUT_USD_PER_MTOK: "2", PRICE_OUTPUT_USD_PER_MTOK: "10",
  PRICE_CACHED_INPUT_USD_PER_MTOK: "0.1", PRICE_CACHE_WRITE_USD_PER_MTOK: "2.5",
};
const CLAUDE: Partial<Env> = { ANTHROPIC_API_KEY: "test-only" };

describe("provider configuration and routing", () => {
  it("takes the Claude model and its tariff from the code: only the key turns it on", () => {
    expect(readConfig({ ...BASE, ...CLAUDE })?.providers.anthropic).toEqual({ provider: "anthropic", apiKey: "test-only",
      model: CURRENT.model, modelWhenDeclined: CLAUDE_WHEN_DECLINED.model, priceIn: CURRENT.input, priceOut: CURRENT.output,
      priceCachedIn: CURRENT.cachedInput, priceCacheWrite: CURRENT.cacheWrite });
    expect(readConfig({ ...BASE, ANTHROPIC_API_KEY: "" })?.providers.anthropic).toBeUndefined();
    // Variables of earlier versions that are still set change nothing.
    expect(readConfig({ ...BASE, ...CLAUDE, ANTHROPIC_MODEL: "claude-unknown" } as Env)?.providers.anthropic?.model).toBe(CURRENT.model);
  });

  it("answers a declined request with another model at no higher tariff, which the reservation covers", () => {
    expect(CLAUDE_WHEN_DECLINED.model).not.toBe(CURRENT.model);
    for (const rate of ["input", "output", "cachedInput", "cacheWrite"] as const) expect(CLAUDE_WHEN_DECLINED[rate]).toBeLessThanOrEqual(CURRENT[rate]);
  });

  it("keeps installed clients' prompt versions on OpenAI and moves redesigned ones to Claude when configured", () => {
    const redesigned = "test-redesigned-version";
    CLAUDE_PROMPT_VERSIONS.add(redesigned);
    try {
      const both = readConfig({ ...BASE, ...CLAUDE })!;
      expect(selectProvider(both, redesigned)?.model).toBe(CURRENT.model);
      expect(selectProvider(both, "2026-10-09.1")?.model).toBe("gpt-6.1-sol");
      const openaiOnly = readConfig(BASE)!;
      expect(selectProvider(openaiOnly, redesigned)?.model).toBe("gpt-6.1-sol");
      const claudeOnly = readConfig({ ...BASE, ...CLAUDE, OPENAI_API_KEY: undefined })!;
      expect(selectProvider(claudeOnly, redesigned)?.provider).toBe("anthropic");
      expect(selectProvider(claudeOnly, "2026-10-09.1")).toBeNull();
    } finally {
      CLAUDE_PROMPT_VERSIONS.delete(redesigned);
    }
  });
});

describe("assistant prompt version", () => {
  it("keeps the latest rules and schema and adds the records-and-images instruction", () => {
    const latest = requestPayload({ ...SETTINGS, promptVersion: PROMPT_VERSION }, {}, []);
    const assistant = requestPayload({ ...SETTINGS, promptVersion: ASSISTANT_PROMPT_VERSION }, {}, []);
    expect(assistant.input[0].content[0].text).toBe(`${latest.input[0].content[0].text}\n${ASSISTANT_INSTRUCTION}`);
    expect(assistant.text.format.schema).toEqual(latest.text.format.schema);
    expect(hasDraftShape(DRAFT, ASSISTANT_PROMPT_VERSION)).toBe(hasDraftShape(DRAFT, PROMPT_VERSION));
  });
  it("is routed to Claude", () => {
    expect(CLAUDE_PROMPT_VERSIONS.has(ASSISTANT_PROMPT_VERSION)).toBe(true);
    expect(selectProvider(readConfig({ ...BASE, ...CLAUDE })!, ASSISTANT_PROMPT_VERSION)?.model).toBe(CURRENT.model);
  });
});

describe("figure prompt version", () => {
  const figureDraft = { ...DRAFT, processing: null, background: null, gfp_selection: null,
    figure_presentation: { composition: "images-quantification", legend_terms: { cell_line: "U2OS", treatment: null, stains: null } } };
  it("adds the figure presentation to the assistant's rules and schema", () => {
    const assistant = requestPayload({ ...SETTINGS, promptVersion: ASSISTANT_PROMPT_VERSION }, {}, []);
    const figure = requestPayload({ ...SETTINGS, promptVersion: FIGURE_PROMPT_VERSION }, {}, []);
    expect(figure.input[0].content[0].text).toBe(`${assistant.input[0].content[0].text}\n${FIGURE_INSTRUCTION}`);
    const schema = figure.text.format.schema as { properties: Record<string, unknown>; required: string[] };
    expect(schema.required).toContain("figure_presentation");
    expect(new Set(Object.keys(schema.properties))).toEqual(new Set([...Object.keys((assistant.text.format.schema as { properties: object }).properties), "figure_presentation"]));
    expect(hasDraftShape(figureDraft, FIGURE_PROMPT_VERSION)).toBe(true);
    expect(hasDraftShape({ ...figureDraft, figure_presentation: null }, FIGURE_PROMPT_VERSION)).toBe(true);
  });
  it("keeps the earlier versions without the figure presentation", () => {
    expect(hasDraftShape(figureDraft, ASSISTANT_PROMPT_VERSION)).toBe(false);
    expect(CLAUDE_PROMPT_VERSIONS.has(FIGURE_PROMPT_VERSION)).toBe(true);
  });
});

describe("Claude output ceiling", () => {
  it("uses ANTHROPIC_MAX_OUTPUT_TOKENS for Claude and the shared ceiling otherwise", () => {
    const config = readConfig({ ...BASE, ...CLAUDE, MAX_OUTPUT_TOKENS: "8000", ANTHROPIC_MAX_OUTPUT_TOKENS: "16000" })!;
    expect(selectProvider(config, ASSISTANT_PROMPT_VERSION)?.maxOutputTokens).toBe(16000);
    expect(selectProvider(config, "2026-10-09.1")?.maxOutputTokens).toBe(8000);
    expect(selectProvider(readConfig({ ...BASE, ...CLAUDE })!, ASSISTANT_PROMPT_VERSION)?.maxOutputTokens).toBe(8000);
    // A malformed ceiling is ignored: it never moves Claude's requests to another provider.
    for (const malformed of ["64000", "", "x"]) {
      expect(selectProvider(readConfig({ ...BASE, ...CLAUDE, ANTHROPIC_MAX_OUTPUT_TOKENS: malformed })!, ASSISTANT_PROMPT_VERSION))
        .toMatchObject({ provider: "anthropic", maxOutputTokens: 8000 });
    }
  });
});

