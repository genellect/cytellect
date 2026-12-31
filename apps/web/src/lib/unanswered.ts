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
