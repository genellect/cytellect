import {describe, expect, it} from "vitest";
import {fields, listed, sorted, type Names} from "./name-patterns.fixture";
import {fieldsOf, type ChosenFile, type Named, type Shown} from "./shown-fields";

/** `2:img1.tif` is the file img1.tif of the second selection. */
const named = (id: string): Named => ({round: Number(id.slice(0, id.indexOf(":"))), name: id.slice(id.indexOf(":") + 1)});
/** The files of several selections, one after the other. */
const chosen = (...selections: Names[]): ChosenFile[] => selections.flatMap((names, index) => listed(names).flat().map(name => ({id: `${index + 1}:${name}`, round: index + 1, name, facts: {colours: 1}})));
const join = (...ids: string[]): Shown => ({kind: "join", files: ids.map(named)}), split = (...ids: string[]): Shown => ({kind: "split", files: ids.map(named)});
/** The files of each field, with the channels they are shown under. */
function rows(files: readonly ChosenFile[], shown: readonly Shown[] = [], absent: readonly string[] = []): string[] {
  const places = fieldsOf(files, absent.map(named), shown), found = new Map<string, string[]>();
  for (const {id} of files) {const {field, round, place} = places.get(id)!, row = `${round}/${place.key}`, own = `${id} ${place.composite ? "merged" : place.stain && place.label ? place.label : place.stain ?? place.label ?? place.token}`;
    // Registration knows a field by its selection and its name.
    expect([...places.values()].filter(other => other.field !== field && other.round === round && other.place.key === place.key)).toEqual([]);
    found.set(row, [...(found.get(row) ?? []), own]);}
  return [...found].map(([row, own]) => `${row}: ${own.sort().join(", ")}`).sort();
}
const ids = (files: readonly ChosenFile[]) => files.map(({id}) => id);
/** The fields alone, as sets of files. */
const sets = (files: readonly ChosenFile[], shown: readonly Shown[] = []) => {const places = fieldsOf(files, [], shown);return sorted(Object.values(Object.groupBy(ids(files), id => places.get(id)!.field)).map(own => own!));};
const first = (names: Names) => listed(names).map(files => files.map(name => `1:${name}`));

