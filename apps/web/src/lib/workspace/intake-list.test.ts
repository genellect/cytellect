import {describe, expect, it, vi} from "vitest";
import {intakePath} from "./dropped-files";
import {additions, breakdown, createIntakeList, joinable, listedFields, matchingFields, picturesOf, type Inspection} from "./intake-list";

/** Synthetic bytes: the names decide the grouping and the mocked judgement decides the role (W4 is tested on its own). */
/** The same name and byte stand for the same file: the same content, size and last-modified time. */
const file = (name: string, byte: number) => new File([new Uint8Array([byte, byte + 1])], name, {lastModified: 1_700_000_000_000 + byte});
const flush = () => new Promise(resolve => setTimeout(resolve, 0));
async function settled(list: ReturnType<typeof createIntakeList>) {for (let i = 0; i < 20 && list.getSnapshot().items.some(item => item.state === "読み込み中"); i++) await flush();}
function memoryStorage() {const values = new Map<string, string>();return {getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => void values.set(key, value), removeItem: (key: string) => void values.delete(key), values};}
const judge = (file: File): Inspection => file.name.includes("輪郭") ? {role: "label", code: "region_image_bit_depth_unsupported", shape: [400, 400]}
  : file.name.includes("truncated") ? {role: "unreadable", code: "unsupported_or_invalid_region_image"} : {role: "image", shape: [400, 400], thumbnail_png: "iVBOR"};

