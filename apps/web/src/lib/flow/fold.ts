/** How many of the names fit into the line: all of them where there is room, else as many as leave room for 「ほか N 件」. One is always
 * written, however long it is. `names`: how wide each is; `more`: 「ほか N 件」; `room`: what the line has beside its first word. */
export function fittingIn(names: readonly number[], more: number, room: number): number {
  const sum = (count: number) => names.slice(0, count).reduce((all, own) => all + own, 0);
  if (sum(names.length) <= room) return names.length;
  let count = names.length - 1;
  while (count > 1 && sum(count) + more > room) count--;
  return Math.max(1, count);
}
