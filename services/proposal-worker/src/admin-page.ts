/**
 * Owner-only admin page and short message pages. Every value from the server is
 * inserted with textContent (or escaped here), never as HTML.
 *
 * One thing comes up often here: letting in someone who asked. The page opens on the requests, each with one button and
 * nothing to type. What is rare (a lab's name, a limit, stopping someone) is behind a line that opens, and whatever takes
 * something away asks first, in its own place.
 */
import { base64url, escapeHtml } from "./http";

const STYLE = `
:root{--page:#f4f6f9;--sheet:#fff;--ink:#20252b;--soft:#4f5965;--line:#cfd6df;--field:#7a8695;--act:#2164cf;--act-over:#1a54b0;--on-act:#fff;--good:#1c6b3a;--good-tint:#e8f5ec;--stop:#a12a1b;--on-stop:#fff;--stop-tint:#fdeeeb}
@media (prefers-color-scheme:dark){:root{--page:#15181c;--sheet:#1f242a;--ink:#eef1f4;--soft:#b6bfca;--line:#3b444f;--field:#8795a6;--act:#7fb0ff;--act-over:#a5c8ff;--on-act:#0c1a30;--good:#93dfac;--good-tint:#1b3325;--stop:#ffb3a7;--on-stop:#3a0f08;--stop-tint:#3d231f}}
*{box-sizing:border-box}html{scroll-padding-bottom:112px}
body{margin:0;background:var(--page);color:var(--ink);font:16px/1.7 system-ui,-apple-system,"Hiragino Sans","Noto Sans JP","Yu Gothic UI",sans-serif}
main{max-width:720px;margin:0 auto;padding:24px 16px 112px}
h1{margin:0;font-size:20px;line-height:1.5}h2{margin:32px 0 16px;font-size:26px;line-height:1.4}h3{margin:0;font-size:18px;line-height:1.5;overflow-wrap:anywhere}
p{margin:0}a{color:var(--act)}.soft{color:var(--soft)}
:focus-visible{outline:3px solid var(--act);outline-offset:2px}h2:focus,.done:focus{outline:none}
[hidden]{display:none!important}
.top{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:0 16px}.top p{display:flex;flex-wrap:wrap;align-items:center;gap:0 4px;color:var(--soft);overflow-wrap:anywhere}
nav{display:flex;flex-wrap:wrap;margin-top:12px;border-bottom:1px solid var(--line)}
nav a{display:flex;align-items:center;gap:8px;min-height:48px;margin-bottom:-1px;padding:0 14px;border-bottom:3px solid transparent;color:var(--soft);text-decoration:none}
nav a:hover{color:var(--ink)}nav a[aria-current]{border-color:var(--act);color:var(--ink);font-weight:700}
.count{min-width:26px;padding:0 8px;border-radius:13px;background:var(--act);color:var(--on-act);font-size:14px;font-weight:700;line-height:26px;text-align:center}
.sheet{background:var(--sheet);border:1px solid var(--line);border-radius:6px}.sheet~.sheet,#declined{margin-top:16px}
.request{padding:20px 24px 24px}.request .actions{margin-top:20px}.note{margin-top:12px}.head{display:flex;flex-wrap:wrap;align-items:center;gap:4px 12px}
.facts{display:grid;grid-template-columns:max-content 1fr;align-items:baseline;gap:4px 16px;margin:12px 0 0}.facts dt{color:var(--soft)}.facts dd{margin:0;overflow-wrap:anywhere}.facts button{margin:-10px 0}
.actions{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-start}
.done{display:flex;gap:12px;margin-bottom:16px;padding:16px 24px;border-radius:6px;background:var(--good-tint);color:var(--good);font-weight:600;overflow-wrap:anywhere}
button{display:inline-flex;align-items:center;justify-content:center;min-height:48px;padding:8px 20px;overflow-wrap:anywhere;border:1px solid var(--field);border-radius:6px;background:var(--sheet);color:var(--ink);font:inherit;font-weight:600;cursor:pointer}
button:hover{border-color:var(--ink)}button:disabled{opacity:.5;cursor:default}
button.main{min-width:168px;border-color:var(--act);background:var(--act);color:var(--on-act)}button.main:hover{border-color:var(--act-over);background:var(--act-over)}
button.stop{border-color:var(--stop);background:var(--stop);color:var(--on-stop)}
button.text{min-height:44px;padding:6px 10px;border-color:transparent;background:none;color:var(--act);text-decoration:underline;text-underline-offset:3px}
.careful{display:flex;flex-wrap:wrap;gap:12px;align-items:center}.careful p{flex-basis:100%}
.careful.open{flex-basis:100%;padding:16px;border-radius:6px;background:var(--stop-tint)}
label{display:block;font-weight:600}.hint{margin-top:4px;color:var(--soft);font-size:15px}.pair{display:flex;gap:12px;margin-top:4px}.pair>button{flex:none}.pair input,.pair select{flex:1;min-width:0;margin-top:0}
input,select{display:block;width:100%;min-height:48px;margin-top:4px;padding:0 12px;border:1px solid var(--field);border-radius:6px;background:var(--sheet);color:var(--ink);font:inherit}
form+form,form+.careful,.careful+form,button+form,.within>*+.sheet{margin-top:24px}.entry{max-width:440px}.entry form{margin-top:8px}.entry label{margin-top:20px}.entry button{margin-top:16px}
details>summary{display:flex;align-items:center;gap:4px 12px;min-height:56px;padding:10px 24px;cursor:pointer;list-style:none}
summary::-webkit-details-marker{display:none}summary::after{content:"";flex:none;width:9px;height:9px;margin:-4px 4px 0 auto;border:solid var(--soft);border-width:0 2px 2px 0;transform:rotate(45deg)}
details[open]>summary::after{margin-top:4px;transform:rotate(225deg)}summary:hover{background:var(--page)}
.list>details+details{border-top:1px solid var(--line)}.list .name{font-weight:600;overflow-wrap:anywhere}.within{padding:4px 24px 24px}
.within details{margin:20px -24px -24px;border-top:1px solid var(--line)}.within details .within{padding-top:12px}
.people{margin:0;padding:0;list-style:none}.people li{display:flex;flex-wrap:wrap;align-items:center;gap:0 12px;min-height:52px;border-bottom:1px solid var(--line)}
.people span:first-child{margin-right:auto;overflow-wrap:anywhere}.people+form{margin-top:20px}.people .careful.open{margin-bottom:12px}
.tag{flex:none;padding:0 10px;border:1px solid var(--field);border-radius:12px;color:var(--soft);font-size:14px;line-height:24px}
.notice{margin:0 0 12px;padding:12px 16px;border-radius:6px;background:var(--stop-tint);color:var(--stop);font-weight:600}
.two{display:flex;flex-wrap:wrap;gap:16px 24px;margin-bottom:16px}.two .field{flex:1 1 220px}
.amount{font-size:34px;font-weight:700;line-height:1.3;font-variant-numeric:tabular-nums}
.next{margin-top:28px}.title{margin:4px 0 20px;font-size:26px}.about{margin:0 0 8px;font-size:18px;overflow-wrap:anywhere}.after{margin-top:20px}.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse}th,td{padding:10px 12px 10px 0;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}th{color:var(--soft);font-weight:600}
.status{position:fixed;left:16px;right:16px;bottom:16px;max-width:688px;margin:0 auto}.status:not(:empty){padding:14px 20px;border:1px solid var(--line);border-left:6px solid var(--good);border-radius:6px;background:var(--sheet);box-shadow:0 6px 24px rgb(0 0 0/.22);font-weight:600;overflow-wrap:anywhere}.status.error:not(:empty){border-left-color:var(--stop)}
@media(max-width:480px){h2{margin-top:24px;font-size:22px}nav a{padding:0 12px}.request{padding:16px 16px 20px}.request .main{flex:1 1 100%}details>summary{padding:10px 16px}.within{padding:4px 16px 20px}.within details{margin:20px -16px -20px}}`;

