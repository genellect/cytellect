/** The same as flow-screen.mjs for the one screen of images and figure (/workspace?view=flow): what is on it, what it is
 * called, and which operations an answer takes. What it answers is said, and checked, in flow-shape.mjs.
 *
 * What a figure stands on is read from the answer the screen drew it from and from the API's own records, where every
 * image is known by the hash of the file it was read from. */
import {words} from "./flow-names.mjs";
import {NeverAtRest} from "./flow-shape.mjs";

const FIGURE = "図";
/** What the screen offers, by the title of the figure. A measure that is not here is not offered. */
const TITLES = {nuclear_area: () => "核の大きさ", nuclear_mean: stain => `核の中の ${stain} の明るさ`, positive_fraction: stain => `${stain} 陽性の核の割合`, nuclei_count: () => "核の数（1 枚あたり）"};
const METRICS = {area_px: "nuclear_area", area_um2: "nuclear_area", mean: "nuclear_mean", mean_corrected: "nuclear_mean",
  nucleus_count: "nuclei_count", nucleus_density_per_mm2: "nuclei_density", positive_fraction: "positive_fraction"};
/** What a line beside the figure speaks of (ABOUT of flow-shape.mjs), by the sentences of apps/web/src/lib/flow/words.ts. The first that fits
 * counts; a number in it is that of the images it speaks of. A sentence that fits none is reported as unknown, and belongs here. */
const LINES = [
  ["missing", /画像 (\d+) 枚は、入っていない$|：測れたものがない$/],
  ["uncounted", /平均と n に入れていない（薄い点）$/],
  ["outline", /^輪郭を見てほしい画像 (\d+) 枚/],
  ["n", /^1 回の実験とみて|^1 匹ずつなので|あと \d+ [回匹]で p 値が出る$|^p 値のない群：|なので p 値なし/],
  ["exposure", /撮影の設定が違|撮影の設定によるかもしれない|露光が違う|数値の形式が違/],
  ["dates", /別の日に撮っている$/],
  ["pixels", /(?:画素の大きさ|写っている広さ)が違う/],
  ["exported", /^書き出した画像/],
  ["saturation", /飽和/],
  ["caution", /撮り方の記録がファイルにない/],
  ["value", /^平均 |の間の差：|^大きい点：|値か変化が同じなので、p 値は出ない$|核の明るさが、陽性と陰性の 2 つに分かれない|枚の(?:合計|平均|最大)$|読み方が違う$|^背景を引いた値$|^記録のままの値|^比べる組を選ぶと p 値が出る$|^差は、|を通して比べた$|^(?:一部の画像は、)?そのままでは比べられない/],
];
/** Which images a line means that only says how many: those of which this is true in the API's records. */
const MEANT = [
  [/^輪郭を検出できなかった画像/, ({asked}) => ({id}) => !asked.images.some(image => image.field_id === id)],
  [/^ほかと違う設定で検出した画像/, ({answer}) => ({id}) => answer.measured_otherwise?.includes(id)],
  [/^群の分からない画像/, ({asked}) => ({id, group}) => !group && asked.images.some(image => image.field_id === id)],
  [/^(?:実験回の|どの個体か)分からない画像/, () => ({group, run}) => !!group && !run],
];
/** The number and the images that a line speaks of, where its words leave them out and the answer has them. */
function lineOf(text, {asked, answer, live, images}) {
  const [about, count] = LINES.flatMap(([kind, own]) => {const hit = text.match(own);return hit ? [[kind, Number(hit[1]) || null]] : [];})[0] ?? ["unknown", null];
  const said = code => live?.notes.find(note => note.code === code) ?? {};
  if (about === "n") {
    const lacks = Number(text.match(/あと (\d+) /)?.[1] ?? 0), untested = /^p 値のない群|なので p 値なし/.test(text);
    // It speaks of the groups that it names, by their images; of all where it names none.
    const {conditions = []} = said(untested ? "groups_not_tested" : "units_needed"), all = new Set(live?.units.map(({condition}) => condition)).size;
    const fields = lacks || untested ? conditions.length && conditions.length < all ? placesIn(live).filter(({condition}) => conditions.includes(condition)).flatMap(unit => unit.fields) : null : null;
    return {text, about, count: untested ? live?.left_out[0]?.units ?? null : lacks ? asked.measures[0].p_from - lacks : 1, fields};
  }
  // Runs without a value are not in the answer: they are the images that were asked for and are in none.
  if (about === "missing" && !count) {const {conditions = []} = said("units_without_value");return {text, about, count, fields: images.filter(({id, group}) => conditions.includes(group) && !live?.images.includes(id)).map(({id}) => id)};}
  if (about === "uncounted") {const {units = [], conditions = []} = said("units_not_compared");return {text, about, count, fields: placesIn(live).flatMap(({condition, unit, fields}) => units.includes(unit) && conditions.includes(condition) ? fields : [])};}
  const [, meant] = MEANT.find(([words]) => words.test(text)) ?? [], those = meant ? images.filter(meant({asked, answer})).map(({id}) => id) : [];
  return {text, about, count, fields: count && those.length === count ? those : null};
}
/** The runs or animals of an answer with the images whose values they hold. */
function placesIn(live) {
  const held = live.units.map(() => new Set());
  live.points.unit.forEach((unit, index) => held[unit].add(live.images[live.points.image[index]]));
  return live.units.map((unit, index) => ({...unit, fields: [...held[index]]})).filter(({fields}) => fields.length);
}
/** The screen asks for the figure first, and with a second question for the small figures beside it: whether `asked` is the second
 * one to the question `before`. */
