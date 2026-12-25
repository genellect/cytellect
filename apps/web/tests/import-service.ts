import type {BrowserContext, Page, Route} from "@playwright/test";
import type {ImportedField, WorkspaceSelection} from "../src/lib/workspace/api-adapter";
import type {ExperimentDesign} from "../src/lib/workspace/experiment-design";
import type {ImportView} from "../src/lib/workspace/imports";
import {aiReadFixture} from "./ai-read-fixture";
import {nucleusTableFixture} from "./nucleus-table-fixture";

/** What the service finds in a file: an image, nothing (with its reason), or a picture that it sets aside. */
export type Found = {channels?: Array<{channel_id: string; label: string; stain: string | null; identity_source?: "ome_metadata" | "filename" | "unresolved"}>; planes?: number; shape?: [number, number]; name?: string}
  | {without: Omit<ImportView["without_picture"][number], "files">} | {aside: Omit<ImportView["aside"][number], "id" | "path" | "used">};
interface Kept {view: ImportView; files: Array<{path: string; bytes: number; modified: number | null; content: Buffer[]; read?: true}>}

/**
 * The import of the API as the screens meet it (services/api/src/cytellect_api/imports.py), for transport fixtures: it takes
 * any file in pieces, reads one file at each look, and says of it what the test says (`find`; without it every file is an image of
 * one unnamed channel). `named`: the ids of the images, counted from 1. What the service finds is tested in
 * tests/test_imports.py and tests/test_import_worker.py.
 */
