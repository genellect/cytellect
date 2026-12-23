import {describe, expect, it} from "vitest";
import {COMPOSER_LINE_PX, composerHeight, fitComposer, sendsText} from "./composer";

describe("the AI input grows with the text (#317 B5)", () => {
  it("is one line high for a short text and grows to six lines, then scrolls", () => {
    expect(composerHeight(30)).toBe(COMPOSER_LINE_PX);
    expect(composerHeight(3 * 26 + 4)).toBe(78);
    expect(composerHeight(20 * 26 + 4)).toBe(6 * 26);
    expect(composerHeight(0)).toBe(COMPOSER_LINE_PX);
  });
  it("measures from one line, so removing text shrinks it again", () => {
    const heights: string[] = [];
    const element = {style: {set height(value: string) {heights.push(value);}, get height() {return heights.at(-1) ?? "";}}, scrollHeight: 2 * 26 + 4};
    fitComposer(element);
    expect(heights).toEqual(["26px", "52px"]);
  });
});

describe("Enter in the AI input (#347)", () => {
  const press = (change = {}) => sendsText({key: "Enter", shiftKey: false, keyCode: 13, nativeEvent: {isComposing: false}, ...change});
  it("sends the text, while Shift+Enter starts a line and other keys type", () => {
    expect(press()).toBe(true);
    expect(press({shiftKey: true})).toBe(false);
    expect(press({key: "a", keyCode: 65})).toBe(false);
  });
  it("leaves the Enter that confirms a conversion to the conversion", () => {
    expect(press({nativeEvent: {isComposing: true}})).toBe(false);
    expect(press({keyCode: 229})).toBe(false);
  });
});
