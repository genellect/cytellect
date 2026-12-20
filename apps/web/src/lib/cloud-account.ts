/**
 * Sign-in for the cloud features of a local installation (GPU inference and analysis proposals).
 *
 * The browser talks only to the local API (`/v1/account/*`); the local API holds the device
 * token and calls the cloud service. Nothing here ever sees the token. Local analysis never
 * depends on these calls.
 */
import {API, CLOUD_NETWORK_HINT, LOCAL_MODE, LOCAL_UNREACHABLE_TEXT, formatDate} from "./api";

export type AccountState = "signed_out" | "code_sent" | "pending_approval" | "allowed" | "revoked" | "expired" | "offline";
export type Allowance = {gpu_seconds_month: number | null; proposal_usd_month: number | null};
export type Usage = {gpu_seconds: number | null; proposal_usd: number | null};
export type Account = {
  state: AccountState; email?: string | null; limits?: Allowance; usage?: Usage; resets_at?: string;
  retry_after_seconds?: number; attempts_left?: number | null; requested_at?: number | null; approved?: boolean;
};
export type GpuState = {
  state: "idle" | "unconfigured" | "starting" | "ready" | "timeout" | "quota_exceeded" | "revoked" | "rejected" | "auth_required" | "offline" | "disabled" | "failed";
  resets_at?: string; scope?: "user" | "global"; busy?: boolean;
};
export type UpdateState = "idle" | "downloading" | "installing" | "restarting" | "installed" | "updated" | "failed" | "rolled_back" | "unsupported";
/**
 * The installer's `/v1/app/update` (GET and the POST that starts it). `launch` changes with every
 * start of the launcher; `stage` and `exit_code` say where the installer stopped; `store` marks the
 * Microsoft Store package, which the Store updates.
 */
export type UpdateInfo = {
  available: boolean; current?: string | null; latest?: string | null; notes_url?: string | null; state?: UpdateState; error?: string | null;
  stage?: "launch" | "timeout" | "exit" | null; exit_code?: number | null; store?: boolean; launch?: string | null;
};

export class AccountRequestError extends Error {
  constructor(public code: string, public status: number, public retryAfterSeconds?: number, public attemptsLeft?: number | null) {super(code);}
}

const loopback = () => typeof window === "undefined" || ["localhost", "127.0.0.1", "[::1]", "::1"].includes(window.location.hostname);

/** Same-origin JSON request that keeps the documented extra fields of an error (retry time, attempts left). */
export async function accountRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  if (!LOCAL_MODE || !loopback()) throw new AccountRequestError("local_host_required", 403);
  const headers = new Headers(init.headers);
  if (init.body) headers.set("Content-Type", "application/json");
  if (init.method && init.method !== "GET") headers.set("X-Cytellect-Request", "1");
  let response: Response;
  try {response = await fetch(API + path, {...init, headers, credentials: "include", cache: "no-store"});}
  catch {throw new AccountRequestError("local_api_unreachable", 0);}
  if (!response.ok) {
    let body: Record<string, unknown> = {};
    try {body = await response.json();} catch {}
    // Local routes answer {"detail": code}; an {"error": code} body is read the same way.
    const code = typeof body.detail === "string" ? body.detail : typeof body.error === "string" ? body.error : "request_failed";
    const retry = typeof body.retry_after_seconds === "number" ? body.retry_after_seconds : undefined;
    const left = typeof body.attempts_left === "number" ? body.attempts_left : undefined;
    throw new AccountRequestError(code, response.status, retry, left);
  }
  return response.json() as Promise<T>;
}
const send = <T,>(path: string, body?: unknown) => accountRequest<T>(path, {method: "POST", body: body === undefined ? undefined : JSON.stringify(body)});

