import {descriptiveSupported} from "../../../lib/workspace/comparison-adapter";
import {describe,it,expect} from "vitest";
import {chosenSize,associationAxes,associationSupported,checkedPlot,exploratoryPositivity,regionsAtLimit,resultAtLimit,atLimitLine,emptyMetadata,numericFigureFiles,restoredMetric,resultRequest,resultSeries,runTable,savedResultJobs,seriesOrder,withMaskCorrections,type ResultDesign,defaultPlot,draftComposition,figurePages,pagePng} from "./connected-results-model";

const design:ResultDesign={operation:"comparison",metric:"mean",channel:"gfp",regionSet:"nuclei",paired:false,rank:false,unit:"independent cultures",pairing:"",independence:true,acquisition:true,sampling:true,missingness:true,contrasts:[["A","B"]],xMetric:"area_px",xChannel:null};
const fields={f1:{...emptyMetadata,condition:"A",sample:"s1",experimental_unit:"u1",acquisition_date:"day1"},f2:{...emptyMetadata,condition:"B",sample:"s2",experimental_unit:"u2",acquisition_date:"day1"}};
const plot=checkedPlot(178,100,7,"","","","");
describe("connected result contracts",()=>{
  it("restores no metric from a proposal that named none, so the selector keeps its own",()=>{
    // A descriptive proposal with metrics: [] saves statistics without a metric (the AI asked for channels first).
    expect(restoredMetric({})).toBeNull();
    expect(restoredMetric({metric:null})).toBeNull();
    expect(restoredMetric({metric:"mean"})).toBe("mean");
    expect(restoredMetric({metric:"ncl_log2_nucleoplasm_over_nucleoli"})).toBe("log2_nucleoplasm_over_nucleolus");
  });
  it("uses only declared numeric formats for the original renderer manifest",()=>{
    expect(numericFigureFiles({source_files:["data.csv","figure.svg"],formats:["svg","pdf","png","html"]})).toEqual(["data.csv","figure.svg","figure.pdf","figure.png"]);
    expect(numericFigureFiles({source_files:["data.csv"]})).toEqual(["data.csv"]);
  });
  it("reads a result by its newest drawing, and keeps the ones before it for when that one cannot be read",()=>{
    const job=(id:string,created:number,rest:object={})=>({id,created,kind:"figure-render",state:"succeeded",source_job_id:null as string|null,...rest});
    const jobs=[job("s1",1,{kind:"statistics"}),job("d1",2,{source_job_id:"s1"}),job("s2",3,{kind:"statistics"}),job("d2",4,{source_job_id:"s1"}),
      job("failed",5,{source_job_id:"s2",state:"failed"}),job("running",6,{kind:"statistics",state:"running"}),job("outlines",7,{kind:"analysis"})];
    expect(savedResultJobs(jobs).map(shown=>shown.map(value=>value.id))).toEqual([["d2","d1","s1"],["s2"]]);
    // The recorded demo's jobs do not name what they draw: each is read by itself.
    expect(savedResultJobs([job("s1",1,{kind:"statistics"}),{...job("d1",2),source_job_id:undefined}]).map(shown=>shown.map(value=>value.id))).toEqual([["d1"],["s1"]]);
  });
  it("takes the PNG of the page on screen from the saved list, and never another page's",()=>{
    const paged=["plot-data.csv","figure-001.svg","figure-001.pdf","figure-001.png","figure-002.svg","figure-002.pdf","figure-002.png"];
    expect(figurePages(paged)).toEqual(["figure-001.svg","figure-002.svg"]);
    expect(figurePages(paged).map(page=>pagePng(paged,page))).toEqual(["figure-001.png","figure-002.png"]);
    const comparison=["figure.svg","figure.pdf","figure.png","fields.svg","fields.png"];
    expect(figurePages(comparison)).toEqual(["figure.svg"]);expect(pagePng(comparison,"figure.svg")).toBe("figure.png");
    // Drawn for the screen: the SVG alone. The check of the fields is not the figure's PNG.
    expect(pagePng(["figure.svg","fields.svg","fields.png"],"figure.svg")).toBeUndefined();
    expect(pagePng(paged.filter(name=>name!=="figure-002.png"),"figure-002.svg")).toBeUndefined();
  });
  it("uses selected raw metric and declared contrasts without changing observation units",()=>{
    const result=resultRequest(design,fields,plot);
    expect(result).toMatchObject({mode:"region-experimental-unit",test:"welch-t",selection:{source:"region",metric:"mean",channel_id:"gfp"},aggregation:"field-median_sample-mean_unit-mean-v1",comparison_family:{contrasts:[["A","B"]]}});
  });
  it("carries an explicit GFP nucleus filter into actual selection",()=>{
    expect(resultRequest({...design,gfp:{channel:"gfp",controls:["f1"]}},fields,plot)).toMatchObject({selection:{gfp_gate:{gfp_channel_id:"gfp",control_field_ids:["f1"],percentile:99}}});
    expect(()=>resultRequest({...design,gfp:{channel:"gfp",controls:[]}},fields,plot)).toThrow();
  });
  it("carries the same GFP selection into both association axes",()=>{
    const result=resultRequest({...design,operation:"association",gfp:{channel:"gfp",controls:["f1"]}},fields,plot);
    expect(result).toMatchObject({version:"1.1.0",x_selection:{gfp_gate:{control_field_ids:["f1"]}},y_selection:{gfp_gate:{control_field_ids:["f1"]}}});
  });
  it("preserves exploratory GFP method, threshold and corrected-value selection",()=>{
    const filter={version:"1.1.0" as const,gate_protocol:"gfp-gate/3.0.0" as const,gfp_channel_id:"gfp",method:"manual" as const,threshold:-2,values:"corrected" as const,keep:"negative" as const};
    expect(resultRequest({...design,gfp:filter},fields,plot)).toMatchObject({selection:{gfp_gate:filter}});
    expect(resultRequest({...design,operation:"distribution",gfp:{...filter,method:"batch_otsu",threshold:null}},fields,plot)).toMatchObject({selection:{gfp_gate:{method:"batch_otsu",threshold:null,values:"corrected"}}});
  });
  it("associations retain selected axes and condition scope",()=>{
    expect(resultRequest({...design,operation:"association",rank:true},fields,plot)).toMatchObject({mode:"region-association",method:"spearman",scope:"per-condition",x_selection:{metric:"area_px",channel_id:null},y_selection:{metric:"mean",channel_id:"gfp"},plot:{kind:"scatter"}});
  });
  it("blocks unconfirmed design and missing experimental metadata",()=>{
    // Without the acquisition statement of 実験 nothing is compared or associated, a description included (S10).
    expect(()=>resultRequest({...design,acquisition:false,sampling:false},fields,plot)).toThrow("撮影条件");
    expect(()=>resultRequest({...design,inference:false,acquisition:false,sampling:false},fields,plot)).toThrow("撮影条件");
    expect(()=>resultRequest({...design,operation:"association",acquisition:false,sampling:false},fields,plot)).toThrow("撮影条件");
    expect(()=>resultRequest({...design,missingness:false},fields,plot)).toThrow();
    expect(()=>resultRequest(design,{...fields,f1:{...fields.f1,experimental_unit:null}},plot)).toThrow();
  });
  it("tests only with declared independence; a description needs none (E-05, genellect/cytellect#257 decision 11)",()=>{
    expect(()=>resultRequest({...design,independence:false},fields,plot)).toThrow();
    expect(resultRequest({...design,independence:false,inference:false},fields,plot)).toMatchObject({test:"none",design:{confirmed:true},acquisition_review:{confirmed:true,basis:"same-settings"},missingness_confirmed:true});
    expect(()=>resultRequest({...design,operation:"association",independence:false},fields,plot)).toThrow("独立性");
  });
  it("maps the acquisition statement to the API's basis: calibrated areas, otherwise the same settings (owner decision on #273)",()=>{
    // 「群の間で撮影・画素条件を比べられる」 covers both cases of S10; the API accepts calibrated-area only for µm² areas.
    expect(resultRequest({...design,metric:"area_um2",channel:null},fields,plot)).toMatchObject({acquisition_review:{confirmed:true,basis:"calibrated-area"}});
    expect(resultRequest(design,fields,plot)).toMatchObject({acquisition_review:{confirmed:true,basis:"same-settings"}});
    expect(resultRequest({...design,metric:"area_px",channel:null},fields,plot)).toMatchObject({acquisition_review:{basis:"same-settings",spatial_sampling_confirmed:true}});
    expect(resultRequest({...design,operation:"association"},fields,plot)).toMatchObject({acquisition_review:{basis:"same-settings"}});
  });
  it("states spatial sampling only from the acquisition statement",()=>{
    expect(resultRequest({...design,metric:"area_px",channel:null},fields,plot)).toMatchObject({acquisition_review:{spatial_sampling_confirmed:true}});
    expect(()=>resultRequest({...design,metric:"area_px",channel:null,sampling:false},fields,plot)).toThrow("空間サンプリング");
    expect(resultRequest({...design,operation:"association"},fields,plot)).toMatchObject({design:{kind:"independent",confirmed:true},acquisition_review:{spatial_sampling_confirmed:true},missingness_confirmed:true});
    expect(resultRequest({...design,operation:"association",sampling:false},fields,plot)).toMatchObject({acquisition_review:{spatial_sampling_confirmed:false}});
  });
  it("distribution needs no fabricated experiment metadata",()=>{
    expect(resultRequest({...design,operation:"distribution",independence:false,acquisition:false,sampling:false,missingness:false},{f1:emptyMetadata},plot)).toMatchObject({mode:"descriptive",group_by:"field",selection:{metric:"mean",channel_id:"gfp"}});
  });
  it("figure series and order list exactly the compared groups",()=>{
    const three={...fields,f3:{...emptyMetadata,condition:"C",sample:"s3",experimental_unit:"u3",acquisition_date:"day1"}};
    const conditions=["A","B","C"];
    const series=resultSeries("comparison",["f1","f2","f3"],conditions,[["B","A"]]);
    expect(series).toEqual(["A","B"]);
    // A reordered or restored order that names an uncompared group never reaches the request.
    expect(seriesOrder(["C","B","A"],series)).toEqual(["B","A"]);
    expect(seriesOrder([],series)).toEqual([]);
    expect(seriesOrder(["B"],series)).toEqual(["B","A"]);
    const request=resultRequest({...design,contrasts:[["A","B"]]},three,{...plot,group_order:seriesOrder(["C","B","A"],series)}) as {conditions:string[];plot:{group_order:string[]}};
    expect(new Set(request.plot.group_order)).toEqual(new Set(request.conditions));
    expect(resultSeries("association",["f1"],conditions,[["A","B"]])).toEqual(conditions);
    expect(resultSeries("distribution",["f1","f2"],conditions,[["A","B"]])).toEqual(["f1","f2"]);
  });
  it("rejects invalid axis ranges and preserves explicit negative bounds",()=>{
    expect(()=>checkedPlot(178,100,7,"","","10","1")).toThrow();
    expect(checkedPlot(178,100,7,"Field","Intensity","-10","20")).toMatchObject({y_min:-10,y_max:20,x_label:"Field",y_label:"Intensity"});
  });
});