describe("what the researcher shows with a few files holds for the others of the selection", () => {
  it.each<[string, Names, Names, Names, string]>([
    // idr0069: rc1 to rc3 are the colours, while ch1 stands in every name.
    ["counts of another kind", "r01c01f0{1|2}p01rc{1|2|3}-ch1sk1fk1fl1.tiff", "r01c01f01p01rc<1|2|3>-ch1sk1fk1fl1.tiff", "r01c01f0{1|2}p01rc<1|2|3>-ch1sk1fk1fl1.tiff", "rc1 · rc2 · rc3"],
    ["words nobody knows", "A0{1|2}_{actin|KRAS|H3K9me3}.tif", "A01_<actin|KRAS|H3K9me3>.tif", "A0{1|2}_<actin|KRAS|H3K9me3>.tif", "actin · KRAS · H3K9me3"],
    ["samples that are called like stains", "{GFP|RFP}_{1|2}_{DAPI|GFP|RFP}.tif", "GFP_1_<DAPI|GFP|RFP>.tif", "{GFP|RFP}_{1|2}_<DAPI|GFP|RFP>.tif", "DAPI · GFP · RFP"],
    ["numbers", "{WT|KO}_1_{1|2|3}.tif", "WT_1_<1|2|3>.tif", "{WT|KO}_1_<1|2|3>.tif", "1 · 2 · 3"],
    ["folders", "{near|far}/{1|2}.tif", "<near|far>/1.tif", "<near|far>/{1|2}.tif", "near · far"],
    ["folders with a number only", "{1|2}/img{1|2}.tif", "<1|2>/img1.tif", "<1|2>/img{1|2}.tif", "c1 · c2"],
    ["folders of a condition and a stain", "{WT|KO} {DAPI|GFP}/img{1|2}.tif", "WT <DAPI|GFP>/img1.tif", "{WT|KO} <DAPI|GFP>/img{1|2}.tif", "DAPI · GFP"],
    ["a time that is another one in every file", ["A01_Cy5_101500.tif", "A01_GFP_101503.tif", "A02_Cy5_101610.tif", "A02_GFP_101614.tif"], [["A01_Cy5_101500.tif", "A01_GFP_101503.tif"]],
      [["A01_Cy5_101500.tif", "A01_GFP_101503.tif"], ["A02_Cy5_101610.tif", "A02_GFP_101614.tif"]], "Cy5 · GFP"],
    // Studies whose colours the names alone do not tell (the evaluation set, name-reading.test.ts).
    ["idr0050, structures instead of dyes", "{Actin|Microtubules}_{1h_05|control_04}.tif", "<Actin|Microtubules>_1h_05.tif", "<Actin|Microtubules>_{1h_05|control_04}.tif", "Actin · Microtubules"],
    ["idr0100, cells instead of dyes", ["Sample{1|2}_{Axon|Nucleus|Oligodendrocyte}.tif", "Sample{1|2}_Ground_Truth.tif"], "Sample1_<Axon|Nucleus|Oligodendrocyte>.tif", ["Sample{1|2}_<Axon|Nucleus|Oligodendrocyte>.tif", "Sample{1|2}_Ground_Truth.tif"], "Axon · Nucleus · Oligodendrocyte"],
    ["idr0106, a folder for each labelled tissue", [1, 2].flatMap(z => [`A549-mCherry/Mosaic Image_Z[0000${z}]_L[3].tiff`, `VEGFR3-Alexa546/Mosaic Image_Z[0000${z}]_L[2].tiff`, `alpha-SMA-FITC/Mosaic Image_Z[0000${z}]_L[1].tiff`]),
      [["A549-mCherry/Mosaic Image_Z[00001]_L[3].tiff", "VEGFR3-Alexa546/Mosaic Image_Z[00001]_L[2].tiff", "alpha-SMA-FITC/Mosaic Image_Z[00001]_L[1].tiff"]],
      [1, 2].map(z => [`A549-mCherry/Mosaic Image_Z[0000${z}]_L[3].tiff`, `VEGFR3-Alexa546/Mosaic Image_Z[0000${z}]_L[2].tiff`, `alpha-SMA-FITC/Mosaic Image_Z[0000${z}]_L[1].tiff`]), "A549-mCherry · VEGFR3-Alexa546 · alpha-SMA-FITC"],
  ])("%s", (_, names, shown, expected, channels) => {
    const files = chosen(names), [marked] = first(shown), decision = join(...marked), places = fieldsOf(files, [], [decision]);
    expect(sets(files)).toHaveLength(files.length);
    expect(sets(files, [decision])).toEqual(sorted(first(expected)));
    expect(marked.map(id => {const {stain, label, token} = places.get(id)!.place;return stain ?? label ?? token;}).join(" · ")).toBe(channels);
  });
  it("a file of the same field that was left out is no colour in the others either", () => {
    expect(sets(chosen("A0{1|2}_{GFP|KRAS|mask}.tif"), [join("1:A01_GFP.tif", "1:A01_KRAS.tif")])).toEqual(sorted(first(["A0{1|2}_<GFP|KRAS>.tif", "A0{1|2}_mask.tif"])));
  });
  it("a merged picture never goes with the others by the rule of a join", () => {
    const files = chosen("A0{1|2}_{KRAS|LC3}.tif").map(file => file.name === "A02_LC3.tif" ? {...file, facts: {colours: 3}} : file);
    expect(rows(files, [join("1:A01_KRAS.tif", "1:A01_LC3.tif")])).toEqual(["1/A01: 1:A01_KRAS.tif KRAS, 1:A01_LC3.tif LC3", "1/A02_KRAS: 1:A02_KRAS.tif KRAS", "1/A02_LC3: 1:A02_LC3.tif c1"]);
  });
  it("where the names give no rule only the rows marked are joined, with the words in which they differ", () => {
    const files = chosen(["IMG_0012.tif", "IMG_0013.tif", "IMG_0014.tif", "IMG_0015.tif", "nuclei of the first.tif", "ER-0007.tif"]);
    expect(rows(files, [join("1:IMG_0012.tif", "1:IMG_0013.tif"), join("1:nuclei of the first.tif", "1:ER-0007.tif")])).toEqual([
      "1/IMG_0012: 1:IMG_0012.tif c1, 1:IMG_0013.tif c2", "1/IMG_0014: 1:IMG_0014.tif c1", "1/IMG_0015: 1:IMG_0015.tif c1", "1/nuclei of the first: 1:ER-0007.tif ER-0007, 1:nuclei of the first.tif nuclei of the first"]);
  });
  it("a file whose colour was taken out never takes the name of another file's field", () => {
    expect(rows(chosen(["A01.tif", "A01_x.tif", "A01_y.tif"]), [join("1:A01_x.tif", "1:A01_y.tif")])).toEqual(["1/A01: 1:A01.tif c1", "1/A01_x: 1:A01_x.tif x, 1:A01_y.tif y"]);
  });
});

