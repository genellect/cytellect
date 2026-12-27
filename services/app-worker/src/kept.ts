/**
 * Answers this Worker keeps in memory for a while: identity statements, the ID token and the answer of /v1/ready. Every isolate
 * has its own. However many requests need an answer at the same time, it is asked for once.
 */

/** Of a request's context: work handed to waitUntil goes on for up to 30 seconds after the browser has left. */
export interface Context { waitUntil(promise: Promise<unknown>): void }
/** `until`: milliseconds since 1970. An answer whose time has passed goes to those who wait for it, and is not kept. */
export interface Answer<T> { value: T; until: number }
interface Asked<T> { answer: Promise<Answer<T>>; until: number }

/** After this long an answer that has not come is given up: nobody waits for it any more, and the next request asks again. */
const WAIT_MS = 30_000;

export class Kept<T> {
  readonly #answers = new Map<string, Answer<T>>();
  readonly #asked = new Map<string, Asked<T>>();

  /** Beyond `size` answers the oldest goes. */
  constructor(private readonly size = 1) {}

  async get(key: string, ask: () => Promise<Answer<T>>, ctx: Context): Promise<T> {
    const now = Date.now(), kept = this.#answers.get(key), known = this.#asked.get(key);
    if (kept && kept.until > now) return kept.value;
    const { answer, until } = known && known.until > now ? known : this.#ask(key, ask, ctx);
    let timer: ReturnType<typeof setTimeout> | undefined;
    const late = new Promise<never>((_, fail) => { timer = setTimeout(() => fail(new Error("no_answer")), until - now); });
    try {
      return (await Promise.race([answer, late])).value;
    } finally {
      clearTimeout(timer);
    }
  }

  /** Drops the answer, and does not keep the one being asked for; with `value`, drops only an answer that still is this one. */
  forget(key: string, value?: T) {
    if (value === undefined) this.#asked.delete(key);
    if (value === undefined || this.#answers.get(key)?.value === value) this.#answers.delete(key);
  }

  /** Drops the answers that `these` picks out, for someone who does not know their keys. */
  forgetThese(these: (value: T) => boolean) {
    for (const [key, { value }] of this.#answers) if (these(value)) this.#answers.delete(key);
  }

  #ask(key: string, ask: () => Promise<Answer<T>>, ctx: Context): Asked<T> {
    const asked: Asked<T> = {
      until: Date.now() + WAIT_MS,
      answer: ask().then(
        (answer) => { if (this.#end(key, asked)) this.#keep(key, answer); return answer; },
        (error: unknown) => { this.#end(key, asked); throw error; },
      ),
    };
    this.#asked.set(key, asked);
    // When its browser leaves, a request ends with all it has started, and those who wait here would never hear of it.
    ctx.waitUntil(asked.answer.catch(() => undefined));
    return asked;
  }

  /** False when it was forgotten or replaced in the meantime. */
  #end(key: string, asked: Asked<T>): boolean {
    return this.#asked.get(key) === asked && this.#asked.delete(key);
  }

  #keep(key: string, answer: Answer<T>) {
    this.#answers.delete(key);
    if (!(answer.until > Date.now())) return;
    this.#answers.set(key, answer);
    if (this.#answers.size > this.size) this.#answers.delete(this.#answers.keys().next().value!);
  }
}
