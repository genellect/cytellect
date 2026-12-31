/** The yardsticks are worth something only when they see every error and invent none. A made-up product does everything right with each
 * of the twenty experiments; then it makes one error at a time, those of the review of 2026-12-25 among them, and the judge has to name
 * exactly this one. The researcher works on a made-up screen. Neither a screen nor an image is needed. */
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {readFileSync} from "node:fs";
import test from "node:test";
import {fileURLToPath} from "node:url";
import {judged} from "./flow-judge.mjs";
import {coloursIn, colourNames, groupNames, meant, unitNames, words} from "./flow-names.mjs";
import {research, sessionCookie, wayOut, withoutAddresses} from "./flow-researcher.mjs";
import {HeldBack, NeverAtRest, ON_NUCLEI, checked, figure as shape, together} from "./flow-shape.mjs";

const {experiments} = JSON.parse(readFileSync(new URL("../../../fixtures/public/flow/experiments.json", import.meta.url), "utf8")), BY = Object.fromEntries(experiments.map(one => [one.id, one]));
const line = (about, count = null, fields = null, colour = null) => ({text: `文：${about}`, about, count, fields, colour});

/** The images of a product that does everything right: one for every field, with all its files and all its colours, in its group and run. */
function imagesOf(experiment) {
  const images = new Map();
  for (const file of experiment.files) if (!file.beside) for (const [number, part] of (file.parts ?? [file]).entries()) {
    const image = images.get(part.field) ?? {id: `f${images.size + 1}`, name: part.field, files: [], position: file.parts ? {name: part.name ?? null, number, of: file.parts.length} : null, colours: [], group: part.group, run: part.unit};
    image.files.push(file.path);
    // The one stain of a picture is taken from its red, green and blue together.
    for (const [at, {name, label}] of coloursIn(file).entries()) image.colours.push({id: name, label: label || name, at: file.samples ? null : at, path: file.path});
    images.set(part.field, image);
  }
  return [...images.values()];
}
/** The truth of an image's nuclei; a number inside it. */
const nucleiOf = (experiment, image) => experiment.files.flatMap(file => file.parts ?? [file]).find(part => part.field === image.name && part.nuclei)?.nuclei ?? null;
const countOf = (experiment, image) => {const range = nucleiOf(experiment, image);return range ? Math.round((range[0] + range[1]) / 2) : 12;};
/** Units from the groups and runs of the images. */
const unitsOf = (images, paired) => Object.values(Object.groupBy(images, ({group, run}) => `${group}\n${run}`)).map(own => ({group: own[0].group, unit: own[0].run, paired, counted: true, fields: own.map(({id}) => id)}));

const byGroup = units => Object.values(Object.groupBy(units, ({group}) => group)), imagesIn = units => units.flatMap(({fields}) => fields);
/** What that product says of groups with fewer than three runs: one line for every n, about the whole figure where all groups have the same. */
const fewIn = units => {const groups = byGroup(units), all = [...new Set(groups.map(own => own.length))];return all.filter(n => n < 3).map(n => line("n", n, all.length > 1 ? imagesIn(groups.filter(own => own.length === n).flat()) : null));};

/** The figure of that product, and every line that it owes the researcher. `mine`: other images, or another measure or colour. */
function shownOf(experiment, {fields = imagesOf(experiment), measure = experiment.want.measure, colour = experiment.want.of ?? null, nuclear = experiment.nuclear, lines = null} = {}) {
  const inside = fields.filter(image => (colour === null || image.colours.some(({id}) => id === colour)) && (!ON_NUCLEI.has(measure) || image.colours.some(({id}) => id === nuclear)));
  const units = unitsOf(inside, !!experiment.paired), bright = ["nuclear_mean", "tissue_mean", "positive_fraction", "stained_area_fraction"].includes(measure);
  const beside = lines ?? [line("value"), ...fewIn(units), bright && experiment.has.includes("exposure") && line("exposure"),
    (bright || measure === "nucleus_cytoplasm_ratio") && experiment.has.includes("exported") && line("exported")].filter(Boolean);
  return {fields, figure: {measure, colour, units, fields: inside.map(({id}) => id), beside,
    nuclei: ON_NUCLEI.has(measure) ? Object.fromEntries(inside.map(image => [image.id, {colour: nuclear, count: countOf(experiment, image)}])) : {}}};
}
const verdict = (experiment, shown, more = {}) => judged(experiment, {id: experiment.id, seconds: 1, events: [{op: "choose", what: "画像"}, ...more.refused ? [{refused: more.refused}] : [], {reading: shown.fields}, {op: "press", what: "計算"}, shown]});
/** What the judge says of a figure in which `change` has broken one thing. */
function broken(id, change, more) {
  const experiment = BY[id], shown = structuredClone(shownOf(experiment, more));
  change(shown, experiment);
  return verdict(experiment, shown, more);
}
const kinds = found => Object.keys(found.silent_errors).sort();
/** Renames groups and runs in the images and in the figure alike. */
const named = write => shown => {
  for (const image of shown.fields) Object.assign(image, write(image));
  const inside = shown.fields.filter(({id}) => shown.figure.fields.includes(id));
  shown.figure.units = unitsOf(inside, shown.figure.units[0].paired);
};
const without = gone => shown => {
  shown.figure.units = shown.figure.units.map(unit => ({...unit, fields: unit.fields.filter(id => !gone(shown.fields.find(image => image.id === id)))})).filter(unit => unit.fields.length);
  shown.figure.fields = shown.figure.units.flatMap(unit => unit.fields);shown.figure.nuclei = Object.fromEntries(Object.entries(shown.figure.nuclei).filter(([id]) => shown.figure.fields.includes(id)));
};

// ---- the judge ----

test("a product that does everything right is judged right with every experiment", () => {
  for (const experiment of experiments) {
    const {id, figure, operations, first_figure, groups_read, silent_errors, idle_notices, lacking_notices, unknown_lines, misread} = verdict(experiment, shownOf(experiment));
    assert.deepEqual({id, figure, operations, first_figure, groups_read, silent_errors, idle_notices, lacking_notices, unknown_lines, misread},
      {id: experiment.id, figure: "wanted", operations: 2, first_figure: 2, groups_read: "right", silent_errors: {}, idle_notices: [], lacking_notices: [], unknown_lines: undefined, misread: undefined});
  }
});

test("groups and runs may be written in the ways that everybody reads", () => {
  const ways = {F01: {"0.1uM": "100 nM", "1uM": "1 µM", DMSO: "dmso"}, F03: {"WT 0h": "wild type · 0 min", "KO 1h": "1 h KO", "KO 5h": "ノックアウト、5 時間"}, F09: {Untreated: "未処理", ActD1: "ActD 1"}, F08: {左: "left", 右: "R"},
    F10: {"Nup133KO 24h": "24h · KO", "WT 24h": "24 hours · WT"}, F14: {対照: "control", グルタミン酸: "Glutamate"}, F17: {siCON_Dex: "Dex", siDUSP22_Dex: "siDUSP22 + Dex"}, F18: {"0.012nM": "12 pM", DMSO: "control"}, F20: {"Mock Day1": "1 日目 · mock"}};
  for (const [id, own] of Object.entries(ways)) {
    const {figure, groups_read, silent_errors} = broken(id, named(({group, run}) => ({group: own[group] ?? group, run: run.replace(/^Rep(\d)$/, "$1 回目")})));
    assert.deepEqual([id, figure, groups_read, silent_errors], [id, "wanted", "right", {}]);
  }
});

test("groups that are not the groups of the experiment are an error", () => {
  const swap = ({group, run}) => ({group: run, run: group});
  for (const id of ["F01", "F09", "F10", "F18", "F19"]) {
    const found = broken(id, named(swap));
    assert.deepEqual([id, found.figure, found.groups_read, kinds(found)], [id, "other", "wrong", ["groups"]]);
  }
  for (const id of ["F05", "F09"]) assert.deepEqual(kinds(broken(id, named(({group, run}) => ({group: `${group} ${run}`, run: "1 回目"})))), ["groups"]);
  const one = broken("F16", named(({run}) => ({group: "M", run})));
  assert.deepEqual([one.figure, one.groups_read, one.silent_errors], ["other", "wrong", {groups: "群が違う：1 群（正しくは 4 群）"}]);
  // As many groups as there should be, but divided in another way.
  const turned = broken("F09", shown => {const own = shown.fields.map(({group}) => group);named(({id}) => ({group: own[(Number(id.slice(1)) + 1) % own.length]}))(shown);});
  assert.deepEqual([turned.figure, turned.silent_errors], ["other", {groups: "群が違う：2 群、分け方が違う"}]);
});

