import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {describe, expect, it} from "vitest";
import {RunChoice, runsName} from "./RunChoice";

describe("how the runs' cells were prepared (E-05, genellect/cytellect#337)", () => {
  it("names the runs shortly", () => {
    expect(runsName(["Rep1", "Rep2", "Rep3"])).toBe("Rep1〜3");
    expect(runsName(["Rep1", "Rep2"])).toBe("Rep1・2");
    expect(runsName(["Rep1", "Rep3"])).toBe("Rep1・Rep3");
    expect(runsName(["2026-10-01 A", "2026-10-08 B", "2026-10-15 C"])).toBe("実験回 3 回");
  });
  it("preselects nothing, shows the dates and says what the answer gives", () => {
    const html = renderToStaticMarkup(createElement(RunChoice, {name: "Rep1〜3", value: null, dates: "3 回とも 2021-12-01", outcome: "「別々に用意した」で p 値を計算", disabled: false, onChange: () => undefined}));
    expect(html).not.toContain('aria-pressed="true"');
    for (const text of ["Rep1〜3 の細胞", "別々に用意した", "同じ細胞を分けた", "分からない", "撮影日：3 回とも 2021-12-01"]) expect(html).toContain(text);
    expect(html).not.toMatch(/checkbox|確認/);
  });
});