describe("intake list before adding (#284 W5)", () => {
  it("adds up what was received: images by field, a mask candidate, a copy, an unreadable file and a text file", async () => {
    const inspect = vi.fn(async (value: File) => judge(value));
    const list = createIntakeList({inspect, known: () => new Map(), storage: null});
    list.add([file("BBBC007-a9-C01.tif", 1), file("BBBC007-a9-C02.tif", 3), file("BBBC007-f9620-C01.tif", 5), file("BBBC007-f9620-C02.tif", 7),
      file("copy/BBBC007-a9-C01.tif", 1), file("BBBC007-a9-核の手動輪郭.tif", 9), file("test-truncated-DRAQ.tif", 11), file("読み方.txt", 13)]);
    expect(list.getSnapshot().items.find(item => item.name === "読み方.txt")?.state).toBe("対象外");
    await settled(list);
    const items = list.getSnapshot().items;
    expect(breakdown(items)).toBe("受け取り：8 · 画像：4（2 視野） · マスクの候補：1 · 同一内容：1 · 読み取れない：1 · 対象外：1");
    expect(listedFields(items).map(field => [field.name, field.channels])).toEqual([["BBBC007-a9", ["c01", "c02"]], ["BBBC007-f9620", ["c01", "c02"]]]);
    expect(items.find(item => item.state === "同一内容")?.sameAs).toBe("BBBC007-a9-C01.tif");
    // The mask candidate names the fields of its size; its use is not inferred.
    const mask = items.find(item => item.state === "マスクの候補")!;
    expect(matchingFields(mask, items, [{name: "A01", shape: [512, 512]}])).toEqual(["BBBC007-a9", "BBBC007-f9620"]);
    // A text file and a copy are never sent to be judged.
    expect(inspect).toHaveBeenCalledTimes(6);
  });
  it("keeps the first choice when another is added, takes back only the last one, and joins a later stain to its field when the researcher says so", async () => {
    const list = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage: null});
    list.add([file("BBBC007-a9-C01.tif", 1), file("BBBC007-f9620-C01.tif", 5), file("BBBC007-f9620-C02.tif", 7), file("BBBC007-a9-C02.tif", 3)]);
    list.add([file("BBBC039-B02-Hoechst.tif", 21)]);
    await settled(list);
    expect(list.getSnapshot().items).toHaveLength(5);
    expect(listedFields(list.getSnapshot().items)).toHaveLength(3);
    list.undoLast();
    expect(list.getSnapshot().items.map(item => item.name)).not.toContain("BBBC039-B02-Hoechst.tif");
    expect(list.getSnapshot().items).toHaveLength(4);
    const split = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage: null});
    split.add([file("A01-DRAQ.tif", 31)]);split.add([file("A01-GFP.tif", 33)]);
    await settled(split);
    // Each selection is read by itself (cloud unit F8): the names of two of them may be those of two samples.
    expect(listedFields(split.getSnapshot().items).map(field => field.channels)).toEqual([["draq"], ["gfp"]]);
    split.getSnapshot().items.shown!.join(split.getSnapshot().items.map(item => item.id));
    expect(listedFields(split.getSnapshot().items).map(field => field.channels)).toEqual([["draq", "gfp"]]);
  });
  it("the same file names chosen again with other content are their own field, pair kept, and are added on their own (independent review)", async () => {
    // Two condition folders hold the same file names; the researcher chooses the files of one folder, then the other's.
    const list = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage: null});
    list.add([file("field01-C01.tif", 1), file("field01-C02.tif", 3)]);
    list.add([file("field01-C01.tif", 5), file("field01-C02.tif", 7), file("field02-C01.tif", 9), file("field02-C02.tif", 11)]);
    await settled(list);
    const items = list.getSnapshot().items, fields = listedFields(items);
    // What the list counts is what registration makes: three fields, each with its own pair.
    expect(breakdown(items)).toBe("受け取り：6 · 画像：6（3 視野）");
    expect(fields.map(field => [field.name, field.channels, field.repeated, field.items.map(item => item.selection)])).toEqual([
      ["field01", ["c01", "c02"], false, [1, 1]], ["field01", ["c01", "c02"], true, [2, 2]], ["field02", ["c01", "c02"], false, [2, 2]]]);
    expect(new Set(fields.map(field => field.key)).size).toBe(3);
    // Every selection is an addition of its own.
    expect(additions(items).map(value => value.items.map(item => `${item.selection}:${item.name}`))).toEqual([
      ["1:field01-C01.tif", "1:field01-C02.tif"], ["2:field01-C01.tif", "2:field01-C02.tif", "2:field02-C01.tif", "2:field02-C02.tif"]]);
  });
  it("a field goes to one run and group: a stain chosen without a cell goes to the cell of the field it is joined with, and two cells make two fields", async () => {
    const control = {run_id: "r1", group_id: "c", sample: null}, treated = {run_id: "r1", group_id: "t", sample: null};
    const list = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage: null});
    // C01 chosen in 対照's cell; C02 then chosen with 「画像を追加」 in the list (no cell).
    list.add([file("BBBC007-a9-C01.tif", 1)], control);
    list.add([file("BBBC007-a9-C02.tif", 3)]);
    // f9620's two stains chosen in two different cells.
    list.add([file("BBBC007-f9620-C01.tif", 5)], control);
    list.add([file("BBBC007-f9620-C02.tif", 7)], treated);
    await settled(list);
    const rows = () => listedFields(list.getSnapshot().items).map(field => [field.name, field.channels, field.target?.group_id ?? null]);
    // Four selections are read one by one (cloud unit F8), until the researcher joins two of them.
    expect(rows()).toEqual([["BBBC007-a9", ["c01"], "c"], ["BBBC007-f9620", ["c01"], "c"], ["BBBC007-a9", ["c02"], null], ["BBBC007-f9620", ["c02"], "t"]]);
    const [first, second, third, fourth] = list.getSnapshot().items.map(item => item.id);
    list.getSnapshot().items.shown!.join([first, second]);
    list.getSnapshot().items.shown!.join([third, fourth]);
    const items = list.getSnapshot().items;
    expect(rows()).toEqual([["BBBC007-a9", ["c01", "c02"], "c"], ["BBBC007-f9620", ["c01"], "c"], ["BBBC007-f9620", ["c02"], "t"]]);
    expect(breakdown(items)).toBe("受け取り：4 · 画像：4（3 視野）");
    // Registration receives exactly these groups, each with its cell.
    expect(additions(items).map(value => [value.target?.group_id ?? null, value.items.map(item => item.name)])).toEqual([
      ["c", ["BBBC007-a9-C01.tif", "BBBC007-a9-C02.tif"]], ["c", ["BBBC007-f9620-C01.tif"]], ["t", ["BBBC007-f9620-C02.tif"]]]);
  });
  it("an OME-TIFF is a field of its own beside single planes of the same name, and a copied field kept apart stays one field", async () => {
    const inspect = async (value: File): Promise<Inspection> => value.name.endsWith(".ome.tif") ? {role: "image", shape: [400, 400], channel_names: ["DRAQ", "GFP"]} : judge(value);
    const ome = Object.assign(file("A01.ome.tif", 1), {});
    // The OME header is read from the bytes: these synthetic bytes carry none, so the kind is given by the test.
    const list = createIntakeList({inspect, known: () => new Map(), storage: null});
    list.add([ome, file("A01-rfp.tif", 3)]);
    await settled(list);
    list.getSnapshot().items[0].ome = true;
    expect(listedFields(list.getSnapshot().items).map(field => [field.name, field.channels])).toEqual([["A01", ["rfp"]], ["A01", ["DRAQ", "GFP"]]]);
    // Two stains of a registered field, chosen again and kept as a separate acquisition: one field, stains together.
    const known = new Map([["x", "BBBC007-a9"]]);
    const copies = createIntakeList({inspect: async value => judge(value), known: () => known, storage: null});
    copies.add([file("copy/BBBC007-a9-C01.tif", 1), file("copy/BBBC007-a9-C02.tif", 3)]);
    await settled(copies);
    for (const item of copies.getSnapshot().items) copies.keepSeparately(item.id);
    await settled(copies);
    const kept = listedFields(copies.getSnapshot().items);
    expect(kept.map(field => [field.name, field.channels, field.separate])).toEqual([["BBBC007-a9", ["c01", "c02"], true]]);
    expect(additions(copies.getSnapshot().items)).toHaveLength(1);
  });
  it("shows two files of different content for one channel of a field as a conflict of that field only", async () => {
    const list = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage: null});
    list.add([file("BBBC007-a9-C01.tif", 1), file("BBBC007-a9-C02.tif", 3), file("BBBC007-a9_c01.tif", 5), file("BBBC007-f9620-C01.tif", 7), file("BBBC007-f9620-C02.tif", 9)]);
    await settled(list);
    const fields = listedFields(list.getSnapshot().items), a9 = fields.find(field => field.name === "BBBC007-a9")!;
    expect(a9.conflicts.map(value => [value.channel, value.items.map(item => item.name)])).toEqual([["c01", ["BBBC007-a9-C01.tif", "BBBC007-a9_c01.tif"]]]);
    // Both candidates and the field's other stain are the field's files; the other field has no conflict.
    expect(a9.items.map(item => item.name).sort()).toEqual(["BBBC007-a9-C01.tif", "BBBC007-a9-C02.tif", "BBBC007-a9_c01.tif"]);
    expect(fields.find(field => field.name === "BBBC007-f9620")?.conflicts).toEqual([]);
    // Keeping one (removing the other from the list) resolves it.
    list.remove(a9.conflicts[0].items[1].id);
    expect(listedFields(list.getSnapshot().items).find(field => field.name === "BBBC007-a9")?.conflicts).toEqual([]);
  });
  it("the first opening of a page keeps files chosen while the workspace loaded, beside the names kept from before", async () => {
    const storage = memoryStorage();storage.setItem("cytellect.intake.v1.w", JSON.stringify(["old_c1.tif", "A01_c1.tif"]));
    const list = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage});
    list.add([file("A01_c1.tif", 1)]);
    await settled(list);
    list.open("w", true);
    expect(list.getSnapshot().items.map(item => [item.name, item.state])).toEqual([["old_c1.tif", "再選択"], ["A01_c1.tif", "追加待ち"]]);
    // The file that was kept goes on in its selection; a file chosen next is one of another.
    list.add([file("A01_c2.tif", 3)]);
    expect(list.getSnapshot().items.map(item => item.round)).toEqual([1, 1, 3]);
    // Another workspace's list starts from its own names only.
    list.open("other");
    expect(list.getSnapshot().items).toEqual([]);
  });
  it("keeps the cell a file was chosen in over a reload, so choosing it again goes where it was going (independent review)", async () => {
    const storage = memoryStorage(), control = {run_id: "r1", group_id: "c", sample: null};
    const list = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage});
    list.open("w");
    list.add([file("BBBC007-a9-C01.tif", 1)], control);
    list.add([file("plain_c1.tif", 3)]);
    await settled(list);
    // A reload: another list reads the same storage. The names come back with their cells.
    const reloaded = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage});
    reloaded.open("w", true);
    expect(reloaded.getSnapshot().items.map(item => [item.name, item.state, item.target?.group_id ?? null])).toEqual([["BBBC007-a9-C01.tif", "再選択", "c"], ["plain_c1.tif", "再選択", null]]);
    reloaded.replace(reloaded.getSnapshot().items[0].id, file("BBBC007-a9-C01.tif", 1));
    await settled(reloaded);
    expect(listedFields(reloaded.getSnapshot().items).map(field => [field.name, field.target?.group_id ?? null])).toEqual([["BBBC007-a9", "c"]]);
    // Names kept by an earlier version (plain strings) are read as names without a cell; anything else is ignored.
    storage.setItem("cytellect.intake.v1.old", JSON.stringify(["old_c1.tif", {name: 3}, {name: "bad_c1.tif", target: {run_id: 1}}]));
    reloaded.open("old");
    expect(reloaded.getSnapshot().items.map(item => [item.name, item.target])).toEqual([["old_c1.tif", null], ["bad_c1.tif", null]]);
  });
  it("a file chosen again after a reload goes where it was going, however it is chosen (independent review, round 4)", async () => {
    const storage = memoryStorage(), control = {run_id: "r1", group_id: "c", sample: null}, treated = {run_id: "r1", group_id: "t", sample: null};
    const first = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage});
    first.open("w");
    // The same file names in two cells (two condition folders), one of them from a folder choice.
    first.add([file("field1-C01.tif", 1), file("field1-C02.tif", 3)], control);
    first.add([file("field1-C01.tif", 5), file("field1-C02.tif", 7)], treated);
    const inFolder = file("solo_c1.tif", 9);Object.defineProperty(inFolder, "webkitRelativePath", {value: "Rep1/treated/solo_c1.tif"});
    first.add([inFolder], treated);
    await settled(first);
    const reload = () => {const list = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage});list.open("w", true);return list;};
    // 「画像を追加」 (no cell): each file takes the place, the cell and the path of a kept name, one row per file.
    const general = reload();
    general.add([file("field1-C01.tif", 1), file("field1-C02.tif", 3), file("solo_c1.tif", 9)]);
    await settled(general);
    expect(general.getSnapshot().items.map(item => [item.name, item.state, item.target?.group_id ?? null])).toEqual([
      ["field1-C01.tif", "再選択", "t"], ["field1-C02.tif", "再選択", "t"],
      ["field1-C01.tif", "追加待ち", "c"], ["field1-C02.tif", "追加待ち", "c"], ["Rep1/treated/solo_c1.tif", "追加待ち", "t"]]);
    // The file from the folder is added under the path it was first chosen with (its pending row has that name).
    expect(additions(general.getSnapshot().items).flatMap(value => value.items.map(item => intakePath(item.file!)))).toContain("Rep1/treated/solo_c1.tif");
    // Chosen again in 処理's cell: only 処理's kept rows are taken; 対照's stay to be chosen.
    const cell = reload();
    cell.add([file("field1-C01.tif", 5), file("field1-C02.tif", 7)], treated);
    await settled(cell);
    expect(cell.getSnapshot().items.filter(item => item.state === "再選択").map(item => [item.name, item.target?.group_id ?? null])).toEqual([
      ["field1-C01.tif", "c"], ["field1-C02.tif", "c"], ["Rep1/treated/solo_c1.tif", "t"]]);
    // The row's own 「選択」 keeps the folder path too.
    const row = cell.getSnapshot().items.find(item => item.name === "Rep1/treated/solo_c1.tif")!;
    cell.replace(row.id, file("solo_c1.tif", 9));
    await settled(cell);
    expect(cell.getSnapshot().items.find(item => item.id === row.id)).toMatchObject({name: "Rep1/treated/solo_c1.tif", state: "追加待ち", target: treated});
  });
  it("a file chosen again is recognised by its size and time, not by its name alone (independent review, round 5)", async () => {
    const storage = memoryStorage(), control = {run_id: "r1", group_id: "c", sample: null}, treated = {run_id: "r1", group_id: "t", sample: null};
    const first = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage});
    first.open("w");
    // Two condition folders with the same file names; one more file from a folder choice.
    first.add([file("field1-C01.tif", 1), file("field1-C02.tif", 3)], control);
    first.add([file("field1-C01.tif", 5), file("field1-C02.tif", 7)], treated);
    const inFolder = file("solo_c1.tif", 9);Object.defineProperty(inFolder, "webkitRelativePath", {value: "Rep1/treated/solo_c1.tif"});
    first.add([inFolder], treated);
    await settled(first);
    // Only the name, the selection, the cell, the size and the time are kept: never the content.
    expect(JSON.parse(storage.values.get("cytellect.intake.v1.w")!)[0]).toEqual({name: "field1-C01.tif", round: 1, target: control, size: 2, modified: 1_700_000_000_001});
    const reload = () => {const list = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage});list.open("w", true);return list;};
    // 処理's files chosen with 「画像を追加」 take 処理's rows, although 対照's rows of the same names come first.
    const general = reload();
    general.add([file("field1-C01.tif", 5), file("field1-C02.tif", 7)]);
    await settled(general);
    expect(general.getSnapshot().items.map(item => [item.name, item.state, item.target?.group_id ?? null])).toEqual([
      ["field1-C01.tif", "再選択", "c"], ["field1-C02.tif", "再選択", "c"], ["Rep1/treated/solo_c1.tif", "再選択", "t"],
      ["field1-C01.tif", "追加待ち", "t"], ["field1-C02.tif", "追加待ち", "t"]]);
    // Another file that only shares a name with a kept one takes neither its cell nor its folder path.
    const other = reload();
    other.add([file("solo_c1.tif", 11), file("field1-C01.tif", 13)]);
    await settled(other);
    expect(other.getSnapshot().items.filter(item => item.file).map(item => [item.name, item.target])).toEqual([["solo_c1.tif", null], ["field1-C01.tif", null]]);
    expect(other.getSnapshot().items.filter(item => item.state === "再選択")).toHaveLength(5);
    // The kept rows survive another reload with their size and time.
    expect(reload().getSnapshot().items.find(item => item.name === "Rep1/treated/solo_c1.tif")).toMatchObject({state: "再選択", size: 2, modified: 1_700_000_000_009});
  });
  it("kept names that the file cannot tell apart are left to their own 「選択」 (independent review, round 5)", async () => {
    const storage = memoryStorage(), control = {run_id: "r1", group_id: "c", sample: null}, treated = {run_id: "r1", group_id: "t", sample: null};
    const first = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage});
    first.open("w");
    // The same name, size and time in two cells, with different content (files exported together).
    const twin = () => new File([new Uint8Array([5, 6])], "field1-C01.tif", {lastModified: 1_700_000_000_001});
    first.add([file("field1-C01.tif", 1)], control);
    first.add([twin()], treated);
    await settled(first);
    // Each reload starts from the names kept by the first page.
    const keptNames = storage.values.get("cytellect.intake.v1.w")!;
    const reload = () => {storage.setItem("cytellect.intake.v1.w", keptNames);const list = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage});list.open("w", true);return list;};
    const general = reload();
    general.add([file("field1-C01.tif", 1)]);
    await settled(general);
    // No cell is guessed: both rows wait, and the file is listed without a cell.
    expect(general.getSnapshot().items.map(item => [item.state === "再選択", item.target?.group_id ?? null])).toEqual([[true, "c"], [true, "t"], [false, null]]);
    // Chosen in 処理's cell, or with the row's own 「選択」, it is the researcher's choice.
    const cell = reload();
    cell.add([twin()], treated);
    await settled(cell);
    expect(cell.getSnapshot().items.map(item => [item.state === "再選択", item.target?.group_id ?? null])).toEqual([[true, "c"], [false, "t"]]);
    // A name kept without a size and time (an earlier version) is taken by the same name only, never by a file name inside a folder path.
    storage.setItem("cytellect.intake.v1.old", JSON.stringify(["Rep1/treated/old_c1.tif", "plain_c1.tif"]));
    const old = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage});
    old.open("old");
    old.add([file("old_c1.tif", 3), file("plain_c1.tif", 5)]);
    await settled(old);
    expect(old.getSnapshot().items.map(item => [item.name, item.state])).toEqual([["Rep1/treated/old_c1.tif", "再選択"], ["old_c1.tif", "追加待ち"], ["plain_c1.tif", "追加待ち"]]);
  });
  it("a copy whose original is removed from the list is no longer a copy: it becomes the image", async () => {
    const list = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage: null});
    list.add([file("BBBC007-a9-C01.tif", 1), file("copy/BBBC007-a9-C01.tif", 1)]);
    await settled(list);
    const [original, copy] = list.getSnapshot().items;
    expect(copy).toMatchObject({state: "同一内容", sameAs: "BBBC007-a9-C01.tif"});
    list.remove(original.id);
    await settled(list);
    expect(list.getSnapshot().items).toEqual([expect.objectContaining({name: "copy/BBBC007-a9-C01.tif", state: "追加待ち", sameAs: null})]);
  });
  it("finds a copy of a registered field, replaces an unreadable file in its row, and records a separate acquisition", async () => {
    const digest = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new Uint8Array([1, 2]))), value => value.toString(16).padStart(2, "0")).join("");
    const list = createIntakeList({inspect: async value => judge(value), known: () => new Map([[digest, "BBBC007-a9"]]), storage: null});
    list.add([file("BBBC007-a9-C01.tif", 1), file("test-truncated-DRAQ.tif", 11)]);
    await settled(list);
    const [copy, broken] = list.getSnapshot().items;
    expect(copy).toMatchObject({state: "同一内容", sameAs: "BBBC007-a9"});
    list.replace(broken.id, file("A01-DRAQ.tif", 31));
    await settled(list);
    expect(list.getSnapshot().items[1]).toMatchObject({id: broken.id, name: "A01-DRAQ.tif", state: "追加待ち"});
    list.keepSeparately(copy.id);
    await settled(list);
    expect(list.getSnapshot().items[0]).toMatchObject({state: "追加待ち", separate: true});
  });
  /** A judgement that ends when the test says so, and the files that were sent to it. */
  function heldJudgement() {
    const sent: string[] = [], waiting: Array<() => void> = [];
    return {sent, inspect: (value: File) => {sent.push(value.name);return new Promise<Inspection>(resolve => waiting.push(() => resolve(judge(value))));},
      release: () => {for (const end of waiting.splice(0)) end();}};
  }
  const settling = async () => {for (let i = 0; i < 10; i++) await flush();};
  it("judges one file at a time, or as many as the Web service asks for", async () => {
    const files = () => [1, 3, 5, 7, 9, 11].map(byte => file(`A0${byte}-DAPI.tif`, byte));
    for (const [concurrent, first] of [[undefined, 1], [4, 4]] as const) {
      const held = heldJudgement(), list = createIntakeList({inspect: held.inspect, concurrent, known: () => new Map(), storage: null});
      list.add(files());
      await settling();
      expect(held.sent).toHaveLength(first);
      for (let i = 0; i < 6; i++) {held.release();await settling();}
      expect(list.getSnapshot().items.map(item => item.state)).toEqual(Array(6).fill("追加待ち"));
    }
  });
  it("of files read at once, the first in the list is the original and the others are copies, whichever is read first", async () => {
    const held = heldJudgement(), list = createIntakeList({inspect: held.inspect, concurrent: 4, known: () => new Map(), storage: null});
    const slow = file("BBBC007-a9-C01.tif", 1), read = slow.arrayBuffer.bind(slow);
    slow.arrayBuffer = async () => {for (let i = 0; i < 5; i++) await flush();return read();};
    const copy = file("copy/BBBC007-a9-C01.tif", 1), copyRead = vi.spyOn(copy, "arrayBuffer");
    list.add([slow, copy, file("BBBC007-a9-C02.tif", 3)]);
    await settling();
    const states = () => list.getSnapshot().items.map(item => [item.name, item.state, item.sameAs]);
    // The copy is known before the judgement of the original ends, and is not judged itself.
    expect(states()).toEqual([["BBBC007-a9-C01.tif", "読み込み中", null], ["copy/BBBC007-a9-C01.tif", "同一内容", "BBBC007-a9-C01.tif"], ["BBBC007-a9-C02.tif", "読み込み中", null]]);
    // Another row removed meanwhile leaves it alone: its original is still in the list.
    list.remove(list.getSnapshot().items[2].id);
    await settling();
    expect(states()[1]).toEqual(["copy/BBBC007-a9-C01.tif", "同一内容", "BBBC007-a9-C01.tif"]);
    expect(copyRead).toHaveBeenCalledTimes(1);
    held.release();await settling();
    expect(states()).toEqual([["BBBC007-a9-C01.tif", "追加待ち", null], ["copy/BBBC007-a9-C01.tif", "同一内容", "BBBC007-a9-C01.tif"]]);
    expect(held.sent).toEqual(["BBBC007-a9-C01.tif", "BBBC007-a9-C02.tif"]);
  });
  it.each([undefined, 4])("a file whose judgement fails stays the original of its copies (%s at once)", async concurrent => {
    const inspect = vi.fn(async (value: File) => {await flush();if (value.name === "BBBC007-a9-C01.tif") throw new Error("not answered");return judge(value);});
    const list = createIntakeList({inspect, concurrent, known: () => new Map(), storage: null});
    list.add([file("BBBC007-a9-C01.tif", 1), file("copy/BBBC007-a9-C01.tif", 1), file("BBBC007-a9-C02.tif", 3)]);
    await settling();await settling();
    const states = () => list.getSnapshot().items.map(item => [item.name, item.state, item.sameAs]);
    const original = ["BBBC007-a9-C01.tif", "追加待ち", null], copy = ["copy/BBBC007-a9-C01.tif", "同一内容", "BBBC007-a9-C01.tif"];
    expect(states()).toEqual([original, copy, ["BBBC007-a9-C02.tif", "追加待ち", null]]);
    // Another row removed, or a copy chosen later, does not make a second image of it.
    list.remove(list.getSnapshot().items[2].id);
    list.add([file("later/BBBC007-a9-C01.tif", 1)]);
    await settling();await settling();
    expect(states()).toEqual([original, copy, ["later/BBBC007-a9-C01.tif", "同一内容", "BBBC007-a9-C01.tif"]]);
    expect(inspect).toHaveBeenCalledTimes(2);
  });
  it("reads no more at once than one file of the largest size, and goes on after a file that cannot be read", async () => {
    const held = heldJudgement(), list = createIntakeList({inspect: held.inspect, concurrent: 4, known: () => new Map(), storage: null});
    const large = [1, 3, 5].map(byte => Object.defineProperty(file(`A0${byte}-dna.tif`, byte), "size", {value: 120 * 1024 * 1024}));
    large[0].arrayBuffer = async () => {throw new DOMException("gone", "NotReadableError");};
    list.add([...large, file("A07-dna.tif", 7)]);
    await settling();
    // The first could not be read and left its place: the next two are 240 MiB together, all three would be 360.
    expect(held.sent).toEqual(["A03-dna.tif", "A05-dna.tif", "A07-dna.tif"]);
    held.release();await settling();
    expect(list.getSnapshot().items.map(item => item.state)).toEqual(Array(4).fill("追加待ち"));
    const three = heldJudgement(), again = createIntakeList({inspect: three.inspect, concurrent: 4, known: () => new Map(), storage: null});
    again.add([1, 3, 5].map(byte => Object.defineProperty(file(`B0${byte}-dna.tif`, byte), "size", {value: 120 * 1024 * 1024})));
    await settling();
    expect(three.sent).toEqual(["B01-dna.tif", "B03-dna.tif"]);
    three.release();await settling();
    expect(three.sent).toHaveLength(3);
  });
  it("names the files not yet added after a reload, without keeping their contents, and reports an empty choice", async () => {
    const storage = memoryStorage(), diagnose = vi.fn();
    const list = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage, diagnose});
    list.open("w1");
    expect(list.add([])).toEqual({received: 0, images: 0});
    list.add([file("BBBC007-a9-C01.tif", 1), file("BBBC007-a9-C02.tif", 3)]);
    await settled(list);
    expect(diagnose).toHaveBeenLastCalledWith({received: 2, relative_paths: 0, images: 2, listed: 2});
    expect(JSON.stringify(diagnose.mock.calls)).not.toContain("BBBC007");
    const reopened = createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage});
    reopened.open("w1");
    expect(reopened.getSnapshot().items.map(item => [item.name, item.state, item.file])).toEqual([["BBBC007-a9-C01.tif", "再選択", null], ["BBBC007-a9-C02.tif", "再選択", null]]);
    // Choosing the file again takes the place of its row.
    reopened.add([file("BBBC007-a9-C01.tif", 1)]);
    await settled(reopened);
    expect(reopened.getSnapshot().items.map(item => item.state)).toEqual(["再選択", "追加待ち"]);
    reopened.clear();
    expect(storage.values.size).toBe(0);
  });
});