export function importService(find: (path: string, content: string) => Found = () => ({}), named = (count: number) => `field-${count}`) {
  const kept: Kept[] = [], heights = new Map<string, {count: number; plane: number | null}>();
  let serial = 0;
  const service = {
    /** The images that are registered: the answer of `region-fields`. */
    fields: [] as ImportedField[],
    /** How many files are read before the reading waits; the test lets the others through. */
    until: Infinity,
    /** What was sent, by name. */
    sent: () => kept.flatMap(({files}) => files.filter(({bytes, content}) => bytes === Buffer.concat(content).length).map(({path}) => path)),
    imports: () => kept.map(({view}) => view),
    /** The bodies of the changes that were asked for. */
    changes: [] as Array<{path: string; body: Record<string, unknown>}>,
    /** Another way to answer one request, such as a lost connection; it answers true when it has. */
    instead: undefined as undefined | ((route: Route, method: string, path: string) => Promise<boolean>),
    async answer(route: Route): Promise<boolean> {
      const request = route.request(), url = new URL(request.url()), path = url.pathname, method = request.method();
      if (method === "OPTIONS" || !/\/imports(\/|$)|\/reading$|^\/v1\/jobs\/import-/.test(path)) return false;
      if (await service.instead?.(route, method, path)) return true;
      const headers = {"Access-Control-Allow-Origin": request.headers().origin || new URL(request.headers().referer ?? "http://localhost:3000").origin, "Access-Control-Allow-Credentials": "true"};
      const json = async (body: unknown, status = 200) => {await route.fulfill({status, headers, contentType: "application/json", body: JSON.stringify(body)});return true;};
      if (path.startsWith("/v1/jobs/import-")) {const own = kept.find(({view}) => path.includes(view.job_id!))!;own.view = {...own.view, state: "cancelled"};return json({});}
      if (path.endsWith("/reading")) {
        const body = request.postDataJSON() as {field_id: string; reading: {heights: {first: number} | null} | null};service.changes.push({path, body});
        // Every image of the form is read again; a new one takes the place of each when all are there.
        const form = kept.flatMap(({view}) => view.fields).find(({field_id}) => field_id === body.field_id)!.form;
        for (const own of kept) {own.view = {...own.view, fields: own.view.fields.map(field => {
          if (field.form !== form) return field;
          const next = `${field.field_id}-again`, before = service.fields.find(({id}) => id === field.field_id)!;
          heights.set(next, {...heights.get(field.field_id)!, plane: body.reading?.heights?.first ?? null});
          service.fields = service.fields.map(one => one === before ? {...before, id: next, ...words(next, before.image_info.reading!)} : one);
          return {...field, field_id: next, replaces: [...field.replaces ?? [], field.field_id]};})};}
        return json(kept.map(({view}) => view));
      }
      const [, id, rest = ""] = /\/imports(?:\/([^/]+))?(.*)$/.exec(path)!;
      if (!id && method === "GET") return json(kept.map(({view}) => view));
      if (!id) {
        const body = request.postDataJSON() as {client_import_id: string; files: Array<{path: string; bytes: number; modified: number | null}>};
        const view: ImportView = {id: `i${kept.length + 1}`, client_import_id: body.client_import_id, created: kept.length + 1, state: "receiving", job_id: null, piece_bytes: 64 * 1024 ** 2,
          progress: {files: body.files.length, bytes: 0, read: 0, fields: 0, now: null}, fields: [], aside: [], without_picture: [], problem: null};
        kept.push({view, files: body.files.map(file => ({...file, content: []}))});
        return json(view, 202);
      }
      const at = kept.findIndex(({view}) => view.id === id), own = kept[at];
      if (!own) return json({detail: "import_not_found"}, 404);
      const listed = (number: number) => ({number, path: own.files[number].path, bytes: own.files[number].bytes, modified: own.files[number].modified, received: Buffer.concat(own.files[number].content).length});
      const piece = /^\/files\/(\d+)$/.exec(rest);
      if (piece) {
        const number = Number(piece[1]);
        if (Number(url.searchParams.get("offset") ?? 0) !== listed(number).received) return json({detail: "import_piece_missing"}, 409);
        own.files[number].content.push(request.postDataBuffer() ?? Buffer.alloc(0));
        return json(listed(number));
      }
      if (rest === "/files" && method === "POST") {
        const more = (request.postDataJSON() as {files: Array<{path: string; bytes: number; modified: number | null}>}).files;
        return json(more.map(file => {let number = own.files.findIndex(one => one.path === file.path && one.bytes === file.bytes && one.modified === file.modified);
          if (number < 0) number = own.files.push({...file, content: []}) - 1;return listed(number);}), 202);
      }
      if (rest === "/files") return json(own.files.map((_, number) => listed(number)));
      if (rest === "/start") {
        // What gave no picture for want of a file is looked at once more.
        for (const file of own.files) if (own.view.without_picture.some(({files}) => files.includes(file.path))) delete file.read;
        own.view = {...own.view, state: "queued", job_id: `import-${id}`, without_picture: [], problem: null};
        return json(own.view, 202);
      }
      if (rest === "/arrangement") {
        const body = request.postDataJSON() as {use: string[]};service.changes.push({path, body});
        own.view = {...own.view, state: "queued", aside: own.view.aside.map(picture => ({...picture, used: body.use.includes(picture.id)}))};
        return json(own.view);
      }
      if (method === "DELETE") {if (own.view.fields.length) return json({detail: "import_has_fields"}, 409);kept.splice(at, 1);return json({deleted: true});}
      look(own);
      return json({...own.view, fields: own.view.fields.slice(Number(url.searchParams.get("fields_from") ?? 0))});
    },
  };
  /** The words of the service for how an image with planes was read (import_words.py). */
  function words(id: string, reading: NonNullable<ImportedField["image_info"]["reading"]>): Partial<ImportedField> {
    const own = heights.get(id);
    if (!own) return {};
    const {count, plane} = own, first = plane ?? 0, last = plane ?? count - 1, old = service.fields.find(field => id.startsWith(`${field.id}-again`) || field.id === id);
    return {reading_lines: [plane === null ? `Z ${count} 枚：明るさは合計、輪郭は最大値` : `Z ${count} 枚のうち、${plane + 1} 枚目`], axis_note: plane === null ? `Z ${count} 枚の合計` : `Z の ${plane + 1} 枚目`,
      ...(old ? {image_info: {...old.image_info, reading: {...reading, heights: {count, mode: plane === null ? "projection" as const : "plane" as const, first, last}}}} : {})};
  }
  function look(own: Kept) {
    if (own.view.state !== "queued" && own.view.state !== "reading") return;
    const all = kept.flatMap(({files}) => files).filter(({read}) => read).length, file = own.files.find(({read, bytes, content}) => !read && bytes === Buffer.concat(content).length);
    if (!file) {
      for (const picture of own.view.aside) if (picture.used && !own.view.fields.some(({path}) => path === picture.path)) register(own, picture.path, {});
      own.view = {...own.view, state: "done", progress: {...own.view.progress, files: own.files.length, read: own.files.length, now: null}};return;
    }
    own.view = {...own.view, state: "reading", progress: {...own.view.progress, files: own.files.length, now: file.path}};
    if (all >= service.until) return;
    file.read = true;
    const found = find(file.path, Buffer.concat(file.content).toString());
    if ("without" in found) {
      const row = own.view.without_picture.find(({reason}) => reason === found.without.reason);
      own.view = {...own.view, without_picture: row ? own.view.without_picture.map(one => one === row ? {...row, files: [...row.files, file.path]} : one) : [...own.view.without_picture, {...found.without, files: [file.path]}]};
    } else if ("aside" in found) own.view = {...own.view, aside: [...own.view.aside, {...found.aside, id: `aside-${own.view.id}-${own.view.aside.length}`, path: file.path, used: false}]};
    else register(own, file.path, found);
    own.view = {...own.view, progress: {...own.view.progress, read: own.files.filter(({read}) => read).length, fields: own.view.fields.length}};
  }
  function register(own: Kept, path: string, {channels = [{channel_id: "c1", label: "c1", stain: null}], planes, shape = [32, 32], name}: Exclude<Found, {without: unknown} | {aside: unknown}>) {
    const id = named(++serial), reading = {version: "field-reading/1.0.0" as const, import_id: own.view.id, sources: [{path, sha256: "0".repeat(64), bytes: 1}], format: "TIFF", reader: "tifffile", number: 0, of: 1, form: planes ? `${planes} planes` : "one plane",
      colours: channels.map(({channel_id}, number) => ({channel_id, number, transmitted: false, matched: "new" as const})), axis: "recorded" as const, heights: null, times: null} as unknown as NonNullable<ImportedField["image_info"]["reading"]>;
    if (planes) heights.set(id, {count: planes, plane: null});
    service.fields = [...service.fields, {id, workspace_id: "w", display_name: name ?? path.split("/").at(-1)!.replace(/(\.ome)?\.[^.]+$/, ""), metadata: {}, image_info: {shape, input_mode: "native", channels, reading}, reading_lines: [], axis_note: null}];
    service.fields = service.fields.map(field => field.id === id ? {...field, ...words(id, reading)} : field);
    own.view = {...own.view, fields: [...own.view.fields, {field_id: id, name: null, path, form: reading.form, replaces: []}]};
  }
  return service;
}
/** The answer of a simulated workspace whose images all came before: it has no import. True when it was asked for them. */
export async function noImports(route: Route): Promise<boolean> {
  const request = route.request();
  if (request.method() !== "GET" || !/^\/v1\/workspaces\/[^/]+\/imports$/.test(new URL(request.url()).pathname)) return false;
  await route.fulfill({status: 200, headers: {"Access-Control-Allow-Origin": request.headers().origin ?? "*", "Access-Control-Allow-Credentials": "true"}, contentType: "application/json", body: "[]"});
  return true;
}
/** A file to choose. Its bytes are a text: the service of the test reads what the test says. */
export const chosenFile = (name: string, content = "image") => ({name, mimeType: "application/octet-stream", buffer: Buffer.from(content)});

