/**
 * Owner-only admin page and short message pages. Every value from the server is
 * inserted with textContent (or escaped here), never as HTML.
 */
import { base64url, escapeHtml } from "./http";

const STYLE = `
:root{--bg:#f7f7f5;--panel:#fff;--text:#1d1f21;--muted:#5d6166;--line:#d9dbd6;--accent:#1f5f8b;--accent-text:#fff;--warn:#9a3412;--ok:#166534}
@media (prefers-color-scheme:dark){:root{--bg:#141618;--panel:#1d2023;--text:#eceeef;--muted:#a3a8ad;--line:#33373b;--accent:#6fb1df;--accent-text:#0b1620;--warn:#f0a07a;--ok:#86d19b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.6 system-ui,-apple-system,"Hiragino Sans","Noto Sans JP",sans-serif}
main{max-width:960px;margin:0 auto;padding:32px 16px}h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:28px 0 8px}h3{font-size:15px;margin:24px 0 8px}h4{font-size:15px;margin:0;overflow-wrap:anywhere}
p{margin:8px 0}a{color:var(--accent)}.muted{color:var(--muted)}.panel{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:16px;margin-top:16px}
label{display:block;font-weight:600;margin:8px 0 4px}input,select{font:inherit;color:inherit;background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:7px 10px;min-width:0;max-width:100%}
button{font:inherit;border:1px solid var(--accent);background:var(--accent);color:var(--accent-text);border-radius:6px;padding:7px 14px;cursor:pointer;white-space:nowrap}
button.secondary{background:transparent;color:var(--accent)}button:disabled{opacity:.5;cursor:default}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.status{min-height:1.6em;margin-top:8px;position:sticky;bottom:12px}.status:not(:empty){background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:8px 12px;box-shadow:0 2px 12px rgb(0 0 0/.18)}.status.error{color:var(--warn)}
.item{border-top:1px solid var(--line);margin-top:16px;padding-top:16px}.item>.row{margin-top:8px}.item label{display:flex;gap:6px;align-items:center;margin:0;font-weight:400;white-space:nowrap;min-width:0;max-width:100%}
.item input[type=number]{width:7em}.item td:first-child{overflow-wrap:anywhere}.item tr>:nth-child(2){word-break:keep-all}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{text-align:left;padding:8px 6px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-weight:600;color:var(--muted)}td input{width:7em}.scroll{overflow-x:auto}.state-pending{color:var(--warn);font-weight:600}.state-allowed{color:var(--ok)}
[hidden]{display:none!important}`;

