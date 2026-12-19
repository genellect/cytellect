import {afterEach, describe, expect, it, vi} from "vitest";
import {
  afterAiRequest, aiAllowanceNotice, AccountRequestError, restartGpuAfterSignIn, accountErrorText, accountLabel, accountNotice, formatDate, gpuNotice, gpuQuotaReached, gpuQuotaText, inferencePhase,
  followUpdate, pendingNotice, plausibleCode, plausibleEmail, resendWait, safeNotesUrl, updateBannerLine, updateErrorDetail, updateLaterHides, updateNotice,
  updateRefusal, updateSignature, usageText, UPDATE_LATER_KEY, UPDATE_RECONNECT_LIMIT, type Account,
} from "./cloud-account";

afterEach(() => {vi.unstubAllGlobals(); vi.unstubAllEnvs(); vi.resetModules();});

describe("cloud account display", () => {
  it("labels each account state for the header", () => {
    expect(accountLabel(null)).toEqual({label: "ログイン"});
    expect(accountLabel({state: "allowed", email: "researcher@example.org"})).toEqual({label: "researcher@example.org", detail: "GPU・解析提案・考察：利用可"});
    expect(accountLabel({state: "pending_approval", email: "a@example.org"}).label).toBe("承認待ち");
    expect(accountLabel({state: "pending_approval", approved: true}).label).toBe("承認済み");
    expect(accountLabel({state: "expired"}).label).toBe("ログイン");
    const used = {state: "allowed" as const, email: "a@example.org", resets_at: "2026-11-01T00:00:00Z",
      limits: {gpu_seconds_month: 3600, proposal_usd_month: 5}, usage: {gpu_seconds: 3600, proposal_usd: 1}};
    expect(gpuQuotaReached(used)).toBe(true);
    expect(accountLabel(used, "UTC").detail).toBe("GPU：今月の上限（11月1日に再開）");
    expect(gpuQuotaText(used, "UTC")).toContain("11月1日から再び使えます");
    expect(gpuQuotaReached({...used, usage: {gpu_seconds: 10, proposal_usd: 0}})).toBe(false);
  });
  it("switches the pending banner to continuing the login once approved", () => {
    const waiting = pendingNotice({state: "pending_approval", requested_at: Date.UTC(2026, 9, 29, 3, 5) / 1000}, "Asia/Tokyo")!;
    expect(waiting.text).toContain("承認待ち（10月29日 12:05 に申請）");
    expect(waiting.text).toContain("承認時にメールで通知します");
    expect(waiting.action).toBeUndefined();
    expect(pendingNotice({state: "pending_approval", approved: true})!.action?.label).toBe("ログインを続ける");
    expect(pendingNotice({state: "allowed"})).toBeNull();
    expect(accountNotice({state: "revoked"})!.text).toContain("オーナーにお問い合わせください");
    expect(accountNotice({state: "expired"})!.text).toBe("ログインの有効期限が切れました。もう一度ログインしてください。");
  });
  it("names the GPU phase and the next action for each GPU state", () => {
    expect(gpuNotice({state: "starting"})!.text).toContain("GPU を起動中…");
    expect(inferencePhase({state: "starting"}, true)).toBe("GPU を起動中…");
    expect(inferencePhase({state: "ready"}, true)).toBe("検出中…");
    expect(inferencePhase({state: "starting", busy: true}, true)).toBe("GPU を準備中…");
    expect(gpuNotice({state: "starting", busy: true})!.text).toContain("GPU を準備中…");
    expect(inferencePhase({state: "ready"}, false)).toBeNull();
    expect(gpuNotice({state: "quota_exceeded", resets_at: "2026-11-01T00:00:00Z"}, "UTC")!.text).toContain("11月1日から再び使えます");
    expect(gpuNotice({state: "quota_exceeded", scope: "global"})!.text).toContain("クラウド GPU 全体");
    expect(gpuNotice({state: "offline"})!.action?.label).toBe("再試行");
    // A blocked university network: name the host the network administrator has to allow.
    expect(gpuNotice({state: "offline"})!.text).toContain("api.cytellect.app への接続の許可");
    expect(gpuNotice({state: "timeout"})!.text).toContain("GPU の混雑時は起動に時間がかかります");
    expect(gpuNotice({state: "failed"})!.text).toContain("少し待ってからもう一度試してください");
    expect(gpuNotice({state: "unconfigured"})!.text).toContain("クラウドの GPU で行うため、ログインが必要です");
    expect(gpuNotice({state: "timeout"})!.action?.kind).toBe("retry");
    expect(gpuNotice({state: "auth_required"})!.action?.kind).toBe("login");
    expect(gpuNotice({state: "unconfigured"})!.action?.kind).toBe("login");
    expect(gpuNotice({state: "idle"})).toBeNull();
  });
  it("keeps error codes out of the sentence", () => {
    expect(accountErrorText(new AccountRequestError("account_code_invalid", 400, undefined, 3))).toBe("コードが一致しません。あと 3 回入力できます。");
    expect(accountErrorText(new AccountRequestError("account_rate_limited", 429, 42))).toContain("約 42 秒後");
    expect(accountErrorText(new AccountRequestError("account_rate_limited", 429, 20 * 3600))).toBe("しばらくしてからもう一度試してください（約 20 時間後）。このPCでの解析は続けて使えます。");
    expect(accountErrorText(new AccountRequestError("account_rate_limited", 429, 600))).toContain("約 10 分後");
    expect(accountErrorText(new AccountRequestError("account_mail_failed", 502))).toBe("メールを送れませんでした。時間をおいてもう一度試してください。");
    expect(accountErrorText(new AccountRequestError("unexpected_code", 500))).not.toContain("unexpected_code");
    expect(accountErrorText(new Error("network"))).toContain("Cytellect に接続できません");
    expect(accountErrorText(new Error("network"))).toContain("デスクトップの「Cytellect」をもう一度開いてください");
    expect(accountErrorText(new AccountRequestError("account_cloud_unreachable", 502))).toContain("api.cytellect.app への接続の許可");
  });
  it("checks inputs and counts down the resend button", () => {
    expect(plausibleEmail(" Researcher@Example.org ")).toBe(true);
    expect(plausibleEmail("researcher@example")).toBe(false);
    expect(plausibleCode("123456")).toBe(true);
    expect(plausibleCode("12345a")).toBe(false);
    expect(resendWait(61_000, 1_000)).toBe(60);
    expect(resendWait(1_000, 61_000)).toBe(0);
    expect(usageText({state: "allowed", limits: {gpu_seconds_month: 3600, proposal_usd_month: 5}, usage: {gpu_seconds: 61, proposal_usd: 0.4}}))
      .toBe("GPU 2 / 60 分 · AI（解析提案・考察） 0.40 / 5.00 ドル");
    expect(formatDate("not a date")).toBe("");
  });
});

