/** Everything the driver of scripts/flow_yardsticks.py knows about the screen of the workspace: what is on it, what it is
 * called, and which operations an answer takes. When the screen changes, change this file only. What it answers is said, and
 * checked, in flow-shape.mjs.
 *
 * `flow-researcher.mjs` asks `look()` what the screen shows now and answers with the actions below. Every action goes
 * through `act(kind, what, work)`, which counts it: one choice of files, press, selection, typed field or drag is one.
 * What a figure stands on (groups, runs, the measured stain, the nuclei of each image) is read from the API's own records,
 * where every image is known by the hash of its file. */

import {cpSync} from "node:fs";
import {NeverAtRest} from "./flow-shape.mjs";

/** The words the screen shows while something is still going on. */
const BUSY = /(検出|測定|登録|保存|読み込み|計算|解析|採用|確認|分類|更新|準備|作成|受付|実行|処理|取得|再開|追加|削除|差し替え|待機|適用|開始)中(?=…|\s|$)|(開始|検出)待ち|図を描いています/;
const FIGURE = "保存された解析結果のグラフ";
/** The measures a researcher asks for, as this screen offers them. A measure that is not here is not offered.
 * `metric`: the entry of 指標. `stain`: the stain is chosen beside it. `classify`: nuclei are first divided by a limit. */
const MEASURES = {
  nuclear_area: {metric: "面積"},
  nuclear_mean: {metric: "平均輝度", stain: true},
  nuclei_count: {metric: "数"},
  nuclei_density: {metric: /^密度/},
  positive_fraction: {metric: "陽性率", classify: true},
};
/** The names the API gives these measures. */
const METRICS = {area_px: "nuclear_area", area_um2: "nuclear_area", mean: "nuclear_mean", mean_corrected: "nuclear_mean",
  nucleus_count: "nuclei_count", nucleus_density_per_mm2: "nuclei_density", positive_fraction: "positive_fraction"};
/** What a line beside the figure speaks of (ABOUT of flow-shape.mjs), and the number in it: of the images or runs it speaks of. The first that
 * fits counts. A sentence that fits none is reported as unknown: the product has a new one, and it belongs here. */
const LINES = [
  ["exposure", /撮影設定が違うため|差が、撮影の設定によるかもしれない|^撮影設定：.*違う|(?:露光|ゲイン|ビニング|検出器|カメラ|光の強さ|ピンホール|顕微鏡の種類|対物レンズの NA|対物レンズの倍率)が(?: .*（ほかは|違う：)/],
  ["dates", /撮影日が(?:重ならない|違(?:う|い)| 1 日も重なりません)/],
  ["pixels", /画素の大きさが違う/],
  ["saturation", /飽和/],
  ["exported", /書き出した画像/],
  ["n", /^実験回が (\d+) 回のため、p 値なし/],
  // Neither what was left out is in the figure, nor outlines that wait to be used, nor what is not measured yet. No image is two of these.
  ["missing", /視野 · 除外 (\d+)$/, "out"],
  ["missing", /^検出した輪郭：(\d+) 視野|^(\d+) 視野の測定が未完了/, "open"],
  ["outline", /^輪郭を見てほしい画像 (\d+) 枚/],
  ["caution", /記録なし|必要です|未設定|判断せず|示すものではない|確認してください|再計算してください/],
  ["value", /^\d+ 視野$|^実験回 \d+$|^対応(?:あり|なし)$|の細胞$|^撮影日：|p 値(?:：あり|を計算$)|^平均：|^差（|^効果量（|^実験回ごとの|^\d+ 回(?:の実験すべて|中)|n = \d|^撮影設定(?:は|：)\s?\d+ 視野で同じ|の分類記録：|しきい値 [\d.]+$|^全体検定 |^層：|信頼区間(?:を付けます|は描きません)|(?:輝度|面積|率|数|密度|比|度|長さ)(?:（[^（）]*）)?$/],
];
/** The lines beside the figure. `images`: the ids of those that a sentence about missing ones can mean, {out, open}. A sentence names them when
 * its number, or that of the two about `open` together, is that of these images; which of the two an image belongs to the API does not say. */
