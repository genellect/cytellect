import {isShowcaseNoticeCode, showcaseActive, showcaseNotices, showcaseTransport} from "./showcase";
import {reportConnection} from "./local-connection";
import {cloudMessage} from "./cloud-messages";
import {ACCOUNT_HEADER, arrival, noteAnswer, noteRefusal, openedFor} from "./web-session";
import {refusalMessage} from "./workspace/intake-reasons";
import type {components} from "./generated";
export const LOCAL_MODE = process.env.NEXT_PUBLIC_CYTELLECT_WEB_MODE === "local";
/** The Web service: a static export whose address also answers /v1 (docs/web.md). None of the PC edition's own routes exist there. */
export const CLOUD_MODE = process.env.NEXT_PUBLIC_CYTELLECT_WEB_MODE === "cloud";
export const API = LOCAL_MODE || CLOUD_MODE ? "" : process.env.NEXT_PUBLIC_API_ORIGIN || (process.env.NODE_ENV === "development" ? "http://localhost:8000" : "");
export const API_CONFIGURED = LOCAL_MODE || CLOUD_MODE || !!API;
/** An analysis API on this computer (Docker Desktop, development): the owner's own installation. */
export const LOOPBACK_API = (() => {try {return ["localhost", "127.0.0.1", "[::1]"].includes(new URL(API).hostname);} catch {return false;}})();
/** The public build without an analysis API hosts the serverless demo (/demo). */
export const PUBLIC_SHOWCASE = !API_CONFIGURED;
/** Local mode: the launcher (the small 「Cytellect」 window) is closed or stopped; say how to start it again. */
export const LOCAL_UNREACHABLE_TEXT = "Cytellect に接続できません。小さな「Cytellect」の画面が閉じている場合は、デスクトップの「Cytellect」をもう一度開いてください。";
/** Local mode: the PC reaches no cloud service. University networks often restrict it; name the host to allow. */
export const CLOUD_NETWORK_HINT = "大学や研究室のネットワークでは、接続が制限されている場合があります。続く場合は、ネットワーク管理者に api.cytellect.app への接続の許可を依頼してください。";
/** What a refusal says beside its code: when a stopped AI resumes (docs/drafts/cost-controls/plan.md, section 6.4). */
export type ErrorDetails = {resets_at?: string; retry_after_seconds?: number};
/** `reasons`: the machine-readable reasons a refusal carries (for example a refused AI draft, #284 W2). */
export class ApiError extends Error { constructor(public code: string, public status: number, public reasons: string[] = [], public details: ErrorDetails = {}) { super(code); } }
/** No answer at all: the request was not sent, or its answer was lost (status 0, never a server's refusal). */
export const UNREACHABLE_CODE = "api_unreachable";
const LOOPBACK_HOSTS = ["localhost","127.0.0.1","[::1]","::1"];
const isAbort = (error:unknown) => error instanceof DOMException && error.name === "AbortError";
/** Local mode: one new session for every request that met a 401 at the same time (the launcher revokes sessions at each stop). */
let renewing: Promise<boolean> | null = null;
function renewLocalSession(): Promise<boolean> {
 // The same POST as the workspace's opening (WorkspaceAccess); the cookie is HttpOnly and never read here.
 renewing ??= fetch(API + "/v1/local/session", {method:"POST",headers:{"X-Cytellect-Request":"1"},credentials:"include",cache:"no-store"})
   .then(response => response.ok, () => false).finally(() => {renewing = null;});
 return renewing;
}
async function detailCode(result: Response, fallback: string) {
 try { const value = await result.clone().json(); if (typeof value.detail === "string") return value.detail as string;
   if (value.detail && typeof value.detail.code === "string") return value.detail.code as string; } catch {}
 return fallback;
}
/** The reason codes a structured refusal carries (#284 W2); never its text. */
async function detailReasons(result: Response): Promise<string[]> {
 try { const value = await result.clone().json(); if (value.detail && Array.isArray(value.detail.reasons)) return value.detail.reasons.filter((item: unknown): item is string => typeof item === "string"); } catch {}
 return [];
}
/** The checked fields a structured refusal carries beside its code; anything else is left out. */
async function detailFields(result: Response): Promise<ErrorDetails> {
 const details: ErrorDetails = {};
 try { const value = (await result.clone().json())?.detail;
   if (value && typeof value === "object") {
     if (typeof value.resets_at === "string" && value.resets_at.length <= 64) details.resets_at = value.resets_at;
     if (Number.isInteger(value.retry_after_seconds) && value.retry_after_seconds >= 0) details.retry_after_seconds = value.retry_after_seconds;
   } } catch {}
 return details;
}
async function sent(send: () => Promise<Response>): Promise<Response> {
 try { return await send(); }
 catch (error) { if (isAbort(error)) throw error; if (LOCAL_MODE) reportConnection("unreachable"); throw new ApiError(UNREACHABLE_CODE, 0); }
}
/** Routes that open or end a session themselves: their 401 is the answer, never renewed. */
const sessionRoute = (path: string, method: string) => path.startsWith("/v1/local/session") || path.startsWith("/v1/invitations")
 || path.startsWith("/v1/desktop/session") || (path.startsWith("/v1/session") && method !== "GET");
/** Routes that answer without a session: their answer says nothing about one. */
const openRoute = (path: string, method: string) => path.startsWith("/v1/local/setup") || path.startsWith("/v1/local/first-run")
 || (path.startsWith("/v1/local/session") && method === "GET");