export const accountApi = {
  get: () => accountRequest<Account>("/v1/account"),
  sendCode: (email: string) => send<Account>("/v1/account/code", {email}),
  verify: (code: string) => send<Account>("/v1/account/verify", {code}),
  logout: () => send<Account>("/v1/account/logout"),
  gpu: () => accountRequest<GpuState>("/v1/account/gpu"),
  startGpu: () => send<GpuState>("/v1/account/gpu"),
  firstRun: () => accountRequest<{first_run: boolean}>("/v1/local/first-run"),
  /** The installer's update route; an installation without it (404) shows nothing. */
  async update(): Promise<UpdateInfo | null> {
    try {return await accountRequest<UpdateInfo>("/v1/app/update");}
    catch (error) {if (error instanceof AccountRequestError && [404, 405].includes(error.status)) return null; throw error;}
  },
  applyUpdate: () => send<UpdateInfo>("/v1/app/update"),
  /** The same-origin local session that the workspace opens with (WorkspaceAccess). */
  reconnect: () => send<{authenticated: boolean}>("/v1/local/session"),
};

/** Japanese date of a reset or request (defined beside the API's messages, which show the AI's resume date too). */
export {formatDate};

export const normalizeEmail = (value: string) => value.trim().toLowerCase();
export const plausibleEmail = (value: string) => /^[^@\s]{1,64}@[^@\s.][^@\s]*\.[^@\s.]{2,63}$/.test(normalizeEmail(value)) && normalizeEmail(value).length <= 254;
export const plausibleCode = (value: string) => /^\d{6}$/.test(value.trim());

/** The month's GPU allowance is used up (the service refuses further detection until it resets). */
export function gpuQuotaReached(account: Account | null | undefined): boolean {
  const limit = account?.limits?.gpu_seconds_month, used = account?.usage?.gpu_seconds;
  return account?.state === "allowed" && typeof limit === "number" && typeof used === "number" && used >= limit;
}

/** The sentence for a used-up GPU allowance, with the date it resumes. */
export function gpuQuotaText(account: Account, timeZone?: string): string {
  const date = formatDate(account.resets_at, timeZone);
  return `今月の GPU の利用上限に達しました。${date ? `${date}から` : "来月から"}再び使えます。このPCでの解析は続けて使えます。`;
}

/** The header's short label. */
export function accountLabel(account: Account | null | undefined, timeZone?: string): {label: string; detail?: string} {
  switch (account?.state) {
    case "allowed": {
      const date = formatDate(account.resets_at, timeZone);
      return {label: account.email || "ログイン中", detail: gpuQuotaReached(account) ? `GPU：今月の上限${date ? `（${date}に再開）` : ""}` : "GPU・解析提案・考察：利用可"};
    }
    case "pending_approval": return {label: account.approved ? "承認済み" : "承認待ち"};
    case "code_sent": return {label: "コードの入力待ち"};
    case "revoked": return {label: "クラウド機能：停止中"};
    case "expired": return {label: "ログイン", detail: "期限切れ"};
    case "offline": return {label: account.email || "オフライン", detail: "クラウドに接続できません"};
    default: return {label: "ログイン"};
  }
}

/** Monthly usage beside the limits, e.g. "GPU 2 / 60 分 · AI（解析提案・考察） 0.40 / 5.00 ドル". */
export function usageText(account: Account): string {
  const parts: string[] = [];
  const minutes = (seconds: number | null | undefined) => seconds === null || seconds === undefined ? "–" : String(Math.ceil(seconds / 60));
  const dollars = (value: number | null | undefined) => value === null || value === undefined ? "–" : value.toFixed(2);
  if (account.limits || account.usage) {
    parts.push(`GPU ${minutes(account.usage?.gpu_seconds)} / ${minutes(account.limits?.gpu_seconds_month)} 分`);
    parts.push(`AI（解析提案・考察） ${dollars(account.usage?.proposal_usd)} / ${dollars(account.limits?.proposal_usd_month)} ドル`);
  }
  return parts.join(" · ");
}

/** One line in the AI panel once this month's AI use reaches 8 割 of a positive limit, and is not used up yet (CO-08).
 * Null below that, at or over the limit (the refusal says so), without a limit or usage, and when not signed in. */
