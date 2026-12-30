import { afterEach,describe,expect,it,vi } from "vitest";
import {readFileSync} from "node:fs";
import { ApiError,aiLimitMessage,errorCodeMessage,errorMessage,post,request } from "./api";
afterEach(()=>vi.unstubAllGlobals());
it("keeps a structured rejection code and its reason codes, without putting them in the message (#284 W2)",async()=>{
 vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response(JSON.stringify({detail:{code:"proposal_rejected",reasons:["proposal_shape_invalid",3]}}),{status:502})));
 const error=await post("/v1/probe",{}).catch((value:unknown)=>value);
 expect(error).toEqual(new ApiError("proposal_rejected",502,["proposal_shape_invalid"]));
 expect((error as ApiError).message).toBe("proposal_rejected");
});
describe("private API transport",()=>{
 it("uses credentials/no-store/CSRF without persisting data",async()=>{
  const fetch=vi.fn().mockResolvedValue(new Response(JSON.stringify({ok:true}),{status:200}));vi.stubGlobal("fetch",fetch);
  expect(await post("/v1/workspaces",{title:"synthetic"})).toEqual({ok:true});
  const [,options]=fetch.mock.calls[0];expect(options.credentials).toBe("include");expect(options.cache).toBe("no-store");expect(options.headers.get("X-Cytellect-Request")).toBe("1");
 });
 it("retains multipart boundaries and returns safe coded failures",async()=>{
  const fetch=vi.fn().mockResolvedValue(new Response(JSON.stringify({detail:"session_required"}),{status:401}));vi.stubGlobal("fetch",fetch);
  await expect(request("/v1/fields",{method:"POST",body:new FormData()})).rejects.toEqual(new ApiError("session_required",401));
  expect(fetch.mock.calls[0][1].headers.has("Content-Type")).toBe(false);
 });
});

it("saves a ZIP through the API in every other edition, and tells a refusal as before",async()=>{
 const clicked:string[]=[],fetch=vi.fn().mockImplementation(async()=>new Response("zip",{status:200}));vi.stubGlobal("fetch",fetch);
 vi.stubGlobal("document",{createElement:()=>{const anchor={href:"",download:"",click(){clicked.push(`${anchor.href} ${anchor.download}`);}};return anchor;}});
 vi.stubGlobal("URL",Object.assign(class extends URL{},{createObjectURL:()=>"blob:here",revokeObjectURL:()=>undefined}));
 for(const mode of ["local",""]){
  vi.resetModules();vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE",mode);vi.stubEnv("NEXT_PUBLIC_API_ORIGIN","http://localhost:8000");
  const api=await import("./api");await api.download("/v1/jobs/j/files/analysis.zip","cytellect-regions.zip");
  expect(fetch.mock.lastCall?.[0]).toBe(`${mode?"":"http://localhost:8000"}/v1/jobs/j/files/analysis.zip`);
  vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response(JSON.stringify({detail:"export_expired"}),{status:410})));
  await expect(api.download("/v1/jobs/j/files/analysis.zip","x.zip")).rejects.toMatchObject({code:"artifact_unavailable",status:410});
  vi.stubGlobal("fetch",fetch);
 }
 expect(clicked).toEqual(["blob:here cytellect-regions.zip","blob:here cytellect-regions.zip"]);expect(fetch).toHaveBeenCalledTimes(2);
 vi.unstubAllEnvs();vi.resetModules();
});

