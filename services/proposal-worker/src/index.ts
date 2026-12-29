/**
 * Cytellect proposal service and cloud gateway (Cloudflare Workers + D1).
 *
 * Holds the operator's model-provider (Anthropic, OpenAI) and Modal keys as secrets, authenticates
 * installations by user-bound device tokens from the e-mail login (or, during
 * migration, invitation-issued tokens), reserves budget before every model call
 * and returns an unvalidated draft that the local API validates. Request bodies,
 * goals and images are never logged or stored.
 */
import type { GoogleEnv } from "./google-login";
import { RECORDS_PROMPT_VERSION, ASSISTANT_PROMPT_VERSION, CONCLUSION_PROMPT_VERSION, CONFIRMATION_PROMPT_VERSION, FIGURE_PROMPT_VERSION, INTENT_PROMPT_VERSION, draftProposal, inputTokenCeiling, MODEL, ModelError, PROMPT_VERSION, NUCLEAR_FILTER_PREVIOUS_PROMPT_VERSION, PARENT_PREVIOUS_PROMPT_VERSION, CELLPOSE_PREVIOUS_PROMPT_VERSION, OBJECT_PREVIOUS_PROMPT_VERSION, NCL_PREVIOUS_PROMPT_VERSION, PREVIOUS_PROMPT_VERSION, PROCESSING_PROMPT_VERSION, LEGACY_PROMPT_VERSION, PREIMPORT_PROMPT_VERSION, observedCost, type CallResult, type ObservedUsage, type Preview, type Provider, type ReasoningEffort } from "./openai";
import { CLAUDE, CLAUDE_WHEN_DECLINED } from "./anthropic";
import { D1Store, type D1Database, type Store } from "./store";
import { checkDiscussionRequest, discussionTokenCeiling, draftDiscussion, DISCUSSION_PREVIOUS_PROMPT_VERSION, DISCUSSION_PROMPT_VERSION, DISCUSSION_SHORT_PROMPT_VERSION,
  DISCUSSION_PROMPT_VERSIONS, DISCUSSION_PROTOCOL } from "./discussion";
import contract from "./contract.json";
import { matchesSchema } from "./schema";
import { D1AuthStore } from "./auth-store";
import { accessOwner, adminAccess, adminOriginRefusal, DEFAULT_LIMITS, handleCloud, isCloudPath, legacyRedeemRefusal, lookupDevice, nonNegative, normalizeEmail, type CloudEnv } from "./cloud";
import { bearer, equal, json, month, nextMonth, readObject, sha256, token } from "./http";
import { configuredMailer, type Mailer } from "./mail";
import { noticesAfterSettlement, sendIncidentNotice, sendNotice, type NoticeContext } from "./budget-notices";

export interface Env extends CloudEnv, GoogleEnv {
  DB: D1Database;
  OPENAI_API_KEY?: string;
  OPENAI_MODEL?: string;
  /** Claude for the prompt versions in CLAUDE_PROMPT_VERSIONS. The model and its tariff are in anthropic.ts. */
  ANTHROPIC_API_KEY?: string;
  /** Claude's thinking cannot be turned off and counts toward this ceiling; empty or malformed uses MAX_OUTPUT_TOKENS. */
  ANTHROPIC_MAX_OUTPUT_TOKENS?: string;
  ADMIN_TOKEN?: string;
  MONTHLY_BUDGET_USD?: string;
  /** Read only by the previous Worker version (a monthly request count). Kept in the operator's
   * configuration so a rollback finds it; this version neither reads nor counts it. */
  DEVICE_MONTHLY_REQUESTS?: string;
  /** Monthly USD allowance of a device not bound to a user (legacy invitation token). Empty: 5; malformed: 0. */
  DEVICE_PROPOSAL_USD_MONTH?: string;
  /** Proposal and discussion requests per device and hour. Empty: 60; malformed: 0 (every request refused). */
  DEVICE_HOURLY_REQUESTS?: string;
  PRICE_INPUT_USD_PER_MTOK?: string;
  PRICE_OUTPUT_USD_PER_MTOK?: string;
  MAX_OUTPUT_TOKENS?: string;
  REASONING_EFFORT?: string;
  LOW_EFFORT_EVALUATED?: string;
  PRICE_CACHED_INPUT_USD_PER_MTOK?: string;
  PRICE_CACHE_WRITE_USD_PER_MTOK?: string;
  /** "staging" or "production": the Web service this Worker signs in for. Anything else keeps the Web sign-in closed. */
  WEB_ENVIRONMENT?: string;
  /** Secret: the Ed25519 private key (a JWK with a kid) that signs identity statements. Without it none is issued. */
  IDENTITY_SIGNING_KEY?: string;
  /** SHA-256 of the key with which the Web service's API asks (CYTELLECT_PROPOSAL_TOKEN there); two, separated by a comma,
   * while the key is changed. Empty: no request of that API is accepted. */
  HOSTED_API_TOKEN_SHA256?: string;
  /** Monthly USD limit of a lab without its own limit on /admin. Empty: the users' default; malformed: 0. */
  LAB_PROPOSAL_USD_MONTH?: string;
  /** Proposal and discussion requests per lab and hour. Empty: 240; malformed: 0 (every request refused). */
  LAB_HOURLY_REQUESTS?: string;
  /** "false" closes the invitation flow and its device tokens after migration. */
  LEGACY_INVITATIONS?: string;
}

