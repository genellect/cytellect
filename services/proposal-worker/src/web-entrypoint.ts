/**
 * WebSessions: all that the entry Worker of the Web service may ask of this Worker, over a Service Binding with
 * `entrypoint = "WebSessions"`. A named entrypoint has no public address.
 *
 * Every method of this class can be called through the binding, also one that TypeScript calls private: a helper's
 * name must start with `#`.
 */
import { WorkerEntrypoint } from "cloudflare:workers";
import { D1AuthStore } from "./auth-store";
import type { Env } from "./index";
import { configuredMailer } from "./mail";
import { webCode, webIdentity, webLogout, webMe, webVerify, type WebClient, type WebContext } from "./web-sessions";

export class WebSessions extends WorkerEntrypoint<Env> {
  /** Sends a sign-in code to a member of a lab; anyone else asks for access, with the name of their lab. */
  code(input: { email?: unknown; lab?: unknown }, client: WebClient) {
    return webCode(this.#context(), input, client);
  }

  /** Exchanges a code for a session. */
  verify(input: { email?: unknown; code?: unknown }, client: WebClient) {
    return webVerify(this.#context(), input, client);
  }

  /** Who the session belongs to; 401 once the person or the lab has lost access. */
  me(session: string) {
    return webMe(this.#context(), session);
  }

  logout(session: string) {
    return webLogout(this.#context(), session);
  }

  /** The signed statement for the hosted API. */
  identity(session: string) {
    return webIdentity(this.#context(), session);
  }

  #context(): WebContext {
    return {
      env: this.env, auth: new D1AuthStore(this.env.DB), mailer: configuredMailer(this.env), now: Date.now(),
      environment: this.env.WEB_ENVIRONMENT, signingKey: this.env.IDENTITY_SIGNING_KEY,
      // Part of the shared context; only the GPU gateway uses them.
      clock: Date.now, gpuFetcher: (input, init) => fetch(input, init),
    };
  }
}
