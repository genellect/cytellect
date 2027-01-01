/** Which picture is next in the direction of an arrow key: the nearest one there, those of the same row or column first. */
export function nextPicture<T extends {left: number; top: number}>(all: readonly T[], at: T, key: string): T | null {
  const [along, across, way] = key === "ArrowRight" ? ["left", "top", 1] as const : key === "ArrowLeft" ? ["left", "top", -1] as const : key === "ArrowDown" ? ["top", "left", 1] as const : ["top", "left", -1] as const;
  const far = (own: T) => (own[along] - at[along]) * way + Math.abs(own[across] - at[across]) * 8;
  return all.filter(own => (own[along] - at[along]) * way > 1).reduce<T | null>((best, own) => !best || far(own) < far(best) ? own : best, null);
}