export function aiAllowanceNotice(account: Account | null | undefined): string | null {
  const used = account?.usage?.proposal_usd, limit = account?.limits?.proposal_usd_month;
  if (account?.state !== "allowed" || typeof used !== "number" || typeof limit !== "number" || !(limit > 0)) return null;
  if (used * 10 < limit * 8 || used >= limit) return null;
  return `今月の AI（解析提案・考察）の利用枠の 8 割を使いました（${used.toFixed(2)} / ${limit.toFixed(2)} ドル）。`;
}

/** After an AI request (a proposal or a discussion) settles, answered, failed or refused by a limit, the account view is
 * read again, so the AI panel's 8 割 line appears once this month's use reaches it and leaves once the allowance is used
 * up (CO-08). The request's own result is returned unchanged; the read is not awaited and its failure is ignored (the
 * last view stays). Only when signed in: otherwise the line never shows. */
export function afterAiRequest<T>(request: Promise<T>, cloud: {account: Account | null; refresh: () => Promise<void>} | null | undefined): Promise<T> {
  const refresh = () => {if (cloud?.account?.state === "allowed") cloud.refresh().catch(() => {});};
  return request.finally(refresh);
}

const accountMessages: Record<string, string> = {
  account_email_invalid: "メールアドレスの形式を確認してください。",
  account_cloud_unreachable: `クラウドに接続できません。もう一度試してください。${CLOUD_NETWORK_HINT}`,
  account_cloud_failed: "クラウドで処理できませんでした。時間をおいてもう一度試してください。",
  account_mail_failed: "メールを送れませんでした。時間をおいてもう一度試してください。",
  account_cloud_unavailable: "クラウドのログインが一時的に使えません。時間をおいてもう一度試してください。このPCでの解析は続けて使えます。",
  account_cloud_misconfigured: "クラウドの接続先の設定が正しくありません。インストーラーをもう一度開いてください。研究データは保たれます。",
  account_code_expired: "コードの有効期限が切れました。「コードを再送」で新しいコードを受け取ってください。",
  account_code_attempts_exhausted: "入力回数の上限に達しました。「コードを再送」で新しいコードを受け取ってください。",
  account_code_format_invalid: "メールに書かれた 6 桁の数字を入力してください。",
  account_code_not_requested: "コードの受け取りからやり直してください。",
  account_already_signed_in: "すでにログインしています。",
  session_required: "作業画面の接続が切れました。画面を開き直してください。",
  local_api_unreachable: LOCAL_UNREACHABLE_TEXT,
};

/** "約 N 秒後"／"約 N 分後"／"約 N 時間後" for a wait of up to a day. */
export function waitText(seconds: number): string {
  if (seconds < 120) return `約 ${Math.max(1, Math.ceil(seconds))} 秒後`;
  if (seconds < 3600) return `約 ${Math.ceil(seconds / 60)} 分後`;
  return `約 ${Math.ceil(seconds / 3600)} 時間後`;
}

/** The researcher-facing sentence; the code itself is shown only under 詳細. */
export function accountErrorText(error: unknown): string {
  if (!(error instanceof AccountRequestError)) return accountMessages.local_api_unreachable;
  if (error.code === "account_rate_limited") return `しばらくしてからもう一度試してください（${waitText(error.retryAfterSeconds ?? 60)}）。このPCでの解析は続けて使えます。`;
  if (error.code === "account_code_invalid") return error.attemptsLeft === null || error.attemptsLeft === undefined
    ? "コードが一致しません。メールの 6 桁の数字を確かめてください。"
    : `コードが一致しません。あと ${error.attemptsLeft} 回入力できます。`;
  return accountMessages[error.code] || "処理できませんでした。もう一度試してください。";
}
export const errorDetail = (error: unknown) => error instanceof AccountRequestError ? error.code : "";

export type Notice = {text: string; action?: {kind: "retry" | "login"; label: string}; tone: "progress" | "ready" | "problem" | "info"};