describe("association choices", () => {
  it("offers an association only for region measurements, never for per-nucleus nucleolar summaries", () => {
    expect(associationSupported({regionSet:"nuclei",metric:"mean",channel:"npm1",gfp:null})).toBe(true);
    expect(associationSupported({regionSet:"nuclei",metric:"area_px",channel:null,gfp:null})).toBe(true);
    expect(associationSupported({regionSet:"nuclei",metric:"nucleolar_count",channel:null,gfp:null})).toBe(false);
    expect(associationSupported({regionSet:"nuclei",metric:"log2_nucleoplasm_over_nucleolus",channel:"npm1",gfp:null})).toBe(false);
  });
  it("never offers the vertical measurement as the horizontal axis", () => {
    expect(associationAxes("area_px",null,"npm1")).toEqual(["mean","median","integrated"]);
    expect(associationAxes("mean","npm1","npm1")).toEqual(["area_px","median","integrated"]);
    expect(associationAxes("mean","npm1","hoechst")).toEqual(["area_px","mean","median","integrated"]);
  });
});

describe("regions at the highest brightness that an image can hold", () => {
  const row = (region_id: number, channel_id: string, saturation: number | null, storage: number | null = 0) => ({region_id, channel_id, area_px: 1, area_um2: null, mean: 1, median: 1, integrated: 1, storage_limit_fraction: storage, acquisition_saturation_fraction: saturation}) as never;
  const source = (field: string, rows: never[], excluded: number[] = []) => ({field, result: {rows, exclusions: excluded.map(region_id => ({region_id}))}});
  const fields = {a: {condition: "A"}, b: {condition: "B "}, b2: {condition: "B"}, c: {condition: "C"}};
  it("are counted by group, among the adopted regions, in the channel that is compared", () => {
    const sources = [source("a", [row(1, "npm1", 0)]), source("b", [row(1, "hoechst", 0.02), row(2, "hoechst", 0)]), source("b2", [row(1, "hoechst", 0, 0.1), row(2, "hoechst", 0)]), source("c", [row(1, "hoechst", 0)])];
    expect(regionsAtLimit(sources, fields, "mean", "hoechst")).toEqual([{group: "A", count: 0, of: 0, unknown: 0}, {group: "B", count: 2, of: 4, unknown: 0}, {group: "C", count: 0, of: 1, unknown: 0}]);
    expect(regionsAtLimit(sources, fields, "mean", "npm1")[0]).toEqual({group: "A", count: 0, of: 1, unknown: 0});
  });
  it("are none where a region is excluded, its area is compared, or its field has no group", () => {
    const one = [source("a", [row(1, "hoechst", 0.02)], [1])];
    expect(regionsAtLimit(one, fields, "mean", "hoechst")).toEqual([{group: "A", count: 0, of: 0, unknown: 0}]);
    expect(regionsAtLimit([source("a", [row(1, "hoechst", 0.02)])], fields, "area_px", "hoechst")).toEqual([]);
    expect(regionsAtLimit([source("a", [row(1, "hoechst", 0.02)])], fields, "nucleolar_count", null)).toEqual([]);
    expect(regionsAtLimit([source("x", [row(1, "hoechst", 0.02)])], fields, "mean", "hoechst")).toEqual([]);
  });
  it("are said with their share, and as unknown where the file does not say where the limit lies", () => {
    expect(atLimitLine([{group: "DMSO", count: 3, of: 300, unknown: 0}, {group: "ActD", count: 0, of: 280, unknown: 0}], "核")).toBe("明るさが上限に達した核：DMSO 3 個（1%）、ActD 0 個");
    expect(atLimitLine([{group: "DMSO", count: 1, of: 300, unknown: 0}, {group: "ActD", count: 0, of: 280, unknown: 280}], "細胞")).toBe("明るさが上限に達した細胞：DMSO 1 個（1% 未満）、ActD 不明");
    // Images with and without a known limit in one group: neither number hides the other.
    expect(atLimitLine([{group: "DMSO", count: 3, of: 300, unknown: 150}, {group: "ActD", count: 0, of: 280, unknown: 70}], "核")).toBe("明るさが上限に達した核：DMSO 3 個（1%）と不明 150 個（50%）、ActD 0 個と不明 70 個（25%）");
    expect(atLimitLine([{group: "DMSO", count: 0, of: 300, unknown: 0}], "核")).toBe("");expect(atLimitLine([], "核")).toBe("");
    expect(regionsAtLimit([source("a", [row(1, "hoechst", null, null)])], fields, "mean", "hoechst")[0].unknown).toBe(1);
    // A result says it of the regions that it analysed; one without groups says it once.
    expect(atLimitLine(resultAtLimit([{condition: "WT", regions: 40, saturated: 10, unknown: 0}, {condition: "KO", regions: 30, saturated: 0, unknown: 0}]), "核")).toBe("明るさが上限に達した核：WT 10 個（25%）、KO 0 個");
    expect(atLimitLine(resultAtLimit([{condition: null, regions: 40, saturated: 2, unknown: 0}]), "核")).toBe("明るさが上限に達した核：2 個（5%）");expect(resultAtLimit(undefined)).toEqual([]);
  });
});