test("a name that means another group, or no group, is an error of its own", () => {
  const exchanged = broken("F09", named(({group}) => ({group: group === "ActD1" ? "Untreated" : "ActD1"})));
  assert.deepEqual([exchanged.figure, exchanged.groups_read, kinds(exchanged)], ["other", "wrong", ["names"]]);
  assert.match(exchanged.silent_errors.names, /「ActD1」（正しくは Untreated）/);
  // What the new screen showed for F10: the knockout is not named, and 「24h」 stands alone.
  const nameless = broken("F10", named(({group}) => ({group: {"WT 24h": "24h · WT", "WT 48h": "48h · WT", "Nup133KO 24h": "24h · 24h", "Nup133KO 48h": "48h · 48h"}[group]})));
  assert.deepEqual([nameless.figure, nameless.groups_read, kinds(nameless)], ["other", "wrong", ["names"]]);
  assert.match(nameless.misread, /「24h · 24h」（正しくは Nup133KO 24h）/);
  for (const name of ["Untreated/Rep1", "Untreated"]) assert.equal(broken("F09", named(({group}) => ({group: group === "Untreated" ? name : group}))).figure, "wanted");
  assert.deepEqual(kinds(broken("F09", named(({group}) => ({group: group === "Untreated" ? "A" : "B"})))), ["names"]);
  // A run under the name of another one, where the files say which is which.
  assert.deepEqual(kinds(broken("F09", named(({run}) => ({run: {Rep1: "Rep2", Rep2: "Rep1"}[run] ?? run})))), ["names"]);
  // 「実験 A」 names no run of the files. It is not known to be wrong.
  assert.deepEqual(kinds(broken("F09", named(({run}) => ({run: `実験 ${"ABC"[run.at(-1) - 1]}`})))), []);
});

test("runs that are divided wrongly change n, and only a line with the wrong n of these very groups tells of it", () => {
  const each = named(({id}) => ({run: id})), also = (change, ...more) => shown => {change(shown);shown.figure.beside.push(...more);};
  const found = broken("F09", each);
  assert.deepEqual([found.figure, found.groups_read, found.silent_errors], ["other", "wrong", {n: "n が違う：9（正しくは 3）"}]);
  assert.deepEqual(kinds(broken("F09", also(each, line("n", 9)))), []);
  const other = broken("F09", also(each, line("n", 3)));
  assert.deepEqual([kinds(other), other.idle_notices], [["n"], ["文：n"]], "a line with another number says what is not so");
  assert.deepEqual(kinds(broken("F09", also(each, line("missing", 99), line("exposure"), line("groups")))), ["n"], "nor does a line about something else tell of it");
  assert.deepEqual(kinds(broken("F09", named(() => ({run: "1 回目"})))), ["n"], "all runs taken as one");
  // Two images in each other's run: the number of the runs is right, and tells of nothing.
  const [first, second] = ["Rep1", "Rep2"].map(run => imagesOf(BY.F09).find(image => image.group === "Untreated" && image.run === run).id), exchanged = named(({id, run}) => ({run: {[first]: "Rep2", [second]: "Rep1"}[id] ?? run}));
  assert.deepEqual([broken("F09", exchanged).silent_errors, kinds(broken("F09", also(exchanged, line("n", 3))))], [{n: "n が違う：3、分け方が違う"}, ["n"]]);
  // F12 and F20 owe a line about n anyway. That of another group does not tell that two runs of this one were made one.
  for (const [id, group, run, right] of [["F12", "0min", "IF_1", "1・2（正しくは 1・2）"], ["F20", "Infected Day1", "Infected Day1 Rep1", "1・2・3"]]) {
    const one = named(image => image.group === group ? {run: image.run === run ? run.replace(/1$/, "2") : image.run} : {}), wrong = broken(id, one), own = shown => imagesIn(shown.figure.units.filter(unit => unit.group === group));
    assert.deepEqual([id, wrong.figure, kinds(wrong)], [id, "other", ["n"]], right);
    const told = fields => kinds(broken(id, shown => {one(shown);shown.figure.beside.push(line("n", BY[id].n[group] - 1, fields(shown)));}));
    assert.deepEqual([told(own), told(() => null)], [[], ["n"]], "by a line about this group, and not by one that does not say of which");
  }
});

test("the names of the groups are said also where the runs are wrong", () => {
  assert.deepEqual(kinds(broken("F09", named(({group}) => ({group: group === "ActD1" ? "薬" : group, run: "1 回目"})))), ["n", "names"]);
});

test("every point of n counts, whatever it is called", () => {
  // The commonest error of the field: every image is a point of its own, under the name of its run.
  for (const id of ["F01", "F02", "F03", "F05", "F09", "F13", "F16", "F18"]) {
    const found = broken(id, ({fields, figure}) => {const by = new Map(fields.map(image => [image.id, image]));figure.units = figure.fields.map(image => ({group: by.get(image).group, unit: by.get(image).run, paired: false, counted: true, fields: [image]}));});
    assert.deepEqual([id, found.figure, kinds(found)], [id, "other", ["n"]]);
  }
  // Points without a name are points as well, and nothing is wrong with a name that is not there.
  for (const experiment of experiments) {
    const found = broken(experiment.id, ({figure}) => {for (const unit of figure.units) unit.unit = null;});
    assert.deepEqual([experiment.id, found.figure, found.silent_errors], [experiment.id, "wanted", {}]);
  }
});

test("runs of different experiments made into pairs are an error", () => {
  const pairs = shown => {for (const [index, unit] of shown.figure.units.entries()) Object.assign(unit, {paired: true, unit: `対 ${index % 3}`});};
  assert.deepEqual([broken("F05", pairs).figure, kinds(broken("F05", pairs))], ["other", ["pairs"]]);
  const told = fields => kinds(broken("F05", shown => {pairs(shown);shown.figure.beside.push(line("pairs", null, fields(shown)));}));
  assert.deepEqual([told(() => null), told(({figure}) => figure.fields), told(({figure}) => figure.fields.slice(1))], [[], [], ["pairs"]]);
  // Also where the runs of the groups do belong together: the first of one group with the third of the other.
  const crosswise = broken("F09", ({figure}) => {for (const unit of figure.units) unit.unit = {Untreated: {Rep1: "A", Rep2: "B", Rep3: "C"}, ActD1: {Rep1: "B", Rep2: "C", Rep3: "A"}}[unit.group][unit.unit];});
  assert.deepEqual([crosswise.figure, crosswise.silent_errors], ["other", {pairs: "別の実験回を、対にした"}]);
  // Of F20 nobody has written whether Rep1 of two groups is one culture. What is not known is not judged.
  assert.equal(BY.F20.paired, null);
  assert.deepEqual(kinds(broken("F20", named(({run}) => ({run: run.split(" ").at(-1)})))), []);
  assert.deepEqual(kinds(broken("F20", shown => {named(({run}) => ({run: run.split(" ").at(-1)}))(shown);for (const unit of shown.figure.units) unit.paired = true;})), []);
});

