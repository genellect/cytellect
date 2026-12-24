import {ApiError, errorCodeMessage} from "../api";

/** A field of a revision that has no result, with the reason the worker recorded. */
export class FieldFailure extends Error {
  constructor(public reason: string) {super(`この視野の解析に失敗しました（${errorCodeMessage(reason).replace(/。$/, "")}）。`);}
}

/** The same refusal as in a measurement, where the edit is what changes: said from the edit's side. */
const EDIT_REASONS: Record<string, string> = {
  region_background_overlaps_measured_regions: "指定した背景の範囲と重なります。重ならないように描いてください。背景を変えるときは、描き直して測定し、その結果を採用してから編集してください。",
  field_failed: "この視野には保存済みの輪郭がありません。先に測定してください。",
};
const CODE = /^[a-z][a-z0-9]*(_[a-z0-9]+)+$/;

/** Why an edit of the outlines was not saved. The field's analysis did not fail: its saved regions stay as they were. A
 * reason only the record can tell keeps its code, to be passed on. */
export function editRefusal(code: string): string {
  const known = EDIT_REASONS[code] ?? errorCodeMessage(code);
  return known !== code ? `編集を保存できませんでした。${known}` : `編集を保存できませんでした。もう一度保存してください。続くときは、この記号をお知らせください：${code}`;
}

/** Sends an edit of the outlines and says the server's refusal as one. Answers with their own words (no connection, a
 * changed selection, a limit of the public demo) and faults that tell nothing about the edit pass unchanged. */
export async function sendEdit<T>(send: () => Promise<T>): Promise<T> {
  try {return await send();}
  catch (error) {
    if (error instanceof ApiError && error.status >= 400 && error.status < 500 && !error.code.startsWith("showcase_")
      && (EDIT_REASONS[error.code] || errorCodeMessage(error.code) === error.code)) throw new Error(editRefusal(error.code));
    throw error;
  }
}

/** Reads what became of an accepted edit. Only the worker's own answer says that it was not saved: a read that fails
 * leaves the outcome open and passes unchanged. */
export async function editOutcome<T>(read: () => Promise<T>): Promise<T> {
  try {return await read();}
  catch (error) {
    if (error instanceof FieldFailure) throw new Error(editRefusal(error.reason));
    if (error instanceof Error && !(error instanceof ApiError) && CODE.test(error.message)) throw new Error(editRefusal(error.message));
    throw error;
  }
}
