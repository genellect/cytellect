import {execFileSync} from "node:child_process";
import {createHash} from "node:crypto";
import {readFile} from "node:fs/promises";
import path from "node:path";
import {expect} from "@playwright/test";

/** Images as the colours of one file, the way Fiji saves a composite: the values are those of the images, and no colour has a
 * name. That a field may lie in several files, by their names, is tested where the names are read. */
export function composite(python: string, images: readonly string[]): Buffer {
  return execFileSync(python, ["-B", "-c", ["import io,sys,numpy as np,tifffile", "colours=np.stack([tifffile.imread(name) for name in sys.argv[1:]])",
    "out=io.BytesIO();tifffile.imwrite(out,colours,imagej=True,metadata={'axes':'CYX'});sys.stdout.buffer.write(out.getvalue())"].join("\n"), ...images], {env: process.env, stdio: ["ignore", "pipe", "pipe"], maxBuffer: 1024 ** 3});
}
/** The registered public field a9 of BBBC007 (CC0) as one file: c1 is actin, c2 is DNA. */
export async function a9(python: string, inputs: string) {
  const images = ["a9-actin.tif", "a9-dna.tif"].map(name => path.join(inputs, name)), manifest = JSON.parse(await readFile(path.join(inputs, "manifest.json"), "utf8")) as {files: Record<string, string>};
  const sha256 = images.map(image => manifest.files[path.basename(image)]);
  for (const [index, image] of images.entries()) expect(createHash("sha256").update(await readFile(image)).digest("hex")).toBe(sha256[index]);
  return {sha256, file: {name: "a9.tif", mimeType: "image/tiff", buffer: composite(python, images)}};
}
