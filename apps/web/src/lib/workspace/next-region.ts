export interface Middle {id: number; x: number; y: number}

const ways = {ArrowRight: [1, 0], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowUp: [0, -1]} as const;
export const isWay = (key: string): key is keyof typeof ways => key in ways;
const nearest = (all: readonly Middle[], {x, y}: {x: number; y: number}) => all.reduce<Middle | null>((best, own) => !best || Math.hypot(own.x - x, own.y - y) < Math.hypot(best.x - x, best.y - y) ? own : best, null);

/** Which region is next in the direction of an arrow key: the nearest one that lies more in this direction than in any other. Every other
 * region lies in one of the four directions, so that all can be reached. */
export function nextRegion(all: readonly Middle[], from: number, key: keyof typeof ways): number | null {
  const at = all.find(({id}) => id === from), [right, down] = ways[key];
  if (!at) return null;
  return nearest(all.filter(({id, x, y}) => {
    const along = (x - at.x) * right + (y - at.y) * down, across = (y - at.y) * right - (x - at.x) * down;
    // One border of each direction belongs to it, the other one to its neighbour; what lies on the very same spot follows by its number.
    return along > 0 ? across > -along && across <= along : !along && !across && (right + down > 0 ? id > from : id < from);
  }), at)?.id ?? null;
}
/** The region next to one that goes. */
export const neighbourOf = (all: readonly Middle[], from: number): number | null => {const at = all.find(({id}) => id === from);return at ? nearest(all.filter(({id}) => id !== from), at)?.id ?? null : null;};
/** Where the way through the regions begins: at the upper left. */
export const firstRegion = (all: readonly Middle[]): number | null => nearest(all, {x: 0, y: 0})?.id ?? null;