export function linesOf(texts, images) {
  const all = texts.map(text => {for (const [about, words, of] of LINES) {const hit = text.match(words);if (hit) return {text, about, of, count: Number(hit.slice(1).find(Boolean) ?? NaN) || null};} return {text, about: "unknown", count: null};});
  const left = {out: [...images.out], open: [...images.open]}, whole = of => all.filter(line => line.of === of).reduce((sum, {count}) => sum + count, 0) === images[of].length;
  return all.map(({of, ...line}) => ({...line, fields: of && line.count && whole(of) ? left[of].splice(0, line.count) : null}));
}
/** The rows of 「取り込みの一覧」, and the files that gave no image, under their reasons: 「このままでは使えないファイル」 of the chosen ones, 「登録していない画像」
 * and 「確認する画像」 of those that were added. Files are also found while their reason is folded. It runs in the page, and sees nothing of
 * this file. */
export function listIn(root) {
  const texts = node => [...node.childNodes].map(child => child.textContent.trim()).filter(Boolean);
  const reasons = [...root.querySelectorAll("section[aria-labelledby] > ul > li > details")].flatMap(group => {
    const why = group.querySelector("summary strong").textContent.replace(/：\d+ 件$/, "");
    return [...group.querySelectorAll("ul > li > span:first-child")].map(file => ({names: texts(file)[0], why}));
  });
  const doubtful = [...root.querySelectorAll("[aria-label='確認する画像'] > li > span:first-child")].map(line => {
    const names = line.querySelector("strong").textContent;return {names, why: line.textContent.slice(names.length + 1)};
  });
  return {rows: [...root.querySelectorAll("[aria-label='取り込みの一覧'] tbody tr")].map(row => ({name: texts(row.querySelector("th"))[0], state: texts(row.children[3]).join("：")})), refused: [...reasons, ...doubtful]};
}
/** 「a.tif、b.tif、c.tif ほか 2 件」: one entry for each file, without a name where it is only counted. This screen has one picture of every file. */
export function refusedIn({names, why}) {
  const [, listed, more] = names.match(/^(.*?)(?: ほか (\d+) 件)?$/);
  return [.../^名(?:前|称)の記録なし$/.test(listed) ? [null] : listed.split("、"), ...Array(Number(more ?? 0)).fill(null)].map(name => ({name, picture: null, why}));
}
/** What the figure stands on, from the result of its job. The API's ledger keeps a run and an image that were left out, marked by their
 * status: neither is in the figure. A result without a ledger of runs, a distribution, shows every image by itself and says nothing of groups,
 * also when the images have theirs. `tables`: the measured regions of every image; `images`: the ids of all, and of those left out. */
export function figureOf(result, tables, {all, out}, lines) {
  const inside = new Set((result.source_field_ledger ?? result.selection?.by_field ?? []).filter(({status}) => status === "selected").map(row => row.field_id));
  const units = (result.unit_ledger ?? []).filter(({status}) => status === "selected").map(unit => ({group: unit.condition, unit: unit.pair ?? unit.experimental_unit, paired: !!unit.pair, counted: true, fields: unit.field_ids.filter(id => inside.has(id))}));
  const fields = units.length ? units.flatMap(unit => unit.fields) : [...inside], nuclei = {};
  for (const id of fields) {
    const table = tables[id];
    if (table?.region_set?.region_set_id === "nuclei") nuclei[id] = {colour: table.region_set.defining_channel_id, count: new Set(table.rows.map(row => row.region_id)).size};
  }
  return {measure: METRICS[result.metric] ?? result.metric, colour: result.channel?.channel_id ?? result.spec?.selection?.channel_id ?? null, units, fields, nuclei,
    beside: linesOf(lines, {out, open: all.filter(id => !tables[id] && !out.includes(id))})};
}

