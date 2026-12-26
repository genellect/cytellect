import {describe, expect, it} from "vitest";
import {droppedFiles, intakePath, type DropSource} from "./dropped-files";

// Stand-ins for the browser's file system entries: names and bytes only, no image content.
const tif = (name: string) => new File([new Uint8Array([1, 2, 3])], name, {type: "image/tiff"});
const fileEntry = (fullPath: string, file: File) => ({isFile: true, isDirectory: false, fullPath, name: file.name, file: (done: (value: File) => void) => done(file)});
/** A folder whose reader hands out one entry per call, then an empty batch. */
const folderEntry = (fullPath: string, children: unknown[]) => ({isFile: false, isDirectory: true, fullPath, name: fullPath.split("/").at(-1),
  createReader: () => {let next = 0; return {readEntries: (done: (value: unknown[]) => void) => done(children.slice(next, ++next))};}});
const item = (entry: unknown, file: File | null) => ({kind: "file" as const, getAsFile: () => file, webkitGetAsEntry: () => entry as FileSystemEntry});

describe("dropped files", () => {
  it("reads a dropped folder recursively and keeps each file's path inside it, as the folder button does", async () => {
    const top = tif("A01_DAPI.tif"), nested = tif("A01_NCL.tif");
    const folder = folderEntry("/plate", [fileEntry("/plate/A01_DAPI.tif", top), folderEntry("/plate/run2", [fileEntry("/plate/run2/A01_NCL.tif", nested)])]);
    // A folder item also offers an empty File; it is not added.
    const {files, unopened} = await droppedFiles({items: [item(folder, new File([], "plate"))], files: []});
    expect(files.map(intakePath).sort()).toEqual(["plate/A01_DAPI.tif", "plate/run2/A01_NCL.tif"]);expect(unopened).toEqual([]);
  });

  it("adds dropped files by name and ignores dropped text", async () => {
    const first = tif("B02_c1.tif"), second = tif("B02_c2.tif");
    const text = {kind: "string" as const, getAsFile: () => null, webkitGetAsEntry: () => null};
    const {files} = await droppedFiles({items: [item(fileEntry("/B02_c1.tif", first), first), text, item(null, second)], files: [first, second]} as DropSource);
    expect(files).toEqual([first, second]);
    expect(files.map(intakePath)).toEqual(["B02_c1.tif", "B02_c2.tif"]);
  });

  it("uses the dropped file list where the browser offers no items", async () => {
    const only = tif("C03.tif");
    expect(await droppedFiles({files: [only]})).toEqual({files: [only], unopened: []});
  });

  it("takes the others and names what cannot be opened: a file, a folder whose list breaks off, and a file that is dropped alone", async () => {
    const fail = (_: unknown, failed: (error: Error) => void) => failed(new DOMException("", "NotFoundError"));
    const lost = {...fileEntry("/plate/gone.tif", tif("gone.tif")), file: fail}, kept = fileEntry("/plate/half/a.tif", tif("a.tif"));
    const half = {isFile: false, isDirectory: true, fullPath: "/plate/half", name: "half", createReader: () => {let first = true;return {readEntries: (done: (value: unknown[]) => void, failed: (error: Error) => void) => {if (first) {first = false;done([kept]);} else fail(null, failed);}};}};
    const {files, unopened} = await droppedFiles({items: [item(folderEntry("/plate", [fileEntry("/plate/A01.tif", tif("A01.tif")), lost, half]), null), item(fileEntry("/alone.tif", tif("alone.tif")), null)], files: []});
    expect(files.map(intakePath)).toEqual(["plate/A01.tif", "plate/half/a.tif"]);expect(unopened).toEqual(["plate/gone.tif", "plate/half", "alone.tif"]);
  });
});