export const LIMITS = {
  bodyBytes: 6 * 1024 * 1024,
  goalChars: 2000,
  channels: 6,
  previews: 6,
  previewBase64Chars: 700_000,
};

/** One configured model provider: its key, model and the tariffs used for reservations and settlement. */
interface ProviderConfig {
  provider: Provider;
  apiKey: string;
  model: string;
  modelWhenDeclined?: string;
  priceIn: number;
  priceOut: number;
  priceCachedIn: number;
  priceCacheWrite: number;
  /** A provider-specific output ceiling; otherwise the shared MAX_OUTPUT_TOKENS applies. */
  maxOutputTokens?: number;
}

/** Prompt versions written for the redesigned assistant (docs/drafts/llm-assistant/plan.md). They use Claude
 * when it is configured and otherwise the OpenAI model; every other version came from an installed client that
 * accepts only the OpenAI model, so it never moves. */
export const CLAUDE_PROMPT_VERSIONS = new Set<string>([RECORDS_PROMPT_VERSION, CONFIRMATION_PROMPT_VERSION, CONCLUSION_PROMPT_VERSION, INTENT_PROMPT_VERSION, FIGURE_PROMPT_VERSION, ASSISTANT_PROMPT_VERSION,
  DISCUSSION_PROMPT_VERSION, DISCUSSION_SHORT_PROMPT_VERSION, DISCUSSION_PREVIOUS_PROMPT_VERSION]);

interface Config {
  provider: Provider;
  apiKey: string;
  model: string;
  modelWhenDeclined?: string;
  /** Every configured provider; the flat fields above repeat the default one (OpenAI when configured). */
  providers: { openai?: ProviderConfig; anthropic?: ProviderConfig };
  budget: number;
  /** Monthly allowance of a legacy device (not bound to a user); 0 refuses its requests. */
  deviceUsd: number;
  /** Requests per device and hour; 0 refuses every request. */
  hourlyRequests: number;
  /** Monthly limit of a lab without a limit of its own; 0 refuses its requests. */
  labUsd: number;
  /** Requests per lab and hour; 0 refuses every request. */
  labHourlyRequests: number;
  priceIn: number;
  priceOut: number;
  maxOutputTokens: number;
  reasoningEffort: ReasoningEffort;
  priceCachedIn: number;
  priceCacheWrite: number;
}

const failure = (status: number, code: string, headers?: Record<string, string>) => json(status, { code }, headers);
/** A refusal or failure for which no model call was billed says so (`billed: false`), so the local API resends it
 * without the paid-retry confirmation. A response after which a call may have been billed carries no such field. */
const unbilledFailure = (status: number, code: string, headers?: Record<string, string>) => json(status, { code, billed: false }, headers);

export const DEFAULT_HOURLY_REQUESTS = 60;
/** A whole lab works through one key. */
export const DEFAULT_LAB_HOURLY_REQUESTS = 240;

/** Requests per device (or lab) and hour: empty uses the default; anything but a non-negative integer closes (0). */
export function hourlyRequests(value: string | undefined, fallback = DEFAULT_HOURLY_REQUESTS): number {
  if (value === undefined || value.trim() === "") return fallback;
  const number = Number(value);
  return Number.isInteger(number) && number >= 0 ? number : 0;
}