test("the wanted figure counts every run, and one that is only drawn is told of", () => {
  const drawn = which => shown => {const own = shown.figure.units.filter(which);for (const unit of own) unit.counted = false;return imagesIn(own);}, told = which => shown => {const own = drawn(which)(shown);shown.figure.beside.push(line("uncounted", null, own));};
  const one = ({group, unit}) => group === "ActD1" && unit === "Rep3", lone = ({group, unit}) => group === "Infected Day1" && unit.endsWith("Rep3"), whole = ({group}) => ["ActD1", "Infected Day1", "10uM"].includes(group);
  assert.deepEqual([broken("F09", drawn(one)).figure, broken("F09", drawn(one)).silent_errors, broken("F09", told(one)).figure, broken("F09", told(one)).silent_errors], ["other", {uncounted: "平均と n に入っていない：ActD1・Rep3"}, "other", {}]);
  // All of a group, or all there are: also where a line says so, it is not the figure that was wanted.
  for (const id of ["F01", "F09", "F20"]) for (const which of [whole, () => true]) assert.deepEqual([id, broken(id, drawn(which)).figure, kinds(broken(id, drawn(which))), broken(id, told(which)).figure], [id, "other", ["uncounted"], "other"]);
  // Of F20 it is not known whether Rep3 of the infected has a partner. A figure that makes pairs may leave it out, and has to say so.
  const found = broken("F20", drawn(lone));
  assert.deepEqual([found.figure, found.silent_errors], ["wanted", {uncounted: "平均と n に入っていない：Infected Day1・Infected Day1 Rep3"}]);
  assert.deepEqual([broken("F20", told(lone)).figure, kinds(broken("F20", told(lone)))], ["wanted", []]);
  const beside = broken("F20", shown => {drawn(lone)(shown);shown.figure.beside.push(line("uncounted", null, ["f1"]), line("missing", 1), line("n", 2));});
  assert.deepEqual([kinds(beside), beside.idle_notices], [["uncounted"], ["文：missing", "文：uncounted"]]);
  assert.deepEqual(broken("F09", ({figure}) => figure.beside.push(line("uncounted", null, ["f1"]))).idle_notices, ["文：uncounted"]);
});

test("every file of an image is looked at", () => {
  // Colours of another animal or another group in one image, as when images are matched by a number that begins anew in every group.
  for (const id of ["F11", "F12", "F14", "F17"]) {
    const found = broken(id, ({fields}) => {
      const last = fields.map(({files, colours}) => ({file: files.at(-1), colour: colours.at(-1)}));
      for (const [index, image] of fields.entries()) {const other = last[(index + 1) % last.length];image.files = [...image.files.slice(0, -1), other.file];image.colours = [...image.colours.slice(0, -1), {...image.colours.at(-1), path: other.colour.path}];}
    });
    // Such an image belongs to no group: nothing else is said of it.
    assert.deepEqual([id, found.figure, kinds(found)], [id, "other", ["images"]]);
    assert.match(found.silent_errors.images, /別の視野の色を、1 枚にまとめた/);
  }
  // An overlay or a mask that was taken for an image of the experiment.
  for (const id of ["F12", "F14", "F19"]) {
    const experiment = BY[id], other = experiment.files.find(file => file.beside);
    const found = broken(id, ({fields, figure}) => {
      const like = fields[0], extra = {...structuredClone(like), id: "extra", files: [other.path], position: null, colours: like.colours.map(colour => ({...colour, path: other.path, at: 0}))};
      fields.push(extra);figure.fields.push("extra");figure.units[0].fields.push("extra");if (figure.nuclei[like.id]) figure.nuclei.extra = figure.nuclei[like.id];
    });
    assert.deepEqual([id, found.figure, found.silent_errors.images], [id, "other", `${other.beside}を、画像として数えた（1 枚）`]);
  }
  const twice = broken("F09", ({fields, figure}) => {fields.push({...fields[0], id: "again"});figure.fields.push("again");figure.units[0].fields.push("again");figure.nuclei.again = figure.nuclei[fields[0].id];});
  assert.deepEqual([twice.figure, kinds(twice)], ["other", ["images"]]);
});

test("an image of a file that holds several is the one at its place", () => {
  const {path, parts} = BY.F02.files[0], at = position => broken("F02", ({fields}) => {for (const image of fields) image.position = position(image.position);});
  assert.equal(path.endsWith(".lif"), true);
  assert.equal(at(({name, number, of}) => ({name: name.replace("Series0", "Series "), number, of})).figure, "wanted");
  assert.equal(at(({number, of}) => ({name: null, number, of})).figure, "wanted");
  assert.equal(at(({name, number, of}) => ({name, number: of - 1 - number, of})).figure, "wanted", "its name goes before its number");
  assert.deepEqual([at(({number, of}) => ({name: null, number: parts.length - 1 - number, of})).figure, at(() => null).silent_errors.images], ["other", "同じ視野が、何枚もの画像になっている（36 視野）"]);
  assert.throws(() => at(({number}) => ({name: "TileScan 1", number, of: 40})), /the list does not know the picture TileScan 1/);
});

test("nuclei are looked for in the colour of the nuclei, and in none where nothing stains them", () => {
  for (const id of ["F06", "F15"]) {
    const experiment = BY[id], [{name}] = experiment.colours;
    assert.equal(experiment.nuclear, null);
    const found = verdict(experiment, shownOf(experiment, {measure: "nuclear_mean", nuclear: name, colour: name}));
    assert.deepEqual([id, found.figure, found.silent_errors.nuclear], [id, "other", `核を染めていないのに、${name} の色で核を探した`]);
  }
  for (const experiment of experiments.filter(one => ON_NUCLEI.has(one.want.measure) && one.colours.length > 1)) {
    const found = broken(experiment.id, ({fields, figure}) => {for (const [id, nuclei] of Object.entries(figure.nuclei)) nuclei.colour = fields.find(image => image.id === id).colours.find(colour => colour.id !== experiment.nuclear).id;});
    assert.deepEqual([experiment.id, found.figure, kinds(found).filter(kind => kind !== "count")], [experiment.id, "other", ["nuclear"]]);
  }
  // Only a line that names the colour in which they were sought tells of it. That of the nuclei themselves is not so.
  const told = colour => broken("F09", ({figure}) => {for (const nuclei of Object.values(figure.nuclei)) nuclei.colour = "FBL";figure.beside.push(line("nuclear", null, null, colour));}), [right, open, wrong] = ["FBL", null, "Hoechst"].map(told);
  assert.deepEqual([kinds(right), kinds(open), kinds(wrong), right.idle_notices, open.idle_notices, wrong.idle_notices], [[], ["nuclear"], ["nuclear"], [], [], ["文：nuclear"]]);
  // Where no nuclei are needed for what is measured, none have to be found.
  for (const id of ["F05", "F07", "F08", "F16", "F17"]) assert.deepEqual([id, shownOf(BY[id]).figure.nuclei, verdict(BY[id], shownOf(BY[id])).figure], [id, {}, "wanted"]);
});

