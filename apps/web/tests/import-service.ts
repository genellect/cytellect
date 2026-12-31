import type {BrowserContext, Page, Route} from "@playwright/test";
import type {ImportedField, WorkspaceSelection} from "../src/lib/workspace/api-adapter";
import type {ExperimentDesign} from "../src/lib/workspace/experiment-design";
import {createImportService, Refused, type Found as Read, type StoredField} from "../src/lib/workspace/import-service.fixture";
import type {Decided} from "../src/lib/workspace/api-adapter";
import {aiReadFixture} from "./ai-read-fixture";
import {lightReads} from "./light-reads";
import {nucleusTableFixture} from "./nucleus-table-fixture";

type Colour = {channel_id: string; label: string; stain: string | null; identity_source?: "ome_metadata" | "filename" | "unresolved"};
interface Image {channels?: Colour[]; planes?: number; shape?: [number, number]; /** The colour that its pixels are most like nuclei in. */ likely?: string; /** The one that they are sure of. */ nuclei?: string}
/** What the service finds in a file: an image, nothing (with its reason), or a picture that it sets aside. */
export type Found = Image & {name?: string} | {without: NonNullable<Read<Image>["without"]>} | {aside: NonNullable<Read<Image>["aside"]>};

/**
 * The import of the API for transport fixtures: the same imitation as the unit tests use (import-service.fixture.ts), which is held to
 * the answers of the real one. It says of a file what the test says (`find`; without it every file is an image of one unnamed
 * channel), and reads one more of them at each look. `named`: the ids of the images, counted from 1. What the service finds is
 * tested in tests/test_imports.py and tests/test_import_worker.py.
 */