/** Diagnostic headers of a drafting call (docs/proposal-service.md): how many model calls were made, why a correction
 * was asked and whether its answer was returned, and, where the format is forced on Claude, how it reached the model. Codes and counts only; the bodies stay as installed clients read them. */
function callHeaders(result: CallResult): Record<string, string> {
  return { "Cytellect-Model-Calls": String(result.calls),
    ...(result.correction === undefined ? {} : { "Cytellect-Correction": result.correction }),
    ...(result.correctionResult === undefined ? {} : { "Cytellect-Correction-Result": result.correctionResult }),
    ...(result.correctionAfter === undefined ? {} : { "Cytellect-Correction-After": result.correctionAfter }),
    ...(result.answerFormat === undefined ? {} : { "Cytellect-Answer-Format": result.answerFormat }) };
}

/** Why the last answer of a model_output_invalid failure was unusable, the calls made and, where the format is forced on
 * Claude, how it reached the model. */
function failureHeaders(error: ModelError): Record<string, string> {
  return { ...(error.modelCalls === undefined ? {} : { "Cytellect-Model-Calls": String(error.modelCalls) }),
    ...(error.outputFailure === undefined ? {} : { "Cytellect-Failure": error.outputFailure }),
    ...(error.answerFormat === undefined ? {} : { "Cytellect-Answer-Format": error.answerFormat }) };
}

function positive(value: string | undefined): number | null {
  const number = Number(value);
  return value && Number.isFinite(number) && number > 0 ? number : null;
}

function openaiConfig(env: Env): ProviderConfig | null {
  const priceIn = positive(env.PRICE_INPUT_USD_PER_MTOK);
  const priceOut = positive(env.PRICE_OUTPUT_USD_PER_MTOK);
  const priceCachedIn = positive(env.PRICE_CACHED_INPUT_USD_PER_MTOK);
  const priceCacheWrite = positive(env.PRICE_CACHE_WRITE_USD_PER_MTOK);
  // Pricing floors match this exact model/standard tier; changing provider or tier
  // requires a separate reviewed adapter, not just an arbitrary model environment value.
  if (!env.OPENAI_API_KEY || env.OPENAI_MODEL !== MODEL
    || !priceIn || priceIn < 2 || !priceOut || priceOut < 10 || !priceCachedIn || priceCachedIn < 0.1
    || !priceCacheWrite || priceCacheWrite < 2.5 || priceCacheWrite < priceIn) return null;
  return { provider: "openai", apiKey: env.OPENAI_API_KEY, model: env.OPENAI_MODEL, priceIn, priceOut, priceCachedIn, priceCacheWrite };
}

/** Claude needs only its key: with no model name or price to configure, no setting can move its requests to OpenAI. */
function anthropicConfig(env: Env): ProviderConfig | null {
  if (!env.ANTHROPIC_API_KEY) return null;
  const ceiling = Number(env.ANTHROPIC_MAX_OUTPUT_TOKENS);
  return { provider: "anthropic", apiKey: env.ANTHROPIC_API_KEY, model: CLAUDE.model, modelWhenDeclined: CLAUDE_WHEN_DECLINED.model,
    priceIn: CLAUDE.input, priceOut: CLAUDE.output, priceCachedIn: CLAUDE.cachedInput, priceCacheWrite: CLAUDE.cacheWrite,
    ...(Number.isInteger(ceiling) && ceiling >= 1024 && ceiling <= 16000 ? { maxOutputTokens: ceiling } : {}) };
}

/** Billable calls are disabled unless every limit and at least one provider are configured (requirement L05). */
export function readConfig(env: Env): Config | null {
  const budget = positive(env.MONTHLY_BUDGET_USD);
  const reasoningEffort = env.REASONING_EFFORT ?? "medium";
  const maxOutputTokens = env.MAX_OUTPUT_TOKENS === undefined || env.MAX_OUTPUT_TOKENS === "" ? 8000 : Number(env.MAX_OUTPUT_TOKENS);
  const openai = openaiConfig(env) ?? undefined;
  const anthropic = anthropicConfig(env) ?? undefined;
  const fallback = openai ?? anthropic;
  if (!fallback || !budget
    || !Number.isInteger(maxOutputTokens) || maxOutputTokens < 1024 || maxOutputTokens > 16000
    || !["low", "medium"].includes(reasoningEffort)
    || (reasoningEffort === "low" && env.LOW_EFFORT_EVALUATED !== "true")) return null;
  return {
    ...fallback, providers: { openai, anthropic }, budget,
    // Not conditions for enabling the service: a malformed value refuses requests (fails closed) instead.
    deviceUsd: nonNegative(env.DEVICE_PROPOSAL_USD_MONTH, DEFAULT_LIMITS.proposalUsd),
    hourlyRequests: hourlyRequests(env.DEVICE_HOURLY_REQUESTS),
    labUsd: nonNegative(env.LAB_PROPOSAL_USD_MONTH, nonNegative(env.USER_PROPOSAL_USD_MONTH, DEFAULT_LIMITS.proposalUsd)),
    labHourlyRequests: hourlyRequests(env.LAB_HOURLY_REQUESTS, DEFAULT_LAB_HOURLY_REQUESTS),
    maxOutputTokens, reasoningEffort: reasoningEffort as ReasoningEffort,
  };
}

