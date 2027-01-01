/**
 * What the Web service's screens say where the other editions speak of the PC, its administrator, an invitation or the
 * installation. `api.ts` reads these texts before its own. A failure that only the Web service has belongs here; one
 * that the PC edition has too belongs in `api.ts`, and here when the text there does not fit or there is none. The codes
 * and texts: docs/drafts/cloud-migration (contracts.md 8.3 and units-web.md, W09-2).
 */

/** Fixed by the build, which leaves every text below out of the other editions' files: there the tables are empty. */
const WEB_SERVICE = process.env.NEXT_PUBLIC_CYTELLECT_WEB_MODE === "cloud";

const REQUEST_REFUSED = "依頼を確認できませんでした。画面を再読み込みしてください。";
const AI_FAILED = "AI のサービスに問題があります。続く場合は、お問い合わせください。";
const DETECTION_FAILED = "核小体・細胞の検出に失敗しました。もう一度実行してください。";
const DETECTION_UNAVAILABLE = "検出を実行できませんでした。続く場合は、お問い合わせください。";
const FIGURE_UNAVAILABLE = "図を作成できませんでした。続く場合は、お問い合わせください。";
const ANALYSIS_INTERRUPTED = "解析を続けられませんでした。もう一度実行してください。";
const SENT_AGAIN = "再送すると、今月の枠を使う場合があります。";
const AI_ALLOWANCE_USED = "今月の AI（解析提案・考察）の枠を使い切りました。再開日：{日付}";