export function besideIt(before, asked) {
  const about = ({measures, ...rest}) => JSON.stringify([rest, measures[0].p_from]), own = ({selection}) => JSON.stringify(selection);
  return !!before && about(before) === about(asked) && !asked.measures.some(measure => own(measure) === own(before.measures[0]));
}
/** What the figure stands on: `asked` and `answer` of the live comparison it was drawn from, the measured regions of every image, and the
 * lines beside it. `images`: as fields() gives them, without those that were taken out. */
export function figureOf({asked, answer}, tables, images, lines) {
  const [live] = answer.comparisons.map(own => typeof own === "object" ? own : null), {selection} = asked.measures[0];
  // Without a group every image stands by itself, and nothing is claimed about groups.
  const units = live && answer.groups.some(({group_id: group, level_id: level}) => group || level) ? placesIn(live).map(({condition, unit, pair, compared, fields}) => ({group: condition, unit: pair ?? unit, paired: !!pair, counted: compared, fields})) : [];
  const fields = units.length ? units.flatMap(unit => unit.fields) : live?.images ?? [], nuclei = {};
  for (const id of fields) if (tables[id]) nuclei[id] = {colour: tables[id].region_set.defining_channel_id, count: new Set(tables[id].rows.map(row => row.region_id)).size};
  return {measure: METRICS[selection.metric] ?? selection.metric, colour: selection.channel_id ?? selection.positivity?.channel_id ?? null, units, fields, nuclei, beside: lines.map(text => lineOf(text, {asked, answer, live, images}))};
}