/** Only a session this page has used is renewed: a page that has none yet starts it from its own screen (「解析を開始」). */
let sessionUsed = false;
/** Local mode: what an answer (or its absence) says about the connection; a 401 is renewed once, then sent again once. */
async function localExchange(send: () => Promise<Response>, path: string, method = "GET"): Promise<Response> {
 let result = await sent(send);
 if (result.status === 401 && sessionUsed && !sessionRoute(path, method) && await detailCode(result, "") === "session_required"
   && await renewLocalSession()) result = await sent(send); // A 401 is refused before the route runs: nothing was written.
 if (result.ok && !openRoute(path, method)) sessionUsed = !(path.startsWith("/v1/session") && method === "DELETE");
 if (result.status === 401 && await detailCode(result, "") === "session_required") reportConnection("session");
 else if (result.status === 403 && await detailCode(result, "") === "local_origin_required") reportConnection("origin");
 else reportConnection("connected");
 return result;
}
function assertLocalHost() {
 if(LOCAL_MODE && typeof window!=="undefined" && !LOOPBACK_HOSTS.includes(window.location.hostname)) {reportConnection("origin"); throw new ApiError("local_host_required",403);}
}
/** On the Web service only what reads may be asked before it is known who is there: where the answer is another's, it is asked once more. */
export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
 const showcase = !API_CONFIGURED && showcaseActive();
 if(!API_CONFIGURED && !showcase) throw new ApiError("server_not_configured",503);
 assertLocalHost();
 const headers = new Headers(options.headers), named = !!openedFor();
 // What is written says whose it is. A page that somebody else has just taken over, or that does not know yet, writes nothing.
 if (CLOUD_MODE && !named && !["GET", "HEAD"].includes(options.method ?? "GET")) throw new ApiError("account_changed", 409);
 if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
 if (options.method && !["GET", "HEAD"].includes(options.method)) headers.set("X-Cytellect-Request", "1");
 if (openedFor()) headers.set(ACCOUNT_HEADER, openedFor());
 const send = () => fetch(API + path, {...options, headers, credentials: "include", cache: "no-store"});
 const result = showcase ? await showcaseTransport()!.fetch(path, {...options, headers}) : LOCAL_MODE ? await localExchange(send, path, (options.method || "GET").toUpperCase()) : await sent(send);
 if (!result.ok) {
   const code = await detailCode(result, "request_failed");
   noteRefusal(result.status, code);
   throw new ApiError(code, result.status, await detailReasons(result), await detailFields(result));
 }
 // Asked before the page knew who is there, an answer waits until it does. It may be about somebody who was signed in a moment before.
 if (CLOUD_MODE && !named) {
   await arrival();
   if (result.headers.get(ACCOUNT_HEADER) !== openedFor()) return request<T>(path, options);
 }
 noteAnswer();
 if (result.status === 204) return undefined as T; // No content (e.g. the engine warm-up hint).
 return result.json() as Promise<T>;
}
export const post = <T,>(path: string, body?: unknown, headers?: Record<string, string>) => request<T>(path, {method:"POST",headers,body:body === undefined ? undefined : JSON.stringify(body)});
export async function fetchBlob(path: string, signal?: AbortSignal): Promise<Blob> {
 return (await fetchPrivateResponse(path,signal)).blob();
}
export async function fetchPrivateResponse(path: string, signal?: AbortSignal): Promise<Response> {
 if(!API_CONFIGURED && showcaseActive()) {
   const result = await showcaseTransport()!.fetch(path, {signal});
   if (!result.ok) {
     let code = "artifact_unavailable";
     try { const value = await result.clone().json(); if (typeof value.detail === "string" && isShowcaseNoticeCode(value.detail)) code = value.detail; } catch {}
     throw new ApiError(code, result.status);
   }
   return result;
 }
 if(!API_CONFIGURED) throw new ApiError("server_not_configured",503);
 assertLocalHost();
 const headers = openedFor() ? {[ACCOUNT_HEADER]: openedFor()} : undefined;
 const send = () => fetch(API + path, {credentials:"include",cache:"no-store",signal,headers});
 const result = LOCAL_MODE ? await localExchange(send, path) : await sent(send);
 if (!result.ok) {
  // The Web service says why: the time of an export is over, its storage does not answer now, or the session has ended.
  const code = await detailCode(result, "artifact_unavailable");
  noteRefusal(result.status, code);
  throw new ApiError(CLOUD_MODE ? code : "artifact_unavailable", result.status);
 }
 noteAnswer();
 return result;
}
/** A ZIP that a job has made: in the Web service the browser takes it from the storage, whose answer names the file. */
const JOB_ZIP = /^\/v1\/jobs\/[^/?]+\/files\/[^/?]+\.zip$/;
export async function download(path: string, name: string) {
 const anchor = document.createElement("a"); anchor.download=name;
 if (CLOUD_MODE && JOB_ZIP.test(path)) {anchor.href=(await request<components["schemas"]["FileLink"]>(`${path}/link`)).url;anchor.click();return;}
 const blob = await fetchBlob(path); const url = URL.createObjectURL(blob);
 anchor.href=url;anchor.click();
 setTimeout(() => URL.revokeObjectURL(url),1000);
}
/** The texts by code. The Web service reads its own first (`cloud-messages.ts`, whose test reads every text here). */
export const messages:Record<string,string> = {
 // Declared strata (experiment design 1.1.0): what to check or recalculate next.
 cohort_stratum_required:"層別の実験では層の選択が必要です。「統計」で比較する層を選んでください。",
 cohort_stratum_without_design:"保存した実験デザインに層がありません。「実験」で層の設定を確認してください。",
 cohort_experiment_changed:"別の画面で、群か実験回が変わりました。画面を更新してから、もう一度保存してください。",
 cohort_stratum_design_changed:"層または視野の割り当てが変更されました。画面を更新し、層を選び直して計算してください。",
 cohort_stratum_mixed:"選んだ層とは別の層の視野が含まれています。「実験」で各視野の層を確認してください。",
 cohort_stratum_incomplete:"選んだ層の視野がそろっていません。未測定の視野を測定するか、理由を付けて除外してから計算してください。",
 cohort_stratum_metadata_mismatch:"視野の群・実験回・試料・撮影日が「実験」の設定と一致しません。「実験」の設定で計算し直してください。",
 cohort_stratum_empty:"選んだ層に視野がありません。「実験」で視野の層を選んでください。",
 cohort_stratum_unassigned:"層が未割り当ての視野があります。「実験」で層を割り当てるか、理由を付けて除外してください。",
 stratum_unknown:"選んだ層が保存した実験デザインにありません。画面を更新して層を選び直してください。",
 comparison_stratum_required:"この解析版は層を指定せずに作成されています。比較する層を選んで計算し直してください。",
 comparison_stratum_design_changed:"実験デザインが変更されたため、この解析版では計算できません。層を選び直して計算してください。",
 comparison_stratum_unassigned:"層が未割り当ての視野があります。「実験」で各視野の層を選んでください。",
 comparison_stratum_mixed:"複数の層の視野が混在しています。比較する層を 1 つ選んで計算し直してください。",
 comparison_stratum_metadata_mismatch:"視野の群・実験回などが「実験」の設定と一致しません。「実験」で修正してから計算し直してください。",
 comparison_stratum_legacy_unsupported:"層別の実験では旧版の比較は使えません。「統計」の比較で計算してください。",
 experiment_design_unknown_stratum:"存在しない層が割り当てられています。「実験」で視野の層を選び直してください。",
 experiment_design_invalid_label:"名前に使えない文字（改行・記号など）または前後の空白があります。名前を修正してください。",
 experiment_design_stratum_levels:"層には、それぞれの因子から水準を 1 つずつ選んでください。",
 experiment_design_duplicate:"群・実験回・因子・水準・層の名前、または層の水準の組み合わせが重複しています。名前か組み合わせを変更してください。",
 experiment_design_unknown_group:"存在しない群が割り当てられています。「実験」で視野の群を選び直してください。",
 experiment_design_unknown_run:"存在しない実験回が割り当てられています。「実験」で視野の実験回を選び直してください。",
 experiment_design_factor_limit:"因子は 3 つまでです。層を増やすには、既存の因子に水準を追加してください。",
 experiment_design_already_stratified:"層はすでにあります。「実験」の層の欄で編集してください。",
 experiment_design_run_in_use:"視野が割り当てられた実験回は削除できません。先に視野の割り当てを外してください。",
 ...(CLOUD_MODE ? {} : showcaseNotices),
 partition_memberships_overlap:"対象と参照が重なっています。画像で領域を確認してください。",
 partition_membership_outside_nuclei:"選んだ領域に親核の外側が含まれています。同じ核の中の領域を選んでください。",
 partition_native_channel_required:"表示用のRGB画像では分配を測定できません。撮影時の原チャンネルを登録してください。",
 partition_background_provenance_mismatch:"保存した背景ROIと測定記録が一致しません。背景の領域を確認して再測定してください。",
 partition_compartment_nuclear_binding_mismatch:"対象と参照が現在の核領域に対応していません。現在の核領域から作成した版を選んでください。",
 partition_current_image_mismatch:"画像や染色情報が更新されています。現在の条件で測定した領域を選んでください。",
 partition_source_field_not_measured:"選んだ領域には、この視野の測定結果がありません。保存した版を確認してください。",
 partition_nuclear_source_required:"区画への分配には、StarDist で検出・採用した核が必要です。手描き・取り込みの核には未対応です。",
 partition_membership_source_invalid:"対象と参照には、手描き・取り込みの領域か、採用した核から作った核小体・核質を選んでください。",
 partition_channel_unknown:"選んだ測定チャンネルが、この核の測定記録にありません。チャンネルを確認してください。",
 partition_region_analysis_required:"選んだ版は領域の解析ではありません。領域として保存した版を選んでください。",
 field_positivity_exploratory_threshold_descriptive_only:"しきい値が陰性対照によるものではない（手動・Otsu）ため、陽性率と陽性の核数は検定できません。記述統計で計算するか、陰性対照の視野からしきい値を決めてください。",
 channel_gate_source_mixed_binding:"核の領域と核内の区画の解析版が混在しています。同じ種類の解析版だけを選んで分類してください。",
 channel_gate_record_required:"核の分類記録がありません。現在の実験情報で核を分類してから計算してください。",
 channel_gate_record_mismatch:"分類後に測定値・実験情報・除外が変わりました。現在の実験情報で再分類してください。",
 channel_gate_nuclear_source_unbound:"分類する核の出典を確認できません。核を採用し直してください。",
 channel_gate_nuclear_source_invalid:"この測定領域では核の分類を使えません。採用した核または核質を選んでください。",
 channel_gate_nuclear_identity_mismatch:"分類する核と測定値の対応が変わりました。採用した核で再分類してください。",
 channel_gate_requires_nuclear_revision:"この解析版では核を分類できません。採用した核または核質の解析版を選んでください。",
 channel_gate_channel_unknown:"選んだチャンネルが保存した測定値にありません。チャンネルと解析版を確認してください。",
 channel_gate_channel_identity_mismatch:"視野ごとにチャンネルの染色情報が異なります。対応を確認して再分類してください。",
 channel_gate_control_field_excluded:"陰性対照の視野が失敗・除外されています。対照の採否を確認してください。",
 channel_gate_unknown_control_field:"陰性対照の視野が現在の集計対象にありません。対照を選び直してください。",
 channel_gate_intensity_not_measured:"指定した原値または背景補正値を測定していません。同じ値を測定してから再分類してください。",
 channel_gate_acquisition_date_required:"この判定方法には撮影日の記録が必要です。",
 channel_gate_too_few_nuclei:"この撮影日の判定可能な核が少なく、しきい値を決められません。",
 channel_gate_uniform_distribution:"核の平均輝度が一様なため、Otsuのしきい値を決められません。",
 channel_threshold_missing:"しきい値を確認できません。撮影日と陰性対照を確認してください。",
 channel_gate_unit_without_selected_nuclei:"選別後に測定できる核がない実験回があります。分類と採否を確認してください。",
 channel_gate_condition_only_control_fields:"比較対象の群が陰性対照の視野だけです。対照はしきい値の設定だけに使われます。",
 channel_gate_source_invalid:"保存した分類の出典を確認できません。解析版を確認してください。",
 common_statistics_matched_channel_selection_required:"相関の両軸には、同じチャンネルの分類記録を使ってください。",
 too_few_control_nuclei:"この撮影日の陰性対照が20核未満のため、しきい値を決められません。",
 proposal_model_not_selected:"AI提案には未選択のモデルが含まれています。検出条件から使用するモデルを選択してください。",
 proposal_model_selection_changed:"AI提案が選択済みのモデルを変更するため、適用しませんでした。モデルは検出条件で変更してください。",
 proposal_association_same_region_required:"異なる測定領域（例：核と核小体）の相関には未対応です。相関の横軸と縦軸には同じ測定領域を指定してください。",
  signal_threshold_indeterminate: "画像内の輝度が一定のため、陽性領域を検出できません。別のチャンネルを指定してください。",
 proposal_service_disabled:LOCAL_MODE?"AI（解析提案・考察）にはクラウド機能が必要です。右上の「ログイン」から有効にしてください。":"AI（解析提案・考察）は現在無効です。管理者がサービスの有効化と接続先を確認してください。",
 proposal_service_unauthorized:LOCAL_MODE?"AI（解析提案・考察）の利用を確認できませんでした。右上のアカウントでログインの状態を確認してください。":"AI のサービスが接続を認めませんでした。管理者が端末の利用登録と認証を確認してください。",
 proposal_access_revoked:"AI（解析提案・考察）の利用が停止されています。オーナーにお問い合わせください。このPCでの解析は続けて使えます。",
 proposal_quota_exhausted:"今月の AI（解析提案・考察）の利用上限に達しました。上限は毎月リセットされます。このPCでの解析は続けて使えます。",
 proposal_service_unavailable:"AI のサービスに接続できません。接続状態を確認してください。",
 proposal_service_version_mismatch:"AI のサービスが、このアプリの版に未対応です。管理者がサービスの更新を確認してください。",
 proposal_service_request_incompatible:"AI のサービスが、このアプリの依頼形式に対応していません。管理者がサービスの更新を確認してください。",
 proposal_rejected:"AI の解析案が、このアプリで扱える形式ではありませんでした。再送の前に設定を確認してください。",
 discussion_rejected:"AI の考察を読み取れませんでした。再生成の確認へ進んでください。",
 artifact_not_found:"保存した結果のファイルが見つかりません。解析結果を確認してください。",
 proposal_response_invalid:"AI のサービスからの応答を読み取れませんでした。接続状態を確認してください。",
 proposal_service_misconfigured:"AI のサービス設定に問題があります。管理者が接続先と認証の設定を確認してください。",
 proposal_selected_field_excluded:"選択した視野は対象から除外されています。対象の視野を選んでください。",
 proposal_mixed_input_modes:"異なる入力形式の画像が混在しています。同じ入力形式の画像を対象にしてください。",
 proposal_channel_identity_conflict:"視野によって同じチャンネルの染色名が異なります。染色の設定を確認してください。",
 proposal_channel_coverage_incomplete:"視野のチャンネル構成が揃っていません。対象の視野と染色の設定を確認してください。",
 proposal_requires_images:"この提案には画像が必要です。画像を追加してから送信してください。",
 proposal_transmission_not_confirmed:"AI に送る内容を確認してから生成してください。",
 proposal_context_unsupported:"現在の画像や設定を提案に引き継げませんでした。対象の視野と設定を確認してください。",
 proposal_request_superseded:"別の依頼に切り替わりました。現在の依頼の結果を確認してください。",
 discussion_result_unsupported:"この結果では考察を生成できません。保存した2群比較を選んでください。",
 proposal_model_refused:"AI が回答を控えました。指示の内容を確認してください。",
 proposal_model_output_invalid:"AI の出力を読み取れませんでした。再送すると再度課金される場合があります。",
 proposal_model_output_incomplete:"AI の出力が途中で終わりました。再送すると再度課金される場合があります。",
 proposal_model_usage_exceeded:"AI の出力が上限を超えました。指示を短くして再送してください。",
 proposal_request_in_progress:"同じ依頼を処理中です。完了までお待ちください。",
 proposal_request_already_sent:"同じ依頼を送信済みです。少し待ってから再送してください。",
 proposal_context_changed:"依頼の途中で画像や設定が変わりました。もう一度送信してください。",
 proposal_explicit_retry_required:"前回の依頼が未完了です。再送には課金される場合があります。",
 proposal_model_unavailable:"AI の応答を取得できませんでした。サービスの通信状態を確認してください。",
 proposal_budget_reconciliation_required:"AI（解析提案・考察）は点検のため止まっています。このPCでの解析は続けて使えます。",
 proposal_provider_model_not_found:"設定した AI のモデルを利用できません。モデル名とプロジェクトの利用権限を確認してください。",
 proposal_provider_invalid_api_key:"AI のモデル提供元の API キーを認証できません。管理者がキーの設定を確認してください。",
 proposal_provider_authentication_error:"AI のモデル提供元の認証に失敗しました。管理者がキーとプロジェクトを確認してください。",
 proposal_provider_insufficient_quota:"AI のモデル提供元が利用枠不足を返しました。管理者が課金・残高・プロジェクト上限を確認してください。",
 proposal_provider_rate_limit_exceeded:"AI のモデル提供元の呼び出し上限に達しました。時間を置いてから再送してください。",
 proposal_provider_permission_denied:"AI のモデル提供元がアクセスを拒否しました。管理者がプロジェクトとモデルの権限を確認してください。",
 proposal_provider_invalid_request_error:"AI のモデル提供元がリクエスト形式を受け付けませんでした。管理者がAPI設定を確認してください。",
 proposal_provider_invalid_value:"AI のモデル提供元が設定値を受け付けませんでした。管理者がAPI設定を確認してください。",
 proposal_provider_invalid_json_schema:"AI のモデル提供元が解析案の出力形式を受け付けませんでした。管理者が形式の定義を確認してください。",
 proposal_provider_unsupported_parameter:"AI のモデル提供元が未対応の設定項目を返しました。管理者がAPI設定を確認してください。",
 proposal_provider_unsupported_value:"AI のモデル提供元が未対応の設定値を返しました。管理者がAPI設定を確認してください。",
 proposal_provider_missing_required_parameter:"AI のモデル提供元への必須設定が不足しています。管理者がAPI設定を確認してください。",
 proposal_provider_context_length_exceeded:"AI への入力がモデルの上限を超えています。管理者が送信内容の制限を確認してください。",
 proposal_provider_server_error:"AI のモデル提供元で処理に失敗しました。時間を置いてから再送してください。",
 proposal_provider_overloaded_error:"AI のモデル提供元が混雑しています。時間を置いてから再送してください。",
 common_statistics_finite_units_required:"実験回の値に有限でない数値が含まれています。測定値と採否を確認してください。",
 common_statistics_insufficient_units:"この検定に必要な実験回の数がありません。対象数と実験デザインを確認してください。",
 common_statistics_constant_units:"値にばらつきがないため、この検定・相関を算出できません。測定値を確認してください。",
 common_statistics_not_estimable:"指定した条件では統計量を推定できません。測定値と実験回を確認してください。",
 common_statistics_insufficient_nonzero_pairs:"すべてのペアで対応差がゼロのため、Wilcoxon検定を実行できません。",
 common_statistics_unmatched_units:"両軸の実験回または採否が一致しません。欠測と除外を確認してください。",
 common_statistics_test_design_mismatch:"検定方式と独立・対応の指定が一致しません。実験デザインを確認してください。",
 common_statistics_three_groups_required:"全体検定には3条件以上が必要です。",
 common_statistics_omnibus_required:"3条件以上の独立群比較では、全体検定の方式を指定してください。",
 common_statistics_omnibus_design_mismatch:"全体検定は3条件以上の独立群比較にのみ使用します。",
 common_statistics_omnibus_contrast_mismatch:"全体検定と群間比較の方式が一致しません。検定方式を確認してください。",
 common_statistics_independent_association_required:"相関には実験回を指定し、両軸の採否を確認してください。",
 common_statistics_distinct_metrics_required:"相関の横軸と縦軸には異なる測定値を指定してください。",
 common_statistics_matched_region_set_required:"相関の横軸と縦軸には同じ領域からの測定値が必要です。",
 common_statistics_pooling_confirmation_required:"全条件の統合には確認が必要です。統合する根拠と、群・撮影バッチの影響を確認してください。",
 common_statistics_unknown_method:"指定された統計手法には対応していません。解析設定を確認してください。",
 common_statistics_result_required:"保存された統計結果を確認できません。解析版と履歴を確認してください。",

 statistical_methods_template_invalid:"保存されたMethodsの版を確認できません。解析版と出力条件を確認してください。",
 statistical_methods_source_invalid:"Methodsに必要な保存情報が一致しません。元の測定値と解析版を確認してください。",
 planning_legacy_requires_review:"以前の計画形式のため、読み込めません。解析設定で作成し直してください。",
 planning_snapshot_mismatch:"計画の保存内容が一致しません。計画を読み込み直して確認してください。",
 planning_candidate_unavailable:"この条件に対応する解析候補がありません。計画を見直してください。",
 planning_resolution_required:"実画像のチャンネルと測定指標を選び、計画との対応を確認してください。",
 planning_resolution_without_plan:"この作業には採用した計画がありません。作業と解析条件を確認してください。",
 planning_adoption_mismatch:"選択した計画と作業の記録が一致しません。作業を開き直してください。",
 planning_workflow_mismatch:"計画と解析の種類が一致しません。対応する作業で解析してください。",
 planning_metric_unavailable:"この解析で測定できる指標を選択してください。",
 planning_channel_unavailable:"選んだ測定指標に対応する実画像のチャンネルを確認してください。",
 planning_calibration_required:"µm²での測定には全画像の画素サイズが必要です。各画像の画素サイズを確認してください。",
 planning_changes_review_required:"計画から変更した条件を確認してから解析してください。",
 planning_measurement_mismatch:"計画の面積・輝度の測定範囲と今回の設定が一致しません。測定する量を確認してください。",
 planning_revision_record_mismatch:"解析版の計画記録が一致しません。採用中の条件を確認してください。",
 descriptive_failure_exclusion_mismatch:"失敗した視野の除外記録が解析条件と一致しません。除外理由を確認した解析版で再測定してください。",
 descriptive_mask_history_mismatch:"輪郭の修正の記録が測定した輪郭と一致しません。採用中の版で測定し直してください。",
 cohort_compartments_unresolved:"核小体を確定できない核を含む視野があるため、核小体に関わる統計（核小体・核質の領域、核小体数、面積割合）は計算できません。",
 unresolved_nuclear_compartments:"核小体を確定できない核を含む視野があります。一覧を確認し、欠測として残して計算してください。",
 compartment_state_not_missing:"処理に失敗した核、または核小体候補が未確認の核があるため、欠測として扱えません。「画像」で再検出または修正してから計算してください。",
 compartment_ledger_invalid:"核小体の判定の記録が不完全なため計算できません。核小体を検出し直してください。",
 compartment_missing_confirmation_mismatch:"確認した欠測の一覧が、現在の測定結果と一致しません。一覧を開き直して確認してください。",
 compartment_missing_confirmation_required:"核小体を確定できない核の一覧の確認が必要です。",
 compartment_missing_ledger_changed:"確認したときから核小体の判定が変わりました。一覧を確認し直してください。",
 compartment_missing_association_unsupported:"核小体を確定できない核を欠測とした結果では、相関は計算できません。群間比較または分布を選んでください。",
 compartment_missing_policy_unknown:"この欠測の扱いの版には対応していません。",
 compartment_missing_policy_not_applicable:"この測定結果には、核小体を確定できない核の扱いは当てはまりません。",
 region_export_statistics_source_mismatch:"統計結果と出力する解析版の条件が一致しません。採用中の版で比較や図を作成し直してください。",
 region_comparison_review_required:"領域・背景・失敗や除外を確認した解析版で比較してください。",
 region_comparison_source_mismatch:"測定値と解析版の出典が一致しません。採用中の版を再確認してください。",
 region_comparison_metadata_required:"条件・試料・実験回と、必要な対応ペアを記録してください。",
 region_comparison_sample_identity_mismatch:"同じ条件・試料に異なる実験回が記録されています。試料の対応を確認してください。",
 region_comparison_condition_scope_mismatch:"対象条件と指定した比較の組み合わせが一致しません。",
 region_comparison_unit_without_values:"核などの測定値が 1 つもない実験回があるので、比較できません。その回の画像を理由を付けて除外してください。対応のある比較では、同じ回のほかの群の画像も除外します。",
 region_comparison_acquisition_review_required:"撮影条件と測定値を比較できる根拠を確認してください。",
 region_comparison_acquisition_batch_required:"輝度比較には実際の撮影日またはバッチの記録が必要です。",
 region_comparison_condition_batch_confounded:"比較する条件で撮影バッチが完全に分かれています。条件の差と撮影の差を区別できません。",
 region_comparison_paired_acquisition_mismatch:"対応する試料の撮影バッチが一致しません。対応関係と撮影記録を確認してください。",
 region_comparison_incompatible_sampling:"画素サイズや空間サンプリングが比較条件と一致しません。面積の単位と撮影情報を確認してください。",
 region_comparison_incompatible_intensity_scale:"画像間で輝度の保存形式が異なります。異なる尺度の値をそのまま比較できません。",
 region_comparison_saturated_signal:"採用領域に上限値または飽和した画素があります。輝度比較の対象と取得条件を確認してください。",
 region_comparison_invalid_family:"比較の組の指定に誤りがあります（重複、同一条件どうし、対照群を含まない組など）。対照群と比較対象を確認してください。",
 region_comparison_invalid_text:"条件名や実験回の説明を、空欄や改行を含めず入力してください。",
 region_comparison_pairing_basis_required:"対応ありの場合は、試料が対応する根拠を記録してください。",
 unique_complete_pairs_required:"各ペアに各条件の実験回を1つずつ対応させてください。",
 inconsistent_pair_identity_for_shared_unit:"同じ実験回が異なるペアに割り当てられています。",
 incomplete_pairs:"対応ペアが不完全です。欠測や除外を含め、各条件の対応を確認してください。",
 two_pairs_required:"対応ありの比較には、有効な対応ペアが2組以上必要です。",
 shared_units_require_paired_analysis:"条件間で同じ実験回が使われています。独立性と対応関係を確認してください。",
 two_independent_units_per_group_required:"各条件に独立した実験回が2つ以上必要です。領域数や視野数では代用できません。",
 comparison_not_estimable:"分散や有効な反復が不足し、この比較を推定できません。",
 group_order_must_match_groups:"図に表示する条件と比較対象が一致しません。",
 paired_plot_requires_paired_inference:"対応線のある図には、対応ありの実験デザインを指定してください。",
 explicit_confirmation_required:"必要な条件を実験記録で確認し、確認欄にチェックしてください。",
 region_comparison_result_required:"比較結果を確認できません。処理履歴から再実行してください。",
 nuclear_stain_confirmation_required:"検出に使うチャンネルが核染色画像であることを確認してください。",
 nuclear_normalization_interval_invalid:"正規化の下限percentileを上限より小さくしてください。",
 region_metadata_invalid:"実験情報の文字数・数値と空欄の扱いを確認してください。",
 unknown_region_metadata_field:"実験情報を変更する視野が、現在の解析版に含まれていません。",
 region_parent_definition_changed:"採用中の領域定義が変わりました。最新の版で条件を確認してください。",
 region_parent_fields_must_be_retained:"修正済みの全視野を対象に含めてください。",
 workflow_kind_mismatch:"この作業とは異なる解析形式です。新しい作業へ登録してください。",
 // What stops the sending of files; why a file gave no image comes from the service, in words (import_words.py).
 disk_full:"ディスクの空きが足りません。使わないファイルを削除して、もう一度実行してください。",
 import_failed:"ファイルの取り込みが途中で止まりました。",
 internal_error:"サービスの中でエラーが起きました。もう一度お試しください。",
 // Another tab changed what this one still shows.
 field_not_found:"この画像は、別の画面で変わりました。ページを開き直してください。",
 import_not_found:"この取り込みは、別の画面で消されました。ページを開き直してください。",
 import_arrangement_changed:"ほかの画面で、同じ取り込みが変えられています。少し待って、もう一度選んでください。",
 import_file_has_fields:"このファイルから画像ができたため、取り込みから外せません。",
 import_aside_not_found:"選んだ画像が、いまの読み取りの結果にありません。一覧から選び直してください。",
 batch_must_include_reused_fields:"修正済みの視野を含めて全視野解析を実行してください。",
 stale_region_mask:"領域の版が更新されています。最新の領域を確認してから修正してください。",
 batch_reuse_requires_unchanged_recipe:"代表視野の条件が変更されています。変更を反映した解析版を確認してから一括解析してください。",
 region_workspace_channel_identity_mismatch:"この作業の標識名・染色・チャンネルIDと一致しません。異なるチャンネル構成は新しい作業で登録してください。",
 region_labels_required:"ラベル画像を使う解析には、同じ寸法の整数ラベルTIFFが必要です。",
 manual_region_source_requires_no_imported_labels:"ラベル画像が登録されています。領域の入力方法をラベル画像に変更してください。",
 confirm_background_for_every_channel:"各視野の各チャンネルで背景ROIを描いて確認してください。",
 queue_full:"処理が混み合っています。しばらく待って、もう一度お試しください。",
 // Why a drawn, split, merged or deleted region was refused (packages/analysis masks.py): what to do instead.
 nucleolus_outside_parent:"核の外や、2 つの核にまたがる核小体は保存できません。1 つの核の中に描いてください。",
 nucleoli_span_parents:"別々の核にある核小体は結合できません。同じ核の中の核小体を選んでください。",
 nucleoplasm_is_derived:"核質は核と核小体から計算するため、直接は編集できません。核か核小体を直してください。",
 overlap_requires_explicit_merge:"ほかの領域と重なっています。重ならないように描くか、「領域を結合」を使ってください。",
 split_requires_partial_region:"この囲み方では領域を分けられません。選んだ領域の一部だけを囲んでください。",
 polygon_outside_image:"輪郭が画像の外に出ています。画像の中に描いてください。",
 degenerate_polygon:"囲んだ範囲に面積がありません。線が交わらないように、もう少し広く囲んでください。",
 empty_polygon:"囲んだ範囲が小さすぎます。もう少し広く囲んでください。",
 invalid_polygon:"輪郭の点が足りないか、正しくありません。描き直してください。",
 unknown_label:"選んだ領域が見つかりません。画面を再読み込みして、選び直してください。",
 select_labels:"領域が選ばれていません。領域を選んでください。",
 merge_requires_multiple_labels:"結合するには、領域を 2 つ以上選んでください。",
 replace_requires_one_label:"描き直す領域を 1 つだけ選んでください。",
 split_requires_one_label:"分ける領域を 1 つだけ選んでください。",
 label_id_exhausted:"領域の番号が上限に達したため、これ以上は追加できません。",
 region_exclusion_requires_ids_and_reason:"除外する領域と理由を指定してください。",
 region_unknown_excluded_object:"測定から除外した領域がなくなる編集は保存できません。先に、その領域の除外を元に戻してください。",
 region_stale_mask_revision:"領域の版が更新されています。最新の領域を確認してから修正してください。",
 region_background_overlaps_measured_regions:"背景ROIが測定領域と重なっています。信号を含まない場所に背景を描き直してください。",
 region_area_only_backgrounds_forbidden:"面積のみの測定には背景ROIを含められません。測定する量を選び直してください。",
 region_measurement_protocol_mismatch:"測定内容と保存済み結果の版が一致しません。解析版を選び直してください。",
 region_metric_not_measured:"この解析版では、その輝度指標を測定していません。面積を選ぶか、背景を確認して輝度を再測定してください。",
 region_definition_requires_new_analysis:"領域の定義を変更する場合は、新しい解析を開始してください。",
 field_selection_requires_new_analysis:"視野の追加には全視野解析を使用してください。",
 region_analysis_required:"この操作には領域・輝度解析の解析版が必要です。",
 descriptive_source_mismatch:"選択した測定値が解析版の種類と一致しません。採用中の版で測定値を選び直してください。",
 descriptive_unresolved_field_failures:"失敗した視野を再処理するか、理由付きで除外してから図を作成してください。",
 cohort_recipe_mismatch:"輪郭を検出した設定が、視野によって違います。全視野を測定し直すと比べられます。",
 cohort_channel_identity_mismatch:"輪郭を決める染色（核小体の染色など）が、視野によって違います。染色対応で確かめてください。",
 descriptive_channel_identity_mismatch:"視野間でチャンネルの意味が一致しません。登録時の標識名と染色を確認してください。",
 descriptive_calibration_mismatch:"画像の校正情報と測定結果が一致しません。原画像から再測定してください。",
 field_summary_nuclear_source_required:"核数には核の領域が必要です。領域を「核」にして計算してください。",
 field_summary_positivity_not_connected:"陽性率と陽性の核数の計算には未対応です。",
 compartment_summary_calibration_required:"µm² の値には画素の大きさの登録が必要です。px² の指標を選んでください。",
 nuclear_features_nuclei_only:"核の形は、核の検出（StarDist）で決めた核だけで測ります。",
 nuclear_features_unavailable:"核の形を計算するための核の輪郭が見つかりません。核を測定し直してください。",
 nuclear_features_mismatch:"保存した核の輪郭が測定の記録と一致しません。核を測定し直してください。",
 nuclear_features_unsupported_request:"核の形は、この比較の形式では選べません。統計の画面から計算してください。",
 primary_outcome_region_mismatch:"主要指標の領域が、指標の領域と一致しません。",
 primary_outcome_channel_mismatch:"主要指標の染色の指定が、指標と一致しません。",
 compartment_summary_shape_unavailable:"核小体の形を計算するための核・核小体の輪郭が見つかりません。核小体を測定し直してください。",
 compartment_summary_shape_mismatch:"核小体の輪郭が保存済みの集計と一致しません。核小体と核質を測定し直してください。",
 comparison_estimates_single_contrast_required:"対照と処理の差は、2 群の比較が 1 組のときだけ計算します。比較する組を 1 つにしてください。",
 descriptive_field_coverage_mismatch:"採用した視野と測定結果が一致しません。解析版を再確認してください。",
 no_valid_selected_measurements:"選択した指標に有効な測定値がありません。領域・対象選別・欠測理由を確認してください。",
 positive_nuclei_not_divided:"陽性と陰性に分かれない。スライダーで境目を決める。",
 figure_log_requires_positive_values:"対数軸には0以下の値を表示できません。線形軸を使用してください。",
 figure_x_range_invalid:"横軸の範囲を確認してください。",
 figure_numeric_x_requires_scatter:"横軸の数値設定は散布図でのみ使用できます。",
 figure_labels_overlap:"条件名や目盛りが重なっています。図の幅を広げるか、ラベルを短くしてください。",
 figure_text_outside_canvas:"図中の文字が枠からはみ出します。図の高さ・幅またはラベルを調整してください。",
 region_sensitivity_requires_native_ncl:"核小体領域の感度解析には通常NCLレシピの解析版を選択してください。",
 region_sensitivity_fields_differ:"比較する解析版の対象視野が異なります。同じ視野を使った解析版を選択してください。",
 region_sensitivity_inputs_or_metadata_differ:"比較する解析版の原画像または実験情報が異なります。",
 region_sensitivity_backgrounds_differ:"比較する解析版の背景ROIが異なります。核小体領域だけを変更した版を選択してください。",
 region_sensitivity_exclusions_differ:"比較する解析版の除外指定が異なります。核小体領域だけを変更した版を選択してください。",
 region_sensitivity_nonregion_parameters_differ:"核小体以外の解析条件が異なります。同じGFP選別・核検出条件の版を選択してください。",
 region_sensitivity_nuclear_or_manual_masks_differ:"比較する解析版の核または手動ROIが異なります。核小体領域だけを変更した版を選択してください。",
 region_sensitivity_review_required:"比較する両方の解析版で品質確認を完了してください。",
 region_sensitivity_complete_reviewed_masks_required:"未解決の失敗や再確認待ちの領域がある解析版は比較できません。",
 region_sensitivity_measurement_protocol_differs:"測定方式の版が異なります。同じ測定方式で再測定してください。",

 analysis_run_nuclear_parent_required:"採用した核マスクを確認してください。",
 analysis_run_nucleolar_marker_required:"NCL画像または核小体マーカーのチャンネルを指定してください。",
 analysis_run_nucleolar_marker_unknown:"選択したマーカー画像と染色対応を確認してください。核染色とは別のチャンネルが必要です。",
 analysis_run_nucleolar_parent_required:"採用した核小体マスクを確認してください。",
 analysis_run_nuclear_stain_unconfirmed:"核の色を決める前の検出結果のため、この輪郭は使えません。「核の色」を選ぶと、検出し直します。",
 analysis_run_nuclear_proposal_invalid:"核の色が決まっていません。「核の色」を選んでください。",
 job_memory_limit:"この画像の解析に、メモリーが足りませんでした。ほかのアプリを閉じて、もう一度実行してください。",
 job_time_limit:"解析が時間内に終わりませんでした。もう一度実行しても終わらない時は、画像の必要な部分を切り出して使ってください。",
 region_rows_exceed_memory:"領域と色が多く、この視野の表がメモリーに入らないため、測っていません。輪郭は残っています。この視野を外すと、残りの視野で進めます。測るには、画像を分けて入れ直してください。",
 analysis_run_image_gone:"この画像は、解析の途中で外れました。ほかの画像は、もう一度検出すると続けられます。",
 analysis_run_settings_invalid:"検出条件の値と範囲を確認してください。",
 analysis_run_cell_channel_required:"細胞を検出する画像を選択してください。",
 analysis_run_cell_channel_unknown:"細胞検出に選択した画像と染色対応を確認してください。",
 cellpose_runtime_missing:LOCAL_MODE?"Cellpose による核小体・細胞の検出にはクラウド GPU が必要です。右上の「ログイン」からクラウド機能を有効にしてください。":"Cellposeの実行環境がありません。管理者からクラウドGPUの接続先と接続キーを受け取り、Cytellect Setupで入力してください。",
 cellpose_model_missing:"選択したCellposeモデルがありません。モデルを導入するか、導入済みの既存モデルに戻してください。",
 cellpose_model_identity_mismatch:"選択モデルと重みの版が一致しないため、解析を停止しました。モデルの導入状態を確認してください。",
 cellpose_model_protocol_mismatch:"このモデルは選択した検出方式に対応していません。",
 cellpose_model_integrity_failed:"Cellposeモデルの整合性を確認できません。セットアップを再実行してください。",
 cellpose_inference_failed:"Cellposeで検出できませんでした。入力画像と検出条件を確認してください。",
 cellpose_inference_timeout:"Cellposeの処理時間が上限に達しました。対象の直径を指定して再実行してください。",
 cellpose_gpu_unavailable:"この実行環境ではGPUを使用できません。CPUを選択してください。",
 cellpose_remote_url_invalid:"クラウドGPUの接続先の設定が正しくありません。管理者に設定の確認を依頼してください。",
 cellpose_remote_rejected:LOCAL_MODE?"クラウドGPUが利用を認めませんでした。右上のアカウントでログインの状態を確認し、管理者の接続キーを使っている場合は管理者に確認を依頼してください。":"クラウドGPUの接続キーが無効です。管理者に接続キーの確認を依頼してください。",
 cellpose_remote_unreachable:LOCAL_MODE?`クラウドGPUに接続できませんでした。もう一度実行してください。${CLOUD_NETWORK_HINT}`:"クラウドGPUに接続できませんでした。ネットワークを確認して、もう一度実行してください。",
 cellpose_remote_unavailable:"クラウドGPUの起動が時間内に完了しませんでした。数分後にもう一度実行してください。",
 cellpose_remote_failed:`クラウドGPUでの処理に失敗しました。もう一度実行し、続く場合は${LOCAL_MODE?"オーナーにお問い合わせください。このPCでの解析は続けて使えます":"管理者に連絡してください"}。`,
 cellpose_remote_output_invalid:`クラウドGPUから正しい結果を受け取れませんでした。もう一度実行し、続く場合は${LOCAL_MODE?"オーナーにお問い合わせください。このPCでの解析は続けて使えます":"管理者に連絡してください"}。`,
 cellpose_remote_version_mismatch:"クラウドGPUの版がこのCytellectと一致しません。管理者にクラウドGPUの更新を依頼してください。",
 cellpose_remote_disabled:"クラウド GPU は現在停止しています。時間をおいてもう一度実行してください。このPCでの解析は続けて使えます。",
 cellpose_remote_quota_exceeded:"今月の GPU の利用上限に達しました。再開日は右上のアカウントに表示されます。このPCでの解析は続けて使えます。",
 cellpose_remote_revoked:"クラウド機能の利用が停止されています。オーナーにお問い合わせください。このPCでの解析は続けて使えます。",
 cellpose_remote_auth_required:"ログインの有効期限が切れました。右上の「ログイン」から、もう一度ログインしてください。",
 cellpose_remote_input_too_large:"画像が大きすぎるため、クラウドGPUへ送れません。",
 nucleolar_processing_failed:"核小体の処理に失敗した核があります。再検出、手動修正、または理由を記録して除外してください。",
 detection_parameters_require_explicit_resegmentation:"核小体の検出条件が変更されたため、核小体候補の再検出が必要です。核の検出条件を変更した場合は、新しい全視野解析が必要です。",
 nucleus_parameters_require_new_analysis:"核の検出条件が変更されています。新しい全視野解析を実行してください。",
 resegment_changed_recipe_requires_all_fields:"検出条件を変更した場合は、解析版の全視野に同じ条件を適用してください。",
 field_analysis_failed:"この視野の解析に失敗しました。処理履歴と入力条件を確認してください。",

 fiji_temporary_path_too_long:"解析用の保存先パスが長すぎるため、短い保存先での再セットアップが必要です。原画像は変更されていません。",
 fiji_temporary_path_invalid:"解析用の一時保存先が正しく設定されていません。セットアップを確認してください。",
 fiji_temporary_cleanup_pending:"以前の一時ファイルが使用中のため、解析を停止しました。しばらく待ってから再実行してください。原画像は変更されていません。",
 japanese_font_not_installed:"図に使用できる通常の太さの日本語フォントが見つかりません。フォント環境を確認してください。",
 sans_serif_font_not_installed:"図に使用できる通常の太さのフォントが見つかりません。フォント環境を確認してください。",
 figure_font_glyphs_unavailable:"選択した書体では図中の一部の文字を表示できません。図の言語・ラベルとフォント環境を確認してください。",
 local_host_required:"この画面はローカルの作業画面ではありません。デスクトップの「Cytellect」から開いてください。",
 // The three connection failures of the local build (#284 W9); the workspace shows them in its connection notice.
 api_unreachable:LOCAL_MODE ? LOCAL_UNREACHABLE_TEXT : "APIに接続できません。解析サーバーの起動と接続先を確認してください。",
 local_origin_required:"作業画面には、デスクトップの「Cytellect」から開いた画面が必要です。",
 fiji_detection_capacity_exceeded:"この画像は現在の自動検出の上限を超えています（1辺2048 px、270万画素）。原画像は変更されていません。",
 recipe_required_channels_missing:"このレシピに必要なチャンネルが不足しています。NCL解析には核染色とNCL、GFP解析には核染色とGFPが必要です。",
 outcome_cannot_be_its_own_gfp_covariate:"GFPを目的変数と説明変数の両方に指定できません。実験回での比較を選択してください。",
 invitation_invalid:"招待コードが無効、期限切れ、または使用済みです。",
 // Local mode: shown only after a new session (one per request) did not resolve the 401.
 session_required:LOCAL_MODE ? "作業画面のセッション：終了。再開には、デスクトップの「Cytellect」から開いた画面が必要です。" :"セッションが失効しました。新しい招待で接続してください。",
 busy_try_again:"混み合っています。少し待ってから、もう一度試してください。",
 too_many_attempts:"試行回数が多すぎます。1分後にもう一度お試しください。",
 confirm_background_for_every_field:"すべての視野で背景ROIを描いて確認してください。",
 unsupported_or_invalid_image:"画像の軸・bit深度・サイズ・チャンネルの対応を確認してください。",
 // Also of tables and analyses; the reasons of images (intake-reasons.ts) have texts of their own for this one.
 workspace_limit:"作業の容量の上限を超えています。",
 request_body_limit:"一度に扱える画像の数を超えています。画像を分けて、もう一度実行してください。",
 invalid_region_field_specification:"チャンネルの対応、標識名、画素サイズの入力を確認してください。",
 channel_assignments_changed:"画像の染色が変わりました。もう一度操作してください。",
 analysis_spec_changed:"解析の条件が変わりました。もう一度操作してください。",
 workspace_selection_changed:"採用した輪郭か除外が、この間に変わりました。再読み込みしてから、もう一度操作してください。",
 workspace_selection_incomplete:"比較には、各視野の測定結果の採用、または理由を付けた対象外の指定が必要です。",
 workspace_selection_required:"視野の採用状態を確認できません。再読み込みしてください。",
 stale_revision:"別の解析版が採用されています。最新の版へ戻って修正してください。",
 review_required:"品質確認を完了してから統計を実行してください。",
 nucleolar_resegmentation_required:"核の修正後、核小体候補を再検出して確認してください。",
 resolve_or_explicitly_exclude_failed_fields:"失敗した視野を解決するか、理由付きで除外してください。",
 origin_or_csrf_invalid:"UIとAPIの接続元設定が一致しません。管理者に確認してください。",
 invalid_analysis_input:"入力内容を処理できません。入力内容と領域の重なりを確認してください。",
 workspace_not_found:"作業の保存期限が切れたか、アクセス権がありません。",
 fiji_not_configured:LOCAL_MODE?"検出に使う Fiji が見つかりません。インストーラーをもう一度開いてください。研究データは保たれます。":"Fiji解析環境が見つかりません。解析環境のセットアップを確認してください。",
};
const providerHttpMessage = (code:string) => /^proposal_provider_http_[45]\d{2}$/.test(code) ? `AI のモデル提供元が HTTP ${code.slice(-3)} を返しました。管理者がサービス設定と接続状態を確認してください。` : undefined;
/** The text of a known code. `date`: when a limit lifts, which only the Web service's texts name. Why an image was not taken
 * by a route for one TIFF, and what to do next, is in a table of its own. */
