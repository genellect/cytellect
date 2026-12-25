import {describe,expect,it} from "vitest";
import {effectiveChannelAssignments} from "./channel-assignments";

describe("configuration-scoped assignment lookup",()=>{
  it("uses an explicit field group and never applies a legacy mapping to new fields",()=>{
    const saved={version:3,assignments:[{channel_id:"c1",stain:"DAPI",role:"nuclear" as const}],global_field_ids:["old"],groups:[{id:"g",field_ids:["other"],channel_ids:["c1"],assignments:[{channel_id:"c1",stain:"GFP",role:"measure" as const}]}]};
    expect(effectiveChannelAssignments(saved,"old")[0].stain).toBe("DAPI");
    expect(effectiveChannelAssignments(saved,"other")[0].stain).toBe("GFP");
    expect(effectiveChannelAssignments(saved,"new")).toEqual([]);
  });
});
