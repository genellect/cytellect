import {lightReads} from "./light-reads";
import {aiReadFixture} from "./ai-read-fixture";
import {noImports} from "./import-service";
import {appAlerts} from "./app-alerts";
import {expect, test} from "@playwright/test";

/** Synthetic transport fixture: masks must never be relabelled as another channel's result. */
test("a new target cannot display the previous target mask while running or after failure", async ({page}) => {
  const channels = ["c1", "c2"].map(channel_id => ({channel_id,label:channel_id,stain:null}));
  const field = {id:"field",workspace_id:"mask-identity",metadata:{},image_info:{shape:[32,32],channels}};
  const recipe = {id:"region-2d",version:"1.2.0",source:"stardist_nuclear",region_set_id:"nuclei",label:"核",defining_channel_id:"c1",nuclear_role_source:"user_selected_role"};
  const selection = {version:1,entries:[{id:"entry",field_id:"field",revision_id:"nuclei",target_revisions:{nuclei:"nuclei"},exclusion_reason:null}]};
  let started = false;
  let spec = {version:0,spec:null as unknown};
  let release: (() => void) | undefined;
  const pending = new Promise<void>(resolve => {release = resolve;});
  await page.route("**/v1/**", async route => {
    if(await aiReadFixture(route)||await noImports(route))return;

    const path = new URL(route.request().url()).pathname;
    const headers = {"Access-Control-Allow-Origin":new URL(page.url()).origin,"Access-Control-Allow-Credentials":"true","Access-Control-Allow-Headers":"content-type,x-cytellect-request"};
    const json = (body: unknown, status = 200) => route.fulfill({status,headers,contentType:"application/json",body:JSON.stringify(body)});
    if (route.request().method() === "OPTIONS") return route.fulfill({status:204,headers});
    if (path === "/v1/session") return json({authenticated:true,retention_hours:24,demo:false});
    if (path === "/v1/workspaces/mask-identity") return json({id:"mask-identity",active_revision:"nuclei"});
    if (path.endsWith("/selection")) return json(selection);
    if(path.endsWith("/colours"))return json([]);
    if (path.endsWith("/channel-assignments")) return json({version:0,assignments:[]});
    if (path.endsWith("/field-links")) return json({version:0,entries:[]});
    if(path.endsWith("/acquisition"))return json({settings:{state:"absent",field_count:1,recorded_field_ids:[],differences:[]},channels:{},pixel_sizes:{state:"absent",field_count:1,known_field_ids:[]},dates:{}});
    if (path.endsWith("/analysis-spec")) {
      if(route.request().method()==="PUT")spec={...route.request().postDataJSON(),version:spec.version+1};
      return json(spec);
    }
    if(path.endsWith("/runs")&&route.request().method()==="GET")return json([]);
    if (path.endsWith("/region-fields")) return json([field]);
    if (path.endsWith("/revisions")) return json([{id:"nuclei",state:"succeeded",created:1,config:{recipe,field_ids:["field"]}}]);
    if (path.endsWith("/jobs")) return json([]);
    // One field of a revision in one request (#317 A4): what the three reads it replaces answer.
    const measured=()=>({revision_id:"nuclei",field_failures:[],exclusions:[],field_tables:{field:{rows:channels.map(channel => ({region_id:7,channel_id:channel.channel_id,area_px:64,mean:20,median:20,integrated:1280}))}}}),outlined=()=>({regions:[{id:7,points:[[4,4],[12,4],[12,12],[4,12]]}],metadata:{mask_revision_id:"mask-nuclei"}});
    if(path.endsWith("/region-result")){const config:{recipe?:unknown;measurement?:unknown;backgrounds?:unknown;confirmed_channel_ids?:unknown}|undefined={recipe};
      return json({report:measured(),masks:outlined(),config:{recipe:config?.recipe??null,measurement:config?.measurement??null,backgrounds:config?.backgrounds??{},confirmed_channel_ids:config?.confirmed_channel_ids??[]}});}
    if(path.endsWith("/region-measurements"))return json(measured());
    if(path.endsWith("/region-masks"))return json(outlined());
    if (path.endsWith("/preview")) return route.fulfill({headers,contentType:"image/png",body:Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aU1sAAAAASUVORK5CYII=","base64")});
    if (path.endsWith("/runs")&&route.request().method()==="POST") {
      expect(route.request().postDataJSON()).toMatchObject({target:"cell",field_ids:["field"],purpose:"measurement"});
      started = true; await pending;
      return json({detail:"worker_process_failed"},500);
    }
    return json({detail:"unused_fixture_route"},404);
  });
  await lightReads(page);
  await page.goto("/workspace?id=mask-identity");
  const image = page.getByRole("group", {name:/視野 1.*c1/});
  await expect(image.locator('[data-region="7"]')).toHaveCount(1);
  const overflow = () => image.evaluate(element => {
    const viewport = element.parentElement!;
    return Math.max(viewport.scrollWidth - viewport.clientWidth, viewport.scrollHeight - viewport.clientHeight);
  });
  await expect.poll(overflow).toBeLessThanOrEqual(2);
  const navigation=page.getByRole("navigation",{name:"作業の切替"});
  await navigation.getByRole("button", {name:"統計",exact:true}).click();
  await expect(image).toBeHidden();
  await navigation.getByRole("button", {name:"画像",exact:true}).click();
  await expect(image).toBeVisible();
  await expect.poll(overflow).toBeLessThanOrEqual(2);
  // Region numbers do not blanket the image; the selected number is still identifiable.
  await expect(image.locator("text")).toHaveCount(0);
  await image.locator('[data-region="7"]').click();
  await expect(image.locator("text")).toHaveText("7");
  await page.getByRole("button",{name:"設定パネル",exact:true}).click();
  const method = page.getByRole("complementary",{name:"画像解析",exact:true});
  // The current UI exposes independent manual cell ROIs. Changing target starts
  // their run, while the adopted nuclear mask must stay on its own target.
  await method.getByRole("combobox",{name:"領域",exact:true}).selectOption("cell");
  await expect.poll(() => started).toBe(true);
  await expect(image.locator("[data-region]")).toHaveCount(0);
  release!();
  await expect(appAlerts(page)).toBeVisible();
  await expect(image.locator("[data-region]")).toHaveCount(0);
  await method.getByRole("combobox",{name:"領域",exact:true}).selectOption("nuclei");
  await expect(image.locator('[data-region="7"]')).toHaveCount(1);
});