/** What the GPU is doing and what to press next. Null when there is nothing to say. */
export function gpuNotice(gpu: GpuState | null | undefined, timeZone?: string): Notice | null {
  switch (gpu?.state) {
    case "starting": return gpu.busy ? {text: "GPU を準備中… 前の検出が終わると始まります。", tone: "progress"}
      : {text: "GPU を起動中… 停止中からの起動には 1〜2 分かかり、待ち時間も利用時間に含みます。", tone: "progress"};
    case "ready": return {text: "GPU の準備ができました。", tone: "ready"};
    case "timeout": return {text: "GPU の起動が 2 分以内に完了しませんでした。GPU の混雑時は起動に時間がかかります。", action: {kind: "retry", label: "再試行"}, tone: "problem"};
    case "quota_exceeded": {
      const date = formatDate(gpu.resets_at, timeZone);
      const whose = gpu.scope === "global" ? "クラウド GPU 全体の今月の利用上限" : "今月の GPU の利用上限";
      return {text: `${whose}に達しました。${date ? `${date}から` : "来月から"}再び使えます。このPCでの解析は続けて使えます。`, tone: "problem"};
    }
    case "revoked": return {text: "クラウド機能の利用が停止されています。オーナーにお問い合わせください。このPCでの解析は続けて使えます。", tone: "problem"};
    case "auth_required": return {text: "ログインの有効期限が切れました。もう一度ログインしてください。", action: {kind: "login", label: "ログイン"}, tone: "problem"};
    case "disabled": return {text: "クラウド GPU は現在停止しています。時間をおいてもう一度試してください。このPCでの解析は続けて使えます。", action: {kind: "retry", label: "再試行"}, tone: "problem"};
    case "rejected": case "failed": return {text: "GPU に接続できませんでした。少し待ってからもう一度試してください。このPCでの解析は続けて使えます。", action: {kind: "retry", label: "再試行"}, tone: "problem"};
    case "offline": return {text: `クラウドに接続できません。${CLOUD_NETWORK_HINT}このPCでの解析は続けて使えます。`, action: {kind: "retry", label: "再試行"}, tone: "problem"};
    case "unconfigured": return {text: "Cellpose の検出はクラウドの GPU で行うため、ログインが必要です。", action: {kind: "login", label: "ログイン"}, tone: "info"};
    default: return null;
  }
}

/**
 * Restart the GPU by itself only when a sign-in actually happened (not allowed → allowed) and
 * the GPU was waiting for one. A refreshed account that stays allowed changes nothing, so an
 * invalid explicit GPU key (which takes precedence over the account) does not loop.
 */
export function restartGpuAfterSignIn(wasAllowed: boolean | null, allowed: boolean, gpu: GpuState["state"] | undefined): boolean {
  return wasAllowed === false && allowed && (gpu === "unconfigured" || gpu === "auth_required");
}

/** The header's phase while a Cellpose detection runs. */
export function inferencePhase(gpu: GpuState | null | undefined, running: boolean): string | null {
  if (!running) return null;
  if (gpu?.state === "starting") return gpu.busy ? "GPU を準備中…" : "GPU を起動中…";
  return "検出中…";
}

/** The top banner while an access request waits for the owner. */
export function pendingNotice(account: Account | null | undefined, timeZone?: string): Notice | null {
  if (account?.state !== "pending_approval") return null;
  if (account.approved) return {text: "利用が承認されました。", action: {kind: "login", label: "ログインを続ける"}, tone: "ready"};
  const when = formatDate(account.requested_at ?? null, timeZone, true);
  return {text: `承認待ち${when ? `（${when} に申請）` : ""}。承認時にメールで通知します。このPCでの解析は続けて使えます。`, tone: "info"};
}

/** Account notices other than pending approval (revoked, expired). */
export function accountNotice(account: Account | null | undefined): Notice | null {
  if (account?.state === "revoked") return {text: "クラウド機能の利用が停止されています。オーナーにお問い合わせください。このPCでの解析は続けて使えます。", tone: "problem"};
  if (account?.state === "expired") return {text: "ログインの有効期限が切れました。もう一度ログインしてください。", action: {kind: "login", label: "ログイン"}, tone: "info"};
  return null;
}