/** A workspace of the API around it: what is saved is kept, and a detection finds no nuclei. `rows`: what an earlier version left
 * in the selection. */
export async function importWorkspace(page:Page,context:BrowserContext,{find,existing=false,rows=[]}:{find?:(path:string,content:string)=>Found;existing?:boolean;rows?:WorkspaceSelection["entries"]}={}){
  const service=importService(find),titles:string[]=[];
  const state={service,titles,created:existing,rows,version:0,entries:[] as WorkspaceSelection["entries"],unexpected:[] as string[],pageErrors:[] as string[],warmed:0,detected:[] as string[][],
    specification:{version:0,spec:null} as {version:number;spec:{experiment?:ExperimentDesign}|null},roles:{version:0,groups:[] as Array<{id:string;field_ids:string[];channel_ids:string[];assignments:unknown[]}>}};
  page.on("pageerror",error=>state.pageErrors.push(error.message));
  await context.route("**/v1/**",async route=>{
    if(await aiReadFixture(route)||await service.answer(route))return;
    const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
    const headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,DELETE,OPTIONS"};
    const json=(body:unknown,status=200)=>route.fulfill({status,headers,contentType:"application/json",body:JSON.stringify(body)});
    const workspace={id:"w",title:titles.at(-1)??"画像解析",active_revision:null,created:1,expires:9999999999,deleted:false},fields:ImportedField[]=service.fields;
    if(method==="OPTIONS")return route.fulfill({status:204,headers});
    if(path.endsWith("/engine/warm")){state.warmed++;return route.fulfill({status:204,headers});}
    if(path==="/v1/session")return json({authenticated:true,retention_hours:24,demo:false});
    if(path==="/v1/workspaces"){if(method==="POST"){state.created=true;titles.push(request.postDataJSON().title);return json({...workspace,title:titles.at(-1)},201);}return json(state.created?[workspace]:[]);}
    if(path==="/v1/workspaces/w")return json(workspace);
    // As the API joins them: every image has a row, also one that nothing was selected for.
    const selection=()=>({version:state.version,entries:[...state.rows,...fields.map(({id})=>state.entries.find(entry=>entry.field_id===id)??{id,field_id:id,revision_id:null,exclusion_reason:null})]});
    if(path.endsWith("/selection")){
      if(method==="POST"){const body=request.postDataJSON() as WorkspaceSelection;if(body.version!==state.version)return json({detail:"workspace_selection_changed"},409);
        state.version++;state.rows=body.entries.filter(entry=>!entry.field_id);state.entries=body.entries.filter(entry=>entry.field_id);}
      return json(selection());
    }
    if(path.endsWith("/region-fields")&&method==="GET")return json(fields);
    if(path.endsWith("/analysis-spec")){
      if(method==="PUT"){const body=request.postDataJSON();if(body.version!==state.specification.version)return json({detail:"analysis_spec_changed"},409);state.specification={version:state.specification.version+1,spec:body.spec};}
      return json(state.specification);
    }
    if(path.endsWith("/channel-assignments")){
      if(method==="PUT"){const body=request.postDataJSON();state.roles={version:state.roles.version+1,groups:[{id:"g",field_ids:body.field_ids,channel_ids:["c1"],assignments:body.assignments}]};}
      // An image that was read in another way keeps the roles of the one before it.
      const live=(id:string)=>fields.find(field=>field.id===id||field.id.startsWith(`${id}-again`))?.id??id;
      return json({version:state.roles.version,assignments:[],global_field_ids:[],groups:state.roles.groups.map(group=>({...group,field_ids:group.field_ids.map(live)}))});
    }
    if(path.endsWith("/assistant-messages"))return json({messages:[]});
    if(path.endsWith("/field-links"))return json({version:0,entries:[]});
    if(path.endsWith("/acquisition"))return json({settings:{state:"absent",field_count:fields.length,recorded_field_ids:[],differences:[]},channels:{},pixel_sizes:{state:"absent",field_count:fields.length,known_field_ids:[]},dates:{}});
    // The nuclei are looked for once the images are there, and none are found: what is found is another test's.
    const recipe={id:"region-2d",version:"1.7.0",source:"stardist_nuclear",region_set_id:"nuclei",label:"核",defining_channel_id:"c1",nuclear_role_source:"recorded_stain"};
    const run=(ids:string[])=>({id:`run-${ids.join("+")}`,workspace_id:"w",spec_version:state.specification.version,target:"nuclei",state:"succeeded",created:1,updated:1,
      steps:ids.map(id=>({field_id:id,target:"nuclei",state:"succeeded",revision_id:`r-${id}`,job_id:`job-${id}`,recipe,error:null}))});
    if(path.endsWith("/runs")&&method==="POST"){const ids=request.postDataJSON().field_ids as string[];state.detected.push(ids);return json(run(ids),202);}
    if(path.includes("/runs/run-"))return json(run(path.split("/runs/run-")[1].split("+")));
    const measured=/\/revisions\/r-([^/]+)\/(region-result|nucleus-table)$/.exec(path);
    if(measured?.[2]==="nucleus-table")return json(nucleusTableFixture({fieldId:measured[1],revision:`r-${measured[1]}`,channels:[{channel_id:"c1",label:"c1",stain:null}],nuclei:[]}));
    if(measured)return json({config:{recipe,measurement:{version:"1.1.0",mode:"raw_intensity"},backgrounds:{},confirmed_channel_ids:[]},masks:{regions:[],metadata:{mask_revision_id:`m-${measured[1]}`}},
      report:{revision_id:`r-${measured[1]}`,protocol_version:"3.0.0",field_failures:[],exclusions:[],field_tables:{[measured[1]]:{rows:[]}}}});
    if(path.endsWith("/revisions")||path.endsWith("/jobs")||path.endsWith("/runs"))return json([]);
    if(path.endsWith("/preview"))return route.fulfill({headers,contentType:"image/svg+xml",body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="#777"/></svg>'});
    state.unexpected.push(`${method} ${path}`);
    return json({detail:"unexpected_route"},404);
  });
  return state;
}
