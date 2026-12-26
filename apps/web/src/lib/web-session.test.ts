// @vitest-environment jsdom
import {afterEach, beforeEach, expect, it, vi} from "vitest";

/** One tab: its own copy of the module, on the storage and the channel that the tabs of a browser share. */
const tab = async () => {vi.resetModules(); return import("./web-session");};
const A = "person-a.lab-1", B = "person-b.lab-2";
const kept = (storage: Storage) => Object.keys(storage).filter(key => key !== "cytellect.account").sort();
beforeEach(() => {window.sessionStorage.clear(); window.localStorage.clear();});
afterEach(() => vi.restoreAllMocks());

it("forgets the work of the person before when another one comes, and keeps it for the same one", async () => {
  const {openFor, personal} = await tab();
  openFor(A);
  sessionStorage.setItem("cytellect.intake.v1.new", '["patient-7.tif"]');
  localStorage.setItem(personal("cytellect.ai.purpose.w1"), "p53 の役割");
  localStorage.setItem(personal("cytellect.ai.include-previews"), "0");
  localStorage.setItem("other-site-setting", "1");
  openFor(A);
  expect(kept(sessionStorage)).toEqual(["cytellect.intake.v1.new"]);
  openFor(B);
  expect(kept(sessionStorage)).toEqual([]);
  // The yes or no about the AI is A's own, and is still there when A comes back. B starts from the default.
  expect(kept(localStorage)).toEqual([`cytellect.ai.include-previews@${A}`, "other-site-setting"]);
  expect(localStorage.getItem(personal("cytellect.ai.include-previews"))).toBeNull();
});

it("clears what was kept before anyone was known, and at a sign-out", async () => {
  sessionStorage.setItem("cytellect.intake.v1.new", "x");
  const {openFor, closeForAll, openedFor} = await tab();
  openFor(A);
  expect(kept(sessionStorage)).toEqual([]);
  sessionStorage.setItem("cytellect.intake.v1.w1", "x");
  closeForAll();
  expect([Object.keys(sessionStorage), openedFor()]).toEqual([[], ""]);
});

it("tells the other tabs who has come and that nobody is there any more", async () => {
  const first = await tab(), heard: (string | null)[] = [];
  first.openFor(A);
  first.onSessionChange(({who}) => heard.push(who));
  const second = await tab();
  second.openFor(B); second.closeForAll();
  await vi.waitFor(() => expect(heard).toEqual([B, null]));
});

it("notes the two refusals that are about who is signed in, once, and only on a page that is somebody's", async () => {
  const {noteRefusal, openFor, sessionTrouble} = await tab(), changes = vi.fn();
  sessionTrouble.subscribe(changes);
  noteRefusal(401, "session_required");
  expect(sessionTrouble.get()).toBeNull();
  openFor(A);
  for (const [status, code] of [[401, "other"], [403, "session_required"], [409, "selection_changed"], [500, ""]] as const) noteRefusal(status, code);
  expect(sessionTrouble.get()).toBeNull();
  noteRefusal(401, "session_required"); noteRefusal(401, "session_required");
  expect([sessionTrouble.get(), changes.mock.calls.length]).toEqual(["ended", 1]);
  noteRefusal(409, "account_changed");
  expect(sessionTrouble.get()).toBe("other");
});

it("takes the end of a session back once the same person is signed in again, in another tab or as an answer shows", async () => {
  const first = await tab();
  first.openFor(A);
  const end = () => {first.noteRefusal(401, "session_required"); expect(first.sessionTrouble.get()).toBe("ended");}, changes = vi.fn();
  end();
  first.sessionTrouble.subscribe(changes);
  const second = await tab();
  second.openFor(B);
  await new Promise(done => setTimeout(done, 50));
  expect(first.sessionTrouble.get()).toBe("ended");
  second.openFor(A);
  await vi.waitFor(() => expect(first.sessionTrouble.get()).toBeNull());
  end(); first.noteAnswer();
  expect([first.sessionTrouble.get(), changes.mock.calls.length]).toEqual([null, 3]);
  // Somebody else's session stays somebody else's.
  first.noteRefusal(409, "account_changed"); first.noteAnswer();
  expect(first.sessionTrouble.get()).toBe("other");
});

it("works where the browser keeps nothing", async () => {
  const {openFor, closeForAll, openedFor} = await tab();
  for (const name of ["getItem", "setItem", "removeItem"] as const) vi.spyOn(Storage.prototype, name).mockImplementation(() => {throw new DOMException("blocked", "SecurityError");});
  openFor(A);
  expect(openedFor()).toBe(A);
  closeForAll();
});
