import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {expect, it, vi} from "vitest";
import type {ReviewField} from "@/lib/workspace/review-preview";
import {NuclearPicker} from "./NuclearPicker";

const field = (id: string) => ({id, label: `${id}.tif`, channels: [{id: "c1", label: "c1"}, {id: "c2", label: "c2"}], previews: {}, layers: {}, results: {}}) as unknown as ReviewField;

it("leaves out an image whose nuclei nobody can name, where there are others", () => {
  const picker = (total: number) => renderToStaticMarkup(createElement(NuclearPicker, {field: field("a"), others: [], total, disabled: false, onChoose: vi.fn(), onNone: vi.fn(), onLeaveOut: vi.fn()}));
  expect(picker(2)).toContain("この視野を除外");
  expect(picker(1)).not.toContain("この視野を除外");  // nothing would be left to analyse
});
