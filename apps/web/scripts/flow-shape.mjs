/** What the side of a screen gives the researcher and the judge. It is the same for today's screen (flow-screen.mjs) and for the
 * one of images and figure (flow-view.mjs): only the sides know the screens, and only this file says what they answer. Every answer
 * is checked here. One that is incomplete ends the measurement as "not measured": it is a fault of the tool, not of the product.
 *
 * look(): what the screen shows now
 *   now     "list" (the chosen files, to be added), "nuclear" (which colour shows the nuclei?), "outlines" (they wait to be used),
 *           "statistics" (it waits for groups or a press), "figure" (one of the conditions chosen now), "quiet" (none of these)
 *   left    every file that gave no image: {name, picture, why}. `name` as the screen calls it, null where it only counts them;
 *           `picture` the name of the one that is meant in a file that holds several, null for the whole file
 *   rows    with "list": the images in it, {name}
 *   says    with "quiet": what the screen says; "" where the way leads on to the statistics
 *   asks    with "statistics": true while it waits for groups
 * fields(): every image as the product has it, also those that are not in the figure
 *   id, name
 *   files      the sha256 of every file it was read from
 *   position   {name, number, of}: which picture of a file that holds several, counted from 0; null for a file with one
 *   colours    {id, label, file, at, values}: `label` as the screen shows it; `file` its sha256; `at` which colour of that file,
 *              counted from 0 (of a picture: red, green, blue), null when the red, green and blue are taken as one brightness;
 *              `values` the sha256 of the values as the API keeps them, null when it does not say
 *   group, run the names the screen shows for its group and its run or animal, null while it knows none
 * figure(): what the figure on the screen stands on
 *   measure    a name of MEASURES, or the API's own name of another one
 *   colour     the id of the measured colour; null for a size or a number
 *   units      every run or animal with a value in the figure, as the product divided them for this very figure: {group, unit,
 *              paired, counted, fields}. None while images stand by themselves, also when the screen knows their groups. No two of a
 *              group have one name: points of n that the screen calls alike have null. `counted`: whether the mean and the n of its
 *              group hold it, or its value is only drawn
 *   fields     the images with a value in the figure. What was left out, excluded or not measured is not among them
 *   nuclei     {image: {colour, count}} for the images in which nuclei were looked for: in which colour, and how many there are
 *   beside     every line of text beside the figure that is seen without opening anything: {text, about, count, fields, colour}. It tells
 *              the researcher of an error only as far as it names what is wrong, and only when it says what is so
 *     about    what it speaks of, one of ABOUT
 *     count    the number that it says. "missing", "outline": of images. "n": of the runs or animals in each of the groups that it
 *              speaks of. Else null, and where it differs between them
 *     fields   the images it speaks of, as far as the side can find them out by what the screen counts: then as many as it says.
 *              "n": the images of the groups that it speaks of. Null where they are not known, and for a line about the whole figure
 *     colour   with "colour" and "nuclear" alone: the id of the colour that it names, null for none
 *
 * What the researcher asks a side to do; each counts its own operations by `act(kind, what, work)`:
 *   choose(paths, folder): the files. leave(): deletes what the measurement has made
 *   offers(measure), measure(measure, colour): false when it cannot be chosen
 *   place(wanted, groups): puts images right, false when there is no way. `wanted`: [{id, name, nth, group, levels, unit, right}],
 *     `right` {group, unit}: what is right already
 *   for the state it shows: add() and leaveOut(name, nth) of "list"; nuclear(label), null for none, of "nuclear"; goOn() of
 *     "outlines"; calculate(control), what stops it or null, of "statistics"; toStatistics() of "quiet"
 *   tellsApart: the screen shows more of an image than its name. One without it needs fresh(), grid(), chooseCell() and toImages(),
 *     to begin again with a folder for every group and run
 *   and, where the screen lets one: paste(rows) (the researcher's own table, `table` of the experiment, as cells copied from Excel:
 *     two operations, the copy and the paste; false when the screen found no image in it), join(ids) (the images of one field, whose colours were saved apart, become one, and so do all
 *     that are named alike; false when it cannot be done with these), takeOut(ids) (images that are none), nucleiIn(colour) (another
 *     colour for the nuclei) */

/** The measures a researcher may want. */
export const MEASURES = ["nuclear_area", "nuclear_mean", "nuclei_count", "nuclei_density", "positive_fraction", "spots_per_nucleus", "nucleus_cytoplasm_ratio",
  "stained_area_fraction", "tissue_mean", "cell_density", "fibre_area", "fused_nuclei_fraction"];
export const ON_NUCLEI = new Set(["nuclear_area", "nuclear_mean", "nuclei_count", "nuclei_density", "positive_fraction", "spots_per_nucleus", "nucleus_cytoplasm_ratio", "fused_nuclei_fraction"]);
/** What a line beside the figure can be about. */
export const ABOUT = {
  value: "測るものの名前、値、まとめ", caution: "データによらず、いつも出る文", unknown: "道具が知らない文",
  groups: "群が分からない", n: "何回（何匹）とみたか", pairs: "何を対にしたか", missing: "図に入っていない画像", outline: "輪郭を見てほしい画像",
  uncounted: "図に描いて、平均と n に入れていない回（匹）", nuclear: "核の色", colour: "混ざった色、色の名前", exposure: "撮影の設定が違う", dates: "撮影の日が違う", pixels: "画素の大きさが違う", exported: "書き出した画像", saturation: "飽和",
};
/** The states of a screen, and the actions that lead on from them. */
const STATES = {list: ["add", "leaveOut"], nuclear: ["nuclear"], outlines: ["goOn"], statistics: ["calculate"], figure: [], quiet: []};
const ACTIONS = ["choose", "offers", "measure", "place", "leave"], AGAIN = ["fresh", "grid", "chooseCell", "toImages"];