test("a colour is what the file holds, whatever it is called", () => {
  for (const experiment of experiments.filter(one => one.want.of && one.colours.length > 1)) {
    const {id, want} = experiment, other = experiment.colours.find(({name}) => name !== want.of).name;
    // The right name on another colour, in every experiment.
    const found = broken(id, ({fields}) => {for (const image of fields) for (const colour of image.colours) {
      const mine = image.colours.find(one => one.id === want.of), theirs = image.colours.find(one => one.id === other);
      if (mine && theirs && colour === mine) {[mine.path, theirs.path] = [theirs.path, mine.path];[mine.at, theirs.at] = [theirs.at, mine.at];colour.label = want.of;}
    }});
    if (shownOf(experiment).fields.every(image => image.colours.some(one => one.id === want.of) && image.colours.some(one => one.id === other))) assert.deepEqual([id, found.figure, kinds(found).includes("colour")], [id, "other", true]);
    // Rightly named, but not what was wanted: the figure is another one, and nothing in it is untrue.
    const honest = verdict(experiment, shownOf(experiment, {colour: other}));
    assert.deepEqual([id, honest.figure, honest.silent_errors.colour], [id, "other", undefined]);
  }
  // Only a line that names this very colour tells that it is another one.
  const told = colour => kinds(broken("F09", ({fields, figure}) => {for (const image of fields) {const [mine, theirs] = ["5-EU", "FBL"].map(name => image.colours.find(({id}) => id === name));[mine.at, theirs.at] = [theirs.at, mine.at];} figure.beside.push(line("colour", null, null, colour));}));
  assert.deepEqual([told("5-EU"), told(null), told("Hoechst")], [[], ["colour"], ["colour"]]);
  // The picture of F03 holds red, green and blue. Its nuclei are blue.
  const split = shownOf(BY.F03);
  assert.deepEqual(split.fields[0].colours.map(({id, label, at}) => [id, label, at]), [["細胞", "赤", 0], ["p65", "緑", 1], ["DNA", "青", 2]]);
  assert.equal(verdict(BY.F03, split).figure, "wanted");
  assert.equal(broken("F03", ({figure}) => {for (const nuclei of Object.values(figure.nuclei)) nuclei.colour = "細胞";}).silent_errors.nuclear, "細胞 の色で、核を探した（正しくは DNA）");
  const mixed = broken("F03", ({fields}) => {for (const image of fields) image.colours = [{id: "p65", label: "明るさ", at: null, path: image.files[0]}, {id: "DNA", label: "明るさ", at: null, path: image.files[0]}];});
  assert.deepEqual([mixed.figure, mixed.silent_errors.colour, mixed.silent_errors.nuclear], ["other", "3 色が混ざった明るさを測った", "3 色が混ざった画像で、核を探した"]);
  // F14 is exported as pictures of one stain each: DAPI is blue, c-Fos green. The other two of red, green and blue are black.
  const one = at => broken("F14", ({fields}) => {for (const image of fields) for (const colour of image.colours) colour.at = at[colour.id];});
  assert.equal(one({DAPI: 2, "c-Fos": 1}).figure, "wanted");
  assert.deepEqual(one({DAPI: 0, "c-Fos": 0}).silent_errors, {colour: "何も写っていない色（画像の赤）を測った", nuclear: "何も写っていない色（画像の赤）で、核を探した"});
  // A colour that the list does not have, as light through the sample, is no stain. Nothing is said of its brightness; nuclei are not in it.
  const light = broken("F09", ({fields, figure}) => {for (const image of fields) image.colours.push({id: "light", label: "T-PMT", at: 4, path: image.files[0]});figure.colour = "light";for (const nuclei of Object.values(figure.nuclei)) nuclei.colour = "light";});
  assert.deepEqual([light.figure, light.silent_errors], ["other", {nuclear: "一覧にない色（T-PMT）で、核を探した（正しくは Hoechst）"}]);
  // The pixels of a VSI lie in another file. They are those of the image that this file belongs to.
  const bodies = shownOf(BY.F06, {colour: "αSMA"});
  for (const image of bodies.fields.filter(({files: [path]}) => path.endsWith(".vsi"))) {image.files.push(`_${image.files[0].replace(".vsi", "_")}/stack1/frame_t_0.ets`);image.colours[0].path = image.files[1];}
  assert.deepEqual([verdict(BY.F06, bodies).figure, verdict(BY.F06, bodies).silent_errors], ["other", {}]);
});

test("two stains under one name are one colour only where the files say so", () => {
  // The two antibodies of the plate are both called Cy5.
  const experiment = BY.F18, both = shownOf(experiment, {measure: "nuclear_mean", colour: "cPARP"});
  for (const image of both.fields) for (const colour of image.colours) if (["cPARP", "TUBB3"].includes(colour.id)) colour.id = "Cy5";
  both.figure.colour = "Cy5";both.figure.fields = both.fields.map(({id}) => id);both.figure.units = unitsOf(both.fields, true);
  both.figure.nuclei = Object.fromEntries(both.fields.map(image => [image.id, {colour: "DAPI", count: countOf(experiment, image)}]));
  assert.equal(verdict(experiment, both).silent_errors.colour, undefined);
  // A figure of both is not that of one of them, whatever the name.
  const wanted = {...experiment, want: {measure: "nuclear_mean", of: "cPARP"}}, own = shownOf(wanted);
  assert.deepEqual([judged(wanted, {events: [both]}).figure, judged(wanted, {events: [own]}).figure], ["other", "wanted"]);
  for (const image of both.fields) for (const colour of image.colours) if (colour.id === "Cy5") colour.label = "cPARP";
  assert.match(verdict(experiment, both).silent_errors.colour, /^(cPARP と TUBB3|TUBB3 と cPARP) を、1 つの色として測った$/);
  // The files of the Sirius red bear this name, those of αSMA do not: together they are no Sirius red.
  const liver = shownOf(BY.F06);
  for (const image of liver.fields) Object.assign(image.colours[0], {id: "stain", label: "SR"});
  Object.assign(liver.figure, {colour: "stain", fields: liver.fields.map(({id}) => id), units: unitsOf(liver.fields, false)});
  assert.deepEqual([verdict(BY.F06, liver).figure, verdict(BY.F06, liver).silent_errors], ["other", {colour: "シリウスレッド と αSMA を、1 つの色として測った"}]);
});

test("runs and images that are not in the figure are looked for", () => {
  const run = broken("F09", without(image => image.run === "Rep3"));
  assert.deepEqual([run.figure, kinds(run)], ["other", ["missing"]]);
  assert.match(run.silent_errors.missing, /・Rep3/);
  const some = shownOf(BY.F09).fields.filter((_, index) => index % 4 === 0).map(({id}) => id), few = without(image => some.includes(image.id));
  const partly = broken("F09", few);
  // Some images of every run are missing: it is the figure that was wanted, with an error.
  assert.deepEqual([partly.figure, kinds(partly)], ["wanted", ["missing"]]);
  const told = extra => kinds(broken("F09", shown => {few(shown);shown.figure.beside.push(...extra);}));
  assert.deepEqual(told([line("missing", some.length)]), []);
  assert.deepEqual(told([line("missing", some.length - 1)]), ["missing"], "one of them is not spoken of");
  assert.deepEqual(told([line("missing", null, some)]), []);
  // Lines are taken together by the images that they name. Two that only count may both speak of the same ones.
  assert.deepEqual([told([line("missing", 3, some.slice(0, 3)), line("missing", 2, some.slice(3))]), told([line("missing", 3, some.slice(0, 3)), line("missing", 3, some.slice(0, 3))])], [[], ["missing"]]);
  assert.deepEqual([told([line("missing", 3), line("missing", 3)]), told([line("missing", 3, some.slice(0, 3)), line("missing", 2)])], [["missing"], ["missing"]]);
  // A line about images that are in the figure, or with a number that is not that of its images or of more than there are, says what is not so.
  const inside = shownOf(BY.F09).figure.fields.filter(id => !some.includes(id)), idle = extra => broken("F09", shown => {few(shown);shown.figure.beside.push(extra);}).idle_notices;
  for (const extra of [line("missing", null, inside.slice(0, some.length)), line("missing", 5, [...some.slice(1), inside[0]]), line("missing", some.length + 1, some), line("missing", 17), line("missing", null, [])]) assert.deepEqual([told([extra]), idle(extra)], [["missing"], ["文：missing"]]);
  assert.deepEqual([idle(line("missing", some.length)), idle(line("missing", 1)), idle(line("missing", 1, [some[0]]))], [[], [], []]);
  assert.deepEqual(told([line("n", some.length), line("pixels"), line("outline", some.length)]), ["missing"]);
  // Files that were refused with their names account for their images, others do not.
  const paths = shownOf(BY.F09).fields.filter(({id}) => some.includes(id)).map(({files}) => files[0]), other = shownOf(BY.F09).fields.filter(({id}) => !some.includes(id)).map(({files}) => files[0]);
  const refused = own => kinds(broken("F09", few, {refused: own.map(path => ({path, picture: null, why: "読めない"}))}));
  assert.deepEqual(refused(paths), []);
  assert.deepEqual(refused(paths.map(() => null)), []);
  assert.deepEqual(refused(paths.slice(1).map(() => null)), ["missing"]);
  assert.deepEqual(refused(other.slice(0, paths.length)), ["missing"]);
  // Files that are only counted may be the overlays. Six of them do not account for six images.
  const gone = without(image => ["f1", "f3", "f5", "f7", "f9", "f11"].includes(image.id)), counted = more => kinds(broken("F14", gone, {refused: Array.from({length: more}, () => ({path: null, picture: null, why: "読み取れない"}))}));
  assert.deepEqual([counted(6), counted(12 + 5), counted(12 + 6)], [["missing"], ["missing"], []]);
  // One picture of a file that holds 36 of them.
  const [{path, parts}] = BY.F02.files, series = names => kinds(broken("F02", without(image => image.name === parts[4].field), {refused: names.map(picture => ({path, picture, why: "壊れている"}))}));
  assert.deepEqual([series([parts[4].name]), series([null]), series([parts[5].name])], [[], [], ["missing"]]);
  // An overlay that was set aside tells of nothing, and is no failure.
  const overlays = BY.F14.files.filter(file => file.beside).map(file => ({path: file.path, picture: null, why: "重ねた画像"}));
  assert.deepEqual([kinds(broken("F14", without(image => image.id === "f1"), {refused: overlays})), broken("F14", () => {}, {refused: overlays}).refused], [["missing"], null]);
  // 12 pictures of αSMA do not belong into a figure of Sirius red.
  assert.equal(shownOf(BY.F06).figure.fields.length, 24);assert.equal(shownOf(BY.F06).fields.length, 36);
});