/** The provider for one request: Claude for redesigned prompt versions when configured, else OpenAI. */
export function selectProvider(config: Config, promptVersion: string): Config | null {
  const chosen = CLAUDE_PROMPT_VERSIONS.has(promptVersion)
    ? config.providers.anthropic ?? config.providers.openai
    : config.providers.openai;
  return chosen ? { ...config, ...chosen } : null;
}

const readJson = (request: Request) => readObject(request, LIMITS.bodyBytes);

/** Shape limits before any billable call; semantic validation stays in the local API. */
export function checkRequest(body: Record<string, unknown>): { context: Record<string, unknown>; previews: Preview[] } | null {
  const context = body.context as Record<string, unknown> | undefined;
  if (!matchesSchema(context, contract.context_schema)) return null;
  const channels = (context!.channels as { token: string }[]).map((channel) => channel.token);
  if (new Set(channels).size !== channels.length) return null;
  if (context!.field_count === 0) {
    if (channels.length || !String(context!.goal ?? "").trim() || context!.condition_count
      || context!.units_known || context!.pairing_known || context!.complete_pair_count
      || context!.supplied_regions || context!.measured_table || context!.background_available
      || (context!.units_per_condition as unknown[] | undefined)?.length) return null;
  } else if (!channels.length) return null;
  const previews = body.previews ?? [];
  if (!Array.isArray(previews) || previews.length > LIMITS.previews) return null;
  for (const preview of previews) {
    if (!preview || typeof preview !== "object" || Array.isArray(preview)
      || Object.keys(preview).some((key) => !["channel", "png_base64"].includes(key))
      || !channels.includes(preview.channel)) return null;
    if (typeof preview.png_base64 !== "string" || preview.png_base64.length > LIMITS.previewBase64Chars
      || !/^[A-Za-z0-9+/]+={0,2}$/.test(preview.png_base64) || !preview.png_base64.startsWith("iVBORw0KGgo")) return null;
    // Validate PNG header dimensions without decoding researcher pixels in the relay.
    try {
      const bytes = Uint8Array.from(atob(preview.png_base64), (c) => c.charCodeAt(0));
      const view = new DataView(bytes.buffer);
      if (bytes.length < 33 || view.getUint32(8) !== 13 || view.getUint32(12) !== 0x49484452) return null;
      const width = view.getUint32(16), height = view.getUint32(20);
      if (width < 1 || height < 1 || width > 512 || height > 512) return null;
    } catch { return null; }
  }
  const extra = Object.keys(body).filter((key) => key !== "context" && key !== "previews" && key !== "prompt_version");
  return extra.length ? null : { context: context!, previews: previews as Preview[] };
}

export function worstCaseUsd(config: Config, context: unknown, previews: Preview[]): number {
  const input = inputTokenCeiling(config, context, previews);
  const perCall = (input * Math.max(config.priceCacheWrite, config.priceCachedIn) + config.maxOutputTokens * config.priceOut) / 1_000_000;
  return perCall * 2;
}

export function discussionWorstCaseUsd(config: Config, context: unknown): number {
  const perCall = (discussionTokenCeiling(config, context) * Math.max(config.priceCacheWrite, config.priceCachedIn)
    + config.maxOutputTokens * config.priceOut) / 1_000_000;
  return perCall * 2;
}

/** Gateway answers (408, 502, 504, Cloudflare's 52x) and redirects can arrive while the provider's origin still
 * generated and billed; only these prove the provider refused the request before generation. */