/** `{日付}` is the day a limit lifts; read the table through `cloudMessage`, which fills it. */
export const CLOUD_MESSAGES: Readonly<Record<string, string>> = !WEB_SERVICE ? {} : {
  api_unreachable: "サーバーに接続できません。通信の状態を確認してください。",
  session_required: "ログインの期限が切れました。ログインし直してください。",
  account_changed: "ほかの人がログインしました。画面を開き直してください。",
  origin_or_csrf_invalid: REQUEST_REFUSED,
  local_host_required: REQUEST_REFUSED,
  local_origin_required: REQUEST_REFUSED,
  invitation_invalid: REQUEST_REFUSED,
  workspace_not_found: "解析が見つかりません。",
  busy_try_again: "混み合っています。少し待ってから、もう一度試してください。",
  analysis_paused: "点検のため、新しい解析を止めています。保存した結果は見られます。",
  service_read_only: "いまは見るだけの状態です。新しい解析と変更は止めています。",

  upload_body_limit: "送る内容が大きいため、受け付けられません。",
  upload_storage_unreachable: "画像の保管先に接続できません。通信の状態を確認してください。",

  worker_interrupted: "解析が途中で止まりました。もう一度実行してください。",
  job_time_limit: "解析が制限時間内に終わりませんでした。大きい画像は、必要な部分を切り出して使ってください。",
  stored_file_damaged: "保存した画像か結果を読めませんでした。お問い合わせください。",
  image_reader_changed: "この画像は、いまの版では開けません。画像は保存されています。お問い合わせください。",
  bundle_incomplete: ANALYSIS_INTERRUPTED,
  bundle_file_damaged: ANALYSIS_INTERRUPTED,
  compression_failed: ANALYSIS_INTERRUPTED,
  output_missing: ANALYSIS_INTERRUPTED,
  output_not_allowed: ANALYSIS_INTERRUPTED,
  cellpose_answer_missing: ANALYSIS_INTERRUPTED,

  gpu_detection_unavailable: "GPU を使う検出は、いま使えません。ほかの検出を選んでください。",
  cellpose_remote_failed: DETECTION_FAILED,
  cellpose_remote_output_invalid: DETECTION_FAILED,
  cellpose_remote_unreachable: DETECTION_FAILED,
  cellpose_remote_disabled: "核小体・細胞の検出：停止中",
  // What the PC edition asks its owner to install, set up or sign in to is the service's own here.
  cellpose_runtime_missing: DETECTION_UNAVAILABLE,
  cellpose_model_missing: DETECTION_UNAVAILABLE,
  cellpose_model_identity_mismatch: DETECTION_UNAVAILABLE,
  cellpose_model_integrity_failed: DETECTION_UNAVAILABLE,
  cellpose_gpu_unavailable: DETECTION_UNAVAILABLE,
  cellpose_remote_url_invalid: DETECTION_UNAVAILABLE,
  cellpose_remote_rejected: DETECTION_UNAVAILABLE,
  cellpose_remote_version_mismatch: DETECTION_UNAVAILABLE,
  cellpose_remote_revoked: DETECTION_UNAVAILABLE,
  cellpose_remote_quota_exceeded: DETECTION_UNAVAILABLE,
  cellpose_remote_auth_required: DETECTION_UNAVAILABLE,
  fiji_not_configured: DETECTION_UNAVAILABLE,
  fiji_temporary_path_invalid: DETECTION_UNAVAILABLE,
  fiji_temporary_path_too_long: DETECTION_UNAVAILABLE,
  japanese_font_not_installed: FIGURE_UNAVAILABLE,
  sans_serif_font_not_installed: FIGURE_UNAVAILABLE,
  figure_font_glyphs_unavailable: "選択した書体では図中の一部の文字を表示できません。図の言語とラベルを確認してください。",

  export_expired: "書き出したファイルの保存期間（14 日）が過ぎました。もう一度書き出してください。",
  archive_empty: "終わった解析がありません。",
  archive_too_large: "画像の合計が大きいため、まとめてダウンロードできません。",

  service_budget_exhausted: "今月の計算枠（全利用者の合計）を使い切りました。再開日：{日付}",
  lab_limit_reached: "今月の枠を使い切りました。再開日：{日付}",
  lab_storage_full: "保管の容量がいっぱいです。使わない解析を消すと、続けられます。",
  // The refusal does not say until when, so the contract's sentence stands without its date.
  lab_closing: "この研究室の利用は終わりました。見ることと書き出しができます。",
  terms_required: "利用規約への同意が必要です。",

  proposal_service_disabled: "AI（解析提案・考察）：停止中",
  proposal_budget_reconciliation_required: "AI（解析提案・考察）：点検中",
  proposal_access_revoked: "AI（解析提案・考察）：利用停止。お問い合わせください。",
  proposal_quota_exhausted: AI_ALLOWANCE_USED,
  proposal_allowance_exhausted: AI_ALLOWANCE_USED,
  proposal_service_budget_exhausted: "今月の AI（解析提案・考察）は、サービス全体の上限に達しました。再開日：{日付}",
  proposal_service_unauthorized: AI_FAILED,
  proposal_service_misconfigured: AI_FAILED,
  proposal_service_version_mismatch: AI_FAILED,
  proposal_service_request_incompatible: AI_FAILED,
  proposal_service_unavailable: AI_FAILED,
  proposal_response_invalid: AI_FAILED,
  proposal_model_unavailable: AI_FAILED,
  proposal_provider_context_length_exceeded: "AI への入力が長さの上限を超えました。指示を短くしてください。",
  // Nobody bills the researcher: what a second request can cost is a part of the laboratory's allowance.
  proposal_model_output_invalid: `AI の出力を読み取れませんでした。${SENT_AGAIN}`,
  proposal_model_output_incomplete: `AI の出力が途中で終わりました。${SENT_AGAIN}`,
  proposal_explicit_retry_required: `前回の依頼が未完了です。${SENT_AGAIN}`,
};

/** The Web service's text for a code; undefined where the shared one fits, and in the other editions. `date`: the day a
 * limit lifts, as the screen writes it. Whatever else the model's provider answers (`proposal_provider_*`) is the
 * service's to mend. */
