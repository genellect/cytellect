import type {Line} from "./by-table";

/** As many differences as are read at one glance; the others stand behind one press, but a single one, which takes no more room than it. */
const SHOWN = 3;
/** What stands on the screen, and what is behind the press, each called by its heading: so none of it is without a word. */
export function foldOf(lines: readonly Line[]): {shown: readonly Line[]; behind: ReadonlyArray<{name: string; count: number}>} {
  const shown = lines.slice(0, lines.length > SHOWN + 1 ? SHOWN : lines.length), behind = new Map<string, number>();
  // Several places among the words of one column have one heading.
  for (const {name} of lines.slice(shown.length)) behind.set(name, (behind.get(name) ?? 0) + 1);
  return {shown, behind: [...behind].map(([name, count]) => ({name, count}))};
}
/** How many of the names fit into the line: all of them where there is room, else as many as leave room for 「ほか N 件」. One is always
 * written, however long it is. `names`: how wide each is; `more`: 「ほか N 件」; `room`: what the line has beside its first word. */
export function fittingIn(names: readonly number[], more: number, room: number): number {
  const sum = (count: number) => names.slice(0, count).reduce((all, own) => all + own, 0);
  if (sum(names.length) <= room) return names.length;
  let count = names.length - 1;
  while (count > 1 && sum(count) + more > room) count--;
  return Math.max(1, count);
}
