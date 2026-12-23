import {describe, expect, it} from "vitest";
import {modelName} from "./ai-model";

describe("the model's name on the screen", () => {
  it("is made from the name's form, for models this version has never seen too", () => {
    expect(["claude-sonnet-5-6", "claude-sonnet-5-5", "claude-opus-6", "claude-new-tier-7-1", "gpt-6.1-sol", "gpt-7"].map(modelName))
      .toEqual(["Claude Sonnet 5.6", "Claude Sonnet 5.5", "Claude Opus 6", "Claude New Tier 7.1", "GPT-6.1 Sol", "GPT-7"]);
  });
  it("is the reported name when the form is another", () => {
    for (const name of ["stand-in-model", "claude-haiku-4-5-20251001", ""]) expect(modelName(name)).toBe(name);
  });
});