const SCRIPT = `
const $ = (id) => document.getElementById(id);
const say = (text, error) => { const s = $("status"); s.textContent = text; s.className = "status" + (error ? " error" : ""); };
async function api(path, body) {
  const init = body === undefined ? {} : { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) };
  const response = await fetch(path, { credentials: "same-origin", ...init });
  let data = null; try { data = await response.json(); } catch {}
  return { status: response.status, data };
}
const MESSAGES = {
  code_expired: "コードの期限が切れたか、まだ送っていません。もう一度送ってください。",
  too_many_attempts: "誤りが多すぎたため、このコードは無効です。もう一度送ってください。",
  mail_unavailable: "メールの送信が設定されていません。", mail_failed: "メールを送れませんでした。少し待ってからもう一度試してください。",
  email_invalid: "メールアドレスを確認してください。", owner_cannot_be_revoked: "オーナーの許可は取り消せません。",
  limits_invalid: "上限には 0 以上の数を入れてください（空欄は既定値）。", user_not_found: "この利用者は登録されていません。",
  name_invalid: "研究室名は 1〜80 文字で入れてください。", role_invalid: "役割を選んでください。",
  lab_not_found: "この研究室は登録されていません。", member_not_found: "この人は、この研究室のメンバーではありません。",
  lab_closed: "停止中の研究室には追加できません。先に「利用を再開」が必要です。",
  already_in_lab: "この人は、すでに研究室のメンバーです。別の研究室に移すには、先に「外す」が必要です。",
  last_owner: "最後の代表は外せません。先に、別の代表の追加か、研究室の「利用を停止」が必要です。",
  user_revoked: "この人の許可は取り消されています。先に「利用者」の「再び許可」が必要です。",
};
function explain(result) {
  const data = result.data || {};
  if (data.error === "code_invalid") return "コードが違います（残り " + data.attempts_left + " 回）。";
  if (data.error === "rate_limited") return "回数の上限に達しました。" + data.retry_after_seconds + " 秒後にもう一度試してください。";
  return MESSAGES[data.error] || "処理できませんでした（HTTP " + result.status + "）。";
}
const when = (value) => value ? new Date(value).toLocaleString("ja-JP") : "—";
const STATES = { pending: "承認待ち", allowed: "許可", revoked: "取り消し" };
function cell(row, text, className) { const td = row.insertCell(); td.textContent = text; if (className) td.className = className; return td; }
function button(label, secondary, onClick) { const b = document.createElement("button"); b.type = "button"; b.textContent = label; if (secondary) b.className = "secondary"; b.addEventListener("click", onClick); return b; }
async function change(body, done) {
  const result = await api("/v1/admin/users", body);
  if (result.status === 200) { say(done(result.data)); await load(); } else say(explain(result), true);
}
async function load() {
  const result = await api("/v1/admin/users");
  if (result.status === 401 && ACCESS) { say("Cloudflare Access のサインインを確かめられませんでした。ページを開き直してください。", true); return; }
  if (result.status === 401) { $("login").hidden = false; $("dashboard").hidden = true; return; }
  if (result.status !== 200) { say(explain(result), true); return; }
  const data = result.data;
  $("login").hidden = true; $("dashboard").hidden = false;
  $("owner").textContent = data.owner;
  $("summary").textContent = data.month + "（UTC）の全体の利用：GPU " + data.global.gpu_seconds + " / " + data.global.gpu_seconds_month + " 秒、解析提案 "
    + data.global.proposal_usd.toFixed(2) + " USD。既定の上限は 1 人あたり GPU " + data.defaults.gpu_seconds_month + " 秒、解析提案 "
    + data.defaults.proposal_usd_month + " USD。" + when(data.resets_at) + " にリセット。";
  showCost(data.proposals);
  const body = $("users"); body.replaceChildren();
  $("empty").hidden = data.users.length > 0;
  for (const user of data.users) {
    const row = body.insertRow();
    // Never asked for the cloud features of the PC edition: nothing to approve here.
    const webOnly = user.state === "pending" && !user.requested_at;
    cell(row, user.email);
    if (webOnly) cell(row, user.web_requested_at ? "Web アプリの申請" : "—");
    else cell(row, STATES[user.state] || user.state, "state-" + user.state);
    cell(row, user.usage.gpu_seconds + " / " + user.limits.gpu_seconds_month + " 秒");
    cell(row, user.usage.proposal_usd.toFixed(2) + " / " + user.limits.proposal_usd_month + " USD");
    cell(row, when(webOnly ? user.web_requested_at : user.requested_at));
    const limits = row.insertCell();
    const gpu = document.createElement("input"); gpu.type = "number"; gpu.min = "0"; gpu.step = "60"; gpu.placeholder = "既定";
    gpu.setAttribute("aria-label", user.email + " の GPU 上限（秒）");
    const usd = document.createElement("input"); usd.type = "number"; usd.min = "0"; usd.step = "0.5"; usd.placeholder = "既定";
    usd.setAttribute("aria-label", user.email + " の解析提案の上限（USD）");
    if (user.limits.custom) { gpu.value = user.limits.gpu_seconds_month; usd.value = user.limits.proposal_usd_month; }
    const wrap = document.createElement("div"); wrap.className = "row";
    wrap.append(gpu, usd, button("保存", true, () => change({ email: user.email, action: "limits",
      gpu_seconds_month: gpu.value === "" ? null : Number(gpu.value), proposal_usd_month: usd.value === "" ? null : Number(usd.value) },
      () => user.email + " の上限を保存しました。")));
    limits.append(wrap);
    const actions = row.insertCell();
    if (webOnly) continue;
    if (user.state !== "allowed") actions.append(button(user.state === "pending" ? "承認" : "再び許可", false,
      () => change({ email: user.email, action: "allow" }, (d) => user.email + " を許可しました。" + (d.notified ? "メールで知らせました。" : ""))));
    else if (user.email !== data.owner) actions.append(button("取り消す", true, () => {
      if (confirm(user.email + " の許可を取り消します。この人がログインしたすべての端末で、GPU と解析提案がすぐに止まります。")) {
        change({ email: user.email, action: "revoke" }, () => user.email + " の許可を取り消しました。");
      }
    }));
  }
  // Last, so that nothing above depends on it.
  const labs = await api("/v1/admin/labs");
  if (labs.status === 200) showLabs(labs.data, data.users); else say(explain(labs), true);
}
const ROLES = { owner: "代表", admin: "管理", member: "メンバー" };
const LAB_STATES = { active: "利用中", closed: "停止中" };
const quoted = (name) => "研究室「" + name + "」";
function make(tag, text, className, ...children) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (className) element.className = className;
  element.append(...children);
  return element;
}
// Fields come inside their label; a form takes the label along.
function field(label, type, value) {
  const input = make("input"); input.type = type; input.value = value; input.required = true;
  make("label", label, "", input);
  return input;
}
function choice(label, options, value) {
  const list = make("select"); list.required = true;
  for (const [key, text] of options) { const option = make("option", text); option.value = key; list.append(option); }
  list.value = value;
  make("label", label, "", list);
  return list;
}
const roleChoice = () => choice("役割", Object.entries(ROLES), "member");
// A form, so that Enter works and the browser checks the fields. body and done are read when it is sent.
function labForm(label, className, fields, body, done) {
  const form = make("form", "", "row", ...fields.map((input) => input.parentNode), make("button", label, className));
  form.addEventListener("submit", (event) => { event.preventDefault(); changeLab(body(), done()); });
  return form;
}
async function changeLab(body, done) {
  // One change at a time: the answer to a second click would hide that the first one worked.
  const lists = $("lab-lists"), focused = document.activeElement; lists.inert = true;
  try {
    const result = await api("/v1/admin/labs", body);
    if (result.status !== 200) { say(explain(result), true); return; }
    const { notified } = result.data;
    say(done + (notified === undefined ? "" : notified ? "本人にメールで知らせました。" : "本人へのメールは送れませんでした。直接お知らせください。"));
    await load();
  } finally { lists.inert = false; focused.focus(); }
}
function showLabs(data, users) {
  const revoked = new Set(users.filter((user) => user.state === "revoked").map((user) => user.email));
  $("waiting").replaceChildren(...data.waiting.map((person) => waitingItem(person, data.labs.filter((lab) => lab.state === "active"))));
  $("waiting-empty").hidden = data.waiting.length > 0;
  $("labs").replaceChildren(...data.labs.map((lab) => labItem(lab, revoked)));
  $("labs-empty").hidden = data.labs.length > 0;
}
function waitingItem(person, labs) {
  const name = field("研究室名", "text", "");
  const item = make("div", "", "item", make("h4", person.email), make("p", "申請：" + when(person.requested_at), "muted"),
    labForm("研究室を作成", "", [name], () => ({ action: "create", name: name.value, email: person.email }),
      () => quoted(name.value.trim()) + "を作成し、" + person.email + " を代表にしました。"));
  if (!labs.length) return item;
  // The first owner's address tells labs of the same name apart.
  const options = labs.map((lab) => [lab.id, lab.name + (lab.members.length ? "（" + lab.members[0].email + "）" : "")]);
  const lab = choice("研究室", [["", "研究室を選択"], ...options], ""), role = roleChoice();
  item.append(labForm("既存の研究室に追加", "secondary", [lab, role], () => ({ action: "add_member", lab: lab.value, email: person.email, role: role.value }),
    () => person.email + " を" + quoted(labs.find((one) => one.id === lab.value).name) + "に追加しました。"));
  return item;
}
function labItem(lab, revoked) {
  const open = lab.state === "active", title = quoted(lab.name);
  const send = (action, more) => ({ action, lab: lab.id, ...more });
  const item = make("div", "", "item", make("h4", lab.name), make("p", "状態：" + LAB_STATES[lab.state] + "、作成：" + when(lab.created_at), "muted"));

  const limit = field("上限（USD）", "number", lab.limit_usd === null ? "" : lab.limit_usd);
  limit.required = false; limit.min = "0"; limit.step = "any"; limit.placeholder = "既定";
  const usage = labForm("保存", "secondary", [limit], () => send("limits", { limit_usd: limit.value === "" ? null : Number(limit.value) }),
    () => title + "の上限を保存しました。");
  usage.prepend(make("span", "今月の AI：" + usd(lab.usage_usd) + "、" + lab.requests + " 件"));

  const members = make("tbody");
  for (const member of lab.members) {
    const row = members.insertRow();
    cell(row, member.email);
    cell(row, ROLES[member.role] + (revoked.has(member.email) ? "、許可：取り消し" : ""));
    cell(row, when(member.joined_at));
    row.insertCell().append(button("外す", true, () => {
      if (confirm(member.email + " を" + title + "から外します。この人は Web アプリを使えなくなります。この人の解析は研究室に残ります。")) {
        changeLab(send("remove_member", { email: member.email }), member.email + " を" + title + "から外しました。");
      }
    }));
  }
  const head = make("tr", "", "", ...["メールアドレス", "役割", "参加日時", "操作"].map((text) => make("th", text)));
  item.append(usage, make("div", "", "scroll", make("table", "", "", make("thead", "", "", head), members)));
  // After the owner's access was revoked, or a lab without one was opened again.
  if (open && !lab.members.some((member) => member.role === "owner" && !revoked.has(member.email))) {
    item.append(make("p", "ログインできる代表がいません。代表を追加してください。", "state-pending"));
  }

  if (open) {
    const email = field("メールアドレス", "email", ""), role = roleChoice();
    item.append(labForm("メンバーを追加", "secondary", [email, role], () => send("add_member", { email: email.value, role: role.value }),
      () => email.value.trim() + " を" + title + "に追加しました。"));
  }
  const name = field("研究室名", "text", lab.name);
  const rename = labForm("名前を変更", "secondary", [name], () => send("rename", { name: name.value }), () => title + "の名前を「" + name.value.trim() + "」に変更しました。");
  rename.append(open ? button("利用を停止", true, () => {
    if (confirm(title + "の利用を停止します。メンバー全員が Web アプリを使えなくなります。画像と結果は消えません。")) changeLab(send("close"), title + "の利用を停止しました。");
  }) : button("利用を再開", true, () => changeLab(send("reopen"), title + "の利用を再開しました。")));
  item.append(rename);
  return item;
}
const usd = (value) => Number(value).toFixed(2) + " USD";
function showCost(cost) {
  if (!cost) return;
  const total = cost.spent_usd + cost.held_usd;
  $("cost-summary").textContent = "精算済み " + usd(cost.spent_usd) + "、確保中 " + usd(cost.held_usd) + "、合計 " + usd(total)
    + (cost.budget_usd ? "（月の予算 " + usd(cost.budget_usd) + " の " + cost.percent + "%）" : "（月の予算が設定されていません）")
    + "。精算済みの依頼 " + cost.settled_requests + " 件、モデルの呼び出し " + cost.settled_calls + " 回。";
  $("cost-notices").textContent = cost.notices_configured
    ? "予算の 50%・80%・100% に達したときと、見積もりを超えた使用を検出したときに、オーナーにメールで知らせます（各月 1 回）。"
    : "通知は未設定です。メールの送信（RESEND_API_KEY と MAIL_FROM）が設定されていないため、予算の通知は送られません。";
  const models = $("models"); models.replaceChildren();
  for (const item of cost.models) {
    const row = models.insertRow();
    cell(row, item.model || "使用量の記録なし（最大見積もりで精算）");
    cell(row, item.requests + " 件"); cell(row, item.calls + " 回"); cell(row, usd(item.spent_usd));
  }
  $("models-empty").hidden = cost.models.length > 0;
  const devices = $("devices"); devices.replaceChildren();
  for (const item of cost.legacy_devices) {
    const row = devices.insertRow();
    cell(row, item.device); cell(row, when(item.created_at)); cell(row, item.requests + " 件");
    cell(row, usd(item.spent_usd) + (item.held_usd ? "（確保中 " + usd(item.held_usd) + "）" : ""));
  }
  $("devices-empty").hidden = cost.legacy_devices.length > 0;
}
$("send").addEventListener("submit", async (event) => {
  event.preventDefault();
  const result = await api("/v1/admin/session/code", { email: $("email").value });
  if (result.status === 200) { $("verify").hidden = false; $("code").focus(); say("オーナーのアドレスであれば、コードを送りました。"); }
  else say(explain(result), true);
});
$("verify").addEventListener("submit", async (event) => {
  event.preventDefault();
  const result = await api("/v1/admin/session/verify", { email: $("email").value, code: $("code").value });
  if (result.status === 204) { $("code").value = ""; say(""); await load(); } else say(explain(result), true);
});
$("allow").addEventListener("submit", (event) => {
  event.preventDefault();
  const email = $("new-email").value;
  change({ email, action: "allow" }, (d) => email + " を許可しました。" + (d.notified ? "メールで知らせました。" : ""));
  $("new-email").value = "";
});
$("logout").addEventListener("click", async () => {
  if (ACCESS) { location.href = "/cdn-cgi/access/logout"; return; }
  await api("/v1/admin/session/logout", {}); say("ログアウトしました。"); await load();
});
load();`;