describe("a join never loses what is known", () => {
  it("the stains of a complete field stay when a file is added to it, and the other fields stay as they are", () => {
    expect(rows(chosen(["A01_DAPI.tif", "A01_GFP.tif", "A02_DAPI.tif", "A02_GFP.tif", "foo.tif"]), [join("1:A01_DAPI.tif", "1:A01_GFP.tif", "1:foo.tif")])).toEqual([
      "1/A01: 1:A01_DAPI.tif DAPI, 1:A01_GFP.tif GFP, 1:foo.tif foo", "1/A02: 1:A02_DAPI.tif DAPI, 1:A02_GFP.tif GFP"]);
  });
  it("rows that differ only by their folder or their selection get a channel each, and two of one stain are told apart", () => {
    const folders = chosen("{a|b}/image.tif", "{a|b}/image.tif");
    expect(rows(chosen("image.tif", "image.tif", "image.tif"), [join("1:image.tif", "2:image.tif")])).toEqual(["1/image: 1:image.tif c1, 2:image.tif c2", "3/image: 3:image.tif c1"]);
    expect(rows(folders, [join("1:a/image.tif", "1:b/image.tif", "2:a/image.tif")])[0]).toBe("1/image: 1:a/image.tif a, 1:b/image.tif b, 2:a/image.tif a 2");
    const doubled = chosen("s{1|2}_GFP.tif", "s{1|2}_GFP.tif"), decision = join("1:s1_GFP.tif", "2:s1_GFP.tif");
    expect(rows(doubled, [decision])).toEqual(["1/s1: 1:s1_GFP.tif GFP, 2:s1_GFP.tif GFP 2", "1/s2: 1:s2_GFP.tif GFP, 2:s2_GFP.tif GFP 2"]);
    expect([...fieldsOf(doubled, [], [decision]).values()].map(({place}) => [place.token, place.stain, place.role])).toEqual([["gfp", "GFP", "measure"], ["gfp", "GFP", "measure"], ["gfp-2", "GFP", "measure"], ["gfp-2", "GFP", "measure"]]);
  });
  it("a merged picture stays with its field, and is no channel of the joined one", () => {
    const files = chosen(["A01_DAPI.tif", "A01_GFP.tif", "A01_merge.tif", "foo.tif"]).map(file => file.name.includes("merge") ? {...file, facts: {colours: 3}} : file);
    expect(rows(files, [join("1:A01_DAPI.tif", "1:A01_GFP.tif", "1:foo.tif")])).toEqual(["1/A01: 1:A01_DAPI.tif DAPI, 1:A01_GFP.tif GFP, 1:A01_merge.tif merged, 1:foo.tif foo"]);
    // Once its field is taken apart it is an image of its own.
    expect(rows(files, [split("1:A01_DAPI.tif", "1:A01_GFP.tif")])).toEqual(["1/A01_DAPI: 1:A01_DAPI.tif DAPI", "1/A01_GFP: 1:A01_GFP.tif GFP", "1/A01_merge: 1:A01_merge.tif c1", "1/foo: 1:foo.tif c1"]);
  });
  it("a second join goes on from the first", () => {
    const files = chosen("img{1|2}.tif", "img{1|2}.tif", "img{1|2}.tif"), two = join("1:img1.tif", "2:img1.tif");
    expect(rows(files, [two, join("1:img2.tif", "2:img2.tif", "3:img2.tif")])).toEqual(["1/img1: 1:img1.tif c1, 2:img1.tif c2, 3:img1.tif c3", "1/img2: 1:img2.tif c1, 2:img2.tif c2, 3:img2.tif c3"]);
  });
});

