import {describe,expect,it} from "vitest";
import {emptyDesign,withRunPreparation,type ExperimentDesign} from "../../../lib/workspace/experiment-design";
import {declarations,remainingWork,requestedRuns,unmeasuredText} from "./statistics-readiness";

// genellect/cytellect#337: nothing is confirmed before 統計. The regions come from 画像, the acquisition from the files'
// records, and how the runs were prepared is the researcher's choice, which only the p value depends on (E-05).
const pair=(change:Partial<ExperimentDesign>={}):ExperimentDesign=>({...emptyDesign("pair"),...change} as ExperimentDesign);

describe("what a request states",()=>{
  it("tests only runs the researcher says were prepared separately",()=>{
    const independence=(experiment:ExperimentDesign|null,typedRuns:"separate"|"shared"|"unknown"|null=null)=>declarations({demo:false,experiment,unmeasured:0,typedRuns}).independence;
    expect(independence(pair())).toBe(false);
    expect(independence(withRunPreparation(pair(),"separate"))).toBe(true);
    for(const value of ["shared","unknown"] as const)expect(independence(withRunPreparation(pair(),value))).toBe(false);
    // Groups typed in 統計 take the choice made there; a design never does.
    expect([independence(null),independence(null,"separate"),independence(null,"unknown")]).toEqual([false,true,false]);
    expect(independence(pair(),"separate")).toBe(false);
  });
  it("sends the answer as given, and that there is none",()=>{
    expect(requestedRuns({demo:false,experiment:pair()})).toBe("not_stated");
    expect(requestedRuns({demo:false,experiment:null})).toBe("not_stated");
    for(const value of ["separate","shared","unknown"] as const)expect(requestedRuns({demo:false,experiment:withRunPreparation(pair(),value)})).toBe(value);
    // A design declared independent before the choice existed keeps its meaning.
    expect(requestedRuns({demo:false,experiment:pair({independence_confirmed:true})})).toBe("separate");
  });
  it("takes the regions and fields from 画像: every included field measured and adopted",()=>{
    expect(declarations({demo:false,experiment:pair(),unmeasured:3}).regions).toBe(false);
    expect(declarations({demo:false,experiment:pair(),unmeasured:0}).regions).toBe(true);
  });
  it("keeps the demo's recorded statements and never adds independence to public data",()=>{
    expect(requestedRuns({demo:true,experiment:pair()})).toBeUndefined();
    expect(declarations({demo:true,experiment:pair(),unmeasured:0})).toEqual({regions:true,independence:false,acquisition:true,sampling:true,missingness:true});
    // A recorded scene without a design keeps the tour's own statement, as the recording was made.
    expect(declarations({demo:true,experiment:null,unmeasured:0}).independence).toBe(true);
  });
});

describe("remaining work",()=>{
  it("is only an outline still to be used or a field never measured, the outlines first (#326 D4)",()=>{
    expect(remainingWork({demo:false,unmeasured:18,candidates:18})).toEqual({kind:"candidates",label:"画像：検出した輪郭 18 視野"});
    expect(remainingWork({demo:false,unmeasured:5,candidates:3})?.label).toBe("画像：検出した輪郭 3 視野");
    expect(remainingWork({demo:false,unmeasured:2})).toEqual({kind:"unmeasured",label:"画像：未測定 2 視野"});
    expect(remainingWork({demo:false,unmeasured:0})).toBeNull();
    expect(remainingWork({demo:false,unmeasured:2,unread:1})).toEqual({kind:"unread",label:"読み込めない測定値：1 視野"});
  });
  it("never asks the demo's visitor for anything (decision 2)",()=>{
    expect(remainingWork({demo:true,unmeasured:4,candidates:4})).toBeNull();
  });
});

it("counts the images whose outlines are being looked for apart from those that are named",()=>{
  expect([[2,0],[1,1],[0,2]].map(([rest,expected])=>unmeasuredText(rest,expected))).toEqual(["2 視野の測定が未完了です。","1 視野の測定が未完了です。検出中：1 視野","2 視野の測定が未完了です。"]);
});
