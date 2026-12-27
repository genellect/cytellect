// @vitest-environment jsdom
/** A tab that comes back into view: whose work stays on the screen, and whose goes. */
import {act, createElement} from "react";
import {createRoot, type Root} from "react-dom/client";
import {afterEach, beforeEach, expect, it, vi} from "vitest";
import {useSignedIn, type WebAccount} from "./web-account";
import {sessionTrouble} from "./web-session";

(globalThis as {IS_REACT_ACT_ENVIRONMENT?: boolean}).IS_REACT_ACT_ENVIRONMENT = true;
const PERSON: WebAccount = {state: "allowed", user: "p", email: "p@example.org", role: "member", lab: {id: "l", name: "L"}, environment: "staging"};
let answer: () => Response, root: Root;
const screen = () => document.body.textContent;
function Screen() {return useSignedIn().account?.email ?? "empty";}
const comeBack = () => act(async () => {document.dispatchEvent(new Event("visibilitychange")); await new Promise(done => setTimeout(done, 20));});

beforeEach(async () => {
  answer = () => Response.json(PERSON);
  vi.stubGlobal("fetch", async () => answer());
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => {root.render(createElement(Screen)); await new Promise(done => setTimeout(done, 20));});
  expect(screen()).toBe(PERSON.email);
});
afterEach(() => {act(() => root.unmount()); document.body.replaceChildren(); vi.unstubAllGlobals();});

it("keeps the work when the session has ended meanwhile, says so, and takes that back once the person is in again", async () => {
  answer = () => Response.json({detail: "session_required"}, {status: 401});
  await comeBack();
  expect([screen(), sessionTrouble.get()]).toEqual([PERSON.email, "ended"]);
  answer = () => Response.json(PERSON);
  await comeBack();
  expect([screen(), sessionTrouble.get()]).toEqual([PERSON.email, null]);
});