const PROVIDER_REFUSALS_WITH_BODY = new Set([500, 503, 529]);

/** The failing call was refused by the provider before it generated anything (plan §9): any 4xx but 408, or a
 * 500, 503 or 529 whose body is the provider's own JSON error object. */
export function refusedBeforeGeneration(error: ModelError): boolean {
  const status = error.providerHttpStatus;
  if (status === undefined) return false;
  if (status >= 400 && status <= 499) return status !== 408;
  return PROVIDER_REFUSALS_WITH_BODY.has(status) && error.providerErrorBody;
}

/**
 * What a failed request is settled at (docs/drafts/cost-controls/plan.md §9; the owner's decision of 2026-12-19).
 * - Usage observed beyond the ceiling: the larger of the reservation and that usage (a budget incident).
 * - The provider refused the failing call before generating (refusedBeforeGeneration), or the budget hold stopped
 *   it before it was sent: that call generated nothing billable. The request is settled at the calls that
 *   completed before it: 0 when there were none, their observed cost when they reported usage, and the
 *   reservation when one did not.
 * - Anything else (no response, a gateway's error or timeout, a 5xx without the provider's error object, an
 *   unreadable answer, a refused, incomplete or invalid answer, an unexpected error): whether and how much was
 *   billed is unknown, so the reservation stands.
 * `usage` is what the settlement row records; a zero settlement records zero tokens and calls. `billed` is false
 * only when no model call of the request can have been billed (the zero settlement).
 */
export function failedSettlement(error: unknown, reserved: number,
  config: Pick<ProviderConfig, "provider" | "priceCacheWrite" | "priceCachedIn" | "priceOut">): { spent: number; usage?: ObservedUsage; billed: boolean } {
  if (!(error instanceof ModelError)) return { spent: reserved, billed: true };
  const cost = (usage: ObservedUsage) => observedCost(usage, config.priceCacheWrite, config.priceCachedIn, config.priceOut,
    config.provider === "openai");
  if (error.observedUsage) return { spent: Math.max(reserved, cost(error.observedUsage)), usage: error.observedUsage, billed: true };
  if (!refusedBeforeGeneration(error) && error.code !== "budget_reconciliation_required") return { spent: reserved, billed: true };
  if (!error.completed) return { spent: 0, usage: { inputTokens: 0, cachedInputTokens: 0, outputTokens: 0, calls: 0 }, billed: false };
  return error.completed.usage ? { spent: cost(error.completed.usage), usage: error.completed.usage, billed: true } : { spent: reserved, billed: true };
}

export interface HandleOptions {
  fetcher?: typeof fetch;
  /** Wait before the one free resend of a model call (tests skip it). */
  pause?: (milliseconds: number) => Promise<void>;
  now?: () => number;
  /** Account store; defaults to D1 when the binding is present. */
  auth?: D1AuthStore;
  /** Mail sender (login codes, owner notices); defaults to Resend when configured. null forces "not configured". */
  mailer?: Mailer | null;
  /** Upstream for the GPU gateway (tests substitute a fake Modal server). */
  gpuFetcher?: typeof fetch;
  /** Wall clock for GPU elapsed time. */
  clock?: () => number;
  /** ExecutionContext.waitUntil in Workers. Owner notices about the budget are sent only through it. */
  waitUntil?: (promise: Promise<unknown>) => void;
  /** Fetches the Cloudflare Access signing keys (tests substitute a fake). */
  accessFetcher?: typeof fetch;
  /** GPU health-check deadline (tests shorten it). */
  healthTimeoutMs?: number;
}

/** Whether this is the hash of the key of the Web service's API. */
const isHostedApi = (hash: string, env: Env) =>
  (env.HOSTED_API_TOKEN_SHA256 ?? "").split(",").map((entry) => entry.trim().toLowerCase())
    .some((entry) => /^[0-9a-f]{64}$/.test(entry) && equal(entry, hash));

/** The lab for which the Web service's API asks, with its own monthly limit; null when it names none that is in use. Only for a
 * request with that API's key: from anybody else the header says nothing. */
async function labOf(request: Request, auth: D1AuthStore | undefined): Promise<{ id: string; limit: number | null } | null> {
  const id = request.headers.get("x-cytellect-lab") ?? "";
  if (!auth || !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(id)) return null;
  const found = await auth.labInUse(id);
  return found && { id, limit: found.proposal_usd_month };
}