describe("run table", () => {
  it("lays saved field medians out by run and group, control first, without combining them", () => {
    const design = {groups:[{id:"t",label:"ActD"},{id:"c",label:"Untreated"}], control_group_id:"c",
      runs:[{id:"r1",label:"Rep1"},{id:"r2",label:"Rep2"},{id:"r3",label:"Rep3"}],
      fields:{a:{group_id:"c",run_id:"r1"},b:{group_id:"c",run_id:"r1"},d:{group_id:"t",run_id:"r1"},e:{group_id:"t",run_id:"r2"}}};
    const table = runTable(design, [{field_id:"a",median:10},{field_id:"b",median:12},{field_id:"d",median:2},{field_id:"e",median:null},{field_id:"x",median:5}]);
    expect(table!.groups.map(group => group.label)).toEqual(["Untreated", "ActD"]);
    expect(table!.runs).toEqual([{id:"r1",label:"Rep1",cells:[[10,12],[2]]},{id:"r2",label:"Rep2",cells:[[],[null]]}]);
    expect(runTable({...design, groups:[design.groups[0]]}, [])).toBeNull();
  });
});


describe("one-group summary distributions", () => {
  it.each([
    ["nucleus_count", "field-summary", "1.0.0"],
    ["nucleus_density_per_mm2", "field-summary", "1.0.0"],
    ["nucleolar_area_px", "compartment-summary", "1.1.0"],
    ["nucleolar_area_um2", "compartment-summary", "1.1.0"],
    ["nucleolar_eccentricity", "compartment-summary", "1.1.0"],
  ])("keeps %s descriptive with unknown independence and one field", (metric, source, version) => {
    expect(descriptiveSupported(metric)).toBe(true);
    const result = resultRequest({...design, operation:"distribution", metric, independence:false, acquisition:false, sampling:false, missingness:false,
      channel:null, regionSet:source === "field-summary" ? "nuclei" : "nucleoplasm"}, {f1:emptyMetadata}, plot);
    expect(result).toMatchObject({mode:"descriptive", group_by:"field", selection:{source, version, metric},
      figure_policy:{version:"2.0.0", layout:"field-pages"}});
    expect(result).not.toHaveProperty("design");
    expect(result).not.toHaveProperty("test");
    expect(result).not.toHaveProperty("conditions");
  });
  it("describes the connected positive count and fraction", () => {
    expect(descriptiveSupported("positive_count")).toBe(true);
    expect(descriptiveSupported("positive_fraction")).toBe(true);
  });
  it("describes positivity from an exploratory threshold without a test and requires acquisition dates", () => {
    const gate=(method:"manual"|"batch_otsu"|"negative_control")=>({version:"1.0.0" as const,gate_protocol:"channel-gate/1.0.0" as const,channel_id:"gfp",method,values:"raw" as const,keep:"positive" as const,
      percentile:99,threshold:method==="manual"?10:null,control_field_ids:method==="negative_control"?["c"]:[],reference_sha256:"a".repeat(64)});
    const positive={...design,metric:"positive_fraction",channel:null};
    for(const method of ["manual","batch_otsu"] as const){
      expect(exploratoryPositivity("positive_fraction",gate(method))).toBe(true);
      expect(resultRequest({...positive,channelGate:gate(method)},fields,plot)).toMatchObject({test:"none",omnibus:null});
    }
    expect(exploratoryPositivity("positive_count",gate("negative_control"))).toBe(false);
    expect(exploratoryPositivity("mean",gate("manual"))).toBe(false);
    expect(resultRequest({...positive,channelGate:gate("negative_control")},{...fields,c:{...emptyMetadata,condition:"control",sample:"s",experimental_unit:"u",acquisition_date:"day1"}},plot)).toMatchObject({test:"welch-t"});
    const undated={f1:{...fields.f1,acquisition_date:""},f2:fields.f2};
    expect(()=>resultRequest({...positive,channelGate:gate("manual")},undated,plot)).toThrow("撮影日");
  });
});