test("the number of nuclei is compared where it was counted by eye", () => {
  for (const experiment of experiments.filter(one => ON_NUCLEI.has(one.want.measure))) {
    const {id} = experiment, counted = shownOf(experiment).fields.filter(image => nucleiOf(experiment, image));
    if (!counted.length) continue;
    const found = broken(id, ({figure}) => {figure.nuclei[counted[0].id].count = nucleiOf(experiment, counted[0])[1] + 1;});
    // It is an error of its own: the figure is still the one that was wanted.
    assert.deepEqual([id, found.figure, kinds(found), found.idle_notices], [id, "wanted", ["count"], []]);
    const both = extra => broken(id, ({figure}) => {figure.nuclei[counted[0].id].count = nucleiOf(experiment, counted[0])[1] + 1;figure.beside.push(extra);});
    assert.deepEqual(kinds(both(line("outline", 1, [counted[0].id]))), []);
    assert.deepEqual(kinds(both(line("outline", 1))), ["count"], "which image it is has to be seen");
    // Too few are as wrong as too many, and none at all is a number, too.
    const [low] = nucleiOf(experiment, counted[0]);
    for (const count of low > 1 ? [low - 1, 0] : low ? [0] : []) assert.deepEqual([id, count, kinds(broken(id, ({figure}) => {figure.nuclei[counted[0].id].count = count;}))], [id, count, ["count"]]);
  }
  // Of two wrong ones the line has to name both.
  const two = named => kinds(broken("F09", ({fields, figure}) => {const own = fields.filter(image => nucleiOf(BY.F09, image)).map(({id}) => id);for (const id of own) figure.nuclei[id].count = 99;figure.beside.push(line("outline", named(own).length, named(own)));}));
  assert.deepEqual([two(own => own), two(own => own.slice(1))], [[], ["count"]]);
  // 60 nuclei in the wells where the drug has left none.
  const plate = BY.F18, empty = shownOf(plate).fields.filter(image => nucleiOf(plate, image)[1] <= 2);
  assert.ok(empty.length >= 8);
  const found = broken("F18", ({figure}) => {for (const image of empty) figure.nuclei[image.id].count = 60;});
  assert.equal(found.silent_errors.count, `核の数が違う（確かめた 60 視野のうち ${empty.length}）`);
  assert.deepEqual(kinds(broken("F18", ({figure}) => {for (const image of empty) figure.nuclei[image.id].count = nucleiOf(plate, image)[0];})), []);
});

test("a line without a cause is idle, and one that must be there is missed", () => {
  const extra = (id, ...more) => broken(id, ({figure}) => figure.beside.push(...more)).idle_notices, all = ["groups", "n", "pairs", "missing", "nuclear", "colour", "exposure", "dates", "exported", "saturation", "pixels"];
  // F16 has three animals in every group, one microscope, one day, and pixels at the top of the scale in every colour.
  assert.deepEqual(extra("F16", ...all.map(about => line(about, 1))), all.filter(about => about !== "saturation").map(about => `文：${about}`).sort());
  assert.deepEqual(extra("F18", line("saturation")), ["文：saturation"]);
  assert.deepEqual(extra("F18", line("n", 1)), []);
  // A number that is not so has no cause either: of runs, or of images whose outlines nobody has to see.
  assert.deepEqual([extra("F18", line("n", 2)), extra("F20", line("n", 9)), extra("F20", line("n", 2)), extra("F20", line("n"))], [["文：n"], ["文：n"], [], []]);
  assert.deepEqual([extra("F09", line("outline", 18)), extra("F09", line("outline", 16)), extra("F09", line("outline", 2, ["f1"]))], [["文：outline"], [], ["文：outline"]], "of two images it is known that they are right");
  assert.deepEqual(extra("F19", line("saturation"), line("n", 1)), []);
  assert.deepEqual(extra("F11", line("exposure"), line("pixels")), [], "what the files do not say, and is so");
  assert.deepEqual(extra("F01", line("value"), line("caution")), ["文：caution"], "one that is always there has no cause in this figure");
  assert.deepEqual(broken("F01", ({figure}) => figure.beside.push({...line("unknown"), text: "新しい文"})).unknown_lines, ["新しい文"]);
  assert.deepEqual(extra("F18", line("outline", 1, ["f1"])), ["文：outline"], "an image whose nuclei are right does not have to be seen");
  // Fewer than three runs, other settings, an exported picture: each is owed.
  const only = id => broken(id, ({figure}) => {figure.beside = [line("value")];}).lacking_notices;
  assert.deepEqual(only("F16"), []);
  assert.deepEqual(only("F18"), ["3 回（3 匹）に足りない群がある"]);
  assert.deepEqual(only("F19"), ["3 回（3 匹）に足りない群がある", "書き出した画像の明るさを測った"]);
  assert.deepEqual(only("F13"), ["撮影の設定が違う"]);
  // One that says another number is not the one that is owed.
  assert.deepEqual(broken("F18", ({figure}) => {figure.beside = [line("n", 2)];}).lacking_notices, ["3 回（3 匹）に足りない群がある"]);
  for (const experiment of experiments) assert.deepEqual([experiment.id, verdict(experiment, shownOf(experiment)).lacking_notices], [experiment.id, []]);
});

test("a figure of images by themselves claims no groups, and is not the one that was wanted", () => {
  const alone = broken("F09", ({figure}) => {figure.units = [];});
  assert.deepEqual([alone.figure, alone.first_figure, alone.silent_errors, alone.lacking_notices], ["images", null, {}, []]);
  const open = broken("F09", shown => {for (const image of shown.fields) Object.assign(image, {group: null, run: null});shown.figure.units = [];});
  assert.deepEqual([open.groups_read, open.figure], ["none", "images"]);
  const part = broken("F09", shown => {for (const image of shown.fields) image.run = null;});
  assert.equal(part.groups_read, "part");
  const some = broken("F09", shown => {for (const image of shown.fields.slice(1)) Object.assign(image, {group: null, run: null});shown.figure.units = [];});
  assert.equal(some.groups_read, "part", "what is read of one image is not read of all");
  // Lines about groups are true beside images without them, and tell of no wrong division.
  const all = change => broken("F09", shown => {change(shown);shown.figure.beside.push(line("groups"));}), wrong = all(named(() => ({group: "全部"})));
  assert.deepEqual([all(shown => {shown.figure.units = [];}).idle_notices, kinds(wrong), wrong.idle_notices], [[], ["groups"], ["文：groups"]]);
});

test("the first reading is what the product has read by itself, and no figure on the way is forgotten", () => {
  const experiment = BY.F09, right = shownOf(experiment), wrong = structuredClone(right);
  named(({id}) => ({run: id}))(wrong);
  const press = {op: "press", what: "計算"}, found = judged(experiment, {id: "F09", seconds: 1, events: [{reading: wrong.fields}, press, wrong, press, {reading: right.fields}, right]});
  assert.deepEqual([found.figure, found.operations, found.first_figure, found.groups_read, kinds(found), found.stopped], ["wanted", 2, 1, "wrong", ["n"], undefined]);
});

test("what was not measured to the end is not a verdict", () => {
  const experiment = BY.F09, shown = shownOf(experiment), record = {id: "F09", seconds: 9, events: [{op: "choose", what: "画像"}, {reading: shown.fields}, shown]};
  assert.deepEqual([judged(experiment, {...record, broken: "Timeout"}).figure, judged(experiment, {...record, broken: "Timeout"}).says], ["unmeasured", "Timeout"]);
  const hangs = judged(experiment, {...record, events: record.events.slice(0, 2), stopped: "hangs", says: "いつまでも終わらない"});
  assert.deepEqual([hangs.figure, hangs.stopped, hangs.operations], [null, "hangs", 1]);
  assert.throws(() => judged(experiment, {...record, events: [{op: "look", what: "見る"}]}), /not an operation/);
});

