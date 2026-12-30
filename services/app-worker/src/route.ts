/** Where a request goes (docs/drafts/cloud-migration/contracts.md, §8.2). Everything outside /v1 is a file of the screens. */
export type SignIn = "google/start" | "google/callback" | "logout" | "me";
export type Route =
  | { to: "files" }
  | { to: "sign-in"; name: SignIn }
  | { to: "ready" }
  | { to: "worker"; ticket: string }
  | { to: "api" }
  | { to: "refuse"; status: number; detail: string };

/** The most Cloud Run accepts in one request. Images go straight to the object store. */
export const BODY_LIMIT = 32 * 1024 * 1024;

/**
 * A path has one spelling. An empty or dot segment, a slash at the end, a backslash, or an escape of a slash, a backslash or a
 * character that needs none (`%69nternal`) could name another route once the API has decoded it.
 */
const OTHER_SPELLING = /\/\/|\/$|\/\.{1,2}(?:\/|$)|\\|%(?:2[def]|3\d|[46][1-9a-f]|[57][\da]|5[cf]|7e)/i;

/** The methods of the API. TRACE, for one, asks a server to send back the request, here with the entry's own token in it. */
const METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"];
const SIGN_IN: Record<string, [string, SignIn]> = {
  "/v1/auth/web/google/start": ["GET", "google/start"],
  "/v1/auth/web/google/callback": ["GET", "google/callback"],
  "/v1/auth/web/logout": ["POST", "logout"],
  "/v1/auth/web/me": ["GET", "me"],
};
/** The only internal routes with a way in from outside. An analysis worker calls them with a ticket, which the API checks. */
const WORKER = ["start", "claim", "heartbeat", "outputs", "reading", "finish"].map((name) => `/v1/internal/worker/${name}`);

const refuse = (status: number, detail: string): Route => ({ to: "refuse", status, detail });
const within = (path: string, parent: string) => path === parent || path.startsWith(`${parent}/`);

/** `path` is what the API is then asked for, character for character. */
export function route(method: string, path: string, headers: Headers): Route {
  if (!within(path, "/v1")) return { to: "files" };
  if (path === "/v1" || OTHER_SPELLING.test(path)) return refuse(404, "not_found");
  if (!(Number(headers.get("content-length") ?? "0") <= BODY_LIMIT)) return refuse(413, "upload_body_limit");
  if (within(path, "/v1/auth")) {
    const known = SIGN_IN[path];
    if (!known) return refuse(404, "not_found");
    return known[0] === method ? { to: "sign-in", name: known[1] } : refuse(405, "method_not_allowed");
  }
  if (within(path, "/v1/internal")) {
    const ticket = headers.get("authorization") ?? "";
    return method === "POST" && WORKER.includes(path) && ticket.startsWith("Bearer v1.")
      ? { to: "worker", ticket } : refuse(404, "not_found");
  }
  if (!METHODS.includes(method)) return refuse(405, "method_not_allowed");
  // A release and the monitoring ask without a session.
  return path === "/v1/ready" && method === "GET" ? { to: "ready" } : { to: "api" };
}
