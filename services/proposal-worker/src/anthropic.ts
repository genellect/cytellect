/** Anthropic Messages API call (docs/drafts/llm-assistant/plan.md).
 *
 * Analysis proposals: the answer's format is described to Claude, not forced on it (2026-11-17, the owner's decision):
 * the system prompt carries the JSON Schema, and the relay checks the answer against it and asks once for a correction,
 * as for any answer. Grammar-constrained output is not used there: it limits what the model may write, and the
 * proposal's schema (47 union-typed fields) exceeds its compilation limits (16).
 * Result discussions: the format is forced (2026-12-19, the owner's decision) with structured outputs
 * (`output_config.format`, type `json_schema`), because most second calls and the failures in production came from
 * answers that were not the described JSON object. Their schema (three arrays of strings) is within the feature's
 * limits; it is sent with its properties in the order the researcher reads them (interpretations first), and the prose
 * description is then left out of the system prompt. The answer is still parsed and checked as before, and the
 * short-form correction is forced the same way. When the provider rejects a forced request with HTTP 400, the same call
 * is sent once more with the format described, and so is the rest of that drafting call (`described_fallback`).
 *
 * The prompts stay in one place: every route builds the Responses-API payload as before, and this module
 * converts it to a Messages request just before the call. Usage is normalized to the relay's ledger
 * convention, where `inputTokens` counts every input token and `cachedInputTokens` the cache reads.
 */
import { boundedJson } from "./schema";

export const ANTHROPIC_URL = "https://api.anthropic.com/v1/messages";
export const ANTHROPIC_VERSION = "2026-10-21";
/** A Claude model with its standard tariff (USD per million tokens; `cacheWrite` is the 5-minute cache's). */
export interface ClaudeModel { model: string; input: number; output: number; cachedInput: number; cacheWrite: number }
/** The model that answers. This is the only place that names it: neither the Worker's variables nor the app hold a
 * model name or its price, so a new model is this line, its deployment, and nothing to distribute. */
export const CLAUDE: ClaudeModel = { model: "claude-sonnet-5-6", input: 2, output: 10, cachedInput: 0.1, cacheWrite: 2.5 };
/** Answers once, in the request's second call, when CLAUDE's safety classifiers decline: Claude Sonnet 5.6 can decline
 * more biology requests than 5.5, and the researcher cannot choose a model. No tariff above CLAUDE's (a test checks
 * it), so the two calls already reserved cover it. */
export const CLAUDE_WHEN_DECLINED: ClaudeModel = { model: "claude-sonnet-5-5", input: 2, output: 10, cachedInput: 0.1, cacheWrite: 2.5 };

type ResponsesPart = { type: string; text?: string; image_url?: string };
export interface ResponsesPayload {
  model: string;
  reasoning?: { effort?: string };
  max_output_tokens: number;
  input: { role: string; content: ResponsesPart[] }[];
  text: { format: { schema: unknown } };
}

/** How the answer is described to Claude: one JSON object conforming to the request's schema. */
export function answerFormat(schema: unknown): string {
  return "Answer format: reply with exactly one JSON object and no other text. It must conform to this JSON Schema "
    + "(every listed property present, no other properties):\n" + JSON.stringify(schema);
}

/** The answer's format, when it is forced (result discussions, 2026-12-19): the JSON Schema sent as
 * `output_config.format`. Without it the format is described at the end of the system prompt (analysis proposals,
 * 2026-11-17, and a discussion whose forced request the provider rejected). */
export interface ForcedFormat { schema: unknown }

/** The same request as a Messages body: system prompt, one user turn and effort, and the answer's format either
 * described at the end of the system prompt or forced as `output_config.format`. The system prompt is the same text for
 * every researcher and most of a proposal's input, so it is cached for 5 minutes: a later request within that time
 * reads it at a twentieth of the input price, and the first pays a quarter more for it. */