/** States after which an update no longer changes by itself. */
export const UPDATE_SETTLED: ReadonlySet<string> = new Set(["installed", "updated", "failed", "rolled_back", "unsupported", "idle"]);
/** 409 refusals of POST /v1/app/update. */
export const UPDATE_JOBS_RUNNING = "update_jobs_running";
export const UPDATE_IN_PROGRESS = "update_in_progress";
export const UPDATE_NOT_AVAILABLE = "update_not_available";
export const UPDATE_UNSUPPORTED = "update_unsupported";
/** GET /v1/app/update: a newer release exists, but this version has no key to verify it with. */
export const UPDATE_SIGNING_KEY_MISSING = "update_signing_key_missing";
/** Settled states the installer keeps until the next update; each is shown once per occurrence. */
export const UPDATE_REMEMBERED: ReadonlySet<string> = new Set(["updated", "installed", "failed", "rolled_back"]);

/**
 * Identity of one settled update for 「一度だけ」. The update status carries no timestamp
 * (state.json's time is not returned), so the state, both versions and the error stand in for it.
 */
export function updateSignature(info: UpdateInfo): string {
  return [info.state ?? "", info.current ?? "", info.latest ?? "", info.error ?? ""].join(":");
}
/** The update did not start, and the analysis goes on; the offer and its button stay. */
export const UPDATE_JOBS_RUNNING_TEXT = "解析の実行中のため、更新は開始していません。";
/** 「更新」 found nothing newer (409 update_not_available). */
export const UPDATE_NONE_TEXT = "新しい版：なし";
/** 409 update_unsupported: the way that does update this copy (docs/install-windows.ja.md, 7). */
export const UPDATE_UNSUPPORTED_TEXT = "この版の更新には、cytellect.app の新しい版のインストーラーが必要です。";
export const UPDATE_STORE_TEXT = "Microsoft Store 版の更新には、Microsoft Store が必要です。";
/** Where work goes on after the restart: the banner reconnects this tab. */
export const UPDATE_RESUME_TEXT = "更新後の再開先：この画面";
export const UPDATE_POLL_MS = 3_000;
/** Downloading and installing a release can take a while; stop following after this and say so. */
export const UPDATE_FOLLOW_MS = 20 * 60_000;
const RELEASE_NOTES = "https://github.com/genellect/cytellect/releases/tag/";

/** The way forward when the in-app update cannot finish (for example, github.com is blocked): the installer. */
/**
 * A refused signature, manifest or installer hash can mean a replaced release asset. The banner
 * then never points to a manual download of that release, which nothing would verify before it runs.
 */
export const isUpdateVerificationError = (error: string | undefined) =>
  !!error && (error.startsWith("update_signature_") || error.startsWith("update_manifest_") || error === "update_installer_hash_mismatch");
export const UPDATE_VERIFICATION_TEXT = "新しい版のファイルを検証できなかったため、更新を中止しました。今の版のまま使えます。ほかの方法で新しい版を入れず、Cytellect のオーナーにお知らせください。";
/** Release notes link only to a release page of this project (never a download), after normalizing the URL. */
export function safeNotesUrl(value: string | null | undefined): string | null {
  if (typeof value !== "string") return null;
  try {
    const href = new URL(value).href;
    return href.startsWith(RELEASE_NOTES) && href.length > RELEASE_NOTES.length ? href : null;
  } catch {return null;}
}

/** Sign-ins again after a 401 while following, before the banner asks to reopen the workspace. */
export const UPDATE_RECONNECT_LIMIT = 3;
export const UPDATE_SESSION_LOST_TEXT = "更新の状態を確認できませんでした。作業画面を開き直してください。";

/**
 * Follow a started update until it settles. The local API restarts on the way, so a failed
 * request (the connection drops) is waited out; after `limitMs` the result is "timeout".
 * The stopping launcher revokes the local sessions, so the new version answers 401: the
 * session is opened again with `reconnect` (as the workspace opens it) and following goes on.
 * A 401 that a new session does not resolve, or a refused reconnect, is "session_lost".
 */