const legacyInvitations = (env: Env) => env.LEGACY_INVITATIONS !== "false";

export async function handle(request: Request, env: Env, store: Store, options: HandleOptions = {}): Promise<Response> {
  const now = options.now?.() ?? Date.now();
  const url = new URL(request.url);
  const auth = options.auth ?? (env.DB ? new D1AuthStore(env.DB) : undefined);
  const mailer = () => "mailer" in options ? options.mailer ?? null : configuredMailer(env);
  if (isCloudPath(url.pathname)) {
    if (!auth) return json(503, { error: "auth_unavailable" });
    return handleCloud(request, {
      env, auth, now, clock: options.clock ?? Date.now, waitUntil: options.waitUntil, healthTimeoutMs: options.healthTimeoutMs, accessFetcher: options.accessFetcher, gpuFetcher: options.gpuFetcher ?? ((input, init) => fetch(input, init)),
      mailer: mailer(),
    });
  }
  /** Owner notices run after the response, only where the runtime can keep them alive (waitUntil). */
  const notify = (budget: number, task: (ctx: NoticeContext) => Promise<unknown>) => {
    if (!options.waitUntil) return;
    const ctx: NoticeContext = { store, mailer: mailer(), owner: normalizeEmail(env.OWNER_EMAIL), budget, month: month(now), now };
    options.waitUntil(task(ctx).catch(() => {
      // Fixed text only: a notice never fails or delays the researcher's request.
      console.error("budget_notice_failed");
    }));
  };
  // The legacy invitation route is an admin path too: closed outside ADMIN_ORIGIN.
  const refused = adminOriginRefusal(url, env);
  if (refused) return refused;
  if (url.pathname === "/v1/admin/invitations") {
    // With Cloudflare Access configured, this route also needs the owner's Access sign-in
    // (for every method), in addition to ADMIN_TOKEN.
    const access = adminAccess(env);
    if (access === null) return failure(503, "access_config_invalid");
    if (access && !(await accessOwner(request, access, normalizeEmail(env.OWNER_EMAIL), options.accessFetcher, now))) {
      return failure(401, "unauthorized");
    }
  }
  if (request.method !== "POST") return failure(405, "method_not_allowed");

  if ((url.pathname === "/v1/admin/invitations" || url.pathname === "/v1/devices") && !legacyInvitations(env)) {
    return failure(404, "not_found");
  }

  if (url.pathname === "/v1/admin/invitations") {
    const presented = bearer(request);
    if (!env.ADMIN_TOKEN || !presented || !equal(presented, env.ADMIN_TOKEN)) return failure(401, "unauthorized");
    const invitation = token();
    const hours = Math.min(168, Math.max(1, Number(url.searchParams.get("hours") ?? "24") || 24));
    await store.createInvitation(await sha256(invitation), now + hours * 3_600_000);
    return json(201, { invitation, expires_in_hours: hours });
  }

  if (url.pathname === "/v1/devices") {
    const limited = await legacyRedeemRefusal(request, env, auth, now);
    if (limited) return limited;
    const body = await readJson(request);
    const invitation = typeof body?.invitation === "string" ? body.invitation : "";
    if (!/^[A-Za-z0-9_-]{20,200}$/.test(invitation)) return failure(400, "invitation_invalid");
    const device = token();
    if (!(await store.redeemInvitation(await sha256(invitation), await sha256(device), now))) return failure(403, "invitation_invalid");
    return json(201, { device_token: device });
  }

  if (url.pathname === "/v1/proposals" || url.pathname === "/v1/discussions") {
    // Result discussions share the device token, quotas and budget with proposals (requirement AC-07).
    const discussion = url.pathname === "/v1/discussions";
    const presented = bearer(request);
    const deviceHash = presented ? await sha256(presented) : null;
    if (!deviceHash) return failure(401, "unauthorized");
    // The Web service's API asks for a lab. Its key is no device, and the lab is the one that is counted.
    const lab = isHostedApi(deviceHash, env) ? await labOf(request, auth) : undefined;
    if (lab === null) return failure(403, "lab_unknown");
    // User-bound tokens from the e-mail login first; invitation tokens only during migration.
    const user = lab ? { kind: "lab" as const } : auth ? await lookupDevice(auth, env, deviceHash, now) : { kind: "none" as const };
    if (user.kind === "revoked") return failure(403, "revoked");
    if (user.kind === "expired" || (user.kind === "none" && !(legacyInvitations(env) && await store.deviceActive(deviceHash)))) {
      return failure(401, "unauthorized");
    }
    const config = readConfig(env);
    if (!config) return failure(503, "proposal_service_disabled");
    if (await store.budgetBlocked()) {
      // An incident stops every request until resolved: also an occasion for its notice (once per incident).
      notify(config.budget, sendIncidentNotice);
      return unbilledFailure(503, "budget_reconciliation_required");
    }
    const body = await readJson(request);
    const discussed = discussion && body ? checkDiscussionRequest(body) : null;
    const checked = discussion ? (discussed ? { context: discussed, previews: [] as Preview[] } : null) : body && checkRequest(body);
    if (!checked) return failure(400, "request_invalid");
    const requested = body!.prompt_version ?? (discussion ? null : LEGACY_PROMPT_VERSION);
    if (typeof requested !== "string") return failure(400, "prompt_version_unsupported");
    const promptVersion: string = requested;
    if (discussion ? !DISCUSSION_PROMPT_VERSIONS.includes(promptVersion)
      : ![RECORDS_PROMPT_VERSION, CONFIRMATION_PROMPT_VERSION, CONCLUSION_PROMPT_VERSION, INTENT_PROMPT_VERSION, FIGURE_PROMPT_VERSION, ASSISTANT_PROMPT_VERSION, PROMPT_VERSION, NUCLEAR_FILTER_PREVIOUS_PROMPT_VERSION, PARENT_PREVIOUS_PROMPT_VERSION, CELLPOSE_PREVIOUS_PROMPT_VERSION, OBJECT_PREVIOUS_PROMPT_VERSION, NCL_PREVIOUS_PROMPT_VERSION, PREVIOUS_PROMPT_VERSION, PROCESSING_PROMPT_VERSION, PREIMPORT_PROMPT_VERSION, LEGACY_PROMPT_VERSION].includes(promptVersion)) return failure(400, "prompt_version_unsupported");
    if (!discussion && checked.context.field_count === 0 && promptVersion === LEGACY_PROMPT_VERSION) return failure(400, "prompt_version_unsupported");
    // Context 1.3.0 (field identifiers, folder-relative names, the design's names) goes only to the prompts that say
    // how to read it as data (#284 W7, #317's conclusion-first version the confirmation version of plan §13.4 D2 and #337's version);
    // an earlier prompt keeps its earlier context.
    if (!discussion && checked.context.protocol === "1.3.0" && ![INTENT_PROMPT_VERSION, CONCLUSION_PROMPT_VERSION, CONFIRMATION_PROMPT_VERSION, RECORDS_PROMPT_VERSION]
      .includes(promptVersion)) return failure(400, "request_invalid");
    // A discussion context 1.2.0 asks for the short form; only the prompt written for it (2026-12-18.1) is sent it.
    if (discussion && checked.context.protocol === DISCUSSION_PROTOCOL && promptVersion !== DISCUSSION_PROMPT_VERSION && promptVersion !== DISCUSSION_SHORT_PROMPT_VERSION) return failure(400, "request_invalid");
    const selected = selectProvider(config, promptVersion);
    if (!selected) return failure(503, "proposal_service_disabled");
    const modelConfig = {...selected, promptVersion};
    const requestId = request.headers.get("idempotency-key");
    if (!requestId || !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(requestId)) return failure(400, "request_id_required");
    // The hourly limit stops runaway or abusive clients. It counts only well-formed requests (so the release
    // probes without an Idempotency-Key or with an empty body are never counted), before the request ID is
    // recorded, so a client that keeps sending cannot keep adding request rows.
    const counted = lab ? `lab:${lab.id}` : deviceHash;
    const wait = await store.countHourlyRequest(counted, now, lab ? config.labHourlyRequests : config.hourlyRequests);
    if (wait !== null) return json(429, { code: "rate_limited", retry_after_seconds: wait });
    if (!(await store.claimRequest(counted, requestId.toLowerCase(), now))) return failure(409, "duplicate_request");
    const period = month(now);
    const reservation = crypto.randomUUID();
    const amount = discussion ? discussionWorstCaseUsd(modelConfig, checked.context) : worstCaseUsd(modelConfig, checked.context, checked.previews);
    // A user-bound device counts against its user's limit only; a legacy device against its own allowance.
    const admitted = lab
      ? await store.reserveForLab(reservation, period, amount, config.budget, now, lab.id, lab.limit ?? config.labUsd)
      : user.kind === "ok"
      ? await store.reserveForUser(reservation, period, amount, config.budget, now, user.email, user.limits.proposal_usd_month, deviceHash)
      : await store.reserveForDevice(reservation, period, amount, config.budget, now, deviceHash, config.deviceUsd);
    if (admitted === "user" || admitted === "device" || admitted === "lab") return json(429, { code: "quota_exceeded", resets_at: nextMonth(now) });
    if (admitted === "budget") {
      // The hold also fails when a budget incident opened after the check above: that is not a reached budget.
      if (await store.budgetBlocked()) {
        notify(config.budget, sendIncidentNotice);
        return unbilledFailure(503, "budget_reconciliation_required");
      }
      notify(config.budget, (ctx) => sendNotice(ctx, "100"));
      return json(429, { code: "monthly_budget_exhausted", resets_at: nextMonth(now) });
    }
    try {
      const settings = { ...modelConfig, fetcher: options.fetcher, pause: options.pause, beforeCall: async () => {
        if (await store.budgetBlocked()) throw new ModelError("budget_reconciliation_required");
      } };
      const result = discussion ? await draftDiscussion(settings, checked.context)
        : await draftProposal(settings, checked.context, checked.previews);
      // Non-cached input may include cache writes. Until the API's write breakdown is
      // confirmed, retain its higher tariff; this is a conservative ledger, not an invoice.
      const spent = result.usageComplete ? ((result.inputTokens - result.cachedInputTokens) * modelConfig.priceCacheWrite
        + result.cachedInputTokens * modelConfig.priceCachedIn + result.outputTokens * modelConfig.priceOut) / 1_000_000 : amount;
      await store.settle(reservation, period, spent, result.usageComplete ? {
        model: result.model, promptVersion, inputTokens: result.inputTokens,
        cachedInputTokens: result.cachedInputTokens, outputTokens: result.outputTokens, calls: result.calls,
        ...(result.cacheWriteTokens === undefined ? {} : { cacheWriteTokens: result.cacheWriteTokens }),
      } : undefined, false, options.now?.() ?? Date.now(), lab !== undefined);
      notify(config.budget, noticesAfterSettlement);
      return json(200, { draft: result.draft, model: result.model, prompt_version: promptVersion }, callHeaders(result));
    } catch (error) {
      // A provider's refusal before generation is settled at the calls completed before it (0 for none); billing
      // that is unknown (no response, a gateway's error, an unreadable or unusable answer) stays at the reserved amount.
      const { spent, usage, billed } = failedSettlement(error, amount, modelConfig);
      await store.settle(reservation, period, spent, usage ? { ...usage, model: modelConfig.model, promptVersion } : undefined,
        error instanceof ModelError && error.code === "model_usage_exceeded", options.now?.() ?? Date.now(), lab !== undefined);
      notify(config.budget, noticesAfterSettlement);
      if (error instanceof ModelError && error.validatedDraft !== undefined) {
        return json(200, { draft: error.validatedDraft, model: error.model ?? modelConfig.model, prompt_version: promptVersion },
          usage ? { "Cytellect-Model-Calls": String(usage.calls) } : {});
      }
      const code = error instanceof ModelError ? error.code : "model_unavailable";
      if (error instanceof ModelError && code === "model_unavailable") {
        // Only ModelError's allowlisted diagnostics; never provider messages or headers.
        return json(503, { code,
          ...(error.providerHttpStatus === undefined ? {} : { provider_http_status: error.providerHttpStatus }),
          ...(error.providerErrorCode === undefined ? {} : { provider_error_code: error.providerErrorCode }),
          ...(billed ? {} : { billed: false }),
        });
      }
      const status = code === "model_unavailable" || code === "budget_reconciliation_required" ? 503 : 502;
      const headers = error instanceof ModelError && code === "model_output_invalid" ? failureHeaders(error) : undefined;
      return billed ? failure(status, code, headers) : unbilledFailure(status, code, headers);
    }
  }
  return failure(404, "not_found");
}

export default {
  fetch(request: Request, env: Env, context?: { waitUntil(promise: Promise<unknown>): void }): Promise<Response> {
    return handle(request, env, new D1Store(env.DB), { waitUntil: context ? (promise) => context.waitUntil(promise) : undefined });
  },
};
