import {describe,expect,it} from "vitest";
import type {NucleusTableData} from "@/lib/workspace/api-adapter";
import {headerParts,nucleusTableKey,nucleusTableView,requestedColumn,sizeBreakdown} from "./nucleus-table-model";

const values=(channel_id:string,role:"nuclear_stain"|"measure",mean:number,integrated:number,corrected:number|null,saturation=0)=>({
  channel_id,role,mean,integrated,mean_corrected:corrected,integrated_corrected:corrected===null?null:corrected*4,
  intensity_missing_reason:null,correction_missing_reason:corrected===null?"background_not_established":null,
  storage_limit_fraction:0,acquisition_saturation_fraction:saturation,acquisition_saturation_missing_reason:null});
const measured={status:"measured" as const,reason:null,count:2,union_area_px:5,union_area_um2:1.25,union_area_um2_missing_reason:null,area_fraction:0.2,
  largest_object_area_px:4,largest_object_fraction:0.8,eccentricity:0.5,eccentricity_missing_reason:null,excluded_objects:1};
const missing=(reason:string)=>({status:"missing" as const,reason,count:null,union_area_px:null,union_area_um2:null,union_area_um2_missing_reason:null,area_fraction:null,
  largest_object_area_px:null,largest_object_fraction:null,eccentricity:null,eccentricity_missing_reason:null,excluded_objects:0});
const row=(nucleus_id:number,nucleoli:NucleusTableData["rows"][number]["nucleoli"],extra:Partial<NucleusTableData["rows"][number]>={})=>({
  nucleus_id,excluded:false,exclusion_scope:null,exclusion_reason:null,touches_border:false,nucleus_area_px:25,nucleus_area_um2:6.25,area_missing_reason:null,
  channels:[values("dna","nuclear_stain",100,2500,null),values("npm1","measure",40.25,1006,30,nucleus_id===2?0.01:0)],nucleoli,...extra});
const table:NucleusTableData={protocol:"nucleus-table/1.1.0",field_id:"f1",nuclear_revision_id:"n",nuclear_mask_revision_id:"n",nuclear_mask_sha256:"a".repeat(64),nuclear_adopted:true,
  measurement_protocol_version:"4.0.0",nuclear_channel_id:"dna",nucleolar_source:{revision_id:"c",mask_revision_id:"c",mask_sha256:"b".repeat(64),adopted:true,field_excluded:false},
  calibration:{pixel_size_x_um:0.5,pixel_size_y_um:0.5,confirmed:true},field_excluded:false,
  channels:[{channel_id:"dna",label:"c1",stain:"Hoechst",role:"nuclear_stain"},{channel_id:"npm1",label:"c2",stain:"NPM1",role:"measure"}],
  backgrounds:[{channel_id:"dna",source:"not_established",confirmed_by_researcher:false,median:null},{channel_id:"npm1",source:"confirmed_roi",confirmed_by_researcher:true,median:10}],
  rows:[row(1,measured),row(2,missing("no_candidate")),row(3,{...missing("nucleus_excluded"),status:"not_measured"},{excluded:true,exclusion_scope:"nucleus",exclusion_reason:"mitotic"})]};
const channels=[{id:"dna",stain:"Hoechst"},{id:"npm1",stain:"NPM1"}];