describe("local account requests", () => {
  it("reads the update route's error field, such as a refusal while analyses run", async () => {
    vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE", "local");
    vi.stubGlobal("window", {location: {hostname: "127.0.0.1"}});
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({detail: "update_jobs_running"}), {status: 409}))
      .mockResolvedValueOnce(new Response(JSON.stringify({error: "update_in_progress"}), {status: 409})));
    const {accountApi} = await import("./cloud-account");
    await expect(accountApi.applyUpdate()).rejects.toMatchObject({code: "update_jobs_running", status: 409});
    await expect(accountApi.applyUpdate()).rejects.toMatchObject({code: "update_in_progress", status: 409});
  });
  it("send the protected header, keep documented error fields and treat a missing update route as none", async () => {
    vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE", "local");
    vi.stubGlobal("window", {location: {hostname: "127.0.0.1"}});
    const fetch = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({detail: "account_code_invalid", attempts_left: 2}), {status: 400}))
      .mockResolvedValueOnce(new Response(JSON.stringify({detail: "Not Found"}), {status: 404}))
      .mockResolvedValueOnce(new Response(JSON.stringify({available: true, latest: "0.1.0-local.22"}), {status: 200}));
    vi.stubGlobal("fetch", fetch);
    const {accountApi} = await import("./cloud-account");
    await expect(accountApi.verify("000000")).rejects.toMatchObject({code: "account_code_invalid", attemptsLeft: 2});
    expect(fetch.mock.calls[0][0]).toBe("/v1/account/verify");
    expect(fetch.mock.calls[0][1].headers.get("X-Cytellect-Request")).toBe("1");
    expect(await accountApi.update()).toBeNull();
    expect(await accountApi.update()).toEqual({available: true, latest: "0.1.0-local.22"});
  });
  it("never calls from an external host or a hosted build", async () => {
    vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE", "local");
    vi.stubGlobal("window", {location: {hostname: "example.com"}});
    const fetch = vi.fn(); vi.stubGlobal("fetch", fetch);
    const {accountApi} = await import("./cloud-account");
    await expect(accountApi.get()).rejects.toMatchObject({code: "local_host_required"});
    expect(fetch).not.toHaveBeenCalled();
  });
});