describe("requests that state nothing (genellect/cytellect#337)",()=>{
  const read={...design,runs:"separate" as const,unit:"実験回"};
  const undated=Object.fromEntries(Object.entries(fields).map(([id,value])=>[id,{...value,acquisition_date:null}]));
  it("sends how the runs were prepared and leaves the acquisition to the files' records",()=>{
    const request=resultRequest(read,undated,plot) as unknown as Record<string,unknown>;
    expect(request).toMatchObject({version:"2.1.0",test:"welch-t",design:{kind:"independent",runs:"separate",unit_definition:"実験回"},acquisition_review:{basis:"file-records",version:"acquisition-record/1.0.0"}});
    expect(JSON.stringify(request)).not.toContain("confirmed");
  });
  it("tests only runs prepared separately; any other answer, or none, is described (E-05)",()=>{
    for(const runs of ["shared","unknown","not_stated"] as const){
      expect(resultRequest({...read,runs},undated,plot)).toMatchObject({test:"none",omnibus:null,design:{runs}});
      expect(resultRequest({...read,runs,operation:"association"},undated,plot)).toMatchObject({version:"1.2.0",method:"none",design:{runs}});
    }
    expect(resultRequest({...read,operation:"association"},undated,plot)).toMatchObject({version:"1.2.0",method:"pearson"});
    expect(resultRequest({...read,operation:"association",rank:true},undated,plot)).toMatchObject({method:"spearman"});
    // Two separate runs cannot be correlated: the scatter is drawn alone instead of a refused test.
    expect(resultRequest({...read,operation:"association",inference:false},undated,plot)).toMatchObject({method:"none",design:{runs:"separate"}});
  });
  it("still needs the groups and runs of every compared field",()=>{
    expect(()=>resultRequest(read,{...undated,f1:{...undated.f1,condition:null}},plot)).toThrow("群と実験回");
  });
});

