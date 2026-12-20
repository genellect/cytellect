/** The AI input grows with the text from one to six lines (#317 B5); a longer text scrolls inside it. */
export const COMPOSER_LINE_PX = 26, COMPOSER_MAX_LINES = 6;
/** Vertical padding of the input (connected-workspace.module.css `.composer textarea`), part of its scroll height. */
const PADDING_PX = 4;

/** The content height for a text whose scroll height (content and padding) is `scrollHeight`. */
export function composerHeight(scrollHeight: number): number {
  return Math.min(Math.max(COMPOSER_LINE_PX, scrollHeight - PADDING_PX), COMPOSER_LINE_PX * COMPOSER_MAX_LINES);
}

/** Sets the input's height to its text: measured at its smallest, so the height also shrinks when text is removed. */
export function fitComposer(element: {style: {height: string}; scrollHeight: number}): void {
  element.style.height = `${COMPOSER_LINE_PX}px`;
  element.style.height = `${composerHeight(element.scrollHeight)}px`;
}