const knownMessage = (code:string, date?:string) => cloudMessage(code, date) || messages[code] || refusalMessage(code) || providerHttpMessage(code);
export const errorCodeMessage = (code:string):string => knownMessage(code) || code;
/** Japanese date of a reset or request, in the PC's time zone unless one is given (tests). */
export function formatDate(value: string | number | null | undefined, timeZone?: string, withTime = false): string {
 if (value === null || value === undefined || value === "") return "";
 const date = new Date(typeof value === "number" ? value * 1000 : value);
 if (Number.isNaN(date.getTime())) return "";
 return date.toLocaleString("ja-JP", {month: "long", day: "numeric", ...(withTime ? {hour: "2-digit", minute: "2-digit"} : {}), timeZone});
}
/** Why the AI stopped and when it resumes, for the relay's limits (docs/drafts/cost-controls/plan.md, section 6.4). */
export const AI_LIMIT_CODES: ReadonlySet<string> = new Set(["proposal_allowance_exhausted", "proposal_service_budget_exhausted", "proposal_rate_limited",
 "proposal_quota_exhausted", "proposal_budget_reconciliation_required"]);
export function aiLimitMessage(code: string, details: ErrorDetails = {}, timeZone?: string): string | undefined {
 const date = formatDate(details.resets_at, timeZone), own = AI_LIMIT_CODES.has(code) && cloudMessage(code, date);
 if (own) return own;
 const resumes = `${date ? `${date}から` : "来月から"}再び使えます。`;
 const local = "このPCでの解析は続けて使えます。";
 if (code === "proposal_allowance_exhausted") return `${LOCAL_MODE ? "このアカウント" : "この端末"}の今月の AI（解析提案・考察）の利用枠を使い切りました。${resumes}${local}`;
 if (code === "proposal_service_budget_exhausted") return `今月は、サービス全体で AI（解析提案・考察）の利用が上限に達しました。${resumes}${local}`;
 if (code === "proposal_rate_limited") {
   const wait = details.retry_after_seconds;
   return `AI への依頼が短い時間に続いています。${wait === undefined ? "しばらくしてから" : `${Math.max(1, Math.ceil(wait / 60))} 分後に`}もう一度送ってください。`;
 }
 return undefined;
}
export function errorMessage(error:unknown) {
 if (!(error instanceof ApiError)) return errorCodeMessage(UNREACHABLE_CODE);
 return aiLimitMessage(error.code, error.details) || knownMessage(error.code, formatDate(error.details.resets_at)) || `処理できませんでした（${error.code}）。入力条件を確認してください。`;
}