/** The page never came to rest within the time that one experiment has: a product that hangs. */
export class NeverAtRest extends Error {}
/** An answer of a side that is not as it is said above. */
class Misshapen extends Error {}
const need = (right, what, value) => {if (!right) throw new Misshapen(`${what}: ${JSON.stringify(value) ?? "nothing"}`);};
const text = value => typeof value === "string", number = value => Number.isInteger(value) && value >= 0;
const orNull = kind => value => value === null || kind(value), list = kind => value => Array.isArray(value) && value.every(kind);

const can = (side, actions) => {for (const action of actions) need(typeof side[action] === "function", "an action of the side", action);};

function look(value, side) {
  need(Object.hasOwn(STATES, value.now), "look().now", value.now);
  need(list(item => orNull(text)(item.name) && orNull(text)(item.picture) && text(item.why))(value.left), "look().left", value.left);
  if (value.now === "list") need(list(row => text(row.name))(value.rows), "look().rows", value.rows);
  if (value.now === "quiet") need(text(value.says), "look().says", value.says);
  can(side, value.now === "quiet" && !value.says ? ["toStatistics"] : STATES[value.now]);
  return value;
}
function fields(value) {
  need(Array.isArray(value) && new Set(value.map(image => image.id)).size === value.length, "fields()", value);
  for (const image of value) {
    need(text(image.id) && text(image.name) && image.files.length && list(text)(image.files), "image", image);
    need(image.position === null || orNull(text)(image.position.name) && number(image.position.number) && number(image.position.of) && image.position.number < image.position.of, "image.position", image.position);
    need(image.colours.length && image.colours.every(({id, label, file, at, values}) => text(id) && text(label) && image.files.includes(file) && orNull(number)(at) && orNull(text)(values)), "image.colours", image.colours);
    need(orNull(text)(image.group) && orNull(text)(image.run), "image.group and image.run", [image.group, image.run]);
  }
  return value;
}
export function figure(value) {
  need(text(value.measure) && orNull(text)(value.colour), "figure().measure and .colour", [value.measure, value.colour]);
  need(list(text)(value.fields) && new Set(value.fields).size === value.fields.length, "figure().fields", value.fields);
  const inside = value.units.flatMap(unit => unit.fields);
  need(value.units.every(unit => text(unit.group) && orNull(text)(unit.unit) && typeof unit.paired === "boolean" && typeof unit.counted === "boolean" && unit.fields.length > 0), "figure().units", value.units);
  const called = value.units.filter(({unit}) => unit !== null).map(({group, unit}) => `${group}\n${unit}`);
  need(new Set(called).size === called.length, "figure().units, two of one name in a group", called.filter((name, at) => called.indexOf(name) !== at));
  need(!value.units.length || inside.length === value.fields.length && new Set(inside).size === inside.length && inside.every(id => value.fields.includes(id)), "figure().units, each image in one of them", [inside.length, value.fields.length]);
  need(Object.entries(value.nuclei).every(([id, {colour, count}]) => value.fields.includes(id) && text(colour) && number(count)), "figure().nuclei", value.nuclei);
  need(!ON_NUCLEI.has(value.measure) || value.fields.every(id => value.nuclei[id]), "figure().nuclei of every image", [value.measure, Object.keys(value.nuclei).length, value.fields.length]);
  need(value.beside.every(line => text(line.text) && Object.hasOwn(ABOUT, line.about) && orNull(number)(line.count) && orNull(list(text))(line.fields) && (!["colour", "nuclear"].includes(line.about) || orNull(text)(line.colour))), "figure().beside", value.beside);
  return value;
}
/** The figure and the images belong together: every image of the figure and of the lines beside it is known, and has the colours that are
 * spoken of. */
export function together(shown, images) {
  const known = new Map(images.map(image => [image.id, image])), has = (id, colour) => known.get(id).colours.some(item => item.id === colour);
  need(shown.fields.every(id => known.has(id)), "images of the figure that fields() does not have", shown.fields.filter(id => !known.has(id)));
  need(shown.beside.every(line => (line.fields ?? []).every(id => known.has(id))), "a line about images that fields() does not have", shown.beside.filter(line => line.fields?.some(id => !known.has(id))));
  need(shown.colour === null || shown.fields.every(id => has(id, shown.colour)), "a measured colour that an image of the figure does not have", shown.colour);
  need(Object.entries(shown.nuclei).every(([id, {colour}]) => has(id, colour)), "nuclei in a colour that the image does not have", shown.nuclei);
}

/** The side with every answer checked. */
export function checked(side) {
  can(side, side.tellsApart ? ACTIONS : [...ACTIONS, ...AGAIN]);
  return {...side, look: async () => look(await side.look(), side), fields: async () => fields(await side.fields()), figure: async () => figure(await side.figure())};
}