describe("automatic GPU start after sign-in", () => {
  it("restarts only on an actual sign-in that the GPU was waiting for", () => {
    expect(restartGpuAfterSignIn(false, true, "unconfigured")).toBe(true);
    expect(restartGpuAfterSignIn(false, true, "auth_required")).toBe(true);
    // An explicit GPU key that is rejected while the account stays allowed: no loop.
    expect(restartGpuAfterSignIn(true, true, "auth_required")).toBe(false);
    expect(restartGpuAfterSignIn(null, true, "auth_required")).toBe(false);
    expect(restartGpuAfterSignIn(false, true, "ready")).toBe(false);
    expect(restartGpuAfterSignIn(false, false, "unconfigured")).toBe(false);
  });
});

describe("update banner", () => {
  it("names each update state and keeps the error code for 詳細", () => {
    expect(updateNotice({available: true, latest: "0.1.0-local.22", state: "idle"})).toMatchObject({text: "更新があります（0.1.0-local.22）。研究データと設定は引き継がれます。", action: {label: "更新"}, later: true});
    // From the click on, the same line names the stage and where work goes on after the restart.
    expect(updateNotice({available: true, state: "idle"}, true)).toEqual({text: "更新：受付。更新後の再開先：この画面", tone: "progress"});
    expect(updateNotice({available: true, state: "downloading"})).toEqual({text: "更新：ダウンロード中。更新後の再開先：この画面", tone: "progress"});
    expect(updateNotice({available: true, state: "installing"})!.text).toBe("更新：インストール中。更新後の再開先：この画面");
    expect(updateNotice({available: true, state: "restarting"})!.text).toBe("更新：再起動中。更新後の再開先：この画面");
    for (const state of ["downloading", "installing", "restarting"] as const) expect(updateNotice({available: true, state})!.later).toBeUndefined();
    expect(updateNotice({available: false, latest: "0.1.0-local.22", state: "updated"})!.text).toBe("更新：完了（0.1.0-local.22）");
    const failed = updateNotice({available: true, state: "failed", error: "update_failed"})!;
    expect(failed.text).toBe("更新できませんでした。今の版のまま使えます。あとでもう一度お試しください。");
    // A refused signature, manifest or installer hash may mean a replaced release: no manual download is offered.
    for (const refused of ["update_signature_invalid", "update_signature_wrong_key", "update_manifest_version_mismatch", "update_installer_hash_mismatch"]) {
      const notice = updateNotice({available: true, state: "failed", error: refused})!;
      expect(notice.text).toBe("新しい版のファイルを検証できなかったため、更新を中止しました。今の版のまま使えます。ほかの方法で新しい版を入れず、Cytellect のオーナーにお知らせください。");
      expect(notice.text).not.toContain("インストーラー");
    }
    expect(failed.error).toBe("update_failed");
    expect(failed.text).not.toContain("update_failed");
    expect(updateNotice({available: true, state: "rolled_back"})!.text).toBe("元の版で起動しました。あとでもう一度更新してください。");
    expect(updateNotice({available: false, state: "unsupported"})).toBeNull();
    // No built-in signing key: never updated in the app; the newer installer is named instead.
    const manual = updateNotice({available: false, latest: "0.1.0-local.22", state: "unsupported", error: "update_signing_key_missing"})!;
    expect(manual.text).toBe("新しい版（0.1.0-local.22）があります。cytellect.app から新しい版のインストーラーをダウンロードして開いてください。研究データと設定は引き継がれます。");
    expect(manual.tone).toBe("info");
    expect("action" in manual).toBe(false);
    expect(updateNotice({available: false, latest: "0.1.0-local.22", state: "installed"})!.text)
      .toBe("更新の準備ができました（0.1.0-local.22）。次に Cytellect を起動したときに新しい版になります。");
    // Once the new version runs, an installed state left in the record says nothing.
    expect(updateNotice({available: false, current: "0.1.0-local.22", latest: "0.1.0-local.22", state: "installed"})).toBeNull();
    expect(updateSignature({available: false, current: "a", latest: "b", state: "updated", error: null})).toBe("updated:a:b:");
    expect(updateNotice({available: false, state: "idle"})).toBeNull();
    expect(updateNotice(null)).toBeNull();
  });
  it("keeps where the installer stopped, and its exit code, under 詳細", () => {
    const exit = updateNotice({available: true, state: "failed", error: "update_install_failed", stage: "exit", exit_code: 1})!;
    expect(exit.error).toBe("update_install_failed stage=exit exit_code=1");
    expect(exit.text).toBe("更新できませんでした。今の版のまま使えます。あとでもう一度お試しください。");
    expect(exit.action?.label).toBe("再試行");
    expect(updateNotice({available: true, state: "failed", error: "update_installer_launch_failed", stage: "launch", exit_code: null})!.error)
      .toBe("update_installer_launch_failed stage=launch");
    expect(updateNotice({available: true, state: "failed", error: "update_installer_timeout", stage: "timeout"})!.error)
      .toBe("update_installer_timeout stage=timeout");
    expect(updateErrorDetail({available: true, state: "failed", error: "update_install_failed", exit_code: 0})).toBe("update_install_failed exit_code=0");
    expect(updateErrorDetail({available: true, state: "idle"})).toBeUndefined();
  });
  it("shows nothing in the Microsoft Store package, which the Store updates", () => {
    expect(updateNotice({available: false, current: "1.2.3.0", state: "unsupported", store: true})).toBeNull();
    // Even a status that claims an offer is not offered in the app.
    expect(updateNotice({available: true, latest: "0.1.0-local.22", state: "idle", store: true})).toBeNull();
    expect(updateBannerLine({available: false, state: "unsupported", store: true})).toBeNull();
    // A refused 「更新」 there names the Store.
    expect(updateBannerLine({available: false, state: "unsupported", store: true}, {outcome: "unsupported"}))
      .toEqual({text: "Microsoft Store 版の更新には、Microsoft Store が必要です。", tone: "info", closable: true});
  });
  it("maps each refusal of 「更新」 to what the banner does", () => {
    expect(updateRefusal("update_in_progress")).toBe("follow");
    expect(updateRefusal("update_jobs_running")).toBe("jobs_running");
    expect(updateRefusal("update_not_available")).toBe("not_available");
    expect(updateRefusal("update_unsupported")).toBe("unsupported");
    expect(updateRefusal("session_required")).toBe("failed");
    expect(updateRefusal("")).toBe("failed");
  });
  it("shows one line for each result of 「更新」 that the status does not carry", () => {
    const offer = {available: true, latest: "0.1.0-local.22", state: "idle" as const, launch: "a1"};
    // Nothing newer and an installation that cannot update in the app each say so in one line.
    expect(updateBannerLine({...offer, available: false}, {outcome: "not_available"})).toEqual({text: "新しい版：なし", tone: "info", closable: true});
    expect(updateBannerLine(offer, {outcome: "unsupported"}))
      .toEqual({text: "この版の更新には、cytellect.app の新しい版のインストーラーが必要です。", tone: "info", closable: true});
    // A running analysis is not stopped: the offer and its button stay, with the reason.
    const waiting = updateBannerLine(offer, {outcome: "jobs_running"})!;
    expect(waiting.text).toBe("解析の実行中のため、更新は開始していません。更新があります（0.1.0-local.22）。研究データと設定は引き継がれます。");
    expect(waiting.action?.label).toBe("更新");
    expect(updateBannerLine(offer, {outcome: "timeout"})!.tone).toBe("problem");
    expect(updateBannerLine(offer, {outcome: "session_lost"})!.text).toContain("作業画面を開き直してください");
    // A double click or an update from another tab: the stage of the running update.
    expect(updateBannerLine(offer, {following: true})!.text).toBe("更新：受付。更新後の再開先：この画面");
    expect(updateBannerLine({...offer, state: "installing"}, {following: true})!.text).toBe("更新：インストール中。更新後の再開先：この画面");
  });
  it("hides the offer after 「後で」 until the launcher starts again", () => {
    const offer = {available: true, latest: "0.1.0-local.22", state: "idle" as const, launch: "a1"};
    expect(updateBannerLine(offer, {later: null})!.action?.label).toBe("更新");
    expect(updateBannerLine(offer, {later: "a1"})).toBeNull();
    // A new launch (another identifier) offers it again.
    expect(updateBannerLine({...offer, launch: "b2"}, {later: "a1"})).not.toBeNull();
    // The manual installer notice of a version without a signing key is postponed the same way.
    const manual = {available: false, latest: "0.1.0-local.22", state: "unsupported" as const, error: "update_signing_key_missing", launch: "a1"};
    expect(updateBannerLine(manual, {later: "a1"})).toBeNull();
    // Progress and results are never hidden by 「後で」.
    expect(updateBannerLine({...offer, state: "downloading"}, {later: "a1"})).not.toBeNull();
    expect(updateBannerLine({...offer, state: "failed", error: "update_failed"}, {later: "a1"})).not.toBeNull();
    expect(updateBannerLine(offer, {later: "a1", outcome: "not_available"})).not.toBeNull();
    // An older API without the identifier: 「後で」 lasts for the page only (kept as "").
    expect(updateLaterHides({available: true, state: "idle"}, "")).toBe(true);
    expect(updateLaterHides({available: true, state: "idle"}, null)).toBe(false);
    expect(UPDATE_LATER_KEY).toBe("cytellect.update.later");
  });
  it("links release notes only on this project's GitHub releases", () => {
    expect(safeNotesUrl("https://github.com/genellect/cytellect/releases/tag/v0.1.0-local.22")).toBe("https://github.com/genellect/cytellect/releases/tag/v0.1.0-local.22");
    for (const value of ["https://github.com/genellect/cytellect/releases/download/v0.1.0-local.22/Cytellect-Setup.exe",
      "https://github.com/genellect/cytellect/releases/tag/../download/v1/x.exe",
      "https://github.com/genellect/cytellect/releases/tag/%2e%2e/download/v1/x.exe",
      "https://github.com/genellect/cytellect/releases/tag/", "https://github.com/genellect/cytellect/releases/latest","https://github.com/genellect/cytellect/releases.evil/x", "http://github.com/genellect/cytellect/releases/x",
      "javascript:alert(1)", "https://example.com/https://github.com/genellect/cytellect/releases/", null, undefined])
      expect(safeNotesUrl(value)).toBeNull();
  });
  it("opens the session again after the restart's 401 and keeps following", async () => {
    const tick = {sleep: async () => {}, pollMs: 1000, limitMs: 60_000};
    const revoked = () => new AccountRequestError("session_required", 401);
    // The stopped launcher revoked the session: the new version answers 401 until a new one is opened.
    const replies: Array<() => Promise<{available: boolean; state: "installing" | "updated"}>> = [
      async () => ({available: true, state: "installing"}),
      async () => {throw new AccountRequestError("local_api_unreachable", 0);},
      async () => {throw revoked();},
      async () => ({available: false, state: "updated"}),
    ];
    const reconnect = vi.fn(async () => ({authenticated: true}));
    expect(await followUpdate(vi.fn(() => replies.shift()!()), {...tick, reconnect})).toEqual({available: false, state: "updated"});
    expect(reconnect).toHaveBeenCalledTimes(1);
    // A reconnect that is refused, a 401 that a new session does not clear, or no way to reconnect: reopen.
    expect(await followUpdate(async () => {throw revoked();}, {...tick, reconnect: async () => {throw new AccountRequestError("local_origin_required", 403);}})).toBe("session_lost");
    const again = vi.fn(async () => ({authenticated: true}));
    expect(await followUpdate(async () => {throw revoked();}, {...tick, reconnect: again})).toBe("session_lost");
    expect(again).toHaveBeenCalledTimes(UPDATE_RECONNECT_LIMIT);
    expect(await followUpdate(async () => {throw revoked();}, tick)).toBe("session_lost");
    // A reconnect that finds the API unreachable again is waited out like the restart itself.
    const flaky = [async () => {throw new AccountRequestError("local_api_unreachable", 0);}, async () => ({authenticated: true})];
    const answers: Array<() => Promise<{available: boolean; state: "updated"}>> = [async () => {throw revoked();}, async () => {throw revoked();}, async () => ({available: false, state: "updated"})];
    expect(await followUpdate(() => answers.shift()!(), {...tick, reconnect: () => flaky.shift()!()})).toEqual({available: false, state: "updated"});
  });
  it("sends the reconnect to the workspace's local session route", async () => {
    vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE", "local");
    vi.stubGlobal("window", {location: {hostname: "127.0.0.1"}});
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({authenticated: true}), {status: 200}));
    vi.stubGlobal("fetch", fetch);
    const {accountApi} = await import("./cloud-account");
    await accountApi.reconnect();
    const [url, init] = fetch.mock.calls[0];
    expect(String(url)).toMatch(/\/v1\/local\/session$/);
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("X-Cytellect-Request")).toBe("1");
  });
  it("follows an update through a restart until it settles, within a time limit", async () => {
    let clock = 0;
    const replies: Array<() => Promise<{available: boolean; state: "installing" | "updated"} | null>> = [
      async () => ({available: true, state: "installing"}),
      async () => {throw new Error("restarting");},
      async () => ({available: false, state: "updated"}),
    ];
    const get = vi.fn(() => replies.shift()!());
    const stages: unknown[] = [];
    const result = await followUpdate(get, {sleep: async ms => {clock += ms;}, now: () => clock, pollMs: 1000, limitMs: 60_000, progress: info => stages.push(info)});
    expect(result).toEqual({available: false, state: "updated"});
    expect(get).toHaveBeenCalledTimes(3);
    // A stage on the way is reported; the settled result is returned, not reported.
    expect(stages).toEqual([{available: true, state: "installing"}]);
    clock = 0;
    clock = 0;
    const deferred = await followUpdate(async () => ({available: false, state: "installed"}), {sleep: async ms => {clock += ms;}, now: () => clock, pollMs: 1000, limitMs: 60_000});
    expect(deferred).toEqual({available: false, state: "installed"});
    clock = 0;
    const stuck = await followUpdate(async () => ({available: true, state: "installing"}), {sleep: async ms => {clock += ms;}, now: () => clock, pollMs: 1000, limitMs: 5000});
    expect(stuck).toBe("timeout");
    const controller = new AbortController();
    const poll = vi.fn(async () => ({available: true, state: "installing" as const}));
    const cancelled = followUpdate(poll, {sleep: async () => {controller.abort();}, pollMs: 1000, limitMs: 60_000, signal: controller.signal});
    expect(await cancelled).toBe("cancelled");
    expect(poll).not.toHaveBeenCalled();
  });
});