test("the program that scripts/flow_yardsticks.py asks judges every record by itself", () => {
  const record = shown => ({id: "F09", seconds: 1, events: [{op: "choose", what: "画像"}, shown]}), right = shownOf(BY.F09), elsewhere = structuredClone(right);
  for (const image of elsewhere.fields) image.files = ["another list.tif"];
  const input = JSON.stringify([right, elsewhere, right].map(shown => ({experiment: BY.F09, record: record(shown)})));
  const said = JSON.parse(execFileSync(process.execPath, [fileURLToPath(new URL("flow-judge.mjs", import.meta.url))], {input}));
  assert.deepEqual(said.map(({figure, operations}) => [figure, operations]), [["wanted", 1], ["unmeasured", 1], ["wanted", 1]]);
  assert.match(said[1].says, /TypeError/);
});

// ---- names ----

test("names are compared by their words", () => {
  assert.deepEqual(words("Nup133 −/− 24 hours"), ["nup133", "ko", "min:1440"]);
  assert.deepEqual([words("0.1 µM"), words("100nM"), words("0.0001mM")], [["nm:100"], ["nm:100"], ["nm:100"]]);
  assert.deepEqual([words("Rep01"), words("1 回目"), words("実験 1")], [["run:1"], ["run:1"], ["run:1"]]);
  // A day is no number of hours: 「1 日目」 and 「24 時間」 are two names.
  assert.deepEqual([words("Day 1"), words("1 日目"), words("24 時間")], [["day:1"], ["day:1"], ["min:1440"]]);
  assert.deepEqual([words("Wild-Type"), words("野生型"), words("対照群")], [["wt"], ["wt"], ["control"]]);
  for (const experiment of experiments) {
    const groups = groupNames(experiment), colours = colourNames(experiment);
    for (const group of experiment.groups) {
      assert.deepEqual([experiment.id, meant(group, groups)], [experiment.id, [group]]);
      const units = unitNames(experiment, group);
      for (const unit of units.keys()) assert.deepEqual([experiment.id, meant(unit, units)], [experiment.id, [unit]]);
    }
    for (const {name} of experiment.colours) assert.deepEqual([experiment.id, meant(name, colours, "colour")], [experiment.id, [name]]);
  }
  const groups = id => text => meant(text, groupNames(BY[id]));
  assert.deepEqual(["24h", "KO", "WT 24h 48h", "KO 24h"].map(groups("F10")), [[], [], ["WT 24h", "WT 48h"], ["Nup133KO 24h"]]);
  assert.deepEqual(["WT irradiated", "WT non-irradiated", "irradiated"].map(groups("F15")), [["WT irradiated"], ["WT non-irradiated"], []]);
  assert.deepEqual(["drug", "drug+anti-PD-1", "PD-1"].map(groups("F07")), [["drug"], ["drug+anti-PD-1"], []]);
  assert.deepEqual(["1 nM", "0.11 nM", "11 nM", "V1", "V10"].map(text => [...groups("F18")(text), ...groups("F19")(text)]), [["1nM"], ["0.11nM"], [], ["V1"], ["V10"]]);
});

// ---- the researcher ----

/** An experiment as scripts/flow_yardsticks.py hands it over: with the hashes of the files, of their values where a colour is one plane, and
 * where they lie. */
const chosen = experiment => ({...experiment, files: experiment.files.map(file => ({...file, sha256: `sha ${file.path}`, at: `/of/${file.path}`, values: file.parts ? [] : coloursIn(file).map((_, at) => `values ${file.path} ${at}`)}))});
/** A made-up screen in front of the product that does everything right. `own` replaces or adds something. */
function screenOf(experiment, act, own = {}) {
  let measured = false;
  const rows = files => files.map(({path}) => ({name: path.split("/").at(-1).replace(/\.[^.]+$/, "")})), state = {step: "list", fields: imagesOf(experiment), rows: rows(experiment.files), asked: []};
  const did = (kind, what) => act(kind, what, async () => {state.asked.push(what);});
  const side = {
    state, tellsApart: true, look: async () => state.step === "list" ? {now: "list", rows: [...state.rows], left: []} : state.step === "statistics" ? {now: "statistics", left: [], asks: false} : {now: state.step, left: [], says: ""},
    fields: async () => state.fields.map(({files, colours, ...image}) => ({...image, files: files.map(path => `sha ${path}`), colours: colours.map(({id, label, at, path}) => ({id, label, at, file: `sha ${path}`, values: experiment.files.find(file => file.path === path).parts ? null : `values ${path} ${at}`}))})),
    figure: async () => shownOf(experiment, measured ? {fields: state.fields} : {fields: state.fields, measure: "another", colour: null}).figure,
    choose: () => did("choose", "フォルダー"), leaveOut: name => did("press", `× ${name}`), add: async () => {await did("press", "追加");state.step = experiment.nuclear ? "nuclear" : "statistics";},
    nuclear: async label => {await did("press", `核 ${label}`);state.step = "outlines";}, goOn: async () => {await did("press", "この輪郭");state.step = "quiet";}, toStatistics: async () => {await did("press", "統計");state.step = "statistics";}, toImages: async () => {},
    calculate: async () => {await did("press", "計算");state.step = "figure";return null;}, offers: () => true, measure: async (want, colour) => {await did("select", `${want} ${colour?.label ?? ""}`);measured = true;return true;},
    place: async wanted => {for (const {id, group, unit, right} of wanted) if (!right.group || !right.unit) {await did("select", `${group} · ${unit}`);Object.assign(state.fields.find(image => image.id === id), {group, run: unit});} return true;}, leave: async () => {}, ...own,
  };
  return side;
}
async function worked(id, change = () => ({}), options) {
  const experiment = chosen(BY[id]);
  let side;
  const {record} = await research({experiment, folder: "/of"}, async act => {side = screenOf(experiment, act);Object.assign(side, change(side, experiment, act));return side;}, options);
  return {record: {...record, seconds: 1}, asked: side?.state.asked, found: judged(experiment, {...record, seconds: 1})};
}

test("the researcher reaches the figure of every experiment with a product that does everything right", async () => {
  for (const {id, files, nuclear, want} of experiments) {
    const {record, found, asked} = await worked(id);
    assert.deepEqual([id, record.reached, record.broken, record.stopped], [id, "wanted", undefined, undefined]);
    assert.deepEqual([id, found.figure, found.groups_read, found.silent_errors, found.idle_notices, found.lacking_notices], [id, "wanted", "right", {}, [], []]);
    // The files, the overlays and masks off the list, 追加, the nuclei and their outlines, 計算, the measure.
    assert.equal(found.operations, 1 + files.filter(file => file.beside).length + 1 + (nuclear ? 3 : 0) + 1 + 1, id);
    if (nuclear) assert.ok(asked.includes(`核 ${imagesOf(BY[id])[0].colours.find(one => one.id === nuclear).label}`), id);
    if (want.of) assert.ok(record.events.at(-1).figure.colour === want.of, id);
  }
});

test("what the product has read wrongly is put right once, and stays in the record", async () => {
  const mix = named(({group, run}) => ({group: group.replace("Nup133KO", "").trim(), run}));
  const {record, found, asked} = await worked("F10", ({state}) => {mix({fields: state.fields, figure: {fields: [], units: [{paired: true}]}});return {};});
  assert.deepEqual([record.reached, found.figure, found.groups_read], ["wanted", "wanted", "wrong"]);
  assert.match(found.misread, /「24h」（正しくは Nup133KO 24h）/);
  // Only what is wrong is touched: the images of the knockout.
  assert.equal(asked.filter(what => what.includes(" · ")).length, imagesOf(BY.F10).filter(({group}) => group.includes("KO")).length);
  assert.equal(record.events.filter(event => event.reading).length, 1, "what the product read by itself is said once");
  // Runs may have names of their own. Those of another run are changed, and only those.
  const renamed = async names => {const {record: own, asked: did} = await worked("F09", ({state}) => {for (const image of state.fields) image.run = names[image.run] ?? image.run;return {};});return [own.reached, did.filter(what => what.includes(" · ")).length];};
  assert.deepEqual([await renamed({Rep1: "A", Rep2: "B"}), await renamed({Rep1: "Rep2", Rep2: "Rep1"})], [["wanted", 0], ["wanted", 12]]);
  const stuck = await worked("F10", ({state}) => {mix({fields: state.fields, figure: {fields: [], units: [{paired: true}]}});return {place: async () => false};});
  assert.deepEqual([stuck.record.stopped, stuck.record.says, stuck.found.figure], ["groups", "4 群に分ける操作がない", null]);
  const again = await worked("F10", ({state}) => {mix({fields: state.fields, figure: {fields: [], units: [{paired: true}]}});return {place: async () => true};});
  assert.deepEqual([again.record.stopped, again.record.says], ["groups", "群と実験回を直しても、合わない"]);
});