/** Runs in the owner's browser, on the same origin as the API. */
const SCRIPT = `
const $ = (id) => document.getElementById(id);
const say = (text, error) => { const s = $("status"); s.textContent = text; s.className = "status" + (error ? " error" : ""); };
async function api(path, body) {
  const init = body === undefined ? {} : { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) };
  let status = 0, data = null;
  try { const response = await fetch(path, { credentials: "same-origin", ...init }); status = response.status; data = await response.json(); } catch {}
  return { status, data };
}
const MESSAGES = {
  auth_required: "ログインの期限が切れました。ページを開き直してください。",
  code_expired: "番号の期限が切れました。もう一度送ってください。",
  too_many_attempts: "まちがいが続いたため、この番号は使えません。もう一度送ってください。",
  mail_unavailable: "メールの送信が設定されていません。", mail_failed: "メールを送れませんでした。少し待ってから、もう一度試してください。",
  email_invalid: "メールアドレスを確認してください。例：name@example.ac.jp", owner_cannot_be_revoked: "オーナーの利用は停止できません。",
  limits_invalid: "上限には 0 以上の数を入れてください。", user_not_found: "この人は登録されていません。", not_revoked: "この人は停止中ではありません。画面を開き直してください。",
  name_invalid: "研究室の名前を確認してください。80 文字までです。Web の住所は入れられません。",
  lab_not_found: "この研究室は登録されていません。", member_not_found: "この人は、この研究室のメンバーではありません。",
  lab_closed: "停止中の研究室です。先に「利用を再開」を押してください。", request_not_found: "この申請は、すでに処理されています。",
  name_taken: "同じ名前の研究室の登録が、ページを開いた後に変わりました。もう一度確かめてください。",
  already_in_lab: "この人は、すでに研究室に入っています。",
  last_owner: "代表は外せません。先に「設定」で代表を変更してください。",
  user_revoked: "利用を停止したか、申請を断った人です。先に、「PC 版」の「利用を再開」か、「承認待ち」の「元に戻す」を押してください。",
};
function explain(result) {
  const data = result.data || {};
  if (data.error === "code_invalid") return "番号が違います。あと " + data.attempts_left + " 回試せます。";
  if (data.error === "rate_limited") return "続けて試した回数が上限に達しました。" + Math.ceil(data.retry_after_seconds / 60) + " 分後に、もう一度試してください。";
  if (!result.status) return "サーバーに接続できません。通信の状態を確認してください。";
  return MESSAGES[data.error] || "処理できませんでした（HTTP " + result.status + "）。";
}
const when = (value) => value ? new Date(value).toLocaleString("ja-JP", { year: "numeric", month: "long", day: "numeric", hour: "numeric", minute: "2-digit" }) : "—";
const usd = (value) => Number(value).toFixed(2) + " USD";

// Elements. Whatever comes from the server goes in as text.
function make(tag, text, className, ...children) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (className) element.className = className;
  element.append(...children);
  return element;
}
let ids = 0;
const named = (element) => { element.id = "item-" + (ids += 1); return element; };
/** "about" is the element that says whose button it is: the same label stands in every request and every line. */
function button(label, className, onClick, about) {
  const element = make("button", label, className); element.type = "button"; element.addEventListener("click", onClick);
  if (about) element.setAttribute("aria-describedby", about.id);
  return element;
}
/** The label above the field, the button beside it, the hint below. */
function field(label, input, hint, ...beside) {
  const name = make("label", label); name.htmlFor = named(input).id;
  const box = make("div", "", "field", name, make("div", "", "pair", input, ...beside));
  if (hint) { const note = named(make("p", hint, "hint")); input.setAttribute("aria-describedby", note.id); box.append(note); }
  return box;
}
function entry(type, value) { const input = make("input"); input.type = type; input.value = value; input.required = true; return input; }
function choice(options, value) {
  const list = make("select");
  for (const [key, text] of options) { const option = make("option", text); option.value = key; list.append(option); }
  list.value = value;
  return list;
}
/** Enter works in it, and the browser checks the fields. */
function form(run, ...inside) {
  const element = make("form", "", "", ...inside);
  element.addEventListener("submit", (event) => { event.preventDefault(); run(); });
  return element;
}
const oneField = (name, input, hint, label, run) => form(run, field(name, input, hint, make("button", label)));
/** Asks first, in the place of the button: what will happen, the button again, and the way back, which gets the focus. */
function careful(label, consequence, run, className, about) {
  const box = make("div", "", "careful"), first = button(label, className, () => {
    const note = named(make("p", consequence)), back = button("やめる", "", () => { box.className = "careful"; box.replaceChildren(first); first.focus(); }, note);
    box.className = "careful open"; box.replaceChildren(note, button(label, "stop", run, note), back); back.focus();
  }, about);
  box.append(first);
  return box;
}
// Lines that open. They stay open, and keep the focus, when the page is drawn anew after a change.
const opened = new Set(), lines = {};
function line(key, title, inside, ...marks) {
  const summary = make("summary", "", "", make("span", title, "name"), ...marks), element = make("details", "", "", summary, make("div", "", "within", ...inside));
  element.open = opened.has(key); lines[key] = summary;
  element.addEventListener("toggle", () => { if (element.open) opened.add(key); else opened.delete(key); });
  return element;
}
const tag = (text) => make("span", text, "tag");

let data = null, labs = [], waiting = [], view = "requests";
/** Why the labs and the requests for the Web app could not be read; "" when they are what the page shows. */
let unread = "";
/** Requests answered since the page was opened: each stays as a sentence in its place. */
const answered = [];

/**
 * One change at a time: the answer to a second click would hide that the first one worked. The focus goes to what the change
 * was about, else to the title of the view. A refusal says that something changed since the page was drawn, so it is drawn
 * anew, except for a form ("typed"): there what was typed stays, and so does the focus.
 */
async function change(path, body, { done, focus, typed, inPlace }) {
  const page = $("dashboard"); let target = document.activeElement;
  page.inert = true;
  try {
    const result = await api(path, body), fine = result.status === 200;
    if (!fine && (typed || (result.status !== 404 && result.status !== 409))) { say(explain(result), true); return; }
    const text = fine ? done(result.data) : explain(result), problem = await load();
    if (problem) say(text + "一覧を読み直せませんでした。ページを開き直してください。", true); else say(fine && inPlace ? "" : text, !fine);
    target = (fine && !problem && focus && focus()) || $("title-" + view);
  } finally { page.inert = false; target.focus(); }
}
const changeUser = (body, text, key, typed) => change("/v1/admin/users", body, { done: (answer) => text + told(answer), focus: () => lines[key], typed });
const changeLab = (lab, body, text, typed) => change("/v1/admin/labs", { lab: lab.id, ...body }, { done: (answer) => text + told(answer), focus: () => lines["lab:" + lab.id], typed });
const told = (answer) => answer.notified === undefined ? "" : answer.notified ? "本人にメールで知らせました。" : "本人へのメールは送れませんでした。直接お知らせください。";

// 1. Requests.
const owners = (lab) => lab.members.filter((member) => member.role === "owner");
const ownerOf = (lab) => owners(lab).length ? "（代表：" + owners(lab)[0].email + "）" : "";
function answer(item, path, body) {
  const done = (result) => { const text = item.email + " を承認しました。" + told(result); answered.unshift(text); return text; };
  return change(path, body, { done, focus: () => $("requests").children[0], inPlace: true });
}
function requestCard(item) {
  const who = named(make("h3", item.email)), facts = make("dl", "", "facts"), fact = (name, value) => facts.append(make("dt", name), make("dd", "", "", value));
  const note = make("p", "", "note"), actions = make("div", "", "actions");
  // Anyone can ask with any address: declining takes away nothing that the person has besides this request.
  const same = (one) => one.email === item.email, user = data.users.find(same) || {};
  const more = item.web ? user.state === "allowed" || user.requested_at : waiting.some(same) || labs.some((lab) => lab.members.some(same));
  const consequence = more ? "この申請だけを消します。この人のほかの利用や申請は変わりません。" : unread ? "" : "断ると、この人は申請し直せなくなります。";
  const decline = careful("断る", consequence + "本人には知らせません。", () => changeUser({ email: item.email, action: "decline", request: item.web ? "web" : "pc" }, item.email + " の申請を断りました。"), "", who);
  if (item.web) {
    const active = labs.filter((lab) => lab.state === "active"), found = item.same.map((id) => active.find((lab) => lab.id === id)), typed = item.lab + (found.length ? "" : "（新しく登録）");
    const create = (label, className) => button(label, className, () => answer(item, "/v1/admin/labs", { action: "create", name: item.lab, email: item.email, same: item.same }), who);
    const join = (lab, label, className) => button(label, className, () => answer(item, "/v1/admin/labs", { action: "add_member", lab: lab.id, email: item.email }), who);
    /** Asks about the lab that was picked, else about those that have the name. Joining one opens its images to the person: the line above the button says so. */
    const offer = (picked) => {
      const ofName = !picked || found.includes(picked), choices = picked ? [picked] : found, one = choices.length === 1;
      note.hidden = !choices.length;
      note.textContent = choices.length ? (ofName ? "同じ名前の研究室が、もうあります" + (one ? ownerOf(choices[0]) : "") + "。" : "") + "加えると、" + (one ? "この" : "その") + "研究室の画像と結果を見られます。" : "";
      actions.replaceChildren(...choices.map((lab) => one ? join(lab, "この研究室に加える", "main") : join(lab, lab.name + ownerOf(lab) + "に加える", "")),
        ...(!choices.length ? [create("承認", "main")] : ofName ? [create("別の研究室として登録", "")] : []), decline);
    };
    const only = found.length === 1 ? found[0] : null, place = make("div", "", "", make("span", only ? only.name : typed));
    if (active.length > found.length) place.append(button("変更", "text", () => {
      const list = choice([...(only ? [] : [["", typed]]), ...active.map((lab) => [lab.id, lab.name + ownerOf(lab)])], only ? only.id : "");
      list.setAttribute("aria-label", item.email + " の研究室");
      list.addEventListener("change", () => offer(active.find((lab) => lab.id === list.value)));
      place.replaceChildren(list); list.focus();
    }, who));
    fact("研究室", place); offer();
  } else {
    note.hidden = true;
    actions.append(button("承認", "main", () => answer(item, "/v1/admin/users", { email: item.email, action: "allow" }), who), decline);
  }
  fact("申請", make("span", when(item.at)));
  return make("article", "", "sheet request", make("div", "", "head", who, tag(item.web ? "Web アプリ" : "PC 版")), facts, note, actions);
}
/** In the place of what could not be read, so that nobody takes it for "none". */
function unreadNotice() {
  return make("div", "", "sheet request", make("p", "研究室と、Web アプリの申請を読み込めませんでした。" + unread, "notice"), button("もう一度読み込む", "", async () => {
    const problem = await load(); say(problem, true); $("title-" + view).focus();
  }));
}
function showRequests() {
  const items = [...waiting.map((person) => ({ web: true, email: person.email, at: person.requested_at, lab: person.lab, same: person.same_labs })),
    ...data.users.filter((user) => user.state === "pending" && user.requested_at).map((user) => ({ email: user.email, at: user.requested_at }))]
    .sort((a, b) => a.at < b.at ? -1 : 1);
  $("requests").replaceChildren(...answered.map((text) => { const p = make("p", text, "done"); p.tabIndex = -1; return p; }), ...(unread ? [unreadNotice()] : []), ...items.map(requestCard));
  $("title-requests").textContent = items.length ? "申請が " + items.length + " 件あります" : unread ? "申請" : "申請はありません";
  $("count").textContent = String(items.length); $("count").hidden = items.length === 0;
  const members = new Set(labs.flatMap((lab) => lab.members.map((member) => member.email)));
  const declined = unread ? [] : data.users.filter((user) => user.state === "revoked" && !user.approved_at && !members.has(user.email));
  $("declined").hidden = declined.length === 0;
  $("declined").replaceChildren(...(declined.length ? [line("declined", "断った申請", [make("ul", "", "people", ...declined.map((user) => {
    const who = named(make("span", user.email));
    return make("li", "", "", who, button("元に戻す", "text", () => changeUser({ email: user.email, action: "restore" }, user.email + " の申請を、承認待ちに戻しました。"), who));
  }))], tag(declined.length + " 件"))] : []));
}

// 2. Labs of the Web app.
function labLine(lab) {
  const open = lab.state === "active", stopped = new Set(data.users.filter((user) => user.state === "revoked").map((user) => user.email));
  const canSignIn = lab.members.filter((member) => !stopped.has(member.email)), inside = [];
  if (!open) inside.push(make("p", "停止中です。メンバーは使えません。画像と結果は残っています。", "notice"), button("利用を再開", "main", () => changeLab(lab, { action: "reopen" }, lab.name + " の利用を再開しました。")));
  else if (!canSignIn.length) inside.push(make("p", "ログインできる人がいません。「メンバーを加える」で加えてください。", "notice"));
  else if (!canSignIn.some((member) => member.role === "owner")) inside.push(make("p", "ログインできる代表がいません。「設定」で代表を選んでください。", "notice"));
  inside.push(make("ul", "", "people", ...lab.members.map((member) => {
    const who = named(make("span", member.email)), row = make("li", "", "", who);
    if (stopped.has(member.email)) row.append(tag("利用停止中"), button("利用を再開", "text", () => changeUser({ email: member.email, action: "restore" }, member.email + " の利用を再開しました。", "lab:" + lab.id), who));
    if (member.role === "owner") row.append(tag("代表"));
    if (member.role !== "owner" || !open) row.append(careful("外す", member.email + " は使えなくなります。この人の解析は、研究室に残ります。", () => changeLab(lab, { action: "remove_member", email: member.email }, member.email + " を外しました。"), "text", who));
    return row;
  })));
  if (open) {
    const email = entry("email", ""); email.autocomplete = "off";
    inside.push(oneField("メンバーを加える", email, "メールアドレス。本人にメールで知らせます。", "加える", () => changeLab(lab, { action: "add_member", email: email.value }, email.value.trim() + " を加えました。", true)));
    const settings = [];
    const current = canSignIn.find((member) => member.role === "owner");
    if (canSignIn.length > (current ? 1 : 0)) {
      const list = choice(canSignIn.map((member) => [member.email, member.email]), current ? current.email : canSignIn[0].email);
      settings.push(oneField("代表", list, "", "変更", () => changeLab(lab, { action: "representative", email: list.value }, list.value + " を代表にしました。", true)));
    }
    const name = entry("text", lab.name); name.maxLength = 80;
    settings.push(oneField("研究室の名前", name, "", "変更", () => changeLab(lab, { action: "rename", name: name.value }, "名前を「" + name.value.trim() + "」に変更しました。", true)));
    const limit = entry("number", lab.limit_usd === null ? "" : lab.limit_usd); limit.required = false; limit.min = "0"; limit.step = "any";
    settings.push(oneField("AI の上限（1 か月、USD）", limit, "今月の利用：" + usd(lab.usage_usd) + "。空欄は標準の上限。", "変更",
      () => changeLab(lab, { action: "limits", limit_usd: limit.value === "" ? null : Number(limit.value) }, "AI の上限を変更しました。", true)));
    settings.push(careful("利用を停止", "メンバー全員が使えなくなります。画像と結果は残り、後で再開できます。", () => changeLab(lab, { action: "close" }, lab.name + " の利用を停止しました。")));
    inside.push(line("lab-settings:" + lab.id, "設定", settings));
  }
  return line("lab:" + lab.id, lab.name, inside, ...(open ? [] : [tag("停止中")]), make("span", lab.members.length + " 人", "soft"));
}
function showLabs() {
  $("labs").replaceChildren(...labs.map(labLine)); $("labs").hidden = labs.length === 0;
  $("labs-empty").hidden = labs.length > 0 || unread !== ""; $("labs-unread").replaceChildren(...(unread ? [unreadNotice()] : []));
}

// 3. People who use the cloud features of the PC edition.
function pcLine(user) {
  const key = "pc:" + user.email, running = user.state === "allowed", limits = user.limits, custom = limits.custom;
  const gpu = entry("number", custom ? limits.gpu_seconds_month : ""), ai = entry("number", custom ? limits.proposal_usd_month : "");
  for (const input of [gpu, ai]) { input.required = false; input.min = "0"; input.step = "any"; }
  const inside = [form(() => changeUser({ email: user.email, action: "limits", gpu_seconds_month: gpu.value === "" ? null : Number(gpu.value),
    proposal_usd_month: ai.value === "" ? null : Number(ai.value) }, user.email + " の上限を変更しました。", key, true),
    make("div", "", "two", field("GPU の上限（1 か月、秒）", gpu, "今月の利用：" + user.usage.gpu_seconds + " / " + limits.gpu_seconds_month + " 秒。空欄は標準の上限。"),
      field("AI の上限（1 か月、USD）", ai, "今月の利用：" + user.usage.proposal_usd.toFixed(2) + " / " + limits.proposal_usd_month + " USD。空欄は標準の上限。")), make("button", "上限を変更"))];
  if (!running) inside.unshift(make("p", "停止中です。この人は、クラウド機能を使えません。", "notice"), button("利用を再開", "main", () => changeUser({ email: user.email, action: "restore" }, user.email + " の利用を再開しました。", key)));
  else if (user.email !== data.owner) inside.push(careful("利用を停止", user.email + " のすべての PC で、GPU と AI がすぐに止まります。Web アプリも使えなくなります。後で再開できます。",
    () => changeUser({ email: user.email, action: "revoke" }, user.email + " の利用を停止しました。", key)));
  return line(key, user.email, inside, ...(running ? [] : [tag("停止中")]));
}
function showPc() {
  const people = data.users.filter((user) => user.state === "allowed" || (user.state === "revoked" && user.approved_at));
  $("pc").replaceChildren(...people.map(pcLine)); $("pc").hidden = people.length === 0; $("pc-empty").hidden = people.length > 0;
}

// 4. Cost.
function showCost() {
  const cost = data.proposals, rows = (id, items, cells) => { $(id).replaceChildren(...items.map((item) => make("tr", "", "", ...cells(item).map((text) => make("td", text))))); $(id + "-none").hidden = items.length > 0; };
  $("cost-ai").textContent = usd(cost.spent_usd + cost.held_usd);
  $("cost-budget").textContent = cost.budget_usd ? "1 か月の予算 " + usd(cost.budget_usd) + " の " + cost.percent + "%" : "1 か月の予算は設定されていません。";
  $("cost-gpu").textContent = data.global.gpu_seconds + " / " + data.global.gpu_seconds_month + " 秒";
  $("cost-reset").textContent = when(data.resets_at) + " に 0 に戻ります。";
  $("cost-notice").textContent = cost.notices_configured ? "予算の 50%、80%、100% に達した時に、メールで知らせます。" : "メールの送信が設定されていないため、予算の知らせは届きません。";
  $("cost-parts").textContent = "支払いが決まった分 " + usd(cost.spent_usd) + "、答えを待っている分 " + usd(cost.held_usd) + "。AI への依頼 " + cost.settled_requests + " 件、モデルの呼び出し " + cost.settled_calls + " 回。請求額より高めに出ます。";
  rows("models", cost.models, (item) => [item.model || "記録なし（最大の見積もり）", item.requests + " 件", item.calls + " 回", usd(item.spent_usd)]);
  rows("devices", cost.legacy_devices, (item) => [item.device, when(item.created_at), item.requests + " 件", usd(item.spent_usd + item.held_usd)]);
}

const VIEWS = ["requests", "labs", "pc", "cost"];
function show(focus) {
  const asked = location.hash.slice(1);
  view = VIEWS.includes(asked) ? asked : "requests";
  for (const name of VIEWS) {
    $("view-" + name).hidden = name !== view;
    if (name === view) $("to-" + name).setAttribute("aria-current", "page"); else $("to-" + name).removeAttribute("aria-current");
  }
  if (focus) { say(""); $("title-" + view).focus(); }
}
/** Reads everything anew and draws it. Returns what went wrong, "" when nothing did. */
async function load() {
  const result = await api("/v1/admin/users");
  if (result.status === 401 && !ACCESS && !data) { $("login").hidden = false; $("who").hidden = true; $("dashboard").hidden = true; $("email").focus(); return ""; }
  if (result.status !== 200) return explain(result);
  data = result.data;
  const found = await api("/v1/admin/labs");
  unread = found.status === 200 ? "" : explain(found);
  labs = unread ? [] : found.data.labs; waiting = unread ? [] : found.data.waiting;
  $("login").hidden = true; $("who").hidden = false; $("dashboard").hidden = false; $("owner").textContent = data.owner;
  showRequests(); showLabs(); showPc(); showCost(); show(false);
  return "";
}
function step(sent) { $("send").hidden = sent; $("verify").hidden = !sent; $(sent ? "code" : "email").focus(); }
$("send").addEventListener("submit", async (event) => {
  event.preventDefault();
  const result = await api("/v1/admin/session/code", { email: $("email").value });
  if (result.status !== 200) { say(explain(result), true); return; }
  $("sent-to").textContent = $("email").value.trim() + " がオーナーのアドレスなら、6 桁の番号が届きます。"; say(""); step(true);
});
$("verify").addEventListener("submit", async (event) => {
  event.preventDefault();
  const result = await api("/v1/admin/session/verify", { email: $("email").value, code: $("code").value });
  $("code").value = "";
  if (result.status !== 204) { say(explain(result), true); $("code").focus(); return; }
  step(false); say(await load(), true);
  if (!$("dashboard").hidden) $("title-" + view).focus();
});
$("back").addEventListener("click", () => { say(""); step(false); });
$("add-pc").addEventListener("submit", (event) => {
  event.preventDefault();
  const email = $("new-email").value.trim();
  change("/v1/admin/users", { email, action: "allow" }, { done: (answer) => { $("new-email").value = ""; return email + " を加えました。" + told(answer); }, focus: () => $("new-email"), typed: true });
});
$("logout").addEventListener("click", async () => {
  if (ACCESS) { location.href = "/cdn-cgi/access/logout"; return; }
  const result = await api("/v1/admin/session/logout", {});
  if (result.status !== 204) { say(explain(result), true); return; }
  data = null; await load(); say("ログアウトしました。");
});
addEventListener("hashchange", () => show(true));
load().then((problem) => say(problem, true));`;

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
  const table = (id: string, heads: string[], none: string) => `<div class="scroll"><table><thead><tr>${heads.map((text) => `<th scope="col">${text}</th>`).join("")}</tr></thead>`
    + `<tbody id="${id}"></tbody></table></div><p id="${id}-none" class="soft" hidden>${none}</p>`;
  const body = `<header class="top"><h1>Cytellect 管理</h1><p id="who" hidden><span id="owner"></span><button id="logout" type="button" class="text">ログアウト</button></p></header>
<section id="login" class="entry" aria-labelledby="login-title" hidden><h2 id="login-title">ログイン</h2>
<form id="send"><p class="soft">メールに届く 6 桁の番号で入ります。</p><label for="email">メールアドレス</label><input id="email" type="email" autocomplete="email" required><button class="main">番号を送る</button></form>
<form id="verify" hidden><p id="sent-to" class="soft"></p><label for="code">6 桁の番号</label><input id="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9 ]{6,8}" required><button class="main">ログイン</button> <button id="back" type="button" class="text">メールアドレスを直す</button></form></section>
<div id="dashboard" hidden>
<nav aria-label="管理する項目"><a id="to-requests" href="#requests">承認待ち<span id="count" class="count" hidden></span></a><a id="to-labs" href="#labs">研究室</a><a id="to-pc" href="#pc">PC 版</a><a id="to-cost" href="#cost">費用</a></nav>
<section id="view-requests" aria-labelledby="title-requests"><h2 id="title-requests" tabindex="-1">申請</h2>
<div id="requests"></div><div id="declined" class="sheet list" hidden></div></section>
<section id="view-labs" aria-labelledby="title-labs" hidden><h2 id="title-labs" tabindex="-1">研究室</h2>
<div id="labs-unread"></div><div id="labs" class="sheet list"></div><p id="labs-empty" hidden>研究室はまだありません。申請を承認すると、ここに並びます。</p></section>
<section id="view-pc" aria-labelledby="title-pc" hidden><h2 id="title-pc" tabindex="-1">PC 版の利用者</h2>
<div id="pc" class="sheet list"></div><p id="pc-empty" hidden>利用者はまだいません。</p>
<form id="add-pc" class="sheet request"><label for="new-email">申請のない人を加える</label><div class="pair"><input id="new-email" type="email" autocomplete="off" aria-describedby="new-email-hint" required><button>加える</button></div><p id="new-email-hint" class="hint">メールアドレス。本人にメールで知らせます。</p></form></section>
<section id="view-cost" aria-labelledby="title-cost" hidden><h2 id="title-cost" tabindex="-1">今月の費用</h2>
<div class="sheet request"><p class="soft">AI</p><p id="cost-ai" class="amount"></p><p id="cost-budget"></p><dl class="facts"><dt>GPU</dt><dd id="cost-gpu"></dd></dl><p id="cost-reset" class="soft"></p></div>
<div class="sheet list"><details><summary><span class="name">内訳</span></summary><div class="within"><p id="cost-parts"></p><p id="cost-notice" class="soft"></p>
${table("models", ["モデル", "依頼", "呼び出し", "費用"], "今月の利用はまだありません。")}
<h3 class="next">招待コードの端末</h3>${table("devices", ["端末", "登録", "依頼", "費用"], "招待コードで登録した端末はありません。")}</div></details></div></section></div>
<p id="status" class="status" role="status" aria-live="polite"></p>`;
  return new Response(htmlDocument("Cytellect 管理", body, value, `const ACCESS = ${access ? "true" : "false"};\n${SCRIPT}`), { status: 200, headers: securityHeaders(value, true) });
}