describe("AI allowance notice (CO-08)", () => {
  const at = (used: number | null, limit: number | null, state: Account["state"] = "allowed") =>
    aiAllowanceNotice({state, limits: {gpu_seconds_month: 3600, proposal_usd_month: limit}, usage: {gpu_seconds: 0, proposal_usd: used}});
  it("shows one line from 8 割 of a positive limit until it is used up", () => {
    expect(at(3.995, 5)).toBeNull();
    expect(at(4, 5)).toBe("今月の AI（解析提案・考察）の利用枠の 8 割を使いました（4.00 / 5.00 ドル）。");
    expect(at(4.1, 5)).toBe("今月の AI（解析提案・考察）の利用枠の 8 割を使いました（4.10 / 5.00 ドル）。");
    expect(at(5, 5)).toBeNull();
    expect(at(6, 5)).toBeNull();
  });
  it("shows nothing without a limit, usage or sign-in", () => {
    expect(at(4.5, null)).toBeNull();
    expect(at(0, 0)).toBeNull();
    expect(at(null, 5)).toBeNull();
    expect(at(4.5, 5, "revoked")).toBeNull();
    expect(aiAllowanceNotice({state: "allowed"})).toBeNull();
    expect(aiAllowanceNotice(null)).toBeNull();
  });
});