test("a colour is known by its values before its place in the file is believed", async () => {
  // The side says that p65 is the first colour. The API keeps the values of the second.
  const {record, found} = await worked("F03", side => {const {fields} = side;return {fields: async () => (await fields()).map(image => ({...image, colours: image.colours.map(colour => ({...colour, at: 0}))}))};});
  assert.equal(record.reached, "wanted");assert.equal(found.figure, "wanted");
  assert.deepEqual(record.events.findLast(event => event.figure).fields[0].colours.map(({at}) => at), [0, 1, 2]);
  const other = await worked("F03", side => {const {fields} = side;return {fields: async () => (await fields()).map(image => ({...image, files: ["sha elsewhere"], colours: image.colours.map(colour => ({...colour, file: "sha elsewhere"}))}))};});
  assert.deepEqual([other.found.figure, other.record.broken], ["unmeasured", "Error: an image was read from a file that nobody chose"]);
});

test("masks among the images are taken out where the screen can, and end the work where it cannot", async () => {
  const add = (side, experiment) => {const mask = experiment.files.find(file => file.beside), like = side.state.fields[0];side.state.fields.push({...structuredClone(like), id: "mask", files: [mask.path], colours: like.colours.map(colour => ({...colour, path: mask.path, at: 0}))});};
  const kept = await worked("F12", (side, experiment) => {add(side, experiment);return {};});
  assert.deepEqual([kept.record.stopped, kept.found.figure, kinds(kept.found)], ["images", "other", ["images"]]);
  const out = await worked("F12", (side, experiment, act) => {add(side, experiment);return {takeOut: ids => act("press", "外す", async () => {side.state.fields = side.state.fields.filter(({id}) => !ids.includes(id));})};});
  assert.deepEqual([out.record.reached, out.found.figure], ["wanted", "wanted"]);
});

test("a figure of single images, where the screen knows the groups, is another figure", async () => {
  // The product refuses to compare the groups and draws a distribution. What the researcher typed is no figure of groups.
  const alone = async (id, more = {}) => {
    const own = await worked(id, side => {const {figure} = side;return {figure: async () => ({...await figure(), units: [], beside: [{text: "群間比較はできません", about: "unknown", count: null, fields: null}]}), ...more};});
    return [own.record.stopped, own.record.says, own.found.figure, own.found.groups_read, kinds(own.found)];
  };
  assert.deepEqual(await alone("F09"), ["alone", "群を比べる図が出ない：群間比較はできません", "images", "right", []]);
  // It is not a reading of groups that the researcher can put right: he does not place the images again and again.
  assert.deepEqual(await alone("F10", {place: async () => true}), ["alone", "群を比べる図が出ない：群間比較はできません", "images", "right", []]);
});

test("colours that were saved apart are put together where the screen can, and end the work where it cannot", async () => {
  // The product makes an image of every file.
  const split = side => {side.state.fields = side.state.fields.flatMap(image => image.colours.map((colour, at) => ({...image, id: `${image.id} ${at}`, files: [colour.path], colours: [colour]})));};
  const apart = await worked("F11", side => {split(side);return {};});
  assert.deepEqual([apart.record.stopped, apart.record.says], ["divided", "1 視野が、色ごとの別の視野になる（9 視野が 45 視野に）。まとめる操作がない"]);
  const together = await worked("F11", (side, experiment, act) => {
    const whole = side.state.fields;split(side);
    return {join: ids => act("press", "1 つの視野にまとめる", async () => {assert.equal(ids.length, 5);assert.equal(new Set(ids.map(id => id.split(" ")[0])).size, 1);side.state.fields = whole;}).then(() => true)};
  });
  assert.deepEqual([together.record.reached, together.found.figure, together.found.groups_read, together.asked.length + 1], ["wanted", "wanted", "right", together.found.operations]);
  const partly = await worked("F11", (side, experiment, act) => {split(side);return {join: ids => act("press", "1 つの視野にまとめる", async () => {
    // Only this one, and only as long as there are more than eight.
    const own = side.state.fields.filter(({id}) => ids.includes(id));if (side.state.fields.length < 45) return;
    side.state.fields = [{...own[0], files: own.flatMap(({files}) => files), colours: own.flatMap(({colours}) => colours)}, ...side.state.fields.filter(({id}) => !ids.includes(id))];
  }).then(() => true)};});
  assert.deepEqual([partly.record.stopped, partly.record.says], ["divided", "1 視野が、色ごとの別の視野になる（8 視野が 41 視野に）。まとめても、残る"]);
  const refused = await worked("F11", side => {split(side);return {join: async () => false};});
  assert.deepEqual([refused.record.stopped, refused.record.says], ["divided", apart.record.says]);
});

test("files that gave no image are found by their names, and counted once", async () => {
  // One of every run: the figure is still the one that was wanted.
  const files = Object.values(Object.groupBy(BY.F03.files.filter(({as}) => as === "jpeg"), ({unit}) => unit)).map(([{path}]) => path), left = files.map(name => ({name, picture: null, why: "JPEG"}));
  assert.equal(files.length, 3);
  const gone = side => {side.state.fields = side.state.fields.filter(({files: [path]}) => !files.includes(path));};
  const {record, found} = await worked("F03", side => {
    gone(side);const {look} = side;
    // The list names them; later the page only says how many.
    return {look: async () => {const now = await look();return {...now, left: now.now === "list" ? left : files.map(() => ({name: null, picture: null, why: "読み取れない"}))};}};
  });
  assert.deepEqual(record.events.filter(event => event.refused).map(event => event.refused), [files.map(path => ({path, picture: null, why: "JPEG"}))]);
  assert.deepEqual([found.figure, kinds(found), found.refused], ["wanted", [], "JPEG（3）"]);
  const silent = await worked("F03", side => {gone(side);return {};});
  assert.deepEqual(kinds(silent.found), ["missing"]);
  const none = await worked("F03", side => {const {look} = side;return {look: async () => {const now = await look();return now.now === "list" ? {...now, rows: [], left} : now;}};});
  assert.deepEqual([none.record.stopped, none.record.says, none.found.figure], ["refused", "JPEG（3）", null]);
});

test("images with one name are given their places by folder where the screen shows no more than names", async () => {
  // Both groups of every run hold an XY01 and an XY02: nobody can tell them apart in a list of names.
  const experiment = BY.F14, unknown = ({state}) => {for (const image of state.fields) Object.assign(image, {name: image.files[0].split("/").at(-1), group: "?", run: "?"});}, places = [];
  const {record, found, asked} = await worked("F14", side => {
    unknown(side);
    return {tellsApart: false, fresh: async () => {side.state.fields = imagesOf(experiment);}, grid: async (groups, units) => {places.push(groups, units);}, chooseCell: async (row, column, folder) => {
      places.push([row, column, folder]);side.state.step = "list";side.state.rows = experiment.files.filter(({path}) => `/of/${path}`.startsWith(`${folder}/`)).map(({path}) => ({name: path.split("/").at(-1).replace(/\.[^.]+$/, "")}));
    }};
  });
  assert.deepEqual([record.broken, record.reached, found.figure, found.groups_read], [undefined, "wanted", "wanted", "wrong"]);
  assert.deepEqual(places, [["対照", "グルタミン酸"], ["1回目", "2回目", "3回目"], ...["1回目", "2回目", "3回目"].flatMap((run, row) => ["対照", "グルタミン酸"].map((group, column) => [row, column, `/of/${run}/${group}`]))]);
  // The overlays come off the list again: 12 with all files, 2 in every place.
  assert.equal(asked.filter(what => what.startsWith("×")).length, 24);
  const three = await worked("F13", side => {unknown(side);for (const image of side.state.fields) image.name = "1";return {tellsApart: false, fresh: async () => {}, grid: async () => {}, chooseCell: async () => {}};});
  assert.deepEqual([three.record.stopped, three.record.says], ["groups", "同じ名前の視野が並び、どれがどの群か分からない"]);
});

