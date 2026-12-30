import {describe, expect, it} from "vitest";
import {COMPOSER_LINE_PX, composerHeight, fitComposer, blockedSend, heldSend, opensWorkspace, sendsText} from "./composer";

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

describe("Enter while the text cannot be sent (#347)", () => {
  it("waits only for the opening of the workspace, and otherwise says why", () => {
    expect(blockedSend({opening: true, editing: false, answering: false})).toEqual({wait: true, note: "読み込みが終わりしだい送ります"});
    for (const state of [{editing: true, answering: false}, {editing: false, answering: true}, {editing: false, answering: false}]) expect(blockedSend({opening: false, ...state}).wait).toBe(false);
    expect(blockedSend({opening: false, editing: false, answering: true}).note).toContain("回答");
  });
  it("waits for the images being added, which the request is about, and is sent once they are all in (#317)", () => {
    expect(blockedSend({adding: true, opening: false, editing: false, answering: false})).toEqual({wait: true, note: "画像の追加が終わりしだい送ります"});
    const state = {same: true, failed: false, available: true, opening: false, free: false, adding: true};
    expect(heldSend(state)).toBe("keep");
    expect(heldSend({...state, same: false})).toBe("drop");
    // A connection that ended for a moment does not end the adding.
    expect(heldSend({...state, failed: true})).toBe("keep");
    // The groups the folder names propose are saved after the adding: the text waits for that too.
    expect(heldSend({...state, adding: false, opening: true})).toBe("keep");
    expect(heldSend({...state, adding: false, free: true})).toBe("send");
    // The Web service holds the images back, for days if need be: the request does not go without them by itself.
    expect(heldSend({...state, adding: false, free: true, heldBack: true})).toBe("drop");
  });
  it("counts reading and the automatic saves as the opening, not a run that is resumed", () => {
    for (const operation of ["画像と保存結果を読み込み中", "残りの視野を読み込み中", "群と染色を保存中", "ワークスペースを準備中"]) expect(opensWorkspace(operation)).toBe(true);
    for (const operation of ["", "保存した処理を再開中 · 核 3/18", "AIに送信中", "核を検出中"]) expect(opensWorkspace(operation)).toBe(false);
  });
  it("sends a waiting text once the opening ends, and lets go of it when it cannot", () => {
    const state = {same: true, failed: false, available: true, opening: false, free: true};
    expect(heldSend(state)).toBe("send");
    expect(heldSend({...state, opening: true, free: false})).toBe("keep");
    expect(heldSend({...state, free: false})).toBe("explain");
    for (const change of [{same: false}, {failed: true}, {available: false}]) expect(heldSend({...state, opening: true, ...change})).toBe("drop");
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