export function importService(find: (path: string, content: string) => Found = () => ({}), named = (count: number) => `field-${count}`, imported = "i") {
  const core = createImportService<Image>({named, imported, find: files => {
    const found = find(files[0].path, new TextDecoder().decode(files[0].content));
    if ("without" in found) return found;
    if ("aside" in found) return {...found, form: "one plane", image: {channels: [{channel_id: "c1", label: "DAPI", stain: "DAPI", identity_source: "ome_metadata"}]}};
    const {name, ...image} = found;
    return {image, name, form: image.planes ? `${image.planes} planes` : "one plane"};
  }});
  const read = () => core.imports().reduce((sum, {progress}) => sum + progress.read, 0);
  /** An image as `region-fields` answers it, with the words of the service for how one with planes was read (import_words.py). */
  function described({id, import: own, form, name, files, way, image = {}}: StoredField<Image>): ImportedField {
    const {channels = files.map((_, number): Colour => ({channel_id: `c${number + 1}`, label: `c${number + 1}`, stain: null})), planes, likely, nuclei, shape = [32, 32]} = image, stored = core.imports().find(one => one.id === own)!;
    const plane = (JSON.parse(way) as [unknown, {heights?: {first?: number} | null} | null])[1]?.heights?.first ?? null;
    const reading = {version: "field-reading/1.0.0", import_id: own, sources: files.map(number => ({path: stored.files[number].path, sha256: "0".repeat(64), bytes: 1})), format: "TIFF", reader: "tifffile", number: 0, of: 1, form,
      colours: channels.map(({channel_id}, number) => ({channel_id, number, transmitted: false, matched: "new"})), axis: "recorded", times: null, ...(nuclei ? {nuclei} : {}), ...(likely ? {nuclei_likely: likely} : {}),
      heights: planes ? {count: planes, mode: plane === null ? "projection" : "plane", first: plane ?? 0, last: plane ?? planes - 1} : null} as unknown as NonNullable<ImportedField["image_info"]["reading"]>;
    return {id, workspace_id: "w", display_name: name, metadata: {}, image_info: {shape, input_mode: "native", channels, reading},
      reading_lines: !planes ? [] : [plane === null ? `Z ${planes} 枚：明るさは合計、輪郭は最大値` : `Z ${planes} 枚のうち、${plane + 1} 枚目`], axis_note: !planes ? null : plane === null ? `Z ${planes} 枚の合計` : `Z の ${plane + 1} 枚目`};
  }
  const service = {
    /** The images that are registered: the answer of `region-fields`. */
    get fields() {return core.fields().map(described);},
    /** How many files are read before the reading waits; the test lets the others through. */
    until: Infinity,
    /** What was sent whole, by name. */
    sent: () => core.imports().flatMap(({files}) => files.filter(({bytes, content, out}) => !out && bytes === content.length).map(({path}) => path)),
    imports: () => core.imports().map(({id}) => core.view(id)),
    /** The bodies of the changes that were asked for. */
    changes: [] as Array<{path: string; body: Record<string, unknown>}>,
    /** Another way to answer one request, such as a lost connection; it answers true when it has. */
    instead: undefined as undefined | ((route: Route, method: string, path: string) => Promise<boolean>),
    /** One more file is read, as far as the test lets it. */
    work() {
      for (const before = read(); core.next() !== null && !(core.next() === "read" && read() >= service.until);) {core.work();if (read() !== before) return;}
    },
    async answer(route: Route): Promise<boolean> {
      const request = route.request(), url = new URL(request.url()), path = url.pathname, method = request.method(), job = /^\/v1\/jobs\/([^/]+)\/cancel$/.exec(path)?.[1];
      if (method === "OPTIONS" || !(job ? service.imports().some(({job_id}) => job_id === job) : /\/imports(\/|$)|\/reading$/.test(path))) return false;
      if (await service.instead?.(route, method, path)) return true;
      const headers = {"Access-Control-Allow-Origin": request.headers().origin || new URL(request.headers().referer ?? "http://localhost:3000").origin, "Access-Control-Allow-Credentials": "true"};
      const json = async (body: unknown, status = 200) => {await route.fulfill({status, headers, contentType: "application/json", body: JSON.stringify(body)});return true;};
      const piece = method === "PUT" && /\/files\/\d+$/.test(path), body = piece ? Uint8Array.from(request.postDataBuffer() ?? []).buffer : request.postData() ? request.postDataJSON() as Record<string, unknown> : undefined;
      if (path.endsWith("/reading") || path.endsWith("/arrangement") && body && "use" in body) service.changes.push({path, body: body as Record<string, unknown>});
      if (method === "GET" && /\/imports\/[^/]+$/.test(path)) service.work();
      try {return await json(core.answer(method, `${path.replace(/^\/v1\/workspaces\/[^/]+/, "")}${url.search}`, body), method === "POST" ? 202 : 200);}
      catch (error) {
        if (!(error instanceof Refused)) throw error;
        return json({detail: error.code}, error.status);
      }
    },
  };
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
/** The browser takes its time to answer who holds a lock (import-claims.ts), as on a busy computer. */
export const slowLocks = (page: Page) => page.addInitScript(() => {
  const request = LockManager.prototype.request as (this: LockManager, ...given: unknown[]) => Promise<unknown>;
  LockManager.prototype.request = async function (this: LockManager, ...given: unknown[]) {await new Promise(done => setTimeout(done, 1500));return request.apply(this, given);} as typeof LockManager.prototype.request;
});
/** Drops a folder whose content is told only by `list`. */
export async function dropFolder(page: Page, names: string[]) {
  await page.locator("main:visible").evaluate((main, names) => {
    const files = names.map(name => new File([new Uint8Array([1, 2, 3])], name)), entries = files.map(file => ({isDirectory: false, isFile: true, fullPath: `/folder/${file.name}`, file: (done: (file: File) => void) => done(file)}));
    const batches: unknown[][] = [entries], event = new DragEvent("drop", {bubbles: true, cancelable: true}), own = window as Window & {listFolder?: () => void};
    const listed = new Promise<void>(done => {own.listFolder = done;});
    const folder = {isDirectory: true, isFile: false, fullPath: "/folder", createReader: () => ({readEntries: (done: (all: unknown[]) => void) => void listed.then(() => done(batches.shift() ?? []))})};
    Object.defineProperty(event, "dataTransfer", {value: {types: ["Files"], files: [], items: [{kind: "file", getAsFile: () => null, webkitGetAsEntry: () => folder}]}});
    main.dispatchEvent(event);
  }, names);
  return {list: () => page.evaluate(() => (window as Window & {listFolder?: () => void}).listFolder!())};
}
export const chosenFile = (name: string, content = "image") => ({name, mimeType: "application/octet-stream", buffer: Buffer.from(content)});

/** A workspace of the API around it: what is saved is kept, and a detection finds no nuclei. `rows`: what an earlier version left
 * in the selection. `id`: another one than "w" is the next that is made, beside the first, which answers for all that is not its own. */
export async function importWorkspace(page:Page,context:BrowserContext,{find,existing=false,rows=[],id="w"}:{find?:(path:string,content:string)=>Found;existing?:boolean;rows?:WorkspaceSelection["entries"];id?:string}={}){
  const service=id==="w"?importService(find):importService(find,count=>`field-${100+count}`,`${id}-i`),titles:string[]=[];
  const state={service,titles,created:existing,rows,version:0,entries:[] as WorkspaceSelection["entries"],unexpected:[] as string[],pageErrors:[] as string[],warmed:0,detected:[] as string[][],
    /** The runs of the detection and of the measurement, as they were started. */
    runs:[] as Array<{id:string;state:string;purpose:string;created:number;steps:Array<{field_id:string;revision_id:string;recipe:{defining_channel_id:string}}&Record<string,unknown>>}&Record<string,unknown>>,
    /** What single images were given of a run of several. */
    taken:[] as Array<{created:number;steps:Array<{field_id:string;revision_id:string;recipe:{defining_channel_id:string}}&Record<string,unknown>>}>,
    /** How many outlines were corrected by hand in what is found of an image in a colour (`field-1_c1`), as the service says it. */
    corrections:{} as Record<string,number>,
    /** How many regions are left out of it. */
    leftOut:{} as Record<string,number>,
    /** The code with which the images are answered instead, as by a service with a fault. */
    failing:"",
    specification:{version:0,spec:null} as {version:number;spec:{experiment?:ExperimentDesign}|null},roles:{version:0,groups:[] as Array<{id:string;field_ids:string[];channel_ids:string[];assignments:unknown[];decided?:Decided}>}};
  page.on("pageerror",error=>state.pageErrors.push(error.message));
  await lightReads(page);
  await context.route("**/v1/**",async route=>{
    const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
    if(id!=="w"&&!path.startsWith(`/v1/workspaces/${id}`)&&!(path==="/v1/workspaces"&&method==="POST"))return route.fallback();
    if(await aiReadFixture(route)||await service.answer(route))return;
    const headers={"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request","Access-Control-Allow-Methods":"GET,POST,PUT,DELETE,OPTIONS"};
    const json=(body:unknown,status=200)=>route.fulfill({status,headers,contentType:"application/json",body:JSON.stringify(body)});
    const workspace={id,title:titles.at(-1)??"画像解析",active_revision:null,created:1,expires:9999999999,deleted:false},fields:ImportedField[]=service.fields;
    if(method==="OPTIONS")return route.fulfill({status:204,headers});
    if(path.endsWith("/engine/warm")){state.warmed++;return route.fulfill({status:204,headers});}
    if(path==="/v1/session")return json({authenticated:true,retention_hours:24,demo:false});
    if(path==="/v1/workspaces"){if(method==="POST"){state.created=true;titles.push(request.postDataJSON().title);return json({...workspace,title:titles.at(-1)},201);}return json(state.created?[workspace]:[]);}
    if(path===`/v1/workspaces/${id}`)return json(workspace);
    if(state.failing&&(path.endsWith("/selection")||path.endsWith("/region-fields")))return json({detail:state.failing},500);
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
    // The service tells the colours of the images apart; without its list those of the image on the screen are offered.
    if(path.endsWith("/colours"))return json([]);
    if(path.endsWith("/channel-assignments")){
      if(method==="PUT"){const body=request.postDataJSON() as {version:number;field_ids:string[];assignments:Array<{channel_id:string}>;decided?:Decided};
        if(body.version!==state.roles.version)return json({detail:"channel_assignments_changed"},409);
        // What is saved for some images changes no others; images with the same stains are listed together.
        const groups=state.roles.groups.map(group=>({...group,field_ids:group.field_ids.filter(id=>!body.field_ids.includes(id))})).filter(group=>group.field_ids.length),same=groups.find(group=>group.decided===body.decided&&JSON.stringify(group.assignments)===JSON.stringify(body.assignments));
        if(same)same.field_ids=[...same.field_ids,...body.field_ids].sort();else groups.push({id:`g${state.roles.version+1}`,field_ids:body.field_ids,channel_ids:body.assignments.map(({channel_id})=>channel_id),assignments:body.assignments,...(body.decided?{decided:body.decided}:{})});
        state.roles={version:state.roles.version+1,groups};}
      // An image that was read in another way keeps the roles of the one before it.
      const live=(id:string)=>service.imports().flatMap(view=>view.fields).find(field=>field.replaces?.includes(id))?.field_id??id;
      return json({version:state.roles.version,assignments:[],global_field_ids:[],groups:state.roles.groups.map(group=>({...group,field_ids:group.field_ids.map(live)}))});
    }
    if(path.endsWith("/assistant-messages"))return json({messages:[]});
    if(path.endsWith("/field-links"))return json({version:0,entries:[]});
    if(path.endsWith("/acquisition"))return json({settings:{state:"absent",field_count:fields.length,recorded_field_ids:[],differences:[]},channels:{},pixel_sizes:{state:"absent",field_count:fields.length,known_field_ids:[]},dates:{}});
    // The nuclei are looked for in the colour that is saved for them, and none are found: what is found is another test's.
    const nuclear=(id:string)=>(state.roles.groups.find(group=>group.field_ids.includes(id))?.assignments as Array<{channel_id:string;role:string}>|undefined)?.find(({role})=>role==="nuclear")?.channel_id??"c1";
    const recipe=(channel="c1")=>({id:"region-2d",version:"1.7.0",source:"stardist_nuclear",region_set_id:"nuclei",label:"核",defining_channel_id:channel,nuclear_role_source:"recorded_stain"});
    if(path.endsWith("/runs")&&method==="POST"){const {field_ids:ids,purpose}=request.postDataJSON() as {field_ids:string[];purpose:string},at=state.runs.length+1;state.detected.push(ids);
      const run={id:`run-${at}`,workspace_id:"w",spec_version:state.specification.version,target:"nuclei",purpose,state:"succeeded",created:at,updated:at,
        steps:ids.map(id=>({field_id:id,target:"nuclei",state:"succeeded",revision_id:`r-${id}_${nuclear(id)}${state.corrections[`${id}_${nuclear(id)}`]||state.leftOut[`${id}_${nuclear(id)}`]?"~corrected":""}`,job_id:`job-${id}`,recipe:recipe(nuclear(id)),error:null,...(state.corrections[`${id}_${nuclear(id)}`]?{corrections:state.corrections[`${id}_${nuclear(id)}`]}:{})}))};
      state.runs.push(run);return json(run,202);}
    const asked=/\/runs\/(run-\d+)(\/accept|\/cancel)?$/.exec(path),run=asked&&state.runs.find(({id})=>id===asked[1]);
    if(run&&asked[2]==="/accept"){const only=(request.postDataJSON() as {field_ids?:string[]}|null)?.field_ids,used=run.steps.filter(step=>only?only.includes(step.field_id):!state.entries.some(entry=>entry.field_id===step.field_id&&entry.exclusion_reason)),left=run.steps.filter(step=>!used.includes(step));state.version++;const own=new Map(used.map(step=>[step.field_id,step.revision_id]));
      // Those that were not asked for wait in the run; the others leave it.
      const done=left.length?{...run,id:`${run.id}-${used[0].field_id}`,state:"adopted",steps:used}:Object.assign(run,{state:"adopted"});if(left.length){run.steps=left;state.taken.push(done);}
      state.entries=fields.map(({id})=>own.has(id)?{id,field_id:id,revision_id:own.get(id)!,target_revisions:{nuclei:own.get(id)!},exclusion_reason:state.entries.find(entry=>entry.field_id===id)?.exclusion_reason??null}:state.entries.find(entry=>entry.field_id===id)??{id,field_id:id,revision_id:null,exclusion_reason:null});return json(done);}
    if(run)return json(run);
    const measured=/\/revisions\/r-(field-\d+)(?:_([^/~]+))?(~corrected)?\/(region-result|nucleus-table)$/.exec(path);
    if(measured?.[4]==="nucleus-table")return json(nucleusTableFixture({fieldId:measured[1],revision:path.split("/")[3],channels:[{channel_id:"c1",label:"c1",stain:null}],nuclei:[]}));
    if(measured)return json({config:{recipe:recipe(measured[2]),measurement:{version:"1.1.0",mode:"raw_intensity"},backgrounds:{},confirmed_channel_ids:[]},masks:{regions:[],metadata:{mask_revision_id:`m-${measured[1]}`}},
      report:{revision_id:path.split("/")[3],protocol_version:"3.0.0",field_failures:[],exclusions:Array.from({length:measured[3]?state.leftOut[`${measured[1]}_${measured[2]}`]??0:0},(_,at)=>({field_id:measured[1],region_id:at+1,reason:"死んだ細胞"})),field_tables:{[measured[1]]:{rows:[]}}}});
    if(path.endsWith("/runs"))return json(state.runs.map(one=>({...one,spec_current:one.steps.every(step=>step.recipe.defining_channel_id===nuclear(step.field_id))})));
    if(path.endsWith("/revisions"))return json([...state.runs,...state.taken].flatMap(one=>one.steps.map(step=>({id:step.revision_id,state:"succeeded",created:one.created,corrections:state.corrections[/^r-(.+?)(~corrected)?$/.exec(step.revision_id)![1]]??0,config:{recipe:step.recipe,field_ids:[step.field_id]}}))));
    if(path.endsWith("/jobs"))return json([]);
    if(path.endsWith("/preview"))return route.fulfill({headers,contentType:"image/svg+xml",body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="#777"/></svg>'});
    state.unexpected.push(`${method} ${path}`);
    return json({detail:"unexpected_route"},404);
  });
  return state;
}