describe("account view after an AI request (CO-08)", () => {
  const signedIn = (refresh = vi.fn(async () => {})) => ({account: {state: "allowed"} as Account, refresh});
  it("reads the account again once an answered request settles, returning its result unchanged", async () => {
    const cloud = signedIn();
    let settle!: (value: string) => void;
    const pending = afterAiRequest(new Promise<string>(resolve => {settle = resolve;}), cloud);
    expect(cloud.refresh).not.toHaveBeenCalled();
    settle("answer");
    expect(await pending).toBe("answer");
    expect(cloud.refresh).toHaveBeenCalledTimes(1);
  });
  it("reads it again after a failure or a limit's refusal too, and rethrows that error", async () => {
    const cloud = signedIn(), refused = new Error("proposal_quota_exhausted");
    await expect(afterAiRequest(Promise.reject(refused), cloud)).rejects.toBe(refused);
    expect(cloud.refresh).toHaveBeenCalledTimes(1);
  });
  it("does not wait for the read, and ignores its failure", async () => {
    let finish!: () => void;
    const slow = signedIn(vi.fn(() => new Promise<void>(resolve => {finish = resolve;})));
    expect(await afterAiRequest(Promise.resolve(1), slow)).toBe(1);
    finish();
    const failing = signedIn(vi.fn(async () => {throw new Error("offline");}));
    expect(await afterAiRequest(Promise.resolve(2), failing)).toBe(2);
    await Promise.resolve();
    expect(failing.refresh).toHaveBeenCalledTimes(1);
  });
  it("reads nothing when not signed in, in the public demo, or outside the account provider", async () => {
    const refresh = vi.fn(async () => {});
    await afterAiRequest(Promise.resolve(1), {account: {state: "signed_out"}, refresh});
    await afterAiRequest(Promise.resolve(1), {account: null, refresh});
    await afterAiRequest(Promise.resolve(1), null);
    await afterAiRequest(Promise.resolve(1), undefined);
    expect(refresh).not.toHaveBeenCalled();
  });
});
