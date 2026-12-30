/**
 * The import of images as the Web service answers it (services/api/src/cytellect_api/imports.py, cloud/arrivals.py), and the object
 * storage that its files go to. No storage runs on this computer, and the service does not read an import yet (W13-3): these tests stand
 * in for both. They keep the files, and register the images through the route for one field that the service has. Everything else, the
 * session among it, is the real service.
 */
import type { BrowserContext, Route } from "@playwright/test";

interface Sent { path: string; bytes: number; modified?: number | null; content: Buffer }
interface Import { id: string; client: string; files: Sent[]; fields: Array<{ id: string; name: string; path: string }>; done: boolean }
const PIECE = 16 * 1024 ** 2, STORAGE = "https://objects.example.com";
export interface Storage {
  /** The files that came, in their order: the name of each. */
  puts: string[];
  /** Does something else with a file on its way to the storage; false lets it pass. */
  meanwhile: (route: Route, path: string) => Promise<boolean>;
}

export async function importsByFields(context: BrowserContext): Promise<Storage> {
  const imports = new Map<string, Import[]>(), stored = new Map<string, Buffer>(), storage: Storage = { puts: [], meanwhile: async () => false };
  // It answers as the bucket is set up to (docs/drafts/cloud-migration/contracts.md, 5.3). Each of these files fits into one piece.
  await context.route(`${STORAGE}/**`, async route => {
    const request = route.request(), key = new URL(request.url()).pathname.slice(1), [id, number] = key.split("/"), { path } = [...imports.values()].flat().find(one => one.id === id)!.files[Number(number)];
    const headers = { "access-control-allow-origin": new URL(request.frame().url()).origin, "access-control-allow-methods": "GET, HEAD, PUT", "access-control-allow-headers": "content-type, if-none-match", "access-control-expose-headers": "etag" };
    if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
    if (await storage.meanwhile(route, path)) return;
    if (stored.has(key)) return route.fulfill({ status: 412, headers });
    if (request.headers()["if-none-match"] !== "*" || request.headers()["cookie"]) throw new Error("The address was given for other headers.");
    storage.puts.push(path); stored.set(key, request.postDataBuffer() ?? Buffer.alloc(0));
    return route.fulfill({ status: 200, headers: { ...headers, etag: '"1"' } });
  });
  const view = ({ id, client, files, fields, done }: Import) => ({
    id, client_import_id: client, version: 0, created: 1, job_id: done ? `job-${id}` : null, piece_bytes: PIECE, state: done ? "done" : "receiving",
    progress: { files: files.length, bytes: files.reduce((sum, file) => sum + file.bytes, 0), read: done ? files.length : 0, fields: fields.length, now: null },
    fields: fields.map(field => ({ field_id: field.id, name: field.name, path: field.path, form: "TIFF C2", replaces: [] })), aside: [], without_picture: [], problem: null,
  });
  /** The two stains of a field are two files: A01-dapi.tif and A01-gfp.tif. */
  async function register(route: Route, workspace: string, own: Import) {
    const stem = (path: string) => path.split("/").at(-1)!.replace(/-\w+\.tif$/, "");
    for (const name of new Set(own.files.map(({ path }) => stem(path)))) {
      const files = own.files.filter(({ path }) => stem(path) === name), stains = files.map(({ path }) => path.replace(/^.*-|\.tif$/g, "").toUpperCase());
      const answer = await route.fetch({
        url: new URL(`/v1/workspaces/${workspace}/region-fields`, route.request().url()).href, method: "POST",
        ...form({ specification: JSON.stringify({ version: "1.1.0", display_name: name, channels: stains.map(stain => ({ channel_id: stain.toLowerCase(), label: stain, stain, identity_source: "filename" })) }) }, files, await headers(route)),
      });
      if (!answer.ok()) throw new Error(`${answer.status()} ${await answer.text()}`);
      own.fields.push({ id: (await answer.json() as { id: string }).id, name, path: files[0].path });
    }
  }
  async function headers(route: Route) {
    const { "content-type": _type, "content-length": _length, ...others } = await route.request().allHeaders();
    void _type; void _length;
    return Object.fromEntries(Object.entries(others).filter(([name]) => !name.startsWith(":")));
  }
  function form(values: Record<string, string>, files: readonly Sent[], others: Record<string, string>) {
    const mark = "----cytellect-imports", parts: Uint8Array[] = Object.entries(values).map(([name, value]) => Buffer.from(`--${mark}\r\nContent-Disposition: form-data; name="${name}"\r\n\r\n${value}\r\n`));
    files.forEach(({ path, content }, at) => parts.push(Buffer.from(`--${mark}\r\nContent-Disposition: form-data; name="ch${at}"; filename="${path.split("/").at(-1)}"\r\nContent-Type: image/tiff\r\n\r\n`), content, Buffer.from("\r\n")));
    return { headers: { ...others, "content-type": `multipart/form-data; boundary=${mark}` }, postData: Buffer.concat([...parts, Buffer.from(`--${mark}--\r\n`)]) };
  }
  await context.route(/\/v1\/workspaces\/[^/]+\/imports(?:\/.*)?(?:\?.*)?$/, async route => {
    const request = route.request(), url = new URL(request.url()), [, workspace, rest = ""] = /^\/v1\/workspaces\/([^/]+)\/imports(.*)$/.exec(url.pathname)!, method = request.method();
    // Who asks, and for which analysis, is for the service to say.
    const allowed = await route.fetch({ url: new URL(`/v1/workspaces/${workspace}`, url).href, method: "GET", postData: undefined, headers: await headers(route) });
    if (!allowed.ok()) return route.fulfill({ response: allowed });
    const own = imports.get(workspace) ?? [];
    imports.set(workspace, own);
    const [, id, what = ""] = /^\/([^/]+)(.*)$/.exec(rest) ?? [], one = own.find(value => value.id === id);
    if (id && !one) return route.fulfill({ status: 404, json: { detail: "import_not_found" } });
    if (!one) {
      if (method === "GET") return route.fulfill({ json: own.map(view) });
      const body = request.postDataJSON() as { client_import_id: string; files: Array<Omit<Sent, "content">> }, known = own.find(value => value.client === body.client_import_id);
      const made: Import = known ?? { id: `import-${body.client_import_id}`, client: body.client_import_id, files: body.files.map(file => ({ ...file, content: Buffer.alloc(0) })), fields: [], done: false };
      if (!known) own.push(made);
      return route.fulfill({ status: 202, json: view(made) });
    }
    if (what === "/addresses") return route.fulfill({ json: (request.postDataJSON() as { numbers: number[] }).numbers.map(number => {
      const { bytes } = one.files[number], key = `${one.id}/${number}`, there = stored.has(key);
      return { number, received: there ? bytes : 0, url_expires: Math.floor(Date.now() / 1000) + 900, parts: there ? [] : [{ offset: 0, bytes, url: `${STORAGE}/${key}`, headers: { "content-type": "application/octet-stream", "if-none-match": "*" } }] };
    }) });
    if (what === "/arrived") return route.fulfill({ json: (request.postDataJSON() as { numbers: number[] }).numbers.map(number => {
      const { bytes } = one.files[number], content = stored.get(`${one.id}/${number}`);
      if (content?.length === bytes) one.files[number].content = content;
      return { number, received: one.files[number].content.length, bytes };
    }) });
    if (what === "/files") return route.fulfill({ json: one.files.map(({ path, bytes, modified, content }, at) => ({ number: at, path, bytes, modified, received: content.length })) });
    if (method === "POST" && what === "/start" && !one.done) { await register(route, workspace, one); one.done = true; }
    return route.fulfill({ status: method === "GET" ? 200 : 202, json: view(one) });
  });
  return storage;
}