describe("nucleus table view",()=>{
  it("shows each stain by name, the nuclear stain as integrated signal, and corrected values only where measured",()=>{
    const view=nucleusTableView(table,channels);
    expect(view.columns.map(column=>column.label)).toEqual(["核","核面積 / µm²","Hoechst 積算","NPM1 平均","NPM1 平均（背景補正）",
      "核小体数","核小体の面積 / µm²","核小体の面積 / 核","最大の核小体 / 核小体全体","核小体の離心率","状態"]);
    // The same nucleus's absolute nucleolar area and its fraction of the nucleus are both read.
    expect(view.rows[0].cells.map(cell=>cell.text)).toEqual(["6.3","2,500","40.3","30.0","2","1.25","20.0%","80.0%","0.500","除外した核小体 1"]);
  });
  it("calls a colour without a stain as its file does",()=>{
    expect(nucleusTableView(table,[{id:"dna",label:"核"},{id:"npm1",label:"抗体",stain:null}]).columns.map(column=>column.label).slice(2,4)).toEqual(["核 積算","抗体 平均"]);
  });
  it("adds nucleolar circularity after eccentricity only to tables computed with it, and names why it is missing (2026-12-21)",()=>{
    // A table saved before circularity (the public demo's recordings) keeps its columns as they were.
    expect(nucleusTableView(table,channels).columns.map(column=>column.key)).not.toContain("circularity");
    const round={...table,rows:[row(1,{...measured,circularity:0.912,circularity_missing_reason:null}),
      row(2,{...measured,circularity:null,circularity_missing_reason:"nucleoli_below_minimum_area"}),row(3,missing("no_candidate"))]};
    const view=nucleusTableView(round,channels);
    const at=view.columns.findIndex(column=>column.key==="circularity");
    expect(view.columns[at].label).toBe("核小体の円形度");
    expect(view.columns[at-1].key).toBe("eccentricity");
    expect(view.rows[0].cells[at-1].text).toBe("0.912");
    expect(view.rows[1].cells[at-1]).toMatchObject({text:"—",title:"核小体がすべて 64 px 未満で、円形度を測れない"});
    // The requested measure reads the same column.
    expect(requestedColumn(round,{version:"1.0.0",metric:"nucleolar_circularity",region_set_id:"nucleoplasm",channel_id:null})).toBe("circularity");
    expect(requestedColumn(table,{version:"1.0.0",metric:"nucleolar_circularity",region_set_id:"nucleoplasm",channel_id:null})).toBeNull();
  });
  it("adds the saved decision, its judged value and threshold, and marks a nucleus the decision does not hold (MV-07)",()=>{
    const gate={stain:"NPM1",nuclei:{1:{status:"positive",value:40.25,threshold:35},2:{status:"unclassified",value:null,threshold:35,reason:"channel_value_missing"}}};
    const view=nucleusTableView(table,channels,gate);
    expect(view.columns.slice(0,5).map(column=>column.label)).toEqual(["核","判定","NPM1 判定値","しきい値","核面積 / µm²"]);
    expect(view.rows.map(row=>row.cells.slice(0,3).map(cell=>cell.text))).toEqual([["陽性","40.3","35.0"],["未判定","—","35.0"],["—","—","—"]]);
    expect(view.rows.map(row=>row.status)).toEqual(["positive","unclassified",undefined]);
    expect(view.rows[2].cells[0].title).toBe("判定の記録にない核");
  });
  it("keeps a nucleus without an adopted nucleolus missing with its reason, never zero, and accounts for every nucleus",()=>{
    const view=nucleusTableView(table,channels);
    const second=view.rows[1].cells;
    expect(second.slice(4,9).map(cell=>cell.text)).toEqual(["—","—","—","—","—"]);
    expect(second[4].title).toBe("核小体の候補なし");
    expect(second[9].text).toBe("核小体の候補なし");
    expect(view.rows[2].cells.at(-1)?.text).toBe("除外：mitotic");
    expect(view.ledger).toBe("核 3 個 · 除外 1 · 核小体を確定 1 · 欠測 1（核小体の候補なし 1） · NPM1の飽和した画素を含む核 1");
  });
  it("names a whole-field exclusion and its reason on every nucleus",()=>{
    const excluded={...missing("nucleus_excluded"),status:"not_measured" as const};
    const view=nucleusTableView({...table,field_excluded:true,rows:[row(1,excluded,{excluded:true,exclusion_scope:"field",exclusion_reason:"焦点外"})]},channels);
    expect(view.rows[0].cells.at(-1)?.text).toBe("視野を除外：焦点外");
    expect(view.ledger.startsWith("核 1 個 · 除外 1")).toBe(true);
  });
  it("invites nucleolar analysis when only nuclei are adopted, and uses pixels without a confirmed calibration",()=>{
    const view=nucleusTableView({...table,nucleolar_source:null,calibration:null,rows:[row(1,{...missing("nucleolar_revision_not_selected"),status:"not_measured"})]},channels);
    expect(view.columns.map(column=>column.label)).toEqual(["核","核面積 / px²","Hoechst 積算","NPM1 平均","NPM1 平均（背景補正）","状態"]);
    expect(view.rows[0].cells[0].text).toBe("25");
    expect(view.ledger).toBe("核 1 個 · 核小体：未解析");
  });
  it("shows uncalibrated nucleolar area in pixels, unconfirmed review candidates as missing, and unadopted nuclei",()=>{
    const view=nucleusTableView({...table,calibration:null,nuclear_adopted:false,rows:[row(1,measured),row(2,missing("review_required"))]},channels);
    expect(view.columns.find(column=>column.key==="union")?.label).toBe("核小体の面積 / px²");
    expect(view.rows[0].cells[5].text).toBe("5");
    expect(view.rows[1].cells.at(-1)?.text).toBe("候補の確認待ち");
    expect(view.ledger).toBe("核 2 個（採用前の候補） · 核小体を確定 1 · 欠測 1（候補の確認待ち 1） · NPM1の飽和した画素を含む核 1");
  });
  it("counts nucleoli not adopted yet as candidates, not as missing observations (#326 U18)",()=>{
    const pending=missing("nucleolar_revision_not_adopted");
    expect(nucleusTableView({...table,rows:[row(1,pending),row(2,pending)]},channels).ledger).toBe("核 2 個 · 核小体は採用前の候補 2 · NPM1の飽和した画素を含む核 1");
    expect(nucleusTableView({...table,rows:[row(1,measured),row(2,pending),row(3,missing("review_required"))]},channels).ledger)
      .toBe("核 3 個 · 核小体を確定 1 · 核小体は採用前の候補 1 · 欠測 1（候補の確認待ち 1） · NPM1の飽和した画素を含む核 1");
  });
  it("shows the values of candidate nucleoli and names them as candidates, with the same numbers as once adopted (1.1.0)",()=>{
    const candidates={...table,nucleolar_source:{...table.nucleolar_source!,adopted:false}},view=nucleusTableView(candidates,channels),adopted=nucleusTableView(table,channels);
    expect(view.rows[0].cells.slice(4,9).map(cell=>cell.text)).toEqual(["2","1.25","20.0%","80.0%","0.500"]);
    expect(view.rows[0].cells.slice(4,9).map(cell=>cell.text)).toEqual(adopted.rows[0].cells.slice(4,9).map(cell=>cell.text));
    expect(new Set(view.rows[0].cells.slice(4,9).map(cell=>cell.title))).toEqual(new Set(["採用前の候補の値（核小体を採用すると確定）"]));
    expect(view.rows[0].cells.at(-1)?.text).toBe("核小体は未採用・除外した核小体 1");
    // A nucleus without a nucleolus keeps its reason, and no nucleus is counted as confirmed.
    expect(view.rows[1].cells[4]).toEqual({text:"—",title:"核小体の候補なし"});
    expect(view.ledger).toContain("核小体は採用前の候補 1 · 欠測 1（核小体の候補なし 1）");expect(view.ledger).not.toContain("確定");
  });
  it("says once above the rows that every nucleolus is a candidate, and on the rows when only some are (#347)",()=>{
    const source={...table.nucleolar_source!,adopted:false},states=(rows:typeof table.rows,adopted=false)=>nucleusTableView({...table,nucleolar_source:{...source,adopted},rows},channels);
    const every=states([row(1,{...measured,excluded_objects:0}),row(2,measured),row(3,{...measured,excluded_objects:0},{touches_border:true})]);
    expect(every.rows.map(item=>item.cells.at(-1)?.text)).toEqual(["","除外した核小体 1","画像の端に接する"]);
    // The table still says it, above the rows and on each value.
    expect(every.ledger).toContain("核小体は採用前の候補 3");expect(every.rows[0].cells[4].title).toContain("採用前の候補の値");
    const some=states([row(1,{...measured,excluded_objects:0}),row(2,missing("no_candidate"))]);
    expect(some.rows.map(item=>item.cells.at(-1)?.text)).toEqual(["核小体は未採用","核小体の候補なし"]);
    // Without values, "not adopted" is why they are missing: it stays.
    expect(states([row(1,missing("nucleolar_revision_not_adopted"))]).rows[0].cells.at(-1)?.text).toBe("核小体は未採用");
  });
  it("counts pixels at the file's maximum as saturated and names an unconfirmed automatic background",()=>{
    const capped={...values("npm1","measure",40,1000,30),acquisition_saturation_fraction:null,acquisition_saturation_missing_reason:"acquisition_limit_unknown",storage_limit_fraction:0.02};
    const view=nucleusTableView({...table,backgrounds:[{channel_id:"npm1",source:"automatic_candidate",confirmed_by_researcher:false,median:8}],
      rows:[row(1,measured,{channels:[values("dna","nuclear_stain",100,2500,null),capped]})]},channels);
    expect(view.ledger).toBe("核 1 個 · 核小体を確定 1 · NPM1の飽和した画素を含む核 1 · NPM1の補正値は自動推定の背景（未確認）");
  });
  it("names nucleoli that could not be read for the field, and why confirmed nucleoli have no µm²",()=>{
    const unread=nucleusTableView({...table,nucleolar_source:null,rows:[row(1,{...missing("nucleolar_revision_unavailable"),status:"not_measured"})]},channels);
    expect(unread.ledger).toBe("核 1 個 · この視野の核小体を読み込めない");
    const mismatch=nucleusTableView({...table,rows:[row(1,{...measured,union_area_um2:null,union_area_um2_missing_reason:"calibration_mismatch"})]},channels);
    expect(mismatch.rows[0].cells[5]).toEqual({text:"—",title:"核と核小体で画素寸法が異なる"});
  });
  it("asks for the table again when the field is excluded or restored, though no revision changes",()=>{
    const kept=nucleusTableKey("f1","n","c",undefined);
    expect(nucleusTableKey("f1","n","c",null)).toBe(kept);
    expect(nucleusTableKey("f1","n","c","")).toBe(kept);
    expect(nucleusTableKey("f1","n","c","焦点外")).not.toBe(kept);
    expect(nucleusTableKey("f1","n","c","別の理由")).not.toBe(nucleusTableKey("f1","n","c","焦点外"));
    // Identifiers and reasons never run into one another.
    expect(nucleusTableKey("f1|n","","c")).not.toBe(nucleusTableKey("f1","n|","c"));
  });
});