export async function followUpdate(get: () => Promise<UpdateInfo | null>, options: {sleep?: (ms: number) => Promise<void>; now?: () => number; pollMs?: number; limitMs?: number; signal?: AbortSignal; reconnect?: () => Promise<unknown>; progress?: (info: UpdateInfo) => void} = {}): Promise<UpdateInfo | "timeout" | "cancelled" | "session_lost"> {
  const sleep = options.sleep ?? ((ms: number) => new Promise<void>(resolve => setTimeout(resolve, ms)));
  const now = options.now ?? Date.now;
  const deadline = now() + (options.limitMs ?? UPDATE_FOLLOW_MS);
  let reconnects = 0;
  while (now() < deadline) {
    await sleep(options.pollMs ?? UPDATE_POLL_MS);
    // The banner stops following when it unmounts or starts following again.
    if (options.signal?.aborted) return "cancelled";
    let info: UpdateInfo | null;
    try {info = await get();}
    catch (error) {
      if (!(error instanceof AccountRequestError && error.status === 401)) continue; // Restarting: briefly unreachable.
      if (!options.reconnect || reconnects >= UPDATE_RECONNECT_LIMIT) return "session_lost";
      reconnects += 1;
      try {await options.reconnect();}
      catch (failure) {
        // Unreachable again: keep waiting. An answer that refuses the session ends following.
        if (!(failure instanceof AccountRequestError && failure.status === 0)) return "session_lost";
      }
      if (options.signal?.aborted) return "cancelled";
      continue;
    }
    if (options.signal?.aborted) return "cancelled";
    if (info && UPDATE_SETTLED.has(info.state ?? "idle")) return info;
    // Still running: the banner shows the stage it has reached.
    if (info) options.progress?.(info);
  }
  return "timeout";
}

/** The stage of a running update, from the click (受付) to the restart. */
const UPDATE_STAGES: Record<string, string> = {accepted: "受付", downloading: "ダウンロード中", installing: "インストール中", restarting: "再起動中"};
const stageNotice = (stage: string): Notice => ({text: `更新：${UPDATE_STAGES[stage]}。${UPDATE_RESUME_TEXT}`, tone: "progress"});

/** The code under 詳細, with where the installer stopped, e.g. "update_install_failed stage=exit exit_code=1". */
export function updateErrorDetail(info: UpdateInfo): string | undefined {
  if (typeof info.error !== "string" || !info.error) return undefined;
  const stage = typeof info.stage === "string" && info.stage ? ` stage=${info.stage}` : "";
  const code = typeof info.exit_code === "number" ? ` exit_code=${info.exit_code}` : "";
  return `${info.error}${stage}${code}`;
}

/** A line of the update banner. `later` marks an offer that 「後で」 hides for this launch; `closable`, a result line. */
export type UpdateLine = Notice & {error?: string; later?: boolean; closable?: boolean};

/** The update banner: what is happening and what to press. Null when there is nothing to show. */
export function updateNotice(info: UpdateInfo | null | undefined, following = false): UpdateLine | null {
  if (!info) return null;
  // The Microsoft Store updates its package: no in-app offer.
  if (info.store) return null;
  const error = updateErrorDetail(info);
  const version = info.latest ? `（${info.latest}）` : "";
  switch (info.state) {
    case "downloading": case "installing": case "restarting": return stageNotice(info.state);
    case "updated": return {text: `更新：完了${version}`, tone: "ready"};
    // Installed, but an analysis that started meanwhile kept the current version running.
    case "installed": if (info.current && info.current === info.latest) return null; return {text: `更新の準備ができました${version}。次に Cytellect を起動したときに新しい版になります。`, tone: "ready"};
    case "failed": return {text: isUpdateVerificationError(info.error ?? undefined) ? UPDATE_VERIFICATION_TEXT : "更新できませんでした。今の版のまま使えます。あとでもう一度お試しください。", tone: "problem", error,
      ...(info.available ? {action: {kind: "retry" as const, label: "再試行"}} : {})};
    case "rolled_back": return {text: "元の版で起動しました。あとでもう一度更新してください。", tone: "problem", error,
      ...(info.available ? {action: {kind: "retry" as const, label: "再試行"}} : {})};
    // This version has no key to verify a release with: the newer one is installed with its installer.
    case "unsupported": return info.error === UPDATE_SIGNING_KEY_MISSING
      ? {text: `新しい版${version}があります。cytellect.app から新しい版のインストーラーをダウンロードして開いてください。研究データと設定は引き継がれます。`, tone: "info", later: true} : null;
    default:
      if (following) return stageNotice("accepted");
      return info.available ? {text: `更新があります${version}。研究データと設定は引き継がれます。`, tone: "info", action: {kind: "retry", label: "更新"}, later: true} : null;
  }
}