describe("the Web service build",()=>{
 // Values left in the environment of the build change nothing: the same files serve every address.
 const load=async()=>{
  vi.resetModules();vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE","cloud");vi.stubEnv("NEXT_PUBLIC_API_ORIGIN","https://api.example.test");
  vi.stubEnv("CYTELLECT_SITE_URL","https://site.example.test");vi.stubEnv("VERCEL_PROJECT_PRODUCTION_URL","site.example.test");
  vi.stubGlobal("window",{location:{hostname:"app.example.test"}});
  // Somebody is signed in: what is asked before that waits for them (api-early.test.ts).
  (await import("./web-session")).openFor("p.l");
  return import("./api");
 };
 afterEach(()=>{vi.unstubAllEnvs();vi.resetModules();});
 it("sends every request to /v1 on its own address, with the same credentials and CSRF header",async()=>{
  const api=await load();
  const fetch=vi.fn().mockImplementation(async()=>new Response(JSON.stringify([]),{status:200}));vi.stubGlobal("fetch",fetch);
  await api.request("/v1/workspaces");await api.post("/v1/workspaces",{title:"t"});await api.fetchBlob("/v1/region-fields/f/preview");
  expect(fetch.mock.calls.map(([path])=>path)).toEqual(["/v1/workspaces","/v1/workspaces","/v1/region-fields/f/preview"]);
  expect(fetch.mock.calls[1][1].headers.get("X-Cytellect-Request")).toBe("1");
  for(const [,options] of fetch.mock.calls)expect([options.credentials,options.cache]).toEqual(["include","no-store"]);
 });
 it("never opens a session of the PC edition when its own has ended",async()=>{
  const api=await load(),connection=await import("./local-connection");
  const fetch=vi.fn().mockResolvedValueOnce(new Response("[]",{status:200})).mockResolvedValueOnce(new Response(JSON.stringify({detail:"session_required"}),{status:401}));vi.stubGlobal("fetch",fetch);
  await api.request("/v1/workspaces");
  await expect(api.request("/v1/workspaces")).rejects.toMatchObject({code:"session_required",status:401});
  expect(fetch).toHaveBeenCalledTimes(2);expect(connection.localConnection()).toBe("connected");
 });
 /** What the browser is made to open: the address and the name of each click. */
 const clicks=()=>{const clicked:{href:string;download:string}[]=[];
  vi.stubGlobal("document",{createElement:()=>{const anchor={href:"",download:"",click(){clicked.push({href:anchor.href,download:anchor.download});}};return anchor;}});
  vi.stubGlobal("URL",Object.assign(class extends URL{},{createObjectURL:()=>"blob:here",revokeObjectURL:()=>undefined}));return clicked;};
 it("opens the address of a ZIP in the storage, and saves every other file through the API",async()=>{
  const api=await load(),clicked=clicks(),address="https://bucket.storage.example/labs/1/runs/2/0.zip?X-Amz-Signature=3";
  const fetch=vi.fn().mockImplementation(async(path:string)=>path.endsWith("/link")?new Response(JSON.stringify({url:address,expires:1}),{status:200}):new Response("file",{status:200}));vi.stubGlobal("fetch",fetch);
  await api.download("/v1/jobs/j/files/publication.zip","Cytellect-publication.zip");
  expect(clicked).toEqual([{href:address,download:"Cytellect-publication.zip"}]);
  await api.download("/v1/jobs/j/files/figure.svg","figure.svg");await api.download("/v1/revisions/r/nucleus-table.zip?channel_id=c","table.zip");
  expect(fetch.mock.calls.map(([path])=>path)).toEqual(["/v1/jobs/j/files/publication.zip/link","/v1/jobs/j/files/figure.svg","/v1/revisions/r/nucleus-table.zip?channel_id=c"]);
  expect(clicked.slice(1).map(({href})=>href)).toEqual(["blob:here","blob:here"]);
 });
 it("says that an export has ended, and that the storage does not answer now",async()=>{
  const api=await load(),clicked=clicks();
  for(const [status,code,text] of [[410,"export_expired","もう一度書き出してください"],[503,"busy_try_again","少し待ってから"],[500,"stored_file_damaged","読めませんでした"]] as const)
   for(const file of ["analysis.zip","methods.md"]){
    vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response(JSON.stringify({detail:code}),{status})));
    const error=await api.download(`/v1/jobs/j/files/${file}`,file).catch((value:unknown)=>value);
    expect(error,file).toMatchObject({code,status});expect(api.errorMessage(error)).toContain(text);
   }
  expect(clicked).toEqual([]);
 });
 it("is no installation on a PC, offers neither the demo nor a download, and reads a run once a second",async()=>{
  const api=await load(),site=await import("./site"),release=await import("./release"),adapter=await import("./workspace/api-adapter");
  expect({cloud:api.CLOUD_MODE,local:api.LOCAL_MODE,loopback:api.LOOPBACK_API,ownComputer:site.OWN_COMPUTER,api:api.API,configured:api.API_CONFIGURED,
   showcase:api.PUBLIC_SHOWCASE,download:release.WINDOWS_RELEASE_URL,site:site.SITE_URL,indexed:site.INDEXED_PATHS,poll:adapter.RUN_POLL_MS})
   .toEqual({cloud:true,local:false,loopback:false,ownComputer:false,api:"",configured:true,showcase:false,download:"",site:"",indexed:[],poll:1000});
 });
});