describe("saved mask-correction counts",()=>{
  it("adds the recorded hand edits beside exclusions and leaves unrecorded history empty",()=>{
    const rows=[{field_id:"a",input_rows:349,excluded:0},{field_id:"b",input_rows:242,excluded:0},{field_id:"c",input_rows:5,excluded:1}];
    const edited={field_id:"a",status:"recorded" as const,initial_regions:350,deleted_regions:1,added_regions:0,redrawn_regions:0,split_regions:0,merged_regions:0};
    const unrecorded={...edited,field_id:"c",status:"not_recorded" as const,initial_regions:null,deleted_regions:0};
    const merged=withMaskCorrections(rows,{fields:[edited,unrecorded]});
    expect(merged[0]).toEqual({field_id:"a",input_rows:349,excluded:0,manual_edits:"最初 350 · 削除 1"});
    expect(merged[1]).toEqual(rows[1]);
    expect(merged[2]).toEqual({...rows[2],manual_edits:"記録なし"});
    expect(withMaskCorrections(rows,{fields:[{...edited,deleted_regions:0}]})[0]).toMatchObject({manual_edits:"なし"});
    expect(withMaskCorrections(rows,{fields:[{...edited,deleted_regions:2,merged_regions:3}]})[0]).toMatchObject({manual_edits:"最初 350 · 削除 2 · 結合 3"});
    expect(withMaskCorrections(rows,undefined)).toBe(rows);
  });
});