describe("the fields the researcher shows in the list (cloud unit F8)", () => {
  const create = (storage: ReturnType<typeof memoryStorage> | null = null) => createIntakeList({inspect: async value => judge(value), known: () => new Map(), storage});
  const listed = (list: ReturnType<typeof create>) => listedFields(list.getSnapshot().items).map(field => [field.name, field.colours.join(" · ")]);
  /** The files of a row, as the row's mark and 「分ける」 name them. */
  const ids = (list: ReturnType<typeof create>, ...names: string[]) => list.getSnapshot().items.filter(item => names.includes(item.name)).map(item => item.id);
  const unknown = ["A01_KRAS.tif", "A01_LC3.tif", "A02_KRAS.tif", "A02_LC3.tif"];

  it("rows joined once join all files named alike in their selection, and 「元に戻す」 takes it back", async () => {
    const list = create();
    list.add(unknown.map((name, index) => file(name, index * 2 + 1)));
    await settled(list);
    expect(breakdown(list.getSnapshot().items)).toBe("受け取り：4 · 画像：4（4 視野）");
    list.getSnapshot().items.shown!.join(ids(list, "A01_KRAS.tif", "A01_LC3.tif"));
    expect(breakdown(list.getSnapshot().items)).toBe("受け取り：4 · 画像：4（2 視野）");
    expect(listed(list)).toEqual([["A01", "KRAS · LC3"], ["A02", "KRAS · LC3"]]);
    // Files chosen later are not touched: they may be those of another sample.
    list.add([file("A03_KRAS.tif", 21), file("A03_LC3.tif", 23)]);
    await settled(list);
    expect(listed(list)).toEqual([["A01", "KRAS · LC3"], ["A02", "KRAS · LC3"], ["A03_KRAS", "c1"], ["A03_LC3", "c1"]]);
    // Registration receives the fields and channels that the list shows.
    const [addition] = additions(list.getSnapshot().items);
    expect(addition.items.map(item => {const place = addition.places.get(item.id)!;return `${place.key}: ${place.token}`;})).toEqual(["A01: kras", "A01: lc3", "A02: kras", "A02: lc3"]);
    list.getSnapshot().items.shown!.undo();
    expect(listed(list)).toHaveLength(6);
    expect(list.getSnapshot().items.shown!.decisions).toEqual([]);
  });
  it("a row taken apart takes the rows made in the same way with it", async () => {
    const list = create();
    list.add(["B1_C1.tif", "B1_C2.tif", "B4_C1.tif", "B4_C2.tif"].map((name, index) => file(name, index * 2 + 1)));
    await settled(list);
    expect(listed(list)).toEqual([["B1", "c1 · c2"], ["B4", "c1 · c2"]]);
    list.getSnapshot().items.shown!.split(ids(list, "B1_C1.tif", "B1_C2.tif"));
    expect(listed(list).map(([name]) => name)).toEqual(["B1_C1", "B1_C2", "B4_C1", "B4_C2"]);
    list.getSnapshot().items.shown!.undo();
    expect(listed(list)).toHaveLength(2);
  });
  it("stains chosen one folder at a time under the same names become one field when they are joined", async () => {
    const list = create();
    list.add([file("img1.tif", 1), file("img2.tif", 3)]);
    list.add([file("img1.tif", 5), file("img2.tif", 7)]);
    await settled(list);
    expect(listedFields(list.getSnapshot().items).map(field => [field.name, field.repeated])).toEqual([["img1", false], ["img1", true], ["img2", false], ["img2", true]]);
    list.getSnapshot().items.shown!.join(ids(list, "img1.tif"));
    expect(listedFields(list.getSnapshot().items).map(field => [field.name, field.colours, field.repeated, field.items.map(item => item.selection)])).toEqual([["img1", ["c1", "c2"], false, [1, 2]], ["img2", ["c1", "c2"], false, [1, 2]]]);
    expect(additions(list.getSnapshot().items)).toHaveLength(1);
  });
  it("joins nothing across the cells of the experiment", async () => {
    const control = {run_id: "r1", group_id: "c", sample: null}, treated = {run_id: "r1", group_id: "t", sample: null}, list = create();
    list.add([file("A01_KRAS.tif", 1), file("A01_LC3.tif", 3), file("A02_KRAS.tif", 5)], control);
    list.add([file("A02_LC3.tif", 7)], treated);
    await settled(list);
    const rows = () => listedFields(list.getSnapshot().items).map(field => [field.name, field.colours.join(), field.target?.group_id]);
    list.getSnapshot().items.shown!.join(ids(list, "A01_KRAS.tif", "A01_LC3.tif"));
    expect(rows()).toEqual([["A01", "KRAS,LC3", "c"], ["A02_KRAS", "KRAS", "c"], ["A02_LC3", "c1", "t"]]);
    // The two files of A02 go to two cells: they are two fields, also when they are marked together.
    list.getSnapshot().items.shown!.join(ids(list, "A02_KRAS.tif", "A02_LC3.tif"));
    expect(rows()).toEqual([["A01", "KRAS,LC3", "c"], ["A02", "KRAS", "c"], ["A02", "LC3", "t"]]);
  });
  it("keeps what was shown over a reload with the names, and forgets it with the last file", async () => {
    const storage = memoryStorage(), before = create(storage);
    before.open("w");
    before.add(unknown.map((name, index) => file(name, index * 2 + 1)));
    await settled(before);
    before.getSnapshot().items.shown!.join(ids(before, "A01_KRAS.tif", "A01_LC3.tif"));
    const list = create(storage);
    list.open("w");
    expect(list.getSnapshot().items.map(item => item.state)).toEqual(Array(4).fill("再選択"));
    list.add(unknown.map((name, index) => file(name, index * 2 + 1)));
    await settled(list);
    expect(listed(list)).toEqual([["A01", "KRAS · LC3"], ["A02", "KRAS · LC3"]]);
    // Added files leave the list; the rule goes on for the others.
    list.clear(ids(list, "A01_KRAS.tif", "A01_LC3.tif"));
    expect(listed(list)).toEqual([["A02", "KRAS · LC3"]]);
    list.clear();
    expect(storage.values.size).toBe(0);
    list.add([file("A05_KRAS.tif", 31), file("A05_LC3.tif", 33)]);
    await settled(list);
    expect(listed(list)).toHaveLength(2);
    // Another workspace, or a kept value that is no decision, starts from the names alone.
    storage.setItem("cytellect.intake.v1.other", JSON.stringify([{name: "a.tif", round: 1}]));
    storage.setItem("cytellect.intake.fields.v1.other", JSON.stringify({decisions: [{kind: "join"}, 3, {kind: "x", files: [{round: 1, name: "a.tif"}, {round: 1, name: "b.tif"}]}, {kind: "join", files: [{round: 1, name: "a.tif"}, 3]}], gone: [{name: "b.tif"}, "c.tif"]}));
    list.open("other");
    expect([list.getSnapshot().items.shown!.decisions, list.getSnapshot().items.shown!.gone]).toEqual([[], []]);
  });
  it("a selection chosen again after a reload is the same one, and files chosen after it are another", async () => {
    const storage = memoryStorage(), names = ["img1.tif", "img2.tif"], first = names.map((name, index) => file(name, index * 2 + 1)), second = names.map((name, index) => file(name, index * 2 + 11)), before = create(storage);
    before.open("w");
    before.add(first);before.add(second);
    await settled(before);
    before.getSnapshot().items.shown!.join([before.getSnapshot().items[0].id, before.getSnapshot().items[2].id]);
    const joined = [["img1", "c1 · c2"], ["img2", "c1 · c2"]];
    expect(listed(before)).toEqual(joined);
    // Each image with its row's own 「選択」, or all with 「画像を追加」.
    const rows = create(storage);
    rows.open("w");
    for (const [index, value] of [...first, ...second].entries()) rows.replace(rows.getSnapshot().items[index].id, value);
    await settled(rows);
    expect(listed(rows)).toEqual(joined);
    const together = create(storage);
    together.open("w");
    together.add([...first, ...second]);
    await settled(together);
    expect(listed(together)).toEqual(joined);
    together.add(names.map((name, index) => file(name, index * 2 + 21)));
    await settled(together);
    expect(listed(together)).toEqual([["img1", "c1 · c2"], ["img1", "c1"], ["img2", "c1 · c2"], ["img2", "c1"]]);
    // The number of a selection that left the list is not given to another one.
    together.remove(ids(together, "img1.tif")[2]);together.remove(ids(together, "img2.tif")[2]);
    const [, , ...later] = together.getSnapshot().items.map(item => item.id);
    for (const id of later) together.remove(id);
    const last = create(storage);
    last.open("w");
    last.add(names.map((name, index) => file(name, index * 2 + 31)));
    await settled(last);
    expect(new Set(last.getSnapshot().items.map(item => item.round))).toEqual(new Set([1, 3]));
  });
  it("the names that left the list of one workspace say nothing in another, and come back with it", async () => {
    const storage = memoryStorage(), days = ["day_1_c1.tif", "day_1_c2.tif", "day_2_c1.tif", "day_2_c2.tif"], choose = () => days.map((name, index) => file(name, index * 2 + 1)), list = create(storage);
    list.open("w1");
    list.add(choose());
    await settled(list);
    list.remove(ids(list, "day_2_c2.tif")[0]);
    expect(listed(list)).toEqual([["day-1", "c1 · c2"], ["day-2", "c1"]]);
    list.open("w2");
    list.add(choose().slice(0, 3));
    await settled(list);
    // Here one image of day 2 was never chosen, and c1 and c2 may as well be cages.
    expect(listed(list)).toHaveLength(3);
    const reloaded = create(storage);
    reloaded.open("w1");
    reloaded.add(choose().slice(0, 3));
    await settled(reloaded);
    expect(listed(reloaded)).toEqual([["day-1", "c1 · c2"], ["day-2", "c1"]]);
  });
  it("tells rows of the same file name apart by their folders", async () => {
    const list = create(), chosen = (path: string, byte: number) => Object.defineProperty(file(path.split("/").at(-1)!, byte), "webkitRelativePath", {value: path});
    list.add([chosen("day1/WT/01.tif", 1), chosen("day1/KO/01.tif", 3), chosen("day2/KO/01.tif", 5), chosen("day2/KO/02.tif", 7)]);
    await settled(list);
    expect(listedFields(list.getSnapshot().items).map(field => field.name).sort()).toEqual(["02", "WT/01", "day1/KO/01", "day2/KO/01"]);
  });
  /** A small RGB header (photometric 2); what its pixels show is told by the test. */
  const rgb = (name: string, byte: number) => new File([Uint8Array.of(0x49, 0x49, 42, 0, 8, 0, 0, 0, 1, 0, 6, 1, 3, 0, 1, 0, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, byte)], name);
  it("puts only files together that hold one colour each: an RGB image with several is a field of its own", async () => {
    const list = createIntakeList({inspect: async value => judge(value), colours: async value => value.name.includes("GFP") ? 3 : value.name.includes("Cy5") ? Promise.reject(new Error("unreadable")) : 1, known: () => new Map(), storage: null});
    list.add([rgb("A01_DAPI.tif", 1), rgb("A01_GFP.tif", 2), rgb("A01_Cy5.tif", 3), rgb("B1_c1.tif", 4), rgb("B1_c2.tif", 5)]);
    await settled(list);
    expect(list.getSnapshot().items.map(item => item.colours)).toEqual([1, 3, null, 1, 1]);
    expect(listed(list)).toEqual([["A01", "DAPI · Cy5"], ["A01_GFP", "c1"], ["B1", "c1 · c2"]]);
  });
  it("by a letter and a number files are joined only when the whole set makes it plain, and a file that cannot be read changes nothing", async () => {
    const list = createIntakeList({inspect: async value => value.name.startsWith("m2") ? {role: "image", shape: [value.name.includes("c1") ? 400 : 200, 400]} : judge(value), known: () => new Map(), storage: null});
    list.add(["day1_c1.tif", "day1_c2.tif", "day2_c1.tif"].map((name, index) => file(name, index * 2 + 1)));
    await settled(list);
    // One image of day2 is missing: c1 and c2 may as well be cages.
    expect(listed(list).map(([name]) => name)).toEqual(["day1_c1", "day1_c2", "day2_c1"]);
    const whole = create();
    whole.add([file("day1_c1.tif", 1), file("day1_c2.tif", 3), file("day2_c1.tif", 5), file("day2_c2.tif", 7)]);
    await settled(whole);
    expect(listed(whole).map(([name]) => name)).toEqual(["day1", "day2"]);
    // The same with an image that cannot be read, and once its row was taken out.
    const broken = createIntakeList({inspect: async value => value.name === "day2_c2.tif" ? {role: "unreadable", code: "unsupported_or_invalid_region_image"} : judge(value), known: () => new Map(), storage: null});
    broken.add(["day1_c1.tif", "day1_c2.tif", "day2_c1.tif", "day2_c2.tif"].map((name, index) => file(name, index * 2 + 1)));
    await settled(broken);
    expect(listed(broken)).toEqual([["day1", "c1 · c2"], ["day2", "c1"]]);
    broken.clear(ids(broken, "day2_c2.tif"));
    expect(listed(broken)).toEqual([["day1", "c1 · c2"], ["day2", "c1"]]);
    // Taking a surplus image out of the list brings the others together; taking a good one out leaves them together.
    const surplus = create();
    surplus.add([...["day1_c1.tif", "day1_c2.tif", "day1_c3.tif", "day2_c1.tif", "day2_c2.tif"].map((name, index) => file(name, index * 2 + 1))]);
    await settled(surplus);
    expect(listed(surplus)).toHaveLength(5);
    surplus.remove(ids(surplus, "day1_c3.tif")[0]);
    expect(listed(surplus)).toEqual([["day1", "c1 · c2"], ["day2", "c1 · c2"]]);
    surplus.remove(ids(surplus, "day2_c2.tif")[0]);
    expect(listed(surplus)).toEqual([["day1", "c1 · c2"], ["day2", "c1"]]);
    // Images of another size are not two colours of one field.
    list.clear();
    list.add([file("m1_c1.tif", 21), file("m1_c2.tif", 23), file("m2_c1.tif", 25), file("m2_c2.tif", 27)]);
    await settled(list);
    expect(listed(list)).toHaveLength(4);
  });
  it("offers rows to be joined only where there is something to join", async () => {
    const offered = async (...names: string[]) => {
      const list = create();
      list.add(names.map((name, index) => file(name, index * 2 + 1)));
      await settled(list);
      const fields = listedFields(list.getSnapshot().items), open = joinable(fields);
      return fields.filter(field => open.has(field.key)).map(field => field.name);
    };
    // Complete fields, also where one of them lacks a colour, and one file.
    expect(await offered("A01_DAPI.tif", "A01_GFP.tif", "A02_DAPI.tif", "A02_GFP.tif", "A03_DAPI.tif", "A03_GFP.tif", "A04_DAPI.tif")).toEqual([]);
    expect(await offered("A01_DAPI.tif")).toEqual([]);
    // Images of one colour each, whatever their names say, and a file beside the field it may belong to.
    expect(await offered("a.tif", "b.tif")).toEqual(["a", "b"]);
    expect(await offered("r01c01f01p01rc1-ch1sk1.tif", "r01c01f01p01rc2-ch1sk1.tif")).toHaveLength(2);
    expect(await offered("A01_DAPI.tif", "A01_GFP.tif", "x.tif")).toEqual(["A01", "x"]);
  });
  it("shows a merged picture in the row of its field, not as a channel, and takes it out of the list with that field", async () => {
    const list = createIntakeList({inspect: async value => judge(value), colours: async value => value.name.includes("merge") ? 3 : 1, known: () => new Map(), storage: null});
    list.add(["A01_DAPI.tif", "A01_GFP.tif", "A01_merge.tif", "A02_DAPI.tif", "A02_GFP.tif", "A02_merge.tif"].map(rgb));
    // Until its pixels are read it is an image like any other.
    expect(listed(list)).toEqual([["A01", "DAPI · GFP"], ["A01_merge", "c1"], ["A02", "DAPI · GFP"], ["A02_merge", "c1"]]);
    await settled(list);
    const [field, ...others] = listedFields(list.getSnapshot().items);
    expect(others.map(({name}) => name)).toEqual(["A02"]);
    expect([field.colours, field.composites.map(item => item.name), field.items.length]).toEqual([["DAPI", "GFP"], ["A01_merge.tif"], 3]);
    // It is none of the files to register. A01 was added and A02 refused: only A01's picture leaves with its field.
    const [addition] = additions(list.getSnapshot().items), name = (id: string) => list.getSnapshot().items.find(item => item.id === id)!.name, added = ids(list, "A01_DAPI.tif", "A01_GFP.tif");
    expect(addition.items.map(item => item.name)).toEqual(["A01_DAPI.tif", "A01_GFP.tif", "A02_DAPI.tif", "A02_GFP.tif"]);
    expect(picturesOf(addition, new Set(added)).map(name)).toEqual(["A01_merge.tif"]);
    list.clear([...addition.items.map(item => item.id), ...ids(list, "A01_merge.tif")]);
    expect(listed(list)).toEqual([["A02_merge", "c1"]]);
  });
  it("names two channels of one stain apart in the row and in what is registered", async () => {
    const list = create();
    list.add([file("s1_GFP.tif", 1)]);list.add([file("s1_GFP.tif", 3)]);
    await settled(list);
    list.getSnapshot().items.shown!.join(list.getSnapshot().items.map(item => item.id));
    expect(listed(list)).toEqual([["s1", "GFP · GFP 2"]]);
    expect([...additions(list.getSnapshot().items)[0].places.values()].map(({token, stain}) => [token, stain])).toEqual([["gfp", "GFP"], ["gfp-2", "GFP"]]);
  });
});