describe("nucleolar size breakdown",()=>{
  // Decision 20 (2026-11-21): small adopted nucleoli stay in the values; the ledger shows how many there are.
  it("shows the API's count of confirmed nucleoli by size, in µm² or px²",()=>{
    const view=nucleusTableView({...table,rows:[row(1,measured),row(2,missing("indeterminate"))],
      nucleolar_sizes:{unit:"um2",small_limit:1,small:2,other:1}},channels);
    expect(view.ledger).toContain("欠測 1（核小体を判定不能 1）");
    expect(view.ledger).toContain("核小体の大きさ：1 µm² 未満 2、1 µm² 以上 1");
    expect(sizeBreakdown({...table,nucleolar_sizes:{unit:"px2",small_limit:8,small:2,other:1}}))
      .toBe("核小体の大きさ：8 px² 以下 2、それより大きい 1");
  });
  it("shows nothing for tables saved before object areas were recorded",()=>{
    expect(nucleusTableView(table,channels).ledger).not.toContain("核小体の大きさ");
  });
});

describe("the requested measure in the nucleus table (#317 B6)",()=>{
  const fraction={metric:"nucleolar_area_fraction",region_set_id:"nucleoplasm" as const,channel_id:null};
  it("puts the requested column first, with each nucleus's value and its text as the table shows it",()=>{
    const view=nucleusTableView(table,channels,undefined,fraction);
    // A nucleolar measure brings the nucleoli's other values forward, then the state (#347); every column stays.
    expect(view.columns.map(column=>column.label)).toEqual(["核","核小体の面積 / 核","核小体数","核小体の面積 / µm²","最大の核小体 / 核小体全体","核小体の離心率","状態","核面積 / µm²","Hoechst 積算","NPM1 平均","NPM1 平均（背景補正）"]);
    expect(view.requested).toMatchObject({key:"fraction",requested:true});
    expect(view.rows[0].cells.map(cell=>cell.text)).toEqual(["20.0%","2","1.25","80.0%","0.500","除外した核小体 1","6.3","2,500","40.3","30.0"]);
    expect(view.rows.map(row=>row.requested)).toEqual([{value:0.2,text:"20.0%"},{value:null,text:"—"},{value:null,text:"—"}]);
    // A measure of another kind only moves its own column; the others keep their order and values.
    const area=nucleusTableView(table,channels,undefined,{metric:"mean",region_set_id:"nuclei",channel_id:"npm1"}),plain=nucleusTableView(table,channels);
    expect(area.columns.slice(2).map(column=>column.key)).toEqual(plain.columns.slice(1).map(column=>column.key).filter(key=>key!=="npm1:mean"));
    expect(area.rows[0].cells.slice(1).map(cell=>cell.text)).toEqual(plain.rows[0].cells.filter((_,index)=>plain.columns[index+1].key!=="npm1:mean").map(cell=>cell.text));
  });
  it("finds a stain's column by its role and the area in the table's unit, and nothing the table does not show",()=>{
    expect(requestedColumn(table,{metric:"mean",region_set_id:"nuclei",channel_id:"npm1"})).toBe("npm1:mean");
    expect(requestedColumn(table,{metric:"mean_corrected",region_set_id:"nuclei",channel_id:"npm1"})).toBe("npm1:mean:corrected");
    expect(requestedColumn(table,{metric:"integrated",region_set_id:"nuclei",channel_id:"dna"})).toBe("dna:integrated");
    expect(requestedColumn(table,{metric:"area_um2",region_set_id:"nuclei",channel_id:null})).toBe("area");
    expect(requestedColumn(table,{metric:"area_px",region_set_id:"nuclei",channel_id:null})).toBeNull();
    expect(requestedColumn(table,{metric:"nucleolar_area_um2",region_set_id:"nucleoplasm",channel_id:null})).toBe("union");
    // A nucleoplasm's own intensity is not a column of this table; neither is a field's count.
    expect(requestedColumn(table,{metric:"mean",region_set_id:"nucleoplasm",channel_id:"npm1"})).toBeNull();
    expect(requestedColumn(table,{metric:"nucleus_count",region_set_id:"nuclei",channel_id:null})).toBeNull();
    expect(requestedColumn({...table,nucleolar_source:null},fraction)).toBeNull();
    expect(nucleusTableView(table,channels,undefined,null).requested).toBeNull();
  });
});