export function cloudMessage(code: string, date = ""): string | undefined {
  if (!WEB_SERVICE) return undefined;
  return (Object.hasOwn(CLOUD_MESSAGES, code) ? CLOUD_MESSAGES[code].replace("{日付}", date || "来月 1 日") : undefined) ?? (code.startsWith("proposal_provider_") ? AI_FAILED : undefined);
}

/** What a failed request says once the session has ended. The Web service's screens leave it out where it would stand beside the
 * notice with the way back in (entry/Parts.tsx). "" in the other editions. */
export const SESSION_ENDED = cloudMessage("session_required") ?? "";

/** Why the service holds back a step of a run, or a job (`waiting`, contracts.md 6.2): what a line says, and what goes on behind it where
 * there is room. {日付}: the first day of the next month, when the budget begins anew. `service`: a run, whose steps the service starts one
 * after the other. `screen`: a result, a figure or a file, whose parts the open page asks for one after the other. `correction`: a whole
 * sentence, for a line that has said what was saved. */
type Waits = "service" | "screen" | "correction";
const WAITING: Readonly<Record<string, {line: string} & Record<Waits, string>>> = !WEB_SERVICE ? {} : {
  budget: {line: "待機中：今月の計算枠", service: "（全利用者の合計）を使い切りました。枠が戻ると、自動で始まります（遅くとも {日付}）。",
    screen: "（全利用者の合計）を使い切りました。枠が戻ると、この画面で続けます（遅くとも {日付}）。",
    correction: "今月の計算枠（全利用者の合計）を使い切ったため、枠が戻ると自動で測定します（遅くとも {日付}）。"},
  paused: {line: "待機中：点検", service: "中です。終わると、自動で始まります。", screen: "中です。終わると、この画面で続けます。", correction: "点検中のため、終わると自動で測定します。"},
  large: {line: "待機中：ほかの大きい画像の解析", service: "が終わると、自動で始まります。", screen: "が終わると、この画面で続けます。", correction: "ほかの大きい画像の解析が終わると、自動で測定します。"},
  workers: {line: "待機中：解析の計算機に接続できません", service: "。つながると、自動で始まります。", screen: "。つながると、この画面で続けます。",
    correction: "解析の計算機に接続できないため、つながると自動で測定します。"},
  storage: {line: "待機中：画像の保管先に接続できません", service: "。つながると、自動で始まります。", screen: "。つながると、この画面で続けます。",
    correction: "画像の保管先に接続できないため、つながると自動で測定します。"},
};
export const WAITING_MESSAGES: Readonly<Record<string, string>> = Object.fromEntries(Object.entries(WAITING).map(([reason, {line}]) => [reason, line]));
/** What is said while the nuclei of a large image are searched (`long`, which the service puts beside the step). It does that without the page, which has to be open only for what was chosen meanwhile. "" in the other editions. */
export const LONG_WAIT = WEB_SERVICE ? "大きい画像では、数十分かかることがあります。" : "";
export const GOES_ON = WEB_SERVICE ? "画面を閉じても続きます。" : "";
/** The whole of the reason that a line names; the line itself where it names none. */
export function waitingInFull(line: string, what: Waits = "service", now = new Date()): string {
  const reason = Object.values(WAITING).find(({line: start}) => line.includes(start));
  if (!reason) return line;
  const next = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 1));  // The month of the budget is counted in UTC.
  return `${what === "correction" ? "" : reason.line}${reason[what]}`.replace("{日付}", `${next.getMonth() + 1}月${next.getDate()}日`);
}

/** What the Web service's screens say about the AI: usable, stopped, or not to be read. Nothing about it is the
 * researcher's to set up, and nothing is said while its state is being read. */
export function cloudAiStatusText({checking, failed, status}: {checking: boolean; failed: boolean; status: {state: string} | null}): string {
  if (!WEB_SERVICE || checking) return "";
  if (failed || !status) return "AI（解析提案・考察）：確認できません";
  return status.state === "available" ? "解析提案・考察：利用可" : CLOUD_MESSAGES.proposal_service_disabled;
}