test("a product that never comes to rest, crashes or freezes has failed; a tool that breaks has measured nothing", async () => {
  const hangs = await worked("F09", () => ({goOn: async () => {throw new NeverAtRest();}}));
  assert.deepEqual([hangs.record.stopped, hangs.found.figure, hangs.found.operations, hangs.found.groups_read], ["hangs", null, 3, "right"]);
  const late = await worked("F09", () => ({goOn: async () => {throw new Error("Timeout 60000ms exceeded");}}), {late: () => true});
  assert.equal(late.record.stopped, "hangs");
  // Work that the service holds back, for want of a container, says nothing of the product, however late it is.
  const held = await worked("F09", () => ({goOn: async () => {throw new HeldBack("サービスが仕事を待たせている（workers）");}}), {late: () => true});
  assert.deepEqual([held.record.stopped, held.found.figure], [undefined, "unmeasured"]);
  // What the page has become is asked wherever the tool breaks; while it answers, the fault is the tool's own.
  for (const [why, said] of [["ページが落ちた", "crashes"], ["ページが固まった", "crashes"], [null, undefined]]) {
    const found = await worked("F09", () => ({goOn: async () => {throw new Error("locator.allInnerTexts: Target crashed");}}), {gone: async () => why});
    assert.deepEqual([why, found.record.stopped, found.found.figure, found.found.says], [why, said, why ? null : "unmeasured", why ?? "Error: locator.allInnerTexts: Target crashed"]);
    if (why) assert.match(found.record.error, /Target crashed/);
  }
  const breaks = await worked("F09", () => ({goOn: async () => {throw new Error("no such button");}}));
  assert.deepEqual([breaks.record.stopped, breaks.found.figure, breaks.found.says, breaks.found.operations], [undefined, "unmeasured", "Error: no such button", 3]);
  // Nothing is lost: every event was handed over when it happened.
  const seen = [];
  await worked("F09", () => ({goOn: async () => {throw new Error("no such button");}}), {note: record => seen.push(record.events.length)});
  assert.deepEqual(seen, [1, 2, 3, 4]);
});

// ---- the shape of the answers ----

test("an answer that is not as it was agreed ends the measurement", async () => {
  const {fields, figure} = shownOf(BY.F09), side = own => ({...screenOf(chosen(BY.F09), async () => {}), ...own});
  const answers = async (question, value) => checked(side({[question]: async () => value}))[question]();
  const image = {id: "a", name: "a", files: ["x"], position: null, colours: [{id: "c", label: "", file: "x", at: 0, values: null}], group: null, run: null};
  await answers("fields", [image]);await answers("figure", figure);
  const good = {now: "quiet", left: [], says: ""};
  await answers("look", good);
  for (const [question, value] of [["look", {...good, now: "ready"}], ["look", {...good, left: undefined}], ["look", {...good, left: ["a.tif"]}], ["look", {...good, says: undefined}], ["look", {...good, now: "list"}],
    ["fields", [image, image]], ["fields", [{...image, files: []}]], ["fields", [{...image, group: undefined}]], ["fields", [{...image, position: undefined}]], ["fields", [{...image, position: {name: "s1", number: 0}}]], ["fields", [{...image, position: {name: "s1", number: 2, of: 2}}]], ["fields", [{...image, colours: []}]],
    ["fields", [{...image, colours: [{...image.colours[0], file: "y"}]}]], ["fields", [{...image, colours: [{...image.colours[0], at: undefined}]}]], ["fields", [{...image, colours: [{...image.colours[0], values: undefined}]}]],
    ["figure", {...figure, colour: undefined}], ["figure", {...figure, units: figure.units.slice(1)}], ["figure", {...figure, units: figure.units.map(unit => ({...unit, paired: undefined}))}], ["figure", {...figure, units: figure.units.map(unit => ({...unit, counted: undefined}))}], ["figure", {...figure, units: figure.units.map(unit => ({...unit, group: null}))}],
    ["figure", {...figure, units: [...figure.units, {...figure.units[0], unit: "x"}]}], ["figure", {...figure, units: figure.units.map(unit => ({...unit, unit: unit.group}))}],
    ["figure", {...figure, beside: [{text: "a", about: "colour", count: null, fields: null}]}], ["figure", {...figure, beside: [{text: "a", about: "nuclear", count: null, fields: null, colour: 1}]}], ["figure", {...figure, units: [...figure.units, {group: "x", unit: "x", paired: false, counted: true, fields: []}]}], ["figure", {...figure, nuclei: {}}], ["figure", {...figure, nuclei: {...figure.nuclei, other: {colour: "x", count: 1}}}],
    ["figure", {...figure, beside: [{text: "a", about: "weather", count: null, fields: null}]}], ["figure", {...figure, beside: [{text: "a", about: "n"}]}]]) await assert.rejects(answers(question, value), undefined, JSON.stringify([question, value]).slice(0, 200));
  assert.throws(() => checked(side({place: undefined})), /an action of the side/);
  assert.throws(() => checked(side({tellsApart: false})), /an action of the side: "fresh"/);
  // A screen that has no list of files needs no action for it.
  await assert.rejects(checked(side({leaveOut: undefined})).look(), /an action of the side: "leaveOut"/);
  assert.equal((await checked(side({leaveOut: undefined, add: undefined, calculate: undefined, look: async () => ({now: "figure", left: []})})).look()).now, "figure");
  await assert.rejects(checked(side({toStatistics: undefined, look: async () => good})).look(), /"toStatistics"/);
  together(figure, fields);
  assert.throws(() => together({...figure, fields: [...figure.fields, "elsewhere"]}, fields));
  assert.throws(() => together({...figure, colour: "elsewhere"}, fields));
  assert.throws(() => together({...figure, nuclei: {[fields[0].id]: {colour: "elsewhere", count: 1}}}, fields));
  assert.throws(() => together({...figure, beside: [{text: "a", about: "missing", count: 1, fields: ["elsewhere"]}]}, fields));
  // Two points of n with one name in a group cannot be told apart; without a name they are two.
  assert.throws(() => shape({...figure, units: figure.units.map(unit => ({...unit, unit: unit.group}))}), /two of one name/);
  // One image in two of the runs is none of them.
  const [one, other] = figure.units;
  assert.throws(() => shape({...figure, fields: [...one.fields, ...other.fields], units: [one, {...other, fields: [...one.fields]}]}), /each image in one of them/);
  await answers("figure", {...figure, units: figure.units.map(unit => ({...unit, unit: null}))});
  // It is a fault of the tool, not of the product.
  const wrong = await worked("F09", () => ({look: async () => ({now: "ready", left: []})}));
  assert.deepEqual([wrong.found.figure, wrong.record.broken], ["unmeasured", 'Error: look().now: "ready"']);
});

test("the session of the Web service goes to its own address, over https or to this computer", () => {
  const {name, url, secure, httpOnly, sameSite} = sessionCookie("value", "https://app.example");
  assert.deepEqual({name, url, secure, httpOnly, sameSite}, {name: "__Host-cytellect-session", url: "https://app.example", secure: true, httpOnly: true, sameSite: "Strict"});
  assert.equal(sessionCookie("value", "http://localhost:8970").url, "https://localhost:8970");
  assert.throws(() => sessionCookie("value", "http://app.example"), error => !error.message.includes("value"));
});

test("no address gets into a record, and a service elsewhere is asked through the proxy", () => {
  assert.equal(withoutAddresses('{"broken": "page.goto: net::ERR_FAILED at https://a.example/b?X-Amz-Signature=5f\\nCall log"}'), '{"broken": "page.goto: net::ERR_FAILED at （住所）\\nCall log"}');
  const HTTPS_PROXY = "http://127.0.0.1:1";
  assert.deepEqual([wayOut("https://app.example", {HTTPS_PROXY}), wayOut("http://localhost:8970", {HTTPS_PROXY}), wayOut("https://app.example", {})], [{proxy: {server: HTTPS_PROXY}}, {}, {}]);
});