describe("candidate values of the requested measure (#317 B6)", () => {
  it("fills the requested column from a candidate run's summary only where the table has no confirmed value", () => {
    const request = {version: "1.0.0" as const, metric: "nucleolar_area_fraction", region_set_id: "nucleoplasm" as const, channel_id: null};
    const candidates = new Map([[1, {value: 0.134, text: "13.4%"}]]);
    const unconfirmed: NucleusTableData = {...table, nucleolar_source: {...table.nucleolar_source!, adopted: false},
      rows: [row(1, missing("nucleolar_revision_not_adopted")), row(2, measured)]};
    const plain = nucleusTableView(unconfirmed, channels, undefined, request);
    const view = nucleusTableView(unconfirmed, channels, undefined, request, new Map([...candidates, [2, {value: 0.5, text: "50.0%"}]]));
    expect(plain.rows[0].cells[0].text).toBe("—");
    expect(view.rows[0].cells[0]).toEqual({text: "13.4%", title: "採用前の候補の値（核小体を採用すると確定）"});
    expect(view.rows[0].requested).toEqual({value: 0.134, text: "13.4%"});
    // A confirmed value is never replaced.
    expect(view.rows[1].cells[0]).toEqual(plain.rows[1].cells[0]);
  });
});

describe("the headers of the nucleus table (#347)",()=>{
  it("take two lines at most, and read as their whole name",()=>{
    const labels:Array<[string,string[]]>=[["核",["核"]],["状態",["状態"]],["核小体数",["核小体数"]],["核小体の面積 / µm²",["核小体の面積 ","/ µm²"]],["最大の核小体 / 核小体全体",["最大の核小体 ","/ 核小体全体"]],
      ["核小体の離心率",["核小体の","離心率"]],["Hoechst 積算",["Hoechst ","積算"]],["NPM1 平均（背景補正）",["NPM1 平均","（背景補正）"]]];
    for(const [label,parts] of labels){expect(headerParts(label)).toEqual(parts);expect(headerParts(label).join("")).toBe(label);}
  });
});