function securityHeaders(nonce: string, script: boolean): Record<string, string> {
  return {
    "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "referrer-policy": "no-referrer",
    "x-content-type-options": "nosniff", "x-frame-options": "DENY",
    "content-security-policy": `default-src 'none'; style-src 'nonce-${nonce}'; ${script ? `script-src 'nonce-${nonce}'; connect-src 'self'; ` : ""}`
      + "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
  };
}

const nonce = () => base64url(crypto.getRandomValues(new Uint8Array(16)));

function htmlDocument(title: string, body: string, nonceValue: string, script = "") {
  return `<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">`
    + `<meta name="robots" content="noindex"><title>${escapeHtml(title)}</title><style nonce="${nonceValue}">${STYLE}</style></head>`
    + `<body><main>${body}</main>${script ? `<script nonce="${nonceValue}">${script}</script>` : ""}</body></html>`;
}

/** With access, the owner signed in through Cloudflare Access: no code form, and logout ends the Access session. */
export function adminPage(access = false): Response {
  const value = nonce();
  const body = `<h1>Cytellect 管理</h1><p class="muted">クラウド機能（GPU 推論と解析提案）の利用者と、Web アプリの研究室を管理します。</p>
<section id="login" class="panel" hidden><h2>オーナーのログイン</h2>
<form id="send"><label for="email">メールアドレス</label><div class="row"><input id="email" type="email" autocomplete="email" required><button>コードを送る</button></div></form>
<form id="verify" hidden><label for="code">メールで届いた 6 桁のコード</label><div class="row"><input id="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9 ]{6,8}" required><button>ログイン</button></div></form></section>
<section id="dashboard" hidden><div class="row"><p class="muted">ログイン中：<span id="owner"></span></p><button id="logout" type="button" class="secondary">ログアウト</button></div>
<p id="summary"></p>
<div class="panel"><h2>解析提案の費用（今月）</h2><p id="cost-summary"></p><p id="cost-notices" class="muted"></p>
<p class="muted">金額は台帳の値（トークン数 × 設定した単価）で、請求額より高めに出ます。確保中は、応答を待つ依頼の最大見積もりです。</p>
<div class="scroll"><table><thead><tr><th>モデル</th><th>依頼</th><th>呼び出し</th><th>精算済み</th></tr></thead><tbody id="models"></tbody></table></div>
<p id="models-empty" class="muted" hidden>今月の精算はまだありません。</p>
<p class="muted">招待コードで登録した端末（利用者に結びつかない端末）。端末はトークンのハッシュの先頭 8 文字で示します。</p>
<div class="scroll"><table><thead><tr><th>端末</th><th>登録日時</th><th>依頼（今月）</th><th>精算済み（今月）</th></tr></thead><tbody id="devices"></tbody></table></div>
<p id="devices-empty" class="muted" hidden>招待コードで登録した端末はありません。</p></div>
<div class="panel"><h2>研究室</h2><p class="muted">Web アプリは、利用中の研究室のメンバーが使えます。「利用者」の許可は不要です。許可を取り消した人は、研究室のメンバーでも使えません。上限の空欄は既定値です。</p>
<div id="lab-lists"><h3>利用申請</h3><div id="waiting"></div><p id="waiting-empty" class="muted" hidden>Web アプリの利用申請はありません。</p>
<h3>研究室の一覧</h3><div id="labs"></div><p id="labs-empty" class="muted" hidden>まだ研究室はありません。</p></div></div>
<div class="panel"><h2>メールアドレスを許可する</h2><form id="allow" class="row"><input id="new-email" type="email" aria-label="許可するメールアドレス" required><button>許可する</button></form>
<p class="muted">許可した人には、利用できるようになったことをメールで知らせます。</p></div>
<div class="panel"><h2>利用者</h2><p class="muted">上限の空欄は既定値です。取り消すと、その人がログインしたすべての端末で GPU と解析提案がすぐに止まり、Web アプリも使えなくなります。移行期間の招待トークンは利用者に結びついていないため止まりません（LEGACY_INVITATIONS="false" で止めます）。</p>
<div class="scroll"><table><thead><tr><th>メールアドレス</th><th>状態</th><th>GPU（今月）</th><th>解析提案（今月）</th><th>申請日時</th><th>上限（秒・USD）</th><th>操作</th></tr></thead><tbody id="users"></tbody></table></div>
<p id="empty" class="muted" hidden>まだ利用者はいません。</p></div></section>
<p id="status" class="status" role="status" aria-live="polite"></p>`;
  return new Response(htmlDocument("Cytellect 管理", body, value, `const ACCESS = ${access ? "true" : "false"};\n${SCRIPT}`), { status: 200, headers: securityHeaders(value, true) });
}

export function messagePage(status: number, title: string, text: string, form?: { action: string; token: string; label: string }): Response {
  const value = nonce();
  const action = form ? `<form method="post" action="${escapeHtml(form.action)}"><input type="hidden" name="t" value="${escapeHtml(form.token)}">`
    + `<button>${escapeHtml(form.label)}</button></form>` : "";
  const body = `<h1>${escapeHtml(title)}</h1><div class="panel"><p>${escapeHtml(text)}</p>${action}</div><p class="muted"><a href="/admin">管理ページ</a></p>`;
  return new Response(htmlDocument(title, body, value), { status, headers: securityHeaders(value, false) });
}
