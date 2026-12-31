/** The service gave no answer, or none now. Asked again, it can have one. */
export const unanswered = (error: unknown) => error instanceof TypeError || typeof error === "object" && error !== null && "status" in error
  && (error.status === 0 || error.status === 429 || Number(error.status) >= 500);
/** What the head of a page asks for before its scripts run can have failed a while ago: a failure that is there at once is asked for once more. */
const AT_ONCE_MS = 500;
export async function askedByHead<T>(ask: () => Promise<T>): Promise<T> {
  const begun = Date.now();
  try {return await ask();}
  catch (error) {if (!unanswered(error) || Date.now() - begun > AT_ONCE_MS) throw error; return ask();}
}
/** So long after a failure it is asked again. */
const AGAIN_MS = 1000;
/** Asks once more by itself for what got no answer. After that the screen says so, and never takes it for the answer that there is nothing. */
export async function askedTwice<T>(ask: () => Promise<T>): Promise<T> {
  try {return await ask();}
  catch (error) {if (!unanswered(error)) throw error; await new Promise(done => setTimeout(done, AGAIN_MS)); return ask();}
}
/** Only this answer says that there is none. Every other failure, a session that is over among them, leaves open what there is. */
export const thereIsNone = (error: unknown) => typeof error === "object" && error !== null && "status" in error && error.status === 404;
