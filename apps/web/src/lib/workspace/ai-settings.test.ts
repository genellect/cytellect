import {afterEach, describe, expect, it, vi} from "vitest";
import {firstRunGoal, includePreviews, markProposalScopeSeen, proposalScopeSeen, setIncludePreviews} from "./ai-settings";

afterEach(() => {setIncludePreviews(true); vi.unstubAllGlobals();});

describe("the purpose a discussion starts from (#347)", () => {
  const message = (created: number, text: string, effect: string) => ({created, text, effect});
  it("is the first request that was run, whatever was asked before or after it", () => {
    expect(firstRunGoal([message(4, "核小体の数も測って", "run"), message(1, "何ができる？", "none"), message(2, " 核小体は縮む？ ", "run"), message(3, "論文の図にして", "settings")])).toBe("核小体は縮む？");
  });
  it("is the request that a choice answered, not the choice", () => {
    expect(firstRunGoal([message(1, "使い方は？", "none"), {...message(2, "核小体は縮む？", "none"), restorable: true}, {...message(3, "NPM1", "none"), restorable: true}, message(4, "Otsu", "run")])).toBe("核小体は縮む？");
  });
  it("is empty while nothing was run", () => {expect(firstRunGoal([message(1, "論文の図にして", "settings")])).toBe("");});
});

describe("AI settings on this PC", () => {
  it("keeps an opt-out of previews when storage cannot be written (review of #231)", () => {
    vi.stubGlobal("localStorage", {getItem: () => null, setItem: () => {throw new Error("QuotaExceededError");}});
    expect(includePreviews()).toBe(true);
    setIncludePreviews(false);
    expect(includePreviews()).toBe(false);
    markProposalScopeSeen();
    expect(proposalScopeSeen()).toBe(true);
  });

  it("reads a choice stored by another tab once this page's own choice was stored (review of #236)", () => {
    const stored = new Map<string, string>();
    vi.stubGlobal("localStorage", {getItem: (key: string) => stored.get(key) ?? null, setItem: (key: string, value: string) => void stored.set(key, value)});
    setIncludePreviews(true);
    expect(includePreviews()).toBe(true);
    stored.set("cytellect.ai.include-previews", "0");
    expect(includePreviews()).toBe(false);
  });

  it("keeps the choice made on this page over an older stored value", () => {
    const stored = new Map<string, string>([["cytellect.ai.include-previews", "1"]]);
    vi.stubGlobal("localStorage", {getItem: (key: string) => stored.get(key) ?? null, setItem: () => {throw new Error("blocked");}});
    setIncludePreviews(false);
    expect(includePreviews()).toBe(false);
  });
});