export function toMessages(payload: ResponsesPayload, forcedFormat?: ForcedFormat) {
  const forced = forcedFormat !== undefined;
  const prompts = payload.input.filter((item) => item.role === "system").flatMap((item) => item.content.map((part) => part.text ?? ""));
  const system = (forced ? prompts : [...prompts, answerFormat(payload.text.format.schema)]).join("\n\n");
  const content = payload.input.filter((item) => item.role === "user").flatMap((item) => item.content.map((part) => {
    if (part.type === "input_image" && typeof part.image_url === "string") {
      const match = /^data:(image\/(?:png|jpeg));base64,(.+)$/.exec(part.image_url);
      if (!match) throw new Error("unsupported_image");
      return { type: "image", source: { type: "base64", media_type: match[1], data: match[2] } };
    }
    return { type: "text", text: part.text ?? "" };
  }));
  const effort = payload.reasoning?.effort ? { effort: payload.reasoning.effort } : undefined;
  return {
    model: payload.model,
    max_tokens: payload.max_output_tokens,
    system: [{ type: "text", text: system, cache_control: { type: "ephemeral" } }],
    messages: [{ role: "user", content }],
    ...(effort || forced ? { output_config: { ...effort,
      ...(forced ? { format: { type: "json_schema", schema: forcedFormat.schema } } : {}) } } : {}),
  };
}

export interface MessagesUsage {
  input_tokens?: number;
  output_tokens?: number;
  cache_creation_input_tokens?: number | null;
  cache_read_input_tokens?: number | null;
}

/** Ledger usage: every input token (uncached, cache writes and cache reads), the cache reads alone, and the
 * cache writes alone (the ledger prices them inside `input`). An answer has output; a request declined before any
 * output has none and can still be billed for its input (`declined`). */
export function normalizedUsage(usage: MessagesUsage | undefined, declined = false):
  { input: number; output: number; cached: number; written: number } | null {
  const fresh = usage?.input_tokens;
  const output = usage?.output_tokens;
  const written = usage?.cache_creation_input_tokens ?? 0;
  const read = usage?.cache_read_input_tokens ?? 0;
  const counts = [fresh, output, written, read];
  if (counts.some((value) => typeof value !== "number" || !Number.isSafeInteger(value) || value < 0)) return null;
  const input = (fresh as number) + written + read;
  if (input <= 0 || ((output as number) <= 0 && !declined)) return null;
  return { input, output: output as number, cached: read, written };
}

export type MessagesBody = {
  type?: string;
  stop_reason?: string | null;
  /** On a refusal, the safety classifier's category; it can be null. */
  stop_details?: { category?: string | null } | null;
  content?: { type: string; text?: string }[];
  usage?: MessagesUsage;
};

/** The final answer's text: thinking blocks are skipped and the text blocks joined. */
export function messagesText(body: MessagesBody): string {
  const texts = (body.content ?? []).filter((block) => block.type === "text" && typeof block.text === "string")
    .map((block) => block.text as string);
  if (!texts.length) throw new Error("output_text_count");
  return texts.join("");
}

/** The JSON object in an answer: a Markdown fence or a sentence around the object, possible when the format was
 * described, is set aside; what remains (a forced answer as it is) is parsed and checked against the schema by the caller. */
export function answerJson(text: string): string {
  const fenced = /```(?:json)?\s*([\s\S]*?)```/i.exec(text);
  const body = (fenced ? fenced[1] : text).trim();
  const start = body.indexOf("{"), end = body.lastIndexOf("}");
  return start >= 0 && end > start ? body.slice(start, end + 1) : body;
}

export async function postMessages(fetcher: typeof fetch, apiKey: string, payload: ResponsesPayload,
  forcedFormat?: ForcedFormat): Promise<Response> {
  return fetcher(ANTHROPIC_URL, {
    method: "POST",
    // Manual redirects are returned as non-OK responses without forwarding the key to Location.
    redirect: "manual",
    // Two calls (initial and repair) must finish within the local API's 300 s request timeout.
    signal: AbortSignal.timeout(120_000),
    headers: { "x-api-key": apiKey, "anthropic-version": ANTHROPIC_VERSION, "content-type": "application/json" },
    body: JSON.stringify(toMessages(payload, forcedFormat)),
  });
}

export async function readMessages(response: Response): Promise<MessagesBody> {
  const body = await boundedJson(response.body, 512 * 1024) as MessagesBody | null;
  if (!body || typeof body !== "object") throw new Error("invalid_body");
  return body;
}