/** What the banner does with a refusal of 「更新」 (POST /v1/app/update). */
export type UpdateRefusal = "follow" | "jobs_running" | "not_available" | "unsupported" | "failed";
export function updateRefusal(code: string): UpdateRefusal {
  switch (code) {
    case UPDATE_IN_PROGRESS: return "follow"; // Started from another tab or a double click: show that update's stage.
    case UPDATE_JOBS_RUNNING: return "jobs_running"; // Not a failure; the analysis goes on and the button stays.
    case UPDATE_NOT_AVAILABLE: return "not_available";
    case UPDATE_UNSUPPORTED: return "unsupported";
    default: return "failed";
  }
}

/** The result of 「更新」 that the update status itself does not carry. */
export type UpdateOutcome = "jobs_running" | "not_available" | "unsupported" | "timeout" | "session_lost" | null;

/** 「後で」 hides the offer until the launcher starts again (its `launch` identifier changes). */
export const UPDATE_LATER_KEY = "cytellect.update.later";
export function updateLaterHides(info: UpdateInfo | null | undefined, later: string | null): boolean {
  return later !== null && later === (info?.launch ?? "");
}

/** The one line the update banner shows, or null. */
export function updateBannerLine(info: UpdateInfo | null | undefined, options: {following?: boolean; outcome?: UpdateOutcome; later?: string | null} = {}): UpdateLine | null {
  switch (options.outcome) {
    case "timeout": return {text: UPDATE_TIMEOUT_TEXT, tone: "problem"};
    case "session_lost": return {text: UPDATE_SESSION_LOST_TEXT, tone: "problem"};
    case "not_available": return {text: UPDATE_NONE_TEXT, tone: "info", closable: true};
    case "unsupported": return {text: info?.store ? UPDATE_STORE_TEXT : UPDATE_UNSUPPORTED_TEXT, tone: "info", closable: true};
  }
  const offered = updateNotice(info, options.following);
  if (!offered) return null;
  if (offered.later && updateLaterHides(info, options.later ?? null)) return null;
  if (options.outcome === "jobs_running" && offered.action) return {...offered, text: `${UPDATE_JOBS_RUNNING_TEXT}${offered.text}`};
  return offered;
}
export const UPDATE_TIMEOUT_TEXT = "更新の完了を確認できませんでした。ページを再読み込みして、更新の状態を確認してください。";
export const UPDATE_SEEN_KEY = "cytellect.update.seen";

/** Seconds until 「コードを再送」 is enabled. */
export const resendWait = (retryAt: number, now: number) => Math.max(0, Math.ceil((retryAt - now) / 1000));

/** Poll interval for a pending request: 45 s, within the 30–60 s the owner's approval needs. */
export const PENDING_POLL_MS = 45_000;
/** Shown beside the usage: the cloud counts the wait for the GPU to start as GPU time. */
export const GPU_TIME_NOTE = "GPU の利用時間には、起動の待ち時間を含みます。";
export const GPU_POLL_MS = 3_000;
export const FIRST_RUN_KEY = "cytellect.first-run.dismissed";