export async function openScreen(page, {origin, invitation, act, until = Infinity}) {
  const main = page.getByRole("main"), figure = page.getByRole("region", {name: FIGURE, exact: true}), images = page.getByRole("region", {name: "画像", exact: true});
  const seen = async locator => await locator.count() > 0 && await locator.first().isVisible();
  let api = "", shown = null;
  const waiting = new Set(), over = request => waiting.delete(request), imports = new Set(), made = new Set(), out = new Set();
  page.on("request", request => {const url = new URL(request.url());if (url.pathname.startsWith("/v1/")) {api = url.origin;waiting.add(request);}});
  page.on("requestfailed", over);
  page.on("requestfinished", async request => {
    const {pathname} = new URL(request.url());
    try {
      if (pathname.endsWith("/live-comparison") && !besideIt(shown?.asked, request.postDataJSON())) shown = {asked: request.postDataJSON(), answer: await (await request.response()).json()};
      if (request.method() === "POST" && pathname.endsWith("/imports")) imports.add(`${pathname}/${(await (await request.response()).json()).id}`);
    } finally {over(request);}
  });
  const read = async path => {const answer = await page.request.get(`${api}${path}`);return answer.ok() ? answer.json() : null;};
  const workspace = () => {const id = new URL(page.url()).searchParams.get("id");if (id && id !== "new") made.add(id);return id === "new" ? null : id;};

  /** At rest: no request open, no job left, and no word of progress. */
  const working = async () => waiting.size > 0 || (await page.getByRole("status").allInnerTexts()).some(text => /中$|中：|残り|探している|^開いている/.test(text.trim()))
    || !!workspace() && (await read(`/v1/workspaces/${workspace()}/jobs`) ?? []).some(job => ["queued", "running"].includes(job.state));
  const settle = async () => {
    for (let calm = 0; calm < 4; calm = await working() ? 0 : calm + 1) {
      if (Date.now() > until) throw new NeverAtRest();
      await page.waitForTimeout(400);
    }
  };

  const start = page.getByRole("button", {name: "フォルダーを選ぶ", exact: true}), code = page.getByLabel(/招待コード/).first();
  await page.goto(`${origin}/workspace?view=flow&id=new`);
  await code.or(start).first().waitFor({timeout: 120_000});
  if (await seen(code)) {await code.fill(invitation ?? "");await page.keyboard.press("Enter");}
  await start.waitFor({timeout: 60_000}).catch(async () => {throw new Error(await seen(code) ? "The invitation was not accepted: give a new one with --invitation" : "The screen did not open");});
  await page.waitForTimeout(500);

  const pictures = images.locator("[data-image]"), picture = id => images.locator(`[data-image="${id}"]`);
  /** The menu of the ticked images, or of the open one. */
  async function give(menu, name) {
    await act("press", menu, () => images.getByRole("button", {name: menu, exact: true}).click());
    const known = images.getByRole("menuitemradio", {name, exact: true});
    if (await known.count()) await act("press", name, () => known.click());
    else await act("type", name, async () => {const box = images.locator("[role=menu] input");await box.fill(name);await box.press("Enter");});
    await page.waitForTimeout(300);
  }
  /** Ticks images as they stand: the first and, with the shift key, the last of those that stand together. */
  async function tick(ids) {
    const order = await pictures.evaluateAll(all => all.map(own => own.dataset.image)), wanted = order.flatMap((id, at) => ids.includes(id) ? [at] : []);
    for (let at = 0; at < wanted.length;) {
      let last = at;while (wanted[last + 1] === wanted[last] + 1) last += 1;
      const box = index => picture(order[wanted[index]]).getByRole("checkbox");
      await picture(order[wanted[at]]).hover();await act("press", "画像を選ぶ", () => box(at).click());
      if (last > at) {await picture(order[wanted[last]]).hover();await act("press", "ここまで選ぶ", () => box(last).click({modifiers: ["Shift"]}));}
      at = last + 1;
    }
  }

  const design = async () => {const id = workspace();return id ? (await read(`/v1/workspaces/${id}/analysis-spec`))?.spec?.experiment ?? null : null;};

  const screen = {
    /** Images are told apart by where they stand and what they show, also when their names are the same. */
    tellsApart: true,
    async choose(paths, folder) {
      await act("choose", folder ? "フォルダー" : "ファイル", () => page.locator("input[type=file]").nth(folder ? 1 : 0).setInputFiles(folder ?? paths));
      await page.waitForTimeout(1500);
    },
    /** What the screen shows now. `left`: the files that gave no image, and the pictures that were set aside. */
    async look() {
      await settle();
      const views = (await Promise.all([...imports].map(read))).filter(Boolean);
      const left = views.flatMap(view => [...view.without_picture.flatMap(({reason, files}) => files.map(name => ({name, picture: null, why: reason}))),
        ...view.aside.filter(({used}) => !used).map(({path, picture, reason}) => ({name: path, picture, why: reason}))]);
      if (await seen(main.getByText("核が写っている画像を選ぶと、測り始める"))) return {now: "nuclear", left};
      if (await seen(figure.getByRole("img"))) return {now: "figure", left};
      return {now: "quiet", left, says: [...await page.getByRole("alert").allInnerTexts(), ...await seen(figure) ? [await figure.innerText()] : []].join(" ").replace(/\s+/g, " ").trim() || "図が出ない"};
    },
    nuclear: name => act("press", `核の画像 ${name ?? "なし"}`, () => images.locator("button").filter({hasText: name ?? "なし"}).last().click()),
    /** The images as the product divides them, also those that were left out. */
    async fields() {
      const id = workspace(), all = id ? await read(`/v1/workspaces/${id}/region-fields`) ?? [] : [], experiment = await design();
      return all.map(({id: own, display_name: name, image_info: {reading, channels, channel_arrays: kept}}) => {
        const put = experiment?.fields?.[own], files = reading.sources.map(source => source.sha256), one = files.length === 1;
        const label = (kind, item) => experiment?.[kind]?.find(({id: known}) => known === item)?.label ?? null, level = experiment?.second?.levels.find(({id: known}) => known === put?.level_id)?.label;
        // The file of a colour: the only one, or the one whose name holds what the colour is called there.
        const from = (colour, index) => {
          const called = colour?.name?.toLowerCase();
          return (!one && (reading.sources.find(source => called && source.path.split("/").at(-1).toLowerCase().includes(called)) ?? reading.sources[index]) || reading.sources[0]).sha256;
        };
        return {id: own, name: name ?? "", files, position: reading.of > 1 ? {name: reading.position, number: reading.number, of: reading.of} : null,
          colours: channels.map((channel, index) => {
            const colour = reading.colours.find(({channel_id}) => channel_id === channel.channel_id);
            // Colours of several files are numbered anew. Which of red, green and blue such a file showed is then known by its values alone.
            return {id: channel.channel_id, label: experiment?.stains?.[channel.channel_id] || channel.stain || channel.label, file: from(colour, index),
              at: reading.exported === "largest" || !one && reading.exported ? null : one ? colour?.number ?? index : 0, values: kept?.[channel.channel_id]?.sha256 ?? null};
          }),
          // As the figure writes it: the level of a further difference first.
          group: put?.group_id ? [level, label("groups", put.group_id)].filter(Boolean).join(" · ") : null, run: put?.unit_id ? label("units", put.unit_id) : null};
      });
    },
    /** Puts what is not right yet into its group and its run or animal. Where the images differ in two things, the menu gives one
     * of them, and the other one, the level, stays. */
    async place(wanted) {
      const {second = null, fields: places = {}} = await design() ?? {}, plain = name => words(name).join(" "), changes = [["groups", new Map()], ["units", new Map()]];
      const put = (own, name, id) => own.set(name, [...own.get(name) ?? [], id]);
      for (const {id, group, levels, unit, right} of wanted) {
        const level = second?.levels.find(own => own.id === places[id]?.level_id)?.label ?? "", rest = second ? levels.filter(own => plain(own) !== plain(level)) : [group];
        if (!right.group && second && rest.length !== levels.length - 1) throw new Error(`the tool does not know how to move an image from the level 「${level}」 to another one`);
        if (!right.group) put(changes[0][1], rest.join(" "), id);
        if (!right.unit) put(changes[1][1], unit, id);
      }
      for (const [kind, own] of changes) for (const [name, ids] of own) {
        await tick(ids);
        await give(kind === "groups" ? "群を変える" : await images.getByRole("button", {name: /^(実験回|個体)を変える$/}).first().innerText(), name);
      }
      await settle();return true;
    },
    /** Pastes the researcher's own table. It is copied elsewhere, as Excel copies cells, and that is counted as well. */
    async paste(rows) {
      const cell = text => /[\t\n"]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text, copied = rows.map(row => row.map(cell).join("\t")).join("\r\n");
      await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
      await act("press", "表をコピーする", () => page.evaluate(own => navigator.clipboard.writeText(own), copied));
      await act("press", "表を貼る", () => page.keyboard.press("ControlOrMeta+V"));
      await page.waitForTimeout(500);await settle();
      return seen(images.getByText(/^表から分けた：/));
    },
    /** Takes images out of the figure: a mask or an overlay that was taken for one. */
    async takeOut(ids) {await tick(ids);await act("press", "外す", () => images.getByRole("button", {name: "外す", exact: true}).first().click());await settle();for (const id of ids) out.add(id);},
    /** Makes one image of several that hold a colour each, and of all others that are named alike. False when the screen does not offer it. */
    async join(ids) {
      await tick(ids);
      const button = images.getByRole("button", {name: /^1 つの視野にまとめる/});
      if (!await seen(button)) return false;
      await act("press", "1 つの視野にまとめる", () => button.first().click());await settle();return true;
    },
    /** Finds the nuclei in another colour. */
    async nucleiIn(colour) {
      await act("press", "核の色", () => images.getByRole("button", {name: /^核の色：/}).click());
      await act("press", colour.label, () => images.getByRole("menuitemradio", {name: colour.label, exact: true}).click());await settle();
    },
    offers: want => want in TITLES,
    async measure(want, colour) {
      const own = figure.getByRole("button").filter({hasText: TITLES[want](colour?.label)});
      if (!await own.count()) return false;
      await act("press", TITLES[want](colour?.label), () => own.first().click());await settle();return true;
    },
    /** What the figure on the screen stands on, and the lines beside it. */
    async figure() {
      const revision = new Map(shown.asked.images.map(image => [image.field_id, image.revision_id])), tables = {};
      for (const [field, own] of revision) tables[field] = (await read(`/v1/revisions/${own}/region-result?field_id=${field}`))?.report?.field_tables?.[field];
      // Every visible line of text beside it, but for controls, tables (unless they say why there is no p value), folded parts, what is drawn, and the words of progress.
      const lines = await figure.evaluate(root => {
        const no = "button, input, table, svg, h2, h3, summary, details:not([open]), [role=img], [role=status], [role=menu], [aria-label='陽性の境目']";
        return [...new Set([...root.querySelectorAll("*")].filter(line => line.getClientRects().length && (!line.closest(no) || line.closest("table") && /なので p 値なし/.test(line.textContent) && !line.querySelector("*")) && [...line.childNodes].some(node => node.nodeType === Node.TEXT_NODE && node.textContent.trim()))
          .map(line => [...line.childNodes].filter(node => node.nodeType === Node.TEXT_NODE).map(node => node.textContent).join("").trim()))];
      });
      return figureOf(shown, tables, (await screen.fields()).filter(({id}) => !out.has(id)), lines);
    },
    /** Deletes the workspaces of this experiment: a measurement leaves nothing in the product. */
    async leave() {workspace();for (const id of made) await page.request.delete(`${api}/v1/workspaces/${id}`, {headers: {origin, "x-cytellect-request": "1"}});},
  };
  return screen;
}