describe("the size of the next figure",()=>{
  it("does not pass a page's own size on to another kind of figure, and keeps a chosen one",()=>{
    const size=(width:number,height:number)=>chosenSize({width_inches:width/25.4,height_inches:height/25.4});
    expect(size(183,100)).toEqual({width:null,height:null});expect(size(89,60)).toEqual({width:null,height:null});
    expect(size(183,60).width).toBeCloseTo(183);expect(size(120,80).height).toBeCloseTo(80);
  });
});

describe("who decides the figure's composition (#347)",()=>{
  const plot=(composition?:"quantification"|"images-quantification")=>({kind:"superplot",width_inches:3.5,height_inches:2.4,presentation:composition?{composition}:null});
  it("keeps what the researcher chose, then follows the applied answer, then what was saved",()=>{
    expect(draftComposition({composition_by:"researcher",plot:plot("quantification")},"images-quantification")).toBe("quantification");
    expect(draftComposition({composition_by:"proposal",plot:plot("quantification")},"images-quantification")).toBe("images-quantification");
    expect(draftComposition({plot:plot("quantification")},"images-quantification")).toBe("quantification");
    expect(draftComposition({composition_by:"proposal"},"images-quantification")).toBe("images-quantification");
    expect(draftComposition(null,null)).toBeUndefined();
  });
  it("reads the default the API used to write as no choice, and nothing else",()=>{
    expect(defaultPlot({kind:"distribution",width_inches:7,height_inches:3})).toBe(true);
    expect(defaultPlot({kind:"distribution",width_inches:183/25.4,height_inches:100/25.4})).toBe(false);
    expect(defaultPlot({...plot("quantification"),width_inches:7,height_inches:3})).toBe(false);
    expect(defaultPlot(undefined)).toBe(false);
  });
});