/** One answer to the question of a message page; `lab` goes with it as a form value. `main` is the expected one. */
export interface MessageButton { label: string; lab?: string; main?: boolean }

/** A page with one message, and for a question whom it is about, what is sent back with the answer, and the buttons that answer it. */
export function messagePage(status: number, title: string, text: string, form?: { action: string; about: string; fields: Record<string, string>; buttons: MessageButton[] }): Response {
  const value = nonce();
  const fields = Object.entries(form?.fields ?? {}).map(([name, field]) => `<input type="hidden" name="${name}" value="${escapeHtml(field)}">`).join("");
  const buttons = form?.buttons.map(({ label, lab, main }) =>
    `<button${main ? ` class="main"` : ""}${lab ? ` name="lab" value="${escapeHtml(lab)}"` : ""}>${escapeHtml(label)}</button>`).join("");
  const action = form ? `<form method="post" action="${escapeHtml(form.action)}" class="actions">${fields}${buttons}</form>` : "";
  const body = `<p class="soft">Cytellect</p><h1 class="title">${escapeHtml(title)}</h1><div class="sheet request">${form ? `<h2 class="about">${escapeHtml(form.about)}</h2>` : ""}<p>${escapeHtml(text).replaceAll("\n", "<br>")}</p>${action}</div>`
    + `<p class="after"><a href="/admin">管理ページを開く</a></p>`;
  return new Response(htmlDocument(title, body, value), { status, headers: securityHeaders(value, false) });
}
