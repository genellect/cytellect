/** The AI input grows with the text from one to six lines (#317 B5); a longer text scrolls inside it. */
export const COMPOSER_LINE_PX = 26, COMPOSER_MAX_LINES = 6;
/** Vertical padding of the input (connected-workspace.module.css `.composer textarea`), part of its scroll height. */
const PADDING_PX = 4;

/** Whether a key press sends the text (#347): Enter alone. Shift+Enter starts a new line, and the Enter that confirms a
 * Japanese conversion belongs to the conversion (some browsers report it only as key code 229). */
export function sendsText(event: {key: string; shiftKey: boolean; keyCode?: number; nativeEvent?: {isComposing?: boolean}}): boolean {
  return event.key === "Enter" && !event.shiftKey && !event.nativeEvent?.isComposing && event.keyCode !== 229;
}

/** What Enter does while the text cannot be sent yet (#347): the opening of the workspace and the adding of images end by
 * themselves, and the request is about those images (#317), so the text waits for them and is sent once; anything else only
 * says what it waits for, and sends nothing later. */
export function blockedSend(state: {adding?: boolean; opening: boolean; editing: boolean; answering: boolean}): {wait: boolean; note: string} {
  if (state.adding) return {wait: true, note: "画像の追加が終わりしだい送ります"};
  if (state.opening) return {wait: true, note: "読み込みが終わりしだい送ります"};
  return {wait: false, note: state.editing ? "輪郭の編集を終えると送れます" : state.answering ? "AI の回答が届くと送れます" : "現在の処理が終わると送れます"};
}

/** The steps of the opening: reading what is saved, and saving the groups and stains it proposes. A run it resumes is none:
 * that can take many minutes. */
export function opensWorkspace(operation: string): boolean {
  return /読み込み中$/.test(operation) || operation === "群と染色を保存中" || operation === "ワークスペースを準備中";
}

/** Said when the text waited for images and not all of them were added: a request over fewer images than were chosen is the
 * researcher's to send. */
export const INCOMPLETE_NOTE = "追加していない画像があります。このまま送るなら、もう一度 Enter";

/** The images in the list of chosen files that are still to be added (a mask candidate or a file of another kind is none). */
export function leftToAdd(items: readonly {state: string}[]): number {
  return items.filter(item => ["読み込み中", "追加待ち", "読み取れない", "再選択"].includes(item.state)).length;
}

/** What becomes of a text that waits (#347). It never outlives the opening or the adding: once that ends it is sent, or it
 * only says why not. `incomplete`: the adding it waited for left images out. */
export function heldSend(state: {same: boolean; failed: boolean; available: boolean; opening: boolean; free: boolean; adding?: boolean; incomplete?: boolean}): "keep" | "drop" | "send" | "explain" | "incomplete" {
  if (!state.same || !state.available) return "drop";
  // A stopped or interrupted adding reports its error on the way: what it left out is said once it has ended.
  if (state.adding) return "keep";
  if (state.incomplete) return "incomplete";
  if (state.failed) return "drop";
  return state.opening ? "keep" : state.free ? "send" : "explain";
}

/** The content height for a text whose scroll height (content and padding) is `scrollHeight`. */
export function composerHeight(scrollHeight: number): number {
  return Math.min(Math.max(COMPOSER_LINE_PX, scrollHeight - PADDING_PX), COMPOSER_LINE_PX * COMPOSER_MAX_LINES);
}

/** Sets the input's height to its text: measured at its smallest, so the height also shrinks when text is removed. */
export function fitComposer(element: {style: {height: string}; scrollHeight: number}): void {
  element.style.height = `${COMPOSER_LINE_PX}px`;
  element.style.height = `${composerHeight(element.scrollHeight)}px`;
}
