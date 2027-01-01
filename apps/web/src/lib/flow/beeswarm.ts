/** Where the points of a group stand beside each other. The rule is that of the saved figure (figure_layout.py), so that the screen shows
 * the cloud that is saved; beeswarm.test.ts and tests/test_figure_layout.py hold both to the same places. */

const number = new Float64Array(1), words = new Uint32Array(number.buffer);
/** The next larger number that the computer knows. */
function after(value: number): number {
  if (value === 0) return Number.MIN_VALUE;
  number[0] = value;
  if (value > 0) {if (++words[0] === 0x100000000 || words[0] === 0) words[1]++;}
  else if (words[0]-- === 0) words[1]--;
  return number[0];
}

/** The smallest first; of two alike the one with the smaller step. */
class Heap {
  private at: number[] = [];
  private step: number[] = [];
  get size() {return this.step.length;}
  get first() {return this.at[0];}
  private before(a: number, b: number) {return this.at[a] < this.at[b] || this.at[a] === this.at[b] && this.step[a] < this.step[b];}
  private swap(a: number, b: number) {[this.at[a], this.at[b]] = [this.at[b], this.at[a]];[this.step[a], this.step[b]] = [this.step[b], this.step[a]];}
  push(at: number, step: number) {
    let own = this.at.push(at) - 1;this.step.push(step);
    while (own && this.before(own, own - 1 >> 1)) {this.swap(own, own - 1 >> 1);own = own - 1 >> 1;}
  }
  pop(): number {
    const step = this.step[0], last = this.step.length - 1;
    this.swap(0, last);this.at.pop();this.step.pop();
    for (let own = 0; ;) {
      let least = own;
      for (const below of [2 * own + 1, 2 * own + 2]) if (below < last && this.before(below, least)) least = below;
      if (least === own) return step;
      this.swap(own, least);own = least;
    }
  }
}

/** ``dx`` and ``dy`` are one point across and upwards, in the units of the places and of the values. Each point, the lowest first, takes
 * the free place nearest to the middle; a row with more points than ``half`` has room for is narrowed, and only that row. */
export function beeswarm(values: ArrayLike<number>, {dx, dy, half}: {dx: number; dy: number; half: number}): number[] {
  const offsets = new Array<number>(values.length).fill(0);
  if (values.length < 2 || !(dx > 0) || !(dy > 0)) return offsets;
  const order = Array.from(offsets, (_, index) => index).sort((a, b) => values[a] - values[b] || a - b), ordered = order.map(index => values[index]);
  const chosen = nearestFree(ordered, dx, dy);
  if (chosen.reduce((most, x) => Math.max(most, Math.abs(x)), 0) > half) narrow(ordered, chosen, dy, half);
  order.forEach((index, at) => {offsets[index] = chosen[at];});
  return offsets;
}

function nearestFree(ordered: readonly number[], dx: number, dy: number): number[] {
  const across = dx ** 2, upwards = dy ** 2, reach = [dy, dy * .75 ** .5, 0];
  // The value placed last at each step of half a point, and where that step is; the steps that may be free, and the others by the value
  // from which they may be.
  const last = new Map<number, number>(), places = new Map<number, number>(), free = new Heap(), waiting = new Heap(), chosen: number[] = [];
  let untried = 0, previous = -Infinity;
  for (const y of ordered) {
    const bottom = y - dy, size = Math.abs(y) + dy, early = dy * 1e-9 + 8 * (after(size) - size), later = after(y);
    while (waiting.size && waiting.first <= y) {const rank = waiting.pop();free.push(rank, rank);}
    let rank: number, step: number, x: number;
    for (; ;) {
      if (!free.size) {free.push(untried, untried);untried++;}
      rank = free.pop();step = rank % 2 ? (rank + 1) / 2 : -rank / 2;x = Math.abs(step) * dx * .5 * (step > 0 ? 1 : -1);
      let until: number | null = null;
      for (let beside = -2; beside <= 2; beside++) {
        const below = last.get(step + beside);
        if (below === undefined || below < bottom) continue;
        const aside = x - places.get(step + beside)!, rise = y - below;
        if (aside * aside / across + rise * rise / upwards < 1) until = Math.max(until ?? later, below + reach[Math.abs(beside)] - early);
      }
      if (until === null) break;
      waiting.push(until, rank);
    }
    const offset = previous >= bottom ? x : 0;
    last.set(step, y);places.set(step, offset);previous = y;
    waiting.push(Math.max(later, y + dy - early), rank);
    chosen.push(offset);
  }
  return chosen;
}

/** Each point comes nearer to the middle by what the widest one within one point of its height needs. */
function narrow(ordered: readonly number[], places: number[], dy: number, half: number) {
  const width = places.map(Math.abs), queue: number[] = [];
  let head = 0, end = 0;
  ordered.forEach((value, index) => {
    for (; end < ordered.length && ordered[end] <= value + dy; end++) {
      while (queue.length > head && width[queue[queue.length - 1]] <= width[end]) queue.pop();
      queue.push(end);
    }
    while (ordered[queue[head]] < value - dy) head++;
    places[index] *= Math.min(1, half / Math.max(width[queue[head]], Number.MIN_VALUE));
  });
}
