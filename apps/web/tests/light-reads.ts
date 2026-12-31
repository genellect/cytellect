import type {Page, Route} from "@playwright/test";

/* eslint-disable @typescript-eslint/no-explicit-any -- the records are those of each test */

/**
 * What the screen reads instead of whole results (requirement I07): every field's result without its regions, the run
 * that answers the saved conditions, a followed run with its results, a job by itself, and a comparison without its rows.
 * Answered from the full records the test's own routes give. They are asked for through the page, so a test keeps one set
 * of records, and a route it adds later counts here too. The API's own answers are tested in tests/test_many_fields.py.
 */
export async function lightReads(page: Page) {
  let workspace = "";
  const ask = (route: Route, path: string): Promise<any> => page.evaluate(async url => {
    const response = await fetch(url, {credentials: "include"});return response.ok ? await response.json() : null;}, new URL(path, route.request().url()).href);
  const answer = (route: Route, value: unknown) => route.fulfill({status: value === undefined ? 404 : 200, contentType: "application/json",
    headers: {"Access-Control-Allow-Origin": new URL(page.url()).origin, "Access-Control-Allow-Credentials": "true"},
    body: JSON.stringify(value === undefined ? {detail: "job_not_found"} : value)});
  const list = async (route: Route, path: string): Promise<any[]> => {const value = await ask(route, path);return Array.isArray(value) ? value : [];};

  /** A field's result as `FieldResult`; undefined when the test gives none. */
  async function summary(route: Route, revisions: any[], revision: string, field: string) {
    const saved = await ask(route, `/v1/revisions/${revision}/region-result?field_id=${encodeURIComponent(field)}`), record = revisions.find(value => value.id === revision);
    if (!saved?.report) return undefined;
    const {report, masks, config = {}} = saved, table = report.field_tables?.[field], rows: any[] = table?.rows ?? [];
    const left = new Set((report.exclusions ?? []).filter((item: any) => item.field_id === field).map((item: any) => item.region_id));
    const saturated = rows.filter(row => !left.has(row.region_id) && ((row.storage_limit_fraction ?? 0) > 0 || (row.acquisition_saturation_fraction ?? 0) > 0));
    return {field_id: field, revision_id: revision, recipe: config.recipe ?? record?.config?.recipe, measurement: config.measurement ?? report.measurement ?? null,
      protocol_version: report.protocol_version, exclusions: report.exclusions ?? [], backgrounds: config.backgrounds ?? {}, confirmed_channel_ids: config.confirmed_channel_ids ?? [],
      mask_revision_id: masks?.metadata?.mask_revision_id ?? null, regions: new Set((masks?.regions ?? rows.map(row => ({id: row.region_id}))).map((region: any) => region.id)).size,
      channels: [...new Set(rows.map(row => row.channel_id))], saturated: [...new Set(saturated.map(row => row.channel_id))], channel_provenance: table?.channel_provenance ?? [],
      stains: Object.fromEntries((record?.config?.field_snapshot?.[field]?.image_info?.channels ?? []).map((channel: any) => [channel.channel_id, channel.stain ?? null])),
      failure: table ? null : (report.field_failures ?? []).find((item: any) => item.field_id === field)?.reason ?? "region_field_analysis_failed", corrections: record?.corrections ?? 0};
  }
  async function withResults(route: Route, run: any) {
    if (!run?.steps) return run;
    const revisions = await list(route, `/v1/workspaces/${workspace}/revisions`), steps = [];
    for (const step of run.steps) steps.push({...step, result: ["succeeded", "reused"].includes(step.state) ? await summary(route, revisions, step.revision_id, step.field_id) ?? null : null});
    return {...run, steps, sequence: 0};
  }
  const rowsOf = (result: any): any[] => result.plot_data ?? result.y_source?.plot_data ?? [];
  /** As `without_observations` (cytellect_api/observations.py). */
  function light(result: any) {
    const without = (part: any) => {const {observation_ledger: records, plot_data, ...kept} = part;void plot_data;if (!records) return kept;
      const excluded: Record<string, number[]> = {};
      for (const record of records) if (record.field_id && Number.isInteger(record.region_id)) {const regions = excluded[record.field_id] ??= [];if (record.excluded === true) regions.push(record.region_id);}
      return {...kept, excluded_regions: excluded};};
    return {...without(result), ...(result.x_source ? {x_source: without(result.x_source)} : {}), ...(result.y_source ? {y_source: without(result.y_source)} : {}), observations: rowsOf(result).length};
  }

  async function handle(route: Route) {
    if (route.request().method() !== "GET") return route.fallback();
    const url = new URL(route.request().url()), path = url.pathname, named = /^\/v1\/workspaces\/([^/]+)/.exec(path)?.[1];if (named) workspace = decodeURIComponent(named);
    if (path.endsWith("/adopted-results")) {
      const [selection, revisions] = [await ask(route, `/v1/workspaces/${workspace}/selection`), await list(route, `/v1/workspaces/${workspace}/revisions`)], results = [];
      for (const entry of selection?.entries ?? []) for (const id of new Set([entry.revision_id, ...Object.values(entry.target_revisions ?? {})]))
        if (id && entry.field_id && revisions.some(value => value.id === id && value.state === "succeeded")) {const value = await summary(route, revisions, String(id), entry.field_id);if (value) results.push(value);}
      return answer(route, results);
    }
    if (path.endsWith("/runs/current")) {
      const [runs, spec] = [await list(route, `/v1/workspaces/${workspace}/runs`), await ask(route, `/v1/workspaces/${workspace}/analysis-spec`)];
      const run = runs.filter(value => value.spec_current ?? value.spec_version === spec?.version).sort((a, b) => b.created - a.created)[0];
      return answer(route, !run ? null : run.state === "adopted" ? run : await withResults(route, run));
    }
    if (path.endsWith("/runs/waiting")) {
      // Of each image the newest that nobody uses, where nothing of it is in use (what a run began with is not known here).
      const [runs, spec, selection] = [await list(route, `/v1/workspaces/${workspace}/runs`), await ask(route, `/v1/workspaces/${workspace}/analysis-spec`), await ask(route, `/v1/workspaces/${workspace}/selection`)];
      const seen = new Set((selection?.entries ?? []).filter((row: any) => row.revision_id).map((row: any) => row.field_id)), waiting = [];
      for (const run of runs.filter(value => value.state === "succeeded" && (value.spec_current ?? value.spec_version === spec?.version)).sort((a, b) => b.created - a.created)) {
        const steps = (run.steps ?? []).filter((step: any) => !seen.has(step.field_id));for (const step of steps) seen.add(step.field_id);
        if (steps.length) waiting.push(await withResults(route, {...run, steps}));}
      return answer(route, waiting);
    }
    if (path.includes("/runs/")) return answer(route, await withResults(route, await ask(route, path)));
    const job = decodeURIComponent(path.split("/")[3]);
    if (path.endsWith("/observations")) {
      const wanted = ["condition", "sample", "experimental_unit"].filter(key => url.searchParams.has(key)), rows = rowsOf(await ask(route, `/v1/jobs/${job}/result`) ?? {}).filter(row => wanted.every(key => row[key] === url.searchParams.get(key)));
      const from = Number(url.searchParams.get("offset") ?? 0);return answer(route, {total: rows.length, rows: rows.slice(from, from + Number(url.searchParams.get("limit") ?? 1000))});
    }
    if (path.endsWith("/result")) {const result = await ask(route, path);return answer(route, result ? light(result) : undefined);}
    return answer(route, (await list(route, `/v1/workspaces/${workspace}/jobs`)).find(value => value.id === job));
  }
  // A page that is left or closed meanwhile asks for nothing any more.
  await page.route(/\/v1\/workspaces\/[^/]+\/(adopted-results|runs\/current|runs\/waiting|runs\/[^/?]+\?results=true.*)$|\/v1\/jobs\/[^/?]+(\/result\?observations=false|\/observations\?.*)?$/, route => handle(route).catch(() => route.abort().catch(() => undefined)));
}
