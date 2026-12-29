/** What the screen decides by itself about chosen images, from the product's own source: which files are one image, by their names, and
 * which colour shows the nuclei. For scripts/variety_run.py, which takes real images through the product without a browser.
 *
 *     echo '{"paths": ["a_DAPI.tif", "a_GFP.tif"]}' | node --experimental-transform-types apps/web/scripts/screen-decides.mjs  # the plan of the import
 *     echo '{"fields": [<region-fields>…]}' | node --experimental-transform-types apps/web/scripts/screen-decides.mjs  # {<field>: <colour>, or "" where it asks}
 */
import {existsSync, readFileSync} from "node:fs";
import {registerHooks} from "node:module";
import {fileURLToPath} from "node:url";

// Node reads TypeScript by itself (--experimental-transform-types); only the ending of a file that is imported has to be found.
const SOURCE = new URL("../src/", import.meta.url);
registerHooks({resolve(name, context, next) {
  const base = name.startsWith("@/") ? new URL(name.slice(2), SOURCE) : name.startsWith(".") && context.parentURL ? new URL(name, context.parentURL) : null;
  const found = base && [".ts", ".tsx", "/index.ts"].map(ending => new URL(base.href + ending)).find(url => existsSync(fileURLToPath(url)));
  return found ? {url: found.href, shortCircuit: true} : {...next(name, context), ...(name.endsWith(".json") ? {importAttributes: {type: "json"}} : {})};
}});
const product = name => import(new URL(`lib/workspace/${name}.ts`, SOURCE).href);
const {paths, fields} = JSON.parse(readFileSync(0, "utf8"));

async function nuclei() {
  const [{reviewField}, {nuclearItems, takenAs}] = await Promise.all(["review-preview", "automatic-setup"].map(product));
  const images = fields.map((field, at) => reviewField(field, at, {version: 0, assignments: [], overrides: {}}));
  const items = nuclearItems(images.map(image => ({id: image.id, label: image.label, channels: image.channels, paths: image.paths ?? [], ...takenAs(image), added: true})));
  return Object.fromEntries(items.flatMap(({fieldIds, proposed}) => fieldIds.map(id => [id, proposed])));
}
process.stdout.write(JSON.stringify(paths ? (await product("import-plan")).planOf(paths) : await nuclei()));