export async function openScreen(page, {origin, invitation, act, until = Infinity}) {
  const button = (name, exact = true) => page.getByRole("button", {name, exact}), region = name => page.getByRole("region", {name});
  const main = page.getByRole("main"), seen = async locator => await locator.count() > 0 && await locator.first().isVisible();
  // The API's own origin, as the page uses it, and the requests the page still waits for.
  let api = "";
  const waiting = new Set(), over = request => waiting.delete(request);
  page.on("request", request => {const url = new URL(request.url());if (url.pathname.startsWith("/v1/")) {api = url.origin;waiting.add(request);}});
  page.on("requestfinished", over);page.on("requestfailed", over);
  const read = async path => {const answer = await page.request.get(`${api}${path}`);return answer.ok() ? answer.json() : null;};
  const made = new Set(), workspace = () => {const id = new URL(page.url()).searchParams.get("id");if (id) made.add(id);return id;};

  /** Waits until the page is at rest, however slow the machine is: no request open, no job left, no word of progress. */
  const working = async () => waiting.size > 0 || BUSY.test(await main.count() ? await main.innerText() : "読み込み中")
    || !!workspace() && (await read(`/v1/workspaces/${workspace()}/jobs`) ?? []).some(job => ["queued", "running"].includes(job.state));
  const settle = async () => {
    for (let calm = 0; calm < 3; calm = await working() ? 0 : calm + 1) {
      if (Date.now() > until) throw new NeverAtRest();
      await page.waitForTimeout(300);
    }
  };

  await page.goto(`${origin}/workspace`);
  const code = page.getByLabel(/招待コード/).first(), start = button(/解析を開始/, false), fresh = button("新しいワークスペース");
  await code.or(start).or(fresh).first().waitFor({timeout: 60_000});
  if (await seen(code)) {await code.fill(invitation ?? "");await page.keyboard.press("Enter");} else if (await seen(start)) await start.click();
  await fresh.waitFor({timeout: 60_000}).catch(async () => {throw new Error(await seen(code) ? "The invitation was not accepted: give a new one with --invitation" : "The workspace did not open");});await settle();
  const theirs = new Set((await read("/v1/workspaces")).map(item => item.id));  // Never deleted by leave().
  if (workspace()) {await fresh.click();await page.waitForURL(url => !url.searchParams.get("id"));}  // It opens the last one again.

  const list = region("取り込みの一覧"), pictures = region("核の画像"), figure = main.getByRole("img", {name: FIGURE, exact: true});
  const place = name => page.getByRole("navigation", {name: "作業の切替"}).getByRole("button", {name, exact: true}), at = async name => await place(name).getAttribute("aria-current") === "page";
  const tab = async name => {if (!await at(name)) await act("press", name, () => place(name).click());await settle();};
  /** A figure of the conditions chosen now, not of earlier ones. */
  const current = async () => await seen(figure) && !await seen(main.getByRole("region", {name: "選択中の条件"}));
  const setting = label => main.getByRole("combobox", {name: label, exact: true}).first();
  const design = async () => (await read(`/v1/workspaces/${workspace()}/analysis-spec`))?.spec?.experiment ?? null;

  const screen = {
    /** One choice in the file dialogue: a folder with all it holds, or files. */
    async choose(paths, folder) {
      await act("choose", folder ? "フォルダー" : "画像", () => page.getByTestId(folder ? "folder-input" : "file-input").setInputFiles(folder ?? paths));
      await list.or(figure).or(main.getByRole("alert")).first().waitFor({timeout: 120_000});
    },

    /** What the screen shows now, in the order a researcher meets it. */
    async look() {
      await settle();
      const {rows, refused} = await main.evaluate(listIn), named = refused.flatMap(refusedIn);
      if (await seen(list) && await seen(list.getByRole("button", {name: "追加", exact: true}))) {
        const open = rows.filter(({state}) => /^(追加待ち|要確認)/.test(state));
        return {now: "list", rows: open.map(({name}) => ({name})), left: [...named, ...rows.filter(row => !open.includes(row)).map(({name, state}) => ({name, picture: null, why: state}))]};
      }
      // Once the list is closed, the last line of the page only says how many there are.
      const left = named.length ? named : Array(Number((await main.innerText()).match(/読み取れない：(\d+) 件/)?.[1] ?? 0)).fill({name: null, picture: null, why: "読み取れない"});
      if (await seen(pictures)) return {now: "nuclear", left};
      if (await at("統計")) {await figure.waitFor({timeout: 8_000}).catch(() => {});await settle();}  // It draws one by itself.
      if (await current()) return {now: "figure", left};
      if (await seen(button(/この輪郭(で|を使う)/, false))) return {now: "outlines", left};
      return await at("統計") ? {now: "statistics", left, asks: await seen(main.getByText("実験情報に群名を入力してください。"))} : {now: "quiet", left, says: ""};
    },

    async add() {await act("press", "追加", () => list.getByRole("button", {name: "追加", exact: true}).click());await list.getByRole("button", {name: "追加", exact: true}).waitFor({state: "hidden", timeout: Math.max(1_000, Math.min(until - Date.now(), 3_600_000))});},
    /** Takes an image that is no field of its own (an overlay of the colours) off the list. */
    leaveOut: (name, nth) => act("press", `× ${name}`, () => list.getByRole("table").getByRole("button", {name: `${name} を一覧から外す`, exact: true}).nth(nth).click()),
    /** 「核が写っている画像を選ぶ」. Null: none of them shows nuclei. */
    nuclear: name => act("press", `核の画像 ${name ?? "なし"}`, () => pictures.getByRole("button").filter({hasText: name ?? "核の画像はない"}).last().click()),
    /** Goes on with the outlines on the image; where nothing leads on, to the statistics. */
    async goOn() {await act("press", "この輪郭", () => button(/この輪郭(で|を使う)/, false).first().click());await page.waitForTimeout(1500);},
    toStatistics: () => tab("統計"),
    toImages: () => tab("画像"),

    /** The images as the product divides them. */
    async fields() {
      const all = await read(`/v1/workspaces/${workspace()}/region-fields`) ?? [], experiment = await design();
      return all.map(({id, display_name, image_info: {inputs, channels, channel_arrays: kept, input_mode}}) => {
        const put = experiment?.fields?.[id], typedIn = placed.find(item => item.id === id), files = Object.values(inputs).map(input => input.sha256);
        // An exported picture is read as one brightness, whatever colours it holds; several files hold one colour each.
        return {id, name: display_name ?? "", files, position: null, colours: channels.map((channel, index) => ({id: channel.channel_id, label: channel.stain || channel.label, file: files.length > 1 ? files[index] : files[0],
          at: input_mode === "display-rgb" ? null : files.length > 1 ? 0 : index, values: kept?.[channel.channel_id]?.sha256 ?? null})),
          group: experiment?.groups.find(item => item.id === put?.group_id)?.label ?? typedIn?.group ?? null, run: experiment?.runs?.find(item => item.id === put?.run_id)?.label ?? typedIn?.unit ?? null};
      });
    },

    /** Puts every field into its group and its run: for two groups in 「実験」, for more in the table of 「統計」. `wanted`:
     * [{id, name, group, unit}]; the first of `groups` is the control. False when the screen has no way to do it. */
    async place(wanted, groups) {
      const before = await design();
      if (groups.length > 2) return before ? false : typed(wanted);
      const runs = [...new Set(wanted.map(field => field.unit))], setup = await screen.grid(groups, runs);
      const now = await design(), at = field => now.fields?.[field.id];
      const right = field => now.groups.find(item => item.id === at(field)?.group_id)?.label === field.group && now.runs.find(item => item.id === at(field)?.run_id)?.label === field.unit;
      for (const field of wanted.filter(item => at(item) && !right(item))) {await act("press", `× ${field.name}`, () => setup.getByRole("button", {name: `${field.name} の割り当てを外す`, exact: true}).first().click());await settle();}
      const open = wanted.filter(field => !right(field)), table = region("群・実験回が未割り当ての視野");
      for (const run of runs) for (const group of groups) {
        const cell = open.filter(field => field.unit === run && field.group === group);
        for (const field of cell) await act("press", `選択 ${field.name}`, () => table.getByLabel(`${field.name} を選択`, {exact: true}).first().check());
        if (!cell.length) continue;
        await act("select", `${run} · ${group}`, () => table.getByLabel("選択した視野の割付先").selectOption({label: `${run} · ${group}`}));
        await act("press", "割付", () => table.getByRole("button", {name: /^選択した視野を割付/}).click());await settle();
      }
      return true;
    },

    /** The table of groups and runs in 「実験」, with these names; at most two groups. */
    async grid(groups, runs) {
      await tab("実験");
      const setup = region("実験デザイン"), before = await design(), pair = groups.length === 2;
      if (!before) await act("press", pair ? "2 画面" : "1 画面", () => setup.getByRole("button", {name: pair ? /^2 画面/ : /^1 画面/}).click());
      else if (pair && before.layout === "single") await act("press", "2 画面に拡張", () => setup.getByRole("button", {name: "2 画面に拡張"}).click());
      const grid = setup.getByRole("table", {name: "群と実験回"});await grid.waitFor();await settle();
      const type = async (box, value) => {if (await box.inputValue() !== value) await act("type", value, async () => {await box.fill(value);await box.blur();});await settle();};
      const names = grid.getByLabel("群の名前"), runNames = grid.getByRole("rowheader").getByLabel("名前", {exact: true});
      for (const [index, group] of groups.entries()) await type(names.nth(index), group);
      for (const [index, run] of runs.entries()) {
        if (index >= await runNames.count()) {await act("press", "実験回を追加", () => setup.getByRole("button", {name: "追加", exact: true}).click());await settle();}
        await type(runNames.nth(index), run);
      }
      return setup;
    },
    /** Starts a workspace again; the images then go straight into their places. */
    async fresh() {await act("press", "新しいワークスペース", () => fresh.click());await page.waitForURL(url => !url.searchParams.get("id"));await settle();},
    /** Gives one place of the table its folder. The list of the files is shown as after any choice. */
    async chooseCell(row, column, folder) {
      const setup = region("実験デザイン"), dialogue = page.waitForEvent("filechooser");
      await setup.getByRole("table", {name: "群と実験回"}).getByRole("button", {name: "フォルダー", exact: true}).nth(2 * row + column).click();await dialogue;
      // The browser's test interface takes no folder with a Japanese name. Every place has a folder of its own beside the chosen one.
      const plain = `${folder.split("/").slice(0, -1).join("/")}/place-${row + 1}-${column + 1}`;cpSync(folder, plain, {recursive: true});
      await act("choose", folder.split("/").slice(-2).join("/"), () => setup.locator("input[webkitdirectory]").setInputFiles(plain));
      await list.waitFor({timeout: 120_000});
    },

    offers: want => want in MEASURES,
    /** Chooses what the figure shows. False when it cannot be chosen now. */
    async measure(want, colour) {
      const how = MEASURES[want];
      await tab("統計");
      const box = page.getByRole("combobox", {name: "指標"}), entry = box.locator("option").filter({hasText: how.metric}).first();
      if (!await entry.count() || await entry.isDisabled()) return false;
      if (await box.inputValue() !== await entry.getAttribute("value")) {await act("select", `指標 ${await entry.innerText()}`, async () => box.selectOption(await entry.getAttribute("value")));await settle();}
      if (how.stain && colour && await setting("染色").inputValue() !== colour.id) {await act("select", `染色 ${colour.label}`, () => setting("染色").selectOption(colour.id));await settle();}
      return how.classify ? classify(colour) : true;
    },

    /** Presses 計算 where the screen waits for it, and answers what it then asks for: the pairs to compare are those with
     * the control. What stops it, or null. */
    async calculate(control) {
      for (let turn = 0; turn < 4; turn++) {
        await settle();if (await current()) return null;
        const again = button("現在の実験情報で再分類");if (await seen(again) && await seen(main.getByText("分類記録の確認が必要です", {exact: false}))) {await act("press", "再分類", () => again.click());await settle();}
        const go = main.getByRole("button", {name: "計算", exact: true}).last();if (!await seen(go) || await go.isDisabled()) return (await main.getByRole("status").allInnerTexts()).filter(Boolean).slice(-2).join(" ") || "計算を押せない";
        await act("press", "計算", () => go.click());await page.waitForTimeout(1500);await settle();
        const says = (await main.innerText());
        if (/比較する群の組を指定してください/.test(says)) for (const pair of await main.locator("fieldset").filter({hasText: "比較する群"}).locator("label").all()) {if ((await pair.innerText()).split(" / ").includes(control)) await act("press", "比べる組", () => pair.getByRole("checkbox").check());}
        else if (/条件間で同じ実験回が使われています/.test(says)) await pairs();
      }
      return await seen(figure) ? null : (await main.getByRole("alert").allInnerTexts()).join(" ") || "図が出ない";
    },

    /** What the figure on the screen stands on, and the lines beside it. */
    async figure() {
      const id = workspace(), jobs = (await read(`/v1/workspaces/${id}/jobs`)).filter(job => job.kind === "statistics" && job.state === "succeeded");
      const job = jobs.sort((a, b) => a.calculated_at - b.calculated_at).at(-1), result = await read(`/v1/jobs/${job.id}/result`), all = (await screen.fields()).map(image => image.id), tables = {};
      const out = (await read(`/v1/workspaces/${id}/selection`)).entries.filter(entry => entry.exclusion_reason && all.includes(entry.field_id)).map(entry => entry.field_id);
      for (const field of all) tables[field] = (await read(`/v1/revisions/${result.revision_id}/region-result?field_id=${field}`))?.report?.field_tables?.[field];
      // Every visible line of text beside it, but for controls, tables, folded parts and the box of the AI.
      const lines = await main.evaluate(root => {
        const shown = [...root.querySelectorAll("section[aria-label='測定結果の統計解析'], section[aria-label='図の作成・保存']")].flatMap(place => [...place.querySelectorAll("*")])
          .filter(line => [...line.childNodes].some(node => node.nodeType === Node.TEXT_NODE && node.textContent.trim()));
        const no = "button, label, select, textarea, table, svg, legend, h1, h2, h3, h4, summary, details:not([open]), [aria-label='考察']";
        return [...new Set(shown.filter(line => line.getClientRects().length && !line.closest(no)).map(line => line.innerText.trim()))].filter(Boolean);
      });
      return figureOf(result, tables, {all, out}, lines);
    },
  };

  let placed = [];
  /** Deletes the workspaces of this experiment: a measurement leaves nothing in the product. */
  screen.leave = async () => {for (const id of made) if (!theirs.has(id)) await page.request.delete(`${api}/v1/workspaces/${id}`, {headers: {origin, "x-cytellect-request": "1"}});};
  /** 「群間比較」 with its table open. The screen refuses to compare a stain with saturated pixels; then the measure it proposes. */
  async function comparing() {
    if (await seen(main.getByText(/飽和した画素.*群間比較はできません/))) {await act("select", "指標 面積", () => page.getByRole("combobox", {name: "指標"}).selectOption({label: "面積"}));await settle();}
    if (await setting("解析").inputValue() !== "comparison") {await act("select", "群間比較", () => setting("解析").selectOption({label: "群間比較"}));await settle();}
    const table = main.locator("details").filter({has: page.locator("summary", {hasText: /^実験情報/})}).first();
    if (await table.count() && await table.getAttribute("open") === null) await act("press", "実験情報", () => table.locator("summary").first().click());
  }
  /** Groups and runs typed for every field: the table of 「統計」 when no design holds them. */
  async function typed(wanted) {
    await tab("統計");
    for (const field of wanted) for (const [key, value] of [["condition", field.group], ["experimental_unit", field.unit]]) {
      const box = main.getByLabel(`${field.name} ${key}`, {exact: true}).nth(field.nth ?? 0);
      if (!await seen(box)) await comparing();
      await act("type", value, () => box.fill(value));
    }
    placed = wanted;return true;
  }
  /** The same run in several groups: the fields are paired by it, by the product itself where it can. */
  async function pairs() {
    await act("select", "対応あり", () => setting("対応").selectOption({label: "対応あり"}));await page.waitForTimeout(1500);await settle();
    if (!await current()) for (const field of placed) await act("type", field.unit, () => main.getByLabel(`${field.name} pair`, {exact: true}).nth(field.nth ?? 0).fill(field.unit));
  }
  /** 陽性・陰性: the stain and a limit typed after looking at the values. */
  async function classify(colour) {
    await tab("画像");
    const panel = region("陽性・陰性の判定"), kinds = setting("色分け");
    if (!await seen(panel)) await act("select", "陽性・陰性", () => kinds.selectOption({label: "陽性・陰性"}));
    await panel.waitFor();
    await act("select", `判定するチャンネル ${colour.label}`, () => panel.getByLabel("判定するチャンネル").selectOption(colour.id));
    await act("select", "しきい値を指定", () => panel.getByLabel("判定方法").selectOption({label: "しきい値を指定（探索的）"}));
    await act("type", String(colour.limit), () => panel.getByLabel(/しきい値$/).fill(String(colour.limit)));
    await act("press", "チャンネルで分類", () => panel.getByRole("button", {name: "チャンネルで分類"}).click());await settle();
    await tab("統計");return true;
  }
  return screen;
}