describe("a selection is read by itself", () => {
  it("files chosen later stay apart, whatever their names and whatever was joined before, until they are joined as well", () => {
    // WT's DAPI and GFP folders with bare names, then those of KO (finding 1 of the review).
    const names = "img{1|2}.tif", wt = join("1:img1.tif", "2:img1.tif"), joined = ["1/img1: 1:img1.tif c1, 2:img1.tif c2", "1/img2: 1:img2.tif c1, 2:img2.tif c2"];
    expect(rows(chosen(names, names), [wt])).toEqual(joined);
    expect(rows(chosen(names, names, names, names), [wt])).toEqual([...joined, "3/img1: 3:img1.tif c1", "3/img2: 3:img2.tif c1", "4/img1: 4:img1.tif c1", "4/img2: 4:img2.tif c1"]);
    expect(rows(chosen(names, names, names, names), [wt, join("3:img1.tif", "4:img1.tif")])).toEqual([...joined, "3/img1: 3:img1.tif c1, 4:img1.tif c2", "3/img2: 3:img2.tif c1, 4:img2.tif c2"]);
    // The same inside one selection: images of another day are not joined by a rule that was shown before.
    expect(rows(chosen("A01_{KRAS|LC3}.tif", "A02_{KRAS|LC3}.tif"), [join("1:A01_KRAS.tif", "1:A01_LC3.tif")])).toEqual(["1/A01: 1:A01_KRAS.tif KRAS, 1:A01_LC3.tif LC3", "2/A02_KRAS: 2:A02_KRAS.tif c1", "2/A02_LC3: 2:A02_LC3.tif c1"]);
  });
  it("two conditions with the same names, each without another image, are never one field", () => {
    // WT lacks A02_GFP and KO lacks A02_DAPI.
    expect(rows(chosen(["A01_DAPI.tif", "A01_GFP.tif", "A02_DAPI.tif"], ["A01_DAPI.tif", "A01_GFP.tif", "A02_GFP.tif"]))).toEqual([
      "1/A01: 1:A01_DAPI.tif DAPI, 1:A01_GFP.tif GFP", "1/A02: 1:A02_DAPI.tif DAPI", "2/A01: 2:A01_DAPI.tif DAPI, 2:A01_GFP.tif GFP", "2/A02: 2:A02_GFP.tif GFP"]);
  });
  it("an image that only the second folder has is called like the others of that folder", () => {
    const expected = ["1/001: 1:001.tif c1, 2:001.tif c2", "1/002: 1:002.tif c1, 2:002.tif c2", "2/003: 2:003.tif c2"], decision = join("1:001.tif", "2:001.tif");
    expect(rows(chosen("00{1|2}.tif", "00{1|2|3}.tif"), [decision])).toEqual(expected);
    // Also when the image of the first folder cannot be read or was taken out.
    expect(rows(chosen("00{1|2}.tif", "00{1|2|3}.tif"), [decision], ["1:003.tif"])).toEqual(expected);
  });
  it("a file that cannot be read or was taken out changes nothing in its own selection nor in another", () => {
    const names = "{1|2|3}_c<1|2>.tif", all = chosen(names, names), without = all.filter(({id}) => id !== "2:2_c2.tif");
    expect(rows(without, [], ["2:2_c2.tif"])).toEqual(["1/1: 1:1_c1.tif c1, 1:1_c2.tif c2", "1/2: 1:2_c1.tif c1, 1:2_c2.tif c2", "1/3: 1:3_c1.tif c1, 1:3_c2.tif c2", "2/1: 2:1_c1.tif c1, 2:1_c2.tif c2", "2/2: 2:2_c1.tif c1", "2/3: 2:3_c1.tif c1, 2:3_c2.tif c2"]);
  });
  it("a join takes the files that were marked, not others of the same name", () => {
    expect(rows(chosen(["A_x.tif"], ["A_x.tif", "A_y.tif"]), [join("1:A_x.tif", "2:A_y.tif")])).toEqual(["1/A: 1:A_x.tif x, 2:A_y.tif y", "2/A_x: 2:A_x.tif c1"]);
    expect(rows(chosen(["img1.tif"], ["img1.tif", "foo.tif"]), [join("1:img1.tif", "2:foo.tif")])).toEqual(["1/img1: 1:img1.tif img1, 2:foo.tif foo", "2/img1: 2:img1.tif c1"]);
    // Marked files that have left the list join nothing in their place.
    expect(rows(chosen([], ["a.tif", "b.tif"]), [join("1:a.tif", "1:b.tif")])).toEqual(["2/a: 2:a.tif c1", "2/b: 2:b.tif c1"]);
  });
});