it("has a readable message for every proposal/discussion service failure (LP-04)",()=>{
 const source=(path:string)=>readFileSync(new URL(`../../../../${path}`,import.meta.url),"utf8");
 const proposals=source("services/api/src/cytellect_api/proposals.py");
 const discussions=source("services/api/src/cytellect_api/discussions.py");
 const handler=proposals.slice(proposals.indexOf("def post_to_service("),proposals.indexOf("class ProposalDraftRequest"));
 const codes=new Set([...handler.matchAll(/["'](proposal_[a-z_]+)["']/g)].map(match=>match[1]).filter(code=>!code.endsWith("_")));
 for(const apiSource of [proposals,discussions])for(const match of apiSource.matchAll(/(?:HTTPException|ProposalServiceError)\(\s*[^,\n]+,\s*["']((?:proposal|discussion)_[a-z_]+)["']/g))codes.add(match[1]);
 for(const apiSource of [proposals,discussions])for(const match of apiSource.matchAll(/["']code["']\s*:\s*["']((?:proposal|discussion)_[a-z_]+)["']/g))codes.add(match[1]);
 for(const code of ["proposal_rejected","discussion_rejected","artifact_not_found"])codes.add(code);
 for(const match of handler.matchAll(/["'](model_[a-z_]+)["']/g))codes.add(`proposal_${match[1]}`);
 const providers=proposals.match(/PROVIDER_ERROR_CODES = frozenset\(\{([\s\S]*?)\}\)/)?.[1]||"";
 for(const match of providers.matchAll(/["']([a-z_]+)["']/g))codes.add(`proposal_provider_${match[1]}`);
 expect(codes.size).toBeGreaterThan(20);
 expect([...codes].filter(code=>errorCodeMessage(code)===code)).toEqual([]);
 for(const code of codes)expect(errorCodeMessage(code),code).not.toMatch(/OpenAI|Anthropic/);
 expect(errorCodeMessage("proposal_provider_http_503")).not.toContain("OpenAI");
});
describe("AI limits (docs/drafts/cost-controls/plan.md §6.4)",()=>{
 it("keeps when a limit lifts beside its code, and drops fields that are not what the API sends",async()=>{
  vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response(JSON.stringify({detail:{code:"proposal_allowance_exhausted",resets_at:"2027-01-01T00:00:00.000Z",retry_after_seconds:-1}}),{status:429})));
  const error=await post("/v1/probe",{}).catch((value:unknown)=>value) as ApiError;
  expect([error.code,error.status,error.details]).toEqual(["proposal_allowance_exhausted",429,{resets_at:"2027-01-01T00:00:00.000Z"}]);
  vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response(JSON.stringify({detail:{code:"proposal_rate_limited",retry_after_seconds:1260}}),{status:429})));
  expect(((await post("/v1/probe",{}).catch((value:unknown)=>value)) as ApiError).details).toEqual({retry_after_seconds:1260});
  vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response(JSON.stringify({detail:"proposal_quota_exhausted"}),{status:429})));
  expect(await post("/v1/probe",{}).catch((value:unknown)=>value)).toEqual(new ApiError("proposal_quota_exhausted",429));
 });
 it("says whose limit it is, when it resumes, and that analysis on this PC continues",()=>{
  const reset={resets_at:"2027-01-01T00:00:00.000Z"};
  expect(aiLimitMessage("proposal_allowance_exhausted",reset,"UTC")).toMatch(/^この(端末|アカウント)の今月の AI（解析提案・考察）の利用枠を使い切りました。1月1日から再び使えます。このPCでの解析は続けて使えます。$/);
  expect(aiLimitMessage("proposal_allowance_exhausted",{},"UTC")).toContain("来月から再び使えます。");
  expect(aiLimitMessage("proposal_service_budget_exhausted",reset,"UTC")).toBe("今月は、サービス全体で AI（解析提案・考察）の利用が上限に達しました。1月1日から再び使えます。このPCでの解析は続けて使えます。");
  expect(aiLimitMessage("proposal_service_budget_exhausted",{resets_at:"not a date"},"UTC")).toContain("来月から再び使えます。");
  expect(aiLimitMessage("proposal_rate_limited",{retry_after_seconds:1260})).toBe("AI への依頼が短い時間に続いています。21 分後にもう一度送ってください。");
  expect(aiLimitMessage("proposal_rate_limited",{retry_after_seconds:0})).toContain("1 分後に");
  expect(aiLimitMessage("proposal_rate_limited")).toBe("AI への依頼が短い時間に続いています。しばらくしてからもう一度送ってください。");
  // An older relay's 429, and the operator's check, keep their fixed sentences.
  expect(errorMessage(new ApiError("proposal_quota_exhausted",429))).toBe("今月の AI（解析提案・考察）の利用上限に達しました。上限は毎月リセットされます。このPCでの解析は続けて使えます。");
  expect(errorMessage(new ApiError("proposal_budget_reconciliation_required",503))).toBe("AI（解析提案・考察）は点検のため止まっています。このPCでの解析は続けて使えます。");
  expect(errorMessage(new ApiError("proposal_rate_limited",429,[],{retry_after_seconds:60}))).toContain("1 分後に");
 });
});