describe("a field taken apart", () => {
  it("comes apart itself, with the fields of its selection made in the same way, and no others", () => {
    const crops = "B{1|4}_C<1|2>.tif", files = chosen([...fields(crops), ...fields("wt_{1|2}_<DAPI|GFP>_10x.tif")], crops), decision = split("1:B1_C1.tif", "1:B1_C2.tif");
    expect(sets(files, [decision])).toEqual(sorted([...first(crops).flat().map(id => [id]), ...first("wt_{1|2}_<DAPI|GFP>_10x.tif"), ...fields(crops).map(own => own.map(name => `2:${name}`))]));
    // The last thing shown holds: joined again they are fields again.
    expect(sets(files, [decision, join("1:B1_C1.tif", "1:B1_C2.tif")])).toEqual(sets(files));
  });
  it("comes apart also when a field of the same name is written another way in another selection", () => {
    const wt = "s{1|2}_ch0<0|1>.tif", files = chosen(wt, ["DAPI_s1.tif", "GFP_s1.tif"]);
    expect(rows(files, [split("1:s1_ch00.tif", "1:s1_ch01.tif")])).toEqual(["1/s1_ch00: 1:s1_ch00.tif ch00", "1/s1_ch01: 1:s1_ch01.tif ch01", "1/s2_ch00: 1:s2_ch00.tif ch00", "1/s2_ch01: 1:s2_ch01.tif ch01", "2/s1: 2:DAPI_s1.tif DAPI, 2:GFP_s1.tif GFP"]);
  });
  it("a joined field taken apart leaves every image as it was", () => {
    const files = chosen("00{1|2}.tif", "00{1|2|3}.tif"), ids = ["1:001.tif", "2:001.tif"];
    expect(rows(files, [join(...ids), split(...ids)])).toEqual(rows(files));
  });
  it("images whose numbers are all laser lines read as those; one of them taken apart takes the others apart with it", () => {
    const names = "{WT|KO}/cell_<350|470>.tif", files = chosen(names);
    expect(sets(files)).toEqual(sorted(first(names)));
    expect(sets(files, [split("1:WT/cell_350.tif", "1:WT/cell_470.tif")])).toHaveLength(4);
  });
});
